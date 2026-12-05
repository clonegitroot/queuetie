"""Local queuetie prototype. Run from a terminal with Python 3."""
import argparse
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from contextlib import contextmanager, nullcontext
import hashlib
import hmac
import ipaddress
import json
import os
import re
from pathlib import Path, PureWindowsPath
import secrets
from queue import Empty, Queue
import shutil
import signal
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import tempfile
from time import monotonic, time
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler
from urllib.error import HTTPError
from urllib.request import Request
from urllib.parse import parse_qs, quote, urlsplit
from uuid import uuid4

from lan import Broker, RenderHTTPServer, open_endpoint, pairing_details, serve_workers, worker_loop
from asset_paths import PLATFORMS, absolute, mapped_path, platform_name, validate_mappings
from thumbnails import image_bytes
from updates import VERSION, check_update
from render_modules import renderer, resolve_device

DEVICES, FORMATS = renderer.DEVICES, renderer.FORMATS
default_device, executable_version = renderer.default_device, renderer.executable_version
render_args, batch_args, valid_frame = renderer.render_args, renderer.batch_args, renderer.valid_frame


ROOT = Path(os.environ.get("QUEUETIE_DATA", os.environ.get("QUEUETY_DATA", "data"))).resolve()
DASHBOARD = Path(__file__).with_name("dashboard.html")
LOCAL_RENDER = threading.Lock()


@contextmanager
def database():
    connection = sqlite3.connect(ROOT / "queue.sqlite")
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()




@contextmanager
def manager_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "manager.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            if lock.seek(0, os.SEEK_END) == 0:
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("The queue folder is already in use by another manager") from exc
        else:
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("The queue folder is already in use by another manager") from exc
        yield

def job_frames(job):
    frames = range(job["start"], job["end"] + 1, job["frame_step"])
    if job["mode"] == "test":
        return sorted({frames[0], frames[(len(frames) - 1) // 2], frames[-1]})
    return frames



def job_tasks(job):
    frames = job_frames(job)
    size = job["batch_size"] or len(frames)
    return [list(frames[start:start + size]) for start in range(0, len(frames), size)]


def unrendered_frames(job, frames):
    folder = ROOT / job["id"]
    return [frame for frame in frames if not (folder / f"frame_{frame:04d}.png").exists()
            and not (folder / f"frame_{frame:04d}.output").exists()]


def run_blender(command, log, active, shutdown, frame, timeout=None, progress=None):
    if not active():
        return False
    deadline = monotonic() + timeout if timeout is not None else None
    with subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT) as process:
        while process.poll() is None:
            if not active():
                process.kill()
                return False
            if progress:
                try:
                    progress()
                except Exception:
                    process.kill()
                    raise
            if deadline is not None and monotonic() >= deadline:
                process.kill()
                raise ValueError(f"Blender timed out preparing frame {frame}")
            shutdown.wait(.25)
        if progress and active():
            progress()
        if process.wait():
            raise ValueError(f"Blender stopped on frame {frame}")
    return True


def frame_files(folder):
    files = {path.name for path in folder.glob("frame_*.png")}
    files.update(path.with_suffix(".png").name for path in folder.glob("frame_*.output"))
    return files


def commit_output(folder, output, preview, target=None):
    if target is None:
        canonical = folder / output.name
        output.replace(canonical)
        if output != preview:
            if preview.is_file():
                preview.replace(folder / preview.name)
            reference = folder / preview.with_suffix(".output").name
            temporary = reference.with_suffix(".reference")
            temporary.write_text(str(canonical), encoding="utf-8")
            temporary.replace(reference)
        return
    if not target.is_absolute():
        raise ValueError(f"Blender output path is not absolute: {target}")
    reference = folder / preview.with_suffix(".output").name
    publish_frame(output, target, reference, preview if output != preview and preview.is_file() else None)
    output.unlink()


def recover_outputs():
    for pending in ROOT.glob("*/frame_*.publishing"):
        try:
            record = json.loads(pending.read_text(encoding="utf-8"))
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


def tidy_scratch(db, days, apply=False):
    if not days:
        return 0
    cutoff = time() - days * 86400
    total = 0
    jobs = db.execute("SELECT id FROM jobs WHERE state IN ('Complete', 'Finished', 'Aborted', 'Canceled', 'Failed')")
    for job in jobs:
        folder = ROOT / job["id"]
        if not folder.is_dir() or any(folder.glob("*.publishing")):
            continue
        for directory in folder.iterdir():
            if directory.is_symlink() or not directory.is_dir() or not directory.name.startswith(("work-", "batch-")):
                continue
            files = [file for file in directory.iterdir() if file.is_file() and not file.is_symlink()]
            if directory.stat().st_mtime >= cutoff or any(file.stat().st_mtime >= cutoff for file in files):
                continue
            total += sum(file.stat().st_size for file in files)
            if apply:
                for file in files:
                    file.unlink(missing_ok=True)
                if not any(directory.iterdir()):
                    directory.rmdir()
    return total



def reassignment_pending(job_id):
    with database() as db:
        return db.execute("SELECT next_worker FROM jobs WHERE id = ?", (job_id,)).fetchone()[0] is not None


def begin_attempt(job_id, frames, executor):
    identifier = uuid4().hex
    with database() as db:
        db.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, 'Running', ?)",
                   (identifier, job_id, json.dumps(frames), executor, time()))
    return identifier


def finish_attempt(db, identifier, state):
    db.execute("UPDATE attempts SET state = ? WHERE id = ?", (state, identifier))


def asset_settings(folder):
    config = folder / "assets.json"
    return json.loads(config.read_text(encoding="utf-8")) if config.is_file() else None


def configured_mappings(db):
    return json.loads(db.execute("SELECT asset_mappings FROM render_settings WHERE id = 1").fetchone()[0])

