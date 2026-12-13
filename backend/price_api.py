"""HTTP surface for the price-monitoring module.

Only public 多多买菜 store links are read. No account, password, login window
or browser session is stored; the reader uses a throw-away Chromium profile.
"""
from __future__ import annotations

import base64
from pathlib import Path
import re
import time
from urllib.parse import parse_qsl, urlsplit

from backend import price_reader
from backend.price_jobs import RefreshRunner
from backend.price_scheduler import PriceScheduler
from backend.price_store import PriceStore

PRODUCT_ID = re.compile(r"^/api/price/products/(\d+)(?:/(records|records/summary|delete|restore|enable|purge))?$")
GROUP_ID = re.compile(r"^/api/price/groups/(\d+)/delete$")
JOB_ID = re.compile(r"^/api/price/jobs/([0-9a-f]+)(?:/cancel)?$")
STORE_ROW = re.compile(r"^/api/price/stores/(\d+)(?:/delete)?$")
REGION_ROW = re.compile(r"^/api/price/regions/(\d+)(?:/delete)?$")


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


def _num(value):
    if value in (None, ""):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _store_id(value):
    return re.sub(r"\D", "", str(value or ""))


EXPIRED_MESSAGE = "账号信息已失效，已自动清除。请到「价格概览」先登录。"


def _clear_expired(result):
    """登录失效时清除本机会话，前端只提示去「价格概览」重新登录。"""
    if isinstance(result, dict) and result.get("status") == "login_required":
        try:
            price_reader.clear_session()
        except Exception:  # noqa: BLE001 - 清理失败不阻断提示
            pass
        result["sessionCleared"] = True
        result["message"] = EXPIRED_MESSAGE
    return result


