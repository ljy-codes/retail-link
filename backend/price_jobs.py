"""Serial refresh runner for monitored products.

Rules that matter (see design doc 11.2/11.3):
* product-level failures (invalid url / delisted / parse failed) count toward
  auto-pause; environment problems (login / captcha / browser) never do;
* a failed refresh never touches the stored price;
* hitting login/captcha pauses the whole job instead of hammering the site.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import threading
import time
import uuid

PRODUCT_FAIL = {"invalid_url", "delisted", "parse_failed"}
PAUSE_STATUSES = {"login_required", "captcha", "blocked", "rate_limited"}
PAUSE_STATE = {
    "login_required": "paused_login",
    "captcha": "paused_captcha",
    "blocked": "paused_blocked",
    "rate_limited": "paused_rate_limited",
}
FAIL_REASON = {
    "invalid_url": "链接无效或无法解析商品。",
    "delisted": "商品已下架或门店列表中找不到。",
    "parse_failed": "页面结构变化，未能解析价格。",
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RefreshRunner:
    def __init__(self, store, reader=None, interval=3.0, record_limit=200, pause_after=3,
                 main_interval=12.0, max_main_per_job=3):
        self.store = store
        self._reader = reader
        self.interval = interval
        self.record_limit = record_limit
        self.pause_after = pause_after
        self.main_interval = main_interval
        self.max_main_per_job = max_main_per_job
        self._lock = threading.Lock()
        self._cancelled = set()
        self._thread = None

    def reader(self, url, cancel_check=None, session=None):
        if self._reader is not None:
            return self._reader(url)
        from backend.price_reader import read_url
        return read_url(url, cancel_check=cancel_check, session=session)

    def current(self):
        return self.store.active_job()

    def start(self, trigger, ids, precise=False):
        ids = [int(value) for value in ids]
        products = [self.store.get_product(value) for value in ids]
        platforms = {item.get("platform", "main") for item in products if item}
        cooling = {platform for platform in platforms if self.store.cooldown_seconds(platform) > 0}
        if products and platforms and all(
                item.get("platform", "main") in cooling for item in products if item):
            remaining = max(self.store.cooldown_seconds(platform) for platform in cooling)
            raise RuntimeError(f"当前平台仍在冷却中，请等待约 {max(1, remaining // 60)} 分钟后再更新。")
        with self._lock:
            active = self.store.active_job()
            if active:
                if str(active.get("state", "")).startswith("paused"):
                    self.store.finish_job(active["id"], "cancelled", "已被新的更新任务替代。")
                else:
                    raise RuntimeError("已有更新任务在进行中，请等它结束或取消。")
            if not ids:
                raise ValueError("没有要更新的商品。")
            job_id = uuid.uuid4().hex[:12]
            self.store.create_job(job_id, trigger, len(ids))
            self._thread = threading.Thread(target=self._run, args=(job_id, ids, bool(precise)),
                                            daemon=True, name=f"price-job-{job_id}")
            self._thread.start()
        return self.store.get_job(job_id)

    def cancel(self, job_id):
        """Cancel a job without ever leaving a terminal/paused row stuck in 'cancelling'.

        Only a live runner can finish a cancellable job. Paused jobs have no runner,
        so they are closed immediately; finished jobs are left untouched.
        """
        job = self.store.get_job(job_id)
        if not job:
            return None
        state = str(job.get("state") or "")
        if state in ("running", "cancelling"):
            with self._lock:
                self._cancelled.add(job_id)
            self.store.update_job(job_id, cancelled=1, state="cancelling",
                                  message="正在取消，将在当前页面读取结束后停止…")
        elif state.startswith("paused"):
            with self._lock:
                self._cancelled.discard(job_id)
            self.store.finish_job(job_id, "cancelled", "已取消暂停中的任务。")
        return self.store.get_job(job_id)

    def _sleep(self, job_id, seconds):
        """可取消的间隔等待，避免取消后还傻等 3/12 秒。"""
        deadline = time.time() + max(0.0, float(seconds or 0))
        while True:
            if job_id in self._cancelled:
                return False
            remaining = deadline - time.time()
            if remaining <= 0:
                return True
            time.sleep(min(0.1, remaining))

    def _run(self, job_id, ids, precise=False):
        done = success = failed = skipped = 0
        main_done = 0
        items = []
        state, message = "done", ""
        expired_login = False
        session = None
        if self._reader is None:
            try:
                from backend.price_reader import BrowserSession
                session = BrowserSession().start()
            except Exception:  # noqa: BLE001 - fall back to one-shot dumps
                session = None
        try:
            for product_id in ids:
                if job_id in self._cancelled:
                    state, message = "cancelled", "已取消。"
                    break
                product = self.store.get_product(product_id)
                if not product or product.get("deleted_at") or product.get("status") == "unsupported_channel":
                    skipped += 1
                    done += 1
                    self.store.update_job(job_id, done=done, skipped=skipped)
                    continue
                label = (product.get("title") or product.get("goods_id") or product.get("url") or "")[:40]
                platform = product.get("platform", "main")
                remaining = self.store.cooldown_seconds(platform)
                if remaining > 0:
                    skipped += 1
                    done += 1
                    self.store.update_job(job_id, done=done, skipped=skipped,
                                          message=f"平台冷却中，跳过：{label}（约 {max(1, remaining // 60)} 分钟）")
                    continue
                if product.get("platform") == "main" and main_done >= self.max_main_per_job:
                    skipped += 1
                    done += 1
                    self.store.update_job(job_id, done=done, skipped=skipped,
                                          message=f"跳过主站商品（每轮最多 {self.max_main_per_job} 条）：{label}")
                    continue
                if product.get("platform") == "main":
                    main_done += 1
                try:
                    if precise and product.get("platform") == "mall" and self._reader is None:
                        from backend.price_reader import read_order_prices
                        result = read_order_prices(product,
                                                   cancel_check=lambda: job_id in self._cancelled,
                                                   session=session)
                    elif precise and product.get("platform") != "mall":
                        skipped += 1
                        done += 1
                        self.store.update_job(job_id, done=done, skipped=skipped,
                                              message=f"精算到手价仅支持多多买菜：跳过 {label}")
                        continue
                    else:
                        result = self.reader(product["url"],
                                             cancel_check=lambda: job_id in self._cancelled,
                                             session=session)
                except ValueError as exc:
                    result = {"status": "invalid_url", "message": str(exc)}
                except Exception as exc:  # noqa: BLE001 - surfaced to the job log
                    result = {"status": "browser_error", "message": str(exc)}

                status = result.get("status") or "browser_error"
                if status == "cancelled":
                    state, message = "cancelled", "已取消。"
                    break
                if status == "price_read":
                    self.store.mark_success(product_id, result, self.record_limit)
                    success += 1
                elif status in PRODUCT_FAIL:
                    self.store.mark_failure(product_id, status, result.get("message") or FAIL_REASON[status],
                                            pause_after=self.pause_after)
                    failed += 1
                elif status in PAUSE_STATUSES:
                    if status == "login_required":
                        expired_login = True
                    if status == "rate_limited":
                        self.store.start_cooldown(3600, platform=platform)
                    self.store.mark_status(product_id, status,
                                           result.get("message") or {
                                               "login_required": "需要登录拼多多账号。",
                                               "captcha": "需要完成安全验证。",
                                               "blocked": "页面只返回占位提示，疑似被平台限流；请在专用浏览器手动确认。",
                                               "rate_limited": "拼多多返回 429，当前会话被限流，请稍后再试。",
                                           }[status])
                    failed += 1
                    done += 1
                    state = PAUSE_STATE.get(status, "paused_login")
                    message = {
                        "login_required": "账号信息已失效，已自动清除。请到「比价概览」先登录。",
                        "captcha": "触发安全验证，已暂停。",
                        "blocked": "页面返回占位提示（疑似账号/设备被限流），已暂停；可用「用专用浏览器打开」手动确认。",
                        "rate_limited": "拼多多返回 429（请求过多），已暂停并冷却 60 分钟。主站商品建议每轮少量、间隔更久。",
                    }[status]
                    self.store.update_job(job_id, done=done, success=success, failed=failed,
                                          skipped=skipped, state=state, message=message,
                                          items=json.dumps(items[-100:], ensure_ascii=False))
                    break
                elif status == "busy":
                    skipped += 1
                else:
                    self.store.mark_status(product_id, "browser_error",
                                           result.get("message") or "浏览器采集失败。")
                    failed += 1

                done += 1
                items.append({"id": product_id, "title": label, "status": status,
                              "price": result.get("price"), "at": _now()})
                self.store.update_job(
                    job_id, done=done, success=success, failed=failed, skipped=skipped,
                    items=json.dumps(items[-100:], ensure_ascii=False),
                    message=f"正在更新：{label}",
                )
                delay = self.main_interval if product.get("platform") == "main" else self.interval
                if delay and not self._sleep(job_id, delay):
                    state, message = "cancelled", "已取消。"
                    break
        except Exception as exc:  # noqa: BLE001
            state, message = "failed", f"任务异常：{exc}"
        finally:
            if session is not None:
                session.close()
            if expired_login:
                try:
                    from backend.price_reader import clear_session
                    clear_session()
                except Exception:  # noqa: BLE001 - 清理失败不阻断任务收尾
                    pass
            if state == "done" and items and all(item["status"] == "delisted" for item in items) and len(items) >= 3:
                message = (message or "已完成。") + " 本批全部返回「已售罄」，可能被平台限流，建议稍后再试或先人工确认链接。"
            self.store.finish_job(job_id, state, message or "已完成。")
            with self._lock:
                self._cancelled.discard(job_id)
