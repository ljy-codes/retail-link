import io
import gc
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from backend.profit import compute_profit
from backend.profit_export import build_profit_export


PRODUCTS = [{
    "id": "A", "name": "测试商品", "code": "C001", "pack": 12.0,
    "basePrice": 6.0, "basePriceLarge": 72.0, "platformCodes": {"sales": "P001"},
}]


def sale(**metrics):
    base = {"商品数量": {"value": 100}, "商品货款总额": {"value": 1000},
            "已到账商家货款": {"value": 900}}
    base.update(metrics)
    return {"layout": "settlement", "product": "P001", "name": "测试商品",
            "date": "2026-11-10", "metrics": base, "quotes": [{"value": 10.0}]}


def aftersales(amount=50.0):
    return {"layout": "aftersales_summary", "product": "P001", "date": "",
            "metrics": {"售后数": {"value": 2}, "售后货款": {"value": amount}}}


class ProfitTests(unittest.TestCase):
    def test_fixed_clock_profit_saves_are_unique_and_read_back_without_changes(self):
        from backend.profit_store import ProfitStore
        with tempfile.TemporaryDirectory(prefix="profit-fixed-clock-") as folder:
            store = ProfitStore(Path(folder) / "profit.sqlite3")
            computed = compute_profit([sale()], [aftersales()], PRODUCTS, "2026-11-01", "2026-11-30")
            saved = []
            try:
                with patch("backend.profit_store.time.time_ns", return_value=1):
                    for index in range(100):
                        saved.append(store.save(computed, {"fixtureSequence": index}))
                self.assertEqual(len({item["id"] for item in saved}), 100)
                self.assertEqual(len(store.list(limit=200)), 100)
                for index, item in enumerate(saved):
                    actual = store.get(item["id"])
                    self.assertEqual(actual["id"], item["id"])
                    self.assertEqual(actual["createdAt"], item["createdAt"])
                    for field in ("periodStart", "periodEnd", "options", "assumptions", "summary", "lines"):
                        self.assertEqual(actual[field], computed[field])
                    self.assertEqual(actual["source"], {"fixtureSequence": index})
                self.assertEqual(store.get(saved[0]["id"])["source"], {"fixtureSequence": 0})
            finally:
                # sqlite connection contexts commit but are finalized by GC;
                # release them before Windows removes this isolated fixture.
                gc.collect()

    def test_formula_defaults_to_received_amount(self):
        result = compute_profit([sale()], [aftersales()], PRODUCTS, "2026-11-01", "2026-11-30")
        line = result["lines"][0]
        self.assertEqual(line["quantity"], 100.0)
        self.assertEqual(line["salesAmount"], 1000.0)
        self.assertEqual(line["landedPrice"], 6.0)
        self.assertEqual(line["costAmount"], 600.0)
        self.assertEqual(line["afterSalesAmount"], 50.0)
        self.assertAlmostEqual(line["basicFee"], 5.4)
        self.assertAlmostEqual(line["categoryFee"], 18.0)
        self.assertAlmostEqual(line["profit"], 326.6)
        self.assertAlmostEqual(line["margin"], 0.3266)

    def test_fee_basis_can_switch_to_quantity_or_sales_amount(self):
        result = compute_profit([sale()], [aftersales()], PRODUCTS, "2026-11-01", "2026-11-30",
                                {"feeBasis": "sales_quantity"})
        line = result["lines"][0]
        self.assertAlmostEqual(line["basicFee"], 0.6)
        self.assertAlmostEqual(line["categoryFee"], 2.0)
        self.assertAlmostEqual(line["profit"], 347.4)
        amount_basis = compute_profit([sale()], [aftersales()], PRODUCTS, "2026-11-01", "2026-11-30",
                                      {"feeBasis": "sales_amount"})["lines"][0]
        self.assertAlmostEqual(amount_basis["basicFee"], 6.0)
        self.assertAlmostEqual(amount_basis["categoryFee"], 20.0)

    def test_revenue_uses_quantity_times_merchant_quote(self):
        record = sale(**{"商品货款总额": {"value": 1200}, "已到账商家货款": {"value": 900}})
        line = compute_profit([record], [aftersales()], PRODUCTS, "2026-11-01", "2026-11-30")["lines"][0]
        self.assertEqual(line["salesAmount"], 1000.0)
        self.assertEqual(line["sourceAmount"], 1200.0)
        self.assertEqual(line["receivedAmount"], 900.0)
        self.assertEqual(line["difference"], 200.0)

    def test_after_sales_outside_period_is_skipped(self):
        record = aftersales(50.0)
        record["date"] = "2026-12-01"
        line = compute_profit([sale()], [record], PRODUCTS, "2026-11-01", "2026-11-30")["lines"][0]
        self.assertEqual(line["afterSalesAmount"], 0.0)
        self.assertTrue(line["afterSalesMissing"])

    def test_missing_cost_keeps_profit_empty(self):
        result = compute_profit([sale()], [aftersales()], [], "2026-11-01", "2026-11-30")
        line = result["lines"][0]
        self.assertIsNone(line["landedPrice"])
        self.assertIsNone(line["profit"])
        self.assertIn("缺小单位到岸价", line["flags"])

    def test_missing_after_sales_is_flagged_but_shown_as_zero(self):
        result = compute_profit([sale()], [], PRODUCTS, "2026-11-01", "2026-11-30")
        line = result["lines"][0]
        self.assertTrue(line["afterSalesMissing"])
        self.assertEqual(line["afterSalesAmount"], 0.0)
        self.assertIn("未提供售后数据（按0展示）", line["flags"])


class ExportTests(unittest.TestCase):
    def test_export_contains_assumption_sheet(self):
        result = compute_profit([sale()], [aftersales()], PRODUCTS, "2026-11-01", "2026-11-30")
        run = {"id": "r1", **result}
        export = build_profit_export(run)
        workbook = load_workbook(io.BytesIO(export["data"]))
        self.assertEqual(workbook.sheetnames, ["利润汇总", "商品利润明细", "核对差异", "计算口径与假设"])
        notes = workbook["计算口径与假设"]
        self.assertEqual(notes["A2"].value, "Q-01")


if __name__ == "__main__":
    unittest.main()
