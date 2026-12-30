"""Large Blender uploads, concurrent disk admission and inbox visibility."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import queuetie
import queue_storage
import test_farm


class UploadPolicy(unittest.TestCase):
    def test_cleanup_refuses_a_plan_after_queue_changes(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp, patch.object(queuetie, "ROOT", Path(tmp)):
            root = Path(tmp)
            with queuetie.database() as db:
                queue_storage.migrate(db, "blender")
            folder = root / "job" / "work-fixture"
            folder.mkdir(parents=True)
            candidate = folder / "frame_0001.png"
            candidate.write_bytes(b"retained scratch")
            def changed(db, *args):
                with queuetie.database() as other:
                    other.execute("UPDATE render_settings SET batch_size=3")
                return {candidate: ("scratch", candidate.stat())}, {}
            with patch.object(queuetie, "cleanup_plan", side_effect=changed):
                result = queuetie.run_cleanup(SimpleNamespace(), 1, "all", apply=True)
            self.assertEqual(result["skipped"]["changed"], 1)
            self.assertEqual(candidate.read_bytes(), b"retained scratch")
            self.assertEqual(result["bytes"], 0)

    def test_reserved_space_and_snapshot_staging(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(queuetie, "ROOT", Path(tmp)), \
                patch.object(queuetie, "UPLOAD_RESERVATIONS", {}), \
                patch("shutil.disk_usage") as disk:
            with queuetie.database() as db:
                queue_storage.migrate(db, "blender")
            disk.return_value.free = 16_000_000_000
            queuetie.check_upload(2_529_609_064, False, "first")
            queuetie.check_upload(3_000_000_000, False)
            with self.assertRaisesRegex(ValueError, "Free .*GB"):
                queuetie.check_upload(2_000_000_000, True)
            queuetie.UPLOAD_RESERVATIONS.clear()
            queuetie.check_upload(3_000_000_000, True)

    def test_policy_permissions_rejection_and_restart(self):
        farm = test_farm.FarmTest()
        self.addCleanup(farm.doCleanups)
        farm.setUp()
        farm.stop_process(farm.manager)
        farm.environment["QUEUETIE_GATEWAY_KEY"] = "disposable-gateway-key-for-upload-tests"
        farm.gateway_headers = {"X-Queuetie-Gateway": farm.environment["QUEUETIE_GATEWAY_KEY"],
                                "X-Queuetie-User": "admin", "X-Queuetie-Role": "admin"}
        farm.manager = farm.start_manager()
        limits = dict(scene=1, snapshot=3, reserve=0)
        farm.request("/upload-policy", "settings", **limits)
        farm.stop_process(farm.manager)
        farm.manager = farm.start_manager()
        self.assertEqual(farm.request("/render-settings")["upload_policy"], limits)
        farm.gateway_headers.update({"X-Queuetie-User": "one", "X-Queuetie-Role": "artist"})
        with self.assertRaises(HTTPError) as forbidden:
            farm.request("/upload-policy", "settings", **limits)
        self.assertEqual(forbidden.exception.code, 403)
        forbidden.exception.close()
        farm.request("/upload-check", "upload-check", bytes=1_000_000_001, snapshot=1)
        with self.assertRaises(HTTPError) as rejected:
            farm.request("/upload-check", "upload-check", bytes=1_000_000_001, snapshot=0)
        self.assertIn(b"1 GB queue limit", rejected.exception.read())
        rejected.exception.close()
        self.assertEqual(farm.request("/jobs"), [])

        def notices():
            return [e for e in farm.request("/notifications")["events"] if "Submission failed" in e["message"]]

        self.assertEqual(len(notices()), 1)
        farm.gateway_headers["X-Queuetie-User"] = "other"
        self.assertFalse(notices())
        farm.gateway_headers["X-Queuetie-Role"] = "admin"
        self.assertEqual(len(notices()), 1)
