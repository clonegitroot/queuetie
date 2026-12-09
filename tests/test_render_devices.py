"""Regression checks for Blender device selection on a worker."""
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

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

    def test_windows_auto_preserves_configured_cycles_devices(self):
        with patch.object(blender.platform, "system", return_value="Windows"), \
                patch.object(blender, "automatic_device", return_value="OPTIX"):
            policy = blender.resolve_device("Blender", "AUTO")
        self.assertEqual(policy, "PREFERENCES:OPTIX")
        startup = blender.render_startup_args("Blender", Path("scene.blend"), policy)
        self.assertNotIn("--factory-startup", startup)
        self.assertLess(startup.index("--disable-autoexec"), startup.index("scene.blend"))

        gpu = SimpleNamespace(type="CUDA", name="Configured GPU", use=True)
        prefs = SimpleNamespace(compute_device_type="CUDA", get_devices_for_type=Mock(return_value=[gpu]))
        scene = SimpleNamespace(render=SimpleNamespace(engine="CYCLES"), cycles=SimpleNamespace(device="GPU"))
        bpy = SimpleNamespace(context=SimpleNamespace(scene=scene, preferences=SimpleNamespace(
            addons={"cycles": SimpleNamespace(preferences=prefs)})))
        cycles = SimpleNamespace(set_device_override=Mock(return_value=True))
        setup, _ = blender.device_options(policy)
        with patch.dict(sys.modules, {"bpy": bpy, "_cycles": cycles}):
            exec(setup[-1], {})
            cycles.set_device_override.assert_not_called()
            gpu.use = False
            exec(setup[-1], {})
            cycles.set_device_override.assert_called_once_with("OPTIX")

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
        with patch.object(blender.platform, "system", return_value="Linux"), \
                patch.object(blender, "automatic_device", return_value="CUDA"):
            self.assertEqual(blender.resolve_device("Blender", "CPU"), "AUTO:CUDA")
            self.assertEqual(blender.resolve_device("Blender", "SCENE"), "AUTO:CUDA")

    def test_explicit_gpu_backend_is_checked_and_still_uses_scene_policy(self):
        with patch.object(blender, "has_compute_device", side_effect=[True, False]):
            self.assertEqual(blender.resolve_device("Blender", "HIP"), "AUTO:HIP")
            self.assertEqual(blender.resolve_device("Blender", "OPTIX"), "AUTO:NONE")


if __name__ == "__main__":
    unittest.main()
