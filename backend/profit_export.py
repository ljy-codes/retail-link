"""Excel export for the profit page."""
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


def _header(sheet, headers):
    for index, (title, width) in enumerate(headers, 1):
        cell = sheet.cell(1, index, title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"


def _row(sheet, row, values):
    for index, value in enumerate(values, 1):
        cell = sheet.cell(row, index, value)
        cell.border = BORDER
        cell.alignment = Alignment(vertical="top", wrap_text=index in (2, 21))
        if isinstance(value, float):
            cell.number_format = "0.00"


def build_profit_export(run):
    workbook = Workbook()
    summary = workbook.active
    summary.title = "利润汇总"
    _header(summary, [("项目", 24), ("数值", 20)])
    s = run.get("summary") or {}
    rows = [
        ("期间", f"{run.get('periodStart') or '—'} 至 {run.get('periodEnd') or '—'}"),
        ("商品行数", s.get("lineCount")),
        ("销售数量", s.get("quantity")),
        ("销售额", s.get("salesAmount")),
        ("到岸成本", s.get("costAmount")),
        ("售后货款", s.get("afterSalesAmount")),
        ("基础技术服务费", s.get("basicFee")),
        ("类目技术服务费", s.get("categoryFee")),
        ("利润", s.get("profit")),
        ("利润率", s.get("margin")),
    ]
    for row, (key, value) in enumerate(rows, 2):
        _row(summary, row, [key, value])

    detail = workbook.create_sheet("商品利润明细")
    _header(detail, [
        ("商品ID", 18), ("商品名称", 26), ("销售数量", 12), ("供价", 10), ("供价来源", 16),
        ("销售额", 12), ("源表货款", 12), ("已到账货款", 12), ("小单位到岸价", 12),
        ("到岸成本", 12), ("售后货款", 11), ("服务费基数", 12), ("基础服务费", 11),
        ("类目服务费", 11), ("利润", 12), ("利润率", 10), ("差异", 10), ("备注", 26),
    ])
    for row, line in enumerate(run.get("lines") or [], 2):
        _row(detail, row, [
            line.get("product"), line.get("name"), line.get("quantity"), line.get("supplierPrice"),
            line.get("supplierSource"), line.get("salesAmount"), line.get("sourceAmount"),
            line.get("receivedAmount"), line.get("landedPrice"), line.get("costAmount"),
            line.get("afterSalesAmount"), line.get("feeBaseAmount"), line.get("basicFee"),
            line.get("categoryFee"), line.get("profit"), line.get("margin"),
            line.get("difference"), "；".join(line.get("flags") or []),
        ])

    check = workbook.create_sheet("核对差异")
    _header(check, [("商品ID", 18), ("商品名称", 26), ("数量×供价与源货款差异", 20), ("问题", 40)])
    for row, line in enumerate(run.get("lines") or [], 2):
        if line.get("difference") or line.get("flags"):
            _row(check, row, [line.get("product"), line.get("name"), line.get("difference"),
                              "；".join(line.get("flags") or [])])

    notes = workbook.create_sheet("计算口径与假设")
    _header(notes, [("编号", 10), ("项目", 22), ("采用值", 52), ("状态", 10), ("影响", 24)])
    for row, item in enumerate(run.get("assumptions") or [], 2):
        _row(notes, row, [item.get("id"), item.get("title"), item.get("assumed"),
                          "待确认" if not item.get("confirmed") else "已确认", item.get("impact")])
    _row(notes, len(run.get("assumptions") or []) + 2,
         ["说明", "数据来源", "商家货款、售后数据与看盘成本映射；原件只读。缺售后时按0展示并标注。", "", ""])

    stream = BytesIO()
    workbook.save(stream)
    payload = stream.getvalue()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return {
        "filename": f"零售通-利润核算-{stamp}.xlsx",
        "contentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "bytes": len(payload),
        "data": payload,
    }
