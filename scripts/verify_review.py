"""Verify the complete compressed, offline planar review using only stdlib.

Checks the gzip CRC and SHA-256, every catalog/test input fingerprint, exact
template and inline assets, the shared drawing theme, and the planar-only UI.
No numerical dependency, browser, package installation, or network is needed.
"""
from __future__ import annotations

import argparse
import ast
import base64
from datetime import datetime
import gzip
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path, PurePosixPath
import re
import zlib

try:
    from .delivery_budget import IGNORED_DIRECTORIES, MAX_FILE_BYTES, validate_content
except ImportError:
    from delivery_budget import IGNORED_DIRECTORIES, MAX_FILE_BYTES, validate_content


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = "assets/review-template.html"
SCRIPT_ASSETS = (
    ("__PAKO_INFLATE__", "assets/vendor/pako_inflate.min.js", "pako_inflate_sha256"),
    ("__REVIEW_CODEC__", "assets/review-codec.js", "review_codec_sha256"),
    ("__LINKAGE_SOLVER__", "assets/linkage-solver.js", "linkage_solver_sha256"),
    ("__CAM_SOLVER__", "assets/cam-solver.js", "cam_solver_sha256"),
    ("__PLANAR_RENDERER__", "assets/planar-renderer.js", "planar_renderer_sha256"),
    ("__REVIEW_PLAYER__", "assets/review-player.js", "player_sha256"),
)
TOKENS = ("__REVIEW_DATA__",) + tuple(row[0] for row in SCRIPT_ASSETS)
SCRIPT_RE = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.I | re.S)
STYLE_RE = re.compile(r"<style\b([^>]*)>(.*?)</style\s*>", re.I | re.S)
REFERENCE_ANGLES = [0.0, 37.25, 90.0, 180.0, 270.0, 360.0]
TRACE_SPEC = {"step_deg": 1, "samples": 361, "source": "forward_solver"}
THEME_SHA256 = "70736586d933d6fdf781f3c126118f2ff9ec835ed034620fe673f5b850e49b9d"
REQUIRED_TEST_MODULES = frozenset({
    "test_animation", "test_browser_cam", "test_browser_solver", "test_cam",
    "test_delivery_budget", "test_expanded_examples", "test_linkage", "test_package_skill",
})
BASELINE_COUNTS = {"linkages": 15, "cams": 7, "primary": 22, "diagnostics": 5, "total": 27}


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(raw: bytes, label: str) -> dict:
    if not 0 < len(raw) < MAX_FILE_BYTES:
        raise ValueError(f"{label} is empty or exceeds the file budget")
    errors = validate_content("data.json", raw)
    if errors:
        raise ValueError(f"{label} is not valid UTF-8 JSON: " + "; ".join(errors))
    value = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value


def read_json(path: Path) -> dict:
    path = Path(path)
    if path.stat().st_size >= MAX_FILE_BYTES:
        raise ValueError(f"JSON exceeds the file budget: {path}")
    return _json(path.read_bytes(), str(path))


def _source(root: Path, name: str) -> Path:
    if (not isinstance(name, str) or not name or PurePosixPath(name).is_absolute()
            or "\\" in name or ":" in name
            or any(part in {"", ".", ".."} for part in name.split("/"))):
        raise ValueError(f"invalid source path: {name!r}")
    path = root
    for part in PurePosixPath(name).parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"source paths may not traverse symlinks: {name}")
    if not path.is_file():
        raise ValueError(f"required source file is missing: {name}")
    return path


def _hashes(root: Path, names) -> dict[str, str]:
    return {name: sha256(_source(root, name).read_bytes()) for name in sorted(set(names))}


def catalog_source_hashes(root: Path = ROOT) -> dict[str, str]:
    root = Path(root).resolve()
    names = {path.relative_to(root).as_posix()
             for path in (root / "references/examples").glob("*.json")}
    names.update({
        "docs/verified-example/model.json", "docs/verified-example/reproduce.py",
        "docs/cam-example/stroke.py", "references/examples/cam/stroke.py",
        "scripts/linkage.py", "scripts/cam.py", "scripts/run_model.py",
        "scripts/review_data.py", "scripts/test_cam.py",
        "references/mechanism-catalog.md", "references/contact-switching.md",
    })
    return _hashes(root, names)


