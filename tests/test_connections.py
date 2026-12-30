"""Trusted relocation uses synthetic credentials, hosts and disposable queues."""
from io import BytesIO
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import lan
import test_farm


class ResolverTest(unittest.TestCase):
    def setUp(self):
        self.resolver = lan.ConnectionResolver("https://127.0.0.1:1", "fixture-secret", "a" * 32, "b" * 64)
        self.data = {"version": 1, "queue_id": "c" * 32, "instance_id": "d" * 32,
                     "worker": "https://127.0.0.1:2", "team": "https://127.0.0.1:3"}

    def test_existing_pin_bootstraps_missing_queue_id_and_saves_before_using_route(self):
        callback = Mock()
        self.resolver.on_resolved = callback
        with patch.object(self.resolver, "describe", side_effect=[OSError(), self.data]), \
                patch.object(lan, "discover_recovery_hosts", return_value=[self.data["worker"]]):
            self.assertTrue(self.resolver.recover())
        callback.assert_called_once_with(self.data)
        self.assertEqual(self.resolver.endpoint, self.data["worker"])
        self.assertEqual(self.resolver.queue_id, self.data["queue_id"])

    def test_failed_atomic_save_keeps_previous_route_and_identity(self):
        self.resolver.on_resolved = Mock(side_effect=OSError("disk full"))
        with patch.object(self.resolver, "describe", return_value=self.data):
            self.assertFalse(self.resolver.recover())
        self.assertEqual(self.resolver.endpoint, "https://127.0.0.1:1")
        self.assertEqual(self.resolver.queue_id, "")

    def test_cloned_hosts_are_ambiguous_but_two_interfaces_of_same_process_are_routes(self):
        for clone in (True, False):
            other = self.data | {"worker": "https://127.0.0.1:4", "instance_id": "e" * 32 if clone else "d" * 32}
            self.resolver.next_probe = 0
            with patch.object(self.resolver, "describe", side_effect=[OSError(), self.data, other]), \
                    patch.object(lan, "discover_recovery_hosts", return_value=[self.data["worker"], other["worker"]]):
                self.assertEqual(self.resolver.recover(), not clone)

    def test_unpinned_and_disabled_connections_never_discover(self):
        for pin, enabled in (("", "1"), ("b" * 64, "0")):
            with patch.dict(os.environ, QUEUETIE_RECOVERY=enabled), patch.object(lan, "discover_recovery_hosts") as discover:
                resolver = lan.ConnectionResolver("http://127.0.0.1:1", "fixture", "a" * 32, pin)
                self.assertFalse(resolver.recover())
                discover.assert_not_called()

    def test_pinned_legacy_host_keeps_original_route_until_host_upgrade(self):
        legacy = HTTPError(self.resolver.endpoint + "/connection", 404, "older host", {}, BytesIO())
        with patch.object(self.resolver, "describe", side_effect=legacy), \
                patch.object(lan, "discover_recovery_hosts") as discover:
            self.assertFalse(self.resolver.recover())
            self.assertTrue(self.resolver.legacy_host)
            self.assertEqual(self.resolver.endpoint, "https://127.0.0.1:1")
            discover.assert_not_called()
        self.resolver.next_probe = 0
        with patch.object(self.resolver, "describe", return_value=self.data):
            self.assertTrue(self.resolver.recover())
            self.assertFalse(self.resolver.legacy_host)

    def test_repeated_failures_are_throttled_and_shutdown_suppresses_recovery(self):
        with patch.object(self.resolver, "describe", side_effect=OSError()), \
                patch.object(lan, "discover_recovery_hosts", return_value=[]) as discover:
            self.assertFalse(self.resolver.recover())
            self.assertFalse(self.resolver.recover())
            discover.assert_called_once()
        self.resolver.shutdown = threading.Event()
        self.resolver.shutdown.set()
        with patch.object(self.resolver, "describe") as describe:
            self.assertFalse(self.resolver.recover(force=True))
            describe.assert_not_called()

    def test_mutations_are_not_replayed_and_revocation_does_not_trigger_discovery(self):
        for error, recoveries in ((OSError("lost reply"), 1),
                                  (HTTPError("https://127.0.0.1:1", 403, "revoked", {}, BytesIO()), 0)):
            request = Request("https://127.0.0.1:1/jobs", data=b"scene")
            open_request = Mock(side_effect=error)
            with patch.object(lan, "worker_endpoint", return_value=open_request), \
                    patch.object(self.resolver, "recover") as recover:
                with self.assertRaises(type(error)):
                    self.resolver.open(request, timeout=1)
                self.assertEqual(open_request.call_count, 1)
                self.assertEqual(recover.call_count, recoveries)

    def test_descriptor_rejects_mismatched_queue_and_invalid_service_port(self):
        self.resolver.queue_id = "f" * 32
        for update in ({}, {"queue_id": "f" * 32, "team_port": "8765"},
                       {"queue_id": "f" * 32, "team_port": True}):
            descriptor = {"version": 1, "queue_id": "c" * 32, "instance_id": "d" * 32, "team_port": 8765} | update
            response = BytesIO(json.dumps(descriptor).encode())
            response.headers = {}
            with patch.object(lan, "worker_endpoint", return_value=lambda *a, **k: response):
                with self.assertRaises(ValueError):
                    self.resolver.describe(self.data["worker"])

    def test_discovery_separates_recovery_from_new_pairing_and_reads_live_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            stop = threading.Event()
            current = [12345]
            responder = threading.Thread(target=lan.answer_discovery,
                args=(listener, "https://127.0.0.1:1/", stop),
                kwargs={"recovery": lambda peer: current[0], "pairing_enabled": lambda: False})
            responder.start()
            try:
                self.assertEqual(lan.discover_pairing_hosts("127.0.0.1", port), [])
                self.assertEqual(lan.discover_recovery_hosts("127.0.0.1", port), ["https://127.0.0.1:12345"])
                current[0] = 12346
                self.assertEqual(lan.discover_recovery_hosts("127.0.0.1", port), ["https://127.0.0.1:12346"])
            finally:
                stop.set()
                responder.join(2)

    def test_interface_refresh_preserves_broker_credentials_and_explicit_binding(self):
        from queuetie import Pairing
        pairing = Pairing(None, 8766, "fixture-secret")
        old = Mock(server_port=8766)
        old.server_address = ("10.0.0.1", 8766)
        pairing.listener, pairing.listeners = old, {"10.0.0.1": old}
        fresh = Mock(server_port=8766)
        fresh.server_address = ("10.1.0.1", 8766)
        with patch("queuetie.private_interface_addresses", return_value=["10.1.0.1"]), \
                patch("queuetie.serve_workers", return_value=fresh) as serve:
            pairing.refresh_interfaces()
        self.assertIs(pairing.listener, fresh)
        self.assertIs(serve.call_args.args[3], pairing.broker)
        self.assertEqual(serve.call_args.args[2], "fixture-secret")
        old.shutdown.assert_called_once()
        old.server_close.assert_called_once()
        pairing.explicit_bind = "10.1.0.1"
        with patch("queuetie.private_interface_addresses", side_effect=AssertionError("Explicit bind changed")):
            self.assertEqual(pairing.interfaces(), ["10.1.0.1"])

    def test_network_monitor_retries_initial_bind_after_offline_start(self):
        from queuetie import Pairing
        pairing = Pairing(None, 8766, "fixture-secret")
        pairing.recovery_stop = Mock()
        pairing.recovery_stop.wait.side_effect = [False, False, True]
        with patch.object(pairing, "enable", side_effect=[OSError("offline"), None]) as enable:
            pairing.maintain_interfaces()
        self.assertEqual(enable.call_count, 2)

    def test_new_invite_for_same_verified_queue_preserves_saved_connection_id(self):
        from queuetie import Workstation
        with tempfile.TemporaryDirectory() as directory:
            station = Workstation(Path(directory) / "workstation.json", "fixture-renderer", "CPU", "1")
            queue = {"base": "http://127.0.0.1:1111", "session": "fixture", "pin": "", "queue_id": "c" * 32}
            with patch.object(station, "start"):
                station.change("join", "https://127.0.0.1:1112/#fixture&sha256=" + "b" * 64, queue, name="Studio")
                identifier = station.settings["active"]
                station.change("join", "https://127.0.0.1:2222/#fixture&sha256=" + "b" * 64,
                               queue | {"base": "http://127.0.0.1:2221"})
            self.assertEqual(station.settings["active"], identifier)
            self.assertEqual(list(station.settings["connections"]), [identifier])
            self.assertEqual(station.settings["connections"][identifier]["name"], "Studio")


