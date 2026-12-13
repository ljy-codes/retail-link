"""Read a configured Pinduoduo link through a local Chromium profile.

Two link families are supported:

* main-site goods pages (``goods.html`` / ``goods1-3.html``): the price is
  rendered into split DOM nodes, so text is flattened before parsing.
* 多多买菜 share landing pages (``ywgnpxpt.html``): the goods list is embedded
  in an inline ``window.rawData`` JSON blob; ``_p_page`` must be dropped first.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import socket
import struct
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import signal
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen


ALLOWED_HOSTS = {"mobile.yangkeduo.com", "mobile.pinduoduo.com"}
SUPPORTED_PATHS = (
    "/goods.html", "/goods1.html", "/goods2.html", "/goods3.html", "/ywgnpxpt.html",
)
SENSITIVE_KEYS = {
    "arugula_token", "refer_share_id", "refer_share_uin", "share_uin", "uin",
    "_oak_share_ticket", "share_oak_rcto", "pxq_secret_key", "_x_share_id",
}
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 Version/17.5 Mobile/15E148 Safari/604.1"
)
NUMBER = r"(\d+(?:\.\d{1,2})?)"
PRICE_LABELS = (
    ("first_item", "首件"),
    ("coupon_after", "券后"),
    ("promotion", "大促价"),
    ("coupon_before", "券前"),
    ("single_buy", "单买价"),
)
EFFECTIVE_ORDER = ("coupon_after", "first_item", "promotion", "single_buy", "plain")
PROFILE_CACHE_DIRS = (
    "Cache", "Code Cache", "GPUCache", "ShaderCache", "GrShaderCache",
    "DawnCache", "GraphiteDawnCache", "GPUPersistentCache", "CacheStorage",
    "Service Worker", "Sessions", "Sessions_Encrypted",
    "Crashpad", "component_crx_cache", "segmentation_platform", "BrowserMetrics",
    # Chrome's singleton files include a unix socket; copying it raises EPERM.
    "SingletonLock", "SingletonSocket", "SingletonCookie",
)

VIRTUAL_TIME_BUDGET_MS = 9000   # Chrome 侧等待渲染的虚拟时间预算
CANCELLED = "__cancelled__"
MIN_INTERVAL_SECONDS = 3.0
_READ_LOCK = threading.Lock()
_LAST_READ_AT = 0.0


# ---------------------------------------------------------------- text helpers
class _VisibleText(HTMLParser):
    """Collect text outside script/style. ``flatten`` drops all whitespace so
    prices split across sibling nodes ("¥" "59" "." "8") join back together."""

    def __init__(self, flatten: bool = False):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0
        self.flatten = flatten

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "noscript", "template"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "noscript", "template"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        # PDD pads text with zero-width spaces; they break previews and matching.
        data = re.sub(r"[\u200b-\u200f\ufeff]", "", data)
        if self.hidden or not data.strip():
            return
        self.parts.append(re.sub(r"\s+", "", data) if self.flatten else " ".join(data.split()))


def visible_text(html, flatten: bool = False):
    parser = _VisibleText(flatten)
    try:
        parser.feed(html)
    except Exception:  # malformed markup must not abort the read
        pass
    return ("" if flatten else "\n").join(part for part in parser.parts if part)


def flat_text(html):
    return visible_text(html, flatten=True)


VOID_TAGS = {"br", "img", "input", "meta", "link", "hr", "source", "area", "base",
             "col", "embed", "param", "track", "wbr"}


class _ElementText(HTMLParser):
    """Collect each element's concatenated (whitespace-free) inner text.

    Text-node regex parsing merges neighbouring nodes ("98.8" + "2件"), which
    corrupted price ranges; element inner text keeps the DOM boundary intact.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[list[str]] = []
        self.hidden = 0
        self.out: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "noscript", "template"}:
            self.hidden += 1
            return
        if tag.lower() in VOID_TAGS:
            return
        self.stack.append([])

    def handle_startendtag(self, tag, attrs):
        return

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "noscript", "template"}:
            self.hidden = max(0, self.hidden - 1)
            return
        if tag.lower() in VOID_TAGS or not self.stack:
            return
        text = "".join(self.stack.pop())
        if text:
            self.out.append(text)
            if self.stack:
                self.stack[-1].append(text)

    def handle_data(self, data):
        if self.hidden:
            return
        text = re.sub(r"\s+", "", data)
        if not text:
            return
        if self.stack:
            self.stack[-1].append(text)
        else:
            self.out.append(text)


def element_texts(html):
    parser = _ElementText()
    try:
        parser.feed(html)
    except Exception:
        pass
    return parser.out


def dom_price_range(html):
    """Exact \u00a5a-b element text, so trailing counts never leak into the max."""
    pattern = re.compile(r"[\u00a5\uffe5]" + NUMBER + r"-" + NUMBER)
    for text in element_texts(html):
        if len(text) > 24:
            continue
        match = pattern.fullmatch(text)
        if match:
            return float(match.group(1)), float(match.group(2))
    return None, None


# ----------------------------------------------------------------- url helpers
def validate_url(value):
    url = str(value or "").strip()
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("只支持拼多多移动商品链接。")
    if not parsed.path.endswith(SUPPORTED_PATHS):
        raise ValueError("链接必须是商品页或多多买菜分享页。")
    return url


def safe_url(value):
    parsed = urlsplit(value)
    query = [(key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
             if key not in SENSITIVE_KEYS]
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))


def _drop_param(url, name):
    parsed = urlsplit(url)
    query = [(key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
             if key != name]
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))


def _query(url):
    return dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))


def resolve_final_url(url, timeout=4):
    """Follow the 30x chain so ``?ps=`` share codes yield a real goods_id."""
    try:
        if _query(url).get("goods_id"):
            return url
        request = Request(url, headers={"User-Agent": MOBILE_UA, "Accept": "text/html,*/*"})
        with urlopen(request, timeout=timeout) as response:
            return response.geturl() or url
    except Exception:
        return url


# --------------------------------------------------------------------- parsing
def status_for(text):
    lower = text.lower()
    if any(marker in text for marker in ("安全验证", "滑动验证", "人机验证", "拖动滑块")) or "captcha" in lower:
        return "captcha_required"
    if "手机登录" in text or "扫码登录" in text:
        return "login_required"
    # PDD serves a bare placeholder ("商品已售罄，推荐以下相似商品") to clients it
    # does not trust. A genuine sold-out page still shows product info and prices.
    if "推荐以下相似商品" in text or ("商品已售罄" in text and "¥" not in text):
        return "blocked"
    if any(marker in text for marker in ("商品已售罄", "商品不存在", "已下架", "商品已失效")):
        return "delisted"
    return "price_not_found"


def goods_id(url, html="", final_url=""):
    for source in (final_url, url):
        value = _query(source).get("goods_id") if source else ""
        if value:
            return value
    match = re.search(r'"?goods_id"?\s*[:=]\s*"?(\d{6,})', html or "")
    return match.group(1) if match else ""


