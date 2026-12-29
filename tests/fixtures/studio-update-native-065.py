"""Frozen native 0.6.5 update-reader contract; no network or installed-app access."""
from io import BytesIO
import json, os, re, shutil, stat
from zipfile import ZipFile
SCHEMA_VERSION = 4
REQUIRED_FILES = frozenset({
    "queuetie.py", "design-system.css", "notification-icon.png", "notification-worker.js", "notifications.py", "queue_state.py", "queue_storage.py", "lan.py", "updates.py", "studio_update.py",
    "thumbnails.py", "asset_paths.py", "verified_assets.py", "dashboard.html",
    "addon/__init__.py", "addon/blender_manifest.toml", "render_modules/__init__.py", "release.json",
})

def unpack(payload, destination, version):
    with ZipFile(BytesIO(payload)) as archive:
        members = archive.infolist()
        names = {member.filename for member in members}
        if (not REQUIRED_FILES <= names or len(names) != len(members)
                or len(members) > 80 or sum(member.file_size for member in members) > 16 * 1024**2):
            raise ValueError("This update package has an unexpected layout.")
        for member in members:
            if (member.filename not in REQUIRED_FILES
                    and not re.fullmatch(r"render_modules/[a-z_][a-z_0-9]*\.py", member.filename)):
                raise ValueError("This update contains a file outside the manager runtime.")
            if member.is_dir() or stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError("Update packages may contain only regular files.")
        manifest = json.loads(archive.read("release.json"))
        if manifest != {"version": version, "queue_schema": SCHEMA_VERSION, "studio_api": 1}:
            raise ValueError("This release requires a new container image or queue migration.")
        for member in members:
            target = destination / member.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output)
                output.flush()
                os.fsync(output.fileno())
