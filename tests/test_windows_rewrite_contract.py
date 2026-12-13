"""Current shared rewrite assets and gate accounting; no Windows shell is run."""
from collections import Counter
import hashlib
import io
from pathlib import Path
import struct
import unittest

from scripts import run_windows_acceptance as acceptance


ROOT = Path(__file__).resolve().parents[1]
ICO = ROOT / "docs/设计/图标概念/零售通-A02-通路.ico"
ICO_SHA256 = "8ec24664d2f69f78d3a860eea68a5ab2c37b6355f53c5fe7ae803db97ecdb314"
SVG_SHA256 = "326ab02681e9be19e3592ebabd884d48081729c85377e6012d0d0cb6e30bab74"


class FreshWindowsSharedGates(unittest.TestCase):
    def test_reference_ico_has_approved_hash(self):
        self.assertLessEqual(ICO.stat().st_size, 314572800)
        self.assertEqual(hashlib.sha256(ICO.read_bytes()).hexdigest(), ICO_SHA256)

    def test_reference_ico_contains_seven_complete_size_frames(self):
        self.assertLessEqual(ICO.stat().st_size, 314572800)
        data = ICO.read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", data)
        self.assertEqual((reserved, kind, count), (0, 1, 7))
        sizes = []
        for index in range(count):
            w, h, _, _, planes, bits, length, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * index)
            width, height = w or 256, h or 256
            sizes.append(width)
            self.assertEqual(width, height)
            self.assertGreater(length, 0)
            self.assertGreaterEqual(offset, 6 + 16 * count)
            self.assertLessEqual(offset + length, len(data))
            payload = data[offset:offset + length]
            if payload.startswith(b"\x89PNG\r\n\x1a\n"):
                self.assertEqual(struct.unpack_from(">II", payload, 16), (width, height))
            else:
                self.assertEqual(struct.unpack_from("<I", payload)[0], 40)
                self.assertEqual(struct.unpack_from("<ii", payload, 4), (width, 2 * height))
        self.assertEqual(sorted(sizes), [16, 24, 32, 48, 64, 128, 256])

    def test_reference_and_application_svg_are_byte_identical(self):
        reference = ROOT / "docs/设计/图标概念/零售通-A02-通路.svg"
        application = ROOT / "web/brand-a02.svg"
        for path in (reference, application):
            self.assertLessEqual(path.stat().st_size, 314572800)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), SVG_SHA256)

    def test_inventory_keeps_business_safety_and_excludes_obsolete_platform_implementations(self):
        suite, excluded = acceptance.collect_suite()
        selected = {test.id() for test in acceptance.flatten(suite)}
        self.assertTrue(selected)
        self.assertFalse(any("_FailedTest" in case_id for case_id in selected))
        for module in acceptance.EXCLUDED_MODULES:
            self.assertFalse(any(case_id.startswith(module + ".") for case_id in selected))
        self.assertEqual({row["id"] for row in excluded}, set(acceptance.EXCLUDED_CASES))
        self.assertIn("test_resource_boundaries.ResourceBoundaryTests.test_windows_protects_entire_install_directory", selected)
        self.assertIn("test_price_module.RunnerTests.test_cancel_interrupts_interval_sleep_promptly", selected)
        self.assertIn("test_migration_service.MigrationTests.test_zip_traversal_absolute_paths_and_symlink_entries_are_rejected", selected)
        self.assertTrue(any("test_preview_is_invalidated_by_external_change" in case_id for case_id in selected))

    def test_accounting_counts_failed_subtests_once_and_keeps_skip_separate(self):
        class Fixture(unittest.TestCase):
            def test_pass(self):
                pass

            def test_skip(self):
                self.skipTest("fixture only")

            def test_fail(self):
                for value in (1, 2):
                    with self.subTest(value=value):
                        self.assertEqual(value, 0)

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Fixture)
        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=acceptance.AcceptanceResult).run(suite)
        counts = Counter(row["status"] for row in result.records)
        self.assertEqual(result.testsRun, 3)
        self.assertEqual(counts, {"passed": 1, "skipped": 1, "failed": 1})
        self.assertEqual(sum(counts.values()), result.testsRun)
        self.assertEqual(len(result.failures), 2, "multiple assertion failures remain diagnostic details")


if __name__ == "__main__":
    unittest.main()