def process_frames(job, take_frame, blender, device, stopped, shutdown, broker=None, lane=0, uploaded=None, delivered=None):
    folder = ROOT / job["id"]
    scene = folder / renderer.PROJECT_FILENAME
    assets = asset_settings(folder)
    asset_options = {"assets": assets} if assets else {}
    settings = folder / "output.json"
    destination = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else ""
    if job["mode"] == "test":
        destination = ""
    output_format = "PNG" if job["mode"] == "test" else job["output_format"]
    extension, _ = FORMATS[output_format]
    work = folder / f"work-{lane}"
    work.mkdir(exist_ok=True)

    def active():
        if stopped.is_set() or shutdown.is_set():
            return False
        with database() as db:
            return db.execute("SELECT state FROM jobs WHERE id = ?", (job["id"],)).fetchone()["state"] == "Rendering"

    while active():
        if not uploaded and reassignment_pending(job["id"]):
            return
        try:
            frame = take_frame()
        except Empty:
            return
        filename = f"frame_{frame:04d}.png"
        if (folder / filename).exists() or (folder / filename).with_suffix(".output").exists():
            continue
        output = work / f"frame_{frame:04d}{extension}"
        if uploaded:
            assignment, seconds = uploaded
            output = assignment.output / output.name
        else:
            output.unlink(missing_ok=True)
        path_record = work / "destination.txt"
        output_arguments = []
        if destination and delivered is None:
            path_record.unlink(missing_ok=True)
            output_arguments = renderer.destination_args(destination, output_format, frame, path_record)

        attempt = begin_attempt(job["id"], [frame], "LAN" if uploaded or broker else "Manager")
        started = monotonic()
        remote = uploaded[0] if uploaded else None
        target_worker = job["worker_target"]
        attempted_remote = broker and compatible_workers(broker, job["blender_version"], output_format, target_worker)
        if attempted_remote and not uploaded:
            remote = broker.render(scene, output, frame, job["mode"], active, job["blender_version"], output_format, target_worker, assets)
        if not active():
            return
        if (target_worker not in ("", "local") or not job.get("_allow_local", True)) and not remote:
            raise ValueError("Assigned worker is unavailable. Reassign or retry remaining frames.")
        with (folder / "render.log").open("ab", buffering=0) as log:
            if remote:
                log.write(f"queuetie · frame {frame} · rendered by LAN worker ({remote.worker_name})\n".encode())
                command = renderer.inspection_command(blender, scene, output_arguments) if output_arguments else []
            else:
                if attempted_remote:
                    log.write(f"queuetie · frame {frame} · LAN attempt ended; retrying on the manager\n".encode())
                log.write(f"queuetie · frame {frame} · local Cycles device request: {device or 'scene default'}\n".encode())
                command = render_args(blender, scene, work, frame, job["mode"], device, output_arguments, output_format, **asset_options)
            if command:
                # A fallback frame shares the manager's local render slot.
                with (nullcontext() if remote else LOCAL_RENDER):
                    if not run_blender(command, log, active, shutdown, frame):
                        return
        if not valid_frame(output, output_format):
            raise ValueError(f"Frame {frame} did not produce valid {output_format} output")
        preview = output if output_format == "PNG" else work / filename
        if output_format != "PNG" and not hasattr(renderer, "thumbnail_command"):
            preview.unlink(missing_ok=True)
            with (folder / "render.log").open("ab") as log:
                command = renderer.preview_command(blender, scene, output, preview)
                if not run_blender(command, log, active, shutdown, frame, timeout=120):
                    return
            if not valid_frame(preview, "PNG"):
                raise ValueError(f"Frame {frame} did not produce a valid preview")
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            state = db.execute("SELECT state FROM jobs WHERE id = ?", (job["id"],)).fetchone()["state"]
            if state != "Rendering" or stopped.is_set() or shutdown.is_set():
                return
            target = delivered if delivered is not None else (Path(path_record.read_text(encoding="utf-8")) if destination else None)
            commit_output(folder, output, preview, target)
            worker_name = remote.worker_name if remote else "Manager"
            backend = remote.worker_device if remote else device or "SCENE"
            seconds = uploaded[1] if uploaded else remote.seconds if remote else 0
            seconds = seconds or monotonic() - started
            db.execute("INSERT OR REPLACE INTO frame_measurements VALUES (?, ?, ?, ?, ?, ?)",
                       (job["id"], frame, worker_name, job["blender_version"], backend, seconds))
            finish_attempt(db, attempt, "Published")


def process_local_task(job, frames, blender, device, stopped, shutdown):
    folder = ROOT / job["id"]
    scene = folder / renderer.PROJECT_FILENAME
    assets = asset_settings(folder)
    asset_options = {"assets": assets} if assets else {}
    settings = folder / "output.json"
    test = job["mode"] == "test"
    destination = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() and not test else ""
    output_format = "PNG" if test else job["output_format"]
    extension, _ = FORMATS[output_format]
    batch = unrendered_frames(job, frames)
    if not batch:
        return

    def active():
        if stopped.is_set() or shutdown.is_set() or (published_in_batch and reassignment_pending(job["id"])):
            return False
        with database() as db:
            return db.execute("SELECT state FROM jobs WHERE id = ?", (job["id"],)).fetchone()["state"] == "Rendering"

    published_in_batch = False
    if not active() or reassignment_pending(job["id"]):
        return
    attempt = begin_attempt(job["id"], batch, "Manager")
    with tempfile.TemporaryDirectory(prefix="batch-", dir=folder) as directory:
        work = Path(directory)
        retain_preview = not hasattr(renderer, "thumbnail_command")
        command = batch_args(blender, scene, work, batch, output_format, device, destination, test,
                             preview=retain_preview, **asset_options)
        next_index = 0

        def publish_ready():
            nonlocal next_index, published_in_batch
            while next_index < len(batch):
                frame = batch[next_index]
                stem = f"frame_{frame:04d}"
                marker = work / (stem + ".json")
                if not marker.is_file():
                    return
                output = work / (stem + extension)
                preview = work / (stem + ".png")
                if not valid_frame(output, output_format) or (retain_preview and not valid_frame(preview, "PNG")):
                    raise ValueError(f"Frame {frame} did not produce valid output")
                with database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    state = db.execute("SELECT state FROM jobs WHERE id = ?", (job["id"],)).fetchone()["state"]
                    if state != "Rendering" or shutdown.is_set():
                        return
                    record = json.loads(marker.read_text(encoding="utf-8"))
                    target = Path(record["destination"]) if destination else None
                    commit_output(folder, output, preview, target)
                    db.execute("INSERT OR REPLACE INTO frame_measurements VALUES (?, ?, ?, ?, ?, ?)",
                               (job["id"], frame, "Manager", job["blender_version"], device or "SCENE", record["seconds"]))
                next_index += 1
                published_in_batch = True
                if reassignment_pending(job["id"]):
                    return

        with (folder / "render.log").open("ab", buffering=0) as log:
            log.write(f"queuetie · local batch of {len(batch)} frames · Cycles device request: {device or 'scene default'}\n".encode())
            if not run_blender(command, log, active, shutdown, batch[0], progress=publish_ready):
                return
        if active() and next_index != len(batch):
            raise ValueError(f"Blender did not finish frame {batch[next_index]}")
        with database() as db:
            finish_attempt(db, attempt, "Published" if next_index == len(batch) else "Interrupted")

def process_remote_task(job, frames, blender, device, stopped, shutdown, broker, lane):
    frames = unrendered_frames(job, frames)
    if not frames:
        return
    folder = ROOT / job["id"]
    scene = folder / renderer.PROJECT_FILENAME
    output_format = "PNG" if job["mode"] == "test" else job["output_format"]
    target = job["worker_target"]
    assets = asset_settings(folder)
    accepted = False

    def active():
        if stopped.is_set() or shutdown.is_set() or (accepted and reassignment_pending(job["id"])):
            return False
        with database() as db:
            return db.execute("SELECT state FROM jobs WHERE id = ?", (job["id"],)).fetchone()["state"] == "Rendering"

    if not active() or reassignment_pending(job["id"]):
        return
    attempt = begin_attempt(job["id"], frames, target or "LAN")
    with tempfile.TemporaryDirectory(prefix="batch-lan-", dir=folder) as directory:
        work = Path(directory)
        destinations = {}
        output = folder / "output.json"
        destination_args = getattr(renderer, "task_destination_args", None)
        if destination_args and job["mode"] != "test" and output.is_file():
            destination = json.loads(output.read_text(encoding="utf-8"))
            if destination:
                record = work / "destinations.json"
                arguments = destination_args(destination, output_format, frames, record)
                command = renderer.inspection_command(blender, scene, arguments)
                with (folder / "render.log").open("ab", buffering=0) as log:
                    if not run_blender(command, log, active, shutdown, frames[0]):
                        return
                destinations = json.loads(record.read_text(encoding="utf-8"))

        def accept(frame, assignment, seconds):
            nonlocal accepted
            item = Queue()
            item.put(frame)
            delivered = Path(destinations[str(frame)]) if destinations else None
            process_frames(job, item.get_nowait, blender, device, stopped, shutdown, lane=lane,
                           uploaded=(assignment, seconds), delivered=delivered)
            accepted = True

        received = broker.render_batch(scene, work, frames, job["mode"], active, accept,
                                       job["blender_version"], output_format, target, assets)
    with database() as db:
        finish_attempt(db, attempt, "Published" if len(received) == len(frames) else "Interrupted")
    remaining = [frame for frame in frames if frame not in received]
    if remaining and active() and not reassignment_pending(job["id"]):
        if target or not job["_allow_local"]:
            raise ValueError("A render task was interrupted. Retry to render the remaining frames.")
        with LOCAL_RENDER:
            process_local_task(job, remaining, blender, device, stopped, shutdown)


