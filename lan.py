"""Private LAN worker transport and worker command."""
import argparse
from dataclasses import dataclass, field
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
from socketserver import TCPServer
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4


from render_modules import renderer, resolve_device
from asset_paths import platform_name

DEVICES, FORMATS = renderer.DEVICES, renderer.FORMATS
default_device = renderer.default_device
executable_version = renderer.executable_version
render_args, batch_args, valid_frame = renderer.render_args, renderer.batch_args, renderer.valid_frame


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
    batch: tuple = ()
    ready: dict = field(default_factory=dict)


class Broker:
    def __init__(self):
        self.lock = threading.Lock()
        self.assignments = {}
        self.workers = {}
        self.worker_settings = {}
        self.worker_aliases = {}
        self.batch_workers = set()
        self.worker_platforms = {}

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

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            busy = {task.worker: task.frame for task, _ in self.assignments.values()
                    if task.worker and not task.done and not task.failed and task.expires > now}
            names = self.display_names()
            return [
                {"id": identity, "name": names[identity], "hostname": label,
                 "alias": self.worker_aliases.get(identity, ""), "device": device or "SCENE", "version": version, "formats": formats,
                 "online": identity in busy or now - seen < 20, "frame": busy.get(identity),
                 "pool": self.worker_settings.get(identity, ("", False))[0],
                 "draining": self.worker_settings.get(identity, ("", False))[1],
                 "batched": identity in self.batch_workers, "platform": self.worker_platforms.get(identity)}
                for identity, (label, device, version, formats, seen) in self.workers.items()
            ]

    def render(self, scene, output, frame, mode, active, required_version="", output_format="PNG", target="", assets=None):
        assignment = Assignment(scene, output, frame, mode, output_format, target=target, assets=assets)
        with self.lock:
            self.assignments[assignment.token] = (assignment, required_version)
        try:
            while active():
                with self.lock:
                    if assignment.done:
                        return assignment
                    if assignment.failed or time.monotonic() >= assignment.expires:
                        return None
                time.sleep(.25)
            return None
        finally:
            with self.lock:
                self.assignments.pop(assignment.token, None)


    def render_batch(self, scene, folder, frames, mode, active, on_frame, required_version, output_format, target, assets=None):
        assignment = Assignment(scene, folder, frames[0], mode, output_format, target=target, assets=assets, batch=tuple(frames))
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
            return received
        finally:
            with self.lock:
                self.assignments.pop(assignment.token, None)


