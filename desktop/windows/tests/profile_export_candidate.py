"""Read-only production profiling and an isolated proposed optimization experiment.

The generated patch is review material only. No product source is changed, and
experimental performance is never reported as the shipping binary passing.
"""
import argparse
import copy
import cProfile
import difflib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import pstats
import runpy
import shutil
import sys
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.payload / "app"))
    sys.path.insert(1, str(args.repo))
    from backend.export_service import ExportService
    source = args.payload / "app/backend/export_service.py"
    original = source.read_text(encoding="utf-8")
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    start = original.index("    @classmethod\n    def _append(cls, sheet, values):")
    end = original.index("    @staticmethod\n    def _display_units", start)
    replacement = '''    @classmethod
    def _append(cls, sheet, values):
        prepared = []
        for value in values:
            value = cls._cell_value(value)
            if isinstance(value, str):
                if len(value) > 32767 or re.search(r"[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f]", value):
                    raise ExportError("导出文本包含不受支持的控制字符或长度过长。")
                cell = Cell(sheet, value=value)
                cell.data_type = "s"
                cell.number_format = "@"
                prepared.append(cell)
            else:
                prepared.append(value)
        sheet.append(prepared)

'''
    candidate = (original[:start] + replacement + original[end:]).replace(
        "from openpyxl import Workbook, load_workbook", "from openpyxl import Workbook, load_workbook\nfrom openpyxl.cell.cell import Cell")
    patch = "".join(difflib.unified_diff(original.splitlines(True), candidate.splitlines(True),
                                     fromfile="a/backend/export_service.py", tofile="b/backend/export_service.py"))
    (args.output / "export-candidate-review.patch").write_text(patch, encoding="utf-8")
    report = {"scope": "profile-and-experiment-only", "productSourceModified": False,
              "productSourceSha256": sha, "growthCurve": [], "checks": [],
              "notProductAcceptance": True}
    temporary = Path(tempfile.mkdtemp(prefix="RetailLink-Export-Experiment-"))
    try:
        path = temporary / "candidate.py"
        path.write_text(candidate, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("backend.export_candidate_experiment", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        Experimental = module.ExportService
        from openpyxl import Workbook, load_workbook
        for rows in (500, 1000, 2000, 4000):
            record = {"rows": rows}
            for name, cls in (("production", ExportService), ("experiment", Experimental)):
                book = Workbook()
                sheet = book.active
                tick = time.perf_counter()
                for index in range(rows):
                    cls._append(sheet, ["商品来源", f"SKU-{index:04d}", "完成金额", "合成来源!A2", None, 0, None, "虚构"])
                record[name + "Seconds"] = round(time.perf_counter() - tick, 6)
                book.close()
            report["growthCurve"].append(record)
        book = Workbook()
        profiler = cProfile.Profile()
        profiler.enable()
        for index in range(1000):
            ExportService._append(book.active, ["商品来源", str(index), "指标", "来源!A2", None, 0, None, "虚构"])
        profiler.disable()
        book.close()
        buffer = io.StringIO()
        pstats.Stats(profiler, stream=buffer).sort_stats("cumulative").print_stats(20)
        (args.output / "export-append-profile.txt").write_text(buffer.getvalue(), encoding="utf-8")
        sample = runpy.run_path(str(args.repo / "tests/test_export_service.py"))["sample_result"]()
        product = sample["products"][0]
        sample["products"] = []
        for index in range(100):
            item = copy.deepcopy(product)
            item["id"] = f"SKU-{index:04d}"
            item["sources"] = {f"metric-{number}": f"合成工作簿{number % 8}.xlsx!A{index+2}" for number in range(30)}
            sample["products"].append(item)
        original_file = temporary / "protected-original.xlsx"
        original_file.write_bytes(b"fictional protected original; no real workbook")
        before = hashlib.sha256(original_file.read_bytes()).hexdigest()
        sample["sourceInfo"] = {"path": str(original_file), "sha256": before}
        books = []
        for name, cls in (("production", ExportService), ("experiment", Experimental)):
            target = temporary / name
            target.mkdir()
            service = cls(target / "data", "0.2.26")
            tick = time.perf_counter()
            result = service.create_xlsx(copy.deepcopy(sample), target, "equivalence.xlsx")
            report[name + "100Product30ProvenanceExportSeconds"] = round(time.perf_counter() - tick, 6)
            books.append(load_workbook(result["path"], read_only=False, data_only=False))
        def content(book):
            return {sheet.title: {"rows": sheet.max_row, "cols": sheet.max_column,
                "cells": [[(cell.value, cell.data_type, cell.number_format, str(cell.font), str(cell.fill), str(cell.alignment), str(cell.border)) for cell in row] for row in sheet],
                "tables": [(name, sheet.tables[name].ref) for name in sheet.tables]}
                    for sheet in book}
        report["checks"].append({"name": "all 5 sheets every value/type/number format/font/fill/alignment/border and table range equal", "passed": content(books[0]) == content(books[1])})
        report["equivalenceRows"] = {sheet.title: sheet.max_row for sheet in books[0]}
        for book in books:
            book.close()
        report["checks"].append({"name": "protected input byte hash unchanged", "passed": before == hashlib.sha256(original_file.read_bytes()).hexdigest()})
        for cls in (ExportService, Experimental):
            for value in ("=HYPERLINK(1)", "000001", None, 0):
                book = Workbook()
                cls._append(book.active, [value])
                cell = book.active["A1"]
                report["checks"].append({"name": cls.__module__ + " formula/text/zero/missing " + repr(value), "passed": cell.value == value and (not isinstance(value, str) or cell.data_type == "s")})
                book.close()
        report["checks"].append({"name": "shipping source SHA256 remains unchanged", "passed": hashlib.sha256(source.read_bytes()).hexdigest() == sha})
        report["status"] = "experiment_passed_product_failure_unchanged" if all(c["passed"] for c in report["checks"]) else "experiment_failed"
    except Exception as error:
        import traceback
        report.update(status="experiment_failed", error=str(error), traceback=traceback.format_exc())
    finally:
        shutil.rmtree(temporary)
        report["temporaryRemoved"] = not temporary.exists()
        (args.output / "export-profile-experiment.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "experiment_passed_product_failure_unchanged" else 1


if __name__ == "__main__":
    raise SystemExit(main())