def process_tasks(job, blender, device, stopped, shutdown, broker, helpers, local):
    tasks = Queue()
    for frames in job_tasks(job):
        pending = unrendered_frames(job, frames)
        if pending:
            tasks.put(pending)
    total = tasks.qsize()
    if not total:
        return
    helpers = min(helpers, total - int(local))

    def local_task(frames):
        with LOCAL_RENDER:
            process_local_task(job, frames, blender, device, stopped, shutdown)

    def run_lane(render):
        while not stopped.is_set() and not shutdown.is_set() and not reassignment_pending(job["id"]):
            with database() as db:
                if db.execute("SELECT state FROM jobs WHERE id = ?", (job["id"],)).fetchone()["state"] != "Rendering":
                    return
            try:
                frames = tasks.get_nowait()
            except Empty:
                return
            render(frames)

    with ThreadPoolExecutor(max_workers=helpers + int(local)) as pool:
        futures = [pool.submit(run_lane, local_task)] if local else []
        for lane in range(1, helpers + 1):
            futures.append(pool.submit(run_lane, lambda frames, slot=lane: process_remote_task(
                job, frames, blender, device, stopped, shutdown, broker, slot)))
        done, _ = wait(futures, return_when=FIRST_EXCEPTION)
        for future in done:
            if future.exception():
                stopped.set()
                future.result()


def compatible_workers(broker, version, output_format, target="", batched=False):
    return [worker for worker in broker.snapshot() if worker["online"] and not worker["draining"]
            and (not batched or worker["batched"])
            and (not target or target in (worker["id"], f"pool:{worker['pool']}"))
            and output_format in worker["formats"] and (not version or not worker["version"] or worker["version"] == version)]


class Workstation:
    def __init__(self, path, blender, device, version):
        self.path = path
        self.blender, self.device, self.version = blender, device, version
        self.lock = threading.Lock()
        self.thread = None
        self.shutdown = None
        self.last_contact = 0
        self.error = ""
        self.settings = {"identity": uuid4().hex, "link": "", "paused": False, "queue": None}
        if path.is_file():
            try:
                self.settings.update(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                self.error = "Unable to read saved workstation settings."
        if self.settings["link"]:
            try:
                self.start()
            except ValueError as exc:
                self.error = str(exc)

    def start(self):
        address, secret = pairing_details(self.settings["link"])
        self.shutdown = threading.Event()
        self.last_contact, self.error = 0, ""

        def contact():
            self.last_contact = monotonic()

        def run():
            try:
                worker_loop(address, secret, self.blender, self.device, self.version,
                            identity=self.settings["identity"], shutdown=self.shutdown, on_contact=contact,
                            can_claim=lambda: not self.settings["paused"])
            except (SystemExit, OSError, ValueError) as exc:
                self.error = str(exc)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def status(self):
        with self.lock:
            helping = bool(self.settings["link"])
            return {"helping": helping, "paused": self.settings["paused"],
                    "shared_queue": bool(self.settings["queue"]),
                    "online": helping and bool(self.thread and self.thread.is_alive())
                    and self.last_contact > 0 and monotonic() - self.last_contact < 20, "error": self.error}

    def queue(self):
        with self.lock:
            return self.settings["queue"]

    def change(self, action, link="", queue=None):
        with self.lock:
            if action == "join":
                pairing_details(link)
                if self.thread and self.thread.is_alive():
                    raise ValueError("Disconnect the current team before joining another.")
            settings = dict(self.settings)
            if action == "join":
                settings.update(link=link, queue=queue)
            elif action == "leave":
                settings.update(link="", queue=None)
            else:
                settings["paused"] = action == "pause"
            with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False, encoding="utf-8") as file:
                temp = Path(file.name)
                try:
                    json.dump(settings, file)
                    file.close()
                    temp.replace(self.path)
                finally:
                    temp.unlink(missing_ok=True)
            self.settings = settings
            if action == "leave" and self.shutdown:
                self.shutdown.set()
                self.error = ""
            elif action == "join":
                self.start()

    def available(self):
        with self.lock:
            return not (self.settings["link"] or self.settings["paused"]
                        or (self.thread and self.thread.is_alive()))

    def stop(self):
        if self.shutdown:
            self.shutdown.set()
        if self.thread:
            self.thread.join(timeout=3)


def render_loop(blender, cycles_device, pairing, version, shutdown, workstation):
    cycles_device = resolve_device(blender, cycles_device)
    next_cleanup = 0
    while not shutdown.is_set():
        if monotonic() >= next_cleanup:
            next_cleanup = monotonic() + 3600
            try:
                with database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    days = db.execute("SELECT scratch_days FROM render_settings WHERE id = 1").fetchone()[0]
                    tidy_scratch(db, days, apply=True)
            except (OSError, sqlite3.Error) as exc:
                print(f"Scratch cleanup: {exc}", flush=True)
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            job = None
            broker = pairing.broker if pairing.listener else None
            for candidate in db.execute("SELECT * FROM jobs WHERE state = 'Queued' ORDER BY priority DESC, COALESCE(queue_position, rowid), rowid"):
                target = candidate["worker_target"]
                allow_local = workstation.available()
                format_name = "PNG" if candidate["mode"] == "test" else candidate["output_format"]
                needs_remote = target not in ("", "local") or not allow_local
                reason = ""
                if target == "local" and not allow_local:
                    reason = "Waiting for this workstation to resume local rendering."
                elif needs_remote and (
                    not broker or not compatible_workers(broker, candidate["blender_version"] or version,
                                                         format_name, target, batched=candidate["batch_size"] != 1)
                ):
                    reason = ("Waiting for a compatible worker that supports frame tasks." if candidate["batch_size"] != 1
                              else "Waiting for a compatible render worker.")
                if reason:
                    if candidate["error"] != reason:
                        db.execute("UPDATE jobs SET error = ? WHERE id = ?", (reason, candidate["id"]))
                    continue
                job = dict(candidate)
                job["_allow_local"] = allow_local
                db.execute("UPDATE jobs SET state = 'Rendering', error = '' WHERE id = ?", (job["id"],))
                pairing.active_job = job["id"]
                break
        if not job:
            shutdown.wait(.5)
            continue
        try:
            if job["blender_version"] and version and job["blender_version"] != version:
                raise ValueError(f"Scene requires {renderer.DISPLAY_NAME} {job['blender_version']}. The manager uses {version}.")
            job["blender_version"] = job["blender_version"] or version
            broker = pairing.broker if pairing.listener else None
            stopped = threading.Event()
            output_format = "PNG" if job["mode"] == "test" else job["output_format"]
            target = job["worker_target"]
            local = job["_allow_local"] and target in ("", "local")
            workers = compatible_workers(broker, job["blender_version"], output_format,
                                         target, batched=job["batch_size"] != 1) if broker and target != "local" else []
            if not local and not workers:
                raise ValueError("Assigned worker is unavailable or incompatible. Choose another worker or Auto.")
            if job["batch_size"] != 1:
                process_tasks(job, blender, cycles_device, stopped, shutdown, broker, min(16, len(workers)), local)
            else:
                frames = Queue()
                for frame in job_frames(job):
                    frames.put(frame)
                helpers = min(16, len(workers), max(0, frames.qsize() - int(local)))
                with ThreadPoolExecutor(max_workers=helpers + int(local)) as pool:
                    futures = [pool.submit(process_frames, job, frames.get_nowait, blender, cycles_device,
                                           stopped, shutdown)] if local else []
                    futures.extend(pool.submit(process_frames, job, frames.get_nowait, blender, cycles_device,
                                               stopped, shutdown, broker, lane) for lane in range(1, helpers + 1))
                    done, _ = wait(futures, return_when=FIRST_EXCEPTION)
                    for future in done:
                        if future.exception():
                            stopped.set()
                            future.result()
            state, error = "Complete", ""
        except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as exc:
            state, error = "Failed", str(exc)
        if shutdown.is_set():
            return
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE attempts SET state = 'Interrupted' WHERE job_id = ? AND state = 'Running'", (job["id"],))
            updated = db.execute("""UPDATE jobs SET state = 'Queued', error = '', worker_target = next_worker,
                                     next_worker = NULL WHERE id = ? AND state = 'Rendering' AND next_worker IS NOT NULL""",
                                 (job["id"],)).rowcount
            if not updated:
                db.execute("UPDATE jobs SET state = ?, error = ? WHERE id = ? AND state = 'Rendering'", (state, error, job["id"]))
            pairing.active_job = None



