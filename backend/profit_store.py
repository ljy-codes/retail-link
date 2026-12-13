"""SQLite snapshot store for profit calculations."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS profit_run (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  period_start TEXT NOT NULL,
  period_end TEXT NOT NULL,
  options_json TEXT NOT NULL,
  assumptions_json TEXT NOT NULL,
  summary_json TEXT NOT NULL,
  lines_json TEXT NOT NULL,
  source_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_profit_run_created ON profit_run(created_at DESC);
"""


class ProfitStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=20)
        conn.row_factory = sqlite3.Row
        return conn

    def save(self, result, source=None):
        run_id = f"{time.time_ns()}-{uuid.uuid4().hex}"
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        payload = {
            "id": run_id,
            "createdAt": created,
            **result,
            "source": source or {},
        }
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO profit_run(id, created_at, period_start, period_end, options_json,"
                " assumptions_json, summary_json, lines_json, source_json) VALUES(?,?,?,?,?,?,?,?,?)",
                (run_id, created, result.get("periodStart") or "", result.get("periodEnd") or "",
                 json.dumps(result.get("options") or {}, ensure_ascii=False),
                 json.dumps(result.get("assumptions") or [], ensure_ascii=False),
                 json.dumps(result.get("summary") or {}, ensure_ascii=False),
                 json.dumps(result.get("lines") or [], ensure_ascii=False),
                 json.dumps(source or {}, ensure_ascii=False)),
            )
        return payload

    def get(self, run_id):
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM profit_run WHERE id = ?", (str(run_id),)).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "createdAt": row["created_at"],
            "periodStart": row["period_start"],
            "periodEnd": row["period_end"],
            "options": json.loads(row["options_json"] or "{}"),
            "assumptions": json.loads(row["assumptions_json"] or "[]"),
            "summary": json.loads(row["summary_json"] or "{}"),
            "lines": json.loads(row["lines_json"] or "[]"),
            "source": json.loads(row["source_json"] or "{}"),
        }

    def list(self, limit=50):
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at, period_start, period_end, summary_json FROM profit_run"
                " ORDER BY created_at DESC LIMIT ?", (max(1, min(int(limit or 50), 200)),)).fetchall()
        return [{"id": row["id"], "createdAt": row["created_at"], "periodStart": row["period_start"],
                 "periodEnd": row["period_end"], "summary": json.loads(row["summary_json"] or "{}")}
                for row in rows]
