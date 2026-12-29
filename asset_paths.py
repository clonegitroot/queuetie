"""Cross-platform roots and Blender external asset remapping."""
import json
from glob import glob
import ntpath
import os
import posixpath
import re
import stat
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


def blender_absolute(raw, original_file, system, *, loaded_on=None):
    # Windows Blender can rewrite separators while opening a POSIX-authored scene.
    if loaded_on == "windows" and system != "windows":
        raw = raw.replace("\\", "/")
    style = PLATFORMS[system]
    if raw.startswith("//"):
        return style.normpath(style.join(style.dirname(original_file), raw[2:]))
    if absolute(raw, system):
        return style.normpath(raw)
    return style.normpath(style.join(style.dirname(original_file), raw))


BLENDER_COLLECTIONS = ("images", "movieclips", "sounds", "fonts", "cache_files", "volumes")
GEOMETRY_NODES_ESSENTIALS = "assets/nodes/geometry_nodes_essentials.blend"


def bundled_roots(bpy):
    return list(dict.fromkeys(str(Path(directory) / "datafiles") for kind in ("SYSTEM", "LOCAL")
                              if (directory := bpy.utils.resource_path(kind))))


def installed_geometry_nodes_library(raw, roots):
    # A scene can retain a link from an older Blender installation or another
    # OS, outside the submitting Blender's current resource roots.
    path = raw.replace("\\", "/")
    if not (absolute(raw, "windows") or absolute(path, "linux")):
        return None
    installation = re.search(
        r"/(?:blender\.app/contents/resources|blender(?:[- ][^/]*)?)/"
        r"(\d+\.\d+)/datafiles/" + re.escape(GEOMETRY_NODES_ESSENTIALS) + r"$",
        path, re.IGNORECASE,
    )
    if installation:
        for root in map(Path, roots):
            candidate = root / GEOMETRY_NODES_ESSENTIALS
            if root.parent.name == installation[1] and candidate.is_file():
                return str(candidate)
    return None


def external_blocks(bpy):
    for name in BLENDER_COLLECTIONS:
        for block in getattr(bpy.data, name):
            raw = block.filepath
            if (raw and raw != "<builtin>" and not getattr(block, "packed_file", None)
                    and not getattr(block, "packed_files", None)
                    and getattr(block, "source", "") not in ("GENERATED", "VIEWER")):
                yield block


def blender_asset_sources(bpy):
    for library in bpy.data.libraries:
        if library.filepath and not getattr(library, "packed_file", None):
            yield library, bpy.path.abspath(library.filepath, library=library.parent)
    for block in external_blocks(bpy):
        yield block, bpy.path.abspath(block.filepath, library=block.library)


def blender_dependencies(bpy):
    return sorted({path for _, path in blender_asset_sources(bpy) if path})


def manager_asset_status(path, source, target, mappings):
    mapping = match(path, source, mappings)
    if not mapping or target not in mapping[1]:
        return "unmapped"
    root = Path(mapping[1][target])
    target_path = Path(mapped_path(path, source, target, mappings))
    # Sequence and tile patterns require renderer-specific enumeration.
    if re.search(r"<UDIM>|<UVTILE>|#+", path):
        return "unchecked"
    try:
        resolved_root = root.resolve(strict=True)
        resolved = target_path.resolve()
        if not resolved.is_relative_to(resolved_root):
            return "unchecked"
    except (OSError, RuntimeError, ValueError):
        return "unchecked"
    try:
        return "available" if stat.S_ISREG(resolved.stat().st_mode) else "unchecked"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unchecked"


def dependency_available(path):
    pattern = re.sub(r"<UDIM>|<UVTILE>|#+", "*", path)
    return Path(path).exists() or (pattern != path and bool(glob(pattern)))


def dependency_key(path, system):
    if not absolute(path, system):
        raise ValueError("Snapshot dependencies must use absolute source paths")
    return PLATFORMS[system].normcase(normalized(path, system))


def snapshot_blocks(bpy):
    if any(not getattr(item, "packed_file", None) for item in bpy.data.libraries):
        raise ValueError("Pack external Blender libraries before submitting a snapshot")
    blocks = list(external_blocks(bpy))
    for block in blocks:
        if (block.library or getattr(block, "source", "") in ("SEQUENCE", "TILED")
                or getattr(block, "is_sequence", False) or re.search(r"<UDIM>|<UVTILE>|#+", block.filepath)):
            raise ValueError("Snapshot mode requires single-file local assets: " + block.filepath)
    return blocks


def verified_shared_path(path, source, target, mappings):
    result = match(path, source, mappings)
    if not result or target not in result[1]:
        raise ValueError("Configure a shared root for this worker to access " + path)
    root = Path(result[1][target]).resolve(strict=True)
    resolved = Path(mapped_path(path, source, target, mappings)).resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError("Shared asset is outside its configured root or is not a regular file: " + path)
    return resolved


