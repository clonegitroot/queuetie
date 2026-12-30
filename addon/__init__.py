"""Submit a saved Blender scene to queuetie."""
from pathlib import Path
import json
import os
import threading
import textwrap
import tomllib
import zipfile
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import bpy

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, message, headers, new_url):
        return None


open_endpoint = build_opener(NoRedirect()).open


try:
    from .asset_paths import (PLATFORMS, absolute, blender_asset_sources, blender_dependencies, bundled_roots,
                              dependency_available, dependency_key, installed_geometry_nodes_library,
                              platform_name, snapshot_blocks)
    from .verified_assets import build_bundle
except ImportError:
    from asset_paths import (PLATFORMS, absolute, blender_asset_sources, blender_dependencies, bundled_roots,
                             dependency_available, dependency_key, installed_geometry_nodes_library,
                             platform_name, snapshot_blocks)
    from verified_assets import build_bundle


URL = "http://127.0.0.1:8765"
with Path(__file__).with_name("blender_manifest.toml").open("rb") as manifest:
    ADDON_VERSION = tomllib.load(manifest)["version"]



def manager_url(context):
    entry = context.preferences.addons.get(__package__)
    return entry.preferences.manager_url.rstrip("/") if entry else URL


def submission_manager(context):
    manager = manager_url(context)
    address = urlsplit(manager)
    if (not address.hostname or address.username or address.password or address.query or address.fragment
            or (address.scheme != "https" and
                (address.scheme != "http" or address.hostname not in ("127.0.0.1", "localhost")))):
        raise ValueError("Use an HTTPS studio URL or the local manager address")
    token = os.environ.get("QUEUETIE_SUBMIT_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token and address.scheme == "https" else {}
    return manager, headers


def asset_owners(path, view_layer):
    sources = {block for block, file in blender_asset_sources(bpy) if file == path}
    users = bpy.data.user_map()
    pending = list(sources)
    seen = set()
    owners = set()
    if any(isinstance(block, bpy.types.Library) for block in sources):
        pending.extend(block for blocks in (bpy.data.objects, bpy.data.collections)
                       for block in blocks if block.library in sources)
    while pending:
        block = pending.pop()
        if block in seen:
            continue
        seen.add(block)
        if isinstance(block, bpy.types.Object):
            owners.add(block)
        if view_layer.objects.get(block.name) != block:
            pending.extend(users.get(block, ()))
    return sorted((obj for obj in owners if view_layer.objects.get(obj.name) == obj), key=lambda obj: obj.name)


def refresh_panel(busy):
    def redraw():
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "PROPERTIES":
                    area.tag_redraw()
        return .25 if busy() else None
    bpy.app.timers.register(redraw)


class QUEUETIE_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__ or __name__
    manager_url: bpy.props.StringProperty(name="Manager URL", default=URL)
    asset_mode: bpy.props.EnumProperty(
        name="External assets",
        items=[
            ("shared", "Shared paths", "Resolve project assets on disk using configured paths"),
            ("managed", "Managed snapshot", "Upload and verify supported dependencies"),
            ("verified-shared", "Verified shared", "Read supported files from mapped roots and verify their contents"),
        ],
        default="shared",
    )

    def draw(self, context):
        self.layout.prop(self, "manager_url")

class QUEUETIE_OT_check_version(bpy.types.Operator):
    bl_idname = "queuetie.check_version"
    bl_label = "Check add-on version"

    def execute(self, context):
        try:
            manager, headers = submission_manager(context)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        panel = QUEUETIE_PT_queue
        panel.checking_version = True
        panel.version_note = "Checking manager…"
        panel.download_url = ""

        def check():
            try:
                request = Request(manager + "/update-version", headers=headers)
                with open_endpoint(request, timeout=5) as response:
                    version = json.load(response)["installed"]
                if tuple(map(int, version.split("."))) > tuple(map(int, ADDON_VERSION.split("."))):
                    panel.version_note = f"Add-on {ADDON_VERSION} · Manager {version}"
                    panel.download_url = manager + "/blender-extension.zip"
                elif version != ADDON_VERSION:
                    panel.version_note = f"Check manager updates · Manager {version}"
                else:
                    panel.version_note = f"Add-on {version} matches the manager."
            except (OSError, KeyError, TypeError, ValueError, AttributeError):
                panel.version_note = "Could not check the manager. Try again."
            finally:
                panel.checking_version = False

        threading.Thread(target=check, daemon=True).start()
        refresh_panel(lambda: panel.checking_version)
        return {"FINISHED"}



PREVIEW_PRESETS = []
PREVIEW_ITEMS = [("0", "Quarter", "25% resolution and samples")]


def preview_items(self, context):
    return PREVIEW_ITEMS


def preview_selected(self, context):
    if not PREVIEW_PRESETS:
        return
    value = PREVIEW_PRESETS[int(self.preview_preset)]
    self.preview_name = value["name"]
    self.preview_resolution_type = value["resolution"]["type"]
    self.preview_samples_type = value["samples"]["type"]
    self.preview_resolution = value["resolution"].get("value", 25)
    self.preview_width = value["resolution"].get("width", 960)
    self.preview_height = value["resolution"].get("height", 540)
    self.preview_samples = value["samples"]["value"]


class QUEUETIE_OT_submit(bpy.types.Operator):
    bl_idname = "queuetie.submit"
    bl_label = "Send to queuetie"

    preview_render: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})
    preview_preset: bpy.props.EnumProperty(name="Preset", items=preview_items, update=preview_selected)
    preview_resolution_type: bpy.props.EnumProperty(name="Resolution", items=[("relative", "Percentage of scene", "Scale width and height"), ("fixed", "Fixed dimensions", "Set width and height")])
    preview_samples_type: bpy.props.EnumProperty(name="Samples / Cycles max samples", items=[("relative", "Percentage of scene", "Scale original samples"), ("fixed", "Fixed samples", "Set sample count")])
    preview_resolution: bpy.props.IntProperty(name="Resolution %", default=25, min=1, max=100)
    preview_width: bpy.props.IntProperty(name="Width", default=960, min=4, max=65536)
    preview_height: bpy.props.IntProperty(name="Height", default=540, min=4, max=65536)
    preview_samples: bpy.props.IntProperty(name="Samples", default=25, min=1, max=16777216)
    preview_save: bpy.props.BoolProperty(name="Save preset across this queue", default=False, options={"SKIP_SAVE"})
    preview_name: bpy.props.StringProperty(name="Preset name", maxlen=60)
    test_frames: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})
    ignore_missing_assets: bpy.props.BoolProperty(
        name="Ignore missing linked assets",
        description="Render with available files. Missing textures or objects can change the result",
        default=False, options={"SKIP_SAVE"},
    )
    priority: bpy.props.EnumProperty(name="Queue priority", items=[
        ("-1", "Low", "Let other jobs go first"), ("0", "Normal", "Use standard queue order"),
        ("1", "High", "Run ahead of normal and low priority jobs"),
    ], default="0")
    queue_default: bpy.props.BoolProperty(name="Use queue default", default=True)
    smart_tasks: bpy.props.BoolProperty(name="Smart task size", default=False,
                                        description="Split frames based on available workers and their render speeds")
    super_smart: bpy.props.BoolProperty(name="Super Smart", default=False,
                                        description="Sample the animation and give heavier sections to faster workers")
    frames_per_task: bpy.props.IntProperty(name="Frames per task", default=8, min=0, max=10000,
                                          description="Set a maximum per task or use zero to split frames evenly across available machines")

    def invoke(self, context, event):
        if not bpy.data.filepath or bpy.data.is_dirty:
            self.report({"ERROR"}, "Save the scene before submitting")
            return {"CANCELLED"}
        if self.preview_render:
            global PREVIEW_PRESETS, PREVIEW_ITEMS
            try:
                manager, headers = submission_manager(context)
                with open_endpoint(Request(manager + "/preview-presets", headers=headers), timeout=5) as response:
                    PREVIEW_PRESETS = json.load(response)["presets"]
                PREVIEW_ITEMS = [(str(i), p["name"], "Shared queue preset") for i, p in enumerate(PREVIEW_PRESETS)]
                self.preview_preset = "0"
                preview_selected(self, context)
            except (OSError, ValueError, KeyError) as exc:
                self.report({"ERROR"}, "Could not load preview presets. Update the manager and check its connection.")
                return {"CANCELLED"}
        bpy.ops.queuetie.check_assets()
        return context.window_manager.invoke_props_dialog(self, width=420,
                                                          title="Queue preview" if self.preview_render else "Queue test render" if self.test_frames else "Queue render",
                                                          confirm_text="Add to Queue")

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        layout.label(text=f"Scene range {scene.frame_start}–{scene.frame_end}  ·  Step {scene.frame_step}")
        if self.test_frames:
            layout.label(text="Queue a few sample frames from this range.")
        if self.preview_render:
            layout.prop(self, "preview_preset")
            layout.prop(self, "preview_resolution_type")
            if self.preview_resolution_type == "relative":
                layout.prop(self, "preview_resolution")
            else:
                row = layout.row(align=True)
                row.prop(self, "preview_width")
                row.prop(self, "preview_height")
            layout.prop(self, "preview_samples_type")
            layout.prop(self, "preview_samples", text="Samples %" if self.preview_samples_type == "relative" else "Samples / Max samples")
            layout.prop(self, "preview_save")
            if self.preview_save:
                layout.prop(self, "preview_name")
            layout.label(text="Separate _prev folder; later drafts get numbered folders.")
            layout.label(text="Compositor File Output nodes are muted for previews.")
        layout.prop(self, "priority")
        layout.prop(self, "queue_default", text="Use queue default for task size")
        row = layout.row()
        row.enabled = not self.queue_default
        row.prop(self, "smart_tasks")
        if not self.smart_tasks:
            row.prop(self, "frames_per_task")
        elif not self.queue_default:
            layout.prop(self, "super_smart")
        entry = context.preferences.addons.get(__package__)
        if not entry or entry.preferences.asset_mode == "shared":
            layout.prop(self, "ignore_missing_assets")
        if QUEUETIE_PT_queue.asset_report and QUEUETIE_PT_queue.asset_scene == bpy.data.filepath:
            layout.label(text="Some linked assets need attention. See Output Properties.", icon="INFO")

    def execute(self, context):
        if not bpy.app.online_access:
            self.report({"ERROR"}, "Enable Allow Online Access in Blender Preferences")
            return {"CANCELLED"}
        if not bpy.data.filepath or bpy.data.is_dirty:
            self.report({"ERROR"}, "Save the scene before submitting")
            return {"CANCELLED"}
        if QUEUETIE_PT_queue.uploading:
            self.report({"WARNING"}, "Wait for the current submission to finish")
            return {"CANCELLED"}
        try:
            manager, auth_headers = submission_manager(context)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        scene = context.scene
        path = Path(bpy.data.filepath)
        output_format = scene.render.image_settings.file_format
        if output_format not in ("PNG", "OPEN_EXR"):
            self.report({"ERROR"}, "Choose PNG or OpenEXR output before submitting")
            return {"CANCELLED"}
        version = ".".join(map(str, bpy.app.version))
        raw_output = scene.render.filepath
        output = bpy.path.abspath(raw_output) if raw_output else ""
        if output and not os.path.isabs(output):
            output = os.path.join(path.parent, output)
        arguments = dict(
            name=path.stem, start=scene.frame_start, end=scene.frame_end,
            output=output,
            mode="preview" if self.preview_render else "test" if self.test_frames else "full",
            renderer="blender", renderer_version=version, blender_version=version, step=scene.frame_step,
            output_format=output_format, source_system=platform_name(),
        )
        if self.preview_render:
            if scene.render.engine not in ("CYCLES", "BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
                self.report({"ERROR"}, "Preview quality requires Cycles or Eevee")
                return {"CANCELLED"}
            if not output:
                self.report({"ERROR"}, "Set an output folder before queuing a preview")
                return {"CANCELLED"}
            if self.preview_samples_type == "relative" and self.preview_samples > 100:
                self.report({"ERROR"}, "Relative samples must be between 1 and 100%")
                return {"CANCELLED"}
            arguments["preview"] = json.dumps(dict(
                resolution=(dict(type="relative", value=self.preview_resolution) if self.preview_resolution_type == "relative"
                            else dict(type="fixed", width=self.preview_width, height=self.preview_height)),
                samples=dict(type=self.preview_samples_type, value=self.preview_samples)))
        save_preview = self.preview_render and self.preview_save
        preview_name = self.preview_name.strip()
        if save_preview and not preview_name:
            self.report({"ERROR"}, "Give the preset a name")
            return {"CANCELLED"}
        if self.priority != "0":
            arguments["priority"] = self.priority
        if not self.queue_default:
            arguments["batch_size"] = "smart" if self.smart_tasks else self.frames_per_task
            if self.smart_tasks:
                arguments["super_smart"] = int(self.super_smart)
        entry = context.preferences.addons.get(__package__)
        asset_mode = entry.preferences.asset_mode if entry else "shared"
        if self.ignore_missing_assets and asset_mode != "shared":
            self.report({"ERROR"}, "Ignoring missing linked assets requires Shared paths")
            return {"CANCELLED"}
        if asset_mode == "shared":
            dependencies = blender_dependencies(bpy)
        else:
            try:
                dependencies = sorted({bpy.path.abspath(block.filepath) for block in snapshot_blocks(bpy)})
            except ValueError as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}
        if self.ignore_missing_assets:
            arguments["ignore_missing_assets"] = "1"
        if dependencies or asset_mode != "shared" or self.ignore_missing_assets:
            # Older managers still use asset_platforms for scheduling.
            arguments.update(source_file=str(path), asset_platforms=",".join(PLATFORMS),
                             bundle_roots=json.dumps(bundled_roots(bpy)))
            missing = sum(not dependency_available(dependency) for dependency in dependencies)
            if missing and asset_mode == "shared":
                self.report({"WARNING"}, f"{missing} linked assets are unavailable on this computer")
        params = urlencode(arguments)
        panel = QUEUETIE_PT_queue
        panel.status = "Uploading scene…" if asset_mode == "shared" else "Preparing asset snapshot…"
        panel.uploading = True

        upload_started = False

        def send(file, route):
            nonlocal upload_started
            size = file.stat().st_size
            snapshot = route == "asset-jobs"
            panel.status = "Checking queue storage…"
            settings = Request(f"{manager}/render-settings?summary=1", headers=auth_headers)
            with open_endpoint(settings, timeout=15) as response:
                policy = json.load(response)
            if arguments.get("super_smart") and not policy.get("capabilities", {}).get("super_smart"):
                raise ValueError("This manager needs an update to use Super Smart.")
            if arguments.get("mode") == "preview" and not policy.get("capabilities", {}).get("preview_renders"):
                raise ValueError("Update the manager to queue preview renders.")
            if save_preview:
                # Refresh to preserve presets added since the dialog opened.
                with open_endpoint(Request(manager + "/preview-presets", headers=auth_headers), timeout=15) as response:
                    values = json.load(response)["presets"]
                expected_presets = json.dumps(values)
                value = dict(name=preview_name, **json.loads(arguments["preview"]))
                index = next((i for i, p in enumerate(values) if p["name"].casefold() == preview_name.casefold()), None)
                if index is None:
                    values.append(value)
                else:
                    values[index] = value
                query = urlencode(dict(presets=json.dumps(values), expected=expected_presets))
                request = Request(manager + "/preview-presets?" + query, data=b"", headers={**auth_headers, "X-Queuetie-Action": "presets"})
                with open_endpoint(request, timeout=15):
                    pass
            supported = "upload_policy" in policy
            if supported:
                query = urlencode({"bytes": size, "snapshot": int(snapshot)})
                check = Request(f"{manager}/upload-check?{query}", data=b"",
                                headers={**auth_headers, "X-Queuetie-Action": "upload-check"})
                with open_endpoint(check, timeout=15):
                    pass
            elif snapshot:
                with zipfile.ZipFile(file) as archive:
                    manifest = json.loads(archive.read("manifest.json"))
                total = manifest["project"]["size"] + sum(d["size"] for d in manifest["dependencies"])
                if total > 512 * 1024**2:
                    raise ValueError(f"Snapshot is {total / 1024**2:.1f} MiB. This manager allows 512 MiB. Update the queue manager.")
            elif size > 2 * 1024**3:
                raise ValueError(f"Scene is {size / 1024**3:.2f} GiB. This manager allows 2 GiB. Update the queue manager.")
            panel.status = "Uploading snapshot…" if snapshot else "Uploading scene…"
            with file.open("rb") as source:
                headers = {"Content-Type": "application/octet-stream", "Content-Length": str(size),
                           **auth_headers}
                request = Request(f"{manager}/{route}?{params}", data=source, headers=headers)
                upload_started = True
                with open_endpoint(request, timeout=30):
                    panel.status = "Scene queued"

        def upload():
            try:
                if asset_mode == "shared":
                    send(path, "jobs")
                else:
                    with tempfile.TemporaryDirectory(prefix="queuetie-submit-") as directory:
                        bundle = Path(directory) / "snapshot.zip"
                        build_bundle(bundle, path, dependencies, asset_mode,
                                     lambda item: dependency_key(item, arguments["source_system"]))
                        panel.status = "Uploading snapshot…"
                        send(bundle, "asset-jobs")
            except HTTPError as exc:
                try:
                    panel.status = json.load(exc).get("error") or f"Submission rejected (HTTP {exc.code})"
                except (ValueError, OSError):
                    panel.status = f"Submission rejected (HTTP {exc.code})"
            except (OSError, ValueError) as exc:
                reason = getattr(exc, "reason", exc)
                if isinstance(reason, (BrokenPipeError, ConnectionResetError, TimeoutError)):
                    panel.status = ("Upload interrupted. Check the queue before retrying. Verify the manager connection and storage."
                                    if upload_started else
                                    "The queue did not finish its submission checks. No scene was uploaded. Retry when the manager responds.")
                elif isinstance(reason, OSError) and reason.errno == 28:
                    panel.status = "Local storage is full. Free space for the snapshot and retry."
                else:
                    panel.status = f"Upload failed. {reason}"
            finally:
                panel.uploading = False

        threading.Thread(target=upload, daemon=True).start()
        refresh_panel(lambda: panel.uploading)
        return {"FINISHED"}


