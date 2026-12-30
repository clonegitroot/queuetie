"""Reproduce the December delivery and connection faults on disposable data."""
from contextlib import closing
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import test_farm
import lan
import thumbnails
from render_modules import desktop_components
import test_dispatch_recovery


def presence_recorded(queue):
    with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
        return db.execute("SELECT COUNT(*) FROM notification_workers").fetchone()[0] > 0


class ReliabilityTest(unittest.TestCase):
    def test_drained_startup_defers_inventory_until_resume(self):
        farm = test_farm.FarmTest()
        self.addCleanup(farm.doCleanups)
        farm.setUp()
        farm.request("/scratch", "scratch", days=1, asset_days=0)
        farm.stop_process(farm.manager)
        queue = Path(farm.environment["QUEUETIE_DATA"])
        farm.manager = farm.start_manager(extra_env={"QUEUETIE_START_DRAINED": "1"}, bootstrap="""
import queuetie as q, time
plan = q.cleanup_plan
def slow(*args, **kwargs):
    (q.ROOT / 'inventory-started').touch()
    deadline = time.monotonic() + 15
    while not (q.ROOT / 'inventory-release').exists() and time.monotonic() < deadline:
        time.sleep(.02)
    return plan(*args, **kwargs)
q.cleanup_plan = slow
q.main()
""")
        try:
            self.assertTrue(farm.request("/health")["ready"])
            self.assertFalse((queue / "inventory-started").exists())
            farm.request("/update-drain", "update-drain", action="resume")
            farm.until((queue / "inventory-started").exists)
        finally:
            (queue / "inventory-release").touch()

    def test_submission_and_settings_do_not_wait_for_cleanup_inventory(self):
        farm = test_farm.FarmTest()
        self.addCleanup(farm.doCleanups)
        farm.setUp()
        first = farm.submit("Preserved", end=1)
        farm.until(lambda: farm.job(first)["state"] == "Complete")
        queue = Path(farm.environment["QUEUETIE_DATA"])
        frame = queue / first / "frame_0001.png"
        original = frame.read_bytes(), frame.stat().st_mtime_ns
        farm.request("/scratch", "scratch", days=1, asset_days=0)
        farm.stop_process(farm.manager)
        farm.manager = farm.start_manager(bootstrap="""
import queuetie as q, time
plan = q.cleanup_plan
def slow(*args, **kwargs):
    (q.ROOT / 'inventory-started').touch()
    deadline = time.monotonic() + 20
    while not (q.ROOT / 'inventory-release').exists() and time.monotonic() < deadline:
        time.sleep(.02)
    return plan(*args, **kwargs)
q.cleanup_plan = slow
q.main()
""")
        farm.until((queue / "inventory-started").exists)
        started = time.monotonic()
        self.assertIn("upload_policy", farm.request("/render-settings"))
        self.assertIn("upload_policy", farm.request("/render-settings", summary=1))
        farm.request("/upload-check", "upload-check", bytes=16)
        second = farm.submit("While inventory waits", end=1)
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(farm.job(second)["state"], "Queued")
        (queue / "inventory-release").touch()
        farm.until(lambda: farm.job(second)["state"] == "Complete")
        self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), original)

    def test_worker_dashboard_reads_survive_locked_notification_writer(self):
        farm = test_farm.FarmTest()
        self.addCleanup(farm.doCleanups)
        farm.setUp()
        farm.start_bars_batch()
        farm.worker_request("/claim", batch=True)
        farm.until(lambda: bool(farm.request("/workers")["workers"]))
        queue = Path(farm.environment["QUEUETIE_DATA"])
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db:
            db.execute("BEGIN IMMEDIATE")
            # Keep a write transaction open while concurrent host/client polls
            # load the actual HTTP handler. Previously each poll tried to write
            # notifications, waited five seconds, then dropped the connection.
            started = time.monotonic()
            for _ in range(3):
                workers = farm.request("/workers")["workers"]
                self.assertTrue(workers)
                self.assertIsInstance(farm.request("/notifications")["events"], list)
            self.assertLess(time.monotonic() - started, 2)
            db.rollback()
        farm.until(lambda: farm.request("/health")["ready"])
        farm.until(lambda: presence_recorded(queue))

    def test_writer_stall_preserves_receipt_and_progress(self):
        fixture = test_dispatch_recovery.DispatchRecovery()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        farm = fixture.farm
        job = fixture.hold_stage()
        with closing(sqlite3.connect(fixture.queue / "queue.sqlite")) as db:
            db.execute("BEGIN IMMEDIATE")
            (fixture.queue / "release").touch()
            time.sleep(6.3)
            db.rollback()
        farm.until(lambda: farm.job(job)["state"] == "Complete")
        self.assertEqual(len(farm.request("/attempts", id=job)), 1)
        frame = fixture.queue / job / "frame_0001.png"
        original = frame.read_bytes()
        other = farm.submit_bars(1)
        farm.until(lambda: farm.job(other)["state"] == "Complete")
        self.assertEqual(frame.read_bytes(), original)

    def test_review_rechecks_early_frames_and_can_cancel(self):
        farm = test_farm.FarmTest()
        self.addCleanup(farm.doCleanups)
        farm.setUp()
        farm.start_bars_batch(bootstrap="""
import queuetie as q, time
digest = q.frame_digest
def hold(path):
    if path.name == "output-0002.png":
        (q.ROOT / "checking").touch()
        deadline = time.monotonic() + 10
        while not (q.ROOT / "continue").exists() and time.monotonic() < deadline:
            time.sleep(.02)
    return digest(path)
q.frame_digest = hold
q.main()
""")
        root = Path(farm.environment["QUEUETIE_DATA"])
        job = farm.submit_bars(2, farm.root / "output-####.png")
        farm.until(lambda: farm.job(job)["state"] == "Complete")
        def command(action, **extra):
            return farm.request("/queue-action", "queue", id=job, action=action, **extra)
        def finish(token):
            def result():
                data = command("review-status", operation=token)
                return data if data["state"] != "checking" else None
            return farm.until(result)
        token = command("accept", background=1)["operation"]
        farm.until((root / "checking").exists)
        self.assertEqual(command("accept", background=1)["operation"], token)
        command("cancel-review", operation=token)
        (root / "continue").touch()
        self.assertEqual(finish(token)["state"], "cancelled")
        for marker in ("continue", "checking"):
            (root / marker).unlink()
        token = command("accept", background=1)["operation"]
        farm.until((root / "checking").exists)
        first = farm.root / "output-0001.png"
        original = first.read_bytes()
        first.write_bytes(original + b"changed")
        (root / "continue").touch()
        self.assertIn("Frame 1", finish(token)["error"])
        self.assertEqual(farm.job(job)["state"], "Complete")
        first.write_bytes(original)
        self.assertEqual(finish(command("accept", background=1)["operation"])["state"], "accepted")
        self.assertEqual(farm.job(job)["state"], "Finished")

    def test_shutdown_interrupts_blocked_worker_request(self):
        started = threading.Event()
        release = threading.Event()
        shutdown = lan.WorkerShutdown()

        class SilentManager(BaseHTTPRequestHandler):
            def do_POST(self):
                started.set()
                release.wait(10)

        with ThreadingHTTPServer(("127.0.0.1", 0), SilentManager) as server:
            listener = threading.Thread(target=server.serve_forever)
            listener.start()
            endpoint = lan.worker_endpoint("", shutdown)
            request = lan.Request(f"http://127.0.0.1:{server.server_port}/frame", data=b"fixture")
            errors = []

            def upload():
                try:
                    endpoint(request, timeout=8)
                except (OSError, lan.HTTPException) as exc:
                    errors.append(exc)

            worker = threading.Thread(target=upload)
            worker.start()
            try:
                self.assertTrue(started.wait(3))
                shutdown.set()
                worker.join(1)
                self.assertFalse(worker.is_alive())
                self.assertEqual(len(errors), 1)
            finally:
                release.set()
                server.shutdown()
                listener.join()
                worker.join()

    def test_interrupted_claim_reconnects(self):
        shutdown = threading.Event()
        requests = []
        def contact(request, timeout):
            requests.append(request.full_url)
            if len(requests) == 1:
                raise IncompleteRead(b"partial")
            shutdown.set()
            raise OSError("fixture stopped")
        with patch.object(lan, "resolve_device", return_value="CPU"), patch.object(lan, "worker_endpoint", return_value=contact):
            lan.worker_loop("http://127.0.0.1:1234", "fixture", "renderer", "CPU", shutdown=shutdown)
        self.assertEqual(requests, ["http://127.0.0.1:1234/claim"] * 2)

    def test_warm_preview_does_not_wait_for_cold_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            started, release = threading.Event(), threading.Event()
            class Renderer:
                @staticmethod
                def thumbnail_command(exe, project, source, output, edge):
                    return source, output
            def convert(command, **kwargs):
                source, output = command
                if source.name == "cold.png":
                    started.set()
                    release.wait(5)
                output.write_bytes(b"preview")
            def preview(name):
                return thumbnails.image_bytes(root / name, None, None, Renderer, root / "cache", 320)
            for name in ("warm.png", "cold.png"):
                (root / name).write_bytes(b"fixture")
            with patch.object(thumbnails.subprocess, "run", side_effect=convert) as run:
                preview("warm.png")
                threads = [threading.Thread(target=preview, args=("cold.png",)) for _ in range(2)]
                for thread in threads:
                    thread.start()
                try:
                    self.assertTrue(started.wait(2))
                    start = time.monotonic()
                    self.assertEqual(preview("warm.png"), b"preview")
                    self.assertLess(time.monotonic() - start, 1)
                finally:
                    release.set()
                    for thread in threads:
                        thread.join()
                self.assertEqual(run.call_count, 2)

    def test_only_matching_verified_launcher_is_eligible(self):
        asset = dict(name="launcher", id=7, size=12, state="uploaded", digest="sha256:" + "a" * 64)
        release = dict(tag_name="v" + desktop_components.VERSION, assets=[asset])
        self.assertIs(desktop_components.release_asset(release, "launcher"), asset)
        for change in (dict(tag_name="v0.0.0"), dict(draft=True), dict(assets=[dict(asset, digest="")])):
            with self.assertRaises(ValueError):
                desktop_components.release_asset(release | change, "launcher")