def remap_snapshot(bpy, settings):
    from verified_assets import copy_verified

    source, target = settings["platform"], platform_name()
    manifest = settings["manifest"]
    entries = {dependency_key(entry["path"], source): entry for entry in manifest["dependencies"]}
    output = Path(settings["asset_workspace"])
    output.mkdir(exist_ok=True)
    prepared = {}
    for block in snapshot_blocks(bpy):
        original = blender_absolute(block.filepath, settings["snapshot_source"], source, loaded_on=target)
        key = dependency_key(original, source)
        entry = entries.get(key)
        if entry is None:
            raise ValueError("External file is missing from the submitted manifest: " + original)
        if key not in prepared:
            digest = entry["sha256"]
            suffix = PLATFORMS[source].splitext(original)[1]
            if not re.fullmatch(r"\.[a-zA-Z0-9]{1,16}", suffix):
                suffix = ""
            destination = output / (digest + suffix)
            try:
                if manifest["mode"] == "managed":
                    asset = Path(settings["managed_root"]) / digest
                else:
                    asset = verified_shared_path(original, source, target, settings["mappings"])
                copy_verified(asset, destination, entry)
            except (OSError, ValueError) as exc:
                raise ValueError(f"Cannot prepare {original}: {exc}") from exc
            prepared[key] = destination
        block.filepath = str(prepared[key])


def remap_blender(settings):
    import bpy

    if "manifest" in settings:
        remap_snapshot(bpy, settings)
        return

    source = settings["platform"]
    target = platform_name()
    origin = settings["source_file"]
    mappings = settings["mappings"]
    missing = []
    ignore_missing = settings.get("ignore_missing_assets") is True
    source_bundle = [{source: root} for root in settings.get("bundle_roots", [])]
    destination_bundle = bundled_roots(bpy)

    def translate(raw, base, *, library=False):
        original = blender_absolute(raw, base, source, loaded_on=target)
        bundled = match(original, source, source_bundle)
        if bundled:
            relative = bundled[2]
            parts = relative.replace("\\", "/").split("/") if source == "windows" else relative.split("/")
            candidates = [Path(root).joinpath(*parts) for root in destination_bundle]
            destination = next((str(path) for path in candidates if path.exists()), None)
        else:
            destination = mapped_path(original, source, target, mappings)
        if library and (not destination or not dependency_available(destination)):
            destination = (installed_geometry_nodes_library(raw, destination_bundle)
                           or installed_geometry_nodes_library(original, destination_bundle))
        if not destination or not dependency_available(destination):
            missing.append(original)
            if library and ignore_missing:
                # Blender has already loaded a placeholder for a missing library.
                # Reload only libraries that resolved to an available file.
                return None
        return destination

    libraries = list(bpy.data.libraries)
    original_libraries = {}

    def original_library(library):
        if library.name not in original_libraries:
            parent = original_library(library.parent) if library.parent else origin
            original_libraries[library.name] = blender_absolute(library.filepath, parent, source, loaded_on=target)
        return original_libraries[library.name]

    library_names = {library.name: original_library(library) for library in libraries}
    reload_roots = []
    for library in libraries:
        if getattr(library, "packed_file", None):
            continue
        base = library_names[library.parent.name] if library.parent else origin
        replacement = translate(library.filepath, base, library=True)
        if replacement and replacement != library.filepath:
            library.filepath = replacement
            if library.parent is None:
                reload_roots.append(library)
    if missing and not ignore_missing:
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
        paths = sorted(set(missing))
        names = ", ".join(paths[:8])
        if not ignore_missing:
            raise RuntimeError("External assets are unavailable on this worker: " + names)
        print(f"Queuetie: continuing with {len(paths)} unavailable linked assets: {names}", flush=True)


def blender_args(settings, folder):
    if not settings or set(settings) == {"preview"}:
        return []
    source = str(Path(__file__).resolve())
    config = folder / "asset-paths.json"
    if "manifest" in settings:
        settings = dict(settings, asset_workspace=str(folder / "verified-inputs"))
    config.write_text(json.dumps(settings), encoding="utf-8")
    script = (
        "import json, runpy, sys; from pathlib import Path; "
        "sys.dont_write_bytecode = True; "
        f"sys.path.insert(0, {str(Path(source).parent)!r}); "
        f"config = json.loads(Path({str(config)!r}).read_text(encoding='utf-8')); "
        f"runpy.run_path({source!r})['remap_blender'](config)"
    )
    return ["--python-exit-code", "1", "--python-expr", script]
