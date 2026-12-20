"""Requeue preparation must leave unrelated worker leases writable."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import RemoteDisconnected
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from unittest.mock import patch

import queuetie
from render_modules import blender
from render_modules.colorbars import render_image
import test_farm
from test_render_contract import scanline_exr


class RequeueReferences(unittest.TestCase):
    def test_retained_exr_reference_points_to_promoted_folder(self):
        with tempfile.TemporaryDirectory() as root, patch.object(queuetie, "renderer", blender):
            original, stage, final = (Path(root) / name for name in ("source", "stage", "final"))
            original.mkdir()
            stage.mkdir()
            frame = original / "frame_0001.exr"
            frame.write_bytes(scanline_exr())
            frame.with_suffix(".output").write_text(str(frame), encoding="utf-8")
            frame.with_suffix(".sha256").write_text(queuetie.frame_digest(frame), encoding="ascii")
            self.assertEqual(queuetie.retain_requeued_frames(original, stage, final, [1], "OPEN_EXR", True),
                             {"1": None})
            stage.rename(final)
            self.assertIsNone(queuetie.frame_acceptance_issue(final, 1, "OPEN_EXR"))


class RequeueRecovery(unittest.TestCase):
    def setUp(self):
        self.farm = test_farm.FarmTest()
        self.addCleanup(self.farm.doCleanups)
        self.farm.setUp()
        self.farm.start_bars_batch()
        self.queue = Path(self.farm.environment["QUEUETIE_DATA"])

    def requeue(self, job, end):
        query = urlencode(dict(id=job, start=1, end=end, output_policy="keep"))
        request = Request(self.farm.base + "/requeue?" + query, data=b"",
                          headers={"X-Queuetie-Action": "requeue"})
        with urlopen(request, timeout=45) as response:
            return json.load(response)["id"]

    def restart(self, bootstrap=None):
        f = self.farm
        f.stop_process(f.manager)
        f.manager = f.start_manager(bootstrap=bootstrap)

    def test_worker_renews_and_delivers_during_slow_retention(self):
        f = self.farm
        original = f.submit_bars(12)
        f.until(lambda: f.job(original)["state"] == "Complete")
        self.restart("""
import time
import queuetie as q
original = q.frame_digest
def hold(path):
    if not (q.ROOT / 'holding').exists():
        (q.ROOT / 'holding').touch()
        deadline = time.monotonic() + 40
        while not (q.ROOT / 'release').exists() and time.monotonic() < deadline:
            time.sleep(.025)
    return original(path)
q.frame_digest = hold
q.main()
""")
        f.request("/workstation?action=pause", "workstation")
        claim = lambda: f.worker_request("/claim", identity="peer", batch=True)
        claim()
        other = f.submit_bars(1)
        task = f.until(claim)
        self.assertEqual(task["scene"], other)

        def expiry():
            with closing(sqlite3.connect(self.queue / "queue.sqlite")) as db:
                return db.execute("SELECT expires FROM frame_grants WHERE attempt_id=?", (task["token"],)).fetchone()[0]

        expires = expiry()
        with ThreadPoolExecutor(max_workers=1) as executor:
            replacement = executor.submit(self.requeue, original, 12)
            try:
                f.until((self.queue / "holding").exists)
                # Outlast the original lease with repeated renewals during checksum validation.
                while time.time() <= expires + .1:
                    f.worker_request("/heartbeat/" + task["token"], identity="peer", batch=True)
                    time.sleep(2)
                self.assertGreater(expiry(), expires)
                image = render_image(16, 16, 1)
                f.worker_request("/frame/" + task["token"] + "/1", image, identity="peer", batch=True)
                f.until(lambda: f.job(other)["state"] == "Complete")
                self.assertEqual((self.queue / other / "frame_0001.png").read_bytes(), image)
                self.assertFalse(replacement.done())
            finally:
                (self.queue / "release").touch()
            identifier = replacement.result(timeout=10)
        f.request("/workstation?action=resume", "workstation")
        f.until(lambda: f.job(identifier)["state"] == "Complete")
        for frame in range(1, 13):
            filename = f"frame_{frame:04d}.png"
            self.assertEqual((self.queue / identifier / filename).read_bytes(),
                             (self.queue / original / filename).read_bytes())

    def test_restart_discards_uncommitted_requeues_and_rejects_stale_worker(self):
        f = self.farm
        original = f.submit_bars(2)
        f.until(lambda: f.job(original)["state"] == "Complete")
        target = self.queue / original / "frame_0001.png"
        original_bytes, original_mtime = target.read_bytes(), target.stat().st_mtime_ns
        for phase in ("prepare", "promote"):
            with self.subTest(phase=phase):
                self.restart(f"""
import os
from pathlib import Path
import queuetie as q
phase = {phase!r}
prepare = q.Handler.prepare_requeue
rename = Path.rename
def interrupted_preparation(self, *args):
    prepare(self, *args)
    if phase == 'prepare':
        os._exit(79)
def interrupted_promotion(path, target):
    result = rename(path, target)
    if phase == 'promote' and path.parent.name == '.requeue-incoming':
        os._exit(79)
    return result
q.Handler.prepare_requeue = interrupted_preparation
Path.rename = interrupted_promotion
q.main()
""")
                f.request("/workstation?action=pause", "workstation")
                claim = lambda: f.worker_request("/claim", identity="peer", batch=True)
                claim()
                other = f.submit_bars(1)
                task = f.until(claim)
                with self.assertRaises(RemoteDisconnected):
                    self.requeue(original, 2)
                f.manager.wait(timeout=5)
                self.assertEqual(f.manager.returncode, 79)
                f.manager = f.start_manager()
                self.assertEqual(f.job(original)["state"], "Complete")
                self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns),
                                 (original_bytes, original_mtime))
                self.assertFalse(list(self.queue.glob("*/.requeue-pending")))
                self.assertFalse(list((self.queue / ".requeue-incoming").glob("*")))
                self.assertFalse(any(job.get("source_job_id") == original for job in f.request("/jobs")))
                upload = "/frame/" + task["token"] + "/1"
                with self.assertRaises(HTTPError) as rejected:
                    f.worker_request(upload, original_bytes, identity="peer", batch=True)
                self.assertEqual(rejected.exception.code, 410)
                f.request("/workstation?action=resume", "workstation")
                f.until(lambda: f.job(other)["state"] == "Complete")

        replacement = self.requeue(original, 2)
        f.until(lambda: f.job(replacement)["state"] == "Complete")
        self.assertEqual([job["id"] for job in f.request("/jobs") if job.get("source_job_id") == original],
                         [replacement])
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), (original_bytes, original_mtime))
