"""Start the manager using Blender's bundled Python."""
import json
import os
from pathlib import Path
import sys
import threading
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime_paths import data_directory

def manager_online(dashboard):
    for path, key in (("/health", "ready"), ("/workers", "lan_enabled")):
        try:
            with urlopen(dashboard + path, timeout=1) as response:
                if isinstance(json.load(response).get(key), bool):
                    return True
        except (OSError, URLError, ValueError, AttributeError):
            pass
    return False


def main():
    port = os.environ.get("QUEUETIE_PORT", "8765")
    dashboard = f"http://127.0.0.1:{port}"
    open_dashboard = os.environ.get("QUEUETIE_NO_BROWSER") != "1"
    if manager_online(dashboard):
        print(f"queuetie is already running at {dashboard}", flush=True)
        if open_dashboard:
            webbrowser.open(dashboard)
        return
    os.environ.setdefault("QUEUETIE_DATA", str(data_directory() / "Queue"))
    from queuetie import main as start_manager

    sys.argv = ["queuetie", "--blender", bpy.app.binary_path, "--port", port]
    if address := os.environ.get("QUEUETIE_WORKER_BIND"):
        sys.argv += ["--worker-bind", address]
    if worker_port := os.environ.get("QUEUETIE_WORKER_PORT"):
        sys.argv += ["--worker-port", worker_port]
    device = os.environ.get("QUEUETIE_CYCLES_DEVICE", "").strip().upper()
    if device:
        sys.argv += ["--cycles-device", device]

    def ready():
        if open_dashboard:
            threading.Thread(target=webbrowser.open, args=(dashboard,), daemon=True).start()

    start_manager(on_ready=ready)


if __name__ == "__main__":
    main()
