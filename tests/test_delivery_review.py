"""Acceptance and stopped copies use actual delivery locations."""
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError

import test_farm
from queuetie import copy_stopped_queue
from sqlite3 import connect
from contextlib import closing


class DeliveryReview(unittest.TestCase):
    def test_internal_reference_survives_two_moves(self):
        with tempfile.TemporaryDirectory() as root:
            source, backup, restored = (Path(root) / name for name in ("source", "backup", "restored"))
            folder = Path("a" * 32)
            (source / folder).mkdir(parents=True)
            with closing(connect(source / "queue.sqlite")) as db:
                db.execute("CREATE TABLE fixture(id)")
            image = folder / "frame_0001.exr"
            ref = image.with_suffix(".output")
            (source / image).write_bytes(b"fixture")
            (source / ref).write_text(str((source / image).resolve()))
            external = folder / "frame_0002.output"
            original = str(Path(root) / "external.exr")
            (source / external).write_text(original)
            copy_stopped_queue(source, backup)
            source.rename(Path(root) / "original")
            copy_stopped_queue(backup, restored)
            backup.rename(Path(root) / "offline")
            self.assertEqual(Path((restored / ref).read_text()).read_bytes(), b"fixture")
            self.assertEqual((restored / external).read_text(), original)

    def test_missing_frame_cannot_be_accepted(self):
        f = test_farm.FarmTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start_bars_batch()
        target = f.root / "output" / "render-####.png"
        job = f.submit_bars(1, target)
        f.until(lambda: f.job(job)["state"] == "Complete")
        frame = target.parent / "render-0001.png"
        moved = frame.rename(f.root / "offline.png")
        with self.assertRaises(HTTPError) as caught:
            f.request("/queue-action", "queue", id=job, action="accept")
        self.assertEqual(caught.exception.code, 409)
        caught.exception.close()
        self.assertEqual(f.job(job)["state"], "Complete")
        moved.rename(frame)
        f.request("/queue-action", "queue", id=job, action="accept")
        self.assertEqual(f.job(job)["state"], "Finished")
