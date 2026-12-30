"""Private LAN worker transport and worker command."""
import argparse
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import subprocess
from dataclasses import dataclass, field
import hashlib
import hmac
import ipaddress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
import random
import select
import shutil
import socket
import ssl
from socketserver import TCPServer
import sys
import tempfile
import threading
import time
import weakref
from urllib.parse import unquote, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import HTTPHandler, HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import uuid4


from render_modules import (INDEPENDENT_FRAMES, SUPPORTED_PLATFORMS, read_progress, renderer, resolve_device,
                            start_render_process, stop_render_process)
import verified_assets
from asset_paths import PLATFORMS, dependency_key, platform_name

DEVICES, FORMATS = renderer.DEVICES, renderer.FORMATS
default_device = renderer.default_device
executable_version = renderer.executable_version
render_args, batch_args, valid_frame = renderer.render_args, renderer.batch_args, renderer.valid_frame
LEASE_SECONDS = 20
DEFERRED_LEASE_SECONDS = 30 * 60
UPLOAD_RETRY_SECONDS = 12
WORKER_PROTOCOL = 2
VERSION_PATTERN = re.compile(r"[0-9]+(?:\.[0-9]+){1,2}(?:[-+][A-Za-z0-9.-]+)?")
DISCOVERY_PORT = 8767
DESKTOP_QUERY = b"queuetie-discover-v2 "
DISCOVERY_PREFIX = b"queuetie-discover-v1 "
RECOVERY_QUERY = b"queuetie-recover-v1 "
DISCOVERY_NETWORKS = tuple(ipaddress.IPv4Network(network) for network in
                           ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"))


def private_discovery_peer(address):
    try:
        return any(ipaddress.IPv4Address(address) in network for network in DISCOVERY_NETWORKS)
    except ipaddress.AddressValueError:
        return False


def answer_discovery(listener, endpoint, shutdown, *, recovery=None, pairing_enabled=lambda: True):
    """Advertise a public HTTPS endpoint. Discovery never issues a pairing link."""
    with listener:
        listener.settimeout(.25)
        while not shutdown.is_set():
            try:
                message, peer = listener.recvfrom(65535)
                if (recovery and private_discovery_peer(peer[0]) and
                        re.fullmatch(RECOVERY_QUERY + b"[a-f0-9]{32}", message)):
                    port = recovery(peer[0])
                    if port:
                        listener.sendto(message + b" " + str(port).encode("ascii"), peer)
                    continue
                if not pairing_enabled():
                    continue
                current = endpoint() if callable(endpoint) else endpoint
                if (private_discovery_peer(peer[0]) and
                        re.fullmatch(DISCOVERY_PREFIX + b"[a-f0-9]{32}", message)):
                    listener.sendto(message + b" " + current.encode("ascii"), peer)
                elif (private_discovery_peer(peer[0]) and
                      re.fullmatch(DESKTOP_QUERY + b"[a-f0-9]{32}", message)):
                    name = re.sub(r"[^a-zA-Z0-9 ._-]", "", socket.gethostname())[:63] or "Queue"
                    listener.sendto(message + b" " + current.encode("ascii") + b" " + name.encode("ascii"), peer)
            except socket.timeout:
                continue
            except OSError:
                break


def discover_pairing_hosts(address="255.255.255.255", port=DISCOVERY_PORT, *, desktop=False):
    """Desktop peers use the private reply address, never an advertised redirect."""
    query = (DESKTOP_QUERY if desktop else DISCOVERY_PREFIX) + uuid4().hex.encode("ascii")
    prefix = query + b" "
    results = set()
    deadline = time.monotonic() + 1
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        probe.sendto(query, (address, port))
        while len(results) < 12 and (remaining := deadline - time.monotonic()) > 0:
            probe.settimeout(remaining)
            try:
                reply, peer = probe.recvfrom(65535)
            except socket.timeout:
                break
            if not reply.startswith(prefix) or not private_discovery_peer(peer[0]):
                continue
            location = reply[len(prefix):]
            if desktop:
                location, _, label = location.partition(b" ")
                if not re.fullmatch(rb"[A-Za-z0-9 ._-]{1,63}", label):
                    continue
            if re.fullmatch(rb"https://[A-Za-z0-9.-]{1,253}:[0-9]{1,5}/", location):
                endpoint = location.decode("ascii")
                if 1 <= int(endpoint.rsplit(":", 1)[1][:-1]) <= 65535:
                    if desktop:
                        results.add((peer[0], int(endpoint.rsplit(":", 1)[1][:-1]), label.decode("ascii")))
                    else:
                        results.add(endpoint)
    return sorted(results)


def private_interface_addresses():
    """Current private IPv4 interfaces; no DNS names become trust identities."""
    addresses = set()
    try:
        addresses.update(row[4][0] for row in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect(("192.0.2.1", 9))
            addresses.add(route.getsockname()[0])
    except OSError:
        pass
    if sys.platform != "win32":
        command = shutil.which("ifconfig") or ("/sbin/ifconfig" if Path("/sbin/ifconfig").exists() else None)
        try:
            if command:
                output = subprocess.run([command], capture_output=True, text=True, timeout=2, check=True).stdout
                addresses.update(re.findall(r"\binet\s+(\d+\.\d+\.\d+\.\d+)", output))
            elif shutil.which("ip"):
                output = subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, timeout=2, check=True).stdout
                addresses.update(info["local"] for row in json.loads(output) for info in row.get("addr_info", []))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            pass
    return sorted(address for address in addresses if private_discovery_peer(address) and
                  not ipaddress.IPv4Address(address).is_loopback)


def discover_recovery_hosts(address="255.255.255.255", port=None):
    """Unauthenticated location hints only; callers must verify existing TLS trust."""
    query = RECOVERY_QUERY + uuid4().hex.encode("ascii")
    results = set()
    probes = []
    try:
        interfaces = [None] if address != "255.255.255.255" else [None, *private_interface_addresses()[:8]]
        for interface in interfaces:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                if interface:
                    probe.bind((interface, 0))
                probe.sendto(query, (address, DISCOVERY_PORT if port is None else port))
            except OSError:
                probe.close()
                continue
            probes.append(probe)
        deadline = time.monotonic() + 1
        while probes and len(results) < 12 and (remaining := deadline - time.monotonic()) > 0:
            ready, _, _ = select.select(probes, [], [], remaining)
            if not ready:
                break
            for probe in ready:
                reply, peer = probe.recvfrom(256)
                if private_discovery_peer(peer[0]) and reply.startswith(query + b" "):
                    value = reply[len(query) + 1:]
                    if re.fullmatch(rb"[0-9]{1,5}", value) and 1 <= int(value) <= 65535:
                        results.add(f"https://{peer[0]}:{int(value)}")
    finally:
        for probe in probes:
            probe.close()
    return sorted(results)


class ConnectionResolver:
    """Relocate a paired host without changing trust, authorization or attempts."""
    def __init__(self, endpoint, secret, identity, pin, *, queue_id="", on_resolved=None, shutdown=None):
        self.endpoint, self.secret, self.identity, self.pin = endpoint.rstrip("/"), secret, identity, pin
        self.queue_id, self.on_resolved = queue_id, on_resolved
        self.shutdown = shutdown
        self.lock = threading.Lock()
        self.next_probe = 0
        self.delay = 2
        self.error = ""
        self.legacy_host = False
        self.enabled = bool(pin and os.environ.get("QUEUETIE_RECOVERY", "1") != "0")

    def describe(self, endpoint):
        request = Request(endpoint + "/connection", headers={
            "Authorization": "Bearer " + self.secret, "X-Queuetie-Worker": self.identity})
        with worker_endpoint(self.pin, self.shutdown)(request, timeout=2) as response:
            if int(response.headers.get("Content-Length", "0")) > 4096:
                raise ValueError("Invalid connection descriptor")
            data = json.loads(response.read(4097))
        if (not isinstance(data, dict) or data.get("version") != 1 or
                not re.fullmatch(r"[a-f0-9]{32}", str(data.get("queue_id", ""))) or
                not re.fullmatch(r"[a-f0-9]{32}", str(data.get("instance_id", ""))) or
                (self.queue_id and data["queue_id"] != self.queue_id)):
            raise ValueError("The discovered queue identity does not match")
        team_port = data.get("team_port")
        if team_port is not None and (type(team_port) is not int or not 1 <= team_port <= 65535):
            raise ValueError("Invalid team endpoint")
        return {"version": 1, "queue_id": data["queue_id"], "instance_id": data["instance_id"], "worker": endpoint,
                "team": f"https://{urlsplit(endpoint).hostname}:{team_port}" if team_port else None}

    def recover(self, *, force=False):
        if not self.enabled or (self.shutdown and self.shutdown.is_set()):
            return False
        if (not force and time.monotonic() < self.next_probe) or not self.lock.acquire(blocking=False):
            return False
        try:
            # Throttle even failed discovery/persistence; polling must not start a storm.
            self.next_probe = time.monotonic() + self.delay * random.uniform(.9, 1.1)
            candidates = []
            try:
                candidates.append(self.describe(self.endpoint))
            except HTTPError as exc:
                # The TLS pin was checked before this HTTP response. A legacy
                # host may keep its original routes until its own upgrade.
                self.legacy_host = exc.code == 404
                exc.close()
                if self.legacy_host:
                    self.error = ""
                    return False
            except (OSError, HTTPException, ValueError, TypeError):
                self.legacy_host = False
            if not candidates:
                try:
                    locations = discover_recovery_hosts()
                except OSError:
                    locations = []
                def verify(location):
                    try:
                        return self.describe(location)
                    except HTTPError as exc:
                        exc.close()
                        return None
                    except (OSError, HTTPException, ValueError, TypeError):
                        return None
                with ThreadPoolExecutor(max_workers=4) as pool:
                    candidates = [data for data in pool.map(verify, locations[:12]) if data]
            if not candidates:
                self.error = "Searching for the paired queue. Check its network and worker access."
                self.delay = min(15, self.delay * 2)
                return False
            # Distinct queue IDs under one certificate are not interchangeable.
            if len({(data["queue_id"], data["instance_id"]) for data in candidates}) != 1:
                self.error = "More than one host matches the saved identity. Check for a running queue copy."
                return False
            data = candidates[0]
            if self.shutdown and self.shutdown.is_set():
                return False
            if self.on_resolved:
                self.on_resolved(data)
            self.endpoint, self.queue_id = data["worker"], data["queue_id"]
            self.legacy_host = False
            self.error, self.delay = "", 2
            return True
        except (OSError, HTTPException, ValueError, TypeError):
            self.error = "Could not verify or save the recovered connection. Retry from connection diagnostics."
            return False
        finally:
            self.next_probe = time.monotonic() + self.delay * random.uniform(.9, 1.1)
            self.lock.release()

    def open(self, request, *, timeout):
        path = urlsplit(request.full_url)
        target = self.endpoint + path.path + ("?" + path.query if path.query else "")
        rebased = Request(target, data=request.data, headers=dict(request.header_items()), method=request.get_method())
        try:
            return worker_endpoint(self.pin, self.shutdown)(rebased, timeout=timeout)
        except HTTPError:
            raise  # Revocation/authorization failure is not an address failure.
        except (OSError, HTTPException):
            self.recover()
            raise  # Never replay a mutation with an unknown result here.


class IncompatibleWorker(ValueError):
    """The advertised renderer or platform cannot execute this queue."""


def cycles_report(folder, *, failed=False):
    inspect = getattr(renderer, "cycles_report", None)
    return inspect(folder, failed=failed) if inspect else ""


def parse_worker_metadata(raw, address):
    if len(raw) > 4096:
        raise ValueError("Worker capabilities exceed the size limit")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Worker capabilities must be an object")
    protocol = data.get("protocol", 1)
    if type(protocol) is not int:
        raise ValueError("Invalid worker protocol")
    if protocol not in (1, WORKER_PROTOCOL):
        raise IncompatibleWorker("Unsupported worker protocol")
    if protocol < getattr(renderer, "MIN_WORKER_PROTOCOL", 1):
        raise IncompatibleWorker("The renderer requires a newer worker protocol")
    module = data.get("renderer", "blender")
    if not isinstance(module, str):
        raise ValueError("Invalid worker renderer")
    if module != renderer.MODULE_ID:
        raise IncompatibleWorker("The worker uses a different renderer")
    platform = data.get("platform")
    if platform is not None and not isinstance(platform, str):
        raise ValueError("Invalid worker platform")
    if platform is not None and platform not in SUPPORTED_PLATFORMS:
        raise IncompatibleWorker("The renderer does not support this worker platform")
    version = data.get("version", "")
    formats = data.get("formats", ["PNG"])
    batching = data.get("batch", False)
    shared = data.get("shared_assets", renderer.SUPPORTS_SHARED_ASSETS if protocol == 1 else None)
    verified = data.get("verified_assets", False)
    ignore_missing = data.get("ignore_missing_assets", False)
    if (not isinstance(version, str) or len(version) > 30
            or not isinstance(formats, list) or len(formats) > 32
            or any(not isinstance(item, str) or len(item) > 32 for item in formats)
            or type(batching) is not bool or type(shared) is not bool or type(verified) is not bool
            or type(ignore_missing) is not bool):
        raise ValueError("Malformed renderer capabilities")
    if protocol == WORKER_PROTOCOL:
        adapter = data.get("adapter_api")
        if type(adapter) is not int or not platform or not all(key in data for key in ("renderer", "formats", "batch")):
            raise ValueError("Incomplete renderer capabilities")
        if adapter not in (2, 3):
            raise IncompatibleWorker("Unsupported worker adapter API")
        if version and not VERSION_PATTERN.fullmatch(version):
            raise ValueError("Invalid renderer version")
    required_version = getattr(renderer, "REQUIRED_WORKER_VERSION", "")
    platform_versions = getattr(renderer, "WORKER_VERSIONS_BY_PLATFORM", {}).get(platform)
    if ((required_version and version != required_version)
            or (platform_versions is not None and version not in platform_versions)):
        raise IncompatibleWorker("The renderer requires a matching worker version")
    return {
        "name": (str(data.get("name", "")).strip() or address)[:80],
        "device": str(data.get("device", "Unknown"))[:20], "version": version,
        "formats": [name for name in FORMATS if name in formats], "batched": batching and INDEPENDENT_FRAMES,
        "platform": platform, "protocol": protocol, "shared_assets": shared,
        "verified_assets": verified and protocol == WORKER_PROTOCOL,
        "ignore_missing_assets": ignore_missing and protocol == WORKER_PROTOCOL,
        "preview_renders": data.get("preview_renders") is True and protocol == WORKER_PROTOCOL,
        "packed_only": data.get("packed_only") is True and protocol == WORKER_PROTOCOL,
        "device_policy": data.get("device_policy") is True,
        "controls": data.get("controls") is True,
        "can_keep_awake": data.get("can_keep_awake") is True and platform in ("macos", "windows"),
    }


def supports_execution(worker, version, output_format, batched, shared_assets=False, verified=False,
                       ignore_missing=False, managed=False, preview=False):
    return ((not preview or worker.get("preview_renders", False))
            and (not worker.get("packed_only", False) or (managed and worker.get("deferred_available", False)))
            and output_format in worker["formats"] and (not batched or worker["batched"])
            and (not shared_assets or worker["shared_assets"])
            and (not verified or worker.get("verified_assets", False))
            and (not ignore_missing or worker.get("ignore_missing_assets", False))
            and (not version or worker["version"] == version
                 or (not worker["version"] and worker["protocol"] == 1)))


def validate_assignment(task):
    if not isinstance(task, dict):
        raise ValueError("Invalid assignment")
    protocol = task.get("protocol", 1)
    token, scene, frame = task.get("token"), task.get("scene"), task.get("frame")
    output_format = task.get("format", "PNG")
    if (type(protocol) is not int or protocol not in (1, WORKER_PROTOCOL)
            or not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token)
            or not isinstance(scene, str) or not scene or len(scene) > 128
            or type(frame) is not int or not 0 <= frame <= 999999
            or task.get("mode") not in ("full", "test", "preview")
            or not isinstance(output_format, str) or output_format not in FORMATS):
        raise ValueError("Unsupported or malformed assignment")
    if "assets" in task and (not renderer.SUPPORTS_SHARED_ASSETS or not isinstance(task["assets"], dict)):
        raise ValueError("Unsupported assignment asset mapping")
    assets = task.get("assets", {})
    if task.get("mode") == "preview":
        from render_modules.preview import settings
        if renderer.MODULE_ID != "blender" or protocol != WORKER_PROTOCOL:
            raise ValueError("Unsupported preview assignment")
        settings(assets.get("preview"))
    elif "preview" in assets:
        raise ValueError("Preview settings require a preview assignment")
    if "ignore_missing_assets" in assets and (
        assets["ignore_missing_assets"] is not True or "manifest" in assets or protocol != WORKER_PROTOCOL
        or not getattr(renderer, "SUPPORTS_IGNORING_MISSING_ASSETS", False)
    ):
        raise ValueError("Unsupported missing asset override")
    if "manifest" in assets:
        source = assets.get("platform")
        if (protocol != WORKER_PROTOCOL or not getattr(renderer, "SUPPORTS_VERIFIED_ASSETS", False)
                or not isinstance(source, str) or source not in PLATFORMS):
            raise ValueError("Unsupported verified asset assignment")
        verified_assets.validate(assets["manifest"], lambda path: dependency_key(path, source))
    if "frames" in task:
        frames = task["frames"]
        if (not INDEPENDENT_FRAMES or not isinstance(frames, list) or not 1 <= len(frames) <= 10000
                or any(type(number) is not int or not 0 <= number <= 999999 for number in frames)
                or frames[0] != frame or frames != sorted(set(frames))):
            raise ValueError("Invalid assignment frame range")


