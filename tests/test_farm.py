"""Integration checks with a synthetic Blender executable and a disposable queue."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).with_name("fixtures")
sys.path.insert(0, str(PROJECT))

from render_modules.colorbars import render_image
from asset_paths import dependency_key, platform_name
from verified_assets import build_bundle


CRASH_PUBLICATION = """
import os
from pathlib import Path
import queuetie

phase = os.environ["PUBLICATION_PHASE"]
link = os.link
copy = queuetie.copy_frame_with_digest
finish = queuetie.finish_frame_publication
unlink = Path.unlink

def crash_at_install(path, target):
    publishing = path.name.startswith(".queuetie-")
    if publishing and phase == "before_replace":
        os._exit(79)
    result = link(path, target)
    if publishing and phase == "after_replace":
        os._exit(79)
    return result

def crash_during_copy(source, destination, *args, **kwargs):
    name = getattr(destination, "name", "")
    if phase == "copy" and isinstance(name, str) and Path(name).name.startswith(".queuetie-"):
        destination.write(source.read(32))
        destination.flush()
        os._exit(79)
    return copy(source, destination, *args, **kwargs)

def crash_before_commit(*args):
    finish(*args)
    if phase == "before_commit":
        os._exit(79)

def crash_after_commit(path, *args, **kwargs):
    if phase == "after_commit" and path.suffix == ".publishing":
        os._exit(79)
    return unlink(path, *args, **kwargs)

os.link = crash_at_install
Path.unlink = crash_after_commit
queuetie.copy_frame_with_digest = crash_during_copy
queuetie.finish_frame_publication = crash_before_commit
queuetie.main()
"""

INTERRUPT_BATCH_TRANSPORT = """
import os
import socket
import sys
from lan import WorkerHandler
import queuetie

if os.environ["BATCH_FAULT"] == "received":
    update = queuetie.Pairing.update_lease

    def kill_after_receipt(task, worker, action, frame):
        accepted = update(task, worker, action, frame)
        if accepted and action == "receive" and frame == 2:
            os._exit(79)
        return accepted

    queuetie.Pairing.update_lease = staticmethod(kill_after_receipt)
else:
    reply = WorkerHandler.reply
    dropped = False

    def drop_first_ack(self, status, data=None):
        global dropped
        if self.command == "POST" and self.path.startswith("/frame/") and self.path.endswith("/1") and status == 204:
            if not dropped:
                dropped = True
                print("Test dropped the first batch frame acknowledgment", file=sys.stderr, flush=True)
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            print("Test observed the duplicate batch frame upload", file=sys.stderr, flush=True)
        reply(self, status, data)

    WorkerHandler.reply = drop_first_ack

queuetie.main()
"""


FAKE_BLENDER = r"""
import os
import pathlib
import struct
import sys
import time
import zlib

args = sys.argv
if "--version" in args:
    print("Blender 5.2.3")
    sys.exit(0)

if any("CompositorNodeOutputFile" in arg for arg in args):
    sys.exit(0)
values = lambda option: args[args.index(option) + 1]
frame = int(values("--render-frame"))
if os.environ.get("QUEUETIE_TEST_FAIL_FRAME") == str(frame):
    print(f"Controlled renderer failure on frame {frame}", flush=True)
    sys.exit(1)
path = pathlib.Path(values("--render-output").replace("####", f"{frame:04d}") + ".png")
time.sleep(0.65)
def chunk(kind, data):
    payload = kind + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload))
image = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
image += chunk(b"IDAT", zlib.compress(b"\x00\x82\x92\xa2")) + chunk(b"IEND", b"")
path.write_bytes(image)
"""


class ListenerTest(unittest.TestCase):
    def test_nearby_passcode_is_single_use_and_bound_to_the_worker(self):
        from queuetie import Pairing

        pairing = Pairing("127.0.0.1", 0, "test-secret")
        register, complete = "/nearby/request", "/nearby/complete"
        worker = "1" * 32
        invite = {"id": "2" * 32, "name": "Fixture worker", "worker": worker}
        approval = {"id": invite["id"], "code": "12345678"}
        valid = {**approval, "worker": worker}
        with closing(sqlite3.connect(":memory:")) as db, patch("queuetie.database", return_value=db):
            db.row_factory = sqlite3.Row
            db.execute("CREATE TABLE worker_tokens (hash TEXT, worker_id TEXT, expires REAL, revoked INTEGER)")
            self.assertEqual(pairing.nearby_request(register, invite)[0], 201)
            self.assertEqual(pairing.nearby_request(complete, valid)[0], 409)
            pairing.approve_nearby(approval)
            self.assertEqual(pairing.nearby_request(complete, {**valid, "worker": "3" * 32})[0], 404)
            status, response = pairing.nearby_request(complete, valid)
            self.assertEqual(status, 200)
            self.assertEqual(pairing.nearby_request(complete, valid)[0], 404)
            self.assertTrue(pairing.authorize_worker(response["token"], worker))
            self.assertFalse(pairing.authorize_worker(response["token"], "3" * 32))
            self.assertEqual(pairing.nearby_request(register, invite)[0], 201)
            pairing.approve_nearby(approval)
            wrong = {**valid, "code": "11111111"}
            self.assertEqual([pairing.nearby_request(complete, wrong)[0] for _ in range(5)],
                             [403, 403, 403, 403, 404])
            self.assertEqual(pairing.nearby_request(complete, valid)[0], 404)
            with patch("queuetie.monotonic", return_value=100):
                self.assertEqual(pairing.nearby_request(register, invite)[0], 201)
            with patch("queuetie.monotonic", return_value=281):
                self.assertEqual(pairing.nearby_request(complete, valid)[0], 404)

    def test_numeric_listener_binds_without_reverse_dns(self):
        from lan import RenderHTTPServer, WorkerHandler

        with patch("socket.getfqdn", side_effect=AssertionError("Reverse DNS during bind")):
            with RenderHTTPServer(("127.0.0.1", 0), WorkerHandler) as listener:
                self.assertEqual(listener.server_name, "127.0.0.1")
                self.assertGreater(listener.server_port, 0)

    def test_discovery_returns_only_the_public_https_endpoint(self):
        from lan import DISCOVERY_PREFIX, answer_discovery, discover_pairing_hosts

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.bind(("127.0.0.1", 0))
            address, port = listener.getsockname()
            endpoint = "https://manager.test:8766/"
            shutdown = threading.Event()
            responder = threading.Thread(target=answer_discovery, args=(listener, endpoint, shutdown))
            responder.start()
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                    probe.settimeout(.3)
                    probe.sendto(DISCOVERY_PREFIX + b"invalid", (address, port))
                    with self.assertRaises(socket.timeout):
                        probe.recvfrom(512)
                self.assertEqual(discover_pairing_hosts(address, port), [endpoint])
            finally:
                shutdown.set()
                responder.join(timeout=2)
            self.assertFalse(responder.is_alive())


class FarmTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        blender = self.root / "blender"
        blender.write_text(f"#!{sys.executable}\n" + FAKE_BLENDER, encoding="utf-8")
        blender.chmod(0o755)
        self.blender = str(blender)
        self.environment = {**os.environ, "QUEUETIE_DATA": str(self.root / "queue")}
        self.log = (self.root / "test.log").open("w+", encoding="utf-8")
        self.addCleanup(self.log.close)
        self.gateway_headers = {}
        self.manager = self.start_manager()

    def start_manager(self, extra_env=None, bootstrap=None):
        manager = self.process("queuetie.py", "--blender", self.blender, "--port", "0",
                               "--worker-bind", "127.0.0.1", "--worker-port", "0",
                               extra_env=extra_env, bootstrap=bootstrap)
        line = manager.stdout.readline().strip()
        if not line:
            self.log.seek(0)
            self.fail(self.log.read()[-4000:])
        self.base = line.split()[-1]
        link = self.request("/pair-worker", "pair")["link"]
        self.worker_url, self.key = link.split("/#", 1)
        return manager

    def process(self, script, *args, extra_env=None, bootstrap=None):
        process = subprocess.Popen(
            [sys.executable, *(("-c", bootstrap) if bootstrap else (PROJECT / script,)), *args],
            cwd=PROJECT,
            stdout=subprocess.PIPE if script == "queuetie.py" else self.log,
            stderr=self.log, env={**self.environment, **(extra_env or {})}, text=True,
        )
        self.addCleanup(self.stop_process, process)
        return process

    @staticmethod
    def stop_process(process):
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if process.stdout:
            process.stdout.close()

    def request(self, path, command=None, **params):
        headers = dict(self.gateway_headers)
        if command:
            headers["X-Queuetie-Action"] = command
        body = b"" if command else None
        if command == "submit":
            headers["Content-Type"] = "application/octet-stream"
            headers.pop("X-Queuetie-Action", None)
            body = b"disposable test scene"
        url = self.base + path + ("?" + urlencode(params) if params else "")
        with urlopen(Request(url, data=body, headers=headers), timeout=5) as response:
            return json.load(response)

    def submit(self, name, end=4, step=1, start=1):
        return self.request("/jobs", "submit", name=name, start=start, end=end, step=step)["id"]

    def job(self, identifier):
        return next(job for job in self.request("/jobs") if job["id"] == identifier)

    def backup_operation(self, action, **values):
        operation = self.request("/managed-backups", "backup", action=action, **values)["operation"]

        def finished():
            state = self.request("/managed-backups", operation=operation)
            return state if not state["running"] else None

        return self.until(finished)

    def test_managed_backup_restores_queue_frames_assets_history_and_renders(self):
        self.start_bars_batch()
        queue = Path(self.environment["QUEUETIE_DATA"])
        internal = self.submit_bars(2)
        mapped = self.submit_bars(1, str(queue / "inside-output" / "frame-####.png"))
        delivered = self.submit_bars(1, str(self.root / "external" / "frame-####.png"))
        for job in (internal, mapped, delivered):
            self.until(lambda job=job: self.job(job)["state"] == "Complete")
        archive = self.archive_operation([delivered])[0]
        self.assertEqual(self.archive_operation([delivered], [archive["token"]])[0]["status"], "archived")
        frames = {path.name: path.read_bytes() for path in (queue / internal).glob("frame_*.png")}
        external = next((self.root / "external").glob("*.png"))
        external_bytes = external.read_bytes()
        store = queue / ".assets"
        store.mkdir()
        blob = store / ("a" * 64)
        blob.write_bytes(b"fixture shared data")
        pins = queue / internal / "asset-files"
        pins.mkdir()
        os.link(blob, pins / blob.name)
        original_backup = self.root / "older-copy"
        original_backup.mkdir()
        self.assertFalse(self.request("/managed-backups")["backups"])
        backup = self.root / "managed-copy"
        created = self.backup_operation("create", destination=str(backup))
        self.assertNotIn("error", created, created)
        self.assertGreater(created["bytes"], 0)
        saved = self.request("/managed-backups")["backups"]
        self.assertEqual([(entry["path"], entry["state"]) for entry in saved], [(str(backup.resolve()), "ready")])
        identifier = saved[0]["id"]
        self.assertNotIn("error", self.backup_operation("verify", id=identifier))
        original_hash = hashlib.sha256((backup / "queue.sqlite").read_bytes()).hexdigest()

        damaged = next((backup / internal).glob("*.png"))
        original = damaged.read_bytes()
        damaged.write_bytes(b"damaged")
        bad_destination = self.root / "damaged-restore"
        self.assertIn("error", self.backup_operation("restore", id=identifier, destination=str(bad_destination)))
        self.assertFalse(bad_destination.exists())
        damaged.write_bytes(original)
        restored = self.root / "restored"
        result = self.backup_operation("restore", id=identifier, destination=str(restored))
        self.assertNotIn("error", result, result)
        self.assertEqual((result["jobs"], result["history"]), (3, 3))
        self.assertTrue(os.path.samefile(restored / ".assets" / blob.name,
                                         restored / internal / "asset-files" / blob.name))
        self.assertEqual({name: (restored / internal / name).read_bytes() for name in frames}, frames)
        self.assertEqual(hashlib.sha256((backup / "queue.sqlite").read_bytes()).hexdigest(), original_hash)
        self.assertTrue(self.job(delivered)["archived_at"])
        rebased = (restored / mapped / "frame_0001.output").read_text()
        self.assertEqual(Path(rebased), restored.resolve() / "inside-output" / "frame-0001.png")
        self.assertEqual(Path(rebased).read_bytes(), (queue / "inside-output" / "frame-0001.png").read_bytes())

        self.stop_process(self.manager)
        offline = self.root / "offline-recovery"
        moved = backup.rename(self.root / "moved-managed-backup")
        subprocess.run([sys.executable, PROJECT / "queuetie.py", "--copy-queue-to", offline],
                       env=self.environment | {"QUEUETIE_DATA": str(moved)}, check=True, timeout=15)
        self.assertTrue((offline / internal / "frame_0001.png").is_file())
        self.assertEqual(Path((offline / mapped / "frame_0001.output").read_text()),
                         offline.resolve() / "inside-output" / "frame-0001.png")
        self.environment["QUEUETIE_DATA"] = str(restored)
        self.manager = self.start_manager()
        history = self.request("/render-analytics", period="all")
        self.assertEqual(history["totals"]["rendered_frames"], 4)
        self.assertFalse(self.request("/managed-backups")["backups"])
        self.assertNotIn("error", self.backup_operation("verify", source=str(moved)))
        new = self.submit_bars(1)
        self.until(lambda: self.job(new)["state"] == "Complete")
        self.assertTrue((restored / new / "frame_0001.png").is_file())
        self.assertFalse((queue / new).exists())
        self.assertEqual(external.read_bytes(), external_bytes)

    def test_manual_backup_refuses_active_render(self):
        self.start_bars_batch(remote_only=True)
        self.worker_request("/claim", batch=True)
        job = self.submit_bars(1)
        grant = self.until(lambda: self.worker_request("/claim", batch=True))
        destination = self.root / "busy-copy"
        result = self.backup_operation("create", destination=str(destination))
        self.assertIn("pending delivery", result["error"])
        self.assertFalse(destination.exists())
        self.worker_request(f"/frame/{grant['token']}/1", render_image(16, 16, 1), batch=True, seconds=2)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertNotIn("error", self.backup_operation("create", destination=str(destination)))

    def test_scheduled_backups_wait_recover_and_rotate_only_verified_copies(self):
        from queuetie import manager_lock

        self.start_bars_batch(remote_only=True)
        queue = Path(self.environment["QUEUETIE_DATA"])
        folder = self.root / "scheduled"
        folder.mkdir()
        manual = folder / "my-manual-copy"
        self.assertNotIn("error", self.backup_operation("create", destination=str(manual)))

        def status():
            return self.request("/managed-backups", status=1)

        def scheduled():
            return [row for row in self.request("/managed-backups")["backups"]
                    if row["scheduled_for"] is not None and row["verified_at"] is not None]

        self.assertEqual((status()["enabled"], status()["interval_days"], status()["retain_count"]), (0, 7, 3))
        with self.assertRaises(HTTPError) as rejected:
            self.request("/managed-backups", "backup", action="schedule", enabled=1, interval=7, retain=3, folder=str(queue))
        with rejected.exception as response:
            self.assertEqual(response.code, 409)
        self.request("/managed-backups", "backup", action="schedule", enabled=1, interval=7, retain=3, folder=str(folder))

        def set_due(stamp=None):
            stamp = stamp if stamp is not None else time.time() - 1
            with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
                db.execute("UPDATE backup_schedule SET next_due=?, retry_at=NULL WHERE id=1", (stamp,))
            return stamp

        def wait_backup(due):
            self.until(lambda: not (current := status())["running"] and current["next_due"] > due, timeout=16)

        self.worker_request("/claim", batch=True)
        job = self.submit_bars(1)
        grant = self.until(lambda: self.worker_request("/claim", batch=True))
        missed = set_due(time.time() - 15 * 86400)
        self.until(lambda: status()["overdue"] and "rendering" in status()["message"], timeout=12)
        self.assertFalse(scheduled())
        self.assertEqual(self.job(job)["state"], "Rendering")
        image = render_image(16, 16, 1)
        self.worker_request(f"/frame/{grant['token']}/1", image, batch=True, seconds=2)
        self.until(lambda: self.job(job)["state"] == "Complete")
        wait_backup(missed)
        first = scheduled()[0]
        self.assertEqual(first["scheduled_for"], missed)
        self.assertEqual((queue / job / "frame_0001.png").read_bytes(), image)
        self.assertGreater(status()["next_due"], time.time() + 6 * 86400)

        # Model interruption after publishing a copy but before recording success.
        self.stop_process(self.manager)
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
            db.execute("UPDATE managed_backups SET verified_at=NULL, verification=NULL WHERE id=?", (first["id"],))
            db.execute("UPDATE backup_schedule SET next_due=?, last_success=NULL WHERE id=1", (missed,))
        self.manager = self.start_manager()
        wait_backup(missed)
        self.assertEqual([row["id"] for row in scheduled()], [first["id"]])

        for _ in range(2):
            wait_backup(set_due())
        previous = {row["id"]: Path(row["path"]) for row in scheduled()}
        self.assertEqual(len(previous), 3)
        unavailable = folder.rename(self.root / "disconnected-scheduled")
        fourth = set_due()
        self.until(lambda: status()["retry_at"] is not None, timeout=12)
        self.assertIn("failed", status()["last_error"])
        self.assertEqual(status()["next_due"], fourth)
        self.assertTrue(all((unavailable / path.name).is_dir() for path in previous.values()))
        unavailable.rename(folder)
        set_due(fourth)
        wait_backup(fourth)
        self.assertFalse(previous[first["id"]].exists())
        self.assertTrue(all(path.exists() for key, path in previous.items() if key != first["id"]))
        self.assertEqual(len(scheduled()), 3)
        self.assertTrue(manual.is_dir())

        oldest = min(scheduled(), key=lambda row: row["scheduled_for"])
        protected = Path(oldest["path"])
        with manager_lock(protected):
            wait_backup(set_due())
            self.assertTrue(protected.is_dir())
            self.assertIn("Rotation kept", status()["last_error"])
            durable_due = status()["next_due"]
            newest = max(scheduled(), key=lambda row: row["scheduled_for"])
            self.stop_process(self.manager)
            with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
                db.execute("UPDATE backup_schedule SET rotation_backup_id=?, last_error=NULL WHERE id=1", (newest["id"],))
            self.manager = self.start_manager()
            self.until(lambda: "Rotation kept" in (status()["last_error"] or ""), timeout=12)
            self.assertEqual(status()["next_due"], durable_due)
            self.assertTrue(protected.is_dir())
        (protected / "queue.sqlite").write_bytes(b"changed by fixture")
        wait_backup(set_due())
        self.assertEqual((protected / "queue.sqlite").read_bytes(), b"changed by fixture")
        self.assertTrue(manual.is_dir())
        active_backups = [row for row in scheduled() if row["id"] != oldest["id"]]
        self.assertEqual(len(active_backups), 3)
        with closing(sqlite3.connect(Path(active_backups[0]["path"]) / "queue.sqlite")) as db:
            self.assertEqual(db.execute("SELECT enabled, next_due FROM backup_schedule").fetchone(), (0, None))
        self.stop_process(self.manager)
        clone = self.root / "stopped-copy"
        subprocess.run([sys.executable, PROJECT / "queuetie.py", "--copy-queue-to", clone],
                       env=self.environment, check=True, timeout=15)
        self.environment["QUEUETIE_DATA"] = str(clone)
        self.manager = self.start_manager()
        self.until(lambda: not status()["enabled"])
        self.assertIn("active queue folder changed", status()["last_error"])
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
            self.assertEqual(db.execute("SELECT enabled FROM backup_schedule").fetchone(), (1,))
        self.request("/managed-backups", "backup", action="schedule", enabled=0, interval=7, retain=3)
        self.assertFalse(status()["enabled"])

    def test_backup_copies_never_expose_unfinished_queues(self):
        self.start_bars_batch()
        job = self.submit_bars(1)
        self.until(lambda: self.job(job)["state"] == "Complete")
        original = Path(self.environment["QUEUETIE_DATA"]) / job / "frame_0001.png"
        frames = original.read_bytes()
        bootstrap = """
import errno
import os
from pathlib import Path
import runpy
import shutil

copy = shutil.copy2
rename = Path.rename
phase = os.environ["BACKUP_PHASE"]

def fail_copy(source, destination, *args, **kwargs):
    if phase == "no_space" and Path(destination).name == "frame_0001.png":
        raise OSError(errno.ENOSPC, "fixture disk full")
    return copy(source, destination, *args, **kwargs)

def crash_during_publish(path, destination):
    result = rename(path, destination)
    if phase == "publish" and result.parent.name == "interrupted-backup":
        os._exit(79)
    return result

