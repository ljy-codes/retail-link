"""Inventory turnover, warnings and a rolling reorder schedule.

Everything is derived from the already-parsed analysis result. No new import is
created: the same workbook supplies stock, transit, sales and opening stock.
"""
from __future__ import annotations

from datetime import date, timedelta
import math


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def _arrival(order_date, transit_days):
    return order_date + timedelta(days=max(1, int(transit_days or 5)))


def build_inventory_schedule(products, as_of: date, average_days: int, transit_days: int,
                             target_coverage_days: int = 14, overstock_days: int = 60,
                             days: int = 30, arrival_days=None, arrival_days_map=None):
    days = max(7, min(int(days or 30), 90))
    arrival_days = max(1, min(int(arrival_days or transit_days or 5), 90))
    arrival_days_map = arrival_days_map or {}

    def product_arrival(product):
        keys = [str(product.get("id") or ""), str(product.get("name") or ""),
                f'{product.get("id") or ""}|{product.get("warehouse") or ""}']
        for key in keys:
            if key and key in arrival_days_map:
                try:
                    return max(1, min(int(arrival_days_map[key]), 90))
                except (TypeError, ValueError):
                    pass
        return arrival_days
    target_coverage_days = max(1, int(target_coverage_days or 14))
    overstock_days = max(1, int(overstock_days or 60))
    calendar = [(as_of + timedelta(days=offset)).isoformat() for offset in range(days + 1)]
    items = []
    counts = {"lowStock": 0, "overstock": 0, "stockout": 0, "transitOverdue": 0,
              "missingOpening": 0, "uncomputable": 0}

    for product in products:
        item_arrival_days = product_arrival(product)
        stock = _num(product.get("stockSmall"))
        demand = _num(product.get("averageSales"))
        coverage = (stock / demand) if stock is not None and demand and demand > 0 else None
        arrivals = []
        overdue = []
        for event in product.get("transitEvents") or []:
            quantity = _num(event.get("quantity"))
            if quantity is None or quantity == 0:
                continue
            try:
                order_date = date.fromisoformat(str(event.get("date")))
            except (TypeError, ValueError):
                continue
            expected = _arrival(order_date, item_arrival_days)
            if expected < as_of:
                overdue.append({"orderDate": order_date.isoformat(),
                                "expectedArrival": expected.isoformat(),
                                "quantity": quantity})
            else:
                arrivals.append({"orderDate": order_date.isoformat(),
                                 "expectedArrival": expected.isoformat(),
                                 "quantity": quantity})
        pipeline = sum(item["quantity"] for item in arrivals)
        by_day = {}
        for item in arrivals:
            by_day[item["expectedArrival"]] = by_day.get(item["expectedArrival"], 0.0) + item["quantity"]

        curve = []
        balance = stock
        stockout_date = None
        if stock is not None and demand is not None and demand > 0:
            for offset, day in enumerate(calendar):
                if offset > 0:
                    balance = (balance or 0.0) + by_day.get(day, 0.0) - demand
                curve.append({"date": day, "balance": round(balance, 4),
                              "arrival": round(by_day.get(day, 0.0), 4)})
                if stockout_date is None and balance is not None and balance <= 0:
                    stockout_date = day
        else:
            curve = [{"date": day, "balance": None, "arrival": round(by_day.get(day, 0.0), 4)}
                     for day in calendar]

        risk = []
        if stock is None or demand is None:
            risk.append("missing_data")
            counts["uncomputable"] += 1
        if product.get("openingStockSmall") is None:
            counts["missingOpening"] += 1
        if coverage is not None and coverage < transit_days:
            risk.append("low_stock")
            counts["lowStock"] += 1
        if coverage is not None and coverage > overstock_days:
            risk.append("overstock")
            counts["overstock"] += 1
        if overdue:
            risk.append("transit_overdue")
            counts["transitOverdue"] += 1
        if stockout_date:
            risk.append("stockout")
            counts["stockout"] += 1
        next_arrival = min((item["expectedArrival"] for item in arrivals), default=None)
        if stockout_date and next_arrival and stockout_date < next_arrival:
            risk.append("stockout_before_arrival")

        suggested_qty = None
        suggested_date = None
        if stock is not None and demand is not None and demand > 0:
            needed = target_coverage_days * demand - stock - pipeline
            suggested_qty = max(0.0, math.ceil(needed * 100) / 100)
            if coverage is not None and coverage <= transit_days:
                suggested_date = as_of.isoformat()
            elif coverage is not None:
                suggested_date = (as_of + timedelta(days=max(0, int(coverage - transit_days)))).isoformat()

        items.append({
            "id": product.get("id"),
            "name": product.get("name") or product.get("id"),
            "warehouse": product.get("warehouse") or "",
            "warehouseCount": len(product.get("warehouseStocks") or []),
            "stockSmall": stock,
            "transitSmall": product.get("transitSmall"),
            "pipelineSmall": round(pipeline, 4),
            "overdueTransitSmall": round(sum(item["quantity"] for item in overdue), 4),
            "averageSales": demand,
            "coverageDays": coverage,
            "averageStock": product.get("averageStock"),
            "turnoverRate": product.get("turnoverRate"),
            "turnoverDays": product.get("turnoverDays"),
            "stockoutDate": stockout_date,
            "nextArrival": next_arrival,
            "suggestedOrderDate": suggested_date,
            "suggestedQty": suggested_qty,
            "risk": risk,
            "riskLabel": _risk_label(risk),
            "arrivalDays": item_arrival_days,
            "arrivals": arrivals,
            "overdueArrivals": overdue,
            "curve": curve,
        })

    items.sort(key=lambda item: (
        0 if "stockout" in item["risk"] else 1 if "low_stock" in item["risk"] else 2,
        item["coverageDays"] if item["coverageDays"] is not None else 99999,
    ))
    return {
        "asOf": as_of.isoformat(),
        "days": days,
        "calendar": calendar,
        "averageDays": average_days,
        "transitDays": transit_days,
        "arrivalDays": arrival_days,
        "targetCoverageDays": target_coverage_days,
        "overstockDays": overstock_days,
        "summary": counts,
        "items": items,
        "assumptions": [
            {"id": "A-04", "title": "在途预计到达日", "assumed": f"下单日 + N 天（默认 {arrival_days}；可按品项/工厂排期单独设置）",
             "confirmed": False, "impact": "排期与断货日"},
            {"id": "A-05", "title": "平均库存", "assumed": "(期初 + 期末) ÷ 2",
             "confirmed": False, "impact": "周转率与周转天数"},
            {"id": "A-06", "title": "预警阈值",
             "assumed": f"可售 < {transit_days} 天=低库存；> {overstock_days} 天=积压；目标覆盖 {target_coverage_days} 天",
             "confirmed": False, "impact": "预警和建议补货"},
        ],
    }


def _risk_label(risk):
    order = ["stockout", "stockout_before_arrival", "low_stock", "transit_overdue", "overstock", "missing_data"]
    names = {
        "stockout": "会断货", "stockout_before_arrival": "到货前断货",
        "low_stock": "库存偏低", "transit_overdue": "在途超期",
        "overstock": "库存积压", "missing_data": "资料不足",
    }
    for key in order:
        if key in risk:
            return names[key]
    return "正常"
