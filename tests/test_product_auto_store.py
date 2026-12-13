import tempfile
import unittest
from unittest.mock import patch
from backend import price_reader
from backend.price_api import PriceAPI

URL = 'https://mobile.yangkeduo.com/ywgnpxpt.html?store_id=8100000010001&goods_id=99000001'


class AutoStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.api = PriceAPI(self.directory.name, interval=0)
        reader_patch = patch.object(price_reader, 'mall_store_goods', return_value={
            'status': 'ok', 'storeName': '平台·中山路店', 'items': [],
        })
        self.reader = reader_patch.start()
        self.addCleanup(reader_patch.stop)
        self.region = next(r for r in self.api.store.list_regions()['items'] if r['name'] == '南京')

    def create(self, **data):
        return self.api._create({'url': URL, 'regionId': self.region['id'], 'title': '已有商品名', **data})

    def test_save_without_manual_resolve_creates_named_store(self):
        product = self.create()
        store = self.api.store.find_store('8100000010001')
        self.assertEqual(store['name'], '平台·中山路店')
        self.assertEqual(product['store_name'], store['name'])
        self.assertEqual(store['sampleUrl'], URL)
        self.assertEqual(store['productCount'], 1)
        self.reader.assert_called_once()

    def test_existing_store_is_not_read_or_updated(self):
        original = self.api.store.upsert_store({'regionId': self.region['id'], 'name': '已配置的门店',
            'storeId': '8100000010001', 'sampleUrl': ''})
        result = self.create(storeName='客户端不同名称')
        current = self.api.store.find_store('8100000010001')
        for field in ('id', 'name', 'regionId', 'sampleUrl', 'updatedAt'):
            self.assertEqual(current[field], original[field])
        self.assertEqual(result['store_name'], original['name'])
        self.reader.assert_not_called()

    def test_preview_is_read_only_and_save_reuses_platform_metadata(self):
        preview = self.api._product_store_context({'url': URL})
        self.assertFalse(preview['storeExists'])
        self.assertEqual(self.api.store.stores(), [])
        product = self.create(storeName='不能使用此客户端名称')
        self.assertEqual(product['store_name'], '平台·中山路店')
        self.reader.assert_called_once()

    def test_failed_or_numeric_name_does_not_create_anything(self):
        for value in ({'status': 'blocked', 'message': '需要验证'},
                      {'status': 'ok', 'storeName': '8100000010001'}):
            with self.subTest(value=value):
                self.reader.return_value = value
                with self.assertRaises(ValueError):
                    self.create()
                self.assertEqual(self.api.store.stores(), [])
                self.assertEqual(self.api.store.list_products()['total'], 0)

    def test_known_store_preview_does_not_mutate_it(self):
        known = self.api.store.upsert_store({'regionId': self.region['id'], 'name': '已登记', 'storeId': '8100000010001'})
        result = self.api._product_store_context({'url': URL})
        self.assertTrue(result['storeExists'])
        self.assertEqual(result['regionId'], self.region['id'])
        self.assertEqual(self.api.store.get_store(known['id']), known)
        self.reader.assert_not_called()


if __name__ == '__main__':
    unittest.main()