class LeaseLost(Exception):
    """The worker should release its scratch without reporting a renderer error."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, message, headers, new_url):
        return None


open_endpoint = build_opener(NoRedirect()).open


@dataclass
class Assignment:
    scene: Path
    output: Path
    frame: int
    mode: str
    output_format: str
    token: str = field(default_factory=lambda: uuid4().hex)
    target: str = ""
    assets: dict | None = None
    worker: str | None = None
    worker_name: str = ""
    worker_device: str = "Unknown"
    seconds: float = 0
    expires: float = field(default_factory=lambda: time.monotonic() + 5)
    done: bool = False
    failed: bool = False
    reported_error: bool = False
    routing: dict | None = None
    device_report: str = ""
    batch: tuple = ()
    ready: dict = field(default_factory=dict)
    destinations: dict = field(default_factory=dict)
    version: str = ""
    preferred_worker: str | None = None
    deferred: bool = False
    lease_seconds: int = LEASE_SECONDS
    staged_frames: int = 0

    def receipt(self, frame, seconds=None):
        return dict(format=self.output_format, target=self.destinations.get(str(frame)), remote=True,
                    measurement=(self.worker_name, self.version, self.worker_device,
                                 self.seconds if seconds is None else seconds))


class Broker:
    def __init__(self, update_lease=None):
        self.lock = threading.Lock()
        self.assignments = {}
        self.workers = {}
        self.worker_settings = {}
        self.worker_aliases = {}
        self.preview_workers = set()
        self.device_workers = set()
        self.batch_workers = set()
        self.paused_workers = set()
        self.worker_platforms = {}
        self.worker_contracts = {}
        self.control_workers = {}
        self.packed_workers = {}
        self.worker_power = {}
        self.restart_workers = set()
        self.update_lease = update_lease

    def record_lease(self, task, worker, action, frame=None):
        return self.update_lease is None or self.update_lease(task, worker, action, frame)

    def display_names(self):
        names = {identity: self.worker_aliases.get(identity) or value[0]
                 for identity, value in self.workers.items()}
        reserved = {name.casefold() for name in names.values()}
        seen, result = set(), {}
        for identity in sorted(names):
            name = names[identity]
            if name.casefold() in seen:
                suffix = hashlib.sha256(identity.encode()).hexdigest()[:6]
                candidate = f"{name} · {suffix}"
                index = 2
                while candidate.casefold() in reserved or candidate.casefold() in seen:
                    candidate = f"{name} · {suffix}-{index}"
                    index += 1
                name = candidate
            result[identity] = name
            seen.add(name.casefold())
        return result

    def snapshot(self, paired=()):
        with self.lock:
            now = time.monotonic()
            busy = {task.worker: task for task, _ in self.assignments.values()
                    if task.worker and not task.done and not task.failed and task.expires > now}
            workers = self.workers.copy()
            for identity in paired:
                suffix = hashlib.sha256(identity.encode()).hexdigest()[:6]
                if identity not in workers:
                    workers[identity] = (f"Paired worker · {suffix}", "", "", [], None)
            names = self.display_names()
            return [
                {"id": identity, "name": names.get(identity, self.worker_aliases.get(identity) or label), "hostname": label,
                 "alias": self.worker_aliases.get(identity, ""), "device": device or "SCENE", "version": version, "formats": formats,
                 "online": seen is not None and now - seen < LEASE_SECONDS,
                 "frame": busy[identity].frame if identity in busy else None,
                 "rendering": identity in busy,
                 "job_id": busy[identity].scene.parent.name if identity in busy else None,
                 "task_size": len(busy[identity].batch) if identity in busy else 0,
                 "device_policy": identity in self.device_workers,
                 "packed_only": identity in self.packed_workers,
                 "deferred_available": self.packed_workers.get(identity, False),
                 "remote_restart": identity in self.control_workers,
                 "can_keep_awake": self.control_workers.get(identity, False),
                 "keep_awake": self.worker_power.get(identity, {}).get("keep_awake", False),
                 "wake_configured": bool(self.worker_power.get(identity, {}).get("mac")),
                 "restart_pending": identity in self.restart_workers,
                 "task_staged": busy[identity].staged_frames if identity in busy else 0,
                 "task_uploaded": len(busy[identity].ready) if identity in busy else 0,
                 "pool": self.worker_settings.get(identity, ("", False))[0],
                 "draining": self.worker_settings.get(identity, ("", False))[1],
                 "paused": identity in self.paused_workers,
                 "preview_renders": identity in self.preview_workers,
                 "batched": identity in self.batch_workers, "platform": self.worker_platforms.get(identity),
                 "protocol": self.worker_contracts.get(identity, (1, renderer.SUPPORTS_SHARED_ASSETS, False))[0],
                 "shared_assets": self.worker_contracts.get(identity, (1, renderer.SUPPORTS_SHARED_ASSETS, False))[1],
                 "verified_assets": self.worker_contracts.get(identity, (1, True, False, False))[2],
                 "ignore_missing_assets": self.worker_contracts.get(identity, (1, True, False, False))[3]}
                for identity, (label, device, version, formats, seen) in workers.items()
            ]

    def render(self, scene, output, frame, mode, active, required_version="", output_format="PNG", target="", assets=None,
               *, token, destinations, routing=None):
        assignment = Assignment(scene, output, frame, mode, output_format, token=token, target=target, assets=assets,
                                destinations=destinations, version=required_version, routing=routing)
        with self.lock:
            self.assignments[assignment.token] = (assignment, required_version)
        try:
            while active():
                with self.lock:
                    if assignment.done:
                        return assignment
                    if assignment.failed or time.monotonic() >= assignment.expires:
                        break
                time.sleep(.25)
            return assignment
        finally:
            with self.lock:
                self.assignments.pop(assignment.token, None)


    def render_batch(self, scene, folder, frames, mode, active, on_frame, required_version, output_format, target,
                     assets=None, *, token, destinations, preferred_worker=None, routing=None):
        assignment = Assignment(scene, folder, frames[0], mode, output_format, target=target, assets=assets,
                                token=token, batch=tuple(frames), destinations=destinations, version=required_version,
                                preferred_worker=preferred_worker, routing=routing)
        received = set()
        with self.lock:
            self.assignments[assignment.token] = (assignment, required_version)
        try:
            while active():
                with self.lock:
                    ready = list(assignment.ready.items())
                    ended = assignment.done or assignment.failed or time.monotonic() >= assignment.expires
                for frame, seconds in ready:
                    if frame not in received and active():
                        on_frame(frame, assignment, seconds)
                        received.add(frame)
                if ended:
                    break
                time.sleep(.25)
            return assignment
        finally:
            with self.lock:
                self.assignments.pop(assignment.token, None)


class WorkerHandler(BaseHTTPRequestHandler):
    def reply(self, status, data=None, headers=None):
        body = json.dumps(data).encode() if data is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if self.path.startswith("/nearby/"):
            self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def authorized(self):
        supplied = self.headers.get("Authorization", "")
        if self.server.authorize:
            valid = supplied.startswith("Bearer ") and self.server.authorize(supplied[7:], self.identity())
        else:
            valid = hmac.compare_digest(supplied.encode(), ("Bearer " + self.server.secret).encode())
        if valid:
            return True
        self.reply(403)
        return False

    def identity(self):
        return self.headers.get("X-Queuetie-Worker", self.client_address[0])[:100]

    def current(self, token):
        task, _ = self.server.broker.assignments.get(token, (None, ""))
        if task and task.worker == self.identity() and not task.failed and not task.done:
            if time.monotonic() < task.expires:
                return task
        return None

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == "/connection":
            descriptor = getattr(self.server, "connection_descriptor", None)
            if descriptor:
                self.reply(200, descriptor())
            else:
                self.reply(404)
            return
        kind, _, token = self.path.lstrip("/").partition("/")
        digest = ""
        if kind == "blob":
            token, _, digest = token.partition("/")
        broker = self.server.broker
        identity = self.identity()
        with broker.lock:
            now = time.monotonic()
            if kind in ("claim", "presence"):
                try:
                    metadata = parse_worker_metadata(self.headers.get("X-Queuetie-Metadata", "{}"),
                                                     self.client_address[0])
                except IncompatibleWorker:
                    self.reply(403)
                    return
                except ValueError:
                    self.reply(400)
                    return
                broker.workers[identity] = (metadata["name"], metadata["device"], metadata["version"],
                                            metadata["formats"], now)
                if metadata["device_policy"]:
                    broker.device_workers.add(identity)
                else:
                    broker.device_workers.discard(identity)
                broker.device_workers.intersection_update(broker.workers)
                if metadata["preview_renders"]:
                    broker.preview_workers.add(identity)
                else:
                    broker.preview_workers.discard(identity)
                broker.worker_platforms[identity] = metadata["platform"]
                broker.worker_contracts[identity] = (metadata["protocol"], metadata["shared_assets"],
                                                     metadata["verified_assets"], metadata["ignore_missing_assets"])
                if metadata["batched"]:
                    broker.batch_workers.add(identity)
                else:
                    broker.batch_workers.discard(identity)
                broker.workers = {key: value for key, value in broker.workers.items() if now - value[4] < 3600}
                broker.batch_workers.intersection_update(broker.workers)
                broker.paused_workers.intersection_update(broker.workers)
                broker.worker_platforms = {key: value for key, value in broker.worker_platforms.items() if key in broker.workers}
                broker.worker_contracts = {key: value for key, value in broker.worker_contracts.items() if key in broker.workers}
                broker.packed_workers = {key: value for key, value in broker.packed_workers.items() if key in broker.workers}
                broker.control_workers = {key: value for key, value in broker.control_workers.items() if key in broker.workers}
                controlled = (metadata["controls"] and self.server.authorize
                              and isinstance(self.connection, ssl.SSLSocket))
                if metadata["packed_only"]:
                    broker.packed_workers[identity] = bool(controlled)
                else:
                    broker.packed_workers.pop(identity, None)
                metadata["deferred_available"] = bool(controlled)
                if controlled:
                    broker.control_workers[identity] = metadata["can_keep_awake"]
                    if identity in broker.restart_workers and not any(
                        task.worker == identity and self.current(task.token) for task, _ in broker.assignments.values()
                    ):
                        self.reply(204, headers={"X-Queuetie-Control": "restart"})
                        broker.restart_workers.discard(identity)
                        return
                else:
                    broker.control_workers.pop(identity, None)
                if kind == "presence":
                    broker.paused_workers.add(identity)
                    self.reply(204)
                    return
                broker.paused_workers.discard(identity)
                busy = any(task.worker == identity and self.current(task.token)
                           for task, _ in broker.assignments.values())
                pool, draining = broker.worker_settings.get(identity, ("", False))
                if not busy and not draining:
                    for task, required in broker.assignments.values():
                        assets = task.assets or {}
                        if (task.worker or (task.preferred_worker and task.preferred_worker != identity)
                                or (task.target and task.target not in (identity, f"pool:{pool}"))
                                or task.expires <= now
                                or not supports_execution(metadata, required, task.output_format,
                                                          bool(task.batch), bool(task.assets),
                                                          "manifest" in assets, assets.get("ignore_missing_assets", False),
                                                          assets.get("manifest", {}).get("mode") == "managed",
                                                          task.mode == "preview")):
                            continue
                        if task.routing and (not metadata["device_policy"] or identity not in task.routing["allowed"]):
                            continue
                        if not broker.record_lease(task, identity, "claim"):
                            continue
                        task.deferred = metadata["packed_only"]
                        task.worker = identity
                        task.worker_name = broker.display_names()[identity]
                        task.worker_device = metadata["device"]
                        task.expires = now + LEASE_SECONDS
                        payload = dict(token=task.token, frame=task.frame, mode=task.mode,
                                       scene=task.scene.parent.name, format=task.output_format)
                        if task.routing:
                            payload["device_override"] = task.routing["force"]
                            payload["refresh_device"] = identity in task.routing["refresh"]
                        if metadata["protocol"] == WORKER_PROTOCOL:
                            payload["protocol"] = WORKER_PROTOCOL
                        if task.deferred:
                            payload["deferred"] = True
                        if task.batch:
                            payload["frames"] = task.batch
                        if task.assets:
                            payload["assets"] = task.assets
                        headers = {}
                        if controlled and broker.worker_power.get(identity, {}).get("keep_awake"):
                            headers["X-Queuetie-Keep-Awake"] = "1"
                        if headers:
                            self.reply(200, payload, headers)
                        else:
                            self.reply(200, payload)
                        return
                self.reply(204)
                return
            task = self.current(token)
            if task and kind == "defer":
                if not task.deferred:
                    self.reply(403)
                    return
                task.lease_seconds = DEFERRED_LEASE_SECONDS
                kind = "heartbeat"
            if task and kind == "heartbeat":
                if not broker.record_lease(task, identity, "renew"):
                    task.failed = True
                    self.reply(410)
                    return
                task.expires = now + task.lease_seconds
                count = self.headers.get("X-Queuetie-Staged", "")
                if task.deferred and len(count) <= 6 and count.isascii() and count.isdecimal():
                    task.staged_frames = min(int(count), len(task.batch) or 1)
                label, device, version, formats, _ = broker.workers[identity]
                broker.workers[identity] = (label, device, version, formats, now)
                self.reply(204)
                return
        if task and kind == "blob":
            manifest = (task.assets or {}).get("manifest")
            allowed = verified_assets.files(manifest) if manifest else {}
            if digest not in allowed:
                self.reply(404)
                return
            self.send_blob(verified_assets.pinned_file(task.scene, manifest, digest), allowed[digest])
            return
        if not task or kind != "scene" or (task.assets and "manifest" in task.assets):
            self.reply(410)
            return
        with task.scene.open("rb") as source:
            self.send_response(200)
            self.send_header("Content-Length", str(task.scene.stat().st_size))
            self.end_headers()
            shutil.copyfileobj(source, self.wfile)

    def send_blob(self, path, size):
        requested = self.headers.get("Range")
        offset = 0
        if requested is not None:
            match = re.fullmatch(r"bytes=([0-9]{1,10})-", requested)
            if not match or int(match[1]) >= size:
                self.reply(416)
                return
            offset = int(match[1])
        try:
            source = path.open("rb")
        except OSError:
            self.reply(410)
            return
        with source:
            if os.fstat(source.fileno()).st_size != size:
                self.reply(410)
                return
            self.send_response(206 if requested is not None else 200)
            if requested is not None:
                self.send_header("Content-Range", f"bytes {offset}-{size - 1}/{size}")
            self.send_header("Content-Length", str(size - offset))
            self.end_headers()
            source.seek(offset)
            try:
                shutil.copyfileobj(source, self.wfile)
            except (ConnectionError, TimeoutError):
                pass

    def do_POST(self):
        if self.path in ("/nearby/request", "/nearby/complete") and getattr(self.server, "nearby_pairing", None):
            if not private_discovery_peer(self.client_address[0]):
                self.reply(403)
                return
            try:
                status, result = self.server.nearby_pairing(self.path, pairing_payload(self))
            except (ValueError, OSError):
                self.reply(400, {"error": "Invalid nearby pairing request"})
            else:
                self.reply(status, result)
            return
        if not self.authorized():
            return
        kind, _, token = self.path.lstrip("/").partition("/")
        token, _, raw_frame = token.partition("/")
        broker = self.server.broker
        with broker.lock:
            task = self.current(token)
            if task and kind in ("failed", "frame"):
                report = self.headers.get("X-Queuetie-Cycles", "")
                if re.fullmatch(r"(CPU|GPU|AUTO):(CPU|NONE|METAL|CUDA|OPTIX|HIP|ONEAPI):(selected|verified|failed|mismatch)", report):
                    requested, backend, status = report.split(":")
                    expected = (task.routing or {}).get("force") or ("CPU" if requested == "CPU" else "GPU")
                    if status in ("selected", "verified"):
                        if backend == "NONE" or (backend == "CPU") != (expected == "CPU"):
                            report = f"{requested}:{backend}:mismatch"
                        else:
                            task.worker_device = backend
                    task.device_report = report
                    if report.endswith((":failed", ":mismatch")) and task.routing:
                        task.routing["allowed"].discard(task.worker)
                        if kind == "frame":
                            task.failed = task.reported_error = True
                            self.reply(409)
                            return
            if task and kind == "failed":
                task.failed = True
                task.reported_error = True
                self.reply(204)
                return
        if not task or kind != "frame":
            self.reply(410)
            return
        frame = None
        if task.batch:
            if not raw_frame.isascii() or not raw_frame.isdecimal() or len(raw_frame) > 6:
                self.reply(400)
                return
            frame = int(raw_frame)
            if frame not in task.batch:
                self.reply(400)
                return
        elif raw_frame:
            self.reply(400)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 20 < size <= 512 * 1024**2:
            self.reply(400)
            return
        destination = task.output
        if frame is not None:
            destination = task.output / f"frame_{frame:04d}{FORMATS[task.output_format][0]}"
        temporary = destination.with_name(f"{uuid4().hex}.part")
        try:
            self.connection.settimeout(15)
            with temporary.open("wb") as target:
                while size:
                    chunk = self.rfile.read(min(size, 1024**2))
                    if not chunk:
                        raise ValueError("Incomplete frame")
                    target.write(chunk)
                    size -= len(chunk)
                target.flush()
                os.fsync(target.fileno())
            if not valid_frame(temporary, task.output_format):
                raise ValueError("Invalid render output")
            with broker.lock:
                if not self.current(token):
                    self.reply(410)
                    return
                if frame is not None and frame in task.ready:
                    self.reply(204)
                    return
                seconds = 0
                try:
                    seconds = float(self.headers.get("X-Queuetie-Seconds", "0"))
                    task.seconds = seconds if 0 < seconds <= 86400 else 0
                except ValueError:
                    pass
                temporary.replace(destination)
                if not broker.record_lease(task, self.identity(), "receive", task.frame if frame is None else frame):
                    task.failed = True
                    self.reply(410)
                    return
                if frame is None:
                    task.done = True
                else:
                    task.ready[frame] = task.seconds
                    task.done = len(task.ready) == len(task.batch)
            self.reply(204)
        except ValueError:
            self.reply(400)
        except OSError:
            self.reply(503)
        finally:
            temporary.unlink(missing_ok=True)

    def log_message(self, *_):
        # Assignment IDs are ephemeral credentials and do not belong in access logs.
        pass


class RenderHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # The listeners already have a bound IP. Reverse DNS can block
        # startup or delay the request that creates a team invitation.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            super().handle_error(request, client_address)


def serve_workers(address, port, secret, broker, authorize=None, tls=None, nearby_pairing=None):
    server = RenderHTTPServer((address, port), WorkerHandler)
    server.secret, server.broker, server.authorize = secret, broker, authorize
    server.nearby_pairing = nearby_pairing
    if tls:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def pairing_payload(handler):
    length = int(handler.headers.get("Content-Length", "0"))
    if not 0 < length <= 2048:
        raise ValueError("Invalid pairing request size")
    handler.connection.settimeout(3)
    data = json.loads(handler.rfile.read(length))
    if not isinstance(data, dict):
        raise ValueError("Invalid pairing request")
    return data


def pairing_parts(value):
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or not parsed.port
            or parsed.username or parsed.password or parsed.path not in ("", "/")
            or parsed.query or not parsed.fragment):
        raise ValueError("Paste the full link from Pair worker in the host dashboard.")
    return parsed._replace(path="", fragment="").geturl(), parsed.fragment


def pairing_details(value):
    endpoint, fragment = pairing_parts(value)
    return endpoint, unquote(fragment)


def worker_pairing_details(value):
    endpoint, fragment = pairing_parts(value)
    token, separator, pin = fragment.partition("&sha256=")
    if not token or (separator and (not endpoint.startswith("https://") or not valid_certificate_pin(pin))):
        raise ValueError("Paste the full link from Pair worker in the host dashboard.")
    return endpoint, unquote(token), pin


def valid_certificate_pin(pin):
    return re.fullmatch(r"[a-f0-9]{64}", pin) is not None


class WorkerShutdown(threading.Event):
    """Interrupt this workstation's in-flight network I/O on Quit or Disconnect."""

    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.sockets = weakref.WeakSet()

    def track(self, connection):
        with self.lock:
            if self.is_set():
                connection.close()
                raise ConnectionAbortedError("Worker is shutting down")
            self.sockets.add(connection)

    def set(self):
        super().set()
        with self.lock:
            for connection in list(self.sockets):
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


