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
    embedded = {"notifications.py", "design-system.css", "notification-icon.png", "notification-worker.js"}
    paths = (REQUIRED_FILES - {"release.json"} - embedded) | {
        str(path.relative_to(ROOT)) for path in (ROOT / "render_modules").glob("*.py")
    }
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            data = (ROOT / path).read_bytes()
            if path.endswith(".py"):
                source = data.decode()
                source = source.replace("from notifications import", "from render_modules.notifications import")
                if path == "studio_update.py":
                    for name in embedded:
                        source = source.replace('"' + name + '", ', '').replace('"' + name + '",', '')
                if path == "queuetie.py":
                    for name in ("notification-worker.js", "notification-icon.png"):
                        source = source.replace('(Path(__file__).parent / "' + name + '").read_bytes()', repr((ROOT / name).read_bytes()))
                    source = source.replace('(Path(__file__).parent / filename).read_bytes()', repr((ROOT / "design-system.css").read_bytes()))
                data = source.encode()
            if path == "dashboard.html":
                data = data.replace(b'<link rel="stylesheet" href="/design-system.css">', b'<style>' + (ROOT / "design-system.css").read_bytes() + b'</style>')
            archive.writestr(path, data)
        archive.write(ROOT / "notifications.py", "render_modules/notifications.py")
        archive.writestr("release.json", json.dumps({
            "version": VERSION, "queue_schema": SCHEMA_VERSION, "studio_api": 1,
        }))


if __name__ == "__main__":
    package(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / STUDIO_ASSET)
