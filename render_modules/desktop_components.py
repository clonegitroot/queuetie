"""Desktop-only component inventory and verified launcher delivery."""
import ctypes
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
from zipfile import ZipFile

import studio_update
from updates import VERSION, version_tuple

WINDOWS_SETUP = None
MAC_ID = "de.heystudio.queuetie"


def installation():
    if not os.environ.get("QUEUETIE_DESKTOP_UPDATES"):
        return None
    base = os.environ.get("QUEUETIE_LAUNCHER_BASE")
    if sys.platform == "darwin":
        return Path(base).parents[1] if base else Path("/Applications/queuetie.app")
    if os.name == "nt":
        return Path(base).parent if base else Path(os.environ["LOCALAPPDATA"]) / "Programs/queuetie"
    return None


def mac_version(app):
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if info.get("CFBundleIdentifier") != MAC_ID or info.get("CFBundleExecutable") != "queuetie":
        raise ValueError("The installed application could not be identified.")
    return info["CFBundleShortVersionString"]


def launcher_version(app):
    if not app or app.is_symlink() or not app.is_dir():
        return None
    if sys.platform == "darwin":
        return mac_version(app)
    if not (app / "queuetie.exe").is_file():
        return None
    source = (app / "Runtime/updates.py").read_text(encoding="utf-8")
    match = re.search(r'^VERSION = "([0-9.]+)"', source, re.M)
    return match.group(1) if match else None


def blender_versions():
    if sys.platform == "darwin":
        root = Path.home() / "Library/Application Support/Blender"
    elif os.name == "nt":
        root = Path(os.environ["APPDATA"]) / "Blender Foundation/Blender"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "blender"
    versions = []
    for path in sorted(root.glob("*/extensions/*/queuety/blender_manifest.toml")):
        try:
            profile = path.parents[3].name
            if not re.fullmatch(r"[0-9]+\.[0-9]+", profile) or path.stat().st_size > 65536:
                continue
            manifest = path.read_text(encoding="utf-8")
            match = re.search(r'^version\s*=\s*"([0-9.]+)"', manifest, re.M)
            if match and version_tuple(match[1]):
                versions.append(dict(profile=profile, version=match[1]))
        except (OSError, UnicodeError):
            continue
    return versions


def inventory():
    try:
        version = launcher_version(installation())
    except (OSError, ValueError, KeyError, plistlib.InvalidFileException):
        version = None
    pending = WINDOWS_SETUP is not None and WINDOWS_SETUP.poll() is None
    return dict(manager=VERSION, launcher=version, addons=blender_versions(), pending=pending,
                can_update=bool(not pending and version_tuple(version) and version_tuple(version) < version_tuple(VERSION)))


def release_asset(release, name):
    if (release.get("tag_name", "").removeprefix("v") != VERSION
            or release.get("draft") or release.get("prerelease")):
        raise ValueError("Update the manager first, then check the launcher again.")
    for asset in release.get("assets", []):
        if (asset.get("name") == name and asset.get("state") == "uploaded"
                and type(asset.get("id")) is int and asset["id"] > 0
                and type(asset.get("size")) is int and 0 < asset["size"] <= 256 * 1024**2
                and re.fullmatch(r"sha256:[0-9a-f]{64}", asset.get("digest") or "")):
            return asset
    raise ValueError("A verified launcher download is unavailable for this release.")


def install_mac(app, payload):
    # Stage beside the app so a single filesystem exchange can preserve the old bundle.
    with tempfile.TemporaryDirectory(dir=app.parent, prefix=".queuetie-") as directory:
        stage = Path(directory)
        archive = stage / "update.zip"
        archive.write_bytes(payload)
        with ZipFile(archive) as package:
            if sum(item.file_size for item in package.infolist()) > 512 * 1024**2:
                raise ValueError("The launcher package is too large.")
            for item in package.infolist():
                path = Path(item.filename)
                if path.is_absolute() or ".." in path.parts or (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Invalid launcher archive.")
        subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, stage / "unpacked"], check=True, timeout=90)
        candidate = stage / "unpacked/queuetie.app"
        if mac_version(candidate) != VERSION or not (candidate / "Contents/Resources/desktop_update.py").is_file():
            raise ValueError("The launcher package does not match the manager.")
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", candidate], check=True, timeout=30)
        if launcher_version(app) is None or version_tuple(mac_version(app)) >= version_tuple(VERSION):
            raise ValueError("The launcher changed during download. Check again.")
        swap = ctypes.CDLL(None, use_errno=True).renamex_np
        swap.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        if swap(os.fsencode(candidate), os.fsencode(app), 2) != 0:  # RENAME_SWAP
            raise OSError(ctypes.get_errno(), "Could not exchange app bundles")
        try:
            candidate.replace(app.parent / (".queuetie-previous-" + stage.name))
        except OSError:
            if swap(os.fsencode(candidate), os.fsencode(app), 2) != 0:
                raise RuntimeError("Could not retain the previous launcher.")
            raise
    return "Launcher updated. Quit and reopen queuetie to use it."


def install_windows(app, payload, digest):
    if app.resolve() != (Path(os.environ["LOCALAPPDATA"]) / "Programs/queuetie").resolve():
        raise ValueError("Automatic setup requires the standard Windows installation folder.")
    global WINDOWS_SETUP
    # Run the published per-user installer only after the native shell and supervisor exit.
    with tempfile.NamedTemporaryFile(dir=app, prefix="update-", suffix=".exe", delete=False) as file:
        file.write(payload)
        installer = Path(file.name)
    script = """
$ErrorActionPreference = 'Stop'
$setup = $env:QUEUETIE_SETUP
try {
    $deadline = (Get-Date).AddHours(1)
    while ((Get-Process -Id $env:QUEUETIE_PID -ErrorAction SilentlyContinue) -or
           (Get-Process -Name queuetie -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $env:QUEUETIE_APP })) {
        if ((Get-Date) -ge $deadline) { exit 1 }
        Start-Sleep -Seconds 1
    }
    if ((Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ne $env:QUEUETIE_DIGEST) { exit 1 }
    $app = $env:QUEUETIE_APP
    Get-ChildItem Env:QUEUETIE_* | Remove-Item
    $result = Start-Process -FilePath $setup -ArgumentList '/S' -Wait -PassThru
    if ($result.ExitCode -eq 0) { Start-Process -FilePath $app }
} finally { Remove-Item -LiteralPath $setup -ErrorAction SilentlyContinue }
"""
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        WINDOWS_SETUP = subprocess.Popen([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                         env={**os.environ, "QUEUETIE_SETUP": str(installer), "QUEUETIE_PID": str(os.getpid()),
                              "QUEUETIE_APP": str(app / "queuetie.exe"), "QUEUETIE_DIGEST": digest},
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:
        installer.unlink(missing_ok=True)
        raise
    return "Quit queuetie from the tray within an hour. Setup will update and reopen it."


def update_launcher():
    # The manager serializes this with runtime updates, restarts and queue backups.
    if not inventory()["can_update"]:
        raise ValueError("Check the installed launcher version again.")
    app = installation()
    mac = sys.platform == "darwin"
    asset = release_asset(studio_update.github_release(),
                          "queuetie-macos.zip" if mac else "queuetie-windows-setup.exe")
    payload = studio_update.download(asset)
    if mac:
        return install_mac(app, payload)
    return install_windows(app, payload, asset["digest"].split(":")[1])