class PriceAPI:
    def __init__(self, data_dir, reader=None, interval=3.0):
        self.store = PriceStore(Path(data_dir) / "价格监控.sqlite3")
        self.store.fail_stale_jobs()
        self.store.reset_unsupported()
        self.runner = RefreshRunner(self.store, reader=reader, interval=interval)
        self.scheduler = PriceScheduler(self.store, self.runner)
        self._store_previews = {}

    # ------------------------------------------------------------------ entry
    def handle(self, method, path, query, body, send):
        body = body or {}
        if path == "/api/price/refresh" and method == "POST":
            from backend.price_reader import read_url
            return send(_clear_expired(read_url(body.get("url"))))

        if path == "/api/price/regions":
            if method == "GET":
                q = (query.get("q") or [""])[0]
                return send(self.store.list_regions(q))
            if method == "POST":
                if "regions" in body:
                    # Legacy full-list API kept for older clients.
                    names = self.store.set_regions(body.get("regions"))
                    return send({"items": names, "names": names})
                try:
                    if body.get("id"):
                        region = self.store.update_region(
                            int(body["id"]), body.get("name"), body.get("sortOrder"))
                    else:
                        region = self.store.create_region(body.get("name"), body.get("sortOrder"))
                except ValueError as exc:
                    return send({"error": str(exc)}, 409)
                return send({"region": region}, 201)
        match = REGION_ROW.match(path)
        if match:
            region_id = int(match.group(1))
            if path.endswith("/delete") and method == "POST":
                try:
                    self.store.delete_region(region_id)
                except ValueError as exc:
                    return send({"error": str(exc)}, 409)
                return send({"deleted": True})
            if method == "GET":
                region = self.store.get_region(region_id)
                return send(region) if region else send({"error": "地区不存在。"}, 404)
        if path == "/api/price/schedule":
            if method == "GET":
                return send(self.scheduler.settings())
            if method == "POST":
                return send(self.scheduler.update(body.get("platform"), body.get("enabled"), body.get("intervalMinutes")))
        if path == "/api/price/products" and method == "GET":
            return send(self._list(query))
        if path == "/api/price/matrix" and method == "GET":
            return send(self._matrix())
        if path == "/api/price/stores":
            if method == "GET":
                region = (query.get("region") or [""])[0]
                q = (query.get("q") or [""])[0]
                return send({"items": self.store.stores(region, q), "regions": self.store.regions()})
            if method == "POST":
                try:
                    return send({"store": self.store.upsert_store(body)}, 201)
                except ValueError as exc:
                    payload = {"error": str(exc)}
                    if getattr(exc, "requires_cascade", False):
                        payload["requiresCascade"] = True
                        payload["productCount"] = getattr(exc, "product_count", 0)
                        payload["region"] = getattr(exc, "region", "")
                        return send(payload, 409)
                    return send(payload, 409)
        if path == "/api/price/stores/resolve" and method == "POST":
            return send(self._store_resolve(body))
        match = STORE_ROW.match(path)
        if match:
            store_row_id, deleting = int(match.group(1)), path.endswith("/delete")
            if deleting and method == "POST":
                try:
                    self.store.delete_store(store_row_id)
                except ValueError as exc:
                    return send({"error": str(exc)}, 409)
                return send({"deleted": True})
            if method == "GET":
                row = self.store.get_store(store_row_id)
                return send(row) if row else send({"error": "门店配置不存在。"}, 404)
        if path == "/api/price/store-search" and method == "POST":
            return send(self._store_search(body))
        if path == "/api/price/products/batch-add" and method == "POST":
            return send(self._batch_add(body), 201)
        if path == "/api/price/products" and method == "POST":
            return send(self._create(body), 201)
        if path == "/api/price/products/resolve" and method == "POST":
            return send(self._resolve(body))
        if path == "/api/price/products/store-context" and method == "POST":
            return send(self._product_store_context(body))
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
                try:
                    self.store.restore(product_id)
                except ValueError as exc:
                    return send({"error": str(exc)}, 409)
                return send({"restored": True})
            if method == "POST" and action == "purge":
                self.store.purge_product(product_id)
                return send({"purged": True})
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
                status = price_reader.verify_session()
                status["message"] = ("检测到本机登录会话；真实有效性会在下次更新价格时确认。"
                                     if status["present"] else
                                     "暂时无法确认登录，请先关闭专用浏览器窗口，再点「我已登录」。"
                                     if status.get("unverified") else "没有检测到登录会话，请先登录。")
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

    # ------------------------------------------------------------ store config
    def _store_search(self, body):
        row = None
        if body.get("storeRowId"):
            row = self.store.get_store(int(body["storeRowId"]))
            if not row:
                raise ValueError("门店不存在，请先到「门店管理」添加。")
            if not row.get("region"):
                raise ValueError("该门店还没有地区，请先到「门店管理」设置地区。")
        store_id = _store_id(body.get("storeId") or (row or {}).get("storeId"))
        if not store_id:
            raise ValueError("请选择门店（需要已配置 store_id）。")
        keyword = str(body.get("keyword") or "").strip()[:80]
        price_min = _num(body.get("priceMin"))
        price_max = _num(body.get("priceMax"))
        if price_min is not None and price_max is not None and price_min > price_max:
            raise ValueError("最低价不能高于最高价。")
        basis = "original" if str(body.get("priceBasis") or "") == "original" else "final"
        try:
            scroll_rounds = max(0, min(6, int(body.get("scrollRounds", 2))))
        except (TypeError, ValueError):
            scroll_rounds = 2
        result = price_reader.mall_store_goods(store_id, scroll_rounds=scroll_rounds)
        store_name = (row or {}).get("name") or result.get("storeName") or store_id
        region = (row or {}).get("region") or ""
        if result.get("status") != "ok":
            _clear_expired(result)
            return {
                "status": result.get("status") or "failed",
                "items": [], "total": 0, "scanned": 0,
                "storeId": store_id, "storeName": store_name, "region": region,
                "sessionCleared": bool(result.get("sessionCleared")),
                "message": result.get("message") or "门店读取失败。",
            }
        items = price_reader.search_store_goods(result["items"], keyword, price_min, price_max, basis)
        existing = self.store.existing_store_goods(store_id)
        for item in items:
            item["storeId"] = item.get("storeId") or store_id
            item["storeName"] = store_name
            item["region"] = region
            item["url"] = price_reader.mall_goods_url(store_id, item["goodsId"])
            item["exists"] = item["goodsId"] in existing
            item["productId"] = existing.get(item["goodsId"])
        try:
            limit = max(1, min(200, int(body.get("limit", 100))))
        except (TypeError, ValueError):
            limit = 100
        return {
            "status": "ok", "items": items[:limit], "total": len(items),
            "scanned": len(result["items"]), "storeId": store_id,
            "storeName": store_name, "region": region, "priceBasis": basis,
            "note": result.get("message") or "",
        }

    def _store_resolve(self, body):
        """Read a 多多买菜 product link to resolve its store_id and real name.

        Used by 门店管理's「识别门店」button so a pasted sample link can fill both
        ``storeId`` and ``name`` instead of requiring the operator to type the
        store's real name. The link must belong to a 多多买菜 store product.
        """
        raw = str(body.get("url") or "").strip()
        parsed = urlsplit(raw)
        if parsed.scheme != "https" or parsed.hostname not in price_reader.ALLOWED_HOSTS:
            raise ValueError("只支持拼多多移动端链接。")
        if parsed.path not in {"/ywgnpxpt.html", "/vgt_mall_list.html"}:
            raise ValueError("该链接不是多多买菜门店链接，无法识别门店。")
        queries = [value for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key == "store_id"]
        if len(queries) != 1 or not re.fullmatch(r"[0-9]{5,32}", queries[0]):
            raise ValueError("门店链接需要一个有效的 store_id（5–32 位数字）。")
        store_id = queries[0]
        result = price_reader.mall_store_goods(store_id, scroll_rounds=0)
        store_name = str(result.get("storeName") or "").strip()[:60]
        _clear_expired(result)
        # A store with no sale items can still supply valid store metadata.
        if store_name and result.get("status") not in {"login_required", "captcha_required", "blocked", "rate_limited"}:
            return {"status": "ok", "storeId": store_id, "storeName": store_name}
        return {
            "status": (result.get("status") or "failed") if result.get("status") != "ok" else "name_not_found",
            "storeId": store_id, "storeName": "",
            "sessionCleared": bool(result.get("sessionCleared")),
            "message": result.get("message") if result.get("status") != "ok" else "没有读取到门店名称，请确认链接后重试。",
        }

    def _resolve_region(self, body, fallback_name="", fallback_id=None, required=True):
        """Return (region name, region id).

        New callers send ``regionId`` and must reference an existing region.
        Legacy callers that only send a name keep working: the name is
        registered once if it is not in the library yet.
        """
        region_id = body.get("regionId", body.get("region_id"))
        if region_id in (None, "") and fallback_id not in (None, ""):
            region_id = fallback_id
        if region_id not in (None, ""):
            region = self.store.get_region(int(region_id))
            if not region:
                raise ValueError("地区不存在，请先在「地区管理」添加。")
            return region["name"], region["id"]
        name = _region(body.get("region") or fallback_name)
        if not name:
            if required:
                raise ValueError("请选择地区")
            return "", None
        for item in self.store.list_regions().get("items", []):
            if item["name"] == name:
                return item["name"], item["id"]
        created = self.store.create_region(name)
        return created["name"], created["id"]

    # ------------------------------------------------------ batch add products
    def _batch_add(self, body):
        raw_items = body.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError("请先勾选要加入监控的商品。")
        if len(raw_items) > 200:
            raise ValueError("一次最多加入 200 个商品。")
        overwrite = bool(body.get("overwrite"))
        row = None
        if body.get("storeRowId"):
            row = self.store.get_store(int(body["storeRowId"]))
            if not row:
                raise ValueError("门店不存在，请先到「门店管理」添加。")
            if not row.get("region"):
                raise ValueError("该门店还没有地区，请先到「门店管理」设置地区。")
        default_store = _store_id(body.get("storeId") or (row or {}).get("storeId"))
        default_region, default_region_id = self._resolve_region(
            body, fallback_name=(row or {}).get("region") or "",
            fallback_id=(row or {}).get("regionId"), required=True)
        default_name = str(body.get("storeName") or (row or {}).get("name") or "").strip()[:80]
        group_id = body.get("groupId") or None
        added, updated, conflicts, failed = [], [], [], []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            goods_id = _store_id(entry.get("goodsId"))
            store_id = _store_id(entry.get("storeId")) or default_store
            if not goods_id or not store_id:
                failed.append({"goodsId": goods_id, "error": "缺少 goodsId / storeId"})
                continue
            title = str(entry.get("title") or "").strip()[:200]
            store_name = str(entry.get("storeName") or default_name or store_id).strip()[:80]
            region = default_region or _region(entry.get("region"))
            if not region:
                failed.append({"goodsId": goods_id, "error": "请选择地区"})
                continue
            url = price_reader.mall_goods_url(store_id, goods_id)
            url_key = _split(url)["url_key"]
            price = _num(entry.get("price"))
            original = _num(entry.get("originalPrice"))
            duplicate = self.store.find_duplicate(goods_id, "mall", url_key, store_id)
            if duplicate is None:
                archived = self.store.find_any_product(goods_id, "mall", store_id)
                if archived:
                    self.store.restore(archived["id"])
                    self.store.update_product(archived["id"], {
                        "title": title or archived.get("title") or "",
                        "title_source": "auto",
                        "store_name": store_name,
                        "region": region,
                        "region_id": default_region_id,
                        "url": url,
                        "url_key": url_key,
                    })
                    if price is not None:
                        self.store.mark_success(archived["id"], self._list_result(
                            goods_id, store_id, store_name, title, price, original, entry.get("soldOut")))
                    updated.append(archived["id"])
                    continue
            if duplicate:
                if not overwrite:
                    conflicts.append({
                        "goodsId": goods_id, "title": title or duplicate.get("title") or "",
                        "productId": duplicate["id"], "price": price, "originalPrice": original,
                        "soldOut": bool(entry.get("soldOut")),
                        "storeId": store_id, "storeName": store_name, "region": region, "url": url,
                    })
                    continue
                self.store.update_product(duplicate["id"], {
                    "title": title or duplicate.get("title") or "",
                    "title_source": "auto",
                    "store_name": store_name,
                    "region": region,
                    "region_id": default_region_id,
                    "url": url,
                    "url_key": url_key,
                })
                if price is not None:
                    self.store.mark_success(duplicate["id"], self._list_result(
                        goods_id, store_id, store_name, title, price, original, entry.get("soldOut")))
                updated.append(duplicate["id"])
                continue
            product_id = self.store.create_product({
                "url": url,
                "url_key": url_key,
                "goods_id": goods_id,
                "platform": "mall",
                "url_type": "mall_share",
                "title": title,
                "title_source": "auto" if title else "manual",
                "store_id": store_id,
                "store_name": store_name,
                "region": region,
                "region_id": default_region_id,
                "group_id": group_id,
                "enabled": True,
                "status": "pending",
                "status_reason": "",
            })
            if price is not None:
                self.store.mark_success(product_id, self._list_result(
                    goods_id, store_id, store_name, title, price, original, entry.get("soldOut")))
            added.append(product_id)
        return {
            "added": added, "updated": updated, "conflicts": conflicts, "failed": failed,
            "addedCount": len(added), "updatedCount": len(updated),
            "conflictCount": len(conflicts), "failedCount": len(failed),
        }

    @staticmethod
    def _list_result(goods_id, store_id, store_name, title, price, original, sold_out):
        """Synthesize a price_read result from an in-store listing row."""
        return {
            "status": "price_read", "sourceType": "mall_list", "priceType": "store_price",
            "goodsId": goods_id, "storeId": store_id, "storeName": store_name,
            "title": title, "price": price, "originalPrice": original,
            "soldOut": bool(sold_out),
        }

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
                    "originalPrice": item.get("original_price"),
                    "discount": item.get("promotion_discount"),
                    "finalPrice": item.get("final_price"),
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
        _clear_expired(result)
        result["goodsId"] = result.get("goodsId") or meta["goods_id"]
        result["storeId"] = result.get("storeId") or meta["store_id"]
        result["platform"] = meta["platform"]
        result["urlType"] = meta["url_type"]
        result["suggestedTitle"] = result.get("title") or ""
        result["savedUrl"] = price_reader.safe_url(url)
        return result

    def _product_store_context(self, body):
        """Resolve a product's store without mutating configured stores."""
        url = price_reader.validate_url(body.get("url"))
        parsed = urlsplit(url)
        if parsed.path != "/ywgnpxpt.html":
            return {"status": "not_applicable"}
        ids = [v for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k == "store_id"]
        if len(ids) != 1 or not re.fullmatch(r"[0-9]{5,32}", ids[0]):
            raise ValueError("门店链接需要一个有效的 store_id（5–32 位数字）。")
        store_id = ids[0]
        known = self.store.find_store(store_id)
        if known:
            return {"status": "ok", "storeId": store_id, "storeName": known["name"],
                    "storeExists": True, "regionId": known["regionId"], "region": known["region"]}
        cached = self._store_previews.get(store_id)
        if cached and time.monotonic() - cached[0] < 120:
            return {**cached[1], "storeExists": False}
        result = self._store_resolve({"url": url})
        name = str(result.get("storeName") or "").strip()
        if result.get("status") == "ok" and (not name or name.isdecimal()):
            result = {"status": "name_not_found", "storeId": store_id,
                      "message": "没有读取到门店实际名称，请重新识别后保存。"}
        if result.get("status") == "ok":
            # Cache only server-read metadata, never a client supplied name.
            self._store_previews = {key: value for key, value in self._store_previews.items()
                                    if time.monotonic() - value[0] < 120}
            self._store_previews[store_id] = (time.monotonic(), dict(result))
        return {**result, "storeExists": False}

    def _sync_store(self, platform, store_id, region, store_name="", region_id=None, sample_url=""):
        """Use configured stores unchanged; create missing ones with a resolved name."""
        if platform != "mall" or not store_id:
            return region, store_name, region_id
        existing = self.store.find_store(store_id)
        if existing:
            if (existing.get("region") or "") != region:
                raise ValueError(f"该门店归属{existing.get('region') or '未标注'}，请选择对应地区")
            return existing["region"], existing["name"], existing.get("regionId")
        result = self._product_store_context({"url": sample_url or
            "https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=" + store_id})
        if result.get("status") != "ok":
            raise ValueError(result.get("message") or "门店识别失败，请重试后保存商品。")
        # Recheck after the network read so a concurrently configured store wins.
        existing = self.store.find_store(store_id)
        if existing:
            if existing["region"] != region:
                raise ValueError(f"该门店归属{existing['region']}，请选择对应地区")
            return existing["region"], existing["name"], existing.get("regionId")
        saved = self.store.upsert_store({
            "region": region, "regionId": region_id,
            "name": result["storeName"][:60], "storeId": store_id,
            "sampleUrl": price_reader.safe_url(sample_url) if sample_url else "",
        })
        return saved["region"], saved["name"], saved.get("regionId")

    def _create(self, body):
        raw = body.get("url")
        url = price_reader.validate_url(raw)
        meta = _split(url)
        region, region_id = self._resolve_region(body, required=True)
        duplicate = self.store.find_duplicate(meta["goods_id"], meta["platform"], meta["url_key"],
                                              meta["store_id"])
        if duplicate:
            raise ValueError(f"该商品在该地区/门店已存在（#{duplicate['id']}）")
        store_name = str(body.get("storeName") or "").strip()[:80]
        region, store_name, region_id = self._sync_store(
            meta["platform"], meta["store_id"], region, store_name, region_id, sample_url=url)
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
            "store_name": store_name,
            "region": region,
            "region_id": region_id,
            "original_price": body.get("originalPrice"),
            "promotion_discount": body.get("promotionDiscount"),
            "group_id": body.get("groupId") or None,
            "tags": ",".join([str(t).strip() for t in (body.get("tags") or []) if str(t).strip()]),
            "enabled": body.get("enabled", True),
            "status": "pending",
            "status_reason": "",
        })
        return self.store.get_product(product_id)

    def _update(self, product_id, body):
        current = self.store.get_product(product_id)
        if not current:
            raise ValueError("商品不存在。")
        changes = {}
        if "title" in body:
            title = str(body.get("title") or "").strip()
            changes["title"] = title
            changes["title_source"] = "manual" if title else "auto"
        region = None
        region_id = None
        region_requested = any(key in body for key in ("region", "regionId", "region_id"))
        if region_requested:
            region, region_id = self._resolve_region(body, required=True)
            changes["region"] = region
            changes["region_id"] = region_id
        if "storeName" in body:
            changes["store_name"] = str(body.get("storeName") or "").strip()[:80]
        if "groupId" in body:
            changes["group_id"] = body.get("groupId") or None
        if "tags" in body:
            values = body.get("tags") or []
            changes["tags"] = ",".join([str(t).strip() for t in values if str(t).strip()])
        if "originalPrice" in body:
            changes["original_price"] = body.get("originalPrice")
            base = current.get("price")
            orig = body.get("originalPrice")
            if orig not in (None, "") and isinstance(base, (int, float)):
                try:
                    changes["promotion_discount"] = round(float(orig) - float(base), 2)
                except (TypeError, ValueError):
                    changes["promotion_discount"] = None
        if "promotionDiscount" in body:
            changes["promotion_discount"] = body.get("promotionDiscount")
        if "enabled" in body:
            changes["enabled"] = 1 if body.get("enabled") else 0
        platform = current.get("platform") or "main"
        store_id = current.get("store_id") or ""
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
            platform, store_id = meta["platform"], meta["store_id"]
        # When region or the link/store changes, re-check the store's region.
        if platform == "mall" and store_id:
            base_region = region if region is not None else _region(current.get("region"))
            base_region_id = region_id if region_id is not None else current.get("regionId")
            if not base_region:
                raise ValueError("请选择地区")
            store_name = changes.get("store_name", current.get("store_name") or "")
            final_region, final_name, final_region_id = self._sync_store(
                platform, store_id, base_region, store_name, base_region_id, sample_url=changes.get("url", current.get("url", "")))
            changes["region"] = final_region
            changes["region_id"] = final_region_id
            changes["store_name"] = final_name
        elif not region_requested:
            # Omitting the field may only reuse an existing, valid region.
            valid = None
            if current.get("regionId") not in (None, ""):
                valid = self.store.get_region(int(current["regionId"]))
            if not valid:
                raise ValueError("请选择地区后再保存")
            changes["region"] = valid["name"]
            changes["region_id"] = valid["id"]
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
        return self.runner.start(scope, ids, precise=bool(body.get("precise")))
