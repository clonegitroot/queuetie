"""Local queuetie prototype. Run from a terminal with Python 3."""
import argparse
from bisect import bisect_left, insort
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
import errno
from functools import lru_cache
import hashlib
import hmac
import ipaddress
from io import BytesIO
import json
import os
import re
from pathlib import Path, PureWindowsPath
import secrets
from queue import Empty, Queue
import shutil
import signal
import socket
import stat
import sqlite3
import ssl
import subprocess
import sys
import threading
import tempfile
from time import monotonic, sleep, time
from statistics import median
from math import ceil
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler
from urllib.error import HTTPError
from urllib.request import Request
from urllib.parse import parse_qs, quote, urlsplit
from uuid import uuid4
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from lan import (cycles_report, DISCOVERY_PORT, Broker, ConnectionResolver, RenderHTTPServer, WorkerShutdown, answer_discovery, discover_pairing_hosts, pairing_payload,
                 private_interface_addresses,
                 serve_workers, supports_execution, wake_worker, worker_endpoint, worker_loop, worker_pairing_details)
import verified_assets
from asset_paths import match as match_asset_path
from asset_paths import (PLATFORMS, absolute, dependency_key, manager_asset_status, mapped_path,
                         platform_name, validate_mappings)
import queue_state
from render_modules import preview as preview_render
import queue_storage
from thumbnails import image_bytes
from updates import VERSION, check_update
from render_modules import (INDEPENDENT_FRAMES, SUPPORTED_PLATFORMS, preflight,
                            read_progress, renderer, resolve_device, start_render_process,
                            stop_render_process, validate_frame_range)

DEVICES, FORMATS = renderer.DEVICES, renderer.FORMATS
default_device, executable_version = renderer.default_device, renderer.executable_version
render_args, batch_args, valid_frame = renderer.render_args, renderer.batch_args, renderer.valid_frame


ROOT = Path(os.environ.get("QUEUETIE_DATA", os.environ.get("QUEUETY_DATA", "data"))).resolve()
DASHBOARD = Path(__file__).with_name("dashboard.html")
LOCAL_RENDER = threading.Lock()


def blender_extension():
    folder = DASHBOARD.parent
    for bundle in (folder / "Install in Blender.zip", folder.parent / "Install in Blender.zip"):
        if bundle.is_file():
            return bundle.read_bytes()
    source = {
        "__init__.py": folder / "addon" / "__init__.py",
        "blender_manifest.toml": folder / "addon" / "blender_manifest.toml",
        "asset_paths.py": folder / "asset_paths.py",
        "verified_assets.py": folder / "verified_assets.py",
    }
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, path in source.items():
            archive.write(path, name)
    return output.getvalue()


def database():
    return queue_storage.database(ROOT / "queue.sqlite")

class ManagerInUseError(RuntimeError):
    """The OS lock is held by a live owner, rather than a stale lock file."""


@contextmanager
def manager_lock(directory, *, create=True):
    if create:
        directory.mkdir(parents=True, exist_ok=True)
    mode = "a+b" if create else "r+b" if os.name == "nt" else "rb"
    with (directory / "manager.lock").open(mode) as lock:
        if os.name == "nt":
            import msvcrt
            if lock.seek(0, os.SEEK_END) == 0:
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ManagerInUseError("The queue folder is already in use by another manager") from exc
        else:
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ManagerInUseError("The queue folder is already in use by another manager") from exc
        yield

def database_busy(exc):
    return (getattr(exc, "sqlite_errorcode", 0) & 255) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def begin_writer(db, cancel=None):
    """Retry lock acquisition only. Never replay a filesystem operation."""
    deadline = monotonic() + 30
    delay = .05
    db.execute("PRAGMA busy_timeout=250")
    try:
        while True:
            try:
                db.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                if not database_busy(exc) or monotonic() >= deadline:
                    raise
                if cancel is None:
                    sleep(delay)
                elif cancel.wait(delay):
                    raise ValueError("The operation was stopped.") from exc
                delay = min(.5, delay * 2)
    finally:
        db.execute("PRAGMA busy_timeout=5000")