def test_source_hashes(root: Path = ROOT) -> dict[str, str]:
    """Include every test, its local imports, and all actual JSON/Python fixtures.

    Images and CSV exports are not test inputs. Their independent portable bundle
    has its own exact-byte hashes, so a text-only release remains verifiable.
    """
    root = Path(root).resolve()
    scripts = root / "scripts"
    names = {path.relative_to(root).as_posix() for path in scripts.glob("test_*.py")}
    pending = list(names)
    while pending:
        name = pending.pop()
        tree = ast.parse(_source(root, name).read_text(encoding="utf-8-sig"), filename=name)
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    modules.add(node.module.split(".")[0])
                else:
                    modules.update(alias.name.split(".")[0] for alias in node.names)
        for module in modules:
            candidate = f"scripts/{module}.py"
            if (root / candidate).is_file() and candidate not in names:
                names.add(candidate)
                pending.append(candidate)
    names.update({"assets/linkage-solver.js", "assets/cam-solver.js"})
    for folder in ("references/examples", "docs/verified-example", "docs/cam-example"):
        for path in (root / folder).rglob("*"):
            relative = path.relative_to(root)
            if (path.is_file() and path.suffix in {".json", ".py"}
                    and not any(part in IGNORED_DIRECTORIES for part in relative.parts)):
                names.add(relative.as_posix())
    return _hashes(root, names)


def expected_test_ids(root: Path = ROOT) -> list[str]:
    root = Path(root).resolve()
    paths = sorted((root / "scripts").glob("test_*.py"))
    modules = {path.stem for path in paths}
    if not REQUIRED_TEST_MODULES <= modules:
        raise ValueError("baseline test modules are missing: " + ", ".join(sorted(REQUIRED_TEST_MODULES - modules)))
    identifiers = set()
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}

        def is_test_case(name: str, trail=()) -> bool:
            if name in trail:
                return False
            for base in classes[name].bases:
                if isinstance(base, ast.Attribute) and base.attr == "TestCase":
                    return True
                if isinstance(base, ast.Name):
                    if base.id == "TestCase":
                        return True
                    if base.id in classes and is_test_case(base.id, (*trail, name)):
                        return True
            return False

        def methods(name: str, trail=()) -> set[str]:
            if name in trail:
                return set()
            result = {node.name for node in classes[name].body
                      if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")}
            for base in classes[name].bases:
                if isinstance(base, ast.Name) and base.id in classes:
                    result.update(methods(base.id, (*trail, name)))
            return result

        for name in classes:
            if is_test_case(name):
                identifiers.update(f"{path.stem}.{name}.{method}" for method in methods(name))
    if len(identifiers) < 44:
        raise ValueError("baseline coverage was reduced; at least all 44 original tests are required")
    return sorted(identifiers)


def _require_hashes(record, expected: dict[str, str], label: str) -> None:
    if not isinstance(record, dict):
        raise ValueError(f"{label} is missing; regenerate it")
    missing = sorted(set(expected) - set(record))
    extra = sorted(set(record) - set(expected))
    changed = sorted(name for name in set(expected) & set(record) if record[name] != expected[name])
    if missing or extra or changed:
        details = "; ".join(f"{key}={values}" for key, values in
                            (("missing", missing), ("extra", extra), ("changed", changed)) if values)
        raise ValueError(f"{label} is stale or incomplete; regenerate it: {details}")


def _case_metadata(root: Path) -> list[dict]:
    tree = ast.parse(_source(root, "scripts/review_data.py").read_text(encoding="utf-8-sig"))
    values = [node.value for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == "CASE_METADATA" for target in node.targets)]
    if len(values) != 1:
        raise ValueError("review_data.py must declare one literal CASE_METADATA catalog")
    metadata = ast.literal_eval(values[0])
    if not isinstance(metadata, list) or not all(isinstance(row, dict) for row in metadata):
        raise ValueError("CASE_METADATA must contain literal case records")
    return metadata


