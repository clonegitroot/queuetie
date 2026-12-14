from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import queuetie
from render_modules import blender


class OutputCompatibility(unittest.TestCase):
    def test_windows_unsupported_link_and_racing_destination(self):
        unsupported = OSError("Incorrect function")
        unsupported.winerror = 1
        with tempfile.TemporaryDirectory() as root:
            stage, target = Path(root) / "stage", Path(root) / "image.png"
            stage.write_bytes(b"frame")
            with patch.object(queuetie.sys, "platform", "win32"), patch("os.link", side_effect=unsupported):
                queuetie.install_frame_publication(stage, target)
                self.assertEqual(target.read_bytes(), b"frame")
                stage.write_bytes(b"second")
                with patch("os.rename", side_effect=FileExistsError()), self.assertRaisesRegex(ValueError, "already exists"):
                    queuetie.install_frame_publication(stage, target)
                self.assertEqual(target.read_bytes(), b"frame")
                self.assertEqual(stage.read_bytes(), b"second")

    def test_no_replacing_rename_or_permission_bypass(self):
        for platform, code in (("darwin", 1), ("win32", 5)):
            error = PermissionError()
            error.winerror = code
            with patch.object(queuetie.sys, "platform", platform), patch("os.link", side_effect=error), patch("os.rename") as move:
                with self.assertRaises(PermissionError):
                    queuetie.install_frame_publication(Path("stage"), Path("image"))
                move.assert_not_called()

    def test_inspection_failure_is_not_node_detection(self):
        self.assertNotIn("File Output", blender.output_check_error("", "timeout"))
        self.assertIn("Main / Passes", blender.output_check_error("QUEUETIE_FILE_OUTPUT: Main / Passes", "exit"))

    def test_explicit_retry_applies_only_to_the_failed_job(self):
        import test_farm
        from urllib.error import HTTPError

        f = test_farm.FarmTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        script = Path(f.blender)
        script.write_text(script.read_text().replace('    sys.exit(0)\nvalues =',
            '    print("QUEUETIE_FILE_OUTPUT: Scene / Passes")\n    sys.exit(1)\nvalues ='))
        job = f.submit("Passes", end=1)
        f.until(lambda: f.job(job)["state"] == "Failed")
        self.assertIn("Scene / Passes", f.job(job)["error"])
        f.request("/queue-action", "queue", id=job, action="resume-file-outputs")
        f.until(lambda: f.job(job)["state"] == "Complete")
        self.assertTrue(f.job(job)["allow_file_outputs"])
        with self.assertRaises(HTTPError) as denied:
            f.request("/queue-action", "queue", id=job, action="resume-file-outputs")
        denied.exception.close()
        other = f.submit("Other", end=1)
        f.until(lambda: f.job(other)["state"] == "Failed")
        self.assertFalse(f.job(other)["allow_file_outputs"])