def complete_publication(pending, target):
    preview = pending.with_suffix(".preview")
    if preview.is_file():
        preview.replace(pending.with_suffix(".png"))
    reference = pending.with_suffix(".output")
    temporary = pending.with_suffix(".reference")
    temporary.write_text(str(target), encoding="utf-8")
    temporary.replace(reference)
    pending.unlink()


def publish_frame(source, target, reference, preview):
    target.parent.mkdir(parents=True, exist_ok=True)
    pending = reference.with_suffix(".publishing")
    if preview:
        preview.replace(pending.with_suffix(".preview"))
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".queuetie-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            with source.open("rb") as image:
                shutil.copyfileobj(image, stream)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            stat = temporary.stat()
            record = dict(target=str(target), stage=str(temporary), source=str(source),
                          identity=[stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns])
            journal = pending.with_suffix(".journal")
            journal.write_text(json.dumps(record), encoding="utf-8")
            journal.replace(pending)
            temporary.replace(target)
            complete_publication(pending, target)
        finally:
            temporary.unlink(missing_ok=True)


def lan_address():
    # A UDP connect selects the interface without sending a packet.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect(("192.0.2.1", 9))
        address = route.getsockname()[0]
    ip = ipaddress.IPv4Address(address)
    if ip.is_loopback or ip.is_link_local or not ip.is_private:
        raise ValueError("Connect this computer to a private network first")
    return address


class Pairing:
    def __init__(self, address, port, secret, advertised_host=None):
        self.address, self.port, self.secret = address, port, secret
        self.advertised_host = advertised_host
        self.strict = os.environ.get("QUEUETIE_STRICT_PAIRING") == "1"
        cert, key = os.environ.get("QUEUETIE_TLS_CERT"), os.environ.get("QUEUETIE_TLS_KEY")
        self.tls = None
        if cert or key:
            if not cert or not key or not advertised_host:
                raise RuntimeError("Worker TLS needs a certificate, private key, and advertised hostname")
            self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.tls.load_cert_chain(cert, key)
        self.key_file = ROOT / "worker-key"
        self.broker = Broker()
        self.active_job = None
        self.listener = None
        self.lock = threading.Lock()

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
                self.listener = serve_workers(address, self.port, secret, self.broker, authorize, self.tls)
                self.address, self.secret = address, secret
            if self.advertised_host:
                address = self.advertised_host
            elif self.address in ("0.0.0.0", "127.0.0.1"):
                address = lan_address() if self.address == "0.0.0.0" else self.address
            else:
                address = self.address
            prefix = "https" if self.tls else "http"
            return f"{prefix}://{address}:{self.listener.server_port}/"

    def link(self):
        endpoint = self.enable()
        token = self.secret
        if self.strict:
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode()).hexdigest()
            with database() as db:
                db.execute("DELETE FROM worker_tokens WHERE worker_id = '' AND expires < ?", (time(),))
                db.execute("INSERT INTO worker_tokens VALUES (?, '', ?, 0)", (digest, time() + 600))
        return f"{endpoint}#{quote(token, safe='')}"


def parse_batch_size(params):
    raw = params.get("value", [""])[0]
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 5 or int(raw) > 10000:
        raise ValueError("Enter 0 for unlimited, or a batch size from 1 to 10,000")
    return int(raw)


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


def job_progress(identifier, pairing):
    with database() as db:
        job = db.execute("SELECT * FROM jobs WHERE id = ?", (identifier,)).fetchone()
        if job is None:
            return None
        measured = db.execute("""SELECT worker, COUNT(*) AS completed, AVG(seconds) AS average_seconds
                                 FROM frame_measurements WHERE job_id = ? GROUP BY worker ORDER BY worker""",
                              (identifier,)).fetchall()
        local = db.execute("SELECT frames FROM attempts WHERE job_id = ? AND state = 'Running' AND executor = 'Manager'",
                           (identifier,)).fetchall()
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
        for frames in job_tasks(job):
            assigned_workers = sorted({by_frame[frame] for frame in frames if frame in by_frame and frame not in completed})
            tasks.append({"start": frames[0], "end": frames[-1], "total": len(frames),
                          "completed": sum(frame in completed for frame in frames), "workers": assigned_workers})
    return {"total": len(planned), "completed": len(completed), "tasks": tasks,
            "waiting": [frame for frame in planned if frame not in completed and frame not in assigned],
            "machines": list(machines.values())}


