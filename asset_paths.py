"""Cross-platform roots and Blender external asset remapping."""
import json
import ntpath
import os
import posixpath
import sys
from pathlib import Path

PLATFORMS = {"macos": posixpath, "windows": ntpath, "linux": posixpath}


def platform_name():
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


def validate_mappings(mappings):
    if not isinstance(mappings, list) or len(mappings) > 100:
        raise ValueError("Provide up to 100 shared-folder mappings")
    for group in mappings:
        if not isinstance(group, dict) or len(group) < 1:
            raise ValueError("Each mapping needs a root for at least one platform")
        for system, root in group.items():
            if system not in PLATFORMS or not isinstance(root, str) or not absolute(root, system):
                raise ValueError("Use absolute macos, windows, or linux roots")
    return mappings


def absolute(path, system):
    style = PLATFORMS[system]
    if system == "windows":
        drive, tail = style.splitdrive(path)
        return bool(drive and (drive.startswith(("\\\\", "//")) or tail.startswith(("/", "\\"))))
    return style.isabs(path) and not path.startswith("//")


def normalized(path, system):
    path = PLATFORMS[system].normpath(path)
    if system == "macos":
        # macOS presents mounted shares under /Volumes. Preserve the case of
        # the share name and files, which may be on a case-sensitive server.
        prefix, separator, remainder = path[1:].partition("/")
        if path.startswith("/") and prefix.casefold() == "volumes":
            path = "/Volumes" + separator + remainder
    return path


def match(path, source, mappings):
    style = PLATFORMS[source]
    path = normalized(path, source)
    candidates = []
    for group in mappings:
        root = group.get(source)
        if not root:
            continue
        root = normalized(root, source).rstrip(style.sep)
        comparable_path = style.normcase(path)
        comparable_root = style.normcase(root)
        if comparable_path == comparable_root:
            candidates.append((len(root), group, "."))
        elif comparable_path.startswith(comparable_root + style.sep):
            candidates.append((len(root), group, path[len(root) + 1:]))
    return max(candidates, key=lambda item: item[0], default=None)


def mapped_path(path, source, target, mappings):
    match_result = match(path, source, mappings)
    if not match_result:
        return path if source == target else None
    _, group, relative = match_result
    root = group.get(target)
    if not root:
        return None
    parts = relative.replace("\\", "/").split("/") if source == "windows" else relative.split("/")
    return PLATFORMS[target].normpath(PLATFORMS[target].join(root, *parts))


def blender_absolute(raw, original_file, system):
    style = PLATFORMS[system]
    if raw.startswith("//"):
        return style.normpath(style.join(style.dirname(original_file), raw[2:]))
    if absolute(raw, system):
        return style.normpath(raw)
    return style.normpath(style.join(style.dirname(original_file), raw))


BLENDER_COLLECTIONS = ("images", "movieclips", "sounds", "fonts", "cache_files", "volumes")


def bundled_roots(bpy):
    return list(dict.fromkeys(str(Path(directory) / "datafiles") for kind in ("SYSTEM", "LOCAL")
                              if (directory := bpy.utils.resource_path(kind))))


def external_blocks(bpy):
    for name in BLENDER_COLLECTIONS:
        for block in getattr(bpy.data, name):
            raw = block.filepath
            if (raw and raw != "<builtin>" and not getattr(block, "packed_file", None)
                    and not getattr(block, "packed_files", None)
                    and getattr(block, "source", "") not in ("GENERATED", "VIEWER")):
                yield block


def blender_dependencies(bpy):
    paths = {bpy.path.abspath(library.filepath, library=library.parent) for library in bpy.data.libraries
             if not getattr(library, "packed_file", None)}
    paths.update(bpy.path.abspath(block.filepath, library=block.library) for block in external_blocks(bpy))
    return sorted(path for path in paths if path)


def remap_blender(settings):
    import bpy
    from glob import glob
    import re

    source = settings["platform"]
    target = platform_name()
    origin = settings["source_file"]
    mappings = settings["mappings"]
    missing = []
    source_bundle = [{source: root} for root in settings.get("bundle_roots", [])]
    destination_bundle = bundled_roots(bpy)

    def translate(raw, base):
        original = blender_absolute(raw, base, source)
        bundled = match(original, source, source_bundle)
        if bundled:
            relative = bundled[2]
            parts = relative.replace("\\", "/").split("/") if source == "windows" else relative.split("/")
            candidates = [Path(root).joinpath(*parts) for root in destination_bundle]
            destination = next((str(path) for path in candidates if path.exists()), None)
        else:
            destination = mapped_path(original, source, target, mappings)
        pattern = re.sub(r"<UDIM>|<UVTILE>|#+", "*", destination or "")
        if not destination or not (Path(destination).exists() or (pattern != destination and glob(pattern))):
            missing.append(original)
        return destination

    libraries = list(bpy.data.libraries)
    original_libraries = {}

    def original_library(library):
        if library.name not in original_libraries:
            parent = original_library(library.parent) if library.parent else origin
            original_libraries[library.name] = blender_absolute(library.filepath, parent, source)
        return original_libraries[library.name]

    library_names = {library.name: original_library(library) for library in libraries}
    reload_roots = []
    for library in libraries:
        if getattr(library, "packed_file", None):
            continue
        base = library_names[library.parent.name] if library.parent else origin
        replacement = translate(library.filepath, base)
        if replacement and replacement != library.filepath:
            library.filepath = replacement
            if library.parent is None:
                reload_roots.append(library)
    if missing:
        raise RuntimeError("Shared libraries are unavailable: " + ", ".join(sorted(set(missing))[:8]))
    for library in reload_roots:
        library.reload()

    for block in external_blocks(bpy):
        raw = block.filepath
        if block.library and raw.startswith("//"):
            path = bpy.path.abspath(raw, library=block.library)
            if Path(path).exists():
                continue
        base = library_names.get(block.library.name, origin) if block.library else origin
        replacement = translate(raw, base)
        if replacement and replacement != raw and not block.library:
            block.filepath = replacement
    if missing:
        raise RuntimeError("External assets are unavailable on this worker: " + ", ".join(sorted(set(missing))[:8]))


def blender_args(settings, folder):
    if not settings:
        return []
    source = str(Path(__file__).resolve())
    config = folder / "asset-paths.json"
    config.write_text(json.dumps(settings), encoding="utf-8")
    script = (
        "import json, runpy; from pathlib import Path; "
        f"config = json.loads(Path({str(config)!r}).read_text(encoding='utf-8')); "
        f"runpy.run_path({source!r})['remap_blender'](config)"
    )
    return ["--python-exit-code", "1", "--python-expr", script]
