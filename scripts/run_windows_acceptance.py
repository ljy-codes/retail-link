#!/usr/bin/env python3
"""Run the shared gates for a fresh Windows rewrite, never an old installer.

This gate does not install, upgrade, uninstall or claim native Windows success.
It deliberately has an explicit test inventory rather than a historical count.
Run with Python containing requirements.txt and Node.js on PATH.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

# Each entry exercises the current shared code with disposable synthetic data.
# History and ZIP export/import here concern records made by this version.
MODULES = (
    "test_daily", "test_daily_export", "test_daily_import", "test_data_health",
    "test_data_health_http", "test_dataset_http", "test_dataset_migration",
    "test_dataset_service", "test_desktop_host", "test_domain_model",
    "test_export_service", "test_inventory", "test_migration_service",
    "test_per_product_assessment", "test_per_product_http", "test_price_module",
    "test_price_reader", "test_price_scheduler", "test_price_regions",
    "test_price_store_resolve", "test_product_auto_store", "test_profit",
    "test_resource_boundaries", "test_shared_payload", "test_source_protection",
    "test_task_log", "test_v02_http", "test_v02_identity", "test_v02_integrity",
    "test_v02_operations", "test_v02_publish", "test_v02_writeback",
    "test_windows_rewrite_contract",
)

EXCLUDED_MODULES = {
    "test_windows_handoff_materials": "2026-12-05固定提交的历史起步材料校验；当前版本由两端实际载荷摘要和安装清单验证，不能套用历史源摘要",
    "test_desktop_package": "Mac .app 打包与原生运行时专项；不属于 Windows 共享门禁",
    "test_macos_icon_source": "Mac 图标生成/Info.plist 专项；新 A02 资产由本门禁单独校验",
    "test_v02_desktop": "Mac Swift 生命周期实现专项；不是 Windows 实机结果",
    "test_windows_package": "旧 Windows 包实现绑定测试（含单帧红图标）；新壳须另建实机专项",
    "test_platform_lifecycle": "旧 Windows 壳/卸载 AST 绑定及旧升级规则；不沿用为新装验收",
}

# Exact IDs: do not discard an entire module to avoid one old compatibility case.
EXCLUDED_CASES = {
    "test_data_health.DataHealthTests.test_old_snapshot_without_sources_remains_json_safe": "旧快照格式兼容不在新装范围",
    "test_daily_export.DailyExportTests.test_old_database_without_catalog_is_still_migratable": "旧数据库兼容不在新装范围",
    "test_per_product_assessment.AssessmentExcelTests.test_legacy_snapshot_export_preserves_old_value_and_identifies_old_scope": "旧考核快照格式兼容不在新装范围",
    "test_per_product_http.ProductTargetHttpTests.test_old_snapshot_is_unchanged_and_reanalysis_creates_new_product_scope": "旧考核快照升级不在新装范围",
    "test_v02_identity.IdentityTests.test_legacy_database_upgrade_keeps_ids_values_and_revisions": "旧数据库升级不在新装范围",
    "test_price_module.ApiTests.test_legacy_unsupported_status_is_reset": "旧状态迁移不在新装范围",
    "test_resource_boundaries.ResourceBoundaryTests.test_mac_bundle_and_browser_export_contracts_are_preserved": "Mac bundle 路径专项；保留同模块的 Windows 路径边界测试",
    "test_shared_payload.SharedPayloadTests.test_trusted_macos_system_alias_does_not_block_temp_workspace": "Mac 系统路径别名专项",
    "test_shared_payload.SharedPayloadTests.test_builds_reject_linked_build_parent_before_creating_output": "旧平台构建入口绑定；共享链接/越界防护仍单独执行",
    "test_shared_payload.SharedPayloadTests.test_nested_mac_checkout_publishes_to_the_user_project_directory": "Mac 嵌套项目交付路径专项",
    "test_shared_payload.SharedPayloadTests.test_windows_cleanup_keeps_macos_and_unknown_build_siblings": "旧 Windows build_windows.py 绑定；新构建壳另验",
    "test_shared_payload.SharedPayloadTests.test_windows_zip_rejects_oversize_before_touching_existing_archive": "旧 Windows ZIP 入口绑定；共享归档大小校验仍执行",
    "test_shared_payload.SharedPayloadTests.test_windows_zip_rejects_business_data_without_packaging": "旧 Windows ZIP 入口绑定；共享私有数据拒绝测试仍执行",
    "test_shared_payload.SharedPayloadTests.test_macos_cleanup_can_remove_its_own_dmg_link_without_following_it": "Mac DMG 清理专项",
    "test_shared_payload.SharedPayloadTests.test_build_entries_copy_identical_shared_sources_without_building": "旧 Mac/Windows 平台构建入口绑定；共享字节/manifest 校验仍执行",
    "test_shared_payload.SharedPayloadTests.test_macos_and_windows_build_directories_do_not_overlap": "旧平台构建目录绑定；新 Windows 起步材料不含 Mac 实现",
}

JS_MODULES = (
    "tests/test_appearance.cjs", "tests/test_daily_import_ui.cjs",
    "tests/test_per_product_ui.cjs", "tests/test_workbench_charts.cjs",
    "tests/test_workspace_modules.cjs", "tests/test_price_selection.cjs",
)

NATIVE_PENDING = (
    {"id": "W-01", "requirement": "Windows 10/11 x64 全新安装、中文空格路径、目录身份校验、未知文件保护"},
    {"id": "W-02", "requirement": "WebView2 缺失引导、单实例与再次启动聚焦"},
    {"id": "W-03", "requirement": "ready PID/版本/精确 origin、原生消息来源和下载来源的负向测试"},
    {"id": "W-04", "requirement": "关闭 stdin 后退出、超时回收进程树、重试和渲染器异常恢复"},
    {"id": "W-05", "requirement": "普通/彻底卸载只清理获准目标，原件/导出/备份/未知文件保留"},
    {"id": "W-06", "requirement": "安装器、窗口、任务栏、快捷方式 A02 七帧图标实际显示"},
    {"id": "W-07", "requirement": "深浅主题、100%/125%/150% DPI、黄金截图/布局/状态验收"},
    {"id": "W-08", "requirement": "8 份工作簿、1000 行表格、各页导出、实测性能记录"},
    {"id": "W-09", "requirement": "比价实际页读取、429、失败不覆盖、按 Mac 取消反馈/停止口径验收"},
)


def flatten(suite):
    for entry in suite:
        if isinstance(entry, unittest.TestSuite):
            yield from flatten(entry)
        else:
            yield entry


def collect_suite():
    available = {path.stem for path in (ROOT / "tests").glob("test_*.py")}
    unclassified = sorted(available - set(MODULES) - set(EXCLUDED_MODULES))
    if unclassified:
        raise ValueError("新增测试模块必须先归类，不能静默漏测：" + ", ".join(unclassified))
    loader = unittest.TestLoader()
    included, excluded, seen = [], [], set()
    for name in MODULES:
        for test in flatten(loader.loadTestsFromName(name)):
            case_id = test.id()
            seen.add(case_id)
            if case_id in EXCLUDED_CASES:
                excluded.append({"id": case_id, "reason": EXCLUDED_CASES[case_id]})
            else:
                included.append(test)
    if loader.errors:
        raise RuntimeError("用例导入失败；检查 requirements.txt 和源码完整性：\n" + "\n".join(loader.errors))
    # A renamed/deleted exception must be deliberately reviewed, not silently lost.
    stale = sorted(set(EXCLUDED_CASES) - seen)
    if stale:
        raise ValueError("排除清单包含不存在的用例，请审核：" + ", ".join(stale))
    return unittest.TestSuite(included), excluded


class AcceptanceResult(unittest.TextTestResult):
    """Count tests (not subtest assertions), so totals always reconcile."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = []
        self.current = None

    def startTest(self, test):
        super().startTest(test)
        self.current = {"id": test.id(), "status": "running"}
        self.records.append(self.current)

    def mark(self, status, detail=None):
        # Multiple failing subtests are one failed parent test in testsRun.
        if self.current is not None:
            if self.current["status"] not in {"failed", "error"}:
                self.current["status"] = status
            if detail:
                self.current.setdefault("details", []).append(detail)

    def addSuccess(self, test):
        super().addSuccess(test)
        self.mark("passed")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.mark("skipped", reason)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.mark("failed", self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        self.mark("error", self._exc_info_to_string(err, test))

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.mark("failed" if issubclass(err[0], test.failureException) else "error",
                      self._exc_info_to_string(err, test))

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.mark("expected_failure", self._exc_info_to_string(err, test))

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.mark("unexpected_success")


def run_python(suite, verbose):
    result = unittest.TextTestRunner(verbosity=2 if verbose else 1, resultclass=AcceptanceResult).run(suite)
    counts = Counter(entry["status"] for entry in result.records)
    return {
        "status": "passed" if result.wasSuccessful() and not result.expectedFailures else "failed",
        "run": result.testsRun,
        "passed": counts["passed"], "skipped": counts["skipped"],
        "failed": counts["failed"], "errors": counts["error"],
        "expectedFailures": counts["expected_failure"],
        "unexpectedSuccesses": counts["unexpected_success"],
        "tests": result.records,
    }


def run_javascript():
    node = shutil.which("node")
    if not node:
        return {"status": "blocked", "reason": "Node.js 不在 PATH；JS 检查未执行，不计作通过"}
    unclassified = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "tests").glob("test_*.cjs")
                          if path.relative_to(ROOT).as_posix() not in JS_MODULES)
    if unclassified:
        return {"status": "blocked", "reason": "新增 JS 测试必须先归类，不能静默漏测", "unclassified": unclassified}
    scripts = sorted((ROOT / "web").glob("*.js"))
    syntax, modules = [], []
    for path in scripts:
        completed = subprocess.run([node, "--check", str(path)], cwd=ROOT,
                                   capture_output=True, text=True, timeout=30)
        syntax.append({"file": path.relative_to(ROOT).as_posix(), "status": "passed" if completed.returncode == 0 else "failed",
                       "output": completed.stdout + completed.stderr})
    for relative in JS_MODULES:
        environment = dict(os.environ, RETAIL_LINK_NEW_INSTALL_ONLY="1")
        completed = subprocess.run([node, relative], cwd=ROOT, env=environment,
                                   capture_output=True, text=True, timeout=60)
        output = completed.stdout + completed.stderr
        passed = len(re.findall(r"^PASS ", output, re.MULTILINE))
        excluded = re.findall(r"^SKIP (.*)$", output, re.MULTILINE)
        modules.append({"file": relative, "status": "passed" if completed.returncode == 0 else "failed",
                        "passed": passed, "excludedCompatibilityCases": excluded,
                        "output": output})
    return {
        "status": "passed" if all(row["status"] == "passed" for row in [*syntax, *modules]) else "failed",
        "syntax": {"run": len(syntax), "passed": sum(r["status"] == "passed" for r in syntax), "files": syntax},
        "modules": {"run": len(modules), "passed": sum(r["status"] == "passed" for r in modules),
                    "assertionCasesPassed": sum(r["passed"] for r in modules), "files": modules},
    }


