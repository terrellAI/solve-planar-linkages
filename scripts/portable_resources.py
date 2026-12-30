"""Preserve original non-text resources inside a verified, portable JSON bundle.

The review HTML needs no extraction. This helper exists for maintainers who need
the original images, animations, CSVs, or other historical source resources.
All encoding, validation, and restoration use Python's standard library.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import zlib

try:
    from .delivery_budget import (
        ACCEPTED_SUFFIXES, IGNORED_DIRECTORIES, MAX_FILE_BYTES,
        MAX_PROJECT_BYTES, validate_content,
    )
except ImportError:
    from delivery_budget import (
        ACCEPTED_SUFFIXES, IGNORED_DIRECTORIES, MAX_FILE_BYTES,
        MAX_PROJECT_BYTES, validate_content,
    )


ROOT = Path(__file__).resolve().parents[1]
BUNDLE_PATH = "assets/portable-resources.json"


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def safe_relative_path(name: str) -> str:
    if not isinstance(name, str) or not name:
        raise ValueError("resource paths must be nonempty relative strings")
    path = PurePosixPath(name)
    if (path.is_absolute() or "\\" in name or ":" in name
            or any(ord(char) < 32 for char in name)
            or any(part in {"", ".", ".."} for part in name.split("/"))
            or any(part in IGNORED_DIRECTORIES for part in path.parts)
            or path.as_posix() != name):
        raise ValueError(f"unsafe or non-canonical resource path: {name!r}")
    return name


def _validate_paths(names: list[str]) -> None:
    seen: dict[str, str] = {}
    for name in names:
        safe_relative_path(name)
        folded = name.casefold()
        if folded in seen:
            raise ValueError(f"duplicate or case-colliding resource path: {name}")
        seen[folded] = name
    for name in names:
        for parent in PurePosixPath(name).parents:
            if parent.as_posix().casefold() in seen:
                raise ValueError(f"resource path is also a parent directory: {parent}")


def make_bundle(resources: dict[str, bytes]) -> bytes:
    """Encode all original bytes deterministically; never substitute an image."""
    _validate_paths(list(resources))
    records = []
    total = 0
    for name, raw in sorted(resources.items()):
        if PurePosixPath(name).suffix in ACCEPTED_SUFFIXES:
            raise ValueError(f"allowed text resource must stay a readable file: {name}")
        if len(raw) >= MAX_FILE_BYTES:
            raise ValueError(f"original resource exceeds the file budget: {name}")
        total += len(raw)
        if total > MAX_PROJECT_BYTES:
            raise ValueError("original resources exceed the directory budget")
        buffer = io.BytesIO()
        with gzip.GzipFile(filename="", mode="wb", fileobj=buffer,
                           compresslevel=9, mtime=0) as zipped:
            zipped.write(raw)
        records.append({
            "path": name, "size_bytes": len(raw), "sha256": sha256(raw),
            "gzip_base64": base64.b64encode(buffer.getvalue()).decode("ascii"),
        })
    payload = {"schema_version": 1, "encoding": "gzip-base64", "resources": records}
    raw_bundle = (json.dumps(payload, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    if len(raw_bundle) >= MAX_FILE_BYTES:
        raise ValueError("portable resources bundle exceeds the file budget")
    return raw_bundle


def decode_bundle(raw: bytes) -> dict[str, bytes]:
    """Reject traversal, tampering, truncated streams, and decompression bombs."""
    if len(raw) >= MAX_FILE_BYTES:
        raise ValueError("portable resources bundle exceeds the file budget")
    problems = validate_content(BUNDLE_PATH, raw)
    if problems:
        raise ValueError("invalid portable resource JSON: " + "; ".join(problems))
    payload = json.loads(raw.decode("utf-8-sig"))
    if (not isinstance(payload, dict)
            or set(payload) != {"schema_version", "encoding", "resources"}
            or type(payload["schema_version"]) is not int
            or payload["schema_version"] != 1
            or payload["encoding"] != "gzip-base64"
            or not isinstance(payload["resources"], list)):
        raise ValueError("unsupported portable resource bundle schema")
    resources: dict[str, bytes] = {}
    total = 0
    for record in payload["resources"]:
        if not isinstance(record, dict) or set(record) != {
                "path", "size_bytes", "sha256", "gzip_base64"}:
            raise ValueError("invalid portable resource record")
        name = safe_relative_path(record["path"])
        if name in resources:
            raise ValueError(f"duplicate resource path: {name}")
        if PurePosixPath(name).suffix in ACCEPTED_SUFFIXES:
            raise ValueError(f"allowed text resource must remain readable: {name}")
        size = record["size_bytes"]
        if type(size) is not int or not 0 <= size < MAX_FILE_BYTES:
            raise ValueError(f"invalid original byte count: {name}")
        digest = record["sha256"]
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"invalid SHA-256: {name}")
        if not isinstance(record["gzip_base64"], str):
            raise ValueError(f"invalid base64 payload: {name}")
        try:
            compressed = base64.b64decode(record["gzip_base64"], validate=True)
            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
            unpacked = decoder.decompress(compressed, size + 1)
        except (ValueError, zlib.error) as error:
            raise ValueError(f"invalid gzip/base64 payload: {name}: {error}") from error
        if (len(unpacked) != size or not decoder.eof or decoder.unused_data
                or decoder.unconsumed_tail or sha256(unpacked) != digest):
            raise ValueError(f"resource length, gzip CRC, or SHA-256 mismatch: {name}")
        total += len(unpacked)
        if total > MAX_PROJECT_BYTES:
            raise ValueError("decoded resources exceed the directory budget")
        resources[name] = unpacked
    _validate_paths(list(resources))
    return resources


def _target(root: Path, name: str) -> Path:
    safe_relative_path(name)
    target = root
    for part in PurePosixPath(name).parts:
        target = target / part
        if target.is_symlink():
            raise ValueError(f"refusing to traverse a symlink: {target}")
    return target


def read_bundle(root: Path = ROOT) -> dict[str, bytes]:
    path = _target(Path(root).resolve(), BUNDLE_PATH)
    if not path.is_file() or path.stat().st_size >= MAX_FILE_BYTES:
        raise ValueError("portable resource bundle is missing or exceeds its budget")
    return decode_bundle(path.read_bytes())


def check(root: Path = ROOT) -> dict:
    root = Path(root).resolve()
    resources = read_bundle(root)
    verified = 0
    for name, raw in resources.items():
        original = _target(root, name)
        if original.exists():
            if (not original.is_file() or original.stat().st_size != len(raw)
                    or sha256(original.read_bytes()) != sha256(raw)):
                raise ValueError(f"native original differs from the bundled resource: {name}")
            verified += 1
    return {
        "ready": True, "bundle": str(root / BUNDLE_PATH),
        "resource_count": len(resources),
        "original_bytes": sum(map(len, resources.values())),
        "native_files_verified": verified,
        "resources": [{"path": name, "size_bytes": len(raw), "sha256": sha256(raw)}
                      for name, raw in sorted(resources.items())],
    }


def restore(destination: Path, root: Path = ROOT) -> dict:
    """Preflight the entire restoration before writing any resource bytes."""
    destination = Path(destination)
    if not destination.is_absolute():
        raise ValueError("restore destination must be an absolute path")
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise ValueError("restore destination must be a real directory")
    destination = destination.resolve()
    resources = read_bundle(root)
    pending: list[tuple[str, bytes]] = []
    unchanged: list[str] = []
    for name, raw in sorted(resources.items()):
        target = _target(destination, name)
        for parent in target.parents:
            if parent == destination:
                break
            if parent.exists() and not parent.is_dir():
                raise ValueError(f"restore parent is not a directory: {parent}")
        if target.exists():
            if (not target.is_file() or target.stat().st_size != len(raw)
                    or sha256(target.read_bytes()) != sha256(raw)):
                raise ValueError(f"refusing to overwrite an existing different file: {target}")
            unchanged.append(name)
        else:
            pending.append((name, raw))
    restored = []
    for name, raw in pending:
        target = _target(destination, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(raw)
        if target.stat().st_size != len(raw) or sha256(target.read_bytes()) != sha256(raw):
            raise ValueError(f"restored resource verification failed: {name}")
        restored.append(name)
    return {
        "ready": True, "destination": str(destination), "resource_count": len(resources),
        "restored": restored, "unchanged": unchanged,
        "original_bytes": sum(map(len, resources.values())),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="validate all bundled resource hashes (default)")
    mode.add_argument("--restore", type=Path, metavar="ABSOLUTE_DIRECTORY")
    args = parser.parse_args()
    try:
        result = restore(args.restore, args.root) if args.restore else check(args.root)
    except (OSError, ValueError) as error:
        print(json.dumps({"ready": False, "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