shutil.copy2 = fail_copy
Path.rename = crash_during_publish
runpy.run_path("queuetie.py", run_name="__main__")
"""
        destination = self.root / "interrupted-backup"
        self.stop_process(self.manager)
        self.manager = self.start_manager({"BACKUP_PHASE": "no_space"}, bootstrap)
        self.assertIn("error", self.backup_operation("create", destination=str(destination)))
        self.assertFalse(destination.exists())
        self.assertEqual(original.read_bytes(), frames)
        self.stop_process(self.manager)
        self.manager = self.start_manager({"BACKUP_PHASE": "publish"}, bootstrap)
        self.request("/managed-backups", "backup", action="create", destination=str(destination))
        self.assertEqual(self.manager.wait(timeout=10), 79)
        self.assertTrue((destination / ".queue-copy-incomplete").is_file())
        self.manager = self.start_manager()
        self.assertEqual(self.request("/managed-backups")["backups"][0]["state"], "unavailable")
        self.assertIn("error", self.backup_operation("verify", source=str(destination)))
        self.assertEqual(original.read_bytes(), frames)
        self.assertNotIn("error", self.backup_operation("create", destination=str(self.root / "retry-backup")))

    def test_render_history_keeps_deleted_jobs_and_does_not_count_reused_frames_as_new(self):
        job = self.submit("Analytics example", end=2)
        self.until(lambda: self.job(job)["state"] == "Complete")
        report = self.request("/render-analytics", period="all")
        self.assertEqual(report["totals"]["rendered_frames"], 2)
        self.assertEqual(report["totals"]["timed_frames"], 2)
        self.assertEqual(report["totals"]["completed_jobs"], 1)
        self.assertEqual(report["jobs"][0]["name"], "Analytics example")
        folder = self.root / "queue" / job
        hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.glob("frame_*.png")}

        self.stop_process(self.manager)
        with closing(sqlite3.connect(self.root / "queue" / "queue.sqlite")) as db, db:
            db.execute("DROP TABLE render_history")
        self.manager = self.start_manager()
        self.assertEqual(self.request("/render-analytics", period="all")["totals"], report["totals"])

        replacement = self.request("/requeue", "requeue", id=job, start=1, end=2, output_policy="keep")["id"]
        self.until(lambda: self.job(replacement)["state"] == "Complete")
        self.assertTrue(self.request("/delete-job", "delete", id=job)["ok"])
        self.assertFalse(folder.exists())
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        report = self.request("/render-analytics", period="all", search="analytics")
        self.assertEqual(report["count"], 2)
        self.assertEqual(report["totals"]["completed_jobs"], 2)
        self.assertEqual(report["totals"]["rendered_frames"], 2)
        self.assertEqual(report["totals"]["reused_frames"], 2)
        self.assertEqual(report["totals"]["timed_frames"], 2)
        deleted = next(row for row in report["jobs"] if row["job_id"] == job)
        self.assertTrue(deleted["deleted"])
        self.assertEqual(deleted["workers"][0]["name"], "Manager")
        kept_folder = self.root / "queue" / replacement
        self.assertEqual({path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in kept_folder.glob("frame_*.png")}, hashes)
        self.assertNotIn(str(self.root), json.dumps(report))

    def save_network(self, settings, *, action=True):
        headers = {"Content-Type": "application/json", **self.gateway_headers}
        if action:
            headers["X-Queuetie-Action"] = "network-settings"
        request = Request(self.base + "/network-settings", data=json.dumps(settings).encode(), headers=headers)
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_studio_participation_drains_current_frame_and_survives_restart(self):
        self.stop_process(self.manager)
        self.environment["QUEUETIE_DATA"] = str(self.root / "studio-queue")
        self.environment["QUEUETIE_HEADLESS_STUDIO"] = "1"
        key = "test-studio-gateway-secret-32-characters"
        self.environment["QUEUETIE_GATEWAY_KEY"] = key
        self.gateway_headers = {"X-Queuetie-Gateway": key, "X-Queuetie-User": "tester",
                                "X-Queuetie-Role": "admin"}
        self.manager = self.start_manager()
        self.assertEqual(self.request("/studio-rendering"), {"enabled": False})
        self.assertFalse(self.request("/workers")["local_worker"]["capable"])
        self.assertIsNone(self.request("/queue-forecast")["remaining_seconds"])
        for headers in ({}, self.gateway_headers | {"X-Queuetie-Role": "artist"}):
            req = Request(self.base + "/studio-rendering?enabled=1", data=b"",
                          headers=headers | {"X-Queuetie-Action": "studio-rendering"})
            with self.assertRaises(HTTPError) as rejected:
                urlopen(req, timeout=5)
            self.assertEqual(rejected.exception.code, 403)
            rejected.exception.close()

        job = self.submit("Studio mode", end=3)
        self.until(lambda: "Waiting for a compatible render worker" in self.job(job)["error"])
        self.until(lambda: self.request("/queue-forecast")["blocked_count"] == 1)
        with self.assertRaises(HTTPError) as rejected:
            self.request("/queue-action", "queue", id=job, action="assign", value="local")
        self.assertEqual(rejected.exception.code, 409)
        rejected.exception.close()
        self.request("/studio-rendering", "studio-rendering", enabled=1)
        folder = Path(self.environment["QUEUETIE_DATA"]) / job
        render_log = folder / "render.log"
        self.until(lambda: render_log.exists() and "frame 1" in render_log.read_text())
        local = self.request("/workers")["local_worker"]
        self.assertTrue(local["capable"])
        self.assertTrue(local["busy"])
        self.assertFalse(local["ready"])
        self.request("/studio-rendering", "studio-rendering", enabled=0)
        self.until(lambda: self.job(job)["state"] == "Queued" and len(self.job(job)["frames"]) == 1)
        published = folder / "frame_0001.png"
        original = (published.read_bytes(), published.stat().st_mtime_ns)
        self.stop_process(self.manager)
        self.manager = self.start_manager(extra_env={"QUEUETIE_STUDIO_RENDERING": "1"})
        self.assertEqual(self.request("/studio-rendering"), {"enabled": False})
        self.process("lan.py", self.worker_url, "--blender", self.blender,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(len(self.job(job)["frames"]), 3)
        log = render_log.read_text()
        self.assertEqual(log.count("local Cycles device request"), 1)
        self.assertEqual(log.count("rendered by LAN worker"), 2)
        self.assertEqual((published.read_bytes(), published.stat().st_mtime_ns), original)

    @unittest.skipUnless(os.environ.get("QUEUETIE_TEST_BLENDER"), "Set QUEUETIE_TEST_BLENDER to run real Blender.")
    def test_studio_worker_publishes_to_the_mapped_project_share(self):
        self.stop_process(self.manager)
        studio_queue = self.root / "real-studio"
        self.environment.pop("QUEUETIE_STUDIO_PROJECT_OUTPUTS", None)
        self.environment.update(QUEUETIE_DATA=str(studio_queue), QUEUETIE_HEADLESS_STUDIO="1",
                                QUEUETIE_STUDIO_UPDATES=str(self.root / "studio-runtime"),
                                QUEUETIE_OUTPUT_ROOT="/queue/outputs")
        self.blender = os.environ["QUEUETIE_TEST_BLENDER"]
        self.manager = self.start_manager()
        share = self.root / "Project storage"
        share.mkdir()
        source_system = "macos" if platform_name() == "windows" else "windows"
        source_root = "/Volumes/Fixture" if source_system == "macos" else "X:/Fixture"
        mapping = {source_system: source_root, platform_name(): str(share)}
        req = Request(self.base + "/asset-mappings", data=json.dumps([mapping]).encode(),
                      headers={"X-Queuetie-Action": "assets", "Content-Type": "application/json"})
        with urlopen(req, timeout=5) as response:
            self.assertEqual(response.status, 200)
        self.assertEqual(self.request("/asset-folder-access", "asset-folder-access", folder=share),
                         {"readable": True, "writable": True})

        project = self.root / "fixture.blend"
        setup = (
            "import bpy; s=bpy.context.scene; s.render.engine='CYCLES'; s.cycles.device='CPU'; "
            "s.cycles.samples=1; s.render.resolution_percentage=100; s.render.resolution_x=640; "
            "s.render.resolution_y=360; s.render.filepath='//Shot/Render/frame-####'; "
            f"bpy.ops.wm.save_as_mainfile(filepath={str(project)!r})"
        )
        subprocess.run([self.blender, "-b", "--factory-startup", "--python-exit-code", "1",
                        "--python-expr", setup], check=True, capture_output=True, timeout=45)

        def submit(name):
            query = urlencode(dict(name=name, start=1, end=3, mode="full", batch_size=1,
                                   source_system=source_system, output=source_root + "/Shot/Render/frame-####"))
            req = Request(self.base + "/jobs?" + query, data=project.read_bytes(),
                          headers={"Content-Type": "application/octet-stream"})
            with urlopen(req, timeout=5) as response:
                return json.load(response)["id"]

        job = submit("Mapped delivery")
        self.until(lambda: "Waiting for a compatible render worker" in self.job(job)["error"])
        self.assertEqual(self.request("/attempts", id=job), [])
        self.process("lan.py", self.worker_url, "--blender", self.blender,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=90)
        attempts = self.request("/attempts", id=job)
        self.assertEqual(len(attempts), 3)
        self.assertTrue(all(attempt["executor"] != "Manager" for attempt in attempts))
        frames = sorted((share / "Shot" / "Render").glob("*.png"))
        self.assertEqual([frame.name for frame in frames], [f"frame-{n:04d}.png" for n in range(1, 4)])
        verify = ("import bpy; " +
                  f"assert all(tuple(bpy.data.images.load(file).size) == (640, 360) "
                  f"for file in {[str(frame) for frame in frames]!r})")
        subprocess.run([self.blender, "-b", "--factory-startup", "--python-exit-code", "1",
                        "--python-expr", verify], check=True, capture_output=True, timeout=45)

    def test_setup_download_and_queue_name_survive_restart(self):
        self.assertEqual(self.request("/workers")["queue_name"], "")
        with urlopen(self.base + "/blender-extension.zip", timeout=5) as response:
            self.assertEqual(response.headers.get_filename(), "Install in Blender.zip")
            with ZipFile(BytesIO(response.read())) as archive:
                self.assertEqual(set(archive.namelist()),
                                 {"__init__.py", "blender_manifest.toml", "asset_paths.py", "verified_assets.py"})
                self.assertIsNone(archive.testzip())
        for action, name, status in (("bad", "Wrong", 403), ("setup", "Line\nbreak", 400)):
            with self.assertRaises(HTTPError) as rejected:
                self.request("/queue-name", action, name=name)
            self.assertEqual(rejected.exception.code, status)
            rejected.exception.close()
        self.assertEqual(self.request("/queue-name", "setup", name="  Studio North  "), {"name": "Studio North"})
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        self.assertEqual(self.request("/workers")["queue_name"], "Studio North")

    def test_queue_reorder_before_and_after_keeps_priority(self):
        self.request("/update-drain", "update-drain", action="drain")
        first, second, third = [self.submit(name, end=1) for name in ("One", "Two", "Three")]
        high = self.request("/jobs", "submit", name="High", start=1, end=1, priority=1)["id"]

        def ordered_ids():
            jobs = self.request("/jobs")
            return [job["id"] for job in sorted(jobs, key=lambda job:
                    (-job["priority"], job["queue_position"] or 0))]

        self.request("/queue-action", "queue", id=first, action="reorder", value=third, placement="after")
        self.assertEqual(ordered_ids(), [high, second, third, first])
        with self.assertRaises(HTTPError) as rejected:
            self.request("/queue-action", "queue", id=second, action="reorder", value=high, placement="after")
        self.assertEqual(rejected.exception.code, 409)
        rejected.exception.close()
        self.assertEqual(ordered_ids(), [high, second, third, first])
        self.request("/queue-action", "queue", id=first, action="reorder", value=second)
        self.assertEqual(ordered_ids(), [high, first, second, third])

    def test_dashboard_network_settings_enable_discovery_and_preserve_existing_worker_pairing(self):
        import ssl

        from lan import discover_pairing_hosts

        initial = self.request("/network-settings")
        self.assertFalse(initial["settings"]["discovery"])
        self.assertFalse(initial["discovery_active"])
        settings = {**initial["settings"], "discovery": True, "strict": True,
                    "worker_host": "localhost", "team_host": "queuetie.local"}
        queue = self.root / "queue"
        for config, action, status in ((settings, False, 403), (settings, True, 400),
                                       ({**settings, "certificate": "relative.pem"}, True, 400)):
            with self.assertRaises(HTTPError) as rejected:
                self.save_network(config, action=action)
            self.assertEqual(rejected.exception.code, status)
            rejected.exception.close()
        self.assertFalse((queue / "network-settings.json").exists())

        cert, key = self.root / "cert.pem", self.root / "key.pem"
        config = self.root / "tls.cnf"
        config.write_text("[req]\ndistinguished_name=subject\nx509_extensions=tls\nprompt=no\n"
                          "[subject]\nCN=localhost\n[tls]\nsubjectAltName=DNS:localhost\n", encoding="utf-8")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-config", config, "-keyout", key, "-out", cert],
                       check=True, capture_output=True, timeout=15)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            discovery_port = probe.getsockname()[1]
        bootstrap = f"import queuetie; queuetie.DISCOVERY_PORT={discovery_port}; queuetie.main()"
        settings.update(certificate=str(cert), private_key=str(key))
        saved = self.save_network(settings)
        self.assertTrue(saved["restart"])
        self.assertFalse(saved["discovery_active"])
        self.assertEqual(json.loads((queue / "network-settings.json").read_text()), settings)

        self.stop_process(self.manager)
        self.manager = self.start_manager(bootstrap=bootstrap)
        applied = self.request("/network-settings")
        self.assertEqual(applied["settings"], settings)
        self.assertFalse(applied["restart"])
        self.assertTrue(applied["discovery_active"])
        endpoint = discover_pairing_hosts("127.0.0.1", discovery_port)
        self.assertEqual(endpoint, [self.worker_url + "/"])
        context = ssl.create_default_context(cafile=str(cert))

        def nearby(path, data):
            headers = {"Content-Type": "application/json"}
            with urlopen(Request(self.worker_url + path, data=json.dumps(data).encode(), headers=headers),
                         context=context, timeout=5) as response:
                return json.load(response)

        invitation = {"id": "8" * 32, "worker": "9" * 32}
        self.assertTrue(nearby("/nearby/request", {**invitation, "name": "Fixture worker"})["ok"])
        approval = Request(self.base + "/nearby/approve", data=json.dumps({"id": invitation["id"], "code": "12345678"}).encode(),
                           headers={"X-Queuetie-Action": "pair", "Content-Type": "application/json"})
        with urlopen(approval, timeout=5) as response:
            self.assertEqual(response.status, 200)
        token = nearby("/nearby/complete", {**invitation, "code": "12345678"})["token"]

        self.assertTrue(self.save_network({**settings, "discovery": False})["discovery_active"])
        self.stop_process(self.manager)
        self.manager = self.start_manager(bootstrap=bootstrap)
        self.assertFalse(self.request("/network-settings")["discovery_active"])
        self.assertEqual(discover_pairing_hosts("127.0.0.1", discovery_port), [])
        headers = {"Authorization": f"Bearer {token}", "X-Queuetie-Worker": invitation["worker"]}
        with urlopen(Request(self.worker_url + "/claim", headers=headers), context=context, timeout=5) as response:
            self.assertEqual(response.status, 204)

    def test_dashboard_network_settings_respect_launch_overrides_and_deny_gateway_access(self):
        self.stop_process(self.manager)
        self.manager = self.start_manager(extra_env={"QUEUETIE_STRICT_PAIRING": "1"})
        settings = self.request("/network-settings")
        self.assertIn("strict", settings["managed"])
        self.assertTrue(settings["settings"]["strict"])
        with self.assertRaises(HTTPError) as override:
            self.save_network({**settings["settings"], "strict": False})
        self.assertEqual(override.exception.code, 400)
        override.exception.close()
        saved = self.save_network({**settings["settings"], "team_host": "queuetie.local"})
        self.assertTrue(saved["restart"])
        self.assertEqual(saved["settings"]["team_host"], "queuetie.local")

        self.stop_process(self.manager)
        secret = "disposable-gateway-key-for-tests"
        self.gateway_headers = {"X-Queuetie-Gateway": secret, "X-Queuetie-User": "Fixture admin",
                                "X-Queuetie-Role": "admin"}
        self.manager = self.start_manager(extra_env={"QUEUETIE_GATEWAY_KEY": secret})
        for request in (lambda: self.request("/network-settings"), lambda: self.save_network(saved["settings"])):
            with self.assertRaises(HTTPError) as forbidden:
                request()
            self.assertEqual(forbidden.exception.code, 403)
            forbidden.exception.close()

    def test_delivery_never_replaces_existing_file(self):
        self.start_bars_batch()
        target = self.root / "image-0001.png"
        target.write_bytes(b"previous delivery")
        stamp = target.stat().st_mtime_ns
        job = self.submit_bars(1, self.root / "image-####.png")
        self.until(lambda: self.job(job)["state"] == "Failed")
        self.assertIn("already exists", self.job(job)["error"])
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), (b"previous delivery", stamp))

    def test_finished_dates_preserve_manual_completion_and_partial_frames(self):
        self.request("/workstation?action=pause", "workstation")
        marked = self.submit("Manually finished")
        legacy = self.submit("Legacy finish")
        aborted = self.submit("Aborted")
        failed_empty = self.submit("Failed with no frames")
        failed_partial = self.submit("Failed with partial frames")
        data_root = Path(self.environment["QUEUETIE_DATA"])
        frame = data_root / failed_partial / "frame_0001.png"
        frame.write_bytes(b"fixture frame contents")
        snapshot = frame.read_bytes(), frame.stat().st_mtime_ns
        with closing(sqlite3.connect(data_root / "queue.sqlite")) as db, db:
            db.executemany("UPDATE jobs SET state='Failed', error='Missing linked asset' WHERE id=?",
                           [(failed_empty,), (failed_partial,)])
        self.assertIsNone(self.job(marked)["finished_at"])
        self.request("/queue-action", "queue", id=marked, action="pause")
        self.request("/stop", "stop", id=marked, state="Finished")
        self.request("/stop", "stop", id=aborted, state="Aborted")
        with self.assertRaises(HTTPError) as rejected:
            self.request("/stop", "stop", id=failed_partial, state="Aborted")
        self.assertEqual(rejected.exception.code, 409)
        rejected.exception.close()
        self.assertEqual(self.job(failed_partial)["state"], "Failed")
        for failed in (failed_empty, failed_partial):
            self.request("/stop", "stop", id=failed, state="Finished")
        timestamp = self.job(marked)["finished_at"]
        self.assertGreater(timestamp, 0)
        self.assertIsNone(self.job(marked)["accepted_at"])
        self.assertIsNone(self.job(aborted)["finished_at"])
        with self.assertRaises(HTTPError) as repeated:
            self.request("/stop", "stop", id=marked, state="Finished")
        self.assertEqual(repeated.exception.code, 409)
        with closing(sqlite3.connect(Path(self.environment["QUEUETIE_DATA"]) / "queue.sqlite")) as db, db:
            db.execute("UPDATE jobs SET state='Finished' WHERE id=?", (legacy,))
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        self.assertEqual(self.job(marked)["finished_at"], timestamp)
        self.assertIsNone(self.job(legacy)["finished_at"])
        for failed in (failed_empty, failed_partial):
            job = self.job(failed)
            self.assertEqual((job["state"], job["error"]), ("Finished", "Missing linked asset"))
            self.assertGreater(job["finished_at"], 0)
            self.assertIsNone(job["accepted_at"])
        self.assertEqual(self.job(failed_partial)["frames"], [frame.name])
        self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), snapshot)

    def archive_operation(self, identifiers, tokens=()):
        values = {"ids": ",".join(identifiers)}
        if tokens:
            values["tokens"] = ",".join(tokens)
        operation = self.request("/job-archive", "archive", **values)["id"]

        def finished():
            state = self.request("/job-archive", operation=operation)
            return state if not state["running"] else None

        return self.until(finished)["jobs"]

    def test_archive_automatically_includes_finished_queue_only_jobs(self):
        self.start_bars_batch()
        output = self.root / "delivery" / "render-####.png"
        external = self.submit_bars(1, str(output))
        internal = self.submit_bars(1)
        review = self.submit_bars(1, str(self.root / "review" / "frame-####.png"))
        for job in (external, internal, review):
            self.until(lambda job=job: self.job(job)["state"] == "Complete")
        self.request("/stop", "stop", id=external, state="Finished")
        self.request("/queue-action", "queue", id=internal, action="accept")
        self.assertIsNone(self.job(external)["accepted_at"])
        queue = Path(self.environment["QUEUETIE_DATA"])
        delivered = next(output.parent.glob("*.png"))
        queue_frame = queue / internal / "frame_0001.png"
        original, only_copy = delivered.read_bytes(), queue_frame.read_bytes()
        self.assertEqual(self.job(internal)["archive_status"], "queue_only")
        def dashboard_job():
            return next(job for job in self.request("/jobs", summary=1) if job["id"] == internal)

        self.assertEqual(dashboard_job()["frames"], ["frame_0001.png"])
        self.until(lambda: dashboard_job()["archive_status"] == "queue_only")
        summary = self.request("/render-settings", summary=1)
        self.assertEqual(summary["archive_days"], 30)
        self.assertNotIn("reclaimable_bytes", summary)
        self.assertEqual(self.request("/render-settings")["archive_days"], 30)
        self.stop_process(self.manager)
        old = time.time() - 3 * 86400
        (queue / "job-retention.json").write_text(json.dumps([1, old]))
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
            db.execute("UPDATE render_settings SET archive_after_days=NULL, archive_policy_since=NULL")
            db.executemany("UPDATE jobs SET cleanup_finished_at=? WHERE id=?", [(old, external), (old, internal)])
        self.manager = self.start_manager()
        settings = self.request("/render-settings")
        self.assertIsNone(settings["archive_days"])
        self.assertEqual(settings["legacy_finished_days"], 1)
        self.assertTrue((queue / external / "scene.json").exists())
        self.assertTrue((queue / internal / "scene.json").exists())
        self.request("/job-retention", "settings", days=1)
        self.stop_process(self.manager)
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
            db.execute("UPDATE render_settings SET archive_policy_since=?", (old,))
        self.manager = self.start_manager()
        self.until(lambda: self.job(external)["archived_at"])
        self.until(lambda: self.job(internal)["archived_at"])
        self.assertIsNone(self.job(review)["archived_at"])
        self.assertFalse((queue / internal / "scene.json").exists())
        self.assertFalse((queue / external / "scene.json").exists())
        self.assertEqual((delivered.read_bytes(), queue_frame.read_bytes()), (original, only_copy))
        record = self.request("/render-analytics", period="all")
        self.assertIn(external, [item["job_id"] for item in record["jobs"]])

    def test_manual_finish_archives_unverified_deliveries_and_rechecks_inputs(self):
        self.start_bars_batch()
        jobs = [self.submit_bars(1, str(self.root / label / "frame-####.png"))
                for label in ("deleted", "changed", "offline", "checksum")]
        internal = self.submit_bars(1)
        for job in (*jobs, internal):
            self.until(lambda job=job: self.job(job)["state"] == "Complete")
        queue = Path(self.environment["QUEUETIE_DATA"])
        next((self.root / "deleted").glob("*.png")).unlink()
        next((self.root / "changed").glob("*.png")).write_bytes(b"external edit")
        (self.root / "offline").rename(self.root / "unmounted")
        (queue / jobs[3] / "frame_0001.sha256").unlink()
        survivors = [next((self.root / label).glob("*.png")) for label in ("changed", "unmounted", "checksum")]
        survivors.append(queue / internal / "frame_0001.png")
        snapshots = [(p.read_bytes(), p.stat().st_mtime_ns) for p in survivors]
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
            db.execute("UPDATE jobs SET allow_file_outputs=1 WHERE id=?", (internal,))
        for job in (*jobs, internal):
            self.request("/stop", "stop", id=job, state="Finished")
            self.assertIsNone(self.job(job)["accepted_at"])
        # Delivery-independent eligibility still protects recovery and other jobs' output references.
        recovery = queue / jobs[0] / "frame_0001.publishing"
        recovery.write_text("{}")
        self.assertEqual(self.archive_operation([jobs[0]])[0]["status"], "unverified")
        recovery.unlink()
        shared_reference = queue / internal / "frame_0002.output"
        shared_reference.write_text(str(queue / jobs[0] / "scene.json"))
        self.assertEqual(self.archive_operation([jobs[0]])[0]["status"], "unverified")
        shared_reference.unlink()
        preview = self.archive_operation([*jobs, internal])
        self.assertTrue(all(row["status"] == "ready" for row in preview), preview)
        # Project changes invalidate a preview even though output availability does not.
        project = queue / jobs[0] / "scene.json"
        project.write_bytes(project.read_bytes() + b" ")
        result = self.archive_operation([row["id"] for row in preview], [row["token"] for row in preview])
        self.assertEqual([row["status"] for row in result], ["unverified"] + ["archived"] * 4, result)
        preview = self.archive_operation([jobs[0]])[0]
        self.assertEqual(self.archive_operation([jobs[0]], [preview["token"]])[0]["status"], "archived")
        self.assertEqual([(p.read_bytes(), p.stat().st_mtime_ns) for p in survivors], snapshots)
        self.assertTrue(all(self.job(job)["state"] == "Finished" for job in (*jobs, internal)))
        self.assertTrue(all(not (queue / job / "scene.json").exists() for job in (*jobs, internal)))

    def test_archive_bulk_skips_queue_only_and_changed_deliveries(self):
        self.start_bars_batch()
        external = self.submit_bars(2, str(self.root / "verified" / "frame-####.png"))
        changed = self.submit_bars(1, str(self.root / "changed" / "frame-####.png"))
        offline = self.submit_bars(1, str(self.root / "offline" / "frame-####.png"))
        internal = self.submit_bars(1)
        for job in (external, changed, offline, internal):
            self.until(lambda job=job: self.job(job)["state"] == "Complete")
        (self.root / "offline").rename(self.root / "unmounted-fixture")
        queue = Path(self.environment["QUEUETIE_DATA"])
        store = queue / ".assets"
        store.mkdir()
        pins = queue / external / "asset-files"
        pins.mkdir()
        unshared, shared = (store / ("a" * 64), store / ("b" * 64))
        for asset in (unshared, shared):
            asset.write_bytes(b"fixture asset")
            os.link(asset, pins / asset.name)
        os.link(shared, queue / internal / "asset-pin")
        paths = sorted((self.root / "verified").glob("*.png"))
        digests = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
        preview = self.archive_operation([external, internal, changed, offline])
        self.assertEqual([row["status"] for row in preview], ["ready", "queue_only", "ready", "unverified"], preview)
        changed_frame = next((self.root / "changed").glob("*.png"))
        changed_frame.write_bytes(b"replaced externally")
        ready = [row for row in preview if row["status"] == "ready"]
        result = self.archive_operation([row["id"] for row in ready], [row["token"] for row in ready])
        self.assertEqual([row["status"] for row in result], ["archived", "unverified"], result)
        self.assertEqual(self.job(changed)["archive_status"], "unverified")
        self.assertEqual(self.job(internal)["archive_status"], "queue_only")
        self.assertTrue((queue / changed / "scene.json").is_file())
        self.assertTrue((queue / offline / "scene.json").is_file())
        self.assertTrue((queue / internal / "scene.json").is_file())
        self.assertFalse((queue / external / "scene.json").exists())
        self.assertFalse(pins.exists())
        self.assertFalse(unshared.exists())
        self.assertEqual(shared.read_bytes(), b"fixture asset")
        self.assertEqual({path: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}, digests)
        with self.assertRaises(HTTPError) as rejected:
            self.request("/requeue", "requeue", id=external, start=1, end=2)
        with rejected.exception as response:
            self.assertEqual(response.code, 409)
        kept = self.request("/requeue", "requeue", id=internal, start=1, end=1, output_policy="keep")["id"]
        self.until(lambda: self.job(kept)["state"] == "Complete")

    def test_archive_manager_restart_restores_uncommitted_inputs_and_retires_committed_inputs(self):
        self.start_bars_batch()
        bootstrap = """
