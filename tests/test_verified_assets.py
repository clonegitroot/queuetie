"""Asset integrity, retention and interrupted transfer checks using disposable files."""
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from asset_paths import dependency_key, platform_name, verified_shared_path
import verified_assets as assets


class Reply(io.BytesIO):
    def __init__(self, data, status, headers):
        super().__init__(data)
        self.status = status
        self.headers = headers


class VerifiedAssetsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = self.root / "source.blend"
        self.project.write_bytes(b"disposable project")
        self.dependency = self.root / "texture.png"
        self.dependency.write_bytes(b"original pixels")
        self.archive = self.root / "bundle.zip"
        self.key = lambda path: dependency_key(path, platform_name())

    def ingest(self, name):
        job = self.root / name
        job.mkdir()
        return job, assets.ingest(self.root, self.archive, job, "scene.blend", self.key)

    def test_deduplicate_and_only_evict_unpinned_content(self):
        assets.build_bundle(self.archive, self.project, [str(self.dependency)], "managed", self.key)
        first, manifest = self.ingest("first")
        self.dependency.write_bytes(b"changed by the artist")
        second, _ = self.ingest("second")
        digest = manifest["dependencies"][0]["sha256"]
        first_pin, second_pin = (job / "asset-files" / digest for job in (first, second))
        self.assertEqual(second_pin.read_bytes(), b"original pixels")
        self.assertTrue(first_pin.samefile(second_pin))
        store = self.root / ".assets"
        with patch.object(assets, "STORE_BYTES", assets.store_usage(store)):
            shutil.rmtree(first)
            with self.assertRaisesRegex(ValueError, "storage is full"):
                assets.prune_store(store, 1)
            self.assertTrue(second_pin.exists())
            shutil.rmtree(second)
            assets.prune_store(store, 1)
        self.assertLess(len(list(store.iterdir())), 2)

    def test_corrupt_content_never_reaches_store(self):
        assets.build_bundle(self.archive, self.project, [str(self.dependency)], "managed", self.key)
        with ZipFile(self.archive) as source:
            entries = {name: source.read(name) for name in source.namelist()}
        with ZipFile(self.archive, "w") as archive:
            for name, data in entries.items():
                archive.writestr(name, data if name == "manifest.json" else b"x" * len(data))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.ingest("job")
        self.assertFalse((self.root / ".assets").exists())

    def test_resumes_partial_range_and_rejects_bad_bytes(self):
        raw = b"expected bytes"
        entry = assets.fingerprint(io.BytesIO(raw))
        cache = self.root / "cache"
        assets.prepare_cache(cache, {entry["sha256"]: entry["size"]})
        requests = []

        def connect(_digest, offset):
            requests.append(offset)
            headers = {"Content-Length": str(len(raw) - offset)}
            if not offset:
                return Reply(raw[:4], 200, headers)
            headers["Content-Range"] = f"bytes {offset}-{len(raw) - 1}/{len(raw)}"
            return Reply(raw[offset:], 206, headers)

        args = (cache, entry["sha256"], entry["size"])
        with self.assertRaises(ConnectionError):
            assets.download(*args, connect, lambda: True)
        self.assertEqual(assets.download(*args, connect, lambda: True).read_bytes(), raw)
        self.assertEqual(requests, [0, 4])
        (cache / entry["sha256"]).unlink()
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            assets.download(*args, lambda *_: Reply(b"!" * len(raw), 200, {"Content-Length": str(len(raw))}),
                            lambda: True)
        self.assertEqual(list(cache.iterdir()), [])

    def test_verified_shared_uses_longest_root_and_checks_before_render(self):
        general, specific = self.root / "general", self.root / "specific"
        general.mkdir()
        specific.mkdir()
        texture = specific / "image.png"
        texture.write_bytes(b"verified pixels")
        path = r"R:\studio\shot\image.png"
        platform = platform_name()
        mappings = [{"windows": r"R:\studio", platform: str(general)},
                    {"windows": r"R:\studio\shot", platform: str(specific)}]
        self.assertEqual(verified_shared_path(path, "windows", platform, mappings), texture.resolve())
        entry = assets.fingerprint(io.BytesIO(b"verified pixels"))
        texture.chmod(0o444)
        snapshot = self.root / "scratch.png"
        assets.copy_verified(texture, snapshot, entry)
        self.assertEqual(snapshot.read_bytes(), b"verified pixels")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            assets.copy_verified(self.dependency, snapshot, entry)
        texture.unlink()
        with self.assertRaises(FileNotFoundError):
            verified_shared_path(path, "windows", platform, mappings)
        texture.symlink_to(self.dependency)
        with self.assertRaisesRegex(ValueError, "outside"):
            verified_shared_path(path, "windows", platform, mappings)


if __name__ == "__main__":
    unittest.main()