class ConnectionFarmTest(unittest.TestCase):
    def setUp(self):
        self.farm = test_farm.FarmTest()
        self.addCleanup(self.farm.doCleanups)
        self.farm.setUp()

    def secure_host(self):
        f = self.farm
        settings = f.save_network({"automatic_https": True})["settings"]
        f.save_network(settings | {"discovery": False})
        f.stop_process(f.manager)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        f.manager = f.start_manager(bootstrap=f"import queuetie; queuetie.DISCOVERY_PORT={port}; queuetie.main()")
        return port

    def test_streamed_scene_submission_through_paired_workstation(self):
        f = self.farm
        self.secure_host()
        original_job = f.submit("Published before upload", end=1)
        f.until(lambda: f.job(original_job)["state"] == "Complete")
        frame = f.root / "queue" / original_job / "frame_0001.png"
        original = frame.read_bytes(), frame.stat().st_mtime_ns
        f.request("/workstation?action=pause", "workstation")
        base, token = f.request("/team/invite", "team", name="Submit fixture", role="artist", render="yes")["link"].split("/#", 1)
        with urlopen(Request(base + "/team/join", data=b"", headers={
                "X-Queuetie-Invite": token, "X-Queuetie-Workstation": "1"}), timeout=5) as response:
            joined = json.load(response)
        endpoint, secret, pin = lan.worker_pairing_details(joined["worker_link"])
        identity = "a" * 32
        descriptor = lan.ConnectionResolver(endpoint, secret, identity, pin).describe(endpoint)
        directory = f.root / "submit-workstation"
        directory.mkdir()
        queue = {"base": descriptor["team"], "session": joined["session"], "pin": pin,
                 "queue_id": descriptor["queue_id"]}
        record = {"name": "Fixture", "link": joined["worker_link"], "queue": queue}
        (directory / "workstation.json").write_text(json.dumps({"identity": identity,
            "link": joined["worker_link"], "queue": queue, "paused": True,
            "connections": {"saved": record}, "active": "saved", "next": None}))
        process = f.process("queuetie.py", "--blender", f.blender, "--port", "0",
                            extra_env={"QUEUETIE_DATA": str(directory)})
        station = process.stdout.readline().strip().split()[-1]
        with urlopen(station + "/render-settings?summary=1", timeout=5) as response:
            self.assertIn("upload_policy", json.load(response))
        scene = f.root / "streamed.blend"
        scene.write_bytes(b"disposable streamed scene" * 700000)
        length = scene.stat().st_size
        with urlopen(Request(station + "/upload-check?bytes=" + str(length), data=b"",
                            headers={"X-Queuetie-Action": "upload-check"}), timeout=5) as response:
            self.assertTrue(json.load(response)["ok"])
        with scene.open("rb") as source:
            request = Request(station + "/jobs?name=Streamed&start=1&end=1", data=source,
                headers={"Content-Type": "application/octet-stream", "Content-Length": str(length)})
            with urlopen(request, timeout=10) as response:
                identifier = json.load(response)["id"]
        self.assertEqual((f.root / "queue" / identifier / "scene.blend").read_bytes(), scene.read_bytes())
        self.assertFalse((directory / identifier).exists())
        self.assertEqual(f.job(identifier)["state"], "Queued")
        f.request("/workstation?action=resume", "workstation")
        f.until(lambda: f.job(identifier)["state"] == "Complete")
        self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), original)

    def test_already_stale_team_record_recovers_identity_membership_and_render_after_upgrade(self):
        f = self.farm
        discovery_port = self.secure_host()
        invite = f.request("/team/invite", "team", name="Fixture artist", role="artist", render="yes")["link"]
        base, token = invite.split("/#", 1)
        with urlopen(Request(base + "/team/join", data=b"", headers={
                "X-Queuetie-Invite": token, "X-Queuetie-Workstation": "1"}), timeout=5) as response:
            joined = json.load(response)
        endpoint, secret, pin = lan.worker_pairing_details(joined["worker_link"])
        identity = "a" * 32
        data = lan.ConnectionResolver(endpoint, secret, identity, pin).describe(endpoint)
        self.assertEqual(lan.discover_recovery_hosts("127.0.0.1", discovery_port), [endpoint])
        self.assertEqual(lan.discover_pairing_hosts("127.0.0.1", discovery_port), [])
        self.assertFalse(f.request("/network-settings")["discovery_active"])
        directory = f.root / "relocating-workstation"
        directory.mkdir()
        old_link = "https://127.0.0.1:1/#" + joined["worker_link"].split("#", 1)[1]
        queue = {"base": "http://127.0.0.1:2", "session": joined["session"], "pin": ""}
        record = {"name": "Fixture studio", "link": old_link, "queue": queue}
        path = directory / "workstation.json"
        path.write_text(json.dumps({"identity": identity, "link": old_link, "queue": queue,
            "paused": False, "connections": {"saved": record}, "active": "saved", "next": None}))
        bootstrap = f"import lan; lan.discover_recovery_hosts=lambda: [{endpoint!r}]; import queuetie; queuetie.main()"
        process = f.process("queuetie.py", "--blender", f.blender, "--port", "0", bootstrap=bootstrap,
                            extra_env={"QUEUETIE_DATA": str(directory)})
        workstation = process.stdout.readline().strip().split()[-1]
        started = time.monotonic()
        saved = f.until(lambda: (value if (value := json.loads(path.read_text()))["queue"]["base"].startswith("https:") else None))
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(saved["identity"], identity)
        self.assertEqual(saved["active"], "saved")
        self.assertEqual(list(saved["connections"]), ["saved"])
        self.assertEqual(saved["queue"]["session"], joined["session"])
        self.assertEqual(saved["connections"]["saved"]["queue_id"], data["queue_id"])
        self.assertEqual(len(f.request("/team/members")), 1)
        f.request("/workstation?action=pause", "workstation")
        with urlopen(Request(workstation + "/jobs?name=Relocated&start=1&end=1", data=b"disposable scene",
                             headers={"Content-Type": "application/octet-stream"}), timeout=5) as response:
            job = json.load(response)["id"]
        f.until(lambda: f.job(job)["state"] == "Complete")
        frame = f.root / "queue" / job / "frame_0001.png"
        original = frame.read_bytes(), frame.stat().st_mtime_ns
        f.stop_process(process)
        process = f.process("queuetie.py", "--blender", f.blender, "--port", "0", bootstrap=bootstrap,
                            extra_env={"QUEUETIE_DATA": str(directory)})
        workstation = process.stdout.readline().strip().split()[-1]
        f.until(lambda: any(worker["online"] for worker in f.request("/workers")["workers"]))
        self.assertEqual((frame.read_bytes(), frame.stat().st_mtime_ns), original)
        with urlopen(workstation + "/jobs", timeout=5) as response:
            self.assertEqual(json.load(response)[0]["id"], job)
        member = f.request("/team/members")[0]
        f.request("/team/revoke", "team", id=member["id"])
        with self.assertRaises(HTTPError) as rejected:
            urlopen(workstation + "/jobs", timeout=5)
        self.assertEqual(rejected.exception.code, 403)
        rejected.exception.close()

    def test_wrong_certificate_gets_no_worker_credential(self):
        f = self.farm
        self.secure_host()
        endpoint, secret, pin = lan.worker_pairing_details(f.request("/pair-worker", "pair")["link"])
        resolver = lan.ConnectionResolver(endpoint, secret, "a" * 32, "0" * 64)
        with patch.object(lan, "discover_recovery_hosts", return_value=[endpoint]):
            self.assertFalse(resolver.recover())
        self.assertFalse(f.request("/workers")["workers"])
        correct = lan.ConnectionResolver(endpoint, secret, "b" * 32, pin)
        self.assertTrue(correct.recover())  # Wrong-pin probe did not consume/bind the token.

    def test_running_client_recovers_new_port_with_original_credential_after_host_restart(self):
        f = self.farm
        self.secure_host()
        endpoint, secret, pin = lan.worker_pairing_details(f.request("/pair-worker", "pair")["link"])
        resolver = lan.ConnectionResolver(endpoint, secret, "a" * 32, pin)
        self.assertTrue(resolver.recover())
        queue_id = resolver.queue_id
        f.stop_process(f.manager)
        f.manager = f.start_manager()
        self.assertNotEqual(endpoint, f.worker_url)
        resolver.next_probe = 0
        request = Request(endpoint + "/connection", headers={
            "Authorization": "Bearer " + secret, "X-Queuetie-Worker": "a" * 32})
        with patch.object(lan, "discover_recovery_hosts", return_value=[f.worker_url]):
            with self.assertRaises(OSError):
                resolver.open(request, timeout=1)
            with resolver.open(request, timeout=2) as response:
                self.assertEqual(json.load(response)["queue_id"], queue_id)
        self.assertEqual(resolver.endpoint, f.worker_url)
        self.assertEqual(resolver.queue_id, queue_id)


if __name__ == "__main__":
    unittest.main()