import os
from pathlib import Path
import runpy
import shutil

rename = Path.rename
remove = shutil.rmtree
phase = os.environ["ARCHIVE_PHASE"]

def crash_after_move(path, target):
    moved = rename(path, target)
    if phase == "before_commit" and moved.parent.parent.name == ".archived-inputs":
        os._exit(79)
    return moved

def crash_after_commit(path, *args, **kwargs):
    if phase == "after_commit" and Path(path).parent.name == ".archived-inputs":
        os._exit(79)
    return remove(path, *args, **kwargs)

Path.rename = crash_after_move
shutil.rmtree = crash_after_commit
runpy.run_path("queuetie.py", run_name="__main__")
"""
        queue = Path(self.environment["QUEUETIE_DATA"])
        for phase in ("before_commit", "after_commit"):
            with self.subTest(phase=phase):
                job = self.submit_bars(1, str(self.root / phase / "frame-####.png"))
                self.until(lambda: self.job(job)["state"] == "Complete")
                project = queue / job / "scene.json"
                project_bytes = project.read_bytes()
                frame = next((self.root / phase).glob("*.png"))
                frame_bytes = frame.read_bytes()
                self.stop_process(self.manager)
                self.manager = self.start_manager({"ARCHIVE_PHASE": phase}, bootstrap)
                preview = self.archive_operation([job])[0]
                self.assertEqual(preview["status"], "ready", preview)
                self.request("/job-archive", "archive", ids=job, tokens=preview["token"])
                self.assertEqual(self.manager.wait(timeout=10), 79)
                self.assertTrue((queue / ".archived-inputs" / job).is_dir())
                self.manager = self.start_manager()
                self.assertFalse((queue / ".archived-inputs" / job).exists())
                self.assertEqual(frame.read_bytes(), frame_bytes)
                if phase == "before_commit":
                    self.assertIsNone(self.job(job)["archived_at"])
                    self.assertEqual(project.read_bytes(), project_bytes)
                else:
                    self.assertTrue(self.job(job)["archived_at"])
                    self.assertFalse(project.exists())

    def test_automatic_https_pins_pairing_before_sending_worker_credentials(self):
        from urllib.error import URLError

        from lan import discover_pairing_hosts, worker_endpoint, worker_pairing_details

        saved = self.save_network({"automatic_https": True})
        self.assertTrue(saved["automatic_https"])
        self.assertTrue(saved["restart"])
        self.assertFalse(saved["discovery_active"])
        self.assertEqual(self.save_network({"automatic_https": True})["settings"], saved["settings"])
        if os.name != "nt":
            self.assertEqual(Path(saved["settings"]["private_key"]).stat().st_mode & 0o077, 0)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        bootstrap = f"import queuetie; queuetie.DISCOVERY_PORT={port}; queuetie.main()"
        self.stop_process(self.manager)
        self.manager = self.start_manager(bootstrap=bootstrap)
        endpoint, token, pin = worker_pairing_details(self.request("/pair-worker", "pair")["link"])
        applied = self.request("/network-settings")
        self.assertEqual(pin, applied["trust_code"])
        self.assertFalse(applied["restart"])
        self.assertEqual(discover_pairing_hosts("127.0.0.1", port), [endpoint + "/"])
        from queuetie import NearbyQueues
        desktop = NearbyQueues()
        ip, tls_port, label = discover_pairing_hosts("127.0.0.1", port, desktop=True)[0]
        self.assertEqual(ip, "127.0.0.1")
        desktop.hosts["test"] = (ip, tls_port, label, time.monotonic() + 30)
        identity = "c" * 32
        selected = desktop.begin("test", identity, "")
        pending = self.request("/workers")["nearby_workers"][0]
        self.assertEqual(selected["match"], pending["match"])
        approval = Request(self.base + "/nearby/approve",
                           data=json.dumps({"id": selected["id"], "code": "12345678"}).encode(),
                           headers={"X-Queuetie-Action": "pair", "Content-Type": "application/json"})
        with urlopen(approval, timeout=5) as response:
            self.assertEqual(response.status, 200)
        with self.assertRaises(ValueError):
            desktop.complete(selected["id"], identity, "12345679")
        link, _ = desktop.complete(selected["id"], identity, "12345678")
        self.assertEqual(worker_pairing_details(link)[2], pin)
        with self.assertRaises(ValueError):
            desktop.complete(selected["id"], identity, "12345678")
        legacy = "legacy~custom&sha256=key"
        self.assertEqual(worker_pairing_details("https://127.0.0.1:8766/#legacy~custom%26sha256%3Dkey"),
                         ("https://127.0.0.1:8766", legacy, ""))

        def claim(open_worker, address, identity):
            request = Request(address + "/claim", headers={
                "Authorization": f"Bearer {token}", "X-Queuetie-Worker": identity})
            with open_worker(request, timeout=5) as response:
                self.assertEqual(response.status, 204)

        with self.assertRaises(URLError):
            claim(worker_endpoint("0" * 64), endpoint, "wrong-worker")
        claim(worker_endpoint(pin), endpoint, "right-worker")
        with self.assertRaises(HTTPError) as rejected:
            claim(worker_endpoint(pin), endpoint, "wrong-worker")
        self.assertEqual(rejected.exception.code, 403)
        rejected.exception.close()
        self.stop_process(self.manager)
        self.manager = self.start_manager(bootstrap=bootstrap)
        self.assertEqual(self.request("/network-settings")["trust_code"], pin)
        claim(worker_endpoint(pin), self.worker_url, "right-worker")

    def test_secure_worker_restart_and_deferred_upload_reconnect(self):
        from lan import worker_endpoint, worker_pairing_details

        spool = self.root / "staged"
        spool.mkdir()
        block_upload = self.root / "block-upload"
        block_upload.touch()
        bootstrap = f"""
import socket
from pathlib import Path
import queuetie
from lan import WorkerHandler

post = WorkerHandler.do_POST
def interrupted(handler):
    if handler.path.startswith("/frame/"):
        Path({str(self.root / "upload-attempt")!r}).touch()
        if Path({str(block_upload)!r}).exists():
            handler.connection.shutdown(socket.SHUT_RDWR)
            return
    return post(handler)
WorkerHandler.do_POST = interrupted
queuetie.DISCOVERY_PORT = 0
def wake(mac):
    Path({str(self.root / "wake-packet")!r}).write_text(mac)
