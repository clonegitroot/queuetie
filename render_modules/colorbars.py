"""Reference renderer for animated color bars. Requires only Python."""
import argparse
import json
from pathlib import Path
import re
import struct
import sys
import zlib

MODULE_ID = "colorbars"
DISPLAY_NAME = "Color Bars"
API_VERSION = 3
PROJECT_FILENAME = "scene.json"
DEFAULT_EXECUTABLE = sys.executable
SUPPORTS_SHARED_ASSETS = False
SUPPORTED_PLATFORMS = ("macos", "windows", "linux")
INDEPENDENT_FRAMES = True
DEVICES = ("CPU",)
FORMATS = {"PNG": (".png", b"\x89PNG\r\n\x1a\n")}
SCRIPT = str(Path(__file__).resolve())
COLORS = ((244, 241, 235), (236, 201, 88), (82, 189, 201),
          (90, 184, 123), (194, 109, 177), (237, 114, 100), (66, 104, 173))


def executable_version(executable):
    return "1.0.0"


def default_device():
    return "CPU"


def validate_project(project):
    if project.stat().st_size > 65536:
        raise ValueError("Color Bars projects must be small JSON files")
    settings = json.loads(project.read_text(encoding="utf-8"))
    if not isinstance(settings, dict):
        raise ValueError("Color Bars requires a JSON object")
    for key in ("width", "height"):
        value = settings.get(key)
        if type(value) is not int or not 1 <= value <= 2048:
            raise ValueError(f"{key} must be an integer from 1 to 2048")
    return settings


def preflight(project, output_format, assets):
    validate_project(project)
    if output_format != "PNG" or assets:
        raise ValueError("Color Bars requires PNG output and a self-contained project")


def read_progress(folder, frame):
    from . import read_frame_marker

    return read_frame_marker(folder, frame)


def valid_frame(file, output_format):
    from .png import valid_png

    return output_format == "PNG" and valid_png(file)


def destination_args(destination, output_format, frame, record):
    return ["--destination", destination, "--frames", str(frame), "--record", str(record)]


def task_destination_args(destination, output_format, frames, record):
    return ["--destination", destination, "--frames", ",".join(map(str, frames)), "--record-map", str(record)]


def inspection_command(executable, project, arguments):
    return [executable, SCRIPT, str(project), *arguments]


def preview_command(executable, project, output, preview):
    raise ValueError("Color Bars already produces PNG previews")


def render_args(executable, project, output, frame, mode, device, before=(), output_format="PNG"):
    args = [*before, "--output", str(output)]
    if not before:
        args += ["--frames", str(frame)]
    if mode == "test":
        args += ["--test"]
    return inspection_command(executable, project, args)


def batch_args(executable, project, folder, frames, output_format, device, destination="", test=False, preview=True):
    config = folder / "colorbars-batch.json"
    config.write_text(json.dumps({"frames": frames, "destination": destination}), encoding="utf-8")
    args = ["--output", str(folder), "--batch", str(config)]
    if test:
        args += ["--test"]
    return inspection_command(executable, project, args)


def output_path(destination, frame):
    if destination.endswith(("/", "\\")):
        return str(Path(destination) / f"{frame:04d}.png")
    if "#" in destination:
        destination = re.sub(r"#+", lambda match: str(frame).zfill(len(match[0])), destination)
    else:
        stem = destination.removesuffix(".png")
        return f"{stem}{frame:04d}.png"
    return destination if destination.endswith(".png") else destination + ".png"


def chunk(label, data):
    return struct.pack(">I", len(data)) + label + data + struct.pack(">I", zlib.crc32(label + data))


def render_image(width, height, frame):
    row = bytearray(b"\0")
    for x in range(width):
        index = (x * len(COLORS) // width + frame) % len(COLORS)
        row.extend(COLORS[index])
    return (FORMATS["PNG"][1] + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(row) * height)) + chunk(b"IEND", b""))


def main():
    from time import monotonic

    parser = argparse.ArgumentParser(description="Render an animated color-bars project")
    parser.add_argument("project", type=Path)
    parser.add_argument("--frames")
    parser.add_argument("--batch", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--destination", default="")
    parser.add_argument("--record", type=Path)
    parser.add_argument("--record-map", type=Path)
    parser.add_argument("--test", action="store_true")
    options = parser.parse_args()
    settings = validate_project(options.project)
    width, height = (max(1, settings[key] // (2 if options.test else 1)) for key in ("width", "height"))
    if options.batch:
        spec = json.loads(options.batch.read_text(encoding="utf-8"))
        frames, destination = spec["frames"], spec["destination"]
    else:
        frames, destination = [int(value) for value in options.frames.split(",")], options.destination
    if options.record_map:
        paths = {frame: output_path(destination, frame) for frame in frames}
        options.record_map.write_text(json.dumps(paths), encoding="utf-8")
        return
    for frame in frames:
        started = monotonic()
        target = output_path(destination, frame) if destination else ""
        if options.output:
            frame_file = options.output / f"frame_{frame:04d}.png"
            frame_file.write_bytes(render_image(width, height, frame))
        if options.record:
            options.record.write_text(target, encoding="utf-8")
        if options.batch:
            marker = options.output / f"frame_{frame:04d}.json"
            stage = marker.with_suffix(".tmp")
            stage.write_text(json.dumps(dict(destination=target, seconds=monotonic() - started)), encoding="utf-8")
            stage.replace(marker)


if __name__ == "__main__":
    main()
