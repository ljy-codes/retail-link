import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from backend.task_log import Task, log_path, new_task_id, write_event


class TaskLogTests(unittest.TestCase):
    def test_fixed_clock_does_not_repeat_task_ids(self):
        # Windows time_ns can return the same timestamp for many calls.
        with patch("backend.task_log.time.time_ns", return_value=1):
            ids = [new_task_id("analyze") for _ in range(10000)]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertTrue(all(value.startswith("analyze-") for value in ids))

    def test_ids_are_unique_and_prefixed(self):
        first = new_task_id("analyze")
        second = new_task_id("analyze")
        self.assertTrue(first.startswith("analyze-"))
        self.assertNotEqual(first, second)

    def test_task_writes_start_and_finish_with_same_id(self):
        with tempfile.TemporaryDirectory() as directory:
            task = Task(directory, "profit_compute", {"snapshotId": "abc"})
            task.finish(lines=3)
            lines = log_path(directory).read_text(encoding="utf-8").strip().splitlines()
            events = [json.loads(line) for line in lines]
            self.assertEqual([e["event"] for e in events], ["start", "finish"])
            self.assertEqual(events[0]["taskId"], events[1]["taskId"])
            self.assertEqual(events[0]["snapshotId"], "abc")
            self.assertTrue(events[1]["ok"])
            self.assertIn("elapsedMs", events[1])

    def test_error_event_and_no_duplicate_finish(self):
        with tempfile.TemporaryDirectory() as directory:
            task = Task(directory, "analyze")
            task.fail(ValueError("坏文件"))
            task.finish(ignored=True)
            events = [json.loads(line) for line in log_path(directory).read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(events), 2)
            self.assertEqual(events[1]["event"], "error")
            self.assertFalse(events[1]["ok"])
            self.assertIn("坏文件", events[1]["error"])

    def test_write_event_creates_parent_and_skips_none(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "nested" / "tasks.jsonl"
            write_event(target, "note", keep=1, drop=None)
            record = json.loads(target.read_text(encoding="utf-8").strip())
            self.assertEqual(record["event"], "note")
            self.assertEqual(record["keep"], 1)
            self.assertNotIn("drop", record)


if __name__ == "__main__":
    unittest.main()
