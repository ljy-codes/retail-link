import tempfile
import unittest
from pathlib import Path

from backend.price_scheduler import PriceScheduler
from backend.price_store import PriceStore


class DummyRunner:
    def start(self, trigger, ids):
        return {"id": "dummy", "total": len(ids)}


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = PriceStore(Path(self.directory.name) / "p.sqlite3")
        self.scheduler = PriceScheduler(self.store, DummyRunner())

    def tearDown(self):
        self.directory.cleanup()

    def test_defaults_follow_platform_rules(self):
        items = {item["platform"]: item for item in self.scheduler.settings()["items"]}
        self.assertEqual(items["main"]["intervalMinutes"], 300)
        self.assertEqual(items["main"]["minMinutes"], 120)
        self.assertEqual(items["main"]["stepMinutes"], 60)
        self.assertFalse(items["main"]["enabled"])
        self.assertEqual(items["mall"]["intervalMinutes"], 30)
        self.assertEqual(items["mall"]["minMinutes"], 5)
        self.assertEqual(items["mall"]["stepMinutes"], 5)

    def test_main_interval_must_be_hours_and_twice_cooldown(self):
        with self.assertRaises(ValueError):
            self.scheduler.update("main", True, 60)
        with self.assertRaises(ValueError):
            self.scheduler.update("main", True, 150)
        settings = self.scheduler.update("main", True, 120)
        item = next(i for i in settings["items"] if i["platform"] == "main")
        self.assertTrue(item["enabled"])
        self.assertEqual(item["intervalMinutes"], 120)
        self.assertGreater(item["countdownSeconds"], 0)

    def test_mall_interval_uses_five_minute_steps(self):
        with self.assertRaises(ValueError):
            self.scheduler.update("mall", True, 7)
        settings = self.scheduler.update("mall", True, 35)
        item = next(i for i in settings["items"] if i["platform"] == "mall")
        self.assertEqual(item["intervalMinutes"], 35)

    def test_disable_clears_countdown(self):
        self.scheduler.update("mall", True, 30)
        stopped = self.scheduler.update("mall", False, 30)
        item = next(i for i in stopped["items"] if i["platform"] == "mall")
        self.assertFalse(item["enabled"])
        self.assertIsNone(item["nextRunAt"])
        self.assertIsNone(item["countdownSeconds"])

    def test_settings_persist_and_countdown_restarts_with_new_instance(self):
        self.scheduler.update("mall", True, 45)
        restarted = PriceScheduler(self.store, DummyRunner())
        item = next(i for i in restarted.settings()["items"] if i["platform"] == "mall")
        self.assertTrue(item["enabled"])
        self.assertEqual(item["intervalMinutes"], 45)
        self.assertLessEqual(item["countdownSeconds"], 45 * 60)


if __name__ == "__main__":
    unittest.main()
