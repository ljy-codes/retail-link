"""Isolated Windows packaging input checks; never builds or installs an app."""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile


SOURCE = Path(__file__).resolve().parents[1] / "build_windows.py"
SPEC = importlib.util.spec_from_file_location("windows_build_security", SOURCE)
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)


class RuntimeInputSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="retail-runtime-check-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def untrusted_archive(self, name):
        path = self.root / name
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
            # The previous >1MB cache check accepted this unrelated package.
            archive.writestr("unrelated.bin", b"x" * 1_000_001)
        return path

    def test_untrusted_explicit_archive_does_not_replace_existing_cache(self):
        source = self.untrusted_archive("untrusted.zip")
        destination = self.root / "existing-cache.zip"
        destination.write_bytes(b"previous-cache-must-survive")
        before = destination.read_bytes()
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            build.download_runtime(destination, source)
        self.assertEqual(destination.read_bytes(), before)

    def test_untrusted_cached_archive_is_not_treated_as_official_runtime(self):
        destination = self.untrusted_archive("cached.zip")
        before = destination.read_bytes()
        with mock.patch.object(build.urllib.request, "urlopen") as network:
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                build.download_runtime(destination)
        network.assert_not_called()
        self.assertEqual(destination.read_bytes(), before)

    def test_download_with_wrong_digest_is_removed_before_publication(self):
        source = self.untrusted_archive("response.zip")
        class Response(io.BytesIO):
            headers = {}
        destination = self.root / "cache" / "runtime.zip"
        with mock.patch.object(build.urllib.request, "urlopen", return_value=Response(source.read_bytes())):
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                build.download_runtime(destination)
        self.assertFalse(destination.exists())
        self.assertEqual(list(destination.parent.iterdir()), [])

    def test_failed_download_does_not_leave_a_reusable_partial_cache(self):
        class InterruptedResponse(io.BytesIO):
            headers = {}
            def read(self, size=-1):
                raise OSError("synthetic interrupted transfer")
        destination = self.root / "cache" / "runtime.zip"
        with mock.patch.object(build.urllib.request, "urlopen", return_value=InterruptedResponse()):
            with self.assertRaisesRegex(OSError, "interrupted"):
                build.download_runtime(destination)
        self.assertFalse(destination.exists())
        self.assertEqual(list(destination.parent.iterdir()), [])


class UsageTemplateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="retail-usage-check-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_rendered_manual_tracks_release_versions_in_title_filename_and_pair(self):
        for windows, mac in (("0.2.26", "0.2.25"), ("0.2.28", "0.2.27")):
            release = dict(build.RELEASE, windowsVersion=windows, macVersion=mac)
            result = build.render_usage_html(release).decode("utf-8")
            self.assertIn(f"<title>零售通 Windows 版 v{windows} 使用说明</title>", result)
            self.assertIn(f"零售通-v{windows}-windows-x64-setup.exe", result)
            self.assertIn(f"配对 Mac v{mac}", result)
            self.assertIn(release["featureLevel"], result)
            self.assertNotIn("{{", result)
            self.assertNotIn("v0.2.8", result)
            self.assertNotIn("覆盖安装时会沿用", result)
            self.assertNotIn("开始菜单中的卸载入口", result)

    def test_unknown_template_field_fails_before_replacing_existing_manual(self):
        source = self.root / "template.html"
        source.write_bytes(build.shared.read_bytes(build.WINDOWS / "使用说明.html") + b"{{UNKNOWN_RELEASE_FIELD}}")
        destination = self.root / "manual.html"
        destination.write_bytes(b"previous verified manual")
        with self.assertRaisesRegex(ValueError, "未替换字段"):
            build.write_usage_html(destination, source=source)
        self.assertEqual(destination.read_bytes(), b"previous verified manual")

    def test_missing_required_version_field_fails_instead_of_publishing_stale_manual(self):
        source = self.root / "template.html"
        source.write_bytes(build.shared.read_bytes(build.WINDOWS / "使用说明.html")
                           .replace(b"{{WINDOWS_VERSION}}", b"0.2.8"))
        destination = self.root / "manual.html"
        with self.assertRaisesRegex(ValueError, "缺少必需版本占位符"):
            build.write_usage_html(destination, source=source)
        self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
