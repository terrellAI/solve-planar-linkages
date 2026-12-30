"""Boundary and integrity checks for the independent delivery gate."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

import delivery_budget as budget


class DeliveryBudgetTests(unittest.TestCase):
    def test_single_file_limit_is_exclusive_and_directory_limit_is_inclusive(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(budget, "MAX_FILE_BYTES", 10), \
                patch.object(budget, "MAX_PROJECT_BYTES", 20):
            root = Path(temp)
            (root / "one.txt").write_text("a" * 9)
            (root / "two.txt").write_text("b" * 9)
            (root / "three.txt").write_text("cc")
            self.assertTrue(budget.audit_directory(root)["ready"])
            (root / "three.txt").write_text("ccc")
            result = budget.audit_directory(root)
            self.assertFalse(result["ready"])
            self.assertEqual(result["total_bytes"], 21)
            (root / "two.txt").unlink()
            (root / "one.txt").write_text("a" * 10)
            result = budget.audit_directory(root)
            self.assertFalse(result["ready"])
            self.assertTrue(any("strictly less" in message for message in result["files"][0]["errors"]))

    def test_only_development_directories_are_excluded(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".git").mkdir()
            (root / ".git" / "objects.bin").write_bytes(b"\0" * 100)
            (root / "assets").mkdir()
            (root / "assets" / "drawing.png").write_bytes(b"PNG")
            result = budget.audit_directory(root)
            self.assertFalse(result["ready"])
            self.assertEqual(result["total_bytes"], 3)
            self.assertEqual(result["ignored_paths"], [".git"])
            self.assertEqual(result["files"][0]["path"], "assets/drawing.png")

    def test_suffix_encoding_and_syntax_are_real_checks(self):
        invalid = [
            ("case.JSON", b"{}"), ("case.txt", b"\xff"),
            ("case.json", b'{"id":1,"id":2}'),
            ("case.json", b'{"value":NaN}'), ("case.json", b'{"value":1e999}'),
            ("case.py", b"def broken(:\n"), ("case.html", b"print('not html')"),
        ]
        for name, raw in invalid:
            with self.subTest(name=name, raw=raw):
                self.assertTrue(budget.validate_content(name, raw))
        self.assertEqual(budget.validate_content("case.py", b""), [])
        self.assertEqual(budget.validate_content("case.html", b"<!doctype html><html><body>ok</body></html>"), [])

    def test_zip_limit_is_inclusive_and_members_are_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "delivery.zip"
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as zipped:
                zipped.writestr("case.json", '{"id": 1}')
            size = archive.stat().st_size
            with patch.object(budget, "MAX_ZIP_BYTES", size):
                self.assertTrue(budget.audit_zip(archive)["ready"])
            with patch.object(budget, "MAX_ZIP_BYTES", size - 1):
                self.assertFalse(budget.audit_zip(archive)["ready"])
            with ZipFile(archive, "w") as zipped:
                zipped.writestr("../escape.txt", "bad")
                zipped.writestr("data.json", '{"duplicate": 0, "duplicate": 1}')
            result = budget.audit_zip(archive)
            self.assertFalse(result["ready"])
            self.assertTrue(any("unsafe" in error for error in result["errors"]))
            self.assertTrue(result["files"][1]["errors"])

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_javascript_syntax_without_execution(self):
        self.assertEqual(budget.validate_content("ui.js", b"throw new Error('must not execute');"), [])
        self.assertEqual(budget.validate_content("module.js", b"export const answer = 42;"), [])
        self.assertTrue(budget.validate_content("broken.js", b"const value = ;"))


if __name__ == "__main__":
    unittest.main()
