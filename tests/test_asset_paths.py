from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asset_paths import (GEOMETRY_NODES_ESSENTIALS, blender_args, blender_absolute,
                         installed_geometry_nodes_library, mapped_path, validate_mappings)


class AssetPathTest(unittest.TestCase):
    def setUp(self):
        self.mappings = validate_mappings([
            {"windows": r"\\server\Studio", "macos": "/Volumes/Studio", "linux": "/mnt/studio"},
            {"windows": r"S:\Media", "macos": "/Volumes/Media"},
        ])

    def test_unc_root_case_and_spacing(self):
        self.assertEqual(mapped_path(r"\\SERVER\studio\Shot 01\tile.exr", "windows", "macos", self.mappings),
                         "/Volumes/Studio/Shot 01/tile.exr")
        self.assertEqual(mapped_path("/Volumes/Studio/Shot 01/tile.exr", "macos", "windows", self.mappings),
                         r"\\server\Studio\Shot 01\tile.exr")

    def test_drive_path_and_missing_mount(self):
        path = blender_absolute("//../Media/a.png", r"S:\Shots\scene.blend", "windows")
        self.assertEqual(mapped_path(path, "windows", "macos", self.mappings), "/Volumes/Media/a.png")
        self.assertIsNone(mapped_path(path, "windows", "linux", self.mappings))

    def test_windows_blender_rewrites_posix_asset_separators(self):
        project = "/Volumes/Studio/Shot 01/scene.blend"
        for raw in (r"/Volumes\Studio\Shot 01\tile.exr", r"//.\tile.exr"):
            with self.subTest(raw=raw):
                path = blender_absolute(raw, project, "macos", loaded_on="windows")
                self.assertEqual(mapped_path(path, "macos", "windows", self.mappings),
                                 r"\\server\Studio\Shot 01\tile.exr")
        raw = r"/Volumes/Studio/Back\slash.exr"
        self.assertEqual(blender_absolute(raw, project, "macos", loaded_on="macos"), raw)

    def test_blender_command_uses_valid_python(self):
        with tempfile.TemporaryDirectory() as folder:
            command = blender_args({"mappings": self.mappings}, Path(folder))
            compile(command[-1], "<blender asset remapping>", "exec")

    def test_macos_mount_directory_case_maps_without_folding_asset_names(self):
        mappings = [{"macos": "/volumes/Studio", "windows": r"\\server\Studio"}]
        self.assertEqual(mapped_path("/Volumes/Studio/Textures/Color.png", "macos", "windows", mappings),
                         r"\\server\Studio\Textures\Color.png")
        self.assertIsNone(mapped_path("/Volumes/studio/Textures/Color.png", "macos", "windows", mappings))

    def test_sibling_is_not_shared(self):
        self.assertIsNone(mapped_path("/Volumes/Studio2/file.png", "macos", "windows", self.mappings))

    def test_stale_geometry_nodes_library_requires_installation_layout_and_matching_version(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "5.2" / "datafiles"
            library = root / GEOMETRY_NODES_ESSENTIALS
            library.parent.mkdir(parents=True)
            installation = "X:/Sync/Blender.app/Contents/Resources/5.2/datafiles/"
            stale = (installation + GEOMETRY_NODES_ESSENTIALS).replace("/", "\\")
            self.assertIsNone(installed_geometry_nodes_library(stale, [root]))
            library.touch()
            self.assertEqual(installed_geometry_nodes_library(stale, [root]), str(library))
            self.assertEqual(installed_geometry_nodes_library(installation + GEOMETRY_NODES_ESSENTIALS, [root]),
                             str(library))
            self.assertIsNone(installed_geometry_nodes_library(stale.replace("5.2", "5.1"), [root]))
            self.assertIsNone(installed_geometry_nodes_library("/studio/" + GEOMETRY_NODES_ESSENTIALS, [root]))
            self.assertIsNone(installed_geometry_nodes_library(installation + "assets/nodes/custom.blend", [root]))


if __name__ == "__main__":
    unittest.main()