queuetie.wake_worker = wake
queuetie.main()
"""
        self.stop_process(self.manager)
        self.environment["QUEUETIE_STUDIO_HOST"] = "127.0.0.1"
        self.environment["QUEUETIE_STUDIO_RENDERING"] = "0"
        self.manager = self.start_manager(bootstrap=bootstrap)
        link = self.request("/pair-worker", "pair")["link"]
        _, token, pin = worker_pairing_details(link)
        station = self.process("queuetie.py", "--blender", self.blender, "--port", "0", extra_env={
            "QUEUETIE_STUDIO_HOST": "", "QUEUETIE_STUDIO_RENDERING": "",
            "QUEUETIE_DATA": str(self.root / "worker-queue")})
        workstation = station.stdout.readline().strip().split()[-1]

        def configure(action, body="", **params):
            url = workstation + "/workstation?" + urlencode(dict(action=action, **params))
            request = Request(url, data=body.encode(), headers={"X-Queuetie-Action": "workstation"})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        with self.assertRaises(HTTPError) as off:
            configure("pause-uploads")
        self.assertEqual(off.exception.code, 409)
        off.exception.close()
        self.assertTrue(configure("spool", str(spool))["spool_enabled"])
        self.assertFalse(configure("spool", str(spool), enabled="0")["spool_enabled"])
        self.assertEqual(configure("spool", str(spool), enabled="1")["spool_folder"], str(spool))
        self.assertTrue(configure("pause-uploads")["uploads_paused"])
        with self.assertRaises(HTTPError) as held:
            configure("spool", str(spool), enabled="0")
        self.assertEqual(held.exception.code, 409)
        held.exception.close()
        configure("join", link)
        worker = self.until(lambda: next((worker for worker in self.request("/workers")["workers"]
                                        if worker["deferred_available"]), None))
        worker_id = worker["id"]
        self.request("/worker-command", "worker-command", id=worker_id, action="configure-wake",
                     value="02:00:00:00:00:01")
        self.request("/worker-command", "worker-command", id=worker_id, action="wake")
        self.assertEqual((self.root / "wake-packet").read_text(), "020000000001")

        shared = self.submit("Unpacked job", end=1)
        self.until(lambda: "packed project" in self.job(shared)["error"])
        self.assertEqual(self.request("/attempts", id=shared), [])
        project, bundle = self.root / "source.blend", self.root / "packed.zip"
        project.write_bytes(b"synthetic Blender scene")
        system = platform_name()
        build_bundle(bundle, project, [], "managed", lambda path: dependency_key(path, system))
        params = urlencode(dict(name="Packed job", start=1, end=1, source_file=project,
                                source_system=system, mode="full"))
        request = Request(self.base + "/asset-jobs?" + params, data=bundle.read_bytes(),
                          headers={"Content-Type": "application/octet-stream"})
        with urlopen(request, timeout=5) as response:
            identifier = json.load(response)["id"]
        frame = self.until(lambda: next(spool.glob("*/frame_0001.png"), None))
        original = frame.read_bytes()
        manifest = frame.with_name("render.json")
        self.assertEqual(json.loads(manifest.read_text())["frames"], {"frame_0001.png": "staged"})
        self.assertEqual(self.job(identifier)["frames"], [])
        self.until(lambda: self.request("/workers")["workers"][0]["task_staged"] == 1)
        self.assertFalse((self.root / "upload-attempt").exists())
        self.assertFalse(configure("resume-uploads")["uploads_paused"])
        self.until((self.root / "upload-attempt").is_file)
        self.request("/worker-command", "worker-command", id=worker_id, action="restart")
        self.assertTrue(self.request("/workers")["workers"][0]["restart_pending"])
        block_upload.unlink()
        self.until(lambda: self.job(identifier)["state"] == "Complete")
        self.until(lambda: json.loads(manifest.read_text())["frames"]["frame_0001.png"] == "uploaded")
        self.assertEqual((self.root / "queue" / identifier / "frame_0001.png").read_bytes(), original)
        self.until(lambda: any(worker["id"] == worker_id and worker["online"]
                              and not worker["restart_pending"]
                              for worker in self.request("/workers")["workers"]))

        self.request("/manager-restart", "manager-restart")
        # A second readiness line comes from the same manager process and port.
        self.assertEqual(self.manager.stdout.readline().strip().split()[-1], self.base)
        self.until(lambda: any(worker["id"] == worker_id and worker["wake_configured"] and worker["online"]
                              for worker in self.request("/workers")["workers"]))
        self.assertEqual(self.job(identifier)["state"], "Complete")

        block_upload.touch()
        retry = Request(self.base + "/asset-jobs?" + params, data=bundle.read_bytes(),
                        headers={"Content-Type": "application/octet-stream"})
        with urlopen(retry, timeout=5) as response:
            interrupted = json.load(response)["id"]
        retained = self.until(lambda: next((image for image in spool.glob("*/frame_0001.png")
                                           if image != frame), None))
        with closing(sqlite3.connect(self.root / "queue" / "queue.sqlite")) as db:
            attempt = db.execute("SELECT id FROM attempts WHERE job_id = ?", (interrupted,)).fetchone()[0]
        self.stop_process(self.manager)
        self.manager = self.start_manager(bootstrap=bootstrap)
        block_upload.unlink()
        saved = Request(self.worker_url + "/frame/" + attempt, data=retained.read_bytes(), headers={
            "Authorization": "Bearer " + token, "X-Queuetie-Worker": worker_id})
        with self.assertRaises(HTTPError) as rejected:
            worker_endpoint(pin)(saved, timeout=5)
        self.assertEqual(rejected.exception.code, 410)
        rejected.exception.close()
        self.assertEqual(retained.read_bytes(), original)
        self.assertEqual(self.job(interrupted)["frames"], [])
        self.assertEqual((self.root / "queue" / identifier / "frame_0001.png").read_bytes(), original)

    def test_asset_check_reports_only_configured_manager_roots(self):
        from asset_paths import platform_name

        root = self.root / "shared"
        root.mkdir()
        present = root / "texture.png"
        present.touch()
        outside = self.root / "outside.png"
        outside.touch()
        escape = root / "escape.png"
        escape.symlink_to(outside)

        def post(path, action, data):
            request = Request(self.base + path, data=json.dumps(data).encode(), headers={
                "Content-Type": "application/json", "X-Queuetie-Action": action})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        system = platform_name()
        post("/asset-mappings", "assets", [{system: str(root), "windows": r"Q:\farm"}])
        status = post("/asset-check", "asset-check", {
            "platform": "windows", "paths": [
                r"Q:\farm\texture.png", r"Q:\farm\missing.png", r"Q:\farm\escape.png",
                r"Q:\farm\tiles_<UDIM>.png", r"C:\unmapped\texture.png"]})
        self.assertEqual(status["status"], ["available", "missing", "unchecked", "unchecked", "unmapped"])

    def until(self, condition, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = condition()
            if value:
                return value
            time.sleep(.15)
        self.log.seek(0)
        self.fail(self.log.read()[-4000:])

    def fixture_png(self):
        destination = self.root / "fixture-####"
        subprocess.run([self.blender, "--render-output", destination, "--render-frame", "1"],
                       check=True, capture_output=True, timeout=5)
        return (self.root / "fixture-0001.png").read_bytes()

    def worker_request(self, path, payload=None, identity="publication-worker", batch=False, seconds=None):
        headers = {"Authorization": f"Bearer {self.key}", "X-Queuetie-Worker": identity}
        headers["X-Queuetie-Metadata"] = json.dumps({"device_policy": True})
        if batch:
            headers["X-Queuetie-Metadata"] = json.dumps({"renderer": "colorbars", "batch": True})
        if seconds is not None:
            headers["X-Queuetie-Seconds"] = str(seconds)
        try:
            with urlopen(Request(self.worker_url + path, data=payload, headers=headers), timeout=5) as response:
                return json.load(response) if response.status == 200 else None
        except HTTPError as exc:
            exc.close()
            raise

    def test_worker_protocol_excludes_incompatible_advertisements(self):
        self.request("/workstation?action=pause", "workstation")
        supported = dict(renderer="blender", device_policy=True, protocol=2, adapter_api=3, platform="windows",
                         version="5.2.3", formats=["PNG"], batch=True, shared_assets=True)

        def claim(identity, **changes):
            headers = {"Authorization": f"Bearer {self.key}", "X-Queuetie-Worker": identity,
                       "X-Queuetie-Metadata": json.dumps({**supported, **changes})}
            with urlopen(Request(self.worker_url + "/claim", headers=headers), timeout=5) as response:
                return json.load(response) if response.status == 200 else None

        for expected, changes in ((400, {"formats": "PNG"}), (403, {"platform": "android"}),
                                  (403, {"protocol": 9})):
            with self.assertRaises(HTTPError) as rejected:
                claim("rejected", **changes)
            self.assertEqual(rejected.exception.code, expected)
            rejected.exception.close()
        self.assertIsNone(claim("incorrect-version", version="5.2.4"))
        job = self.submit("negotiated worker", end=1)
        self.assertIsNone(claim("incorrect-version", version="5.2.4"))
        assignment = self.until(lambda: claim("supported-version"))
        self.assertEqual(assignment["protocol"], 2)
        self.worker_request(f"/frame/{assignment['token']}", self.fixture_png(), identity="supported-version")
        self.until(lambda: self.job(job)["state"] == "Complete")

        from asset_paths import platform_name

        params = dict(name="Optional links", start=1, end=1, source_system=platform_name(),
                      source_file=str(self.root / "source.blend"), ignore_missing_assets=1)
        with self.assertRaises(HTTPError) as rejected:
            self.request("/asset-jobs", "submit", **params)
        self.assertEqual(rejected.exception.code, 400)
        self.assertIn("requires Blender Shared paths", json.load(rejected.exception)["error"])
        rejected.exception.close()
        job = self.request("/jobs", "submit", **params)["id"]
        self.assertIsNone(claim("supported-version"))
        self.until(lambda: "ignore missing" in self.job(job)["error"])
        assignment = self.until(lambda: claim("updated-worker", ignore_missing_assets=True))
        self.assertIs(assignment["assets"]["ignore_missing_assets"], True)
        self.worker_request(f"/frame/{assignment['token']}", self.fixture_png(), identity="updated-worker")
        self.until(lambda: self.job(job)["state"] == "Complete")

    @contextmanager
    def partial_upload(self, upload, payload, folder):
        endpoint = urlsplit(self.worker_url)
        with closing(HTTPConnection(endpoint.hostname, endpoint.port, timeout=5)) as connection:
            connection.putrequest("POST", upload)
            connection.putheader("Authorization", f"Bearer {self.key}")
            connection.putheader("X-Queuetie-Worker", "publication-worker")
            connection.putheader("Content-Length", str(len(payload)))
            connection.endheaders(payload[:32])
            self.until(lambda: list(folder.glob("work-*/*.part")))
            yield connection, payload[32:]

    def test_single_frame_publication_recovers_across_process_death(self):
        self.stop_process(self.manager)
        self.blender = sys.executable
        self.environment["QUEUETIE_RENDERER_MODULE"] = "render_modules.colorbars"
        project = self.root / "bars.json"
        project.write_text('{"width": 16, "height": 16}', encoding="utf-8")
        previous = render_image(16, 16, 2)
        expected = render_image(16, 16, 1)

        for phase in ("copy", "before_replace", "after_replace", "before_commit", "after_commit"):
            with self.subTest(phase=phase):
                queue = self.root / f"queue-{phase}"
                destination = self.root / phase
                destination.mkdir()
                target = destination / "frame_0001.png"

                self.environment["QUEUETIE_DATA"] = str(queue)
                manager = self.start_manager({"PUBLICATION_PHASE": phase}, CRASH_PUBLICATION)
                remote = phase == "after_replace"
                if remote:
                    self.request("/workstation?action=pause", "workstation")
                    worker = self.process("lan.py", self.worker_url, "--blender", self.blender,
                                          "--cycles-device", "CPU", extra_env={"QUEUETIE_WORKER_KEY": self.key})
                    self.until(lambda: self.request("/workers")["lan_online"])
                submitted = subprocess.check_output(
                    [sys.executable, PROJECT / "submit.py", project, "--manager", self.base,
                     "--output", destination / "frame_####.png"], env=self.environment, text=True, timeout=5,
                ).strip()
                self.assertEqual(manager.wait(timeout=10), 79)
                if remote:
                    self.stop_process(worker)
                    with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
                        self.assertEqual(db.execute("SELECT state FROM frame_grants").fetchall(), [("Received",)])
                        db.execute("UPDATE frame_grants SET expires = 0")
                replaced = phase not in ("copy", "before_replace")
                self.assertEqual(target.read_bytes() if target.exists() else None, expected if replaced else None)
                stamp = target.stat().st_mtime_ns if replaced else None
                restarted = self.start_manager()
                if remote:
                    self.request("/workstation?action=resume", "workstation")
                self.until(lambda: self.job(submitted)["state"] == "Complete")
                self.assertEqual(target.read_bytes(), expected)
                self.assertEqual(list(destination.iterdir()), [target])
                self.assertFalse(list((queue / submitted).glob("*.publishing*")))
                if replaced:
                    self.assertEqual(target.stat().st_mtime_ns, stamp)
                with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
                    self.assertEqual(db.execute("SELECT state FROM frame_grants").fetchall(), [("Published",)])
                    states = db.execute("SELECT state FROM attempts ORDER BY started").fetchall()
                    self.assertEqual(states, [("Published",)])
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM frame_measurements").fetchone()[0], 1)
                    if remote:
                        self.assertEqual(db.execute("SELECT executor FROM attempts").fetchall(), [("LAN",)])
                self.stop_process(restarted)
                restarted = self.start_manager()
                self.assertEqual(self.job(submitted)["state"], "Complete")
                self.assertEqual(target.read_bytes(), expected)
                self.stop_process(restarted)

    def test_single_frame_upload_restart_and_replay_preserve_authoritative_bytes(self):
        self.request("/workstation?action=pause", "workstation")
        self.worker_request("/claim")
        job = self.submit("restart during upload", end=1)
        original = self.until(lambda: self.worker_request("/claim"))
        upload = f"/frame/{original['token']}"
        payload = render_image(16, 16, 2)
        folder = self.root / "queue" / job
        with self.partial_upload(upload, payload, folder):
            work = next(folder.glob("work-*"))
            scratch = work / "frame_0099.png"
            scratch.write_bytes(payload)
            old = time.time() - 3 * 86400
            os.utime(scratch, (old, old))
            os.utime(work, (old, old))
            preview = self.request("/storage-cleanup", "cleanup", days=1, scope="scratch")
            self.assertFalse(preview["categories"])
            self.assertGreater(preview["skipped"]["active_or_recovering"], 0)
            self.assertEqual(scratch.read_bytes(), payload)
            self.manager.kill()
            self.manager.wait(timeout=5)

        self.manager = self.start_manager()
        with self.assertRaises(HTTPError) as expired:
            self.worker_request(upload, payload)
        self.assertEqual(expired.exception.code, 410)
        replacement = self.until(lambda: self.worker_request("/claim"))
        self.assertNotEqual(replacement["token"], original["token"])
        replacement_upload = f"/frame/{replacement['token']}"
        with self.assertRaises(HTTPError) as corrupt:
            self.worker_request(replacement_upload, b"\x89PNG\r\n\x1a\n" + bytes(32))
        self.assertEqual(corrupt.exception.code, 400)
        expected = render_image(16, 16, 1)
        self.worker_request(replacement_upload, expected)
        self.until(lambda: self.job(job)["state"] == "Complete")
        target = folder / "frame_0001.png"
        previous = target.read_bytes(), target.stat().st_mtime_ns
        self.assertEqual(previous[0], expected)
        for replay in (upload, replacement_upload):
            with self.assertRaises(HTTPError) as rejected:
                self.worker_request(replay, payload)
            self.assertEqual(rejected.exception.code, 410)
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        self.assertEqual(self.job(job)["state"], "Complete")
        self.assertEqual(list(folder.glob("frame_*.png")), [target])
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), previous)

    def test_single_frame_lease_can_expire_during_upload(self):
        self.request("/workstation?action=pause", "workstation")
        self.worker_request("/claim")
        job = self.submit("expired during upload", end=1)
        grant = self.until(lambda: self.worker_request("/claim"))
        upload = f"/frame/{grant['token']}"
        queue = self.root / "queue"
        folder = queue / job
        old_image = render_image(16, 16, 2)
        with self.assertRaises(HTTPError) as wrong_worker:
            self.worker_request(upload, old_image, identity="different-worker")
        self.assertEqual(wrong_worker.exception.code, 410)

        with self.partial_upload(upload, old_image, folder) as (connection, rest):
            with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
                status = db.execute("SELECT state, worker FROM frame_grants").fetchone()
                self.assertEqual(status, ("Leased", "publication-worker"))
                db.execute("UPDATE frame_grants SET expires = 0 WHERE attempt_id = ?", (grant["token"],))
            connection.send(rest)
            with connection.getresponse() as response:
                self.assertEqual(response.status, 410)
        self.until(lambda: self.job(job)["state"] == "Queued")
        self.assertFalse(list(folder.glob("frame_*.png")))
        replacement = self.until(lambda: self.worker_request("/claim"))
        self.assertNotEqual(replacement["token"], grant["token"])
        expected = render_image(16, 16, 1)
        self.worker_request(f"/frame/{replacement['token']}", expected)
        self.until(lambda: self.job(job)["state"] == "Complete")
        with self.assertRaises(HTTPError) as stale:
            self.worker_request(upload, old_image)
        self.assertEqual(stale.exception.code, 410)
        self.assertEqual([frame.read_bytes() for frame in folder.glob("frame_*.png")], [expected])

    def start_bars_batch(self, *, fault=None, remote_only=False, bootstrap=None):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars",
                                QUEUETIE_DATA=str(self.root / "batch-queue"))
        self.blender = sys.executable
        self.manager = self.start_manager({"BATCH_FAULT": fault} if fault else None,
                                          INTERRUPT_BATCH_TRANSPORT if fault else bootstrap)
        self.request("/render-settings", "settings", value=4)
        if remote_only:
            self.request("/workstation?action=pause", "workstation")

    def submit_bars(self, end, output=None, *, step=1):
        project = self.root / "bars.json"
        project.write_text('{"width": 16, "height": 16}', encoding="utf-8")
        command = [sys.executable, PROJECT / "submit.py", project, "--manager", self.base, "--end", str(end), "--step", str(step)]
        if output is not None:
            command.extend(("--output", output))
        return subprocess.check_output(command, env=self.environment, text=True, timeout=5).strip()

    def test_full_render_publishes_samples_before_remaining_frames(self):
        self.start_bars_batch()
        queue = Path(self.environment["QUEUETIE_DATA"])
        for total, first_frames in ((10, [1, 2, 3, 4]), (11, [1, 4, 8, 11])):
            with self.subTest(total=total):
                job = self.submit_bars(total)
                self.until(lambda: self.job(job)["state"] == "Complete")
                with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
                    order = [row[0] for row in db.execute(
                        "SELECT frame FROM frame_measurements WHERE job_id = ? ORDER BY rowid", (job,))]
                self.assertEqual(order[:4], first_frames)
                self.assertEqual(sorted(order), list(range(1, total + 1)))
                self.assertEqual(len(self.job(job)["frames"]), total)

    def test_worker_resumes_missing_samples_after_manager_restart(self):
        self.start_bars_batch(remote_only=True)
        self.request("/render-settings", "settings", value="smart")
        self.worker_request("/claim", batch=True)
        job = self.submit_bars(11)
        grant = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(grant["frames"], [1, 4, 8, 11])

        def send(task, frame, seconds=2):
            return self.worker_request(f"/frame/{task['token']}/{frame}",
                                       render_image(16, 16, frame), batch=True, seconds=seconds)

        send(grant, 1)
        first = Path(self.environment["QUEUETIE_DATA"]) / job / "frame_0001.png"
        self.until(first.is_file)
        before = first.read_bytes(), first.stat().st_mtime_ns
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        with self.assertRaises(HTTPError) as stale:
            send(grant, 4)
        self.assertEqual(stale.exception.code, 410)
        stale.exception.close()
        resumed = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(resumed["frames"], [4, 8, 11])
        for frame in resumed["frames"]:
            send(resumed, frame)
        production = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(production["frames"], [2, 3, 5, 6, 7, 9, 10])
        initial = self.job(job)["estimated_render_ended_at"]
        forecast = self.request("/queue-forecast")
        self.assertGreater(forecast["remaining_seconds"], 0)
        self.assertEqual(forecast["remaining_seconds"], forecast["combined_seconds"])
        self.assertEqual(forecast["unknown_count"], 0)
        for frame in production["frames"][:3]:
            send(production, frame, seconds=30)
        self.until(lambda: self.job(job).get("estimated_render_ended_at", 0) > initial)
        self.until(lambda: (self.request("/queue-forecast")["remaining_seconds"] or 0)
                   > forecast["remaining_seconds"])
        for frame in production["frames"][3:]:
            send(production, frame)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertNotIn("estimated_render_ended_at", self.job(job))
        self.until(lambda: self.request("/queue-forecast")["remaining_seconds"] is None)
        self.assertEqual((first.read_bytes(), first.stat().st_mtime_ns), before)

    def test_requeue_keeps_or_replaces_existing_frames_and_reports_collisions(self):
        self.start_bars_batch()
        output = self.root / "image-####.png"
        target = self.root / "image-0001.png"
        blocked = self.root / "image-0002.png"
        blocked.write_bytes(b"fixture collision")
        job = self.submit_bars(3, output)
        self.until(lambda: self.job(job)["state"] == "Failed")
        notifications = self.request("/notifications")["events"]
        messages = [event for event in notifications if event["job_id"] == job]
        self.assertEqual(len([event for event in messages
                              if "Existing output blocked render" in event["message"]]), 1)
        self.assertEqual(blocked.read_bytes(), b"fixture collision")
        first = target.read_bytes(), target.stat().st_mtime_ns
        blocked.unlink()

        kept = self.request("/requeue", "requeue", id=job, start=1, end=3, output_policy="keep")["id"]
        self.until(lambda: self.job(kept)["state"] == "Complete")
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), first)
        third = self.root / "image-0003.png"
        outside = third.read_bytes(), third.stat().st_mtime_ns
        blocked.write_bytes(b"overwrite this")
        replaced = self.request("/requeue", "requeue", id=kept, start=2, end=2, output_policy="overwrite")["id"]
        self.until(lambda: self.job(replaced)["state"] == "Complete")
        self.assertEqual(blocked.read_bytes(), render_image(16, 16, 2))
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), first)
        self.assertEqual((third.read_bytes(), third.stat().st_mtime_ns), outside)

    def test_overwrite_recovers_before_and_after_atomic_replace(self):
        self.start_bars_batch()
        output = self.root / "image-####.png"
        target = self.root / "image-0001.png"
        job = self.submit_bars(1, output)
        self.until(lambda: self.job(job)["state"] == "Complete")
        expected = target.read_bytes()
        bootstrap = """
import os
from pathlib import Path
import queuetie

replace = Path.replace
phase = os.environ["OVERWRITE_CRASH_PHASE"]

def crash_around_replace(path, target):
    replacing = path.name.startswith(".queuetie-")
    if replacing and phase == "before":
        os._exit(79)
    result = replace(path, target)
    if replacing and phase == "after":
        os._exit(79)
    return result

