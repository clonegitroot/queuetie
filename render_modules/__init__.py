"""Load the renderer adapter installed by the farm operator."""
from importlib import import_module
import os
import re

REQUIRED = (
    "MODULE_ID", "DISPLAY_NAME", "API_VERSION", "PROJECT_FILENAME", "DEFAULT_EXECUTABLE",
    "DEVICES", "FORMATS", "SUPPORTS_SHARED_ASSETS",
    "executable_version", "default_device", "validate_project", "render_args", "batch_args",
    "valid_frame", "destination_args", "inspection_command", "preview_command",
)

name = os.environ.get("QUEUETIE_RENDERER_MODULE", "render_modules.blender")
renderer = import_module(name)
if any(not hasattr(renderer, member) for member in REQUIRED) or renderer.API_VERSION != 2:
    raise RuntimeError(f"Unsupported queuetie renderer module: {name}")
filename = renderer.PROJECT_FILENAME
if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", filename):
    raise RuntimeError(f"Invalid project filename in renderer module: {name}")
if renderer.FORMATS.get("PNG", (None,))[0] != ".png":
    raise RuntimeError(f"Renderer modules must support PNG previews: {name}")


def resolve_device(executable, requested):
    resolve = getattr(renderer, "resolve_device", None)
    return resolve(executable, requested) if resolve is not None else requested