def title_from_html(html):
    pattern = re.compile(
        r"""class=["'][^"']*\bA6m4Y9EB\b[^"']*["'][^>]*>(.*?)</(?:div|span)>""",
        re.S,
    )
    match = pattern.search(html)
    if match:
        lines = visible_text(match.group(1)).splitlines()
        if lines:
            return lines[0][:240]
    match = re.search(r"""<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)""", html, re.I)
    if match and match.group(1) not in {"拼多多", "拼多多商城"}:
        return match.group(1)[:240]
    return ""


def _keep_plain(remainder, header_body):
    """Keep only the part of ``remainder`` that also exists in the header."""
    limit = len(header_body)
    prefix = remainder[:limit]
    return prefix if prefix else remainder


def _price_body(html):
    """Flattened text up to the review/detail sections (kills comment noise)."""
    body = flat_text(html)
    cut = len(body)
    for marker in ("商品评价(", "商品详情"):
        index = body.find(marker)
        if index > 0:
            cut = min(cut, index)
    return body[:cut]


def _scan_prices(body, plain_body=None):
    prices: list[dict] = []
    seen = set()

    def add(price_type, value):
        value = round(float(value), 2)
        key = (price_type, value)
        if key not in seen:
            seen.add(key)
            prices.append({"priceType": price_type, "price": value})

    remainder = body
    for price_type, label in PRICE_LABELS:
        match = re.search(label + r"[¥￥]?" + NUMBER, body)
        if match:
            add(price_type, match.group(1))
            remainder = remainder.replace(match.group(0), "", 1)

    range_min = range_max = None
    match = re.search(r"[¥￥]" + NUMBER + r"-" + NUMBER, body)
    if match:
        range_min, range_max = float(match.group(1)), float(match.group(2))

    # plain = first unlabelled price, scanned only in the header region so that
    # buyer reviews ("宝贝很好 ¥9.9") never become the quoted price
    match = re.search(r"[¥￥]" + NUMBER, remainder if plain_body is None else _keep_plain(remainder, plain_body))
    if match:
        add("plain", match.group(1))

    return prices, range_min, range_max


def main_prices(text):
    """Backwards-compatible helper: labelled + plain prices from page text."""
    body = re.sub(r"\s+", "", str(text or ""))
    return _scan_prices(body)[0]


def effective_price(prices):
    lookup = {item["priceType"]: item["price"] for item in prices}
    for price_type in EFFECTIVE_ORDER:
        if price_type in lookup:
            return lookup[price_type], price_type
    return None, ""


def parse_raw_data(html):
    marker = "window.rawData="
    index = html.find(marker)
    if index < 0:
        return None
    start = html.find("{", index + len(marker))
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    end = -1
    for cursor in range(start, len(html)):
        char = html[cursor]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = cursor + 1
                break
    if end < 0:
        return None
    try:
        return json.loads(html[start:end])
    except json.JSONDecodeError:
        return None


def _sold_count(item):
    cells = ((item.get("goodsTags") or {}).get("tagCells") or {})
    for cell in cells.values():
        for tag in (cell or {}).get("tagList") or []:
            if "人买过" in str(tag.get("mainText") or ""):
                for decoration in tag.get("decorations") or []:
                    text = str(decoration.get("text") or "")
                    if text.isdigit():
                        return int(text)
    return None


def mall_result(url, html, text=""):
    raw = parse_raw_data(html)
    query = _query(url)
    if not raw:
        return None
    chunk = (((raw.get("data") or {}).get("initialChunkData") or {}).get("mallStore") or {}).get("goodsListChunk") or {}
    goods = chunk.get("goodsList") or []
    if not goods:
        return None

    match = re.search(r"mc:sh:hash:(\d+):", query.get("share_h5_land_img_key", ""))
    target = match.group(1) if match else ""
    selected = next((item for item in goods if str(item.get("goodsId")) == target), None) if target else None
    matched_by = "land_key" if selected is not None else ""
    if selected is None:
        selected = next((item for item in goods if item.get("sceneFrom") == "snapshot"), None)
        matched_by = "snapshot" if selected is not None else ""
    if selected is None:
        return {
            "status": "target_not_found",
            "sourceType": "mall_store",
            "url": safe_url(url),
            "goodsId": target,
            "storeId": str(query.get("store_id") or ""),
            "hasMore": bool(chunk.get("hasMore")),
            "candidates": [
                {"goodsId": str(item.get("goodsId") or ""), "title": str(item.get("goodsName") or "")[:60]}
                for item in goods[:3]
            ],
            "message": "门店页已打开，但首屏没有目标商品（可能需要滚动加载或该门店已下架）。",
            "capturedAt": datetime.now(timezone.utc).isoformat(),
        }

    try:
        store_info = (((raw.get("data") or {}).get("initialData") or {}).get("bizData") or {}).get("storeInfo") or {}
    except Exception:  # noqa: BLE001
        store_info = {}
    raw_store_name = str(store_info.get("storeName") or "")
    match_name = re.search(r"[（(]([^）)]{1,20})[）)]", raw_store_name)
    store_name = match_name.group(1) if match_name else raw_store_name
    price = selected.get("price")
    # 门店列表价 = 到手价；list_activity_price 是活动前价（原价/划线价），有且更高时作为标价。
    original_cents = None
    cart_ext = selected.get("cartExtMap") or {}
    raw_list_price = cart_ext.get("list_activity_price")
    try:
        list_price_cents = int(raw_list_price) if raw_list_price not in (None, "") else None
    except (TypeError, ValueError):
        list_price_cents = None
    if price is not None and list_price_cents is not None and list_price_cents > price:
        original_cents = list_price_cents
    original_price = round(original_cents / 100, 2) if original_cents is not None else None
    discount = (round((original_cents - price) / 100, 2)
                if original_cents is not None else None)
    return {
        "status": "price_read" if price is not None else "price_not_found",
        "sourceType": "mall_store",
        "url": safe_url(url),
        "goodsId": str(selected.get("goodsId") or target or ""),
        "skuId": selected.get("skuId"),
        "title": str(selected.get("goodsName") or ""),
        "storeId": str(selected.get("storeId") or query.get("store_id") or ""),
        "storeName": store_name,
        "sceneFrom": selected.get("sceneFrom"),
        "matchedBy": matched_by,
        "soldCount": _sold_count(selected),
        "priceType": "store_price" if price is not None else "",
        "price": round(float(price) / 100, 2) if price is not None else None,
        "originalPrice": original_price,
        "discount": discount,
        "soldOut": bool(selected.get("hasSoldOut")),
        "hasMore": bool(chunk.get("hasMore")),
        "capturedAt": datetime.now(timezone.utc).isoformat(),
    }


# ------------------------------------------------ 门店在售列表（多多买菜）
MALL_LIST_URL = "https://mobile.yangkeduo.com/vgt_mall_list.html?store_id={store_id}"


def _cents(value):
    """商品列表接口用「分」计价，转成两位小数的元；非法值返回 None。"""
    if value in (None, ""):
        return None
    try:
        return round(int(float(value)) / 100, 2)
    except (TypeError, ValueError):
        return None


