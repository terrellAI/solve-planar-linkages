"""Build and audit a complete portable skill delivery outside its source tree.

Whitelist text files retain their exact bytes. Every other original resource is
preserved losslessly in assets/portable-resources.json. The deterministic ZIP
is published only after actual content, size, CRC, and source stability checks.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

try:
    from . import delivery_budget as budget
    from .portable_resources import (
        BUNDLE_PATH, decode_bundle, make_bundle, read_bundle,
        safe_relative_path, sha256,
    )
except ImportError:
    import delivery_budget as budget
    from portable_resources import (
        BUNDLE_PATH, decode_bundle, make_bundle, read_bundle,
        safe_relative_path, sha256,
    )


ROOT = Path(__file__).resolve().parents[1]


def inventory(root: Path) -> tuple[list[tuple[str, Path]], list[str]]:
    files: list[tuple[str, Path]] = []
    ignored: list[str] = []

    def visit(folder: Path) -> None:
        for path in sorted(folder.iterdir(), key=lambda item: item.name):
            name = path.relative_to(root).as_posix()
            if path.name == ".git":
                ignored.append(name)
                continue
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f"source contains a symlink; provide its real bytes explicitly: {name}")
            if stat.S_ISDIR(mode):
                if path.name in budget.IGNORED_DIRECTORIES:
                    ignored.append(name)
                else:
                    visit(path)
            elif stat.S_ISREG(mode):
                safe_relative_path(name)
                files.append((name, path))
            else:
                raise ValueError(f"source contains a non-regular file: {name}")

    visit(root)
    if not files:
        raise ValueError("source contains no files")
    return files, ignored


def _require_clean_output(root: Path, destination: Path, archive: Path) -> None:
    for output in (destination, archive):
        if output == root or output.is_relative_to(root):
            raise ValueError("both delivery outputs must be outside the source tree")
    if root.is_relative_to(destination):
        raise ValueError("delivery directory must not contain its source tree")
    if archive == destination or archive.is_relative_to(destination):
        raise ValueError("ZIP must be outside the exported delivery directory")
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise ValueError("delivery destination must be new or an empty directory")
    if archive.exists() and not archive.is_file():
        raise ValueError("ZIP destination must be a file path")


def _require_pass(report: dict) -> None:
    if report.get("ready"):
        return
    messages = []
    sections = [report] if "files" in report else [
        report[key] for key in ("directory", "archive") if key in report
    ]
    for section in sections:
        messages.extend(section.get("errors", []))
        for row in section.get("files", []):
            messages.extend(f"{row['path']}: {message}" for message in row.get("errors", []))
    raise ValueError("delivery validation failed: " + "; ".join(messages))


def package_skill(root: Path, destination: Path, archive: Path) -> dict:
    root, destination, archive = Path(root), Path(destination), Path(archive)
    if destination.is_symlink() or archive.is_symlink():
        raise ValueError("output paths must not be symlinks")
    root, destination, archive = root.resolve(), destination.resolve(), archive.resolve()
    if not root.is_dir():
        raise ValueError("source root is not an existing directory")
    _require_clean_output(root, destination, archive)
    files, ignored = inventory(root)
    source_bytes = sum(path.stat().st_size for _, path in files)
    if source_bytes > budget.MAX_PROJECT_BYTES:
        raise ValueError("source files exceed the directory budget")
    existing_bundle = next((path for name, path in files if name == BUNDLE_PATH), None)
    resources = read_bundle(root) if existing_bundle is not None else {}
    original_hashes: dict[str, str] = {}
    copied: list[str] = []
    destination.parent.mkdir(parents=True, exist_ok=True)
    archive.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".linkage-package-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "delivery"
        stage.mkdir()
        for name, path in files:
            if path.stat().st_size >= budget.MAX_FILE_BYTES:
                raise ValueError(f"source file exceeds the per-file budget: {name}")
            raw = path.read_bytes()
            original_hashes[name] = sha256(raw)
            if name == BUNDLE_PATH:
                continue
            if path.suffix in budget.ACCEPTED_SUFFIXES:
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
                if target.read_bytes() != raw:
                    raise ValueError(f"copied file byte mismatch: {name}")
                copied.append(name)
            else:
                resources[name] = raw
        bundle = make_bundle(resources)
        if existing_bundle is not None:
            previous = existing_bundle.read_bytes()
            if decode_bundle(previous) != resources:
                raise ValueError("existing portable bundle is stale; refresh the source bundle explicitly")
            bundle = previous
        bundled_path = stage / BUNDLE_PATH
        bundled_path.parent.mkdir(parents=True, exist_ok=True)
        bundled_path.write_bytes(bundle)
        if read_bundle(stage) != resources:
            raise ValueError("portable resource roundtrip verification failed")
        directory_report = budget.audit_directory(stage)
        _require_pass(directory_report)

        with tempfile.TemporaryDirectory(prefix=".linkage-zip-", dir=archive.parent) as zip_temporary:
            staged_zip = Path(zip_temporary) / "delivery.zip"
            with ZipFile(staged_zip, "w", compression=ZIP_DEFLATED, compresslevel=9) as zipped:
                for record in sorted(directory_report["files"], key=lambda row: row["path"]):
                    item = ZipInfo(record["path"], (2020, 1, 1, 0, 0, 0))
                    item.create_system = 3
                    item.external_attr = 0o100644 << 16
                    zipped.writestr(item, (stage / record["path"]).read_bytes(),
                                    compress_type=ZIP_DEFLATED, compresslevel=9)
            validation = budget.audit(stage, staged_zip)
            _require_pass(validation)
            with ZipFile(staged_zip) as zipped:
                expected = {row["path"] for row in directory_report["files"]}
                if set(zipped.namelist()) != expected:
                    raise ValueError("ZIP does not contain exactly the audited files")
                for name in sorted(expected):
                    if zipped.read(name) != (stage / name).read_bytes():
                        raise ValueError(f"ZIP byte roundtrip failed: {name}")
            current_files, _ = inventory(root)
            if {name for name, _ in current_files} != set(original_hashes):
                raise ValueError("source file set changed while packaging; retry after edits finish")
            if any(sha256(path.read_bytes()) != original_hashes[name] for name, path in current_files):
                raise ValueError("source bytes changed while packaging; retry after edits finish")
            zip_bytes = staged_zip.stat().st_size
            zip_sha256 = sha256(staged_zip.read_bytes())
            _require_clean_output(root, destination, archive)
            if destination.exists():
                destination.rmdir()
            os.replace(stage, destination)
            os.replace(staged_zip, archive)

    return {
        "ready": True, "root": str(root), "out_dir": str(destination), "zip": str(archive),
        "source_file_count": len(files), "source_bytes": source_bytes,
        "copied_text_file_count": len(copied), "portable_resource_count": len(resources),
        "portable_resource_original_bytes": sum(map(len, resources.values())),
        "delivery_file_count": directory_report["file_count"],
        "delivery_bytes": directory_report["total_bytes"], "zip_bytes": zip_bytes,
        "zip_sha256": zip_sha256, "ignored_development_paths": ignored,
        "all_original_bytes_preserved": True, "format_and_size_validation": "passed",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--zip", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = package_skill(args.root, args.out_dir, args.zip)
    except (OSError, ValueError) as error:
        print(json.dumps({"ready": False, "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
