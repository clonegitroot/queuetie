from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import thumbnails
from lan import Broker
from render_modules.colorbars import render_image


class DashboardStorageTest(unittest.TestCase):
    def test_preview_cache_honors_both_bounds_and_keeps_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "preview-cache"
            cache.mkdir()
            source = root / "render.exr"
            source.write_bytes(b"untouched production file")
            for number in range(5):
                (cache / f"old-{number}.png").write_bytes(b"X" * 100)
            current = cache / "latest.png"
            current.write_bytes(b"Y" * 100)
            with patch.object(thumbnails, "CACHE_BYTES", 350), patch.object(thumbnails, "CACHE_FILES", 2):
                thumbnails.trim(cache, current)
            self.assertEqual(len(list(cache.iterdir())), 2)
            self.assertTrue(current.exists())
            self.assertEqual(source.read_bytes(), b"untouched production file")
            self.assertLessEqual(sum(file.stat().st_size for file in cache.iterdir()), 350)

    def test_small_png_needs_no_cache_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "small.png"
            source.write_bytes(render_image(20, 20, 1))
            self.assertEqual(thumbnails.image_bytes(source, None, None, None, root / "cache", 320), source.read_bytes())
            self.assertFalse((root / "cache").exists())

    def test_worker_display_names_are_unique_even_with_duplicate_aliases(self):
        broker = Broker()
        for identity in ("alpha", "beta", "gamma"):
            broker.workers[identity] = ("Render PC", "CPU", "5.2", ["PNG"], 0)
        broker.worker_aliases.update(alpha="Desk", beta="desk", gamma="Desk")
        names = [entry["name"] for entry in broker.snapshot()]
        self.assertEqual(len({name.casefold() for name in names}), 3)
        self.assertEqual(names[0], "Desk")


if __name__ == "__main__":
    unittest.main()
