"""Load the renderer adapter installed by the farm operator."""
from dataclasses import dataclass
from importlib import import_module
import json
import os
from pathlib import Path
import re
import signal
import subprocess
from time import sleep

from asset_paths import PLATFORMS

REQUIRED = (
    "MODULE_ID", "DISPLAY_NAME", "API_VERSION", "PROJECT_FILENAME", "DEFAULT_EXECUTABLE",
    "DEVICES", "FORMATS", "SUPPORTS_SHARED_ASSETS",
    "executable_version", "default_device", "validate_project", "render_args", "batch_args",
    "valid_frame", "destination_args", "inspection_command", "preview_command",
)


@dataclass(frozen=True)
class FrameProgress:
    seconds: float
    destination: str

    def __post_init__(self):
        if type(self.seconds) not in (int, float) or not 0 <= self.seconds <= 86400:
            raise ValueError("Invalid frame timing")
        if not isinstance(self.destination, str) or (self.destination and not Path(self.destination).is_absolute()):
            raise ValueError("Invalid frame destination")


def read_frame_marker(folder, frame):
    path = folder / f"frame_{frame:04d}.json"
    # Windows can briefly deny opens around an atomic marker rename.
    # Retry only the read, never the render or publication.
    delays = (0.025, 0.05, 0.1, 0.2, 0.4, 0.8)
    for attempt in range(len(delays) + 1):
        try:
            raw = path.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return None
        except PermissionError:
            if attempt == len(delays):
                raise
            sleep(delays[attempt])
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise ValueError(f"Invalid progress record for frame {frame}")
    try:
        return FrameProgress(record.get("seconds"), record.get("destination", ""))
    except ValueError as exc:
        raise ValueError(f"Invalid progress record for frame {frame}") from exc


def load_renderer(name):
    module = import_module(name)
    if (any(not hasattr(module, member) for member in REQUIRED)
            or type(module.API_VERSION) is not int or module.API_VERSION not in (2, 3)):
        raise RuntimeError(f"Unsupported queuetie renderer module: {name}")
    filename = module.PROJECT_FILENAME
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", filename):
        raise RuntimeError("Invalid project filename in renderer module")
    if module.FORMATS.get("PNG", (None,))[0] != ".png":
        raise RuntimeError("Renderer modules must support PNG previews")
    if module.API_VERSION == 3:
        platforms = getattr(module, "SUPPORTED_PLATFORMS", ())
        if (not isinstance(platforms, tuple) or not platforms or any(system not in PLATFORMS for system in platforms)
                or type(getattr(module, "INDEPENDENT_FRAMES", None)) is not bool
                or not callable(getattr(module, "preflight", None))
                or not callable(getattr(module, "read_progress", None))):
            raise RuntimeError(f"Renderer module {name} has an invalid v3 capability or execution contract")
    return module


renderer = load_renderer(os.environ.get("QUEUETIE_RENDERER_MODULE", "render_modules.blender"))
SUPPORTED_PLATFORMS = getattr(renderer, "SUPPORTED_PLATFORMS", tuple(PLATFORMS))
INDEPENDENT_FRAMES = getattr(renderer, "INDEPENDENT_FRAMES", True)


def read_progress(folder, frame):
    hook = renderer.read_progress if renderer.API_VERSION == 3 else read_frame_marker
    progress = hook(folder, frame)
    if progress is not None and not isinstance(progress, FrameProgress):
        raise ValueError(f"{renderer.DISPLAY_NAME} returned invalid progress for frame {frame}")
    return progress


def preflight(project, output_format, assets):
    if renderer.API_VERSION == 3:
        renderer.preflight(project, output_format, assets)
    else:
        renderer.validate_project(project)


def validate_frame_range(start, end, step):
    if not INDEPENDENT_FRAMES and start + step <= end:
        raise ValueError(f"{renderer.DISPLAY_NAME} requires a single-frame submission")


def resolve_device(executable, requested):
    resolve = getattr(renderer, "resolve_device", None)
    return resolve(executable, requested) if resolve is not None else requested


def start_render_process(command, **options):
    if getattr(renderer, "ISOLATE_RENDER_PROCESS", False) and os.name != "nt":
        options["start_new_session"] = True
    return subprocess.Popen(command, **options)


def stop_render_process(process):
    if process.poll() is not None:
        return
    if getattr(renderer, "ISOLATE_RENDER_PROCESS", False):
        if os.name != "nt":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            return
        try:
            subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
    process.kill()
