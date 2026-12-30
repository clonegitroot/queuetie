"""Bundled Blender renderer. Entry points are shared by the manager and workers."""
from functools import lru_cache
from pathlib import Path
import json
import platform
import re
import subprocess
import threading
from asset_paths import PLATFORMS, absolute, blender_args
from . import read_frame_marker as read_progress
from .exr import valid_scanline_exr
from .png import valid_png

MODULE_ID = "blender"
DISPLAY_NAME = "Blender"
API_VERSION = 3
PROJECT_FILENAME = "scene.blend"
DEFAULT_EXECUTABLE = "blender"
SUPPORTS_SHARED_ASSETS = True
SUPPORTS_IGNORING_MISSING_ASSETS = True
SUPPORTS_VERIFIED_ASSETS = True
SUPPORTED_PLATFORMS = ("macos", "windows", "linux")
INDEPENDENT_FRAMES = True

DEVICES = ("METAL", "CPU", "CUDA", "OPTIX", "HIP", "ONEAPI", "SCENE", "AUTO")
FORMATS = {"PNG": (".png", b"\x89PNG\r\n\x1a\n"), "OPEN_EXR": (".exr", b"v/1\x01")}
DEVICE_PROBE_LOCK = threading.Lock()


def valid_frame(file, output_format):
    if output_format == "PNG":
        return valid_png(file)
    return output_format == "OPEN_EXR" and valid_scanline_exr(file)


def default_device():
    return "AUTO"


