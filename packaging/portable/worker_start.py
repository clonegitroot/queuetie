"""Interactive worker launcher run by Blender's bundled Python."""
from getpass import getpass
import json
import os
import re
from pathlib import Path
import socket
import sys
import tempfile
from uuid import uuid4
from urllib.error import HTTPError
from urllib.request import Request

import bpy

# The worker can run from a signed macOS app bundle.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lan import (ConnectionResolver, DEVICES, default_device, discover_pairing_hosts, valid_certificate_pin,
                 worker_endpoint, worker_loop, worker_pairing_details)
from runtime_paths import data_directory


def pair_nearby(hosts, identity):
    selection = input("Confirm the manager hostname. Enter its number to become discoverable, or press Enter to go back: ").strip()
    if not selection.isascii() or not selection.isdecimal() or len(selection) > 2:
        return ""
    index = int(selection) - 1
    if not 0 <= index < len(hosts):
        return ""
    endpoint = hosts[index].rstrip("/")
    identifier = uuid4().hex
    pin = input("Paste the host trust code from Network & pairing, or press Enter for a trusted studio host: ").strip().lower()
    if pin and not valid_certificate_pin(pin):
        print("That trust code is incomplete. Copy the full code from the host dashboard.")
        return ""
    open_endpoint = worker_endpoint(pin)

    def request(path, **values):
        body = json.dumps(dict(id=identifier, worker=identity, **values)).encode()
        with open_endpoint(Request(endpoint + path, data=body, headers={"Content-Type": "application/json"}), timeout=5) as response:
            return json.load(response)

    hostname = os.environ.get("COMPUTERNAME") or socket.gethostname()
    name = "".join(char for char in hostname if char.isascii() and (char.isalnum() or char in " ._-"))
    request("/nearby/request", name=name[:63] or "Worker")
    print(f"Discoverable for three minutes. Ask your administrator to match request {identifier[-6:]} in Nearby workers.")
    while code := getpass("Passcode (Enter to go back): ").strip():
        try:
            result = request("/nearby/complete", code=code)
        except HTTPError as exc:
            with exc:
                status = exc.code
            print({403: "Incorrect passcode.", 409: "Ask your administrator to set a passcode first."}
                  .get(status, "Pairing request ended. Start discovery again."))
            if status not in (403, 409):
                break
        else:
            return endpoint + "/#" + result["token"] + (f"&sha256={pin}" if pin else "")
    return ""


def main():
    directory = data_directory()
    directory.mkdir(parents=True, exist_ok=True)
    identity_file = directory / "worker-id"
    if not identity_file.exists():
        try:
            with identity_file.open("x", encoding="utf-8") as file:
                file.write(uuid4().hex)
        except FileExistsError:
            pass
    identity = identity_file.read_text(encoding="utf-8").strip()
    settings = directory / "pairing.txt"
    previous = settings.read_text(encoding="utf-8").strip() if settings.is_file() else ""
    print("\nqueuetie LAN worker\n")
    while True:
        prompt = "Press Enter to reconnect, or paste a new pairing link" if previous else "Paste the pairing link from the manager dashboard"
        link = input(prompt + " (type ? to find managers): ").strip()
        if link == "?":
            try:
                hosts = discover_pairing_hosts()
            except OSError:
                hosts = []
            for index, host in enumerate(hosts, 1):
                print(f"{index}. {host}")
            if not hosts:
                print("No managers found. You can still paste a pairing link.")
            else:
                try:
                    link = pair_nearby(hosts, identity)
                except OSError:
                    print("Could not verify or reach the manager. Check the host trust code or paste a pairing link.")
                    link = ""
                if link:
                    address, secret, pin = worker_pairing_details(link)
                    break
            continue
        link = link or previous
        try:
            address, secret, pin = worker_pairing_details(link)
        except ValueError as exc:
            print(exc)
        else:
            break
    device = os.environ.get("QUEUETIE_CYCLES_DEVICE", default_device()).strip().upper()
    if device not in DEVICES:
        raise ValueError(f"Unknown Cycles device: {device}")
    settings.write_text(link, encoding="utf-8")
    descriptor_file = directory / "connection.json"
    try:
        saved = json.loads(descriptor_file.read_text(encoding="utf-8"))
        queue_id = (saved["queue_id"] if isinstance(saved, dict) and saved.get("pin") == pin
                    and re.fullmatch(r"[a-f0-9]{32}", str(saved.get("queue_id", ""))) else "")
    except (OSError, ValueError, TypeError):
        queue_id = ""

    def atomic_save(path, value):
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(value)
                file.flush()
                os.fsync(file.fileno())
                file.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)

    def relocated(data):
        # Metadata is a hint on restart; pairing.txt remains the credential source.
        atomic_save(descriptor_file, json.dumps({"version": 1, "queue_id": data["queue_id"], "pin": pin}))
        atomic_save(settings, data["worker"] + "/#" + link.split("#", 1)[1])

    resolver = ConnectionResolver(address, secret, identity, pin, queue_id=queue_id, on_resolved=relocated)
    print(f"Waiting for frames from {address}. Press Control-C to stop.", flush=True)
    try:
        worker_loop(address, secret, bpy.app.binary_path, device, ".".join(map(str, bpy.app.version)),
                    identity=identity, certificate_pin=pin, resolver=resolver)
    except KeyboardInterrupt:
        pass
    except SystemExit as exc:
        print(exc)
        input("Press Enter to close, then copy a fresh pairing link.")


if __name__ == "__main__":
    main()