class WorkerHandler(BaseHTTPRequestHandler):
    def reply(self, status, data=None):
        body = json.dumps(data).encode() if data is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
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
        kind, _, token = self.path.lstrip("/").partition("/")
        broker = self.server.broker
        identity = self.identity()
        with broker.lock:
            now = time.monotonic()
            if kind == "claim":
                try:
                    metadata = json.loads(self.headers.get("X-Queuetie-Metadata", "{}"))
                    label = (str(metadata.get("name", "")).strip() or self.client_address[0])[:80]
                    device = str(metadata.get("device", "Unknown"))[:20]
                    version = str(metadata.get("version", ""))[:30]
                    if metadata.get("renderer", "blender") != renderer.MODULE_ID:
                        self.reply(403)
                        return
                    batching = metadata.get("batch") is True
                    formats = [format_name for format_name in FORMATS if format_name in metadata.get("formats", ["PNG"])]
                except (ValueError, AttributeError, TypeError):
                    self.reply(400)
                    return
                broker.workers[identity] = (label, device, version, formats, now)
                system = metadata.get("platform")
                broker.worker_platforms[identity] = system
                if batching:
                    broker.batch_workers.add(identity)
                else:
                    broker.batch_workers.discard(identity)
                broker.workers = {key: value for key, value in broker.workers.items() if now - value[4] < 3600}
                broker.batch_workers.intersection_update(broker.workers)
                broker.worker_platforms = {key: value for key, value in broker.worker_platforms.items() if key in broker.workers}
                busy = any(task.worker == identity and self.current(task.token)
                           for task, _ in broker.assignments.values())
                pool, draining = broker.worker_settings.get(identity, ("", False))
                if not busy and not draining:
                    for task, required in broker.assignments.values():
                        if (task.worker or (task.target and task.target not in (identity, f"pool:{pool}"))
                                or (task.batch and not batching)
                                or task.expires <= now or task.output_format not in formats
                                or (required and version and required != version)):
                            continue
                        task.worker = identity
                        task.worker_name = broker.display_names()[identity]
                        task.worker_device = device
                        task.expires = now + 20
                        payload = dict(token=task.token, frame=task.frame, mode=task.mode,
                                       scene=task.scene.parent.name, format=task.output_format)
                        if task.batch:
                            payload["frames"] = task.batch
                        if task.assets:
                            payload["assets"] = task.assets
                        self.reply(200, payload)
                        return
                self.reply(204)
                return
            task = self.current(token)
            if task and kind == "heartbeat":
                task.expires = now + 20
                label, device, version, formats, _ = broker.workers[identity]
                broker.workers[identity] = (label, device, version, formats, now)
                self.reply(204)
                return
        if not task or kind != "scene":
            self.reply(410)
            return
        with task.scene.open("rb") as source:
            self.send_response(200)
            self.send_header("Content-Length", str(task.scene.stat().st_size))
            self.end_headers()
            shutil.copyfileobj(source, self.wfile)

    def do_POST(self):
        if not self.authorized():
            return
        kind, _, token = self.path.lstrip("/").partition("/")
        token, _, raw_frame = token.partition("/")
        broker = self.server.broker
        with broker.lock:
            task = self.current(token)
            if task and kind == "failed":
                task.failed = True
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
            if not valid_frame(temporary, task.output_format):
                raise ValueError("Invalid render output")
            with broker.lock:
                if not self.current(token):
                    self.reply(410)
                    return
                if frame is not None and frame in task.ready:
                    self.reply(204)
                    return
                temporary.replace(destination)
                seconds = 0
                try:
                    seconds = float(self.headers.get("X-Queuetie-Seconds", "0"))
                    task.seconds = seconds if 0 < seconds <= 86400 else 0
                except ValueError:
                    pass
                if frame is None:
                    task.done = True
                else:
                    task.ready[frame] = task.seconds
                    task.done = len(task.ready) == len(task.batch)
            self.reply(204)
        except (OSError, ValueError):
            self.reply(400)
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


def serve_workers(address, port, secret, broker, authorize=None, tls=None):
    server = RenderHTTPServer((address, port), WorkerHandler)
    server.secret, server.broker, server.authorize = secret, broker, authorize
    if tls:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def pairing_details(value):
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or not parsed.port
            or parsed.username or parsed.password or parsed.path not in ("", "/")
            or parsed.query or not parsed.fragment):
        raise ValueError("Paste the full link from Pair worker in the host dashboard.")
    return parsed._replace(path="", fragment="").geturl(), unquote(parsed.fragment)


