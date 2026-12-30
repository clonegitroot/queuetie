"""Run inside Blender to verify asset ownership without touching a user scene."""
from pathlib import Path
from io import BytesIO
import sys
import tempfile
import time
from unittest.mock import patch

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import addon
from asset_paths import platform_name, remap_blender


with tempfile.TemporaryDirectory(prefix="queuetie-blender-preflight-") as directory:
    root = Path(directory)
    cube = bpy.data.objects["Cube"]
    material = bpy.data.materials.new("Missing texture")
    cube.data.materials.append(material)
    if material.node_tree is None:
        material.use_nodes = True
    image = bpy.data.images.new("Missing plate", 16, 16)
    image.source = "FILE"
    image.filepath = "//missing.png"
    material.node_tree.nodes.new("ShaderNodeTexImage").image = image
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "fixture.blend"))

    addon.register()
    with patch.object(addon, "open_endpoint", return_value=BytesIO(b'{"installed":"99.0.0"}')):
        assert bpy.ops.queuetie.check_version() == {"FINISHED"}
        deadline = time.monotonic() + 3
        while addon.QUEUETIE_PT_queue.checking_version and time.monotonic() < deadline:
            time.sleep(.01)
        assert addon.QUEUETIE_PT_queue.download_url == addon.URL + "/blender-extension.zip"
    path = str(root / "missing.png")
    assert (image, path) in list(addon.blender_asset_sources(bpy))
    assert addon.asset_owners(path, bpy.context.view_layer) == [cube]
    assert bpy.ops.queuetie.locate_asset(path=path) == {"FINISHED"}
    assert bpy.context.view_layer.objects.active == cube
    assert bpy.context.selected_objects == [cube]

    submit = bpy.ops.queuetie.submit.get_rna_type().properties
    assert submit["frames_per_task"].hard_max == 10000
    assert submit["queue_default"].default is True
    assert submit["ignore_missing_assets"].default is False
    assert list(submit["priority"].enum_items.keys()) == ["-1", "0", "1"]
    assert "confirm_text" in bpy.types.WindowManager.bl_rna.functions["invoke_props_dialog"].parameters
    assert bpy.ops.outliner.show_active.get_rna_type()
    settings = dict(platform=platform_name(), source_file=bpy.data.filepath, mappings=[])
    try:
        remap_blender(settings)
    except RuntimeError as exc:
        assert "External assets are unavailable" in str(exc)
    else:
        raise AssertionError("Strict shared paths accepted a missing texture")
    remap_blender(dict(settings, ignore_missing_assets=True))
    # Run the real add-on operators with generated saved scenes and a fake
    # endpoint. Preflight must use the lightweight route before any upload.
    import json
    from urllib.parse import urlsplit, parse_qs
    bpy.context.scene.render.filepath = str(root / "render-####.png")
    bpy.context.scene.render.image_settings.file_format = "PNG"
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "fixture.blend"))
    bpy.context.preferences.system.use_online_access = True
    calls = []
    failure = None
    def endpoint(request, timeout):
        route = urlsplit(request.full_url)
        calls.append(route.path)
        if route.path == "/render-settings":
            assert parse_qs(route.query).get("summary") == ["1"]
            if failure == "preflight":
                raise TimeoutError("controlled slow queue")
            return BytesIO(json.dumps({"upload_policy": {}, "capabilities": {"preview_renders": True}}).encode())
        if route.path == "/upload-check":
            return BytesIO(b'{"ok":true}')
        if route.path == "/jobs":
            assert request.data.read()
            if failure == "upload":
                raise TimeoutError("controlled lost reply")
            return BytesIO(b'{"id":"disposable"}')
        raise AssertionError(route.path)
    def finish():
        deadline = time.monotonic() + 4
        while addon.QUEUETIE_PT_queue.uploading and time.monotonic() < deadline:
            time.sleep(.01)
        assert not addon.QUEUETIE_PT_queue.uploading
    with patch.object(addon, "open_endpoint", side_effect=endpoint):
        for options in ({"test_frames": True}, {"test_frames": False}, {"preview_render": True}):
            calls.clear()
            assert bpy.ops.queuetie.submit("EXEC_DEFAULT", **options) == {"FINISHED"}
            finish()
            assert addon.QUEUETIE_PT_queue.status == "Scene queued", addon.QUEUETIE_PT_queue.status
            assert calls == ["/render-settings", "/upload-check", "/jobs"], calls
        failure = "preflight"
        calls.clear()
        bpy.ops.queuetie.submit("EXEC_DEFAULT")
        finish()
        assert "No scene was uploaded" in addon.QUEUETIE_PT_queue.status
        assert calls == ["/render-settings"]
        failure = "upload"
        calls.clear()
        bpy.ops.queuetie.submit("EXEC_DEFAULT")
        finish()
        assert "Check the queue before retrying" in addon.QUEUETIE_PT_queue.status
        assert calls.count("/jobs") == 1
    addon.unregister()
print("Queuetie Blender preflight and render controls passed.")
