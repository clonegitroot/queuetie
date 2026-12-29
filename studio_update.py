"""Download and stage verified manager-only updates for the studio supervisor."""
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request
from zipfile import ZipFile

from queue_storage import SCHEMA_VERSION
from updates import REPOSITORY, VERSION, github_release, release_opener, studio_asset, version_tuple

REQUIRED_FILES = frozenset({
    "queuetie.py", "design-system.css", "notification-icon.png", "notification-worker.js", "notifications.py", "queue_state.py", "queue_storage.py", "lan.py", "updates.py", "studio_update.py",
    "thumbnails.py", "asset_paths.py", "verified_assets.py", "dashboard.html",
    "addon/__init__.py", "addon/blender_manifest.toml", "render_modules/__init__.py", "release.json",
})
# Older manager-only archives embedded these resources and relocated notifications.
# Accept that complete layout as well as the native installer's canonical layout.
EMBEDDED_RESOURCES = frozenset({
    "notifications.py", "design-system.css", "notification-icon.png", "notification-worker.js",
})
EMBEDDED_REQUIRED_FILES = (REQUIRED_FILES - EMBEDDED_RESOURCES) | {"render_modules/notifications.py"}

VERSION_PATTERN = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}")


def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path, data):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        # Windows needs the temporary file closed before it can be renamed.
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    if os.name != "nt":
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def status(path, state, **fields):
    save_json(path / "status.json", {"state": state, **fields})


def download(asset):
    headers = {"Accept": "application/octet-stream", "User-Agent": f"queuetie/{VERSION}"}
    token = os.environ.get("QUEUETIE_UPDATE_TOKEN", "").strip()
    if token:
        headers["Authorization"] = "Bearer " + token
    address = f"https://api.github.com/repos/{REPOSITORY}/releases/assets/{asset['id']}"
    opener = release_opener()
    try:
        response = opener.open(Request(address, headers=headers), timeout=12)
    except HTTPError as redirect:
        with redirect:
            target = redirect.headers.get("Location", "")
            parsed = urlsplit(target)
            if (redirect.code not in (302, 307) or parsed.scheme != "https"
                    or parsed.hostname not in ("release-assets.githubusercontent.com", "objects.githubusercontent.com")
                    or parsed.username or parsed.password or parsed.port not in (None, 443)):
                raise ValueError("GitHub did not provide a trusted update download.") from redirect
        response = opener.open(Request(target, headers={"User-Agent": f"queuetie/{VERSION}"}), timeout=20)
    with response:
        payload = response.read(asset["size"] + 1)
    if len(payload) != asset["size"] or "sha256:" + hashlib.sha256(payload).hexdigest() != asset["digest"]:
        raise ValueError("The downloaded update failed the SHA-256 integrity check.")
    return payload


def unpack(payload, destination, version):
    with ZipFile(BytesIO(payload)) as archive:
        members = archive.infolist()
        names = {member.filename for member in members}
        canonical = REQUIRED_FILES <= names
        embedded = EMBEDDED_REQUIRED_FILES <= names and not (EMBEDDED_RESOURCES & names)
        if (not (canonical or embedded) or len(names) != len(members)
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


def stage(root, requested_version):
    release = github_release()
    tag = release.get("tag_name", "")
    if (release.get("draft") or release.get("prerelease") or not version_tuple(tag)
            or tag.lstrip("v") != requested_version or version_tuple(tag) <= version_tuple(VERSION)):
        raise ValueError("The selected release is no longer available. Check for updates again.")
    asset = studio_asset(release)
    if not asset:
        raise ValueError("This release has no verified manager update.")
    payload = download(asset)
    with tempfile.TemporaryDirectory(prefix=".download-", dir=root) as temporary:
        stage_dir = Path(temporary) / "runtime"
        stage_dir.mkdir()
        unpack(payload, stage_dir, requested_version)
        destination = root / requested_version
        if destination.exists():
            shutil.rmtree(destination)
        stage_dir.replace(destination)