def worker_endpoint(pin, shutdown=None):
    if not pin and not isinstance(shutdown, WorkerShutdown):
        return open_endpoint
    if pin and not valid_certificate_pin(pin):
        raise ValueError("Enter the full host trust code shown in Network & pairing.")

    context = ssl.create_default_context()
    if pin:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    class WorkerConnection(HTTPConnection):
        def connect(self):
            super().connect()
            shutdown.track(self.sock)

    class WorkerHTTPHandler(HTTPHandler):
        def http_open(self, request):
            if pin:
                raise ValueError("A host trust code requires HTTPS.")
            return self.do_open(WorkerConnection, request)

    class WorkerTLSConnection(HTTPSConnection):
        def __init__(self, host, **kwargs):
            super().__init__(host, context=context, **kwargs)

        def connect(self):
            super().connect()
            if pin:
                actual = hashlib.sha256(self.sock.getpeercert(binary_form=True)).hexdigest()
                if not hmac.compare_digest(actual, pin):
                    self.close()
                    raise ssl.SSLError("The host trust code does not match. Copy a fresh pairing link.")
            if isinstance(shutdown, WorkerShutdown):
                shutdown.track(self.sock)

    class WorkerHTTPSHandler(HTTPSHandler):
        def https_open(self, request):
            return self.do_open(WorkerTLSConnection, request)

    handlers = [NoRedirect(), WorkerHTTPHandler(), WorkerHTTPSHandler()]
    if pin:
        handlers.append(ProxyHandler({}))
    worker_open = build_opener(*handlers).open

    def open_request(request, *, timeout):
        if pin and request.type != "https":
            raise ValueError("A host trust code requires HTTPS.")
        return worker_open(request, timeout=timeout)

    return open_request