@lru_cache(maxsize=32)
def has_compute_device(blender, backend):
    # Isolate each driver query so a hung or crashing backend can be skipped.
    expression = (
        "import _cycles; "
        f"print('QUEUETIE_GPU=' + str(any(device[1] == {backend!r} "
        f"for device in _cycles.available_devices({backend!r}))), flush=True)"
    )
    try:
        result = subprocess.run(
            [blender, "--background", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "--python-expr", expression],
            capture_output=True, text=True, errors="replace", timeout=8, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "QUEUETIE_GPU=True" in result.stdout.splitlines()


@lru_cache(maxsize=8)
def automatic_device(blender, system):
    candidates = ("METAL",) if system == "Darwin" else ("OPTIX", "CUDA", "HIP", "ONEAPI")
    return next((backend for backend in candidates if has_compute_device(blender, backend)), "NONE")


def refresh_device(blender, requested):
    with DEVICE_PROBE_LOCK:
        automatic_device.cache_clear()
        has_compute_device.cache_clear()
    return resolve_device(blender, requested)


def resolve_device(blender, requested):
    system = platform.system()
    automatic = requested in (None, "AUTO", "CPU", "SCENE")
    with DEVICE_PROBE_LOCK:
        if automatic:
            device = automatic_device(blender, system)
        else:
            device = requested if has_compute_device(blender, requested) else "NONE"
    message = "no compatible GPU found; only explicit CPU scenes can render" if device == "NONE" else f"{device} available"
    print(f"queuetie · Cycles: {message}", flush=True)
    policy = "PREFERENCES" if automatic and system == "Windows" else "AUTO"
    return f"{policy}:{device}"

AUTO_DEVICE_SCRIPT = """
import bpy

scene = bpy.context.scene
if scene.render.engine == "CYCLES":
    import _cycles
    cycles = scene.cycles
    explicit_cpu = cycles.device == "CPU" and cycles.is_property_set("device")
    from pathlib import Path
    requested = "CPU" if explicit_cpu else ("GPU" if cycles.device == "GPU" else "AUTO")
    wanted = QUEUETIE_FORCE or ("CPU" if explicit_cpu else "GPU")
    backend = "CPU" if wanted == "CPU" else QUEUETIE_GPU
    def report(status):
        if QUEUETIE_REPORT:
            Path(QUEUETIE_REPORT).write_text(requested + ":" + backend + ":" + status, encoding="ascii")
    try:
        enabled = []
        if wanted == "GPU" and QUEUETIE_PREFERENCES:
            addon = bpy.context.preferences.addons.get("cycles")
            if addon and addon.preferences.compute_device_type != "NONE":
                prefs = addon.preferences
                devices = prefs.get_devices_for_type(prefs.compute_device_type)
                enabled = [d for d in devices if d.use and d.type == prefs.compute_device_type]
                if enabled:
                    backend = prefs.compute_device_type
                    for d in devices:
                        if d.type == "CPU":
                            d.use = False
                    if any(d.use and d.type == "CPU" for d in devices):
                        raise RuntimeError("Could not disable CPU sampling")
        if backend == "NONE":
            raise RuntimeError("No compatible Cycles GPU found.")
        if wanted == "GPU" and hasattr(_cycles, "available_devices"):
            if not any(d[1] == backend for d in _cycles.available_devices(backend)):
                raise RuntimeError("Cycles GPU unavailable: " + backend)
        cycles.device = wanted
        if not enabled and not _cycles.set_device_override(backend):
            raise RuntimeError("Blender could not select the Cycles device " + backend)
        if cycles.device != wanted:
            raise RuntimeError("Cycles rejected the selected device")
    except Exception:
        report("failed")
        raise
    report("selected")
    print("queuetie · Cycles request", requested, "selected", backend,
          ", ".join(d.name for d in enabled), flush=True)
"""


def cycles_report(folder, *, failed=False):
    """Distinguish Blender's selection from observed Cycles path tracing."""
    try:
        selection = (folder / "cycles-device.txt").read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return ""
    if not selection.endswith(":selected"):
        return selection
    requested, backend, _ = selection.split(":")
    try:
        with (folder / "cycles-debug.log").open("rb") as stream:
            stream.seek(max(0, stream.seek(0, 2) - 131072))
            log = stream.read().decode("utf-8", "replace")
    except OSError:
        return selection
    if failed and re.search(r"(?i)(?:failed to (?:create|initialize) (?:a )?(?:cuda|optix|hip|metal|oneapi) (?:device|context)|"
                            r"no compatible (?:gpu|devices)|cuda_error_no_device|cuda_error_device_unavailable)", log):
        return f"{requested}:{backend}:failed"
    reports = re.findall(r"Path tracing on: [^\r\n]+", log)
    if not reports:
        return selection
    observed = re.findall(r"\[(CPU|CUDA|OPTIX|HIP|METAL|ONEAPI)(?:_|\])", reports[-1].upper())
    if not observed:
        return selection
    if any((item == "CPU") != (backend == "CPU") for item in observed):
        return f"{requested}:{backend}:mismatch"
    return f"{requested}:{observed[0]}:verified"


def trace_args(folder, device):
    if device and device.startswith(("AUTO:", "PREFERENCES:")):
        return ["--log-file", str(folder / "cycles-debug.log"), "--debug-cycles", "--verbose", "2"]
    return []


def device_options(device, folder=None):
    if not device or device == "SCENE":
        return [], []
    if device.startswith(("AUTO:", "PREFERENCES:")):
        policy, backend, *force = device.split(":")
        report = str(folder / "cycles-device.txt") if folder else ""
        if report:
            Path(report).unlink(missing_ok=True)
        setup = (f"QUEUETIE_GPU = {backend!r}\nQUEUETIE_FORCE = {force[0] if force else ''!r}\n"
                 f"QUEUETIE_REPORT = {report!r}\nQUEUETIE_PREFERENCES = {policy == 'PREFERENCES'}\n{AUTO_DEVICE_SCRIPT}")
        return ["--python-exit-code", "1", "--python-expr", setup], []
    return [], ["--", "--cycles-device", device]


OUTPUT_CHECK = """
import bpy
scene = bpy.context.scene
root = getattr(scene, "compositing_node_group", None) or getattr(scene, "node_tree", None)
trees = [root] if getattr(scene.render, "use_compositing", True) else []
visited = set()
while trees:
    tree = trees.pop()
    if not tree or tree.as_pointer() in visited:
        continue
    visited.add(tree.as_pointer())
    for node in tree.nodes:
        if node.mute:
            continue
        if node.bl_idname == "CompositorNodeOutputFile":
            print("QUEUETIE_FILE_OUTPUT:", tree.name, "/", node.name, flush=True)
            raise RuntimeError("Unmanaged compositor output")
        if node.type == "GROUP":
            trees.append(node.node_tree)
"""


def output_check_error(log, error):
    for line in reversed(log.splitlines()):
        if line.startswith("QUEUETIE_FILE_OUTPUT:"):
            name = line.partition(":")[2].strip()[:160]
            return f"Blender File Output node {name} could overwrite passes. Check the pass paths before allowing direct writes, or mute the node in a copy."
    return f"Blender could not inspect the project ({error}). Check render.log for the Blender error."


def output_check_command(executable, project):
    return inspection_command(executable, project, ["--python-exit-code", "1", "--python-expr", OUTPUT_CHECK])


def render_startup_args(blender, scene, device):
    factory = [] if device and device.startswith("PREFERENCES:") else ["--factory-startup"]
    return [blender, "--background", "--disable-autoexec", *factory, str(scene)]



PREVIEW_SCRIPT = """
import bpy
scene = bpy.context.scene
r = scene.render
quality = PREVIEW_SETTINGS
res = quality["resolution"]
if res["type"] == "relative":
    # Apply the percentage to the effective saved output, including its percentage.
    scale = r.resolution_percentage / 100 * res["value"] / 100
    r.resolution_x = max(4, round(r.resolution_x * scale))
    r.resolution_y = max(4, round(r.resolution_y * scale))
else:
    r.resolution_x, r.resolution_y = res["width"], res["height"]
r.resolution_percentage = 100
sample = quality["samples"]
def draft_samples(original):
    return max(1, round(original * sample["value"] / 100)) if sample["type"] == "relative" else sample["value"]
if r.engine == "CYCLES":
    original = scene.cycles.samples
    scene.cycles.samples = draft_samples(original)
    policy = getattr(scene.cycles, "use_layer_samples", "USE")
    for layer in scene.view_layers:
        if layer.samples and policy != "IGNORE":
            effective = min(layer.samples, original) if policy == "BOUNDED" else layer.samples
            layer.samples = draft_samples(effective)
    if policy == "BOUNDED":
        scene.cycles.use_layer_samples = "USE"
elif r.engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT") and hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
    scene.eevee.taa_render_samples = draft_samples(scene.eevee.taa_render_samples)
else:
    raise RuntimeError("Preview quality is unavailable for this render engine or Blender version. Use Cycles or Eevee with supported sample settings.")
# File Output nodes can bypass managed publication. Drafts only publish the main output.
trees = [getattr(scene, "compositing_node_group", None) or getattr(scene, "node_tree", None)]
visited = set()
while trees:
    tree = trees.pop()
    if not tree or tree.as_pointer() in visited:
        continue
    visited.add(tree.as_pointer())
    for node in tree.nodes:
        if node.bl_idname == "CompositorNodeOutputFile":
            node.mute = True
        elif node.type == "GROUP":
            trees.append(node.node_tree)
print("QUEUETIE_PREVIEW:", r.resolution_x, r.resolution_y, quality["samples"], flush=True)
"""


def preview_args(assets):
    if not assets or not assets.get("preview"):
        return []
    from .preview import settings
    quality = settings(assets["preview"])
    return ["--python-exit-code", "1", "--python-expr", f"PREVIEW_SETTINGS = {quality!r}\n{PREVIEW_SCRIPT}"]


def render_args(blender, scene, output, frame, mode, device, before=(), output_format="PNG", assets=None):
    setup, override = device_options(device, output)
    arguments = [*render_startup_args(blender, scene, device), *trace_args(output, device),
                 *blender_args(assets, output), *setup, *before, *preview_args(assets)]
    if mode == "test":
        arguments += ["--python-exit-code", "1", "--python-expr",
                      "import bpy; r = bpy.context.scene.render; r.resolution_percentage = max(1, r.resolution_percentage // 2)"]
    arguments += ["--render-output", str(output / "frame_####"), "--render-format", output_format,
                  "--use-extension", "1", "--render-frame", str(frame)]
    return arguments + override


def executable_version(blender):
    try:
        version = subprocess.run([blender, "--version"], capture_output=True, text=True, timeout=15, check=True)
    except (OSError, subprocess.SubprocessError):
        return ""
    return next((line.split()[1] for line in version.stdout.splitlines()
                 if line.startswith("Blender ") and len(line.split()) >= 2), "")


LOCAL_BATCH_SCRIPT = """
import bpy
from functools import lru_cache
import json
from pathlib import Path
from time import monotonic

config = Path(CONFIG)
settings = json.loads(config.read_text(encoding="utf-8"))
folder = config.parent
scene = bpy.context.scene
render = scene.render
if settings["test"]:
    render.resolution_percentage = max(1, render.resolution_percentage // 2)
for frame in settings["frames"]:
    started = monotonic()
    scene.frame_set(frame)
    render.image_settings.file_format = settings["format"]
    render.use_file_extension = True
    destination = ""
    if settings["destination"]:
        render.filepath = settings["destination"]
        destination = render.frame_path(frame=frame)
    stem = f"frame_{frame:04d}"
    output = folder / (stem + settings["extension"])
    render.filepath = str(output)
    render.use_file_extension = False
    if "FINISHED" not in bpy.ops.render.render(write_still=True) or not output.is_file():
        raise RuntimeError(f"No output for frame {frame}")
    if settings["format"] != "PNG" and settings.get("preview", True):
        render.image_settings.file_format = "PNG"
        image = bpy.data.images.load(str(output), check_existing=False)
        try:
            image.save_render(str(folder / (stem + ".png")), scene=scene)
        finally:
            bpy.data.images.remove(image)
    temporary = folder / "frame-ready.tmp"
    temporary.write_text(json.dumps(dict(destination=destination, seconds=monotonic() - started)), encoding="utf-8")
    temporary.replace(folder / (stem + ".json"))
"""




def batch_args(blender, scene, folder, frames, output_format, device, destination="", test=False, preview=True, assets=None):
    config = folder / "batch.json"
    config.write_text(json.dumps(dict(frames=frames, format=output_format, extension=FORMATS[output_format][0],
                                      destination=destination, test=test, preview=preview)), encoding="utf-8")
    expression = f"CONFIG = {str(config)!r}\n{LOCAL_BATCH_SCRIPT}"
    setup, override = device_options(device, folder)
    return [*render_startup_args(blender, scene, device), *trace_args(folder, device),
            *blender_args(assets, folder), *setup, *preview_args(assets), "--python-exit-code", "1", "--python-expr", expression, *override]


def validate_project(project):
    if not project.stat().st_size:
        raise ValueError("The Blender project is empty")


def preflight(project, output_format, assets):
    validate_project(project)
    if output_format not in FORMATS:
        raise ValueError("Blender worker output must be PNG or OpenEXR")
    if assets:
        source = assets.get("platform")
        path = assets.get("snapshot_source" if "manifest" in assets else "source_file")
        if source not in PLATFORMS or not path or not absolute(path, source):
            raise ValueError("Linked Blender assets need an absolute source project path")


def destination_args(destination, output_format, frame, record):
    expression = (
        "import bpy; from pathlib import Path; r = bpy.context.scene.render; "
        f"r.filepath = {destination!r}; r.image_settings.file_format = {output_format!r}; r.use_file_extension = True; "
        f"Path({str(record)!r}).write_text(r.frame_path(frame={frame}), encoding='utf-8')"
    )
    return ["--python-exit-code", "1", "--python-expr", expression]


def task_destination_args(destination, output_format, frames, record):
    plan = Path(record).with_suffix(".frames.json")
    plan.write_text(json.dumps(list(frames)), encoding="utf-8")
    expression = (

        "import bpy, json; from pathlib import Path; r = bpy.context.scene.render; "
        f"r.filepath = {destination!r}; r.image_settings.file_format = {output_format!r}; r.use_file_extension = True; "
        f"Path({str(record)!r}).write_text(json.dumps({{f: r.frame_path(frame=f) for f in json.loads(Path({str(plan)!r}).read_text(encoding='utf-8'))}}), encoding='utf-8')"
    )
    return ["--python-exit-code", "1", "--python-expr", expression]


def inspection_command(executable, project, arguments):
    return [executable, "--background", "--factory-startup", "--disable-autoexec", str(project), *arguments]


def preview_command(executable, project, output, preview):
    expression = (
        "import bpy; scene = bpy.context.scene; scene.render.image_settings.file_format = 'PNG'; "
        f"bpy.data.images.load({str(output)!r}).save_render({str(preview)!r}, scene=scene)"
    )
    return inspection_command(executable, project, ["--python-exit-code", "1", "--python-expr", expression])


def thumbnail_command(executable, project, source, destination, max_edge):
    is_exr = source.suffix.lower() == ".exr"
    expression = (
        "import bpy; scene = bpy.context.scene; scene.render.image_settings.file_format = 'PNG'; "
        f"image = bpy.data.images.load({str(source)!r}); width, height = image.size; "
        f"scale = min(1.0, {max_edge}/max(width, height)); "
        "image.scale(max(1, round(width*scale)), max(1, round(height*scale))); "
        f"image.save_render({str(destination)!r}, scene=scene)" if is_exr else
        "import bpy; "
        f"image = bpy.data.images.load({str(source)!r}); width, height = image.size; "
        f"scale = min(1.0, {max_edge}/max(width, height)); "
        "image.scale(max(1, round(width*scale)), max(1, round(height*scale))); "
        f"image.filepath_raw = {str(destination)!r}; image.file_format = 'PNG'; image.save()"
    )
    args = ["--python-exit-code", "1", "--python-expr", expression]
    if is_exr:
        return inspection_command(executable, project, args)
    return [executable, "--background", "--factory-startup", "--disable-autoexec", *args]
