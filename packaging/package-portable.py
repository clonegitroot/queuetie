"""Assemble suite archives with the same manager, worker, and Blender extension."""
from pathlib import Path
import os
import shutil
import sys
import tarfile
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
PLATFORM = ROOT / "packaging"
MANIFEST = ROOT / "addon" / "blender_manifest.toml"


def archive_zip(output, directory):
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(directory.parent))


def copy_runtime(suite, windows=False):
    runtime = suite / "Runtime"
    runtime.mkdir(parents=True)
    for name in ("lan.py", "queuetie.py", "design-system.css", "notification-icon.png", "notification-worker.js", "notifications.py", "queue_state.py", "queue_storage.py", "updates.py",
                 "thumbnails.py", "studio_update.py", "asset_paths.py", "verified_assets.py", "submit.py", "dashboard.html"):
        shutil.copyfile(ROOT / name, runtime / name)
    for name in ("worker_start.py", "manager_start.py", "runtime_paths.py", "desktop_update.py", "queue_copy.py"):
        shutil.copyfile(PLATFORM / "portable" / name, runtime / name)
    shutil.copytree(ROOT / "render_modules", runtime / "render_modules", ignore=shutil.ignore_patterns("__pycache__"))
    if windows:
        windows_script("launch.cmd", runtime / "launch.cmd")
    else:
        shutil.copy2(PLATFORM / "portable" / "launch.sh", runtime / "launch.sh")


def windows_script(filename, target):
    text = (PLATFORM / "windows" / filename).read_text(encoding="utf-8")
    target.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))


def package(stage):
    version = tomllib.loads(MANIFEST.read_text(encoding="utf-8"))["version"]
    extension = ROOT / f"queuetie-{version}.zip"
    with ZipFile(extension, "w", ZIP_DEFLATED) as archive:
        for path in sorted((ROOT / "addon").glob("*.*")):
            archive.write(path, path.name)
        archive.write(ROOT / "asset_paths.py", "asset_paths.py")
        archive.write(ROOT / "verified_assets.py", "verified_assets.py")

    windows = stage / "queuetie for Windows"
    copy_runtime(windows, windows=True)
    for role in ("manager", "worker"):
        name = f"Start-queuetie-{role}.cmd"
        windows_script(name, windows / name)
    windows_script("README.txt", windows / "Read Me.txt")
    if workstation := os.environ.get("QUEUETIE_WINDOWS_APP"):
        shutil.copyfile(workstation, windows / "queuetie.exe")
    shutil.copyfile(extension, windows / "Install in Blender.zip")
    shutil.copyfile(PLATFORM / "after-effects" / "Queuetie.jsx", windows / "Queuetie for After Effects.jsx")
    archive_zip(ROOT / "queuetie-windows.zip", windows)

    windows_worker = stage / "queuetie Windows Worker"
    copy_runtime(windows_worker, windows=True)
    windows_script("Start-queuetie-worker.cmd", windows_worker / "Start-queuetie-worker.cmd")
    windows_script("WORKER-README.txt", windows_worker / "Read Me.txt")
    archive_zip(ROOT / "queuetie-windows-worker.zip", windows_worker)

    linux = stage / "queuetie for Linux"
    copy_runtime(linux)
    for role in ("Manager", "Worker"):
        shutil.copy2(PLATFORM / "portable" / f"Start-{role}", linux / f"Start-{role}.sh")
    shutil.copy2(PLATFORM / "portable" / "Queue-Backup", linux / "Queue-Backup.sh")
    shutil.copyfile(PLATFORM / "portable" / "LINUX-README.txt", linux / "Read Me.txt")
    shutil.copyfile(extension, linux / "Install in Blender.zip")
    with tarfile.open(ROOT / "queuetie-linux.tar.gz", "w:gz") as archive:
        archive.add(linux, arcname=linux.name)

    mac = stage / "Mac"
    copy_runtime(mac)
    shutil.copy2(PLATFORM / "portable" / "Start-Worker", mac / "Start Worker.command")
    shutil.copyfile(PLATFORM / "after-effects" / "Queuetie.jsx", mac / "Queuetie for After Effects.jsx")


if __name__ == "__main__":
    package(Path(sys.argv[1]))