class QUEUETIE_OT_check_assets(bpy.types.Operator):
    bl_idname = "queuetie.check_assets"
    bl_label = "Check linked assets"

    def execute(self, context):
        panel = QUEUETIE_PT_queue
        if panel.checking_assets:
            return {"CANCELLED"}
        platform = platform_name()
        roots = bundled_roots(bpy)
        paths = {path: block.name for block, path in blender_asset_sources(bpy)
                 if absolute(path, platform) and not installed_geometry_nodes_library(path, roots)}
        panel.asset_scene = bpy.data.filepath
        panel.asset_report = {}
        panel.asset_note = "Checking linked assets…"
        try:
            manager, headers = submission_manager(context)
        except ValueError:
            manager, headers = None, {}
        online = bool(manager and bpy.app.online_access)
        panel.checking_assets = True

        def check():
            try:
                problems = {path: [name, ["Missing on this computer"]] for path, name in paths.items()
                            if not dependency_available(path)}
                status_counts = {"unmapped": 0, "unchecked": 0}
                failed = not online
                if online:
                    all_paths = list(paths)
                    for offset in range(0, len(all_paths), 8):
                        group = all_paths[offset:offset + 8]
                        body = json.dumps(dict(platform=platform, paths=group)).encode()
                        if len(body) > 65536:
                            status_counts["unchecked"] += len(group)
                            continue
                        request = Request(f"{manager}/asset-check", data=body, headers={
                            "Content-Type": "application/json", "X-Queuetie-Action": "asset-check", **headers})
                        try:
                            with open_endpoint(request, timeout=4) as response:
                                statuses = json.load(response)["status"]
                            if len(statuses) != len(group):
                                raise ValueError("Unexpected asset check response")
                        except (OSError, ValueError, KeyError, TypeError):
                            failed = True
                            break
                        for path, status in zip(group, statuses):
                            if status == "missing":
                                problems.setdefault(path, [paths[path], []])[1].append("Missing on the manager")
                            elif status in status_counts:
                                status_counts[status] += 1
                notes = [f"{len(problems)} linked asset(s) need attention." if problems else
                         ("No missing linked assets found." if paths else "No linked assets found.")]
                if paths and failed:
                    notes.append("Manager check unavailable.")
                if status_counts["unmapped"]:
                    notes.append(f"{status_counts['unmapped']} outside mapped shared folders.")
                if status_counts["unchecked"]:
                    notes.append(f"{status_counts['unchecked']} could not be checked on the manager.")
                panel.asset_report = problems
                panel.asset_note = " ".join(notes)
            except OSError:
                panel.asset_note = "Some asset locations could not be checked."
            finally:
                panel.checking_assets = False

        threading.Thread(target=check, daemon=True).start()
        refresh_panel(lambda: panel.checking_assets)
        return {"FINISHED"}