def atomic_report(path, data):
    path = path.expanduser().absolute()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Prevent accidental writes through symlinks in a report target.
    for part in (path, *path.parents):
        trusted = {"/tmp": "/private/tmp", "/var": "/private/var"}.get(str(part))
        if part.is_symlink() and not (trusted and part.lstat().st_uid == 0 and part.resolve() == Path(trusted)):
            raise ValueError("报告目标不能包含符号链接")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    temporary.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="只列出适用用例、排除原因和 Windows 待验项，不执行")
    parser.add_argument("--shared", action="store_true", help="执行共享门禁（默认）；不表示 Windows 实机验收")
    parser.add_argument("--report", type=Path, help="写入 JSON 报告；推荐放在临时目录或测试空间")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True
    os.chdir(ROOT)
    started = time.monotonic()
    suite, excluded = collect_suite()
    inventory = [test.id() for test in flatten(suite)]
    report = {
        "schemaVersion": 1,
        "scope": "fresh-windows-shared-gates",
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "nativeWindowsStatus": "pending",
        "nativeWindowsNote": "本脚本不运行 Windows 原生安装器/宿主；即使共享门禁通过，Windows 实机仍待验收。",
        "selectedPythonTests": inventory,
        "excludedPythonCases": excluded,
        "excludedModules": EXCLUDED_MODULES,
        "nativeWindowsPending": [{**entry, "status": "pending"} for entry in NATIVE_PENDING],
    }
    if args.list:
        report["status"] = "listed_not_executed"
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        report["python"] = run_python(suite, args.verbose)
        report["javascript"] = run_javascript()
        report["status"] = "shared_passed_native_pending" if all(report[k]["status"] == "passed" for k in ("python", "javascript")) else "shared_failed_or_blocked"
        report["elapsedSeconds"] = round(time.monotonic() - started, 3)
        print(json.dumps({key: value for key, value in report.items() if key in ("status", "scope", "elapsedSeconds", "nativeWindowsStatus")}, ensure_ascii=False))
        python = report["python"]
        print(f"Python: 总数 {python['run']}，通过 {python['passed']}，跳过 {python['skipped']}，失败 {python['failed']}，错误 {python['errors']}")
        print("Windows 实机：待执行；共享门禁结果不能替代原生验收。")
    if args.report:
        atomic_report(args.report, report)
        print("JSON 报告：" + str(args.report))
    return 0 if args.list or report["status"] == "shared_passed_native_pending" else 1


if __name__ == "__main__":
    raise SystemExit(main())