def delete_job(identifier, pairing):
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        return 404, {"error": "Job not found"}
    folder = ROOT / identifier
    retired = ROOT / ".deleted-jobs" / identifier
    moved = False
    try:
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state FROM jobs WHERE id = ?", (identifier,)).fetchone()
            if row is None:
                return 404, {"error": "Job not found"}
            if row["state"] == "Rendering" or pairing.active_job == identifier:
                return 409, {"error": "Pause or abort the job and wait for its current work to stop before deleting."}
            if folder.exists():
                retired.parent.mkdir(exist_ok=True)
                folder.replace(retired)
                moved = True
            for table, field in (("jobs", "id"), ("attempts", "job_id"), ("activity", "job_id"), ("frame_measurements", "job_id")):
                db.execute(f"DELETE FROM {table} WHERE {field} = ?", (identifier,))
    except (OSError, sqlite3.Error):
        if moved:
            retired.replace(folder)
        raise
    if moved:
        shutil.rmtree(retired, ignore_errors=True)
    return 200, {"ok": True}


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
const token = location.hash.slice(1);
if (token) {
  history.replaceState(null, '', '/');
  fetch('/team/join', {method:'POST', headers:{'X-Queuetie-Invite':token}})
    .then(res => {if (!res.ok) throw Error(); location.replace('/')})
    .catch(() => document.getElementById('status').textContent = 'This invite is invalid or expired. Ask the host for a new one.');
}
</script>"""


class TeamAccess:
    def __init__(self):
        self.lock = threading.Lock()
        self.listener = None
        self.invites = {}
        self.sessions = {}

    def invite(self, manager, name, role, worker_link=""):
        with self.lock:
            if self.listener is None:
                self.listener = RenderHTTPServer((lan_address(), 0), Handler)
                self.listener.team = self
                self.listener.is_team_listener = True
                self.listener.gateway_key = ""
                for attr in ("pairing", "output_root", "blender_version", "renderer_executable"):
                    setattr(self.listener, attr, getattr(manager, attr))
                threading.Thread(target=self.listener.serve_forever, daemon=True).start()
            now = monotonic()
            self.invites = {key: value for key, value in self.invites.items() if value[2] > now}
            token = secrets.token_urlsafe(32)
            self.invites[token] = (name, role, now + 600, worker_link)
            host, port = self.listener.server_address
            return f"http://{host}:{port}/#{token}"

    def join(self, token):
        with self.lock:
            invite = self.invites.pop(token, None)
            now = monotonic()
            if invite is None or invite[2] <= now:
                return None
            self.sessions = {key: value for key, value in self.sessions.items() if value[2] > now}
            session = secrets.token_urlsafe(32)
            self.sessions[session] = (*invite[:2], now + 86400)
            return session, invite[3]

    def user(self, cookie):
        with self.lock:
            session = self.sessions.get(cookie)
            return session[:2] if session and session[2] > monotonic() else None

    def stop(self):
        with self.lock:
            listener, self.listener = self.listener, None
            self.invites.clear()
            self.sessions.clear()
            if listener:
                listener.shutdown()
                listener.server_close()


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data, kind="application/json"):
        if kind == "application/json":
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.team_client():
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        host, port = self.server.server_address
        return self.headers.get("Host") == f"{host}:{port}"

    def team_client(self):
        return getattr(self.server, "is_team_listener", False)

    def user(self):
        if self.team_client():
            cookies = SimpleCookie()
            try:
                cookies.load(self.headers.get("Cookie", ""))
            except CookieError:
                return None
            cookie = cookies.get("queuetie_team")
            return self.server.team.user(cookie.value) if cookie else None
        secret = self.server.gateway_key
        if not secret:
            return ("local", "admin")
        supplied = self.headers.get("X-Queuetie-Gateway", "")
        actor, role = self.headers.get("X-Queuetie-User", ""), self.headers.get("X-Queuetie-Role", "")
        if not hmac.compare_digest(supplied.encode(), secret.encode()) or not actor or len(actor) > 160:
            return None
        if role not in ("viewer", "artist", "admin"):
            return None
        return actor, role

    def forward_team_queue(self, url):
        if self.team_client() or self.server.gateway_key:
            return False
        reads = {"/jobs", "/workers", "/asset-mappings", "/render-settings", "/attempts", "/activity", "/profiles", "/job-progress"}
        writes = {"/delete-job", "/jobs", "/queue-action", "/requeue", "/stop", "/worker-settings", "/revoke-worker",
                  "/render-settings", "/scratch", "/asset-mappings"}
        allowed = (url.path in reads or url.path.startswith(("/files/", "/thumbs/"))) if self.command == "GET" else url.path in writes
        queue = self.server.workstation.queue() if allowed else None
        if not queue:
            return False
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
                upstream = open_endpoint(request, timeout=3 if url.path == "/workers" else 30)
            except HTTPError as exc:
                upstream = exc
        except (OSError, ValueError):
            self.respond(502, {"error": "The team host is unavailable. Try again when it is back online."})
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

    def do_GET(self):
        if not self.valid_host():
            self.respond(403, {"error": "Use the loopback address"})
            return
        if urlsplit(self.path).path == "/health" and not self.team_client():
            self.respond(200, {"ready": True})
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
        if path == "/update-version":
            self.respond(200, {"installed": VERSION})
            return
        if path == "/updates":
            self.respond(200, check_update())
            return
        if path == "/":
            self.respond(200, DASHBOARD.read_bytes(), "text/html; charset=utf-8")
            return
        with database() as db:
            jobs = [dict(row) for row in db.execute("SELECT * FROM jobs ORDER BY rowid DESC")]
        if path == "/render-settings":
            with database() as db:
                settings = dict(db.execute("SELECT batch_size, scratch_days FROM render_settings WHERE id = 1").fetchone())
                settings["reclaimable_bytes"] = tidy_scratch(db, settings["scratch_days"])
            self.respond(200, settings)
            return
        if path == "/job-progress":
            identifier = parse_qs(url.query).get("id", [""])[0]
            progress = job_progress(identifier, self.server.pairing)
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
        if path == "/workstation" and not self.team_client() and not self.server.gateway_key:
            self.respond(200, self.server.workstation.status())
            return
        if path == "/workers":
            pairing = self.server.pairing
            workers = pairing.broker.snapshot()
            self.respond(200, {"lan_enabled": pairing.listener is not None,
                               "lan_online": any(worker["online"] for worker in workers),
                               "workers": workers, "manager_version": self.server.blender_version,
                               "renderer_name": renderer.DISPLAY_NAME, "renderer_id": renderer.MODULE_ID,
                               "strict_pairing": pairing.strict, "role": self.user()[1],
                               "manager_name": os.environ.get("COMPUTERNAME") or socket.gethostname(),
                               "can_open_folder": bool(desktop_opener()) and not self.server.gateway_key and not self.team_client(),
                               "can_invite_team": not self.server.gateway_key and not self.team_client()})
            return
        if path == "/jobs":
            for job in jobs:
                folder = ROOT / job["id"]
                job["has_log"] = (folder / "render.log").is_file()
                output = folder / "output.json"
                if output.is_file() and job["mode"] != "test":
                    job["output_path"] = json.loads(output.read_text(encoding="utf-8"))
                job["output_folder"] = str(job_output_folder(job))
                job["total"] = len(job_frames(job))
                job["frames"] = sorted(frame_files(folder), key=lambda name: int(name[6:-4]))
            with database() as db:
                for job in jobs:
                    if job["state"] in ("Queued", "Paused", "Failed", "Complete"):
                        job["recommended_batch"] = batch_recommendation(db, job)
            self.respond(200, jobs)
            return
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] in ("files", "thumbs") and any(job["id"] == parts[1] for job in jobs):
            kind, identifier, filename = parts
            folder = ROOT / identifier
            file = folder / filename
            if kind == "files" and filename == "render.log" and file.is_file():
                self.respond(200, file.read_bytes(), "text/plain; charset=utf-8")
                return
            if re.fullmatch(r"frame_[0-9]{4,6}\.png", filename):
                if not file.is_file():
                    reference = file.with_suffix(".output")
                    if reference.is_file():
                        file = Path(reference.read_text(encoding="utf-8"))
                if file.is_file():
                    try:
                        if kind == "files" and file.suffix.lower() == ".png":
                            contents = file.read_bytes()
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

    def do_POST(self):
        url = urlsplit(self.path)
        if self.valid_host() and self.team_client() and url.path == "/team/join":
            joined = self.server.team.join(self.headers.get("X-Queuetie-Invite", ""))
            if not joined:
                self.respond(403, {"error": "Invite invalid or expired"})
                return
            session, worker_link = joined
            if self.headers.get("X-Queuetie-Workstation") == "1":
                self.respond(200, {"session": session, "worker_link": worker_link})
                return
            self.send_response(204)
            self.send_header("Set-Cookie", f"queuetie_team={session}; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400")
            self.end_headers()
            return
        user = self.user()
        if not self.valid_host() or not user or user[1] == "viewer":
            self.respond(403, {"error": "This action requires an authorized artist or administrator"})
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
        if (url.path == "/workstation" and not self.team_client() and not self.server.gateway_key
                and self.headers.get("X-Queuetie-Action") == "workstation"):
            action = parse_qs(url.query).get("action", [""])[0]
            try:
                if action not in ("join", "join-team", "leave", "pause", "resume"):
                    raise ValueError("Unknown workstation action.")
                link = ""
                queue = None
                if action in ("join", "join-team"):
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 2048:
                        raise ValueError("Paste a valid worker pairing link.")
                    self.connection.settimeout(4)
                    link = self.rfile.read(length).decode().strip()
                if action == "join-team":
                    base, token = pairing_details(link)
                    if base == f"http://127.0.0.1:{self.server.server_port}":
                        raise ValueError("Use an invitation from another workstation.")
                    try:
                        request = Request(base + "/team/join", data=b"", headers={
                            "X-Queuetie-Invite": token, "X-Queuetie-Workstation": "1"})
                        with open_endpoint(request, timeout=5) as response:
                            joined = json.load(response)
                    except (OSError, ValueError) as exc:
                        raise ValueError("Unable to join. Confirm the host is online and use a fresh workstation invite.") from exc
                    link = joined.get("worker_link", "")
                    if not link:
                        raise ValueError("Ask the host for an invite with workstation rendering enabled.")
                    queue = {"base": base, "session": joined["session"]}
                    action = "join"
                # Serialize joining with the scheduler's transition to Rendering.
                with database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    if action == "join" and db.execute("SELECT 1 FROM jobs WHERE state = 'Rendering'").fetchone():
                        raise ValueError("Wait for this workstation's current job to finish before joining.")
                    self.server.workstation.change(action, link, queue)
            except (OSError, ValueError) as exc:
                self.respond(409, {"error": str(exc)})
            else:
                self.respond(200, self.server.workstation.status())
            return
        if (url.path in ("/team/invite", "/team/stop") and not self.team_client()
                and not self.server.gateway_key and self.headers.get("X-Queuetie-Action") == "team"):
            if url.path == "/team/stop":
                self.server.team.stop()
                self.respond(200, {"ok": True})
                return
            params = parse_qs(url.query)
            name, role = params.get("name", [""])[0].strip(), params.get("role", [""])[0]
            if not 0 < len(name) <= 80 or role not in ("viewer", "artist", "admin"):
                self.respond(400, {"error": "Enter a teammate name and select a role"})
                return
            try:
                worker_link = self.server.pairing.link() if params.get("render", [""])[0] == "yes" else ""
                link = self.server.team.invite(self.server, name, role, worker_link)
            except (OSError, ValueError) as exc:
                self.respond(409, {"error": str(exc)})
            else:
                self.respond(201, {"link": link})
            return
        admin_routes = {"/pair-worker", "/worker-settings", "/render-settings", "/scratch", "/revoke-worker", "/asset-mappings"}
        if url.path in admin_routes and user[1] != "admin":
            self.respond(403, {"error": "This action requires an administrator"})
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
            self.respond(200, {"revoked": changed})
            return
        if url.path in admin_routes | {"/queue-action", "/requeue", "/stop"} and self.headers.get("X-Queuetie-Action"):
            identifier = parse_qs(url.query).get("id", [""])[0][:100]
            action = parse_qs(url.query).get("action", [""])[0][:40]
            with database() as db:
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
        if url.path == "/render-settings" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "settings":
            try:
                value = parse_batch_size(parse_qs(url.query))
            except ValueError as exc:
                self.respond(400, {"error": str(exc)})
                return
            with database() as db:
                db.execute("UPDATE render_settings SET batch_size = ? WHERE id = 1", (value,))
            self.respond(200, {"batch_size": value})
            return
        if url.path == "/scratch" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "scratch":
            value = parse_qs(url.query).get("days", [""])[0]
            if not value.isascii() or not value.isdecimal() or len(value) > 3 or int(value) > 365:
                self.respond(400, {"error": "Use 0 to disable or enter 1 to 365 days"})
                return
            try:
                with database() as db:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute("UPDATE render_settings SET scratch_days = ? WHERE id = 1", (int(value),))
                    total = tidy_scratch(db, int(value), apply="clean=1" in url.query.split("&"))
                self.respond(200, {"bytes": total})
            except OSError as exc:
                self.respond(500, {"error": str(exc)})
            return
        if url.path == "/worker-settings" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "worker":
            params = parse_qs(url.query, keep_blank_values=True)
            identity = params.get("id", [""])[0]
            pool = params.get("pool", [""])[0].strip()
            draining = params.get("drain", [""])[0]
            broker = self.server.pairing.broker
            if (identity not in {worker["id"] for worker in broker.snapshot()} or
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
            self.queue_action(parse_qs(url.query))
            return
        if url.path == "/stop" and self.valid_host() and self.headers.get("X-Queuetie-Action") == "stop":
            params = parse_qs(url.query)
            identifier = params.get("id", [""])[0]
            state = params.get("state", [""])[0]
            if state not in ("Finished", "Aborted"):
                self.respond(400, {"error": "Choose Finished or Aborted"})
                return
            with database() as db:
                updated = db.execute(
                    "UPDATE jobs SET state = ? WHERE id = ? AND state IN ('Queued', 'Rendering', 'Paused')",
                    (state, identifier),
                ).rowcount
            if updated:
                self.respond(200, {"state": state})
            else:
                self.respond(409, {"error": "This job is no longer queued or rendering"})
            return
        if url.path == "/requeue" and self.valid_host() and (self.headers.get("X-Queuetie-Action") or self.headers.get("X-Queuety-Action")) == "requeue":
            self.requeue(parse_qs(url.query))
            return
        if not self.valid_host() or self.headers.get("Content-Type") != "application/octet-stream":
            self.respond(403, {"error": "Unsupported submission"})
            return
        url = urlsplit(self.path)
        if url.path != "/jobs":
            self.respond(404, {"error": "Page not found"})
            return
        try:
            params = parse_qs(url.query)
            start, end = int(params["start"][0]), int(params["end"][0])
            name = params["name"][0].strip()
            length = int(self.headers["Content-Length"])
            destination = params.get("output", [""])[0]
            mode = params.get("mode", ["full"])[0]
            module = params.get("renderer", ["blender"])[0]
            if module != renderer.MODULE_ID:
                raise ValueError(f"This queue requires the {renderer.DISPLAY_NAME} renderer")
            version = params.get("renderer_version", params.get("blender_version", [""]))[0]
            output_format = params.get("output_format", ["PNG"])[0]
            source_file = params.get("source_file", [""])[0]
            source_system = params.get("source_system", [""])[0]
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
            if mode not in ("test", "full"):
                raise ValueError("Unknown render mode")
            if destination and not self.server.output_root:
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
            if not 0 < length <= 2 * 1024**3:
                raise ValueError("Scene must be between 1 byte and 2 GiB")
        except (KeyError, ValueError) as exc:
            self.respond(400, {"error": str(exc)})
            return
        identifier = uuid4().hex
        folder = ROOT / identifier
        folder.mkdir()
        try:
            self.connection.settimeout(30)
            with (folder / renderer.PROJECT_FILENAME).open("wb") as target:
                remaining = length
                while remaining:
                    data = self.rfile.read(min(remaining, 1024**2))
                    if not data:
                        raise ValueError("Upload ended before the scene arrived")
                    target.write(data)
                    remaining -= len(data)
            renderer.validate_project(folder / renderer.PROJECT_FILENAME)
            destination = studio_destination(self.server.output_root, identifier, destination)
            if destination:
                (folder / "output.json").write_text(json.dumps(destination), encoding="utf-8")
            with database() as db:
                if source_file:
                    assets = dict(source_file=source_file, platform=source_system,
                                  mappings=configured_mappings(db), bundle_roots=bundle_roots)
                    (folder / "assets.json").write_text(json.dumps(assets), encoding="utf-8")
                db.execute("""INSERT INTO jobs (id, name, start, end, state, error, mode, blender_version,
                                                  frame_step, output_format, batch_size)
                              VALUES (?, ?, ?, ?, 'Queued', '', ?, ?, ?, ?,
                                      (SELECT batch_size FROM render_settings WHERE id = 1))""",
                           (identifier, name, start, end, mode, version, step, output_format))
                db.execute("INSERT INTO activity VALUES (?, ?, ?, ?)", (user[0], "Submitted", identifier, time()))
        except (OSError, ValueError, sqlite3.Error) as exc:
            shutil.rmtree(folder)
            self.respond(400, {"error": str(exc)})
            return
        self.respond(201, {"id": identifier})

    def queue_action(self, params):
        identifier = params.get("id", [""])[0]
        action = params.get("action", [""])[0]
        transitions = {"pause": ("Paused", ("Queued", "Rendering")),
                       "resume": ("Queued", ("Paused", "Failed")),
                       "accept": ("Finished", ("Complete", "Complete"))}
        with database() as db:
            if action in transitions:
                destination, sources = transitions[action]
                changed = db.execute(
                    "UPDATE jobs SET state = ?, error = '', next_worker = NULL WHERE id = ? AND state IN (?, ?)",
                    (destination, identifier, *sources),
                ).rowcount
            elif action in ("assign", "assign_after"):
                target = params.get("value", ["auto"])[0]
                workers = self.server.pairing.broker.snapshot()
                known = {worker["id"] for worker in workers} | {f"pool:{worker['pool']}" for worker in workers if worker["pool"]}
                if target not in known | {"auto", "local"}:
                    self.respond(400, {"error": "Choose a worker listed in the dashboard"})
                    return
                value = "" if target == "auto" else target
                if action == "assign_after":
                    changed = db.execute("UPDATE jobs SET next_worker = ? WHERE id = ? AND state = 'Rendering'",
                                         (value, identifier)).rowcount
                else:
                    changed = db.execute(
                        "UPDATE jobs SET worker_target = ?, next_worker = NULL, "
                        "state = CASE WHEN state = 'Rendering' THEN 'Queued' ELSE state END "
                        "WHERE id = ? AND state IN ('Queued', 'Paused', 'Failed', 'Rendering')",
                        (value, identifier),
                    ).rowcount
            elif action == "reorder":
                db.execute("BEGIN IMMEDIATE")
                before = params.get("value", [""])[0]
                ordered = [dict(row) for row in db.execute(
                    "SELECT id, priority FROM jobs WHERE state = 'Queued' "
                    "ORDER BY priority DESC, COALESCE(queue_position, rowid), rowid")]
                entries = {row["id"]: row for row in ordered}
                if (identifier not in entries or before not in entries or before == identifier
                        or entries[identifier]["priority"] != entries[before]["priority"]):
                    self.respond(409, {"error": "Reorder two queued jobs of the same priority"})
                    return
                ordered.remove(entries[identifier])
                ordered.insert(ordered.index(entries[before]), entries[identifier])
                db.executemany("UPDATE jobs SET queue_position = ? WHERE id = ?",
                               ((index, row["id"]) for index, row in enumerate(ordered, 1)))
                changed = 1
            elif action == "batch":
                try:
                    value = parse_batch_size(params)
                except ValueError as exc:
                    self.respond(400, {"error": str(exc)})
                    return
                changed = db.execute(
                    "UPDATE jobs SET batch_size = ? WHERE id = ? AND state IN ('Queued', 'Paused', 'Failed')",
                    (value, identifier),
                ).rowcount
            elif action == "priority" and params.get("value", [""])[0] in ("-1", "0", "1"):
                changed = db.execute(
                    "UPDATE jobs SET priority = ? WHERE id = ? AND state IN ('Queued', 'Paused', 'Rendering')",
                    (int(params["value"][0]), identifier),
                ).rowcount
            else:
                self.respond(400, {"error": "Unknown queue action"})
                return
        if changed:
            self.respond(200, {"ok": True})
        else:
            self.respond(409, {"error": "This action is unavailable for the current job state"})

    def requeue(self, params):
        try:
            identifier = params["id"][0]
            mode = params.get("mode", [None])[0]
            if mode not in (None, "full"):
                raise ValueError("Unknown requeue mode")
            start, end = int(params["start"][0]), int(params["end"][0])
            if not 0 <= start <= end <= 999999 or end - start >= 10000:
                raise ValueError("Choose a frame range starting at 0 or later with up to 10,000 frames")
            with database() as db:
                original = db.execute("SELECT * FROM jobs WHERE id = ?", (identifier,)).fetchone()
            if original is None:
                raise ValueError("Job not found")
        except (KeyError, ValueError) as exc:
            self.respond(400, {"error": str(exc)})
            return

        replacement = uuid4().hex
        folder = ROOT / replacement
        folder.mkdir()
        try:
            original_folder = ROOT / identifier
            os.link(original_folder / renderer.PROJECT_FILENAME, folder / renderer.PROJECT_FILENAME)
            if (original_folder / "assets.json").is_file():
                shutil.copyfile(original_folder / "assets.json", folder / "assets.json")
            if (original_folder / "output.json").exists():
                if self.server.output_root:
                    previous = json.loads((original_folder / "output.json").read_text(encoding="utf-8"))
                    output = studio_destination(self.server.output_root, replacement, previous)
                    (folder / "output.json").write_text(json.dumps(output), encoding="utf-8")
                else:
                    shutil.copyfile(original_folder / "output.json", folder / "output.json")
            with database() as db:
                db.execute("UPDATE jobs SET state = 'Canceled' WHERE id = ? AND state IN ('Queued', 'Rendering', 'Paused')",
                           (identifier,))
                db.execute("""INSERT INTO jobs (id, name, start, end, state, error, mode, blender_version, priority, frame_step, output_format, batch_size, worker_target, source_job_id)
                              VALUES (?, ?, ?, ?, 'Queued', '', ?, ?, ?, ?, ?, ?, ?, ?)""",
                           (replacement, original["name"], start, end, mode or original["mode"],
                            original["blender_version"], original["priority"], original["frame_step"], original["output_format"], original["batch_size"],
                            original["worker_target"], original["source_job_id"] or identifier))
        except (OSError, ValueError, sqlite3.Error) as exc:
            shutil.rmtree(folder)
            self.respond(500, {"error": str(exc)})
            return
        self.respond(201, {"id": replacement})



def main(on_ready=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer-executable", "--blender", dest="blender", default=renderer.DEFAULT_EXECUTABLE)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--cycles-device", choices=DEVICES, default=default_device())
    parser.add_argument("--worker-bind", help="Private LAN IP to listen on for workers")
    parser.add_argument("--worker-port", type=int, default=8766)
    parser.add_argument("--worker-advertised-host", default=os.environ.get("QUEUETIE_WORKER_HOST"),
                        help="Private DNS name or IPv4 address advertised in pairing links")
    options = parser.parse_args()
    cycles_device = None if options.cycles_device == "SCENE" else options.cycles_device
    blender = shutil.which(options.blender)
    if blender is None:
        parser.error("Pass the renderer executable with --renderer-executable")
    if options.worker_advertised_host and not all(
        char.isascii() and (char.isalnum() or char in ".-") for char in options.worker_advertised_host
    ):
        parser.error("Use a private DNS name or IPv4 address for --worker-advertised-host")
    try:
        with manager_lock(ROOT):
            serve_manager(options, blender, cycles_device, on_ready)
    except RuntimeError as exc:
        parser.exit(1, f"{exc}\n")


def serve_manager(options, blender, cycles_device, on_ready):
    server = RenderHTTPServer(("127.0.0.1", options.port), Handler)
    secret = os.environ.get("QUEUETIE_WORKER_KEY", "") if options.worker_bind else ""
    if secret and len(secret) < 24:
        raise RuntimeError("Set QUEUETIE_WORKER_KEY to a secret of at least 24 characters")
    pairing = Pairing(options.worker_bind, options.worker_port, secret, options.worker_advertised_host)
    server.pairing = pairing
    server.team = TeamAccess()
    server.output_root = os.environ.get("QUEUETIE_OUTPUT_ROOT", "")
    server.gateway_key = os.environ.get("QUEUETIE_GATEWAY_KEY", "")
    if server.gateway_key and len(server.gateway_key) < 24:
        raise RuntimeError("QUEUETIE_GATEWAY_KEY must be at least 24 characters")
    server.blender_version = executable_version(blender)
    server.renderer_executable = blender
    ROOT.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, name TEXT, start INTEGER, end INTEGER, state TEXT, error TEXT, mode TEXT NOT NULL DEFAULT 'full'
        )""")
        db.execute("CREATE TABLE IF NOT EXISTS render_settings (id INTEGER PRIMARY KEY, batch_size INTEGER NOT NULL)")
        db.execute("INSERT OR IGNORE INTO render_settings (id, batch_size) VALUES (1, 1)")
        settings_columns = {column["name"] for column in db.execute("PRAGMA table_info(render_settings)")}
        if "asset_mappings" not in settings_columns:
            db.execute("ALTER TABLE render_settings ADD COLUMN asset_mappings TEXT NOT NULL DEFAULT '[]'")
        if "renderer_id" not in settings_columns:
            db.execute("ALTER TABLE render_settings ADD COLUMN renderer_id TEXT NOT NULL DEFAULT ''")
        saved_renderer = db.execute("SELECT renderer_id FROM render_settings WHERE id = 1").fetchone()[0]
        if saved_renderer and saved_renderer != renderer.MODULE_ID:
            raise RuntimeError("This queue uses a different renderer module. Select another queue folder.")
        db.execute("UPDATE render_settings SET renderer_id = ? WHERE id = 1", (renderer.MODULE_ID,))
        if "scratch_days" not in settings_columns:
            db.execute("ALTER TABLE render_settings ADD COLUMN scratch_days INTEGER NOT NULL DEFAULT 0")
        db.execute("""CREATE TABLE IF NOT EXISTS attempts (
            id TEXT PRIMARY KEY, job_id TEXT NOT NULL, frames TEXT NOT NULL,
            executor TEXT NOT NULL, state TEXT NOT NULL, started REAL NOT NULL)""")
        db.execute("UPDATE attempts SET state = 'Interrupted' WHERE state = 'Running'")
        db.execute("CREATE TABLE IF NOT EXISTS activity (actor TEXT, route TEXT, job_id TEXT, occurred REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS worker_tokens (hash TEXT PRIMARY KEY, worker_id TEXT, expires REAL, revoked INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS worker_settings (id TEXT PRIMARY KEY, pool TEXT NOT NULL, draining INTEGER NOT NULL)")
        if "alias" not in {row["name"] for row in db.execute("PRAGMA table_info(worker_settings)")}:
            db.execute("ALTER TABLE worker_settings ADD COLUMN alias TEXT NOT NULL DEFAULT ''")
        pairing.broker.worker_aliases = {row["id"]: row["alias"] for row in db.execute("SELECT id, alias FROM worker_settings")}
        pairing.broker.worker_settings = {row["id"]: (row["pool"], bool(row["draining"]))
                                          for row in db.execute("SELECT * FROM worker_settings")}
        db.execute("""CREATE TABLE IF NOT EXISTS frame_measurements (
            job_id TEXT NOT NULL, frame INTEGER NOT NULL, worker TEXT NOT NULL, version TEXT NOT NULL,
            device TEXT NOT NULL, seconds REAL NOT NULL, PRIMARY KEY (job_id, frame))""")
        columns = {column["name"] for column in db.execute("PRAGMA table_info(jobs)")}
        for name, declaration in (("mode", "TEXT NOT NULL DEFAULT 'full'"),
                                  ("priority", "INTEGER NOT NULL DEFAULT 0"),
                                  ("queue_position", "INTEGER"),
                                  ("frame_step", "INTEGER NOT NULL DEFAULT 1"),
                                  ("batch_size", "INTEGER NOT NULL DEFAULT 1"),
                                  ("worker_target", "TEXT NOT NULL DEFAULT ''"),
                                  ("next_worker", "TEXT"),
                                  ("source_job_id", "TEXT NOT NULL DEFAULT ''"),
                                  ("output_format", "TEXT NOT NULL DEFAULT 'PNG'"),
                                  ("blender_version", "TEXT NOT NULL DEFAULT ''")):
            if name not in columns:
                db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {declaration}")
        db.execute("""UPDATE jobs SET state = 'Queued', worker_target = COALESCE(next_worker, worker_target),
                      next_worker = NULL WHERE state = 'Rendering'""")
    recover_deleted_jobs()
    recover_outputs()
    for preview in (ROOT / "preview-cache").glob("preview-*"):
        if preview.is_dir() and not preview.is_symlink():
            shutil.rmtree(preview, ignore_errors=True)
    if options.worker_bind or pairing.key_file.is_file():
        try:
            pairing.enable()
        except (OSError, ValueError) as exc:
            print(f"LAN worker setup: {exc}", flush=True)
    shutdown = threading.Event()
    server.workstation = Workstation(ROOT / "workstation.json", blender, cycles_device, server.blender_version)
    render_thread = threading.Thread(target=render_loop, args=(blender, cycles_device, pairing, server.blender_version,
                                                              shutdown, server.workstation), daemon=True)
    render_thread.start()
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
        server.workstation.stop()
        render_thread.join(timeout=3)
        server.server_close()
        server.team.stop()
        if pairing.listener:
            pairing.listener.shutdown()
            pairing.listener.server_close()
        if previous_signal is not None:
            signal.signal(signal.SIGTERM, previous_signal)


if __name__ == "__main__":
    main()
