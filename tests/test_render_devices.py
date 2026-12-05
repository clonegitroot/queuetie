"""Regression checks for Blender device selection on a worker."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from render_modules import blender


class RenderDeviceTest(unittest.TestCase):
    def setUp(self):
        blender.automatic_device.cache_clear()
        self.addCleanup(blender.automatic_device.cache_clear)
        blender.has_compute_device.cache_clear()
        self.addCleanup(blender.has_compute_device.cache_clear)

    def test_windows_defaults_to_auto(self):
        with patch.object(blender.platform, "system", return_value="Windows"):
            self.assertEqual(blender.default_device(), "AUTO")

    def test_auto_tries_optix_then_cuda_and_caches_detection(self):
        with patch.object(blender, "has_compute_device", side_effect=[False, True]) as probe:
            self.assertEqual(blender.automatic_device("Blender", "Windows"), "CUDA")
            self.assertEqual(blender.automatic_device("Blender", "Windows"), "CUDA")
        self.assertEqual([call.args[1] for call in probe.call_args_list], ["OPTIX", "CUDA"])

    def test_auto_can_pick_amd_or_intel_and_reports_no_gpu(self):
        for preferred in ("HIP", "ONEAPI", "NONE"):
            with self.subTest(preferred=preferred):
                blender.automatic_device.cache_clear()
                with patch.object(blender, "has_compute_device", side_effect=lambda _, backend: backend == preferred):
                    self.assertEqual(blender.automatic_device("Blender", "Windows"), preferred)

    def test_unavailable_or_broken_backend_does_not_count_as_gpu(self):
        with patch.object(blender.subprocess, "run", side_effect=subprocess.TimeoutExpired("blender", 8)):
            self.assertFalse(blender.has_compute_device("Blender", "OPTIX"))
        with patch.object(blender.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "QUEUETIE_GPU=False")):
            self.assertFalse(blender.has_compute_device("Blender", "CUDA"))

    def test_auto_policies_run_before_the_render_and_do_not_pass_an_unconditional_cpu_override(self):
        setup, override = blender.device_options("AUTO:NONE")
        self.assertIn("is_property_set", setup[-1])
        self.assertIn("No compatible Cycles GPU", setup[-1])
        self.assertEqual(override, [])
        compile(setup[-1], "<Cycles device policy>", "exec")

    def test_legacy_cpu_and_scene_launch_settings_cannot_force_cpu(self):
        with patch.object(blender, "automatic_device", return_value="CUDA"):
            self.assertEqual(blender.resolve_device("Blender", "CPU"), "AUTO:CUDA")
            self.assertEqual(blender.resolve_device("Blender", "SCENE"), "AUTO:CUDA")

    def test_explicit_gpu_backend_is_checked_and_still_uses_scene_policy(self):
        with patch.object(blender, "has_compute_device", side_effect=[True, False]):
            self.assertEqual(blender.resolve_device("Blender", "HIP"), "AUTO:HIP")
            self.assertEqual(blender.resolve_device("Blender", "OPTIX"), "AUTO:NONE")


if __name__ == "__main__":
    unittest.main()
