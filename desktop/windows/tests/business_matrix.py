"""Exercise the packaged backend with 8 fictional workbooks and 1000 products.

No installer, GUI, registry or default user Data is used. Run with the packaged
Python runtime via runpy, passing --payload and a new --output directory.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import openpyxl


def digest(path):
    if path.stat().st_size > 314572800:
        raise ValueError("Oversize input")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--omit-analysis-export", action="store_true",
                        help="Continue independent scenarios after the separately preserved 1000-row export timeout; never count omitted export as passed")
    parser.add_argument("--experimental-export-module", type=Path)
    args = parser.parse_args()
    output = args.output.absolute()
    output.mkdir(parents=True, exist_ok=True)
    if (output / "business-matrix.json").exists():
        raise ValueError("Use a fresh evidence directory; previous failures must remain")
    root = Path(tempfile.mkdtemp(prefix="RetailLink-Business-Supp-"))
    report = {"schemaVersion": 1, "scope": "packaged-backend-http-8-workbooks-1000-products",
              "environment": {"platform": platform.platform(), "python": sys.version,
                              "executable": sys.executable, "openpyxl": openpyxl.__version__, "session": "SSH/session0"},
              "fixtureRoot": str(root), "checks": [], "timingsSeconds": {},
              "notCovered": ["Native GUI table scrolling", "Human field mapping", "Actual browser price capture",
                             "Native save dialog", "Windows 10", "DPI/visual golden matrix", "Full F01-F17 GUI workflows"]}
    report["payloadSourceHashes"] = {name: digest(args.payload / "app" / name)
                                     for name in ("backend/task_log.py", "backend/export_service.py", "backend/profit_store.py", "backend/dataset_service.py", "web/dataset.js", "server.py")}
    if args.omit_analysis_export:
        report["knownFailedScenario"] = "Full 1000-product analysis export exceeded 180s in matrix-run1; both analysis export cases omitted here, not passed"
        report["notCovered"].append("Full/filtered analysis export (known timeout, see first run)")
    if args.experimental_export_module:
        report.update(experimentOnly=True, shippingProductAcceptance=False)
    processes = []
    streams = []
    started = time.monotonic()

    def save():
        (output / "business-matrix.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def check(name, condition, actual=None):
        row = {"name": name, "status": "passed" if condition else "failed"}
        if actual is not None:
            row["actual"] = actual
        report["checks"].append(row)
        save()
        if not condition:
            raise AssertionError(name + ": " + repr(actual))

    def launch(name):
        folder = root / name
        for child in ("data", "inputs", "exports"):
            (folder / child).mkdir(parents=True)
        ready = folder / "ready.json"
        log = (output / (name + "-backend.log")).open("wb")
        streams.append(log)
        command = [str(args.payload / "runtime/python.exe"), "-B", str(args.payload / "app/server.py"),
                   "--desktop", "--parent-stdin", "--port", "0", "--data-dir", str(folder / "data"),
                   "--original-dir", str(folder / "inputs"), "--export-dir", str(folder / "exports"),
                   "--ready-file", str(ready)]
        if args.experimental_export_module:
            launcher = folder / "experimental-launcher.py"
            content = "import sys,runpy,importlib.util\n"
            content += "sys.path.insert(0," + repr(str(args.payload / "app")) + ")\n"
            content += "spec=importlib.util.spec_from_file_location('backend.export_service'," + repr(str(args.experimental_export_module)) + ")\n"
            content += "m=importlib.util.module_from_spec(spec);sys.modules['backend.export_service']=m;spec.loader.exec_module(m)\n"
            content += "sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')\n"
            launcher.write_text(content, encoding="utf-8")
            command = [command[0], "-B", str(launcher), *command[2:]]
        env = dict(os.environ, PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, env=env)
        processes.append(process)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("Packaged backend exited: " + str(process.returncode))
            if ready.is_file():
                node = json.loads(ready.read_text(encoding="utf-8"))
                check(name + " ready PID and fixed version", node.get("pid") == process.pid and node.get("version") == "0.2.28", node)
                return folder, node["url"].rstrip("/")
            time.sleep(.1)
        raise TimeoutError("Packaged backend ready timeout")

    def request(url, route, body=None, expected=200, method=None):
        request = Request(url + route, data=None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode(),
                          headers={} if body is None else {"Content-Type": "application/json"}, method=method)
        try:
            response = urlopen(request, timeout=180)
        except HTTPError as error:
            response = error
        with response:
            content = response.read()
            node = json.loads(content) if "json" in response.headers.get("Content-Type", "") else content
            if response.status != expected:
                raise AssertionError(f"{route}: expected {expected}, got {response.status}: {str(node)[:1200]}")
            return node

    def workbook(path, title, headers, rows):
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = title
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
        book.save(path)
        book.close()

    try:
        folder, url = launch("primary")
        check("packaged backend health", request(url, "/api/health")["desktop"] is True)
        products = [f"SKU-{index:04d}" for index in range(1000)]
        files = []
        mapping = {}
        specs = [
            ("plans", "summary", ["商品", "名称", "计划金额"], {"product": "A", "name": "B", "plan": "C"}, "small"),
            ("master", "products", ["商品", "名称", "箱规", "单价"], {"product": "A", "name": "B", "pack": "C", "basePrice": "D"}, "small"),
            ("north", "inventory", ["商品", "仓库", "箱规", "库存", "单价"], {"product": "A", "warehouse": "B", "pack": "C", "stockSmall": "D", "basePrice": "E"}, "small"),
            ("south", "inventory", ["商品", "仓库", "箱规", "库存", "单价"], {"product": "A", "warehouse": "B", "pack": "C", "stockSmall": "D", "basePrice": "E"}, "small"),
            ("sales", "sales", ["商品", "仓库", "日期", "数量", "单价", "供价"], {"product": "A", "warehouse": "B", "date": "C", "quantity": "D", "basePrice": "E", "supplyPrice": "F"}, "small"),
            ("orders", "orders", ["商品", "仓库", "日期", "数量", "单价", "供价"], {"product": "A", "warehouse": "B", "date": "C", "quantity": "D", "basePrice": "E", "supplyPrice": "F"}, "large"),
            ("transit", "transit", ["商品", "仓库", "日期", "数量", "单价", "供价"], {"product": "A", "warehouse": "B", "date": "C", "quantity": "D", "basePrice": "E", "supplyPrice": "F"}, "large"),
            ("outbound", "outbound", ["商品", "仓库", "日期", "数量", "单价", "供价"], {"product": "A", "warehouse": "B", "date": "C", "quantity": "D", "basePrice": "E", "supplyPrice": "F"}, "small"),
        ]
        for title, role, headers, columns, unit in specs:
            if role == "summary":
                rows = [[pid, "虚构商品" + pid, 1000] for pid in products]
            elif role == "products":
                rows = [[pid, "虚构商品" + pid, 6, 10] for pid in products]
            elif role == "inventory":
                rows = [[pid, "合成北仓" if title == "north" else "合成南仓", 6, 12 if title == "north" else 18, 10] for pid in products]
            else:
                rows = [[pid, "合成北仓", "2026-11-19", {"sales": 4, "orders": 5, "transit": 2, "outbound": 5}[role], 60 if unit == "large" else 10, 48 if unit == "large" else 8] for pid in products]
            path = folder / "inputs" / ("虚构-" + title + ".xlsx")
            workbook(path, title, headers, rows)
            files.append(path)
            mapping[title] = {"role": role, "columns": columns, "unit": unit, "snapshotDate": "2026-11-20" if role == "inventory" else ""}
        hashes = {path.name: digest(path) for path in files}
        report["fixture"] = {"workbooks": 8, "dataRowsPerWorkbook": 1000, "productCount": 1000, "sourceHashes": hashes}
        check("eight independent 1000-row workbooks created", len(files) == 8 and all(path.is_file() for path in files))
        tick = time.monotonic()
        opened = [request(url, "/api/open", {"path": str(path)})["workbookId"] for path in files]
        stage = request(url, "/api/import/stage", {"workbookIds": opened})
        selections = [dict(mapping[item["sheet"]], sourceId=item["sourceId"], headerRow=1) for item in stage["sheets"]]
        config = dict(stage["config"], asOf="2026-11-20", period="2026-11", averageDays=1, inventoryComparable=True)
        preview = request(url, "/api/import/preview", {"sessionId": stage["sessionId"], "selections": selections, "config": config})
        check("all 8 input sheets reviewed and accepted", preview.get("canContinue") is True and preview.get("selectedCount") == 8, {key: preview.get(key) for key in ("canContinue", "selectedCount", "excludedCount", "issues")})
        request(url, "/api/import/confirm", {"token": preview["token"], "confirmed": False}, expected=400)
        check("unconfirmed import rejected", request(url, "/api/history")["total"] == 0)
        inspection = request(url, "/api/import/confirm", {"token": preview["token"], "confirmed": True, "templateName": "合成8表1000商品"})["inspection"]
        snapshot = request(url, "/api/analyze", {"workbookId": inspection["workbookId"], "config": inspection["config"]})
        report["timingsSeconds"]["open8_review_confirm_analyze"] = round(time.monotonic() - tick, 3)
        check("analysis has exactly 1000 unique products", len(snapshot["products"]) == 1000 and len({item["id"] for item in snapshot["products"]}) == 1000)
        check("every product has independent correct business totals", all(item["stockSmall"] == 30 and item["outboundQuantity"] == 5 and item["completed"] == 300 and item["transitSmall"] == 12 for item in snapshot["products"]), snapshot["products"][0])
        check("8 original hashes preserved by analysis", hashes == {path.name: digest(path) for path in files})
        sid = snapshot["id"]
        check("history snapshot preserves all source provenance", len(snapshot["importManifest"]["inputFiles"]) == 8 and request(url, "/api/history")["total"] == 1)
        stored_before = digest(folder / "data/history" / (sid + ".json"))
        for name, selected in (() if args.omit_analysis_export else (("full", None), ("filtered", products[:10]))):
            body = {"snapshotId": sid, "targetDir": str(folder / "exports"), "filename": name + ".xlsx"}
            if selected is not None:
                body["productIds"] = selected
            export_preview = request(url, "/api/export/preview", body)
            exported = request(url, "/api/export/xlsx", {"token": export_preview["token"]})
            payload = request(url, "/api/export/download/" + exported["operationId"])
            book = openpyxl.load_workbook(io.BytesIO(payload), read_only=True, data_only=True)
            count = book["商品明细"].max_row - 1
            check(name + " export reopens with expected row count and digest", count == (1000 if selected is None else 10) and hashlib.sha256(payload).hexdigest() == exported["sha256"], {"rows": count, "sheets": book.sheetnames})
            book.close()
        check("filtered export never mutates full history", digest(folder / "data/history" / (sid + ".json")) == stored_before)
        schedule = request(url, "/api/inventory/schedule", {"snapshotId": sid, "days": 14, "arrivalDays": 4})
        check("inventory schedule covers 1000 products", len(schedule["items"]) == 1000, len(schedule["items"]))
        exported = request(url, "/api/inventory/export", {"snapshotId": sid, "arrivalDays": 4})
        book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(exported["dataBase64"])), read_only=True)
        check("inventory export reopens with 5 expected sheets", book.sheetnames == ["库存汇总", "商品库存", "逐日排期", "预警明细", "计算口径与假设"], book.sheetnames)
        book.close()
        for day, price, qty in (("2026-11-19", 0, None), ("2026-11-20", 12.5, 0)):
            request(url, "/api/daily", {"record": {"date": day, "product": "000001", "name": "虚构日记录", "shop": "合成仓", "price": price, "salesQuantity": qty}})
        daily = request(url, "/api/daily")
        check("daily dates and zero/missing values remain distinct", daily["total"] == 2 and any(item["price"] == 0 and item["salesQuantity"] is None for item in daily["items"]) and any(item["salesQuantity"] == 0 for item in daily["items"]))
        exported = request(url, "/api/daily/export?format=xlsx")
        book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(exported["dataBase64"])), read_only=True)
        check("daily export reopens with text identity", book["每日记录"]["B2"].value == "000001" and book["每日记录"].max_row == 3)
        book.close()
        prefs = {"version": 1, "profiles": [], "appearance": {"mode": "dark", "palette": "focus", "glass": False}}
        request(url, "/api/preferences", {"preferences": prefs})
        check("preferences persist through API", request(url, "/api/preferences")["preferences"]["appearance"]["mode"] == "dark")
        bundle = folder / "exports" / "当前版白名单.zip"
        request(url, "/api/data/bundle", {"path": str(bundle)})
        with zipfile.ZipFile(bundle) as archive:
            names = archive.namelist()
            check("same-version bundle contains history daily preferences without source workbooks", any(name.startswith("history/") for name in names) and "daily.sqlite3" in names and "preferences.json" in names and not any(name.endswith(".xlsx") for name in names), names)
        imported_folder, imported_url = launch("imported")
        migration = request(imported_url, "/api/data/preview", {"path": str(bundle)})
        request(imported_url, "/api/data/import", {"path": str(bundle), "token": migration["token"]})
        check("same-version bundle imports history and daily into fresh isolated backend", request(imported_url, "/api/history")["total"] == 1 and request(imported_url, "/api/daily")["total"] == 2)
        events = [json.loads(line) for line in (folder / "data/logs/tasks.jsonl").read_text(encoding="utf-8").splitlines()]
        task_ids = {item["taskId"] for item in events if item.get("event") == "start"}
        check("all started task IDs are unique", len(task_ids) == sum(item.get("event") == "start" for item in events))
        check("structured tasks have matching start and finish IDs", task_ids and all(any(item.get("taskId") == tid and item.get("event") == "finish" for item in events) for tid in task_ids), {"events": len(events), "taskIds": len(task_ids)})
        check("all source workbooks retain original hashes after full HTTP matrix", hashes == {path.name: digest(path) for path in files})
        report["status"] = "experiment_only_passed_product_unchanged" if args.experimental_export_module else "independent_backend_checks_passed_known_export_failure" if args.omit_analysis_export else "passed_backend_gui_pending"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = str(error)
        report["errors"] = 1
        report["traceback"] = traceback.format_exc()
    finally:
        for process in processes:
            if process.stdin:
                process.stdin.close()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        report["cleanup"] = {"ownedBackendProcessesStopped": all(p.poll() is not None for p in processes)}
        for stream in streams:
            stream.close()
        shutil.rmtree(root)
        report["cleanup"]["fixtureRemoved"] = not root.exists()
        report["elapsedSeconds"] = round(time.monotonic() - started, 3)
        report["passed"] = sum(item["status"] == "passed" for item in report["checks"])
        report["failed"] = sum(item["status"] == "failed" for item in report["checks"])
        save()
    print(json.dumps({key: report[key] for key in ("status", "passed", "failed", "elapsedSeconds", "cleanup")}, ensure_ascii=False))
    return 0 if report["status"] in {"passed_backend_gui_pending", "independent_backend_checks_passed_known_export_failure", "experiment_only_passed_product_unchanged"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
