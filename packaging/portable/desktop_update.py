"""Supervise the desktop manager without replacing installed launcher files."""
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
from urllib.request import Request, urlopen

from queuetie import manager_lock
from studio_update import VERSION_PATTERN, read_json, save_json, status
from updates import VERSION, version_tuple


def request(port, path, action=None):
    req = Request(f"http://127.0.0.1:{port}{path}", data=b"" if action else None,
                  headers={"X-Queuetie-Action": action} if action else {})
    with urlopen(req, timeout=1) as response:
        return json.load(response)


def runtime_at(root, marker):
    try:
        version = (read_json(root / marker) or {}).get("version", "")
    except (OSError, ValueError, AttributeError):
        return None
    if isinstance(version, str) and VERSION_PATTERN.fullmatch(version) and version_tuple(version) > version_tuple(VERSION):
        runtime = root / version
        if (runtime / "queuetie.py").is_file() and not runtime.is_symlink():
            return runtime
    return None


def copy_database(source, destination):
    with closing(sqlite3.connect(source)) as original, closing(sqlite3.connect(destination)) as backup:
        original.backup(backup)


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def supervise(root, base, port, command, on_ready=None):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = {**os.environ, "QUEUETIE_DESKTOP_UPDATES": str(root), "QUEUETIE_LAUNCHER_BASE": str(base)}
    process = None

    def start(runtime, held=False):
        nonlocal process
        process = subprocess.Popen(command(runtime), env={
            **env, "QUEUETIE_DESKTOP_CHILD_RUNTIME": str(runtime),
            "QUEUETIE_START_DRAINED": "1" if held else "0",
        })
        return process

    def ready(child, version):
        deadline = time.monotonic() + 40
        while child.poll() is None and time.monotonic() < deadline:
            try:
                if request(port, "/update-version")["installed"] == version and request(port, "/health")["ready"]:
                    return True
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(.2)
        return False

    def run():
        nonlocal on_ready
        pending = root / "pending.json"
        active = root / "active.json"
        database = root.parent / "queue.sqlite"
        backup = root / "before-update.sqlite"
        current = runtime_at(root, "active.json") or base
        try:
            last_status = read_json(root / "status.json", {"state": "idle"})
            if not pending.is_file() and last_status["state"] in ("downloading", "draining", "restarting"):
                status(root, "failed", error="The previous update was interrupted. Check for updates again.")
        except (OSError, ValueError, TypeError, KeyError):
            pass
        while True:
            candidate = runtime_at(root, "pending.json")
            if candidate and candidate != current:
                try:
                    copy_database(database, backup)
                except (OSError, sqlite3.Error):
                    pending.unlink(missing_ok=True)
                    status(root, "failed", error="Could not back up the queue. The previous manager was kept.")
                    start(current)
                else:
                    try:
                        child = start(candidate, held=True)
                        if not ready(child, candidate.name):
                            raise RuntimeError("The updated manager could not start.")
                        save_json(active, {"version": candidate.name})
                    except (OSError, RuntimeError) as error:
                        if process is not None:
                            stop_process(process)
                        copy_database(backup, database)
                        pending.unlink(missing_ok=True)
                        status(root, "failed", error=f"{error} The previous manager was restored.")
                        start(current)
                    else:
                        current = candidate
                        pending.unlink(missing_ok=True)
                        try:
                            request(port, "/update-drain?action=resume", "update-drain")
                        except (OSError, ValueError):
                            stop_process(child)
                            if not ready(start(current), current.name):
                                status(root, "failed", error="The updated manager could not resume.")
                                return 1
                        status(root, "installed", version=current.name)
            else:
                pending.unlink(missing_ok=True)
                start(current)
            if on_ready:
                if ready(process, VERSION if current == base else current.name):
                    on_ready()
                on_ready = None
            result = process.wait()
            if not pending.is_file():
                return result

    previous = None
    try:
        if os.name != "nt":
            previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
        with manager_lock(root):
            try:
                return run()
            except KeyboardInterrupt:
                return 0
            finally:
                if process is not None:
                    stop_process(process)
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def main():
    arguments = sys.argv[1:]
    port = arguments[arguments.index("--port") + 1] if "--port" in arguments else "8765"
    base = Path(__file__).resolve().parent
    queue = Path(os.environ["QUEUETIE_DATA"]).resolve()
    return supervise(queue / ".desktop-updates", base, port,
                     lambda runtime: [sys.executable, "-u", str(runtime / "queuetie.py"), *arguments])


if __name__ == "__main__":
    sys.exit(main())