def mall_goods_url(store_id, goods_id):
    """Construct the mall share landing URL that read_url() understands."""
    return ("https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=%s"
            "&share_h5_land_img_key=mc%%3Ash%%3Ahash%%3A%s%%3A0&share_src=mall_list"
            % (str(store_id or "").strip(), str(goods_id or "").strip()))


def _store_display_name(raw):
    text = str(raw or "")
    match = re.search(r"[（(]([^）)]{1,20})[）)]", text)
    return match.group(1) if match else text


def parse_mall_goods(html):
    """Parse a vgt_mall_list.html snapshot into goods rows + store meta."""
    raw = parse_raw_data(html)
    if not raw:
        return {"items": [], "storeName": "", "hasMore": False}
    data = raw.get("data") or {}
    chunk = (((data.get("initialChunkData") or {}).get("mallStore") or {}).get("goodsListChunk") or {})
    goods = chunk.get("goodsList") or []
    store_info = (((data.get("initialData") or {}).get("bizData") or {}).get("storeInfo") or {})
    store_name = _store_display_name(store_info.get("storeName"))
    items = []
    for entry in goods:
        if not isinstance(entry, dict):
            continue
        goods_id = str(entry.get("goodsId") or "").strip()
        if not goods_id:
            continue
        price = _cents(entry.get("price"))
        cart = entry.get("cartExtMap") or {}
        original = _cents(cart.get("list_activity_price"))
        if price is not None and original is not None and original <= price:
            original = None
        items.append({
            "goodsId": goods_id,
            "title": str(entry.get("goodsName") or "").strip(),
            "price": price,
            "originalPrice": original,
            "soldOut": bool(entry.get("hasSoldOut")),
            "storeId": str(entry.get("storeId") or "") or str(store_info.get("storeId") or ""),
            "storeName": store_name,
        })
    return {"items": items, "storeName": store_name, "hasMore": bool(chunk.get("hasMore"))}


def normalize_keyword(value):
    """Leave CJK/latin letters+digits only, so space/punct variants match."""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(value or "").lower())


def match_score(title, keyword):
    """0..1 heuristic: full containment wins, otherwise CJK 2-gram overlap."""
    needle = normalize_keyword(keyword)
    haystack = normalize_keyword(title)
    if not needle:
        return 1.0
    if needle in haystack:
        return 1.0
    grams = {needle[i:i + 2] for i in range(max(1, len(needle) - 1))}
    if len(needle) == 1:
        grams = {needle}
    hit = sum(1 for gram in grams if gram in haystack)
    coverage = hit / len(grams)
    chars = sum(1 for char in set(needle) if char in haystack) / len(set(needle))
    return round(min(0.95, 0.75 * coverage + 0.2 * chars), 3)


def search_store_goods(items, keyword="", price_min=None, price_max=None, basis="final"):
    """Local keyword + price filter over a parsed goods list (no extra requests)."""
    field = "originalPrice" if basis == "original" else "price"
    scored = []
    for item in items:
        score = match_score(item.get("title") or "", keyword)
        if normalize_keyword(keyword) and score < 0.34:
            continue
        value = item.get(field)
        if price_min is not None and (value is None or value < price_min):
            continue
        if price_max is not None and (value is None or value > price_max):
            continue
        scored.append({**item, "matchScore": score})
    scored.sort(key=lambda row: (-row["matchScore"], row["price"] if row["price"] is not None else 1e9,
                                 row.get("title") or ""))
    return scored


def _fetch_store_html(session, url, timeout, cancel_check=None):
    """Navigate to the store page and wait until window.rawData carries goodsList."""
    session.ws.events.clear()
    session._call("Page.navigate", {"url": url})
    deadline = time.time() + timeout
    ready = False
    while time.time() < deadline:
        if cancel_check is not None and cancel_check():
            return "", CANCELLED
        verdict = session._network_verdict()
        if verdict:
            return "", verdict
        try:
            ready = bool(session._evaluate(
                "(()=>{try{const g=window.rawData&&window.rawData.data"
                "&&window.rawData.data.initialChunkData&&window.rawData.data.initialChunkData.mallStore;"
                "return !!(g&&g.goodsListChunk&&g.goodsListChunk.goodsList"
                "&&g.goodsListChunk.goodsList.length)}catch(e){return false}})()"))
        except Exception:  # noqa: BLE001 - page may be mid-navigation
            ready = False
        if ready:
            break
        time.sleep(0.25)
    if ready:
        time.sleep(0.4)
    html = session._evaluate("document.documentElement.outerHTML") or ""
    return html, ("" if html else "empty_dom")


def mall_store_goods(store_id, session=None, cancel_check=None, scroll_rounds=2, timeout=25):
    """Browse one 多多买菜 store: first screen plus a few scroll rounds.

    Returns {status, items, storeName, hasMore, message}.  This is a *browse*,
    not a full-store search: the H5 page only exposes its first screen.
    """
    global _LAST_READ_AT
    store_id = re.sub(r"\D", "", str(store_id or ""))
    if not store_id:
        return {"status": "invalid_store", "items": [], "storeName": "",
                "message": "门店 store_id 无效。"}
    if not _READ_LOCK.acquire(blocking=False):
        return {"status": "busy", "items": [], "storeName": "",
                "message": "正在读取上一条链接，请稍候再试。"}
    own_session = False
    try:
        if not _throttle(cancel_check):
            return {"status": "cancelled", "items": [], "storeName": "", "message": "已取消。"}
        if session is None:
            try:
                session = BrowserSession(timeout=timeout).start()
            except RuntimeError as exc:
                return {"status": "browser_error", "items": [], "storeName": "",
                        "message": str(exc)}
            own_session = True
        url = MALL_LIST_URL.format(store_id=store_id)
        try:
            html, error = _fetch_store_html(session, url, timeout, cancel_check=cancel_check)
        except (ConnectionError, OSError, ValueError) as exc:
            return {"status": "session_error", "items": [], "storeName": "",
                    "message": str(exc)}
        if error == CANCELLED:
            return {"status": "cancelled", "items": [], "storeName": "", "message": "已取消。"}
        if error == "rate_limited":
            return {"status": "rate_limited", "items": [], "storeName": "",
                    "message": "拼多多返回 429（请求过多），请稍后再试。"}
        if error == "blocked":
            return {"status": "blocked", "items": [], "storeName": "",
                    "message": "拼多多拒绝了门店页请求（401/403），请重新登录后再试。"}
        if error:
            return {"status": "browser_error", "items": [], "storeName": "", "message": error}
        parsed = parse_mall_goods(html)
        merged = {item["goodsId"]: item for item in parsed["items"]}
        store_name = parsed["storeName"]
        for _ in range(max(0, int(scroll_rounds or 0))):
            before = len(merged)
            try:
                session._evaluate(
                    "(()=>{window.scrollTo(0,document.body.scrollHeight);"
                    "const b=document.body;b&&(b.scrollTop=b.scrollHeight);return 1})()")
            except Exception:  # noqa: BLE001
                break
            time.sleep(0.9)
            try:
                more_html = session._evaluate("document.documentElement.outerHTML") or ""
            except Exception:  # noqa: BLE001
                break
            more = parse_mall_goods(more_html)
            if more["storeName"]:
                store_name = more["storeName"]
            for item in more["items"]:
                merged.setdefault(item["goodsId"], item)
            if len(merged) == before:
                break
        items = list(merged.values())
        if not items:
            text = visible_text(html)
            if not text.strip():
                return {"status": "empty_page", "items": [], "storeName": store_name,
                        "message": "门店页没有返回内容，请先登录或稍后重试。"}
            return {"status": status_for(text), "items": [], "storeName": store_name,
                    "message": "没有找到门店在售商品，可能需要登录、安全验证或该门店不可用。",
                    "textPreview": text[:300]}
        return {"status": "ok", "items": items, "storeName": store_name,
                "hasMore": bool(parsed.get("hasMore")),
                "message": "仅展示门店在售首屏（约 5–15 条），未命中可换关键词或手动加链接。"}
    finally:
        if own_session and session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
        _LAST_READ_AT = time.time()
        _READ_LOCK.release()


