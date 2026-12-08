"""Contract checks for the opt-in After Effects pilot and its aerender subprocess."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lan
import queue_storage
import render_modules
from render_modules import after_effects as ae
from render_modules.colorbars import render_image

AEP = b"RIFX\0\0\0\x04Egg!"
FAKE_AERENDER = r"""
import os
from pathlib import Path
import sys
import time

args = sys.argv[1:]
def argument(key):
    return args[args.index(key) + 1]

if args == ["-version"]:
    print("aerender version 26.5x89")
    sys.exit(15)

assert Path(argument("-project")).read_bytes() == __AEP__
assert argument("-rqindex") == "2"
assert argument("-close") == "DO_NOT_SAVE_CHANGES"
assert "-reuse" not in args
frame = int(argument("-s"))
assert frame == int(argument("-e"))
output = Path(argument("-output").replace("[######]", f"{frame:06d}"))
mode = os.environ.get("TEST_AERENDER_MODE")
if mode == "error" and frame == 3:
    sys.exit(47)
if mode == "hang":
    Path(os.environ["TEST_AERENDER_READY"]).write_text(str(os.getpid()))
    time.sleep(8)
    Path(os.environ["TEST_AERENDER_LATE"]).touch()
output.write_bytes(b"bad PNG" if mode == "corrupt" else __PNG__)
"""


class AfterEffectsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.binary = self.root / "aerender"
        self.binary.write_text(f"#!{sys.executable}\n" + FAKE_AERENDER
                               .replace("__AEP__", repr(AEP))
                               .replace("__PNG__", repr(render_image(4, 3, 0))), encoding="utf-8")
        self.binary.chmod(0o755)
        self.project = self.root / "input.aep"
        self.project.write_bytes(AEP)
        self.snapshot = self.root / ae.PROJECT_FILENAME
        self.make_snapshot()
        self.output = self.root / "attempt"
        self.output.mkdir()

    def make_snapshot(self, independent=True, queue_item=2, extra=False):
        with ZipFile(self.snapshot, "w") as archive:
            archive.write(self.project, ae.AEP_NAME)
            archive.writestr(ae.MANIFEST_NAME, json.dumps(dict(
                schema=1, queue_item=queue_item, independent_png_project=independent)))
            if extra:
                archive.writestr("../outside", "invalid entry")

    def test_adapter_and_worker_require_supported_platform_version_and_protocol(self):
        self.assertIs(render_modules.load_renderer("render_modules.after_effects"), ae)
        settings = dict(renderer=ae.MODULE_ID, protocol=2, adapter_api=3, platform="macos",
                        version="26.5.0", formats=["PNG"], batch=True, shared_assets=False)
        with patch.object(lan, "renderer", ae), patch.object(lan, "SUPPORTED_PLATFORMS", ae.SUPPORTED_PLATFORMS):
            worker = lan.parse_worker_metadata(json.dumps(settings), "worker")
            self.assertTrue(lan.supports_execution(worker, "26.5.0", "PNG", True))
            windows = lan.parse_worker_metadata(json.dumps({**settings, "platform": "windows", "version": "25.5.0"}),
                                                "worker")
            self.assertTrue(lan.supports_execution(windows, "25.5.0", "PNG", True))
            self.assertFalse(lan.supports_execution(windows, "26.5.0", "PNG", True))
            for key, value in (("platform", "linux"), ("version", "26.4.0"), ("version", "25.5.0"),
                               ("version", ""), ("protocol", 1)):
                with self.subTest(key=key, value=value), self.assertRaises(lan.IncompatibleWorker):
                    lan.parse_worker_metadata(json.dumps({**settings, key: value}), "worker")
        with patch("asset_paths.platform_name", return_value="linux"):
            with self.assertRaisesRegex(RuntimeError, "requires macOS or Windows"):
                ae.executable_version(self.binary)
        with patch("asset_paths.platform_name", return_value="macos"):
            self.assertEqual(ae.executable_version(self.binary), "26.5.0")
            with patch.object(ae.subprocess, "run", return_value=SimpleNamespace(
                    stdout="aerender version 26.4x1", returncode=15)):
                with self.assertRaisesRegex(RuntimeError, "requires aerender"):
                    ae.executable_version(self.binary)
        with patch("asset_paths.platform_name", return_value="windows"), patch.object(
                ae.subprocess, "run", return_value=SimpleNamespace(stdout="aerender version 25.5x4", returncode=15)):
            self.assertEqual(ae.executable_version(self.binary), "25.5.0")

    def test_preflight_and_submitter_require_pilot_project(self):
        options = SimpleNamespace(confirm_pilot_project=False, project=self.project,
                                   queue_item=2, aerender=self.binary)
        with self.assertRaisesRegex(ValueError, "Confirm"), ae.prepare_submission(options):
            pass
        options.confirm_pilot_project = True
        with patch("asset_paths.platform_name", return_value="macos"):
            with ae.prepare_submission(options) as (bundle, metadata):
                self.assertEqual(metadata, {"renderer_version": "26.5.0"})
                self.assertEqual(ae.validate_project(bundle), 2)
            self.assertFalse(bundle.exists())
        for settings in (dict(independent=False), dict(queue_item=0), dict(extra=True)):
            self.make_snapshot(**settings)
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                ae.preflight(self.snapshot, "PNG", None)

    def test_pilot_cannot_relabel_an_untagged_queue_with_jobs(self):
        database = self.root / "queue.sqlite"
        with queue_storage.database(database) as db:
            queue_storage.migrate(db, "")
            db.execute("INSERT INTO jobs (id, name, state) VALUES ('old', 'Existing job', 'Queued')")
        with self.assertRaisesRegex(RuntimeError, "separate queue"):
            with queue_storage.database(database) as db:
                queue_storage.migrate(db, ae.MODULE_ID, allow_untagged_jobs=False)
        with queue_storage.database(database) as db:
            self.assertEqual(db.execute("SELECT id FROM jobs").fetchone()[0], "old")
            self.assertEqual(db.execute("SELECT renderer_id FROM render_settings").fetchone()[0], "")

    def test_sequence_and_single_frame_use_preserved_frame_numbers(self):
        destination = str(self.root / "delivery-####.png")
        command = ae.batch_args(self.binary, self.snapshot, self.output, [1, 3], "PNG", None, destination)
        subprocess.run(command, capture_output=True, timeout=15, check=True)
        for frame in (1, 3):
            self.assertTrue(ae.valid_frame(self.output / f"frame_{frame:04d}.png", "PNG"))
            self.assertEqual(ae.read_progress(self.output, frame).destination,
                             str(self.root / f"delivery-{frame:04d}.png"))
        record = self.output / "destination.txt"
        before = ae.destination_args(destination, "PNG", 6, record)
        subprocess.run(ae.render_args(self.binary, self.snapshot, self.output, 6, "full", None, before),
                       capture_output=True, timeout=15, check=True)
        self.assertTrue(ae.valid_frame(self.output / "frame_0006.png", "PNG"))
        self.assertEqual(record.read_text(), str(self.root / "delivery-0006.png"))

    def test_failed_or_invalid_frame_has_no_completion_record(self):
        command = ae.batch_args(self.binary, self.snapshot, self.output, [1, 3], "PNG", None)
        failed = subprocess.run(command, env={**os.environ, "TEST_AERENDER_MODE": "error"},
                                capture_output=True, timeout=15)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIsNotNone(ae.read_progress(self.output, 1))
        self.assertIsNone(ae.read_progress(self.output, 3))
        bad_frame = ae.batch_args(self.binary, self.snapshot, self.output, [5], "PNG", None)
        failed = subprocess.run(bad_frame, env={**os.environ, "TEST_AERENDER_MODE": "corrupt"},
                                capture_output=True, timeout=15)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIsNone(ae.read_progress(self.output, 5))
        self.assertFalse((self.output / "frame_0005.png").exists())

    @unittest.skipIf(os.name == "nt", "The controlled fixture uses a POSIX executable")
    def test_abort_kills_the_aerender_child(self):
        ready, late = self.root / "ready", self.root / "late"
        command = ae.batch_args(self.binary, self.snapshot, self.output, [1], "PNG", None)
        env = {**os.environ, "TEST_AERENDER_MODE": "hang", "TEST_AERENDER_READY": str(ready),
               "TEST_AERENDER_LATE": str(late)}
        with patch.object(render_modules, "renderer", ae):
            with render_modules.start_render_process(command, env=env, stdout=subprocess.PIPE,
                                                     stderr=subprocess.STDOUT) as process:
                try:
                    deadline = time.monotonic() + 5
                    while not ready.exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(ready.exists())
                finally:
                    render_modules.stop_render_process(process)
                # The child inherited the pipe. EOF requires both processes to exit.
                process.communicate(timeout=2)
                self.assertNotEqual(process.returncode, 0)
        self.assertFalse(late.exists())
        self.assertIsNone(ae.read_progress(self.output, 1))

    @unittest.skipUnless(sys.platform == "darwin", "Pilot process entry points are exercised on macOS CI")
    def test_submitter_manager_and_paired_worker_deliver_a_stepped_sequence(self):
        project_root = Path(__file__).resolve().parents[1]
        environment = {**os.environ, "QUEUETIE_RENDERER_MODULE": "render_modules.after_effects",
                       "QUEUETIE_DATA": str(self.root / "queue")}

        def launch(script, *args, **extra_environment):
            path = self.root / f"{script}.log"
            with path.open("w") as stream:
                process = subprocess.Popen([sys.executable, "-B", str(project_root / script), *args],
                                           env={**environment, **extra_environment},
                                           stdout=stream, stderr=subprocess.STDOUT)

            def cleanup():
                if process.poll() is None:
                    process.send_signal(signal.SIGINT)
                    try:
                        process.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            self.addCleanup(cleanup)
            return path

        def wait_for(check):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if result := check():
                    return result
                time.sleep(0.1)
            self.fail("\n".join(log.read_text(errors="replace")[-2000:] for log in self.root.glob("*.log")))

        log = launch("queuetie.py", "--renderer-executable", self.binary, "--port", "0",
                     "--worker-bind", "127.0.0.1", "--worker-port", "0")
        base = wait_for(lambda: re.search(r"queuetie is running at (http://127\.0\.0\.1:\d+)", log.read_text()))[1]

        def request(route, action=None):
            headers, data = ({"X-Queuetie-Action": action}, b"") if action else ({}, None)
            with urlopen(Request(base + route, data=data, headers=headers), timeout=5) as response:
                return json.load(response)

        link = request("/pair-worker", "pair")["link"]
        worker_url, secret = link.split("/#", 1)
        launch("lan.py", worker_url, "--renderer-executable", self.binary, QUEUETIE_WORKER_KEY=secret)
        wait_for(lambda: request("/workers")["lan_online"])
        self.assertTrue(request("/workstation?action=pause", "workstation")["paused"])
        request("/render-settings?value=4", "settings")
        destination = self.output / "pilot-####.png"
        result = subprocess.run([sys.executable, "-B", str(project_root / "submit.py"), self.project,
                                 "--manager", base, "--aerender", self.binary, "--queue-item", "2",
                                 "--confirm-pilot-project", "--start", "1", "--end", "3", "--step", "2",
                                 "--output", destination], env=environment, check=True, capture_output=True,
                                text=True, timeout=15)
        job_id = result.stdout.strip()
        def finished():
            return next((job for job in request("/jobs") if job["id"] == job_id
                         and job["state"] in ("Complete", "Failed")), None)
        self.assertEqual(wait_for(finished)["state"], "Complete")
        images = sorted(self.output.glob("*.png"))
        self.assertEqual([image.name for image in images], ["pilot-0001.png", "pilot-0003.png"])
        with urlopen(base + f"/files/{job_id}/frame_0001.png", timeout=5) as response:
            self.assertEqual(response.read(), images[0].read_bytes())

        def native_submit(data, **overrides):
            params = dict(renderer="after-effects", renderer_version="26.5.0", native_project=1,
                          confirm_pilot_project=1, queue_item=2, name="ScriptUI", start=1,
                          end=3, step=2, priority=1, batch_size=2)
            url = base + "/jobs?" + urlencode(params | overrides)
            request = Request(url, data=data, headers={"Content-Type": "application/octet-stream"})
            with urlopen(request, timeout=5) as response:
                self.assertEqual(response.status, 201)
                return json.load(response)["id"]

        for data, overrides in ((b"not an AEP file", {}), (AEP, {"confirm_pilot_project": 0}),
                                (AEP, {"queue_item": 0}), (AEP, {"renderer_version": "25.1.0"})):
            with self.subTest(data=data, overrides=overrides), self.assertRaises(HTTPError) as rejected:
                native_submit(data, **overrides)
            self.assertEqual(rejected.exception.code, 400)
            rejected.exception.close()
        job_id = native_submit(AEP)
        job = wait_for(finished)
        self.assertEqual((job["state"], job["batch_size"], job["priority"]), ("Complete", 2, 1))
        with ZipFile(self.root / "queue" / job_id / ae.PROJECT_FILENAME) as archive:
            self.assertEqual(archive.read(ae.AEP_NAME), AEP)
            self.assertEqual(ae.manifest(archive), 2)


if __name__ == "__main__":
    unittest.main()
