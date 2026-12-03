import base64
import io
import tempfile
import time
import unittest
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


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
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
                             {"url": "https://mobile.yangkeduo.com/goods.html?goods_id=123456"})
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
        created = self._call(api, "POST", "/api/price/products", {"url": MALL_URL})
        api.store.mark_success(created["id"], success(5.5))
        rows = self._call(api, "GET", f"/api/price/products/{created['id']}/records")
        self.assertEqual(len(rows["items"]), 1)
        summary = self._call(api, "GET", f"/api/price/products/{created['id']}/records/summary")
        self.assertEqual(summary["latest"], 5.5)

    def test_list_includes_price_sparkline(self):
        api = PriceAPI(self.directory.name, reader=lambda url: success(), interval=0)
        created = self._call(api, "POST", "/api/price/products", {"url": MALL_URL})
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
        created = self._call(api, "POST", "/api/price/products", {"url": MALL_URL})
        api.store.mark_success(created["id"], success(8.8))
        with tempfile.TemporaryDirectory() as profile:
            Path(profile, "Default").mkdir()
            Path(profile, "Default", "Cookies").write_bytes(b"x" * 64)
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


if __name__ == "__main__":
    unittest.main()
