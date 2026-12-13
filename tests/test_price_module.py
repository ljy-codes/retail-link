import base64
import io
import os
import sqlite3
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

from openpyxl import load_workbook

from backend import price_reader
from backend.price_api import PriceAPI
from backend.price_store import PriceStore

MALL_URL = ("https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=6325319409705"
            "&goods_sn=SN&share_h5_land_img_key=mc%3Ash%3Ahash%3A834382532927%3A936605887")


def success(price=12.3, **extra):
    base = {"status": "price_read", "price": price, "priceType": "plain", "title": "测试商品",
            "goodsId": "1", "sourceType": "dom", "soldOut": False}
    base.update(extra)
    return base


def add(store, url, goods_id, title="商品", store_id="", region="", **extra):
    return store.create_product({
        "url": url, "url_key": url, "goods_id": goods_id, "platform": "mall",
        "url_type": "mall_share", "title": title, "store_id": store_id, "region": region, **extra,
    })


def write_cookie_db(path, rows=(("mobile.yangkeduo.com", "PDDAccessToken"),)):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE cookies (host_key TEXT, name TEXT)")
        conn.executemany("INSERT INTO cookies (host_key, name) VALUES (?, ?)", rows)
        conn.commit()
    finally:
        conn.close()


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = PriceStore(Path(self.directory.name) / "p.sqlite3")

    def tearDown(self):
        self.directory.cleanup()

    def test_failure_never_overwrites_price(self):
        pid = add(self.store, "https://x/1", "1")
        self.store.mark_success(pid, success(59.8))
        before = self.store.get_product(pid)
        self.store.mark_failure(pid, "parse_failed", "结构变化")
        after = self.store.get_product(pid)
        self.assertEqual(after["price"], 59.8)
        self.assertEqual(after["last_success_at"], before["last_success_at"])
        self.assertEqual(after["last_failed"], 1)
        self.assertEqual(after["status"], "parse_failed")
        self.assertEqual(after["freshness"], "stale")

    def test_three_product_failures_pause_but_login_does_not(self):
        pid = add(self.store, "https://x/2", "2")
        for _ in range(3):
            self.store.mark_failure(pid, "invalid_url", "坏链接")
        product = self.store.get_product(pid)
        self.assertEqual(product["fail_count"], 3)
        self.assertEqual(product["enabled"], 0)

        other = add(self.store, "https://x/3", "3")
        for _ in range(4):
            self.store.mark_status(other, "login_required", "需要登录")
        self.assertEqual(self.store.get_product(other)["enabled"], 1)
        self.assertEqual(self.store.get_product(other)["fail_count"], 0)

    def test_success_clears_pause_and_force_restores(self):
        pid = add(self.store, "https://x/4", "4")
        for _ in range(3):
            self.store.mark_failure(pid, "delisted", "下架")
        self.assertEqual(self.store.get_product(pid)["enabled"], 0)
        self.store.mark_success(pid, success(9.9))
        product = self.store.get_product(pid)
        self.assertEqual(product["enabled"], 1)
        self.assertEqual(product["fail_count"], 0)

    def test_records_keep_newest_200(self):
        pid = add(self.store, "https://x/5", "5")
        for index in range(250):
            self.store.add_record(pid, success(index + 0.5))
        rows = self.store.records(pid, limit=200)
        self.assertEqual(len(rows), 200)
        self.assertEqual(rows[0]["price"], 249.5)
        self.assertEqual(rows[-1]["price"], 50.5)
        summary = self.store.record_summary(pid)
        self.assertEqual(summary["total"], 200)
        self.assertEqual(summary["latest"], 249.5)

    def test_sparklines_returns_recent_points_in_time_order(self):
        pid = add(self.store, "https://x/spark", "SP")
        other = add(self.store, "https://x/spark2", "SP2")
        for price in (10, 11, 9, 12):
            self.store.mark_success(pid, success(price))
        self.store.mark_success(other, success(5))
        data = self.store.sparklines([pid, other], limit=3)
        self.assertEqual([point["price"] for point in data[pid]], [11, 9, 12])
        self.assertEqual(len(data[other]), 1)
        self.assertEqual(self.store.sparklines([]), {})

    def test_list_filter_sort_and_page(self):
        for index in range(12):
            pid = add(self.store, f"https://x/list{index}", f"L{index}", title=f"商品{index:02d}")
            if index % 2 == 0:
                self.store.mark_success(pid, success(10 + index))
        page = self.store.list_products(page=1, size=5, sort="price_desc")
        self.assertEqual(page["total"], 12)
        self.assertEqual(len(page["items"]), 5)
        self.assertEqual(page["items"][0]["price"], 20)
        self.assertEqual(self.store.list_products(size=50)["total"], 12)

    def test_same_goods_in_two_regions_and_region_filter(self):
        first = add(self.store, "https://x/nj", "9340", store_id="nj-store", region="南京")
        second = add(self.store, "https://x/bj", "9340", store_id="bj-store", region="北京")
        self.assertNotEqual(first, second)
        self.assertEqual(self.store.list_products(region="南京")["total"], 1)
        self.assertEqual(self.store.list_products(region="北京")["total"], 1)
        self.assertEqual(self.store.list_products()["total"], 2)

    def test_region_configuration_defaults_and_update(self):
        self.assertEqual(self.store.regions(), ["徐州", "南京", "苏州", "无锡", "芜湖"])
        saved = self.store.set_regions(["南京", "北京", "南京", " "])
        self.assertEqual(saved, ["南京", "北京"])
        self.assertEqual(self.store.regions(), ["南京", "北京"])

    def test_duplicate_detection_and_soft_delete(self):
        add(self.store, "https://x/dup", "DUP", store_id="s1")
        self.assertIsNotNone(self.store.find_duplicate("DUP", "mall", "https://x/dup", "s1"))
        self.assertIsNone(self.store.find_duplicate("DUP", "mall", "https://x/dup-bj", "s2"))
        pid = add(self.store, "https://x/dup2", "DUP2")
        self.store.soft_delete(pid)
        self.assertEqual(self.store.list_products(size=50)["total"], 1)
        self.assertIsNone(self.store.find_duplicate("DUP2", "mall", "https://x/dup2"))


    def test_order_prices_persist_original_and_final(self):
        pid = add(self.store, "https://x/final", "F1")
        self.store.mark_success(pid, success(7.0, originalPrice=9.99, discount=2.99,
                                             sourceType="order_confirm"))
        product = self.store.get_product(pid)
        self.assertEqual(product["price"], 7.0)
        self.assertEqual(product["original_price"], 9.99)
        self.assertEqual(product["promotion_discount"], 2.99)
        self.assertEqual(product["final_price"], 7.0)
        record = self.store.records(pid, limit=1)[0]
        self.assertEqual(record["original_price"], 9.99)
        self.assertEqual(record["discount"], 2.99)
        self.assertEqual(record["final_price"], 7.0)

    def test_final_price_equals_price_without_discount(self):
        pid = add(self.store, "https://x/nodisc", "ND")
        self.store.mark_success(pid, success(9.9))
        product = self.store.get_product(pid)
        self.assertIsNone(product["promotion_discount"])
        self.assertEqual(product["final_price"], 9.9)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        profile = Path(self.directory.name) / "isolated-price-browser"
        isolation = mock.patch.object(price_reader, "profile_dir", return_value=profile)
        isolation.start()
        self.addCleanup(isolation.stop)
        self.api = None

    def tearDown(self):
        if self.api is not None:
            for _ in range(100):
                if not self.api.store.active_job():
                    break
                time.sleep(0.02)
        time.sleep(0.05)
        self.directory.cleanup()

    def _wait(self, job_id):
        for _ in range(300):
            job = self.api.store.get_job(job_id)
            if job["state"] != "running":
                return job
            time.sleep(0.02)
        return self.api.store.get_job(job_id)

    def test_cancel_interrupts_interval_sleep_promptly(self):
        self.api = PriceAPI(self.directory.name, reader=lambda url: success(1.0), interval=5)
        pid = add(self.api.store, "https://x/cancel", "CANCEL")
        job = self.api.runner.start("manual", [pid])
        for _ in range(300):
            current = self.api.store.get_job(job["id"])
            if current["success"] >= 1:
                break
            time.sleep(0.02)
        started = time.time()
        self.api.runner.cancel(job["id"])
        finished = self.api.store.get_job(job["id"])
        for _ in range(300):
            finished = self.api.store.get_job(job["id"])
            if finished["state"] in {"cancelled", "done", "failed"} or str(finished["state"]).startswith("paused"):
                break
            time.sleep(0.02)
        self.assertEqual(finished["state"], "cancelled")
        self.assertLess(time.time() - started, 2.0)

    def test_cancel_paused_job_finishes_immediately(self):
        self.api = PriceAPI(self.directory.name, reader=lambda url: {"status": "blocked", "message": "占位"}, interval=0)
        pid = add(self.api.store, "https://x/paused-cancel", "PC")
        job = self.api.runner.start("manual", [pid])
        for _ in range(400):
            current = self.api.store.get_job(job["id"])
            if str(current["state"]).startswith("paused"):
                break
            time.sleep(0.02)
        self.assertTrue(str(self.api.store.get_job(job["id"])["state"]).startswith("paused"))
        result = self.api.runner.cancel(job["id"])
        self.assertEqual(result["state"], "cancelled")
        self.assertIsNone(self.api.store.active_job())

    def test_cancel_finished_job_keeps_terminal_state(self):
        self.api = PriceAPI(self.directory.name, reader=lambda url: success(2.0), interval=0)
        pid = add(self.api.store, "https://x/done-cancel", "DC")
        job = self.api.runner.start("manual", [pid])
        for _ in range(400):
            current = self.api.store.get_job(job["id"])
            if current["state"] == "done":
                break
            time.sleep(0.02)
        self.assertEqual(self.api.store.get_job(job["id"])["state"], "done")
        result = self.api.runner.cancel(job["id"])
        self.assertEqual(result["state"], "done")

    def test_job_applies_statuses_and_pauses_on_environment_issue(self):
        script = [success(7.7), {"status": "login_required", "message": "需要登录"}, success(1.1)]
        calls = {"n": 0}

        def reader(url):
            item = script[min(calls["n"], len(script) - 1)]
            calls["n"] += 1
            return item

        self.api = PriceAPI(self.directory.name, reader=reader, interval=0)
        store = self.api.store
        ids = [add(store, f"https://x/r{i}", f"R{i}", title=f"品{i}") for i in range(3)]
        job = self.api.runner.start("selected", ids)
        done = self._wait(job["id"])
        self.assertEqual(done["state"], "paused_login")
        self.assertEqual(store.get_product(ids[0])["price"], 7.7)
        self.assertEqual(store.get_product(ids[1])["status"], "login_required")
        self.assertEqual(store.get_product(ids[2])["status"], "pending")
        self.assertEqual(calls["n"], 2)
        self.assertEqual(done["success"], 1)
        self.assertEqual(done["failed"], 1)

    def test_stale_running_job_does_not_block_new_job(self):
        self.api = PriceAPI(self.directory.name, reader=lambda url: success(1), interval=0)
        self.api.store.create_job("deadbeef", "all", 1)
        self.assertEqual(self.api.store.active_job()["id"], "deadbeef")
        refreshed = PriceAPI(self.directory.name, reader=lambda url: success(1), interval=0)
        self.assertIsNone(refreshed.store.active_job())
        ids = [add(refreshed.store, "https://x/stale", "S")]
        job = refreshed.runner.start("selected", ids)
        self.assertEqual(job["total"], 1)

    def test_main_cooldown_does_not_block_mall_job(self):
        self.api = PriceAPI(self.directory.name, reader=lambda url: success(9.9), interval=0)
        self.api.store.start_cooldown(3600, platform="main")
        mall_id = add(self.api.store, "https://x/mall-cool", "MCOOL")
        job = self.api.runner.start("selected", [mall_id])
        done = self._wait(job["id"])
        self.assertEqual(done["success"], 1)
        self.assertEqual(self.api.store.get_product(mall_id)["price"], 9.9)

    def test_mixed_job_skips_cooling_main_but_updates_mall(self):
        self.api = PriceAPI(self.directory.name, reader=lambda url: success(6.6), interval=0)
        self.api.store.start_cooldown(3600, platform="main")
        main_id = self.api.store.create_product({
            "url": "https://x/main-cool", "url_key": "main-cool", "goods_id": "MC",
            "platform": "main", "url_type": "goods"})
        mall_id = add(self.api.store, "https://x/mall-ok", "MOK")
        job = self.api.runner.start("selected", [main_id, mall_id])
        done = self._wait(job["id"])
        self.assertEqual(done["success"], 1)
        self.assertEqual(done["skipped"], 1)
        self.assertEqual(self.api.store.get_product(main_id)["price"], None)

    def test_rejects_second_job_while_running(self):
        blocker = {"release": False}

        def reader(url):
            while not blocker["release"]:
                time.sleep(0.01)
            return success(1)

        self.api = PriceAPI(self.directory.name, reader=reader, interval=0)
        ids = [add(self.api.store, "https://x/busy", "B")]
        self.api.runner.start("selected", ids)
        with self.assertRaises(RuntimeError):
            self.api.runner.start("selected", ids)
        blocker["release"] = True
        for _ in range(200):
            if not self.api.store.active_job():
                break
            time.sleep(0.02)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        store_reader = mock.patch.object(price_reader, "mall_store_goods", return_value={"status": "ok", "storeName": "新门店", "items": []})
        store_reader.start()
        self.addCleanup(store_reader.stop)

    def tearDown(self):
        self.directory.cleanup()

    def _call(self, api, method, path, body=None, query=None):
        holder = {}

        def send(payload, status=200):
            holder["payload"] = payload
            holder["status"] = status
            return True

        handled = api.handle(method, path, query or {}, body or {}, send)
        self.assertIsNot(handled, False)
        return holder["payload"]

    def test_create_list_and_region(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        created = self._call(api, "POST", "/api/price/products",
                             {"url": MALL_URL, "region": "南京"})
        self.assertEqual(created["goods_id"], "834382532927")
        self.assertEqual(created["region"], "南京")
        self.assertEqual(created["status"], "pending")
        listed = self._call(api, "GET", "/api/price/products", query={"region": ["南京"]})
        self.assertEqual(listed["total"], 1)
        self.assertIn("南京", listed["regions"])
        with self.assertRaises(ValueError):
            api.handle("POST", "/api/price/products", {}, {"url": MALL_URL, "region": "南京"}, lambda *a, **k: True)

    def test_main_site_is_saved_and_supported(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        created = self._call(api, "POST", "/api/price/products",
                             {"url": "https://mobile.yangkeduo.com/goods.html?goods_id=123456", "region": "南京"})
        self.assertEqual(created["platform"], "main")
        self.assertEqual(created["status"], "pending")
        self.assertEqual(api.store.ids_for_all(), [created["id"]])

    def test_legacy_unsupported_status_is_reset(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        pid = api.store.create_product({
            "url": "https://mobile.yangkeduo.com/goods.html?goods_id=9",
            "url_key": "k9", "goods_id": "9", "platform": "main", "url_type": "goods",
            "status": "unsupported_channel", "status_reason": "旧状态"})
        PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        product = api.store.get_product(pid)
        self.assertEqual(product["status"], "pending")
        self.assertEqual(product["status_reason"], "")

    def test_main_site_items_are_capped_per_job(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(3.3), interval=0)
        api.runner.main_interval = 0
        store = api.store
        ids = [store.create_product({"url": f"https://x/m{i}", "url_key": f"m{i}", "goods_id": f"m{i}",
                                     "platform": "main", "url_type": "goods"}) for i in range(5)]
        job = api.runner.start("selected", ids)
        for _ in range(300):
            current = store.get_job(job["id"])
            if current["state"] != "running":
                break
            time.sleep(0.02)
        self.assertEqual(current["success"], 3)
        self.assertEqual(current["skipped"], 2)

    def test_records_and_summary_endpoints(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(5.5), interval=0)
        created = self._call(api, "POST", "/api/price/products", {"url": MALL_URL, "region": "南京"})
        api.store.mark_success(created["id"], success(5.5))
        rows = self._call(api, "GET", f"/api/price/products/{created['id']}/records")
        self.assertEqual(len(rows["items"]), 1)
        summary = self._call(api, "GET", f"/api/price/products/{created['id']}/records/summary")
        self.assertEqual(summary["latest"], 5.5)

    def test_list_includes_price_sparkline(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        created = self._call(api, "POST", "/api/price/products", {"url": MALL_URL, "region": "南京"})
        api.store.mark_success(created["id"], success(5.5))
        api.store.mark_success(created["id"], success(6.5))
        listed = self._call(api, "GET", "/api/price/products")
        item = next(row for row in listed["items"] if row["id"] == created["id"])
        self.assertEqual([point["price"] for point in item["spark"]], [5.5, 6.5])

    def test_export_returns_xlsx_with_region_and_price(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        created = self._call(api, "POST", "/api/price/products",
                             {"url": MALL_URL, "region": "北京"})
        api.store.mark_success(created["id"], success(35.99))
        export = self._call(api, "POST", "/api/price/export", {"filters": {"region": "北京"}})
        self.assertIn("价格记录", export["filename"])
        data = base64.b64decode(export["dataBase64"])
        workbook = load_workbook(io.BytesIO(data))
        sheet = workbook["价格记录"]
        self.assertEqual(sheet["D2"].value, "北京")
        self.assertAlmostEqual(sheet["G2"].value, 35.99)
        self.assertIn("导出说明", workbook.sheetnames)

    def test_export_and_matrix_include_original_and_final(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        created = self._call(api, "POST", "/api/price/products",
                             {"url": MALL_URL, "region": "南京"})
        api.store.mark_success(created["id"], success(7.0, originalPrice=9.99, discount=2.99,
                                                     sourceType="order_confirm"))
        export = self._call(api, "POST", "/api/price/export", {"filters": {}})
        workbook = load_workbook(io.BytesIO(base64.b64decode(export["dataBase64"])))
        sheet = workbook["价格记录"]
        headers = [cell.value for cell in sheet[1]]
        self.assertIn("原价(元)", headers)
        self.assertIn("到手价(元)", headers)
        self.assertAlmostEqual(sheet["G2"].value, 9.99)
        self.assertAlmostEqual(sheet["H2"].value, 7.0)
        matrix = self._call(api, "GET", "/api/price/matrix")
        item = next(i for i in matrix["items"] if i["goodsId"] == "834382532927")
        self.assertAlmostEqual(item["regions"]["南京"]["finalPrice"], 7.0)
        self.assertAlmostEqual(item["regions"]["南京"]["originalPrice"], 9.99)

    def test_update_promotion_discount(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        created = self._call(api, "POST", "/api/price/products", {"url": MALL_URL, "region": "南京"})
        updated = self._call(api, "POST", f"/api/price/products/{created['id']}",
                             {"promotionDiscount": 1.5})
        self.assertAlmostEqual(updated["promotion_discount"], 1.5)
        cleared = self._call(api, "POST", f"/api/price/products/{created['id']}",
                             {"promotionDiscount": None})
        self.assertIsNone(cleared["promotion_discount"])

    def test_schedule_settings_and_validation(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        data = self._call(api, "GET", "/api/price/schedule")
        items = {item["platform"]: item for item in data["items"]}
        self.assertEqual(items["main"]["intervalMinutes"], 300)
        self.assertEqual(items["main"]["minMinutes"], 120)
        self.assertEqual(items["mall"]["intervalMinutes"], 30)
        updated = self._call(api, "POST", "/api/price/schedule",
                             {"platform": "mall", "enabled": True, "intervalMinutes": 35})
        mall = next(item for item in updated["items"] if item["platform"] == "mall")
        self.assertTrue(mall["enabled"])
        self.assertEqual(mall["intervalMinutes"], 35)
        with self.assertRaises(ValueError):
            api.handle("POST", "/api/price/schedule", {},
                       {"platform": "main", "enabled": True, "intervalMinutes": 60}, lambda *a, **k: True)

    def test_region_endpoints(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        regions = self._call(api, "GET", "/api/price/regions")
        self.assertEqual(regions["items"], ["徐州", "南京", "苏州", "无锡", "芜湖"])
        updated = self._call(api, "POST", "/api/price/regions", {"regions": ["南京", "常州"]})
        self.assertEqual(updated["items"], ["南京", "常州"])

    def test_matrix_groups_registered_regions_only(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        store = api.store
        first = store.create_product({"url": "https://x/nj", "url_key": "nj", "goods_id": "G1",
                                      "platform": "mall", "url_type": "mall_share", "title": "同品",
                                      "store_id": "s1", "region": "南京"})
        second = store.create_product({"url": "https://x/bj", "url_key": "bj", "goods_id": "G1",
                                       "platform": "mall", "url_type": "mall_share", "title": "同品",
                                       "store_id": "s2", "region": "北京"})
        store.mark_success(first, success(10.0))
        store.mark_success(second, success(12.5))
        api.store.set_regions(["南京", "北京"])
        matrix = self._call(api, "GET", "/api/price/matrix")
        self.assertEqual(matrix["regions"], ["南京", "北京"])
        item = matrix["items"][0]
        self.assertEqual(item["regions"]["南京"]["price"], 10.0)
        self.assertEqual(item["regions"]["北京"]["price"], 12.5)
        self.assertEqual(item["spread"], 2.5)
        self.assertEqual(item["lowRegion"], "南京")
        self.assertEqual(item["highRegion"], "北京")
        self.assertNotIn("上海", matrix["regions"])

    def test_matrix_uses_unknown_for_unconfigured_region(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        pid = api.store.create_product({"url": "https://x/unk", "url_key": "unk", "goods_id": "UNK",
            "platform": "mall", "url_type": "mall_share", "title": "未知地区商品", "store_id": "s1", "region": "不存在"})
        api.store.mark_success(pid, success(5.0))
        matrix = self._call(api, "GET", "/api/price/matrix")
        self.assertIn("未知", matrix["regions"])
        item = next(i for i in matrix["items"] if i["goodsId"] == "UNK")
        self.assertIn("未知", item["regions"])

    def test_session_clear_does_not_touch_products(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        created = self._call(api, "POST", "/api/price/products", {"url": MALL_URL, "region": "南京"})
        api.store.mark_success(created["id"], success(8.8))
        with tempfile.TemporaryDirectory() as profile:
            Path(profile, "Default").mkdir()
            write_cookie_db(Path(profile, "Default", "Cookies"))
            original = price_reader.profile_dir
            price_reader.profile_dir = lambda: Path(profile)
            try:
                status = self._call(api, "GET", "/api/price/session")
                self.assertTrue(status["present"])
                self._call(api, "POST", "/api/price/session/clear", {})
                self.assertFalse(Path(profile).exists())
            finally:
                price_reader.profile_dir = original
        self.assertEqual(self._call(api, "GET", "/api/price/products")["total"], 1)
        self.assertEqual(api.store.get_product(created["id"])["price"], 8.8)

    def _session_with_profile(self, layout):
        with tempfile.TemporaryDirectory() as profile:
            for relative, size in layout:
                path = Path(profile, relative)
                path.parent.mkdir(parents=True, exist_ok=True)
                if size:
                    write_cookie_db(path)
                else:
                    path.write_bytes(b"")
            original = price_reader.profile_dir
            price_reader.profile_dir = lambda: Path(profile)
            try:
                return price_reader.session_status()
            finally:
                price_reader.profile_dir = original

    def test_profile_snapshot_can_be_forced(self):
        with tempfile.TemporaryDirectory() as profile:
            Path(profile, "Default", "Network").mkdir(parents=True)
            Path(profile, "Default", "Network", "Cookies").write_bytes(b"x" * 8)
            with price_reader._browser_profile(Path(profile), force_copy=True) as used:
                self.assertNotEqual(Path(used), Path(profile))
                self.assertTrue(Path(used, "Default", "Network", "Cookies").exists())
            self.assertFalse(Path(used).exists())

    def test_session_status_reads_network_cookie_db(self):
        # Current Windows Chrome keeps cookies in Default/Network/Cookies.
        status = self._session_with_profile([("Default/Network/Cookies", 64)])
        self.assertTrue(status["present"])
        self.assertIsNotNone(status["lastActivityAt"])

    def test_session_status_ignores_empty_cookie_db(self):
        status = self._session_with_profile([("Default/Network/Cookies", 0), ("Default/Cookies", 0)])
        self.assertFalse(status["present"])
        self.assertIsNone(status["lastActivityAt"])

    def test_session_status_uses_newest_cookie_db(self):
        with tempfile.TemporaryDirectory() as profile:
            legacy = Path(profile, "Default", "Cookies")
            legacy.parent.mkdir(parents=True)
            write_cookie_db(legacy)
            current = Path(profile, "Default", "Network", "Cookies")
            current.parent.mkdir(parents=True)
            write_cookie_db(current)
            os.utime(legacy, (1_700_000_000, 1_700_000_000))
            os.utime(current, (1_800_000_000, 1_800_000_000))
            original = price_reader.profile_dir
            price_reader.profile_dir = lambda: Path(profile)
            try:
                status = price_reader.session_status()
            finally:
                price_reader.profile_dir = original
        self.assertTrue(status["present"])
        self.assertEqual(status["lastActivityAt"], "2027-01-15T08:00:00+00:00")


    def _session_with_cookie_rows(self, rows):
        import sqlite3
        with tempfile.TemporaryDirectory() as profile:
            db = Path(profile, "Default", "Network", "Cookies")
            db.parent.mkdir(parents=True)
            conn = sqlite3.connect(str(db))
            try:
                conn.execute("CREATE TABLE cookies (host_key TEXT, name TEXT)")
                conn.executemany("INSERT INTO cookies (host_key, name) VALUES (?, ?)", rows)
                conn.commit()
            finally:
                conn.close()
            original = price_reader.profile_dir
            price_reader.profile_dir = lambda: Path(profile)
            try:
                return price_reader.session_status()
            finally:
                price_reader.profile_dir = original

    def test_session_status_rejects_anonymous_profile(self):
        # Opening the login window creates a non-empty Cookies DB with only
        # device identifiers; that must not be reported as "logged in".
        status = self._session_with_cookie_rows([("mobile.yangkeduo.com", "api_uid")])
        self.assertFalse(status["present"])
        self.assertIsNotNone(status["lastActivityAt"])

    def test_session_status_accepts_pdd_auth_cookie(self):
        status = self._session_with_cookie_rows([
            ("mobile.yangkeduo.com", "PDDAccessToken"),
            ("mobile.yangkeduo.com", "api_uid"),
        ])
        self.assertTrue(status["present"])

    def test_session_status_ignores_other_site_cookies(self):
        status = self._session_with_cookie_rows([("example.com", "PDDAccessToken")])
        self.assertFalse(status["present"])

class StoreRuleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        store_reader = mock.patch.object(price_reader, "mall_store_goods", return_value={"status": "ok", "storeName": "新门店", "items": []})
        store_reader.start()
        self.addCleanup(store_reader.stop)
        self.api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        self.store = self.api.store

    def tearDown(self):
        self.directory.cleanup()

    def _call(self, method, path, body=None, query=None):
        holder = {}

        def send(payload, status=200):
            holder["payload"] = payload
            holder["status"] = status
            return True

        handled = self.api.handle(method, path, query or {}, body or {}, send)
        self.assertIsNot(handled, False)
        return holder["payload"], holder["status"]

    def test_store_create_requires_region_name_and_digits(self):
        with self.assertRaises(ValueError):
            self.store.upsert_store({"name": "店", "storeId": "8104265253266"})
        with self.assertRaises(ValueError):
            self.store.upsert_store({"region": "南京", "name": "", "storeId": "8104265253266"})
        with self.assertRaises(ValueError):
            self.store.upsert_store({"region": "南京", "name": "店", "storeId": ""})
        with self.assertRaises(ValueError):
            self.store.upsert_store({"region": "南京", "name": "店", "storeId": "81042abc"})

    def test_store_id_is_globally_unique_across_regions(self):
        created = self.store.upsert_store(
            {"region": "南京", "name": "宏达店", "storeId": "8104265253266"})
        with self.assertRaises(ValueError) as ctx:
            self.store.upsert_store(
                {"region": "苏州", "name": "另一家", "storeId": "8104265253266"})
        self.assertIn("已归属", str(ctx.exception))
        self.assertEqual(len(self.store.stores()), 1)
        edited = self.store.upsert_store({
            "id": created["id"], "region": "南京", "name": "宏达店改名",
            "storeId": "8104265253266"})
        self.assertEqual(edited["id"], created["id"])
        self.assertEqual(edited["name"], "宏达店改名")

    def test_delete_store_with_products_is_rejected(self):
        store = self.store.upsert_store(
            {"region": "南京", "name": "宏达店", "storeId": "8104265253266"})
        pid = add(self.store, "https://x/keep", "KEEP", store_id="8104265253266", region="南京")
        with self.assertRaises(ValueError) as ctx:
            self.store.delete_store(store["id"])
        self.assertIn("1 个商品", str(ctx.exception))
        payload, status = self._call("POST", f"/api/price/stores/{store['id']}/delete")
        self.assertEqual(status, 409)
        self.assertIn("1 个商品", payload["error"])
        self.assertIsNotNone(self.store.get_store(store["id"]))
        self.store.soft_delete(pid)
        # soft-deleted products no longer block deletion
        self.store.delete_store(store["id"])
        self.assertIsNone(self.store.get_store(store["id"]))

    def test_product_create_requires_region_and_autocreates_store(self):
        with self.assertRaises(ValueError):
            self.api.handle("POST", "/api/price/products", {},
                            {"url": MALL_URL}, lambda *a, **k: True)
        created, _ = self._call("POST", "/api/price/products",
                                {"url": MALL_URL, "region": "南京", "storeName": "新门店"})
        self.assertEqual(created["region"], "南京")
        store = self.store.find_store("6325319409705")
        self.assertIsNotNone(store)
        self.assertEqual(store["region"], "南京")
        self.assertEqual(store["name"], "新门店")
        self.assertEqual(store["productCount"], 1)

    def test_product_region_must_match_store(self):
        self.store.upsert_store(
            {"region": "南京", "name": "宏达店", "storeId": "6325319409705"})
        with self.assertRaises(ValueError) as ctx:
            self.api.handle("POST", "/api/price/products", {},
                            {"url": MALL_URL, "region": "北京"}, lambda *a, **k: True)
        self.assertIn("归属南京", str(ctx.exception))
        created, _ = self._call("POST", "/api/price/products",
                                {"url": MALL_URL, "region": "南京"})
        with self.assertRaises(ValueError):
            self.api.handle("POST", f"/api/price/products/{created['id']}", {},
                            {"region": "北京"}, lambda *a, **k: True)
        with self.assertRaises(ValueError):
            self.api.handle("POST", f"/api/price/products/{created['id']}", {},
                            {"region": ""}, lambda *a, **k: True)

    def test_region_delete_protection(self):
        self.store.set_regions(["南京", "苏州"])
        self.store.upsert_store({"region": "南京", "name": "店", "storeId": "8104265253266"})
        with self.assertRaises(ValueError) as ctx:
            self.store.set_regions(["苏州"])
        self.assertIn("门店", str(ctx.exception))
        self.store.set_regions(["南京", "苏州"])
        add(self.store, "https://x/r", "R1", store_id="other", region="苏州")
        with self.assertRaises(ValueError) as ctx:
            self.store.set_regions(["南京"])
        self.assertIn("商品", str(ctx.exception))

    def test_startup_migration_backfills_stores_and_regions(self):
        import sqlite3
        path = Path(self.directory.name) / "legacy.sqlite3"
        legacy = PriceStore(path)
        pid = legacy.create_product({
            "url": "https://x/legacy", "url_key": "legacy", "goods_id": "",
            "platform": "mall", "url_type": "mall_share", "title": "旧商品",
            "store_id": "8104265253266", "store_name": "旧门店", "region": ""})
        conn = sqlite3.connect(str(path))
        try:
            conn.execute("DROP INDEX IF EXISTS idx_price_store_store")
            conn.execute("INSERT INTO price_store(region, name, store_id, sample_url, created_at, updated_at)"
                         " VALUES('南京','旧门店','8104265253266','','2020-01-01T00:00:00+00:00','2020-01-01T00:00:00+00:00')")
            conn.execute("INSERT INTO price_store(region, name, store_id, sample_url, created_at, updated_at)"
                         " VALUES('苏州','重复店','8104265253266','','2020-01-02T00:00:00+00:00','2020-01-02T00:00:00+00:00')")
            conn.commit()
        finally:
            conn.close()
        migrated = PriceStore(path)
        stores = migrated.stores()
        self.assertEqual(len(stores), 1)
        self.assertEqual(stores[0]["region"], "南京")
        product = migrated.get_product(pid)
        self.assertEqual(product["region"], "南京")
        summary = migrated.migration_summary()
        self.assertEqual(summary.get("productsRegionFilled"), 1)

    def test_batch_add_rejects_store_without_region(self):
        store = self.store.upsert_store(
            {"region": "南京", "name": "店", "storeId": "8104265253266"})
        with self.store._lock, self.store._db() as conn:
            conn.execute("UPDATE price_store SET region = '' WHERE id = ?", (store["id"],))
        with self.assertRaises(ValueError):
            self.api.handle("POST", "/api/price/products/batch-add", {},
                            {"storeRowId": store["id"],
                             "items": [{"goodsId": "G1", "title": "x", "price": 1}]},
                            lambda *a, **k: True)


if __name__ == "__main__":
    unittest.main()


MALL_LIST_HTML = (
    '<html><body><script>window.rawData={"data":{"initialChunkData":{"mallStore":'
    '{"goodsListChunk":{"goodsList":['
    '{"goodsId":329896429454,"goodsName":"心相印经典系列抽纸XS码三层 100抽*6包/提","price":490,'
    '"cartExtMap":{"list_activity_price":699},"storeId":8104265253266,"hasSoldOut":false},'
    '{"goodsId":111,"goodsName":"维达抽纸 3层100抽","price":1290,"cartExtMap":{},"hasSoldOut":true}'
    '],"hasMore":false}}},"initialData":{"bizData":{"storeInfo":{"storeName":"多多买菜（测试店）"}}}}}</script></body></html>'
)


class StoreConfigTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = PriceStore(Path(self.directory.name) / "p.sqlite3")

    def tearDown(self):
        self.directory.cleanup()

    def test_store_config_crud_and_dedupe(self):
        created = self.store.upsert_store({
            "region": "南京", "name": "宏达烟酒", "storeId": "8104265253266",
            "sampleUrl": "https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=8104265253266",
        })
        self.assertEqual(created["storeId"], "8104265253266")
        self.assertEqual(created["region"], "南京")
        again = self.store.upsert_store({"region": "南京", "name": "宏达烟酒改名",
                                         "storeId": "8104265253266"})
        self.assertEqual(again["id"], created["id"])
        self.assertEqual(again["name"], "宏达烟酒改名")
        self.assertEqual(len(self.store.stores()), 1)
        self.assertEqual(self.store.stores("南京")[0]["id"], created["id"])
        self.assertEqual(self.store.stores("苏州"), [])
        self.assertEqual(self.store.find_store("8104265253266")["id"], created["id"])
        self.store.delete_store(created["id"])
        self.assertIsNone(self.store.get_store(created["id"]))

    def test_store_requires_name_and_parses_store_id_from_url(self):
        with self.assertRaises(ValueError):
            self.store.upsert_store({"region": "南京", "name": "", "storeId": "123456"})
        with self.assertRaises(ValueError):
            self.store.upsert_store({"region": "南京", "name": "测试", "storeId": ""})
        parsed = self.store.upsert_store({
            "region": "南京", "name": "测试",
            "sampleUrl": "https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=8104265253266&x=1",
        })
        self.assertEqual(parsed["storeId"], "8104265253266")

    def test_existing_store_goods_maps_live_products(self):
        pid = add(self.store, "https://x/a", "G1", store_id="s1")
        other = add(self.store, "https://x/b", "G2", store_id="s2")
        self.assertEqual(self.store.existing_store_goods("s1"), {"G1": pid})
        self.assertEqual(self.store.existing_store_goods("s2"), {"G2": other})
        self.assertEqual(self.store.existing_store_goods("none"), {})


class StoreSearchParserTests(unittest.TestCase):
    def test_parse_mall_goods_extracts_prices_and_store(self):
        parsed = price_reader.parse_mall_goods(MALL_LIST_HTML)
        self.assertEqual(parsed["storeName"], "测试店")
        self.assertEqual(len(parsed["items"]), 2)
        first = parsed["items"][0]
        self.assertEqual(first["goodsId"], "329896429454")
        self.assertEqual(first["price"], 4.9)
        self.assertEqual(first["originalPrice"], 6.99)
        self.assertTrue(parsed["items"][1]["soldOut"])

    def test_keyword_and_price_filter(self):
        items = price_reader.parse_mall_goods(MALL_LIST_HTML)["items"]
        hit = price_reader.search_store_goods(items, "心相印抽纸")
        self.assertEqual([row["goodsId"] for row in hit], ["329896429454"])
        self.assertGreater(hit[0]["matchScore"], 0.5)
        cheap = price_reader.search_store_goods(items, "", price_max=10)
        self.assertEqual([row["goodsId"] for row in cheap], ["329896429454"])
        original = price_reader.search_store_goods(items, "", price_min=6, basis="original")
        self.assertEqual(original[0]["goodsId"], "329896429454")
        self.assertEqual(price_reader.search_store_goods(items, "不存在的商品"), [])

    def test_mall_goods_url_is_readable_shape(self):
        url = price_reader.mall_goods_url("8104265253266", "329896429454")
        self.assertIn("store_id=8104265253266", url)
        self.assertIn("mc%3Ash%3Ahash%3A329896429454%3A0", url)


class StoreSearchApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)

    def tearDown(self):
        self.directory.cleanup()

    def _call(self, method, path, body=None, query=None):
        holder = {}

        def send(payload, status=200):
            holder["payload"] = payload
            holder["status"] = status
            return True

        handled = self.api.handle(method, path, query or {}, body or {}, send)
        self.assertIsNot(handled, False)
        return holder["payload"]

    def test_store_endpoints(self):
        created = self._call("POST", "/api/price/stores", {
            "region": "南京", "name": "宏达烟酒", "storeId": "8104265253266"})
        self.assertEqual(created["store"]["storeId"], "8104265253266")
        listed = self._call("GET", "/api/price/stores", query={"region": ["南京"]})
        self.assertEqual(len(listed["items"]), 1)
        self.assertIn("南京", listed["regions"])
        fetched = self._call("GET", f"/api/price/stores/{created['store']['id']}")
        self.assertEqual(fetched["name"], "宏达烟酒")
        self._call("POST", f"/api/price/stores/{created['store']['id']}/delete")
        self.assertEqual(self._call("GET", "/api/price/stores")["items"], [])

    def test_store_search_marks_existing_and_filters_price(self):
        store = self._call("POST", "/api/price/stores", {
            "region": "南京", "name": "测试店", "storeId": "8104265253266"})["store"]
        existing = self._call("POST", "/api/price/products/batch-add", {
            "storeRowId": store["id"],
            "items": [{"goodsId": "329896429454", "title": "心相印抽纸", "price": 4.9}],
        })
        self.assertEqual(existing["addedCount"], 1)
        listing = {
            "status": "ok", "storeName": "测试店", "message": "仅首屏",
            "items": price_reader.parse_mall_goods(MALL_LIST_HTML)["items"],
        }
        with mock.patch.object(price_reader, "mall_store_goods", return_value=listing):
            result = self._call("POST", "/api/price/store-search", {
                "storeRowId": store["id"], "keyword": "心相印", "priceMin": 1, "priceMax": 10})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertEqual(item["goodsId"], "329896429454")
        self.assertTrue(item["exists"])
        self.assertEqual(item["region"], "南京")
        self.assertIn("store_id=8104265253266", item["url"])
        with mock.patch.object(price_reader, "mall_store_goods", return_value=listing):
            fail = self._call("POST", "/api/price/store-search", {
                "storeRowId": store["id"], "priceMax": 1})
        self.assertEqual(fail["items"], [])

    def test_store_search_surfaces_browser_error(self):
        store = self._call("POST", "/api/price/stores", {
            "region": "南京", "name": "测试店", "storeId": "8104265253266"})["store"]
        with mock.patch.object(price_reader, "mall_store_goods",
                               return_value={"status": "rate_limited", "items": [],
                                             "message": "限流"}):
            result = self._call("POST", "/api/price/store-search", {"storeRowId": store["id"]})
        self.assertEqual(result["status"], "rate_limited")
        self.assertEqual(result["message"], "限流")

    def test_batch_add_conflict_then_overwrite(self):
        store = self._call("POST", "/api/price/stores", {
            "region": "南京", "name": "测试店", "storeId": "8104265253266"})["store"]
        first = self._call("POST", "/api/price/products/batch-add", {
            "storeRowId": store["id"],
            "items": [{"goodsId": "G1", "title": "旧标题", "price": 5.0, "originalPrice": 8.0}],
        })
        self.assertEqual(first["addedCount"], 1)
        pid = first["added"][0]
        product = self.api.store.get_product(pid)
        self.assertEqual(product["price"], 5.0)
        self.assertEqual(product["original_price"], 8.0)
        self.assertEqual(product["status"], "normal")
        duplicate = self._call("POST", "/api/price/products/batch-add", {
            "storeRowId": store["id"],
            "items": [{"goodsId": "G1", "title": "新标题", "price": 4.2}],
        })
        self.assertEqual(duplicate["addedCount"], 0)
        self.assertEqual(duplicate["conflictCount"], 1)
        self.assertEqual(duplicate["conflicts"][0]["productId"], pid)
        overwritten = self._call("POST", "/api/price/products/batch-add", {
            "storeRowId": store["id"], "overwrite": True,
            "items": [{"goodsId": "G1", "title": "新标题", "price": 4.2}],
        })
        self.assertEqual(overwritten["updatedCount"], 1)
        product = self.api.store.get_product(pid)
        self.assertEqual(product["title"], "新标题")
        self.assertEqual(product["price"], 4.2)
        self.assertEqual(self.api.store.list_products()["total"], 1)


class WindowsSessionVerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.profile = Path(self.temp.name) / "专用 profile"
        self.cookie = self.profile / "Default" / "Network" / "Cookies"
        write_cookie_db(self.cookie)
        platform_os = mock.Mock(wraps=os)
        platform_os.name = "nt"
        for patcher in (mock.patch.object(price_reader, "os", platform_os),
                        mock.patch.object(price_reader, "profile_dir", return_value=self.profile),
                        mock.patch.object(price_reader, "_LOGIN_PROCESS", None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def process(self, exited=False, profile=None):
        return mock.Mock(pid=6060, args=["chrome.exe", "--user-data-dir=" + str(profile or self.profile)],
                         poll=mock.Mock(return_value=0 if exited else None))

    def test_windows_locked_db_is_unverified_not_logged_in(self):
        with mock.patch.object(price_reader, "_read_cookie_rows", return_value=None):
            status = price_reader.session_status()
        self.assertFalse(status["present"])
        self.assertTrue(status["unverified"])
        self.assertIsNotNone(status["lastActivityAt"])

    def test_windows_damaged_db_is_not_login_proof(self):
        self.cookie.write_bytes(b"damaged, not a SQLite database")
        self.assertEqual(price_reader.session_status()["present"], False)
        self.assertTrue(price_reader.session_status()["unverified"])

    def test_missing_cookie_source_is_not_created(self):
        missing = self.profile / "gone folder" / "Cookies"
        missing.parent.mkdir()
        with mock.patch.object(price_reader.time, "sleep"):
            self.assertIsNone(price_reader._read_cookie_rows(missing))
        self.assertEqual(list(missing.parent.iterdir()), [])

    def test_windows_readable_auth_is_accepted_without_tracked_window(self):
        self.assertTrue(price_reader.verify_session()["present"])
        self.cookie.unlink()
        write_cookie_db(self.cookie, (("mobile.yangkeduo.com", "api_uid"),))
        self.assertFalse(price_reader.verify_session()["present"])

    def test_lookalike_cookie_domains_are_not_authentication(self):
        for host in ("evil-yangkeduo.example", "yangkeduo.com.evil.example", "pinduoduo.example"):
            with self.subTest(host=host):
                self.assertFalse(price_reader._row_is_pdd_login(host, "PDDAccessToken"))
        self.assertTrue(price_reader._row_is_pdd_login(".yangkeduo.com", "PDDAccessToken"))
        self.assertTrue(price_reader._row_is_pdd_login("mobile.pinduoduo.com", "pdd_user_id"))

    def test_verify_closes_exact_tracked_window_then_reads_again(self):
        process = self.process()
        events = []
        statuses = iter(({"present": False, "unverified": True}, {"present": True}))
        def read():
            events.append("read")
            return next(statuses)
        with mock.patch.object(price_reader, "_LOGIN_PROCESS", process), mock.patch.object(price_reader, "session_status", side_effect=read), mock.patch.object(price_reader, "close_login_browser", side_effect=lambda **kw: events.append("close")) as close:
            self.assertTrue(price_reader.verify_session()["present"])
            close.assert_called_once_with(tracked_process=process)
        self.assertEqual(events, ["read", "close", "read"])

    def test_stale_pid_without_live_tracking_never_closes_any_chrome(self):
        price_reader._login_pid_path().write_text("6060", encoding="ascii")
        with mock.patch.object(price_reader, "_read_cookie_rows", return_value=None), mock.patch.object(price_reader.subprocess, "run") as run:
            self.assertTrue(price_reader.verify_session()["unverified"])
            self.assertFalse(price_reader.close_login_browser())
            run.assert_not_called()
        self.assertEqual(price_reader._login_pid_path().read_text(), "6060")

    def test_exited_or_other_profile_process_is_never_closed(self):
        for process in (self.process(exited=True), self.process(profile=self.profile.parent / "ordinary"), self.process(profile=Path(str(self.profile) + "-lookalike"))):
            with self.subTest(args=process.args), mock.patch.object(price_reader, "_LOGIN_PROCESS", process), mock.patch.object(price_reader, "_read_cookie_rows", return_value=None), mock.patch.object(price_reader.subprocess, "run") as run:
                self.assertTrue(price_reader.verify_session()["unverified"])
                self.assertFalse(price_reader.close_login_browser())
                run.assert_not_called()

    def test_strict_close_refuses_changed_tracking_without_pid_fallback(self):
        previous = self.process()
        with mock.patch.object(price_reader, "_LOGIN_PROCESS", self.process()), mock.patch.object(price_reader.subprocess, "run") as run:
            self.assertFalse(price_reader.close_login_browser(tracked_process=previous))
            run.assert_not_called()

    def test_repeat_open_preserves_original_live_handle(self):
        previous, launched = self.process(), self.process(exited=True)
        with mock.patch.object(price_reader, "_LOGIN_PROCESS", previous), mock.patch.object(price_reader, "chrome_path", return_value="chrome.exe"), mock.patch.object(price_reader.subprocess, "Popen", return_value=launched):
            self.assertTrue(price_reader.open_login_window()["opened"])
            self.assertIs(price_reader._LOGIN_PROCESS, previous)
            self.assertEqual(price_reader._login_pid_path().read_text(), str(previous.pid))

    def test_get_is_read_only_and_post_explicitly_verifies(self):
        api = PriceAPI(self.temp.name, reader=lambda url: success(), interval=0)
        responses = []
        with mock.patch.object(price_reader, "session_status", return_value={"present": False, "unverified": True}) as status, mock.patch.object(price_reader, "verify_session", return_value={"present": False, "unverified": True}) as verify, mock.patch.object(price_reader, "close_login_browser") as close:
            api.handle("GET", "/api/price/session", {}, {}, lambda payload, *a: responses.append(payload))
            status.assert_called_once_with()
            verify.assert_not_called()
            close.assert_not_called()
            api.handle("POST", "/api/price/session", {}, {}, lambda payload, *a: responses.append(payload))
            verify.assert_called_once_with()
            self.assertEqual(status.call_count, 1)
        self.assertFalse(responses[-1]["present"])
        self.assertIn("关闭专用浏览器", responses[-1]["message"])

    def test_non_windows_fallback_unchanged(self):
        with mock.patch.object(price_reader.os, "name", "posix"), mock.patch.object(price_reader, "_read_cookie_rows", return_value=None), mock.patch.object(price_reader, "close_login_browser") as close:
            self.assertTrue(price_reader.verify_session()["present"])
            close.assert_not_called()


    def test_windows_exit_race_never_falls_back_to_pid_file(self):
        process = self.process()
        process.poll.side_effect = [None, 0]
        with mock.patch.object(price_reader, "_LOGIN_PROCESS", process), mock.patch.object(price_reader, "_login_pid_path") as pid_path, mock.patch.object(price_reader.subprocess, "run") as run:
            self.assertFalse(price_reader.close_login_browser())
            pid_path.assert_not_called()
            run.assert_not_called()

    def test_post_confirms_readable_auth_without_tracked_browser(self):
        api = PriceAPI(self.temp.name, reader=lambda url: success(), interval=0)
        responses = []
        with mock.patch.object(price_reader.subprocess, "run") as run:
            api.handle("POST", "/api/price/session", {}, {}, lambda payload, *a: responses.append(payload))
            run.assert_not_called()
        self.assertTrue(responses[-1]["present"])
