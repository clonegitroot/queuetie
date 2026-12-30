"""Regression checks for Blender device selection on a worker."""
from pathlib import Path
import os
import subprocess
import tempfile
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
        cpu = SimpleNamespace(type="CPU", name="CPU", use=True)
        prefs = SimpleNamespace(compute_device_type="CUDA", get_devices_for_type=Mock(return_value=[gpu, cpu]))
        scene = SimpleNamespace(render=SimpleNamespace(engine="CYCLES"), cycles=SimpleNamespace(device="GPU"))
        bpy = SimpleNamespace(context=SimpleNamespace(scene=scene, preferences=SimpleNamespace(
            addons={"cycles": SimpleNamespace(preferences=prefs)})))
        cycles = SimpleNamespace(set_device_override=Mock(return_value=True))
        setup, _ = blender.device_options(policy)
        with patch.dict(sys.modules, {"bpy": bpy, "_cycles": cycles}):
            exec(setup[-1], {})
            self.assertFalse(cpu.use)
            self.assertTrue(gpu.use)
            cycles.set_device_override.assert_not_called()
            gpu.use = False
            exec(setup[-1], {})
            cycles.set_device_override.assert_called_once_with("OPTIX")

    def test_scene_intent_and_temporary_overrides(self):
        for saved, explicit, force, expected in (
                ("CPU", True, "", "CPU"), ("CPU", False, "", "OPTIX"), ("GPU", True, "", "OPTIX"),
                ("CPU", True, ":GPU", "OPTIX"), ("GPU", True, ":CPU", "CPU")):
            with self.subTest(saved=saved, explicit=explicit, force=force):
                scene = SimpleNamespace(render=SimpleNamespace(engine="CYCLES"),
                                        cycles=SimpleNamespace(device=saved, is_property_set=lambda _: explicit))
                bpy = SimpleNamespace(context=SimpleNamespace(scene=scene))
                cycles = SimpleNamespace(set_device_override=Mock(return_value=True),
                                         available_devices=lambda backend: [("Card", "OPTIX")])
                with patch.dict(sys.modules, {"bpy": bpy, "_cycles": cycles}):
                    exec(blender.device_options("AUTO:OPTIX" + force)[0][-1], {})
                cycles.set_device_override.assert_called_once_with(expected)
                self.assertEqual(scene.cycles.device, "CPU" if expected == "CPU" else "GPU")

    def test_path_tracing_evidence_excludes_denoising_and_rejects_mixed_sampling(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "cycles-device.txt").write_text("GPU:OPTIX:selected")
            trace = folder / "cycles-debug.log"
            trace.write_text("Using CPU kernels. Denoising on: [CPU]")
            self.assertEqual(blender.cycles_report(folder), "GPU:OPTIX:selected")
            trace.write_text("Path tracing on: Card [OPTIX_card]")
            self.assertEqual(blender.cycles_report(folder), "GPU:OPTIX:verified")
            trace.write_text("Path tracing on: Card [OPTIX_card], CPU [CPU]")
            self.assertEqual(blender.cycles_report(folder), "GPU:OPTIX:mismatch")
            trace.write_text("CUDA_ERROR_NO_DEVICE")
            self.assertEqual(blender.cycles_report(folder, failed=True), "GPU:OPTIX:failed")
            trace.write_text("File does not exist")
            self.assertEqual(blender.cycles_report(folder, failed=True), "GPU:OPTIX:selected")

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


    @unittest.skipUnless(os.environ.get("QUEUETIE_TEST_GPU_BLENDER"), "Requires Blender and a working Cycles GPU")
    def test_native_cycles_path_tracing(self):
        exe = os.environ["QUEUETIE_TEST_GPU_BLENDER"]
        policy = blender.refresh_device(exe, "AUTO")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for mode in ("CPU", "GPU", "AUTO"):
                scene = root / (mode + ".blend")
                setup = ("import bpy; s=bpy.context.scene; s.render.engine='CYCLES'; s.cycles.samples=1; "
                         "s.render.resolution_x=64; s.render.resolution_y=64; s.cycles.use_denoising=False; ")
                if mode != "AUTO":
                    setup += f"s.cycles.device={mode!r}; "
                subprocess.run([exe, "-b", "--factory-startup", "--python-exit-code", "1", "--python-expr",
                                setup + f"bpy.ops.wm.save_as_mainfile(filepath={str(scene)!r})"],
                               capture_output=True, check=True, timeout=60)
                for force in ("", ":GPU" if mode == "CPU" else ":CPU"):
                    for batch in (False, True):
                        with self.subTest(mode=mode, force=force, batch=batch):
                            folder = root / (mode + force.lstrip(":") + str(batch))
                            folder.mkdir()
                            args = (blender.batch_args(exe, scene, folder, [1, 2], "PNG", policy + force)
                                    if batch else blender.render_args(exe, scene, folder, 1, "full", policy + force))
                            subprocess.run(args, capture_output=True, check=True, timeout=180)
                            requested, backend, evidence = blender.cycles_report(folder).split(":")
                            self.assertEqual((requested, evidence), (mode, "verified"))
                            self.assertEqual(backend == "CPU", (force.lstrip(":") or mode) == "CPU")
                            self.assertTrue(blender.valid_frame(folder / ("frame_0002.png" if batch else "frame_0001.png"), "PNG"))


if __name__ == "__main__":
    unittest.main()
