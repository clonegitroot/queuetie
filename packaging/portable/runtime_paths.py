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
    return Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "queuetie"
