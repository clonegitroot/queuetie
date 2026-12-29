"""Checks for release notes and the studio runtime package validation."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import studio_update
from updates import STUDIO_ASSET, release_status


def release():
    return {"tag_name": "v1.2.3", "body": "Fixed rendering progress.",
            "assets": [{"name": STUDIO_ASSET, "id": 123, "state": "uploaded", "size": 20,
                        "digest": "sha256:" + "a" * 64}]}


def package(extra=None, schema=studio_update.SCHEMA_VERSION, *, embedded=False, omit=()):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        required = studio_update.EMBEDDED_REQUIRED_FILES if embedded else studio_update.REQUIRED_FILES
        for name in sorted(required - {"release.json"} - set(omit)):
            archive.writestr(name, "fixture")
        archive.writestr("release.json", json.dumps({
            "version": "1.2.3", "queue_schema": schema, "studio_api": 1,
        }))
        if extra:
            archive.writestr(extra, "unexpected")
    return output.getvalue()


class StudioUpdateTest(unittest.TestCase):
    def test_release_notes_and_digest_requirement(self):
        candidate = release()
        status = release_status(candidate)
        self.assertEqual(status["notes"], candidate["body"])
        self.assertTrue(status["studio_update"])
        candidate["assets"][0].pop("digest")
        self.assertEqual(release_status(candidate)["state"], "unavailable")

    def test_verify_download_before_unpacking(self):
        payload = b"fixture asset"
        asset = release()["assets"][0] | {"size": len(payload)}
        response = BytesIO(payload)
        with patch("studio_update.release_opener") as opener:
            opener.return_value.open.return_value = response
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                studio_update.download(asset)
            opener.return_value.open.return_value = BytesIO(payload)
            signed = asset | {"digest": "sha256:" + hashlib.sha256(payload).hexdigest()}
            self.assertEqual(studio_update.download(signed), payload)

    def test_stage_rejects_unexpected_files_and_schema_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary)
            with self.assertRaisesRegex(ValueError, "outside"):
                studio_update.unpack(package("../unexpected"), destination, "1.2.3")
            with self.assertRaisesRegex(ValueError, "migration"):
                studio_update.unpack(package(schema=studio_update.SCHEMA_VERSION + 1), destination, "1.2.3")
            self.assertEqual(list(destination.iterdir()), [])
            studio_update.unpack(package(), destination, "1.2.3")
            self.assertTrue((destination / "dashboard.html").is_file())


    def test_reads_both_complete_layouts_but_rejects_partial_resources(self):
        for embedded in (False, True):
            with self.subTest(embedded=embedded), tempfile.TemporaryDirectory() as temporary:
                studio_update.unpack(package(embedded=embedded), Path(temporary), "1.2.3")
                self.assertTrue((Path(temporary) / "queuetie.py").is_file())
        for missing in ("notifications.py", "design-system.css", "notification-icon.png", "notification-worker.js", "queuetie.py"):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as temporary:
                with self.assertRaisesRegex(ValueError, "layout"):
                    studio_update.unpack(package(omit=[missing]), Path(temporary), "1.2.3")
                self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_real_package_is_readable_by_frozen_native_065_updater(self):
        root = Path(__file__).resolve().parents[1]
        native = runpy.run_path(str(root / "tests/fixtures/studio-update-native-065.py"))
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            archive_path = folder / "runtime.zip"
            subprocess.run([sys.executable, root / "packaging/package-studio-update.py", archive_path], check=True)
            # This is the exact validator used by installed native apps. The
            # previous self-to-self packaged-runtime test never exercised it.
            destination = folder / "native"
            destination.mkdir()
            native["unpack"](archive_path.read_bytes(), destination, studio_update.VERSION)
            for name in native["REQUIRED_FILES"] - {"release.json"}:
                self.assertEqual((destination / name).read_bytes(), (root / name).read_bytes(), name)
            with self.assertRaisesRegex(ValueError, "layout"):
                native["unpack"](package(embedded=True), folder, "1.2.3")

    def test_both_layouts_keep_path_and_schema_protection(self):
        for embedded in (False, True):
            with self.subTest(embedded=embedded), tempfile.TemporaryDirectory() as temporary:
                destination = Path(temporary)
                with self.assertRaisesRegex(ValueError, "outside"):
                    studio_update.unpack(package("../unexpected", embedded=embedded), destination, "1.2.3")
                with self.assertRaisesRegex(ValueError, "migration"):
                    studio_update.unpack(package(schema=studio_update.SCHEMA_VERSION + 1, embedded=embedded), destination, "1.2.3")
                self.assertEqual(list(destination.iterdir()), [])