def main_result(url, final_url, html):
    prices, range_min, range_max = _scan_prices(flat_text(html), _price_body(html))
    dom_min, dom_max = dom_price_range(html)
    if dom_min is not None and (range_min is None or abs(dom_max - range_max) > 0.001):
        range_min, range_max = dom_min, dom_max
    price, price_type = effective_price(prices)
    text = visible_text(html)
    return {
        "status": "price_read" if price is not None else status_for(text),
        "sourceType": "main_goods",
        "url": safe_url(url),
        "goodsId": goods_id(url, html, final_url),
        "title": title_from_html(html),
        "prices": prices,
        "price": price,
        "priceType": price_type,
        "rangeMin": range_min,
        "rangeMax": range_max,
        "textPreview": text[:400],
        "capturedAt": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------- browser side
def profile_dir():
    """Local Chromium profile used only for the user's own Pinduoduo login."""
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData/Local")
        return Path(root) / "零售通" / "price-browser"
    if os.uname().sysname == "Darwin":
        return Path.home() / "Library/Application Support/零售通/price-browser"
    return Path.home() / ".local/share/零售通/price-browser"


_LOGIN_PROCESS = None
_LOGIN_LOCK = threading.RLock()
_LOGIN_PID_NAME = "price-browser-login.pid"


def _login_pid_path() -> Path:
    return profile_dir().parent / _LOGIN_PID_NAME


def _profile_in_use(directory: Path) -> bool:
    lock = directory / "SingletonLock"
    if lock.exists() or lock.is_symlink():
        return True
    if os.name == "nt":
        # Windows Chrome does not create SingletonLock. The app remembers the
        # login window it launched; while it lives the profile is not copyable.
        if _LOGIN_PROCESS is not None and _LOGIN_PROCESS.poll() is None:
            return True
        try:
            return _login_pid_path().exists()
        except OSError:
            return False
    return False


def _tracked_login_process():
    """Return only our live Popen with this exact dedicated profile argument."""
    process = _LOGIN_PROCESS
    if process is None or process.poll() is not None:
        return None
    args = getattr(process, "args", None)
    if not isinstance(args, (list, tuple)):
        return None
    profiles = [str(arg).split("=", 1)[1].strip('"') for arg in args
                if str(arg).startswith("--user-data-dir=")]
    expected = os.path.normcase(os.path.abspath(str(profile_dir())))
    if len(profiles) != 1 or os.path.normcase(os.path.abspath(profiles[0])) != expected:
        return None
    return process


def close_login_browser(timeout=6.0, *, tracked_process=None):
    with _LOGIN_LOCK:
        return _close_login_browser_locked(timeout, tracked_process=tracked_process)


def _close_login_browser_locked(timeout=6.0, *, tracked_process=None):
    """Gracefully close only the dedicated login window this app launched."""
    global _LOGIN_PROCESS
    process = _LOGIN_PROCESS
    if os.name == "nt" and _tracked_login_process() is None:
        return False
    if tracked_process is not None and _tracked_login_process() is not tracked_process:
        return False
    pid = None
    if process is not None and process.poll() is None:
        pid = process.pid
    if pid is None:
        if os.name == "nt" or tracked_process is not None:
            return False
        try:
            raw = _login_pid_path().read_text(encoding="ascii").strip()
            pid = int(raw) if raw else None
        except (OSError, ValueError):
            pid = None
    if pid is None:
        return False
    # Never kill a recycled PID: only proceed when it is still chrome.exe.
    try:
        listing = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/FO", "CSV", "/NH"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8)
        if b"chrome.exe" not in listing.stdout.lower():
            try:
                _login_pid_path().unlink()
            except OSError:
                pass
            if _LOGIN_PROCESS is process:
                _LOGIN_PROCESS = None
            return False
    except Exception:
        pass
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=8)
    except Exception:
        pass
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process is not None and process.poll() is not None:
            break
        time.sleep(0.25)
    if process is not None and process.poll() is None:
        try:
            subprocess.run(["taskkill", "/F", "/PID", str(pid), "/T"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=8)
        except Exception:
            pass
    try:
        _login_pid_path().unlink()
    except OSError:
        pass
    if _LOGIN_PROCESS is process:
        _LOGIN_PROCESS = None
    time.sleep(0.8)  # let Chrome flush the cookie database
    return True


def _copy_profile(source: Path, target: Path):
    """Copy a login profile, skipping cache files and files Chrome holds open.

    Windows Chrome keeps session tabs and GPU caches open with no sharing, so
    plain copytree aborts on them; the cookies and ``Local State`` (the key
    that decrypts them) copy fine and are all the reader needs.
    """
    target.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(source):
        dirs[:] = [name for name in dirs if name not in PROFILE_CACHE_DIRS]
        relative = Path(root).relative_to(source)
        (target / relative).mkdir(parents=True, exist_ok=True)
        for name in files:
            if name in PROFILE_CACHE_DIRS:
                continue
            try:
                shutil.copy2(Path(root) / name, target / relative / name)
            except OSError:
                continue


@contextmanager
def _browser_profile(directory: Path, force_copy=False):
    """Use the saved login profile; if the login window holds it, read a copy."""
    directory.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        if force_copy or _profile_in_use(directory):
            temporary = Path(tempfile.mkdtemp(prefix="retail-price-profile-"))
            target = temporary / "profile"
            try:
                _copy_profile(directory, target)
            except (OSError, shutil.Error) as exc:
                raise RuntimeError("无法复制专用浏览器会话（浏览器可能正被占用）：%s" % exc) from exc
            # Chrome locks Cookies while the login window is open; the file copy
            # silently skips it, which looks like "not logged in". Close only our
            # login window, then copy again with the session included.
            if cookie_files(directory) and not cookie_files(target):
                close_login_browser()
                shutil.rmtree(temporary, ignore_errors=True)
                temporary = Path(tempfile.mkdtemp(prefix="retail-price-profile-"))
                target = temporary / "profile"
                try:
                    _copy_profile(directory, target)
                except (OSError, shutil.Error) as exc:
                    raise RuntimeError("无法复制专用浏览器会话（浏览器可能正被占用）：%s" % exc) from exc
            for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
                entry = target / name
                if entry.is_symlink() or entry.exists():
                    try:
                        entry.unlink()
                    except OSError:
                        pass
            yield target
        else:
            yield directory
    finally:
        if temporary is not None:
            shutil.rmtree(temporary, ignore_errors=True)


def chrome_path():
    candidates = [os.environ.get("RETAIL_LINK_CHROME", "")]
    if os.name == "nt":
        for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
            if root:
                candidates.append(str(Path(root) / "Google/Chrome/Application/chrome.exe"))
                candidates.append(str(Path(root) / "Chromium/Application/chrome.exe"))
    candidates += [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
    ]
    return next((path for path in candidates if path and Path(path).is_file()), None)


def _terminate(process):
    try:
        if os.name != "nt":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                try:
                    process.kill()
                except OSError:
                    pass
        else:
            process.kill()
    except OSError:
        pass
    try:
        process.communicate(timeout=5)
    except Exception:
        pass


def dump_dom(url, timeout=60, cancel_check=None):
    chrome = chrome_path()
    if not chrome:
        return "", "未找到 Google Chrome 或 Chromium，请先安装或设置 RETAIL_LINK_CHROME。"
    command = [
        chrome, "--headless=new", "--disable-gpu", "--no-first-run",
        "--no-default-browser-check", "--disable-extensions", "--mute-audio",
        "--hide-scrollbars", "--window-size=430,932",
        f"--virtual-time-budget={VIRTUAL_TIME_BUDGET_MS}", "--dump-dom",
        f"--user-agent={MOBILE_UA}",
    ]
    try:
        context = _browser_profile(profile_dir())
        profile = context.__enter__()
    except (OSError, RuntimeError) as exc:
        return "", f"无法准备浏览器会话：{exc}"
    try:
        try:
            process = subprocess.Popen(
                command + [f"--user-data-dir={profile}", url],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                start_new_session=(os.name != "nt"),
            )
        except OSError as exc:
            return "", f"浏览器无法启动：{exc}"
        deadline = time.time() + timeout
        while True:
            if cancel_check is not None and cancel_check():
                _terminate(process)
                return "", CANCELLED
            remaining = deadline - time.time()
            if remaining <= 0:
                _terminate(process)
                return "", f"浏览器读取超时（{timeout} 秒），页面可能未渲染完成。"
            try:
                output, errors = process.communicate(timeout=min(0.3, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
    finally:
        try:
            context.__exit__(None, None, None)
        except Exception:
            pass
    html = output.decode("utf-8", "replace")
    if not html.strip():
        tail = errors.decode("utf-8", "replace").strip()[-300:]
        return "", "浏览器没有返回页面。" + (f" {tail}" if tail else "")
    return html, ""


def cookie_files(directory: Path):
    """Chrome's cookie DB, whichever profile layout the installed Chrome uses.

    Chrome keeps it in ``Default/Network/Cookies`` on current Windows builds
    (older and some macOS builds use ``Default/Cookies``), so a fixed path
    reports "not logged in" even though the profile is signed in.
    """
    candidates = [directory / "Default" / "Network" / "Cookies", directory / "Default" / "Cookies"]
    try:
        candidates += list(directory.glob("*/Network/Cookies")) + list(directory.glob("*/Cookies"))
    except OSError:
        pass
    found = []
    for path in candidates:
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size > 0:
            found.append((stat.st_mtime, path))
    return found


# Cookies that only appear after a real Pinduoduo sign-in. Device identifiers
# such as ``api_uid`` are written for anonymous visitors and must NOT count as a
# login, otherwise simply opening the login window would look "already logged in".
_PDD_COOKIE_DOMAINS = ("yangkeduo.com", "pinduoduo.com")
_PDD_AUTH_COOKIE_NAMES = {
    "pddaccesstoken", "pdd_access_token", "pdd_user_id", "pdd_user_id_2",
}


def _row_is_pdd_login(host, name):
    host = (host or "").lower()
    name = (name or "").strip().lower()
    host = host.lstrip(".").rstrip(".")
    if not any(host == domain or host.endswith("." + domain) for domain in _PDD_COOKIE_DOMAINS):
        return False
    return name in _PDD_AUTH_COOKIE_NAMES or name.startswith("pdd_user_id")


def _read_cookie_rows(path):
    """Return ``(host_key, name)`` rows from a Chrome cookie DB, or None if unreadable.

    Only cookie *names* are inspected; values are never read or returned. Chrome
    may hold the live DB open, so a temporary copy is tried first, then a direct
    read-only connection. Any failure yields ``None`` so the caller can fall back.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="retail-cookie-") as tmp:
            copy = Path(tmp) / "Cookies"
            for attempt in range(4):
                try:
                    shutil.copyfile(path, copy)
                    break
                except OSError:
                    if attempt == 3:
                        raise
                    time.sleep(0.2 * (attempt + 1))
            conn = sqlite3.connect(str(copy), timeout=2)
            try:
                return [(row[0], row[1]) for row in conn.execute("SELECT host_key, name FROM cookies")]
            finally:
                conn.close()
    except Exception:
        pass
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            return [(row[0], row[1]) for row in conn.execute("SELECT host_key, name FROM cookies")]
        finally:
            conn.close()
    except Exception:
        return None


def session_status():
    """Report whether a real Pinduoduo login is saved (never reads cookie values).

    A saved cookie DB alone is not proof of a login: Chrome creates a non-empty
    Cookies file the moment the login window opens. When the DB can be inspected
    we require an actual Pinduoduo auth cookie. Windows may lock a live cookie
    DB: report it as unverified until the user explicitly confirms the login.
    Other platforms retain the existing unreadable-DB fallback.
    """
    directory = profile_dir()
    found = cookie_files(directory)
    if not found:
        return {"present": False, "lastActivityAt": None, "path": str(directory)}
    newest = max(mtime for mtime, _ in found)
    last = datetime.fromtimestamp(newest, timezone.utc).isoformat(timespec="seconds")
    authenticated = None
    for _, path in sorted(found, key=lambda item: item[0], reverse=True):
        rows = _read_cookie_rows(path)
        if rows is None:
            continue
        authenticated = any(_row_is_pdd_login(host, name) for host, name in rows)
        break
    if authenticated is None:
        if os.name == "nt":
            return {"present": False, "unverified": True,
                    "lastActivityAt": last, "path": str(directory)}
        authenticated = True
    return {"present": authenticated, "lastActivityAt": last, "path": str(directory)}


def verify_session():
    """Explicit confirmation may close only this backend's tracked login window."""
    with _LOGIN_LOCK:
        status = session_status()
        if os.name == "nt" and status.get("unverified"):
            process = _tracked_login_process()
            if process is not None:
                close_login_browser(tracked_process=process)
                status = session_status()
        return status


def clear_session():
    """Delete only the saved browser login; product rows and price history stay."""
    directory = profile_dir()
    existed = directory.exists()
    if existed:
        shutil.rmtree(directory, ignore_errors=True)
    return {"cleared": existed, "path": str(directory)}


def open_login_window(url=""):
    """Open the saved profile in a normal browser window for QR login."""
    chrome = chrome_path()
    if not chrome:
        raise ValueError("未找到 Google Chrome 或 Chromium。")
    target = "https://mobile.yangkeduo.com/"
    if url:
        parsed = urlsplit(str(url))
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
            raise ValueError("只能在专用浏览器打开拼多多链接。")
        target = str(url)
    directory = profile_dir()
    directory.mkdir(parents=True, exist_ok=True)
    global _LOGIN_PROCESS
    with _LOGIN_LOCK:
        previous = _tracked_login_process()
        launched = subprocess.Popen(
            [chrome, f"--user-data-dir={directory}", "--no-first-run", "--no-default-browser-check", target],
            start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        # Chrome can forward a second open request to the existing profile and
        # exit immediately. Keep the original live handle for explicit verify.
        _LOGIN_PROCESS = previous if previous is not None and previous.poll() is None else launched
        try:
            _login_pid_path().write_text(str(_LOGIN_PROCESS.pid), encoding="ascii")
        except OSError:
            pass
    return {"opened": True, "url": target}


READY_JS = (
    "(()=>{try{const b=document.body;const t=b?b.innerText:'';"
    "return (!!document.querySelector('.goods-container-v2')&&(t.indexOf('\u00a5')>=0||t.indexOf('\uffe5')>=0))"
    "||t.indexOf('\u7acb\u5373\u52a0\u8d2d')>=0||t.indexOf('\u81ea\u63d0\u70b9')>=0"
    "||t.indexOf('\u624b\u673a\u767b\u5f55')>=0||t.indexOf('\u5b89\u5168\u9a8c\u8bc1')>=0"
    "||t.indexOf('\u5546\u54c1\u5df2\u552e\u7f44')>=0||t.indexOf('\u5546\u54c1\u4e0d\u5b58\u5728')>=0"
    "||t.indexOf('\u5df2\u4e0b\u67b6')>=0;"
    "}catch(e){return false}})()"
)
SETTLE_SECONDS = 0.8


class _WebSocket:
    """Minimal RFC6455 client, enough for the Chrome DevTools protocol."""

    def __init__(self, url, timeout=10):
        _, rest = url.split("://", 1)
        hostport, path = rest.split("/", 1)
        host, port = hostport.rsplit(":", 1)
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ).encode())
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("websocket handshake closed")
            data += chunk
        if b" 101 " not in data.split(b"\r\n", 1)[0]:
            raise ConnectionError("websocket handshake rejected")
        self.buf = data.split(b"\r\n\r\n", 1)[1]
        self.events = []

    def _read(self, size):
        while len(self.buf) < size:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("websocket closed")
            self.buf += chunk
        out, self.buf = self.buf[:size], self.buf[size:]
        return out

    def send(self, payload):
        raw = json.dumps(payload).encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(raw)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack("!H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", length)
        self.sock.sendall(bytes(header) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(raw)))

    def recv(self):
        while True:
            first, second = self._read(2)
            opcode, length = first & 0x0F, second & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read(8))[0]
            data = self._read(length)
            if opcode == 0x1:
                message = json.loads(data)
                if message.get("method"):
                    self.events.append(message)
                    if len(self.events) > 800:
                        del self.events[:200]
                    continue
                return message
            if opcode == 0x8:
                raise ConnectionError("websocket closed")
            if opcode == 0x9:  # ping -> pong
                self.sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4))

    def call(self, message_id, method, params=None):
        self.send({"id": message_id, "method": method, "params": params or {}})
        while True:
            message = self.recv()
            if message.get("id") == message_id:
                return message

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class BrowserSession:
    """One Chrome instance reused for a whole refresh job.

    Chrome's ``--dump-dom`` only returns after the load event (20s on PDD).
    Driving it over CDP lets us snapshot as soon as the price exists (~2s).
    """

    def __init__(self, timeout=10):
        self.timeout = timeout
        self.process = None
        self.ws = None
        self.context = None
        self._message_id = 0

    def start(self):
        chrome = chrome_path()
        if not chrome:
            raise RuntimeError("未找到 Google Chrome 或 Chromium。")
        directory = profile_dir()
        try:
            self._launch(chrome, directory)
        except RuntimeError:
            self.close()
            # An open login window (or another Chrome instance) makes the first
            # launch attach to it without exposing DevTools. Retry from a copy.
            if not directory.is_dir():
                raise
            self._launch(chrome, directory, force_copy=True)
        return self

    def _launch(self, chrome, directory, force_copy=False):
        self.context = _browser_profile(directory, force_copy=force_copy)
        profile = self.context.__enter__()
        try:
            self.process = subprocess.Popen(
                [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                 "--disable-extensions", "--mute-audio", "--hide-scrollbars", "--window-size=430,932",
                 "--remote-debugging-port=0", f"--user-agent={MOBILE_UA}",
                 f"--user-data-dir={profile}", "about:blank"],
                stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, start_new_session=True,
            )
            endpoint = None
            deadline = time.time() + 15
            while time.time() < deadline:
                line = self.process.stderr.readline()
                if not line:
                    if self.process.poll() is not None:
                        break
                    continue
                text = line.decode("utf-8", "replace")
                if "DevTools listening on" in text:
                    endpoint = text.split("DevTools listening on", 1)[1].strip()
                    break
            if not endpoint:
                raise RuntimeError("浏览器调试端口未就绪。")
            port = endpoint.split("://", 1)[1].split("/", 1)[0].rsplit(":", 1)[1]
            targets = json.loads(urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5).read())
            page = next((item for item in targets if item.get("type") == "page"), None)
            if not page:
                raise RuntimeError("浏览器没有可用的页面。")
            self.ws = _WebSocket(page["webSocketDebuggerUrl"])
            self._call("Page.enable")
            self._call("Runtime.enable")
            self._call("Network.enable")
        except Exception:
            self.close()
            raise

    def _call(self, method, params=None):
        self._message_id += 1
        return self.ws.call(self._message_id, method, params)

    def _evaluate(self, expression):
        result = self._call("Runtime.evaluate", {"expression": expression, "returnByValue": True})
        return (result.get("result") or {}).get("result", {}).get("value")

    def _network_verdict(self):
        """Watch the goods-detail API; 429 means PDD is throttling this client."""
        for event in self.ws.events:
            if event.get("method") != "Network.responseReceived":
                continue
            params = event.get("params") or {}
            response = params.get("response") or {}
            target = str(response.get("url") or "")
            if "goods_detail" not in target:
                continue
            status = int(response.get("status") or 0)
            if status == 429:
                return "rate_limited"
            if status in (401, 403):
                return "blocked"
        return ""

    def fetch(self, url, cancel_check=None):
        if not self.ws:
            return "", "session_closed"
        self.ws.events.clear()
        try:
            self._call("Page.navigate", {"url": url})
            deadline = time.time() + self.timeout
            ready = False
            while time.time() < deadline:
                if cancel_check is not None and cancel_check():
                    return "", CANCELLED
                verdict = self._network_verdict()
                if verdict:
                    return "", verdict
                try:
                    if self._evaluate(READY_JS):
                        ready = True
                        break
                except Exception:  # noqa: BLE001 - page may be mid-navigation
                    pass
                time.sleep(0.25)
            # Even when the placeholder text shows up first, the throttling
            # response lands a moment later; poll for it before deciding.
            grace_until = time.time() + 1.2
            while time.time() < grace_until:
                verdict = self._network_verdict()
                if verdict:
                    return "", verdict
                try:
                    self._evaluate("1")
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(0.1)
            if ready:
                settle_deadline = time.time() + SETTLE_SECONDS
                while time.time() < settle_deadline:
                    if cancel_check is not None and cancel_check():
                        return "", CANCELLED
                    time.sleep(0.1)
            verdict = self._network_verdict()
            if verdict:
                return "", verdict
            if cancel_check is not None and cancel_check():
                return "", CANCELLED
            html = self._evaluate("document.documentElement.outerHTML") or ""
            return html, ("" if html else "empty_dom")
        except (ConnectionError, OSError, ValueError) as exc:
            return "", f"session_error: {exc}"

    def close(self):
        if self.ws:
            self.ws.close()
            self.ws = None
        if self.process is not None:
            try:
                _terminate(self.process)
            except Exception:  # noqa: BLE001
                pass
            self.process = None
        if self.context is not None:
            try:
                self.context.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
            self.context = None


