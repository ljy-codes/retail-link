import unittest
from pathlib import Path

from backend.price_reader import (
    goods_id,
    read_url,
    main_prices,
    main_result,
    mall_result,
    safe_url,
    status_for,
    title_from_html,
    validate_url,
)

FIXTURES = Path(__file__).parent / "fixtures"
MAIN_HTML = (FIXTURES / "main_page.html").read_text(encoding="utf-8")
MALL_HTML = (FIXTURES / "mall_store.html").read_text(encoding="utf-8")

MALL_URL = (
    "https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=6325319409705"
    "&goods_sn=EAKp_giGXM_Of_WTh8bX893g&share_h5_land_img_key=mc%3Ash%3Ahash%3A834382532927%3A936605887"
)


class UrlTests(unittest.TestCase):
    def test_validates_only_supported_mobile_goods_links(self):
        self.assertEqual(validate_url("https://mobile.yangkeduo.com/goods2.html?ps=abc").split("?")[0],
                         "https://mobile.yangkeduo.com/goods2.html")
        self.assertTrue(validate_url(MALL_URL).startswith("https://mobile.yangkeduo.com/ywgnpxpt.html"))
        for bad in ("https://example.com/goods.html?goods_id=1",
                    "https://mobile.yangkeduo.com/home/vegetables/",
                    "http://mobile.yangkeduo.com/goods.html?goods_id=1"):
            with self.assertRaises(ValueError):
                validate_url(bad)

    def test_removes_share_credentials_and_account_ids(self):
        value = safe_url(
            "https://mobile.yangkeduo.com/goods.html?goods_id=1&refer_share_uin=secret"
            "&uin=ACCOUNTID&_oak_share_ticket=t&ps=abc"
        )
        self.assertIn("goods_id=1", value)
        self.assertIn("ps=abc", value)
        for secret in ("secret", "ACCOUNTID", "_oak_share_ticket"):
            self.assertNotIn(secret, value)


class MainPageTests(unittest.TestCase):
    def test_title_survives_multiple_class_names(self):
        self.assertEqual(title_from_html(MAIN_HTML), "平湖糟蛋美食多多买菜首页低脂主食下酒菜即食瓶装包邮先用后付")

    def test_split_decimal_price_is_not_truncated(self):
        result = main_result("https://mobile.yangkeduo.com/goods2.html?ps=abc",
                             "https://mobile.yangkeduo.com/goods.html?goods_id=514122330878", MAIN_HTML)
        self.assertEqual(result["status"], "price_read")
        self.assertEqual(result["price"], 59.8)
        self.assertNotIn(59.0, [item["price"] for item in result["prices"]])
        self.assertEqual(result["goodsId"], "514122330878")
        self.assertEqual(result["title"], "平湖糟蛋美食多多买菜首页低脂主食下酒菜即食瓶装包邮先用后付")

    def test_price_range_and_review_noise(self):
        result = main_result("https://mobile.yangkeduo.com/goods.html?goods_id=1", "", MAIN_HTML)
        self.assertEqual((result["rangeMin"], result["rangeMax"]), (59.8, 98.8))
        self.assertNotIn(9.9, [item["price"] for item in result["prices"]])

    def test_labelled_prices_keep_type_and_order(self):
        values = main_prices("首件 ¥2.85 券后¥17.9 券前¥39.9 大促价¥48 ¥78")
        self.assertIn({"priceType": "first_item", "price": 2.85}, values)
        self.assertIn({"priceType": "coupon_after", "price": 17.9}, values)
        self.assertIn({"priceType": "coupon_before", "price": 39.9}, values)
        self.assertIn({"priceType": "promotion", "price": 48.0}, values)
        self.assertIn({"priceType": "plain", "price": 78.0}, values)

    def test_goods_id_prefers_resolved_url(self):
        self.assertEqual(goods_id("https://mobile.yangkeduo.com/goods2.html?ps=abc", "",
                                  "https://mobile.yangkeduo.com/goods.html?goods_id=1034329388149"),
                         "1034329388149")


class ChannelTests(unittest.TestCase):
    def test_main_site_is_not_read_without_an_account(self):
        result = read_url("https://mobile.yangkeduo.com/goods.html?goods_id=1")
        self.assertEqual(result["status"], "unsupported_channel")
        self.assertIn("不采集账号", result["message"])


class StatusTests(unittest.TestCase):
    def test_login_and_captcha_signals(self):
        self.assertEqual(status_for("手机登录 扫码登录"), "login_required")
        self.assertEqual(status_for("点击下方安全验证按钮，完成拼多多官方验证"), "captcha_required")
        self.assertEqual(status_for("拖动滑块完成验证"), "captcha_required")

    def test_plain_word_login_is_not_a_login_page(self):
        self.assertEqual(status_for("登录后可查看"), "price_not_found")


class MallStoreTests(unittest.TestCase):
    def test_target_selected_by_land_img_hash(self):
        result = mall_result(MALL_URL, MALL_HTML)
        self.assertEqual(result["status"], "price_read")
        self.assertEqual(result["goodsId"], "834382532927")
        self.assertEqual(result["price"], 35.99)
        self.assertTrue(result["soldOut"])
        self.assertEqual(result["sceneFrom"], "snapshot")

    def test_target_selected_by_other_hash(self):
        url = MALL_URL.replace("hash%3A834382532927", "hash%3A442885426002")
        result = mall_result(url, MALL_HTML)
        self.assertEqual(result["goodsId"], "442885426002")
        self.assertEqual(result["price"], 7.7)
        self.assertEqual(result["soldCount"], 5094)

    def test_unknown_hash_falls_back_to_snapshot_not_first_item(self):
        url = MALL_URL.replace("hash%3A834382532927", "hash%3A999999999999")
        result = mall_result(url, MALL_HTML)
        self.assertEqual(result["goodsId"], "834382532927")
        self.assertEqual(result["matchedBy"], "snapshot")

    def test_missing_target_reports_instead_of_returning_other_goods(self):
        html = ('<script>window.rawData={"data":{"initialChunkData":{"mallStore":'
                '{"goodsListChunk":{"hasMore":true,"goodsList":['
                '{"goodsId":1,"goodsName":"A","price":100,"sceneFrom":"index"},'
                '{"goodsId":2,"goodsName":"B","price":200,"sceneFrom":"index"}]}}}}};</script>')
        result = mall_result(MALL_URL, html)
        self.assertEqual(result["status"], "target_not_found")
        self.assertIsNone(result.get("price"))
        self.assertEqual([c["goodsId"] for c in result["candidates"]], ["1", "2"])


if __name__ == "__main__":
    unittest.main()
