"""Build the manager-only ZIP used by the studio updater."""
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from queue_storage import SCHEMA_VERSION
from studio_update import REQUIRED_FILES
from updates import STUDIO_ASSET, VERSION


def package(output):
    # Match the native Mac/Windows/Linux updater contract. Do not remove files or
    # rewrite the updater's own required-file list while packaging.
    paths = (REQUIRED_FILES - {"release.json"}) | {
        path.relative_to(ROOT).as_posix() for path in (ROOT / "render_modules").glob("*.py")
    }
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            archive.write(ROOT / path, path)
        archive.writestr("release.json", json.dumps({
            "version": VERSION, "queue_schema": SCHEMA_VERSION, "studio_api": 1,
        }))


if __name__ == "__main__":
    package(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / STUDIO_ASSET)