def wake_worker(mac):
    address = bytes.fromhex(mac)
    if len(address) != 6 or not any(address) or address[0] & 1:
        raise ValueError("Enter a unicast Ethernet MAC address.")
    payload = b"\xff" * 6 + address * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sender.sendto(payload, ("255.255.255.255", 9))


@contextmanager
def worker_render_process(command, keep_awake):
    with start_render_process(command) as process:
        assertion = None
        release_windows = None
        try:
            if keep_awake and sys.platform == "darwin":
                try:
                    assertion = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(process.pid)],
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError:
                    print("Could not request the macOS keep-awake assertion.", flush=True)
            elif keep_awake and sys.platform == "win32":
                from ctypes import windll
                set_state = windll.kernel32.SetThreadExecutionState
                if set_state(0x80000001):
                    release_windows = set_state
                else:
                    print("Could not request the Windows keep-awake assertion.", flush=True)
            yield process
        finally:
            if assertion is not None and assertion.poll() is None:
                assertion.terminate()
                assertion.wait()
            if release_windows is not None:
                release_windows(0x80000000)


class StagedFrames:
    def __init__(self, root, job):
        tag = hashlib.sha256(job.encode()).hexdigest()[:12]
        self.folder = Path(tempfile.mkdtemp(prefix=f"queuetie-{tag}-", dir=root))
        self.frames = {}
        self.job = job
        self.save()

    def save(self):
        manifest = self.folder / "render.json"
        temporary = manifest.with_suffix(".tmp")
        temporary.write_text(json.dumps({"job": self.job, "frames": self.frames}, indent=2), encoding="utf-8")
        temporary.replace(manifest)

    def store(self, image, frame):
        name = f"frame_{frame:04d}{image.suffix}"
        target = self.folder / name
        temporary = target.with_suffix(".part")
        with image.open("rb") as source, temporary.open("wb") as file:
            shutil.copyfileobj(source, file)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(target)
        self.frames[name] = "staged"
        self.save()
        return target

    def delivered(self, image):
        self.frames[image.name] = "uploaded"
        self.save()


