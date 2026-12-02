"""Fresh handoff integrity and visual comparison contract, using synthetic files."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import export_windows_handoff as exporter
import verify_windows_handoff as verifier
from compare_golden import compare_dom


class WindowsHandoffMaterialsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Actual reviewed inputs; no production database or platform executable.
        names = set(exporter.selected_files()) | {"README.md"}
        cls.members = {}
        for name in names:
            path = ROOT / name
            if not path.is_file() or path.stat().st_size > verifier.MAX_FILE:
                raise AssertionError(f"材料不存在或大小超限：{name}")
            cls.members[name] = path.read_bytes()
        entries = {n: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for n, data in cls.members.items()}
        shared = {n: meta for n, meta in sorted(entries.items()) if n == "server.py" or n.startswith(("backend/", "web/"))}
        cls.manifest = {"schemaVersion": 1, "scope": "fresh-windows-only", "sourceCommit": "0" * 40,
                        "sharedTreeSha256": hashlib.sha256(json.dumps(shared, ensure_ascii=False, sort_keys=True).encode()).hexdigest(), "files": entries}
        cls.members[verifier.MANIFEST] = json.dumps(cls.manifest, ensure_ascii=False).encode()

    def archive(self, path, members):
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
            for name, data in members.items():
                target.writestr(name, data)

    def test_actual_materials_verify_as_zip_and_extracted_directory(self):
        with tempfile.TemporaryDirectory(prefix="handoff-test-") as folder:
            archive = Path(folder) / "handoff.zip"
            self.archive(archive, self.members)
            result = verifier.verify(archive)
            self.assertEqual(result["status"], "verified")
            self.assertGreaterEqual(result["screenshots"], 20)
            extracted = Path(folder) / "extracted"
            for name, data in self.members.items():
                path = extracted / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            self.assertEqual(verifier.verify(extracted)["files"], result["files"])

    def test_changed_source_byte_cannot_pass_manifest(self):
        members = dict(self.members)
        members["server.py"] += b"\n# corrupted copy\n"
        with tempfile.TemporaryDirectory(prefix="handoff-test-") as folder:
            path = Path(folder) / "changed.zip"
            self.archive(path, members)
            with self.assertRaisesRegex(ValueError, "校验失败"):
                verifier.verify(path)

    def test_unlisted_or_missing_files_are_rejected(self):
        for case in ("extra", "missing"):
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix="handoff-test-") as folder:
                members = dict(self.members)
                if case == "extra":
                    members["unlisted.txt"] = b"must reject"
                else:
                    members.pop("server.py")
                path = Path(folder) / "bad.zip"
                self.archive(path, members)
                with self.assertRaisesRegex(ValueError, "清单与实际文件不一致"):
                    verifier.verify(path)

    def test_traversal_and_case_collision_are_rejected_before_use(self):
        for names in (("../outside.txt",), ("same.txt", "SAME.txt"), ("C:/outside.txt",)):
            with self.subTest(names=names), tempfile.TemporaryDirectory(prefix="handoff-test-") as folder:
                path = Path(folder) / "unsafe.zip"
                self.archive(path, {name: b"untrusted" for name in names})
                with self.assertRaises(ValueError):
                    verifier.verify(path)
                self.assertEqual(list(Path(folder).iterdir()), [path])

    def test_symlink_archive_entry_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="handoff-test-") as folder:
            path = Path(folder) / "linked.zip"
            with zipfile.ZipFile(path, "w") as target:
                info = zipfile.ZipInfo("linked")
                info.external_attr = 0o120777 << 16
                target.writestr(info, "outside")
            with self.assertRaisesRegex(ValueError, "特殊文件"):
                verifier.verify(path)

    def test_export_refuses_to_overwrite_an_existing_user_file(self):
        with tempfile.TemporaryDirectory(prefix="handoff-test-") as folder:
            path = Path(folder) / "existing.zip"
            path.write_bytes(b"keep me")
            with self.assertRaisesRegex(ValueError, "已存在"):
                exporter.export(path)
            self.assertEqual(path.read_bytes(), b"keep me")

    def test_visual_gate_rejects_changed_copy_geometry_and_tokens(self):
        reference = {"page": "dashboard", "theme": "dark", "viewport": {"width": 1440, "height": 900},
                     "text": "本版虚构样例", "elements": [{"selector": "h1", "tag": "H1", "text": "标题", "box": {"x": 10, "y": 10, "width": 200, "height": 40}, "style": {"color": "rgb(255, 255, 255)"}}]}
        self.assertEqual(compare_dom(reference, json.loads(json.dumps(reference))), [])
        for key in ("copy", "box", "color"):
            candidate = json.loads(json.dumps(reference))
            if key == "copy":
                candidate["text"] = "changed"
            elif key == "box":
                candidate["elements"][0]["box"]["x"] += 3
            else:
                candidate["elements"][0]["style"]["color"] = "red"
            self.assertTrue(compare_dom(reference, candidate), key)


if __name__ == "__main__":
    unittest.main()
