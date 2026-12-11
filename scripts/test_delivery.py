import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from delivery import SCHEMA, MANIFEST, safe_name, verify_archive, extract


class DeliveryTests(unittest.TestCase):
    def fixture(self, path, content=b"print('known software')", expected=None, extra=None):
        expected = content if expected is None else expected
        row = {"path": "backend/manage.py", "bytes": len(expected), "sha256": hashlib.sha256(expected).hexdigest()}
        manifest = {"schema": SCHEMA, "version": "fixture", "content_id": "fixture", "files": [row]}
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(MANIFEST, json.dumps(manifest))
            archive.writestr(row["path"], content)
            if extra:
                archive.writestr(extra, "unexpected")

    def test_reject_private_runtime_and_escape_paths(self):
        for name in ("../db.sqlite3", "backend/db.sqlite3", ".local/django-secret.key", "frontend/node_modules/private", "C:/outside", "backend\\manage.py", "logs/session.log", ".env.production"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                safe_name(name)

    def test_tampered_asset_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root/"bundle.zip"
            self.fixture(archive, content=b"tampered", expected=b"original")
            with self.assertRaises(ValueError):
                extract(archive, root/"destination")
            self.assertFalse((root/"destination").exists())

    def test_unlisted_file_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"bundle.zip"
            self.fixture(path, extra="backend/unlisted.py")
            with self.assertRaises(ValueError):
                verify_archive(path)

    def test_valid_extract_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root/"bundle.zip"
            self.fixture(archive)
            result = extract(archive, root/"restored")
            self.assertEqual(result["files_verified"], 1)
            self.assertEqual((root/"restored/backend/manage.py").read_bytes(), b"print('known software')")
            with self.assertRaises(ValueError):
                extract(archive, root/"restored")


if __name__ == "__main__":
    unittest.main()
