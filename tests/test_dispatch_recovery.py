"""Storage interruptions must not silently stop dispatch."""
from contextlib import closing
from pathlib import Path
import sqlite3
from urllib.error import HTTPError
import unittest
import test_farm


class DispatchRecovery(unittest.TestCase):
    def setUp(self):
        self.farm = test_farm.FarmTest()
        self.addCleanup(self.farm.doCleanups)
        self.farm.setUp()
        self.farm.start_bars_batch()
        self.queue = Path(self.farm.environment["QUEUETIE_DATA"])

    def health_status(self):
        try:
            return 200 if self.farm.request("/health")["ready"] else 500
        except HTTPError as exc:
            with exc:
                return exc.code

    def test_writer_timeout(self):
        f = self.farm
        with closing(sqlite3.connect(self.queue / "queue.sqlite")) as db:
            db.execute("BEGIN IMMEDIATE")
            f.until(lambda: self.health_status() == 503)
            db.rollback()
        f.until(lambda: self.health_status() == 200)
        job = f.submit_bars(1)
        f.until(lambda: f.job(job)["state"] == "Complete")

    def test_finalization_retries_without_rendering_again(self):
        f = self.farm
        with closing(sqlite3.connect(self.queue / "queue.sqlite")) as db:
            db.execute("""CREATE TRIGGER final_fault BEFORE UPDATE OF state ON jobs
                WHEN NEW.state='Complete' BEGIN SELECT RAISE(ABORT,'fixture final write'); END""")
            job = f.submit_bars(1)
            f.until(lambda: self.health_status() == 503)
            frame = self.queue / job / "frame_0001.png"
            original = frame.read_bytes(), frame.stat().st_mtime_ns
            self.assertTrue(f.request("/update-drain")["active"])
            db.execute("DROP TRIGGER final_fault")
        f.until(lambda: f.job(job)["state"] == "Complete")
        f.until(lambda: self.health_status() == 200)
        self.assertEqual(len(f.request("/attempts", id=job)), 1)
        self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), original)

    def hold_stage(self):
        f = self.farm
        f.stop_process(f.manager)
        f.manager = f.start_manager(bootstrap="""
import queuetie as q, time
original = q.stage_frame_publication
def hold(*args):
    result = original(*args)
    if not (q.ROOT / 'holding').exists():
        (q.ROOT / 'holding').touch()
        until = time.monotonic() + 150
        while not (q.ROOT / 'release').exists() and time.monotonic() < until:
            time.sleep(.05)
    return result
q.stage_frame_publication = hold
q.main()
""")
        self.addCleanup((self.queue / "release").touch)
        job = f.submit_bars(1)
        f.until((self.queue / "holding").exists)
        return job

    def test_pause_fences_staged_output(self):
        f = self.farm
        job = self.hold_stage()
        f.request("/queue-action", "queue", id=job, action="pause")
        (self.queue / "release").touch()
        f.until(lambda: not f.request("/update-drain")["active"])
        self.assertFalse((self.queue / job / "frame_0001.png").exists())
        self.assertFalse(list((self.queue / job).glob(".queuetie-*")))
        f.request("/queue-action", "queue", id=job, action="resume")
        f.until(lambda: f.job(job)["state"] == "Complete")

    def test_renew_during_staging(self):
        import os
        import time
        from render_modules.colorbars import render_image
        f = self.farm
        job = self.hold_stage()
        def claim():
            return f.worker_request("/claim", identity="peer", batch=True)
        self.assertIsNone(claim())
        other = f.submit_bars(1)
        task = f.until(claim)
        self.assertEqual(task["scene"], other)
        deadline = time.monotonic() + float(os.getenv("QUEUETIE_TEST_STALL_SECONDS", "1"))
        while time.monotonic() < deadline:
            f.worker_request("/heartbeat/" + task["token"], identity="peer", batch=True)
            self.assertEqual(self.health_status(), 200)
            time.sleep(min(3, max(0, deadline - time.monotonic())))
        image = render_image(16, 16, 1)
        f.worker_request("/frame/" + task["token"] + "/1", image, identity="peer", batch=True)
        f.until(lambda: f.job(other)["state"] == "Complete")
        self.assertEqual(f.job(job)["state"], "Rendering")
        (self.queue / "release").touch()
        f.until(lambda: f.job(job)["state"] == "Complete")
        for identifier in (job, other):
            self.assertEqual((self.queue / identifier / "frame_0001.png").read_bytes(), image)
