"""Bounded Blender snapshot bundles and content-addressed render inputs."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import zipfile

MODES = ("managed", "verified-shared")
MAX_FILES = 256
MAX_BYTES = (1 << 63) - 1
MAX_MANIFEST = 256 * 1024
STORE_BYTES = 8 * 1024**3
CACHE_BYTES = 1024**3
CHUNK = 1024**2
DIGEST = re.compile(r"[a-f0-9]{64}")
STORE_LOCK = threading.Lock()
UPLOAD_SLOTS = threading.BoundedSemaphore(2)


def fingerprint(source, destination=None, limit=MAX_BYTES):
    digest = hashlib.sha256()
    size = 0
    while data := source.read(CHUNK):
        size += len(data)
        if size > limit:
            raise ValueError("Asset exceeds the snapshot size limit")
        digest.update(data)
        if destination is not None:
            destination.write(data)
    return {"sha256": digest.hexdigest(), "size": size}


def check(source, entry, destination=None):
    if fingerprint(source, destination, entry["size"]) != {
        "sha256": entry["sha256"], "size": entry["size"],
    }:
        raise ValueError("Asset size or SHA-256 differs from the submitted snapshot")


def validate(manifest, path_key):
    if (not isinstance(manifest, dict) or set(manifest) != {"schema", "mode", "project", "dependencies"}
            or type(manifest["schema"]) is not int or manifest["schema"] != 1
            or manifest["mode"] not in MODES or not isinstance(manifest["dependencies"], list)
            or len(manifest["dependencies"]) > MAX_FILES):
        raise ValueError("Invalid asset manifest")
    paths, blobs = set(), {}
    for entry, is_project in [(manifest["project"], True), *((item, False) for item in manifest["dependencies"])]:
        keys = {"sha256", "size"} if is_project else {"path", "sha256", "size"}
        if (not isinstance(entry, dict) or set(entry) != keys
                or not isinstance(entry["sha256"], str) or not DIGEST.fullmatch(entry["sha256"])
                or type(entry["size"]) is not int or not (int(is_project) <= entry["size"] <= MAX_BYTES)):
            raise ValueError("Invalid asset record")
        if not is_project:
            path = entry["path"]
            if not isinstance(path, str) or not path or len(path) > 4096 or "\x00" in path:
                raise ValueError("Invalid asset path")
            key = path_key(path)
            if key in paths:
                raise ValueError("Duplicate dependency path")
            paths.add(key)
        digest, size = entry["sha256"], entry["size"]
        if blobs.setdefault(digest, size) != size:
            raise ValueError("Conflicting sizes for an asset digest")
    if manifest["project"]["size"] + sum(entry["size"] for entry in manifest["dependencies"]) > MAX_BYTES:
        raise ValueError("Invalid total snapshot size")
    return manifest


def files(manifest):
    project = manifest["project"]
    result = {project["sha256"]: project["size"]}
    if manifest["mode"] == "managed":
        result.update((entry["sha256"], entry["size"]) for entry in manifest["dependencies"])
    return result


def build_bundle(output, project, paths, mode, path_key):
    if len(paths) > MAX_FILES:
        raise ValueError("A snapshot can reference up to 256 dependencies")
    with project.open("rb") as source:
        project_entry = fingerprint(source)
    entries, inputs = [], {project_entry["sha256"]: project}
    remaining = MAX_BYTES - project_entry["size"]
    for path in paths:
        if not Path(path).is_file():
            raise ValueError("Cannot read a snapshot dependency: " + path)
        with open(path, "rb") as source:
            entry = fingerprint(source, limit=remaining)
        remaining -= entry["size"]
        inputs.setdefault(entry["sha256"], Path(path))
        entries.append(dict(entry, path=path))
    manifest = validate(dict(schema=1, mode=mode, project=project_entry, dependencies=entries), path_key)
    raw = json.dumps(manifest, ensure_ascii=True).encode("utf-8")
    if len(raw) > MAX_MANIFEST:
        raise ValueError("Asset manifest is too large")
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("manifest.json", raw)
        for digest in files(manifest):
            archive.write(inputs[digest], "blobs/" + digest)


def store_usage(store):
    return sum(path.stat().st_size for path in store.iterdir() if DIGEST.fullmatch(path.name))


def prune_store(store, extra, *, allow_active=False):
    used = store_usage(store)
    if used + extra <= STORE_BYTES:
        return
    candidates = sorted((path for path in store.iterdir() if DIGEST.fullmatch(path.name)),
                        key=lambda path: path.stat().st_mtime)
    for path in candidates:
        info = path.stat()
        if info.st_nlink == 1:
            path.unlink()
            used -= info.st_size
            if used + extra <= STORE_BYTES:
                return
    if allow_active:
        return  # Pinned files are protected by admission checks on the queue volume.
    raise ValueError("Managed asset storage is full. Delete completed jobs to free their snapshots.")


def ingest(root, archive_path, folder, project_name, path_key):
    store = root / ".assets"
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = archive.infolist()
            names = {member.filename for member in members}
            if (len(members) > MAX_FILES + 2 or len(names) != len(members) or "manifest.json" not in names
                    or any(member.compress_type != zipfile.ZIP_STORED or member.flag_bits & 1 for member in members)
                    or archive.getinfo("manifest.json").file_size > MAX_MANIFEST):
                raise ValueError("Invalid snapshot archive")
            manifest = validate(json.loads(archive.read("manifest.json")), path_key)
            required = files(manifest)
            if names != {"manifest.json", *("blobs/" + digest for digest in required)}:
                raise ValueError("Snapshot archive does not match its manifest")
            project_digest = manifest["project"]["sha256"]
            with tempfile.TemporaryDirectory(dir=archive_path.parent) as staged:
                for digest, size in required.items():
                    name = "blobs/" + digest
                    if archive.getinfo(name).file_size != size:
                        raise ValueError("Snapshot archive asset size differs from its manifest")
                    with archive.open(name) as source, (Path(staged) / digest).open("wb") as target:
                        check(source, {"sha256": digest, "size": size}, target)
                with STORE_LOCK:
                    store.mkdir(exist_ok=True)
                    prune_store(store, sum(size for digest, size in required.items() if not (store / digest).exists()), allow_active=True)
                    pins = folder / "asset-files"
                    pins.mkdir()
                    for digest, size in required.items():
                        blob = store / digest
                        if blob.exists():
                            with blob.open("rb") as source:
                                check(source, {"sha256": digest, "size": size})
                        else:
                            (Path(staged) / digest).replace(blob)
                        os.link(blob, pins / digest)
                        if digest == project_digest:
                            os.link(blob, folder / project_name)
            return manifest
    except (zipfile.BadZipFile, UnicodeError, RuntimeError) as exc:
        raise ValueError("Invalid snapshot archive") from exc


def pinned_file(scene, manifest, digest):
    if digest == manifest["project"]["sha256"]:
        return scene
    return scene.parent / "asset-files" / digest


def prepare_cache(cache, required):
    cache.mkdir(exist_ok=True)
    unused = [path for path in cache.iterdir() if path.name.removesuffix(".part") not in required]
    used = sum(path.stat().st_size for path in unused) + sum(required.values())
    for path in sorted(unused, key=lambda path: path.stat().st_mtime):
        if used <= CACHE_BYTES:
            break
        used -= path.stat().st_size
        path.unlink()


def download(cache, digest, size, connect, active):
    """Resume a pending blob on the next attempt and expose only checked bytes."""
    ready, pending = cache / digest, cache / (digest + ".part")
    entry = {"sha256": digest, "size": size}
    if ready.is_file():
        with ready.open("rb") as source:
            check(source, entry)
        os.utime(ready, None)
        return ready
    pending.touch(exist_ok=True)
    offset = pending.stat().st_size
    if offset > size:
        pending.unlink()
        raise ValueError("Partial asset exceeded the expected size")
    if offset < size:
        with connect(digest, offset) as source, pending.open("ab") as target:
            expected_range = f"bytes {offset}-{size - 1}/{size}"
            if (source.status != (206 if offset else 200)
                    or source.headers.get("Content-Length") != str(size - offset)
                    or (offset and source.headers.get("Content-Range") != expected_range)):
                raise ValueError("Invalid asset download response")
            remaining = size - offset
            while remaining and active():
                data = source.read(min(CHUNK, remaining))
                if not data:
                    break
                target.write(data)
                remaining -= len(data)
            if remaining:
                raise ConnectionError("Asset transfer was interrupted")
    try:
        with pending.open("rb") as source:
            check(source, entry)
    except ValueError:
        pending.unlink(missing_ok=True)
        raise
    pending.replace(ready)
    return ready


def copy_verified(source_path, target_path, entry):
    with source_path.open("rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("Shared assets must be regular files")
        with target_path.open("wb") as target:
            check(source, entry, target)
