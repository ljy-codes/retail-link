"""库存领域的 HTTP 业务处理（与 server 路由解耦）。"""
from __future__ import annotations

from datetime import datetime


def _schedule(result, config, *, target_coverage_days, overstock_days, days, arrival_days, arrival_days_map):
    from backend.inventory import build_inventory_schedule
    return build_inventory_schedule(
        result["products"], datetime.fromisoformat(result["asOf"]).date(),
        int(config.get("averageDays", 7) or 7),
        int(config.get("transitDays", 5) or 5),
        target_coverage_days=target_coverage_days,
        overstock_days=overstock_days,
        days=days,
        arrival_days=arrival_days,
        arrival_days_map=arrival_days_map,
    )


def schedule(body, *, history_store):
    snapshot_id = str(body.get("snapshotId") or "")
    if not snapshot_id:
        raise ValueError("请先生成一份看盘结果，再调整库存排期。")
    result = history_store().get(snapshot_id)
    if not result.get("products"):
        raise ValueError("这份分析快照没有商品数据。")
    config = result.get("config") or {}
    return _schedule(
        result, config,
        target_coverage_days=int(body.get("targetCoverageDays") or config.get("targetCoverageDays") or 14),
        overstock_days=int(body.get("overstockDays") or config.get("overstockDays") or 60),
        days=int(body.get("days") or config.get("scheduleDays") or 30),
        arrival_days=int(body.get("arrivalDays") or config.get("arrivalDays") or config.get("transitDays") or 5),
        arrival_days_map=body.get("arrivalDaysByProduct") or config.get("arrivalDaysByProduct") or {},
    )


def export(body, *, history_store):
    from backend.inventory_export import build_inventory_export
    snapshot_id = str(body.get("snapshotId") or "")
    if not snapshot_id:
        raise ValueError("请先生成一份看盘结果，再导出库存排期表。")
    result = history_store().get(snapshot_id)
    if not result.get("inventory"):
        raise ValueError("这份分析快照没有库存排期数据，请导入包含库存、在途和销量的工作簿后重新分析。")
    config = result.get("config") or {}
    if body.get("arrivalDays") or body.get("arrivalDaysByProduct"):
        result["inventory"] = _schedule(
            result, config,
            target_coverage_days=int(config.get("targetCoverageDays", 14) or 14),
            overstock_days=int(config.get("overstockDays", 60) or 60),
            days=int(config.get("scheduleDays", 30) or 30),
            arrival_days=int(body.get("arrivalDays") or config.get("arrivalDays") or config.get("transitDays") or 5),
            arrival_days_map=body.get("arrivalDaysByProduct") or {},
        )
    export = build_inventory_export(result)
    return {"filename": export["filename"], "contentType": export["contentType"],
            "bytes": export["bytes"], "data": export["data"]}
