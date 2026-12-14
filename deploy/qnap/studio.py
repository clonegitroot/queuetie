"""Supervise the authenticated studio dashboard and the local queue manager."""
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import hashlib
import ssl
import time
from urllib.request import Request, urlopen

sys.path.insert(0, "/app")
from studio_update import read_json, save_json, status, VERSION_PATTERN
from updates import VERSION, version_tuple


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start_manager(runtime, *, held=False):
    env = {**os.environ, "QUEUETIE_START_DRAINED": "1" if held else "0"}
    return subprocess.Popen([sys.executable, "-u", str(runtime / "queuetie.py"),
                             "--blender", "/opt/blender/blender", "--worker-bind", "0.0.0.0",
                             "--cycles-device", "CPU"], env=env)


def local_request(path, action=None):
    request = Request("http://127.0.0.1:8765" + path, data=b"" if action else None,
                      headers={"X-Queuetie-Action": action} if action else {})
    with urlopen(request, timeout=2) as response:
        return json.load(response)


def wait_for_version(manager, version):
    deadline = time.monotonic() + 40
    while manager.poll() is None and time.monotonic() < deadline:
        try:
            if local_request("/update-version")["installed"] == version and local_request("/health")["ready"]:
                return True
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    return False


def copy_database(source, destination):
    from contextlib import closing

    with closing(sqlite3.connect(source)) as original, closing(sqlite3.connect(destination)) as copy:
        original.backup(copy)


def runtime_for(root, marker):
    version = (read_json(root / marker) or {}).get("version", "")
    if not VERSION_PATTERN.fullmatch(version) or version_tuple(version) <= version_tuple(VERSION):
        return None, None
    candidate = root / version
    if not (candidate / "queuetie.py").is_file():
        return None, None
    return candidate, version


def apply_pending(root, queue, current):
    candidate, version = runtime_for(root, "pending.json")
    pending = root / "pending.json"
    if candidate is None or candidate == current:
        pending.unlink(missing_ok=True)
        return start_manager(current), current
    backup = root / "before-update.sqlite"
    database = queue / "queue.sqlite"
    copy_database(database, backup)
    manager = start_manager(candidate, held=True)
    committed = False
    try:
        if not wait_for_version(manager, version):
            raise RuntimeError("The new manager did not report its expected version.")
        save_json(root / "active.json", {"version": version})
        pending.unlink(missing_ok=True)
        committed = True
        local_request("/update-drain?action=resume", "update-drain")
        status(root, "installed", version=version)
        return manager, candidate
    except (OSError, ValueError, RuntimeError) as exc:
        stop_process(manager)
        if committed:
            status(root, "failed", error="The updated manager could not resume. Restarting it.")
            return start_manager(candidate), candidate
        copy_database(backup, database)
        pending.unlink(missing_ok=True)
        status(root, "failed", error=str(exc) + " The previous manager was restored.")
        return start_manager(current), current
    except BaseException:
        stop_process(manager)
        raise



def check_storage(path):
    with tempfile.NamedTemporaryFile(dir=path, prefix=".queuetie-startup-") as probe:
        probe.write(b"queuetie")
        probe.flush()


def publish_certificate(pem, trust):
    target = trust / "queuetie-studio-ca.crt"
    try:
        if target.read_text(encoding="ascii") == pem:
            return
    except FileNotFoundError:
        pass
    with tempfile.NamedTemporaryFile(mode="w", dir=trust, delete=False, encoding="ascii") as staged:
        path = Path(staged.name)
        try:
            staged.write(pem)
            staged.close()
            path.chmod(0o644)
            path.replace(target)
        finally:
            path.unlink(missing_ok=True)


def main():
    host = os.environ.get("QUEUETIE_STUDIO_HOST", "")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", host):
        raise SystemExit("Set QUEUETIE_STUDIO_HOST to the NAS IPv4 address or DNS name.")
    password = os.environ.pop("QUEUETIE_STUDIO_PASSWORD", "")
    if not 16 <= len(password.encode()) <= 72 or password.startswith("REPLACE_WITH_") or "\n" in password:
        raise SystemExit("Set QUEUETIE_STUDIO_PASSWORD to a unique password of 16 to 72 bytes.")
    queue = Path(os.environ["QUEUETIE_DATA"])
    storage = queue / ".studio"
    try:
        check_storage(queue)
        storage.mkdir(mode=0o700, exist_ok=True)
        check_storage(storage)
        lock_file = (storage / "launcher.lock").open("a+b")
    except OSError as exc:
        raise SystemExit(f"Queue storage is unavailable. Mount a writable persistent volume at /queue: {exc}") from exc
    with lock_file as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another studio instance is using this queue.")
        return supervise(queue, storage, password)


def supervise(queue, storage, password):
    updates = storage / "updates"
    updates.mkdir(mode=0o700, exist_ok=True)
    os.environ["QUEUETIE_STUDIO_UPDATES"] = str(updates)
    env = {**os.environ, "XDG_DATA_HOME": str(storage), "XDG_CONFIG_HOME": str(storage)}
    hashed = subprocess.run(["caddy", "hash-password"], input=password + "\n",
                            capture_output=True, text=True, check=True).stdout.strip()
    if not re.fullmatch(r"\$2[aby]\$.{56}", hashed):
        raise SystemExit("Could not prepare studio dashboard authentication.")
    proxy = subprocess.Popen(["caddy", "run", "--adapter", "caddyfile", "--config", "/opt/studio/Caddyfile"],
                             env={**env, "QUEUETIE_STUDIO_HASH": hashed})
    manager = None

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        current = runtime_for(updates, "active.json")[0] or Path("/app")
        pending = updates / "pending.json"
        previous = read_json(updates / "status.json", {"state": "idle"})
        if not pending.exists() and previous["state"] in ("downloading", "draining", "restarting"):
            status(updates, "failed", error="The previous update was interrupted. Check for updates again.")
        manager, current = apply_pending(updates, queue, current)
        certificate = storage / "caddy/pki/authorities/local/root.crt"
        trust = Path("/trust")
        fingerprint = None
        export_failed = False
        next_export = 0
        while proxy.poll() is None:
            if manager.poll() is not None:
                if not pending.exists():
                    break
                manager, current = apply_pending(updates, queue, current)
            if time.monotonic() >= next_export:
                next_export = time.monotonic() + 5
                try:
                    if certificate.is_file():
                        pem = certificate.read_text(encoding="ascii")
                        fingerprint_now = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
                        if fingerprint_now != fingerprint:
                            print("Studio public CA SHA-256 fingerprint: " + fingerprint_now, flush=True)
                            fingerprint = fingerprint_now
                        publish_certificate(pem, trust)
                        export_failed = False
                except (OSError, ValueError) as exc:
                    if not export_failed:
                        print("Could not export the public studio CA. Mount a writable Docker volume at /trust "
                              f"or repair its configured ownership. The manager remains online. {exc}", flush=True)
                    export_failed = True
            time.sleep(1)
        return proxy.returncode or manager.returncode or 1
    except KeyboardInterrupt:
        return 0
    finally:
        if manager is not None:
            stop_process(manager)
        stop_process(proxy)


if __name__ == "__main__":
    sys.exit(main())