Path.replace = crash_around_replace
queuetie.main()
"""
        for phase in ("before", "after"):
            with self.subTest(phase=phase):
                self.stop_process(self.manager)
                target.write_bytes(b"previous output")
                self.manager = self.start_manager({"OVERWRITE_CRASH_PHASE": phase}, bootstrap)
                replacement = self.request("/requeue", "requeue", id=job, start=1, end=1,
                                           output_policy="overwrite")["id"]
                self.assertEqual(self.manager.wait(timeout=10), 79)
                self.assertEqual(target.read_bytes(), expected if phase == "after" else b"previous output")
                stamp = target.stat().st_mtime_ns
                self.manager = self.start_manager()
                self.until(lambda: self.job(replacement)["state"] == "Complete")
                self.assertEqual(target.read_bytes(), expected)
                if phase == "after":
                    self.assertEqual(target.stat().st_mtime_ns, stamp)
                self.assertEqual(list(target.parent.glob(".queuetie-*")), [])
                job = replacement

    def test_batch_restart_recovers_received_frame_before_dispatch(self):
        self.start_bars_batch(fault="received", remote_only=True)
        self.worker_request("/claim", batch=True)
        job = self.submit_bars(3)
        grant = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(grant["frames"], [1, 2, 3])
        queue = Path(self.environment["QUEUETIE_DATA"])
        folder = queue / job
        first = folder / "frame_0001.png"
        sample = lambda frame: render_image(16, 16, frame)
        self.worker_request(f"/frame/{grant['token']}/1", sample(1), batch=True)
        self.until(first.is_file)
        before = first.read_bytes(), first.stat().st_mtime_ns
        with self.assertRaises((ConnectionError, OSError)):
            self.worker_request(f"/frame/{grant['token']}/2", sample(2), batch=True)
        self.assertEqual(self.manager.wait(timeout=5), 79)
        self.assertFalse((folder / "frame_0002.png").exists())

        self.manager = self.start_manager()
        second = folder / "frame_0002.png"
        self.until(second.is_file)
        self.assertEqual(second.read_bytes(), sample(2))
        self.assertEqual((first.read_bytes(), first.stat().st_mtime_ns), before)
        with self.assertRaises(HTTPError) as stale:
            self.worker_request(f"/frame/{grant['token']}/3", sample(2), batch=True)
        self.assertEqual(stale.exception.code, 410)
        replacement = self.until(lambda: self.worker_request("/claim", identity="replacement", batch=True))
        self.assertEqual(replacement["frames"], [3])
        self.worker_request(f"/frame/{replacement['token']}/3", sample(3), identity="replacement", batch=True)
        self.until(lambda: self.job(job)["state"] == "Complete")
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
            self.assertEqual(db.execute("SELECT COUNT(DISTINCT task_id) FROM attempts").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM frame_measurements").fetchone()[0], 3)
        self.assertEqual([path.read_bytes() for path in sorted(folder.glob("frame_*.png"))],
                         [sample(frame) for frame in (1, 2, 3)])

    def test_render_settings_update_preserves_active_frame_and_regroups_remaining_frames(self):
        self.start_bars_batch(remote_only=True)
        self.worker_request("/claim", batch=True)
        project = json.dumps({"width": 16, "height": 16}).encode()
        url = self.base + "/jobs?" + urlencode(dict(renderer="colorbars", name="Settings", start=1,
                                                  end=6, priority=1, batch_size=3))
        with urlopen(Request(url, data=project, headers={"Content-Type": "application/octet-stream"}), timeout=5) as reply:
            job = json.load(reply)["id"]
        grant = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(grant["frames"], [1, 2, 3])
        self.assertEqual(self.job(job)["priority"], 1)
        self.request("/queue-action", "queue", id=job, action="batch", value=2)
        self.request("/queue-action", "queue", id=job, action="priority", value=-1)
        self.assertEqual((self.job(job)["batch_size"], self.job(job)["priority"]), (2, -1))
        folder = Path(self.environment["QUEUETIE_DATA"]) / job

        def publish(task, frame):
            self.worker_request(f"/frame/{task['token']}/{frame}", render_image(16, 16, frame), batch=True)
            self.until((folder / f"frame_{frame:04d}.png").is_file)

        publish(grant, 1)
        first = folder / "frame_0001.png"
        before = first.read_bytes(), first.stat().st_mtime_ns
        partial = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(partial["frames"], [2])
        publish(partial, 2)
        replacement = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(replacement["frames"], [3, 4])
        with self.assertRaises(HTTPError) as stale:
            self.worker_request(f"/frame/{grant['token']}/1", render_image(16, 16, 6), batch=True)
        self.assertEqual(stale.exception.code, 410)
        for frame in replacement["frames"]:
            publish(replacement, frame)
        last = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(last["frames"], [5, 6])
        for frame in last["frames"]:
            publish(last, frame)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual((first.read_bytes(), first.stat().st_mtime_ns), before)

    def test_pinned_batch_expiry_respects_target_and_stops_on_renderer_error(self):
        self.start_bars_batch(remote_only=True)
        job = self.submit_bars(3)
        self.request("/queue-action", "queue", id=job, action="pause")
        self.worker_request("/claim", batch=True)
        self.request("/queue-action", "queue", id=job, action="assign", value="publication-worker")
        self.request("/queue-action", "queue", id=job, action="resume")
        grant = self.until(lambda: self.worker_request("/claim", batch=True))
        queue = Path(self.environment["QUEUETIE_DATA"])
        first = queue / job / "frame_0001.png"
        sample = render_image(16, 16, 1)
        self.worker_request(f"/frame/{grant['token']}/1", sample, batch=True)
        self.until(first.is_file)
        previous = first.read_bytes(), first.stat().st_mtime_ns
        self.worker_request(f"/frame/{grant['token']}/1", render_image(16, 16, 3), batch=True)
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
            db.execute("UPDATE frame_grants SET expires = 0 WHERE attempt_id = ? AND state = 'Leased'",
                       (grant["token"],))
        with self.assertRaises(HTTPError) as expired:
            self.worker_request(f"/frame/{grant['token']}/2", sample, batch=True)
        self.assertEqual(expired.exception.code, 410)
        self.until(lambda: self.job(job)["state"] == "Queued")
        self.assertIsNone(self.worker_request("/claim", identity="unassigned", batch=True))
        replacement = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(replacement["frames"], [2, 3])
        self.assertNotEqual(replacement["token"], grant["token"])
        self.worker_request(f"/failed/{replacement['token']}", b"", batch=True)
        self.until(lambda: self.job(job)["state"] == "Failed")
        self.assertIn("renderer error", self.job(job)["error"])
        self.assertEqual((first.read_bytes(), first.stat().st_mtime_ns), previous)
        self.assertIsNone(self.worker_request("/claim", batch=True))
        self.assertEqual(len(self.request("/attempts", id=job)), 2)

    def test_batch_delivery_retries_existing_verified_frame(self):
        self.start_bars_batch()
        destination = self.root / "delivery"
        destination.write_text("Unavailable path", encoding="utf-8")
        job = self.submit_bars(2, destination / "frame-####.png")
        self.until(lambda: (entry if (entry := self.job(job))["state"] == "Queued"
                                    and "could not be delivered" in entry["error"] else None))
        queue = Path(self.environment["QUEUETIE_DATA"])
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
            attempt = db.execute("SELECT attempt_id FROM frame_grants WHERE frame = 1 AND state = 'Received'").fetchone()[0]
        self.assertTrue((queue / job / f"work-{attempt}" / "frame_0001.png").is_file())
        destination.unlink()
        destination.mkdir()
        self.until(lambda: self.job(job)["state"] == "Complete")
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
            self.assertEqual(db.execute("SELECT attempt_id FROM frame_grants WHERE frame = 1").fetchone(), (attempt,))
            self.assertEqual(db.execute("SELECT COUNT(DISTINCT task_id) FROM attempts").fetchone()[0], 1)
        self.assertEqual([image.read_bytes() for image in sorted(destination.glob("*.png"))],
                         [render_image(16, 16, frame) for frame in (1, 2)])

    def test_batch_worker_resends_after_lost_ack(self):
        self.start_bars_batch(fault="ack", remote_only=True)
        self.process("lan.py", self.worker_url, "--renderer-executable", sys.executable,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.request("/workers")["lan_online"])
        job = self.submit_bars(3)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.log.seek(0)
        messages = self.log.read()
        self.assertIn("Test dropped the first batch frame acknowledgment", messages)
        self.assertIn("Test observed the duplicate batch frame upload", messages)
        self.assertEqual(len(self.request("/attempts", id=job)), 1)
        self.assertEqual(self.request("/job-progress", id=job)["completed"], 3)

    def test_batch_drain_reassign_and_cancel_preserve_published_frames(self):
        self.start_bars_batch(remote_only=True)
        self.worker_request("/claim", batch=True)
        job = self.submit_bars(3)
        grant = self.until(lambda: self.worker_request("/claim", batch=True))
        self.request("/worker-settings", "worker", id="publication-worker", pool="", drain=1)
        sample = render_image(16, 16, 1)
        self.worker_request(f"/frame/{grant['token']}/1", sample, batch=True)
        first = Path(self.environment["QUEUETIE_DATA"]) / job / "frame_0001.png"
        self.until(first.is_file)
        previous = first.read_bytes(), first.stat().st_mtime_ns
        self.worker_request("/claim", identity="replacement", batch=True)
        self.request("/queue-action", "queue", id=job, action="assign_after", value="replacement")
        self.until(lambda: self.job(job)["worker_target"] == "replacement")
        self.assertIsNone(self.worker_request("/claim", batch=True))
        with self.assertRaises(HTTPError) as superseded:
            self.worker_request(f"/frame/{grant['token']}/2", sample, batch=True)
        self.assertEqual(superseded.exception.code, 410)
        replacement = self.until(lambda: self.worker_request("/claim", identity="replacement", batch=True))
        self.assertEqual(replacement["frames"], [2, 3])
        self.request("/stop", "stop", id=job, state="Aborted")
        with self.assertRaises(HTTPError) as canceled:
            self.worker_request(f"/frame/{replacement['token']}/2", sample, identity="replacement", batch=True)
        self.assertEqual(canceled.exception.code, 410)
        self.assertEqual(self.job(job)["state"], "Aborted")
        self.assertEqual(list(first.parent.glob("frame_*.png")), [first])
        self.assertEqual((first.read_bytes(), first.stat().st_mtime_ns), previous)

    def test_legacy_queues_upgrade_and_restore_without_rerendering_published_frames(self):
        self.stop_process(self.manager)
        image = self.fixture_png()
        scene = b"disposable legacy Blender snapshot"
        complete, paused, interrupted = "1" * 32, "2" * 32, "3" * 32
        states = {complete: "Complete", paused: "Paused", interrupted: "Rendering"}
        for version in ("0.2.0", "0.2.6"):
            with self.subTest(version=version):
                queue = self.root / f"queue-{version}"
                backup = self.root / f"backup-{version}"
                restored = self.root / f"restored-{version}"
                external = self.root / f"delivered-{version}.png"
                external.write_bytes(image)
                key = secrets.token_urlsafe(32)
                queue.mkdir()
                (queue / "worker-key").write_text(key, encoding="utf-8")
                with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
                    db.executescript((FIXTURES / f"queue-{version}.sql").read_text())
                    db.executemany(
                        "INSERT INTO jobs (id, name, start, end, state, error, priority) VALUES (?, ?, 1, ?, ?, '', 1)",
                        [(job, state, 1 if job == complete else 2, state) for job, state in states.items()],
                    )
                    if version == "0.2.6":
                        db.execute("INSERT INTO render_settings VALUES (1, 3, '[]', 'blender', 0)")
                        db.execute("INSERT INTO attempts VALUES ('previous', ?, '[2]', 'Manager', 'Running', 1)",
                                   (interrupted,))
                markers = {}
                for job in states:
                    folder = queue / job
                    folder.mkdir()
                    (folder / "scene.blend").write_bytes(scene)
                    if job == complete:
                        (folder / "output.json").write_text(json.dumps(str(external)), encoding="utf-8")
                    if job == complete and version == "0.2.6":
                        marker = folder / "frame_0001.output"
                        marker.write_text(str(external), encoding="utf-8")
                    else:
                        marker = folder / "frame_0001.png"
                        marker.write_bytes(image)
                    markers[marker.relative_to(queue)] = (marker.read_bytes(), marker.stat().st_mtime_ns)
                output_before = external.read_bytes(), external.stat().st_mtime_ns
                shutil.copytree(queue, backup)
                backup_db = (backup / "queue.sqlite").read_bytes()
                expected_batch = 3 if version == "0.2.6" else 1

                self.environment["QUEUETIE_DATA"] = str(queue)
                for _ in range(2):
                    self.manager = self.start_manager()
                    self.until(lambda: self.job(interrupted)["state"] == "Complete")
                    self.assertEqual(self.job(interrupted)["frames"], ["frame_0001.png", "frame_0002.png"])
                    self.assertEqual(self.job(paused)["state"], "Paused")
                    self.assertEqual(self.job(complete)["state"], "Complete")
                    self.assertEqual(self.job(complete)["output_path"], str(external))
                    self.assertEqual(self.job(paused)["priority"], 1)
                    settings = self.request("/render-settings")
                    self.assertEqual(settings["batch_size"], expected_batch)
                    self.assertFalse(settings["super_smart"])
                    self.assertFalse(self.job(paused)["super_smart"])
                    if version == "0.2.6":
                        attempts = self.request("/attempts", id=interrupted)
                        self.assertTrue(any(row["state"] == "Interrupted" and row["started"] == 1 for row in attempts))
                    self.stop_process(self.manager)
                for path, before in markers.items():
                    marker = queue / path
                    self.assertEqual((marker.read_bytes(), marker.stat().st_mtime_ns), before)

                shutil.copytree(backup, restored)
                self.environment["QUEUETIE_DATA"] = str(restored)
                self.manager = self.start_manager()
                self.until(lambda: self.job(interrupted)["state"] == "Complete")
                self.request("/workstation?action=pause", "workstation")
                worker = self.process("lan.py", self.worker_url, "--blender", self.blender,
                                      extra_env={"QUEUETIE_WORKER_KEY": key})
                self.until(lambda: self.request("/workers")["lan_online"])
                self.request("/queue-action", "queue", id=paused, action="resume")
                self.until(lambda: self.job(paused)["state"] == "Complete")
                self.assertEqual(self.job(paused)["frames"], ["frame_0001.png", "frame_0002.png"])
                self.assertIn("rendered by LAN worker", (restored / paused / "render.log").read_text())
                with urlopen(f"{self.base}/files/{complete}/frame_0001.png", timeout=5) as response:
                    self.assertEqual(response.read(), image)
                self.assertEqual(self.request("/render-settings")["batch_size"], expected_batch)
                self.stop_process(worker)
                self.stop_process(self.manager)
                for path, before in markers.items():
                    marker = restored / path
                    self.assertEqual((marker.read_bytes(), marker.stat().st_mtime_ns), before)
                    self.assertEqual((marker.parent / "scene.blend").read_bytes(), scene)
                self.assertEqual((external.read_bytes(), external.stat().st_mtime_ns), output_before)
                self.assertEqual((backup / "queue.sqlite").read_bytes(), backup_db)
                with closing(sqlite3.connect(backup / "queue.sqlite")) as db:
                    self.assertEqual(dict(db.execute("SELECT id, state FROM jobs")), states)

    def test_legacy_worker_waits_for_device_update_before_test_to_full_promotion(self):
        image = self.fixture_png()
        self.request("/workstation?action=pause", "workstation")
        # Older workers omit renderer, formats, version and batch metadata.
        headers = {"Authorization": f"Bearer {self.key}"}

        def claim():
            with urlopen(Request(self.worker_url + "/claim", headers=headers), timeout=5) as response:
                return json.load(response) if response.status == 200 else None

        self.assertIsNone(claim())
        job = self.request("/jobs", "submit", name="Preview", start=1, end=4, mode="test")["id"]
        self.until(lambda: "Update the Blender worker" in self.job(job)["error"])
        self.assertIsNone(claim())
        headers["X-Queuetie-Metadata"] = json.dumps({"device_policy": True})
        for frame in (1, 2, 4):
            task = self.until(claim)
            self.assertEqual((task["frame"], task["format"], task["mode"]), (frame, "PNG", "test"))
            self.assertNotIn("frames", task)
            with urlopen(Request(self.worker_url + "/scene/" + task["token"], headers=headers), timeout=5) as response:
                self.assertEqual(response.read(), b"disposable test scene")
            with urlopen(Request(self.worker_url + "/frame/" + task["token"], headers=headers, data=image),
                         timeout=5) as response:
                self.assertEqual(response.status, 204)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(self.job(job)["frames"], ["frame_0001.png", "frame_0002.png", "frame_0004.png"])
        promoted = self.request("/requeue", "requeue", id=job, start=1, end=4, mode="full")["id"]
        folder = self.root / "queue"
        self.assertNotEqual(job, promoted)
        self.assertEqual(self.job(promoted)["source_job_id"], job)
        self.assertEqual(self.job(promoted)["mode"], "full")
        self.assertEqual((folder / promoted / "scene.blend").read_bytes(), (folder / job / "scene.blend").read_bytes())
        self.request("/queue-action", "queue", id=promoted, action="assign", value="local")
        self.request("/workstation?action=resume", "workstation")
        self.until(lambda: self.job(promoted)["state"] == "Complete")
        self.assertEqual(self.job(promoted)["frames"], [f"frame_{frame:04d}.png" for frame in range(1, 5)])
        self.assertEqual(self.job(job)["state"], "Complete")

    def test_device_wait_restart_override_and_recovery(self):
        # The synthetic executable reports the same device outcome as the adapter.
        binary = Path(self.blender)
        binary.write_text(binary.read_text().replace("time.sleep(0.65)", """
report = path.parent / "cycles-device.txt"
force = any("QUEUETIE_FORCE = 'CPU'" in arg for arg in args)
if not force and not (pathlib.Path(__file__).parent / "online").exists():
    report.write_text("AUTO:NONE:failed")
    sys.exit(1)
