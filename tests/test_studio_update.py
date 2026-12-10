"""Checks for release notes and the studio runtime package validation."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import studio_update
from updates import STUDIO_ASSET, release_status


def release():
    return {"tag_name": "v1.2.3", "body": "Fixed rendering progress.",
            "assets": [{"name": STUDIO_ASSET, "id": 123, "state": "uploaded", "size": 20,
                        "digest": "sha256:" + "a" * 64}]}


def package(extra=None, schema=studio_update.SCHEMA_VERSION):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name in sorted(studio_update.REQUIRED_FILES - {"release.json"}):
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
