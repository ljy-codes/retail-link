import tempfile
import unittest
from unittest.mock import patch

from backend import price_reader
from backend.price_api import PriceAPI


class StoreResolveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.api = PriceAPI(self.directory.name, interval=0)

    def tearDown(self):
        self.directory.cleanup()

    def resolve(self, url):
        return self.api._store_resolve({"url": url})

    def test_rejects_malformed_ambiguous_or_unrelated_links_without_reading(self):
        with patch.object(price_reader, "mall_store_goods") as read:
            for url in (
                "http://mobile.yangkeduo.com/ywgnpxpt.html?store_id=12345",
                "https://example.com/ywgnpxpt.html?store_id=12345",
                "https://mobile.yangkeduo.com/goods.html?store_id=12345",
                "https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=12bad345",
                "https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=12345&store_id=67890",
                "https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=",
            ):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    self.resolve(url)
            read.assert_not_called()

    def test_empty_store_can_still_supply_its_name(self):
        with patch.object(price_reader, "mall_store_goods", return_value={
            "status": "parse_failed", "items": [], "storeName": "测试·中山路店",
        }) as read:
            result = self.resolve("https://mobile.yangkeduo.com/vgt_mall_list.html?store_id=12345")
        self.assertEqual(result, {"status": "ok", "storeId": "12345", "storeName": "测试·中山路店"})
        read.assert_called_once_with("12345", scroll_rounds=0)
        self.assertEqual(self.api.store.stores(), [])

    def test_success_without_name_is_not_reported_as_success(self):
        with patch.object(price_reader, "mall_store_goods", return_value={"status": "ok", "storeName": ""}):
            result = self.resolve("https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=12345")
        self.assertEqual(result["status"], "name_not_found")
        self.assertTrue(result["message"])

    def test_login_failure_is_preserved_even_if_page_has_a_cached_name(self):
        with patch.object(price_reader, "mall_store_goods", return_value={
            "status": "login_required", "storeName": "缓存名称",
        }), patch.object(price_reader, "clear_session") as clear:
            result = self.resolve("https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=12345")
        self.assertEqual(result["status"], "login_required")
        self.assertEqual(result["storeName"], "")
        self.assertTrue(result["sessionCleared"])
        clear.assert_called_once()

    def test_captcha_and_rate_limit_never_supply_an_adoptable_name(self):
        for status in ("captcha_required", "blocked", "rate_limited"):
            with self.subTest(status=status), patch.object(price_reader, "mall_store_goods", return_value={
                "status": status, "storeName": "缓存名称", "message": "稍后重试",
            }):
                result = self.resolve("https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=12345")
                self.assertEqual(result["status"], status)
                self.assertEqual(result["storeName"], "")


if __name__ == "__main__":
    unittest.main()
