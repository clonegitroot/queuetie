"""Interactive worker launcher run by Blender's bundled Python."""
import os
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lan import DEVICES, default_device, worker_loop
from runtime_paths import data_directory


def pairing_details(value):
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or not parsed.port
            or parsed.username or parsed.password or parsed.path not in ("", "/")
            or parsed.query or not parsed.fragment):
        raise ValueError("Copy the full link from Pair worker in the manager dashboard.")
    return parsed._replace(path="", fragment="").geturl(), unquote(parsed.fragment)


def main():
    directory = data_directory()
    settings = directory / "pairing.txt"
    previous = settings.read_text(encoding="utf-8").strip() if settings.is_file() else ""
    print("\nqueuetie LAN worker\n")
    while True:
        prompt = "Press Enter to reconnect, or paste a new pairing link: " if previous else "Paste the pairing link from the manager dashboard: "
        link = input(prompt).strip() or previous
        try:
            address, secret = pairing_details(link)
        except ValueError as exc:
            print(exc)
        else:
            break
    device = os.environ.get("QUEUETIE_CYCLES_DEVICE", default_device()).strip().upper()
    if device not in DEVICES:
        raise ValueError(f"Unknown Cycles device: {device}")
    directory.mkdir(parents=True, exist_ok=True)
    settings.write_text(link, encoding="utf-8")
    identity_file = directory / "worker-id"
    if not identity_file.exists():
        try:
            with identity_file.open("x", encoding="utf-8") as file:
                file.write(uuid4().hex)
        except FileExistsError:
            pass
    identity = identity_file.read_text(encoding="utf-8").strip()
    print(f"Waiting for frames from {address}. Press Control-C to stop.", flush=True)
    try:
        worker_loop(address, secret, bpy.app.binary_path, device, ".".join(map(str, bpy.app.version)), identity=identity)
    except KeyboardInterrupt:
        pass
    except SystemExit as exc:
        print(exc)
        input("Press Enter to close, then copy a fresh pairing link.")


if __name__ == "__main__":
    main()
