"""Submit a saved Blender scene to queuetie."""
from pathlib import Path
import json
import os
import threading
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
    from .asset_paths import (PLATFORMS, blender_dependencies, bundled_roots, dependency_available,
                              dependency_key, platform_name, snapshot_blocks)
    from .verified_assets import build_bundle
except ImportError:
    from asset_paths import (PLATFORMS, blender_dependencies, bundled_roots, dependency_available,
                             dependency_key, platform_name, snapshot_blocks)
    from verified_assets import build_bundle


URL = "http://127.0.0.1:8765"



def manager_url(context):
    entry = context.preferences.addons.get(__package__)
    return entry.preferences.manager_url.rstrip("/") if entry else URL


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

class QUEUETIE_OT_submit(bpy.types.Operator):
    bl_idname = "queuetie.submit"
    bl_label = "Send to queuetie"

    test_frames: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    def execute(self, context):
        if not bpy.app.online_access:
            self.report({"ERROR"}, "Enable Allow Online Access in Blender Preferences")
            return {"CANCELLED"}
        if not bpy.data.filepath or bpy.data.is_dirty:
            self.report({"ERROR"}, "Save the scene before submitting")
            return {"CANCELLED"}
        manager = manager_url(context)
        address = urlsplit(manager)
        if (not address.hostname or address.username or address.password or address.query or address.fragment
                or (address.scheme != "https" and
                    (address.scheme != "http" or address.hostname not in ("127.0.0.1", "localhost")))):
            self.report({"ERROR"}, "Use an HTTPS studio URL or the local manager address")
            return {"CANCELLED"}
        scene = context.scene
        path = Path(bpy.data.filepath)
        output_format = scene.render.image_settings.file_format
        if output_format not in ("PNG", "OPEN_EXR"):
            self.report({"ERROR"}, "Choose PNG or OpenEXR output before submitting")
            return {"CANCELLED"}
        version = ".".join(map(str, bpy.app.version))
        arguments = dict(
            name=path.stem, start=scene.frame_start, end=scene.frame_end,
            output=bpy.path.abspath(scene.render.filepath) if scene.render.filepath else "",
            mode="test" if self.test_frames else "full",
            renderer="blender", renderer_version=version, blender_version=version, step=scene.frame_step,
            output_format=output_format, source_system=platform_name(),
        )
        entry = context.preferences.addons.get(__package__)
        asset_mode = entry.preferences.asset_mode if entry else "shared"
        if asset_mode == "shared":
            dependencies = blender_dependencies(bpy)
        else:
            try:
                dependencies = sorted({bpy.path.abspath(block.filepath) for block in snapshot_blocks(bpy)})
            except ValueError as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}
        if dependencies or asset_mode != "shared":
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

        token = os.environ.get("QUEUETIE_SUBMIT_TOKEN")

        def send(file, route):
            with file.open("rb") as source:
                headers = {"Content-Type": "application/octet-stream", "Content-Length": str(file.stat().st_size)}
                if token and address.scheme == "https":
                    headers["Authorization"] = f"Bearer {token}"
                request = Request(f"{manager}/{route}?{params}", data=source, headers=headers)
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
                panel.status = f"Upload failed: {exc.reason if hasattr(exc, 'reason') else exc}"
            finally:
                panel.uploading = False

        def refresh():
            for window in bpy.context.window_manager.windows:
                for area in window.screen.areas:
                    if area.type == "PROPERTIES":
                        area.tag_redraw()
            return .25 if panel.uploading else None

        threading.Thread(target=upload, daemon=True).start()
        bpy.app.timers.register(refresh)
        return {"FINISHED"}


class QUEUETIE_PT_queue(bpy.types.Panel):
    bl_label = "queuetie"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "output"
    status = ""
    uploading = False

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
        layout.operator("wm.url_open", text="Open Queue", icon="URL").url = manager_url(context)
        if self.status:
            layout.label(text=self.status)


def register():
    bpy.utils.register_class(QUEUETIE_Preferences)
    bpy.utils.register_class(QUEUETIE_OT_submit)
    bpy.utils.register_class(QUEUETIE_PT_queue)


def unregister():
    bpy.utils.unregister_class(QUEUETIE_PT_queue)
    bpy.utils.unregister_class(QUEUETIE_OT_submit)
    bpy.utils.unregister_class(QUEUETIE_Preferences)
