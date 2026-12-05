"""Integration checks with a synthetic Blender executable and a disposable queue."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PROJECT = Path(__file__).resolve().parents[1]
FAKE_BLENDER = r"""
import pathlib
import struct
import sys
import time
import zlib

args = sys.argv
if "--version" in args:
    print("Blender 5.2.3")
    sys.exit(0)

values = lambda option: args[args.index(option) + 1]
frame = int(values("--render-frame"))
path = pathlib.Path(values("--render-output").replace("####", f"{frame:04d}") + ".png")
time.sleep(0.65)
def chunk(kind, data):
    payload = kind + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload))
image = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
image += chunk(b"IDAT", zlib.compress(b"\x00\x82\x92\xa2")) + chunk(b"IEND", b"")
path.write_bytes(image)
"""


class ListenerTest(unittest.TestCase):
    def test_numeric_listener_binds_without_reverse_dns(self):
        sys.path.insert(0, str(PROJECT))
        from lan import RenderHTTPServer, WorkerHandler

        with patch("socket.getfqdn", side_effect=AssertionError("Reverse DNS during bind")):
            with RenderHTTPServer(("127.0.0.1", 0), WorkerHandler) as listener:
                self.assertEqual(listener.server_name, "127.0.0.1")
                self.assertGreater(listener.server_port, 0)


class FarmTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        blender = self.root / "blender"
        blender.write_text(f"#!{sys.executable}\n" + FAKE_BLENDER, encoding="utf-8")
        blender.chmod(0o755)
        self.blender = str(blender)
        self.environment = {**os.environ, "QUEUETIE_DATA": str(self.root / "queue")}
        self.log = (self.root / "test.log").open("w+", encoding="utf-8")
        self.addCleanup(self.log.close)
        self.gateway_headers = {}
        self.manager = self.start_manager()

    def start_manager(self):
        manager = self.process("queuetie.py", "--blender", self.blender, "--port", "0",
                               "--worker-bind", "127.0.0.1", "--worker-port", "0")
        line = manager.stdout.readline().strip()
        if not line:
            self.log.seek(0)
            self.fail(self.log.read()[-4000:])
        self.base = line.split()[-1]
        link = self.request("/pair-worker", "pair")["link"]
        self.worker_url, self.key = link.split("/#", 1)
        return manager

    def process(self, script, *args, extra_env=None):
        process = subprocess.Popen(
            [sys.executable, PROJECT / script, *args],
            stdout=subprocess.PIPE if script == "queuetie.py" else self.log,
            stderr=self.log, env={**self.environment, **(extra_env or {})}, text=True,
        )
        self.addCleanup(self.stop_process, process)
        return process

    @staticmethod
    def stop_process(process):
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if process.stdout:
            process.stdout.close()

    def request(self, path, command=None, **params):
        headers = dict(self.gateway_headers)
        if command:
            headers["X-Queuetie-Action"] = command
        body = b"" if command else None
        if command == "submit":
            headers["Content-Type"] = "application/octet-stream"
            headers.pop("X-Queuetie-Action", None)
            body = b"disposable test scene"
        url = self.base + path + ("?" + urlencode(params) if params else "")
        with urlopen(Request(url, data=body, headers=headers), timeout=5) as response:
            return json.load(response)

    def submit(self, name, end=4, step=1, start=1):
        return self.request("/jobs", "submit", name=name, start=start, end=end, step=step)["id"]

    def job(self, identifier):
        return next(job for job in self.request("/jobs") if job["id"] == identifier)

    def until(self, condition, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = condition()
            if value:
                return value
            time.sleep(.15)
        self.log.seek(0)
        self.fail(self.log.read()[-4000:])

    def test_colorbars_module_submits_renders_and_delivers_without_blender(self):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars",
                                QUEUETIE_DATA=str(self.root / "colorbars-queue"))
        self.blender = sys.executable
        self.manager = self.start_manager()
        self.process("lan.py", self.worker_url, "--renderer-executable", sys.executable,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.request("/workers")["lan_online"])
        self.assertEqual(self.request("/workers")["renderer_id"], "colorbars")
        self.request("/render-settings", "settings", value=4)
        project = self.root / "bars.json"
        project.write_text('{"width": 64, "height": 36}', encoding="utf-8")
        destination = self.root / "delivery" / "bars-####.png"
        result = subprocess.run([sys.executable, PROJECT / "submit.py", project, "--manager", self.base,
                                 "--end", "8", "--output", destination],
                                env=self.environment, check=True, text=True, capture_output=True, timeout=8)
        job = result.stdout.strip()
        terminal = self.until(lambda: (entry if (entry := self.job(job))["state"] in ("Complete", "Failed") else None))
        folder = self.root / "colorbars-queue" / job
        self.assertEqual(terminal["state"], "Complete", (terminal, (folder / "render.log").read_text()))
        self.assertTrue((folder / "scene.json").is_file())
        self.assertIn("rendered by LAN worker", (folder / "render.log").read_text())
        self.assertEqual(len(self.job(job)["frames"]), 8)
        first = (destination.parent / "bars-0001.png").read_bytes()
        last = (destination.parent / "bars-0008.png").read_bytes()
        second = (destination.parent / "bars-0002.png").read_bytes()
        self.assertEqual(first[:8], b"\x89PNG\r\n\x1a\n")
        self.assertNotEqual(first, second)
        self.assertEqual(first, last)
        self.assertFalse(list(folder.glob("frame_*.png")))
        with urlopen(self.base + f"/files/{job}/frame_0001.png", timeout=5) as response:
            self.assertEqual(response.read(), first)

    def test_distributed_job_keeps_fixed_task_sizes_on_manager_and_worker(self):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars",
                                QUEUETIE_DATA=str(self.root / "fixed-tasks"))
        self.blender = sys.executable
        self.manager = self.start_manager()
        self.process("lan.py", self.worker_url, "--renderer-executable", sys.executable,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.request("/workers")["lan_online"])
        self.request("/render-settings", "settings", value=20)
        scene = self.root / "fixed.json"
        scene.write_text('{"width": 16, "height": 16}', encoding="utf-8")
        submitted = subprocess.run([sys.executable, PROJECT / "submit.py", scene, "--manager", self.base,
                                    "--start", "0", "--end", "42"], env=self.environment,
                                   check=True, text=True, capture_output=True, timeout=8)
        job = submitted.stdout.strip()
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=22)
        progress = self.request("/job-progress", id=job)
        self.assertEqual([(task["start"], task["end"], task["completed"]) for task in progress["tasks"]],
                         [(0, 19, 20), (20, 39, 20), (40, 42, 3)])
        attempts = self.request("/attempts", id=job)
        packages = [json.loads(row["frames"]) for row in attempts if len(json.loads(row["frames"])) > 1]
        self.assertEqual(sorted(packages), [list(range(20)), list(range(20, 40)), list(range(40, 43))])
        local_batches = [row for row in attempts if row["executor"] == "Manager"]
        self.assertTrue(local_batches)
        self.assertTrue(all(len(json.loads(row["frames"])) > 1 for row in local_batches))
        self.assertEqual(len(progress["machines"]), 2)

    def test_progress_and_delete_preserve_external_outputs(self):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_RENDERER_MODULE="render_modules.colorbars",
                                QUEUETIE_DATA=str(self.root / "delivery-queue"))
        self.blender = sys.executable
        self.manager = self.start_manager()
        paused = self.request("/workstation?action=pause", "workstation")
        self.assertTrue(paused["paused"])
        destination = self.root / "delivered" / "frame_####.png"
        project = self.root / "bars.json"
        project.write_text('{"width": 64, "height": 36}', encoding="utf-8")
        submitted = subprocess.run([sys.executable, PROJECT / "submit.py", project, "--manager", self.base,
                                    "--start", "0", "--end", "2", "--output", destination],
                                   env=self.environment, check=True, text=True, capture_output=True, timeout=8)
        job = submitted.stdout.strip()
        before = self.request("/job-progress", id=job)
        self.assertEqual(before["waiting"], [0, 1, 2])
        self.assertEqual(before["completed"], 0)
        self.request("/workstation?action=resume", "workstation")
        self.until(lambda: self.job(job)["state"] == "Complete")
        after = self.request("/job-progress", id=job)
        self.assertEqual(after["waiting"], [])
        self.assertEqual(after["machines"][0]["completed"], 3)
        output = destination.parent / "frame_0000.png"
        self.assertTrue(output.is_file())
        self.assertTrue(self.request("/delete-job", "delete", id=job)["ok"])
        self.assertFalse((self.root / "delivery-queue" / job).exists())
        self.assertFalse(self.request("/jobs"))
        self.assertTrue(output.is_file())

    def test_a_legacy_linked_file_flag_does_not_block_worker_rendering(self):
        self.request("/workstation?action=pause", "workstation")
        system = "macos" if sys.platform == "darwin" else "linux"
        job = self.request("/jobs", "submit", name="Linked assets", start=0, end=1,
                           source_file=str(self.root / "source.blend"), source_system=system,
                           local_assets=1, asset_platforms="")["id"]
        metadata = self.root / "queue" / job / "assets.json"
        assets = json.loads(metadata.read_text(encoding="utf-8"))
        self.assertNotIn("local_only", assets)
        # Simulate a queue entry saved by the previous manager.
        assets.update(local_only=True, platforms=[])
        metadata.write_text(json.dumps(assets), encoding="utf-8")

        self.process("lan.py", self.worker_url, "--blender", self.blender,
                     extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: self.job(job)["state"] == "Complete")
        log = (metadata.parent / "render.log").read_text(encoding="utf-8")
        self.assertIn("rendered by LAN worker", log)

    def test_multiple_workers_and_unique_frames(self):
        for _ in range(2):
            self.process("lan.py", self.worker_url, "--blender", self.blender,
                         extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: len(self.request("/workers")["workers"]) == 2)
        job = self.submit("distributed", start=0, end=8, step=2)
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(self.job(job)["frames"], [f"frame_{frame:04d}.png" for frame in range(0, 9, 2)])
        log = (self.root / "queue" / job / "render.log").read_text()
        self.assertGreaterEqual(log.count("rendered by LAN worker"), 2)
        self.assertIn("local Cycles device request", log)

    def test_disconnected_worker_falls_back_to_manager(self):
        class WorkerClient:
            def claim(client):
                request = Request(self.worker_url + "/claim", headers={"Authorization": "Bearer " + self.key})
                with urlopen(request, timeout=5) as response:
                    return json.load(response) if response.status == 200 else None

        worker = WorkerClient()
        self.assertIsNone(worker.claim())
        job = self.submit("recover", end=2)
        assignment = self.until(worker.claim)
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=28)
        self.assertEqual(len(self.job(job)["frames"]), 2)
        late_result = Request(self.worker_url + "/frame/" + assignment["token"], data=b"late",
                              headers={"Authorization": "Bearer " + self.key})
        with self.assertRaises(HTTPError) as rejected:
            urlopen(late_result, timeout=5)
        self.assertEqual(rejected.exception.code, 410)
        rejected.exception.close()

    def test_reassign_preserves_published_frames(self):
        for _ in range(2):
            self.process("lan.py", self.worker_url, "--blender", self.blender,
                         extra_env={"QUEUETIE_WORKER_KEY": self.key})
        self.until(lambda: len(self.request("/workers")["workers"]) == 2)
        worker = self.request("/workers")["workers"][0]["id"]
        job = self.submit("reassign", end=10)
        before = self.until(lambda: self.job(job)["frames"])
        self.request("/queue-action", "queue", id=job, action="assign", value=worker)
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=25)
        result = self.job(job)
        self.assertEqual(result["worker_target"], worker)
        self.assertTrue(set(before).issubset(result["frames"]))
        self.assertEqual(len(result["frames"]), 10)

    def test_roles_and_revocable_worker_pairing(self):
        self.stop_process(self.manager)
        self.environment.update(QUEUETIE_GATEWAY_KEY="test-gateway-secret-32-characters",
                                QUEUETIE_STRICT_PAIRING="1")
        self.gateway_headers = {"X-Queuetie-Gateway": self.environment["QUEUETIE_GATEWAY_KEY"],
                                "X-Queuetie-User": "test-operator", "X-Queuetie-Role": "admin"}
        self.manager = self.start_manager()
        worker_headers = {"Authorization": "Bearer " + self.key, "X-Queuetie-Worker": "test-worker"}
        with urlopen(Request(self.worker_url + "/claim", headers=worker_headers), timeout=5) as response:
            self.assertEqual(response.status, 204)
        self.gateway_headers["X-Queuetie-Role"] = "viewer"
        self.assertEqual(self.request("/workers")["role"], "viewer")
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/scratch", "scratch", days=1, clean=1)
        self.assertEqual(forbidden.exception.code, 403)
        forbidden.exception.close()
        self.gateway_headers["X-Queuetie-Role"] = "artist"
        with self.assertRaises(HTTPError) as forbidden:
            self.request("/pair-worker", "pair")
        self.assertEqual(forbidden.exception.code, 403)
        forbidden.exception.close()
        self.gateway_headers["X-Queuetie-Role"] = "admin"
        self.assertEqual(self.request("/revoke-worker", "worker", id="test-worker")["revoked"], 1)
        with self.assertRaises(HTTPError) as revoked:
            urlopen(Request(self.worker_url + "/claim", headers=worker_headers), timeout=5)
        self.assertEqual(revoked.exception.code, 403)
        revoked.exception.close()

    def test_asset_folder_browser_lists_readable_local_directories(self):
        mount = self.root / "Studio"
        (mount / "Assets").mkdir(parents=True)
        (mount / "scene.blend").write_bytes(b"example")
        data = self.request("/asset-folders", folder=str(mount))
        self.assertEqual(data["folders"], [str(mount / "Assets")])
        self.assertEqual(data["parent"], str(self.root))
        with self.assertRaises(HTTPError) as missing:
            self.request("/asset-folders", folder=str(mount / "Missing"))
        self.assertEqual(missing.exception.code, 400)
        missing.exception.close()

    def test_a_workstation_runs_the_dashboard_and_helps_another_queue(self):
        second = self.process("queuetie.py", "--blender", self.blender, "--port", "0",
                              extra_env={"QUEUETIE_DATA": str(self.root / "other-workstation")})
        workstation = second.stdout.readline().strip().split()[-1]

        def configure(action, body=b""):
            request = Request(f"{workstation}/workstation?action={action}", data=body,
                              headers={"X-Queuetie-Action": "workstation"})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        link = self.request("/team/invite", "team", name="Artist", role="artist", render="yes")["link"]
        self.assertTrue(configure("join-team", link.encode())["shared_queue"])
        workers = self.until(lambda: [entry for entry in self.request("/workers")["workers"] if entry["online"]])
        self.assertTrue(workers[0]["batched"])
        self.assertTrue(self.request("/workstation?action=pause", "workstation")["paused"])
        submission = Request(workstation + "/jobs?name=Workstation&start=0&end=1",
                             data=b"disposable test scene", headers={"Content-Type": "application/octet-stream"})
        with urlopen(submission, timeout=5) as response:
            job = json.load(response)["id"]
        self.until(lambda: self.job(job)["state"] == "Complete")
        log = (self.root / "queue" / job / "render.log").read_text()
        self.assertIn("rendered by LAN worker", log)
        with urlopen(workstation + "/jobs", timeout=5) as response:
            self.assertEqual([entry["id"] for entry in json.load(response)], [job])
        self.assertTrue(configure("pause")["shared_queue"])
        queued = self.submit("Waiting for resume", end=1)
        time.sleep(2)
        self.assertFalse(self.job(queued)["frames"])
        self.assertFalse(configure("resume")["paused"])
        self.until(lambda: self.job(queued)["state"] == "Complete")
        self.request("/team/stop", "team")
        with self.assertRaises(HTTPError) as disconnected:
            urlopen(workstation + "/workers", timeout=5)
        self.assertEqual(disconnected.exception.code, 502)
        disconnected.exception.close()
        with urlopen(workstation + "/health", timeout=5) as response:
            self.assertTrue(json.load(response)["ready"])
        self.assertFalse(configure("leave")["helping"])
        self.assertTrue(configure("pause")["paused"])
        self.assertFalse(configure("resume")["paused"])

    def test_team_invites_apply_roles_to_the_same_queue(self):
        def join(role):
            invite = self.request("/team/invite", "team", name=role, role=role)["link"]
            base, token = invite.split("/#", 1)
            request = Request(base + "/team/join", data=b"", headers={"X-Queuetie-Invite": token})
            with urlopen(request, timeout=5) as response:
                cookie = response.headers["Set-Cookie"].split(";", 1)[0]
            with self.assertRaises(HTTPError) as reused:
                urlopen(request, timeout=5)
            self.assertEqual(reused.exception.code, 403)
            reused.exception.close()
            return base, cookie

        def remote(base, cookie, route, action=None):
            headers = {"Cookie": cookie}
            if action:
                headers["X-Queuetie-Action"] = action
            request = Request(base + route, headers=headers, data=b"" if action else None)
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        viewer, viewer_cookie = join("viewer")
        artist, artist_cookie = join("artist")
        job = self.submit("Team test", end=30)
        self.assertIn(job, {entry["id"] for entry in remote(viewer, viewer_cookie, "/jobs")})
        self.assertEqual(remote(artist, artist_cookie, "/workers")["role"], "artist")
        route = f"/queue-action?id={job}&action=priority&value=1"
        with self.assertRaises(HTTPError) as denied:
            remote(viewer, viewer_cookie, route, "queue")
        self.assertEqual(denied.exception.code, 403)
        denied.exception.close()
        self.assertTrue(remote(artist, artist_cookie, route, "queue")["ok"])
        self.assertEqual(self.job(job)["priority"], 1)
        self.request("/team/stop", "team")

    def test_manager_restart_and_scratch_retention(self):
        job = self.submit("restart", end=6)
        self.until(lambda: self.job(job)["frames"])
        folder = self.root / "queue" / job
        frame = folder / self.job(job)["frames"][0]
        before = frame.stat().st_mtime_ns
        duplicate = self.process("queuetie.py", "--blender", self.blender, "--port", "0")
        self.assertEqual(duplicate.wait(timeout=5), 1)
        self.manager.kill()
        self.manager.wait()
        self.manager = self.start_manager()
        self.until(lambda: self.job(job)["state"] == "Complete")
        self.assertEqual(frame.stat().st_mtime_ns, before)
        self.assertTrue(any(entry["state"] == "Published" for entry in self.request("/attempts", id=job)))
        work = folder / "work-old"
        work.mkdir()
        scratch = work / "stale.bin"
        scratch.write_bytes(b"scratch")
        old = time.time() - 3 * 86400
        os.utime(scratch, (old, old))
        os.utime(work, (old, old))
        self.assertEqual(self.request("/scratch", "scratch", days=1, clean=1)["bytes"], 7)
        self.assertFalse(scratch.exists())
        self.assertTrue(frame.exists())
        self.assertTrue(self.request("/profiles"))
        self.assertIsNotNone(self.job(job)["recommended_batch"])

    def test_deferred_reassignment_finishes_current_frame(self):
        worker = self.process("lan.py", self.worker_url, "--blender", self.blender,
                              extra_env={"QUEUETIE_WORKER_KEY": self.key})
        worker_id = self.until(lambda: next((row["id"] for row in self.request("/workers")["workers"]), None))
        self.request("/worker-settings", "worker", id=worker_id, pool="Fast", drain=0)
        job = self.submit("deferred", end=5)
        self.until(lambda: self.job(job)["state"] == "Rendering")
        self.request("/queue-action", "queue", id=job, action="assign_after", value="pool:Fast")
        self.until(lambda: self.job(job)["state"] == "Complete", timeout=20)
        result = self.job(job)
        self.assertEqual(result["worker_target"], "pool:Fast")
        self.assertIsNone(result["next_worker"])
        self.assertEqual(len(result["frames"]), 5)

    def test_paused_frames_and_queue_priority(self):
        current = self.submit("in progress", end=18)
        self.until(lambda: self.job(current)["frames"])
        lower = self.submit("low", end=5)
        higher = self.submit("high", end=5)
        self.request("/queue-action", "queue", id=higher, action="priority", value=1)
        self.request("/queue-action", "queue", id=current, action="pause")
        self.until(lambda: self.job(higher)["state"] == "Rendering")
        self.assertEqual(self.job(lower)["state"], "Queued")
        saved = self.job(current)["frames"]
        self.assertTrue(saved)
        self.request("/stop", "stop", id=higher, state="Aborted")
        self.request("/stop", "stop", id=lower, state="Aborted")
        self.request("/queue-action", "queue", id=current, action="resume")
        self.until(lambda: self.job(current)["state"] == "Rendering")
        self.assertTrue(set(saved).issubset(self.job(current)["frames"]))
        self.request("/stop", "stop", id=current, state="Finished")
        self.assertEqual(self.job(current)["state"], "Finished")


if __name__ == "__main__":
    unittest.main()
