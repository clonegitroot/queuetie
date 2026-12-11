"""Per-user storage shared by the Blender-hosted launchers."""
import os
from pathlib import Path
import sys


def data_directory():
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "queuetie"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "queuetie"
    return linux_data_directory()


def linux_data_directory():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "queuetie"


def linux_queue_directory():
    if override := os.environ.get("QUEUETIE_DATA"):
        return Path(override)
    directory = linux_data_directory()
    try:
        selected = Path((directory / "queue-folder.txt").read_text(encoding="utf-8").strip())
        if selected.is_absolute():
            return selected
    except FileNotFoundError:
        pass
    return directory / "Queue"
