"""Opt-in After Effects pilot for independently reproducible PNG frames."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from time import monotonic
from zipfile import BadZipFile, ZIP_STORED, ZipFile

MODULE_ID = "after-effects"
DISPLAY_NAME = "After Effects"
API_VERSION = 3
PROJECT_FILENAME = "project.aequeue"
DEFAULT_EXECUTABLE = "aerender.exe" if sys.platform == "win32" else "aerender"
WORKER_VERSIONS_BY_PLATFORM = {"macos": ("26.5.0",), "windows": ("25.5.0", "26.5.0")}
SUPPORTED_PLATFORMS = tuple(WORKER_VERSIONS_BY_PLATFORM)
SUPPORTS_SHARED_ASSETS = False
INDEPENDENT_FRAMES = True
ISOLATE_RENDER_PROCESS = True
REQUIRES_EXPLICIT_QUEUE = True
MIN_WORKER_PROTOCOL = 2
DEVICES = ("SCENE",)
FORMATS = {"PNG": (".png", b"\x89PNG\r\n\x1a\n")}
MAX_PROJECT_SIZE = 512 * 1024 * 1024
AEP_NAME = "project.aep"
MANIFEST_NAME = "manifest.json"
SCRIPT = str(Path(__file__).resolve())


def executable_version(executable):
    from asset_paths import platform_name

    versions = WORKER_VERSIONS_BY_PLATFORM.get(platform_name())
    if not versions:
        raise RuntimeError("The After Effects pilot requires macOS or Windows.")
    try:
        version = subprocess.run([executable, "-version"], capture_output=True, text=True,
                                 errors="replace", timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Could not query the installed After Effects aerender executable.") from exc
    match = re.search(r"^aerender version (\d+)\.(\d+)(?:\.(\d+))?x\d+\s*$",
                      version.stdout, re.IGNORECASE | re.MULTILINE)
    # Adobe aerender can report its version successfully with exit status 15.
    if not match or version.returncode not in (0, 15):
        raise RuntimeError("Could not query the installed After Effects aerender executable.")
    detected = ".".join(part or "0" for part in match.groups())
    if detected not in versions:
        raise RuntimeError(f"The After Effects pilot requires aerender {' or '.join(versions)} on this platform.")
    return detected


def default_device():
    return "SCENE"


def aep_header(stream):
    header = stream.read(12)
    if header[:4] != b"RIFX" or header[8:12] != b"Egg!":
        raise ValueError("Choose a saved binary After Effects .aep project.")


def manifest(archive):
    members = archive.infolist()
    if (len(members) != 2 or {entry.filename for entry in members} != {AEP_NAME, MANIFEST_NAME}
            or any(entry.compress_type != ZIP_STORED or entry.flag_bits & 1 for entry in members)):
        raise ValueError("Invalid After Effects pilot snapshot.")
    if not 12 <= archive.getinfo(AEP_NAME).file_size <= MAX_PROJECT_SIZE:
        raise ValueError("After Effects project exceeds the pilot size limit or is empty.")
    if archive.getinfo(MANIFEST_NAME).file_size > 4096:
        raise ValueError("After Effects pilot metadata is too large.")
    settings = json.loads(archive.read(MANIFEST_NAME))
    if (not isinstance(settings, dict) or settings.get("schema") != 1
            or settings.get("independent_png_project") is not True):
        raise ValueError("The pilot requires a self-contained, frame-independent PNG composition.")
    queue_item = settings.get("queue_item")
    if type(queue_item) is not int or not 1 <= queue_item <= 9999:
        raise ValueError("Choose a valid After Effects render queue item number.")
    with archive.open(AEP_NAME) as source:
        aep_header(source)
    return queue_item


def validate_project(project):
    try:
        with ZipFile(project) as archive:
            return manifest(archive)
    except (BadZipFile, UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid After Effects pilot snapshot.") from exc


def preflight(project, output_format, assets):
    if output_format != "PNG" or assets:
        raise ValueError("The After Effects pilot requires a self-contained project and PNG output.")
    validate_project(project)


def add_submit_arguments(parser):
    parser.add_argument("--queue-item", type=int, required=True, help="One-based saved render queue item number")
    parser.add_argument("--aerender", default=DEFAULT_EXECUTABLE, help="Local After Effects aerender executable")
    parser.add_argument("--confirm-pilot-project", action="store_true",
                        help="Confirm independent frames, no external dependencies, and one saved PNG output module")


@contextmanager
def prepare_submission(options):
    if not options.confirm_pilot_project:
        raise ValueError("Confirm the pilot project requirements with --confirm-pilot-project.")
    version = executable_version(options.aerender)
    project = options.project
    if project.suffix.lower() != ".aep":
        raise ValueError("Choose a saved .aep project.")
    with tempfile.TemporaryDirectory(prefix="queuetie-ae-submit-") as directory:
        snapshot = Path(directory) / PROJECT_FILENAME
        package_project(project, snapshot, options.queue_item)
        yield snapshot, {"renderer_version": version}


def package_project(project, snapshot, queue_item):
    if not 12 <= project.stat().st_size <= MAX_PROJECT_SIZE:
        raise ValueError("Choose a saved .aep project up to 512 MiB.")
    if not 1 <= queue_item <= 9999:
        raise ValueError("Choose a valid After Effects render queue item number.")
    with project.open("rb") as source:
        aep_header(source)
    with ZipFile(snapshot, "w") as archive:
        archive.write(project, AEP_NAME)
        archive.writestr(MANIFEST_NAME, json.dumps(dict(
            schema=1, queue_item=queue_item, independent_png_project=True)))


def native_submission(params, length):
    if params.get("confirm_pilot_project") != ["1"]:
        raise ValueError("Confirm the After Effects pilot project requirements.")
    if not 12 <= length <= MAX_PROJECT_SIZE:
        raise ValueError("Choose a saved .aep project up to 512 MiB.")
    item = params.get("queue_item", [""])[0]
    if not re.fullmatch(r"[1-9][0-9]{0,3}", item):
        raise ValueError("Choose a valid After Effects render queue item number.")
    if params.get("renderer_version", [""])[0] not in {
        version for versions in WORKER_VERSIONS_BY_PLATFORM.values() for version in versions
    }:
        raise ValueError("This After Effects version is outside the tested pilot versions.")
    return lambda project, snapshot: package_project(project, snapshot, int(item))


def read_progress(folder, frame):
    from render_modules import read_frame_marker

    return read_frame_marker(folder, frame)


def valid_frame(file, output_format):
    from render_modules.png import valid_png

    return output_format == "PNG" and valid_png(file)


def output_path(destination, frame):
    path = Path(destination)
    if destination.endswith(("/", "\\")):
        return str(path / f"{frame:04d}.png")
    name = re.sub(r"#+", lambda match: str(frame).zfill(len(match[0])), path.name)
    if name == path.name and "#" not in path.name:
        name = f"{path.stem if path.suffix.lower() == '.png' else path.name}{frame:04d}"
    if not name.lower().endswith(".png"):
        name += ".png"
    return str(path.with_name(name))


def destination_args(destination, output_format, frame, record):
    return ["--destination", destination, "--frames", str(frame), "--record", str(record)]


def frame_arguments(frames, path):
    if len(frames) <= 1000:
        return ["--frames", ",".join(map(str, frames))]
    path.write_text(json.dumps(list(frames)), encoding="utf-8")
    return ["--frame-list", str(path)]


def task_destination_args(destination, output_format, frames, record):
    return ["--destination", destination, *frame_arguments(frames, Path(record).with_suffix(".frames.json")),
            "--record-map", str(record)]


def inspection_command(executable, project, arguments):
    return [sys.executable, SCRIPT, executable, str(project), *arguments]


def preview_command(executable, project, output, preview):
    raise ValueError("After Effects pilot output is already PNG.")


def render_args(executable, project, output, frame, mode, device, before=(), output_format="PNG"):
    args = [*before] if before else ["--frames", str(frame)]
    return inspection_command(executable, project, [*args, "--output", str(output)])


def batch_args(executable, project, folder, frames, output_format, device, destination="", test=False, preview=True):
    return inspection_command(executable, project, [*frame_arguments(frames, Path(folder) / "batch.frames.json"),
                             "--output", str(folder), "--destination", destination, "--batch"])


def render(executable, project, output, frames, destination, batch):
    with tempfile.TemporaryDirectory(prefix="ae-", dir=output) as directory:
        scratch = Path(directory)
        with ZipFile(project) as archive:
            item = manifest(archive)
            scene = scratch / AEP_NAME
            with archive.open(AEP_NAME) as source, scene.open("xb") as target:
                shutil.copyfileobj(source, target)
        for frame in frames:
            started = monotonic()
            target = output / f"frame_{frame:04d}.png"
            png = scratch / f"image_{frame:06d}.png"
            # Override delivery to attempt-local scratch even if the AEP stores a different path.
            arguments = [executable, "-project", str(scene), "-rqindex", str(item),
                         "-s", str(frame), "-e", str(frame), "-output", str(scratch / "image_[######].png"),
                         "-close", "DO_NOT_SAVE_CHANGES"]
            subprocess.run(arguments, check=True)
            if not png.is_file() or not valid_frame(png, "PNG"):
                raise ValueError(f"No valid After Effects PNG for frame {frame}. Check the range and saved output module.")
            png.replace(target)
            if batch:
                marker = output / f"frame_{frame:04d}.json"
                staged = marker.with_suffix(".tmp")
                staged.write_text(json.dumps(dict(seconds=monotonic() - started,
                    destination=output_path(destination, frame) if destination else "")), encoding="utf-8")
                staged.replace(marker)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable")
    parser.add_argument("project", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--frames")
    group.add_argument("--frame-list", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--destination", default="")
    parser.add_argument("--record", type=Path)
    parser.add_argument("--record-map", type=Path)
    parser.add_argument("--batch", action="store_true")
    options = parser.parse_args()
    try:
        frames = (json.loads(options.frame_list.read_text(encoding="utf-8")) if options.frame_list
                  else [int(value) for value in options.frames.split(",")])
        if (not isinstance(frames, list) or not 1 <= len(frames) <= 10000
                or any(type(frame) is not int or not 0 <= frame <= 999999 for frame in frames)):
            raise ValueError("Invalid frame list")
        if options.output:
            render(options.executable, options.project, options.output, frames, options.destination, options.batch)
        if options.record:
            options.record.write_text(output_path(options.destination, frames[0]), encoding="utf-8")
        if options.record_map:
            paths = {frame: output_path(options.destination, frame) for frame in frames}
            options.record_map.write_text(json.dumps(paths), encoding="utf-8")
    except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as exc:
        parser.exit(1, f"After Effects: {exc}\n")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
