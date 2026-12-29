"""Desktop supervisor upgrade and rollback against an isolated queue."""
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import Request, urlopen
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


class UpdateMetadataTest(unittest.TestCase):
    def test_writes_and_replaces_status_and_markers(self):
        sys.path.insert(0, str(ROOT))
        self.addCleanup(sys.path.remove, str(ROOT))
        from studio_update import read_json, save_json, status

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("status.json", "pending.json", "active.json"):
                with self.subTest(name=name):
                    path = root / name
                    if name == "status.json":
                        status(root, "downloading", version="0.4.8")
                        status(root, "installed", version="0.4.9")
                        expected = {"state": "installed", "version": "0.4.9"}
                    else:
                        save_json(path, {"version": "0.4.8"})
                        expected = {"version": "0.4.9"}
                        save_json(path, expected)
                    self.assertEqual(read_json(path), expected)
                    with patch.object(Path, "replace", side_effect=PermissionError("fixture")):
                        with self.assertRaises(PermissionError):
                            save_json(path, {"version": "0.4.10"})
                    self.assertEqual(read_json(path), expected)
                    path.unlink()
                    self.assertEqual(list(root.iterdir()), [])


class DesktopUpdateTest(unittest.TestCase):
    def test_bad_runtime_rolls_back_then_good_runtime_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            base = temp / "app"
            base.mkdir()
            queue = temp / "queue"
            queue.mkdir()
            zip_path = temp / "update.zip"
            subprocess.run([sys.executable, ROOT / "packaging/package-studio-update.py", zip_path], check=True)
            with ZipFile(zip_path) as archive:
                files = {name: archive.read(name) for name in archive.namelist()}
            # Start from installed-app source, independently of the update ZIP.
            # Use the frozen 0.6.5 native validator to catch layout mismatches.
            REQUIRED_FILES = runpy.run_path(str(ROOT / "tests/fixtures/studio-update-native-065.py"))["REQUIRED_FILES"]
            for name in REQUIRED_FILES - {"release.json"}:
                target = base / name
                target.parent.mkdir(parents=True, exist_ok=True)
                if name != "render_modules/__init__.py":
                    shutil.copyfile(ROOT / name, target)
            shutil.copytree(ROOT / "render_modules", base / "render_modules", dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
            with (base / "studio_update.py").open("a", encoding="utf-8") as file:
                file.write("\n" + (ROOT / "tests/fixtures/studio-update-native-065.py").read_text())
            manifest = json.loads(files["release.json"])
            original_version = manifest["version"]
            components = original_version.split(".")
            version = ".".join([*components[:2], str(int(components[-1]) + 1)])
            manifest["version"] = version
            files["release.json"] = json.dumps(manifest).encode()
            files["updates.py"] = files["updates.py"].replace(
                f'VERSION = "{original_version}"'.encode(), f'VERSION = "{version}"'.encode())
            payload = temp / "candidate.zip"

            def fixture(broken):
                buffer = io.BytesIO()
                with ZipFile(buffer, "w") as archive:
                    for name, data in files.items():
                        if broken and name == "queuetie.py":
                            data = b"raise RuntimeError('fixture startup failure')\n"
                        archive.writestr(name, data)
                payload.write_bytes(buffer.getvalue())

            fixture(broken=True)
            with (base / "studio_update.py").open("a", encoding="utf-8") as file:
                file.write(f'''
github_release = lambda: {{"tag_name": "v{version}"}}
studio_asset = lambda release: {{"id": 1}}
download = lambda asset: Path({str(payload)!r}).read_bytes()
''')
            shutil.copyfile(ROOT / "packaging/portable/desktop_update.py", base / "desktop_update.py")
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            fake_blender = temp / "blender"
            fixture_source = runpy.run_path(str(ROOT / "tests/test_farm.py"))["FAKE_BLENDER"]
            fake_blender.write_text(f"#!{sys.executable}\n" + fixture_source, encoding="utf-8")
            fake_blender.chmod(0o755)
            command = [sys.executable, base / "desktop_update.py", "--blender", fake_blender,
                       "--port", str(port)]
            environment = {**os.environ, "QUEUETIE_DATA": str(queue), "QUEUETIE_DESKTOP_STOP_KEY": "fixture-key"}

            def request(path, action=None, body=None, headers=None):
                values = {"X-Queuetie-Action": action} if action else {}
                if headers:
                    values.update(headers)
                req = Request(f"http://127.0.0.1:{port}{path}", data=body if body is not None
                              else b"" if action else None, headers=values)
                with urlopen(req, timeout=1) as response:
                    return json.load(response)

            def until(check):
                deadline = time.monotonic() + 50
                while time.monotonic() < deadline:
                    try:
                        if result := check():
                            return result
                    except (OSError, ValueError):
                        pass
                    time.sleep(.15)
                self.fail(logfile.read_text())

            logfile = temp / "launcher.log"
            with logfile.open("w") as log:
                launcher = subprocess.Popen(command, env=environment, stdout=log, stderr=log)
                try:
                    until(lambda: request("/update-version")["installed"] == original_version)
                    self.assertIsNone(request("/workers")["studio_rendering"])
                    request("/queue-name?name=Disposable+desktop", "setup")
                    job = request("/jobs?name=Frame&start=1&end=1&batch_size=1", body=b"synthetic project",
                                  headers={"Content-Type": "application/octet-stream"})["id"]
                    until(lambda: request("/jobs")[0]["state"] == "Complete")
                    frame = queue / job / "frame_0001.png"
                    before = frame.read_bytes(), frame.stat().st_mtime_ns
                    request(f"/studio-update?version={version}", "studio-update")
                    until(lambda: request("/studio-update")["state"] == "failed")
                    self.assertEqual(request("/update-version")["installed"], original_version)
                    fixture(broken=False)
                    request(f"/studio-update?version={version}", "studio-update")
                    until(lambda: request("/studio-update")["state"] == "installed")
                    self.assertEqual(request("/update-version")["installed"], version)
                    self.assertEqual(request("/workers")["queue_name"], "Disposable desktop")
                    self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), before)
                    request("/desktop-stop", "stop", headers={"X-Queuetie-Desktop-Key": "fixture-key"})
                    self.assertEqual(launcher.wait(timeout=12), 0)
                    launcher = subprocess.Popen(command, env=environment, stdout=log, stderr=log)
                    until(lambda: request("/update-version")["installed"] == version)
                    self.assertEqual(request("/workers")["queue_name"], "Disposable desktop")
                finally:
                    if launcher.poll() is None:
                        launcher.send_signal(signal.SIGTERM)
                        launcher.wait(timeout=12)


if __name__ == "__main__":
    unittest.main()
