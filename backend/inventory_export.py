"""Excel export for the inventory monitoring page."""
from __future__ import annotations

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="1F6F5C")
HEADER_FONT = Font(color="FFFFFF", bold=True)
THIN = Side(style="thin", color="D9E2E1")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
RISK_TONE = {
    "会断货": "F8D7DA", "到货前断货": "F8D7DA", "库存偏低": "FFF3CD",
    "在途超期": "FFF3CD", "库存积压": "DDEBF7", "资料不足": "E9ECEF", "正常": "E2F0D9",
}


def _header(sheet, headers):
    for index, (title, width) in enumerate(headers, 1):
        cell = sheet.cell(1, index, title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.row_dimensions[1].height = 28


def _row(sheet, row, values, tone=None):
    for index, value in enumerate(values, 1):
        cell = sheet.cell(row, index, value)
        cell.border = BORDER
        cell.alignment = Alignment(vertical="top", wrap_text=index in (2, 10))
        if tone and index == len(values):
            cell.fill = PatternFill("solid", fgColor=tone)
        if isinstance(value, float):
            cell.number_format = "0.00"


def build_inventory_export(result):
    inventory = result.get("inventory") or {}
    items = inventory.get("items") or []
    workbook = Workbook()

    summary = workbook.active
    summary.title = "库存汇总"
    _header(summary, [("项目", 24), ("数值", 18)])
    summary_rows = [
        ("统计截止日", inventory.get("asOf") or result.get("asOf") or ""),
        ("排期天数", inventory.get("days")),
        ("会断货商品数", inventory["summary"].get("stockout")),
        ("库存偏低商品数", inventory["summary"].get("lowStock")),
        ("库存积压商品数", inventory["summary"].get("overstock")),
        ("在途超期商品数", inventory["summary"].get("transitOverdue")),
        ("缺期初商品数", inventory["summary"].get("missingOpening")),
        ("资料不足商品数", inventory["summary"].get("uncomputable")),
    ]
    for row, (key, value) in enumerate(summary_rows, 2):
        _row(summary, row, [key, value])

    stock = workbook.create_sheet("商品库存")
    stock_headers = [
        ("商品", 28), ("仓库", 16), ("现货小单位", 12), ("在途小单位", 12),
        ("日均销量", 12), ("可售天数", 10), ("平均库存", 12), ("周转率(次)", 11),
        ("周转天数", 10), ("预计断货日", 13), ("建议下单日", 13), ("建议补货量", 12), ("风险", 12),
    ]
    _header(stock, stock_headers)
    for row, item in enumerate(items, 2):
        _row(stock, row, [
            item.get("name"), item.get("warehouse"), item.get("stockSmall"),
            item.get("transitSmall"), item.get("averageSales"), item.get("coverageDays"),
            item.get("averageStock"), item.get("turnoverRate"), item.get("turnoverDays"),
            item.get("stockoutDate") or "—", item.get("suggestedOrderDate") or "—",
            item.get("suggestedQty"), item.get("riskLabel"),
        ], RISK_TONE.get(item.get("riskLabel")))

    calendar = inventory.get("calendar") or []
    schedule = workbook.create_sheet("逐日排期")
    headers = [("商品", 28), ("仓库", 16)] + [(day[5:], 10) for day in calendar]
    _header(schedule, headers)
    for row, item in enumerate(items, 2):
        values = [item.get("name"), item.get("warehouse")] + [
            (point.get("balance") if point.get("balance") is not None else "—")
            for point in item.get("curve") or []
        ]
        _row(schedule, row, values)

    warning = workbook.create_sheet("预警明细")
    _header(warning, [("商品", 28), ("仓库", 16), ("风险", 12), ("可售天数", 10),
                      ("预计断货日", 13), ("下一笔到货", 13), ("在途超期数量", 12)])
    warn_items = [item for item in items if item.get("risk")]
    for row, item in enumerate(warn_items, 2):
        _row(warning, row, [
            item.get("name"), item.get("warehouse"), item.get("riskLabel"),
            item.get("coverageDays"), item.get("stockoutDate") or "—",
            item.get("nextArrival") or "—", item.get("overdueTransitSmall"),
        ], RISK_TONE.get(item.get("riskLabel")))

    notes = workbook.create_sheet("计算口径与假设")
    notes.column_dimensions["A"].width = 10
    notes.column_dimensions["B"].width = 22
    notes.column_dimensions["C"].width = 48
    notes.column_dimensions["D"].width = 10
    notes.column_dimensions["E"].width = 30
    _header(notes, [("编号", 10), ("项目", 22), ("采用值", 48), ("状态", 10), ("影响", 30)])
    for row, item in enumerate(inventory.get("assumptions") or [], 2):
        _row(notes, row, [item.get("id"), item.get("title"), item.get("assumed"),
                          "待确认" if not item.get("confirmed") else "已确认", item.get("impact")])
    _row(notes, len(inventory.get("assumptions") or []) + 2,
         ["说明", "数据来源", "库存、在途、销量、期初均来自导入的工作簿；原件只读。", "", ""])

    stream = BytesIO()
    workbook.save(stream)
    payload = stream.getvalue()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return {
        "filename": f"零售通-库存排期监控-{stamp}.xlsx",
        "contentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "bytes": len(payload),
        "data": payload,
    }
