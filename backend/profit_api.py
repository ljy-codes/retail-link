"""利润领域的 HTTP 业务处理（与 server 路由解耦，便于按领域维护与测试）。"""
from __future__ import annotations


def compute(body, *, history_store, operations_store, profit_store):
    from backend.profit import compute_profit
    start = str(body.get("periodStart") or "")
    end = str(body.get("periodEnd") or "")
    if not start or not end:
        raise ValueError("请填写利润核算的起止日期。")
    snapshot_id = str(body.get("snapshotId") or "")
    if not snapshot_id:
        latest = history_store().list(limit=1).get("items") or []
        if not latest:
            raise ValueError("请先导入并生成一份看盘结果，利润需要用到商品到岸价和箱规。")
        snapshot_id = latest[0]["id"]
    analysis = history_store().get(snapshot_id)
    records = operations_store().list(limit=100000, start=start, end=end)["items"]
    sales = [item for item in records if item.get("layout") == "settlement"]
    aftersales = [item for item in records if item.get("layout") == "aftersales_summary"]
    if not sales:
        raise ValueError("没有找到商家货款数据。请先在「经营核对 → 导入」导入商家货款工作簿。")
    computed = compute_profit(sales, aftersales, analysis.get("products") or [], start, end, body.get("options") or {})
    return profit_store().save(computed, {"snapshotId": snapshot_id,
        "salesRecords": len(sales), "afterSalesRecords": len(aftersales)})


def export(body, *, profit_store):
    from backend.profit_export import build_profit_export
    run = profit_store().get(str(body.get("runId") or ""))
    if not run:
        raise ValueError("利润核算记录不存在，请先计算。")
    export = build_profit_export(run)
    return {"filename": export["filename"], "contentType": export["contentType"],
            "bytes": export["bytes"], "data": export["data"]}


def list_runs(*, profit_store):
    return {"items": profit_store().list()}


def get_run(run_id, *, profit_store):
    run = profit_store().get(run_id)
    if not run:
        raise ValueError("利润核算记录不存在。")
    return run
