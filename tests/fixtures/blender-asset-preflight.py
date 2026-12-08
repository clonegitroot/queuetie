"""Run inside Blender to verify asset ownership without touching a user scene."""
from pathlib import Path
import sys
import tempfile

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import addon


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
    path = str(root / "missing.png")
    assert (image, path) in list(addon.blender_asset_sources(bpy))
    assert addon.asset_owners(path, bpy.context.view_layer) == [cube]
    assert bpy.ops.queuetie.locate_asset(path=path) == {"FINISHED"}
    assert bpy.context.view_layer.objects.active == cube
    assert bpy.context.selected_objects == [cube]

    submit = bpy.ops.queuetie.submit.get_rna_type().properties
    assert submit["frames_per_task"].hard_max == 10000
    assert submit["queue_default"].default is True
    assert list(submit["priority"].enum_items.keys()) == ["-1", "0", "1"]
    assert "confirm_text" in bpy.types.WindowManager.bl_rna.functions["invoke_props_dialog"].parameters
    assert bpy.ops.outliner.show_active.get_rna_type()
    addon.unregister()
print("Queuetie Blender preflight and render controls passed.")
