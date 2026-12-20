"""Conformance for renderer adapters, worker negotiation and frame records."""
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lan import IncompatibleWorker, parse_worker_metadata, supports_execution, validate_assignment
from render_modules import FrameProgress, load_renderer, read_frame_marker
from render_modules import blender, colorbars


def scanline_exr(value=.5):
    def attribute(name, kind, value):
        return name + b"\0" + kind + b"\0" + struct.pack("<I", len(value)) + value

    pixel = struct.pack("<e", value)
    box = struct.pack("<4i", 0, 0, 0, 0)
    header = blender.FORMATS["OPEN_EXR"][1] + struct.pack("<I", 2) + b"".join((
        attribute(b"channels", b"chlist", b"R\0" + struct.pack("<iB3xii", 1, 0, 1, 1) + b"\0"),
        attribute(b"compression", b"compression", b"\0"),
        attribute(b"dataWindow", b"box2i", box),
        attribute(b"displayWindow", b"box2i", box),
        attribute(b"lineOrder", b"lineOrder", b"\0"),
        attribute(b"pixelAspectRatio", b"float", struct.pack("<f", 1)),
        attribute(b"screenWindowCenter", b"v2f", struct.pack("<ff", 0, 0)),
        attribute(b"screenWindowWidth", b"float", struct.pack("<f", 1)),
    )) + b"\0"
    return header + struct.pack("<QiI", len(header) + 8, 0, len(pixel)) + pixel


