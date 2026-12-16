#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
stage="$(mktemp -d "${TMPDIR:-/tmp}/queuetie-release.XXXXXX")"
trap 'rm -rf "$stage"' EXIT

cd "$root"
python3 packaging/package-portable.py "$stage"

if [[ "${1:-}" == "--workers-only" || "${1:-}" == "--portable-only" ]]; then
    exit 0
fi

app="$stage/Mac/queuetie.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$stage/modules"
sdk="$(xcrun --show-sdk-path)"
for arch in arm64 x86_64; do
    swiftc -sdk "$sdk" -module-cache-path "$stage/modules" -target "$arch-apple-macos13.0" \
        -O -parse-as-library packaging/macos/QueuetieManager.swift -o "$stage/queuetie-$arch"
done
lipo -create "$stage/queuetie-arm64" "$stage/queuetie-x86_64" -output "$app/Contents/MacOS/queuetie"
cp packaging/macos/Info.plist "$app/Contents/Info.plist"
swift -sdk "$sdk" -module-cache-path "$stage/modules" packaging/macos/make-icon.swift "$stage/icon.png"
mkdir -p "$stage/icons"
for size in 16 32 128 256 512 1024; do
    sips -z "$size" "$size" "$stage/icon.png" --out "$stage/icons/$size.png" >/dev/null
done
python3 - "$stage/icons" "$app/Contents/Resources/queuetie.icns" <<'PYICON'
from pathlib import Path
from struct import pack
import sys

source = Path(sys.argv[1])
chunks = []
for size, label in ((16, b"icp4"), (32, b"icp5"), (128, b"ic07"), (256, b"ic08"), (512, b"ic09"), (1024, b"ic10")):
    png = (source / f"{size}.png").read_bytes()
    chunks.append(pack(">4sI", label, len(png) + 8) + png)
contents = b"".join(chunks)
Path(sys.argv[2]).write_bytes(pack(">4sI", b"icns", len(contents) + 8) + contents)
PYICON
cp design-system.css notification-icon.png notification-worker.js notifications.py queuetie.py queue_state.py queue_storage.py lan.py updates.py studio_update.py thumbnails.py asset_paths.py verified_assets.py submit.py dashboard.html "$app/Contents/Resources/"
cp packaging/portable/desktop_update.py "$app/Contents/Resources/"
mkdir -p "$app/Contents/Resources/render_modules"
cp render_modules/*.py render_modules/README.md "$app/Contents/Resources/render_modules/"
version="$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$app/Contents/Info.plist")"
cp -R "$stage/Mac/Runtime" "$app/Contents/Resources/Runtime"
cp "$stage/Mac/Start Worker.command" "$app/Contents/Resources/Start Worker.command"
cp "$stage/Mac/Queuetie for After Effects.jsx" "$app/Contents/Resources/Queuetie for After Effects.jsx"
cp "queuetie-$version.zip" "$app/Contents/Resources/Install in Blender.zip"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
cp "queuetie-$version.zip" "$stage/Mac/Install in Blender.zip"
cp packaging/macos/README.txt "$stage/Mac/Read Me.txt"
ditto -c -k --sequesterRsrc "$stage/Mac" "queuetie-macos.zip"


python3 packaging/linux/build-deb.py "$stage/queuetie for Linux" "$version" docs/app-icon.png queuetie-linux.deb

if [[ "${1:-}" == "--installers" ]]; then
    mkdir "$stage/dmg"
    ditto "$app" "$stage/dmg/queuetie.app"
    ln -s /Applications "$stage/dmg/Applications"
    cp "$stage/Mac/Read Me.txt" "$stage/dmg/Read Me.txt"
    cp "$stage/Mac/Queuetie for After Effects.jsx" "$stage/dmg/Queuetie for After Effects.jsx"
    hdiutil create -quiet -ov -format UDZO -volname "queuetie" -srcfolder "$stage/dmg" queuetie-macos.dmg
    if [[ -n "${MAKENSIS:-}" ]]; then
        "$MAKENSIS" "-DSUITE_SOURCE=$stage/queuetie for Windows" "-DOUTPUT_FILE=$root/queuetie-windows-setup.exe"                    "-DVERSION=$version" "$root/packaging/windows/setup.nsi"
    fi
fi
