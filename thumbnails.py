"""Small, disposable dashboard previews generated from canonical frames."""
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile
import threading

CACHE_BYTES = 32 * 1024 * 1024
CACHE_FILES = 192
CACHE_LOCK = threading.Lock()
CONVERSIONS = threading.BoundedSemaphore(2)
PENDING = {}


def small_png(source, max_edge):
    with source.open("rb") as stream:
        header = stream.read(24)
    return (len(header) == 24 and header[:8] == b"\x89PNG\r\n\x1a\n"
            and max(struct.unpack(">II", header[16:24])) <= max_edge
            and source.stat().st_size <= 1024 * 1024)


def trim(directory, keep):
    files = sorted((file for file in directory.glob("*.png") if file != keep),
                   key=lambda file: file.stat().st_mtime, reverse=True)
    total = keep.stat().st_size
    for index, file in enumerate(files, 2):
        size = file.stat().st_size
        if index > CACHE_FILES or total + size > CACHE_BYTES:
            file.unlink(missing_ok=True)
        else:
            total += size


def image_bytes(source, project, executable, renderer, cache, max_edge):
    if small_png(source, max_edge):
        return source.read_bytes()
    converter = getattr(renderer, "thumbnail_command", None)
    if not converter:
        return source.read_bytes() if source.suffix.lower() == ".png" and source.stat().st_size <= 1024 * 1024 else None
    stat = source.stat()
    key = hashlib.sha256(f"{source.resolve()}:{stat.st_ino}:{stat.st_mtime_ns}:{stat.st_size}:{max_edge}".encode()).hexdigest()
    destination = cache / f"{key}.png"
    with CACHE_LOCK:
        if destination.is_file():
            destination.touch()
            return destination.read_bytes()
        pending = PENDING.get(destination)
        if pending is None:
            pending = PENDING[destination] = threading.Event()
            owner = True
        else:
            owner = False
    if not owner:
        pending.wait()
        with CACHE_LOCK:
            return destination.read_bytes() if destination.is_file() else None
    try:
        cache.mkdir(parents=True, exist_ok=True)
        with CONVERSIONS, tempfile.TemporaryDirectory(prefix="preview-", dir=cache) as folder:
            output = Path(folder) / "preview.png"
            subprocess.run(converter(executable, project, source, output, max_edge),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=30)
            current = source.stat()
            if (output.stat().st_size > CACHE_BYTES // 4 or
                    (current.st_ino, current.st_mtime_ns, current.st_size) !=
                    (stat.st_ino, stat.st_mtime_ns, stat.st_size)):
                return None
            with CACHE_LOCK:
                output.replace(destination)
                trim(cache, destination)
                return destination.read_bytes()
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        with CACHE_LOCK:
            PENDING.pop(destination).set()