def worker_loop(url, secret, blender, device, version="", identity=None, shutdown=None, on_contact=None, can_claim=None):
    identity = identity or uuid4().hex
    shutdown = shutdown or threading.Event()
    device = resolve_device(blender, device)
    if shutdown.is_set():
        return
    metadata = json.dumps({"name": (os.environ.get("COMPUTERNAME") or socket.gethostname()), "device": device, "version": version, "formats": list(FORMATS), "batch": True, "renderer": renderer.MODULE_ID, "platform": platform_name()})
    def connect(path, data=None, length=None, seconds=None):
        headers = {"Authorization": f"Bearer {secret}", "X-Queuetie-Worker": identity,
                   "X-Queuetie-Metadata": metadata}
        if length is not None:
            headers["Content-Length"] = str(length)
        if seconds is not None:
            headers["X-Queuetie-Seconds"] = str(seconds)
        return open_endpoint(Request(url + path, data=data, headers=headers), timeout=15)

    with tempfile.TemporaryDirectory(prefix="queuetie-worker-") as directory:
        folder = Path(directory)
        scene = folder / renderer.PROJECT_FILENAME
        cached = None
        while not shutdown.is_set():
            if can_claim is not None and not can_claim():
                shutdown.wait(1)
                continue
            try:
                with connect("/claim") as response:
                    task = json.load(response) if response.status == 200 else None
                    if on_contact:
                        on_contact()
            except HTTPError as exc:
                if exc.code == 403:
                    raise SystemExit("The manager rejected the worker key or renderer") from exc
                shutdown.wait(2)
                continue
            except (OSError, URLError):
                shutdown.wait(2)
                continue
            if not task:
                shutdown.wait(1)
                continue
            token = task["token"]
            ended, revoked = threading.Event(), threading.Event()

            def heartbeat():
                last_seen = time.monotonic()
                while not ended.wait(3):
                    try:
                        with connect("/heartbeat/" + token):
                            last_seen = time.monotonic()
                            if on_contact:
                                on_contact()
                    except HTTPError as exc:
                        if exc.code in (403, 410):
                            revoked.set()
                            return
                    except OSError:
                        if time.monotonic() - last_seen >= 20:
                            revoked.set()
                            return

            thread = threading.Thread(target=heartbeat, daemon=True)
            thread.start()
            output_format = task.get("format", "PNG")
            asset_options = {"assets": task["assets"]} if task.get("assets") else {}
            extension, _ = FORMATS[output_format]
            output = folder / f"frame_{task['frame']:04d}{extension}"
            try:
                output.unlink(missing_ok=True)
                if cached != task["scene"]:
                    cached = None
                    with connect("/scene/" + token) as source, scene.open("wb") as target:
                        shutil.copyfileobj(source, target)
                        if target.tell() != int(source.headers["Content-Length"]):
                            raise ValueError("Incomplete scene download")
                    cached = task["scene"]
                if task.get("frames"):
                    frames = task["frames"]
                    print(f"Rendering task {frames[0]}–{frames[-1]} ({len(frames)} frames)", flush=True)
                    with tempfile.TemporaryDirectory(prefix="batch-", dir=folder) as directory:
                        work = Path(directory)
                        command = batch_args(blender, scene, work, task["frames"], output_format, device,
                                             test=task["mode"] == "test", preview=False, **asset_options)
                        with subprocess.Popen(command) as process:
                            try:
                                for frame in task["frames"]:
                                    marker = work / f"frame_{frame:04d}.json"
                                    while not marker.is_file():
                                        if revoked.wait(.15) or shutdown.is_set() or process.poll() is not None:
                                            if not marker.is_file():
                                                raise ValueError(f"Blender stopped before frame {frame}")
                                    seconds = json.loads(marker.read_text(encoding="utf-8"))["seconds"]
                                    image_path = work / f"frame_{frame:04d}{extension}"
                                    with image_path.open("rb") as image:
                                        with connect(f"/frame/{token}/{frame}", image, image_path.stat().st_size, seconds):
                                            pass
                            except BaseException:
                                process.kill()
                                raise
                    continue
                started = time.monotonic()
                print(f"Rendering frame {task['frame']}", flush=True)
                with subprocess.Popen(render_args(blender, scene, folder, task["frame"], task["mode"], device, output_format=output_format, **asset_options)) as process:
                    while process.poll() is None:
                        if revoked.wait(.25) or shutdown.is_set():
                            process.kill()
                    if process.wait():
                        raise ValueError("Blender stopped")
                with output.open("rb") as image:
                    with connect("/frame/" + token, image, output.stat().st_size, time.monotonic() - started):
                        pass
            except (OSError, ValueError) as exc:
                print(f"Frame {task['frame']}: {exc}", flush=True)
                try:
                    with connect("/failed/" + token, b""):
                        pass
                except OSError:
                    pass
            finally:
                ended.set()
                thread.join()


def main():
    parser = argparse.ArgumentParser(description="Run a queuetie LAN worker")
    parser.add_argument("manager", help="Worker endpoint, e.g. http://192.168.1.10:8766")
    parser.add_argument("--renderer-executable", "--blender", dest="blender", default=renderer.DEFAULT_EXECUTABLE)
    parser.add_argument("--cycles-device", choices=DEVICES, default=default_device())
    options = parser.parse_args()
    secret = os.environ.get("QUEUETIE_WORKER_KEY")
    blender = shutil.which(options.blender)
    if not secret or not blender:
        parser.error("Set QUEUETIE_WORKER_KEY and provide an installed renderer executable")
    try:
        worker_loop(options.manager.rstrip("/"), secret, blender, options.cycles_device, executable_version(blender))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
