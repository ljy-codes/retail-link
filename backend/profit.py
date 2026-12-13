"""Single-product profit calculation from imported settlement and aftersales rows.

Inputs are the records already imported through 经营核对:
* settlement summary   -> 商家货款（销售日期/商品ID/数量/商家报价/商品货款总额）
* aftersales summary   -> 售后数/售后货款
Cost comes from the current 看盘 product catalog (小单位到岸价 / 大件到岸价 / 箱规).

Defaults are explicit assumptions and are returned with every calculation.
"""
from __future__ import annotations

from collections import defaultdict
import math

FEE_BASIS = {"received_amount": "实收金额（已到账商家货款）", "sales_amount": "销售额（数量×供价）", "sales_quantity": "销售数量"}
SUPPLIER_SOURCE = {
    "merchant_quote": "商家报价",
    "goods_amount": "商品货款总额 ÷ 数量",
    "received": "已到账商家货款 ÷ 数量",
}
AFTERSALE_BASIS = {"occurrence": "按售后发生日期", "original_sale": "按原销售日期"}

ASSUMPTIONS = [
    {"id": "Q-01", "title": "技术服务费基数", "assumed": "实收金额（已到账商家货款，0.6%+2%）",
     "confirmed": True, "impact": "利润金额"},
    {"id": "Q-02", "title": "供价口径", "assumed": "商家报价",
     "confirmed": True, "impact": "销售额与利润"},
    {"id": "Q-03", "title": "售后货款归期", "assumed": "售后发生当期",
     "confirmed": True, "impact": "利润金额"},
]