def _throttle(cancel_check=None):
    global _LAST_READ_AT
    deadline = time.time() + max(0.0, MIN_INTERVAL_SECONDS - (time.time() - _LAST_READ_AT))
    while True:
        if cancel_check is not None and cancel_check():
            return False
        remaining = deadline - time.time()
        if remaining <= 0:
            return True
        time.sleep(min(0.1, remaining))


def _payload(status, source_type, url, **extra):
    value = {
        "status": status,
        "sourceType": source_type,
        "url": safe_url(url),
        "capturedAt": datetime.now(timezone.utc).isoformat(),
    }
    value.update(extra)
    return value


def read_url(value, timeout=30, cancel_check=None, session=None):
    global _LAST_READ_AT
    url = validate_url(value)
    is_mall = urlsplit(url).path == "/ywgnpxpt.html"
    source_type = "mall_store" if is_mall else "main_goods"
    if is_mall:
        url = _drop_param(url, "_p_page")
    if not _READ_LOCK.acquire(blocking=False):
        return _payload("busy", source_type, url, message="正在读取上一条链接，请稍候再试。")
    try:
        if not _throttle(cancel_check):
            return _payload("cancelled", source_type, url, message="已取消。")
        if cancel_check is not None and cancel_check():
            return _payload("cancelled", source_type, url, message="已取消。")
        final_url = "" if is_mall else resolve_final_url(url)
        try:
            if session is not None:
                html, error = session.fetch(url, cancel_check=cancel_check)
                if error == "session_closed" or str(error).startswith("session_error"):
                    session = None
                    html, error = dump_dom(url, timeout=timeout, cancel_check=cancel_check)
            else:
                html, error = dump_dom(url, timeout=timeout, cancel_check=cancel_check)
        except RuntimeError as exc:
            return _payload("browser_error", source_type, url, message=str(exc))
        if error == CANCELLED:
            return _payload("cancelled", source_type, url, message="已取消。")
        if error == "rate_limited":
            return _payload("rate_limited", source_type, url,
                            message="拼多多返回 429（请求过多），当前浏览器会话被限流，请等待一段时间再更新。")
        if error == "blocked":
            return _payload("blocked", source_type, url,
                            message="拼多多拒绝了商品详情请求（401/403），请重新登录后再试。")
        if error:
            return _payload("browser_error", source_type, url, message=error)
        if is_mall:
            result = mall_result(url, html)
            if result:
                return result
            text = visible_text(html)
            if not text.strip():
                return _payload("empty_page", source_type, url,
                                message="门店页没有返回内容，请先在专用浏览器登录或稍后重试。")
            return _payload(status_for(text), source_type, url,
                            message="没有找到门店商品数据，可能需要登录、安全验证或当前门店不可用。",
                            textPreview=text[:400])
        result = main_result(url, final_url, html)
        if result["status"] == "price_read" and not result["title"]:
            result["message"] = "已读到价格，但没有解析到标题（页面结构可能已变化）。"
        return result
    finally:
        _LAST_READ_AT = time.time()
        _READ_LOCK.release()


