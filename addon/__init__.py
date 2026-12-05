"""Submit a saved, self-contained Blender scene to the local manager."""
from pathlib import Path
import json
import os
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import bpy

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, message, headers, new_url):
        return None


open_endpoint = build_opener(NoRedirect()).open


URL = "http://127.0.0.1:8765"



def manager_url(context):
    entry = context.preferences.addons.get(__package__)
    return entry.preferences.manager_url.rstrip("/") if entry else URL


class QUEUETIE_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__ or __name__
    manager_url: bpy.props.StringProperty(name="Manager URL", default=URL)

    def draw(self, context):
        self.layout.prop(self, "manager_url")

def external_dependencies():
    bundled = [Path(bpy.utils.resource_path(kind)) / "datafiles" for kind in ("SYSTEM", "LOCAL")
               if bpy.utils.resource_path(kind)]
    paths = {Path(path) for path in bpy.utils.blend_paths(absolute=True, packed=False) if path}
    return sorted(path for path in paths if not any(path.is_relative_to(directory) for directory in bundled))


class QUEUETIE_OT_submit(bpy.types.Operator):
    bl_idname = "queuetie.submit"
    bl_label = "Send to queuetie"

    test_frames: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    def invoke(self, context, event):
        if not bpy.data.filepath or bpy.data.is_dirty:
            return self.execute(context)
        self.dependencies = external_dependencies()
        if self.dependencies:
            return context.window_manager.invoke_props_dialog(self, width=520, title="External scene files",
                                                              confirm_text="Submit Anyway")
        return self.execute(context)

    def draw(self, context):
        self.layout.label(text="These files are outside the saved .blend:")
        for path in self.dependencies[:6]:
            self.layout.label(text=f"{'External' if path.exists() else 'Check path'} · {path.name}")
        if len(self.dependencies) > 6:
            self.layout.label(text=f"{len(self.dependencies) - 6} more external files")
        self.layout.label(text="Pack supported resources and save for consistent results across workers.")

    def execute(self, context):
        if not bpy.app.online_access:
            self.report({"ERROR"}, "Enable Allow Online Access in Blender Preferences")
            return {"CANCELLED"}
        if not bpy.data.filepath or bpy.data.is_dirty:
            self.report({"ERROR"}, "Pack Resources and save the scene before submitting")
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
        params = urlencode(dict(
            name=path.stem, start=scene.frame_start, end=scene.frame_end,
            output=bpy.path.abspath(scene.render.filepath) if scene.render.filepath else "",
            mode="test" if self.test_frames else "full",
            blender_version=".".join(map(str, bpy.app.version)), step=scene.frame_step,
            output_format=scene.render.image_settings.file_format,
        ))
        panel = QUEUETIE_PT_queue
        panel.status = "Uploading scene…"
        panel.uploading = True

        token = os.environ.get("QUEUETIE_SUBMIT_TOKEN")

        def upload():
            try:
                with path.open("rb") as source:
                    headers = {"Content-Type": "application/octet-stream", "Content-Length": str(path.stat().st_size)}
                    if token and address.scheme == "https":
                        headers["Authorization"] = f"Bearer {token}"
                    request = Request(f"{manager}/jobs?{params}", data=source, headers=headers)
                    with open_endpoint(request, timeout=30):
                        panel.status = "Scene queued"
            except HTTPError as exc:
                try:
                    panel.status = json.load(exc).get("error") or f"Submission rejected (HTTP {exc.code})"
                except (ValueError, OSError):
                    panel.status = f"Submission rejected (HTTP {exc.code})"
            except OSError as exc:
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
        layout.label(text="Pack Resources and save before sending")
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