def _norm(value):
    return str(value or "").replace(" ", "").replace("（", "(").replace("）", ")").strip().lower()


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).replace(",", "").replace("，", "").replace("¥", "").replace("￥", "").strip()
    if not text or text in {"-", "—", "--"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _metric(record, *needles, exact=False):
    metrics = record.get("metrics") or {}
    for key, payload in metrics.items():
        name = _norm(key)
        if exact and name != _norm(needles[0]):
            continue
        if not exact and any(_norm(needle) in name for needle in needles):
            return _number((payload or {}).get("value"))
    return None


def _quote(record):
    quotes = record.get("quotes") or []
    for item in quotes:
        value = _number(item.get("value"))
        if value is not None:
            return value
    return _metric(record, "商家报价")


def _cost_map(products):
    result = {}
    for product in products or []:
        entry = {
            "name": product.get("name"),
            "internalCode": product.get("code"),
            "basePrice": _number(product.get("basePrice")),
            "basePriceLarge": _number(product.get("basePriceLarge")),
            "pack": _number(product.get("pack")),
        }
        if entry["basePrice"] is None and entry["basePriceLarge"] is not None and entry["pack"]:
            entry["basePrice"] = round(entry["basePriceLarge"] / entry["pack"], 6)
        keys = [product.get("id"), product.get("code"), product.get("name")]
        keys += list((product.get("platformCodes") or {}).values())
        for key in keys:
            if key:
                result[str(key)] = entry
    return result


def _supplier_price(record, quantity):
    merchant = _quote(record)
    goods_amount = _metric(record, "商品货款总额")
    received = _metric(record, "已到账商家货款", "已到账货款")
    if merchant is not None:
        return merchant, "merchant_quote"
    if goods_amount is not None and quantity:
        return goods_amount / quantity, "goods_amount"
    if received is not None and quantity:
        return received / quantity, "received"
    return None, "missing"


def compute_profit(sales_records, aftersales_records, products, period_start, period_end,
                   options=None):
    options = options or {}
    fee_basis = options.get("feeBasis") if options.get("feeBasis") in FEE_BASIS else "received_amount"
    after_basis = options.get("afterSaleBasis") if options.get("afterSaleBasis") in AFTERSALE_BASIS else "occurrence"
    costs = _cost_map(products)

    aftersales = defaultdict(lambda: {"amount": 0.0, "count": 0.0, "matched": 0, "unknownPeriod": 0})
    for record in aftersales_records or []:
        if record.get("layout") != "aftersales_summary":
            continue
        day = record.get("date") or ""
        if after_basis == "occurrence" and day:
            if period_start and day < period_start:
                continue
            if period_end and day > period_end:
                continue
        key = str(record.get("product") or "")
        amount = _metric(record, "售后货款")
        count = _metric(record, "售后数")
        if amount is not None:
            aftersales[key]["amount"] += amount
            aftersales[key]["matched"] += 1
        if count is not None:
            aftersales[key]["count"] += count
        if not record.get("date"):
            aftersales[key]["unknownPeriod"] += 1

    grouped = {}
    for record in sales_records or []:
        if record.get("layout") != "settlement":
            continue
        day = record.get("date") or ""
        if period_start and day and day < period_start:
            continue
        if period_end and day and day > period_end:
            continue
        key = str(record.get("product") or "")
        if not key:
            continue
        quantity = _metric(record, "商品数量", exact=True)
        if quantity is None:
            quantity = _metric(record, "商品数量")
        goods_amount = _metric(record, "商品货款总额")
        received = _metric(record, "已到账商家货款", "已到账货款")
        supplier_price, supplier_source = _supplier_price(record, quantity or 0)
        group = grouped.setdefault(key, {
            "product": key,
            "name": record.get("name") or key,
            "quantity": 0.0,
            "calculatedSales": 0.0,
            "goodsAmount": 0.0,
            "receivedAmount": 0.0,
            "supplierWeighted": 0.0,
            "supplierQuantity": 0.0,
            "lines": 0,
            "supplierSources": set(),
            "dates": [],
        })
        group["lines"] += 1
        if quantity is not None:
            group["quantity"] += quantity
            if supplier_price is not None:
                group["supplierWeighted"] += supplier_price * quantity
                group["supplierQuantity"] += quantity
        if quantity is not None and supplier_price is not None:
            group["calculatedSales"] += quantity * supplier_price
        if goods_amount is not None:
            group["goodsAmount"] += goods_amount
        if received is not None:
            group["receivedAmount"] += received
        group["supplierSources"].add(supplier_source)
        if day:
            group["dates"].append(day)

    lines = []
    for key, group in grouped.items():
        cost = costs.get(key) or {}
        landed = _number(cost.get("basePrice"))
        quantity = group["quantity"]
        supplier_price = (group["supplierWeighted"] / group["supplierQuantity"]
                          if group["supplierQuantity"] else None)
        # Revenue follows the agreed formula: 销售数量 × 商家报价.
        sales_amount = group["calculatedSales"] if group["calculatedSales"] else (group["goodsAmount"] or None)
        source_amount = group["goodsAmount"] or None
        received_amount = group["receivedAmount"] or None
        after = aftersales.get(key)
        after_amount = after["amount"] if after else None
        after_missing = after is None
        flags = []
        if fee_basis == "received_amount":
            fee_base_amount = received_amount if received_amount is not None else sales_amount
            if received_amount is None:
                flags.append("缺实收金额，按销售额计算服务费")
        elif fee_basis == "sales_quantity":
            fee_base_amount = quantity
        else:
            fee_base_amount = sales_amount
        basic_fee = fee_base_amount * 0.006 if fee_base_amount is not None else None
        category_fee = fee_base_amount * 0.02 if fee_base_amount is not None else None
        cost_amount = quantity * landed if landed is not None and quantity else None
        profit = None
        if sales_amount is not None and cost_amount is not None and basic_fee is not None and category_fee is not None:
            profit = sales_amount - cost_amount - (after_amount or 0.0) - basic_fee - category_fee
        margin = (profit / sales_amount) if profit is not None and sales_amount else None
        if landed is None:
            flags.append("缺小单位到岸价")
        if after_missing:
            flags.append("未提供售后数据（按0展示）")
        elif after.get("unknownPeriod"):
            flags.append("售后期间未知")
        if not group["supplierQuantity"]:
            flags.append("缺供价")
        lines.append({
            "product": key,
            "name": cost.get("name") or group["name"],
            "internalCode": cost.get("internalCode"),
            "quantity": round(quantity, 6) if quantity else None,
            "supplierPrice": round(supplier_price, 6) if supplier_price is not None else None,
            "supplierSource": "、".join(SUPPLIER_SOURCE.get(s, s) for s in group["supplierSources"] if s != "missing"),
            "salesAmount": round(sales_amount, 6) if sales_amount is not None else None,
            "sourceAmount": round(source_amount, 6) if source_amount is not None else None,
            "receivedAmount": round(received_amount, 6) if received_amount is not None else None,
            "landedPrice": round(landed, 6) if landed is not None else None,
            "landedPriceLarge": cost.get("basePriceLarge"),
            "pack": cost.get("pack"),
            "costAmount": round(cost_amount, 6) if cost_amount is not None else None,
            "afterSalesAmount": round(after_amount, 6) if after_amount is not None else 0.0,
            "afterSalesMissing": after_missing,
            "afterSalesUnknownPeriod": bool(after and after.get("unknownPeriod")),
            "feeBasis": FEE_BASIS[fee_basis],
            "feeBaseAmount": round(fee_base_amount, 6) if fee_base_amount is not None else None,
            "basicFee": round(basic_fee, 6) if basic_fee is not None else None,
            "categoryFee": round(category_fee, 6) if category_fee is not None else None,
            "profit": round(profit, 6) if profit is not None else None,
            "margin": round(margin, 6) if margin is not None else None,
            "difference": round((source_amount or 0) - (sales_amount or 0), 6) if source_amount is not None else None,
            "flags": flags,
            "dates": sorted(set(group["dates"])),
        })

    lines.sort(key=lambda line: (0 if line["profit"] is None else 1, -(line["profit"] or 0)))
    total = {
        "quantity": sum(line["quantity"] or 0 for line in lines),
        "salesAmount": sum(line["salesAmount"] or 0 for line in lines),
        "costAmount": sum(line["costAmount"] or 0 for line in lines),
        "afterSalesAmount": sum(line["afterSalesAmount"] or 0 for line in lines),
        "basicFee": sum(line["basicFee"] or 0 for line in lines),
        "categoryFee": sum(line["categoryFee"] or 0 for line in lines),
        "profit": sum(line["profit"] or 0 for line in lines) if any(line["profit"] is not None for line in lines) else None,
        "lineCount": len(lines),
        "missingCost": sum(1 for line in lines if line["landedPrice"] is None),
        "missingAfterSales": sum(1 for line in lines if line["afterSalesMissing"]),
    }
    total["margin"] = (total["profit"] / total["salesAmount"]) if total["profit"] is not None and total["salesAmount"] else None
    return {
        "periodStart": period_start,
        "periodEnd": period_end,
        "options": {"feeBasis": fee_basis, "afterSaleBasis": after_basis},
        "assumptions": [dict(item) for item in ASSUMPTIONS],
        "lines": lines,
        "summary": total,
    }
