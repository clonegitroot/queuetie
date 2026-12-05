"""Load the renderer adapter installed by the farm operator."""
from importlib import import_module
import os

REQUIRED = (
    "MODULE_ID", "API_VERSION", "DEVICES", "FORMATS", "blender_version", "default_device",
    "render_args", "batch_args", "valid_frame",
)

name = os.environ.get("QUEUETIE_RENDERER_MODULE", "render_modules.blender")
renderer = import_module(name)
if any(not hasattr(renderer, member) for member in REQUIRED) or renderer.API_VERSION != 1:
    raise RuntimeError(f"Unsupported queuetie renderer module: {name}")