# ------------------------------------------------------- 到手价（确认订单读取）
def _order_js(session, expression, attempts=30, delay=0.5, predicate=None):
    """Evaluate JS until predicate(value) is true or attempts run out."""
    value = None
    for _ in range(attempts):
        try:
            value = session._evaluate(expression)
        except Exception:  # noqa: BLE001 - page may be mid-navigation
            value = None
        if predicate is None or predicate(value):
            return value
        time.sleep(delay)
    return value


_ADD_CART_JS = r"""
(function(){
  var T = %s;
  function grams(s){s=(s||'').replace(/[\s|，,。:：()（）【】\[\]\-]/g,'');var a=[];for(var i=0;i<s.length-1;i++)a.push(s.slice(i,i+2));return a;}
  var tg=grams(T), best=null, bestScore=0;
  var els=[].slice.call(document.querySelectorAll('[aria-label]'));
  for (var i=0;i<els.length;i++){
    var l=els[i].getAttribute('aria-label')||'';
    if(l.indexOf('加入购物车')<0) continue;
    if(l.indexOf('已加入购物车')>=0) continue;
    var sc=0; for(var j=0;j<tg.length;j++){ if(l.indexOf(tg[j])>=0) sc++; }
    if(sc>bestScore){bestScore=sc;best=els[i];}
  }
  var need=Math.max(5, Math.ceil(tg.length*0.5));
  if(!best || bestScore<need) return 'NOTFOUND:'+bestScore+'/'+need;
  best.click();
  return 'OK:'+bestScore;
})()
"""