class RendererContractTest(unittest.TestCase):
    def test_v2_adapter_and_both_first_party_v3_adapters_load(self):
        self.assertIs(load_renderer("render_modules.blender"), blender)
        self.assertIs(load_renderer("render_modules.colorbars"), colorbars)
        legacy = SimpleNamespace(**{**vars(blender), "API_VERSION": 2})
        with patch("render_modules.import_module", return_value=legacy):
            self.assertIs(load_renderer("test_legacy"), legacy)
            legacy.API_VERSION = 3
            legacy.INDEPENDENT_FRAMES = "yes"
            with self.assertRaisesRegex(RuntimeError, "invalid v3"):
                load_renderer("test_legacy")

    def test_worker_negotiation_and_shared_asset_filter(self):
        legacy = parse_worker_metadata("{}", "legacy")
        self.assertTrue(supports_execution(legacy, "5.2.3", "PNG", False))
        self.assertFalse(supports_execution(legacy, "5.2.3", "OPEN_EXR", True))
        settings = dict(protocol=2, adapter_api=3, platform="windows", renderer="blender",
                        version="5.2.3", formats=["PNG", "OPEN_EXR"], batch=True, shared_assets=False)
        worker = parse_worker_metadata(json.dumps(settings), "worker")
        self.assertTrue(supports_execution(worker, "5.2.3", "OPEN_EXR", True))
        self.assertFalse(supports_execution(worker, "5.2.3", "OPEN_EXR", True, True))
        self.assertFalse(supports_execution(worker, "5.2.4", "OPEN_EXR", True))
        self.assertFalse(supports_execution(worker, "5.2.3", "PNG", False, ignore_missing=True))
        updated = parse_worker_metadata(json.dumps({**settings, "shared_assets": True,
                                                     "ignore_missing_assets": True}), "worker")
        self.assertTrue(supports_execution(updated, "5.2.3", "PNG", False, True, ignore_missing=True))
        unknown = parse_worker_metadata(json.dumps({**settings, "version": ""}), "worker")
        self.assertFalse(supports_execution(unknown, "5.2.3", "OPEN_EXR", True))
        for key, value in (("protocol", 9), ("platform", "android"), ("adapter_api", 9), ("renderer", "colorbars")):
            with self.subTest(key=key), self.assertRaises(IncompatibleWorker):
                parse_worker_metadata(json.dumps({**settings, key: value}), "worker")
        for key, value in (("formats", "PNG"), ("batch", 1), ("version", "unknown"), ("shared_assets", [])):
            with self.subTest(key=key), self.assertRaises(ValueError) as malformed:
                parse_worker_metadata(json.dumps({**settings, key: value}), "worker")
            self.assertNotIsInstance(malformed.exception, IncompatibleWorker)

    def test_worker_rejects_bad_assignment_without_breaking_legacy(self):
        task = dict(token="a" * 32, scene="scene-id", frame=1, mode="full")
        validate_assignment(task)
        validate_assignment({**task, "protocol": 2, "format": "OPEN_EXR", "frames": [1, 3]})
        validate_assignment({**task, "protocol": 2, "assets": {"ignore_missing_assets": True}})
        for extra in ({"protocol": 9}, {"frames": [1, 1]}, {"frame": True}, {"token": "/wrong"},
                      {"frames": [3, 5]}, {"format": []}, {"assets": {"ignore_missing_assets": True}},
                      {"protocol": 2, "assets": {"ignore_missing_assets": True, "manifest": {}}}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_assignment({**task, **extra})

    @patch("render_modules.sleep")
    def test_marker_sharing_violation(self, sleep):
        denied = PermissionError(13, "Permission denied", "frame_0865.json")
        with patch.object(Path, "read_text", side_effect=[denied, denied, '{"seconds": 2}']):
            self.assertEqual(blender.read_progress(Path("work"), 865), FrameProgress(2, ""))
        self.assertEqual(sleep.call_count, 2)
        sleep.reset_mock()
        with patch.object(Path, "read_text", side_effect=denied):
            with self.assertRaises(PermissionError) as error:
                read_frame_marker(Path("work"), 865)
        self.assertIs(error.exception, denied)
        self.assertLess(sum(call.args[0] for call in sleep.call_args_list), 2)

    def test_progress_and_submit_preflight_are_adapter_owned(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "frame_0003.json"
            self.assertIsNone(read_frame_marker(root, 3))
            marker.write_text(json.dumps({"seconds": 1.25, "destination": str(root / "frame.png")}))
            for adapter in (blender, colorbars):
                self.assertEqual(adapter.read_progress(root, 3), FrameProgress(1.25, str(root / "frame.png")))
            marker.write_text('{"seconds": NaN, "destination": ""}')
            with self.assertRaisesRegex(ValueError, "Invalid progress"):
                read_frame_marker(root, 3)
            project = root / "project"
            project.write_text('{"width": 16, "height": 16}')
            colorbars.preflight(project, "PNG", None)
            with self.assertRaisesRegex(ValueError, "PNG output"):
                colorbars.preflight(project, "OPEN_EXR", None)
            with self.assertRaisesRegex(ValueError, "absolute source"):
                blender.preflight(project, "PNG", {"platform": "windows", "source_file": "relative.blend"})

    def test_long_destination_commands_keep_frame_lists_off_command_line(self):
        import subprocess
        from render_modules import after_effects
        frames = list(range(990000, 1000000))
        with tempfile.TemporaryDirectory() as directory:
            for module in (blender, after_effects):
                record = Path(directory) / (module.MODULE_ID + ".json")
                args = module.task_destination_args("shot_####", "PNG", frames, record)
                command = module.inspection_command("app", "project", args)
                self.assertLess(len(subprocess.list2cmdline(command)), 4096)
                self.assertEqual(json.loads(record.with_suffix(".frames.json").read_text()), frames)
                if module is blender:
                    compile(args[-1], "<destination>", "exec")
                else:
                    subprocess.run(command, check=True)
                    self.assertEqual(list(map(int, json.loads(record.read_text()))), frames)
            command = after_effects.batch_args("app", "project", Path(directory), frames, "PNG", None)
            self.assertLess(len(subprocess.list2cmdline(command)), 4096)
            self.assertEqual(json.loads((Path(directory) / "batch.frames.json").read_text()), frames)

    def test_zip_payload_is_checked_and_bounded(self):
        from io import BytesIO
        import zlib
        from render_modules.exr import valid_zip_block
        raw = bytes(200000)
        payload = zlib.compress(raw)
        self.assertTrue(valid_zip_block(BytesIO(payload), len(payload), len(raw)))
        self.assertTrue(valid_zip_block(BytesIO(raw), len(raw), len(raw)))
        for bad in (payload[:-1], payload + b"x", bytes(len(payload))):
            self.assertFalse(valid_zip_block(BytesIO(bad), len(bad), len(raw)))
        self.assertFalse(valid_zip_block(BytesIO(payload), len(payload), 1000))

    def test_openexr_validates_scanline_blocks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.exr"
            valid = scanline_exr()
            path.write_bytes(valid)
            self.assertTrue(blender.valid_frame(path, "OPEN_EXR"))
            invalid_chunk_size = valid[:-6] + b"\xff\xff\xff\x7f" + valid[-2:]
            for payload in (valid[:-1], valid[:4] + bytes(32), invalid_chunk_size):
                path.write_bytes(payload)
                self.assertFalse(blender.valid_frame(path, "OPEN_EXR"))


if __name__ == "__main__":
    unittest.main()
