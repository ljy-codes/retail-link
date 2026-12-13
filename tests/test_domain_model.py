import unittest

from backend.domain_model import contract_issues, normalize_money, normalize_quantity


class DomainModelTests(unittest.TestCase):
    def test_missing_values_stay_none_not_zero(self):
        self.assertIsNone(normalize_money(""))
        self.assertIsNone(normalize_money(None))
        self.assertIsNone(normalize_money("abc"))
        self.assertEqual(normalize_money("12.3"), 12.3)
        self.assertIsNone(normalize_quantity(None))
        self.assertEqual(normalize_quantity("7"), 7.0)

    def test_minimal_snapshot_passes(self):
        result = {"id": "s1", "asOf": "2026-11-20", "products": [{"id": "p1", "name": "商品"}]}
        self.assertEqual(contract_issues(result), [])

    def test_missing_product_identity_is_reported(self):
        result = {"id": "s1", "asOf": "2026-11-20", "products": [{"name": "无名"}, "坏数据"]}
        issues = contract_issues(result)
        self.assertTrue(any(i["entity"] == "product" and "id" in i["missing"] for i in issues))
        self.assertTrue(any(i["entity"] == "product" and i["missing"] == ["object"] for i in issues))

    def test_inventory_rows_need_id(self):
        result = {"id": "s1", "asOf": "2026-11-20", "products": [], "inventory": {"items": [{"name": "缺 id"}]}}
        issues = contract_issues(result)
        self.assertTrue(any(i["entity"] == "inventoryItem" for i in issues))

    def test_non_object_result_is_reported(self):
        self.assertEqual(contract_issues(None)[0]["entity"], "snapshot")


if __name__ == "__main__":
    unittest.main()