def _find_click_js(label, contains=None, exclude=None):
    return r"""
(function(){
  var els=[].slice.call(document.querySelectorAll('[aria-label]'));
  for (var i=0;i<els.length;i++){
    var l=els[i].getAttribute('aria-label')||'';
    if(l.indexOf(%s)<0) continue;
    %s
    %s
    els[i].click();
    return 'OK';
  }
  return 'NOTFOUND';
})()
""" % (json.dumps(label),
        ("if(l.indexOf(%s)>=0) continue;" % json.dumps(exclude)) if exclude else "",
        ("if(l.indexOf(%s)<0) continue;" % json.dumps(contains)) if contains else "")


_CART_COUNT_JS = r"""
(function(){
  // Sum per-item cart quantities ("共N件，已加入购物车"); robust to the cart
  // bar text changing. Empty cart => 0.
  var total=0, seen={};
  [].slice.call(document.querySelectorAll('[aria-label]')).forEach(function(e){
    var l=e.getAttribute('aria-label')||'';
    var m=l.match(/共(\d+)件，已加入购物车/);
    if(m){ var key=l.split('，')[0]; if(seen[key])return; seen[key]=1; total+=parseInt(m[1],10); }
  });
  return total;
})()
"""


_ORDER_AMOUNTS_JS = r"""
(function(){
  var out={final:null,discount:null};
  var btn=[].slice.call(document.querySelectorAll('[aria-label]')).filter(function(e){var l=e.getAttribute('aria-label')||'';return l.indexOf('立即支付')>=0;})[0];
  if(btn){var m=(btn.getAttribute('aria-label')||'').match(/当前共([\d.]+)元/);if(m)out.final=parseFloat(m[1]);}
  var dec=document.querySelector('.turv4');
  if(!dec){dec=[].slice.call(document.querySelectorAll('[role=button]')).filter(function(e){return (e.innerText||'').indexOf('已减')>=0;})[0];}
  if(dec){var mm=(dec.innerText||'').match(/¥\s*([\d.]+)/);if(mm)out.discount=parseFloat(mm[1]);}
  return JSON.stringify(out);
})()
"""


