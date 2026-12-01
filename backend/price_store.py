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
import sqlite3
import threading
from pathlib import Path

PRODUCT_FAIL_STATUSES = {"invalid_url", "delisted", "parse_failed"}
DEFAULT_REGIONS = ["徐州", "南京", "苏州", "无锡", "芜湖"]
ABNORMAL_EXCLUDED = {"normal", "pending", "sold_out"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS price_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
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
  group_id INTEGER,
  tags TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'pending',
  status_reason TEXT NOT NULL DEFAULT '',
  price REAL,
  price_type TEXT NOT NULL DEFAULT '',
  range_min REAL,
  range_max REAL,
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
            ):
                if name not in columns:
                    conn.execute(f"ALTER TABLE price_product ADD COLUMN {name} {ddl}")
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
    def regions(self):
        raw = self.get_meta("regions", "__missing__")
        if raw == "__missing__":
            return list(DEFAULT_REGIONS)
        try:
            values = json.loads(raw)
        except (TypeError, ValueError):
            values = []
        return [str(value).strip() for value in values if str(value).strip()]

    def set_regions(self, values):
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
        self.set_meta("regions", json.dumps(cleaned, ensure_ascii=False))
        return cleaned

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

    def create_product(self, data):
        stamp = _now()
        with self._lock, self._db() as conn:
            cursor = conn.execute(
                "INSERT INTO price_product(url, url_key, goods_id, platform, url_type, title, title_source,"
                " store_id, store_name, region, group_id, tags, enabled, status, status_reason, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (data["url"], data["url_key"], data.get("goods_id", ""), data.get("platform", "main"),
                 data.get("url_type", "goods"), data.get("title", ""), data.get("title_source", "auto"),
                 data.get("store_id", ""), data.get("store_name", ""), data.get("region", ""),
                 data.get("group_id"), data.get("tags", ""),
                 1 if data.get("enabled", True) else 0, data.get("status", "pending"),
                 data.get("status_reason", ""), stamp, stamp),
            )
            return cursor.lastrowid

    def update_product(self, product_id, data):
        allowed = ("url", "url_key", "goods_id", "platform", "url_type", "title", "title_source",
                   "store_id", "store_name", "region", "group_id", "tags", "enabled")
        fields = [(key, data[key]) for key in allowed if key in data]
        if not fields:
            return self.get_product(product_id)
        with self._lock, self._db() as conn:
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
            conn.execute("UPDATE price_product SET deleted_at = NULL, updated_at = ? WHERE id = ?",
                         (_now(), product_id))

    def purge(self, product_id):
        with self._lock, self._db() as conn:
            conn.execute("DELETE FROM price_record WHERE product_id = ?", (product_id,))
            conn.execute("DELETE FROM price_product WHERE id = ?", (product_id,))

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
            conn.execute(
                "UPDATE price_product SET status = ?, status_reason = '', price = ?, price_type = ?,"
                " range_min = ?, range_max = ?, sold_out = ?, title = CASE WHEN title = '' THEN ? ELSE title END,"
                " last_checked_at = ?, last_success_at = ?, last_failed = 0, fail_count = 0, enabled = 1, updated_at = ?"
                " WHERE id = ?",
                ("sold_out" if result.get("soldOut") else "normal", price, result.get("priceType") or "",
                 result.get("rangeMin"), result.get("rangeMax"), 1 if result.get("soldOut") else 0,
                 (result.get("title") or "")[:200], stamp, stamp, stamp, product_id),
            )
            conn.execute(
                "INSERT INTO price_record(product_id, captured_at, price, price_type, range_min, range_max,"
                " coupon_desc, sold_out, sales_text, source) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (product_id, stamp, price, result.get("priceType") or "", result.get("rangeMin"),
                 result.get("rangeMax"), result.get("coupon") or "",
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
            conn.execute(
                "INSERT INTO price_record(product_id, captured_at, price, price_type, range_min, range_max,"
                " coupon_desc, sold_out, sales_text, source) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (product_id, _now(), result.get("price"), result.get("priceType") or "",
                 result.get("rangeMin"), result.get("rangeMax"), result.get("coupon") or "",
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
            return [dict(row) for row in rows]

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
        row["tags_list"] = [t for t in (row.get("tags") or "").split(",") if t]
        return row
