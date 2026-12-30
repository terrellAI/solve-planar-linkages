"""Audit a real skill delivery directory and, optionally, its final ZIP.

Uses only Python's standard library; JavaScript syntax checks additionally use
Node.js without running the supplied code. Outputs must live outside --root.
No files are deleted, renamed, extracted, or silently filtered to meet a limit.
"""
from __future__ import annotations

import argparse
from collections import Counter
from html.parser import HTMLParser
import json
import math
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
from typing import Any
from zipfile import BadZipFile, ZipFile


MAX_FILE_BYTES = 10_000_000
MAX_PROJECT_BYTES = 30_000_000
MAX_ZIP_BYTES = 3_000_000
ACCEPTED_SUFFIXES = frozenset({".md", ".py", ".js", ".json", ".html", ".txt"})
# Only development metadata, environments, and reproducible caches are ignored.
# Assets, examples, tests, docs, output, dist, and build all count.
IGNORED_DIRECTORIES = frozenset({
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".venv", "venv", ".tox", ".nox", "node_modules",
})


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"non-finite JSON number: {value}")
    return number


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant: {value}")


class _HtmlDocument(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.starts: set[str] = set()
        self.ends: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.starts.add(tag)

    def handle_endtag(self, tag: str) -> None:
        self.ends.add(tag)


def validate_content(name: str, raw: bytes, *, node: str | None = None) -> list[str]:
    """Check suffix and syntax without executing delivered code."""
    errors: list[str] = []
    suffix = PurePosixPath(name).suffix
    if suffix not in ACCEPTED_SUFFIXES:
        errors.append(f"unsupported suffix {suffix or '(none)'}; preserve or package this resource explicitly")
    try:
        text = raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as error:
        errors.append(f"not UTF-8: byte {error.start}")
        return errors
    if "\x00" in text:
        errors.append("NUL bytes are not allowed in delivered text files")
        return errors
    try:
        if suffix == ".py":
            compile(text, name, "exec")
        elif suffix == ".json":
            json.loads(text, object_pairs_hook=_unique_keys,
                       parse_float=_finite_float, parse_constant=_reject_constant)
        elif suffix == ".html":
            page = _HtmlDocument()
            page.feed(text)
            page.close()
            if ("html" not in page.starts or "html" not in page.ends
                    or not {"body", "script"}.intersection(page.starts)):
                raise ValueError("expected a complete HTML document, not a fragment or another file format")
        elif suffix == ".js":
            executable = node or shutil.which("node")
            if executable is None:
                raise ValueError("Node.js is required for JavaScript syntax validation; this check was not performed")
            diagnostics = []
            for mode in ("commonjs", "module"):
                result = subprocess.run(
                    [executable, "--check", f"--input-type={mode}"],
                    input=text, encoding="utf-8", capture_output=True,
                    timeout=20, check=False,
                )
                if result.returncode == 0:
                    break
                diagnostics.append(result.stderr.strip())
            else:
                raise ValueError("JavaScript syntax check failed: " + diagnostics[0][:1200])
    except (SyntaxError, ValueError, OSError, subprocess.SubprocessError) as error:
        errors.append(str(error))
    return errors


def _record(name: str, size: int) -> dict[str, Any]:
    errors = []
    if size >= MAX_FILE_BYTES:
        errors.append(f"file is {size} bytes; must be strictly less than {MAX_FILE_BYTES}")
    return {"path": name, "bytes": size, "errors": errors}


def audit_directory(root: Path, *, node: str | None = None) -> dict[str, Any]:
    """Count every delivery file, including unsupported resources, before failing."""
    root = Path(root).resolve()
    result: dict[str, Any] = {
        "path": str(root), "file_count": 0, "total_bytes": 0,
        "ignored_paths": [], "files": [], "errors": [],
    }
    if not root.is_dir():
        result["errors"].append("delivery root is not an existing directory")
        result["ready"] = False
        return result

    def visit(folder: Path) -> None:
        try:
            entries = sorted(folder.iterdir(), key=lambda item: item.name)
        except OSError as error:
            result["errors"].append(f"{folder.relative_to(root)}: {error}")
            return
        for path in entries:
            name = path.relative_to(root).as_posix()
            try:
                if path.name == ".git":
                    result["ignored_paths"].append(name)
                    continue
                mode = path.lstat().st_mode
                if stat.S_ISLNK(mode):
                    result["errors"].append(f"{name}: symlinks are not deliverable; include the real file explicitly")
                elif stat.S_ISDIR(mode):
                    if path.name in IGNORED_DIRECTORIES:
                        result["ignored_paths"].append(name)
                    else:
                        visit(path)
                elif stat.S_ISREG(mode):
                    row = _record(name, path.stat().st_size)
                    result["files"].append(row)
                    result["file_count"] += 1
                    result["total_bytes"] += row["bytes"]
                    if row["bytes"] < MAX_FILE_BYTES:
                        row["errors"].extend(validate_content(name, path.read_bytes(), node=node))
                    else:
                        row["errors"].append("content validation skipped because the file exceeds the file budget")
                else:
                    result["errors"].append(f"{name}: not a regular delivery file")
            except OSError as error:
                result["errors"].append(f"{name}: {error}")

    visit(root)
    if not result["file_count"]:
        result["errors"].append("delivery directory contains no files")
    if result["total_bytes"] > MAX_PROJECT_BYTES:
        result["errors"].append(
            f"directory is {result['total_bytes']} bytes; maximum is {MAX_PROJECT_BYTES}"
        )
    result["ready"] = not result["errors"] and not any(row["errors"] for row in result["files"])
    return result


def _zip_path_error(name: str) -> str | None:
    path = PurePosixPath(name.rstrip("/"))
    if (not name or path.is_absolute() or "\\" in name or ":" in name
            or any(part in {"", ".", ".."} for part in name.rstrip("/").split("/"))):
        return "unsafe or non-canonical ZIP member path"
    if any(part in IGNORED_DIRECTORIES for part in path.parts[:-1]):
        return "development metadata or caches must not be included in a release ZIP"
    return None


def audit_zip(archive: Path, *, node: str | None = None) -> dict[str, Any]:
    """Audit the actual ZIP and its members without extracting any paths."""
    archive = Path(archive).resolve()
    result: dict[str, Any] = {
        "path": str(archive), "zip_bytes": 0, "file_count": 0,
        "total_bytes": 0, "files": [], "errors": [],
    }
    try:
        result["zip_bytes"] = archive.stat().st_size
        if result["zip_bytes"] > MAX_ZIP_BYTES:
            result["errors"].append(
                f"ZIP is {result['zip_bytes']} bytes; maximum is {MAX_ZIP_BYTES}"
            )
        with ZipFile(archive) as zipped:
            entries = zipped.infolist()
            duplicates = [name for name, count in Counter(item.filename for item in entries).items() if count > 1]
            if duplicates:
                result["errors"].append("duplicate ZIP member names: " + ", ".join(duplicates))
            for item in entries:
                problem = _zip_path_error(item.filename)
                if problem:
                    result["errors"].append(f"{item.filename}: {problem}")
                mode = (item.external_attr >> 16) & 0o170000
                if mode not in (0, stat.S_IFREG, stat.S_IFDIR):
                    result["errors"].append(f"{item.filename}: symlink or other special ZIP entry")
                if item.is_dir():
                    if PurePosixPath(item.filename).name in IGNORED_DIRECTORIES:
                        result["errors"].append(f"{item.filename}: development directory in final ZIP")
                    continue
                row = _record(item.filename, item.file_size)
                result["files"].append(row)
                result["file_count"] += 1
                result["total_bytes"] += item.file_size
                if item.flag_bits & 1:
                    row["errors"].append("encrypted ZIP members cannot be verified")
                elif item.file_size < MAX_FILE_BYTES and result["total_bytes"] <= MAX_PROJECT_BYTES:
                    try:
                        raw = zipped.read(item)
                        if len(raw) != item.file_size:
                            row["errors"].append("ZIP member length does not match its directory record")
                        row["errors"].extend(validate_content(item.filename, raw, node=node))
                    except (BadZipFile, RuntimeError, OSError, NotImplementedError) as error:
                        row["errors"].append(str(error))
                else:
                    row["errors"].append("content validation skipped because an expanded budget was exceeded")
            if result["total_bytes"] > MAX_PROJECT_BYTES:
                result["errors"].append(
                    f"expanded ZIP is {result['total_bytes']} bytes; maximum is {MAX_PROJECT_BYTES}"
                )
            if not result["file_count"]:
                result["errors"].append("ZIP contains no delivery files")
    except (OSError, BadZipFile, ValueError) as error:
        result["errors"].append(str(error))
    result["ready"] = not result["errors"] and not any(row["errors"] for row in result["files"])
    return result


def audit(root: Path, archive: Path | None = None) -> dict[str, Any]:
    result = {
        "ready": False,
        "limits": {"file_bytes_exclusive": MAX_FILE_BYTES,
                   "directory_bytes_inclusive": MAX_PROJECT_BYTES,
                   "zip_bytes_inclusive": MAX_ZIP_BYTES},
        "accepted_suffixes": sorted(ACCEPTED_SUFFIXES),
        "ignored_development_directories": sorted(IGNORED_DIRECTORIES),
        "directory": audit_directory(root),
    }
    if archive is not None:
        result["archive"] = audit_zip(archive)
    result["ready"] = result["directory"]["ready"] and result.get("archive", {"ready": True})["ready"]
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="actual delivery directory; defaults to the skill root")
    parser.add_argument("--zip", dest="archive", type=Path,
                        help="optional final ZIP to audit separately, outside --root")
    parser.add_argument("--json", action="store_true", help="print the complete machine-readable report")
    args = parser.parse_args()
    report = audit(args.root, args.archive)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print("PASS" if report["ready"] else "FAIL")
        for key in ("directory", "archive"):
            if key not in report:
                continue
            section = report[key]
            print(f"{key}: {section['path']}")
            print(f"  {section['file_count']} files; {section['total_bytes']} expanded bytes")
            if key == "archive":
                print(f"  final ZIP: {section['zip_bytes']} bytes")
            for error in section["errors"]:
                print("  ERROR: " + error)
            for row in section["files"]:
                for error in row["errors"]:
                    print(f"  ERROR: {row['path']}: {error}")
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
