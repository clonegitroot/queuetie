#!/usr/bin/env python3
"""Check a classic Docker save archive without extracting image layers."""
import argparse
import hashlib
import json
import re
import tarfile


def validate(archive_path, image):
    files, metadata = {}, {}
    with tarfile.open(archive_path, "r|gz") as archive:
        for entry in archive:
            name = entry.name
            if entry.isdir() and re.fullmatch(r"[a-f0-9]{64}", name):
                continue
            if not entry.isfile() or not re.fullmatch(
                r"manifest\.json|repositories|[a-f0-9]{64}\.json|[a-f0-9]{64}/(?:VERSION|json|layer\.tar)", name
            ):
                raise ValueError(f"Unexpected entry in classic Docker archive: {name}")
            if name in files:
                raise ValueError(f"Duplicate Docker archive entry: {name}")
            files[name] = entry.size
            if "/" not in name:
                if entry.size > 2 * 1024**2:
                    raise ValueError(f"Image metadata is too large: {name}")
                metadata[name] = archive.extractfile(entry).read()

    manifests = json.loads(metadata["manifest.json"])
    if len(manifests) != 1 or manifests[0]["RepoTags"] != [image]:
        raise ValueError(f"Archive must contain exactly the image tag {image}.")
    manifest = manifests[0]
    config_name = manifest["Config"]
    config_bytes = metadata[config_name]
    if config_name != hashlib.sha256(config_bytes).hexdigest() + ".json":
        raise ValueError("Image configuration digest does not match the archive.")
    config = json.loads(config_bytes)
    if (config["os"], config["architecture"]) != ("linux", "amd64"):
        raise ValueError("QNAP archive must contain a linux/amd64 image.")
    layers = manifest["Layers"]
    if (not layers or len(layers) != len(set(layers))
            or len(layers) != len(config["rootfs"]["diff_ids"])):
        raise ValueError("Layer list does not match the image configuration.")
    for layer in layers:
        if not re.fullmatch(r"[a-f0-9]{64}/layer\.tar", layer) or not files.get(layer):
            raise ValueError(f"Invalid classic Docker layer: {layer}")
        directory = layer.rsplit("/", 1)[0]
        if not files.get(directory + "/VERSION") or not files.get(directory + "/json"):
            raise ValueError(f"Classic Docker layer metadata is missing: {directory}")
    repository, tag = image.rsplit(":", 1)
    if json.loads(metadata["repositories"]) != {repository: {tag: layers[-1].split("/")[0]}}:
        raise ValueError("Legacy repository metadata does not match the manifest.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    parser.add_argument("image")
    args = parser.parse_args()
    try:
        validate(args.archive, args.image)
    except (OSError, EOFError, ValueError, tarfile.TarError, KeyError, TypeError) as exc:
        parser.exit(1, f"Invalid QNAP image archive: {exc}\n")
    print(f"Validated classic Docker archive for {args.image} (linux/amd64).")