def validate_catalog(catalog: dict, root: Path = ROOT, *, compact: bool = False) -> None:
    root = Path(root).resolve()
    if catalog.get("schema_version") != 1 or not isinstance(catalog.get("cases"), list):
        raise ValueError("unsupported or incomplete review catalog")
    sources = catalog.get("sources", {})
    _require_hashes(sources.get("files"), catalog_source_hashes(root), "catalog source hashes")
    metadata = _case_metadata(root)
    declarations = {row["id"]: row for row in metadata}
    if len(declarations) != len(metadata) or len(metadata) < 27:
        raise ValueError("case metadata contains duplicates or omits baseline cases")
    example_sources = {path.relative_to(root).as_posix()
                       for path in (root / "references/examples").glob("*.json")}
    declared_examples = {row["source"] for row in metadata if row["kind"] == "linkage"
                         and row["source"].startswith("references/examples/")}
    if example_sources != declared_examples:
        raise ValueError("declared linkage cases do not cover every source model exactly")
    cases = catalog["cases"]
    ids = [case.get("id") for case in cases]
    if len(ids) != len(set(ids)) or set(ids) != set(declarations):
        raise ValueError("catalog is missing cases or contains duplicate/unknown cases")
    for case in cases:
        name = case["id"]
        declared = declarations[name]
        if (case.get("kind") not in {"linkage", "cam"}
                or type(case.get("primary")) is not bool or type(case.get("playable")) is not bool
                or not isinstance(case.get("title"), str) or not case["title"]):
            raise ValueError(f"invalid case identity or flags: {name}")
        for key in ("kind", "primary", "playable", "source", "presentation"):
            if key in declared and case.get(key) != declared[key]:
                raise ValueError(f"case differs from its declared {key}: {name}")
        _source(root, case["source"])
        if case["kind"] == "linkage":
            if case.get("model") != read_json(_source(root, case["source"])):
                raise ValueError(f"linkage model changed from original JSON: {name}")
            if not case["primary"] or case.get("animation", {}).get("passed") is not True or case["animation"].get("frames") != 300:
                raise ValueError(f"missing complete cyclic animation evidence: {name}")
        report = case.get("report", {})
        if report.get("passed") is not True or report.get("sample_count", report.get("samples")) != 3601:
            raise ValueError(f"case lacks its complete 0.1 degree verification: {name}")
        samples = case.get("reference_samples", [])
        if [row.get("theta") for row in samples] != REFERENCE_ANGLES:
            raise ValueError(f"case lacks exact reference angles: {name}")
        if compact:
            if "trace" in case or case.get("trace_spec") != TRACE_SPEC:
                raise ValueError(f"trace payload must use the verified shared forward solver: {name}")
        elif "trace" in case:
            if len(case["trace"]) != 361 or [row.get("theta") for row in case["trace"]] != list(range(361)):
                raise ValueError(f"raw catalog trace is incomplete: {name}")
        else:
            if case.get("trace_spec") != TRACE_SPEC:
                raise ValueError(f"case has no complete trace definition: {name}")
        if "continuous_proof" in case and name != "confirmed_abd_slider":
            raise ValueError("the confirmed-example continuous proof cannot transfer to another model")
    expected_counts = {
        "linkages": sum(case["primary"] and case["kind"] == "linkage" for case in cases),
        "cams": sum(case["primary"] and case["kind"] == "cam" for case in cases),
        "primary": sum(case["primary"] for case in cases),
        "diagnostics": sum(not case["primary"] for case in cases), "total": len(cases),
    }
    if catalog.get("counts") != expected_counts or expected_counts != BASELINE_COUNTS:
        raise ValueError("review must preserve all 15 linkages, 7 primary cams, and 5 diagnostics")
    jump = next(case for case in cases if case["id"] == "cam_jump_diagnostic")
    if jump["playable"] or jump.get("diagnostic", {}).get("continuous") is not False:
        raise ValueError("discontinuous cam diagnostic must stay excluded from automatic playback")
    if (sources.get("verification_step_deg") != 0.1 or sources.get("trace_step_deg") != 1
            or sources.get("reference_angles_deg") != REFERENCE_ANGLES):
        raise ValueError("catalog verification resolution or reference angles changed")


