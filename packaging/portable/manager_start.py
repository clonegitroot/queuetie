"""Start the manager using Blender's bundled Python."""
import os
from pathlib import Path
import sys
import threading
import webbrowser

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime_paths import data_directory, linux_queue_directory

def manager_online(dashboard):
    from desktop_update import manager_present
    return manager_present(dashboard.rsplit(":", 1)[-1])


def main():
    port = os.environ.get("QUEUETIE_PORT", "8765")
    dashboard = f"http://127.0.0.1:{port}"
    open_dashboard = os.environ.get("QUEUETIE_NO_BROWSER") != "1"
    child_runtime = os.environ.get("QUEUETIE_DESKTOP_CHILD_RUNTIME")
    if not child_runtime and manager_online(dashboard):
        print(f"queuetie is already running at {dashboard}", flush=True)
        if open_dashboard:
            webbrowser.open(dashboard)
        return
    default_queue = linux_queue_directory() if sys.platform.startswith("linux") else data_directory() / "Queue"
    os.environ.setdefault("QUEUETIE_DATA", str(default_queue))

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

    if child_runtime:
        sys.path.insert(0, child_runtime)
        from queuetie import ManagerInUseError, main as start_manager

        try:
            start_manager()
        except ManagerInUseError as exc:
            print(str(exc), file=sys.stderr, flush=True)
            return 2
        return 0

    from desktop_update import supervise

    queue = Path(os.environ["QUEUETIE_DATA"]).resolve()
    script = str(Path(__file__).resolve())
    return supervise(queue / ".desktop-updates", Path(script).parent, port,
                     lambda runtime: [bpy.app.binary_path, "--background", "--factory-startup",
                                      "--disable-autoexec", "--python-exit-code", "1", "--python", script],
                     on_ready=ready if open_dashboard else None)


if __name__ == "__main__":
    result = main()
    if result:
        sys.exit(result)
