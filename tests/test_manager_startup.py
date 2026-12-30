"""Desktop liveness and concurrent-start ownership; only disposable locks/HTTP."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("desktop_startup_fixture", ROOT / "packaging/portable/desktop_update.py")
desktop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(desktop)
from queuetie import manager_lock, ManagerInUseError


class Health(BaseHTTPRequestHandler):
    body = {"ready": False}
    code = 503
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        self.send_response(self.code)
        self.end_headers()
        self.wfile.write(json.dumps(self.body).encode())
    def log_message(self, *args):
        pass


class ManagerStartupTest(unittest.TestCase):
    def server(self, handler=Health):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def test_busy_health_is_present_but_unrelated_http_is_not(self):
        server = self.server()
        self.assertTrue(desktop.manager_present(server.server_port))
        with patch.object(Health, "body", {"other": True}):
            self.assertFalse(desktop.manager_present(server.server_port))
        with patch.object(Health, "code", 500):
            self.assertFalse(desktop.manager_present(server.server_port))

    def test_lock_owner_with_busy_dashboard_is_reused_without_starting_child(self):
        server = self.server()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with manager_lock(root), patch.object(desktop.subprocess, "Popen") as launch:
                opened = []
                result = desktop.supervise(root, root, server.server_port, lambda runtime: [],
                                           on_ready=lambda: opened.append(True))
                self.assertEqual(result, 0)
                launch.assert_not_called()
                self.assertEqual(opened, [True])

    def test_second_start_waits_for_owner_to_bind(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with manager_lock(root), ExitStack() as stack:
                with patch.object(desktop, "manager_present", side_effect=[False, False, True]), patch.object(desktop.time, "sleep"):
                    self.assertFalse(desktop.acquire_manager(root, 1, stack))
            # The contender did not release the original owner's lock.
            with manager_lock(root):
                with self.assertRaises(ManagerInUseError):
                    with manager_lock(root):
                        pass

    def test_released_owner_allows_waiting_start_to_acquire(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            owner = ExitStack()
            owner.enter_context(manager_lock(root))
            self.addCleanup(owner.close)
            with ExitStack() as contender:
                with patch.object(desktop, "manager_present", return_value=False), patch.object(desktop.time, "sleep", side_effect=lambda delay: owner.close()):
                    self.assertTrue(desktop.acquire_manager(root, 1, contender))
                with self.assertRaises(ManagerInUseError):
                    with manager_lock(root):
                        pass

    def test_unresponsive_owner_is_bounded_and_never_touched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preserved = root / "preserved"
            preserved.write_bytes(b"existing queue content")
            with manager_lock(root), ExitStack() as stack:
                with patch.object(desktop, "manager_present", return_value=False):
                    with self.assertRaisesRegex(ManagerInUseError, "Your queue has not been changed"):
                        desktop.acquire_manager(root, 1, stack, timeout=0)
                self.assertEqual(preserved.read_bytes(), b"existing queue content")
                with self.assertRaises(ManagerInUseError):
                    with manager_lock(root):
                        pass

    def test_killed_owner_leaves_no_stale_lock_to_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = "from pathlib import Path; from queuetie import manager_lock; import time; "
            script += f"lock=manager_lock(Path({str(root)!r})); lock.__enter__(); print('held',flush=True); time.sleep(20)"
            process = subprocess.Popen([sys.executable, "-c", script], cwd=ROOT, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(process.stdout.readline().strip(), "held")
                with self.assertRaises(ManagerInUseError):
                    with manager_lock(root):
                        pass
                process.kill()
                process.wait(timeout=5)
                with manager_lock(root):
                    self.assertTrue((root / "manager.lock").exists())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                process.stdout.close()


if __name__ == "__main__":
    unittest.main()
