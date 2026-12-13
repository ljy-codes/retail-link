"""SQLite storage for the price-monitoring module.

Three concerns are deliberately separated:
* product  : what we monitor (URL / title / group / enabled)
* record   : every successful capture (rolling, newest kept)
* job      : one refresh run and its progress

A failed refresh must never erase a previously captured price; callers update
status fields through ``mark_*`` helpers that only touch what they own.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import logging
import re
import sqlite3
import threading
from pathlib import Path

PRODUCT_FAIL_STATUSES = {"invalid_url", "delisted", "parse_failed"}
DEFAULT_REGIONS = ["徐州", "南京", "苏州", "无锡", "芜湖"]
ABNORMAL_EXCLUDED = {"normal", "pending", "sold_out"}


class RegionItems(list):
    """Region detail list which still compares equal to a legacy name list."""

    def __eq__(self, other):
        if isinstance(other, list) and all(isinstance(value, str) for value in other):
            return [item.get("name") for item in self] == other
        return list.__eq__(self, other)

    def __ne__(self, other):
        return not self.__eq__(other)

    __hash__ = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS price_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_region (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  sort_order INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_store (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  region TEXT NOT NULL DEFAULT '',
  region_id INTEGER,
  name TEXT NOT NULL,
  store_id TEXT NOT NULL,
  sample_url TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_price_store_region_store
  ON price_store(region, store_id);
CREATE TABLE IF NOT EXISTS price_group (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  sort_order INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_product (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL,
  url_key TEXT NOT NULL UNIQUE,
  goods_id TEXT NOT NULL DEFAULT '',
  platform TEXT NOT NULL DEFAULT 'main',
  url_type TEXT NOT NULL DEFAULT 'goods',
  title TEXT NOT NULL DEFAULT '',
  title_source TEXT NOT NULL DEFAULT 'auto',
  store_id TEXT NOT NULL DEFAULT '',
  store_name TEXT NOT NULL DEFAULT '',
  region TEXT NOT NULL DEFAULT '',
  region_id INTEGER,
  group_id INTEGER,
  tags TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'pending',
  status_reason TEXT NOT NULL DEFAULT '',
  price REAL,
  price_type TEXT NOT NULL DEFAULT '',
  range_min REAL,
  range_max REAL,
  original_price REAL,
  promotion_discount REAL,
  sold_out INTEGER NOT NULL DEFAULT 0,
  last_checked_at TEXT,
  last_success_at TEXT,
  last_failed INTEGER NOT NULL DEFAULT 0,
  fail_count INTEGER NOT NULL DEFAULT 0,
  deleted_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_price_product_live ON price_product(deleted_at, enabled);
CREATE UNIQUE INDEX IF NOT EXISTS idx_price_product_goods
  ON price_product(platform, goods_id, store_id) WHERE goods_id <> '';
CREATE TABLE IF NOT EXISTS price_record (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id INTEGER NOT NULL,
  captured_at TEXT NOT NULL,
  price REAL,
  price_type TEXT NOT NULL DEFAULT '',
  range_min REAL,
  range_max REAL,
  original_price REAL,
  discount REAL,
  coupon_desc TEXT NOT NULL DEFAULT '',
  sold_out INTEGER NOT NULL DEFAULT 0,
  sales_text TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_price_record_product ON price_record(product_id, captured_at DESC);
CREATE TABLE IF NOT EXISTS refresh_job (
  id TEXT PRIMARY KEY,
  trigger TEXT NOT NULL,
  state TEXT NOT NULL,
  total INTEGER NOT NULL DEFAULT 0,
  done INTEGER NOT NULL DEFAULT 0,
  success INTEGER NOT NULL DEFAULT 0,
  failed INTEGER NOT NULL DEFAULT 0,
  skipped INTEGER NOT NULL DEFAULT 0,
  cancelled INTEGER NOT NULL DEFAULT 0,
  message TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL,
  finished_at TEXT,
  items TEXT NOT NULL DEFAULT '[]'
);
"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _age_hours(iso):
    try:
        moment = datetime.fromisoformat(iso)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - moment).total_seconds() / 3600
    except (TypeError, ValueError):
        return None


def _num_or_none(value):
    if value is None or value == "":
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _final_price(price, discount):
    """到手价 = 当前价(标价) − 专场促销优惠。无优惠时到手价即当前价。"""
    if isinstance(price, (int, float)):
        if isinstance(discount, (int, float)):
            return round(float(price) - float(discount), 2)
        return round(float(price), 2)
    return None


class PriceStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._lock, self._db() as conn:
            conn.executescript(SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(price_product)")}
            for name, ddl in (
                ("last_failed", "INTEGER NOT NULL DEFAULT 0"),
                ("store_name", "TEXT NOT NULL DEFAULT ''"),
                ("region", "TEXT NOT NULL DEFAULT ''"),
                ("region_id", "INTEGER"),
                ("promotion_discount", "REAL"),
                ("original_price", "REAL"),
            ):
                if name not in columns:
                    conn.execute(f"ALTER TABLE price_product ADD COLUMN {name} {ddl}")
            record_columns = {row["name"] for row in conn.execute("PRAGMA table_info(price_record)")}
            if "discount" not in record_columns:
                conn.execute("ALTER TABLE price_record ADD COLUMN discount REAL")
            if "original_price" not in record_columns:
                conn.execute("ALTER TABLE price_record ADD COLUMN original_price REAL")
            store_columns = {row["name"] for row in conn.execute("PRAGMA table_info(price_store)")}
            if "region_id" not in store_columns:
                conn.execute("ALTER TABLE price_store ADD COLUMN region_id INTEGER")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_price_store_region_id ON price_store(region_id)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_price_product_region_id ON price_product(region_id)")
            # Region monitoring needs one row per (platform, goods, store).
            index = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_price_product_goods'"
            ).fetchone()
            if index and "store_id" not in (index["sql"] or ""):
                conn.execute("DROP INDEX idx_price_product_goods")
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_price_product_goods "
                "ON price_product(platform, goods_id, store_id) WHERE goods_id <> ''"
            )
            self._migrate_stores(conn)

    # ------------------------------------------------------------- migrations
    def _migrate_stores(self, conn):
        """Region library v1 migration plus an idempotent link repair pass.

        The one-time pass imports the historical region list, registers store
        regions and backfills ``region_id``. The repair pass never creates
        stores from products, so deleting a store cannot make it reappear after
        a restart; it only fixes blank caches and duplicate store rows.
        """
        self._migrate_regions_v1(conn)
        self._repair_store_links(conn)

    def _migrate_regions_v1(self, conn):
        marker = "migration:price_regions:v1"
        done = conn.execute("SELECT value FROM price_meta WHERE key = ?", (marker,)).fetchone()
        if done:
            return
        stamp = _now()
        summary = {"regionsAdded": 0, "storesBackfilled": 0,
                   "productsBackfilled": 0, "conflictsFixed": 0,
                   "unknownProducts": 0, "conflicts": []}
        rows = {row["name"]: row["id"] for row in conn.execute("SELECT id, name FROM price_region")}

        def add_region(name, order):
            name = str(name or "").strip()[:20]
            if not name or name in rows:
                return False
            cursor = conn.execute(
                "INSERT INTO price_region(name, sort_order, created_at, updated_at) VALUES(?,?,?,?)",
                (name, order, stamp, stamp))
            rows[name] = cursor.lastrowid
            summary["regionsAdded"] += 1
            return True

        # 1) Historical region list from price_meta, otherwise the defaults.
        raw = conn.execute("SELECT value FROM price_meta WHERE key = 'regions'").fetchone()
        seed = None
        if raw:
            try:
                seed = json.loads(raw["value"])
            except (TypeError, ValueError):
                seed = None
        if not isinstance(seed, list):
            seed = list(DEFAULT_REGIONS)
        order = 10
        for value in seed:
            if add_region(value, order):
                order += 10

        # 2) Store regions that were not in the list.
        for row in conn.execute(
                "SELECT DISTINCT region FROM price_store WHERE region <> '' ORDER BY region").fetchall():
            if add_region(row["region"], order):
                order += 10

        # 3) Backfill stores.
        for row in conn.execute("SELECT id, region FROM price_store").fetchall():
            region_id = rows.get((row["region"] or "").strip())
            if region_id:
                conn.execute("UPDATE price_store SET region_id = ? WHERE id = ?", (region_id, row["id"]))
                summary["storesBackfilled"] += 1

        # 4) Backfill products: mall products follow their known store.
        for row in conn.execute(
                "SELECT id, platform, store_id, region FROM price_product").fetchall():
            name = (row["region"] or "").strip()
            store = None
            if row["platform"] == "mall" and row["store_id"]:
                store = conn.execute(
                    "SELECT region_id, region FROM price_store WHERE store_id = ? ORDER BY id LIMIT 1",
                    (row["store_id"],)).fetchone()
            region_id = None
            if store and store["region_id"]:
                region_id = store["region_id"]
                store_name = (store["region"] or "").strip()
                if name and store_name and name != store_name:
                    summary["conflictsFixed"] += 1
                    summary["conflicts"].append({
                        "productId": row["id"], "oldRegion": name, "storeRegion": store_name})
                name = store_name
            elif name:
                region_id = rows.get(name)
            if region_id:
                conn.execute(
                    "UPDATE price_product SET region_id = ?, region = ? WHERE id = ?",
                    (region_id, name, row["id"]))
                summary["productsBackfilled"] += 1
            else:
                conn.execute(
                    "UPDATE price_product SET region_id = NULL, region = ? WHERE id = ?",
                    (name, row["id"]))
                summary["unknownProducts"] += 1

        conn.execute(
            "INSERT INTO price_meta(key, value) VALUES('region_migration_summary', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(summary, ensure_ascii=False),))
        conn.execute(
            "INSERT INTO price_meta(key, value) VALUES(?, '1') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (marker,))
        logging.info("price_regions v1 迁移完成：%s", summary)

    def _repair_store_links(self, conn):
        """Idempotent: dedupe stores, keep caches in sync, never rebuild stores."""
        seen, duplicates = {}, []
        for row in conn.execute(
                "SELECT id, region, name, store_id FROM price_store ORDER BY id").fetchall():
            store_id = row["store_id"] or ""
            if store_id in seen:
                duplicates.append(dict(row))
                conn.execute("DELETE FROM price_store WHERE id = ?", (row["id"],))
            else:
                seen[store_id] = row["id"]
        if duplicates:
            for row in duplicates:
                logging.warning(
                    "price_store 迁移：store_id %s 重复，保留最早一条，跳过 id=%s（%s · %s）",
                    row["store_id"], row["id"], row["region"], row["name"])
            conn.execute(
                "INSERT INTO price_meta(key, value) VALUES('store_migration_duplicates', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(duplicates, ensure_ascii=False),))
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_price_store_store ON price_store(store_id)")

        # Text cache and region_id repairs for rows that already have a region.
        conn.execute(
            "UPDATE price_store SET region_id = (SELECT r.id FROM price_region r "
            " WHERE r.name = price_store.region) "
            "WHERE (region_id IS NULL) AND region <> ''")
        conn.execute(
            "UPDATE price_product SET region_id = (SELECT r.id FROM price_region r "
            " WHERE r.name = price_product.region) "
            "WHERE (region_id IS NULL) AND region <> ''")
        conn.execute(
            "UPDATE price_store SET region = (SELECT r.name FROM price_region r "
            " WHERE r.id = price_store.region_id) "
            "WHERE region_id IS NOT NULL AND region <> "
            " COALESCE((SELECT r.name FROM price_region r WHERE r.id = price_store.region_id), '')")
        conn.execute(
            "UPDATE price_product SET region = (SELECT r.name FROM price_region r "
            " WHERE r.id = price_product.region_id) "
            "WHERE region_id IS NOT NULL AND region <> "
            " COALESCE((SELECT r.name FROM price_region r WHERE r.id = price_product.region_id), '')")

        # Fill blank product regions from their known store (existing stores only).
        cursor = conn.execute(
            "UPDATE price_product SET "
            " region_id = (SELECT s.region_id FROM price_store s "
            "  WHERE s.store_id = price_product.store_id ORDER BY s.id LIMIT 1), "
            " region = (SELECT s.region FROM price_store s "
            "  WHERE s.store_id = price_product.store_id ORDER BY s.id LIMIT 1) "
            "WHERE (region IS NULL OR region = '') AND store_id <> '' "
            "AND EXISTS (SELECT 1 FROM price_store s WHERE s.store_id = price_product.store_id "
            " AND s.region <> '')")
        filled = cursor.rowcount
        conn.execute(
            "INSERT INTO price_meta(key, value) VALUES('store_migration_summary', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps({"storesAdded": 0, "productsRegionFilled": filled,
                         "storesSkipped": 0, "duplicatesDropped": len(duplicates)},
                        ensure_ascii=False),))

    def migration_summary(self):
        raw = self.get_meta("store_migration_summary", "")
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return {}

    def region_migration_summary(self):
        raw = self.get_meta("region_migration_summary", "")
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return {}

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=DELETE")
        return conn

    @contextmanager
    def _db(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def set_meta(self, key, value):
        with self._lock, self._db() as conn:
            conn.execute("INSERT INTO price_meta(key, value) VALUES(?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    def get_meta(self, key, default=""):
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT value FROM price_meta WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def cooldown_seconds(self, platform="main"):
        """Remaining seconds of a channel cooldown after a 429.

        Main-site throttling must never block 多多买菜; keep a separate key per
        platform and only fall back to the legacy key for main.
        """
        from datetime import datetime, timezone
        raw = self.get_meta(f"cooldown_until:{platform}")
        if not raw and platform == "main":
            raw = self.get_meta("cooldown_until")
        if not raw:
            return 0
        try:
            until = datetime.fromisoformat(raw)
        except ValueError:
            return 0
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        return max(0, int((until - datetime.now(timezone.utc)).total_seconds()))

    def start_cooldown(self, seconds=1800, platform="main"):
        from datetime import datetime, timedelta, timezone
        until = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds")
        self.set_meta(f"cooldown_until:{platform}", until)
        return seconds

    # ----------------------------------------------------------------- regions
    @staticmethod
    def _clean_region_name(name):
        name = str(name or "").strip()
        if not name:
            raise ValueError("请填写地区名称")
        if len(name) > 20:
            raise ValueError("地区名称最多 20 个字符")
        return name

    @staticmethod
    def _region_id_for_name(conn, name, create=False):
        name = str(name or "").strip()
        if not name:
            return None
        row = conn.execute("SELECT id FROM price_region WHERE name = ?", (name,)).fetchone()
        if row:
            return row["id"]
        if not create:
            return None
        stamp = _now()
        order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 10 FROM price_region").fetchone()[0]
        cursor = conn.execute(
            "INSERT INTO price_region(name, sort_order, created_at, updated_at) VALUES(?,?,?,?)",
            (name[:20], order, stamp, stamp))
        return cursor.lastrowid

    def _region_name(self, region_id):
        if region_id in (None, ""):
            return ""
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT name FROM price_region WHERE id = ?", (region_id,)).fetchone()
            return row["name"] if row else ""

    def regions(self):
        """Region names in display order (kept for legacy callers)."""
        with self._lock, self._db() as conn:
            rows = conn.execute(
                "SELECT name FROM price_region ORDER BY sort_order, name").fetchall()
            return [row["name"] for row in rows]

    def list_regions(self, q=""):
        keyword = str(q or "").strip()
        with self._lock, self._db() as conn:
            sql = ("SELECT r.*, "
                   " (SELECT COUNT(*) FROM price_store s WHERE s.region_id = r.id) AS store_count, "
                   " (SELECT COUNT(*) FROM price_product p WHERE p.region_id = r.id "
                   "  AND p.deleted_at IS NULL) AS product_count "
                   "FROM price_region r")
            params = []
            if keyword:
                sql += " WHERE r.name LIKE ?"
                params.append(f"%{keyword}%")
            sql += " ORDER BY r.sort_order, r.name"
            rows = conn.execute(sql, params).fetchall()
            items = [{
                "id": row["id"],
                "name": row["name"],
                "sortOrder": int(row["sort_order"] or 0),
                "storeCount": int(row["store_count"] or 0),
                "productCount": int(row["product_count"] or 0),
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
            } for row in rows]
            names = [row["name"] for row in conn.execute(
                "SELECT name FROM price_region ORDER BY sort_order, name").fetchall()]
            return {"items": RegionItems(items), "names": names}

    def get_region(self, region_id):
        regions = self.list_regions().get("items", [])
        for item in regions:
            if str(item["id"]) == str(region_id):
                return item
        return None

    def create_region(self, name, sort_order=None):
        name = self._clean_region_name(name)
        stamp = _now()
        with self._lock, self._db() as conn:
            if conn.execute("SELECT 1 FROM price_region WHERE name = ?", (name,)).fetchone():
                raise ValueError("已有同名地区")
            try:
                order = int(sort_order) if sort_order not in (None, "") else (
                    conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 10 FROM price_region").fetchone()[0])
            except (TypeError, ValueError):
                order = 0
            cursor = conn.execute(
                "INSERT INTO price_region(name, sort_order, created_at, updated_at) VALUES(?,?,?,?)",
                (name, order, stamp, stamp))
            region_id = cursor.lastrowid
        return self.get_region(region_id)

    def update_region(self, region_id, name, sort_order=None):
        name = self._clean_region_name(name)
        stamp = _now()
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM price_region WHERE id = ?", (region_id,)).fetchone()
            if row is None:
                raise ValueError("地区不存在。")
            duplicate = conn.execute(
                "SELECT id FROM price_region WHERE name = ? AND id <> ?", (name, region_id)).fetchone()
            if duplicate:
                raise ValueError("已有同名地区")
            try:
                order = int(sort_order) if sort_order not in (None, "") else int(row["sort_order"] or 0)
            except (TypeError, ValueError):
                order = int(row["sort_order"] or 0)
            conn.execute(
                "UPDATE price_region SET name = ?, sort_order = ?, updated_at = ? WHERE id = ?",
                (name, order, stamp, region_id))
            if name != row["name"]:
                conn.execute("UPDATE price_store SET region = ? WHERE region_id = ?", (name, region_id))
                conn.execute("UPDATE price_product SET region = ? WHERE region_id = ?", (name, region_id))
        return self.get_region(region_id)

    def delete_region(self, region_id):
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM price_region WHERE id = ?", (region_id,)).fetchone()
            if row is None:
                raise ValueError("地区不存在。")
            name = row["name"]
            stores = conn.execute(
                "SELECT COUNT(*) FROM price_store WHERE region_id = ? "
                "OR (region_id IS NULL AND region = ?)", (region_id, name)).fetchone()[0]
            if stores:
                raise ValueError(f"还有 {stores} 家门店使用该地区，请先处理门店。")
            products = conn.execute(
                "SELECT COUNT(*) FROM price_product WHERE (region_id = ? "
                "OR (region_id IS NULL AND region = ?)) AND deleted_at IS NULL",
                (region_id, name)).fetchone()[0]
            if products:
                raise ValueError(f"还有 {products} 个商品使用该地区，请先迁移商品。")
            conn.execute(
                "UPDATE price_product SET region_id = NULL, region = '' "
                "WHERE region_id = ? AND deleted_at IS NOT NULL", (region_id,))
            conn.execute("DELETE FROM price_region WHERE id = ?", (region_id,))
        return True

    def set_regions(self, values):
        """Legacy full-list API used by older callers/tests."""
        if not isinstance(values, list) or len(values) > 50:
            raise ValueError("地区列表格式无效或超过 50 个。")
        cleaned = []
        for value in values:
            text = str(value or "").strip()
            if not text:
                continue
            if len(text) > 20:
                raise ValueError("地区名称最多 20 个字符。")
            if text not in cleaned:
                cleaned.append(text)
        stamp = _now()
        with self._lock, self._db() as conn:
            current = conn.execute(
                "SELECT * FROM price_region ORDER BY sort_order, name").fetchall()
            keep = set(cleaned)
            for row in current:
                if row["name"] in keep:
                    continue
                stores = conn.execute(
                    "SELECT COUNT(*) FROM price_store WHERE region_id = ? "
                    "OR (region_id IS NULL AND region = ?)", (row["id"], row["name"])).fetchone()[0]
                if stores:
                    raise ValueError(f"还有 {stores} 家门店使用「{row['name']}」地区，请先处理门店。")
                products = conn.execute(
                    "SELECT COUNT(*) FROM price_product WHERE (region_id = ? "
                    "OR (region_id IS NULL AND region = ?)) AND deleted_at IS NULL",
                    (row["id"], row["name"])).fetchone()[0]
                if products:
                    raise ValueError(f"还有 {products} 个商品使用「{row['name']}」地区，请先迁移商品。")
                conn.execute(
                    "UPDATE price_product SET region_id = NULL, region = '' "
                    "WHERE region_id = ? AND deleted_at IS NOT NULL", (row["id"],))
                conn.execute("DELETE FROM price_region WHERE id = ?", (row["id"],))
            for index, name in enumerate(cleaned):
                order = (index + 1) * 10
                row = conn.execute("SELECT id FROM price_region WHERE name = ?", (name,)).fetchone()
                if row:
                    conn.execute(
                        "UPDATE price_region SET sort_order = ?, updated_at = ? WHERE id = ?",
                        (order, stamp, row["id"]))
                else:
                    conn.execute(
                        "INSERT INTO price_region(name, sort_order, created_at, updated_at)"
                        " VALUES(?,?,?,?)", (name, order, stamp, stamp))
        return cleaned

    def region_store_count(self, region):
        region = str(region or "").strip()
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT id FROM price_region WHERE name = ?", (region,)).fetchone()
            if row:
                return conn.execute(
                    "SELECT COUNT(*) FROM price_store WHERE region_id = ?", (row["id"],)).fetchone()[0]
            return conn.execute(
                "SELECT COUNT(*) FROM price_store WHERE region = ?", (region,)).fetchone()[0]

    def region_product_count(self, region):
        region = str(region or "").strip()
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT id FROM price_region WHERE name = ?", (region,)).fetchone()
            if row:
                return conn.execute(
                    "SELECT COUNT(*) FROM price_product WHERE region_id = ? AND deleted_at IS NULL",
                    (row["id"],)).fetchone()[0]
            return conn.execute(
                "SELECT COUNT(*) FROM price_product WHERE region = ? AND deleted_at IS NULL",
                (region,)).fetchone()[0]

    # ------------------------------------------------------------------ stores
    @staticmethod
    def _decorate_store(row):
        return {
            "id": row["id"],
            "region": row["region"] or "",
            "regionId": row.get("region_id"),
            "name": row["name"] or "",
            "storeId": row["store_id"] or "",
            "sampleUrl": row["sample_url"] or "",
            "productCount": int(row.get("product_count") or 0),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def stores(self, region="", q=""):
        """Configured 地区→门店 list; ``q`` matches store name or store_id."""
        with self._lock, self._db() as conn:
            sql = (
                "SELECT s.*, (SELECT COUNT(*) FROM price_product p "
                " WHERE p.store_id = s.store_id AND p.deleted_at IS NULL) AS product_count "
                "FROM price_store s"
            )
            clauses, params = [], []
            region = str(region or "").strip()
            if region:
                clauses.append("s.region = ?")
                params.append(region)
            keyword = str(q or "").strip()
            if keyword:
                clauses.append("(s.name LIKE ? OR s.store_id LIKE ?)")
                like = f"%{keyword}%"
                params += [like, like]
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY CASE WHEN s.region = '' THEN 1 ELSE 0 END, s.region, s.name, s.id"
            rows = conn.execute(sql, params).fetchall()
            return [self._decorate_store(dict(row)) for row in rows]

    def get_store(self, store_row_id):
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT s.*, (SELECT COUNT(*) FROM price_product p "
                " WHERE p.store_id = s.store_id AND p.deleted_at IS NULL) AS product_count "
                "FROM price_store s WHERE s.id = ?", (store_row_id,)).fetchone()
            return self._decorate_store(dict(row)) if row else None

    def find_store(self, store_id):
        """First configured row for a raw 门店 store_id (used by search/batch add)."""
        store_id = str(store_id or "").strip()
        if not store_id:
            return None
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT s.*, (SELECT COUNT(*) FROM price_product p "
                " WHERE p.store_id = s.store_id AND p.deleted_at IS NULL) AS product_count "
                "FROM price_store s WHERE s.store_id = ? ORDER BY s.id LIMIT 1", (store_id,)).fetchone()
            return self._decorate_store(dict(row)) if row else None

    def upsert_store(self, data):
        """Create or update a 门店配置.

        ``store_id`` is globally unique and immutable while any product row
        (including soft-deleted) references it. Region changes cascade to all
        products of the store; when live products exist the caller must pass
        ``cascadeProducts: true`` after an explicit confirmation.
        """
        name = str(data.get("name") or "").strip()[:60]
        raw_store_id = str(data.get("storeId") or data.get("store_id") or "").strip()
        sample_url = str(data.get("sampleUrl") or data.get("sample_url") or "").strip()[:500]
        if raw_store_id and not raw_store_id.isdigit():
            raise ValueError("store_id 格式无效。")
        sample_match = re.search(r"[?&]store_id=(\d+)", sample_url) if sample_url else None
        sample_store_id = sample_match.group(1) if sample_match else ""
        if raw_store_id and sample_store_id and raw_store_id != sample_store_id:
            raise ValueError("示例链接中的 store_id 与填写值不一致，请确认后重试。")
        store_id = raw_store_id or sample_store_id
        if not store_id:
            raise ValueError("请填写 store_id，或粘贴示例链接识别。")
        if len(store_id) < 5 or len(store_id) > 32 or not store_id.isdigit():
            raise ValueError("store_id 格式无效。")
        if not name:
            raise ValueError("请填写门店名称。")
        cascade = bool(data.get("cascadeProducts") or data.get("cascade_products"))
        stamp = _now()
        with self._lock, self._db() as conn:
            region_id = data.get("regionId", data.get("region_id"))
            region_row = None
            if region_id not in (None, ""):
                region_row = conn.execute(
                    "SELECT * FROM price_region WHERE id = ?", (int(region_id),)).fetchone()
                if region_row is None:
                    raise ValueError("地区不存在，请先在「地区管理」添加。")
            else:
                region_name = str(data.get("region") or "").strip()[:20]
                if not region_name:
                    raise ValueError("请选择门店所属地区。")
                region_row = conn.execute(
                    "SELECT * FROM price_region WHERE name = ?", (region_name,)).fetchone()
                if region_row is None:
                    raise ValueError("地区不存在，请先在「地区管理」添加。")
            region, region_id = region_row["name"], region_row["id"]

            row = None
            if data.get("id"):
                row = conn.execute("SELECT * FROM price_store WHERE id = ?", (int(data["id"]),)).fetchone()
                if row is None:
                    raise ValueError("门店配置不存在。")

            existing = conn.execute(
                "SELECT * FROM price_store WHERE store_id = ? ORDER BY id LIMIT 1", (store_id,)).fetchone()
            if row is not None:
                if existing is not None and existing["id"] != row["id"]:
                    raise ValueError(f"该 store_id 已归属「{existing['region']} · {existing['name']}」。")
                old_store_id = row["store_id"] or ""
                if old_store_id != store_id:
                    used = conn.execute(
                        "SELECT COUNT(*) FROM price_product WHERE store_id = ?", (old_store_id,)).fetchone()[0]
                    if used:
                        raise ValueError(
                            f"该门店下还有 {used} 个商品（含已删除商品），不能修改 store_id。")
                live = conn.execute(
                    "SELECT COUNT(*) FROM price_product WHERE store_id = ? AND deleted_at IS NULL",
                    (old_store_id,)).fetchone()[0]
                region_changed = (row["region_id"] or None) != region_id or (row["region"] or "") != region
                if region_changed and live and not cascade:
                    error = ValueError(
                        f"该门店下有 {live} 个商品，确认后会一并迁移到「{region}」。")
                    error.requires_cascade = True
                    error.product_count = live
                    error.region = region
                    raise error
                conn.execute(
                    "UPDATE price_store SET region = ?, region_id = ?, name = ?, store_id = ?,"
                    " sample_url = ?, updated_at = ? WHERE id = ?",
                    (region, region_id, name, store_id, sample_url, stamp, row["id"]))
                if region_changed:
                    conn.execute(
                        "UPDATE price_product SET region = ?, region_id = ? WHERE store_id = ?",
                        (region, region_id, old_store_id))
                row_id = row["id"]
            elif existing is not None:
                if (existing["region_id"] or None) != region_id:
                    raise ValueError(
                        f"该 store_id 已归属「{existing['region']} · {existing['name']}」。")
                conn.execute(
                    "UPDATE price_store SET name = ?, sample_url = ?, region_id = ?, updated_at = ? WHERE id = ?",
                    (name, sample_url or (existing["sample_url"] or ""), region_id, stamp, existing["id"]))
                row_id = existing["id"]
            else:
                cursor = conn.execute(
                    "INSERT INTO price_store(region, region_id, name, store_id, sample_url, created_at, updated_at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (region, region_id, name, store_id, sample_url, stamp, stamp))
                row_id = cursor.lastrowid
        return self.get_store(row_id)

    def delete_store(self, store_row_id):
        """Delete an unused store; refuse while products still reference it."""
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT s.*, (SELECT COUNT(*) FROM price_product p "
                " WHERE p.store_id = s.store_id AND p.deleted_at IS NULL) AS product_count "
                "FROM price_store s WHERE s.id = ?", (store_row_id,)).fetchone()
            if row is None:
                raise ValueError("门店配置不存在。")
            if int(row["product_count"] or 0) > 0:
                raise ValueError(f"该门店下还有 {int(row['product_count'])} 个商品，请先处理商品。")
            conn.execute("DELETE FROM price_store WHERE id = ?", (store_row_id,))

    def find_any_product(self, goods_id, platform, store_id):
        """Include soft-deleted rows (they still own the unique index slot)."""
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT id, deleted_at, title FROM price_product WHERE platform = ? AND goods_id = ? "
                "AND store_id = ? LIMIT 1", (platform, goods_id, store_id or "")).fetchone()
            return dict(row) if row else None

    def existing_store_goods(self, store_id):
        """Map goods_id -> product id for a mall store (used to flag search hits)."""
        store_id = str(store_id or "").strip()
        with self._lock, self._db() as conn:
            rows = conn.execute(
                "SELECT id, goods_id FROM price_product WHERE store_id = ? AND goods_id <> '' "
                "AND deleted_at IS NULL", (store_id,)).fetchall()
            return {row["goods_id"]: row["id"] for row in rows}

    # ------------------------------------------------------------------ groups
    def groups(self):
        with self._lock, self._db() as conn:
            rows = conn.execute(
                "SELECT g.*, (SELECT COUNT(*) FROM price_product p "
                " WHERE p.group_id = g.id AND p.deleted_at IS NULL) AS total "
                "FROM price_group g ORDER BY g.sort_order, g.id"
            ).fetchall()
            return [dict(row) for row in rows] + [{
                "id": None, "name": "未分组",
                "total": conn.execute(
                    "SELECT COUNT(*) FROM price_product WHERE group_id IS NULL AND deleted_at IS NULL"
                ).fetchone()[0],
            }]

    def create_group(self, name):
        name = (name or "").strip()
        if not name:
            raise ValueError("分组名称不能为空。")
        with self._lock, self._db() as conn:
            try:
                cursor = conn.execute(
                    "INSERT INTO price_group(name, sort_order, created_at) VALUES(?,?,?)",
                    (name, 999, _now()),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("已有同名分组。") from exc
            return cursor.lastrowid

    def delete_group(self, group_id):
        with self._lock, self._db() as conn:
            conn.execute("UPDATE price_product SET group_id = NULL WHERE group_id = ?", (group_id,))
            conn.execute("DELETE FROM price_group WHERE id = ?", (group_id,))

    # ---------------------------------------------------------------- products
    def find_duplicate(self, goods_id, platform, url_key, store_id="", exclude_id=None):
        with self._lock, self._db() as conn:
            if goods_id:
                row = conn.execute(
                    "SELECT id, title FROM price_product WHERE platform = ? AND goods_id = ? AND store_id = ? "
                    "AND deleted_at IS NULL AND id <> ?",
                    (platform, goods_id, store_id or "", exclude_id or -1),
                ).fetchone()
                if row:
                    return dict(row)
            row = conn.execute(
                "SELECT id, title FROM price_product WHERE url_key = ? AND deleted_at IS NULL AND id <> ?",
                (url_key, exclude_id or -1),
            ).fetchone()
            return dict(row) if row else None

    def _product_region(self, conn, data, current=None, create_missing=False):
        """Resolve final (region text, region_id) for a product write."""
        region_id = data.get("region_id", data.get("regionId"))
        region = str(data.get("region") or "").strip()[:20]
        if region_id not in (None, ""):
            row = conn.execute("SELECT id, name FROM price_region WHERE id = ?", (int(region_id),)).fetchone()
            if row is None:
                raise ValueError("请选择地区")
            return row["name"], row["id"]
        if region:
            row = conn.execute("SELECT id, name FROM price_region WHERE name = ?", (region,)).fetchone()
            if row:
                return row["name"], row["id"]
            if create_missing:
                new_id = self._region_id_for_name(conn, region, create=True)
                return region, new_id
            return region, None
        if current is not None:
            return current.get("region") or "", current.get("region_id")
        return "", None

    def create_product(self, data):
        stamp = _now()
        with self._lock, self._db() as conn:
            region, region_id = self._product_region(conn, data, create_missing=False)
            cursor = conn.execute(
                "INSERT INTO price_product(url, url_key, goods_id, platform, url_type, title, title_source,"
                " store_id, store_name, region, region_id, group_id, tags, original_price, promotion_discount, enabled, status,"
                " status_reason, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (data["url"], data["url_key"], data.get("goods_id", ""), data.get("platform", "main"),
                 data.get("url_type", "goods"), data.get("title", ""), data.get("title_source", "auto"),
                 data.get("store_id", ""), data.get("store_name", ""), region, region_id,
                 data.get("group_id"), data.get("tags", ""), _num_or_none(data.get("original_price")), _num_or_none(data.get("promotion_discount")),
                 1 if data.get("enabled", True) else 0, data.get("status", "pending"),
                 data.get("status_reason", ""), stamp, stamp),
            )
            return cursor.lastrowid

    def update_product(self, product_id, data):
        allowed = ("url", "url_key", "goods_id", "platform", "url_type", "title", "title_source",
                   "store_id", "store_name", "region", "group_id", "tags", "enabled",
                   "promotion_discount", "original_price")
        fields = [(key, _num_or_none(data[key]) if key in ("promotion_discount", "original_price") else data[key])
                  for key in allowed if key in data]
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM price_product WHERE id = ?", (product_id,)).fetchone()
            if row is None:
                return None
            current = dict(row)
            if "region" in data or "region_id" in data or "regionId" in data:
                region, region_id = self._product_region(conn, data, current=current, create_missing=False)
                fields = [(key, value) for key, value in fields if key != "region"]
                fields += [("region", region), ("region_id", region_id)]
            if not fields:
                return self.get_product(product_id)
            assignments = ", ".join(f"{key} = ?" for key, _ in fields)
            conn.execute(f"UPDATE price_product SET {assignments}, updated_at = ? WHERE id = ?",
                         [value for _, value in fields] + [_now(), product_id])
        return self.get_product(product_id)

    def get_product(self, product_id):
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT p.*, g.name AS group_name FROM price_product p "
                "LEFT JOIN price_group g ON g.id = p.group_id WHERE p.id = ?", (product_id,)).fetchone()
            return self._decorate(dict(row)) if row else None

    def soft_delete(self, product_id):
        with self._lock, self._db() as conn:
            conn.execute("UPDATE price_product SET deleted_at = ?, updated_at = ? WHERE id = ?",
                         (_now(), _now(), product_id))

    def restore(self, product_id):
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM price_product WHERE id = ?", (product_id,)).fetchone()
            if row is None:
                raise ValueError("商品不存在。")
            region_id = row["region_id"]
            region = None
            if region_id not in (None, ""):
                region = conn.execute("SELECT * FROM price_region WHERE id = ?", (region_id,)).fetchone()
            if region is None and (row["region"] or "").strip():
                region = conn.execute(
                    "SELECT * FROM price_region WHERE name = ?", (row["region"],)).fetchone()
            if region is None:
                raise ValueError("原门店或地区已不存在，请先重建归属后再恢复。")
            if row["platform"] == "mall" and row["store_id"]:
                store = conn.execute(
                    "SELECT * FROM price_store WHERE store_id = ? ORDER BY id LIMIT 1",
                    (row["store_id"],)).fetchone()
                if store is None:
                    raise ValueError("原门店或地区已不存在，请先重建归属后再恢复。")
                if store["region_id"] != region["id"]:
                    raise ValueError("原门店或地区已不存在，请先重建归属后再恢复。")
            conn.execute(
                "UPDATE price_product SET deleted_at = NULL, region = ?, region_id = ?, updated_at = ? WHERE id = ?",
                (region["name"], region["id"], _now(), product_id))

    def purge(self, product_id):
        with self._lock, self._db() as conn:
            conn.execute("DELETE FROM price_record WHERE product_id = ?", (product_id,))
            conn.execute("DELETE FROM price_product WHERE id = ?", (product_id,))

    def purge_product(self, product_id):
        return self.purge(product_id)

    def set_enabled(self, product_id, enabled):
        with self._lock, self._db() as conn:
            conn.execute("UPDATE price_product SET enabled = ?, updated_at = ? WHERE id = ?",
                         (1 if enabled else 0, _now(), product_id))

    def restore_all_paused(self):
        with self._lock, self._db() as conn:
            cursor = conn.execute(
                "UPDATE price_product SET enabled = 1, fail_count = 0, updated_at = ? "
                "WHERE enabled = 0 AND deleted_at IS NULL", (_now(),))
            return cursor.rowcount

    def list_products(self, q="", platform="", region="", statuses=None, group_id=None, tag="",
                      page=1, size=20, sort="updated_desc", include_deleted=False):
        clauses, params = [], []
        if not include_deleted:
            clauses.append("deleted_at IS NULL")
        if q:
            clauses.append("(title LIKE ? OR goods_id LIKE ? OR url LIKE ?)")
            like = f"%{q}%"
            params += [like, like, like]
        if platform:
            clauses.append("platform = ?")
            params.append(platform)
        if region:
            clauses.append("region = ?")
            params.append(region)
        if statuses:
            statuses = [s for s in statuses if s]
            if "abnormal" in statuses:
                clauses.append("status NOT IN ('normal','pending','sold_out')")
                statuses = [s for s in statuses if s != "abnormal"]
            if statuses:
                clauses.append("status IN (%s)" % ",".join("?" * len(statuses)))
                params += statuses
        if group_id == 0:
            clauses.append("group_id IS NULL")
        elif group_id:
            clauses.append("group_id = ?")
            params.append(group_id)
        if tag:
            clauses.append("(',' || tags || ',') LIKE ?")
            params.append(f"%,{tag},%")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        order = {
            "updated_desc": "COALESCE(last_checked_at, updated_at) DESC",
            "price_asc": "price IS NULL, price ASC",
            "price_desc": "price IS NULL, price DESC",
            "title_asc": "title ASC",
            "name_desc": "title DESC",
            "created_desc": "created_at DESC",
        }.get(sort, "COALESCE(last_checked_at, updated_at) DESC")
        size = max(1, min(int(size or 20), 100))
        page = max(1, int(page or 1))
        with self._lock, self._db() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM price_product{where}", params).fetchone()[0]
            rows = conn.execute(
                f"SELECT p.*, g.name AS group_name FROM price_product p "
                f"LEFT JOIN price_group g ON g.id = p.group_id{where.replace('deleted_at', 'p.deleted_at')} "
                f"ORDER BY {order.replace('price', 'p.price').replace('title', 'p.title')}"
                f" LIMIT ? OFFSET ?",
                params + [size, (page - 1) * size],
            ).fetchall()
            items = [self._decorate(dict(row)) for row in rows]
        return {"items": items, "total": total, "page": page, "size": size}

    def ids_for_all(self, platform=""):
        clauses, params = ["deleted_at IS NULL", "enabled = 1"], []
        if platform:
            clauses.append("platform = ?")
            params.append(platform)
        with self._lock, self._db() as conn:
            return [row[0] for row in conn.execute(
                f"SELECT id FROM price_product WHERE {' AND '.join(clauses)} ORDER BY id", params)]

    def export_products(self, q="", platform="", region="", statuses=None, group_id=None, tag=""):
        """All matching products, for a user-requested export (not paged)."""
        clauses, params = ["deleted_at IS NULL"], []
        if q:
            clauses.append("(title LIKE ? OR goods_id LIKE ? OR url LIKE ? OR store_name LIKE ? OR region LIKE ?)")
            like = f"%{q}%"
            params += [like] * 5
        if platform:
            clauses.append("platform = ?")
            params.append(platform)
        if region:
            clauses.append("region = ?")
            params.append(region)
        if statuses:
            statuses = [s for s in statuses if s]
            if "abnormal" in statuses:
                clauses.append("status NOT IN ('normal','pending','sold_out')")
                statuses = [s for s in statuses if s != "abnormal"]
            if statuses:
                clauses.append("status IN (%s)" % ",".join("?" * len(statuses)))
                params += statuses
        if group_id == 0:
            clauses.append("group_id IS NULL")
        elif group_id:
            clauses.append("group_id = ?")
            params.append(group_id)
        if tag:
            clauses.append("(',' || tags || ',') LIKE ?")
            params.append(f"%,{tag},%")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock, self._db() as conn:
            rows = conn.execute(
                f"SELECT p.*, g.name AS group_name FROM price_product p "
                f"LEFT JOIN price_group g ON g.id = p.group_id{where.replace('deleted_at', 'p.deleted_at')} "
                f"ORDER BY p.region, p.title, p.id", params).fetchall()
            return [self._decorate(dict(row)) for row in rows]

    # ----------------------------------------------------------------- status
    def mark_success(self, product_id, result, record_limit=200):
        stamp = _now()
        price = result.get("price")
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT original_price, promotion_discount FROM price_product WHERE id = ?",
                (product_id,)).fetchone()
            stored_orig = _num_or_none(row["original_price"]) if row else None
            stored_disc = _num_or_none(row["promotion_discount"]) if row else None
            orig_in = result.get("originalPrice")
            if orig_in is None and "original_price" in result:
                orig_in = result.get("original_price")
            orig = _num_or_none(orig_in) if orig_in is not None else stored_orig
            disc_in = result.get("discount")
            if disc_in is not None:
                disc = _num_or_none(disc_in)
            elif orig is not None and isinstance(price, (int, float)):
                disc = round(float(orig) - float(price), 2)
            else:
                disc = stored_disc
            if orig is None and disc is not None and isinstance(price, (int, float)):
                orig = round(float(price) + float(disc), 2)
            conn.execute(
                "UPDATE price_product SET status = ?, status_reason = '', price = ?, price_type = ?,"
                " range_min = ?, range_max = ?, original_price = ?, promotion_discount = ?, sold_out = ?,"
                " title = CASE WHEN title = '' THEN ? ELSE title END,"
                " store_name = CASE WHEN store_name = '' THEN ? ELSE store_name END,"
                " last_checked_at = ?, last_success_at = ?, last_failed = 0, fail_count = 0, enabled = 1, updated_at = ?"
                " WHERE id = ?",
                ("sold_out" if result.get("soldOut") else "normal", price, result.get("priceType") or "",
                 result.get("rangeMin"), result.get("rangeMax"), orig, disc,
                 1 if result.get("soldOut") else 0,
                 (result.get("title") or "")[:200], (result.get("storeName") or "")[:80],
                 stamp, stamp, stamp, product_id),
            )
            conn.execute(
                "INSERT INTO price_record(product_id, captured_at, price, price_type, range_min, range_max,"
                " original_price, discount, coupon_desc, sold_out, sales_text, source)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (product_id, stamp, price, result.get("priceType") or "", result.get("rangeMin"),
                 result.get("rangeMax"), orig, disc, result.get("coupon") or "",
                 1 if result.get("soldOut") else 0, result.get("sales") or "", result.get("sourceType") or ""),
            )
            self._trim(conn, product_id, record_limit)
        return self.get_product(product_id)

    def mark_failure(self, product_id, status, reason, pause_after=3):
        """Product-level failure: counts toward auto-pause. Price is untouched."""
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT fail_count FROM price_product WHERE id = ?", (product_id,)).fetchone()
            count = (row["fail_count"] if row else 0) + 1
            enabled = 0 if count >= pause_after else 1
            conn.execute(
                "UPDATE price_product SET status = ?, status_reason = ?, last_checked_at = ?, last_failed = 1,"
                " fail_count = ?, enabled = ?, updated_at = ? WHERE id = ?",
                (status, reason[:400], _now(), count, enabled, _now(), product_id),
            )
        return self.get_product(product_id)

    def mark_status(self, product_id, status, reason):
        """Environment-level issue (login/captcha/browser): no fail_count change."""
        with self._lock, self._db() as conn:
            conn.execute(
                "UPDATE price_product SET status = ?, status_reason = ?, last_checked_at = ?, last_failed = 1,"
                " updated_at = ? WHERE id = ?", (status, reason[:400], _now(), _now(), product_id))

    # ---------------------------------------------------------------- records
    def add_record(self, product_id, result, record_limit=200):
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT original_price, promotion_discount FROM price_product WHERE id = ?",
                (product_id,)).fetchone()
            stored_orig = _num_or_none(row["original_price"]) if row else None
            stored_disc = _num_or_none(row["promotion_discount"]) if row else None
            price = result.get("price")
            orig_in = result.get("originalPrice", result.get("original_price"))
            orig = _num_or_none(orig_in) if orig_in is not None else stored_orig
            disc_in = result.get("discount")
            if disc_in is not None:
                disc = _num_or_none(disc_in)
            elif orig is not None and isinstance(price, (int, float)):
                disc = round(float(orig) - float(price), 2)
            else:
                disc = stored_disc
            conn.execute(
                "INSERT INTO price_record(product_id, captured_at, price, price_type, range_min, range_max,"
                " original_price, discount, coupon_desc, sold_out, sales_text, source)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (product_id, _now(), price, result.get("priceType") or "",
                 result.get("rangeMin"), result.get("rangeMax"), orig, disc, result.get("coupon") or "",
                 1 if result.get("soldOut") else 0, result.get("sales") or "", result.get("sourceType") or ""),
            )
            self._trim(conn, product_id, record_limit)

    @staticmethod
    def _trim(conn, product_id, limit):
        conn.execute(
            "DELETE FROM price_record WHERE product_id = ? AND id NOT IN ("
            " SELECT id FROM price_record WHERE product_id = ? ORDER BY captured_at DESC, id DESC LIMIT ?)",
            (product_id, product_id, limit),
        )

    def records(self, product_id, limit=20, offset=0):
        limit = max(1, min(int(limit or 20), 200))
        with self._lock, self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM price_record WHERE product_id = ? ORDER BY captured_at DESC, id DESC LIMIT ? OFFSET ?",
                (product_id, limit, max(0, int(offset or 0))),
            ).fetchall()
            items = []
            for row in rows:
                data = dict(row)
                data["final_price"] = data.get("price")
                if data.get("original_price") is None:
                    data["original_price"] = data.get("price")
                items.append(data)
            return items

    def sparklines(self, product_ids, limit=14):
        """最近若干次成功价格的迷你走势，供列表小倍图使用（按时间升序）。"""
        ids = [int(i) for i in (product_ids or [])]
        if not ids:
            return {}
        limit = max(2, min(int(limit or 14), 60))
        marks = ",".join("?" * len(ids))
        with self._lock, self._db() as conn:
            rows = conn.execute(
                f"SELECT product_id, price, captured_at FROM price_record "
                f"WHERE product_id IN ({marks}) AND price IS NOT NULL "
                f"ORDER BY product_id, captured_at ASC, id ASC", ids).fetchall()
        grouped = {}
        for row in rows:
            grouped.setdefault(row["product_id"], []).append(
                {"price": row["price"], "captured_at": row["captured_at"]})
        return {pid: points[-limit:] for pid, points in grouped.items()}

    def record_summary(self, product_id):
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total, MIN(price) AS low, MAX(price) AS high FROM price_record "
                "WHERE product_id = ? AND price IS NOT NULL", (product_id,)).fetchone()
            latest = conn.execute(
                "SELECT price, captured_at FROM price_record WHERE product_id = ? "
                "ORDER BY captured_at DESC, id DESC LIMIT 1", (product_id,)).fetchone()
            return {"total": row["total"], "low": row["low"], "high": row["high"],
                    "latest": latest["price"] if latest else None,
                    "latestAt": latest["captured_at"] if latest else None}

    # ------------------------------------------------------------------- jobs
    def create_job(self, job_id, trigger, total):
        with self._lock, self._db() as conn:
            conn.execute(
                "INSERT INTO refresh_job(id, trigger, state, total, started_at) VALUES(?,?,?,?,?)",
                (job_id, trigger, "running", total, _now()))

    def update_job(self, job_id, **fields):
        allowed = ("state", "done", "success", "failed", "skipped", "cancelled", "message", "items")
        pairs = [(key, fields[key]) for key in allowed if key in fields]
        if not pairs:
            return
        with self._lock, self._db() as conn:
            assignments = ", ".join(f"{key} = ?" for key, _ in pairs)
            conn.execute(f"UPDATE refresh_job SET {assignments} WHERE id = ?",
                         [value for _, value in pairs] + [job_id])

    def finish_job(self, job_id, state, message=""):
        with self._lock, self._db() as conn:
            conn.execute("UPDATE refresh_job SET state = ?, message = ?, finished_at = ? WHERE id = ?",
                         (state, message, _now(), job_id))

    def get_job(self, job_id):
        with self._lock, self._db() as conn:
            row = conn.execute("SELECT * FROM refresh_job WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return None
            data = dict(row)
            import json
            try:
                data["items"] = json.loads(data.get("items") or "[]")
            except ValueError:
                data["items"] = []
            return data

    def reset_unsupported(self):
        """Legacy 'unsupported_channel' rows return to pending now that main works."""
        with self._lock, self._db() as conn:
            cursor = conn.execute(
                "UPDATE price_product SET status = 'pending', status_reason = '', updated_at = ?"
                " WHERE status = 'unsupported_channel'", (_now(),))
            return cursor.rowcount

    def fail_stale_jobs(self):
        """A fresh process owns no running job; anything still marked running was
        interrupted by an app exit and must not block new refreshes."""
        with self._lock, self._db() as conn:
            cursor = conn.execute(
                "UPDATE refresh_job SET state = 'interrupted', finished_at = ?,"
                " message = '应用退出导致任务中断，可重新更新。'"
                " WHERE state IN ('running','paused_login','cancelling')", (_now(),))
            return cursor.rowcount

    def active_job(self):
        with self._lock, self._db() as conn:
            row = conn.execute(
                "SELECT * FROM refresh_job WHERE state IN ('running','cancelling') OR state LIKE 'paused%' "
                "ORDER BY started_at DESC LIMIT 1").fetchone()
            return dict(row) if row else None

    # ------------------------------------------------------------------ utils
    @staticmethod
    def _decorate(row):
        price = row.get("price")
        last_success = row.get("last_success_at")
        status = row.get("status") or ""
        if price is None or not last_success:
            freshness = "none"
        elif row.get("last_failed"):
            freshness = "stale"
        else:
            hours = _age_hours(last_success)
            freshness = "stale" if hours is not None and hours > 24 else "fresh"
        row["freshness"] = freshness
        row["regionId"] = row.get("region_id")
        row["tags_list"] = [t for t in (row.get("tags") or "").split(",") if t]
        row["final_price"] = row.get("price")
        if row.get("original_price") is None:
            row["original_price"] = row.get("price")
        return row
