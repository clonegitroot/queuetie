"""Acceptance and stopped copies use actual delivery locations."""
from pathlib import Path
import errno
import os
import sys
import time
import tempfile
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import test_farm
import queuetie
from queuetie import copy_stopped_queue, frame_acceptance_issue, frame_digest
from render_modules import blender, colorbars
from test_render_contract import scanline_exr
from sqlite3 import connect
from contextlib import closing


class DeliveryReview(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("QUEUETIE_SMB_PUBLICATION"), "configured SMB mount required")
    def test_smb_publication_collision_and_restart(self):
        f = test_farm.FarmTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        directory = tempfile.TemporaryDirectory(prefix="queuetie-delivery-",
                                                dir=os.environ["QUEUETIE_TEST_DELIVERY_PARENT"])
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name)
        f.start_bars_batch(bootstrap="""
import os
import queuetie as q
original = q.install_frame_publication
def publish(stage, target):
    if target.name.startswith('collision-'):
        target.write_bytes(b'other writer')
    original(stage, target)
    if target.name.startswith('restart-'):
        os._exit(79)
q.install_frame_publication = publish
q.main()
""")
        direct = f.submit_bars(1, folder / "direct-####.png")
        try:
            f.until(lambda: f.job(direct)["state"] in ("Complete", "Failed"), timeout=35)
        except AssertionError:
            f.log.seek(0)
            self.fail(f"{f.job(direct)['state']}: {f.job(direct).get('error')}\n" +
                      "\n".join(line for line in f.log.read().splitlines() if '"GET /jobs' not in line)[-3000:])
        self.assertEqual(f.job(direct)["state"], "Complete", f.job(direct).get("error"))
        f.request("/queue-action", "queue", id=direct, action="accept")
        collision = f.submit_bars(1, folder / "collision-####.png")
        f.until(lambda: f.job(collision)["state"] == "Failed")
        self.assertIn("Output already exists", f.job(collision)["error"])
        self.assertEqual((folder / "collision-0001.png").read_bytes(), b"other writer")
        restarted = f.submit_bars(1, folder / "restart-####.png")
        f.manager.wait(timeout=20)
        self.assertEqual(f.manager.returncode, 79)
        output = folder / "restart-0001.png"
        original = output.read_bytes(), output.stat().st_mtime_ns
        f.manager = f.start_manager()
        f.until(lambda: f.job(restarted)["state"] == "Complete")
        f.request("/queue-action", "queue", id=restarted, action="accept")
        self.assertEqual((output.read_bytes(), output.stat().st_mtime_ns), original)

    @unittest.skipUnless(sys.platform == "darwin", "Darwin exclusive rename")
    def test_exclusive_publication_preserves_a_racing_output(self):
        with tempfile.TemporaryDirectory() as root:
            stage, output = (Path(root) / name for name in ("stage", "output"))
            stage.write_bytes(b"new")
            output.write_bytes(b"original")
            with patch.object(queuetie.os, "link", side_effect=OSError(errno.ENOTSUP, "no hard links")):
                with self.assertRaisesRegex(ValueError, "Output already exists"):
                    queuetie.install_frame_publication(stage, output)
                self.assertEqual(output.read_bytes(), b"original")
                output.unlink()
                queuetie.install_frame_publication(stage, output)
            self.assertEqual(output.read_bytes(), b"new")
            self.assertFalse(stage.exists())

    def test_exr_publication_records_content_and_rejects_valid_replacement(self):
        with tempfile.TemporaryDirectory() as root, patch.object(queuetie, "renderer", blender):
            folder = Path(root)
            work = folder / "work"
            work.mkdir()
            source = work / "frame_0001.exr"
            source.write_bytes(scanline_exr())
            output = folder / source.name
            pending, record = queuetie.stage_frame_publication(folder, 1, "a" * 32, source, source,
                                                                output, ())
            queuetie.install_frame_publication(Path(record["stage"]), output)
            with patch.object(queuetie, "record_frame"), patch.object(queuetie.queue_storage, "publish_frame_grant"):
                queuetie.finish_frame_publication(None, pending, record)
            self.assertIsNone(frame_acceptance_issue(folder, 1, "OPEN_EXR"))
            output.write_bytes(scanline_exr(.75))
            self.assertTrue(blender.valid_frame(output, "OPEN_EXR"))
            self.assertIn("has changed since publication", frame_acceptance_issue(folder, 1, "OPEN_EXR"))
            output.write_bytes(source.read_bytes())
            self.assertIsNone(frame_acceptance_issue(folder, 1, "OPEN_EXR"))
            pending.with_suffix(".sha256").unlink()
            self.assertIn("has no recorded checksum", frame_acceptance_issue(folder, 1, "OPEN_EXR"))

    def test_large_sequence_verification(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            png = colorbars.render_image(16, 16, 1)
            first = folder / "frame_0001.png"
            first.write_bytes(png)
            checksum = frame_digest(first)
            for frame in range(1, 10001):
                output = folder / f"frame_{frame:04d}.png"
                output.write_bytes(png)
                output.with_suffix(".sha256").write_text(checksum, encoding="ascii")
            start = time.monotonic()
            for frame in range(1, 10001):
                self.assertIsNone(frame_acceptance_issue(folder, frame, "PNG"))
            print(f"Verified 10,000 fixture frames in {time.monotonic() - start:.2f} seconds")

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

    def test_manual_finish_wins_against_a_background_delivery_check(self):
        f = test_farm.FarmTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start_bars_batch(bootstrap="""
import time
import queuetie as q
original = q.frame_acceptance_issue
def slow(*args, **kwargs):
    time.sleep(1)
    return original(*args, **kwargs)
q.frame_acceptance_issue = slow
q.main()
""")
        job = f.submit_bars(2, f.root / "out" / "frame-####.png")
        f.until(lambda: f.job(job)["state"] == "Complete")
        paths = list((f.root / "out").glob("*.png"))
        before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths]
        operation = f.request("/queue-action", "queue", id=job, action="accept", background=1)
        self.assertEqual(operation["state"], "checking")
        f.request("/stop", "stop", id=job, state="Finished")
        def settled():
            value = f.request("/queue-action", "queue", id=job, action="review-status", operation=operation["operation"])
            return value if value["state"] != "checking" else None
        self.assertEqual(f.until(settled)["state"], "cancelled")
        self.assertIsNone(f.job(job)["accepted_at"])
        f.stop_process(f.manager)
        f.manager = f.start_manager()
        self.assertEqual(f.job(job)["state"], "Finished")
        self.assertIsNone(f.job(job)["accepted_at"])
        self.assertEqual([(p.read_bytes(), p.stat().st_mtime_ns) for p in paths], before)

    def test_missing_frame_cannot_be_accepted(self):
        f = test_farm.FarmTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start_bars_batch()
        external = os.environ.get("QUEUETIE_TEST_DELIVERY_PARENT")
        if external:
            directory = tempfile.TemporaryDirectory(prefix="queuetie-delivery-", dir=external)
            self.addCleanup(directory.cleanup)
        target = f.root / "output" / "render-####.png"
        job = f.submit_bars(1, target)
        f.until(lambda: f.job(job)["state"] == "Complete")
        frame = target.parent / "render-0001.png"
        if external:
            mounted = Path(directory.name) / frame.name
            mounted.write_bytes(frame.read_bytes())
            queue = Path(f.environment["QUEUETIE_DATA"])
            (queue / job / "frame_0001.output").write_text(str(mounted), encoding="utf-8")
            frame = mounted
        moved = frame.rename(frame.with_name("offline.png"))
        with self.assertRaises(HTTPError) as caught:
            f.request("/queue-action", "queue", id=job, action="accept")
        self.assertEqual(caught.exception.code, 409)
        caught.exception.close()
        self.assertEqual(f.job(job)["state"], "Complete")
        replacement = colorbars.render_image(32, 32, 2)
        for damaged in (b"", moved.read_bytes()[:32], replacement):
            frame.write_bytes(damaged)
            with self.assertRaises(HTTPError) as caught:
                f.request("/queue-action", "queue", id=job, action="accept")
            self.assertEqual(caught.exception.code, 409)
            caught.exception.close()
            self.assertEqual(frame.read_bytes(), damaged)
            self.assertEqual(f.job(job)["state"], "Complete")
        self.assertTrue(colorbars.valid_frame(frame, "PNG"))
        expected = moved.read_bytes()
        moved.rename(frame)
        f.request("/queue-action", "queue", id=job, action="accept")
        self.assertEqual(f.job(job)["state"], "Finished")
        self.assertEqual(frame.read_bytes(), expected)
        if external:
            direct = f.submit_bars(1, frame.with_name("direct-####.png"))
            f.until(lambda: f.job(direct)["state"] in ("Complete", "Failed"))
            if f.job(direct)["state"] == "Failed":
                self.assertIn("Storage cannot safely publish", f.job(direct)["error"])
                self.assertFalse(frame.with_name("direct-0001.png").exists())
            else:
                f.request("/queue-action", "queue", id=direct, action="accept")
                self.assertEqual(f.job(direct)["state"], "Finished")
            self.assertEqual(frame.read_bytes(), expected)