_TITLE_REMOVE_JS = r"""
(function(){
  var T = %s;
  function grams(s){s=(s||'').replace(/[\s|，,。:：()（）【】\[\]\-]/g,'');var a=[];for(var i=0;i<s.length-1;i++)a.push(s.slice(i,i+2));return a;}
  var tg=grams(T), done=false;
  [].slice.call(document.querySelectorAll('[aria-label]')).forEach(function(e){
    var l=e.getAttribute('aria-label')||'';
    if(l.indexOf('移除')<0) return;
    var sc=0; for(var j=0;j<tg.length;j++){ if(l.indexOf(tg[j])>=0) sc++; }
    if(sc>=4){ e.click(); done=true; }
  });
  return done;
})()
"""


def read_order_prices(product, session=None, cancel_check=None, timeout=15):
    """Read 标价(原价)/专场优惠/到手价 from the *order confirmation* page.

    Flow: open mall store -> add the target item to cart (cart must be empty) ->
    open cart -> 去支付 -> read the confirmation page's amounts -> remove item.
      price         = 到手价 (freshOrderAmount)
      originalPrice = 标价 (selectPrice)
      discount      = 优惠 (totalDiscountAmount)
    """
    url = _drop_param(validate_url(product.get("url") or ""), "_p_page")
    title = str(product.get("title") or "")
    own_session = session is None
    if own_session:
        session = BrowserSession(timeout=timeout).start()
    added = False

    def evaluate(expression, default=-1):
        try:
            return session._evaluate(expression)
        except Exception:  # noqa: BLE001 - page may be mid-navigation
            return default

    def wait(expression, attempts=40, delay=0.5):
        value = None
        for _ in range(attempts):
            value = evaluate(expression, default=None)
            if value:
                return value
            time.sleep(delay)
        return value

    def cart_count():
        return evaluate(_CART_COUNT_JS)

    try:
        session._call("Page.navigate", {"url": url})
        wait("(document.querySelectorAll('[aria-label]').length>10 && "
             "[].slice.call(document.querySelectorAll('[aria-label]')).filter(function(e){"
             "return (e.getAttribute('aria-label')||'').indexOf('点击加入购物车')>=0;}).length>=2)")
        time.sleep(1.2)
        if cancel_check is not None and cancel_check():
            return _payload("cancelled", "order_confirm", url, message="已取消。")
        if cart_count() not in (0, -1):
            return _payload("cart_not_empty", "order_confirm", url,
                            message="专用浏览器购物车里已有商品，无法单独结算该商品；请先清空购物车再精算。")

        clicked = evaluate(_ADD_CART_JS % json.dumps(title, ensure_ascii=False), default="")
        if not str(clicked).startswith("OK"):
            return _payload("item_not_found", "order_confirm", url,
                            message="门店页没找到该商品（标题可能已变化），无法加购。")
        added = True

        ok = False
        for _ in range(24):
            if cart_count() == 1:
                ok = True
                break
            time.sleep(0.5)
        if not ok:
            evaluate(_ADD_CART_JS % json.dumps(title, ensure_ascii=False), default="")
            for _ in range(24):
                if cart_count() == 1:
                    ok = True
                    break
                time.sleep(0.5)
        if not ok:
            return _payload("add_failed", "order_confirm", url, message="加入购物车未成功。")

        if evaluate(_find_click_js("进入购物车"), default="") != "OK":
            return _payload("checkout_failed", "order_confirm", url, message="没有找到购物车入口。")
        wait("!!(document.body && document.body.innerText.indexOf('去支付')>=0)", attempts=30)
        time.sleep(1.5)
        if evaluate(_find_click_js("点击去支付"), default="") != "OK":
            return _payload("checkout_failed", "order_confirm", url, message="没有找到去支付/结算按钮。")
        final_price = discount = None
        for _ in range(30):
            if cancel_check is not None and cancel_check():
                return _payload("cancelled", "order_confirm", url, message="已取消。")
            raw = evaluate(_ORDER_AMOUNTS_JS, default="") or ""
            try:
                amounts = json.loads(raw) if raw else {}
            except ValueError:
                amounts = {}
            if isinstance(amounts.get("final"), (int, float)) and amounts["final"] > 0:
                final_price = round(float(amounts["final"]), 2)
                discount = round(float(amounts["discount"]), 2) if isinstance(
                    amounts.get("discount"), (int, float)) else 0.0
                break
            time.sleep(0.5)
        if final_price is None:
            return _payload("order_unreadable", "order_confirm", url,
                            message="确认订单页没有读到结算金额（可能未选商品或需选自提点）。")
        original = round(final_price + (discount or 0), 2)
        return {
            "status": "price_read",
            "sourceType": "order_confirm",
            "url": safe_url(product.get("url") or ""),
            "goodsId": str(product.get("goods_id") or ""),
            "title": title,
            "priceType": "store_price",
            "price": final_price,
            "originalPrice": original,
            "discount": discount,
            "finalPrice": final_price,
            "capturedAt": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:  # noqa: BLE001
        return _payload("browser_error", "order_confirm", url, message=str(exc))
    finally:
        if added:
            for _ in range(3):
                if cart_count() in (0, -1):
                    break
                try:
                    session._call("Page.navigate", {"url": url})
                    wait("(document.querySelectorAll('[aria-label]').length>10 && "
                         "[].slice.call(document.querySelectorAll('[aria-label]')).filter(function(e){"
                         "return (e.getAttribute('aria-label')||'').indexOf('加入购物车')>=0;}).length>=2)",
                         attempts=20)
                    time.sleep(0.8)
                    evaluate(_TITLE_REMOVE_JS % json.dumps(title, ensure_ascii=False), default=None)
                    time.sleep(1.2)
                except Exception:  # noqa: BLE001
                    pass
        if own_session:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