class QUEUETIE_OT_locate_asset(bpy.types.Operator):
    bl_idname = "queuetie.locate_asset"
    bl_label = "Find in Scene"
    path: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        if context.mode != "OBJECT":
            self.report({"INFO"}, "Switch to Object Mode to select objects using this asset.")
            return {"CANCELLED"}
        owners = [obj for obj in asset_owners(self.path, context.view_layer)
                  if obj.visible_get(view_layer=context.view_layer) and not obj.hide_select]
        if not owners:
            self.report({"INFO"}, "This asset has no selectable object in the current view layer.")
            return {"CANCELLED"}
        for obj in context.selected_objects:
            obj.select_set(False)
        for obj in owners:
            obj.select_set(True)
        context.view_layer.objects.active = owners[0]
        for area in context.screen.areas if context.screen else ():
            if area.type == "OUTLINER":
                region = next((region for region in area.regions if region.type == "WINDOW"), None)
                if region:
                    with context.temp_override(area=area, region=region):
                        if bpy.ops.outliner.show_active.poll():
                            bpy.ops.outliner.show_active()
        self.report({"INFO"}, f"Selected {len(owners)} object(s) using this asset.")
        return {"FINISHED"}


class QUEUETIE_PT_queue(bpy.types.Panel):
    bl_label = "queuetie"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "output"
    status = ""
    uploading = False
    checking_assets = False
    checking_version = False
    version_note = ""
    download_url = ""
    asset_scene = ""
    asset_note = ""
    asset_report = {}

    def draw(self, context):
        layout = self.layout
        layout.label(text="Save the scene before sending")
        entry = context.preferences.addons.get(__package__)
        if entry:
            layout.prop(entry.preferences, "asset_mode")
        row = layout.row()
        row.enabled = not self.uploading
        row.operator("queuetie.submit", text="Test Frames", icon="RENDER_STILL").test_frames = True
        row.operator("queuetie.submit", text="Full Render", icon="RENDER_ANIMATION").test_frames = False
        layout.operator("queuetie.submit", text="Queue Preview", icon="RENDER_ANIMATION").preview_render = True
        layout.operator("wm.url_open", text="Open Queue", icon="URL").url = manager_url(context)
        row = layout.row()
        row.enabled = not self.checking_version
        row.operator("queuetie.check_version", text=f"Check add-on {ADDON_VERSION}", icon="FILE_REFRESH")
        if self.version_note:
            layout.label(text=self.version_note)
        if self.download_url == manager_url(context) + "/blender-extension.zip":
            layout.operator("wm.url_open", text="Download matching add-on", icon="URL").url = self.download_url
            layout.label(text="Preferences → Add-ons → Install from Disk")
        if self.status:
            width = max(20, int(context.region.width / (8 * context.preferences.system.ui_scale)) - 5)
            for line in textwrap.wrap(self.status, width):
                layout.label(text=line)
        box = layout.box()
        row = box.row()
        row.enabled = not self.checking_assets
        row.operator("queuetie.check_assets", icon="VIEWZOOM")
        if self.asset_scene == bpy.data.filepath:
            for note in self.asset_note.split(". "):
                if note:
                    box.label(text=note.rstrip(".") + ".")
            for path, (name, issues) in self.asset_report.items():
                item = box.box()
                item.label(text=name, icon="ERROR")
                item.label(text=Path(path).name)
                item.label(text=" · ".join(issues))
                item.operator("queuetie.locate_asset", icon="RESTRICT_SELECT_OFF").path = path


CLASSES = (QUEUETIE_Preferences, QUEUETIE_OT_check_version, QUEUETIE_OT_submit, QUEUETIE_OT_check_assets,
           QUEUETIE_OT_locate_asset, QUEUETIE_PT_queue)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
