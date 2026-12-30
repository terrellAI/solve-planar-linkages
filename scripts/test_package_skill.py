"""Exercise publication boundaries with tiny, losslessly preserved fixtures."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import delivery_budget as budget
from package_skill import package_skill
from portable_resources import BUNDLE_PATH, check, decode_bundle, restore


class PackageSkillTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name)
        self.source = self.workspace / "source"
        (self.source / "scripts").mkdir(parents=True)
        (self.source / "assets").mkdir()
        self.text_files = {
            "SKILL.md": "---\nname: fixture\n---\n# 无损资源\n".encode("utf-8"),
            "scripts/safe.py": b"value = 1\r\n",
            "settings.json": b'{ "value": 1 }\r\n',
        }
        for name, raw in self.text_files.items():
            (self.source / name).write_bytes(raw)
        self.original = b"\x89PNG\r\n\x1a\n\x00\xff" * 100
        (self.source / "assets/drawing.png").write_bytes(self.original)
        (self.source / ".gitignore").write_bytes(b"__pycache__/\n")

    def export(self, name="delivery", archive="delivery.zip"):
        destination, zipped = self.workspace / name, self.workspace / archive
        report = package_skill(self.source, destination, zipped)
        self.assertTrue(report["ready"])
        return destination, zipped, report

    def test_zip_is_deterministic_and_actual_output_passes_the_gate(self):
        first, first_zip, first_report = self.export()
        _, second_zip, second_report = self.export("second", "second.zip")
        self.assertEqual(first_zip.read_bytes(), second_zip.read_bytes())
        self.assertEqual(first_report["zip_sha256"], second_report["zip_sha256"])
        self.assertTrue(budget.audit(first, first_zip)["ready"])

    def test_allowed_files_keep_every_original_byte(self):
        destination, _, report = self.export()
        for name, raw in self.text_files.items():
            self.assertEqual((destination / name).read_bytes(), raw)
        self.assertTrue(report["all_original_bytes_preserved"])
        self.assertFalse((destination / "assets/drawing.png").exists())
        self.assertEqual((self.source / "assets/drawing.png").read_bytes(), self.original)

    def test_hashed_resources_restore_losslessly_and_idempotently(self):
        destination, _, _ = self.export()
        self.assertEqual(check(destination)["resource_count"], 2)
        target = self.workspace / "restored"
        first = restore(target, destination)
        second = restore(target, destination)
        self.assertEqual(len(first["restored"]), 2)
        self.assertEqual(second["restored"], [])
        self.assertEqual(second["unchanged"], [".gitignore", "assets/drawing.png"])
        self.assertEqual((target / "assets/drawing.png").read_bytes(), self.original)

    def test_a_conflicting_user_file_stops_restore_before_any_write(self):
        destination, _, _ = self.export()
        target = self.workspace / "restored"
        (target / "assets").mkdir(parents=True)
        (target / "assets/drawing.png").write_bytes(b"user edit")
        with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
            restore(target, destination)
        self.assertEqual((target / "assets/drawing.png").read_bytes(), b"user edit")
        self.assertFalse((target / ".gitignore").exists())

    def test_bundle_rejects_unsafe_paths_and_changed_hashes(self):
        destination, _, _ = self.export()
        original = json.loads((destination / BUNDLE_PATH).read_bytes())
        for name in ("../escape.png", "/escape.png", "C:\\escape.png", "assets//escape.png"):
            with self.subTest(path=name):
                changed = json.loads(json.dumps(original))
                changed["resources"][0]["path"] = name
                with self.assertRaises(ValueError):
                    decode_bundle(json.dumps(changed).encode("utf-8"))
        changed = json.loads(json.dumps(original))
        changed["resources"][0]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            decode_bundle(json.dumps(changed).encode("utf-8"))

    def test_failed_budget_keeps_old_zip_and_does_not_publish_directory(self):
        _, archive, _ = self.export()
        previous = archive.read_bytes()
        rejected = self.workspace / "rejected"
        with patch.object(budget, "MAX_ZIP_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "ZIP is"):
                package_skill(self.source, rejected, archive)
        self.assertEqual(archive.read_bytes(), previous)
        self.assertFalse(rejected.exists())


if __name__ == "__main__":
    unittest.main()