def validate_test_report(report: dict, root: Path = ROOT) -> int:
    if not isinstance(report, dict):
        raise ValueError("actual unit test report is missing")
    _require_hashes(report.get("source_hashes"), test_source_hashes(root), "test source hashes")
    expected = expected_test_ids(root)
    rows = report.get("tests", [])
    ids = [row.get("id") for row in rows]
    if len(ids) != len(set(ids)) or sorted(ids) != expected:
        raise ValueError("test report does not contain exactly the current discovered tests")
    if (report.get("total") != len(expected) or report.get("passed") != len(expected)
            or report.get("successful") is not True or any(row.get("status") != "passed" for row in rows)):
        raise ValueError("all actual tests must pass; skipped or failed tests are not passes")
    if not isinstance(report.get("run_at"), str):
        raise ValueError("test report has no actual run timestamp")
    datetime.fromisoformat(report["run_at"])
    return len(expected)


def inline_script(source: str) -> str:
    return re.sub(r"</script", lambda match: "<\\/" + match.group()[2:], source, flags=re.I)


def decode_envelope(envelope: dict) -> tuple[bytes, dict]:
    """Bound decompression, check both gzip CRC and content SHA, preserve bytes."""
    if (not isinstance(envelope, dict)
            or set(envelope) != {"schema_version", "encoding", "raw_bytes", "gzip_bytes", "sha256", "payload"}
            or type(envelope["schema_version"]) is not int or envelope["schema_version"] != 1
            or envelope["encoding"] != "gzip-base64"):
        raise ValueError("unsupported compressed catalog envelope")
    raw_size, gzip_size = envelope["raw_bytes"], envelope["gzip_bytes"]
    if type(raw_size) is not int or not 0 < raw_size < MAX_FILE_BYTES:
        raise ValueError("raw catalog byte count is outside the file budget")
    if type(gzip_size) is not int or not 18 <= gzip_size < MAX_FILE_BYTES:
        raise ValueError("compressed catalog byte count is outside the file budget")
    digest, encoded = envelope["sha256"], envelope["payload"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("catalog SHA-256 must be lowercase hexadecimal")
    if not isinstance(encoded, str) or len(encoded) != ((gzip_size + 2) // 3) * 4:
        raise ValueError("catalog base64 length differs from the declared gzip byte count")
    try:
        compressed = base64.b64decode(encoded, validate=True)
    except ValueError as error:
        raise ValueError("invalid catalog base64") from error
    if len(compressed) != gzip_size or base64.b64encode(compressed).decode("ascii") != encoded:
        raise ValueError("catalog base64 is not canonical or has the wrong byte count")
    if compressed[:4] != b"\x1f\x8b\x08\x00" or compressed[4:8] != b"\0\0\0\0":
        raise ValueError("catalog must be deterministic gzip without optional header fields")
    if int.from_bytes(compressed[-4:], "little") != raw_size:
        raise ValueError("gzip ISIZE differs from the declared raw byte count")
    try:
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        bounded = decoder.decompress(compressed, raw_size + 1)
        if (len(bounded) != raw_size or not decoder.eof or decoder.unused_data
                or decoder.unconsumed_tail):
            raise ValueError("gzip payload is truncated, concatenated, or exceeds its declared length")
        # zlib has established a bounded single stream; gzip independently checks
        # the stream/trailer and returns the exact bytes used by the browser.
        raw = gzip.decompress(compressed)
    except (OSError, EOFError, zlib.error) as error:
        raise ValueError(f"catalog gzip CRC or stream validation failed: {error}") from error
    if raw != bounded or sha256(raw) != digest:
        raise ValueError("catalog lossless roundtrip or SHA-256 mismatch")
    _json(raw, "decompressed catalog")
    stats = {
        "encoding": "gzip-base64", "raw_bytes": len(raw), "gzip_bytes": len(compressed),
        "base64_bytes": len(encoded), "sha256": digest,
        "gzip_crc32": f"{zlib.crc32(raw) & 0xffffffff:08x}",
        "gzip_reduction_percent": round((1 - len(compressed) / len(raw)) * 100, 6),
        "base64_reduction_percent": round((1 - len(encoded) / len(raw)) * 100, 6),
        "lossless_roundtrip": True,
    }
    return raw, stats


class _OfflinePage(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[dict] = []
        self.styles: list[dict] = []
        self.csp: list[str] = []
        self.elements: list[tuple[str, dict]] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, pairs) -> None:
        attrs = dict(pairs)
        self.elements.append((tag, attrs))
        if len(attrs) != len(pairs):
            self.errors.append(f"duplicate attributes on <{tag}>")
        if tag == "script":
            self.scripts.append(attrs)
            if "src" in attrs:
                self.errors.append("external scripts are not allowed")
        if tag == "style":
            self.styles.append(attrs)
        if tag == "base":
            self.errors.append("base URLs are not allowed")
        if tag == "meta" and str(attrs.get("http-equiv", "")).casefold() == "content-security-policy":
            self.csp.append(attrs.get("content", ""))
        for name in ("src", "href", "poster", "data"):
            value = attrs.get(name)
            if value and not value.startswith(("#", "data:", "blob:")):
                self.errors.append(f"non-inline {name} on <{tag}>: {value}")


def _validate_csp(page: _OfflinePage) -> None:
    if len(page.csp) != 1:
        raise ValueError("one explicit offline content security policy is required")
    directives = {}
    for part in page.csp[0].split(";"):
        words = part.strip().split()
        if not words:
            continue
        if words[0] in directives:
            raise ValueError("duplicate CSP directive")
        directives[words[0]] = words[1:]
    required = {
        "default-src": ["'none'"], "connect-src": ["'none'"],
        "script-src": ["'unsafe-inline'"], "style-src": ["'unsafe-inline'"],
        "base-uri": ["'none'"], "form-action": ["'none'"],
    }
    for name, expected in required.items():
        if directives.get(name) != expected:
            raise ValueError(f"offline CSP requires {name} {' '.join(expected)}")


def _validate_style(page: _OfflinePage, html: str, root: Path) -> dict:
    styles = list(STYLE_RE.finditer(html))
    if len(styles) != 2 or len(page.styles) != 2:
        raise ValueError("review must contain exactly the reference theme and the planar layout styles")
    if page.styles[0].get("id") != "mechanical-drawing-theme":
        raise ValueError("the first style must be the original mechanical drawing theme")
    actual_theme = sha256(styles[0].group(2).strip().encode("utf-8"))
    if actual_theme != THEME_SHA256:
        raise ValueError("mechanical drawing theme CSS changed from the authorized reference")
    if page.styles[1].get("id") != "linkage-layout":
        raise ValueError("the second style must identify the planar linkage layout")
    class_sets = [(tag, set(str(attrs.get("class", "")).split())) for tag, attrs in page.elements]
    if not any(tag == "main" and "course" in classes for tag, classes in class_sets):
        raise ValueError("reference layout requires main.course")
    for required in ("course-header", "eyebrow", "chooser", "case-navigation"):
        if not any(required in classes for _, classes in class_sets):
            raise ValueError(f"reference layout is missing .{required}")
    if sum(tag == "button" and "nav-button" in classes for tag, classes in class_sets) < 2:
        raise ValueError("case navigation needs the reference nav-button controls")
    # Inspect trusted layout/renderer/player text, not random base64 characters
    # or third-party inflater identifiers that may happen to contain '3d'.
    without_scripts = SCRIPT_RE.sub("", html)
    display_sources = without_scripts + "\n" + "\n".join(
        _source(root, name).read_text(encoding="utf-8")
        for name in ("assets/planar-renderer.js", "assets/review-player.js")
    )
    forbidden = re.search(
        r"view-solid|view-front|CADRenderer|\b(?:drawSolid|isometric|perspective|translate3d|rotate3d)\b|立体|三维",
        display_sources, re.I,
    )
    if forbidden:
        raise ValueError(f"review contains a removed 3D control or renderer marker: {forbidden.group()}")
    return {"reference_theme_sha256": actual_theme, "layout": "planar-only", "template_layout": "exact"}


def verify_html(path: Path, root: Path = ROOT) -> dict:
    path, root = Path(path), Path(root).resolve()
    if path.suffix != ".html" or path.stat().st_size >= MAX_FILE_BYTES:
        raise ValueError("review must be one .html file strictly smaller than 10,000,000 bytes")
    raw_html = path.read_bytes()
    errors = validate_content(path.name, raw_html)
    if errors:
        raise ValueError("invalid review HTML: " + "; ".join(errors))
    html = raw_html.decode("utf-8", errors="strict")
    page = _OfflinePage()
    page.feed(html)
    page.close()
    if page.errors:
        raise ValueError("review is not self-contained: " + "; ".join(page.errors))
    _validate_csp(page)
    matches = list(SCRIPT_RE.finditer(html))
    if len(matches) != len(TOKENS) or len(page.scripts) != len(TOKENS):
        raise ValueError("review requires exactly seven inline script blocks")
    if page.scripts[0].get("id") != "review-data" or page.scripts[0].get("type") != "application/json":
        raise ValueError("first script must be the compressed review-data JSON envelope")
    envelope_raw = matches[0].group(2).encode("utf-8")
    envelope = _json(envelope_raw, "catalog envelope")
    catalog_raw, compression = decode_envelope(envelope)
    catalog = _json(catalog_raw, "catalog")
    compression["envelope_bytes"] = len(envelope_raw)
    compression["envelope_reduction_percent"] = round((1 - len(envelope_raw) / len(catalog_raw)) * 100, 6)
    validate_catalog(catalog, root, compact=True)
    test_count = validate_test_report(catalog.get("test_report"), root)
    provenance = catalog.get("provenance", {})
    script_hashes = {}
    for index, (_, name, field) in enumerate(SCRIPT_ASSETS, start=1):
        source_raw = _source(root, name).read_bytes()
        if matches[index].group(2) != inline_script(source_raw.decode("utf-8")):
            raise ValueError(f"inline script does not match current source bytes: {name}")
        digest = sha256(source_raw)
        if provenance.get(field) != digest:
            raise ValueError(f"inline script provenance is stale: {name}")
        script_hashes[name] = digest
    reconstructed = html
    for match, token in reversed(list(zip(matches, TOKENS))):
        reconstructed = reconstructed[:match.start(2)] + token + reconstructed[match.end(2):]
    template_raw = _source(root, TEMPLATE).read_bytes()
    if reconstructed.encode("utf-8") != template_raw:
        raise ValueError("review layout or inline order does not exactly match the current trusted template")
    if (provenance.get("template_sha256") != sha256(template_raw)
            or provenance.get("publication") != "local-review-not-pushed"):
        raise ValueError("template fingerprint or local review provenance is missing/stale")
    style = _validate_style(page, html, root)
    return {
        "ready": True, "html": str(path.resolve()), "bytes": len(raw_html),
        "sha256": sha256(raw_html), "counts": catalog["counts"],
        "unit_tests": {"total": test_count, "passed": test_count},
        "compression": compression, "inline_script_blocks": len(matches),
        "script_sha256": script_hashes,
        "catalog_source_files": len(catalog["sources"]["files"]),
        "test_source_files": len(catalog["test_report"]["source_hashes"]),
        "offline_csp": "passed", "template": "passed", "style_contract": style,
        "verification": "stdlib-static",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", nargs="?", type=Path)
    parser.add_argument("--html", dest="html_option", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--json", action="store_true", help="emit a machine-readable report (default)")
    args = parser.parse_args()
    path = args.html_option or args.html or args.root / "assets/builtin/planar_linkages_review.html"
    try:
        report = verify_html(path, args.root)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as error:
        print(json.dumps({"ready": False, "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
