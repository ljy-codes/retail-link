"""统一领域模型契约。

跨模块共享同一套实体命名与口径约定；本文件只定义契约与轻量校验，
不改变既有算法。各模块继续用字典传递数据，但字段名与含义以这里为准。
"""
from __future__ import annotations

from typing import Any

# 规范实体与关键字段（不要求全部必填，缺失值保持 None，不臆造 0）。
CONTRACTS: dict[str, dict[str, Any]] = {
    "snapshot": {
        "required": ["id", "asOf", "products"],
        "optional": ["filename", "config", "summary", "inventory", "issues", "trend", "period"],
        "note": "一次分析结果；asOf 为数据截止日；不同快照不得合并计算。",
    },
    "product": {
        "required": ["id", "name"],
        "optional": ["code", "warehouse", "warehouseStocks", "plan", "completed",
                     "stockSmall", "transitSmall", "averageSales", "coverageDays", "basePrice"],
        "note": "商品在快照内的聚合；金额单位元，数量统一换算为小单位。",
    },
    "warehouseStock": {
        "required": ["warehouse"],
        "optional": ["warehouseId", "stockSmall", "transitSmall", "coverageDays"],
        "note": "分仓库存；缺数据保留 None，不拿期末冒充期初。",
    },
    "inventoryItem": {
        "required": ["id"],
        "optional": ["name", "warehouse", "stockSmall", "pipelineSmall", "averageSales",
                     "coverageDays", "risk", "riskLabel", "suggestedOrderDate", "suggestedQty"],
        "note": "库存预警/排期行；可售天数为估算，基于日均销量。",
    },
    "profitLine": {
        "required": ["name"],
        "optional": ["product", "quantity", "supplierPrice", "salesAmount", "receivedAmount",
                     "landedPrice", "costAmount", "afterSalesAmount", "basicFee", "categoryFee",
                     "profit", "margin", "flags"],
        "note": "逐商品利润；缺成本/缺售后保持缺失并标注，不按 0 静默填充。",
    },
    "priceRecord": {
        "required": ["product_id", "captured_at"],
        "optional": ["price", "price_type", "range_min", "range_max", "coupon_desc", "sold_out"],
        "note": "一次比价采集；失败不覆盖上次成功价格。",
    },
}


def normalize_money(value):
    """金额统一为 float 或 None；空串/非法值返回 None，不转 0。"""
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, 2)


def normalize_quantity(value):
    """数量统一为 float 或 None；不允许把缺失当 0。"""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def contract_issues(result) -> list[dict]:
    """检查一次分析结果是否符合快照/商品/库存/利润的最小契约。"""
    issues: list[dict] = []
    if not isinstance(result, dict):
        return [{"entity": "snapshot", "index": None, "missing": ["object"], "reason": "结果不是对象"}]
    for field in CONTRACTS["snapshot"]["required"]:
        if result.get(field) in (None, "") and field != "products":
            issues.append({"entity": "snapshot", "index": None, "missing": [field], "reason": "必填字段缺失"})
    products = result.get("products")
    if not isinstance(products, list):
        issues.append({"entity": "snapshot", "index": None, "missing": ["products"], "reason": "products 必须是数组"})
        products = []
    for index, product in enumerate(products):
        if not isinstance(product, dict):
            issues.append({"entity": "product", "index": index, "missing": ["object"], "reason": "商品不是对象"})
            continue
        missing = [key for key in CONTRACTS["product"]["required"] if product.get(key) in (None, "")]
        if missing:
            issues.append({"entity": "product", "index": index, "missing": missing, "reason": "商品必填字段缺失"})
    inventory = result.get("inventory")
    if isinstance(inventory, dict):
        for index, item in enumerate(inventory.get("items") or []):
            if not isinstance(item, dict) or item.get("id") in (None, ""):
                issues.append({"entity": "inventoryItem", "index": index, "missing": ["id"], "reason": "库存行缺少商品标识"})
    return issues