report.write_text("AUTO:CPU:selected" if force else "AUTO:OPTIX:selected")
time.sleep(.65)
"""))
        job = self.submit("Device outage", end=3)
        waiting = lambda: self.job(job)["error"] == "Waiting for GPU"
        self.until(waiting)
        self.assertEqual(self.job(job)["retry_count"], 0)
        self.assertIn("Manager", self.request("/workers")["local_worker"]["device_issue"])
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        self.until(waiting)
        self.request("/queue-action", "queue", id=job, action="override-device", value="CPU")
        self.until(lambda: self.job(job)["frames"])
        self.assertEqual(self.job(job)["device_selected"], "Manager · CPU (selected)")
        frame = self.root / "queue" / job / "frame_0001.png"
        before = frame.read_bytes(), frame.stat().st_mtime_ns
        (self.root / "online").touch()
        with sqlite3.connect(self.root / "queue" / "queue.sqlite") as db:
            db.execute("UPDATE device_issues SET recheck=0 WHERE job_id=?", (job,))
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(self.job(job)["device_override"], "")
        self.assertEqual(self.job(job)["device_selected"], "Manager · OPTIX (selected)")
        self.assertEqual(before, (frame.read_bytes(), frame.stat().st_mtime_ns))

    def test_mismatched_device_upload_never_reaches_publication(self):
        self.request("/workstation?action=pause", "workstation")
        self.worker_request("/claim")
        job = self.submit("Mixed device", end=1)
        task = self.until(lambda: self.worker_request("/claim"))
        headers = {"Authorization": f"Bearer {self.key}", "X-Queuetie-Worker": "publication-worker",
                   "X-Queuetie-Cycles": "GPU:CPU:verified"}
        with self.assertRaises(HTTPError) as rejected:
            urlopen(Request(self.worker_url + "/frame/" + task["token"], data=self.fixture_png(), headers=headers),
                    timeout=5)
        self.assertEqual(rejected.exception.code, 409)
        rejected.exception.close()
        self.until(lambda: self.job(job)["error"] == "Waiting for GPU")
        self.assertFalse(self.job(job)["frames"])
        self.assertIn("Frame rejected", self.job(job)["device_issues"][0])
        self.request("/queue-action", "queue", id=job, action="retry-device")
        retry = self.until(lambda: self.worker_request("/claim"))
        self.assertTrue(retry["refresh_device"])
        self.assertNotEqual(retry["token"], task["token"])

    def test_remote_device_failure_releases_work_to_another_worker(self):
        self.request("/workstation?action=pause", "workstation")
        self.worker_request("/claim")
        job = self.submit("Device failover", end=1)
        task = self.until(lambda: self.worker_request("/claim"))
        headers = {"Authorization": f"Bearer {self.key}", "X-Queuetie-Worker": "publication-worker",
                   "X-Queuetie-Cycles": "GPU:OPTIX:failed"}
        with urlopen(Request(self.worker_url + "/failed/" + task["token"], data=b"", headers=headers), timeout=5):
            pass
        self.until(lambda: self.job(job)["error"] == "Waiting for GPU")
        self.assertIsNone(self.worker_request("/claim"))
        replacement = self.until(lambda: self.worker_request("/claim", identity="second"))
        self.assertEqual(replacement["device_override"], "")
        self.worker_request("/frame/" + replacement["token"], self.fixture_png(), identity="second")
        self.until(lambda: self.job(job)["state"] == "Complete")

    def test_controlled_renderer_failure_retries_only_the_missing_frame(self):
        self.stop_process(self.manager)
        self.manager = self.start_manager({"QUEUETIE_TEST_FAIL_FRAME": "2"})
        job = self.submit("Controlled failure", end=2)
        self.until(lambda: self.job(job)["state"] == "Failed")
        self.assertEqual(self.job(job)["frames"], ["frame_0001.png"])
        folder = self.root / "queue" / job
        self.assertIn("Controlled renderer failure on frame 2", (folder / "render.log").read_text())
        frame = folder / "frame_0001.png"
        before = frame.read_bytes(), frame.stat().st_mtime_ns
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        self.request("/queue-action", "queue", id=job, action="resume")
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(self.job(job)["frames"], ["frame_0001.png", "frame_0002.png"])
        self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), before)

    def test_colorbars_module_submits_renders_and_delivers_without_blender(self):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars",
                                QUEUETIE_DATA=str(self.root / "colorbars-queue"))
        self.blender = sys.executable
        self.manager = self.start_manager()
        self.process("lan.py", self.worker_url, "--renderer-executable", sys.executable,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.request("/workers")["lan_online"])
        self.assertEqual(self.request("/workers")["renderer_id"], "colorbars")
        self.request("/render-settings", "settings", value=4)
        project = self.root / "bars.json"
        project.write_text('{"width": 64, "height": 36}', encoding="utf-8")
        destination = self.root / "delivery" / "bars-####.png"
        result = subprocess.run([sys.executable, PROJECT / "submit.py", project, "--manager", self.base,
                                 "--end", "8", "--output", destination],
                                env=self.environment, check=True, text=True, capture_output=True, timeout=8)
        job = result.stdout.strip()
        terminal = self.until(lambda: (entry if (entry := self.job(job))["state"] in ("Complete", "Failed") else None))
        folder = self.root / "colorbars-queue" / job
        self.assertEqual(terminal["state"], "Complete", (terminal, (folder / "render.log").read_text()))
        self.assertTrue((folder / "scene.json").is_file())
        self.assertIn("rendered by LAN worker", (folder / "render.log").read_text())
        self.assertEqual(len(self.job(job)["frames"]), 8)
        first = (destination.parent / "bars-0001.png").read_bytes()
        last = (destination.parent / "bars-0008.png").read_bytes()
        second = (destination.parent / "bars-0002.png").read_bytes()
        self.assertEqual(first[:8], b"\x89PNG\r\n\x1a\n")
        self.assertNotEqual(first, second)
        self.assertEqual(first, last)
        self.assertFalse(list(folder.glob("frame_*.png")))
        with urlopen(self.base + f"/files/{job}/frame_0001.png", timeout=5) as response:
            self.assertEqual(response.read(), first)

    def test_distributed_job_keeps_fixed_task_sizes_on_manager_and_worker(self):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars",
                                QUEUETIE_DATA=str(self.root / "fixed-tasks"))
        self.blender = sys.executable
        self.manager = self.start_manager()
        self.process("lan.py", self.worker_url, "--renderer-executable", sys.executable,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.request("/workers")["lan_online"])
        self.request("/render-settings", "settings", value=20)
        scene = self.root / "fixed.json"
        scene.write_text('{"width": 16, "height": 16}', encoding="utf-8")
        submitted = subprocess.run([sys.executable, PROJECT / "submit.py", scene, "--manager", self.base,
                                    "--start", "0", "--end", "42"], env=self.environment,
                                   check=True, text=True, capture_output=True, timeout=8)
        job = submitted.stdout.strip()
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=22)
        progress = self.request("/job-progress", id=job)
        self.assertEqual(len(progress["machines"]), 2)
        self.assertEqual(sum(task["completed"] for task in progress["tasks"]), 43)
        attempts = self.request("/attempts", id=job)
        packages = [json.loads(row["frames"]) for row in attempts]
        self.assertEqual(sorted(frame for frames in packages for frame in frames), list(range(43)))
        self.assertTrue(all(1 <= len(frames) <= 20 for frames in packages))
        with closing(sqlite3.connect(self.root / "fixed-tasks" / "queue.sqlite")) as db:
            order = [row[0] for row in db.execute(
                "SELECT frame FROM frame_measurements WHERE job_id = ? ORDER BY rowid", (job,))]
            self.assertCountEqual(order[:4], [0, 14, 28, 42])
            tasks = dict(db.execute("SELECT id, frames FROM render_tasks WHERE job_id = ?", (job,)))
            self.assertCountEqual([json.loads(frames) for frames in tasks.values()], packages)
            for attempt, task_id in db.execute("SELECT frames, task_id FROM attempts WHERE job_id = ?", (job,)):
                self.assertLessEqual(set(json.loads(attempt)), set(json.loads(tasks[task_id])))

    def test_batch_resume_keeps_durable_task_and_renders_only_missing_frames(self):
        self.stop_process(self.manager)
        queue = self.root / "legacy-batch"
        job = "4" * 32
        folder = queue / job
        folder.mkdir(parents=True)
        (folder / "scene.json").write_text('{"width": 16, "height": 16}', encoding="utf-8")
        existing = folder / "frame_0001.png"
        existing.write_bytes(self.fixture_png())
        before = existing.read_bytes(), existing.stat().st_mtime_ns
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
            db.executescript((FIXTURES / "queue-0.2.6.sql").read_text(encoding="utf-8"))
            db.execute("INSERT INTO render_settings VALUES (1, 2, '[]', 'colorbars', 0)")
            db.execute("""INSERT INTO jobs (id, name, start, end, state, batch_size)
                          VALUES (?, 'Resume batch', 1, 2, 'Rendering', 2)""", (job,))
            db.execute("INSERT INTO attempts VALUES ('previous', ?, '[1, 2]', 'Manager', 'Running', 1)", (job,))
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars", QUEUETIE_DATA=str(queue))
        self.blender = sys.executable
        self.manager = self.start_manager()
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(self.job(job)["frames"], ["frame_0001.png", "frame_0002.png"])
        self.assertEqual((existing.read_bytes(), existing.stat().st_mtime_ns), before)
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        self.assertEqual(self.job(job)["state"], "Complete")
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
            task_id, frames = db.execute("SELECT id, frames FROM render_tasks WHERE job_id = ?", (job,)).fetchone()
            self.assertEqual(json.loads(frames), [1, 2])
            self.assertEqual(list(db.execute("SELECT frames, state, task_id FROM attempts ORDER BY started")),
                             [("[1, 2]", "Interrupted", task_id), ("[2]", "Published", task_id)])
        with self.assertRaises(HTTPError) as caught:
            self.request("/queue-action", "queue", id=job, action="accept")
        with caught.exception as response:
            self.assertEqual(response.code, 409)
            self.assertIn("has no recorded checksum", json.load(response)["error"])
        self.assertEqual(self.job(job)["state"], "Complete")
        self.assertTrue(self.request("/delete-job", "delete", id=job)["ok"])
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM render_tasks").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_super_smart_alternating_wave_and_assignment_forecasts(self):
        self.start_bars_batch(remote_only=True)
        self.request("/render-settings", "settings", value=-1, super_smart=1)
        speeds = {"a": 2, "b": 1}

        def claim(worker):
            return self.worker_request("/claim", identity=worker, batch=True)

        def publish(worker, task, frame):
            self.worker_request(f"/frame/{task['token']}/{frame}", render_image(16, 16, frame),
                                identity=worker, batch=True, seconds=(3 if frame % 2 else 1) / speeds[worker])

        for worker in speeds:
            self.assertIsNone(claim(worker))
        job = self.submit_bars(411)
        samples = {worker: self.until(lambda: claim(worker)) for worker in speeds}
        seen = set()
        for worker, task in samples.items():
            for frame in task["frames"]:
                self.assertNotIn(frame, seen)
                publish(worker, task, frame)
                seen.add(frame)
        self.assertEqual(len(seen), 9)
        tasks = {worker: self.until(lambda: claim(worker)) for worker in speeds}
        self.assertGreater(len(tasks["a"]["frames"]), len(tasks["b"]["frames"]))
        remaining = [frame for task in tasks.values() for frame in task["frames"]]
        self.assertEqual(sorted(remaining), sorted(set(range(1, 412)) - seen))
        analysis = self.request("/job-progress", id=job, analysis=1)["analysis"]
        self.assertEqual(analysis["pattern"], "alternating")
        for worker, task in tasks.items():
            frame = task["frames"][0]
            forecast = analysis["frames"][frame - 1]["forecast"]
            self.assertEqual(forecast, (3 if frame % 2 else 1) / speeds[worker])
            publish(worker, task, frame)
            updated = self.until(lambda: (row := self.request("/job-progress", id=job, analysis=1)
                                         ["analysis"]["frames"][frame - 1])["seconds"] and row)
            self.assertEqual(updated["forecast"], forecast)
            self.assertEqual(updated["seconds"], forecast)
        self.request("/queue-action", "queue", id=job, action="pause")

    def test_super_smart_settings_inherit_once_and_allow_explicit_false(self):
        self.request("/update-drain", "update-drain", action="drain")
        self.request("/render-settings", "settings", value="smart", super_smart=1)
        settings = self.request("/render-settings")
        self.assertTrue(settings["capabilities"]["super_smart"])
        inherited = self.submit("Inherited", end=120)
        override = self.request("/jobs", "submit", name="Explicit", start=1, end=120,
                                batch_size="smart", super_smart=0)["id"]
        self.assertTrue(self.job(inherited)["super_smart"])
        self.assertFalse(self.job(override)["super_smart"])
        self.request("/render-settings", "settings", value=8, super_smart=0)
        self.assertTrue(self.job(inherited)["super_smart"])
        self.request("/queue-action", "queue", id=inherited, action="batch", value=8)
        self.assertTrue(self.job(inherited)["super_smart"])
        self.request("/queue-action", "queue", id=inherited, action="batch", value=-1, super_smart=0)
        self.assertFalse(self.job(inherited)["super_smart"])
        self.assertEqual(self.job(inherited)["batch_size"], -1)
        with self.assertRaises(HTTPError) as rejected:
            self.request("/queue-action", "queue", id=inherited, action="batch", value=5, super_smart="")
        self.assertEqual(rejected.exception.code, 400)
        rejected.exception.close()
        self.assertEqual(self.job(inherited)["batch_size"], -1)

    def test_smart_tasks_assign_all_frames_to_one_worker_and_weight_multiple_workers(self):
        self.stop_process(self.manager)
        queue = self.root / "smart-tasks"
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars", QUEUETIE_DATA=str(queue))
        self.blender = sys.executable
        self.manager = self.start_manager()
        self.assertEqual(self.request("/render-settings", "settings", value="smart")["batch_size"], -1)
        solo = self.submit_bars(10)
        self.until(lambda: self.job(solo)["state"] == "Complete")
        self.assertEqual([task["total"] for task in self.request("/job-progress", id=solo)["tasks"]], [10])
        self.process("lan.py", self.worker_url, "--renderer-executable", sys.executable,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        worker = self.until(lambda: next(iter(self.request("/workers")["workers"]), None))
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
            db.execute("UPDATE frame_measurements SET seconds = 1 WHERE job_id = ?", (solo,))
            db.execute("INSERT INTO frame_measurements VALUES (?, ?, ?, ?, ?, ?)",
                       (solo, 11, worker["name"], worker["version"], worker["device"], 3))
        distributed = self.submit_bars(10)
        self.until(lambda: self.job(distributed)["state"] == "Complete", timeout=22)
        progress = self.request("/job-progress", id=distributed)
        self.assertEqual([(task["start"], task["end"], task["completed"]) for task in progress["tasks"]],
                         [(1, 7, 7), (8, 10, 3)])
        self.assertEqual({row["worker"]: row["completed"] for row in progress["machines"]},
                         {"Manager": 7, worker["name"]: 3})

    def test_super_smart_adds_manager_freed_by_another_job(self):
        self.start_bars_batch(bootstrap="""
import time
import queuetie as q
original = q.process_local_task
def gate(job, *args):
    marker = q.ROOT / "manager-busy"
    if not marker.exists():
        marker.touch()
        deadline = time.monotonic() + 15
        while not (q.ROOT / "release-manager").exists() and time.monotonic() < deadline:
            time.sleep(.025)
    return original(job, *args)
q.process_local_task = gate
q.main()
""")
        queue = Path(self.environment["QUEUETIE_DATA"])
        first = self.submit_bars(1)
        self.until((queue / "manager-busy").exists)
        self.request("/render-settings", "settings", value="smart", super_smart=1)
        claim = lambda: self.worker_request("/claim", batch=True)
        claim()
        second = self.submit_bars(60)
        samples = self.until(claim)
        self.assertEqual(samples["scene"], second)
        for frame in samples["frames"]:
            self.worker_request(f"/frame/{samples['token']}/{frame}",
                                render_image(16, 16, frame), batch=True, seconds=2)
        task = self.until(claim)
        self.assertEqual(task["scene"], second)
        self.assertGreater(len(task["frames"]), 10)
        token = task["token"]
        for frame in task["frames"][:3]:
            self.worker_request(f"/frame/{token}/{frame}", render_image(16, 16, frame), batch=True, seconds=2)
        (queue / "release-manager").touch()
        self.until(lambda: self.job(first)["state"] == "Complete")
        self.until(lambda: self.job(second)["rebalancing"])
        boundary = task["frames"][3]
        self.worker_request(f"/frame/{token}/{boundary}", render_image(16, 16, boundary), batch=True, seconds=2)
        replacement = self.until(claim)
        self.assertNotEqual(replacement["token"], token)
        with self.assertRaises(HTTPError) as stale:
            self.worker_request(f"/frame/{token}/{boundary + 1}", render_image(16, 16, 0), batch=True)
        self.assertEqual(stale.exception.code, 410)
        for frame in replacement["frames"]:
            self.worker_request(f"/frame/{replacement['token']}/{frame}",
                                render_image(16, 16, frame), batch=True, seconds=2)
        self.until(lambda: self.job(second)["state"] == "Complete")
        self.assertTrue(any(attempt["executor"] == "Manager" for attempt in self.request("/attempts", id=second)))
        for frame in range(1, 61):
            self.assertEqual((queue / second / f"frame_{frame:04d}.png").read_bytes(),
                             render_image(16, 16, frame))

    def test_local_unlimited_shares_with_late_worker_after_smart_resize(self):
        self.stop_process(self.manager)
        queue = self.root / "local-resize"
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars", QUEUETIE_DATA=str(queue))
        self.blender = sys.executable
        # Hold the first local progress report until the worker has checked in.
        self.manager = self.start_manager(bootstrap="""
import queuetie
read = queuetie.read_progress
def gated(folder, frame):
    import time
    for _ in range(500):
        if (queuetie.ROOT / "release").exists():
            break
        time.sleep(.02)
    return read(folder, frame)
