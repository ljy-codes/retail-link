import io
import unittest
from datetime import date

from openpyxl import load_workbook

from backend.inventory import build_inventory_schedule
from backend.inventory_export import build_inventory_export


def product(**extra):
    base = {"id": "A", "name": "测试商品", "warehouse": "南京仓", "stockSmall": 100.0,
            "transitSmall": 0.0, "averageSales": 10.0, "stockoutDate": None,
            "openingStockSmall": 120.0, "averageStock": 110.0, "turnoverRate": 0.9,
            "turnoverDays": 22.0, "warehouseStocks": [], "transitEvents": []}
    base.update(extra)
    return base


class ScheduleTests(unittest.TestCase):
    def test_stockout_date_and_reorder(self):
        result = build_inventory_schedule([product()], date(2026, 11, 20), 7, 5)
        item = result["items"][0]
        self.assertEqual(item["coverageDays"], 10.0)
        self.assertEqual(item["stockoutDate"], "2026-11-30")
        self.assertEqual(result["summary"]["stockout"], 1)
        self.assertGreater(item["suggestedQty"], 0)
        self.assertIn("会断货", item["riskLabel"])

    def test_arrival_after_stockout_is_flagged(self):
        events = [{"date": "2026-11-18", "quantity": 50.0, "rawQuantity": 50.0}]
        result = build_inventory_schedule([product(stockSmall=20.0, transitEvents=events)],
                                          date(2026, 11, 20), 7, 5)
        item = result["items"][0]
        self.assertEqual(item["nextArrival"], "2026-11-23")
        self.assertEqual(item["stockoutDate"], "2026-11-22")
        self.assertIn("stockout_before_arrival", item["risk"])

    def test_per_product_arrival_days_override_default(self):
        events = [{"date": "2026-11-18", "quantity": 50.0, "rawQuantity": 50.0}]
        result = build_inventory_schedule([product(stockSmall=20.0, transitEvents=events)],
                                          date(2026, 11, 20), 7, 5, arrival_days=5,
                                          arrival_days_map={"A": 3})
        item = result["items"][0]
        self.assertEqual(item["arrivalDays"], 3)
        self.assertEqual(item["nextArrival"], "2026-11-21")

    def test_global_arrival_days_can_be_four(self):
        events = [{"date": "2026-11-18", "quantity": 50.0, "rawQuantity": 50.0}]
        result = build_inventory_schedule([product(transitEvents=events)], date(2026, 11, 20), 7, 5, arrival_days=4)
        self.assertEqual(result["items"][0]["nextArrival"], "2026-11-22")
        self.assertEqual(result["arrivalDays"], 4)

    def test_missing_demand_is_not_treated_as_zero(self):
        result = build_inventory_schedule([product(averageSales=None)], date(2026, 11, 20), 7, 5)
        item = result["items"][0]
        self.assertIsNone(item["coverageDays"])
        self.assertEqual(item["riskLabel"], "资料不足")
        self.assertEqual(result["summary"]["uncomputable"], 1)

    def test_overdue_transit_is_flagged(self):
        events = [{"date": "2026-11-10", "quantity": 8.0, "rawQuantity": 8.0}]
        result = build_inventory_schedule([product(transitEvents=events)], date(2026, 11, 20), 7, 5)
        item = result["items"][0]
        self.assertEqual(item["overdueTransitSmall"], 8.0)
        self.assertIn("transit_overdue", item["risk"])


class ExportTests(unittest.TestCase):
    def test_inventory_export_has_expected_sheets_and_assumptions(self):
        schedule = build_inventory_schedule([product()], date(2026, 11, 20), 7, 5, days=14)
        result = {"asOf": "2026-11-20", "inventory": schedule}
        export = build_inventory_export(result)
        workbook = load_workbook(io.BytesIO(export["data"]))
        self.assertEqual(workbook.sheetnames[:4], ["库存汇总", "商品库存", "逐日排期", "预警明细"])
        self.assertIn("计算口径与假设", workbook.sheetnames)
        notes = workbook["计算口径与假设"]
        self.assertEqual(notes["A2"].value, "A-04")


if __name__ == "__main__":
    unittest.main()
