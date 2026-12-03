"""HTTP surface for the price-monitoring module.

Only public 多多买菜 store links are read. No account, password, login window
or browser session is stored; the reader uses a throw-away Chromium profile.
"""
from __future__ import annotations

import base64
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlsplit

from backend import price_reader
from backend.price_jobs import RefreshRunner
from backend.price_scheduler import PriceScheduler
from backend.price_store import PriceStore

PRODUCT_ID = re.compile(r"^/api/price/products/(\d+)(?:/(records|records/summary|delete|restore|enable))?$")
GROUP_ID = re.compile(r"^/api/price/groups/(\d+)/delete$")
JOB_ID = re.compile(r"^/api/price/jobs/([0-9a-f]+)(?:/cancel)?$")


def _split(url):
    parsed = urlsplit(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    platform = "mall" if parsed.path == "/ywgnpxpt.html" else "main"
    if platform == "mall":
        url_type = "mall_share"
    else:
        url_type = "ps_share" if query.get("ps") else "goods"
    goods = query.get("goods_id") or ""
    if not goods and platform == "mall":
        match = re.search(r"mc:sh:hash:(\d+):", query.get("share_h5_land_img_key", ""))
        goods = match.group(1) if match else ""
    if not goods and platform == "main":
        final = price_reader.resolve_final_url(url)
        goods = dict(parse_qsl(urlsplit(final).query)).get("goods_id") or ""
    return {
        "platform": platform,
        "url_type": url_type,
        "goods_id": goods,
        "store_id": query.get("store_id") or "",
        "url_key": price_reader.safe_url(url),
    }


def _region(value):
    return str(value or "").strip()[:40]


class PriceAPI:
    def __init__(self, data_dir, reader=None, interval=3.0):
        self.store = PriceStore(Path(data_dir) / "价格监控.sqlite3")
        self.store.fail_stale_jobs()
        self.store.reset_unsupported()
        self.runner = RefreshRunner(self.store, reader=reader, interval=interval)
        self.scheduler = PriceScheduler(self.store, self.runner)

    # ------------------------------------------------------------------ entry
    def handle(self, method, path, query, body, send):
        body = body or {}
        if path == "/api/price/refresh" and method == "POST":
            from backend.price_reader import read_url
            return send(read_url(body.get("url")))

        if path == "/api/price/regions":
            if method == "GET":
                return send({"items": self.store.regions()})
            if method == "POST":
                return send({"items": self.store.set_regions(body.get("regions"))})
        if path == "/api/price/schedule":
            if method == "GET":
                return send(self.scheduler.settings())
            if method == "POST":
                return send(self.scheduler.update(body.get("platform"), body.get("enabled"), body.get("intervalMinutes")))
        if path == "/api/price/products" and method == "GET":
            return send(self._list(query))
        if path == "/api/price/matrix" and method == "GET":
            return send(self._matrix())
        if path == "/api/price/products" and method == "POST":
            return send(self._create(body), 201)
        if path == "/api/price/products/resolve" and method == "POST":
            return send(self._resolve(body))
        if path == "/api/price/products/restore-all-paused" and method == "POST":
            return send({"restored": self.store.restore_all_paused()})

        if path == "/api/price/export" and method == "POST":
            from backend.price_export import build_price_export
            export = build_price_export(self.store, body.get("filters") or body, bool(body.get("includeHistory")))
            return send({
                "filename": export["filename"],
                "contentType": export["contentType"],
                "bytes": export["bytes"],
                "dataBase64": base64.b64encode(export["data"]).decode("ascii"),
            })

        match = PRODUCT_ID.match(path)
        if match:
            product_id, action = int(match.group(1)), match.group(2)
            if method == "GET" and action is None:
                product = self.store.get_product(product_id)
                return send(product) if product else send({"error": "商品不存在。"}, 404)
            if method == "GET" and action == "records":
                limit = int((query.get("limit") or ["20"])[0])
                offset = int((query.get("offset") or ["0"])[0])
                return send({"items": self.store.records(product_id, limit, offset)})
            if method == "GET" and action == "records/summary":
                return send(self.store.record_summary(product_id))
            if method == "POST" and action is None:
                return send(self._update(product_id, body))
            if method == "POST" and action == "delete":
                self.store.soft_delete(product_id)
                return send({"deleted": True})
            if method == "POST" and action == "restore":
                self.store.restore(product_id)
                return send({"restored": True})
            if method == "POST" and action == "enable":
                self.store.set_enabled(product_id, bool(body.get("enabled", True)))
                return send(self.store.get_product(product_id))

        if path == "/api/price/groups":
            if method == "GET":
                return send({"items": self.store.groups()})
            if method == "POST":
                return send({"id": self.store.create_group(body.get("name"))}, 201)
        match = GROUP_ID.match(path)
        if match and method == "POST":
            self.store.delete_group(int(match.group(1)))
            return send({"deleted": True})

        if path == "/api/price/session":
            if method == "GET":
                return send(price_reader.session_status())
            if method == "POST":
                status = price_reader.session_status()
                status["message"] = ("检测到本机登录会话；真实有效性会在下次更新价格时确认。"
                                     if status["present"] else "没有检测到登录会话，请先登录。")
                return send(status)
        if path == "/api/price/session/clear" and method == "POST":
            return send(price_reader.clear_session())
        if path == "/api/price/session/open" and method == "POST":
            return send(price_reader.open_login_window(body.get("url") or ""))

        if path == "/api/price/jobs" and method == "POST":
            return send(self._start_job(body), 202)
        match = JOB_ID.match(path)
        if match and method == "GET":
            job = self.store.get_job(match.group(1))
            return send(job) if job else send({"error": "任务不存在。"}, 404)
        if match and method == "POST" and path.endswith("/cancel"):
            job = self.runner.cancel(match.group(1))
            if not job:
                return send({"error": "任务不存在。"}, 404)
            return send(job)

        return False

    # --------------------------------------------------------------- products
    def _matrix(self):
        """Only registered products: group latest price by goods + region."""
        items = self.store.export_products()
        configured = self.store.regions()
        def display_region(value):
            return value if value in configured else "未知"
        shown = []
        for value in configured:
            if any(display_region(item.get("region") or "") == value for item in items) and value not in shown:
                shown.append(value)
        if any(display_region(item.get("region") or "") == "未知" for item in items):
            shown.append("未知")
        regions = shown
        groups = {}
        for item in items:
            key = (item.get("platform") or "", item.get("goods_id") or item.get("url_key") or str(item.get("id")))
            region = display_region(item.get("region") or "")
            group = groups.setdefault(key, {
                "platform": item.get("platform") or "",
                "goodsId": item.get("goods_id") or "",
                "title": item.get("title") or item.get("goods_id") or "（未解析标题）",
                "regions": {},
            })
            previous = group["regions"].get(region)
            if previous is None or (item.get("last_success_at") or "") >= (previous.get("lastSuccessAt") or ""):
                group["regions"][region] = {
                    "price": item.get("price"),
                    "priceType": item.get("price_type") or "",
                    "rangeMin": item.get("range_min"),
                    "rangeMax": item.get("range_max"),
                    "status": item.get("status") or "",
                    "freshness": item.get("freshness") or "none",
                    "lastSuccessAt": item.get("last_success_at") or "",
                    "storeName": item.get("store_name") or item.get("store_id") or "",
                }
        rows = []
        for group in groups.values():
            priced = [(region, value["price"]) for region, value in group["regions"].items()
                      if isinstance(value.get("price"), (int, float))]
            low = min(priced, key=lambda pair: pair[1]) if priced else None
            high = max(priced, key=lambda pair: pair[1]) if priced else None
            group["lowRegion"] = low[0] if low else None
            group["highRegion"] = high[0] if high else None
            group["spread"] = round(high[1] - low[1], 2) if low and high else None
            rows.append(group)
        rows.sort(key=lambda row: (row["title"] or "", row["goodsId"]))
        return {"regions": regions, "items": rows, "total": len(rows)}

    def _list(self, query):
        def one(key, default=""):
            return (query.get(key) or [default])[0]
        statuses = [value for value in one("status").split(",") if value]
        group = one("group")
        result = self.store.list_products(
            q=one("q"), platform=one("platform"), region=one("region"), statuses=statuses,
            group_id=int(group) if group not in ("", "all") else None,
            tag=one("tag"), page=int(one("page", "1") or 1), size=int(one("size", "20") or 20),
            sort=one("sort", "updated_desc"),
        )
        sparks = self.store.sparklines([item.get("id") for item in result.get("items", [])])
        for item in result.get("items", []):
            item["spark"] = sparks.get(item.get("id"), [])
        result["groups"] = self.store.groups()
        result["regions"] = self.store.regions()
        result["activeJob"] = self.store.active_job()
        result["cooldownSeconds"] = self.store.cooldown_seconds("main")
        result["mallCooldownSeconds"] = self.store.cooldown_seconds("mall")
        return result

    def _resolve(self, body):
        url = price_reader.validate_url(body.get("url"))
        meta = _split(url)
        remaining = self.store.cooldown_seconds(meta["platform"])
        if remaining > 0:
            return {"status": "cooling_down", "sourceType": "mall_store",
                    "message": f"平台限流冷却中，还需约 {max(1, remaining // 60)} 分钟。"}
        session = None
        try:
            session = price_reader.BrowserSession().start()
        except Exception:  # noqa: BLE001 - fall back to one-shot dump
            session = None
        try:
            result = price_reader.read_url(url, session=session)
        finally:
            if session is not None:
                session.close()
        result["goodsId"] = result.get("goodsId") or meta["goods_id"]
        result["platform"] = meta["platform"]
        result["urlType"] = meta["url_type"]
        result["suggestedTitle"] = result.get("title") or ""
        result["savedUrl"] = price_reader.safe_url(url)
        return result

    def _create(self, body):
        raw = body.get("url")
        url = price_reader.validate_url(raw)
        meta = _split(url)
        duplicate = self.store.find_duplicate(meta["goods_id"], meta["platform"], meta["url_key"],
                                              meta["store_id"])
        if duplicate:
            raise ValueError(f"该商品在该地区/门店已存在（#{duplicate['id']}）")
        title = str(body.get("title") or "").strip()
        product_id = self.store.create_product({
            "url": url,
            "url_key": meta["url_key"],
            "goods_id": meta["goods_id"],
            "platform": meta["platform"],
            "url_type": meta["url_type"],
            "title": title,
            "title_source": "manual" if title else "auto",
            "store_id": meta["store_id"],
            "store_name": str(body.get("storeName") or "").strip()[:80],
            "region": _region(body.get("region")),
            "group_id": body.get("groupId") or None,
            "tags": ",".join([str(t).strip() for t in (body.get("tags") or []) if str(t).strip()]),
            "enabled": body.get("enabled", True),
            "status": "pending",
            "status_reason": "",
        })
        return self.store.get_product(product_id)

    def _update(self, product_id, body):
        changes = {}
        if "title" in body:
            title = str(body.get("title") or "").strip()
            changes["title"] = title
            changes["title_source"] = "manual" if title else "auto"
        if "region" in body:
            changes["region"] = _region(body.get("region"))
        if "storeName" in body:
            changes["store_name"] = str(body.get("storeName") or "").strip()[:80]
        if "groupId" in body:
            changes["group_id"] = body.get("groupId") or None
        if "tags" in body:
            values = body.get("tags") or []
            changes["tags"] = ",".join([str(t).strip() for t in values if str(t).strip()])
        if "enabled" in body:
            changes["enabled"] = 1 if body.get("enabled") else 0
        if body.get("url"):
            url = price_reader.validate_url(body["url"])
            meta = _split(url)
            duplicate = self.store.find_duplicate(meta["goods_id"], meta["platform"], meta["url_key"],
                                                  meta["store_id"], product_id)
            if duplicate:
                raise ValueError(f"该商品在该地区/门店已存在（#{duplicate['id']}）")
            changes.update({"url": url, "url_key": meta["url_key"], "goods_id": meta["goods_id"],
                            "platform": meta["platform"], "url_type": meta["url_type"],
                            "store_id": meta["store_id"]})
        return self.store.update_product(product_id, changes)

    # ------------------------------------------------------------------- jobs
    def _start_job(self, body):
        scope = body.get("scope") or "selected"
        if scope == "all":
            ids = self.store.ids_for_all(body.get("platform") or "")
        else:
            ids = body.get("ids") or []
            if body.get("id"):
                ids = [body["id"]]
        return self.runner.start(scope, ids)