queuetie.read_progress = gated
queuetie.main()
""")
        self.request("/render-settings", "settings", value=0)
        job = self.submit_bars(9)
        self.until(lambda: self.request("/attempts", id=job))
        self.worker_request("/claim", batch=True)
        self.request("/queue-action", "queue", id=job, action="batch", value="smart")
        (queue / "release").touch()
        grant = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(grant["frames"], [6, 7, 8, 9])
        for frame in grant["frames"]:
            self.worker_request(f"/frame/{grant['token']}/{frame}", render_image(16, 16, frame), batch=True)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(len(self.job(job)["frames"]), 9)

    def test_overlap_skips_shared_destination_and_recovers_both_jobs(self):
        self.start_bars_batch(remote_only=True)
        for identity in ("slow", "fast"):
            self.worker_request("/claim", identity=identity, batch=True)

        def claim(identity):
            return self.until(lambda: self.worker_request("/claim", identity=identity, batch=True))

        destination = self.root / "shared" / "frame-####.png"
        first = self.submit_bars(1, destination)
        slow = claim("slow")
        self.assertEqual(slow["scene"], first)
        blocked = self.submit_bars(1, destination)
        second = self.submit_bars(1)
        fast = claim("fast")
        self.assertEqual(fast["scene"], second)
        self.assertEqual(self.job(blocked)["state"], "Queued")
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        for old, identity in ((slow, "slow"), (fast, "fast")):
            with self.assertRaises(HTTPError) as stale:
                self.worker_request(f"/frame/{old['token']}/1", render_image(16, 16, 1),
                                    identity=identity, batch=True)
            self.assertEqual(stale.exception.code, 410)
        self.assertEqual(self.job(first)["state"], "Queued")
        self.assertEqual(self.job(second)["state"], "Queued")

    def test_free_worker_starts_next_job_while_last_batch_is_busy(self):
        self.start_bars_batch(remote_only=True)
        for identity in ("slow", "fast"):
            self.worker_request("/claim", identity=identity, batch=True)

        def claim(identity):
            return self.until(lambda: self.worker_request("/claim", identity=identity, batch=True))

        def finish(task, identity):
            for frame in task["frames"]:
                self.worker_request(f"/frame/{task['token']}/{frame}", render_image(16, 16, frame),
                                    identity=identity, batch=True)

        first = self.submit_bars(8)
        slow, fast = claim("slow"), claim("fast")
        second = self.submit_bars(3)
        self.assertEqual(self.job(second)["state"], "Queued")
        finish(fast, "fast")
        next_task = claim("fast")
        self.assertEqual(next_task["scene"], second)
        self.assertEqual(next_task["frames"], [1, 2, 3])
        self.assertEqual(self.job(first)["state"], "Rendering")
        self.request("/update-drain", "update-drain", action="drain")
        finish(next_task, "fast")
        self.until(lambda: self.job(second)["state"] == "Complete")
        self.assertTrue(self.request("/update-drain")["active"])
        finish(slow, "slow")
        self.until(lambda: self.job(first)["state"] == "Complete")
        self.until(lambda: not self.request("/update-drain")["active"])

    def test_late_worker_splits_unlimited_and_large_fixed_tasks(self):
        self.start_bars_batch(remote_only=True)
        self.request("/render-settings", "settings", value=0)
        self.worker_request("/claim", batch=True)
        job = self.submit_bars(9)

        def claim(identity):
            return self.until(lambda: self.worker_request("/claim", identity=identity, batch=True))

        def send(task, frame, identity):
            self.worker_request(f"/frame/{task['token']}/{frame}", render_image(16, 16, frame),
                                identity=identity, batch=True)

        first, late = "publication-worker", "late"
        original = claim(first)
        self.assertEqual(original["frames"], list(range(1, 10)))
        self.worker_request("/claim", identity=late, batch=True)
        send(original, 1, first)
        a, b = claim(first), claim(late)
        self.assertEqual(sorted([len(a["frames"]), len(b["frames"])]), [4, 4])
        path = self.root / "batch-queue" / job / "frame_0001.png"
        before = path.read_bytes(), path.stat().st_mtime_ns
        with self.assertRaises(HTTPError) as stale:
            send(original, 2, first)
        self.assertEqual(stale.exception.code, 410)
        self.request("/queue-action", "queue", id=job, action="batch", value=100)
        send(a, a["frames"][0], first)
        send(b, b["frames"][0], late)
        c, d = claim(first), claim(late)
        self.assertEqual([len(c["frames"]), len(d["frames"])], [3, 3])
        for task, identity in ((c, first), (d, late)):
            for frame in task["frames"]:
                send(task, frame, identity)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)

    def test_smart_to_single_frames_to_unlimited_keeps_both_workers(self):
        self.start_bars_batch(remote_only=True)
        self.request("/render-settings", "settings", value="smart")
        identities = ("left", "right")
        for identity in identities:
            self.worker_request("/claim", identity=identity, batch=True)
        job = self.submit_bars(10)

        def claim(identity):
            return self.until(lambda: self.worker_request("/claim", identity=identity, batch=True))

        for size in (1, 0):
            grants = [claim(identity) for identity in identities]
            self.request("/queue-action", "queue", id=job, action="batch", value=size)
            for identity, task in zip(identities, grants):
                frame = task["frame"]
                suffix = f"/{frame}" if "frames" in task else ""
                self.worker_request(f"/frame/{task['token']}{suffix}", render_image(16, 16, frame),
                                    identity=identity, batch=True)
        grants = [claim(identity) for identity in identities]
        self.assertEqual([len(task["frames"]) for task in grants], [3, 3])
        for identity, task in zip(identities, grants):
            for frame in task["frames"]:
                self.worker_request(f"/frame/{task['token']}/{frame}", render_image(16, 16, frame),
                                    identity=identity, batch=True)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(len(self.job(job)["frames"]), 10)

    def test_smart_batch_replans_missing_frames_after_restart(self):
        self.start_bars_batch(remote_only=True)
        self.request("/render-settings", "settings", value="smart")
        self.worker_request("/claim", batch=True)
        job = self.submit_bars(3)
        original = self.until(lambda: self.worker_request("/claim", batch=True))
        self.assertEqual(original["frames"], [1, 2, 3])
        image = render_image(16, 16, 1)
        self.worker_request(f"/frame/{original['token']}/1", image, batch=True)
        first = Path(self.environment["QUEUETIE_DATA"]) / job / "frame_0001.png"
        self.until(first.is_file)
        before = first.read_bytes(), first.stat().st_mtime_ns
        self.stop_process(self.manager)
        self.manager = self.start_manager()

        with self.assertRaises(HTTPError) as stale:
            self.worker_request(f"/frame/{original['token']}/2", image, batch=True)
        self.assertEqual(stale.exception.code, 410)
        claim = self.until(lambda: self.worker_request("/claim", identity="replacement", batch=True))
        self.assertEqual(claim["frames"], [2, 3])
        for frame in claim["frames"]:
            self.worker_request(f"/frame/{claim['token']}/{frame}", render_image(16, 16, frame),
                                identity="replacement", batch=True)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual((first.read_bytes(), first.stat().st_mtime_ns), before)
        self.assertEqual([path.read_bytes() for path in sorted(first.parent.glob("frame_*.png"))],
                         [render_image(16, 16, frame) for frame in (1, 2, 3)])

    def test_progress_and_delete_preserve_external_outputs(self):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars",
                                QUEUETIE_DATA=str(self.root / "delivery-queue"))
        self.blender = sys.executable
        self.manager = self.start_manager()
        paused = self.request("/workstation?action=pause", "workstation")
        self.assertTrue(paused["paused"])
        destination = self.root / "delivered" / "frame_####.png"
        project = self.root / "bars.json"
        project.write_text('{"width": 64, "height": 36}', encoding="utf-8")
        submitted = subprocess.run([sys.executable, PROJECT / "submit.py", project, "--manager", self.base,
                                    "--start", "0", "--end", "2", "--output", destination],
                                   env=self.environment, check=True, text=True, capture_output=True, timeout=8)
        job = submitted.stdout.strip()
        before = self.request("/job-progress", id=job)
        self.assertEqual(before["waiting"], [0, 1, 2])
        self.assertEqual(before["completed"], 0)
        self.request("/workstation?action=resume", "workstation")
        self.until(lambda: self.job(job)["state"] == "Complete")
        after = self.request("/job-progress", id=job)
        self.assertEqual(after["waiting"], [])
        self.assertEqual(after["machines"][0]["completed"], 3)
        output = destination.parent / "frame_0000.png"
        self.assertTrue(output.is_file())
        self.assertTrue(self.request("/delete-job", "delete", id=job)["ok"])
        self.assertFalse((self.root / "delivery-queue" / job).exists())
        self.assertFalse(self.request("/jobs"))
        self.assertTrue(output.is_file())

    def test_a_legacy_linked_file_flag_does_not_block_worker_rendering(self):
        self.request("/workstation?action=pause", "workstation")
        system = "macos" if sys.platform == "darwin" else "linux"
        job = self.request("/jobs", "submit", name="Linked assets", start=0, end=1,
                           source_file=str(self.root / "source.blend"), source_system=system,
                           local_assets=1, asset_platforms="")["id"]
        metadata = self.root / "queue" / job / "assets.json"
        assets = json.loads(metadata.read_text(encoding="utf-8"))
        self.assertNotIn("local_only", assets)
        # Simulate a queue entry saved by the previous manager.
        assets.update(local_only=True, platforms=[])
        metadata.write_text(json.dumps(assets), encoding="utf-8")

        self.process("lan.py", self.worker_url, "--blender", self.blender,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.job(job)["state"] == "Complete")
        log = (metadata.parent / "render.log").read_text(encoding="utf-8")
        self.assertIn("rendered by LAN worker", log)

    def test_managed_snapshot_range_authorization_restart_and_requeue(self):
        self.request("/workstation?action=pause", "workstation")
        system = platform_name()
        project, dependency, archive = (self.root / name for name in ("source.blend", "texture.png", "snapshot.zip"))
        project.write_bytes(b"saved snapshot")
        dependency.write_bytes(b"the originally uploaded pixels")
        build_bundle(archive, project, [str(dependency)], "managed", lambda path: dependency_key(path, system))
        params = urlencode(dict(name="snapshot", start=1, end=2, source_file=str(project), source_system=system))
        submission = Request(self.base + "/asset-jobs?" + params, data=archive.read_bytes(),
                             headers={"Content-Type": "application/octet-stream"})
        with urlopen(submission, timeout=5) as response:
            identifier = json.load(response)["id"]
        job = self.root / "queue" / identifier
        scene = job / "scene.blend"
        manifest = json.loads((job / "assets.json").read_text())["manifest"]
        digest = manifest["dependencies"][0]["sha256"]
        expected = dependency.read_bytes()
        dependency.unlink()
        self.request("/queue-action", "queue", id=identifier, action="batch", value=1)
        metadata = dict(platform=system, protocol=2, renderer="blender", device_policy=True, shared_assets=True, adapter_api=3,
                        formats=["PNG"], batch=True, verified_assets=True, version="5.2.3")
        headers = {"Authorization": f"Bearer {self.key}", "X-Queuetie-Worker": "snapshot-worker",
                   "X-Queuetie-Metadata": json.dumps(metadata)}

        def claim():
            with urlopen(Request(self.worker_url + "/claim", headers=headers), timeout=5) as response:
                return json.load(response) if response.status == 200 else None

        self.assertIsNone(self.worker_request("/claim"))
        task = self.until(claim)
        path = self.worker_url + "/blob/" + task["token"] + "/" + digest
        with urlopen(Request(path, headers={**headers, "Range": "bytes=4-"}), timeout=5) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(response.headers["Content-Range"], f"bytes 4-{len(expected) - 1}/{len(expected)}")
            self.assertEqual(response.read(), expected[4:])
        with self.assertRaises(HTTPError) as wrong_worker:
            urlopen(Request(path, headers={**headers, "X-Queuetie-Worker": "another-worker"}), timeout=5)
        self.assertEqual(wrong_worker.exception.code, 410)
        wrong_worker.exception.close()
        with self.assertRaises(HTTPError) as unknown_digest:
            urlopen(Request(path.rsplit("/", 1)[0] + "/" + "f" * 64, headers=headers), timeout=5)
        self.assertEqual(unknown_digest.exception.code, 404)
        unknown_digest.exception.close()

        self.stop_process(self.manager)
        incoming = self.root / "queue" / ".asset-incoming"
        incoming.mkdir(exist_ok=True)
        (incoming / "incomplete.zip").touch()
        orphan = self.root / "queue" / ("a" * 32)
        orphan.mkdir()
        (orphan / ".snapshot").touch()
        self.manager = self.start_manager()
        self.assertFalse(orphan.exists())
        self.assertFalse(incoming.exists())
        self.assertEqual(scene.read_bytes(), b"saved snapshot")
        with self.assertRaises(HTTPError) as interrupted:
            urlopen(Request(self.worker_url + "/blob/" + task["token"] + "/" + digest,
                            headers={**headers, "Authorization": f"Bearer {self.key}"}), timeout=5)
        self.assertEqual(interrupted.exception.code, 410)
        interrupted.exception.close()
        replacement = self.request("/requeue", "requeue", id=identifier, start=1, end=2)["id"]
        replacement_job = self.root / "queue" / replacement
        self.assertTrue((replacement_job / "asset-files" / digest).samefile(job / "asset-files" / digest))
        self.request("/delete-job", "delete", id=identifier)
        self.assertEqual((replacement_job / "asset-files" / digest).read_bytes(), expected)
        self.process("lan.py", self.worker_url, "--blender", self.blender,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.job(replacement)["state"] == "Complete")
        self.assertEqual(self.job(replacement)["frames"], ["frame_0001.png", "frame_0002.png"])
        self.assertIn("rendered by LAN worker", (replacement_job / "render.log").read_text())

    def test_stopped_queue_copy_preserves_hardlinks_and_existing_destination(self):
        identifier = self.submit("Back up", end=1)
        self.until(lambda: self.job(identifier)["state"] == "Complete")
        queue = self.root / "queue"
        destination = self.root / "restored"
        command = [sys.executable, PROJECT / "queuetie.py", "--copy-queue-to", destination]

        def copy():
            return subprocess.run(command, env=self.environment, capture_output=True, text=True, timeout=10)

        busy = copy()
        self.assertNotEqual(busy.returncode, 0)
        self.assertIn("already in use", busy.stderr)
        self.assertFalse(destination.exists())
        self.stop_process(self.manager)
        from queuetie import manager_lock

        updates = queue / ".desktop-updates"
        with manager_lock(updates):
            supervisor_busy = copy()
            self.assertNotEqual(supervisor_busy.returncode, 0)
            self.assertIn("already in use", supervisor_busy.stderr)
            self.assertFalse(destination.exists())
        store = queue / ".assets"
        store.mkdir()
        (store / "test-blob").write_bytes(b"fixture")
        os.link(store / "test-blob", queue / identifier / "asset-pin")
        result = copy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((destination / ".desktop-updates" / "manager.lock").exists())
        self.assertTrue((destination / ".assets" / "test-blob").samefile(destination / identifier / "asset-pin"))
        self.assertFalse((destination / ".assets" / "test-blob").samefile(store / "test-blob"))
        self.assertNotEqual(copy().returncode, 0)
        self.environment["QUEUETIE_DATA"] = str(destination)
        self.manager = self.start_manager()
        self.assertEqual(self.job(identifier)["state"], "Complete")

    def test_update_drain_finishes_active_job_and_holds_next_job(self):
        first = self.submit("Active", end=4)
        self.until(lambda: self.job(first)["state"] == "Rendering")
        self.assertEqual(self.request("/update-drain", "update-drain", action="drain"),
                         {"draining": True, "active": True})
        second = self.submit("Waiting", end=1)
        self.until(lambda: not self.request("/update-drain")["active"])
        self.assertEqual(self.job(first)["state"], "Complete")
        self.assertEqual(self.job(second)["state"], "Queued")
        saved = self.root / "queue" / first / "frame_0001.png"
        original = saved.read_bytes()
        self.request("/update-drain", "update-drain", action="resume")
        self.until(lambda: self.job(second)["state"] == "Complete")
        self.assertEqual(saved.read_bytes(), original)

    def test_multiple_workers_and_unique_frames(self):
        for _ in range(2):
            self.process("lan.py", self.worker_url, "--blender", self.blender,
                         extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: len(self.request("/workers")["workers"]) == 2)
        job = self.submit("distributed", start=0, end=8, step=2)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(self.job(job)["frames"], [f"frame_{frame:04d}.png" for frame in range(0, 9, 2)])
        log = (self.root / "queue" / job / "render.log").read_text()
        self.assertGreaterEqual(log.count("rendered by LAN worker"), 2)
        self.assertIn("local Cycles device request", log)

    def test_disconnected_worker_falls_back_to_manager(self):
        class WorkerClient:
            def claim(client):
                request = Request(self.worker_url + "/claim", headers={
                    "Authorization": "Bearer " + self.key, "X-Queuetie-Metadata": json.dumps({"device_policy": True})})
                with urlopen(request, timeout=5) as response:
                    return json.load(response) if response.status == 200 else None

        worker = WorkerClient()
        self.assertIsNone(worker.claim())
        job = self.submit("recover", end=2)
        assignment = self.until(worker.claim)
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=28)
        self.assertEqual(len(self.job(job)["frames"]), 2)
        late_result = Request(self.worker_url + "/frame/" + assignment["token"], data=b"late",
                              headers={"Authorization": "Bearer " + self.key})
        with self.assertRaises(HTTPError) as rejected:
            urlopen(late_result, timeout=5)
        self.assertEqual(rejected.exception.code, 410)
        rejected.exception.close()

    def test_reassign_preserves_published_frames(self):
        for _ in range(2):
            self.process("lan.py", self.worker_url, "--blender", self.blender,
                         extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: len(self.request("/workers")["workers"]) == 2)
        worker = self.request("/workers")["workers"][0]["id"]
        job = self.submit("reassign", end=10)
        before = self.until(lambda: self.job(job)["frames"])
        self.request("/queue-action", "queue", id=job, action="assign", value=worker)
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=25)
        result = self.job(job)
        self.assertEqual(result["worker_target"], worker)
        self.assertTrue(set(before).issubset(result["frames"]))
        self.assertEqual(len(result["frames"]), 10)

    def test_roles_and_revocable_worker_pairing(self):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_GATEWAY_KEY="test-gateway-secret-32-characters",
                                QUEUETIE_STRICT_PAIRING="1")
        self.gateway_headers = {"X-Queuetie-Gateway": self.environment["QUEUETIE_GATEWAY_KEY"],
                                "X-Queuetie-User": "test-operator", "X-Queuetie-Role": "admin"}
        self.manager = self.start_manager()
        worker_headers = {"Authorization": "Bearer " + self.key, "X-Queuetie-Worker": "test-worker"}
        with urlopen(Request(self.worker_url + "/claim", headers=worker_headers), timeout=5) as response:
            self.assertEqual(response.status, 204)
        self.gateway_headers["X-Queuetie-Role"] = "viewer"
        self.assertEqual(self.request("/workers")["role"], "viewer")
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/stop", "stop", id="fixture", state="Finished")
        self.assertEqual(forbidden.exception.code, 403)
        forbidden.exception.close()
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/scratch", "scratch", days=1, clean=1)
        self.assertEqual(forbidden.exception.code, 403)
        forbidden.exception.close()
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/storage-usage", refresh=1)
        self.assertEqual(forbidden.exception.code, 403)
        forbidden.exception.close()
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/render-analytics", period="all")
        with forbidden.exception as response:
            self.assertEqual(response.code, 403)
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/job-archive", operation="0" * 32)
        with forbidden.exception as response:
            self.assertEqual(response.code, 403)
        self.gateway_headers["X-Queuetie-Role"] = "artist"
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/job-archive", "archive", ids="0" * 32)
        with forbidden.exception as response:
            self.assertEqual(response.code, 403)
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/pair-worker", "pair")
        self.assertEqual(forbidden.exception.code, 403)
        forbidden.exception.close()
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/update-drain", "update-drain", action="drain")
        self.assertEqual(forbidden.exception.code, 403)
        forbidden.exception.close()
        self.gateway_headers["X-Queuetie-Role"] = "admin"
        self.assertEqual(self.request("/revoke-worker", "worker", id="test-worker")["revoked"], 1)
        with self.assertRaises(HTTPError) as revoked:
            urlopen(Request(self.worker_url + "/claim", headers=worker_headers), timeout=5)
        self.assertEqual(revoked.exception.code, 403)
        revoked.exception.close()

    def test_strict_pairing_expiry_restart_and_repair(self):
        self.stop_process(self.manager)
        self.environment["QUEUETIE_STRICT_PAIRING"] = "1"
        self.manager = self.start_manager()

        def claim(token, identity, status):
            headers = {"Authorization": "Bearer " + token, "X-Queuetie-Worker": identity}
            request = Request(self.worker_url + "/claim", headers=headers)
            if status == 204:
                with urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, status)
            else:
                with self.assertRaises(HTTPError) as rejected:
                    urlopen(request, timeout=5)
                self.assertEqual(rejected.exception.code, status)
                rejected.exception.close()

        def expire(token):
            with closing(sqlite3.connect(self.root / "queue" / "queue.sqlite")) as db, db:
                result = db.execute("UPDATE worker_tokens SET expires = 0 WHERE hash = ?",
                                    (hashlib.sha256(token.encode()).hexdigest(),))
                self.assertEqual(result.rowcount, 1)

        def invite():
            return self.request("/pair-worker", "pair")["link"].split("/#", 1)[1]

        expired = self.key
        expire(expired)
        claim(expired, "test-worker", 403)
        paired = invite()
        claim(paired, "test-worker", 204)
        expire(paired)
        claim(paired, "test-worker", 204)
        claim(paired, "other-worker", 403)

        self.request("/worker-settings", "worker", id="test-worker", name="Render fixture", pool="Studio", drain=0)
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        offline, = self.request("/workers")["workers"]
        self.assertEqual((offline["id"], offline["name"], offline["pool"]), ("test-worker", "Render fixture", "Studio"))
        self.assertFalse(offline["online"])
        self.assertFalse(offline["rendering"])
        claim(paired, "test-worker", 204)
        self.assertTrue(self.request("/workers")["workers"][0]["online"])
        self.assertEqual(self.request("/revoke-worker", "worker", id="test-worker")["revoked"], 1)
        self.assertEqual(self.request("/workers")["workers"], [])
        claim(paired, "test-worker", 403)
        replacement = invite()
        claim(replacement, "test-worker", 204)
        claim(paired, "test-worker", 403)

    def test_gateway_producer_prioritizes_without_controlling_jobs_or_workers(self):
        self.stop_process(self.manager)
        self.environment["QUEUETIE_GATEWAY_KEY"] = "disposable-gateway-key-32-characters"
        self.gateway_headers = {"X-Queuetie-Gateway": self.environment["QUEUETIE_GATEWAY_KEY"],
                                "X-Queuetie-User": "test-admin", "X-Queuetie-Role": "admin"}
        self.manager = self.start_manager()
        self.request("/update-drain", "update-drain", action="drain")
        self.process("lan.py", self.worker_url, "--blender", self.blender,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        worker = self.until(lambda: [entry for entry in self.request("/workers")["workers"] if entry["online"]])[0]["id"]
        self.gateway_headers.update({"X-Queuetie-Role": "artist", "X-Queuetie-User": "test-artist"})
        first = self.submit("Earlier job", end=2)
        urgent = self.submit("Urgent delivery", end=4)
        for job in (first, urgent):
            self.request("/queue-action", "queue", id=job, action="assign", value=worker)
        self.gateway_headers.update({"X-Queuetie-Role": "producer", "X-Queuetie-User": "test-producer"})
        self.assertEqual(self.request("/workers")["role"], "producer")
        self.assertTrue(self.request("/queue-action", "queue", id=urgent, action="priority", value=1)["ok"])
        for route, command, values in (
            ("/queue-action", "queue", {"id": urgent, "action": "pause"}),
            ("/delete-job", "delete", {"id": urgent}),
            ("/jobs", "submit", {"name": "Denied", "start": 1, "end": 1}),
            ("/update-drain", "update-drain", {"action": "resume"}),
            ("/pair-worker", "pair", {}),
            ("/manager-restart", "manager-restart", {}),
            ("/worker-command", "worker-command", {"id": worker, "action": "restart"}),
        ):
            with self.subTest(route=route), self.assertRaises(HTTPError) as denied:
                self.request(route, command, **values)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
        self.assertEqual(self.job(urgent)["priority"], 1)
        self.assertEqual(self.job(urgent)["state"], "Queued")
        self.assertTrue(any(event["actor"] == "test-producer" and event["route"] == "/queue-action priority"
                            for event in self.request("/activity", id=urgent)))
        self.gateway_headers.update({"X-Queuetie-Role": "admin", "X-Queuetie-User": "test-admin"})
        self.request("/worker-settings", "worker", id=worker, pool="", drain=1)
        self.request("/update-drain", "update-drain", action="resume")
        self.until(lambda: self.job(urgent)["error"] == "Waiting for a compatible render worker.")
        self.assertEqual(self.job(first)["state"], "Queued")
        self.request("/worker-settings", "worker", id=worker, pool="", drain=0)
        self.until(lambda: self.job(urgent)["state"] == "Rendering")
        self.assertEqual(self.job(first)["state"], "Queued")
        # Six separate renderer launches can exceed the default deadline on hosted macOS.
        self.until(lambda: self.job(first)["state"] == "Complete", timeout=35)
        reference = self.fixture_png()
        for job, count in ((urgent, 4), (first, 2)):
            folder = self.root / "queue" / job
            self.assertIn("rendered by LAN worker", (folder / "render.log").read_text())
            self.assertEqual([frame.read_bytes() for frame in sorted(folder.glob("frame_*.png"))],
                             [reference] * count)

    def test_asset_folder_browser_lists_readable_local_directories(self):
        mount = self.root / "Studio"
        (mount / "Assets").mkdir(parents=True)
        (mount / "scene.blend").write_bytes(b"example")
        data = self.request("/asset-folders", folder=str(mount))
        self.assertEqual(data["folders"], [str(mount / "Assets")])
        self.assertEqual(data["parent"], str(self.root))
        with self.assertRaises(HTTPError) as missing:
            self.request("/asset-folders", folder=str(mount / "Missing"))
        self.assertEqual(missing.exception.code, 400)
        missing.exception.close()

    def test_workstation_migrates_a_legacy_pairing_without_changing_identity(self):
        directory = self.root / "legacy-workstation"
        directory.mkdir()
        identity = "ab" * 16
        link = self.request("/pair-worker", "pair")["link"]
        path = directory / "workstation.json"
        path.write_text(json.dumps({"identity": identity, "link": link, "paused": False, "queue": None}))
        process = self.process("queuetie.py", "--blender", self.blender, "--port", "0",
                               extra_env={"QUEUETIE_DATA": str(directory)})
        base = process.stdout.readline().strip().split()[-1]
        with urlopen(base + "/workstation", timeout=5) as response:
            state = json.load(response)
        self.assertTrue(state["helping"])
        self.assertEqual(state["connections"][0]["id"], state["active"])
        request = Request(base + "/workstation?action=switch", data=b"",
                          headers={"X-Queuetie-Action": "workstation"})
        with urlopen(request, timeout=5):
            pass
        self.until(lambda: not json.loads(path.read_text())["active"])
        saved = json.loads(path.read_text())
        self.assertEqual(saved["identity"], identity)
        self.assertEqual(saved["connections"][state["active"]]["link"], link)
        self.assertEqual(saved["link"], "")

    def test_workstation_switches_saved_queues_after_finishing_render(self):
        def start(directory, *args):
            process = self.process("queuetie.py", "--blender", self.blender, "--port", "0", *args,
                                   extra_env={"QUEUETIE_DATA": str(directory)})
            return process, process.stdout.readline().strip().split()[-1]

        def call(base, path, *, action=None, body=b"", **params):
            url = base + path + ("?" + urlencode(params) if params else "")
            headers = {"X-Queuetie-Action": action} if action else {}
            with urlopen(Request(url, data=body if action else None, headers=headers), timeout=5) as response:
                return json.load(response)

        workstation_dir = self.root / "switching-workstation"
        _, other = start(self.root / "second-host", "--worker-bind", "127.0.0.1", "--worker-port", "0",
                         "--worker-advertised-host", "127.0.0.1")
        workstation, base = start(workstation_dir)

        def configure(operation, body="", **params):
            request = Request(base + "/workstation?" + urlencode({"action": operation, **params}),
                              data=body.encode(), headers={"X-Queuetie-Action": "workstation"})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        invite = self.request("/team/invite", "team", name="Artist", role="artist", render="yes")["link"]
        agency = configure("join-team", invite, name="Agency")["active"]
        self.assertTrue(self.request("/workstation?action=pause", "workstation")["paused"])
        home_link = call(other, "/pair-worker", action="pair")["link"]
        job = self.submit("Finish before switching", end=1)
        self.until(lambda: any(worker["frame"] == 1 for worker in self.request("/workers")["workers"]))
        switching = configure("join", home_link, name="Home NAS")
        home = switching["next"]
        self.assertEqual(switching["active"], agency)
        self.assertTrue(switching["shared_queue"])
        self.assertNotIn("link", switching["connections"][0])
        self.assertNotIn("queue", switching["connections"][0])
        self.until(lambda: call(base, "/workstation")["active"] == home)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertIn("rendered by LAN worker", (self.root / "queue" / job / "render.log").read_text())
        output = self.root / "queue" / job / "frame_0001.png"
        original = output.read_bytes(), output.stat().st_mtime_ns
        self.assertFalse(call(base, "/workstation")["shared_queue"])
        self.assertEqual(call(base, "/jobs"), [])
        for path, action in (("/jobs", None), ("/notifications?action=dismiss&through=1", "notifications")):
            headers = {"X-Queuetie-Queue": agency}
            if action:
                headers["X-Queuetie-Action"] = action
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(base + path, headers=headers, data=b"" if action else None), timeout=5)
            with caught.exception as response:
                self.assertEqual(response.code, 409)
        configure("switch", id=agency)
        self.until(lambda: call(base, "/workstation")["active"] == agency)
        self.assertEqual([entry["id"] for entry in call(base, "/jobs")], [job])

        self.stop_process(workstation)
        _, base = start(workstation_dir)
        state = call(base, "/workstation")
        self.assertEqual(state["active"], agency)
        self.assertEqual({entry["name"]: entry["mode"] for entry in state["connections"]},
                         {"Agency": "team", "Home NAS": "worker"})
        configure("switch", id="")
        self.until(lambda: not call(base, "/workstation")["helping"])
        self.assertEqual(len(call(base, "/workstation")["connections"]), 2)
        self.assertEqual((output.read_bytes(), output.stat().st_mtime_ns), original)

    def test_a_workstation_runs_the_dashboard_and_helps_another_queue(self):
        second = self.process("queuetie.py", "--blender", self.blender, "--port", "0",
                              extra_env={"QUEUETIE_DATA": str(self.root / "other-workstation")})
        workstation = second.stdout.readline().strip().split()[-1]

        def configure(action, body=b""):
            request = Request(f"{workstation}/workstation?action={action}", data=body,
                              headers={"X-Queuetie-Action": "workstation"})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        read_only = self.request("/team/invite", "team", name="Viewer", role="viewer")["link"]
        with self.assertRaises(HTTPError) as requires_worker:
            configure("join-team", read_only.encode())
        with requires_worker.exception as response:
            self.assertEqual(response.code, 409)
            self.assertIn("directly in a browser", json.load(response)["error"])
        base, token = read_only.split("/#", 1)
        browser_join = Request(base + "/team/join", data=b"", headers={"X-Queuetie-Invite": token})
        with urlopen(browser_join, timeout=5) as response:
            self.assertEqual(response.status, 204)
            self.assertIn("Set-Cookie", response.headers)

        link = self.request("/team/invite", "team", name="Artist", role="artist", render="yes")["link"]
        self.assertTrue(configure("join-team", link.encode())["shared_queue"])
        with self.assertRaises(HTTPError) as forbidden:
            urlopen(workstation + "/storage-usage?refresh=1", timeout=5)
        with forbidden.exception as response:
            self.assertEqual(response.code, 403)
        with self.assertRaises(HTTPError) as forbidden:
            urlopen(workstation + "/render-analytics?period=all", timeout=5)
        with forbidden.exception as response:
            self.assertEqual(response.code, 403)
        workers = self.until(lambda: [entry for entry in self.request("/workers")["workers"] if entry["online"]])
        self.assertTrue(workers[0]["batched"])
        self.assertTrue(self.request("/workstation?action=pause", "workstation")["paused"])
        submission = Request(workstation + "/jobs?name=Workstation&start=1&end=1",
                             data=b"disposable test scene", headers={"Content-Type": "application/octet-stream"})
        with urlopen(submission, timeout=5) as response:
            job = json.load(response)["id"]
        self.until(lambda: any(worker["frame"] == 1 for worker in self.request("/workers")["workers"]))
        self.assertTrue(configure("pause")["shared_queue"])
        self.until(lambda: self.job(job)["state"] == "Complete")
        with urlopen(workstation + "/notifications", timeout=5) as response:
            inbox = json.load(response)
        self.assertTrue(inbox["events"])
        newest = inbox["events"][0]["id"]
        for action in ("read_one", "read", "dismiss", "clear"):
            notification_request = Request(
                workstation + f"/notifications?action={action}&through={newest}", data=b"",
                headers={"X-Queuetie-Action": "notifications"})
            with urlopen(notification_request, timeout=5) as response:
                self.assertTrue(json.load(response)["ok"])
        with urlopen(workstation + "/notifications", timeout=5) as response:
            self.assertFalse(json.load(response)["events"])
        self.assertTrue(self.request("/notifications")["events"])
        log = (self.root / "queue" / job / "render.log").read_text()
        self.assertIn("rendered by LAN worker", log)
        frame = self.root / "queue" / job / "frame_0001.png"
        original = frame.read_bytes(), frame.stat().st_mtime_ns
        with urlopen(workstation + "/jobs", timeout=5) as response:
            self.assertEqual([entry["id"] for entry in json.load(response)], [job])
        self.until(lambda: any(worker["online"] and worker["paused"]
                               for worker in self.request("/workers")["workers"]))
        self.assertTrue(configure("pause")["online"])
        queued = self.submit("Waiting for resume", end=1)
        self.until(lambda: self.job(queued)["error"] == "Waiting for a compatible render worker.")
        self.assertEqual(self.job(queued)["state"], "Queued")
        self.assertFalse(self.job(queued)["frames"])
        self.assertFalse(configure("resume")["paused"])
        self.until(lambda: self.job(queued)["state"] == "Complete")
        self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), original)
        worker = workers[0]["id"]
        self.request("/worker-settings", "worker", id=worker, pool="", drain=1)
        held = self.submit("Waiting for administrator", end=1)
        self.until(lambda: self.job(held)["error"] == "Waiting for a compatible render worker.")
        self.assertTrue(any(entry["online"] and entry["draining"]
                            for entry in self.request("/workers")["workers"] if entry["id"] == worker))
        self.request("/worker-settings", "worker", id=worker, pool="", drain=0)
        self.until(lambda: self.job(held)["state"] == "Complete")
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        with urlopen(workstation + "/jobs", timeout=5) as response:
            self.assertEqual({entry["id"] for entry in json.load(response)}, {job, queued, held})
        self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), original)
        self.request("/team/stop", "team")
        with self.assertRaises(HTTPError) as disconnected:
            urlopen(workstation + "/workers", timeout=5)
        self.assertEqual(disconnected.exception.code, 502)
        disconnected.exception.close()
        # A local success would falsely certify the disconnected team's mappings.
        check = Request(workstation + "/asset-check", data=json.dumps(
            {"platform": platform_name(), "paths": []}).encode(),
            headers={"Content-Type": "application/json", "X-Queuetie-Action": "asset-check"})
        with self.assertRaises(HTTPError) as unavailable:
            urlopen(check, timeout=5)
        self.assertEqual(unavailable.exception.code, 502)
        unavailable.exception.close()
        with urlopen(workstation + "/health", timeout=5) as response:
            self.assertTrue(json.load(response)["ready"])
        self.assertFalse(configure("leave")["helping"])
        self.assertTrue(configure("pause")["paused"])
        self.assertFalse(configure("resume")["paused"])

    def test_team_invites_apply_roles_to_the_same_queue(self):
        def join(role):
            invite = self.request("/team/invite", "team", name=role, role=role)["link"]
            base, token = invite.split("/#", 1)
            request = Request(base + "/team/join", data=b"", headers={"X-Queuetie-Invite": token})
            with urlopen(request, timeout=5) as response:
                cookie = response.headers["Set-Cookie"].split(";", 1)[0]
            with self.assertRaises(HTTPError) as reused:
                urlopen(request, timeout=5)
            self.assertEqual(reused.exception.code, 403)
            reused.exception.close()
            return base, cookie

        def remote(base, cookie, route, action=None):
            headers = {"Cookie": cookie}
            if action:
                headers["X-Queuetie-Action"] = action
            request = Request(base + route, headers=headers, data=b"" if action else None)
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        viewer, viewer_cookie = join("viewer")
        artist, artist_cookie = join("artist")
        producer, producer_cookie = join("producer")
        job = self.submit("Team test", end=30)
        self.assertIn(job, {entry["id"] for entry in remote(viewer, viewer_cookie, "/jobs")})
        self.assertEqual(remote(artist, artist_cookie, "/workers")["role"], "artist")
        route = f"/queue-action?id={job}&action=priority&value=1"
        with self.assertRaises(HTTPError) as denied:
            remote(viewer, viewer_cookie, route, "queue")
        self.assertEqual(denied.exception.code, 403)
        denied.exception.close()
        self.assertTrue(remote(artist, artist_cookie, route, "queue")["ok"])
        self.assertEqual(self.job(job)["priority"], 1)
        self.assertEqual(remote(producer, producer_cookie, "/workers")["role"], "producer")
        self.assertTrue(remote(producer, producer_cookie, route.replace("value=1", "value=-1"), "queue")["ok"])
        self.assertEqual(self.job(job)["priority"], -1)
        self.request("/team/stop", "team")

    def test_team_dashboard_members_survive_restart_and_can_be_revoked_individually(self):
        def invite(name, role):
            base, token = self.request("/team/invite", "team", name=name, role=role)["link"].split("/#", 1)
            login = Request(base + "/team/join", data=b"", headers={"X-Queuetie-Invite": token})
            with urlopen(login, timeout=5) as response:
                cookie = response.headers["Set-Cookie"]
                self.assertIn("Max-Age=31536000", cookie)
                return base, cookie.split(";", 1)[0]

        def access(base, cookie, path="/workers"):
            return urlopen(Request(base + path, headers={"Cookie": cookie}), timeout=5)

        base, artist = invite("Fixture artist", "artist")
        other_base, producer = invite("Fixture producer", "producer")
        self.assertEqual(base, other_base)
        unused = self.request("/team/invite", "team", name="Unused", role="viewer")["link"].split("/#", 1)[1]
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        for cookie, role in ((artist, "artist"), (producer, "producer")):
            with access(base, cookie) as response:
                self.assertEqual(json.load(response)["role"], role)
            with access(base, cookie, "/") as response:
                self.assertIn("Max-Age=31536000", response.headers["Set-Cookie"])
        with self.assertRaises(HTTPError) as discarded:
            urlopen(Request(base + "/team/join", data=b"", headers={"X-Queuetie-Invite": unused}), timeout=5)
        self.assertEqual(discarded.exception.code, 403)
        discarded.exception.close()
        with closing(sqlite3.connect(self.root / "queue" / "queue.sqlite")) as db:
            hashes = {row[0] for row in db.execute("SELECT credential_hash FROM team_members")}
        self.assertEqual(hashes, {hashlib.sha256(cookie.split("=", 1)[1].encode()).hexdigest()
                                  for cookie in (artist, producer)})
        member = next(item for item in self.request("/team/members") if item["role"] == "artist")
        self.assertEqual(self.request("/team/revoke", "team", id=member["id"])["revoked"], 1)
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        with self.assertRaises(HTTPError) as revoked:
            access(base, artist)
        self.assertEqual(revoked.exception.code, 403)
        revoked.exception.close()
        with access(base, producer) as response:
            self.assertEqual(json.load(response)["role"], "producer")
        self.request("/team/stop", "team")
        self.assertEqual(self.request("/team/members"), [])

    def test_storage_scan_runs_in_background_while_manager_dispatches(self):
        self.stop_process(self.manager)
        resume = self.root / "resume-scan"
        self.manager = self.start_manager(bootstrap=f"""