def job_frames(job):
    frames = range(job["start"], job["end"] + 1, job["frame_step"])
    if job["mode"] == "test":
        return sorted({frames[0], frames[(len(frames) - 1) // 2], frames[-1]})
    return frames



def requeue_output_policy(folder):
    config = folder / "requeue-output.json"
    return json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}


def save_job_history(db, identifier):
    job = db.execute("SELECT * FROM jobs WHERE id = ?", (identifier,)).fetchone()
    if job is None:
        return
    try:
        retained = {int(frame) for frame in requeue_output_policy(ROOT / identifier).get("retained", {})}
    except (OSError, ValueError, TypeError, AttributeError):
        retained = set()
    try:
        planned = job_frames(job)
    except (TypeError, ValueError, IndexError):
        planned = None
    queue_storage.save_render_history(db, job, planned, retained)


def sampling_frames(job, retained):
    frames = job_frames(job)
    if job["mode"] != "full" or not INDEPENDENT_FRAMES or len(frames) <= 10:
        return ()
    if retained:
        frames = [frame for frame in frames if str(frame) not in retained]
    count = len(frames)
    return tuple(frames[index] for index in sorted({round((count - 1) * part / 3)
                                                   for part in range(4)})) if count else ()


def render_estimate(db, job, now, allocation=None):
    assigned = job.get("assigned_machines", ())
    if not assigned or job["finalizing"] or job["render_started_at"] is None:
        return
    retained = requeue_output_policy(ROOT / job["id"]).get("retained", {})
    samples = sampling_frames(job, retained)
    remaining = job["total"] - len(job["frames"])
    if not samples or remaining <= 0:
        return
    delivered = {int(name[6:-4]) for name in job["frames"]}
    if super_smart_enabled(job):
        plan = db.execute("SELECT sample_plan FROM jobs WHERE id=?", (job["id"],)).fetchone()[0]
        if plan is not None:
            samples = tuple(json.loads(plan))
    if not set(samples).issubset(delivered):
        job["measuring_sample_frames"] = True
        return
    timings = db.execute("""
        SELECT frame, worker, seconds FROM frame_measurements
        WHERE job_id = ? AND seconds > 0 ORDER BY rowid DESC
    """, (job["id"],)).fetchall()
    if not timings:
        return
    sample_times = [row["seconds"] for row in timings if row["frame"] in samples]
    baseline = median(sample_times or [row["seconds"] for row in timings[:20]])
    rates = []
    for worker in assigned:
        recent = [row["seconds"] for row in timings if row["worker"] == worker][:5]
        rates.append(1 / max(.01, median(recent) if recent else baseline))
    seconds = remaining / sum(sorted(rates, reverse=True)[:remaining])
    if job["super_smart"] and job["batch_size"] == -1:
        # The slowest assigned lane determines completion, including an
        # uneven tail. Use Smart's estimate during dispatch or recovery.
        estimate = allocation.predicted_tail(remaining) if allocation else None
        if estimate is not None:
            seconds = estimate
    # Round upwards in five-second increments to keep the display steady.
    end = ceil((now + seconds) / 5) * 5
    job["estimated_render_ended_at"] = end
    job["estimated_render_seconds"] = max(0, end - job["render_started_at"])


def job_tasks(job, frames=None):
    if frames is None:
        frames = job_frames(job)
    if not frames:
        return []
    size = job["batch_size"] or len(frames)
    return [list(frames[start:start + size]) for start in range(0, len(frames), size)]


def unrendered_frames(job, frames, db=None):
    if db is None:
        with database() as connection:
            return unrendered_frames(job, frames, connection)
    folder = ROOT / job["id"]
    published = {row["frame"] for row in db.execute(
        "SELECT frame FROM frame_grants WHERE job_id = ? AND state = 'Published'", (job["id"],))}
    return [frame for frame in frames if frame not in published and not frame_complete(folder, frame)]


def frame_complete(folder, frame):
    preview = folder / f"frame_{frame:04d}.png"
    try:
        reference = preview.with_suffix(".output")
        if reference.is_file():
            target = reference.read_text(encoding="utf-8")
            return bool(target) and Path(target).is_file()
        return preview.is_file()
    except (OSError, ValueError):
        return False


def frame_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            digest.update(block)
    return digest.hexdigest()


def delivery_snapshot(folder, frame, output_format):
    output = folder / f"frame_{frame:04d}{FORMATS[output_format][0]}"
    reference = output.with_suffix(".output")
    fingerprint = output.with_suffix(".sha256")
    target = Path(reference.read_text(encoding="utf-8")) if reference.is_file() else output
    if not target.is_file():
        raise ValueError("is unavailable")
    if not fingerprint.is_file():
        raise ValueError("has no recorded checksum. Render to a new versioned path to verify delivery")
    return target, cleanup_identity(target.stat()), fingerprint.read_text(encoding="ascii")


def frame_acceptance_issue(folder, frame, output_format, proofs=None):
    try:
        proof = delivery_snapshot(folder, frame, output_format)
        target, identity, checksum = proof
        if frame_digest(target) != checksum or cleanup_identity(target.stat()) != identity:
            return "has changed since publication. Restore the original output before accepting"
        if proofs is not None:
            proofs[frame] = proof
    except ValueError as exc:
        return str(exc)
    except OSError:
        return "could not be verified"
    return None


class DeliveryReview:
    def __init__(self):
        self.token = uuid4().hex
        self.cancel = threading.Event()
        self.checked = self.total = 0
        self.state = "checking"
        self.error = ""

    def status(self):
        return dict(operation=self.token, state=self.state, checked=self.checked,
                    total=self.total, error=self.error)

    def verify(self, identifier):
        with database() as db:
            job = db.execute("SELECT * FROM jobs WHERE id=? AND state='Complete'", (identifier,)).fetchone()
        if not job:
            raise ValueError("This job is no longer ready for review.")
        folder = ROOT / identifier
        frames = job_frames(job)
        self.total = len(frames)
        proofs = {}
        for frame in frames:
            if self.cancel.is_set():
                return
            issue = frame_acceptance_issue(folder, frame, job["output_format"], proofs)
            if issue:
                raise ValueError(f"Frame {frame} {issue}.")
            self.checked += 1
        # Never wait for the writer with stale proofs. Repeat the metadata pass
        # after contention, keeping all external file reads outside the writer.
        with database() as db:
            deadline = monotonic() + 30
            while True:
                for frame, proof in proofs.items():
                    if self.cancel.is_set():
                        return False
                    try:
                        if delivery_snapshot(folder, frame, job["output_format"]) != proof:
                            raise ValueError("changed during review")
                    except (ValueError, OSError) as exc:
                        raise ValueError(f"Frame {frame} changed during review. Check the delivery and retry.") from exc
                db.execute("PRAGMA busy_timeout=0")
                try:
                    db.execute("BEGIN IMMEDIATE")
                    break
                except sqlite3.OperationalError as exc:
                    if not database_busy(exc) or monotonic() >= deadline:
                        raise
                    if self.cancel.wait(.25):
                        return False
                finally:
                    db.execute("PRAGMA busy_timeout=5000")
            current = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
            if self.cancel.is_set():
                return
            if current != job or not queue_state.transition(db, "accept", identifier):
                raise ValueError("The job changed during review. Refresh and retry.")
            db.execute("UPDATE jobs SET accepted_at = ? WHERE id = ?", (time(), identifier))
            if folder.is_dir() and not folder.is_symlink():
                try:
                    os.utime(folder)
                except OSError as exc:
                    raise ValueError("Could not update this job's storage timestamp.") from exc

        return True

    def run(self, identifier, pairing):
        try:
            self.state = "accepted" if self.verify(identifier) else "cancelled"
        except (OSError, sqlite3.Error, ValueError) as exc:
            self.error = str(exc) if isinstance(exc, ValueError) else "Could not verify the delivery. Check storage and retry."
            self.state = "failed"
        finally:
            with pairing.backup_gate:
                pairing.posts_in_progress -= 1


def retain_requeued_frames(original, replacement, final, frames, output_format, same_destination):
    retained = {}
    extension = FORMATS[output_format][0]
    for frame in frames:
        stem = f"frame_{frame:04d}"
        reference = original / (stem + ".output")
        preview = original / (stem + ".png")
        if reference.is_file():
            source = Path(reference.read_text(encoding="utf-8"))
        else:
            source = original / (stem + extension)
        if not source.is_file() or source.is_symlink():
            continue
        identity = file_identity(source)
        fingerprint = reference.with_suffix(".sha256")
        if identity is None or not fingerprint.is_file():
            continue
        expected = fingerprint.read_text(encoding="ascii")
        if frame_digest(source) != expected or file_identity(source) != identity:
            continue
        local = source.is_relative_to(original)
        if local:
            kept = replacement / (stem + extension)
            os.link(source, kept)
            if file_identity(kept) != identity:
                kept.unlink()
                continue
            if extension != ".png":
                write_publication_file(replacement / reference.name, str(final / (stem + extension)))
        elif same_destination:
            write_publication_file(replacement / reference.name, str(source))
        else:
            continue
        if preview != source and preview.is_file():
            os.link(preview, replacement / preview.name)
        (replacement / fingerprint.name).write_text(expected, encoding="ascii")
        retained[str(frame)] = None if local else identity
    return retained


def run_blender(command, log, active, shutdown, frame, timeout=None, progress=None):
    if not active():
        return False
    deadline = monotonic() + timeout if timeout is not None else None
    with start_render_process(command, stdout=log, stderr=subprocess.STDOUT) as process:
        while process.poll() is None:
            if not active():
                stop_render_process(process)
                return False
            if progress:
                try:
                    progress()
                except Exception:
                    stop_render_process(process)
                    raise
            if deadline is not None and monotonic() >= deadline:
                stop_render_process(process)
                raise ValueError(f"{renderer.DISPLAY_NAME} timed out preparing frame {frame}")
            shutdown.wait(.25)
        if progress and active():
            progress()
        if process.wait():
            raise ValueError(f"{renderer.DISPLAY_NAME} stopped on frame {frame}")
    return True


def frame_files(folder):
    files = {path.name for path in folder.glob("frame_*.png")}
    files.update(path.with_suffix(".png").name for path in folder.glob("frame_*.output"))
    return files


def recover_outputs():
    for pending in ROOT.glob("*/frame_*.publishing"):
        record = {}
        try:
            record = json.loads(pending.read_text(encoding="utf-8"))
            if "attempt" in record:
                recover_frame_publication(pending, record)
                continue
            target = Path(record["target"])
            stat = target.stat() if target.is_file() else None
            if stat and [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns] == record["identity"]:
                complete_publication(pending, target)
                if record.get("source"):
                    source = Path(record["source"])
                    if source.parent.parent == pending.parent and source.parent.name.startswith(("work-", "batch-")):
                        source.unlink(missing_ok=True)
            else:
                pending.with_suffix(".preview").unlink(missing_ok=True)
                stage = Path(record["stage"])
                if stage.parent == target.parent and stage.name.startswith(".queuetie-"):
                    stage.unlink(missing_ok=True)
                pending.unlink()
        except (OSError, ValueError, KeyError) as exc:
            if "attempt" in record and not isinstance(exc, OSError):
                raise RuntimeError(f"Could not reconcile {pending.name}: {exc}") from exc
            print(f"Could not recover {pending.name}: {exc}", flush=True)



def profile_summary(db):
    return [dict(row) for row in db.execute("""
        SELECT worker, version, device, COUNT(*) AS frames, AVG(seconds) AS seconds
        FROM (SELECT * FROM frame_measurements ORDER BY rowid DESC LIMIT 2000)
        GROUP BY worker, version, device ORDER BY worker
    """)]


def batch_recommendation(db, job):
    samples = db.execute("""
        SELECT seconds FROM frame_measurements WHERE job_id IN (?, ?)
        ORDER BY rowid DESC LIMIT 40
    """, (job["id"], job["source_job_id"])).fetchall()
    if len(samples) < 3:
        return None
    durations = sorted(row[0] for row in samples)
    median = durations[len(durations) // 2]
    # Aim for a short assignment, with a tighter cap on variable shots.
    cap = 4 if durations[-1] > 3 * median else 16
    return max(1, min(cap, int(45 / max(median, .01))))


CLEANUP_SCOPES = {"all", "scratch", "assets"}
CLEANUP_LOCK = threading.Lock()
CLEANUP_KEY = secrets.token_bytes(32)
SCRATCH_ARTIFACT = re.compile(r"(?:frame_-?\d+\.(?:png|exr|jpe?g|tiff?|tga|bmp|webp)|"
                              r"destinations\.json|destination(?:--?\d+)?\.txt)", re.IGNORECASE)


def cleanup_file(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        return None
    return info


def cleanup_directory(path):
    info = path.lstat()
    return (stat.S_ISDIR(info.st_mode)
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and info.st_dev == ROOT.stat().st_dev)


def cleanup_outputs(db, folders):
    outputs = set()

    def protect(raw, template=False):
        if not raw:
            return
        target = Path(raw)
        if not target.is_absolute():
            raise ValueError("Unverified output path")
        if template and "#" in str(target):
            target = Path(str(target).split("#", 1)[0]).parent
        target = target.resolve()
        if target.is_relative_to(ROOT) or ROOT.is_relative_to(target):
            outputs.add(target)

    for folder in folders:
        references = (folder / "output.json", folder / "output-share.json",
                      *folder.glob("frame_*.output"), *folder.glob("*.publishing"))
        for reference in references:
            if reference.is_symlink():
                raise ValueError("Unverified output reference")
            if not reference.is_file():
                continue
            raw = reference.read_text(encoding="utf-8")
            value = raw if reference.suffix == ".output" else json.loads(raw)
            if reference.suffix == ".publishing":
                protect(value["target"])
                protect(value.get("stage"))
            else:
                protect(value, template=reference.name == "output.json")
    for row in db.execute("SELECT receipt FROM frame_grants WHERE state = 'Received'"):
        protect(json.loads(row["receipt"])["target"])
    return outputs


def cleanup_identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def cleanup_plan(db, pairing, days, scope, asset_days=None):
    files = {}
    skipped = {}
    asset_days = days if asset_days is None else asset_days
    scratch_enabled = days and scope in {"all", "scratch"}
    assets_enabled = asset_days and scope in {"all", "assets"}
    if not (scratch_enabled or assets_enabled):
        return files, skipped
    if UPLOAD_RESERVATIONS.copy():
        return files, {"uploads": 1}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    def overlaps(path):
        return any(target.is_relative_to(path) or path.is_relative_to(target) for target in outputs)

    def consider(file, category):
        try:
            info = cleanup_file(file)
        except OSError:
            skip("unavailable")
            return
        if info is None or info.st_dev != volume:
            skip("shared_or_unverified")
        elif info.st_mtime >= (scratch_cutoff if category == "scratch" else asset_cutoff):
            skip("recent")
        else:
            files[file] = category, info

    now = time()
    scratch_cutoff = now - days * 86400
    asset_cutoff = now - asset_days * 86400
    volume = ROOT.stat().st_dev
    folders = {}
    for job in db.execute("SELECT id, state FROM jobs"):
        folder = ROOT / job["id"]
        try:
            if folder.parent != ROOT or not cleanup_directory(folder):
                return {}, {"unverified_outputs": 1}
        except FileNotFoundError:
            continue
        folders[folder] = job["state"]
    try:
        outputs = cleanup_outputs(db, folders)
    except (OSError, ValueError, TypeError, RuntimeError, KeyError, AttributeError):
        return {}, {"unverified_outputs": 1}

    if scratch_enabled:
        settled = {"Complete", "Finished", "Aborted", "Canceled", "Failed"}
        busy = {row[0] for row in db.execute("SELECT DISTINCT job_id FROM attempts WHERE state = 'Running'")}
        busy.update(row[0] for row in db.execute("""SELECT DISTINCT job_id FROM frame_grants
                                                   WHERE state = 'Received' OR (state = 'Leased' AND expires > ?)""", (time(),)))
        busy.update(pairing.active_jobs.copy())
        busy.update(pairing.pending_finalizations.copy())
        for folder, state in folders.items():
            for directory in folder.iterdir():
                if not directory.name.startswith(("work-", "batch-")):
                    continue
                try:
                    if state not in settled or folder.name in busy or any(folder.glob("*.publishing")):
                        skip("active_or_recovering")
                    elif not cleanup_directory(directory):
                        skip("shared_or_unverified")
                    elif overlaps(directory):
                        skip("output")
                    elif directory.lstat().st_mtime >= scratch_cutoff:
                        skip("recent")
                    else:
                        for file in directory.iterdir():
                            if SCRATCH_ARTIFACT.fullmatch(file.name):
                                consider(file, "scratch")
                            else:
                                skip("unknown")
                except OSError:
                    skip("unavailable")

    if assets_enabled:
        store = ROOT / ".assets"
        try:
            if not cleanup_directory(store):
                skip("shared_or_unverified")
            elif overlaps(store):
                skip("output")
            else:
                for file in store.iterdir():
                    if verified_assets.DIGEST.fullmatch(file.name):
                        consider(file, "assets")
                    else:
                        skip("unknown")
        except FileNotFoundError:
            pass
        except OSError:
            skip("unavailable")
    return files, skipped


def cleanup_summary(files, skipped, days, scope):
    signature = hmac.new(CLEANUP_KEY, f"{days}:{scope}".encode(), hashlib.sha256)
    categories = {}
    estimated = False
    for path, (category, info) in sorted(files.items()):
        signature.update(repr((str(path), cleanup_identity(info))).encode())
        counts = categories.setdefault(category, {"files": 0, "bytes": 0})
        counts["files"] += 1
        blocks = getattr(info, "st_blocks", None)
        estimated |= blocks is None
        counts["bytes"] += info.st_size if blocks is None else blocks * 512
    return {"token": signature.hexdigest(), "categories": categories, "skipped": skipped,
            "bytes": sum(item["bytes"] for item in categories.values()), "estimated": estimated,
            "logical_bytes": sum(info.st_size for _, info in files.values())}


class CleanupChanged(ValueError):
    pass


def run_cleanup(pairing, days, scope, *, apply=False, token=None, asset_days=None):
    if not (days or asset_days):
        return cleanup_summary({}, {}, days, scope)
    # Inventory may touch thousands of old references or disconnected shares.
    # Do that without a writer or upload admission lock, then fence deletion
    # against any committed queue changes using this connection's data_version.
    with CLEANUP_LOCK, database() as db:
        version = db.execute("PRAGMA data_version").fetchone()[0]
        files, skipped = cleanup_plan(db, pairing, days, scope, asset_days)
        preview = cleanup_summary(files, skipped, days, scope)
        if not apply:
            return preview
        if token is not None and not hmac.compare_digest(token, preview["token"]):
            raise CleanupChanged("The cleanup list changed. Preview it again before removing files.")
        initial_free = shutil.disk_usage(ROOT).free if token is not None and files else None
        removed = {}
        failed = 0
        items = list(files.items())
        # Release the writer and upload locks between small deletion batches.
        for start in range(0, len(items), 32):
            with UPLOAD_LOCK, verified_assets.STORE_LOCK:
                db.execute("BEGIN IMMEDIATE")
                if UPLOAD_RESERVATIONS or db.execute("PRAGMA data_version").fetchone()[0] != version:
                    db.rollback()
                    if token is not None and not removed:
                        raise CleanupChanged("The cleanup list changed. Preview it again before removing files.")
                    skipped["changed"] = skipped.get("changed", 0) + len(items) - start
                    break
                try:
                    for path, (category, before) in items[start:start + 32]:
                        try:
                            if not cleanup_directory(path.parent) or (
                                    category == "scratch" and not cleanup_directory(path.parent.parent)):
                                failed += 1
                                continue
                            current = cleanup_file(path)
                            if current is None or cleanup_identity(current) != cleanup_identity(before):
                                failed += 1
                                continue
                            path.unlink()
                            removed[path] = category, before
                        except OSError:
                            failed += 1
                finally:
                    db.commit()
        free_change = None
        if initial_free is not None:
            try:
                free_change = shutil.disk_usage(ROOT).free - initial_free
            except OSError:
                pass
        return dict(cleanup_summary(removed, skipped, days, scope), failed=failed, free_change=free_change)


class StorageScan:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.result = None
        self.error = False

    def status(self, refresh, pairing):
        with self.lock:
            if refresh and not self.running:
                self.running = True
                self.error = False
                threading.Thread(target=self.measure, args=(pairing,), daemon=True).start()
            return dict(running=self.running, result=self.result, failed=self.error)

    def measure(self, pairing):
        result = None
        started = monotonic()
        try:
            with database() as db:
                jobs = {row["id"]: row["output_format"] for row in db.execute("SELECT id, output_format FROM jobs")}
                days, asset_days = cleanup_settings(db)
                files, skipped = cleanup_plan(db, pairing, days, "all", asset_days)
                candidates = set(files)
                candidate_check_failed = bool(set(skipped) & {"unverified_outputs", "unavailable", "uploads"})
            result = queue_storage.scan_storage(ROOT, jobs, renderer.PROJECT_FILENAME, candidates)
            result.update(scratch_days=days, asset_cleanup_days=asset_days,
                          candidate_check_failed=candidate_check_failed,
                          duration_seconds=round(monotonic() - started, 3))
        except (OSError, sqlite3.Error):
            pass
        finally:
            with self.lock:
                self.error = result is None
                if result is not None:
                    self.result = result
                self.running = False


STORAGE_SCAN = StorageScan()


def cleanup_settings(db):
    return db.execute("SELECT scratch_days, asset_cleanup_days FROM render_settings WHERE id = 1").fetchone()


UPLOAD_LOCK = threading.Lock()
UPLOAD_RESERVATIONS = {}


def upload_policy(db):
    return dict(db.execute("SELECT scene, snapshot, reserve FROM upload_policy WHERE id=1").fetchone())


def check_upload(length, snapshot, reservation=None):
    if not 0 < length < 1 << 63:
        raise ValueError("Choose a non-empty scene or snapshot and retry.")
    with UPLOAD_LOCK:
        with database() as db:
            policy = upload_policy(db)
        limit = policy["snapshot" if snapshot else "scene"]
        if limit and length > limit * 10**9:
            label = "Snapshot" if snapshot else "Scene"
            raise ValueError(f"{label} exceeds the {limit} GB queue limit. Reduce the file or ask an admin to raise the limit.")
        # Stored ZIPs coexist with verified staging files until ingestion ends.
        needed = length * (2 if snapshot else 1)
        available = shutil.disk_usage(ROOT).free - sum(UPLOAD_RESERVATIONS.values())
        deficit = needed + policy["reserve"] * 10**9 - available
        if deficit > 0:
            raise ValueError(f"Free {ceil(deficit / 10**7) / 100:.2f} GB on the manager or wait for other uploads. "
                             f"Queue reserve is {policy['reserve']} GB.")
        if reservation is not None:
            UPLOAD_RESERVATIONS[reservation] = needed


def job_retention():
    try:
        days, since = json.loads((ROOT / "job-retention.json").read_text(encoding="utf-8"))
        if type(days) is int and 0 <= days <= 3650 and type(since) in (int, float) and since > 0:
            return days, since
    except (OSError, ValueError, TypeError):
        pass
    return 0, time()


def archive_settings(db):
    return db.execute("SELECT archive_after_days, archive_policy_since FROM render_settings WHERE id = 1").fetchone()


ARCHIVE_LOCK = threading.Lock()
ARCHIVE_FILES = {renderer.PROJECT_FILENAME, "asset-files", "assets.json", ".snapshot"}


class ArchiveBlocked(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def archive_regular(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ArchiveBlocked("unverified", "A file or link could not be verified.")
    return info


def archive_frame_target(folder, frame, output_format):
    stem = f"frame_{frame:04d}"
    reference = folder / (stem + ".output")
    checksum = folder / (stem + ".sha256")
    try:
        try:
            reference_info = archive_regular(reference)
        except FileNotFoundError:
            extension = FORMATS[output_format][0]
            if (folder / (stem + extension)).is_file():
                raise ArchiveBlocked("queue_only", "These frames are stored inside the queue. Deliver them outside the queue before archiving.")
            raise
        target = Path(reference.read_text(encoding="utf-8"))
        if not target.is_absolute():
            raise ValueError("Invalid delivery path")
        resolved = target.resolve(strict=True)
        if resolved.is_relative_to(ROOT):
            raise ArchiveBlocked("queue_only", "These frames are stored inside the queue. Deliver them outside the queue before archiving.")
        target_info = archive_regular(target)
        checksum_info = archive_regular(checksum)
        fingerprint = checksum.read_text(encoding="ascii")
        if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            raise ValueError("Invalid checksum")
        proof = (str(resolved), cleanup_identity(target_info), cleanup_identity(reference_info),
                 cleanup_identity(checksum_info), fingerprint)
        return target, proof
    except ArchiveBlocked:
        raise
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        raise ArchiveBlocked("unverified", "A frame or its delivery checksum could not be verified.") from exc


def archive_delivery(job, *, verify=False):
    folder = ROOT / job["id"]
    proofs = []
    issue = None
    for frame in job_frames(job):
        try:
            target, proof = archive_frame_target(folder, frame, job["output_format"])
            if verify and (frame_digest(target) != proof[-1] or cleanup_identity(archive_regular(target)) != proof[1]):
                raise ArchiveBlocked("unverified", "A delivered frame has changed since publication.")
            proofs.append(proof)
        except ArchiveBlocked as exc:
            if exc.status == "queue_only":
                raise
            issue = exc
        except OSError as exc:
            issue = ArchiveBlocked("unverified", "The output destination could not be read.")
    if issue:
        raise issue
    if not proofs:
        raise ArchiveBlocked("unverified", "No delivered frames could be verified.")
    return proofs


# Bound background storage work so polling cannot create a scan backlog.
DASHBOARD_ARCHIVE_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="archive-badge")
DASHBOARD_ARCHIVE_LOCK = threading.Lock()
DASHBOARD_ARCHIVE_PENDING = {}
DASHBOARD_ARCHIVE_RESULTS = {}


def dashboard_archive_badge(job, folder, stamp):
    key = (stamp, job["total"], job["allow_file_outputs"])
    now = monotonic()
    with DASHBOARD_ARCHIVE_LOCK:
        for pending_folder, future in tuple(DASHBOARD_ARCHIVE_PENDING.items()):
            if future.done():
                del DASHBOARD_ARCHIVE_PENDING[pending_folder]
                scanned_key, badge, completed = future.result()
                DASHBOARD_ARCHIVE_RESULTS[pending_folder] = (scanned_key, badge, completed)
        cached = DASHBOARD_ARCHIVE_RESULTS.get(folder)
        if cached and cached[0] == key and now - cached[2] < 300:
            return archive_status_override(job, cached[1])
        if folder not in DASHBOARD_ARCHIVE_PENDING and len(DASHBOARD_ARCHIVE_PENDING) < 8:
            DASHBOARD_ARCHIVE_PENDING[folder] = DASHBOARD_ARCHIVE_POOL.submit(
                scan_dashboard_archive_badge, folder, key)
        if len(DASHBOARD_ARCHIVE_RESULTS) > 2048:
            del DASHBOARD_ARCHIVE_RESULTS[next(iter(DASHBOARD_ARCHIVE_RESULTS))]
        return archive_status_override(job, cached[1]) if cached and cached[0] == key else "check_delivery"


def scan_dashboard_archive_badge(folder, key):
    try:
        badge = archive_local_badge(folder, key[1], key[2], key[0], int(monotonic() // 20))
    except OSError:
        badge = "unverified"
    return key, badge, monotonic()


@lru_cache(maxsize=2048)
def finished_dashboard_frames(folder, stamp):
    return tuple(sorted(frame_files(folder), key=lambda name: int(name[6:-4])))


def archive_badge(job, folder):
    """Classify local delivery records without hashing or opening remote frames."""
    try:
        stamp = folder.stat().st_mtime_ns
    except OSError:
        return "unverified"
    local = archive_local_badge(folder, job["total"], job["allow_file_outputs"],
                                stamp, int(monotonic() // 20))
    return archive_status_override(job, local)


def archive_status_override(job, local):
    if local == "queue_only":
        return local
    status = ARCHIVE_REQUEST.status
    if status:
        for item in status["jobs"]:
            if item["id"] == job["id"] and item["status"] in ("queue_only", "unverified"):
                return item["status"]
    return local


@lru_cache(maxsize=256)
def archive_local_badge(folder, total, extra_outputs, stamp, interval):
    known = frame_files(folder)
    incomplete = len(known) < total or extra_outputs
    for frame in known:
        reference = (folder / frame).with_suffix(".output")
        try:
            if not reference.is_file():
                return "queue_only"
            target = Path(reference.read_text(encoding="utf-8"))
            if target.is_absolute() and Path(os.path.abspath(target)).is_relative_to(ROOT):
                return "queue_only"
            if not target.is_absolute() or not reference.with_suffix(".sha256").is_file():
                incomplete = True
        except (OSError, ValueError):
            incomplete = True
    return "unverified" if incomplete else "check_delivery"


def archive_inputs(folder):
    if not cleanup_directory(folder):
        raise ArchiveBlocked("unverified", "The original job folder could not be verified.")
    entries = {}
    files = {}
    for name in sorted(ARCHIVE_FILES):
        path = folder / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            if name == renderer.PROJECT_FILENAME:
                raise ArchiveBlocked("unverified", "The original project file could not be verified.")
            continue
        if name == "asset-files":
            if not cleanup_directory(path):
                raise ArchiveBlocked("unverified", "The managed asset folder could not be verified.")
            for asset in path.iterdir():
                if not verified_assets.DIGEST.fullmatch(asset.name):
                    raise ArchiveBlocked("unverified", "The managed asset folder contains an unrecognized file.")
                files[asset] = archive_regular(asset)
        else:
            files[path] = archive_regular(path)
        entries[path] = cleanup_identity(info)
    return entries, files


def archive_savings(files):
    distinct = {}
    for info in files.values():
        key = (info.st_dev, info.st_ino)
        count, _ = distinct.get(key, (0, info))
        distinct[key] = count + 1, info
    return sum(info.st_blocks * 512 if hasattr(info, "st_blocks") else info.st_size
               for count, info in distinct.values() if info.st_ino and count == info.st_nlink)


def archive_ready(db, job, pairing, automated):
    if job is None:
        raise ArchiveBlocked("skipped", "This job is no longer in the queue.")
    if job["archived_at"]:
        raise ArchiveBlocked("skipped", "This job is already archived.")
    if job["state"] not in ("Complete", "Finished"):
        raise ArchiveBlocked("skipped", "Finish the render before archiving.")
    if job["id"] in pairing.active_jobs or job["id"] in pairing.pending_finalizations or db.execute("""
        SELECT 1 FROM frame_grants WHERE job_id = ? AND state IN ('Received', 'Offered', 'Leased', 'Local')
        LIMIT 1
    """, (job["id"],)).fetchone():
        raise ArchiveBlocked("skipped", "This job still has work or delivery in progress.")
    if any((ROOT / job["id"]).glob("*.publishing")):
        raise ArchiveBlocked("unverified", "Publication recovery is still pending.")
    if job["state"] != "Finished" and job["allow_file_outputs"]:
        raise ArchiveBlocked("unverified", "Extra Blender output passes cannot be verified for archiving.")
    if automated:
        days, since = archive_settings(db)
        cutoff = time() - days * 86400 if days else 0
        if (job["state"] != "Finished" or not job["cleanup_finished_at"] or not since
                or since >= cutoff or job["cleanup_finished_at"] >= cutoff):
            raise ArchiveBlocked("skipped", "The job is still within its automatic archive period.")


def archive_token(identifier, deliveries, entries, files):
    inputs = sorted((str(path), cleanup_identity(info)) for path, info in files.items())
    payload = (identifier, deliveries, sorted((str(path), info) for path, info in entries.items()), inputs)
    return hmac.new(CLEANUP_KEY, repr(("archive", payload)).encode(), hashlib.sha256).hexdigest()


def restore_archive_inputs(stage, folder):
    if not cleanup_directory(stage) or not cleanup_directory(folder):
        raise RuntimeError("Archive recovery could not verify the queue folders.")
    for path in stage.iterdir():
        target = folder / path.name
        if path.name not in ARCHIVE_FILES or os.path.lexists(target):
            raise RuntimeError("Archive recovery found an unexpected file. Preserve both queue folders.")
        path.rename(target)
    sync_folder(folder)
    stage.rmdir()
    sync_folder(stage.parent)


def archive_outputs(db, entries):
    try:
        folders = []
        for row in db.execute("SELECT id FROM jobs"):
            folder = ROOT / row[0]
            if not os.path.lexists(folder):
                continue
            if not cleanup_directory(folder):
                raise ValueError("Unverified job folder")
            folders.append(folder)
        outputs = cleanup_outputs(db, folders)
    except (OSError, ValueError, TypeError, RuntimeError, KeyError, AttributeError) as exc:
        raise ArchiveBlocked("unverified", "A queue output path could not be verified.") from exc

    def overlaps(path):
        return any(target.is_relative_to(path) or path.is_relative_to(target) for target in outputs)

    if any(overlaps(path) for path in entries):
        raise ArchiveBlocked("unverified", "Another delivery uses files in this job’s project data.")
    return overlaps


def recover_archives():
    retired = ROOT / ".archived-inputs"
    if not os.path.lexists(retired):
        return
    if not cleanup_directory(retired):
        raise RuntimeError("The archive recovery folder could not be verified.")
    with database() as db:
        for stage in retired.iterdir():
            if not re.fullmatch(r"[a-f0-9]{32}", stage.name) or not cleanup_directory(stage):
                raise RuntimeError("The archive recovery folder contains unexpected data.")
            row = db.execute("SELECT archived_at FROM jobs WHERE id=?", (stage.name,)).fetchone()
            if row is None or row["archived_at"]:
                shutil.rmtree(stage)
            else:
                restore_archive_inputs(stage, ROOT / stage.name)


def archive_job(identifier, pairing, approved=None, *, automated=False):
    folder = ROOT / identifier
    retired = ROOT / ".archived-inputs"
    stage = retired / identifier
    name = identifier
    try:
        with database() as db:
            job = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
            if job:
                name = job["name"]
            archive_ready(db, job, pairing, automated)
        if not cleanup_directory(folder):
            raise ArchiveBlocked("unverified", "The original job folder could not be verified.")
        delivery = ("Finished",) if job["state"] == "Finished" else archive_delivery(job, verify=True)
        entries, files = archive_inputs(folder)
        token = archive_token(identifier, delivery, entries, files)
        result = dict(id=identifier, name=name, status="ready", bytes=archive_savings(files), token=token)
        if approved is None and not automated:
            with database() as db:
                archive_outputs(db, entries)
            return result
        if approved is not None and not hmac.compare_digest(token, approved):
            raise ArchiveBlocked("unverified", "Delivery or project files changed after the preview. Check delivery again.")
        # Hashing is outside the writer. Recheck file identities and all queue
        # ownership before moving anything under the writer and asset locks.
        with UPLOAD_LOCK, verified_assets.STORE_LOCK, database() as db:
            staged = False
            try:
                db.execute("BEGIN IMMEDIATE")
                current = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
                archive_ready(db, current, pairing, automated)
                current_entries, current_files = archive_inputs(folder)
                current_delivery = ("Finished",) if current["state"] == "Finished" else archive_delivery(current)
                check = archive_token(identifier, current_delivery, current_entries, current_files)
                if not hmac.compare_digest(token, check):
                    raise ArchiveBlocked("unverified", "Delivery or project files changed during verification.")
                if UPLOAD_RESERVATIONS:
                    raise ArchiveBlocked("skipped", "An upload is in progress. Try again after it completes.")
                overlaps = archive_outputs(db, entries)
                if not db.execute("SELECT 1 FROM render_history WHERE job_id=?", (identifier,)).fetchone():
                    save_job_history(db, identifier)
                retired.mkdir(exist_ok=True)
                if not cleanup_directory(retired):
                    raise ArchiveBlocked("unverified", "The archive recovery folder could not be verified.")
                sync_folder(ROOT)
                stage.mkdir()
                staged = True
                sync_folder(retired)
                for path in entries:
                    path.rename(stage / path.name)
                sync_folder(stage)
                sync_folder(folder)
                db.execute("UPDATE jobs SET archived_at = ?, state = 'Finished' WHERE id=?", (time(), identifier))
                db.commit()
            except (OSError, sqlite3.Error):
                db.rollback()
                if staged and stage.exists():
                    row = db.execute("SELECT archived_at FROM jobs WHERE id=?", (identifier,)).fetchone()
                    if row and not row["archived_at"]:
                        restore_archive_inputs(stage, folder)
                raise
            except ArchiveBlocked:
                db.rollback()
                raise
            try:
                shutil.rmtree(stage)
                sync_folder(retired)
                store = ROOT / ".assets"
                if os.path.lexists(store) and cleanup_directory(store):
                    for path, before in files.items():
                        if path.parent.name != "asset-files":
                            continue
                        blob = store / path.name
                        try:
                            info = cleanup_file(blob)
                            if (info and not overlaps(blob)
                                    and (info.st_dev, info.st_ino) == (before.st_dev, before.st_ino)):
                                blob.unlink()
                        except FileNotFoundError:
                            pass
            except OSError:
                # The archive is committed. A restart can clear the retired
                # inputs and ordinary cleanup can reclaim unused cache files.
                return dict(id=identifier, name=name, status="archived", reason="Some retired data is still awaiting cleanup.")
        return dict(id=identifier, name=name, status="archived")
    except ArchiveBlocked as exc:
        return dict(id=identifier, name=name, status=exc.status, reason=str(exc))
    except (OSError, sqlite3.Error, ValueError):
        return dict(id=identifier, name=name, status="unverified",
                    reason="The job or delivery storage could not be verified. No archive was confirmed.")


def archive_finished_jobs(pairing):
    if not ARCHIVE_LOCK.acquire(blocking=False):
        return
    try:
        with database() as db:
            days, since = archive_settings(db)
            cutoff = time() - days * 86400 if days else 0
            if not since or since >= cutoff:
                return
            candidates = [row[0] for row in db.execute("""
                SELECT id FROM jobs WHERE state = 'Finished' AND archived_at IS NULL AND cleanup_finished_at < ?
                ORDER BY cleanup_finished_at
            """, (cutoff,))]
        for identifier in candidates:
            archive_job(identifier, pairing, automated=True)
    finally:
        ARCHIVE_LOCK.release()


class ArchiveRequest:
    def __init__(self):
        self.lock = threading.Lock()
        self.status = None

    def start(self, identifiers, tokens, pairing):
        with self.lock:
            if self.status and self.status["running"]:
                return None
            operation = uuid4().hex
            self.status = dict(id=operation, running=True, jobs=[])
            threading.Thread(target=self.process, args=(operation, identifiers, tokens, pairing), daemon=True).start()
            return dict(self.status)

    def process(self, operation, identifiers, tokens, pairing):
        results = []
        try:
            with ARCHIVE_LOCK:
                for index, identifier in enumerate(identifiers):
                    results.append(archive_job(identifier, pairing, tokens[index] if tokens else None))
        finally:
            with self.lock:
                self.status = dict(id=operation, running=False, jobs=results)


ARCHIVE_REQUEST = ArchiveRequest()


def reassignment_pending(job_id):
    with database() as db:
        return db.execute("SELECT next_worker FROM jobs WHERE id = ?", (job_id,)).fetchone()[0] is not None


def plan_current(job):
    if job["_resize_pending"].is_set():
        return False
    with database() as db:
        row = db.execute("SELECT state, next_worker, batch_size, super_smart FROM jobs WHERE id = ?", (job["id"],)).fetchone()
    if row and (allocation := job.get("_smart_allocation")):
        enabled = bool(row["super_smart"]) and job.get("_analysis_allowed", False)
        if enabled and allocation.costs is None and not job.get("_sampling_wave"):
            with database() as db:
                observations = analysis_measurements(db, job)
            allocation.start_analysis(job_frames(job), observations)
        allocation.set_analysis_active(enabled)
    if row and (row["batch_size"] != job["batch_size"] or job["_capacity_grew"]()):
        job["_resize_pending"].set()
    return row and row["state"] == "Rendering" and row["next_worker"] is None and not job["_resize_pending"].is_set()


class RetryableRenderError(ValueError):
    """The queue can resume after the worker or destination returns."""


class WorkerDisconnected(RetryableRenderError):
    """Retry this lane without interrupting independent peers."""


def issue_frame_grants(folder, frames, remote, planned_frames=None, forecasts=()):
    with database() as db:
        begin_writer(db)
        attempt = queue_storage.issue_frame_grants(db, folder.name, frames, remote, planned_frames)
        db.executemany("INSERT OR IGNORE INTO frame_forecasts VALUES (?, ?, ?)",
                       ((folder.name, frame, seconds) for frame, seconds in forecasts))
    work = folder / f"work-{attempt}"
    work.mkdir()
    return attempt, work


def asset_settings(folder):
    config = folder / "assets.json"
    assets = json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}
    preview = folder / "preview.json"
    if preview.is_file():
        assets["preview"] = preview_render.settings(json.loads(preview.read_text(encoding="utf-8"))["settings"])
    return assets or None


def local_asset_options(folder, assets):
    if not assets:
        return {}
    if "manifest" in assets:
        assets = dict(assets, managed_root=str(folder / "asset-files"))
    return {"assets": assets}


def requires_verified_assets(assets):
    return bool(assets and "manifest" in assets)


def configured_mappings(db):
    return json.loads(db.execute("SELECT asset_mappings FROM render_settings WHERE id = 1").fetchone()[0])


def output_settings(job, folder):
    config = folder / "output.json"
    if job["mode"] == "test":
        return "PNG", ""
    return job["output_format"], json.loads(config.read_text(encoding="utf-8")) if config.is_file() else ""


def job_active(job_id, stopped, shutdown):
    if stopped.is_set() or shutdown.is_set():
        return False
    with database() as db:
        return db.execute("SELECT state FROM jobs WHERE id = ?", (job_id,)).fetchone()["state"] == "Rendering"


def inspect_destinations(blender, scene, frames, output_format, destination, work, active, shutdown):
    if not destination:
        return {}
    with (work.parent / "render.log").open("ab", buffering=0) as log:
        task_args = getattr(renderer, "task_destination_args", None)
        if task_args and len(frames) > 1:
            record = work / "destinations.json"
            command = renderer.inspection_command(blender, scene, task_args(destination, output_format, frames, record))
            if not run_blender(command, log, active, shutdown, frames[0]):
                return {}
            return json.loads(record.read_text(encoding="utf-8"))
        paths = {}
        for frame in frames:
            record = work / f"destination-{frame}.txt"
            args = renderer.destination_args(destination, output_format, frame, record)
            if not run_blender(renderer.inspection_command(blender, scene, args), log, active, shutdown, frame):
                return {}
            paths[str(frame)] = record.read_text(encoding="utf-8")
        return paths


def publish_receipt(job_id, frame, attempt, receipt, blender, active, shutdown, *, recovered=False):
    folder = ROOT / job_id
    work = folder / f"work-{attempt}"
    output_format = receipt["format"]
    extension, _ = FORMATS[output_format]
    output = work / f"frame_{frame:04d}{extension}"
    preview = work / f"frame_{frame:04d}.png"
    pending = folder / f"frame_{frame:04d}.publishing"
    try:
        if pending.is_file():
            record = json.loads(pending.read_text(encoding="utf-8"))
            if "attempt" in record:
                recover_frame_publication(pending, record)
        if frame_complete(folder, frame):
            output.unlink(missing_ok=True)
            return True
        if not active():
            return False
        if recovered and (not output.is_file() or not valid_frame(output, output_format)):
            with database() as db:
                queue_storage.discard_receipt(db, attempt, frame)
            return False
        if output_format != "PNG" and not hasattr(renderer, "thumbnail_command") and not preview.is_file():
            scene = folder / renderer.PROJECT_FILENAME
            with (folder / "render.log").open("ab", buffering=0) as log:
                command = renderer.preview_command(blender, scene, output, preview)
                if not run_blender(command, log, active, shutdown, frame, timeout=120):
                    return False
            if not valid_frame(preview, "PNG"):
                raise ValueError(f"Frame {frame} did not produce a valid preview")
        # The durable receipt owns the bytes. Keep staging off the SQLite writer.
        with database() as db:
            target = Path(receipt["target"]) if receipt["target"] else None
            output_share = folder / "output-share.json"
            if target and output_share.is_file():
                root = Path(json.loads(output_share.read_text(encoding="utf-8")))
                if not root.is_dir() or not target.resolve().is_relative_to(root):
                    raise RetryableRenderError(f"Mount the configured output share on the manager: {root}")
            if target and not target.parent.is_dir():
                prior = db.execute("""
                    SELECT json_extract(receipt, '$.target') AS target FROM frame_grants
                    WHERE job_id = ? AND state = 'Published' AND json_extract(receipt, '$.target') IS NOT NULL
                """, (job_id,))
                if any(Path(row["target"]).parent == target.parent for row in prior):
                    raise RetryableRenderError(f"Waiting for the previous output folder to return: {target.parent}")
            if receipt.get("remote"):
                with (folder / "render.log").open("a", encoding="utf-8") as log:
                    log.write(f"queuetie · frame {frame} · rendered by LAN worker ({receipt['measurement'][0]})\n")
        pending, record = stage_frame_publication(folder, frame, attempt, output, preview,
                                                  target, receipt["measurement"])
        stage = Path(record["stage"])
        destination = Path(record["target"])
        with database() as db:
            begin_writer(db, shutdown)
            grant = queue_storage.frame_grant(db, job_id, frame, attempt)
            state = db.execute("SELECT state FROM jobs WHERE id = ?", (job_id,)).fetchone()["state"]
            if not grant or grant["state"] != "Received" or state != "Rendering" or shutdown.is_set():
                stage.unlink(missing_ok=True)
                pending.with_suffix(".preview").unlink(missing_ok=True)
                pending.unlink(missing_ok=True)
                return False
            if target and output_share.is_file():
                root = Path(json.loads(output_share.read_text(encoding="utf-8")))
                if not root.is_dir() or not destination.resolve().is_relative_to(root):
                    raise RetryableRenderError("Waiting for the configured output share to return")
            if not record["identity"] or file_identity(stage) != record["identity"]:
                raise RetryableRenderError("Staged frame changed before delivery")
            if record.get("replaces") is not None:
                if destination.is_symlink() or file_identity(destination) != record["replaces"]:
                    raise ValueError(f"Output already exists: {destination}. The existing file changed during delivery.")
                stage.replace(destination)
                sync_folder(destination.parent)
            else:
                install_frame_publication(stage, destination)
            finish_frame_publication(db, pending, record)
        pending.unlink(missing_ok=True)
        output.unlink(missing_ok=True)
    except OSError as exc:
        # The verified frame remains in the queue until its publication commits.
        raise RetryableRenderError(f"Frame {frame} could not be delivered. Check the manager’s output share mount and write permissions. {exc}") from exc
    return True


def accept_local_frame(job, frame, attempt, output_format, destination, device, seconds, blender, active, shutdown):
    folder = ROOT / job["id"] / f"work-{attempt}"
    extension, _ = FORMATS[output_format]
    output = folder / f"frame_{frame:04d}{extension}"
    if not output.is_file() or not valid_frame(output, output_format):
        raise ValueError(f"Frame {frame} did not produce valid {output_format} output")
    # Windows FlushFileBuffers requires a writable handle, even for an existing file.
    with output.open("r+b" if os.name == "nt" else "rb") as stream:
        os.fsync(stream.fileno())
    sync_folder(folder)
    receipt = dict(format=output_format, target=destination,
                   measurement=("Manager", job["blender_version"], device or "SCENE", seconds))
    with database() as db:
        begin_writer(db, shutdown)
        if not queue_storage.receive_local_frame(db, attempt, frame, receipt):
            return False
    return publish_receipt(job["id"], frame, attempt, receipt, blender, active, shutdown)


def resume_received_frames(job, blender, stopped, shutdown):
    with database() as db:
        receipts = queue_storage.received_frames(db, job["id"])

    def active():
        return job_active(job["id"], stopped, shutdown)
    for row in receipts:
        publish_receipt(job["id"], row["frame"], row["attempt_id"], json.loads(row["receipt"]),
                        blender, active, shutdown, recovered=True)


class DeviceUnavailable(WorkerDisconnected):
    """Redispatch without exhausting the ordinary render error budget."""


def record_selection(job, report, worker="local", name="Manager"):
    if not report or not job.get("_routing"):
        return
    with database() as db:
        queue_state.device_result(db, job["id"], worker, name, report, job["_routing"]["force"])
    if report.endswith((":failed", ":mismatch")):
        job["_routing"]["excluded"].add(worker)
        job["_routing"]["recheck"][worker] = time() + queue_state.DEVICE_RECHECK_SECONDS
        if worker == "local":
            job["_local_disabled"].set()
        raise DeviceUnavailable(f"{name} could not select the requested Cycles device.")


def run_local_render(job, work, *args, **kwargs):
    try:
        result = run_blender(*args, **kwargs)
    except DeviceUnavailable:
        raise
    except ValueError:
        report = cycles_report(work, failed=True)
        if report.endswith((":failed", ":mismatch")):
            record_selection(job, report)
        raise
    if result:
        record_selection(job, cycles_report(work))
    return result


def process_frames(job, take_frame, blender, device, stopped, shutdown, broker=None):
    job_id = job["id"]
    folder = ROOT / job_id
    scene = folder / renderer.PROJECT_FILENAME
    assets = asset_settings(folder)
    asset_options = local_asset_options(folder, assets)
    output_format, destination = output_settings(job, folder)
    extension, _ = FORMATS[output_format]
    target = job["worker_target"]

    def active():
        return job_active(job_id, stopped, shutdown)

    while active() and plan_current(job):
        try:
            frame = take_frame()
        except Empty:
            return
        if frame_complete(folder, frame):
            continue
        remote = bool(broker and compatible_workers(broker, job["blender_version"], output_format, target,
                                                     assets=assets))
        started = monotonic()
        if remote:
            attempt, work = issue_frame_grants(folder, [frame], remote=True)
            paths = inspect_destinations(blender, scene, [frame], output_format, destination, work, active, shutdown)
            if not active():
                return
            assignment = broker.render(scene, work / f"frame_{frame:04d}{extension}", frame, job["mode"], active,
                                       job["blender_version"], output_format, target, assets, token=attempt,
                                       destinations=paths, routing=job.get("_routing"))
            if not active():
                return
            record_selection(job, assignment.device_report, assignment.worker, assignment.worker_name)
            if assignment.done:
                receipt = assignment.receipt(frame)
                if publish_receipt(job_id, frame, attempt, receipt, blender, active, shutdown):
                    shutil.rmtree(work, ignore_errors=True)
                if (job.get("_routing") or {}).get("force"):
                    return
                continue
            if assignment.reported_error:
                raise ValueError(f"{assignment.worker_name} reported a renderer error on frame {frame} "
                                 f"(device {assignment.worker_device}). See that worker’s render log.")
        if target not in ("", "local") or not job["_allow_local"]:
            raise WorkerDisconnected("The assigned worker disconnected. Waiting to retry the missing frames.")
        with LOCAL_RENDER, (folder / "render.log").open("ab", buffering=0) as log:
            if job["_local_disabled"].is_set() or not job["_local_available"]():
                job["_local_disabled"].set()
                return
            attempt, work = issue_frame_grants(folder, [frame], remote=False)
            path_record = work / "destination.txt"
            args = renderer.destination_args(destination, output_format, frame, path_record) if destination else []
            log.write(f"queuetie · frame {frame} · local Cycles device request: {device or 'scene default'}\n".encode())
            command = render_args(blender, scene, work, frame, job["mode"], device, args, output_format, **asset_options)
            if not run_local_render(job, work, command, log, active, shutdown, frame):
                return
        target_path = path_record.read_text(encoding="utf-8") if destination else None
        if accept_local_frame(job, frame, attempt, output_format, target_path, device,
                              monotonic() - started, blender, active, shutdown):
            shutil.rmtree(work, ignore_errors=True)
        if (job.get("_routing") or {}).get("force"):
            return


def process_local_task(job, frames, blender, device, stopped, shutdown):
    job_id = job["id"]
    folder = ROOT / job_id
    scene = folder / renderer.PROJECT_FILENAME
    assets = asset_settings(folder)
    asset_options = local_asset_options(folder, assets)
    output_format, destination = output_settings(job, folder)
    batch = unrendered_frames(job, frames)
    if not batch:
        return
    next_index = 0
    yield_batch = False

    def active():
        return (not yield_batch and job_active(job_id, stopped, shutdown)
                and not (next_index and reassignment_pending(job_id)))

    if not active() or reassignment_pending(job_id):
        return
    if job["_local_disabled"].is_set() or not job["_local_available"]():
        job["_local_disabled"].set()
        return
    allocation = job.get("_smart_allocation")
    forecasts = allocation.forecasts(None, batch) if allocation else ()
    attempt, work = issue_frame_grants(folder, batch, remote=False, planned_frames=frames, forecasts=forecasts)
    command = batch_args(blender, scene, work, batch, output_format, device, destination, job["mode"] == "test",
                         preview=not hasattr(renderer, "thumbnail_command"), **asset_options)

    def publish_ready():
        nonlocal next_index, yield_batch
        while next_index < len(batch) and active():
            frame = batch[next_index]
            progress = read_progress(work, frame)
            if progress is None:
                return
            report = cycles_report(work)
            if report.endswith((":failed", ":mismatch")) or next_index == 0:
                record_selection(job, report)
            target = progress.destination if destination else None
            publishing = monotonic()
            if not accept_local_frame(job, frame, attempt, output_format, target, device,
                                      progress.seconds, blender, active, shutdown):
                return
            next_index += 1
            if allocation := job.get("_smart_allocation"):
                allocation.frame_finished(None, progress.seconds, monotonic(), monotonic() - publishing, frame=frame)
            yield_batch = next_index < len(batch) and not plan_current(job)

    with (folder / "render.log").open("ab", buffering=0) as log:
        log.write(f"queuetie · local batch of {len(batch)} frames · {renderer.DISPLAY_NAME} device: {device or 'scene default'}\n".encode())
        if not run_local_render(job, work, command, log, active, shutdown, batch[0], progress=publish_ready):
            return
    if next_index == len(batch):
        shutil.rmtree(work, ignore_errors=True)
    elif active():
        raise ValueError(f"{renderer.DISPLAY_NAME} did not finish frame {batch[next_index]}")


def process_remote_task(job, frames, blender, device, stopped, shutdown, broker, worker_id=None):
    job_id = job["id"]
    folder = ROOT / job_id
    scene = folder / renderer.PROJECT_FILENAME
    output_format, destination = output_settings(job, folder)
    target = worker_id if worker_id is not None else job["worker_target"]
    assets = asset_settings(folder)
    batch = unrendered_frames(job, frames)
    if not batch:
        return
    yield_batch = accepted = False

    def active():
        return (not yield_batch and job_active(job_id, stopped, shutdown)
                and not (accepted and reassignment_pending(job_id)))

    if not active() or reassignment_pending(job_id):
        return
    allocation = job.get("_smart_allocation")
    forecasts = allocation.forecasts(worker_id, batch) if allocation else ()
    attempt, work = issue_frame_grants(folder, batch, remote=True, planned_frames=frames, forecasts=forecasts)
    paths = inspect_destinations(blender, scene, batch, output_format, destination, work, active, shutdown)
    if not active():
        return

    def accept(frame, assignment, seconds):
        nonlocal yield_batch, accepted
        if not accepted:
            record_selection(job, assignment.device_report, assignment.worker, assignment.worker_name)
        publishing = monotonic()
        accepted = publish_receipt(job_id, frame, attempt, assignment.receipt(frame, seconds), blender, active, shutdown)
        if accepted and (allocation := job.get("_smart_allocation")):
            allocation.frame_finished(worker_id, seconds, monotonic(), monotonic() - publishing, frame=frame)
        yield_batch = accepted and not plan_current(job)

    assignment = broker.render_batch(scene, work, batch, job["mode"], active, accept, job["blender_version"],
                                     output_format, job["worker_target"], assets, token=attempt, destinations=paths,
                                     preferred_worker=worker_id, routing=job.get("_routing"))
    if not active() or reassignment_pending(job_id):
        return
    record_selection(job, assignment.device_report, assignment.worker, assignment.worker_name)
    if not unrendered_frames(job, batch):
        shutil.rmtree(work, ignore_errors=True)
        return
    if assignment.reported_error:
        raise ValueError(f"{assignment.worker_name} reported a batch renderer error "
                         f"(device {assignment.worker_device}). See that worker’s render log.")
    if not target and job["_allow_local"] and not job.get("_smart_allocation"):
        with LOCAL_RENDER:
            process_local_task(job, frames, blender, device, stopped, shutdown)
    else:
        raise WorkerDisconnected("The assigned worker disconnected. Waiting to retry the missing batch frames.")


def smart_seconds(job, executors, *, known_only=False):
    with database() as db:
        profiles = db.execute("""
            SELECT worker, device, job_id, seconds FROM frame_measurements
            WHERE version = ? AND seconds > 0 AND job_id IN (SELECT id FROM jobs WHERE mode = ?)
            ORDER BY (job_id = ?) DESC, rowid DESC LIMIT 2000
        """, (job["blender_version"], job["mode"], job["id"])).fetchall()
    speeds = []
    for _, name, device in executors:
        history = [row["seconds"] for row in profiles if row["worker"] == name and row["device"] == device]
        current = [row["seconds"] for row in profiles
                   if row["worker"] == name and row["device"] == device and row["job_id"] == job["id"]]
        samples = sorted(current[:5] or history[:40])
        speeds.append(1 / max(.01, samples[len(samples) // 2]) if samples else None)
    known = sorted(speed for speed in speeds if speed is not None)
    neutral = known[len(known) // 2] if known else 1
    return {entry[0]: 1 / (speed if speed is not None else neutral)
            for entry, speed in zip(executors, speeds) if speed is not None or not known_only}


def super_smart_enabled(job):
    return job["batch_size"] == -1 and bool(job["super_smart"])


def analysis_measurements(db, job):
    return {row["frame"]: (row["worker"], row["device"], row["seconds"]) for row in db.execute("""
        SELECT frame, worker, device, seconds FROM frame_measurements
        WHERE job_id = ? AND seconds > 0
        AND version = COALESCE(NULLIF(?, ''), (
            SELECT version FROM frame_measurements
            WHERE job_id = ? AND seconds > 0 ORDER BY rowid DESC LIMIT 1
        ))
    """, (job["id"], job["blender_version"], job["id"]))}



def alternating_work(frames, observations, step):
    """Require both phases on multiple workers before attributing variation to position."""
    groups = {}
    for frame, (name, device, seconds) in observations.items():
        phases = groups.setdefault((name, device), ([], []))
        phases[((frame - frames[0]) // step) % 2].append(seconds)
    levels = {}
    for worker, phases in groups.items():
        if min(map(len, phases)) < 2:
            continue
        low, high = map(median, phases)
        if any(sum(.8 <= value / center <= 1.25 for value in group) < .8 * len(group)
               for group, center in zip(phases, (low, high))):
            return {}
        levels[worker] = low, high
    if len(levels) < 2:
        return {}
    ratios = [a / b for a, b in levels.values()]
    if max(ratios) > min(ratios) * 1.25 or .67 < median(ratios) < 1.5:
        return {}
    return levels


class FrameCosts:
    """Relative steady rendering work and evidence by frame position."""

    def __init__(self, frames, observations, history=None):
        self.frames = frames
        self.observations = observations.copy()
        self.workers = {frame: value[:2] for frame, value in observations.items()}
        self.step = frames[1] - frames[0] if len(frames) > 1 else 1
        self.speeds = {}
        self.reliable = set()
        history = history or {}
        ratios = {}
        for frame, (worker, device, seconds) in observations.items():
            neighbor = observations.get(frame + self.step)
            if neighbor is None:
                continue
            other, other_device, elapsed = neighbor
            a, b = (worker, device), (other, other_device)
            if a == b:
                continue
            pair = tuple(sorted((a, b)))
            ratios.setdefault(pair, []).append(elapsed / seconds if a == pair[0] else seconds / elapsed)
        workers = {sample[:2] for sample in observations.values()} | history.keys()
        if workers:
            edges = {}
            for (a, b), values in ratios.items():
                ratio = median(values)
                agreeing = [value for value in values if .8 <= value / ratio <= 1.25]
                if len(agreeing) >= 3 and len(agreeing) * 2 > len(values):
                    ratio = median(agreeing)
                    edges.setdefault(a, []).append((b, 1 / ratio))
                    edges.setdefault(b, []).append((a, ratio))
            reference = min(workers, key=lambda worker: (-len(edges.get(worker, ())), worker))
            self.speeds[reference] = 1.0
            pending = [reference]
            while pending:
                worker = pending.pop()
                for other, ratio in edges.get(worker, ()):
                    if other not in self.speeds:
                        self.speeds[other] = self.speeds[worker] * ratio
                        self.reliable.update((worker, other))
                        pending.append(other)
            historical_reference = history.get(reference)
            if historical_reference:
                for worker, seconds in history.items():
                    ratio = historical_reference / seconds
                    self.speeds.setdefault(worker, min(2, max(.5, ratio)) ** .5)
        phases = alternating_work(frames, observations, self.step)
        self.phase_work = None
        if phases:
            # Adjacent comparisons cross phases. Compare like positions instead.
            self.reliable.clear()
            self.phase_work = phases[min(phases)]
            self.speeds = {key: sum(self.phase_work) / sum(values) for key, values in phases.items()}
        self.calibrated = set(phases) or self.reliable
        self.points = {frame: seconds * self.speeds.get((worker, device), 1)
                       for frame, (worker, device, seconds) in observations.items()}
        self.positions = sorted(self.points)
        self.baseline = median(self.points.values()) if self.points else 1

        if phases:
            self.baseline = sum(self.phase_work) / 2
            self.pattern = "alternating"
        elif not self.reliable:
            self.pattern = "uncertain"
        elif max(self.points.values()) <= 1.10 * min(self.points.values()):
            self.pattern = "uniform"
        else:
            self.pattern = "variable"

    def estimate(self, frame):
        if frame in self.points:
            return self.points[frame], "measured", 1.0
        if self.phase_work:
            return self.phase_work[((frame - self.frames[0]) // self.step) % 2], "estimated", .8
        if not self.positions:
            return self.baseline, "unknown", 0.0
        index = bisect_left(self.positions, frame)
        neighbors = self.positions[max(0, index - 1):index + 1]
        nearest = min(neighbors, key=lambda anchor: abs(anchor - frame))
        distance = abs(nearest - frame) / self.step
        confidence = 1 / (1 + distance / 16)
        if confidence < .10:
            return self.baseline, "unknown", 0.0
        value = self.points[nearest]
        if len(neighbors) == 2:
            left, right = (self.points[neighbor] for neighbor in neighbors)
            if max(left, right) <= min(left, right) * 1.25:
                value = (left + right) / 2
                confidence = max(confidence, 1 / (1 + (neighbors[1] - neighbors[0]) / (self.step * 64)))
                return value, "estimated", confidence
        return self.baseline + (value - self.baseline) * confidence, "estimated", confidence

    def observe(self, frame, worker, seconds):
        if seconds > 0:
            if frame not in self.points:
                insort(self.positions, frame)
            self.points[frame] = seconds * self.speeds.get(worker, 1)
            self.workers[frame] = worker
            self.observations[frame] = (*worker, seconds)
        return sum(1 for neighbor in (frame - self.step, frame + self.step)
                   if neighbor in self.workers and self.workers[neighbor] != worker)


def super_smart_sample_plan(job, missing, retained, lanes):
    """Persist a single initial wave. Later production frames supply further evidence."""
    if not super_smart_enabled(job) or job["mode"] != "full" or not INDEPENDENT_FRAMES or lanes < 2:
        return None
    frames = job_frames(job)
    if len(frames) <= 10:
        return None
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        stored = db.execute("SELECT sample_plan FROM jobs WHERE id=?", (job["id"],)).fetchone()
        if stored["sample_plan"] is not None:
            return tuple(json.loads(stored["sample_plan"]))
        observations = {row[0] for row in db.execute(
            "SELECT frame FROM frame_measurements WHERE job_id=?", (job["id"],))}
        protected = {row[0] for row in db.execute("""
            SELECT grant.frame FROM frame_grants AS grant
            JOIN attempts AS attempt ON attempt.id = grant.attempt_id
            WHERE grant.job_id=? AND (grant.state IN ('Received','Published')
                OR (grant.state IN ('Offered','Local','Leased') AND attempt.state='Running'))
        """, (job["id"],))}
        used = observations.intersection(sampling_frames(job, retained))
        available = [frame for frame in missing if frame not in protected and frame not in observations]
        count = len(frames) - len(retained)
        budget = min(len(available) + len(used), 24, max(4, ceil(count * .02)))
        samples = []
        # An already-running job can gather calibration evidence in the next production allocation.
        if len(available) == count and not observations and budget >= lanes:
            # With a small budget, reserve enough slots for several comparable pairs.
            initial = min(8, max(4, (budget + 1) // 2))
            last = len(available) - 1
            base = [round(last * part / 3) for part in range(4)]
            indices = base.copy()
            if initial > 4:
                insort(indices, last // 2)
            while len(indices) < initial:
                left, right = max(zip(indices, indices[1:]), key=lambda gap: gap[1] - gap[0])
                insort(indices, (left + right) // 2)
            picks = set(indices)
            # Compare the same baseline regions even when the budget leaves room for more anchors.
            for number, index in enumerate((base + [index for index in indices if index not in base])[:budget - initial]):
                # Balance even and odd positions independently of worker order.
                left_neighbor = (index == last or
                                 (number == 1 and index % 2 == 1) or
                                 (number == 2 and index % 2 == last % 2))
                picks.add(index - 1 if left_neighbor else index + 1)
            samples = [available[index] for index in sorted(picks)]
        db.execute("UPDATE jobs SET sample_plan=?, sample_budget=? WHERE id=?",
                   (json.dumps(samples), budget, job["id"]))
        return tuple(samples)


def complexity_batches(costs, missing, executors, regular, setups, delivery=None):
    """Compare a cost-aware assignment against Smart using the same evidence."""
    identities = {identity: (name, device) for identity, name, device in executors}
    if not all(worker in costs.reliable for worker in identities.values()):
        return regular
    speeds = {identity: costs.speeds[worker] for identity, worker in identities.items()}
    work = {frame: costs.estimate(frame)[0] for frame in missing}
    if max(work.values()) <= 1.10 * min(work.values()):
        return regular

    delivery = delivery or {}

    def duration(key, work, count):
        return work / speeds[key] + count * delivery.get(key, 0)

    def finish(plan):
        return max(setups.get(identity, 0) + duration(identity, sum(work[f] for f in frames), len(frames))
                   for identity, frames in plan)

    prefix = [0]
    for frame in missing:
        prefix.append(prefix[-1] + work[frame])
    average = prefix[-1] / len(missing)
    profiles = [(duration(identity, average, 1), setups.get(identity, 0)) for identity in speeds]
    contiguous = []
    offset = target = 0
    for index, (identity, count) in enumerate(zip(speeds, smart_shares(profiles, len(missing)))):
        target += count * average
        limit = len(missing) - (len(speeds) - index - 1)
        end = min(limit, max(offset + 1, bisect_left(prefix, target)))
        contiguous.append((identity, missing[offset:end]))
        offset = end
    # Floating-point accumulation can land just below the final prefix.
    identity, frames = contiguous[-1]
    contiguous[-1] = identity, [*frames, *missing[offset:]]
    # Limit chunk size so one remaining run cannot strand otherwise idle lanes.
    size = max(1, ceil(len(missing) / (len(executors) * 24)))
    runs = []
    for frame in missing:
        if not runs or len(runs[-1]) >= size or frame - runs[-1][-1] != costs.step:
            runs.append([])
        runs[-1].append(frame)
    loads = {identity: setups.get(identity, 0) for identity in identities}
    assigned = {identity: [] for identity in identities}
    weighted = [(sum(work[frame] for frame in run), run) for run in runs]
    for total, run in sorted(weighted, key=lambda pair: -pair[0]):
        lane = min(loads, key=lambda identity: loads[identity] + duration(identity, total, len(run)))
        assigned[lane].extend(run)
        loads[lane] += duration(lane, total, len(run))
    candidates = [contiguous]
    if all(assigned.values()):
        candidates.append([(identity, sorted(frames)) for identity, frames in assigned.items()])
    best = min(candidates, key=finish)
    return best if finish(best) < finish(regular) * .95 else regular



def calibration_batches(costs, batches, missing, executors, budget):
    """Assign informative neighbors across workers in normal production launches."""
    batches = [(identity, list(frames)) for identity, frames in batches]
    available = set(missing)
    held = {frame: index for index, (_, frames) in enumerate(batches) for frame in frames}
    early = [set() for _ in batches]
    identities = {identity: (name, device) for identity, name, device in executors}
    observed = [frame for frame in costs.positions if frame not in available]
    gaps = {frame: min(frame - observed[index - 1] if index else float("inf"),
                       observed[index + 1] - frame if index + 1 < len(observed) else float("inf"))
            for index, frame in enumerate(observed)}
    changes = {}
    for previous, following in zip(observed, observed[1:]):
        change = abs(costs.points[following] - costs.points[previous]) / costs.baseline
        changes[previous] = max(changes.get(previous, 0), change)
        changes[following] = max(changes.get(following, 0), change)
    anchors = sorted(observed, key=lambda frame: (-min(4, changes.get(frame, 0)), -gaps[frame], frame))
    for anchor in anchors:
        if budget <= 0:
            break
        pair = next((frame for frame in (anchor + costs.step, anchor - costs.step)
                     if frame in available), None)
        if pair is None:
            continue
        owner = costs.workers[anchor]
        source = held[pair]
        choices = [index for index, (identity, _) in enumerate(batches) if identities[identity] != owner]
        if not choices:
            continue
        target = min(choices, key=lambda index: (len(early[index]), index != source))
        if target != source:
            replacement = next((frame for frame in batches[target][1] if frame not in early[target]), None)
            if replacement is None:
                continue
            batches[source][1].remove(pair)
            batches[target][1].remove(replacement)
            batches[source][1].append(replacement)
            held[replacement] = source
        else:
            batches[source][1].remove(pair)
        early[target].add(pair)
        available.remove(pair)
        budget -= 1
    plan = [(identity, sorted(early[index].union(frames)))
            for index, (identity, frames) in enumerate(batches)]
    return plan, sorted(set().union(*early))


def grouped_sample_batches(frames, executors, step):
    lanes = [[] for _ in executors]
    index = pairs = 0
    while index < len(frames):
        frame = frames[index]
        if len(lanes) > 1 and index + 1 < len(frames) and frames[index + 1] == frame + step:
            peer = 1 + pairs % (len(lanes) - 1)
            first, second = (peer, 0) if pairs // (len(lanes) - 1) % 2 else (0, peer)
            lanes[first].append(frame)
            lanes[second].append(frames[index + 1])
            index += 2
            pairs += 1
        else:
            lane = min(lanes, key=len)
            lane.append(frame)
            index += 1
    return [(executor[0], frames) for executor, frames in zip(executors, lanes) if frames]


def prepare_complexity_batches(job, missing, executors, regular):
    if job["_sampling_wave"]:
        # Requests still use the same increasing-frame worker protocol.
        return None, grouped_sample_batches(missing, executors, job["frame_step"])
    with database() as db:
        settings = db.execute("""SELECT sample_plan, sample_budget, calibration_frames
                               FROM jobs WHERE id=?""", (job["id"],)).fetchone()
        observations = analysis_measurements(db, job)
        historical = {}
        for _, name, device in executors:
            recent = db.execute("""
                SELECT seconds FROM (
                    SELECT * FROM frame_measurements ORDER BY rowid DESC LIMIT 2000
                ) WHERE worker=? AND device=? AND version=? AND seconds>0
                AND job_id IN (SELECT id FROM jobs WHERE mode=? AND id!=?) LIMIT 20
            """, (name, device, job["blender_version"], job["mode"], job["id"])).fetchall()
            if len(recent) >= 5:
                historical[(name, device)] = median(row[0] for row in recent)
        costs = FrameCosts(job_frames(job), observations, historical)
        setups = {identity: profile[1] for identity, profile in job.get("_smart_handoff_profiles", {}).items()}
        if (costs.phase_work and not job.get("_smart_handoff_profiles")
                and all((name, device) in costs.calibrated for _, name, device in executors)):
            # Each contiguous run contains both phases. Charge the cycle mean even
            # when the last few samples happen to favor one phase.
            profiles = {key: (costs.baseline / costs.speeds[name, device], setups.get(key, 0))
                        for key, name, device in executors}
            batches = list(smart_batches(job, missing, executors, profiles))
        else:
            batches = complexity_batches(costs, missing, executors, regular, setups,
                                         job.get("_smart_publication"))
        if observations and settings["calibration_frames"] is None:
            initial = set(json.loads(settings["sample_plan"]))
            initial.update(observations.keys() & set(sampling_frames(job, {})))
            budget = max(0, settings["sample_budget"] - len(initial))
            batches, calibration = calibration_batches(costs, batches, missing, executors, budget)
            db.execute("UPDATE jobs SET calibration_frames=? WHERE id=?", (json.dumps(calibration), job["id"]))
    return costs, batches


def smart_shares(profiles, total):
    """Minimize the predicted finish time with at least one frame per lane."""
    low = 0
    high = max(setup + seconds * total for seconds, setup in profiles)
    for _ in range(48):
        finish = (low + high) / 2
        if sum(max(1, (finish - setup) / seconds) for seconds, setup in profiles) > total:
            high = finish
        else:
            low = finish
    capacities = [max(1, (low - setup) / seconds) for seconds, setup in profiles]
    extra = total - len(profiles)
    capacity = sum(capacities) - len(profiles)
    assigned = 0
    cumulative = 0
    for index, value in enumerate(capacities, 1):
        cumulative += value - 1
        end = total if index == len(profiles) else index + round(extra * cumulative / capacity) if capacity else index
        yield end - assigned
        assigned = end


def smart_batches(job, missing, executors, handoff=None):
    executors = executors[:len(missing)]
    if not executors:
        return
    if len(executors) == 1:
        yield executors[0][0], missing
        return
    seconds = smart_seconds(job, executors)
    if handoff:
        profiles = [handoff.get(identity, (seconds[identity], 0)) for identity, _, _ in executors]
        sizes = smart_shares(profiles, len(missing))
    else:
        weights = [1 / seconds[identity] for identity, _, _ in executors]
        total_weight = sum(weights)
        ends = [0]
        cumulative = 0
        for index, weight in enumerate(weights, 1):
            cumulative += weight
            ends.append(index + round((len(missing) - len(weights)) * cumulative / total_weight))
        sizes = (end - start for start, end in zip(ends, ends[1:]))
    offset = 0
    for (identity, _, _), size in zip(executors, sizes):
        yield identity, missing[offset:offset + size]
        offset += size


class SmartAllocation:
    """Track remaining frames and recent speeds for an active allocation."""

    def __init__(self, batches, started, fallback=None, previous=None, trace=None, *, costs=None, executors=()):
        self.remaining = {identity: len(frames) for identity, frames in batches}
        self.samples = {identity: [] for identity in self.remaining}
        self.fallback = fallback or {}
        self.helper = ()
        self.started = started
        self.reload_seconds = {}
        self.previous = previous or {}
        self.trace = trace
        self.last_decision = {}
        self.initial = sum(self.remaining.values())
        self.planned = None
        self.first_elapsed = {}
        self.last_acceptance = {}
        self.delivery = {identity: [] for identity in self.remaining}
        self.wave_observations = {}
        self.wave_publication = {}
        self.lost = set()
        self.costs = None
        self.analysis_active = False
        self.executors = {identity: (name, device) for identity, name, device in executors}
        self.owners = {frame: identity for identity, frames in batches for frame in frames} if executors else {}
        self.work = {}
        self.remaining_work = {}
        self.new_calibration_pairs = 0
        self.lock = threading.Lock()
        if costs is not None:
            self._install_costs(costs)

    def _install_costs(self, costs):
        self.costs = costs
        self.work = {frame: costs.estimate(frame)[0] for frame in self.owners}
        self.remaining_work = dict.fromkeys(self.remaining, 0.0)
        for frame, identity in self.owners.items():
            self.remaining_work[identity] += self.work[frame]
        self.analysis_active = True

    def start_analysis(self, frames, observations):
        with self.lock:
            if self.costs is None:
                self._install_costs(FrameCosts(frames, observations))
                for samples in self.samples.values():
                    samples.clear()

    def forecasts(self, identity, frames):
        with self.lock:
            if not self.costs or not self.analysis_active:
                return ()
            speed = self.costs.speeds.get(self.executors[identity], 1)
            estimates = [(frame, self.costs.estimate(frame)) for frame in frames]
            return [(frame, estimate[0] / speed) for frame, estimate in estimates if estimate[1] != "unknown"]

    def frame_finished(self, identity, seconds, now, publication=None, *, frame=None):
        with self.lock:
            self.remaining[identity] -= 1
            self.owners.pop(frame, None)
            if self.costs and frame in self.work:
                self.remaining_work[identity] -= self.work.pop(frame)
            last = self.last_acceptance.get(identity)
            self.last_acceptance[identity] = now
            if seconds > 0 and frame is not None and identity in self.executors:
                if last is not None:
                    delays = self.delivery[identity]
                    delays.append(max(0, now - last - seconds))
                    del delays[:-5]
                if self.costs is None and len(self.wave_observations) < 24:
                    self.wave_observations[frame] = (*self.executors[identity], seconds)
                    if publication is not None:
                        self.wave_publication.setdefault(identity, []).append(publication)
            if identity not in self.first_elapsed:
                elapsed = self.first_elapsed[identity] = max(.01, now - self.started)
                if self.trace:
                    self.trace("first", lane=list(self.remaining).index(identity), elapsed=elapsed,
                               render=seconds or None, publication=publication)
                # First acceptance includes setup, transport and publication.
                if seconds > 0:
                    overhead = max(0, elapsed - seconds)
                    self.reload_seconds[identity] = max(overhead, self.previous.get(identity, (0, 0))[1] * .75)
            if not seconds > 0:
                return
            samples = self.samples[identity]
            if self.costs and frame is not None:
                expected, _, confidence = self.costs.estimate(frame)
                worker = self.executors[identity]
                pairs = self.costs.observe(frame, worker, seconds)
                if self.analysis_active and worker in self.costs.calibrated and confidence >= .35:
                    seconds *= self.costs.baseline / expected
                # Recheck phase stability even inside a single uninterrupted lane.
                completed = self.initial - sum(self.remaining.values())
                refresh = completed >= 8 and completed & (completed - 1) == 0
                if self.analysis_active and (pairs or refresh):
                    previous_pairs = self.new_calibration_pairs
                    self.new_calibration_pairs += pairs
                    if refresh or previous_pairs // 3 < min(24, self.new_calibration_pairs) // 3:
                        updated = FrameCosts(self.costs.frames, self.costs.observations)
                        if (updated.pattern != self.costs.pattern or updated.calibrated != self.costs.calibrated or
                                any(not .8 <= updated.speeds[key] / self.costs.speeds[key] <= 1.25
                                    for key in updated.calibrated & self.costs.calibrated)):
                            self._install_costs(updated)
                            for window in self.samples.values():
                                window.clear()
                            return
                # Refresh a bounded neighborhood and keep rolling lane totals.
                step = self.costs.step
                unchanged = (self.costs.phase_work or
                             (self.costs.pattern == "uniform" and self.costs.points.get(frame) == self.costs.baseline))
                for candidate in (() if unchanged else range(frame - 16 * step, frame + 17 * step, step)):
                    if candidate not in self.owners:
                        continue
                    previous = self.work[candidate]
                    cost = self.costs.estimate(candidate)[0]
                    self.work[candidate] = cost
                    self.remaining_work[self.owners[candidate]] += cost - previous
            calibrated = self.analysis_active and self.executors.get(identity) in self.costs.calibrated
            samples.append(seconds if calibrated else max(.01, seconds))
            if len(samples) == 3 and identity in self.reload_seconds:
                # Blender can initialize kernels inside the first timed render.
                # Estimate that excess once, before the sliding window advances.
                excess = self.first_elapsed[identity] - median(samples)
                self.reload_seconds[identity] = max(self.reload_seconds[identity], excess)
            del samples[:-5]

    def delivery_seconds(self, identity):
        # Exclude first-frame scene setup. Limit the effect of delayed uploads.
        delays = self.delivery[identity]
        return median(delays) if len(delays) >= 2 else 0

    def sample_profiles(self, frames):
        """Estimate steady throughput separately from first-frame setup."""
        costs = FrameCosts(frames, self.wave_observations)
        profiles = {}
        for identity, samples in self.samples.items():
            if not samples:
                continue
            worker = self.executors[identity]
            seconds = median(samples)
            if costs.pattern in ("uniform", "alternating") and worker in costs.calibrated:
                mean = costs.baseline / costs.speeds[worker]
                seconds = mean + min(mean, self.delivery_seconds(identity))
            profiles[identity] = seconds, self.reload_seconds.get(identity, 0)
        return profiles

    def predicted_tail(self, remaining):
        with self.lock:
            if not self.analysis_active or self.lost or sum(self.remaining.values()) != remaining:
                return None
            finish = 0
            for key, count in self.remaining.items():
                if not count:
                    continue
                worker = self.executors[key]
                if worker not in self.costs.calibrated:
                    return None
                duration = self.remaining_work[key] / self.costs.speeds[worker]
                finish = max(finish, duration + count * self.delivery_seconds(key))
            return finish

    def remaining_count(self):
        with self.lock:
            return sum(self.remaining.values())

    def worker_lost(self, identity):
        with self.lock:
            self.lost.add(identity)

    def needs_loss_replan(self, available):
        with self.lock:
            lost = sum(self.remaining[identity] for identity in self.lost)
            healthy = sum(self.remaining[identity] for identity in available
                          if identity in self.remaining and identity not in self.lost)
            # Finish a short healthy tail in place. Otherwise return the lost
            # range to the queue at the surviving lanes' next safe boundary.
            return lost > 0 and healthy > max(2, lost // 4)

    def _compare(self, reason, active, newcomers=(), history=None):
        """Called under lock. Compare wall times using the same split as dispatch."""
        total = sum(self.remaining[k] for k in active)
        if not active or total <= len(active) + len(newcomers):
            return False
        profiles = {}
        for k in active:
            samples = self.samples[k]
            if k not in self.first_elapsed:
                return False
            seconds = median(samples) if samples else self.fallback.get(k, self.first_elapsed[k])
            profiles[k] = (seconds, self.reload_seconds.get(k, self.first_elapsed[k] / 2))
        current = max(self._equivalent_frames(k) * profiles[k][0] for k in active)
        slow = max(t for t, _ in profiles.values())
        startup = max(cost for _, cost in profiles.values())
        for k in newcomers:
            estimate = (history or {}).get(k) or slow * 1.5
            profiles[k] = self.previous.get(k, (estimate, max(startup, slow)))
        weight = sum(self._equivalent_frames(k) for k in active) / total
        shares = list(smart_shares([(seconds * weight, setup) for seconds, setup in profiles.values()], total))
        finish = max(cost + n * t * weight for (t, cost), n in zip(profiles.values(), shares))
        # Demand a larger margin for interrupting two busy machines. Check
        # adjacent samples too so a brief spike cannot dominate a short window.
        margin = max(startup, current * .20) if reason == "speed" else current * .10
        worthwhile = current - finish > margin
        if reason == "speed" and worthwhile:
            # Each recent observation must support the same proposed split.
            for index in (-3, -2, -1):
                rates = [self.samples[k][index] for k in active]
                before = max(self._equivalent_frames(k) * t for k, t in zip(active, rates))
                after = max(profiles[k][1] + n * t * weight for k, n, t in zip(active, shares, rates))
                if before - after <= max(startup, before * .20):
                    worthwhile = False
                    break
        if self.trace and self.last_decision.get(reason) != worthwhile:
            self.trace(reason, change=worthwhile, keep=current, predicted=finish, margin=margin,
                       startup=[cost for _, cost in profiles.values()], remaining=total)
            self.last_decision[reason] = worthwhile
        if worthwhile:
            self.planned = profiles
        return worthwhile

    def _equivalent_frames(self, identity):
        if self.costs and self.analysis_active and self.executors.get(identity) in self.costs.calibrated:
            return max(0, self.remaining_work[identity] / self.costs.baseline)
        return self.remaining[identity]

    def set_analysis_active(self, enabled):
        with self.lock:
            if self.costs and self.analysis_active != enabled:
                self.analysis_active = enabled
                for samples in self.samples.values():
                    samples.clear()

    def should_add_workers(self, count, history=None):
        with self.lock:
            active = [k for k, n in self.remaining.items() if n and k not in self.lost]
            newcomers = [object() for _ in range(count)] if isinstance(count, int) else count
            return self._compare("arrival", active, newcomers, history)

    def reserve_helper(self, helper=()):
        with self.lock:
            self.helper = helper

    def pending_helper(self):
        with self.lock:
            return self.helper

    def handoff_offer(self, available, free):
        with self.lock:
            active = [identity for identity, count in self.remaining.items()
                      if count > 0 and identity not in self.lost]
            if not active or not set(active).issubset(available):
                return None
            total = sum(self.remaining[identity] for identity in active)
            if total <= len(active):
                return None
            measured = sorted(sample for samples in self.samples.values() for sample in samples)
            neutral = measured[len(measured) // 2] if measured else self.fallback.get(active[0], 1)
            reload = max(self.reload_seconds.values(), default=0)

            def profile(identity):
                samples = sorted(self.samples.get(identity, ()))
                seconds = samples[len(samples) // 2] if samples else self.fallback.get(identity, neutral)
                return seconds, self.reload_seconds.get(identity, reload)

            current = max(self._equivalent_frames(identity) * profile(identity)[0] for identity in active)
            weight = sum(self._equivalent_frames(identity) for identity in active) / total
            best = None
            helpers = list(self.remaining)
            # The manager may have been running a different job at dispatch.
            if None not in self.remaining:
                helpers.append(None)
            for helper in helpers:
                if helper not in free or self.remaining.get(helper, 0) or helper in self.lost:
                    continue
                lanes = active + [helper]
                profiles = [profile(identity) for identity in lanes]
                shares = smart_shares([(seconds * weight, setup) for seconds, setup in profiles], total)
                finish = max(setup + count * seconds * weight for (seconds, setup), count in zip(profiles, shares))
                gain = current - finish
                if gain > max(reload, current * .1) and (best is None or gain > best[0]):
                    best = (gain, helper, dict(zip(lanes, profiles)))
            return best

    def should_rebalance(self, now, last_rebalance, available):
        with self.lock:
            lanes = [identity for identity, count in self.remaining.items()
                     if count and identity in available and identity not in self.lost]
            if (now - last_rebalance < 120 or len(lanes) < 2
                    or len(lanes) != sum(n > 0 for n in self.remaining.values())
                    or any(len(self.samples[k]) < 3 for k in lanes)):
                return False
            return self._compare("speed", lanes)


def process_tasks(job, blender, device, stopped, shutdown, broker, workers, local, missing, *, phase_frames):
    def local_task(frames):
        with LOCAL_RENDER:
            process_local_task(job, frames, blender, device, stopped, shutdown)

    def remote_task(frames, worker_id=None):
        process_remote_task(job, frames, blender, device, stopped, shutdown, broker, worker_id)

    def run_lane(render):
        while not stopped.is_set() and not shutdown.is_set() and plan_current(job):
            try:
                frames = tasks.get_nowait()
            except Empty:
                return
            render(frames)
            if render is local_task and job["_local_disabled"].is_set():
                return

    if job["batch_size"] == -1:
        if not plan_current(job):
            return
        executors = [(None, "Manager", device or "SCENE")] if local else []
        executors.extend((worker["id"], worker["name"], worker["device"]) for worker in workers[:16])
        executors = executors[:len(missing)]
        batches = list(smart_batches(job, missing, executors, job.get("_smart_handoff_profiles")))
        if not batches:
            return
        fallback = smart_seconds(job, executors) if len(executors) > 1 else {}
        costs = None
        use_analysis = job.get("_super_smart_eligible")
        if use_analysis:
            costs, batches = prepare_complexity_batches(job, missing, executors, batches)
        started = monotonic()

        def trace(event, **details):
            try:
                with (ROOT / job["id"] / "render.log").open("a", encoding="utf-8") as log:
                    log.write("queuetie Smart " + json.dumps(dict(event=event, **details)) + "\n")
            except OSError:
                pass  # Diagnostics must not interrupt publication.

        allocation = SmartAllocation(batches, started, fallback, job.get("_smart_handoff_profiles"), trace,
                                     costs=costs, executors=executors)
        if costs:
            trace("workload", pattern=costs.pattern, calibrated=len(costs.calibrated),
                  shares=[len(frames) for _, frames in batches])
        job["_smart_allocation"] = allocation

        def render_allocation(identity, frames):
            if identity is None:
                local_task(frames)
                return
            try:
                remote_task(frames, identity)
            except WorkerDisconnected:
                allocation.worker_lost(identity)
                raise

        try:
            with ThreadPoolExecutor(max_workers=len(batches)) as pool:
                futures = [pool.submit(render_allocation, identity, frames) for identity, frames in batches]
                finish_task_lanes(job, futures, stopped, local)
        finally:
            trace("batch_end", elapsed=monotonic() - started,
                  lanes=[dict(assigned=len(frames), remaining=allocation.remaining[k],
                              recent_render=median(allocation.samples[k]) if allocation.samples[k] else None,
                              estimated_startup=allocation.reload_seconds.get(k)) for k, frames in batches],
                  accepted=allocation.initial - allocation.remaining_count(),
                  resize=job["_resize_pending"].is_set())
        return

    # Keep fixed task boundaries for retries unless they would strand a machine.
    pending = set(missing)
    groups = [frames for frames in job_tasks(job, phase_frames) if not pending.isdisjoint(frames)]
    lanes = min(len(missing), int(local) + min(16, len(workers)))
    # Balance a single wave without adding a scene launch or exceeding Fixed.
    if len(groups) < lanes or (len(groups) == lanes and lanes > 1 and len(missing) == len(phase_frames)):
        groups = [missing[i * len(missing) // lanes:(i + 1) * len(missing) // lanes]
                  for i in range(lanes)]
    tasks = Queue()
    for frames in groups:
        tasks.put(frames)
    if tasks.empty():
        return
    helpers = min(16, len(workers), tasks.qsize() - int(local))
    with ThreadPoolExecutor(max_workers=helpers + int(local)) as pool:
        futures = [pool.submit(run_lane, local_task)] if local else []
        futures.extend(pool.submit(run_lane, remote_task) for _ in range(helpers))
        finish_task_lanes(job, futures, stopped, local, tasks)


def finish_task_lanes(job, futures, stopped, local, pending=None):
    job["_lanes"] = (futures, futures[0] if local else None, pending)
    lost = None
    for future in as_completed(futures):
        try:
            future.result()
        except WorkerDisconnected as exc:
            if not isinstance(lost, DeviceUnavailable):
                lost = exc
        except Exception:
            stopped.set()
            raise
    if lost is not None:
        raise lost


def compatible_workers(broker, version, output_format, target="", batched=False, assets=None):
    return matching_workers(broker.snapshot(), version, output_format, target, batched, assets)


def matching_workers(workers, version, output_format, target, batched, assets):
    ignore_missing = (assets or {}).get("ignore_missing_assets", False)
    return [worker for worker in workers if worker["online"] and not worker["draining"] and not worker.get("paused")
            and (not target or target in (worker["id"], f"pool:{worker['pool']}"))
            and supports_execution(worker, version, output_format, batched,
                                   bool(assets), requires_verified_assets(assets), ignore_missing,
                                   (assets or {}).get("manifest", {}).get("mode") == "managed",
                                   bool((assets or {}).get("preview")))]


def projected_render_duration(groups, speeds, startup):
    """Project a job's task waves on the workers available at its start."""
    if not groups or not speeds:
        return None
    if isinstance(groups, int):  # Smart divides work in proportion to measured speed.
        rates = sorted((1 / seconds for seconds in speeds.values()), reverse=True)[:groups]
        return groups / sum(rates) + max((startup.get(worker, 0) for worker in speeds), default=0)
    lanes = {worker: 0. for worker in speeds}
    for size in groups:
        worker = min(lanes, key=lambda key: (lanes[key], speeds[key]))
        lanes[worker] += size * speeds[worker] + startup.get(worker, 0)
    return max(lanes.values())


def project_queue(jobs, releases, now):
    """A read-only projection of queue order on distinct worker slots."""
    releases = dict(releases)
    outputs = {}
    combined = end = 0.
    estimated = 0
    uncertain_capacity = False
    counts = dict(unknown_count=0, blocked_count=0, paused_count=0)
    for job in jobs:
        state = job["state"]
        if state == "Paused":
            counts["paused_count"] += 1
            continue
        if state == "Rendering":
            duration = job["duration"]
            for worker in job["owners"]:
                releases[worker] = duration
            outputs[job["output"]] = duration
            finish = duration
        else:
            eligible = job["eligible"]
            if not eligible or job["blocked"]:
                counts["blocked_count"] += 1
                continue
            available = {worker: releases.get(worker, 0.) for worker in eligible}
            uncertain_capacity |= any(at is None for at in available.values())
            available = {worker: at for worker, at in available.items() if at is not None}
            output_ready = outputs.get(job["output"], 0.)
            durations_known = job["speeds"]
            duration = finish = None
            if available and output_ready is not None and durations_known:
                start = max(min(available.values()), output_ready, job["retry_in"])
                lanes = [worker for worker, at in available.items() if at <= start]
                lanes = lanes[:(17 if None in lanes else 16)]
                if all(worker in durations_known for worker in lanes):
                    groups = job["groups"](len(lanes))
                    if not isinstance(groups, int):
                        lanes = lanes[:len(groups)]
                    else:
                        lanes = sorted(lanes, key=durations_known.__getitem__)[:groups]
                    speeds = {worker: durations_known[worker] for worker in lanes}
                    duration = projected_render_duration(groups, speeds, job["startup"])
                    if duration is not None:
                        finish = start + duration
                        for worker in lanes:
                            releases[worker] = finish
                        outputs[job["output"]] = finish
        if duration is None:
            counts["unknown_count"] += 1
        else:
            estimated += 1
            combined += duration
            end = max(end, finish)
    return dict(as_of=now, remaining_seconds=end if estimated else None,
                combined_seconds=combined if estimated else None,
                approximate=bool(estimated), uncertain_capacity=uncertain_capacity, **counts)


def forecast_groups(job, missing, lanes):
    if not missing:
        return []
    size = job["batch_size"]
    if INDEPENDENT_FRAMES and size == -1:
        return len(missing)
    if not INDEPENDENT_FRAMES or size == 1:
        return [1] * len(missing)
    pending = set(missing)
    groups = [len(pending.intersection(frames)) for frames in job_tasks(job)]
    groups = [group for group in groups if group]
    lanes = min(lanes, len(missing))
    if len(groups) < lanes or (len(groups) == lanes and lanes > 1 and len(missing) == len(job_frames(job))):
        return [(index + 1) * len(missing) // lanes - index * len(missing) // lanes
                for index in range(lanes)]
    return groups


def forecast_speeds(db, job, executors, version, assets):
    # A requeue hardlinks the project. Compare history only for an identical
    # managed snapshot with the same renderer version and output settings.
    source = None
    folder = ROOT / job["id"]
    if job["source_job_id"] and (assets or {}).get("manifest", {}).get("mode") == "managed":
        original = ROOT / job["source_job_id"]
        try:
            if ((folder / renderer.PROJECT_FILENAME).samefile(original / renderer.PROJECT_FILENAME)
                    and (folder / "assets.json").read_bytes() == (original / "assets.json").read_bytes()):
                source = db.execute("""
                    SELECT id FROM jobs WHERE id=? AND mode=? AND output_format=? AND allow_file_outputs=?
                """, (job["source_job_id"], job["mode"], job["output_format"], job["allow_file_outputs"])).fetchone()
        except OSError:
            pass
    timings = db.execute("""
        SELECT job_id, worker, device, seconds FROM frame_measurements
        WHERE job_id IN (?, ?) AND version=? AND seconds > 0
          AND frame BETWEEN ? AND ? AND (frame - ?) % ? = 0
        ORDER BY (job_id = ?) DESC, rowid DESC LIMIT 200
    """, (job["id"], source[0] if source else job["id"], version,
          job["start"], job["end"], job["start"], job["frame_step"], job["id"])).fetchall()
    result = {}
    for identity, name, device in executors:
        samples = [row["seconds"] for row in timings if row["worker"] == name
                   and (row["device"] == device or (identity is None and device is None and row["job_id"] == job["id"]))]
        if samples:
            result[identity] = median(samples[:5])
    return result


def forecast_missing_frames(db, identifier, frames, delivered):
    delivered.update(row[0] for row in db.execute(
        "SELECT frame FROM frame_grants WHERE job_id=? AND state='Published'", (identifier,)))
    return [frame for frame in frames if frame not in delivered]


def queue_forecast(db, pairing, workers, local, version, now):
    jobs = []
    releases = {worker["id"]: None for worker in workers if worker["rendering"]}
    if local["busy"]:
        releases[None] = None
    active = pairing.running_jobs.copy()
    unsettled = bool(active) and spare_capacity(active, pairing.broker) is None
    local_owners = {row[0] for row in db.execute(
        "SELECT job_id FROM attempts WHERE state='Running' AND executor='Manager'")}
    rows = db.execute(f"""
        SELECT * FROM jobs WHERE state IN ('Rendering', 'Queued', 'Paused')
        ORDER BY CASE state WHEN 'Rendering' THEN 0 WHEN 'Queued' THEN 1 ELSE 2 END,
                 retry_at > ?, {queue_state.QUEUE_ORDER}
    """, (now,)).fetchall()
    for row in rows:
        job = dict(row)
        identifier = job["id"]
        forecast = {"state": job["state"], "duration": None, "owners": []}
        jobs.append(forecast)
        if job["state"] == "Paused":
            continue
        folder = ROOT / identifier
        forecast.update(output=folder, eligible=[], blocked=False)
        try:
            forecast["output"] = job_output_folder(job).resolve()
            if job["state"] == "Rendering":
                frames = job_frames(job)
                job["frames"] = [name for name in frame_files(folder) if name[6:-4].lstrip("-").isdigit()
                                 and int(name[6:-4]) in frames]
                job["total"] = len(frames)
                owners = [worker for worker in workers if worker["job_id"] == identifier]
                local_owner = identifier in local_owners
                forecast["owners"] = ([None] if local_owner else []) + [worker["id"] for worker in owners]
                job["assigned_machines"] = (["Manager"] if local_owner else []) + [worker["name"] for worker in owners]
                job["finalizing"] = identifier in pairing.pending_finalizations
                running = active.get(identifier, {})
                allocation = running.get("_smart_allocation")
                planned = {worker["id"] for worker in running.get("_workers", ())}
                if running.get("_allow_local") and job["worker_target"] in ("", "local"):
                    planned.add(None)
                # The scheduler can have offers before a worker claims them.
                # A slot with an unconfirmed release cannot host queued work.
                if unsettled:
                    for worker in planned.difference(forecast["owners"]):
                        releases.setdefault(worker, None)
                if any(not worker["online"] for worker in owners):
                    continue
                render_estimate(db, job, now, allocation)
                if job.get("estimated_render_ended_at") is not None:
                    forecast["duration"] = max(0., job["estimated_render_ended_at"] - now)
                elif job["assigned_machines"] and not job["finalizing"]:
                    executors = [(None, "Manager", pairing.forecast_local_device)] if local_owner else []
                    executors.extend((worker["id"], worker["name"], worker["device"]) for worker in owners)
                    speeds = forecast_speeds(db, job, executors, job["blender_version"] or version, None)
                    if len(speeds) == len(executors):
                        delivered = {int(name[6:-4]) for name in job["frames"]}
                        missing = forecast_missing_frames(db, identifier, frames, delivered)
                        startup = allocation.reload_seconds.copy() if allocation else {}
                        forecast["duration"] = projected_render_duration(
                            forecast_groups(job, missing, len(speeds)), speeds, startup)
                continue
            target = job["worker_target"]
            assets = asset_settings(folder) if target != "local" else None
            required = job["blender_version"] or version
            output = "PNG" if job["mode"] == "test" else job["output_format"]
            candidates = matching_workers(workers, required, output, target,
                                          INDEPENDENT_FRAMES and job["batch_size"] != 1, assets) if target != "local" else []
            allow_local = local["available"] and target in ("", "local") and required == version
            executors = [(None, "Manager", pairing.forecast_local_device)] if allow_local else []
            executors.extend((worker["id"], worker["name"], worker["device"]) for worker in candidates)
            blocked = not executors or pairing.draining or pairing.dispatch_blocked
            speeds = forecast_speeds(db, job, executors, required, assets) if not blocked else {}
            missing = []
            if speeds:
                delivered = {int(name[6:-4]) for name in frame_files(folder) if name[6:-4].lstrip("-").isdigit()}
                missing = forecast_missing_frames(db, identifier, job_frames(job), delivered)
            forecast.update(eligible=[entry[0] for entry in executors], blocked=blocked,
                            retry_in=max(0., job["retry_at"] - now), startup={}, speeds=speeds,
                            groups=lambda lanes, job=job, missing=missing: forecast_groups(job, missing, lanes))
        except (OSError, ValueError):
            if job["state"] == "Queued":
                forecast["blocked"] = True
    return project_queue(jobs, releases, now)


def pairing_match(pin, identifier, identity):
    digest = hashlib.sha256(f"{pin}:{identifier}:{identity}".encode()).hexdigest().upper()
    return digest[:5] + " " + digest[5:10]


class NearbyQueues:
    """Short-lived local selections. No browser-supplied network addresses."""
    def __init__(self):
        self.lock = threading.Lock()
        self.hosts = {}
        self.pending = {}

    def scan(self):
        found = discover_pairing_hosts(desktop=True)
        local = set()
        try:
            local.add(lan_address())
            local.update(item[4][0] for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
        except (OSError, ValueError):
            pass
        with self.lock:
            self.hosts = {uuid4().hex: (ip, port, name, monotonic() + 90)
                          for ip, port, name in found if ip not in local and not ip.startswith("127.")}
            return [{"id": key, "name": name, "address": ip}
                    for key, (ip, port, name, _) in self.hosts.items()]

    @staticmethod
    def send(endpoint, pin, action, **data):
        request = Request(endpoint + "/nearby/" + action, data=json.dumps(data).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            with worker_endpoint(pin)(request, timeout=5) as response:
                result = json.loads(response.read(4096))
                if not isinstance(result, dict):
                    raise ValueError("Unexpected queue response.")
                return result
        except HTTPError as exc:
            with exc:
                raise ValueError({409: "Approve the request on the host first.",
                                  403: "Check the passcode and try again."}.get(exc.code,
                                  "Request expired or unavailable. Search again.")) from exc

    def begin(self, choice, identity, own_pin):
        with self.lock:
            host = self.hosts.get(choice)
        if not host or host[3] < monotonic():
            raise ValueError("Search again to refresh nearby queues.")
        ip, port, name, _ = host
        endpoint = f"https://{ip}:{port}"
        # This first handshake obtains only the public certificate. Both screens
        # must match before approval. All subsequent requests pin the full digest.
        pem = ssl.get_server_certificate((ip, port), timeout=4)
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
        if pin == own_pin:
            raise ValueError("Choose another computer's queue.")
        identifier = uuid4().hex
        label = re.sub(r"[^a-zA-Z0-9 ._-]", "", socket.gethostname())[:63] or "Worker"
        self.send(endpoint, pin, "request", id=identifier, worker=identity, name=label, desktop=True)
        with self.lock:
            self.pending = {identifier: (endpoint, pin, name, monotonic() + 180)}
        return dict(id=identifier, match=pairing_match(pin, identifier, identity))

    def complete(self, identifier, identity, code):
        with self.lock:
            entry = self.pending.get(identifier)
        if not entry or entry[3] < monotonic():
            raise ValueError("Request expired. Search again.")
        if not re.fullmatch(r"[0-9]{8}", code):
            raise ValueError("Enter the eight digits shown on the host.")
        endpoint, pin, name, _ = entry
        token = self.send(endpoint, pin, "complete", id=identifier, worker=identity, code=code).get("token")
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise ValueError("Invalid pairing response.")
        with self.lock:
            self.pending.pop(identifier, None)
        return endpoint + "/#" + token + "&sha256=" + pin, name


class Workstation:
    def __init__(self, path, blender, device, version, *, studio_default=None):
        self.path = path
        self.blender, self.device, self.version = blender, device, version
        self.lock = threading.Lock()
        self.thread = None
        self.shutdown = None
        self.finish_requested = None
        self.stopping = False
        self.redeeming_invite = False
        self.last_contact = 0
        self.error = ""
        self.resolver = None
        self.nearby = NearbyQueues()
        self.settings = {"identity": uuid4().hex, "link": "", "paused": False, "queue": None,
                         "connections": {}, "active": "", "next": None}
        try:
            if path.is_file():
                self.settings.update(json.loads(path.read_text(encoding="utf-8")))
            if studio_default is not None and type(self.settings.get("studio_rendering")) is not bool:
                paused = self.settings["paused"]
                self.save(self.settings | {"studio_rendering": studio_default and not paused})
            if self.settings["link"] and not self.settings["active"]:
                identifier = uuid4().hex
                self.settings["connections"][identifier] = self.connection(self.settings["link"], self.settings["queue"])
                self.settings["active"] = identifier
            if self.settings["next"] is not None:
                self.activate(self.settings, self.settings["next"])
            elif self.settings["link"]:
                self.start()
        except (OSError, ValueError, TypeError) as exc:
            if studio_default is not None:
                self.settings["studio_rendering"] = False
                print("Studio rendering is disabled because workstation settings could not be restored.", flush=True)
            self.error = "Unable to restore the saved queue connection: " + str(exc)

    @staticmethod
    def connection(link, queue, name=""):
        address, _, _ = worker_pairing_details(link)
        host = urlsplit(queue["base"] if queue else address).hostname
        entry = {"name": name or host or "Saved queue", "link": link, "queue": queue}
        if queue and queue.get("queue_id"):
            entry.update(queue_id=queue["queue_id"], connection_version=1)
        return entry

    def start(self):
        address, secret, pin = worker_pairing_details(self.settings["link"])
        shutdown = self.shutdown = WorkerShutdown()
        finish_requested = self.finish_requested = threading.Event()
        self.last_contact, self.error = 0, ""
        connection_id = self.settings["active"]
        selected = self.settings["connections"].get(connection_id, {})

        def relocated(data):
            # Validate team authorization independently, on the pinned TLS route.
            with self.lock:
                if shutdown.is_set() or self.settings["active"] != connection_id:
                    raise ValueError("The active queue changed during reconnect")
                queue = self.settings["queue"]
            if queue:
                if not data["team"]:
                    raise ValueError("Team access is not available on the recovered host")
                request = Request(data["team"] + "/team/connection", headers={"Cookie": "queuetie_team=" + queue["session"]})
                with worker_endpoint(pin, shutdown)(request, timeout=2) as response:
                    descriptor = json.load(response)
                if descriptor.get("queue_id") != data["queue_id"]:
                    raise ValueError("The team queue identity does not match")
                queue = queue | {"base": data["team"], "pin": pin}
            with self.lock:
                if shutdown.is_set() or self.settings["active"] != connection_id:
                    raise ValueError("The active queue changed during reconnect")
                current = self.settings["connections"][connection_id]
                link = data["worker"] + "/#" + self.settings["link"].split("#", 1)[1]
                entry = current | {"link": link, "queue": queue, "queue_id": data["queue_id"], "connection_version": 1}
                if entry != current:
                    self.save(self.settings | {"connections": self.settings["connections"] | {connection_id: entry},
                                               "link": link, "queue": queue})

        resolver = self.resolver = ConnectionResolver(address, secret, self.settings["identity"], pin,
            queue_id=selected.get("queue_id", ""), on_resolved=relocated, shutdown=shutdown)

        def contact():
            self.last_contact = monotonic()

        def run():
            try:
                worker_loop(address, secret, self.blender, self.device, self.version,
                            identity=self.settings["identity"], shutdown=shutdown, on_contact=contact,
                            can_claim=lambda: self.studio_rendering() and not self.settings["paused"], certificate_pin=pin,
                            finish_requested=finish_requested, spool_folder=self.spool_folder,
                            uploads_paused=self.uploads_paused, resolver=resolver)
            except (SystemExit, OSError, ValueError) as exc:
                self.error = str(exc)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def spool_folder(self):
        with self.lock:
            folder = self.settings.get("spool_folder", os.environ.get("QUEUETIE_WORKER_SPOOL", ""))
            return folder if self.settings.get("spool_enabled", bool(folder)) else ""

    def uploads_paused(self):
        with self.lock:
            return self.settings.get("uploads_paused", False)

    def set_uploads_paused(self, paused):
        with self.lock:
            folder = self.settings.get("spool_folder", os.environ.get("QUEUETIE_WORKER_SPOOL", ""))
            if paused and not self.settings.get("spool_enabled", bool(folder)):
                raise ValueError("Enable VPN deferred delivery before pausing uploads.")
            self.save(self.settings | {"uploads_paused": paused})

    def set_spool_folder(self, raw, enabled=None):
        enabled = bool(raw) if enabled is None else enabled
        if enabled and not raw:
            raise ValueError("Choose a local folder before enabling deferred delivery.")
        if raw:
            folder = Path(raw).expanduser()
            if not folder.is_absolute():
                raise ValueError("Enter an absolute folder path on this workstation.")
            if enabled:
                with tempfile.NamedTemporaryFile(dir=folder, prefix=".queuetie-check-"):
                    pass
            raw = str(folder)
        with self.lock:
            if not enabled and self.settings.get("uploads_paused"):
                raise ValueError("Resume uploads before turning off deferred delivery.")
            self.save(self.settings | {"spool_folder": raw, "spool_enabled": enabled})

    def status(self):
        with self.lock:
            helping = bool(self.settings["link"])
            connections = self.settings["connections"]
            folder = self.settings.get("spool_folder", os.environ.get("QUEUETIE_WORKER_SPOOL", ""))
            return {"helping": helping, "paused": self.settings["paused"],
                    "spool_folder": folder,
                    "spool_enabled": self.settings.get("spool_enabled", bool(folder)),
                    "uploads_paused": self.settings.get("uploads_paused", False),
                    "shared_queue": bool(self.settings["queue"]),
                    "online": helping and bool(self.thread and self.thread.is_alive())
                    and self.last_contact > 0 and monotonic() - self.last_contact < 20
                    and not (self.settings["queue"] and self.resolver and self.resolver.error),
                    "error": self.error, "active": self.settings["active"], "next": self.settings["next"],
                    "connection_error": self.error or (self.resolver.error if self.resolver else ""),
                    "connection_address": ((self.settings["queue"] or {}).get("base") or
                                           self.resolver.endpoint if self.resolver else ""),
                    "recoverable": bool(self.resolver and self.resolver.enabled),
                    "connections": [{"id": key, "name": entry["name"],
                                     "mode": "team" if entry["queue"] else "worker"}
                                    for key, entry in connections.items()]}

    def queue(self):
        with self.lock:
            return self.settings["queue"]

    def queue_route(self):
        with self.lock:
            return self.settings["active"], self.settings["queue"]

    def reconnect(self):
        resolver = self.resolver
        if resolver and resolver.enabled and monotonic() >= resolver.next_probe and not resolver.lock.locked():
            threading.Thread(target=resolver.recover, daemon=True).start()

    def save(self, settings):
        with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False, encoding="utf-8") as file:
            temp = Path(file.name)
            try:
                json.dump(settings, file)
                file.flush()
                os.fsync(file.fileno())
                file.close()
                temp.replace(self.path)
            finally:
                temp.unlink(missing_ok=True)
        self.settings = settings

    def activate(self, settings, identifier):
        selected = settings["connections"].get(identifier, {})
        settings = settings | {"active": identifier, "next": None, "link": selected.get("link", ""),
                               "queue": selected.get("queue")}
        self.save(settings)
        self.error = ""
        if self.settings["link"]:
            self.start()

    def switch(self, settings, identifier):
        if self.thread and self.thread.is_alive():
            thread = self.thread
            self.save(settings | {"next": identifier})
            self.finish_requested.set()

            def finish():
                thread.join()
                with self.lock:
                    if self.stopping:
                        return
                    try:
                        self.activate(self.settings, identifier)
                    except (OSError, ValueError):
                        self.settings["next"] = None
                        self.error = "Could not switch queues. Select the destination again."

            threading.Thread(target=finish, daemon=True).start()
        else:
            self.activate(settings, identifier)

    @contextmanager
    def reserve_team_join(self):
        # Hold the scheduler's writer lock only while reserving the workstation.
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM jobs WHERE state = 'Rendering'").fetchone():
                raise ValueError("Wait for this workstation's current job to finish before joining.")
            with self.lock:
                if self.stopping or self.redeeming_invite or self.settings["next"] is not None:
                    raise ValueError("Wait for the current queue connection to finish.")
                self.redeeming_invite = True
        try:
            yield
        finally:
            with self.lock:
                self.redeeming_invite = False

    def change(self, action, link="", queue=None, identifier="", name="", *, reserved=False):
        with self.lock:
            if self.stopping:
                raise ValueError("The workstation is shutting down.")
            if self.settings["next"] is not None or (self.redeeming_invite and not reserved):
                raise ValueError("Wait for the current queue switch to finish.")
            settings = self.settings | {"connections": dict(self.settings["connections"])}
            connections = settings["connections"]
            if action == "join":
                new = self.connection(link, queue, name)
                address = queue["base"] if queue else worker_pairing_details(link)[0]
                identifier = next((key for key, entry in connections.items()
                                   if ((new.get("queue_id") and new.get("queue_id") == entry.get("queue_id")) or
                                       (entry["queue"]["base"] if entry["queue"] else
                                        worker_pairing_details(entry["link"])[0]) == address)
                                   and bool(entry["queue"]) == bool(queue)), uuid4().hex)
                if identifier not in connections and len(connections) >= 32:
                    raise ValueError("Remove a saved queue before adding another.")
                if not name and identifier in connections:
                    new["name"] = connections[identifier]["name"]
                connections[identifier] = new
                self.switch(settings, identifier)
            elif action == "switch":
                if identifier and identifier not in connections:
                    raise ValueError("Choose a saved queue.")
                if identifier != settings["active"]:
                    self.switch(settings, identifier)
            elif action == "forget":
                if not identifier or identifier == settings["active"] or identifier not in connections:
                    raise ValueError("Switch away from the queue before removing it.")
                del connections[identifier]
                self.save(settings)
            elif action == "leave":
                # Keep the existing API's immediate disconnect. The dashboard uses a graceful switch.
                self.save(settings | {"link": "", "queue": None, "active": ""})
                if self.shutdown:
                    self.shutdown.set()
                self.error = ""
            else:
                self.save(settings | {"paused": action == "pause"})

    def studio_rendering(self):
        with self.lock:
            return self.settings.get("studio_rendering", True)

    def set_studio_rendering(self, enabled):
        with self.lock:
            settings = self.settings | {"studio_rendering": enabled}
            if enabled and not self.settings.get("studio_rendering", True):
                settings["paused"] = False
            self.save(settings)

    def available(self):
        with self.lock:
            return self.settings.get("studio_rendering", True) and not (self.redeeming_invite or self.settings["link"] or self.settings["paused"]
                        or self.settings["next"] is not None
                        or (self.thread and self.thread.is_alive()))

    def stop(self):
        with self.lock:
            self.stopping = True
            if self.shutdown:
                self.shutdown.set()
            thread = self.thread
        if thread:
            thread.join(timeout=3)


def worker_wait_reason(target, workers, reserved, local_free):
    if target == "local":
        return "Manager is busy." if not local_free else "Local rendering is unavailable."
    if not target:
        return "Waiting for a free compatible machine."
    pool = target.startswith("pool:")
    candidates = [w for w in workers if target in (w["id"], "pool:" + w["pool"])]
    label = "Pool " + target[5:] if pool else candidates[0]["name"] if candidates else "Assigned worker"
    for reason, allowed in (
        ("offline", lambda w: w["online"]),
        ("draining", lambda w: not w["draining"]),
        ("paused", lambda w: not w.get("paused")),
        ("busy", lambda w: w["id"] not in reserved),
    ):
        candidates = [w for w in candidates if allowed(w)]
        if not candidates:
            return f"{label} · {reason}" if not pool else f"{label} · no available workers ({reason})"
    return f"{label} · check renderer and asset compatibility"


def spare_capacity(running, broker):
    """Reserve each known active slot once all groups are in flight."""
    local_free, reserved = True, set()
    for job in running.values():
        lanes = job.get("_lanes")
        if not lanes or job["_resize_pending"].is_set():
            return None
        futures, local, pending = lanes
        remaining = [future for future in futures if not future.done()]
        if not remaining or (pending is not None and not pending.empty()):
            return None
        local_active = local in remaining
        if local_active:
            local_free = False
        remote_count = len(remaining) - int(local_active)
        if remote_count:
            if not broker:
                return None
            # An unclaimed offer or local fallback has no stable remote owner.
            with broker.lock:
                owners = [task.worker for task, _ in broker.assignments.values()
                          if task.scene.parent.name == job["id"] and task.worker and not task.done]
            if len(owners) != remote_count or len(set(owners)) != remote_count or reserved.intersection(owners):
                return None
            reserved.update(owners)
    return local_free, reserved


def render_loop(blender, cycles_device, pairing, version, shutdown, workstation):
    local_device = None
    local_device_resolved = False
    running = {}
    smart_rebalances = {}
    smart_handoffs = {}
    sample_publication = {}
    smart_rebalance_lock = threading.Lock()

    def execute(job):
        pairing.running_jobs[job["id"]] = job
        pairing.active_sizes[job["id"]] = job["batch_size"]
        try:
            render(job)
        finally:
            pairing.running_jobs.pop(job["id"], None)
            pairing.active_sizes.pop(job["id"], None)
            pairing.replanning.pop(job["id"], None)
            pairing.handoff_pending.pop(job["id"], None)
            pairing.active_jobs.discard(job["id"])

    def render(job):
        nonlocal local_device, local_device_resolved
        try:
            validate_frame_range(job["start"], job["end"], job["frame_step"])
            if job["mode"] == "preview" and not (ROOT / job["id"] / "preview.json").is_file():
                raise ValueError("Preview settings are missing. Submit a new preview from the original job.")
            if job["blender_version"] and version and job["blender_version"] != version:
                raise ValueError(f"Scene requires {renderer.DISPLAY_NAME} {job['blender_version']}. The manager uses {version}.")
            job["blender_version"] = job["blender_version"] or version
            broker = pairing.broker if pairing.listener else None
            stopped = threading.Event()
            job["_resize_pending"] = threading.Event()
            pairing.replanning[job["id"]] = job["_resize_pending"]
            job["_handoff_pending"] = threading.Event()
            pairing.handoff_pending[job["id"]] = job["_handoff_pending"]
            job["_local_disabled"] = threading.Event()
            job["_local_available"] = workstation.available
            resume_received_frames(job, blender, stopped, shutdown)
            output_format = "PNG" if job["mode"] == "test" else job["output_format"]
            target = job["worker_target"]
            local = job["_allow_local"] and target in ("", "local")
            if local and not local_device_resolved:
                local_device = resolve_device(blender, cycles_device)
                local_device_resolved = True
                pairing.forecast_local_device = local_device or "SCENE"
            route = job.get("_routing") or {}
            if local and "local" in route.get("refresh", set()):
                local_device = renderer.refresh_device(blender, cycles_device)
                pairing.forecast_local_device = local_device
            assigned_device = local_device
            if local and route.get("force"):
                assigned_device += ":" + route["force"]
            # Reconsider the original class at each temporary frame boundary.
            temporary = bool(route.get("force"))
            batched = INDEPENDENT_FRAMES and job["batch_size"] != 1 and not temporary
            assets = asset_settings(ROOT / job["id"])
            workers = job["_workers"]
            manager_can_join = ("local" not in route.get("excluded", ()) and not target and not local and platform_name() in SUPPORTED_PLATFORMS
                                and not any(w.get("packed_only") for w in workers))
            folder = ROOT / job["id"]
            retained = requeue_output_policy(folder).get("retained", {})
            for frame, identity in retained.items():
                reference = folder / f"frame_{int(frame):04d}.output"
                if identity is not None and (not reference.is_file()
                        or file_identity(Path(reference.read_text(encoding="utf-8"))) != identity):
                    raise ValueError(f"Kept output for frame {frame} has changed or is unavailable. Requeue to render it again.")
            missing = unrendered_frames(job, job_frames(job))
            samples = sampling_frames(job, retained)
            analysis_samples = None
            job["_analysis_allowed"] = (batched and job["mode"] == "full" and len(job_frames(job)) > 10
                                        and int(local) + len(workers) >= 2
                                        and not any(worker.get("packed_only") for worker in workers))
            if job["_analysis_allowed"]:
                analysis_samples = super_smart_sample_plan(job, missing, retained, int(local) + len(workers))
            job["_super_smart_eligible"] = analysis_samples is not None
            if analysis_samples is not None:
                samples = analysis_samples
            pending = set(missing)
            sample_missing = [frame for frame in samples if frame in pending]
            sampling = bool(sample_missing)
            job["_sampling_wave"] = sampling
            if sampling:
                missing = sample_missing
                phase_frames = samples
            elif samples or retained:
                excluded = set(samples) | {int(frame) for frame in retained}
                phase_frames = [frame for frame in job_frames(job) if frame not in excluded]
            else:
                phase_frames = job_frames(job)
            check_outputs = getattr(renderer, "output_check_command", None)
            if missing and check_outputs and job["mode"] != "preview" and not job["allow_file_outputs"] and (local or workers):
                scene = ROOT / job["id"] / renderer.PROJECT_FILENAME
                with (scene.parent / "render.log").open("a+b") as log:
                    log.seek(0, os.SEEK_END)
                    start = log.tell()
                    try:
                        run_blender(check_outputs(blender, scene), log,
                                    lambda: job_active(job["id"], stopped, shutdown),
                                    shutdown, missing[0], timeout=120)
                    except ValueError as exc:
                        log.seek(0, os.SEEK_END)
                        log.seek(max(start, log.tell() - 16384))
                        detail = renderer.output_check_error(log.read().decode("utf-8", "replace"), exc)
                        raise ValueError(detail) from exc
            initial_capacity = min(16, len(workers))
            arrival_history = {}

            def capacity_grew():
                if temporary:
                    return False
                # Re-enter ordinary dispatch at a frame boundary when a failed
                # executor is due for a fresh probe and can join this job.
                deadlines = route.get("recheck", {})
                if deadlines:
                    now = time()
                    if deadlines.get("local", float("inf")) <= now and workstation.available() and not LOCAL_RENDER.locked():
                        return True
                    if pairing.listener and any(
                            w.get("device_policy") and not w.get("rendering")
                            and deadlines.get(w["id"], float("inf")) <= now
                            for w in compatible_workers(pairing.broker, job["blender_version"], output_format,
                                                        target, batched, assets)):
                        return True
                allocation = job.get("_smart_allocation")
                if allocation and (allocation.remaining_count() <= 1
                                   or any(w.get("packed_only") for w in workers)):
                    return False
                local_joined = (job["_local_paused_at_start"] and workstation.available()
                                and not LOCAL_RENDER.locked() and not any(w.get("packed_only") for w in workers))
                if local_joined and allocation is None:
                    return True
                if target == "local" or not pairing.listener:
                    return False
                eligible = compatible_workers(pairing.broker, job["blender_version"], output_format,
                                              target, batched, assets)
                if route:
                    eligible = [w for w in eligible if w.get("device_policy") and w["id"] not in route["excluded"]]
                with pairing.broker.lock:
                    busy_elsewhere = {task.worker for task, _ in pairing.broker.assignments.values()
                                      if task.scene.parent.name != job["id"] and not task.done}
                available = {w["id"] for w in eligible if w["id"] not in busy_elsewhere}
                if allocation is None:
                    return initial_capacity < 16 and len(available) > initial_capacity
                current = allocation.remaining.keys() - {None}
                newcomers = sorted(available - current)[:max(0, 16 - initial_capacity)]
                if local_joined:
                    newcomers.insert(0, None)
                if newcomers:
                    candidates = [(w["id"], w["name"], w["device"]) for w in eligible
                                  if w["id"] in newcomers and w["id"] not in arrival_history]
                    if local_joined and None not in arrival_history:
                        candidates.append((None, "Manager", local_device or "SCENE"))
                    if candidates:
                        known = smart_seconds(job, candidates, known_only=True)
                        arrival_history.update({k: known.get(k) for k, _, _ in candidates})
                    with smart_rebalance_lock:
                        if job["_resize_pending"].is_set():
                            return True
                        if allocation.should_add_workers(newcomers, arrival_history):
                            smart_handoffs[job["id"]] = allocation.planned
                            job["_resize_pending"].set()
                            return True
                if workstation.available() and (local or (manager_can_join and not LOCAL_RENDER.locked())):
                    available.add(None)
                if helper := allocation.pending_helper():
                    if offer := allocation.handoff_offer(available, set(helper) & available):
                        with smart_rebalance_lock:
                            if allocation.pending_helper() == helper:
                                allocation.trace("helper", gain=offer[0])
                                smart_handoffs[job["id"]] = offer[2]
                                job["_resize_pending"].set()
                                return True
                    allocation.reserve_helper()
                    job["_handoff_pending"].clear()
                if allocation.needs_loss_replan(available):
                    allocation.trace("worker_loss")
                    return True
                now = monotonic()
                # Serialize the cooldown so two concurrent frame commits cannot
                # independently request a performance replan.
                with smart_rebalance_lock:
                    if job["_resize_pending"].is_set():
                        return True
                    if allocation.should_rebalance(now, smart_rebalances.get(job["id"], -float("inf")), available):
                        smart_handoffs[job["id"]] = allocation.planned
                        smart_rebalances[job["id"]] = now
                        job["_resize_pending"].set()
                        return True
                return False

            def available_for_handoff(snapshot, local_free):
                if target == "local" or any(w.get("packed_only") for w in workers):
                    return set()
                available = {w["id"] for w in matching_workers(
                    snapshot, job["blender_version"], output_format, target, batched, assets)}
                manager_available = local and (local_free or LOCAL_RENDER.locked())
                if route:
                    available.intersection_update(w["id"] for w in snapshot if w.get("device_policy")
                                                  and w["id"] not in route["excluded"])
                if (manager_available or (manager_can_join and local_free)) and workstation.available():
                    available.add(None)
                return available

            job["_available_for_handoff"] = available_for_handoff
            job["_capacity_grew"] = capacity_grew
            outcome, error = "complete", ""
            if temporary:
                missing = missing[:min(16, len(workers)) + int(local)]
            if missing and not local and not workers:
                outcome, error = "wait", "Waiting for a compatible render worker."
            elif missing and batched:
                process_tasks(job, blender, assigned_device, stopped, shutdown, broker, workers, local, missing,
                              phase_frames=phase_frames)
            elif missing:
                frames = Queue()
                for frame in missing:
                    frames.put(frame)
                helpers = min(16, len(workers), max(0, frames.qsize() - int(local)))
                with ThreadPoolExecutor(max_workers=helpers + int(local)) as pool:
                    futures = [pool.submit(process_frames, job, frames.get_nowait, blender, assigned_device,
                                           stopped, shutdown)] if local else []
                    futures.extend(pool.submit(process_frames, job, frames.get_nowait, blender, assigned_device,
                                               stopped, shutdown, broker) for _ in range(helpers))
                    finish_task_lanes(job, futures, stopped, local, frames)
            if temporary and unrendered_frames(job, job_frames(job)):
                outcome, error = "wait", ""
            if sampling and not unrendered_frames(job, samples) and unrendered_frames(job, job_frames(job)):
                allocation = job.get("_smart_allocation")
                if job["_super_smart_eligible"] and allocation:
                    with smart_rebalance_lock:
                        smart_handoffs[job["id"]] = allocation.sample_profiles(job_frames(job))
                        # Uploads can arrive in groups. Measure publication directly
                        # instead of attributing a whole polling interval to one frame.
                        sample_publication[job["id"]] = {
                            key: median(values) for key, values in allocation.wave_publication.items()
                            if len(values) >= 3
                        }
                # Return through ordinary dispatch to reconsider priority and capacity.
                outcome, error = "wait", ""
        except DeviceUnavailable:
            outcome, error = "wait", ""
        except WorkerDisconnected as exc:
            outcome, error = ("wait", "") if job["_resize_pending"].is_set() else ("retry", str(exc))
        except RetryableRenderError as exc:
            outcome, error = "retry", str(exc)
        except sqlite3.OperationalError as exc:
            outcome, error = ("retry" if database_busy(exc) else "fail"), str(exc)
        except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as exc:
            outcome, error = "fail", str(exc)
        # Retry only the terminal transaction. Keep ownership through rollback
        # so drain cannot report success and no renderer needs to run again.
        delay = .25
        while not shutdown.is_set():
            try:
                finalize(job, outcome, error)
            except sqlite3.Error as exc:
                if job["id"] not in pairing.pending_finalizations:
                    print(f"Waiting to finalize job {job['id']}: {exc}", flush=True)
                pairing.pending_finalizations.add(job["id"])
                shutdown.wait(delay)
                delay = min(5, delay * 2)
            else:
                pairing.pending_finalizations.discard(job["id"])
                return

    def finalize(job, outcome, error):
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            if not queue_state.transition(db, "apply_assignment", job["id"]):
                if outcome == "complete" and unrendered_frames(job, job_frames(job), db):
                    current_size = db.execute("SELECT batch_size FROM jobs WHERE id = ?", (job["id"],)).fetchone()[0]
                    if job["_local_disabled"].is_set() or job["_resize_pending"].is_set() or current_size != job["batch_size"]:
                        outcome, error = "wait", ""
                    else:
                        outcome, error = "fail", "A frame could not be published. Retry to render the missing frames."
                if outcome == "retry":
                    queue_state.retry(db, job["id"], error, time())
                else:
                    changed = queue_state.transition(db, outcome, job["id"], value=error)
                    if changed and outcome == "complete":
                        save_job_history(db, job["id"])
                        db.execute("UPDATE jobs SET device_override='' WHERE id=?", (job["id"],))
                        db.execute("DELETE FROM device_issues WHERE job_id=?", (job["id"],))
                    if outcome in ("complete", "fail"):
                        with smart_rebalance_lock:
                            smart_rebalances.pop(job["id"], None)
                            smart_handoffs.pop(job["id"], None)
                            sample_publication.pop(job["id"], None)
            queue_storage.interrupt_attempts(db, job["id"])

    next_cleanup = 0
    next_presence = 0
    while not shutdown.is_set():
        if pairing.backup_active:
            shutdown.wait(.1)
            continue
        if monotonic() >= next_presence:
            next_presence = monotonic() + 2
            try:
                from notifications import observe_workers
                workers = pairing.listed_workers()
                with database() as db:
                    # Presence is sampled here only; dashboard reads never write it.
                    # Acquire the writer before reading previous presence so the
                    # sample cannot race another writer's read-to-write upgrade.
                    db.execute("PRAGMA busy_timeout=250")
                    db.execute("BEGIN IMMEDIATE")
                    observe_workers(db, workers)
            except (OSError, sqlite3.Error) as exc:
                print(f"Worker notification sampling: {exc}", flush=True)
        if monotonic() >= next_cleanup and not pairing.draining:
            next_cleanup = monotonic() + 3600
            try:
                with database() as db:
                    days, asset_days = cleanup_settings(db)
                cleanup = run_cleanup(pairing, days, "all", apply=True, asset_days=asset_days)
                if cleanup.get("skipped", {}).get("changed"):
                    next_cleanup = monotonic() + 1
                threading.Thread(target=archive_finished_jobs, args=(pairing,), daemon=True).start()
            except (OSError, sqlite3.Error) as exc:
                print(f"Scratch cleanup: {exc}", flush=True)
        broker = pairing.broker if pairing.listener else None
        # The broker can write leases while holding its lock. Snapshot before taking the SQLite writer lock.
        running = {key: item for key, item in running.items() if item["_thread"].is_alive()}
        capacity = spare_capacity(running, broker)
        pairing.capacity_pending = capacity is None
        if capacity is None:
            shutdown.wait(.1)
            continue
        local_free, reserved = capacity
        if any(job.get("_smart_allocation") and not job["_resize_pending"].is_set()
               and not job["_handoff_pending"].is_set()
               and not plan_current(job) and job["_resize_pending"].is_set()
               for job in running.values()):
            shutdown.wait(.1)
            continue
        snapshot = broker.snapshot() if broker else []
        available_workers = [w for w in snapshot if w["id"] not in reserved]
        free_helpers = {w["id"] for w in available_workers}
        if local_free and workstation.available():
            free_helpers.add(None)
        offers = []
        for active_job in running.values():
            allocation = active_job.get("_smart_allocation")
            if not allocation:
                continue
            available = active_job["_available_for_handoff"](snapshot, local_free)
            offer = allocation.handoff_offer(available, free_helpers & available)
            if offer:
                offers.append((active_job, offer))
            elif allocation.pending_helper():
                allocation.reserve_helper()
                active_job["_handoff_pending"].clear()
        handoff = None
        reasons = {}
        job = None
        try:
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                priorities = dict(db.execute("SELECT id, priority FROM jobs WHERE state = 'Rendering'")) if offers else {}
                offers = [(active, offer) for active, offer in offers if active["id"] in priorities]
                if offers:
                    handoff = max(offers, key=lambda item: (
                        priorities[item[0]["id"]], item[0]["_handoff_pending"].is_set(), item[1][0]))
                for candidate in db.execute(f"""
                    SELECT jobs.*, EXISTS (SELECT 1 FROM frame_grants WHERE job_id = jobs.id
                                           AND state = 'Received' AND receipt IS NOT NULL) AS has_receipts
                    FROM jobs WHERE state = 'Queued' AND retry_at <= ? AND ? = 0 ORDER BY {queue_state.QUEUE_ORDER}
                """, (time(), pairing.draining or pairing.backup_active)):
                    target = candidate["worker_target"]
                    if candidate["id"] in running:
                        continue
                    if running:
                        try:
                            destination = job_output_folder(candidate).resolve()
                            if any(job_output_folder(other).resolve() == destination for other in running.values()):
                                reasons[candidate["id"]] = "Another job is using this output folder."
                                continue
                        except (OSError, ValueError):
                            reasons[candidate["id"]] = "Check access to the output folder."
                            continue
                    helper = handoff[1][1] if handoff else None
                    protect_helper = handoff and candidate["priority"] <= priorities[handoff[0]["id"]]
                    allow_local = (local_free and platform_name() in SUPPORTED_PLATFORMS and workstation.available()
                                   and not (protect_helper and helper is None))
                    candidate_workers = [w for w in available_workers if w["id"] != helper] if protect_helper else available_workers
                    format_name = "PNG" if candidate["mode"] == "test" else candidate["output_format"]
                    needs_remote = target not in ("", "local") or not allow_local
                    assets = None
                    if target != "local":
                        try:
                            assets = asset_settings(ROOT / candidate["id"])
                        except (OSError, ValueError):
                            # The render path reports unreadable settings as a job failure.
                            pass
                    workers = matching_workers(candidate_workers, candidate["blender_version"] or version,
                                               format_name, target, INDEPENDENT_FRAMES and candidate["batch_size"] != 1,
                                               assets) if target != "local" else []
                    routing = None
                    if renderer.MODULE_ID == "blender":
                        allow_local = allow_local and target in ("", "local")
                        old_workers = workers
                        allow_local, workers, routing = queue_state.device_route(db, candidate, allow_local, workers)
                        needs_remote = not allow_local
                        if not workers and not allow_local and not candidate["has_receipts"]:
                            reason = ""
                            if routing["issues"]:
                                wanted = candidate["device_override"] or ("CPU" if candidate["device_request"] == "CPU" else "GPU")
                                reason = "Waiting for " + wanted
                            elif old_workers:
                                reason = "Update the Blender worker to support CPU and GPU selection."
                            if reason:
                                reasons[candidate["id"]] = reason
                                if candidate["error"] != reason:
                                    db.execute("UPDATE jobs SET error=? WHERE id=?", (reason, candidate["id"]))
                                continue
                    if needs_remote and not workers:
                        held = reserved | {helper} if protect_helper and helper is not None else reserved
                        reasons[candidate["id"]] = worker_wait_reason(target, snapshot, held, allow_local)
                        if running:
                            continue
                    reason = ""
                    if target == "local" and not allow_local:
                        reason = ("This studio server is manager only. Assign the job to Auto or a remote worker."
                                  if not workstation.studio_rendering()
                                  else "Waiting for this workstation to resume local rendering.")
                    elif needs_remote and not workers:
                        if (not (assets or {}).get("manifest", {}).get("mode") == "managed"
                                and any(w["online"] and w.get("packed_only") and
                                        (not target or target in (w["id"], f"pool:{w['pool']}"))
                                        for w in available_workers)):
                            reason = "This worker requires a packed project. Submit a Managed snapshot from Blender."
                        elif (assets or {}).get("preview"):
                            reason = "Waiting for an updated Blender worker that supports preview renders."
                        elif requires_verified_assets(assets):
                            reason = "Waiting for a compatible worker that supports verified assets."
                        elif (assets or {}).get("ignore_missing_assets"):
                            reason = "Waiting for an updated Blender worker that can ignore missing linked assets."
                        else:
                            reason = ("Waiting for a compatible worker that supports frame tasks." if candidate["batch_size"] != 1
                                      else "Waiting for a compatible render worker.")
                    if reason and not candidate["has_receipts"]:
                        if candidate["error"] != reason:
                            db.execute("UPDATE jobs SET error = ? WHERE id = ?", (reason, candidate["id"]))
                        continue
                    if handoff and not protect_helper and (
                            (helper is None and allow_local and target in ("", "local"))
                            or any(w["id"] == helper for w in workers)):
                        active, _ = handoff
                        with smart_rebalance_lock:
                            if active["_resize_pending"].is_set():
                                handoff = None
                                break
                            active["_smart_allocation"].reserve_helper()
                            active["_handoff_pending"].clear()
                        handoff = None
                    job = dict(candidate)
                    job["_routing"] = routing
                    with smart_rebalance_lock:
                        profiles = smart_handoffs.pop(job["id"], {})
                        job["_smart_publication"] = sample_publication.pop(job["id"], {})
                    if job["batch_size"] == -1:
                        job["_smart_handoff_profiles"] = profiles
                    job["_allow_local"] = allow_local
                    job["_local_paused_at_start"] = (not (routing and "local" in routing["excluded"]) and not target and local_free and not allow_local
                                                     and platform_name() in SUPPORTED_PLATFORMS)
                    queue_state.transition(db, "start", job["id"])
                    job["_workers"] = workers
                    pairing.active_jobs.add(job["id"])
                    break
        except sqlite3.Error as exc:
            if job:
                pairing.active_jobs.discard(job["id"])
            if not pairing.dispatch_blocked:
                print(f"Dispatch waiting for queue storage: {exc}", flush=True)
            pairing.dispatch_blocked = True
            shutdown.wait(.5)
            continue
        pairing.wait_reasons = reasons
        pairing.dispatch_blocked = False
        with smart_rebalance_lock:
            for active, _ in offers:
                if not handoff or active is not handoff[0]:
                    active["_smart_allocation"].reserve_helper()
                    active["_handoff_pending"].clear()
            if handoff:
                active, offer = handoff
                if not active["_resize_pending"].is_set():
                    active["_smart_allocation"].reserve_helper((offer[1],))
                    active["_handoff_pending"].set()
        if not job:
            shutdown.wait(.1 if handoff else .5)
            continue
        running[job["id"]] = job
        job["_thread"] = threading.Thread(target=execute, args=(job,), daemon=True)
        job["_thread"].start()
    for job in running.values():
        job["_thread"].join()


def record_frame(db, job_id, frame, measurement):
    db.execute("INSERT OR REPLACE INTO frame_measurements VALUES (?, ?, ?, ?, ?, ?)",
               (job_id, frame, *measurement))
    db.execute("UPDATE jobs SET retry_count = 0, retry_at = 0 WHERE id = ?", (job_id,))


def sync_folder(folder):
    if os.name == "nt":
        return
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise
    finally:
        os.close(descriptor)


def write_publication_file(path, content):
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    sync_folder(path.parent)


def file_identity(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def smb_publication_path(path):
    """Resolve an explicitly configured mounted subtree to an SMB path."""
    setting = os.environ.get("QUEUETIE_SMB_PUBLICATION")
    if not setting:
        return None
    config = json.loads(setting)
    mount = Path(config["mount"]).resolve()
    if not path.is_relative_to(mount):
        return None
    components = (config["server"], config["share"], *path.relative_to(mount).parts)
    if any(not part or part in (".", "..") or "\\" in part or "/" in part for part in components):
        raise ValueError("Invalid SMB publication path.")
    return config, "\\\\" + "\\".join(components)


@lru_cache(maxsize=4)
def smb_publication_client(server, account):
    try:
        import smbclient
    except ImportError as exc:
        raise OSError("Install the optional smbprotocol client for SMB publication.") from exc
    try:
        secret = subprocess.run(
            ["/usr/bin/security", "find-internet-password", "-s", server, "-a", account, "-r", "smb ", "-w"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=30,
        )
        smbclient.register_session(server, username=account,
                                   password=secret.stdout.decode().removesuffix("\n"),
                                   connection_timeout=10, require_signing=True)
    except (subprocess.SubprocessError, OSError, UnicodeError) as exc:
        raise OSError("Could not authenticate SMB publication. Check the manager's Keychain access.") from exc
    return smbclient


def smb_publication_digest(client, path):
    digest = hashlib.sha256()
    try:
        with client.open_file(path, mode="rb") as stream:
            for block in iter(lambda: stream.read(1024**2), b""):
                digest.update(block)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return None
        raise
    return digest.hexdigest()


def copy_frame_with_digest(source, destination):
    digest = hashlib.sha256()
    for block in iter(lambda: source.read(1024**2), b""):
        destination.write(block)
        digest.update(block)
    return digest.hexdigest()


def stage_frame_publication(folder, frame, attempt, output, preview, target, measurement):
    mode = 0o600 if target is not None else 0o666
    if target is None:
        target = folder / output.name
    if not target.is_absolute():
        raise ValueError(f"{renderer.DISPLAY_NAME} output path is not absolute: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    pending = folder / f"frame_{frame:04d}.publishing"
    stage = target.with_name(f".queuetie-{attempt}-{frame:04d}")
    record = dict(attempt=attempt, frame=frame, target=str(target), stage=str(stage),
                  measurement=measurement, identity=None)

    if os.path.lexists(target):
        overwrite = requeue_output_policy(folder).get("overwrite", False)
        if not overwrite or target.is_symlink() or not target.is_file():
            raise ValueError(f"Output already exists: {target}. Review the destination or requeue with overwrite enabled.")
        record["replaces"] = file_identity(target)
    # Journal the stage identity before linking so recovery can recognize either name.
    write_publication_file(pending, json.dumps(record))
    with (
        open(stage, "xb", opener=lambda path, flags: os.open(path, flags, mode)) as stream,
        output.open("rb") as source,
    ):
        checksum = copy_frame_with_digest(source, stream)
        stream.flush()
        os.fsync(stream.fileno())
    if preview != output and preview.is_file():
        preview.replace(pending.with_suffix(".preview"))
    record["identity"] = file_identity(stage)
    record["sha256"] = checksum
    smb = smb_publication_path(stage)
    if smb and "replaces" not in record:
        config, _ = smb
        smb_publication_client(config["server"], config["account"])
        record["smb_rename"] = True
    write_publication_file(pending, json.dumps(record))
    return pending, record


def install_frame_publication(stage, target):
    smb = smb_publication_path(stage)
    if smb:
        config, source = smb
        _, destination = smb_publication_path(target)
        client = smb_publication_client(config["server"], config["account"])
        try:
            client.rename(source, destination)
        except OSError as exc:
            if exc.errno == errno.EEXIST:
                raise ValueError(f"Output already exists: {target}. The existing file was kept.") from exc
            raise
        return
    try:
        try:
            os.link(stage, target)
        except OSError as exc:
            if sys.platform == "win32" and getattr(exc, "winerror", None) in (1, 50):
                os.rename(stage, target)
            elif sys.platform == "darwin" and exc.errno in (errno.ENOTSUP, errno.ENOSYS):
                import ctypes

                rename_exclusive = ctypes.CDLL(None, use_errno=True).renamex_np
                rename_exclusive.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
                rename_exclusive.restype = ctypes.c_int
                # RENAME_EXCL from Darwin's stdio.h.
                if rename_exclusive(os.fsencode(stage), os.fsencode(target), 0x00000004):
                    code = ctypes.get_errno()
                    if code in (errno.ENOTSUP, errno.ENOSYS):
                        raise ValueError(
                            f"Storage cannot safely publish to {target}. Choose a destination that supports "
                            "atomic creation without overwrite."
                        ) from exc
                    raise OSError(code, os.strerror(code), str(target))
            else:
                raise
        else:
            stage.unlink()
    except FileExistsError as exc:
        raise ValueError(f"Output already exists: {target}. Keep the original and submit to a new versioned path.") from exc
    sync_folder(target.parent)


def finish_frame_publication(db, pending, record):
    if "sha256" in record:
        write_publication_file(pending.with_suffix(".sha256"), record["sha256"])
    preview = pending.with_suffix(".preview")
    if preview.is_file():
        preview.replace(pending.with_suffix(".png"))
    if Path(record["target"]) != pending.with_suffix(".png"):
        write_publication_file(pending.with_suffix(".output"), record["target"])
    record_frame(db, pending.parent.name, record["frame"], record["measurement"])
    queue_storage.publish_frame_grant(db, record["attempt"], record["frame"])


def recover_frame_publication(pending, record):
    target, stage = Path(record["target"]), Path(record["stage"])
    attempt, frame = record["attempt"], record["frame"]
    stage_names = (f".queuetie-{attempt}-{frame:04d}", f".queuetie-{attempt}")
    if not re.fullmatch(r"[a-f0-9]{32}", attempt) or stage.parent != target.parent or stage.name not in stage_names:
        raise ValueError("Invalid publication stage")
    if record["identity"] and not target.parent.is_dir():
        raise FileNotFoundError(errno.ENOENT, "Waiting for the publication folder to return", target.parent)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        grant = queue_storage.frame_grant(db, pending.parent.name, frame, attempt)
        if grant and grant["state"] in ("Local", "Received") and grant["attempt_state"] in ("Running", "Interrupted"):
            if record.get("smb_rename"):
                smb = smb_publication_path(target)
                if not smb:
                    raise OSError("Restore the configured SMB publication mapping to recover the frame.")
                config, remote = smb
                client = smb_publication_client(config["server"], config["account"])
                _, remote_stage = smb_publication_path(stage)
                installed = (smb_publication_digest(client, remote_stage) is None
                             and smb_publication_digest(client, remote) == record["sha256"])
            else:
                installed = record["identity"] and file_identity(target) == record["identity"]
            if installed:
                finish_frame_publication(db, pending, record)
        try:
            stage.unlink(missing_ok=True)
        except NotADirectoryError:
            pass
        pending.with_suffix(".preview").unlink(missing_ok=True)
    pending.unlink(missing_ok=True)


def complete_publication(pending, target):
    preview = pending.with_suffix(".preview")
    if preview.is_file():
        preview.replace(pending.with_suffix(".png"))
    reference = pending.with_suffix(".output")
    temporary = pending.with_suffix(".reference")
    temporary.write_text(str(target), encoding="utf-8")
    temporary.replace(reference)
    pending.unlink()


def lan_address():
    # A UDP connect selects the interface without sending a packet.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(("192.0.2.1", 9))
        address = route.getsockname()[0]
    ip = ipaddress.IPv4Address(address)
    if ip.is_loopback or ip.is_link_local or not ip.is_private:
        raise ValueError("Connect this computer to a private network first")
    return address


NETWORK_DEFAULTS = dict(discovery=False, strict=False, worker_host="", team_host="", certificate="", private_key="")
NETWORK_ENV = dict(discovery="QUEUETIE_DISCOVERY", strict="QUEUETIE_STRICT_PAIRING",
                   worker_host="QUEUETIE_WORKER_HOST", team_host="QUEUETIE_TEAM_HOST",
                   certificate="QUEUETIE_TLS_CERT", private_key="QUEUETIE_TLS_KEY")


def validate_network_fields(settings, overrides=()):
    if not isinstance(settings, dict) or settings.keys() != NETWORK_DEFAULTS.keys():
        raise ValueError("Provide the network settings shown in the form.")
    for name in ("strict", "discovery"):
        if type(settings[name]) is not bool:
            raise ValueError("Choose whether to enable discovery and individual worker pairing.")
    for name in ("worker_host", "team_host"):
        if name in overrides:
            continue
        value = settings[name]
        if not isinstance(value, str) or (value and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", value)):
            raise ValueError("Enter a hostname or IPv4 address without a port, path, or scheme.")
    for name in ("certificate", "private_key"):
        if name in overrides:
            continue
        value = settings[name]
        if (not isinstance(value, str) or len(value) > 4096 or
                (value and (not Path(value).is_absolute() or any(ord(char) < 32 for char in value)))):
            raise ValueError("Enter absolute local paths for the certificate and private key.")


def worker_tls(settings):
    cert, key = settings["certificate"], settings["private_key"]
    if not cert and not key:
        return None
    if not cert or not key or not settings["worker_host"]:
        raise ValueError("HTTPS needs a worker hostname, certificate, and private key.")
    if not Path(cert).is_file() or not Path(key).is_file():
        raise ValueError("The HTTPS certificate and private key must be files on this computer.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(cert, key, password="")
    except (OSError, ValueError) as exc:
        raise ValueError("Could not load the HTTPS certificate and key. Use a matching certificate and an unencrypted PEM key.") from exc
    return context


def windows_worker_certificate(cert, key, host):
    # Windows PowerShell 5.1 and .NET Framework 4.7.2+. No trust-store changes.
    script = r"""
$ErrorActionPreference = 'Stop'
$params = [Security.Cryptography.CngKeyCreationParameters]::new()
$params.ExportPolicy = [Security.Cryptography.CngExportPolicies]::AllowPlaintextExport
$key = [Security.Cryptography.CngKey]::Create([Security.Cryptography.CngAlgorithm]::ECDsaP256, $null, $params)
$signer = [Security.Cryptography.ECDsaCng]::new($key)
$request = [Security.Cryptography.X509Certificates.CertificateRequest]::new('CN=queuetie worker host', $signer, [Security.Cryptography.HashAlgorithmName]::SHA256)
$san = [Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
$ip = $null
if ([Net.IPAddress]::TryParse($env:QT_HOST, [ref]$ip)) { $san.AddIpAddress($ip) } else { $san.AddDnsName($env:QT_HOST) }
$request.CertificateExtensions.Add($san.Build())
$oids = [Security.Cryptography.OidCollection]::new()
[void]$oids.Add([Security.Cryptography.Oid]::new('1.3.6.1.5.5.7.3.1'))
$request.CertificateExtensions.Add([Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]::new($oids,$false))
$now = [DateTimeOffset]::UtcNow
$cert = $request.CreateSelfSigned($now.AddMinutes(-5), $now.AddDays(1825))
function Write-Pem($path, $kind, $bytes) {
    $payload = [Convert]::ToBase64String($bytes, [Base64FormattingOptions]::InsertLineBreaks)
    [IO.File]::WriteAllLines($path, [string[]]@("-----BEGIN $kind-----", $payload, "-----END $kind-----"), [Text.Encoding]::ASCII)
}
Write-Pem $env:QT_CERT 'CERTIFICATE' $cert.RawData
Write-Pem $env:QT_KEY 'PRIVATE KEY' ($key.Export([Security.Cryptography.CngKeyBlobFormat]::Pkcs8PrivateBlob))
"""
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                       env=dict(os.environ, QT_HOST=host, QT_CERT=str(cert), QT_KEY=str(key)),
                       check=True, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Windows could not create the queue identity. Check that Windows PowerShell is allowed.") from exc


class NetworkSettings:
    def __init__(self, path, advertised_host):
        self.path = path
        self.lock = threading.RLock()
        self.saved = NETWORK_DEFAULTS.copy()
        self.error = ""
        self.saved_since_start = False
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            validate_network_fields(saved)
            self.saved = saved
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.error = "Saved network settings could not be read. Save the settings again and restart queuetie."
        overrides = {}
        for field, variable in NETWORK_ENV.items():
            if variable in os.environ:
                value = os.environ[variable]
                overrides[field] = value == "1" if type(NETWORK_DEFAULTS[field]) is bool else value
        if advertised_host is not None:
            overrides["worker_host"] = advertised_host
        self.overrides = overrides
        self.active = self.saved | overrides

    def status(self, pairing):
        with self.lock:
            settings = self.saved | self.overrides
            return dict(settings=settings, managed=list(self.overrides),
                        restart=bool(settings != self.active or (self.saved_since_start and pairing.setup_error)),
                        discovery_active=pairing.discovery_active,
                        recovery_active=bool(pairing.recovery_enabled and pairing.discovery_thread and
                                             pairing.discovery_thread.is_alive()),
                        automatic_https=self.generated(settings),
                        trust_code=pairing.certificate_pin if pairing.discovery_active else "",
                        error=pairing.setup_error or pairing.discovery_error)

    def generated(self, settings):
        cert, key = Path(settings["certificate"]), Path(settings["private_key"])
        return (cert.name == "host.pem" and key.name == "host-key.pem" and key.parent == cert.parent
                and cert.parent.name.startswith(".worker-https-") and cert.parent.parent == self.path.parent)

    def setup_https(self, worker_address):
        with self.lock:
            settings = self.saved | self.overrides
            if {"discovery", "strict", "worker_host", "certificate", "private_key"} & self.overrides.keys():
                raise ValueError("Automatic setup is unavailable while worker network settings are set at launch.")
            if (settings["certificate"] or settings["private_key"]) and not self.generated(settings):
                raise ValueError("This queue already uses custom HTTPS. Keep those settings or remove them first.")
            host = settings["worker_host"] or (worker_address if worker_address not in (None, "0.0.0.0", "")
                                               else lan_address())
            settings.update(worker_host=host, strict=True, discovery=True)
            validate_network_fields(settings)
            if self.generated(settings):
                self.save(settings)
                return
            openssl = shutil.which("openssl")
            if os.name != "nt" and not openssl:
                raise ValueError("Automatic setup needs OpenSSL on this computer. Existing HTTPS files can be used in advanced settings.")
            directory = Path(tempfile.mkdtemp(prefix=".worker-https-", dir=self.path.parent))
            cert, key, config = (directory / name for name in ("host.pem", "host-key.pem", "openssl.cnf"))
            kind = "IP" if re.fullmatch(r"[0-9.]+", host) else "DNS"
            try:
                if os.name == "nt":
                    windows_worker_certificate(cert, key, host)
                else:
                    config.write_text(
                        "[req]\nprompt = no\ndistinguished_name = subject\nx509_extensions = extensions\n"
                        f"[subject]\nCN = queuetie worker host\n[extensions]\nsubjectAltName = {kind}:{host}\n"
                        "basicConstraints = critical,CA:false\nextendedKeyUsage = serverAuth\n", encoding="utf-8")
                    try:
                        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256",
                                        "-days", "1825", "-config", str(config), "-out", str(cert), "-keyout", str(key)],
                                       check=True, capture_output=True, timeout=15)
                    except subprocess.SubprocessError as exc:
                        raise ValueError("Could not create secure worker links using OpenSSL.") from exc
                key.chmod(0o600)
                config.unlink(missing_ok=True)
                settings.update(certificate=str(cert), private_key=str(key))
                worker_tls(settings)
            except BaseException:
                shutil.rmtree(directory, ignore_errors=True)
                raise
            # Keep the generated files if the settings replacement succeeds
            # and the subsequent directory sync is interrupted.
            self.save(settings)

    def save(self, settings):
        validate_network_fields(settings, self.overrides)
        if any(settings[field] != value for field, value in self.overrides.items()):
            raise ValueError("Settings managed at launch cannot be changed here.")
        effective = settings | self.overrides
        tls = worker_tls(effective)
        if effective["discovery"] and not (effective["strict"] and tls):
            raise ValueError("Discovery requires individual worker pairing and HTTPS.")
        with self.lock:
            saved = settings | {field: self.saved[field] for field in self.overrides}
            write_publication_file(self.path, json.dumps(saved) + "\n")
            self.saved = saved
            self.saved_since_start = True


class Pairing:
    def __init__(self, address, port, secret, network=None):
        self.address, self.port, self.secret = address, port, secret
        self.explicit_bind = address
        self.listeners = {}
        self.instance_id = uuid4().hex
        self.manager = None
        self.recovery_stop = threading.Event()
        self.recovery_thread = None
        self.setup_error = network.error if network else ""
        settings = network.active if network else NETWORK_DEFAULTS
        self.advertised_host = settings["worker_host"]
        self.strict = settings["strict"]
        self.tls = None
        self.certificate_pin = ""
        try:
            self.tls = worker_tls(settings)
            if self.tls and network and network.generated(settings):
                certificate = Path(settings["certificate"]).read_text(encoding="ascii")
                self.certificate_pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificate)).hexdigest()
            if settings["discovery"] and not (self.strict and self.tls) and network and "discovery" not in network.overrides:
                raise ValueError("Discovery requires individual worker pairing and HTTPS.")
        except (OSError, ValueError) as exc:
            if network and {"certificate", "private_key"} <= network.overrides.keys():
                raise RuntimeError(str(exc)) from exc
            self.setup_error = str(exc)
        self.key_file = ROOT / "worker-key"
        self.broker = Broker(self.update_lease)
        self.active_jobs = set()
        self.running_jobs = {}
        self.forecast_local_device = None
        self.forecast_lock = threading.Lock()
        self.forecast_snapshot = None
        self.active_sizes = {}
        self.replanning = {}
        self.handoff_pending = {}
        self.wait_reasons = {}
        self.capacity_pending = False
        self.pending_finalizations = set()
        self.dispatch_blocked = os.environ.get("QUEUETIE_START_DRAINED") == "1"
        self.draining = False
        self.backup_gate = threading.Lock()
        self.reviews = {}
        self.backup_active = False
        self.posts_in_progress = 0
        self.listener = None
        self.lock = threading.Lock()
        self.discovery_stop = threading.Event()
        self.discovery_thread = None
        self.discovery_error = ""
        self.nearby_enabled = bool(self.strict and self.tls and settings["discovery"] and not self.setup_error)
        self.nearby = {}
        self.automatic_host = bool(network and network.generated(settings) and "worker_host" not in network.overrides
                                   and re.fullmatch(r"[0-9.]+", settings["worker_host"]))
        self.recovery_enabled = bool(self.certificate_pin and os.environ.get("QUEUETIE_RECOVERY", "1") != "0")

    @property
    def discovery_active(self):
        return bool(self.nearby_enabled and self.discovery_thread and self.discovery_thread.is_alive())

    def descriptor(self):
        with database() as db:
            identifier = db.execute("SELECT value FROM notification_identity WHERE name='queue'").fetchone()[0]
        team = self.manager.team if self.manager else None
        return {"version": 1, "queue_id": identifier, "instance_id": self.instance_id,
                "team_port": team.secure_port if team else None}

    def interfaces(self):
        return [self.explicit_bind] if self.explicit_bind else private_interface_addresses()

    def refresh_interfaces(self):
        addresses = self.interfaces()
        if not addresses:
            return  # Keep live sockets during a transient loss of the route.
        with self.lock:
            if not self.listener:
                return
            port = self.listener.server_port
            for address in addresses:
                if address not in self.listeners:
                    try:
                        listener = serve_workers(address, port, self.secret, self.broker,
                            self.authorize_worker if self.strict else None, self.tls,
                            self.nearby_request if self.nearby_enabled else None)
                    except OSError:
                        continue
                    listener.connection_descriptor = self.descriptor
                    self.listeners[address] = listener
            current = [address for address in addresses if address in self.listeners]
            if not current:
                return
            self.listener = self.listeners[current[0]]
            self.address = self.listener.server_address[0]
            retired = [self.listeners.pop(address) for address in list(self.listeners) if address not in addresses]
        for listener in retired:
            listener.shutdown()
            listener.server_close()
        if self.manager:
            self.manager.team.refresh(self.manager, private_interface_addresses() if self.explicit_bind == "0.0.0.0" else addresses)

    def maintain_interfaces(self):
        while not self.recovery_stop.wait(3):
            try:
                if self.listener:
                    self.refresh_interfaces()
                else:
                    self.enable()
            except (OSError, ValueError, sqlite3.Error):
                self.discovery_error = "Network recovery is waiting for an available private interface."

    def nearby_workers(self):
        self.nearby = {key: entry for key, entry in self.nearby.items() if entry["expires"] > monotonic()}
        return [{"id": key, "name": entry["name"], "ready": bool(entry["code"]), "match": entry["match"]}
                for key, entry in self.nearby.items()]

    def nearby_request(self, path, data):
        identifier = data.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
            return 400, {"error": "Invalid nearby pairing request"}
        with self.lock:
            self.nearby_workers()
            if path == "/nearby/request":
                name, worker = data.get("name"), data.get("worker")
                if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9 ._-]{1,63}", name)
                        or not isinstance(worker, str) or not re.fullmatch(r"[a-f0-9]{32}", worker)):
                    return 400, {"error": "Invalid worker name or identity"}
                if identifier in self.nearby or len(self.nearby) >= 32:
                    return 409, {"error": "Too many pending requests. Try again shortly."}
                desktop = data.get("desktop") is True
                if desktop and not self.certificate_pin:
                    return 400, {"error": "Use a pairing link for custom HTTPS."}
                match = pairing_match(self.certificate_pin, identifier, worker) if desktop else ""
                self.nearby[identifier] = dict(name=name, worker=worker, match=match, expires=monotonic() + 180,
                                               code=None, attempts=0)
                return 201, {"ok": True}
            entry = self.nearby.get(identifier)
            if not entry or data.get("worker") != entry["worker"]:
                return 404, {"error": "Pairing request expired. Start again."}
            if not entry["code"]:
                return 409, {"error": "Ask your administrator to set a passcode first."}
            code = data.get("code")
            if not isinstance(code, str) or not hmac.compare_digest(
                    entry["code"], hashlib.sha256(code.encode()).digest()):
                entry["attempts"] += 1
                if entry["attempts"] >= 5:
                    del self.nearby[identifier]
                    return 404, {"error": "Too many attempts. Start again."}
                return 403, {"error": "Incorrect passcode. Try again."}
            token = secrets.token_urlsafe(32)
            with database() as db:
                db.execute("INSERT INTO worker_tokens VALUES (?, ?, ?, 0)",
                           (hashlib.sha256(token.encode()).hexdigest(), entry["worker"], time()))
            del self.nearby[identifier]
            return 200, {"token": token}

    def approve_nearby(self, data):
        identifier, code = data.get("id"), data.get("code")
        if not isinstance(identifier, str) or not isinstance(code, str) or not re.fullmatch(r"[0-9]{8}", code):
            raise ValueError("Set an eight-digit passcode.")
        with self.lock:
            self.nearby_workers()
            if identifier not in self.nearby:
                raise ValueError("Pairing request expired. Ask the worker to try again.")
            self.nearby[identifier]["code"] = hashlib.sha256(code.encode()).digest()

    @staticmethod
    def update_lease(task, worker, action, frame):
        receipt = None
        if action == "receive":
            sync_folder(task.output if task.batch else task.output.parent)
            receipt = task.receipt(frame)
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            return queue_storage.update_frame_lease(db, task.token, worker, action, time(), task.lease_seconds,
                                                    frame, receipt)

    def listed_workers(self):
        if not self.strict:
            return self.broker.snapshot()
        with database() as db:
            paired = [row[0] for row in db.execute(
                "SELECT DISTINCT worker_id FROM worker_tokens WHERE worker_id != '' AND revoked = 0")]
        return self.broker.snapshot(paired)

    def authorize_worker(self, token, identity):
        digest = hashlib.sha256(token.encode()).hexdigest()
        with database() as db:
            row = db.execute("SELECT worker_id, expires, revoked FROM worker_tokens WHERE hash = ?", (digest,)).fetchone()
            if not row or row["revoked"]:
                return False
            if row["worker_id"]:
                return row["worker_id"] == identity
            if row["expires"] < time():
                return False
            db.execute("UPDATE worker_tokens SET worker_id = ? WHERE hash = ? AND worker_id = '' AND revoked = 0 AND expires >= ?",
                       (identity, digest, time()))
            claim = db.execute("SELECT worker_id, revoked FROM worker_tokens WHERE hash = ?", (digest,)).fetchone()
            return claim["worker_id"] == identity and not claim["revoked"]

    def enable(self):
        with self.lock:
            if self.setup_error:
                raise ValueError(self.setup_error)
            if not self.listener:
                address = self.address or lan_address()
                secret = self.secret
                if not secret:
                    if self.key_file.is_file():
                        secret = self.key_file.read_text(encoding="utf-8").strip()
                    else:
                        secret = secrets.token_urlsafe(32)
                        with os.fdopen(os.open(self.key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as key:
                            key.write(secret)
                authorize = self.authorize_worker if self.strict else None
                self.listener = serve_workers(address, self.port, secret, self.broker, authorize, self.tls,
                                              self.nearby_request if self.nearby_enabled else None)
                self.listener.connection_descriptor = self.descriptor
                self.listeners[address] = self.listener
                self.address, self.secret = address, secret
            if self.advertised_host and not self.automatic_host:
                address = self.advertised_host
            elif self.address in ("0.0.0.0", "127.0.0.1"):
                address = lan_address() if self.address == "0.0.0.0" else self.address
            else:
                address = self.address
            prefix = "https" if self.tls else "http"
            endpoint = f"{prefix}://{address}:{self.listener.server_port}/"
            if (self.nearby_enabled or self.recovery_enabled) and not self.discovery_thread:
                probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    probe.bind(("127.0.0.1" if self.address == "127.0.0.1" else "0.0.0.0", DISCOVERY_PORT))
                except OSError as exc:
                    probe.close()
                    self.discovery_error = "Discovery could not start. Check that UDP port 8767 is available."
                    print(f"Worker discovery unavailable: {exc}", flush=True)
                else:
                    self.discovery_error = ""
                    def current_endpoint():
                        host = self.advertised_host if self.advertised_host and not self.automatic_host else self.address
                        return f"{prefix}://{host}:{self.listener.server_port}/"
                    self.discovery_thread = threading.Thread(target=answer_discovery,
                        args=(probe, current_endpoint, self.discovery_stop),
                        kwargs={"recovery": (lambda peer: self.listener.server_port) if self.recovery_enabled else None,
                                "pairing_enabled": lambda: self.nearby_enabled}, daemon=True)
                    self.discovery_thread.start()
            if self.recovery_enabled and not self.recovery_thread:
                self.recovery_thread = threading.Thread(target=self.maintain_interfaces, daemon=True)
                self.recovery_thread.start()
            return endpoint

    def link(self):
        endpoint = self.enable()
        token = self.secret
        if self.strict:
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode()).hexdigest()
            with database() as db:
                db.execute("DELETE FROM worker_tokens WHERE worker_id = '' AND expires < ?", (time(),))
                db.execute("INSERT INTO worker_tokens VALUES (?, '', ?, 0)", (digest, time() + 600))
        pin = f"&sha256={self.certificate_pin}" if self.certificate_pin else ""
        return f"{endpoint}#{quote(token, safe='')}{pin}"


def parse_batch_size(params):
    raw = params.get("value", [""])[0]
    if raw in ("smart", "-1"):
        return -1
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 5 or int(raw) > 10000:
        raise ValueError("Choose Smart, enter 0 for unlimited, or enter a task size from 1 to 10,000")
    return int(raw)


def parse_super_smart(params):
    raw = params.get("super_smart")
    if raw is None:
        return None
    if raw not in (["0"], ["1"], ["false"], ["true"]):
        raise ValueError("Choose whether Super Smart is enabled.")
    return raw[0] in ("1", "true")


def parse_priority(params):
    value = params.get("priority", ["0"])[0]
    if value not in ("-1", "0", "1"):
        raise ValueError("Choose low, normal, or high priority.")
    return int(value)


def studio_destination(root, job_id, submitted_path):
    if not root:
        return submitted_path
    folder = Path(root).resolve() / job_id
    if not submitted_path or submitted_path.endswith(("/", "\\")):
        return str(folder) + os.sep
    filename = PureWindowsPath(submitted_path).name
    if filename in ("", ".", ".."):
        raise ValueError("Invalid output filename")
    return str(folder / filename)


def job_progress(identifier, pairing, *, analysis=False):
    with database() as db:
        job = db.execute("SELECT * FROM jobs WHERE id = ?", (identifier,)).fetchone()
        if job is None:
            return None
        measured = db.execute("""SELECT worker, COUNT(*) AS completed, AVG(seconds) AS average_seconds
                                 FROM frame_measurements WHERE job_id = ? GROUP BY worker ORDER BY worker""",
                              (identifier,)).fetchall()
        local = db.execute("SELECT frames FROM attempts WHERE job_id = ? AND state = 'Running' AND executor = 'Manager'",
                           (identifier,)).fetchall()
        granted_tasks = db.execute("""
            SELECT grant.frame, attempt.task_id FROM frame_grants AS grant
            JOIN attempts AS attempt ON grant.attempt_id = attempt.id
            WHERE grant.job_id = ? ORDER BY grant.frame
        """, (identifier,)).fetchall() if job["batch_size"] != 1 else []
        if analysis and job["mode"] == "full" and (job["super_smart"] or job["sample_plan"] is not None):
            observations = analysis_measurements(db, job)
            forecasts = dict(db.execute("SELECT frame, seconds FROM frame_forecasts WHERE job_id=?",
                                        (identifier,)).fetchall())
        else:
            analysis = False
    completed = {int(name[6:-4]) for name in frame_files(ROOT / identifier)}
    active = {}
    if job["state"] == "Rendering":
        for row in local:
            active.setdefault("Manager", set()).update(json.loads(row["frames"]))
        with pairing.broker.lock:
            for task, _ in pairing.broker.assignments.values():
                if (task.scene.parent.name == identifier and task.worker and not task.done
                        and not task.failed and task.expires > monotonic()):
                    active.setdefault(task.worker_name, set()).update(task.batch or (task.frame,))
    assigned = set().union(*active.values()) if active else set()
    machines = {row["worker"]: dict(row) for row in measured}
    for name, frames in active.items():
        machine = machines.setdefault(name, {"worker": name, "completed": 0, "average_seconds": None})
        machine["active"] = sorted(frames - completed)
    planned = job_frames(job)
    tasks = []
    if job["batch_size"] != 1:
        by_frame = {frame: name for name, frames in active.items() for frame in frames}
        if granted_tasks or job["batch_size"] == -1:
            groups = {}
            for row in granted_tasks:
                groups.setdefault(row["task_id"], []).append(row["frame"])
            covered = {row["frame"] for row in granted_tasks}
            task_frames = list(groups.values())
            if job["batch_size"] != -1 and len(covered) < len(planned):
                task_frames.extend([f for f in group if f not in covered] for group in job_tasks(job)
                                   if not covered.issuperset(group))
                task_frames.sort(key=lambda group: group[0])
        else:
            task_frames = job_tasks(job)
        for frames in task_frames:
            assigned_workers = sorted({by_frame[frame] for frame in frames if frame in by_frame and frame not in completed})
            tasks.append({"start": frames[0], "end": frames[-1], "total": len(frames),
                          "frames": frames if frames[-1] - frames[0] + 1 != len(frames) else None,
                          "completed": sum(frame in completed for frame in frames), "workers": assigned_workers})
    result = {"total": len(planned), "completed": len(completed), "tasks": tasks,
              "waiting": [frame for frame in planned if frame not in completed and frame not in assigned],
              "machines": list(machines.values())}
    if analysis:
        costs = FrameCosts(planned, observations)
        sample_plan = set(json.loads(job["sample_plan"] or "[]"))
        calibration = set(json.loads(job["calibration_frames"] or "[]"))
        sample_frames = sample_plan | calibration
        assignments = {frame: name for name, frames in active.items() for frame in frames}
        values = []
        for frame in planned:
            work, evidence, confidence = costs.estimate(frame)
            measurement = observations.get(frame)
            values.append({
                "frame": frame, "work": round(work, 3) if evidence != "unknown" else None,
                "evidence": evidence, "confidence": round(confidence, 2),
                "worker": measurement[0] if measurement else assignments.get(frame),
                "forecast": forecasts.get(frame), "seconds": measurement[2] if measurement else None,
            })
        revision = hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()[:16]
        result["analysis"] = {"revision": revision, "frames": values, "pattern": costs.pattern,
                              "samples": len(sample_frames & completed), "planned": len(sample_frames)}
    return result


def delete_job(identifier, pairing):
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        return 404, {"error": "Job not found"}
    folder = ROOT / identifier
    retired = ROOT / ".deleted-jobs" / identifier
    moved = False
    try:
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state, accepted_at FROM jobs WHERE id = ?", (identifier,)).fetchone()
            if row is None:
                return 404, {"error": "Job not found"}
            if not queue_state.can_delete(row["state"], identifier in pairing.active_jobs):
                return 409, {"error": "Pause or abort the job and wait for its current work to stop before deleting."}
            if not db.execute("SELECT 1 FROM render_history WHERE job_id = ?", (identifier,)).fetchone():
                save_job_history(db, identifier)
            if folder.exists():
                retired.parent.mkdir(exist_ok=True)
                folder.replace(retired)
                moved = True
            queue_storage.delete_job_rows(db, identifier)
    except (OSError, sqlite3.Error):
        if moved:
            retired.replace(folder)
        raise
    if moved:
        shutil.rmtree(retired, ignore_errors=True)
    return 200, {"ok": True}


class RequeueConflict(Exception):
    pass


def recover_requeues(known_jobs):
    shutil.rmtree(ROOT / ".requeue-incoming", ignore_errors=True)
    for marker in ROOT.glob("*/.requeue-pending"):
        folder = marker.parent
        if not re.fullmatch(r"[a-f0-9]{32}", folder.name) or folder.is_symlink():
            continue
        if folder.name in known_jobs:
            marker.unlink()
        else:
            shutil.rmtree(folder)


def recover_deleted_jobs():
    with database() as db:
        for folder in (ROOT / ".deleted-jobs").glob("*"):
            if not re.fullmatch(r"[a-f0-9]{32}", folder.name):
                continue
            if db.execute("SELECT 1 FROM jobs WHERE id = ?", (folder.name,)).fetchone():
                if not (ROOT / folder.name).exists():
                    folder.replace(ROOT / folder.name)
            else:
                shutil.rmtree(folder, ignore_errors=True)


def job_output_folder(job):
    folder = ROOT / job["id"]
    output = folder / "output.json"
    if job["mode"] == "test" or not output.is_file():
        return folder
    configured = json.loads(output.read_text(encoding="utf-8"))
    return Path(configured) if configured.endswith(("/", "\\")) else Path(configured).parent


def desktop_opener():
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "/usr/bin/open"
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return shutil.which("xdg-open")
    return None


def asset_folder_browser(raw):
    system = platform_name()
    if not raw:
        home = Path.home()
        if system == "windows":
            choices = [Path(f"{letter}:/") for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"]
        elif system == "macos":
            choices = [Path("/Volumes"), Path("/"), home]
        else:
            choices = [Path("/mnt"), Path("/media"), Path("/"), home]
        return {"platform": system, "path": "", "parent": "", "folders": [str(path) for path in choices if path.is_dir()]}
    if not absolute(raw, system):
        raise ValueError("Choose an absolute folder path on this computer.")
    folder = Path(raw)
    with os.scandir(folder) as entries:
        children = []
        for entry in entries:
            if len(children) >= 300:
                break
            if not entry.name.startswith(".") and entry.is_dir():
                children.append(entry.path)
    return {"platform": system, "path": str(folder), "parent": str(folder.parent) if folder.parent != folder else "",
            "folders": sorted(children, key=str.casefold)}


TEAM_LOGIN = b"""<!doctype html><meta charset=utf-8><title>Join queuetie</title>
<meta name=viewport content="width=device-width,initial-scale=1">
<h1>Join queuetie</h1><p id="status">Open an invitation from your team host.</p>
<script>
const token = location.hash.slice(1).split("&sha256=")[0];
if (token) {
  history.replaceState(null, '', '/');
  fetch('/team/join', {method:'POST', headers:{'X-Queuetie-Invite':token}})
    .then(res => {if (!res.ok) throw Error(); location.replace('/')})
    .catch(() => document.getElementById('status').textContent = 'This invite is invalid or expired. Ask the host for a new one.');
}
</script>"""
TEAM_COOKIE = "queuetie_team={}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"


WORKSTATION_INVITE_REQUIRED = (
    "Open this invite directly in a browser. To connect it here, ask the host to allow workstation rendering."
)


class TeamAccess:
    def __init__(self, advertised_host, *, require_tls=False):
        self.lock = threading.Lock()
        self.listener = None
        self.invites = {}
        self.advertised_host = advertised_host
        self.require_tls = require_tls
        self.listeners = {}
        self.secure_listener = None
        self.secure_port = None

    def create_listener(self, manager, address, port, secure):
        listener = RenderHTTPServer((address, port), Handler)
        if secure:
            listener.socket = manager.pairing.tls.wrap_socket(listener.socket, server_side=True)
        listener.team = self
        listener.is_team_listener = True
        listener.secure_team_listener = secure
        listener.gateway_key = ""
        for attr in ("pairing", "output_root", "blender_version", "renderer_executable", "studio_update_lock", "studio", "studio_project_outputs", "workstation"):
            setattr(listener, attr, getattr(manager, attr))
        threading.Thread(target=listener.serve_forever, daemon=True).start()
        self.listeners[address, secure] = listener
        return listener

    def enable(self, manager, db):
        if self.listener is not None:
            return
        pairing = manager.pairing
        if self.require_tls and not pairing.tls:
            raise ValueError("Enable HTTPS in Network & pairing and restart the studio before inviting teammates.")
        saved = db.execute("SELECT port FROM team_settings WHERE id = 1").fetchone()
        address = pairing.explicit_bind if pairing.explicit_bind and pairing.explicit_bind != "0.0.0.0" else lan_address()
        listener = self.create_listener(manager, address, saved["port"] if saved else 0, self.require_tls)
        try:
            if not saved:
                db.execute("INSERT INTO team_settings VALUES (1, ?)", (listener.server_port,))
        except sqlite3.Error:
            listener.server_close()
            raise
        self.listener = listener
        if self.require_tls:
            self.secure_listener, self.secure_port = listener, listener.server_port
        elif pairing.certificate_pin:
            db.execute("CREATE TABLE IF NOT EXISTS team_recovery_settings (id INTEGER PRIMARY KEY, port INTEGER NOT NULL)")
            row = db.execute("SELECT port FROM team_recovery_settings WHERE id=1").fetchone()
            secure = self.create_listener(manager, address, row[0] if row else 0, True)
            self.secure_listener, self.secure_port = secure, secure.server_port
            if not row:
                db.execute("INSERT INTO team_recovery_settings VALUES(1,?)", (self.secure_port,))

    def refresh(self, manager, addresses):
        with self.lock:
            if self.listener is None:
                return
            port = self.listener.server_port
            for address in addresses:
                for secure, value in ((self.require_tls, port), (True, self.secure_port)):
                    if value and (address, secure) not in self.listeners:
                        try:
                            self.create_listener(manager, address, value, secure)
                        except OSError:
                            continue
            available = [address for address in addresses if (address, self.require_tls) in self.listeners]
            if not available:
                return
            self.listener = self.listeners[available[0], self.require_tls]
            if self.secure_port:
                self.secure_listener = next((self.listeners[address, True] for address in addresses
                                             if (address, True) in self.listeners), self.secure_listener)
            retired = [self.listeners.pop(key) for key in list(self.listeners) if key[0] not in addresses]
        for listener in retired:
            listener.shutdown()
            listener.server_close()

    def restore(self, manager):
        with self.lock, database() as db:
            if db.execute("SELECT 1 FROM team_members LIMIT 1").fetchone():
                self.enable(manager, db)

    def invite(self, manager, name, role, worker_link=""):
        with self.lock, database() as db:
            self.enable(manager, db)
            now = monotonic()
            self.invites = {key: value for key, value in self.invites.items() if value[2] > now}
            token = secrets.token_urlsafe(32)
            self.invites[token] = (name, role, now + 600, worker_link)
            host, port = self.listener.server_address
            scheme = "https" if self.require_tls else "http"
            pin = manager.pairing.certificate_pin if self.require_tls else ""
            suffix = f"&sha256={pin}" if pin else ""
            return f"{scheme}://{self.advertised_host or host}:{port}/#{token}{suffix}"

    def join(self, token, *, workstation=False):
        with self.lock:
            invite = self.invites.get(token)
            if invite is None:
                return None
            if invite[2] <= monotonic():
                self.invites.pop(token)
                return None
            if workstation and not invite[3]:
                raise ValueError(WORKSTATION_INVITE_REQUIRED)
            session = secrets.token_urlsafe(32)
            digest = hashlib.sha256(session.encode()).hexdigest()
            with database() as db:
                db.execute("INSERT INTO team_members VALUES (?, ?, ?, ?, ?)",
                           (uuid4().hex, digest, *invite[:2], time()))
            self.invites.pop(token)
            return session, invite[3]

    def user(self, cookie):
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie):
            return None
        with database() as db:
            session = db.execute("SELECT name, role FROM team_members WHERE credential_hash = ?",
                                 (hashlib.sha256(cookie.encode()).hexdigest(),)).fetchone()
        return tuple(session) if session else None

    def members(self):
        with database() as db:
            return [dict(row) for row in db.execute("SELECT id, name, role FROM team_members ORDER BY joined, id")]

    def revoke(self, identifier):
        with database() as db:
            return db.execute("DELETE FROM team_members WHERE id = ?", (identifier,)).rowcount

    def stop(self, *, revoke=False):
        with self.lock:
            if revoke:
                with database() as db:
                    db.execute("DELETE FROM team_members")
            listeners, self.listeners = list(self.listeners.values()), {}
            self.listener, self.secure_listener, self.secure_port = None, None, None
            self.invites.clear()
            for listener in listeners:
                listener.shutdown()
                listener.server_close()


def studio_update_path():
    value = os.environ.get("QUEUETIE_STUDIO_UPDATES")
    return Path(value) if value else None


def managed_update_path():
    value = os.environ.get("QUEUETIE_DESKTOP_UPDATES")
    return studio_update_path() or (Path(value) if value else None)


def stage_studio_update(server, root, version):
    from studio_update import save_json, stage, status

    pairing = server.pairing
    previous_drain = pairing.draining
    try:
        stage(root, version)
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            previous_drain = pairing.draining
            pairing.draining = True
        status(root, "draining", version=version)
        while pairing.active_jobs or any(r.state == "checking" for r in list(pairing.reviews.values())):
            sleep(0.5)
        status(root, "restarting", version=version)
        save_json(root / "pending.json", {"version": version})
        server.shutdown()
    except Exception as exc:
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            pairing.draining = previous_drain
        with database() as db:
            from notifications import record
            record(db, "issues", "Manager update failed · check App updates")
        print(f"Manager update failed: {type(exc).__name__}", file=sys.stderr, flush=True)
        message = str(exc) if isinstance(exc, ValueError) else "The update could not be downloaded or staged."
        status(root, "failed", error=message)
    finally:
        server.studio_update_lock.release()



class Handler(BaseHTTPRequestHandler):
    def local_worker(self):
        station = self.server.workstation
        capable = platform_name() in SUPPORTED_PLATFORMS and station.studio_rendering()
        active = self.server.pairing.running_jobs.copy()
        busy = LOCAL_RENDER.locked() or any(
            job.get("_allow_local") and job["worker_target"] in ("", "local")
            and (not job.get("_lanes") or (job["_lanes"][1] is not None and not job["_lanes"][1].done()))
            for job in active.values())
        available = capable and station.available()
        return dict(capable=capable, busy=busy, available=available, ready=available and not busy)

    def team_session_cookie(self, token):
        return TEAM_COOKIE.format(token) + ("; Secure" if self.server.team.require_tls or
            getattr(self.server, "secure_team_listener", False) else "")

    def respond(self, status, data, kind="application/json", *, attachment=None):
        if kind == "application/json":
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.team_client():
            self.send_header("Cache-Control", "no-store")
            if self.command == "GET" and urlsplit(self.path).path == "/" and kind.startswith("text/html"):
                cookie = self.team_cookie()
                if self.server.team.user(cookie):
                    self.send_header("Set-Cookie", self.team_session_cookie(cookie))
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        host, port = self.server.server_address
        supplied = self.headers.get("Host", "").lower()
        if supplied == f"{host}:{port}":
            return True
        advertised = self.server.team.advertised_host if self.team_client() else ""
        return bool(advertised and supplied == f"{advertised.lower()}:{port}")

    def team_client(self):
        return getattr(self.server, "is_team_listener", False)

    def network_settings(self):
        if self.team_client() or self.server.gateway_key:
            self.respond(403, {"error": "Open the dashboard on the managing computer to change network settings."})
            return
        network = self.server.network
        if self.command == "POST":
            if self.headers.get("X-Queuetie-Action") != "network-settings":
                self.respond(403, {"error": "Network updates must come from the dashboard."})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384:
                    raise ValueError("The network settings request is too large or empty.")
                self.connection.settimeout(4)
                settings = json.loads(self.rfile.read(size))
                if settings == {"automatic_https": True}:
                    network.setup_https(self.server.pairing.address)
                else:
                    network.save(settings)
            except json.JSONDecodeError:
                self.respond(400, {"error": "Provide the network settings shown in the form."})
                return
            except ValueError as exc:
                self.respond(400, {"error": str(exc)})
                return
            except OSError:
                self.respond(500, {"error": "Could not save network settings to the queue folder."})
                return
        self.respond(200, network.status(self.server.pairing))

    def team_cookie(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        cookie = cookies.get("queuetie_team")
        return cookie.value if cookie else ""

    def user(self):
        if self.team_client():
            return self.server.team.user(self.team_cookie())
        secret = self.server.gateway_key
        if not secret:
            return ("local", "admin")
        supplied = self.headers.get("X-Queuetie-Gateway", "")
        actor, role = self.headers.get("X-Queuetie-User", ""), self.headers.get("X-Queuetie-Role", "")
        if not hmac.compare_digest(supplied.encode(), secret.encode()) or not actor or len(actor) > 160:
            return None
        if role not in ("viewer", "producer", "artist", "admin"):
            return None
        return actor, role

    def notification_member(self, db):
        queue_id = db.execute("SELECT value FROM notification_identity WHERE name='queue'").fetchone()[0]
        if self.team_client():
            digest = hashlib.sha256(self.team_cookie().encode()).hexdigest()
            member = db.execute("SELECT id FROM team_members WHERE credential_hash=?", (digest,)).fetchone()
            return "team:" + member[0]
        if self.server.gateway_key:
            return "gateway:" + hashlib.sha256((queue_id + self.user()[0]).encode()).hexdigest()
        return "local:" + queue_id

    def forward_team_queue(self, url):
        if self.team_client() or self.server.gateway_key:
            return False
        reads = {"/notifications", "/jobs", "/queue-forecast", "/workers", "/asset-mappings", "/render-settings", "/storage-usage", "/render-analytics", "/job-archive", "/managed-backups", "/attempts", "/activity", "/profiles", "/job-progress", "/preview-presets"}
        writes = {"/upload-check", "/upload-policy", "/notifications", "/delete-job", "/jobs", "/asset-jobs", "/asset-check", "/queue-action", "/requeue", "/stop", "/worker-settings", "/revoke-worker", "/worker-command",
                  "/render-settings", "/scratch", "/storage-cleanup", "/asset-mappings", "/job-archive", "/job-retention", "/managed-backups", "/preview-presets"}
        allowed = (url.path in reads or url.path.startswith(("/files/", "/thumbs/"))) if self.command == "GET" else url.path in writes
        if not allowed:
            return False
        active, queue = self.server.workstation.queue_route()
        expected = self.headers.get("X-Queuetie-Queue")
        if expected is not None and expected != (active or "local"):
            self.respond(409, {"error": "The active queue changed. Wait for the dashboard to refresh."})
            return True
        if not queue:
            return False
        resolver = self.server.workstation.resolver
        if resolver and resolver.enabled and not queue.get("pin") and not resolver.legacy_host:
            self.server.workstation.reconnect()
            self.respond(503, {"error": "Reconnecting to the paired team queue. Wait for its verified address."})
            return True
        headers = {"Cookie": "queuetie_team=" + queue["session"]}
        for key in ("Content-Type", "Content-Length", "X-Queuetie-Action"):
            if key in self.headers:
                headers[key] = self.headers[key]
        try:
            length = int(headers.get("Content-Length", "0"))
        except ValueError:
            self.respond(400, {"error": "Invalid upload length."})
            return True

        def chunks(remaining):
            self.connection.settimeout(30)
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 1024**2))
                if not chunk:
                    raise OSError("Upload ended before the scene arrived")
                remaining -= len(chunk)
                yield chunk

        body = chunks(length) if self.command == "POST" and length > 0 else None
        target = queue["base"] + url.path + ("?" + url.query if url.query else "")
        try:
            request = Request(target, data=body, headers=headers, method=self.command)
            try:
                upstream = worker_endpoint(queue.get("pin", ""))(request, timeout=3 if url.path == "/workers" else 30)
            except HTTPError as exc:
                upstream = exc
        except (OSError, ValueError):
            self.server.workstation.reconnect()
            message = ("Team upload interrupted. Check the queue before retrying. Verify the manager connection and storage."
                       if url.path in ("/jobs", "/asset-jobs") else
                       "The team host is unavailable. Try again when it is back online.")
            self.respond(502, {"error": message})
            return True
        with upstream:
            self.send_response(upstream.code)
            self.send_header("X-Content-Type-Options", "nosniff")
            for key in ("Content-Length", "Content-Type"):
                if key in upstream.headers:
                    self.send_header(key, upstream.headers[key])
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            shutil.copyfileobj(upstream, self.wfile)
        return True

    def manager_ready(self):
        pairing = self.server.pairing
        return (self.server.render_thread.is_alive() and not pairing.dispatch_blocked
                and not pairing.pending_finalizations)

    def do_GET(self):
        if not self.valid_host():
            self.respond(403, {"error": "Use the loopback address"})
            return
        if urlsplit(self.path).path == "/health" and not self.team_client():
            ready = self.manager_ready()
            self.respond(200 if ready else 503, {"ready": ready})
            return
        if not self.user():
            if self.team_client() and urlsplit(self.path).path == "/":
                self.respond(200, TEAM_LOGIN, "text/html; charset=utf-8")
                return
            self.respond(403, {"error": "Connect through the studio’s authorized gateway"})
            return
        url = urlsplit(self.path)
        if self.forward_team_queue(url):
            return
        path = url.path
        if path == "/team/connection":
            if not self.team_client():
                self.respond(404, {"error": "Use the team endpoint."})
            else:
                self.respond(200, {"queue_id": self.server.pairing.descriptor()["queue_id"]})
            return
        if path == "/managed-backups":
            if not self.can_manage_backups():
                self.respond(403, {"error": "Manage backups from the queue host dashboard."})
                return
            operation = parse_qs(url.query).get("operation", [""])[0]
            if operation:
                with MANAGED_BACKUPS.lock:
                    result = MANAGED_BACKUPS.status
                if not result or operation != result["operation"]:
                    self.respond(404, {"error": "This backup operation is no longer available. Refresh the backup list."})
                    return
                self.respond(200, result)
            elif parse_qs(url.query).get("status") == ["1"]:
                self.respond(200, MANAGED_BACKUPS.schedule_status())
            else:
                self.respond(200, MANAGED_BACKUPS.list())
            return
        if path == "/job-archive":
            if self.user()[1] != "admin":
                self.respond(403, {"error": "Only queue administrators can view archive operations."})
                return
            operation = parse_qs(url.query).get("operation", [""])[0]
            with ARCHIVE_REQUEST.lock:
                result = ARCHIVE_REQUEST.status
            if result and result["id"] == operation:
                self.respond(200, result)
            else:
                self.respond(404, {"error": "This archive check expired. Start a new preview."})
            return
        if path == "/render-analytics":
            if self.user()[1] != "admin":
                self.respond(403, {"error": "Only queue administrators can view Analytics."})
                return
            params = parse_qs(url.query)
            period = params.get("period", ["12m"])[0]
            search = params.get("search", [""])[0].strip()
            page = params.get("page", ["0"])[0]
            if period not in {"30d", "90d", "12m", "all"} or not re.fullmatch(r"[0-9]{1,6}", page) or len(search) > 160:
                self.respond(400, {"error": "Choose a valid date range and search term."})
                return
            with database() as db:
                db.execute("BEGIN")
                report = queue_storage.render_analytics(db, period, search, int(page))
            self.respond(200, report)
            return
        if path == "/storage-usage":
            if self.user()[1] != "admin":
                self.respond(403, {"error": "Only queue administrators can view storage usage."})
                return
            refresh = parse_qs(url.query).get("refresh") == ["1"]
            self.respond(200, STORAGE_SCAN.status(refresh, self.server.pairing))
            return
        if path == "/network-settings":
            self.network_settings()
            return
        if path == "/asset-folders" and not self.team_client() and not self.server.gateway_key:
            raw = parse_qs(url.query).get("folder", [""])[0]
            try:
                self.respond(200, asset_folder_browser(raw))
            except (OSError, ValueError):
                self.respond(400, {"error": "This folder could not be opened on this computer. Check the path and mount."})
            return
        if path == "/asset-mappings":
            with database() as db:
                self.respond(200, {"mappings": configured_mappings(db)})
            return
        if path == "/update-drain" and self.user()[1] == "admin":
            pairing = self.server.pairing
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                status = {"draining": pairing.draining, "active": bool(pairing.active_jobs)}
            self.respond(200, status)
            return
        if path == "/desktop-components":
            if self.team_client() or self.server.gateway_key or self.user()[1] != "admin" or self.server.studio:
                self.respond(403, {"error": "Check components on the local workstation."})
                return
            from render_modules.desktop_components import inventory
            self.respond(200, inventory())
            return
        if path == "/update-version":
            # Older desktop supervisors promote a candidate on this response alone.
            if (not self.team_client() and os.environ.get("QUEUETIE_DESKTOP_UPDATES")
                    and os.environ.get("QUEUETIE_START_DRAINED") == "1"
                    and self.server.pairing.draining and not self.manager_ready()):
                self.respond(503, {"error": "Waiting for the scheduler to start."})
                return
            self.respond(200, {"installed": VERSION})
            return
        if path == "/studio-update" and managed_update_path() and not self.team_client() and not self.server.gateway_key:
            from studio_update import read_json

            self.respond(200, read_json(managed_update_path() / "status.json", {"state": "idle"}))
            return
        if path == "/updates":
            result = check_update()
            result["studio_update"] = bool(result.get("studio_update") and managed_update_path()
                                           and not self.team_client() and not self.server.gateway_key)
            self.respond(200, result)
            return
        if path == "/":
            self.respond(200, DASHBOARD.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/blender-extension.zip" and renderer.MODULE_ID == "blender":
            try:
                bundle = blender_extension()
            except OSError:
                self.respond(404, {"error": "Use Install in Blender.zip from the queuetie installer."})
            else:
                self.respond(200, bundle, "application/zip", attachment="Install in Blender.zip")
            return
        if path == "/preview-presets":
            self.respond(200, {"presets": preview_render.presets(ROOT)})
            return
        if path == "/render-settings":
            with database() as db:
                settings = dict(db.execute("""SELECT batch_size, scratch_days, asset_cleanup_days,
                                              super_smart FROM render_settings WHERE id = 1""").fetchone())
                settings["super_smart"] = bool(settings["super_smart"])
                settings["capabilities"] = {"super_smart": True, "preview_renders": renderer.MODULE_ID == "blender"}
                settings["upload_policy"] = upload_policy(db)
                settings["archive_days"] = archive_settings(db)[0]
                settings["managed_backups"] = self.can_manage_backups()
                # Submission and legacy add-ons must never wait for filesystem
                # inventory. Queue storage has its own explicit background scan.
                if parse_qs(url.query).get("summary") != ["1"]:
                    with STORAGE_SCAN.lock:
                        cached = STORAGE_SCAN.result
                        settings["reclaimable_bytes"] = (cached.get("reclaimable_bytes")
                                                           if cached else None)
            settings["legacy_finished_days"] = job_retention()[0]
            settings["finished_days"] = settings["archive_days"] or 0
            if not self.team_client() and not self.server.gateway_key:
                settings["queue_folder"] = str(ROOT)
            self.respond(200, settings)
            return
        if path == "/job-progress":
            params = parse_qs(url.query)
            identifier = params.get("id", [""])[0]
            progress = job_progress(identifier, self.server.pairing, analysis=params.get("analysis") == ["1"])
            self.respond(200 if progress is not None else 404, progress or {"error": "Job not found"})
            return
        if path == "/attempts":
            identifier = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
            with database() as db:
                entries = [dict(row) for row in db.execute(
                    "SELECT executor, frames, state, started FROM attempts WHERE job_id = ? ORDER BY rowid DESC LIMIT 50",
                    (identifier,))]
            self.respond(200, entries)
            return
        if path in ("/design-system.css", "/design-system"):
            filename = "design-system.css" if path.endswith(".css") else "docs/design-system.html"
            self.respond(200, (Path(__file__).parent / filename).read_bytes(),
                         "text/css" if path.endswith(".css") else "text/html")
            return
        if path == "/notification-icon.png":
            self.respond(200, (Path(__file__).parent / "notification-icon.png").read_bytes(), "image/png")
            return
        if path == "/notification-worker.js":
            self.respond(200, (Path(__file__).parent / "notification-worker.js").read_bytes(), "text/javascript")
            return
        if path == "/notifications":
            from notifications import inbox
            with database() as db:
                self.respond(200, {"queue_id": db.execute("SELECT value FROM notification_identity WHERE name='queue'").fetchone()[0], "events": inbox(db, self.notification_member(db), self.user()[1] == "admin")})
            return
        if path == "/activity":
            identifier = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
            with database() as db:
                events = [dict(row) for row in db.execute(
                    "SELECT actor, route, job_id, occurred FROM activity WHERE ? = '' OR job_id = ? "
                    "ORDER BY rowid DESC LIMIT 100", (identifier, identifier))]
            self.respond(200, events)
            return
        if path == "/profiles":
            with database() as db:
                profiles = profile_summary(db)
            self.respond(200, profiles)
            return
        if path == "/workstation" and not self.server.studio and not self.team_client() and not self.server.gateway_key:
            self.respond(200, self.server.workstation.status())
            return
        if path == "/studio-rendering":
            if not self.server.studio or self.team_client() or self.user()[1] != "admin":
                self.respond(403, {"error": "Only the studio administrator can access this setting."})
                return
            self.respond(200, {"enabled": self.server.workstation.studio_rendering()})
            return
        if path == "/queue-forecast":
            pairing = self.server.pairing
            with pairing.forecast_lock:
                cached = pairing.forecast_snapshot
                if cached is None or monotonic() - cached[0] >= 2:
                    workers = pairing.broker.snapshot() if pairing.listener else []
                    with database() as db:
                        summary = queue_forecast(db, pairing, workers, self.local_worker(),
                                                 self.server.blender_version, time())
                    pairing.forecast_snapshot = (monotonic(), summary)
                else:
                    summary = cached[1]
            self.respond(200, summary)
            return
        if path == "/workers":
            pairing = self.server.pairing
            workers = pairing.listed_workers()
            with database() as db:
                issues = {row[0]:row[1] for row in db.execute("""SELECT worker,message FROM device_issues
                    JOIN jobs ON jobs.id=device_issues.job_id WHERE jobs.state IN ('Queued','Rendering')""")}
                names = {row["id"]: row["name"] for row in db.execute(
                    "SELECT id, name FROM jobs WHERE id IN (SELECT value FROM json_each(?))",
                    (json.dumps([w["job_id"] for w in workers if w.get("job_id")]),))}
            for worker in workers:
                worker["device_issue"] = issues.get(worker["id"])
                worker["job_name"] = names.get(worker.get("job_id"))
            nearby = None
            if pairing.discovery_active and self.user()[1] == "admin":
                with pairing.lock:
                    nearby = pairing.nearby_workers()
            with database() as db:
                queue_name = db.execute("SELECT queue_name FROM render_settings WHERE id = 1").fetchone()[0]
            self.respond(200, {"lan_enabled": pairing.listener is not None,
                               "queue_name": queue_name, "manager_app_version": VERSION,
                               "capabilities": {"notifications": True, "super_smart": True, "queue_forecast": True,
                                                "render_analytics": True, "job_archive": True},
                               "can_restart_manager": self.user()[1] == "admin" and not self.team_client(),
                               "secure_team_connections": self.server.team.require_tls,
                               "secure_worker_pairing": bool(pairing.strict and pairing.tls and not pairing.setup_error),
                               "lan_online": any(worker["online"] for worker in workers),
                               "workers": workers, "local_worker": dict(self.local_worker(), device_issue=issues.get("local")), "manager_version": self.server.blender_version,
                               "renderer_name": renderer.DISPLAY_NAME, "renderer_id": renderer.MODULE_ID,
                               "strict_pairing": pairing.strict, "role": self.user()[1],
                               "nearby_workers": nearby,
                               "studio_rendering": ({"enabled": self.server.workstation.studio_rendering(),
                                                     "paused": self.server.workstation.status()["paused"]}
                                                    if self.server.studio else None),
                               "manager_name": os.environ.get("COMPUTERNAME") or socket.gethostname(),
                               "can_open_folder": bool(desktop_opener()) and not self.server.gateway_key and not self.team_client(),
                               "can_invite_team": not self.server.gateway_key and not self.team_client()})
            return
        if path == "/team/members" and not self.team_client() and not self.server.gateway_key:
            self.respond(200, self.server.team.members())
            return
        if path == "/jobs":
            dashboard_summary = parse_qs(url.query).get("summary") == ["1"]
            with database() as db:
                jobs = [dict(row) for row in db.execute("""
                    SELECT jobs.rowid AS sequence, jobs.*,
                           CASE WHEN jobs.state = 'Finished'
                                THEN COALESCE(jobs.accepted_at, stopped.occurred, jobs.archived_at) END AS finished_at
                    FROM jobs
                    LEFT JOIN (
                        SELECT job_id, MAX(occurred) AS occurred FROM activity
                        WHERE route = 'Marked finished' GROUP BY job_id
                    ) AS stopped ON stopped.job_id = jobs.id
                    ORDER BY jobs.rowid DESC
                """)]
                device_issues = {}
                for ident, message in db.execute("SELECT job_id,message FROM device_issues"):
                    device_issues.setdefault(ident, []).append(message)
                output_mappings = configured_mappings(db)
                local_jobs = {row[0] for row in db.execute(
                    "SELECT job_id FROM attempts WHERE state='Running' AND executor='Manager'")}
            pairing = self.server.pairing
            owners = {}
            for worker in pairing.broker.snapshot():
                if worker["job_id"]:
                    owners.setdefault(worker["job_id"], []).append(worker["name"])
            for job in jobs:
                folder = ROOT / job["id"]
                preview = folder / "preview.json"
                job["preview"] = json.loads(preview.read_text(encoding="utf-8")) if preview.is_file() else None
                if job["state"] in ("Queued", "Rendering"):
                    job["device_issues"] = device_issues.get(job["id"], [])
                job["preview_supported"] = renderer.MODULE_ID == "blender"
                job["super_smart"] = bool(job["super_smart"])
                for key in ("sample_plan", "sample_budget", "calibration_frames"):
                    job.pop(key, None)
                if job["state"] == "Rendering":
                    job["assigned_machines"] = (["Manager"] if job["id"] in local_jobs else []) + owners.get(job["id"], [])
                    replan = pairing.replanning.get(job["id"])
                    handoff = pairing.handoff_pending.get(job["id"])
                    job["rebalancing"] = bool((replan and replan.is_set()) or (handoff and handoff.is_set()))
                    job["active_batch_size"] = self.server.pairing.active_sizes.get(job["id"])
                    job["finalizing"] = job["id"] in self.server.pairing.pending_finalizations
                if job["state"] == "Queued":
                    if pairing.draining:
                        job["waiting_for"] = "Queue draining · resume dispatch to start new jobs."
                    elif pairing.dispatch_blocked:
                        job["waiting_for"] = "Dispatch waiting for queue storage."
                    elif job["retry_at"] > time():
                        job["waiting_for"] = "Automatic retry pending."
                    elif pairing.capacity_pending:
                        job["waiting_for"] = "Waiting for active tasks to release capacity."
                    else:
                        job["waiting_for"] = pairing.wait_reasons.get(job["id"], "Waiting for dispatch.")
                job["has_log"] = (folder / "render.log").is_file()
                output = folder / "output.json"
                if output.is_file() and job["mode"] != "test":
                    job["output_path"] = json.loads(output.read_text(encoding="utf-8"))
                job["output_folder"] = str(job_output_folder(job))
                source_platform = platform_name()
                job["output_paths"] = {
                    system: (job["output_folder"] if system == source_platform else
                             mapped_path(job["output_folder"], source_platform, system, output_mappings))
                    for system in PLATFORMS
                }
                job["total"] = len(job_frames(job))
                settled = job["state"] in ("Complete", "Finished")
                if dashboard_summary and settled:
                    try:
                        stamp = folder.stat().st_mtime_ns
                    except OSError:
                        job["frames"] = []
                        if not job["archived_at"]:
                            job["archive_status"] = "unverified"
                    else:
                        job["frames"] = finished_dashboard_frames(folder, stamp)
                        if not job["archived_at"]:
                            job["archive_status"] = dashboard_archive_badge(job, folder, stamp)
                else:
                    job["frames"] = sorted(frame_files(folder), key=lambda name: int(name[6:-4]))
                    if settled and not job["archived_at"]:
                        job["archive_status"] = archive_badge(job, folder)
            with database() as db:
                for job in jobs:
                    job["requeue_output_policy_supported"] = True
                    active = pairing.running_jobs.get(job["id"], {})
                    render_estimate(db, job, time(), active.get("_smart_allocation"))
                    if job["state"] in ("Queued", "Paused", "Failed", "Complete"):
                        job["recommended_batch"] = batch_recommendation(db, job)
            self.respond(200, jobs)
            return
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] in ("files", "thumbs"):
            kind, identifier, filename = parts
            with database() as db:
                known = db.execute("SELECT 1 FROM jobs WHERE id = ?", (identifier,)).fetchone()
            if not known:
                self.respond(404, {"error": "Page not found"})
                return
            folder = ROOT / identifier
            file = folder / filename
            if kind == "files" and filename == "render.log" and file.is_file():
                self.respond(200, file.read_bytes(), "text/plain; charset=utf-8")
                return
            if re.fullmatch(r"frame_[0-9]{4,6}\.png", filename):
                reference = file.with_suffix(".output")
                if reference.is_file():
                    try:
                        file = Path(reference.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        self.respond(404, {"error": "The delivery is unavailable."})
                        return
                if file.is_file():
                    try:
                        if kind == "files" and file.suffix.lower() == ".png":
                            with file.open("rb") as stream:
                                self.send_response(200)
                                self.send_header("Content-Type", "image/png")
                                self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
                                self.send_header("Cache-Control", "no-store")
                                self.send_header("X-Content-Type-Options", "nosniff")
                                self.end_headers()
                                shutil.copyfileobj(stream, self.wfile, 1024 * 1024)
                            return
                        else:
                            contents = image_bytes(file, folder / renderer.PROJECT_FILENAME,
                                                   self.server.renderer_executable, renderer,
                                                   ROOT / "preview-cache", 320 if kind == "thumbs" else 1280)
                    except OSError:
                        contents = None
                    if contents is not None:
                        self.respond(200, contents, "image/png")
                        return
        self.respond(404, {"error": "Page not found"})

    def can_manage_backups(self):
        return not self.team_client() and not self.server.gateway_key and self.user()[1] == "admin"

    def do_POST(self):
        pairing = self.server.pairing
        with pairing.backup_gate:
            if pairing.backup_active:
                self.respond(409, {"error": "A queue backup is in progress. Try again when it finishes."})
                return
            # Backup starts from its own request and must not count itself.
            backup_request = urlsplit(self.path).path == "/managed-backups"
            if not backup_request:
                pairing.posts_in_progress += 1
        try:
            self.handle_post()
        except sqlite3.OperationalError as exc:
            if not database_busy(exc):
                raise
            self.respond(503, {"error": "The queue is busy. Refresh the job and try again."})
        finally:
            if not backup_request:
                with pairing.backup_gate:
                    pairing.posts_in_progress -= 1

    def handle_post(self):
        url = urlsplit(self.path)
        if self.valid_host() and self.team_client() and url.path == "/team/join":
            workstation = self.headers.get("X-Queuetie-Workstation") == "1"
            try:
                joined = self.server.team.join(self.headers.get("X-Queuetie-Invite", ""), workstation=workstation)
            except ValueError as exc:
                self.respond(409, {"error": str(exc)})
                return
            except sqlite3.Error:
                self.respond(503, {"error": "Team access is temporarily unavailable"})
                return
            if not joined:
                self.respond(403, {"error": "Invite invalid or expired"})
                return
            session, worker_link = joined
            if workstation:
                self.respond(200, {"session": session, "worker_link": worker_link})
                return
            self.send_response(204)
            self.send_header("Set-Cookie", self.team_session_cookie(session))
            self.end_headers()
            return
        user = self.user()
        if url.path == "/notifications" and self.valid_host() and user and self.forward_team_queue(url):
            return
        if url.path == "/notifications" and self.valid_host() and user and self.headers.get("X-Queuetie-Action") == "notifications":
            from notifications import update
            params = parse_qs(url.query)
            action = params.get("action", [""])[0]
            try:
                through = int(params.get("through", ["0"])[0])
                if action not in ("read", "read_one", "clear", "dismiss"):
                    raise ValueError()
            except ValueError:
                self.respond(400, {"error": "Choose a valid notification action."})
                return
            with database() as db:
                update(db, self.notification_member(db), action, through)
            self.respond(200, {"ok": True})
            return
        if not self.valid_host() or not user or user[1] == "viewer":
            self.respond(403, {"error": "This action requires an authorized artist or administrator"})
            return
        if user[1] == "producer":
            params = parse_qs(url.query)
            if not (url.path == "/queue-action" and self.headers.get("X-Queuetie-Action") == "queue"
                    and params.get("action") == ["priority"]):
                self.respond(403, {"error": "Producers can only change queue priority"})
                return
        if url.path == "/network-settings":
            self.network_settings()
            return
        if url.path == "/asset-folder-access":
            if (self.team_client() or user[1] != "admin"
                    or self.headers.get("X-Queuetie-Action") != "asset-folder-access"):
                self.respond(403, {"error": "Only the manager administrator can check folder access."})
                return
            raw = parse_qs(url.query).get("folder", [""])[0]
            if not absolute(raw, platform_name()):
                self.respond(400, {"error": "Enter an absolute path on the manager."})
                return
            folder = Path(raw)
            readable = writable = False
            try:
                with os.scandir(folder) as entries:
                    next(entries, None)
                    readable = True
            except OSError:
                pass
            try:
                with tempfile.NamedTemporaryFile(dir=folder, prefix=".queuetie-check-") as probe:
                    probe.write(b"queuetie")
                    probe.flush()
                writable = True
            except OSError:
                pass
            self.respond(200, {"readable": readable, "writable": writable})
            return
        if url.path == "/studio-rendering":
            if (not self.server.studio or self.team_client() or user[1] != "admin"
                    or self.headers.get("X-Queuetie-Action") != "studio-rendering"):
                self.respond(403, {"error": "Only the studio administrator can change this setting."})
                return
            enabled = parse_qs(url.query).get("enabled")
            if enabled not in (["0"], ["1"]):
                self.respond(400, {"error": "Choose whether this studio server can render."})
                return
            try:
                self.server.workstation.set_studio_rendering(enabled == ["1"])
            except OSError:
                self.respond(500, {"error": "Could not save rendering participation to the queue volume."})
                return
            self.respond(200, {"enabled": enabled == ["1"]})
            return
        if url.path == "/launcher-update":
            if (self.team_client() or self.server.gateway_key or user[1] != "admin" or studio_update_path()
                    or self.headers.get("X-Queuetie-Action") != "launcher-update"
                    or parse_qs(url.query).get("version") != [VERSION]):
                self.respond(403, {"error": "Update the launcher on the local workstation."})
                return
            if not self.server.studio_update_lock.acquire(blocking=False):
                self.respond(409, {"error": "Wait for the current update or backup to finish."})
                return
            try:
                from render_modules.desktop_components import update_launcher
                message = update_launcher()
            except ValueError as exc:
                self.respond(409, {"error": str(exc)})
            except (OSError, RuntimeError, subprocess.SubprocessError, KeyError, BadZipFile):
                self.respond(503, {"error": "Could not install the launcher. Check the connection and app folder permissions."})
            else:
                self.respond(200, {"message": message})
            finally:
                self.server.studio_update_lock.release()
            return
        if url.path == "/studio-update":
            root = managed_update_path()
            if (not root or user[1] != "admin" or self.team_client() or self.server.gateway_key
                    or self.headers.get("X-Queuetie-Action") != "studio-update"):
                self.respond(403, {"error": "Install updates from the manager’s own administrator dashboard."})
                return
            from studio_update import status, VERSION_PATTERN

            version = parse_qs(url.query).get("version", [""])[0]
            if not VERSION_PATTERN.fullmatch(version):
                self.respond(400, {"error": "Choose an available update."})
                return
            if not self.server.studio_update_lock.acquire(blocking=False):
                self.respond(409, {"error": "An update is already in progress."})
                return
            try:
                status(root, "downloading", version=version)
                threading.Thread(target=stage_studio_update, args=(self.server, root, version), daemon=True).start()
            except (OSError, RuntimeError) as exc:
                self.server.studio_update_lock.release()
                print(f"Could not write manager update status: {exc}", file=sys.stderr, flush=True)
                self.respond(500, {"error": "The manager update folder is unavailable."})
                return
            self.respond(202, {"state": "downloading", "version": version})
            return
        if url.path == "/queue-name":
            if user[1] != "admin" or self.team_client() or self.server.gateway_key or self.headers.get("X-Queuetie-Action") != "setup":
                self.respond(403, {"error": "Rename the queue from the manager’s local dashboard."})
                return
            name = parse_qs(url.query).get("name", [""])[0].strip()
            if len(name) > 80 or any(not character.isprintable() for character in name):
                self.respond(400, {"error": "Enter a queue name of up to 80 characters on one line."})
                return
            with database() as db:
                db.execute("UPDATE render_settings SET queue_name = ? WHERE id = 1", (name,))
            self.respond(200, {"name": name})
            return
        if url.path == "/desktop-stop" and not self.team_client() and not self.server.gateway_key:
            key = os.environ.get("QUEUETIE_DESKTOP_STOP_KEY", "")
            supplied = self.headers.get("X-Queuetie-Desktop-Key", "")
            if not key or not hmac.compare_digest(supplied.encode(), key.encode()):
                self.respond(403, {"error": "Only the desktop app can stop its process."})
                return
            self.respond(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if self.forward_team_queue(url):
            return
        if url.path == "/managed-backups":
            if not self.can_manage_backups() or self.headers.get("X-Queuetie-Action") != "backup":
                self.respond(403, {"error": "Manage backups from the queue host dashboard."})
                return
            params = parse_qs(url.query)
            action = params.get("action", [""])[0]
            if action == "schedule":
                try:
                    self.respond(200, MANAGED_BACKUPS.configure_schedule(params))
                except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                    self.respond(409, {"error": str(exc)})
                return
            identifier = params.get("id", [""])[0]
            source = params.get("source", [""])[0]
            if action not in {"create", "verify", "restore"} or (
                    action != "create" and not (source or re.fullmatch(r"[a-f0-9]{32}", identifier))):
                self.respond(400, {"error": "Select a managed backup or choose a destination for a new backup."})
                return
            try:
                destination = backup_destination(params.get("destination", [""])[0]) if action != "verify" else None
                result = MANAGED_BACKUPS.start(self.server, action, identifier, source, destination)
            except (OSError, ValueError, RuntimeError) as exc:
                self.respond(409, {"error": str(exc)})
                return
            self.respond(202, result)
            return
        if (url.path == "/workstation" and not self.server.studio and not self.team_client() and not self.server.gateway_key
                and self.headers.get("X-Queuetie-Action") == "workstation"):
            workstation = self.server.workstation
            params = parse_qs(url.query)
            action = params.get("action", [""])[0]
            identifier = params.get("id", [""])[0]
            name = params.get("name", [""])[0].strip()
            try:
                if action in ("scan", "select", "lend"):
                    nearby = workstation.nearby
                    identity = workstation.settings["identity"]
                    if action == "scan":
                        result = {"hosts": nearby.scan()}
                    elif action == "select":
                        result = nearby.begin(identifier, identity, self.server.pairing.certificate_pin)
                    else:
                        code = pairing_payload(self).get("code")
                        if not isinstance(code, str):
                            raise ValueError("Enter the host passcode.")
                        with workstation.reserve_team_join():
                            link, label = nearby.complete(identifier, identity, code)
                            workstation.change("join", link=link, name=label, reserved=True)
                        result = workstation.status()
                    self.respond(200, result)
                    return
                if action not in ("join", "join-team", "switch", "forget", "leave", "pause", "resume", "spool", "pause-uploads", "resume-uploads", "retry"):
                    raise ValueError("Unknown workstation action.")
                link = ""
                if action in ("join", "join-team"):
                    if len(name) > 80 or any(not character.isprintable() for character in name):
                        raise ValueError("Enter a queue name of up to 80 characters on one line.")
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 2048:
                        raise ValueError("Paste a valid worker pairing link.")
                    self.connection.settimeout(4)
                    link = self.rfile.read(length).decode().strip()
                if action == "retry":
                    with workstation.lock:
                        if workstation.stopping or workstation.settings["next"] is not None:
                            raise ValueError("Wait for the queue switch to finish.")
                        if workstation.settings["link"] and not (workstation.thread and workstation.thread.is_alive()):
                            workstation.start()
                        if workstation.resolver:
                            workstation.resolver.next_probe = 0
                    workstation.reconnect()
                elif action == "spool":
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= size <= 4096:
                        raise ValueError("Enter a folder path of up to 4096 bytes.")
                    self.connection.settimeout(4)
                    enabled = params.get("enabled", [None])[0]
                    if enabled not in (None, "0", "1"):
                        raise ValueError("Choose whether deferred delivery is enabled.")
                    workstation.set_spool_folder(self.rfile.read(size).decode().strip(),
                                                 None if enabled is None else enabled == "1")
                elif action in ("pause-uploads", "resume-uploads"):
                    workstation.set_uploads_paused(action == "pause-uploads")
                elif action == "join-team":
                    base, token, team_pin = worker_pairing_details(link)
                    if base == f"http://127.0.0.1:{self.server.server_port}":
                        raise ValueError("Use an invitation from another workstation.")
                    with workstation.reserve_team_join():
                        try:
                            request = Request(base + "/team/join", data=b"", headers={
                                "X-Queuetie-Invite": token, "X-Queuetie-Workstation": "1"})
                            with worker_endpoint(team_pin)(request, timeout=5) as response:
                                joined = json.load(response)
                        except HTTPError as exc:
                            with exc:
                                if exc.code == 409:
                                    raise ValueError(WORKSTATION_INVITE_REQUIRED) from exc
                            raise ValueError("Unable to join. Confirm the host is online and use a fresh workstation invite.") from exc
                        except (OSError, ValueError) as exc:
                            raise ValueError("Unable to join. Confirm the host is online and use a fresh workstation invite.") from exc
                        link = joined.get("worker_link", "")
                        if not link:
                            raise ValueError("Ask the host for an invite with workstation rendering enabled.")
                        queue = {"base": base, "session": joined["session"], "pin": team_pin}
                        worker_base, worker_secret, worker_pin = worker_pairing_details(link)
                        if worker_pin:
                            # A new invite may describe another address of an
                            # existing queue. Learn its ID only through pinned TLS.
                            try:
                                description = ConnectionResolver(worker_base, worker_secret,
                                    workstation.settings["identity"], worker_pin).describe(worker_base)
                                queue["queue_id"] = description["queue_id"]
                            except (OSError, ValueError):
                                pass  # Older hosts retain the existing join contract.
                        workstation.change("join", link, queue, name=name, reserved=True)
                else:
                    # Serialize connecting with the scheduler's transition to Rendering.
                    with database() as db:
                        db.execute("BEGIN IMMEDIATE")
                        if (action == "join" or (action == "switch" and identifier)) and db.execute(
                                "SELECT 1 FROM jobs WHERE state = 'Rendering'").fetchone():
                            raise ValueError("Wait for this workstation's current job to finish before joining.")
                        workstation.change(action, link=link, identifier=identifier, name=name)
            except (OSError, ValueError) as exc:
                self.respond(409, {"error": str(exc)})
            else:
                self.respond(200, self.server.workstation.status())
            return
        if (url.path in ("/team/invite", "/team/stop", "/team/revoke") and not self.team_client()
                and not self.server.gateway_key and self.headers.get("X-Queuetie-Action") == "team"):
            if url.path == "/team/stop":
                try:
                    self.server.team.stop(revoke=True)
                except sqlite3.Error:
                    self.respond(500, {"error": "Could not revoke team access"})
                    return
                self.respond(200, {"ok": True})
                return
            params = parse_qs(url.query)
            if url.path == "/team/revoke":
                identifier = params.get("id", [""])[0]
                self.respond(200, {"revoked": self.server.team.revoke(identifier)})
                return
            name, role = params.get("name", [""])[0].strip(), params.get("role", [""])[0]
            if not 0 < len(name) <= 80 or role not in ("viewer", "producer", "artist", "admin"):
                self.respond(400, {"error": "Enter a teammate name and select a role"})
                return
            try:
                worker_link = self.server.pairing.link() if params.get("render", [""])[0] == "yes" else ""
                link = self.server.team.invite(self.server, name, role, worker_link)
            except (OSError, ValueError, sqlite3.Error) as exc:
                self.respond(409, {"error": str(exc)})
            else:
                self.respond(201, {"link": link})
            return
        admin_routes = {"/upload-policy", "/update-drain", "/pair-worker", "/nearby/approve", "/worker-settings", "/render-settings", "/scratch", "/storage-cleanup", "/job-archive", "/revoke-worker", "/asset-mappings"}
        if url.path in admin_routes and user[1] != "admin":
            self.respond(403, {"error": "This action requires an administrator"})
            return
        if url.path == "/preview-presets" and self.headers.get("X-Queuetie-Action") == "presets":
            try:
                params = parse_qs(url.query)
                values = preview_render.validate_presets(json.loads(params["presets"][0]))
                with database() as db:
                    begin_writer(db)
                    if "expected" in params and json.loads(params["expected"][0]) != preview_render.presets(ROOT):
                        self.respond(409, {"error": "Preview presets changed on another computer. Reopen the dialog before saving."})
                        return
                    write_publication_file(ROOT / "preview-presets.json", json.dumps(values))
                self.respond(200, {"presets": values})
            except (KeyError, ValueError, OSError) as exc:
                self.respond(400, {"error": str(exc)})
            return
        if url.path == "/upload-policy" and self.headers.get("X-Queuetie-Action") == "settings":
            try:
                params = parse_qs(url.query)
                values = [int(params[k][0]) for k in ("scene", "snapshot", "reserve")]
                if any(v < 0 or v > 9_223_372_036 for v in values):
                    raise ValueError
            except (KeyError, ValueError):
                self.respond(400, {"error": "Enter non-negative whole GB values."})
                return
            with database() as db:
                db.execute("UPDATE upload_policy SET scene=?,snapshot=?,reserve=? WHERE id=1", values)
            self.respond(200, {"ok": True})
            return
        if url.path == "/upload-check" and self.headers.get("X-Queuetie-Action") == "upload-check":
            try:
                params = parse_qs(url.query)
                check_upload(int(params.get("bytes", ["0"])[0]), params.get("snapshot") == ["1"])
            except (ValueError, OSError) as exc:
                self.reject_upload(exc)
                return
            self.respond(200, {"ok": True})
            return
        if url.path == "/update-drain" and self.headers.get("X-Queuetie-Action") == "update-drain":
            action = parse_qs(url.query).get("action", [""])[0]
            if action not in ("drain", "resume"):
                self.respond(400, {"error": "Choose drain or resume"})
                return
            if self.server.studio_update_lock.locked():
                self.respond(409, {"error": "An update is already managing the queue."})
                return
            pairing = self.server.pairing
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                pairing.draining = action == "drain"
                status = {"draining": pairing.draining, "active": bool(pairing.active_jobs)}
            self.respond(200, status)
            return
        if url.path == "/delete-job" and self.headers.get("X-Queuetie-Action") == "delete":
            identifier = parse_qs(url.query).get("id", [""])[0]
            try:
                status, result = delete_job(identifier, self.server.pairing)
            except (OSError, sqlite3.Error):
                status, result = 500, {"error": "Could not delete the job. See the manager log."}
                import traceback
                traceback.print_exc()
            self.respond(status, result)
            return
        if url.path == "/open-output" and self.headers.get("X-Queuetie-Action") == "folder":
            identifier = parse_qs(url.query).get("id", [""])[0]
            with database() as db:
                job = db.execute("SELECT id, mode FROM jobs WHERE id = ?", (identifier,)).fetchone()
            if not job:
                self.respond(404, {"error": "Job not found"})
                return
            folder = job_output_folder(job)
            opener = desktop_opener() if not self.server.gateway_key and not self.team_client() else None
            if not opener:
                self.respond(409, {"error": "The manager has no local desktop. Copy the folder path instead."})
                return
            if not folder.is_dir():
                self.respond(409, {"error": "The output folder is unavailable or has not been created yet."})
                return
            try:
                if opener == "windows":
                    os.startfile(str(folder))
                else:
                    subprocess.Popen([opener, str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as exc:
                self.respond(500, {"error": str(exc)})
                return
            self.respond(200, {"ok": True})
            return
        if url.path == "/asset-mappings" and self.headers.get("X-Queuetie-Action") == "assets":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 25000:
                    raise ValueError("Invalid shared-folder configuration size")
                self.connection.settimeout(5)
                mappings = validate_mappings(json.loads(self.rfile.read(size)))
                with database() as db:
                    db.execute("UPDATE render_settings SET asset_mappings = ? WHERE id = 1", (json.dumps(mappings),))
            except (ValueError, OSError) as exc:
                self.respond(400, {"error": str(exc)})
                return
            self.respond(200, {"mappings": mappings})
            return
        if url.path == "/revoke-worker" and self.headers.get("X-Queuetie-Action") == "worker":
            identity = parse_qs(url.query).get("id", [""])[0]
            if not self.server.pairing.strict or not identity:
                self.respond(400, {"error": "Revocation requires individual worker pairing"})
                return
            with database() as db:
                changed = db.execute("UPDATE worker_tokens SET revoked = 1 WHERE worker_id = ?", (identity,)).rowcount
            broker = self.server.pairing.broker
            with broker.lock:
                for assignment, _ in broker.assignments.values():
                    if assignment.worker == identity:
                        assignment.failed = True
                broker.workers.pop(identity, None)
                broker.paused_workers.discard(identity)
            self.respond(200, {"revoked": changed})
            return
        if (url.path == "/queue-action" and self.headers.get("X-Queuetie-Action") == "queue"
                and parse_qs(url.query).get("action", [""])[0] in ("review-status", "cancel-review")):
            self.review_action(parse_qs(url.query))
            return
        if url.path in admin_routes | {"/queue-action", "/requeue", "/stop"} and self.headers.get("X-Queuetie-Action"):
            identifier = parse_qs(url.query).get("id", [""])[0][:100]
            action = parse_qs(url.query).get("action", [""])[0][:40]
            with database() as db:
                if url.path == "/queue-action":
                    begin_writer(db)
                db.execute("INSERT INTO activity VALUES (?, ?, ?, ?)",
                           (user[0], url.path + (" " + action if action else ""), identifier, time()))

        if url.path == "/pair-worker" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "pair":
            try:
                link = self.server.pairing.link()
            except (OSError, ValueError) as exc:
                self.respond(400, {"error": str(exc)})
            else:
                self.respond(200, {"link": link})
            return
        if url.path == "/nearby/approve" and self.headers.get("X-Queuetie-Action") == "pair" and self.server.pairing.nearby_enabled:
            try:
                self.server.pairing.approve_nearby(pairing_payload(self))
            except (ValueError, OSError) as exc:
                self.respond(400, {"error": str(exc)})
            else:
                self.respond(200, {"ok": True})
            return
        if url.path == "/render-settings" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "settings":
            try:
                params = parse_qs(url.query, keep_blank_values=True)
                value = parse_batch_size(params)
                super_smart = parse_super_smart(params)
            except ValueError as exc:
                self.respond(400, {"error": str(exc)})
                return
            with database() as db:
                db.execute("""UPDATE render_settings SET batch_size = ?,
                              super_smart = COALESCE(?, super_smart) WHERE id = 1""", (value, super_smart))
                enabled = db.execute("SELECT super_smart FROM render_settings WHERE id = 1").fetchone()[0]
            self.respond(200, {"batch_size": value, "super_smart": bool(enabled)})
            return
        if url.path == "/storage-cleanup" and self.headers.get("X-Queuetie-Action") == "cleanup":
            params = parse_qs(url.query)
            days = params.get("days", [""])[0]
            scope = params.get("scope", ["all"])[0]
            token = params.get("token", [None])[0]
            if (not re.fullmatch(r"[0-9]{1,3}", days) or not 1 <= int(days) <= 365
                    or scope not in CLEANUP_SCOPES
                    or (token is not None and not re.fullmatch(r"[a-f0-9]{64}", token))):
                self.respond(400, {"error": "Choose a cleanup category and an age from 1 to 365 days."})
                return
            try:
                summary = run_cleanup(self.server.pairing, int(days), scope,
                                      apply=token is not None, token=token)
                self.respond(200, summary)
            except CleanupChanged as exc:
                self.respond(409, {"error": str(exc)})
            except (OSError, sqlite3.Error):
                self.respond(500, {"error": "Cleanup could not verify queue storage. Try again."})
            return
        if url.path == "/scratch" and self.headers.get("X-Queuetie-Action") == "scratch":
            params = parse_qs(url.query)
            days = params.get("days", [""])[0]
            asset_days = params.get("asset_days", [None])[0]
            if any(not re.fullmatch(r"[0-9]{1,3}", value) or int(value) > 365
                   for value in (days, asset_days) if value is not None):
                self.respond(400, {"error": "Use 0 to disable or enter 1 to 365 days"})
                return
            try:
                if params.get("clean") == ["1"]:
                    summary = run_cleanup(self.server.pairing, int(days), "scratch", apply=True)
                    total = summary.get("logical_bytes", 0)
                else:
                    with database() as db:
                        db.execute("""UPDATE render_settings SET scratch_days = ?,
                                      asset_cleanup_days = COALESCE(?, asset_cleanup_days) WHERE id = 1""",
                                   (int(days), int(asset_days) if asset_days is not None else None))
                    total = run_cleanup(self.server.pairing, int(days), "scratch")["logical_bytes"]
                self.respond(200, {"bytes": total})
            except (OSError, sqlite3.Error):
                self.respond(500, {"error": "Could not update cleanup settings."})
            return
        if url.path == "/job-archive" and self.headers.get("X-Queuetie-Action") == "archive":
            params = parse_qs(url.query)
            identifiers = params.get("ids", [""])[0].split(",")
            tokens = params.get("tokens", [""])[0].split(",") if "tokens" in params else []
            if (not 1 <= len(identifiers) <= 50 or len(set(identifiers)) != len(identifiers)
                    or any(not re.fullmatch(r"[a-f0-9]{32}", value) for value in identifiers)
                    or tokens and (len(tokens) != len(identifiers)
                                   or any(not re.fullmatch(r"[a-f0-9]{64}", value) for value in tokens))):
                self.respond(400, {"error": "Select up to 50 jobs and use a current archive preview."})
                return
            result = ARCHIVE_REQUEST.start(identifiers, tokens, self.server.pairing)
            if result is None:
                self.respond(409, {"error": "An archive check is already running."})
            else:
                self.respond(202, result)
            return
        if url.path == "/job-retention" and self.headers.get("X-Queuetie-Action") == "settings":
            if user[1] != "admin":
                self.respond(403, {"error": "Only the queue administrator can change file retention."})
                return
            days = parse_qs(url.query).get("days", [""])[0]
            if not re.fullmatch(r"[0-9]{1,4}", days) or int(days) > 3650:
                self.respond(400, {"error": "Enter 0 to keep jobs or a number from 1 to 3,650 days."})
                return
            try:
                with database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    previous, since = archive_settings(db)
                    db.execute("UPDATE render_settings SET archive_after_days=?, archive_policy_since=? WHERE id=1",
                               (int(days), since if previous == int(days) and since else time()))
            except OSError:
                self.respond(500, {"error": "Could not save retention settings."})
                return
            self.respond(200, {"days": int(days)})
            return
        if url.path == "/manager-restart":
            if user[1] != "admin" or self.team_client() or self.headers.get("X-Queuetie-Action") != "manager-restart":
                self.respond(403, {"error": "Only the manager administrator can restart queuetie."})
                return
            if not self.server.studio_update_lock.acquire(blocking=False):
                self.respond(409, {"error": "A restart or update is already pending."})
                return
            pairing = self.server.pairing
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                pairing.draining = True

            def restart():
                while pairing.active_jobs:
                    sleep(.25)
                self.server.restart_requested = True
                self.server.shutdown()

            try:
                self.respond(202, {"state": "draining"})
            finally:
                threading.Thread(target=restart, daemon=True).start()
            return
        if url.path == "/worker-command":
            if user[1] != "admin" or self.headers.get("X-Queuetie-Action") != "worker-command":
                self.respond(403, {"error": "Only an administrator can manage worker power."})
                return
            pairing = self.server.pairing
            params = parse_qs(url.query, keep_blank_values=True)
            identity = params.get("id", [""])[0]
            action = params.get("action", [""])[0]
            value = params.get("value", [""])[0]
            worker = next((entry for entry in pairing.listed_workers() if entry["id"] == identity), None)
            if not worker:
                self.respond(404, {"error": "Choose a known render worker."})
                return
            broker = pairing.broker
            try:
                with broker.lock:
                    settings = broker.worker_power.get(identity, {})
                    if action == "wake":
                        if not settings.get("mac"):
                            raise ValueError("Set the worker’s Wake-on-LAN MAC address first.")
                        wake_worker(settings["mac"])
                    elif action == "restart":
                        if not worker["online"] or not worker["remote_restart"]:
                            raise ValueError("Restart requires an online, individually paired HTTPS worker.")
                        broker.restart_workers.add(identity)
                    else:
                        if action == "configure-wake":
                            mac = value.lower().replace(":", "").replace("-", "")
                            if mac and (not re.fullmatch(r"[a-f0-9]{12}", mac) or int(mac, 16) == 0
                                        or int(mac[:2], 16) & 1):
                                raise ValueError("Enter the worker’s Ethernet MAC address.")
                            settings = settings | {"mac": mac}
                        elif action == "keep-awake" and value in ("0", "1"):
                            if value == "1" and not worker["can_keep_awake"]:
                                raise ValueError("Keep awake requires a compatible macOS or Windows HTTPS worker.")
                            settings = settings | {"keep_awake": value == "1"}
                        else:
                            raise ValueError("Unknown worker action.")
                        updated = broker.worker_power | {identity: settings}
                        write_publication_file(ROOT / "worker-power.json", json.dumps(updated))
                        broker.worker_power = updated
            except ValueError as exc:
                self.respond(400, {"error": str(exc)})
                return
            except OSError as exc:
                self.respond(503, {"error": f"The worker action could not be completed: {exc}"})
                return
            self.respond(202, {"ok": True})
            return
        if url.path == "/worker-settings" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "worker":
            params = parse_qs(url.query, keep_blank_values=True)
            identity = params.get("id", [""])[0]
            pool = params.get("pool", [""])[0].strip()
            draining = params.get("drain", [""])[0]
            broker = self.server.pairing.broker
            if (identity not in {worker["id"] for worker in self.server.pairing.listed_workers()} or
                    len(pool) > 40 or not all(char.isalnum() or char in " _-" for char in pool) or
                    draining not in ("0", "1")):
                self.respond(400, {"error": "Choose a known worker and enter a valid pool"})
                return
            alias = params.get("name", [None])[0]
            if alias is None:
                alias = broker.worker_aliases.get(identity, "")
            alias = alias.strip()
            if len(alias) > 80 or not all(char.isprintable() for char in alias):
                self.respond(400, {"error": "Enter a worker name up to 80 characters"})
                return
            with database() as db:
                db.execute("INSERT OR REPLACE INTO worker_settings (id, pool, draining, alias) VALUES (?, ?, ?, ?)",
                           (identity, pool, int(draining), alias))
            with broker.lock:
                broker.worker_settings[identity] = (pool, draining == "1")
                broker.worker_aliases[identity] = alias
            self.respond(200, {"ok": True})
            return
        if url.path == "/queue-action" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "queue":
            self.queue_action(parse_qs(url.query, keep_blank_values=True))
            return
        if url.path == "/asset-check" and self.headers.get("X-Queuetie-Action") == "asset-check":
            # Only the local manager or an authenticated team/Studio artist can probe configured roots.
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get("Content-Type") != "application/json" or not 0 < size <= 65536:
                    raise ValueError("Invalid asset check request.")
                self.connection.settimeout(4)
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("Invalid asset check request.")
                source, paths = data.get("platform"), data.get("paths")
                if (not isinstance(source, str) or source not in PLATFORMS or not isinstance(paths, list)
                        or len(paths) > 128 or any(not isinstance(path, str) or len(path) > 4096
                                                  or "\x00" in path or not absolute(path, source) for path in paths)):
                    raise ValueError("Send up to 128 absolute asset paths.")
                with database() as db:
                    mappings = configured_mappings(db)
                status = [manager_asset_status(path, source, platform_name(), mappings) for path in paths]
            except (OSError, ValueError, RecursionError):
                self.respond(400, {"error": "Could not check these asset paths."})
            else:
                self.respond(200, {"status": status})
            return
        if url.path == "/stop" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "stop":
            params = parse_qs(url.query)
            identifier = params.get("id", [""])[0]
            state = params.get("state", [""])[0]
            if state not in ("Finished", "Aborted"):
                self.respond(400, {"error": "Choose Finished or Aborted"})
                return
            with database() as db:
                updated = queue_state.transition(db, "finish" if state == "Finished" else "abort", identifier)
                if updated and state == "Finished":
                    db.execute("INSERT INTO activity VALUES (?, ?, ?, ?)",
                               (user[0], "Marked finished", identifier, time()))
            if updated:
                if state == "Finished":
                    review = self.server.pairing.reviews.get(identifier)
                    if review:
                        review.cancel.set()
                self.respond(200, {"state": state})
            else:
                self.respond(409, {"error": "This job’s current state no longer allows that action."})
            return
        if url.path == "/requeue" and self.valid_host() and (self.headers.get("X-Queuetie-Action") or self.headers.get("X-Queuety-Action")) == "requeue":
            self.requeue(parse_qs(url.query))
            return
        if not self.valid_host() or self.headers.get("Content-Type") != "application/octet-stream":
            self.respond(403, {"error": "Unsupported submission"})
            return
        url = urlsplit(self.path)
        if url.path not in ("/jobs", "/asset-jobs"):
            self.respond(404, {"error": "Page not found"})
            return
        snapshot = url.path == "/asset-jobs"
        try:
            params = parse_qs(url.query)
            start, end = int(params["start"][0]), int(params["end"][0])
            name = params["name"][0].strip()
            length = int(self.headers["Content-Length"])
            destination = params.get("output", [""])[0]
            mode = params.get("mode", ["full"])[0]
            priority = parse_priority(params)
            batch_size = parse_batch_size({"value": params["batch_size"]}) if "batch_size" in params else None
            super_smart = parse_super_smart(parse_qs(url.query, keep_blank_values=True))
            module = params.get("renderer", ["blender"])[0]
            if module != renderer.MODULE_ID:
                raise ValueError(f"This queue requires the {renderer.DISPLAY_NAME} renderer")
            package_native = None
            if params.get("native_project") == ["1"]:
                prepare_native = getattr(renderer, "native_submission", None)
                if snapshot or prepare_native is None:
                    raise ValueError("This queue does not accept a native project upload.")
                package_native = prepare_native(params, length)
            version = params.get("renderer_version", params.get("blender_version", [""]))[0]
            output_format = params.get("output_format", ["PNG"])[0]
            source_file = params.get("source_file", [""])[0]
            source_system = params.get("source_system", [""])[0]
            ignore_missing = params.get("ignore_missing_assets", ["0"])
            if ignore_missing not in (["0"], ["1"]):
                raise ValueError("Invalid missing asset override")
            ignore_missing = ignore_missing == ["1"]
            if ignore_missing and (snapshot or not source_file
                                   or not getattr(renderer, "SUPPORTS_IGNORING_MISSING_ASSETS", False)):
                raise ValueError("Ignoring missing linked assets requires Blender Shared paths and its source project path")
            bundle_roots = json.loads(params.get("bundle_roots", ["[]"])[0])
            if (not isinstance(bundle_roots, list) or len(bundle_roots) > 4
                    or any(not isinstance(root, str) or source_system not in PLATFORMS
                           or not absolute(root, source_system) for root in bundle_roots)):
                raise ValueError("Invalid Blender installation paths")
            if source_file and (not renderer.SUPPORTS_SHARED_ASSETS or source_system not in PLATFORMS
                                or not absolute(source_file, source_system)):
                raise ValueError("Invalid external asset source")
            if output_format not in FORMATS:
                raise ValueError("Unsupported output format for this renderer")
            step = int(params.get("step", ["1"])[0])
            if not 1 <= step <= 999999:
                raise ValueError("Invalid frame step")
            if version and (len(version.split(".")) != 3 or not all(part.isdecimal() and len(part) <= 3 for part in version.split("."))):
                raise ValueError("Invalid renderer version")
            if mode not in ("test", "full", "preview"):
                raise ValueError("Unknown render mode")
            preview_settings = None
            if mode == "preview":
                if module != "blender":
                    raise ValueError("Preview quality is currently supported for Blender")
                preview_settings = preview_render.settings(json.loads(params.get("preview", ["null"])[0]))
            output_root = self.server.output_root
            project_output_root = None
            if destination and getattr(renderer, "SUPPORTS_SHARED_ASSETS", False) and self.server.studio and self.server.studio_project_outputs:
                system = platform_name()
                source = source_system or system
                if source not in PLATFORMS or not absolute(destination, source):
                    raise ValueError("Blender must resolve the output to an absolute path before submitting.")
                with database() as db:
                    mappings = configured_mappings(db)
                matches = match_asset_path(destination, source, mappings)
                translated = mapped_path(destination, source, system, mappings)
                if not matches or not translated:
                    raise ValueError("Map the Blender output folder in Settings → Rendering & files → Shared asset folders.")
                root = Path(matches[1][system])
                target = Path(translated)
                directory_output = destination.endswith(("/", chr(92)))
                directory = target if directory_output else target.parent
                if not root.is_dir() or not directory.resolve().is_relative_to(root.resolve()):
                    raise ValueError("The mapped output must be inside an accessible project share on the manager.")
                destination = str(target) + (os.sep if directory_output else "")
                output_root = ""
                project_output_root = root.resolve()
            elif destination and not output_root:
                if source_system and source_system != platform_name():
                    if source_system not in PLATFORMS or not absolute(destination, source_system):
                        raise ValueError("Invalid Blender output path")
                    with database() as db:
                        translated = mapped_path(destination, source_system, platform_name(), configured_mappings(db))
                    if not translated:
                        raise ValueError("Map the Blender output folder to a shared folder the manager can access")
                    destination = translated + (os.sep if destination.endswith(("/", "\\")) else "")
                if not Path(destination).is_absolute():
                    raise ValueError("The Blender output path must resolve to an absolute path")
            if not name or len(name) > 160 or not 0 <= start <= end <= 999999 or end - start >= 10000:
                raise ValueError("Enter a job name and a valid range of up to 10,000 frames")
            validate_frame_range(start, end, step)
            if snapshot and (not source_file or not getattr(renderer, "SUPPORTS_VERIFIED_ASSETS", False)):
                raise ValueError("Snapshot submission requires a supported Blender project and its original path")
            if module != "blender" and not 0 < length <= 2 * 1024**3:
                raise ValueError("Scene must be between 1 byte and 2 GiB")
        except (KeyError, ValueError) as exc:
            self.reject_upload(exc)
            return
        identifier = uuid4().hex
        folder = ROOT / identifier
        if snapshot and not verified_assets.UPLOAD_SLOTS.acquire(blocking=False):
            self.reject_upload(ValueError("Snapshot uploads are busy. Try again shortly."), 503)
            return
        try:
            if module == "blender" or snapshot:
                check_upload(length, snapshot, identifier)
            self.connection.settimeout(30)
            manifest = None
            if snapshot:
                incoming = ROOT / ".asset-incoming"
                incoming.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=incoming) as stage:
                    archive = Path(stage) / "bundle.zip"
                    self.receive_submission(archive, length)
                    staged_job = Path(stage) / "job"
                    staged_job.mkdir()
                    (staged_job / ".snapshot").touch()
                    manifest = verified_assets.ingest(
                        ROOT, archive, staged_job, renderer.PROJECT_FILENAME,
                        lambda path: dependency_key(path, source_system),
                    )
                    staged_job.rename(folder)
            else:
                folder.mkdir()
                project = folder / renderer.PROJECT_FILENAME
                if package_native:
                    with tempfile.TemporaryDirectory(dir=folder) as stage:
                        raw = Path(stage) / "upload"
                        self.receive_submission(raw, length)
                        package_native(raw, project)
                else:
                    self.receive_submission(project, length)
            destination = studio_destination(output_root, identifier, destination)
            if project_output_root is not None:
                (folder / "output-share.json").write_text(json.dumps(str(project_output_root)), encoding="utf-8")
            if preview_settings:
                original_destination = destination
                destination = preview_render.reserve_output(destination, project_output_root)
                (folder / "preview.json").write_text(json.dumps(dict(settings=preview_settings,
                    original_output=original_destination)), encoding="utf-8")
            if destination:
                (folder / "output.json").write_text(json.dumps(destination), encoding="utf-8")
            with database() as db:
                assets = None
                if source_file:
                    assets = dict(source_file=source_file, platform=source_system,
                                  mappings=configured_mappings(db), bundle_roots=bundle_roots)
                    if ignore_missing:
                        assets["ignore_missing_assets"] = True
                    if manifest is not None:
                        assets["snapshot_source"] = assets.pop("source_file")
                        assets["manifest"] = manifest
                    (folder / "assets.json").write_text(json.dumps(assets), encoding="utf-8")
                preflight(folder / renderer.PROJECT_FILENAME, output_format, assets)
                queue_state.enqueue(db, identifier, name, start, end, mode=mode, version=version,
                                    step=step, output_format=output_format, priority=priority, batch_size=batch_size,
                                    super_smart=super_smart)
                db.execute("INSERT INTO activity VALUES (?, ?, ?, ?)", (user[0], "Submitted", identifier, time()))
        except (OSError, ValueError, sqlite3.Error) as exc:
            shutil.rmtree(folder, ignore_errors=True)
            self.reject_upload(exc)
            return
        finally:
            with UPLOAD_LOCK:
                UPLOAD_RESERVATIONS.pop(identifier, None)
            if snapshot:
                verified_assets.UPLOAD_SLOTS.release()
        self.respond(201, {"id": identifier})

    def reject_upload(self, exc, status=400):
        from notifications import record
        message = str(exc)
        if isinstance(exc, OSError):
            message = ("Manager storage is full. Free space and retry." if exc.errno == errno.ENOSPC
                       else "Upload interrupted. Check the connection and manager storage, then retry.")
        # Avoid broadcasting project names, paths or database details.
        notice = message if message.startswith(("Free ", "Scene exceeds the ", "Snapshot exceeds the ",
                                                "Manager storage", "Upload interrupted", "Snapshot uploads")) else (
            "Check the scene, shared paths and queue settings in Blender.")
        try:
            with database() as db:
                record(db, "issues", "Submission failed. " + notice, recipient=self.notification_member(db))
        except sqlite3.Error:
            pass
        self.respond(status, {"error": message})

    def receive_submission(self, path, length):
        with path.open("wb") as target:
            remaining = length
            while remaining:
                data = self.rfile.read(min(remaining, 1024**2))
                if not data:
                    raise ValueError("Upload ended before the scene arrived")
                target.write(data)
                remaining -= len(data)

    def review_action(self, params):
        identifier = params.get("id", [""])[0]
        action = params["action"][0]
        pairing = self.server.pairing
        with pairing.backup_gate:
            reviews = pairing.reviews
            review = reviews.get(identifier)
            if action == "accept":
                if not review or review.state != "checking":
                    for key in list(reviews):
                        if len(reviews) < 128:
                            break
                        if reviews[key].state != "checking":
                            del reviews[key]
                    if sum(item.state == "checking" for item in reviews.values()) >= 2:
                        self.respond(409, {"error": "Two deliveries are being checked. Try again shortly."})
                        return
                    review = reviews[identifier] = DeliveryReview()
                    pairing.posts_in_progress += 1
                    try:
                        threading.Thread(target=review.run, args=(identifier, pairing), daemon=True).start()
                    except RuntimeError:
                        pairing.posts_in_progress -= 1
                        del reviews[identifier]
                        raise
            elif not review or params.get("operation") != [review.token]:
                self.respond(409, {"error": "Review ended. Refresh the job to check its state."})
                return
            elif action == "cancel-review":
                review.cancel.set()
            result = review.status()
        self.respond(200, result)

    def queue_action(self, params):
        identifier = params.get("id", [""])[0]
        action = params.get("action", [""])[0]
        if action == "accept":
            if params.get("background") == ["1"]:
                self.review_action(params)
                return
            try:
                DeliveryReview().verify(identifier)
            except (OSError, ValueError) as exc:
                self.respond(409, {"error": str(exc)})
                return
            self.respond(200, {"ok": True})
            return
        with database() as db:
            if action in ("override-device", "retry-device"):
                changed = queue_state.device_action(db, identifier, action, params.get("value", [""])[0])
            elif action == "resume-file-outputs":
                if self.user()[1] != "admin":
                    self.respond(403, {"error": "Only the queue administrator can allow direct Blender writes."})
                    return
                db.execute("BEGIN IMMEDIATE")
                changed = db.execute("""
                    UPDATE jobs SET allow_file_outputs = 1
                    WHERE id = ? AND state = 'Failed' AND allow_file_outputs = 0
                    AND (error LIKE 'Blender File Output node %' OR error LIKE 'Blender output check failed.%')
                """, (identifier,)).rowcount
                if changed:
                    changed = queue_state.transition(db, "resume", identifier)
                    if not changed:
                        db.rollback()
            elif action in ("pause", "resume"):
                begin_writer(db)
                changed = queue_state.transition(db, action, identifier)
            elif action in ("assign", "assign_after"):
                target = params.get("value", ["auto"])[0]
                if target == "local" and not self.server.workstation.studio_rendering():
                    self.respond(409, {"error": "This studio server is manager only. Choose Auto or a remote worker."})
                    return
                workers = self.server.pairing.listed_workers()
                known = {worker["id"] for worker in workers} | {f"pool:{worker['pool']}" for worker in workers if worker["pool"]}
                if target not in known | {"auto", "local"}:
                    self.respond(400, {"error": "Choose a worker listed in the dashboard"})
                    return
                value = "" if target == "auto" else target
                changed = queue_state.transition(db, action, identifier, value=value)
            elif action == "reorder":
                db.execute("BEGIN IMMEDIATE")
                target = params.get("value", [""])[0]
                after = params.get("placement", ["before"])[0] == "after"
                if not queue_state.reorder(db, identifier, target, after=after):
                    self.respond(409, {"error": "Reorder two queued jobs of the same priority"})
                    return
                changed = 1
            elif action == "batch":
                try:
                    value = parse_batch_size(params)
                    super_smart = parse_super_smart(params)
                except ValueError as exc:
                    self.respond(400, {"error": str(exc)})
                    return
                changed = queue_state.transition(db, "batch", identifier, value=value, super_smart=super_smart)
            elif action == "priority" and params.get("value", [""])[0] in ("-1", "0", "1"):
                changed = queue_state.transition(db, "priority", identifier, value=int(params["value"][0]))
            else:
                self.respond(400, {"error": "Unknown queue action"})
                return
        if changed:
            self.respond(200, {"ok": True})
        else:
            self.respond(409, {"error": "This action is unavailable for the current job state"})

    def prepare_requeue(self, original, folder, final, start, end, output_policy):
        identifier, replacement = original["id"], final.name
        original_folder = ROOT / identifier
        os.link(original_folder / renderer.PROJECT_FILENAME, folder / renderer.PROJECT_FILENAME)
        if (original_folder / "assets.json").is_file():
            if (original_folder / ".snapshot").is_file():
                (folder / ".snapshot").touch()
            shutil.copyfile(original_folder / "assets.json", folder / "assets.json")
        if (folder / ".snapshot").is_file():
            shutil.copytree(original_folder / "asset-files", folder / "asset-files", copy_function=os.link)
        if (original_folder / "output.json").exists():
            output_share = original_folder / "output-share.json"
            if output_share.is_file():
                shutil.copyfile(output_share, folder / output_share.name)
            previous = json.loads((original_folder / "output.json").read_text(encoding="utf-8"))
            if (not output_share.is_file() and self.server.output_root
                    and Path(previous).is_relative_to(Path(self.server.output_root).resolve() / identifier)):
                output = studio_destination(self.server.output_root, replacement, previous)
                (folder / "output.json").write_text(json.dumps(output), encoding="utf-8")
            else:
                shutil.copyfile(original_folder / "output.json", folder / "output.json")
        if output_policy:
            retained = {}
            if output_policy == "keep" and original["mode"] == "full":
                old_output = original_folder / "output.json"
                new_output = folder / "output.json"
                same_destination = (old_output.is_file() and new_output.is_file()
                                    and old_output.read_bytes() == new_output.read_bytes())
                original_frames = job_frames(original)
                frames = [frame for frame in range(start, end + 1, original["frame_step"])
                          if frame in original_frames]
                retained = retain_requeued_frames(original_folder, folder, final, frames,
                                                 original["output_format"], same_destination)
            write_publication_file(folder / "requeue-output.json",
                                   json.dumps(dict(overwrite=output_policy == "overwrite", retained=retained)))

    def requeue(self, params):
        try:
            identifier = params["id"][0]
            mode = params.get("mode", [None])[0]
            if mode not in (None, "full", "preview"):
                raise ValueError("Unknown requeue mode")
            preview_settings = (preview_render.settings(json.loads(params.get("preview", ["null"])[0]))
                                if mode == "preview" else None)
            if mode == "preview" and renderer.MODULE_ID != "blender":
                raise ValueError("Preview quality is currently supported for Blender")
            output_policy = params.get("output_policy", [""])[0]
            if output_policy not in ("", "keep", "overwrite"):
                raise ValueError("Unknown requeue output policy")
            start, end = int(params["start"][0]), int(params["end"][0])
            if not 0 <= start <= end <= 999999 or end - start >= 10000:
                raise ValueError("Choose a frame range starting at 0 or later with up to 10,000 frames")
        except (KeyError, ValueError) as exc:
            self.respond(400, {"error": str(exc)})
            return

        replacement = uuid4().hex
        final = ROOT / replacement
        staging_root = ROOT / ".requeue-incoming"
        folder = staging_root / replacement
        prepared = promoted = committed = False
        try:
            with database() as db:
                original = db.execute("SELECT * FROM jobs WHERE id = ?", (identifier,)).fetchone()
            if original is None:
                self.respond(400, {"error": "Job not found"})
                return
            if original["archived_at"]:
                self.respond(409, {"error": "This job was archived. Submit the original project to render it again."})
                return
            try:
                validate_frame_range(start, end, original["frame_step"])
                if output_policy and (mode or original["mode"]) != "full":
                    raise ValueError("Output policy requires a full render")
            except ValueError as exc:
                self.respond(400, {"error": str(exc)})
                return

            source = ROOT / identifier
            inputs = (renderer.PROJECT_FILENAME, "assets.json", ".snapshot", "output.json", "output-share.json", "preview.json")
            source_identity = [file_identity(source / name) for name in inputs]
            staging_root.mkdir(exist_ok=True)
            folder.mkdir()
            prepared = True
            (folder / ".requeue-pending").touch()
            self.prepare_requeue(original, folder, final, start, end, output_policy)
            previous_preview = source / "preview.json"
            previous = json.loads(previous_preview.read_text(encoding="utf-8")) if previous_preview.is_file() else None
            if original["mode"] == "preview" and previous is None:
                raise ValueError("Preview settings are missing. Submit a new job from the original project.")
            if mode == "preview" or (mode is None and original["mode"] == "preview"):
                original_output = (previous["original_output"] if previous else
                    json.loads((folder / "output.json").read_text(encoding="utf-8")) if (folder / "output.json").is_file() else "")
                selected = preview_settings or previous["settings"]
                share = folder / "output-share.json"
                allowed_root = json.loads(share.read_text(encoding="utf-8")) if share.is_file() else None
                output = preview_render.reserve_output(original_output, allowed_root)
                write_publication_file(folder / "output.json", json.dumps(output))
                write_publication_file(folder / "preview.json", json.dumps(dict(settings=selected, original_output=original_output)))
            elif mode == "full" and previous:
                write_publication_file(folder / "output.json", json.dumps(previous["original_output"]))
            sync_folder(folder)

            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                current = db.execute("SELECT * FROM jobs WHERE id = ?", (identifier,)).fetchone()
                if (current is None
                        or (current["state"] in ("Aborted", "Canceled") and current["state"] != original["state"])
                        or source_identity != [file_identity(source / name) for name in inputs]):
                    raise RequeueConflict("The original job changed while requeueing. Refresh the queue and try again.")
                folder.rename(final)
                promoted = True
                sync_folder(ROOT)
                if mode != "preview" and original["mode"] != "preview":
                    queue_state.transition(db, "cancel", identifier)
                queue_state.enqueue(
                    db, replacement, current["name"], start, end, mode=mode or current["mode"],
                    version=current["blender_version"], step=current["frame_step"],
                    output_format=current["output_format"], priority=current["priority"],
                    batch_size=current["batch_size"], super_smart=current["super_smart"],
                    worker_target=current["worker_target"],
                    source_job_id=current["source_job_id"] or identifier,
                )
            committed = True
        except RequeueConflict as exc:
            self.respond(409, {"error": str(exc)})
            return
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.respond(500, {"error": str(exc)})
            return
        finally:
            if prepared and not committed:
                shutil.rmtree(final if promoted else folder, ignore_errors=True)

        try:
            (final / ".requeue-pending").unlink(missing_ok=True)
        except OSError:
            # Startup removes the marker from committed jobs.
            pass
        self.respond(201, {"id": replacement})



COPY_MARKER = ".queue-copy-incomplete"
BACKUP_MANIFEST = ".managed-backup.json"


def copy_stopped_queue(source, destination):
    """Make an independent queue copy while preserving its internal hardlinks."""
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if destination == source or destination.is_relative_to(source):
        raise ValueError("Choose a destination outside the source queue")
    if not (source / "queue.sqlite").is_file() or (source / COPY_MARKER).exists():
        raise ValueError("Choose a complete queuetie queue")
    if destination.exists():
        raise FileExistsError("Choose a new folder name. The existing destination was kept.")
    if os.path.lexists(source / BACKUP_MANIFEST):
        source, expected, reference_root = selected_backup(source)
        restore_managed_backup(source, backup_destination(str(destination)), expected, reference_root)
        return
    desktop_updates = source / ".desktop-updates"
    if desktop_updates.is_symlink() or (desktop_updates / "manager.lock").is_symlink():
        raise ValueError("Queue copies do not follow symbolic links")
    with ExitStack() as locks:
        if desktop_updates.is_dir():
            locks.enter_context(manager_lock(desktop_updates))
        locks.enter_context(manager_lock(source))
        copy_queue_contents(source, destination)


def copy_queue_contents(source, destination, *, managed=False, live=False, prepare=None,
                        verify=None, reference_root=None, guard=None):
    desktop_updates = source / ".desktop-updates"
    reference_root = reference_root or source
    copied = {}

    def copy_file(path, target):
        info = os.stat(path, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("Queue copies require regular files")
        if info.st_nlink > 1 and not info.st_ino:
            raise ValueError("This filesystem cannot identify a shared queue file.")
        key = (info.st_dev, info.st_ino)
        if info.st_nlink > 1 and key in copied:
            os.link(copied[key], target)
        else:
            shutil.copy2(path, target)
            if info.st_nlink > 1:
                copied[key] = target

    if guard:
        guard()
    with tempfile.TemporaryDirectory(prefix=".queuetie-copy-", dir=destination.parent) as stage:
        staged = Path(stage) / "queue"
        def reject_link(path, names):
            excluded = {"manager.lock"} if Path(path) in (source, desktop_updates) else set()
            if Path(path) == source and managed:
                excluded.update({BACKUP_MANIFEST, BACKUP_CHECKSUMS})
                if live:
                    excluded.update({"queue.sqlite", "queue.sqlite-wal", "queue.sqlite-shm", "queue.sqlite-journal",
                                     "preview-cache", ".desktop-updates"})
            for name in set(names) - excluded:
                info = (Path(path) / name).lstat()
                if (stat.S_ISLNK(info.st_mode)
                        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    raise ValueError("Queue copies do not follow symbolic links")
            return excluded

        shutil.copytree(source, staged, copy_function=copy_file, ignore=reject_link)
        if live:
            with closing(sqlite3.connect((source / "queue.sqlite").as_uri() + "?mode=ro", uri=True)) as original:
                with closing(sqlite3.connect(staged / "queue.sqlite")) as snapshot:
                    original.backup(snapshot)
                    snapshot.execute("PRAGMA journal_mode=DELETE")
                    snapshot.execute("DELETE FROM managed_backups")
                    snapshot.execute("""UPDATE backup_schedule SET enabled=0, next_due=NULL,
                                        last_success=NULL, last_error=NULL, retry_at=NULL,
                                        rotation_backup_id=NULL, queue_identity=NULL WHERE id=1""")
                    snapshot.commit()
        if verify:
            verify(staged)
        # Rebase only queue-owned, canonical frame names in this exact job.
        # External shares and user-defined delivery patterns stay unchanged.
        for reference in (() if managed else staged.glob("*/frame_*.output")):
            job = reference.parent.name
            if not re.fullmatch(r"[a-f0-9]{32}", job) or not re.fullmatch(r"frame_[0-9]{4,6}", reference.stem):
                continue
            target = Path(reference.read_text(encoding="utf-8"))
            if target.parent != source / job or target.stem != reference.stem:
                continue
            if not (reference.parent / target.name).is_file():
                raise ValueError(f"Missing queue-owned delivery: {target.name}")
            write_publication_file(reference, str(destination / job / target.name))
        network_file = staged / "network-settings.json"
        original_network = NetworkSettings(network_file, None)
        original_network.path = reference_root / network_file.name
        if original_network.generated(original_network.saved):
            settings = original_network.saved.copy()
            for field in ("certificate", "private_key"):
                settings[field] = str(destination / Path(settings[field]).relative_to(reference_root))
            write_publication_file(network_file, json.dumps(settings) + "\n")
        if managed:
            rebase_managed_outputs(staged, reference_root, destination)
        else:
            with closing(sqlite3.connect((staged / "queue.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
                if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise ValueError("Copied queue failed its SQLite integrity check")
        result = prepare(staged) if prepare else None
        if managed:
            for directory, _, names in os.walk(staged, topdown=False):
                for name in names:
                    with (Path(directory) / name).open("r+b" if os.name == "nt" else "rb") as stream:
                        os.fsync(stream.fileno())
                sync_folder(Path(directory))
        if guard:
            guard()
        destination.mkdir(mode=0o700)
        with manager_lock(destination):
            if any(path.name != "manager.lock" for path in destination.iterdir()):
                raise ValueError("The destination was modified during the copy")
            marker = destination / COPY_MARKER
            marker.touch()
            sync_folder(destination)
            sync_folder(destination.parent)
            for path in staged.iterdir():
                path.rename(destination / path.name)
            sync_folder(destination)
            marker.unlink()
            sync_folder(destination)
        return result


BACKUP_CHECKSUMS = ".managed-backup-checksums.json"


def rebase_managed_outputs(staged, source, destination):
    def rebase(value):
        if not value:
            return value
        path = Path(value)
        if not path.is_absolute():
            return value
        absolute = Path(os.path.abspath(path))
        if not absolute.is_relative_to(source):
            absolute = path.resolve()
            if not absolute.is_relative_to(source):
                return value
        target = str(destination / absolute.relative_to(source))
        return target + os.sep if value.endswith(("/", os.sep)) else target

    for folder in staged.iterdir():
        if not folder.is_dir() or not re.fullmatch(r"[a-f0-9]{32}", folder.name):
            continue
        for reference in folder.glob("frame_*.output"):
            previous = reference.read_text(encoding="utf-8")
            value = rebase(previous)
            if value != previous:
                expected = staged / Path(value).relative_to(destination)
                if not expected.is_file():
                    raise ValueError("A queue-owned delivery is missing from the copy.")
                write_publication_file(reference, value)
        preview = folder / "preview.json"
        if preview.is_file():
            value = json.loads(preview.read_text(encoding="utf-8"))
            original = rebase(value["original_output"])
            if original != value["original_output"]:
                value["original_output"] = original
                write_publication_file(preview, json.dumps(value))
        for name in ("output.json", "output-share.json"):
            config = folder / name
            if config.is_file():
                previous = json.loads(config.read_text(encoding="utf-8"))
                value = rebase(previous)
                if value != previous:
                    write_publication_file(config, json.dumps(value))

    with database_at(staged) as db:
        for row in db.execute("SELECT job_id, frame, receipt FROM frame_grants WHERE receipt IS NOT NULL"):
            receipt = json.loads(row["receipt"])
            previous = receipt.get("target")
            target = rebase(previous)
            if target != previous:
                receipt["target"] = target
                db.execute("UPDATE frame_grants SET receipt=? WHERE job_id=? AND frame=?",
                           (json.dumps(receipt), row["job_id"], row["frame"]))


def database_at(folder):
    return queue_storage.database(folder / "queue.sqlite")


def backup_inventory(folder):
    files = {}
    seen = {}
    total = 0

    def inaccessible(error):
        raise error

    for directory, children, names in os.walk(folder, onerror=inaccessible):
        parent = Path(directory)
        for name in children:
            info = (parent / name).lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("A backup contains a linked folder.")
        for name in sorted(names):
            if parent == folder and name in {BACKUP_MANIFEST, BACKUP_CHECKSUMS, "manager.lock"}:
                continue
            path = parent / name
            info = archive_regular(path)
            key = (info.st_dev, info.st_ino)
            linked = info.st_ino != 0 and info.st_nlink > 1
            if linked and key in seen:
                digest, first = seen[key]
            else:
                digest = frame_digest(path)
                first = path.relative_to(folder).as_posix()
                total += info.st_size
                if linked:
                    seen[key] = digest, first
            files[path.relative_to(folder).as_posix()] = [digest, first]
        children.sort()
    return files, total


def backup_database_info(folder):
    with closing(sqlite3.connect((folder / "queue.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != queue_storage.SCHEMA_VERSION:
            raise ValueError("This backup needs a manager compatible with its queue format.")
        module = db.execute("SELECT renderer_id FROM render_settings WHERE id=1").fetchone()
        if not module or module[0] != renderer.MODULE_ID:
            raise ValueError("This backup uses a different renderer integration.")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("The backup database failed verification.")
        jobs = db.execute("SELECT id, archived_at FROM jobs").fetchall()
        for identifier, archived in jobs:
            if (not re.fullmatch(r"[a-f0-9]{32}", identifier)
                    or not (folder / identifier).is_dir()
                    or (not archived and not (folder / identifier / renderer.PROJECT_FILENAME).is_file())):
                raise ValueError("A job folder or required project is missing from the copy.")
        return dict(jobs=len(jobs),
                    history=db.execute("SELECT COUNT(*) FROM render_history").fetchone()[0])


def read_backup_manifest(folder, identifier=None):
    if (folder / COPY_MARKER).exists():
        raise ValueError("The backup was interrupted.")
    path = folder / BACKUP_MANIFEST
    try:
        archive_regular(path)
    except FileNotFoundError as exc:
        raise ValueError("No complete managed backup was found in that folder.") from exc
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("format") != 1
            or not re.fullmatch(r"[a-f0-9]{32}", str(manifest.get("id")))
            or (identifier is not None and manifest.get("id") != identifier)):
        raise ValueError("The backup folder no longer matches the recorded backup.")
    return manifest


def backup_destination(raw):
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("Enter the full path of a new folder on the queue host.")
    if os.path.lexists(path):
        raise ValueError("That folder already exists. Choose a new folder name.")
    parent = path.parent.resolve(strict=True)
    destination = parent / path.name
    if inside_active_queue(parent):
        raise ValueError("Choose a folder outside the active queue.")
    if any((folder / BACKUP_MANIFEST).exists() for folder in (parent, *parent.parents)):
        raise ValueError("Choose a folder outside existing managed backups.")
    return destination


def inside_active_queue(folder):
    return folder.is_relative_to(ROOT) or any(candidate.samefile(ROOT) for candidate in (folder, *folder.parents))


def prepare_managed_backup(staged, identifier, destination):
    counts = backup_database_info(staged)
    files, size = backup_inventory(staged)
    checksums = staged / BACKUP_CHECKSUMS
    write_publication_file(checksums, json.dumps({"queue_root": str(destination), "files": files}))
    manifest = dict(format=1, id=identifier, bytes=size,
                    checksums=frame_digest(checksums), **counts)
    write_publication_file(staged / BACKUP_MANIFEST, json.dumps(manifest))
    return counts | {"bytes": size}


def backup_source(identifier):
    with database() as db:
        row = db.execute("SELECT path FROM managed_backups WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise ValueError("This backup is not registered with the active queue.")
    source = Path(row["path"])
    if source.resolve(strict=True) != source:
        raise ValueError("The path of the managed backup changed.")
    return selected_backup(source, identifier)


def selected_backup(source, identifier=None):
    source = Path(source).expanduser()
    if not source.is_absolute():
        raise ValueError("Enter the full path of a managed backup folder on the queue host.")
    source = source.resolve(strict=True)
    manifest = read_backup_manifest(source, identifier)
    checksums = source / BACKUP_CHECKSUMS
    archive_regular(checksums)
    raw = checksums.read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest.get("checksums"):
        raise ValueError("The backup verification file has changed.")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict) or not isinstance(payload.get("queue_root"), str):
        raise ValueError("The backup has no valid recorded queue location.")
    reference_root = Path(payload["queue_root"])
    if not reference_root.is_absolute():
        raise ValueError("The backup has no valid recorded queue location.")
    return source, payload["files"], reference_root


def verify_backup_files(folder, expected):
    actual, _ = backup_inventory(folder)
    if actual != expected:
        raise ValueError("Backup verification failed. Files are missing, changed, or no longer share their stored data.")
    return backup_database_info(folder)


def restore_managed_backup(source, destination, expected, reference_root):
    archive_regular(source / "manager.lock")
    with manager_lock(source, create=False):
        return copy_queue_contents(source, destination, managed=True,
                                   verify=lambda staged: verify_backup_files(staged, expected),
                                   prepare=backup_database_info, reference_root=reference_root)


class BackupDeferred(ValueError):
    pass


def create_managed_backup(server, identifier, destination, *, scheduled_for=None, guard=None):
    pairing = server.pairing
    if not server.studio_update_lock.acquire(blocking=False):
        raise BackupDeferred("Waiting for the manager update to finish.")
    try:
        with ARCHIVE_LOCK, CLEANUP_LOCK:
            with pairing.backup_gate:
                if pairing.posts_in_progress:
                    raise BackupDeferred("Waiting for queue changes and uploads to finish.")
                if server.workstation.status()["next"] is not None:
                    raise BackupDeferred("Waiting for this workstation to finish switching queues.")
                pairing.backup_active = True
            try:
                with UPLOAD_LOCK, verified_assets.STORE_LOCK, database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    if (pairing.active_jobs or pairing.pending_finalizations or UPLOAD_RESERVATIONS
                            or db.execute("SELECT 1 FROM jobs WHERE state='Rendering' LIMIT 1").fetchone()
                            or db.execute("SELECT 1 FROM frame_grants WHERE state='Received' LIMIT 1").fetchone()
                            or any(ROOT.glob("*/frame_*.publishing"))):
                        raise BackupDeferred("Waiting for rendering and pending delivery to finish.")
                    db.execute("""INSERT INTO managed_backups
                                  (id, path, created_at, scheduled_for, schedule_owner) VALUES (?,?,?,?,?)
                                  ON CONFLICT(path) DO UPDATE SET id=excluded.id, created_at=excluded.created_at,
                                  scheduled_for=excluded.scheduled_for, schedule_owner=excluded.schedule_owner,
                                  verified_at=NULL, verification=NULL, retired_path=NULL""",
                               (identifier, str(destination), time(), scheduled_for,
                                backup_queue_identity() if scheduled_for is not None else None))
                with database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    return copy_queue_contents(ROOT, destination, managed=True, live=True, guard=guard,
                                               prepare=lambda staged: prepare_managed_backup(staged, identifier, destination))
            finally:
                with pairing.backup_gate:
                    pairing.backup_active = False
    finally:
        server.studio_update_lock.release()


def backup_directory_identity(folder):
    info = folder.lstat()
    if (not stat.S_ISDIR(info.st_mode) or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("The backup folder identity could not be verified.")
    return [info.st_dev, info.st_ino]


def backup_queue_identity():
    return json.dumps([str(ROOT), backup_directory_identity(ROOT)])


def check_schedule_folder(folder, expected=None):
    if not folder.is_absolute():
        raise ValueError("Enter the full path of a backup destination folder on this host.")
    requested = folder
    folder = folder.resolve(strict=True)
    identity = backup_directory_identity(folder)
    if inside_active_queue(folder):
        raise ValueError("Choose a destination outside the active queue.")
    if any((parent / BACKUP_MANIFEST).exists() for parent in (folder, *folder.parents)):
        raise ValueError("Choose a destination outside existing managed backups.")
    if expected is not None and (identity != expected or folder != requested):
        raise ValueError("The backup destination changed. Check the drive and save its location again.")
    return folder, identity


def read_backup_schedule(db):
    return dict(db.execute("SELECT * FROM backup_schedule WHERE id=1").fetchone())


def backup_proof(row, *, verify_files):
    path = Path(row["path"])
    if path.resolve(strict=True) != path:
        raise ValueError("The backup location changed.")
    identity = backup_directory_identity(path)
    archive_regular(path / "manager.lock")
    metadata = read_backup_manifest(path, row["id"])
    proof = json.dumps([identity, metadata["checksums"]])
    if row["verification"] and proof != row["verification"]:
        raise ValueError("The backup contents or folder changed.")
    if verify_files:
        source, files, _ = selected_backup(path, row["id"])
        verify_backup_files(source, files)
        after = read_backup_manifest(path, row["id"])
        if [backup_directory_identity(path), after["checksums"]] != [identity, metadata["checksums"]]:
            raise ValueError("The backup changed during verification.")
    return proof


def retire_scheduled_backup(row):
    path = Path(row["path"])
    archive_regular(path / "manager.lock")
    with ExitStack() as locks:
        locks.enter_context(manager_lock(path, create=False))
        # Recheck the recorded location after obtaining the queue lock.
        proof = backup_proof(row, verify_files=True)
        holder = Path(tempfile.mkdtemp(prefix=".queuetie-retired-", dir=path.parent))
        retired = holder / path.name
        try:
            with database() as db:
                db.execute("UPDATE managed_backups SET retired_path=? WHERE id=?", (str(retired), row["id"]))
            if os.name == "nt":
                # Windows can refuse renames while our lock file is open.
                locks.close()
            path.rename(retired)
            sync_folder(path.parent)
            sync_folder(holder)
            moved = dict(row, path=str(retired))
            if os.name == "nt":
                with manager_lock(retired, create=False):
                    if backup_proof(moved, verify_files=True) != proof:
                        raise ValueError("The backup changed during rotation.")
            elif backup_proof(moved, verify_files=True) != proof:
                raise ValueError("The backup changed during rotation.")
            shutil.rmtree(retired)
            holder.rmdir()
            sync_folder(path.parent)
            with database() as db:
                db.execute("DELETE FROM managed_backups WHERE id=?", (row["id"],))
        except (OSError, ValueError, sqlite3.Error):
            # Keep any moved copy at the recorded location for manual recovery.
            if not os.path.lexists(retired):
                holder.rmdir()
                with database() as db:
                    db.execute("UPDATE managed_backups SET retired_path=NULL WHERE id=?", (row["id"],))
            raise


def rotate_scheduled_backups(retain_count, shutdown, replacement_id):
    with database() as db:
        backups = [dict(row) for row in db.execute("""
            SELECT * FROM managed_backups
            WHERE schedule_owner=? AND scheduled_for IS NOT NULL AND verified_at IS NOT NULL
            ORDER BY scheduled_for DESC, verified_at DESC, id DESC
        """, (backup_queue_identity(),))]
    if len(backups) <= retain_count:
        return sum(bool(row["retired_path"]) for row in backups)
    retained = skipped = 0
    for row in backups:
        if shutdown.is_set():
            break
        if row["retired_path"]:
            try:
                if os.path.lexists(row["retired_path"]):
                    raise ValueError("A retired copy needs review.")
                backup_proof(row, verify_files=False)
                # The process stopped before moving the original directory.
                with database() as db:
                    db.execute("UPDATE managed_backups SET retired_path=NULL WHERE id=?", (row["id"],))
                row["retired_path"] = None
            except (OSError, ValueError, sqlite3.Error, KeyError):
                skipped += 1
                continue
        try:
            if retained < retain_count:
                backup_proof(row, verify_files=row["id"] != replacement_id)
                retained += 1
            else:
                retire_scheduled_backup(row)
        except (OSError, RuntimeError, ValueError, sqlite3.Error, KeyError):
            skipped += 1
    return skipped


def scheduled_backup(server, schedule, shutdown):
    due = schedule["next_due"]
    folder, _ = check_schedule_folder(Path(schedule["folder"]), json.loads(schedule["folder_identity"]))

    def guard():
        if shutdown.is_set():
            raise BackupDeferred("Waiting for the manager to restart.")
        check_schedule_folder(folder, json.loads(schedule["folder_identity"]))

    with database() as db:
        attempts = [dict(row) for row in db.execute("""
            SELECT * FROM managed_backups WHERE scheduled_for=? AND schedule_owner=? ORDER BY created_at DESC
        """, (due, backup_queue_identity()))]
    completed = None
    # A restart after publishing but before recording completion can reuse the verified copy.
    for row in attempts:
        try:
            completed = row["id"], backup_proof(row, verify_files=True)
            break
        except (OSError, ValueError, KeyError):
            continue
    if completed is None:
        identifier = uuid4().hex
        name = time_display_for_backup(time()) + "-" + identifier[:8]
        destination = backup_destination(str(folder / name))
        try:
            create_managed_backup(server, identifier, destination, scheduled_for=due, guard=guard)
            proof = backup_proof({"path": str(destination), "id": identifier, "verification": None},
                                 verify_files=True)
        except (OSError, ValueError, sqlite3.Error):
            if not os.path.lexists(destination):
                with database() as db:
                    db.execute("DELETE FROM managed_backups WHERE id=?", (identifier,))
            raise
        completed = identifier, proof

    identifier, proof = completed
    now = time()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE managed_backups SET verified_at=?, verification=? WHERE id=?", (now, proof, identifier))
        db.execute("""UPDATE backup_schedule SET last_success=?, next_due=?, last_error=NULL, retry_at=NULL,
                      rotation_backup_id=? WHERE id=1""", (now, now + schedule["interval_days"] * 86400, identifier))
    finish_scheduled_rotation(identifier, schedule["retain_count"], shutdown, just_verified=True)


def finish_scheduled_rotation(identifier, retain_count, shutdown, *, just_verified=False):
    if shutdown.is_set():
        return
    with database() as db:
        replacement = db.execute("""SELECT * FROM managed_backups WHERE id=? AND schedule_owner=?
                                    AND scheduled_for IS NOT NULL AND verified_at IS NOT NULL
                                    AND retired_path IS NULL""", (identifier, backup_queue_identity())).fetchone()
    warning = None
    try:
        if replacement is None:
            raise ValueError("Scheduled replacement is unavailable.")
        backup_proof(replacement, verify_files=not just_verified)
    except (OSError, ValueError, KeyError):
        warning = "Rotation skipped because the new backup could no longer be verified."
    else:
        skipped = rotate_scheduled_backups(retain_count, shutdown, identifier)
        if skipped:
            warning = f"Rotation kept {skipped} backup(s) that were unavailable, changed, or in use."
    if not shutdown.is_set():
        with database() as db:
            db.execute("UPDATE backup_schedule SET last_error=?, rotation_backup_id=NULL WHERE id=1", (warning,))


def time_display_for_backup(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("queuetie-%Y%m%d-%H%M%SZ")


class ManagedBackupOperations:
    def __init__(self):
        self.lock = threading.Lock()
        self.status = None
        self.automatic_running = False
        self.automatic_message = ''

    def start(self, server, action, identifier, source, destination):
        with self.lock:
            if self.automatic_running or (self.status and self.status["running"]):
                raise ValueError("Another backup operation is already running.")
            operation = uuid4().hex
            self.status = {"operation": operation, "running": True}
            threading.Thread(target=self.process, args=(server, action, identifier, source, destination, operation),
                             daemon=True).start()
            return dict(self.status)

    def process(self, server, action, identifier, source, destination, operation):
        state = {"operation": operation, "running": False}
        try:
            if action == "create":
                state.update(create_managed_backup(server, uuid4().hex, destination), path=str(destination))
            else:
                source, expected, reference_root = selected_backup(source) if source else backup_source(identifier)
                if action == "verify":
                    state.update(verify_backup_files(source, expected))
                else:
                    counts = restore_managed_backup(source, destination, expected, reference_root)
                    state.update(counts, path=str(destination))
        except (ValueError, RuntimeError) as exc:
            state["error"] = str(exc)
        except (OSError, sqlite3.Error):
            state["error"] = "Could not complete the backup operation. Check access, free space and the backup folder."
        finally:
            with self.lock:
                self.status = state

    def configure_schedule(self, params):
        enabled = params.get("enabled", ["0"])[0]
        interval = params.get("interval", [""])[0]
        retain = params.get("retain", [""])[0]
        if (enabled not in ("0", "1") or not re.fullmatch(r"[0-9]{1,3}", interval)
                or not re.fullmatch(r"[0-9]{1,2}", retain)
                or not 1 <= int(interval) <= 365 or not 1 <= int(retain) <= 50):
            raise ValueError("Choose an interval of 1–365 days and keep 1–50 scheduled backups.")
        cadence, count = int(interval), int(retain)
        folder = params.get("folder", [""])[0].strip()
        identity = None
        enabled = enabled == "1"
        if enabled:
            path, identity = check_schedule_folder(Path(folder).expanduser())
            folder = str(path)
        key = json.dumps(identity) if identity else None
        owner = backup_queue_identity() if enabled else None
        with self.lock:
            if self.automatic_running:
                raise ValueError("Wait for the scheduled backup and rotation to finish.")
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                previous = read_backup_schedule(db)
                same = (previous["enabled"] and previous["folder"] == folder
                        and previous["interval_days"] == cadence and previous["folder_identity"] == key
                        and previous["queue_identity"] == owner)
                next_due = (previous["next_due"] if same else time() + cadence * 86400) if enabled else None
                db.execute("""UPDATE backup_schedule SET enabled=?, folder=?, folder_identity=?, interval_days=?,
                               retain_count=?, next_due=?, retry_at=NULL, last_error=NULL,
                               rotation_backup_id=?, queue_identity=? WHERE id=1""",
                               (int(enabled), folder, key, cadence, count, next_due,
                            previous["rotation_backup_id"] if enabled and same else None, owner))
            self.automatic_message = ""
        return {"ok": True}

    def run_schedule(self, server, shutdown):
        while not shutdown.is_set():
            try:
                self.check_schedule(server, shutdown)
            except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
                print(f"Scheduled backup: {exc}", flush=True)
            shutdown.wait(5)

    def check_schedule(self, server, shutdown):
        with self.lock:
            if self.automatic_running or (self.status and self.status["running"]):
                return
            with database() as db:
                schedule = read_backup_schedule(db)
                if schedule["enabled"] and schedule["queue_identity"] != backup_queue_identity():
                    db.execute("""UPDATE backup_schedule SET enabled=0, next_due=NULL, retry_at=NULL,
                                  rotation_backup_id=NULL, last_error=? WHERE id=1""",
                               ("The active queue folder changed. Review and save the backup schedule.",))
                    return
            now = time()
            due = schedule["next_due"] is not None and schedule["next_due"] <= now
            if (not schedule["enabled"] or (not due and not schedule["rotation_backup_id"])
                    or (schedule["retry_at"] or 0) > now):
                return
            self.automatic_running = True
            self.automatic_message = "Checking queue and backup destination."
        try:
            if server.pairing.active_jobs or server.pairing.pending_finalizations:
                raise BackupDeferred("Waiting for rendering and pending delivery to finish.")
            if schedule["rotation_backup_id"]:
                finish_scheduled_rotation(schedule["rotation_backup_id"], schedule["retain_count"], shutdown)
            else:
                scheduled_backup(server, schedule, shutdown)
        except BackupDeferred as exc:
            with self.lock:
                self.automatic_message = str(exc)
        except (OSError, ValueError, sqlite3.Error, KeyError) as exc:
            with self.lock:
                self.automatic_message = ""
            message = str(exc) if isinstance(exc, ValueError) else (
                "The scheduled backup failed. Check the destination, access and free space.")
            with database() as db:
                db.execute("UPDATE backup_schedule SET last_error=?, retry_at=? WHERE id=1", (message, time() + 60))
        else:
            with self.lock:
                self.automatic_message = ""
        finally:
            with self.lock:
                self.automatic_running = False

    def schedule_status(self):
        with database() as db:
            schedule = read_backup_schedule(db)
        schedule.pop("folder_identity")
        schedule.pop("rotation_backup_id")
        schedule.pop("queue_identity")
        with self.lock:
            schedule.update(running=self.automatic_running, message=self.automatic_message)
        schedule["overdue"] = bool(schedule["enabled"] and (schedule["next_due"] or 0) <= time())
        return schedule

    def list(self):
        schedule = self.schedule_status()
        with database() as db:
            rows = [dict(row) for row in db.execute("""
                SELECT id, path, created_at, scheduled_for, verified_at, retired_path
                FROM managed_backups ORDER BY created_at DESC
            """)]
        for row in rows:
            try:
                if row["retired_path"] or row["scheduled_for"] is not None and row["verified_at"] is None:
                    raise ValueError("Backup is awaiting verification or rotation recovery.")
                manifest = read_backup_manifest(Path(row["path"]), row["id"])
                row.update(state="ready", bytes=manifest["bytes"])
            except (OSError, ValueError, KeyError):
                row.update(state="unavailable")
        return {"backups": rows, "schedule": schedule}


MANAGED_BACKUPS = ManagedBackupOperations()


def main(on_ready=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer-executable", "--blender", dest="blender", default=renderer.DEFAULT_EXECUTABLE)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--cycles-device", choices=DEVICES, default=default_device())
    parser.add_argument("--worker-bind", help="Private LAN IP to listen on for workers")
    parser.add_argument("--worker-port", type=int, default=8766)
    parser.add_argument("--worker-advertised-host", default=os.environ.get("QUEUETIE_WORKER_HOST"),
                        help="Private DNS name or IPv4 address advertised in pairing links")
    parser.add_argument("--copy-queue-to", type=Path, help="Copy the stopped QUEUETIE_DATA queue to a new folder")
    options = parser.parse_args()
    if options.copy_queue_to:
        try:
            copy_stopped_queue(ROOT, options.copy_queue_to)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            parser.exit(1, f"{exc}\n")
        return
    if getattr(renderer, "REQUIRES_EXPLICIT_QUEUE", False) and not os.environ.get("QUEUETIE_DATA"):
        parser.error("Set QUEUETIE_DATA to a separate pilot queue folder")
    cycles_device = None if options.cycles_device == "SCENE" else options.cycles_device
    blender = shutil.which(options.blender)
    if blender is None:
        parser.error("Pass the renderer executable with --renderer-executable")
    if any(host and not all(char.isascii() and (char.isalnum() or char in ".-") for char in host)
           for host in (options.worker_advertised_host, os.environ.get("QUEUETIE_TEAM_HOST"))):
        parser.error("Use a private DNS name or IPv4 address for --worker-advertised-host")
    try:
        with manager_lock(ROOT):
            if (ROOT / BACKUP_MANIFEST).exists():
                raise RuntimeError("Restore this managed backup to a new queue folder before opening it.")
            if (ROOT / COPY_MARKER).exists():
                raise RuntimeError("The queue copy was interrupted. Restore to a new folder from a complete backup.")
            while serve_manager(options, blender, cycles_device, on_ready):
                on_ready = None
                os.environ.pop("QUEUETIE_START_DRAINED", None)
    except RuntimeError as exc:
        parser.exit(1, f"{exc}\n")


def serve_manager(options, blender, cycles_device, on_ready):
    server = RenderHTTPServer(("127.0.0.1", options.port), Handler)
    server.restart_requested = False
    secret = os.environ.get("QUEUETIE_WORKER_KEY", "") if options.worker_bind else ""
    if secret and len(secret) < 24:
        raise RuntimeError("Set QUEUETIE_WORKER_KEY to a secret of at least 24 characters")
    server.network = NetworkSettings(ROOT / "network-settings.json", options.worker_advertised_host)
    studio_host = os.environ.get("QUEUETIE_STUDIO_HOST")
    if studio_host and not server.network.path.exists():
        server.network.saved.update(worker_host=studio_host, team_host=studio_host)
        server.network.setup_https(studio_host)
        server.network = NetworkSettings(server.network.path, options.worker_advertised_host)
    pairing = Pairing(options.worker_bind, options.worker_port, secret, server.network)
    server.pairing = pairing
    pairing.draining = os.environ.get("QUEUETIE_START_DRAINED") == "1"
    server.studio_update_lock = threading.Lock()
    server.team = TeamAccess(server.network.active["team_host"],
                             require_tls=bool(studio_host and os.environ.get("QUEUETIE_STUDIO_SECURE_TEAMS") == "1"))
    pairing.manager = server
    server.output_root = os.environ.get("QUEUETIE_OUTPUT_ROOT", "")
    project_outputs = os.environ.get("QUEUETIE_STUDIO_PROJECT_OUTPUTS")
    server.studio_project_outputs = (project_outputs == "1" or
                                     project_outputs is None and studio_update_path() is not None
                                     and server.output_root == "/queue/outputs")
    server.gateway_key = os.environ.get("QUEUETIE_GATEWAY_KEY", "")
    if server.gateway_key and len(server.gateway_key) < 24:
        raise RuntimeError("QUEUETIE_GATEWAY_KEY must be at least 24 characters")
    server.blender_version = executable_version(blender)
    server.studio = bool(studio_host or studio_update_path() or os.environ.get("QUEUETIE_HEADLESS_STUDIO") == "1")
    studio_default = None
    if server.studio:
        setting = os.environ.get("QUEUETIE_STUDIO_RENDERING", "")
        if setting not in ("", "0", "1"):
            raise RuntimeError("Set QUEUETIE_STUDIO_RENDERING to 0 or 1 for initial setup.")
        studio_default = setting == "1" if setting else (ROOT / "queue.sqlite").exists()
    server.renderer_executable = blender
    with database() as db:
        queue_storage.migrate(db, renderer.MODULE_ID,
                              allow_untagged_jobs=not getattr(renderer, "REQUIRES_EXPLICIT_QUEUE", False))
    recover_archives()
    recover_deleted_jobs()
    shutil.rmtree(ROOT / ".asset-incoming", ignore_errors=True)
    with database() as db:
        known_jobs = {row[0] for row in db.execute("SELECT id FROM jobs")}
    recover_requeues(known_jobs)
    for marker in ROOT.glob("*/.snapshot"):
        folder = marker.parent
        if folder.name not in known_jobs and re.fullmatch(r"[a-f0-9]{32}", folder.name) and not folder.is_symlink():
            shutil.rmtree(folder)
    recover_outputs()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        queue_storage.interrupt_attempts(db)
        queue_state.transition(db, "recover")
        worker_settings = list(db.execute("SELECT id, alias, pool, draining FROM worker_settings"))
        historical_jobs = [row[0] for row in db.execute("""
            SELECT jobs.id FROM jobs LEFT JOIN render_history ON render_history.job_id = jobs.id
            WHERE jobs.state IN ('Complete', 'Finished') AND render_history.job_id IS NULL
        """)]
        for identifier in historical_jobs:
            save_job_history(db, identifier)
    try:
        pairing.broker.worker_power = json.loads((ROOT / "worker-power.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        print("Worker power preferences could not be read.", flush=True)
    pairing.broker.worker_aliases = {row["id"]: row["alias"] for row in worker_settings}
    pairing.broker.worker_settings = {row["id"]: (row["pool"], bool(row["draining"])) for row in worker_settings}
    for preview in (ROOT / "preview-cache").glob("preview-*"):
        if preview.is_dir() and not preview.is_symlink():
            shutil.rmtree(preview, ignore_errors=True)
    with database() as db:
        paired_workers = db.execute("SELECT 1 FROM worker_tokens WHERE worker_id != '' AND revoked=0 LIMIT 1").fetchone()
    if options.worker_bind or pairing.key_file.is_file() or pairing.nearby_enabled or paired_workers:
        try:
            pairing.enable()
        except (OSError, ValueError) as exc:
            print(f"LAN worker setup: {exc}", flush=True)
        if pairing.recovery_enabled and not pairing.recovery_thread:
            pairing.recovery_thread = threading.Thread(target=pairing.maintain_interfaces, daemon=True)
            pairing.recovery_thread.start()
    shutdown = threading.Event()
    server.workstation = Workstation(ROOT / "workstation.json", blender, cycles_device,
                                    server.blender_version, studio_default=studio_default)
    if not server.gateway_key:
        try:
            server.team.restore(server)
        except (OSError, ValueError, sqlite3.Error) as exc:
            print(f"Team access setup: {exc}", flush=True)
    render_thread = threading.Thread(target=render_loop, args=(blender, cycles_device, pairing, server.blender_version,
                                                              shutdown, server.workstation), daemon=True)
    server.render_thread = render_thread
    render_thread.start()
    backup_thread = threading.Thread(target=MANAGED_BACKUPS.run_schedule, args=(server, shutdown), daemon=True)
    backup_thread.start()
    print(f"queuetie is running at http://127.0.0.1:{server.server_port}", flush=True)
    previous_signal = None
    if threading.current_thread() is threading.main_thread():
        def terminate(signum, frame):
            raise KeyboardInterrupt
        previous_signal = signal.signal(signal.SIGTERM, terminate)
    try:
        if on_ready:
            on_ready()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutdown.set()
        pairing.recovery_stop.set()
        if pairing.recovery_thread:
            pairing.recovery_thread.join(timeout=5)
        server.workstation.stop()
        render_thread.join(timeout=3)
        backup_thread.join(timeout=1)
        server.server_close()
        server.team.stop()
        pairing.discovery_stop.set()
        if pairing.discovery_thread:
            pairing.discovery_thread.join(timeout=1)
        for listener in list(pairing.listeners.values()):
            listener.shutdown()
            listener.server_close()
        if previous_signal is not None:
            signal.signal(signal.SIGTERM, previous_signal)
    if server.restart_requested:
        options.port = server.server_port
        if pairing.listener:
            options.worker_port = pairing.listener.server_port
    return server.restart_requested


if __name__ == "__main__":
    main()
