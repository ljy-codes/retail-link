"""Excel export for the price-monitoring module.

The export is a read-only snapshot built from the local price store. It never
touches the monitored pages and never includes account or session data.
"""
from __future__ import annotations

from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

STATUS_LABEL = {
    "pending": "待采集", "normal": "正常", "sold_out": "补货中",
    "delisted": "已下架", "invalid_url": "链接无效", "login_required": "需登录",
    "captcha": "需验证", "browser_error": "采集失败", "parse_failed": "解析失败",
    "rate_limited": "被限流", "blocked": "需在App查看", "unsupported_channel": "暂不支持",
    "cooling_down": "冷却中", "empty_page": "空页面", "target_not_found": "未找到商品",
}
PRICE_TYPE = {
    "first_item": "首件价", "coupon_after": "券后价", "promotion": "大促价",
    "coupon_before": "券前价", "single_buy": "单买价", "plain": "标价", "store_price": "门店价",
}
PLATFORM = {"main": "拼多多", "mall": "多多买菜"}
FRESHNESS = {"fresh": "最新", "stale": "可能过期", "none": "无价格"}

HEADERS = [
    ("序号", 6), ("商品名称", 30), ("平台", 10), ("地区", 10), ("门店", 14),
    ("商品ID", 18), ("原价(元)", 11), ("到手价(元)", 11),
    ("价格类型", 10), ("最低价(元)", 11), ("最高价(元)", 11), ("状态", 10),
    ("时效", 10), ("上次成功", 19), ("最近尝试", 19), ("失败原因", 28),
    ("分组", 12), ("标签", 18),
]

HEADER_FILL = PatternFill("solid", fgColor="1F6F5C")
HEADER_FONT = Font(color="FFFFFF", bold=True)
THIN = Side(style="thin", color="D9E2E1")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _write_header(sheet, headers):
    for index, (title, width) in enumerate(headers, 1):
        cell = sheet.cell(1, index, title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.row_dimensions[1].height = 28


def _write_row(sheet, row, values):
    for index, value in enumerate(values, 1):
        cell = sheet.cell(row, index, value)
        cell.border = BORDER
        cell.alignment = Alignment(vertical="top", wrap_text=index in (2, 16, 18))
        if index in (7, 8, 10, 11) and isinstance(value, (int, float)):
            cell.number_format = "0.00"


def build_workbook_bytes(store, filters=None, include_history=False):
    filters = dict(filters or {})
    statuses = [item for item in str(filters.get("status") or "").split(",") if item]
    group = filters.get("group")
    products = store.export_products(
        q=str(filters.get("q") or "").strip(),
        platform=str(filters.get("platform") or "").strip(),
        region=str(filters.get("region") or "").strip(),
        statuses=statuses,
        group_id=int(group) if str(group or "") not in ("", "all", "None") else None,
        tag=str(filters.get("tag") or "").strip(),
    )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "价格记录"
    _write_header(sheet, HEADERS)
    for index, product in enumerate(products, 1):
        _write_row(sheet, index + 1, [
            index,
            product.get("title") or "（未解析标题）",
            PLATFORM.get(product.get("platform"), product.get("platform") or ""),
            product.get("region") or "未标注",
            product.get("store_name") or product.get("store_id") or "",
            product.get("goods_id") or "",
            product.get("original_price") if product.get("original_price") is not None else product.get("price"),
            product.get("price"),
            PRICE_TYPE.get(product.get("price_type"), product.get("price_type") or ""),
            product.get("range_min"),
            product.get("range_max"),
            STATUS_LABEL.get(product.get("status"), product.get("status") or ""),
            FRESHNESS.get(product.get("freshness"), product.get("freshness") or ""),
            product.get("last_success_at") or "",
            product.get("last_checked_at") or "",
            product.get("status_reason") or "",
            product.get("group_name") or "未分组",
            "、".join(product.get("tags_list") or []),
        ])
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{max(1, len(products) + 1)}"

    if include_history:
        history = workbook.create_sheet("历史价格")
        history_headers = [
            ("商品名称", 30), ("地区", 10), ("商品ID", 18), ("采集时间", 19),
            ("原价(元)", 11), ("到手价(元)", 11),
            ("价格类型", 10), ("最低价(元)", 11), ("最高价(元)", 11),
            ("补货中", 10), ("来源", 12),
        ]
        _write_header(history, history_headers)
        row = 2
        for product in products:
            for record in store.records(product["id"], limit=200):
                _write_row(history, row, [
                    product.get("title") or "（未解析标题）",
                    product.get("region") or "未标注",
                    product.get("goods_id") or "",
                    record.get("captured_at") or "",
                    record.get("original_price") if record.get("original_price") is not None else record.get("price"),
                    record.get("price"),
                    PRICE_TYPE.get(record.get("price_type"), record.get("price_type") or ""),
                    record.get("range_min"),
                    record.get("range_max"),
                    "是" if record.get("sold_out") else "否",
                    record.get("source") or "",
                ])
                row += 1
        history.auto_filter.ref = f"A1:{get_column_letter(len(history_headers))}{max(1, row - 1)}"

    notes = workbook.create_sheet("导出说明")
    notes.column_dimensions["A"].width = 18
    notes.column_dimensions["B"].width = 92
    rows = [
        ("导出时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("记录数", len(products)),
        ("数据来源", "多多买菜公开分享链接；只读取页面展示价格，不采集账号、密码或登录会话。"),
        ("地区口径", "地区为用户填写标签，实际价格由链接中的门店/自提点决定；同一商品不同地区需分别配置链接。"),
        ("价格口径", "显示页面当前价（标价）；如标记“可能过期”，表示最近一次更新未成功，价格保留上次成功值。"),
        ("到手价口径", "标价 = 商品原价；到手价 = 已减后商品价（不含平台券）；专场优惠 = 标价 − 到手价。"),
        ("主站商品", "拼多多主站商品需要登录，按当前需求不采集账号信息，因此标记为“暂不支持”。"),
        ("导出范围", "按当前筛选条件导出；筛选条件：" + (str(filters) if filters else "全部")),
    ]
    for index, (key, value) in enumerate(rows, 1):
        notes.cell(index, 1, key).font = Font(bold=True)
        notes.cell(index, 2, value).alignment = Alignment(wrap_text=True, vertical="top")

    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def build_price_export(store, filters=None, include_history=False):
    payload = build_workbook_bytes(store, filters, include_history)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return {
        "filename": f"零售通-价格记录-{stamp}.xlsx",
        "contentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "bytes": len(payload),
        "data": payload,
    }