import runpy
from pathlib import Path
from time import monotonic, sleep
import queue_storage

scan = queue_storage.scan_storage
resume = Path({str(resume)!r})

def delayed_scan(*args):
    deadline = monotonic() + 15
    while not resume.exists() and monotonic() < deadline:
        sleep(.05)
    return scan(*args)

queue_storage.scan_storage = delayed_scan
runpy.run_path("queuetie.py", run_name="__main__")
""")
        try:
            self.assertTrue(self.request("/storage-usage", refresh=1)["running"])
            job = self.submit("render during scan", end=1)
            self.until(lambda: self.job(job)["state"] == "Complete")
            self.assertTrue(self.request("/storage-usage")["running"])
        finally:
            resume.touch()
        self.until(lambda: not self.request("/storage-usage")["running"])
        self.assertFalse(self.request("/storage-usage")["failed"])

    def test_manager_restart_and_scratch_retention(self):
        job = self.submit("restart", end=6)
        self.until(lambda: self.job(job)["frames"])
        folder = self.root / "queue" / job
        frame = folder / self.job(job)["frames"][0]
        before = frame.stat().st_mtime_ns
        duplicate = self.process("queuetie.py", "--blender", self.blender, "--port", "0")
        self.assertEqual(duplicate.wait(timeout=5), 1)
        self.manager.kill()
        self.manager.wait()
        self.manager = self.start_manager()
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(frame.stat().st_mtime_ns, before)
        self.assertTrue(any(entry["state"] == "Published" for entry in self.request("/attempts", id=job)))
        work = folder / "work-old"
        work.mkdir()
        scratch = work / "frame_0099.png"
        scratch.write_bytes(b"scratch")
        old = time.time() - 3 * 86400
        os.utime(scratch, (old, old))
        os.utime(work, (old, old))
        self.request("/scratch", "scratch", days=1, clean=0)
        expected = getattr(scratch.stat(), "st_blocks", None)
        expected = 7 if expected is None else expected * 512
        scan = self.request("/storage-usage", refresh=1)
        self.until(lambda: not self.request("/storage-usage")["running"])
        usage = self.request("/storage-usage")["result"]
        self.assertEqual(usage["reclaimable_bytes"], expected, (scan, usage))
        self.assertEqual(usage["total_bytes"], sum(usage["categories"].values()))
        self.assertEqual(scratch.read_bytes(), b"scratch")
        self.assertEqual(frame.stat().st_mtime_ns, before)
        self.assertEqual(self.request("/scratch", "scratch", days=1, clean=1)["bytes"], 7)
        self.assertFalse(scratch.exists())
        self.assertTrue(frame.exists())
        self.assertTrue(self.request("/profiles"))
        self.assertIsNotNone(self.job(job)["recommended_batch"])

    def test_storage_cleanup_preview_protects_outputs_and_pins_and_preserves_schedule(self):
        job = self.submit("cleanup", end=1)
        self.until(lambda: self.job(job)["state"] == "Complete")
        root = self.root / "queue"
        folder = root / job
        delivered = folder / self.job(job)["frames"][0]
        delivered_bytes = delivered.read_bytes()
        work = folder / "work-old"
        work.mkdir()
        disposable = work / "frame_0099.png"
        unknown = work / "notes.txt"
        store = root / ".assets"
        store.mkdir()
        unused = store / ("a" * 64)
        shared = store / ("b" * 64)
        for path in (disposable, unknown, unused, shared):
            path.write_bytes(b"fixture")
        os.link(shared, folder / "asset-pin")
        old = time.time() - 3 * 86400
        for path in (disposable, unknown, unused, shared, work):
            os.utime(path, (old, old))
        self.request("/scratch", "scratch", days=14, asset_days=21)
        preview = self.request("/storage-cleanup", "cleanup", days=1, scope="all")
        self.assertEqual(preview["categories"]["scratch"]["files"], 1)
        self.assertEqual(preview["categories"]["assets"]["files"], 1)
        self.assertEqual(preview["skipped"]["unknown"], 1)
        self.assertEqual(preview["skipped"]["shared_or_unverified"], 1)

        # A published reference added after preview must protect its only copy.
        reference = folder / "frame_0088.output"
        reference.write_text(str(disposable))
        with self.assertRaises(HTTPError) as changed:
            self.request("/storage-cleanup", "cleanup", days=1, scope="all", token=preview["token"])
        with changed.exception as response:
            self.assertEqual(response.code, 409)
        self.assertTrue(disposable.exists())
        self.assertTrue(unused.exists())
        preview = self.request("/storage-cleanup", "cleanup", days=1, scope="all")
        self.assertEqual(preview["skipped"]["output"], 1)
        cleaned = self.request("/storage-cleanup", "cleanup", days=1, scope="all", token=preview["token"])
        self.assertEqual(set(cleaned["categories"]), {"assets"})
        self.assertIsInstance(cleaned["free_change"], int)
        self.assertFalse(unused.exists())
        for path in (disposable, unknown, shared):
            self.assertEqual(path.read_bytes(), b"fixture")
        self.assertEqual(delivered.read_bytes(), delivered_bytes)
        settings = self.request("/render-settings")
        self.assertEqual((settings["scratch_days"], settings["asset_cleanup_days"]), (14, 21))

        # Automatic cleanup on restart uses the saved limits and the same output guard.
        self.request("/scratch", "scratch", days=1, asset_days=0)
        automatic = folder / "work-another-old"
        automatic.mkdir()
        frame = automatic / "frame_0100.png"
        frame.write_bytes(b"expired scratch")
        for path in (frame, automatic):
            os.utime(path, (old, old))
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        self.until(lambda: not frame.exists())
        self.assertTrue(disposable.exists())
        self.assertEqual(delivered.read_bytes(), delivered_bytes)

    def test_interrupted_cleanup_can_resume_without_touching_delivered_frames(self):
        job = self.submit("cleanup interruption", end=1)
        self.until(lambda: self.job(job)["state"] == "Complete")
        root = self.root / "queue"
        delivered = root / job / self.job(job)["frames"][0]
        contents = delivered.read_bytes()
        store = root / ".assets"
        store.mkdir()
        for name in ("a" * 64, "b" * 64):
            blob = store / name
            blob.write_bytes(b"unused")
            old = time.time() - 3 * 86400
            os.utime(blob, (old, old))
        self.stop_process(self.manager)
        self.manager = self.start_manager(bootstrap="""
import os
from pathlib import Path
import runpy

unlink = Path.unlink
def interrupted_unlink(path, *args, **kwargs):
    unlink(path, *args, **kwargs)
    if path.parent.name == ".assets" and path.name == "a" * 64:
        os._exit(79)

Path.unlink = interrupted_unlink
runpy.run_path("queuetie.py", run_name="__main__")
""")
        options = dict(days=1, scope="assets")
        preview = self.request("/storage-cleanup", "cleanup", **options)
        self.assertEqual(preview["categories"]["assets"]["files"], 2)
        with self.assertRaises(OSError):
            self.request("/storage-cleanup", "cleanup", token=preview["token"], **options)
        self.assertEqual(self.manager.wait(timeout=5), 79)
        self.assertEqual(len(list(store.iterdir())), 1)
        self.manager = self.start_manager()
        preview = self.request("/storage-cleanup", "cleanup", **options)
        self.assertEqual(preview["categories"]["assets"]["files"], 1)
        self.request("/storage-cleanup", "cleanup", token=preview["token"], **options)
        self.assertFalse(list(store.iterdir()))
        self.assertFalse(self.request("/storage-cleanup", "cleanup", **options)["categories"])
        self.assertEqual(delivered.read_bytes(), contents)

    def test_deferred_reassignment_finishes_current_frame(self):
        worker = self.process("lan.py", self.worker_url, "--blender", self.blender,
                              extra_env={"QUEUETIE_WORKER_KEY": self.key})
        worker_id = self.until(lambda: next((row["id"] for row in self.request("/workers")["workers"]), None))
        self.request("/worker-settings", "worker", id=worker_id, pool="Fast", drain=0)
        job = self.submit("deferred", end=5)
        self.until(lambda: self.job(job)["state"] == "Rendering")
        self.request("/queue-action", "queue", id=job, action="assign_after", value="pool:Fast")
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=20)
        result = self.job(job)
        self.assertEqual(result["worker_target"], "pool:Fast")
        self.assertIsNone(result["next_worker"])
        self.assertEqual(len(result["frames"]), 5)

    def test_paused_frames_and_queue_priority(self):
        current = self.submit("in progress", end=18)
        self.until(lambda: self.job(current)["frames"])
        lower = self.submit("low", end=5)
        higher = self.submit("high", end=5)
        self.request("/queue-action", "queue", id=higher, action="priority", value=1)
        self.request("/queue-action", "queue", id=current, action="pause")
        self.until(lambda: self.job(higher)["state"] == "Rendering")
        self.assertEqual(self.job(lower)["state"], "Queued")
        saved = self.job(current)["frames"]
        self.assertTrue(saved)
        self.request("/stop", "stop", id=higher, state="Aborted")
        self.request("/stop", "stop", id=lower, state="Aborted")
        self.request("/queue-action", "queue", id=current, action="resume")
        self.until(lambda: self.job(current)["state"] == "Rendering")
        self.assertTrue(set(saved).issubset(self.job(current)["frames"]))
        self.request("/stop", "stop", id=current, state="Finished")
        self.assertEqual(self.job(current)["state"], "Finished")


if __name__ == "__main__":
    unittest.main()
