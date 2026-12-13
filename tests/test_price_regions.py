"""Region library, store cascade and product purge rules (2026-12-08)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.price_api import PriceAPI
from backend.price_store import PriceStore


def add(store, url, goods_id, store_id="", region="", **extra):
    return store.create_product({
        "url": url, "url_key": url, "goods_id": goods_id, "platform": "mall",
        "url_type": "mall_share", "title": goods_id, "store_id": store_id,
        "region": region, **extra,
    })


class RegionStoreRuleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = PriceStore(Path(self.directory.name) / "p.sqlite3")

    def tearDown(self):
        self.directory.cleanup()

    def test_region_crud_counts_and_validation(self):
        region = self.store.create_region("常州", 5)
        self.assertEqual(region["name"], "常州")
        self.assertEqual(region["sortOrder"], 5)
        with self.assertRaises(ValueError):
            self.store.create_region("常州")
        with self.assertRaises(ValueError):
            self.store.create_region("")
        with self.assertRaises(ValueError):
            self.store.create_region("名" * 21)
        store = self.store.upsert_store({"regionId": region["id"], "name": "常州店", "storeId": "8104265253266"})
        self.assertEqual(store["region"], "常州")
        self.assertEqual(store["regionId"], region["id"])
        add(self.store, "https://x/cz", "CZ1", store_id="8104265253266", region_id=region["id"])
        listed = {item["name"]: item for item in self.store.list_regions()["items"]}
        self.assertEqual(listed["常州"]["storeCount"], 1)
        self.assertEqual(listed["常州"]["productCount"], 1)
        renamed = self.store.update_region(region["id"], "常州新区", 1)
        self.assertEqual(renamed["name"], "常州新区")
        self.assertEqual(self.store.get_store(store["id"])["region"], "常州新区")
        self.assertEqual(self.store.export_products()[0]["region"], "常州新区")

    def test_delete_region_protection_and_soft_delete_cleanup(self):
        region = self.store.create_region("常州", 1)
        store = self.store.upsert_store({"regionId": region["id"], "name": "店", "storeId": "8104265253266"})
        with self.assertRaises(ValueError) as ctx:
            self.store.delete_region(region["id"])
        self.assertIn("门店", str(ctx.exception))
        self.store.delete_store(store["id"])
        pid = add(self.store, "https://x/cz", "CZ1", store_id="8104265253266", region_id=region["id"])
        with self.assertRaises(ValueError) as ctx:
            self.store.delete_region(region["id"])
        self.assertIn("商品", str(ctx.exception))
        self.store.soft_delete(pid)
        self.assertTrue(self.store.delete_region(region["id"]))
        product = self.store.get_product(pid)
        self.assertIsNone(product["regionId"])
        self.assertEqual(product["region"], "")

    def test_store_id_cannot_change_with_soft_deleted_products(self):
        store = self.store.upsert_store({"region": "南京", "name": "店", "storeId": "8104265253266"})
        pid = add(self.store, "https://x/a", "A1", store_id="8104265253266", region="南京")
        self.store.soft_delete(pid)
        with self.assertRaises(ValueError) as ctx:
            self.store.upsert_store({"id": store["id"], "region": "南京", "name": "店",
                                     "storeId": "8104265253267"})
        self.assertIn("含已删除商品", str(ctx.exception))

    def test_store_region_change_requires_confirmation_and_cascades(self):
        nanjing = self.store.list_regions()["items"][1]
        suzhou = self.store.list_regions()["items"][2]
        store = self.store.upsert_store({"regionId": nanjing["id"], "name": "店", "storeId": "8104265253266"})
        pid = add(self.store, "https://x/a", "A1", store_id="8104265253266", region_id=nanjing["id"])
        soft = add(self.store, "https://x/b", "B1", store_id="8104265253266", region_id=nanjing["id"])
        self.store.soft_delete(soft)
        with self.assertRaises(ValueError) as ctx:
            self.store.upsert_store({"id": store["id"], "regionId": suzhou["id"], "name": "店",
                                     "storeId": "8104265253266"})
        self.assertTrue(getattr(ctx.exception, "requires_cascade", False))
        self.store.upsert_store({"id": store["id"], "regionId": suzhou["id"], "name": "店",
                                 "storeId": "8104265253266", "cascadeProducts": True})
        self.assertEqual(self.store.get_product(pid)["region"], "苏州")
        self.assertEqual(self.store.get_product(soft)["region"], "苏州")

    def test_sample_url_conflict(self):
        with self.assertRaises(ValueError) as ctx:
            self.store.upsert_store({
                "region": "南京", "name": "店", "storeId": "8104265253266",
                "sampleUrl": "https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=8104265253267",
            })
        self.assertIn("不一致", str(ctx.exception))

    def test_purge_removes_product_and_records(self):
        pid = add(self.store, "https://x/p", "P1", region="南京")
        self.store.mark_success(pid, {"price": 5.5, "status": "price_read"})
        self.assertTrue(self.store.records(pid))
        self.store.purge_product(pid)
        self.assertIsNone(self.store.get_product(pid))
        self.assertEqual(self.store.records(pid), [])

    def test_restore_rejects_missing_region(self):
        pid = add(self.store, "https://x/r", "R1", region="南京")
        self.store.soft_delete(pid)
        region = next(item for item in self.store.list_regions()["items"] if item["name"] == "南京")
        # Deleting the region is blocked only by live products; the product is soft-deleted.
        self.store.delete_region(region["id"])
        with self.assertRaises(ValueError):
            self.store.restore(pid)


class RegionMigrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "p.sqlite3"

    def tearDown(self):
        self.directory.cleanup()

    def test_first_start_creates_defaults_once_and_keeps_reopen_stable(self):
        store = PriceStore(self.path)
        self.assertEqual(store.regions(), ["徐州", "南京", "苏州", "无锡", "芜湖"])
        region = store.create_region("常州", 60)
        store.update_region(region["id"], "常州新区", 60)
        self.assertTrue(store.delete_region(next(
            item["id"] for item in store.list_regions()["items"] if item["name"] == "芜湖")))
        reopened = PriceStore(self.path)
        names = reopened.regions()
        self.assertIn("常州新区", names)
        self.assertNotIn("常州", names)
        self.assertNotIn("芜湖", names)

    def test_repair_fills_blank_product_region_from_existing_store_without_creating_stores(self):
        store = PriceStore(self.path)
        region = next(item for item in store.list_regions()["items"] if item["name"] == "南京")
        store.upsert_store({"regionId": region["id"], "name": "店", "storeId": "8104265253266"})
        pid = store.create_product({
            "url": "https://x/blank", "url_key": "blank", "goods_id": "B1",
            "platform": "mall", "url_type": "mall_share", "title": "空白地区",
            "store_id": "8104265253266", "region": ""})
        reopened = PriceStore(self.path)
        product = reopened.get_product(pid)
        self.assertEqual(product["region"], "南京")
        self.assertEqual(product["regionId"], region["id"])
        self.assertEqual(len(reopened.stores()), 1)


class RegionApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.api = PriceAPI(self.directory.name, reader=lambda url: None, interval=0)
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

    def test_region_api_create_edit_delete_conflicts(self):
        payload, status = self._call("POST", "/api/price/regions", {"name": "常州", "sortOrder": 3})
        self.assertEqual(status, 201)
        region_id = payload["region"]["id"]
        payload, status = self._call("POST", "/api/price/regions",
                                     {"id": region_id, "name": "南京"})
        self.assertEqual(status, 409)
        payload, status = self._call("POST", "/api/price/regions", {"id": region_id, "name": "常州新区"})
        self.assertEqual(status, 201)
        payload, status = self._call("POST", f"/api/price/regions/{region_id}/delete")
        self.assertEqual(payload, {"deleted": True})

    def test_store_cascade_returns_409(self):
        nanjing = next(item for item in self.store.list_regions()["items"] if item["name"] == "南京")
        suzhou = next(item for item in self.store.list_regions()["items"] if item["name"] == "苏州")
        store = self.store.upsert_store({"regionId": nanjing["id"], "name": "店", "storeId": "8104265253266"})
        add(self.store, "https://x/a", "A1", store_id="8104265253266", region_id=nanjing["id"])
        payload, status = self._call("POST", "/api/price/stores", {
            "id": store["id"], "regionId": suzhou["id"], "name": "店", "storeId": "8104265253266"})
        self.assertEqual(status, 409)
        self.assertTrue(payload.get("requiresCascade"))
        payload, status = self._call("POST", "/api/price/stores", {
            "id": store["id"], "regionId": suzhou["id"], "name": "店", "storeId": "8104265253266",
            "cascadeProducts": True})
        self.assertEqual(status, 201)
        self.assertEqual(payload["store"]["region"], "苏州")

    def test_product_purge_api(self):
        created, _ = self._call("POST", "/api/price/products", {"url": "https://mobile.yangkeduo.com/goods.html?goods_id=123456", "region": "南京"})
        payload, status = self._call("POST", f"/api/price/products/{created['id']}/purge")
        self.assertEqual(status, 200)
        self.assertTrue(payload["purged"])
        payload, status = self._call("GET", f"/api/price/products/{created['id']}")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
