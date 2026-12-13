"""Per-platform price refresh scheduler.

Countdown is intentionally in-memory: every app launch recalculates from the
saved interval. Main-site cooldown requires a much longer period than 多多买菜.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import threading
import time

PLATFORM_LABEL = {"main": "拼多多主站", "mall": "多多买菜"}
COOLDOWN_MINUTES = 60


class PriceScheduler:
    def __init__(self, store, runner, cooldown_minutes=COOLDOWN_MINUTES):
        self.store = store
        self.runner = runner
        self.cooldown_minutes = max(1, int(cooldown_minutes))
        self.started_at = time.time()
        self._lock = threading.RLock()
        self._thread = None
        self._stop = False
        self._state = {}
        for platform in ("main", "mall"):
            self._state[platform] = self._load(platform)
        if any(state["enabled"] for state in self._state.values()):
            self._ensure_thread()

    # ---------------------------------------------------------------- settings
    def _defaults(self, platform):
        if platform == "main":
            return {"enabled": False, "intervalMinutes": self.cooldown_minutes * 5,
                    "minMinutes": self.cooldown_minutes * 2, "stepMinutes": 60,
                    "unit": "hour", "cooldownMinutes": self.cooldown_minutes}
        return {"enabled": False, "intervalMinutes": 30, "minMinutes": 5,
                "stepMinutes": 5, "unit": "minute", "cooldownMinutes": 0}

    def _load(self, platform):
        defaults = self._defaults(platform)
        raw_enabled = self.store.get_meta(f"schedule:{platform}:enabled", "0")
        raw_interval = self.store.get_meta(f"schedule:{platform}:interval", str(defaults["intervalMinutes"]))
        try:
            interval = int(raw_interval)
        except (TypeError, ValueError):
            interval = defaults["intervalMinutes"]
        try:
            self._validate(platform, interval)
        except ValueError:
            interval = defaults["intervalMinutes"]
        enabled = raw_enabled == "1"
        return {
            "platform": platform,
            "label": PLATFORM_LABEL[platform],
            "enabled": enabled,
            "intervalMinutes": interval,
            **{key: defaults[key] for key in ("minMinutes", "stepMinutes", "unit", "cooldownMinutes")},
            "nextRunAt": (datetime.now().astimezone() + timedelta(minutes=interval)).isoformat(timespec="seconds") if enabled else None,
            "lastRunAt": None,
            "lastResult": "",
        }

    def _validate(self, platform, interval_minutes):
        defaults = self._defaults(platform)
        try:
            value = int(interval_minutes)
        except (TypeError, ValueError):
            raise ValueError("刷新周期必须是整数。") from None
        if value < defaults["minMinutes"]:
            unit = "小时" if platform == "main" else "分钟"
            raise ValueError(f"{PLATFORM_LABEL[platform]}周期不能小于 {defaults['minMinutes']} {unit}。")
        if platform == "main" and value % 60 != 0:
            raise ValueError("拼多多主站周期必须按整小时设置。")
        if platform == "mall" and value % 5 != 0:
            raise ValueError("多多买菜周期必须按 5 分钟为单位设置。")
        return value

    def _ensure_thread(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="price-scheduler")
        self._thread.start()

    def _reset_next(self, platform):
        state = self._state[platform]
        if state["enabled"]:
            state["nextRunAt"] = (datetime.now().astimezone() + timedelta(minutes=state["intervalMinutes"])).isoformat(timespec="seconds")
        else:
            state["nextRunAt"] = None

    def update(self, platform, enabled, interval_minutes):
        if platform not in ("main", "mall"):
            raise ValueError("未知平台。")
        interval = self._validate(platform, interval_minutes)
        with self._lock:
            state = self._state[platform]
            state["enabled"] = bool(enabled)
            state["intervalMinutes"] = interval
            self.store.set_meta(f"schedule:{platform}:enabled", "1" if state["enabled"] else "0")
            self.store.set_meta(f"schedule:{platform}:interval", str(interval))
            self._reset_next(platform)
            if state["enabled"]:
                self._ensure_thread()
            return self.settings()

    def settings(self):
        with self._lock:
            now = datetime.now().astimezone()
            items = []
            for platform in ("main", "mall"):
                state = dict(self._state[platform])
                next_run = state.get("nextRunAt")
                countdown = None
                if next_run:
                    try:
                        countdown = max(0, int((datetime.fromisoformat(next_run) - now).total_seconds()))
                    except ValueError:
                        countdown = None
                state["countdownSeconds"] = countdown
                items.append(state)
            return {"items": items, "startedAt": datetime.fromtimestamp(self.started_at).astimezone().isoformat(timespec="seconds")}

    # ------------------------------------------------------------------- loop
    def _loop(self):
        while not self._stop:
            try:
                now = time.time()
                for platform in ("main", "mall"):
                    with self._lock:
                        state = self._state[platform]
                        if not state["enabled"] or not state["nextRunAt"]:
                            continue
                        try:
                            due = datetime.fromisoformat(state["nextRunAt"]).timestamp()
                        except ValueError:
                            due = now
                        if due > now:
                            continue
                        # A single runner is shared; wait rather than overlapping.
                        if self.store.active_job():
                            state["nextRunAt"] = (datetime.now().astimezone() + timedelta(minutes=1)).isoformat(timespec="seconds")
                            continue
                        ids = self.store.ids_for_all(platform)
                        if not ids:
                            state["lastResult"] = "没有启用的商品，跳过"
                            self._reset_next(platform)
                            continue
                        try:
                            self.runner.start(f"schedule-{platform}", ids)
                            state["lastRunAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
                            state["lastResult"] = f"已发起定时更新：{len(ids)} 个商品"
                        except Exception as exc:  # noqa: BLE001
                            state["lastRunAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
                            state["lastResult"] = f"未执行：{exc}"
                        self._reset_next(platform)
            except Exception:  # noqa: BLE001 - scheduler must not die
                pass
            time.sleep(5)
