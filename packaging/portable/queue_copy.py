"""Copy stopped queues from the desktop launchers using the manager's copy service."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from queuetie import copy_stopped_queue
from runtime_paths import linux_data_directory, linux_queue_directory


def dialog(*options):
    return subprocess.run(["zenity", *options], text=True, stdout=subprocess.PIPE, check=False)


def choose_folder(title):
    result = dialog("--file-selection", "--directory", "--title", title)
    return Path(result.stdout.rstrip("\n")) if result.returncode == 0 and result.stdout else None


def select_linux_queue(destination):
    directory = linux_data_directory()
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as file:
        temporary = Path(file.name)
        file.write(str(destination) + "\n")
    try:
        temporary.replace(directory / "queue-folder.txt")
    finally:
        temporary.unlink(missing_ok=True)


def linux_dialogs():
    choice = dialog("--list", "--title", "queuetie Queue Backup", "--column", "Action",
                    "--text", "Stop the queue before making a copy.",
                    "Back up queue", "Restore from backup")
    if choice.returncode != 0:
        return
    restoring = choice.stdout.strip() == "Restore from backup"
    source = choose_folder("Choose the backup folder") if restoring else linux_queue_directory()
    if source is None:
        return
    parent = choose_folder("Choose a location for the new queue folder")
    if parent is None:
        return
    suggested = source.name + (" Restored" if restoring else " Backup")
    name = dialog("--entry", "--title", "Name the new queue folder", "--entry-text", suggested,
                  "--text", "Use a new folder name. Keep queue backups private.")
    if name.returncode != 0:
        return
    folder = name.stdout.strip()
    if not folder or Path(folder).name != folder or folder in {".", ".."}:
        raise ValueError("Enter a folder name without a path.")
    destination = (parent / folder).resolve()
    copy_stopped_queue(source, destination)
    if restoring and not os.environ.get("QUEUETIE_DATA"):
        select_linux_queue(destination)
        message = "Restored queue selected. Open queuetie to start it."
    else:
        message = ("Restored copy" if restoring else "Backup saved") + " at " + str(destination)
    dialog("--info", "--no-markup", "--title", "queuetie Queue Backup", "--text", message)


if __name__ == "__main__":
    arguments = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if sys.platform == "win32" and os.environ.get("QUEUETIE_COPY_SOURCE"):
        arguments = [os.environ["QUEUETIE_COPY_SOURCE"], os.environ["QUEUETIE_COPY_DESTINATION"]]
    try:
        if arguments:
            source, destination = map(Path, arguments)
            copy_stopped_queue(source, destination)
        else:
            linux_dialogs()
    except Exception as error:
        if not arguments:
            dialog("--error", "--no-markup", "--title", "queuetie Queue Backup", "--text", str(error))
        sys.exit("Queue copy: " + str(error))