def worker_loop(url, secret, blender, device, version="", identity=None, shutdown=None, on_contact=None,
                can_claim=None, certificate_pin="", finish_requested=None, spool_folder=None, uploads_paused=None,
                resolver=None):
    identity = identity or uuid4().hex
    shutdown = shutdown or threading.Event()
    resolver = resolver or ConnectionResolver(url, secret, identity, certificate_pin, shutdown=shutdown)
    if resolver.shutdown is None:
        resolver.shutdown = shutdown
    resolver.recover()
    while not shutdown.is_set() and not (finish_requested and finish_requested.is_set()):
        if not worker_session(url, secret, blender, device, version, identity, shutdown, on_contact,
                              can_claim, certificate_pin, finish_requested, spool_folder, uploads_paused, resolver):
            return
        print("Restarting the queuetie worker session.", flush=True)


def worker_session(url, secret, blender, device, version="", identity=None, shutdown=None, on_contact=None,
                can_claim=None, certificate_pin="", finish_requested=None, spool_folder=None, uploads_paused=None,
                resolver=None):
    identity = identity or uuid4().hex
    shutdown = shutdown or threading.Event()
    requested_device = device
    device = resolve_device(blender, device)
    device_report = ""
    if shutdown.is_set():
        return
    contact_manager = resolver.open if resolver and resolver.enabled else worker_endpoint(certificate_pin, shutdown)
    metadata = {
        "name": os.environ.get("COMPUTERNAME") or socket.gethostname(),
        "device_policy": renderer.MODULE_ID == "blender",
        "device": device, "version": version, "formats": list(FORMATS), "batch": INDEPENDENT_FRAMES,
        "renderer": renderer.MODULE_ID, "platform": platform_name(),
        "protocol": WORKER_PROTOCOL, "adapter_api": renderer.API_VERSION,
        "controls": True, "can_keep_awake": platform_name() in ("macos", "windows"),
        "preview_renders": renderer.MODULE_ID == "blender",
        "shared_assets": renderer.SUPPORTS_SHARED_ASSETS,
        "verified_assets": getattr(renderer, "SUPPORTS_VERIFIED_ASSETS", False),
        "ignore_missing_assets": getattr(renderer, "SUPPORTS_IGNORING_MISSING_ASSETS", False),
    }
    def connect(path, data=None, length=None, seconds=None, timeout=15, offset=0, staged_count=None):
        if resolver and path in ("/claim", "/presence") and (not resolver.queue_id or resolver.error or resolver.legacy_host):
            resolver.recover()
        headers = {"Authorization": f"Bearer {secret}", "X-Queuetie-Worker": identity,
                   "X-Queuetie-Metadata": json.dumps(metadata)}
        if device_report and path.startswith(("/failed/", "/frame/")):
            headers["X-Queuetie-Cycles"] = device_report
        if length is not None:
            headers["Content-Length"] = str(length)
        if seconds is not None:
            headers["X-Queuetie-Seconds"] = str(seconds)
        if staged_count is not None:
            headers["X-Queuetie-Staged"] = str(staged_count)
        if offset:
            headers["Range"] = f"bytes={offset}-"
        return contact_manager(Request(url + path, data=data, headers=headers), timeout=timeout)

    with tempfile.TemporaryDirectory(prefix="queuetie-worker-") as directory:
        folder = Path(directory)
        scene = folder / renderer.PROJECT_FILENAME
        cached = None
        cache = folder / "asset-cache"
        while not shutdown.is_set() and not (finish_requested and finish_requested.is_set()):
            spool = spool_folder() if spool_folder else os.environ.get("QUEUETIE_WORKER_SPOOL", "")
            metadata["packed_only"] = bool(spool)
            paused = (can_claim is not None and not can_claim()) or (spool and not Path(spool).is_dir())
            try:
                with connect("/presence" if paused else "/claim", timeout=2) as response:
                    if urlsplit(url).scheme == "https" and response.headers.get("X-Queuetie-Control") == "restart":
                        return True
                    keep_awake = response.headers.get("X-Queuetie-Keep-Awake") == "1"
                    task = json.load(response) if response.status == 200 else None
                    if task is not None:
                        validate_assignment(task)
                    if on_contact:
                        on_contact()
            except HTTPError as exc:
                if exc.code == 403:
                    raise SystemExit("The manager rejected the worker key or renderer") from exc
                shutdown.wait(2)
                continue
            except (OSError, HTTPException, ValueError, TypeError):
                shutdown.wait(2)
                continue
            if shutdown.is_set():
                return
            if not task:
                shutdown.wait(3 if paused else 1)
                continue
            token = task["token"]
            device_report = ""
            render_device = device
            ended, revoked, closed = threading.Event(), threading.Event(), threading.Event()
            last_seen = time.monotonic()
            lease_seconds = LEASE_SECONDS
            staged = None
            staged_count = 0

            def heartbeat():
                nonlocal last_seen
                while not ended.wait(3):
                    remaining = last_seen + lease_seconds - time.monotonic()
                    if remaining <= 0:
                        revoked.set()
                        return
                    try:
                        with connect("/heartbeat/" + token, timeout=min(remaining, 3), staged_count=staged_count):
                            last_seen = time.monotonic()
                            if on_contact:
                                on_contact()
                    except HTTPError as exc:
                        with exc:
                            rejected = exc.code in (403, 410)
                        if rejected:
                            closed.set()
                            revoked.set()
                            return
                    except (OSError, HTTPException):
                        if time.monotonic() - last_seen >= lease_seconds:
                            revoked.set()
                            return

            def upload(path, image_path, seconds):
                nonlocal last_seen
                retry_until = None
                size = image_path.stat().st_size
                while not revoked.is_set() and not shutdown.is_set():
                    if staged and uploads_paused and uploads_paused():
                        # Heartbeats continue on their own thread. The manual
                        # hold does not spend the network retry window.
                        retry_until = None
                        revoked.wait(.25)
                        continue
                    remaining = (15 if retry_until is None else
                                 min(5, retry_until - time.monotonic(), last_seen + lease_seconds - time.monotonic()))
                    if remaining <= 0:
                        break
                    with image_path.open("rb") as image_file:
                        try:
                            with connect(path, image_file, size, seconds, timeout=remaining):
                                last_seen = time.monotonic()
                                return
                        except HTTPError as exc:
                            with exc:
                                if exc.code in (403, 410):
                                    raise LeaseLost("The manager closed this assignment.") from exc
                                if exc.code < 500:
                                    raise ValueError(f"The manager rejected the rendered frame ({exc.code}).") from exc
                        except (OSError, HTTPException):
                            pass
                    if retry_until is None:
                        retry_until = time.monotonic() + (lease_seconds if staged else UPLOAD_RETRY_SECONDS)
                    if revoked.wait(.5):
                        break
                raise LeaseLost("The upload could not finish within the worker's reconnect window.")

            thread = threading.Thread(target=heartbeat, daemon=True)
            thread.start()
            output_format = task.get("format", "PNG")
            asset_options = {"assets": task["assets"]} if task.get("assets") else {}
            extension, _ = FORMATS[output_format]
            output = folder / f"frame_{task['frame']:04d}{extension}"
            try:
                output.unlink(missing_ok=True)
                manifest = task.get("assets", {}).get("manifest")
                if manifest:
                    required = verified_assets.files(manifest)
                    verified_assets.prepare_cache(cache, required)

                    def fetch(digest, offset):
                        return connect(f"/blob/{token}/{digest}", offset=offset, timeout=5)

                    for digest, size in required.items():
                        while not revoked.is_set() and not shutdown.is_set():
                            try:
                                verified_assets.download(cache, digest, size, fetch,
                                                         lambda: not revoked.is_set() and not shutdown.is_set())
                                break
                            except HTTPError as exc:
                                if exc.code in (403, 404, 410):
                                    raise LeaseLost("Asset download lease ended.") from exc
                                revoked.wait(.25)
                            except (URLError, TimeoutError, ConnectionError, HTTPException):
                                revoked.wait(.25)
                        else:
                            raise LeaseLost("The asset transfer did not finish before the lease ended.")
                    scene.unlink(missing_ok=True)
                    os.link(cache / manifest["project"]["sha256"], scene)
                    cached = None
                    asset_options = {"assets": dict(task["assets"], managed_root=str(cache))}
                elif cached != task["scene"]:
                    cached = None
                    try:
                        scene.unlink(missing_ok=True)
                        with connect("/scene/" + token) as source, scene.open("wb") as target:
                            shutil.copyfileobj(source, target)
                            if target.tell() != int(source.headers["Content-Length"]):
                                raise LeaseLost("Incomplete scene download.")
                    except (URLError, TimeoutError, ConnectionError, HTTPException) as exc:
                        raise LeaseLost("The manager could not send the scene.") from exc
                    cached = task["scene"]
                if spool:
                    if not task.get("deferred") or not manifest or manifest["mode"] != "managed":
                        raise LeaseLost("Deferred delivery requires a managed snapshot and a compatible HTTPS manager.")
                    try:
                        with connect("/defer/" + token, timeout=5):
                            lease_seconds = DEFERRED_LEASE_SECONDS
                            last_seen = time.monotonic()
                    except (OSError, HTTPException) as exc:
                        raise LeaseLost("Could not start the deferred delivery lease.") from exc
                    staged = StagedFrames(Path(spool), task["scene"])
                    print(f"Saving frames in {staged.folder}", flush=True)

                def preserve_or_upload(path, image, frame, seconds):
                    nonlocal staged_count
                    if staged:
                        target = staged.store(image, frame)
                        uploads.append((path, target, seconds))
                        staged_count += 1
                    else:
                        upload(path, image, seconds)

                def upload_staged():
                    for path, target, seconds in uploads:
                        upload(path, target, seconds)
                        staged.delivered(target)

                if renderer.MODULE_ID == "blender":
                    if task.get("refresh_device"):
                        device = renderer.refresh_device(blender, requested_device)
                        metadata["device"] = device
                    force = task.get("device_override", "")
                    if force not in ("", "CPU", "GPU"):
                        raise ValueError("Invalid device override")
                    render_device = device + (":" + force if force else "")
                uploads = []
                render_stop = closed if staged else revoked
                if task.get("frames"):
                    frames = task["frames"]
                    print(f"Rendering task {frames[0]}–{frames[-1]} ({len(frames)} frames)", flush=True)
                    with tempfile.TemporaryDirectory(prefix="batch-", dir=folder) as directory:
                        work = Path(directory)
                        command = batch_args(blender, scene, work, task["frames"], output_format, render_device,
                                             test=task["mode"] == "test", preview=False, **asset_options)
                        with worker_render_process(command, keep_awake) as process:
                            try:
                                for frame in task["frames"]:
                                    progress = read_progress(work, frame)
                                    while progress is None:
                                        if render_stop.wait(.15) or shutdown.is_set():
                                            raise LeaseLost("The assignment ended before rendering finished.")
                                        progress = read_progress(work, frame)
                                        if progress is None and process.poll() is not None:
                                            progress = read_progress(work, frame)
                                            if progress is None:
                                                raise ValueError(f"{renderer.DISPLAY_NAME} stopped before frame {frame}")
                                    device_report = cycles_report(work)
                                    if device_report.endswith((":failed", ":mismatch")):
                                        raise ValueError("Cycles device check failed")
                                    image_path = work / f"frame_{frame:04d}{extension}"
                                    preserve_or_upload(f"/frame/{token}/{frame}", image_path, frame, progress.seconds)
                            except BaseException:
                                device_report = cycles_report(work, failed=True)
                                stop_render_process(process)
                                raise
                    upload_staged()
                    continue
                started = time.monotonic()
                print(f"Rendering frame {task['frame']}", flush=True)
                command = render_args(blender, scene, folder, task["frame"], task["mode"], render_device,
                                      output_format=output_format, **asset_options)
                with worker_render_process(command, keep_awake) as process:
                    try:
                        while process.poll() is None:
                            if render_stop.wait(.25) or shutdown.is_set():
                                raise LeaseLost("The assignment ended before rendering finished.")
                    except BaseException:
                        stop_render_process(process)
                        raise
                    device_report = cycles_report(folder, failed=bool(process.wait()))
                    if process.returncode or device_report.endswith((":failed", ":mismatch")):
                        raise ValueError(f"{renderer.DISPLAY_NAME} stopped")
                preserve_or_upload("/frame/" + token, output, task["frame"], time.monotonic() - started)
                upload_staged()
            except LeaseLost as exc:
                print(f"Frame {task['frame']}: {exc}", flush=True)
            except (OSError, ValueError) as exc:
                print(f"Frame {task['frame']}: {exc}", flush=True)
                if shutdown.is_set():
                    return
                try:
                    with connect("/failed/" + token, b"", timeout=3):
                        pass
                except (OSError, HTTPException):
                    pass
            finally:
                ended.set()
                thread.join()


def main():
    parser = argparse.ArgumentParser(description="Run a queuetie LAN worker")
    parser.add_argument("manager", help="Worker endpoint, e.g. http://192.168.1.10:8766")
    parser.add_argument("--renderer-executable", "--blender", dest="blender", default=renderer.DEFAULT_EXECUTABLE)
    parser.add_argument("--cycles-device", choices=DEVICES, default=default_device())
    parser.add_argument("--host-trust-code", default="", help="Host trust code from an automatic HTTPS pairing link")
    options = parser.parse_args()
    secret = os.environ.get("QUEUETIE_WORKER_KEY")
    blender = shutil.which(options.blender)
    if not secret or not blender:
        parser.error("Set QUEUETIE_WORKER_KEY and provide an installed renderer executable")
    if options.host_trust_code and (not valid_certificate_pin(options.host_trust_code)
                                    or urlsplit(options.manager).scheme != "https"):
        parser.error("A host trust code requires an HTTPS worker endpoint and the full 64-character code")
    try:
        worker_loop(options.manager.rstrip("/"), secret, blender, options.cycles_device, executable_version(blender),
                    certificate_pin=options.host_trust_code)
    except KeyboardInterrupt:
        pass
    except RuntimeError as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
