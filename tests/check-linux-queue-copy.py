"""Rehearse the packaged Linux chooser with scripted dialog selections."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import signal
import sys
import tempfile
from urllib.request import urlopen

suite = Path(sys.argv[1]).resolve()
runtime = suite / "Runtime"
sys.path.insert(0, str(runtime))
import queue_storage


def executable(folder, name, source):
    path = folder / name
    path.write_text("#!/usr/bin/env python3\n" + source, encoding="utf-8")
    path.chmod(0o755)
    return path


with tempfile.TemporaryDirectory(prefix="queuetie backup rehearsal ") as temporary:
    root = Path(temporary)
    state = root / "state"
    source = state / "queuetie" / "Queue"
    source.mkdir(parents=True)
    with sqlite3.connect(source / "queue.sqlite") as db:
        db.row_factory = sqlite3.Row
        queue_storage.migrate(db, "colorbars")
    artifact = source / "frame_0001.png"
    artifact.write_bytes(b"disposable completed frame")
    os.link(artifact, source / "preview_0001.png")
    backup = root / "Queue Backup"
    restored = root / "Queue Restored"
    responses = root / "responses.json"
    executable(root, "zenity", """
import json
import os
from pathlib import Path
import sys
plan = Path(os.environ["DIALOG_RESPONSES"])
responses = json.loads(plan.read_text())
option, value, code = responses.pop(0)
assert sys.argv[1] == option, (sys.argv, option)
plan.write_text(json.dumps(responses))
if value:
    print(value)
sys.exit(code)
""")
    blender = executable(root, "blender", """
import runpy
import sys
runpy.run_path(sys.argv[sys.argv.index("--python") + 1], run_name="__main__")
""")
    environment = {**os.environ, "PATH": str(root) + ":" + os.environ["PATH"],
                   "XDG_DATA_HOME": str(state), "QUEUETIE_BLENDER": str(blender),
                   "DIALOG_RESPONSES": str(responses)}
    environment.pop("QUEUETIE_DATA", None)

    def launch(*plan, succeeds=True):
        responses.write_text(json.dumps(plan))
        result = subprocess.run([suite / "Queue-Backup.sh"], env=environment, timeout=30)
        assert (result.returncode == 0) == succeeds
        assert json.loads(responses.read_text()) == []

    launch(("--list", "", 1))
    launch(("--list", "Back up queue", 0), ("--file-selection", str(root), 0),
           ("--entry", backup.name, 0), ("--info", "", 0))
    launch(("--list", "Restore from backup", 0), ("--file-selection", str(backup), 0),
           ("--file-selection", str(root), 0), ("--entry", restored.name, 0), ("--info", "", 0))
    selected = state / "queuetie" / "queue-folder.txt"
    assert selected.read_text().strip() == str(restored.resolve())
    for queue in (backup, restored):
        assert (queue / "queue.sqlite").read_bytes() == (source / "queue.sqlite").read_bytes()
        assert (queue / artifact.name).read_bytes() == artifact.read_bytes()
        assert (queue / artifact.name).samefile(queue / "preview_0001.png")
    launch(("--list", "Back up queue", 0), ("--file-selection", str(root), 0),
           ("--entry", backup.name, 0), ("--error", "", 0), succeeds=False)
    assert (backup / artifact.name).read_bytes() == artifact.read_bytes()
    if "--start-restored" in sys.argv:
        from runtime_paths import linux_queue_directory

        old_data_home = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = str(state)
        try:
            assert linux_queue_directory() == restored.resolve()
        finally:
            if old_data_home is None:
                os.environ.pop("XDG_DATA_HOME")
            else:
                os.environ["XDG_DATA_HOME"] = old_data_home

        manager_environment = {**environment, "QUEUETIE_DATA": str(restored),
                               "QUEUETIE_RENDERER_MODULE": "render_modules.colorbars"}
        with subprocess.Popen([sys.executable, "-u", runtime / "queuetie.py", "--port", "0"],
                              env=manager_environment, text=True, stdout=subprocess.PIPE) as manager:
            try:
                line = manager.stdout.readline()
                assert line.startswith("queuetie is running at "), line
                with urlopen(line.split()[-1] + "/workers", timeout=5) as response:
                    assert json.load(response)["renderer_id"] == "colorbars"
            finally:
                if manager.poll() is None:
                    manager.send_signal(signal.SIGINT)
                assert manager.wait(timeout=10) == 0
        assert (restored / artifact.name).read_bytes() == artifact.read_bytes()
    if "--native-dialog" in sys.argv:
        native_environment = {**environment, "PATH": os.environ["PATH"]}
        with subprocess.Popen([suite / "Queue-Backup.sh"], env=native_environment) as process:
            try:
                window = subprocess.check_output(
                    ["xdotool", "search", "--sync", "--onlyvisible", "--name", "^queuetie Queue Backup$"],
                    text=True, timeout=20,
                ).splitlines()[0]
                subprocess.run(["xdotool", "windowfocus", "--sync", window, "key", "Escape"], check=True, timeout=10)
                assert process.wait(timeout=10) == 0
            finally:
                if process.poll() is None:
                    process.terminate()
    print("Packaged Linux backup, restore, cancellation, and existing destination checks passed.")
