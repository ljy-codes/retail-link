"""任务 ID 与结构化日志。

每次长任务生成唯一 taskId，并以 JSONL 追加到 <数据目录>/logs/tasks.jsonl。
日志只记录过程与计数，不写工作簿内容、金额明细或凭据。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()


def new_task_id(prefix: str = "task") -> str:
    safe = "".join(ch for ch in str(prefix or "task") if ch.isalnum() or ch in "-_") or "task"
    return f"{safe}-{time.time_ns()}-{uuid.uuid4().hex}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def log_path(data_dir) -> Path:
    return Path(data_dir) / "logs" / "tasks.jsonl"


def write_event(path, event: str, **fields) -> dict:
    target = Path(path)
    record = {"ts": _now(), "event": event}
    for key, value in fields.items():
        if value is not None:
            record[key] = value
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    with _LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return record


class Task:
    """轻量任务记录器：start → finish / error，共享同一个 taskId。"""

    def __init__(self, data_dir, kind: str, context: dict | None = None):
        self.kind = str(kind or "task")
        self.task_id = new_task_id(self.kind)
        self.path = log_path(data_dir)
        self.started = time.perf_counter()
        self._done = False
        write_event(self.path, "start", taskId=self.task_id, kind=self.kind, **(context or {}))

    def _elapsed(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)

    def finish(self, **fields) -> dict:
        if self._done:
            return {}
        self._done = True
        return write_event(self.path, "finish", taskId=self.task_id, kind=self.kind,
                           ok=True, elapsedMs=self._elapsed(), **fields)

    def fail(self, error, **fields) -> dict:
        if self._done:
            return {}
        self._done = True
        return write_event(self.path, "error", taskId=self.task_id, kind=self.kind,
                           ok=False, elapsedMs=self._elapsed(), error=str(error)[:500], **fields)
