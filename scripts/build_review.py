"""Build the complete offline planar review with lossless embedded compression.

Cached catalogs and actual test reports must match every current source/input
hash. Omit a cache to regenerate it. --save-raw-data writes the exact JSON bytes
inside gzip, so browser decoding can be compared independently without rounding.
"""
from __future__ import annotations

import argparse
import base64
import copy
from datetime import datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    from .delivery_budget import MAX_FILE_BYTES, validate_content
    from .verify_review import (
        ROOT, SCRIPT_ASSETS, TEMPLATE, TOKENS, TRACE_SPEC, decode_envelope,
        expected_test_ids, inline_script, read_json, sha256, test_source_hashes,
        validate_catalog, validate_test_report, verify_html,
    )
except ImportError:
    from delivery_budget import MAX_FILE_BYTES, validate_content
    from verify_review import (
        ROOT, SCRIPT_ASSETS, TEMPLATE, TOKENS, TRACE_SPEC, decode_envelope,
        expected_test_ids, inline_script, read_json, sha256, test_source_hashes,
        validate_catalog, validate_test_report, verify_html,
    )


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def safe_json(value) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return (text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _write_bytes(path: Path, raw: bytes) -> None:
    path = Path(path)
    if not 0 < len(raw) < MAX_FILE_BYTES:
        raise ValueError(f"output must be nonempty and smaller than {MAX_FILE_BYTES} bytes: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".review-", suffix=path.suffix,
                                         dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _write_json(path: Path, value) -> None:
    if Path(path).suffix != ".json":
        raise ValueError("test reports and raw data must use the lowercase .json extension")
    _write_bytes(Path(path), (safe_json(value) + "\n").encode("utf-8"))


TEST_TITLES = {'test_animation.Animation.test_full_cycle_and_seam': '动画：300 帧单周步长与循环接缝一致',
 'test_animation.Animation.test_gif_export_keeps_timing_and_size_limit': 'GIF：保留 12 帧与 20ms 时序，超限拒绝输出',
 'test_animation.Animation.test_invalid_frame_count_rejected': '动画：拒绝单帧输入',
 'test_animation.Animation.test_negative_and_double_rotation': '动画：反向与双倍转速的循环接缝核对',
 'test_animation.Animation.test_nonperiodic_input_rejected': '动画：拒绝半圈运动的非闭合循环',
 'test_browser_cam.BrowserCamParity.test_invalid_parameters_and_angles_match_python_errors': '浏览器凸轮：非法参数、角度与轮廓步长报错',
 'test_browser_cam.BrowserCamParity.test_jump_boundaries_do_not_wrap_or_smooth': '浏览器凸轮：跳变边界前后值与 Python 一致',
 'test_browser_cam.BrowserCamParity.test_negative_nonfinite_strokes_and_invalid_law_data': '浏览器凸轮：拒绝负行程、非有限值与无效行程数据',
 'test_browser_cam.BrowserCamParity.test_original_30mm_and_documented_20mm_all_offsets_and_directions': '浏览器凸轮：两套行程、三种偏距与两种转向对照',
 'test_browser_cam.BrowserCamParity.test_profiles_include_zero_and_360_with_nondividing_steps': '浏览器凸轮：非整除步长保留 '
                                                                                                '0° 与 360° '
                                                                                                '端点',
 'test_browser_cam.BrowserCamParity.test_sampled_stroke_matches_numpy_interp_and_end_extrapolation': '浏览器凸轮：插值及区间外端点取值与 '
                                                                                                     'NumPy '
                                                                                                     '一致',
 'test_browser_cam.BrowserCamParity.test_zero_stroke_with_offsets_and_both_directions': '浏览器凸轮：零行程的偏置与双向姿态对照',
 'test_browser_solver.BrowserSolverParity.test_all_models_arbitrary_angles_and_cycle_seam': '浏览器连杆：全部模型随机角度与周期边界对照',
 'test_browser_solver.BrowserSolverParity.test_finite_guides_residuals_and_failure_codes': '浏览器连杆：导轨余量、偏离残差与失效码对照',
 'test_browser_solver.BrowserSolverParity.test_independent_primitives_and_guide_frames': '浏览器连杆：几何构造与固定、运动导轨坐标系对照',
 'test_browser_solver.BrowserSolverParity.test_shuffled_dependencies_and_transformed_geometry': '浏览器连杆：乱序构造与整体旋转平移后的姿态对照',
 'test_browser_solver.BrowserSolverParity.test_singular_unreachable_and_invalid_models': '浏览器连杆：奇异、不可达与非法模型报错对照',
 'test_cam.CamTests.test_centered_and_offset_both_directions': '凸轮：对心及左右偏置、双转向的 0.1° 采样验证',
 'test_cam.CamTests.test_hand_positions_and_direction': '凸轮：左右偏置在 90° 的手算位置与转向核对',
 'test_cam.CamTests.test_interpolated_stroke': '凸轮：721 点线性插值行程的几何采样验证',
 'test_cam.CamTests.test_invalid_input_and_endpoint': '凸轮：拒绝非法参数、行程与端点输入',
 'test_cam.CamTests.test_nonperiodic_endpoint_not_wrapped': '凸轮导出：拒绝 360° 端点未归零的行程',
 'test_cam.CamTests.test_sampled_discontinuity_is_not_continuous_proof': '凸轮：跳变行程的采样通过不标为连续证明',
 'test_cam.CamTests.test_zero_stroke_base_circle': '凸轮：零行程基圆半径的 1° 采样核对',
 'test_delivery_budget.DeliveryBudgetTests.test_javascript_syntax_without_execution': '文件格式：检查 JavaScript '
                                                                                      '语法且不执行脚本',
 'test_delivery_budget.DeliveryBudgetTests.test_only_development_directories_are_excluded': '文件清单：忽略开发目录，资源文件仍参与检查',
 'test_delivery_budget.DeliveryBudgetTests.test_single_file_limit_is_exclusive_and_directory_limit_is_inclusive': '体积边界：单文件须小于上限，目录可等于上限',
 'test_delivery_budget.DeliveryBudgetTests.test_suffix_encoding_and_syntax_are_real_checks': '文件格式：校验小写后缀、UTF-8 '
                                                                                             '与真实内容语法',
 'test_delivery_budget.DeliveryBudgetTests.test_zip_limit_is_inclusive_and_members_are_checked': 'ZIP：允许等于上限，核对成员路径与 '
                                                                                                 'JSON 内容',
 'test_expanded_examples.Expanded.test_full_cycle': '扩展机构：三例的 0.1° 采样与 300 帧周期检查',
 'test_expanded_examples.Expanded.test_hoeken_is_approximate_not_exact': 'Hoeken：近似直线段偏差与 160mm 投影行程核对',
 'test_expanded_examples.Expanded.test_klann_reference_pose': 'Klann：零度姿态的四个参考点坐标核对',
 'test_expanded_examples.Expanded.test_scott_russell_exact_line': 'Scott–Russell：0.5° 采样核对竖直轨迹与中点关系',
 'test_linkage.Validation.test_examples': '连杆：参考目录全部模型的 0.1° 采样检查',
 'test_linkage.Validation.test_failures': '连杆：不可达、奇异、缺分支、失接合及缺依赖报错',
 'test_linkage.Validation.test_independent_hand_cases': '连杆：两圆交点与圆线交点的独立手算核对',
 'test_linkage.Validation.test_reflection': '连杆：6216 镜像后的分支与姿态核对',
 'test_linkage.Validation.test_rotation_translation_and_shuffled_plan': '连杆：参考模型坐标变换与乱序构造后的姿态核对',
 'test_package_skill.PackageSkillTests.test_a_conflicting_user_file_stops_restore_before_any_write': '资源恢复：发现已有文件冲突时零写入退出',
 'test_package_skill.PackageSkillTests.test_allowed_files_keep_every_original_byte': '导出：白名单文本与源资源原字节保留',
 'test_package_skill.PackageSkillTests.test_bundle_rejects_unsafe_paths_and_changed_hashes': '资源包：拒绝非法路径与不匹配的 '
                                                                                             'SHA-256',
 'test_package_skill.PackageSkillTests.test_failed_budget_keeps_old_zip_and_does_not_publish_directory': '打包：超限保留原 '
                                                                                                         'ZIP，不留下交付目录',
 'test_package_skill.PackageSkillTests.test_hashed_resources_restore_losslessly_and_idempotently': '资源恢复：无损还原，重复恢复识别未变文件',
 'test_package_skill.PackageSkillTests.test_zip_is_deterministic_and_actual_output_passes_the_gate': '打包：重复导出字节一致，格式与体积检查通过'}


def test_title(identifier: str) -> str:
    module, _, method = identifier.rsplit(".", 2)
    groups = {
        "test_animation": "周期动画与 GIF 时序",
        "test_browser_cam": "浏览器凸轮与 Python 对照",
        "test_browser_solver": "浏览器连杆与 Python 对照",
        "test_cam": "凸轮几何与边界条件",
        "test_delivery_budget": "文件格式与体积边界",
        "test_expanded_examples": "扩展机构几何",
        "test_linkage": "连杆求解与约束",
        "test_package_skill": "无损打包与资源恢复",
    }
    return TEST_TITLES.get(identifier, groups.get(module, module) + " · " + method.removeprefix("test_").replace("_", " "))


class _RecordingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records: dict[str, dict] = {}

    def startTest(self, test):
        super().startTest(test)
        self.records[test.id()] = {"id": test.id(), "title": test_title(test.id()), "status": "running"}

    def addSuccess(self, test):
        super().addSuccess(test)
        self.records[test.id()]["status"] = "passed"

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.records[test.id()].update(status="failed", detail=self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        self.records[test.id()].update(status="error", detail=self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.records[test.id()].update(status="skipped", detail=reason)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.records[test.id()].update(status="expected_failure", detail=self._exc_info_to_string(err, test))

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.records[test.id()]["status"] = "unexpected_success"

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.records[test.id()].update(status="failed", detail=self._exc_info_to_string(err, test))


def _suite_ids(suite) -> list[str]:
    if isinstance(suite, unittest.TestSuite):
        return [identifier for child in suite for identifier in _suite_ids(child)]
    return [suite.id()]


def run_tests(root: Path = ROOT) -> dict:
    root = Path(root).resolve()
    before = test_source_hashes(root)
    expected = expected_test_ids(root)
    scripts = str(root / "scripts")
    sys.path.insert(0, scripts)
    try:
        loader = unittest.TestLoader()
        suite = loader.discover(scripts, pattern="test_*.py")
        if loader.errors:
            raise ValueError("test discovery failed: " + "\n".join(loader.errors))
        found = sorted(_suite_ids(suite))
        if found != expected:
            raise ValueError("actual unittest discovery does not match the complete static test inventory")
        result = unittest.TextTestRunner(stream=sys.stderr, verbosity=2,
                                         resultclass=_RecordingResult).run(suite)
    finally:
        sys.path.remove(scripts)
    if test_source_hashes(root) != before:
        raise ValueError("test source/input files changed during execution; rerun after edits finish")
    rows = [result.records[name] for name in sorted(result.records)]
    passed = sum(row["status"] == "passed" for row in rows)
    return {
        "total": result.testsRun, "passed": passed,
        "successful": result.wasSuccessful() and passed == len(expected) and len(rows) == len(expected),
        "tests": rows, "source_hashes": before, "run_at": now(),
    }


def compress_catalog(raw: bytes) -> tuple[dict, dict]:
    if not 0 < len(raw) < MAX_FILE_BYTES:
        raise ValueError("complete catalog exceeds the uncompressed data budget")
    compressed = gzip.compress(raw, compresslevel=9, mtime=0)
    envelope = {
        "schema_version": 1, "encoding": "gzip-base64", "raw_bytes": len(raw),
        "gzip_bytes": len(compressed), "sha256": sha256(raw),
        "payload": base64.b64encode(compressed).decode("ascii"),
    }
    decoded, statistics = decode_envelope(envelope)
    if decoded != raw:
        raise ValueError("gzip catalog roundtrip did not preserve every original byte")
    return envelope, statistics


def build(out: Path, catalog_path: Path | None = None,
          test_report_path: Path | None = None, save_test_report: Path | None = None,
          root: Path = ROOT, *, save_raw_data: Path | None = None) -> dict:
    root, out = Path(root).resolve(), Path(out).resolve()
    if out.suffix != ".html":
        raise ValueError("review output must use the lowercase .html extension")
    generated = [out]
    for path in (save_test_report, save_raw_data):
        if path is not None:
            path = Path(path).resolve()
            if path.suffix != ".json":
                raise ValueError("saved reports and raw catalog bytes require the lowercase .json extension")
            generated.append(path)
    if len(set(generated)) != len(generated):
        raise ValueError("HTML, test report, and raw data outputs must have distinct paths")
    if catalog_path is not None:
        catalog = read_json(catalog_path)
    else:
        scripts = str(root / "scripts")
        sys.path.insert(0, scripts)
        try:
            from review_data import build_catalog
            catalog = build_catalog(root)
        finally:
            sys.path.remove(scripts)
    validate_catalog(catalog, root)
    report = read_json(test_report_path) if test_report_path is not None else run_tests(root)
    if save_test_report is not None:
        # Preserve the actual failed/skipped report too; it can never pass the
        # validation below or be advertised as a completed review.
        _write_json(save_test_report, report)
    validate_test_report(report, root)

    catalog = copy.deepcopy(catalog)
    for case in catalog["cases"]:
        case.pop("trace", None)
        case["trace_spec"] = copy.deepcopy(TRACE_SPEC)
    catalog["test_report"] = report
    template_raw = (root / TEMPLATE).read_bytes()
    template = template_raw.decode("utf-8", errors="strict")
    if any(template.count(token) != 1 for token in TOKENS):
        raise ValueError("the current template must contain each of the seven replacement tokens exactly once")
    try:
        commit = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"],
                                cwd=root, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        commit = "local-source"
    provenance = {
        "source_commit": commit, "generated_at": now(), "publication": "local-review-not-pushed",
        "template_sha256": sha256(template_raw),
    }
    replacements = {}
    for token, name, field in SCRIPT_ASSETS:
        raw = (root / name).read_bytes()
        errors = validate_content(name, raw)
        if errors:
            raise ValueError(f"inline source is not valid JavaScript ({name}): " + "; ".join(errors))
        replacements[token] = inline_script(raw.decode("utf-8", errors="strict"))
        provenance[field] = sha256(raw)
    catalog["provenance"] = provenance
    raw_catalog = safe_json(catalog).encode("utf-8")
    envelope, _ = compress_catalog(raw_catalog)
    replacements["__REVIEW_DATA__"] = safe_json(envelope)
    html = template
    for token in TOKENS:
        html = html.replace(token, replacements[token], 1)
    raw_html = html.encode("utf-8")
    if len(raw_html) >= MAX_FILE_BYTES:
        raise ValueError("single review HTML must be strictly smaller than 10,000,000 bytes")
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".review-", suffix=".html", dir=out.parent,
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(raw_html)
        verified = verify_html(temporary, root)
        if save_raw_data is not None:
            _write_bytes(save_raw_data, raw_catalog)
            if Path(save_raw_data).read_bytes() != raw_catalog:
                raise ValueError("independent raw JSON output differs from compressed catalog bytes")
        os.replace(temporary, out)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    verified["html"] = str(out)
    if save_raw_data is not None:
        verified["raw_data"] = str(Path(save_raw_data).resolve())
    return verified


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, help="reuse only a catalog whose complete source hashes match")
    parser.add_argument("--test-report", type=Path, help="reuse only the actual report for exactly the current tests/inputs")
    parser.add_argument("--save-test-report", type=Path)
    parser.add_argument("--save-raw-data", type=Path, help="write the exact decompressed JSON bytes for independent comparison")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    try:
        report = build(args.out, args.catalog, args.test_report, args.save_test_report,
                       args.root, save_raw_data=args.save_raw_data)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as error:
        print(json.dumps({"ready": False, "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
