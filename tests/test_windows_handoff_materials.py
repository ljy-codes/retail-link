"""Fresh handoff integrity and visual comparison contract, using synthetic files."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import export_windows_handoff as exporter
import verify_windows_handoff as verifier
from compare_golden import compare_dom


class WindowsHandoffMaterialsTests(unittest.TestCase):
    def test_reviewed_shared_override_rejects_changed_bytes_or_expanded_scope(self):
        with tempfile.TemporaryDirectory(prefix="handoff-override-") as folder:
            root = Path(folder)
            authorization = json.loads((ROOT / exporter.AUTHORIZATION_FILE).read_bytes())
            reviewed_hashes = {
                "backend/task_log.py": "c58e944b2a57748e63fd73a4be7e31f21126dac23995852b61675f9a21a6039a",
                "backend/export_service.py": "ad47b4351f91bb0ad69eb5372e1d49e8d8d121b40b97ee8e51a3d667c0d60b9b",
                "backend/profit_store.py": "20dcff9e43e1fb491e697608a80f42b6e77b4bf8cea31fc2b559881ce130b9b8",
                "backend/dataset_service.py": "c61a4774cd7063bf80bb0a09f15e746a09c8812d08ce64687db32ed0c6a0c203",
                "web/dataset.js": "a8c82b6c41033e5c170a1a1461235ae373873d472c842b0f3d595ebea681aae0",
            }
            self.assertEqual({name: entry["sha256"] for name, entry in authorization["files"].items()}, reviewed_hashes)
            for name in authorization["files"]:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            record = root / exporter.AUTHORIZATION_FILE
            record.parent.mkdir(parents=True)
            record.write_text(json.dumps(authorization), encoding="utf-8")
            with patch.object(exporter, "ROOT", root):
                self.assertEqual(set(exporter.reviewed_shared_overrides()["files"]), set(authorization["files"]))
                for name in reviewed_hashes:
                    with self.subTest(changed_authorized_file=name):
                        changed = root / name
                        original = changed.read_bytes()
                        changed.write_bytes(original + b"\n")
                        with self.assertRaisesRegex(ValueError, "偏离"):
                            exporter.reviewed_shared_overrides()
                        changed.write_bytes(original)
                missing = dict(authorization, files=dict(authorization["files"]))
                missing["files"].pop("web/dataset.js")
                record.write_text(json.dumps(missing), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "范围"):
                    exporter.reviewed_shared_overrides()
                authorization["files"]["server.py"] = {"sha256": "0" * 64}
                record.write_text(json.dumps(authorization), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "范围"):
                    exporter.reviewed_shared_overrides()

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
        historical = exporter.historical_reference_source()
        cls.members[verifier.HISTORICAL_WEB_ARTIFACT] = historical
        authorization = json.loads(cls.members[exporter.AUTHORIZATION_FILE])
        entries = {n: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for n, data in cls.members.items()}
        shared = {n: meta for n, meta in sorted(entries.items()) if n == "server.py" or n.startswith(("backend/", "web/"))}
        cls.manifest = {"schemaVersion": 1, "scope": "fresh-windows-only", "sourceCommit": exporter.SOURCE_COMMIT,
                        "authorizedSharedOverrideRecord": exporter.AUTHORIZATION_FILE,
                        "authorizedSharedOverrides": authorization,
                        "visualSourceRelation": exporter.historical_visual_relation(cls.members, historical),
                        "sharedTreeSha256": hashlib.sha256(json.dumps(shared, ensure_ascii=False, sort_keys=True).encode()).hexdigest(), "files": entries}
        cls.members[verifier.MANIFEST] = json.dumps(cls.manifest, ensure_ascii=False).encode()

    def archive(self, path, members):
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
            for name, data in members.items():
                target.writestr(name, data)

    def rebuild_manifest(self, members, manifest=None):
        """Re-sign the outer byte inventory so negative tests reach source binding."""
        members = {n: data for n, data in members.items() if n != verifier.MANIFEST}
        manifest = json.loads(json.dumps(self.manifest if manifest is None else manifest))
        entries = {n: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for n, data in members.items()}
        shared = {n: meta for n, meta in sorted(entries.items()) if n == "server.py" or n.startswith(("backend/", "web/"))}
        manifest["files"] = entries
        manifest["sharedTreeSha256"] = hashlib.sha256(json.dumps(shared, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        members[verifier.MANIFEST] = json.dumps(manifest, ensure_ascii=False).encode()
        return members

    def test_actual_materials_verify_as_zip_and_extracted_directory(self):
        with tempfile.TemporaryDirectory(prefix="handoff-test-") as folder:
            archive = Path(folder) / "handoff.zip"
            self.archive(archive, self.members)
            result = verifier.verify(archive)
            self.assertEqual(result["status"], "verified")
            self.assertEqual(result["materialsIntegrity"], "verified")
            self.assertEqual(result["visualCandidateStatus"], "pending/source-different")
            self.assertNotEqual(result["candidateSourceWebSha256"], result["referenceSourceWebSha256"])
            self.assertGreaterEqual(result["screenshots"], 20)
            extracted = Path(folder) / "extracted"
            for name, data in self.members.items():
                path = extracted / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            self.assertEqual(verifier.verify(extracted)["files"], result["files"])

    def test_historical_source_tamper_or_missing_is_rejected_after_outer_rehash(self):
        for case in ("changed", "missing"):
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix="handoff-history-") as folder:
                members = dict(self.members)
                if case == "changed":
                    members[verifier.HISTORICAL_WEB_ARTIFACT] += b"\n"
                else:
                    members.pop(verifier.HISTORICAL_WEB_ARTIFACT)
                path = Path(folder) / "invalid.zip"
                self.archive(path, self.rebuild_manifest(members))
                with self.assertRaisesRegex(ValueError, "历史参考源"):
                    verifier.verify(path)

    def test_unreviewed_web_change_cannot_use_historical_source_exception(self):
        for rewrite_reference, added_asset in ((False, False), (True, False), (False, True)):
            with self.subTest(rewrite_reference=rewrite_reference, added_asset=added_asset), tempfile.TemporaryDirectory(prefix="handoff-history-") as folder:
                members = dict(self.members)
                if added_asset:
                    members["web/unreviewed.woff"] = b"unreviewed-font-asset"
                else:
                    members["web/app.js"] += b"\n"
                manifest = json.loads(json.dumps(self.manifest))
                manifest["visualSourceRelation"]["candidateSourceWebSha256"] = verifier.web_source_sha256(members)
                if rewrite_reference:
                    forged_sha = verifier.web_source_sha256(members, {"web/dataset.js": members[verifier.HISTORICAL_WEB_ARTIFACT]})
                    capture = json.loads(members[verifier.REFERENCE_MANIFEST])
                    capture["sourceWebSha256"] = forged_sha
                    members[verifier.REFERENCE_MANIFEST] = json.dumps(capture, ensure_ascii=False).encode()
                    manifest["visualSourceRelation"]["referenceSourceWebSha256"] = forged_sha
                path = Path(folder) / "unreviewed.zip"
                self.archive(path, self.rebuild_manifest(members, manifest))
                with self.assertRaisesRegex(ValueError, "其余共享页面源码不符|历史参考采集清单|未授权web资产"):
                    verifier.verify(path)

    def test_packaged_historical_source_is_available_without_git_and_still_pinned(self):
        historical = self.members[verifier.HISTORICAL_WEB_ARTIFACT]
        with tempfile.TemporaryDirectory(prefix="handoff-offline-") as folder:
            root = Path(folder)
            artifact = root / verifier.HISTORICAL_WEB_ARTIFACT
            artifact.parent.mkdir(parents=True)
            artifact.write_bytes(historical)
            with patch.object(exporter, "ROOT", root), patch.object(exporter, "git", side_effect=AssertionError("No Git in offline package")):
                self.assertEqual(exporter.historical_reference_source(), historical)
                artifact.write_bytes(historical + b"\n")
                with self.assertRaisesRegex(ValueError, "历史参考源artifact偏离"):
                    exporter.historical_reference_source()

    def test_windows_case_aliases_cannot_add_unreviewed_source_files(self):
        for name in ("Web/rogue.js", "Backend/rogue.py", "docs/设计/golden/Reference-Sources/rogue.js"):
            with self.subTest(name=name), tempfile.TemporaryDirectory(prefix="handoff-history-") as folder:
                members = dict(self.members)
                members[name] = b"unreviewed source through case alias"
                path = Path(folder) / "case-alias.zip"
                self.archive(path, self.rebuild_manifest(members))
                with self.assertRaisesRegex(ValueError, "固定源路径大小写不符"):
                    verifier.verify(path)

    def test_visual_relation_cannot_claim_same_source_or_visual_pass(self):
        for field, value in (("candidateSourceWebSha256", self.manifest["visualSourceRelation"]["referenceSourceWebSha256"]),
                             ("referenceSourceWebSha256", self.manifest["visualSourceRelation"]["candidateSourceWebSha256"]),
                             ("sourceDifferent", False), ("visualCandidateStatus", "passed")):
            with self.subTest(field=field), tempfile.TemporaryDirectory(prefix="handoff-history-") as folder:
                manifest = json.loads(json.dumps(self.manifest))
                manifest["visualSourceRelation"][field] = value
                path = Path(folder) / "false-claim.zip"
                self.archive(path, self.rebuild_manifest(self.members, manifest))
                with self.assertRaisesRegex(ValueError, "来源关系"):
                    verifier.verify(path)

    def test_offline_candidate_hash_is_pinned_even_if_authorization_is_rewritten(self):
        members = dict(self.members)
        members["web/dataset.js"] += b"\n"
        authorization = json.loads(members[exporter.AUTHORIZATION_FILE])
        authorization["files"]["web/dataset.js"]["sha256"] = hashlib.sha256(members["web/dataset.js"]).hexdigest()
        members[exporter.AUTHORIZATION_FILE] = json.dumps(authorization, ensure_ascii=False).encode()
        manifest = json.loads(json.dumps(self.manifest))
        manifest["authorizedSharedOverrides"] = authorization
        manifest["visualSourceRelation"]["candidateSourceWebSha256"] = verifier.web_source_sha256(members)
        with tempfile.TemporaryDirectory(prefix="handoff-history-") as folder:
            path = Path(folder) / "rewritten-authorization.zip"
            self.archive(path, self.rebuild_manifest(members, manifest))
            with self.assertRaisesRegex(ValueError, "偏离精确授权"):
                verifier.verify(path)

    def test_legacy_unchanged_web_keeps_strict_source_equality(self):
        members = dict(self.members)
        members["web/dataset.js"] = members.pop(verifier.HISTORICAL_WEB_ARTIFACT)
        manifest = json.loads(json.dumps(self.manifest))
        manifest.pop("visualSourceRelation")
        with tempfile.TemporaryDirectory(prefix="handoff-history-") as folder:
            false_declaration = Path(folder) / "legacy-with-wrong-five-source-claim.zip"
            self.archive(false_declaration, self.rebuild_manifest(members, manifest))
            with self.assertRaisesRegex(ValueError, "偏离精确授权"):
                verifier.verify(false_declaration)
            for field in ("authorizedSharedOverrideRecord", "authorizedSharedOverrides"):
                manifest.pop(field)
            path = Path(folder) / "legacy.zip"
            self.archive(path, self.rebuild_manifest(members, manifest))
            result = verifier.verify(path)
            self.assertEqual(result["status"], "verified")
            self.assertEqual(result["visualCandidateStatus"], "pending/source-matched")
            self.assertEqual(result["authorizedSharedSourcesStatus"], "not-declared/legacy")
            members["web/app.js"] += b"\n"
            changed = Path(folder) / "legacy-changed.zip"
            self.archive(changed, self.rebuild_manifest(members, manifest))
            with self.assertRaisesRegex(ValueError, "视觉基线对应的共享页面源码不符"):
                verifier.verify(changed)

    def test_changed_web_without_explicit_historical_relation_is_rejected(self):
        for rewrite_reference in (False, True):
            with self.subTest(rewrite_reference=rewrite_reference), tempfile.TemporaryDirectory(prefix="handoff-history-") as folder:
                members = dict(self.members)
                members.pop(verifier.HISTORICAL_WEB_ARTIFACT)
                manifest = json.loads(json.dumps(self.manifest))
                manifest.pop("visualSourceRelation")
                if rewrite_reference:
                    members["web/app.js"] += b"\n"
                    capture = json.loads(members[verifier.REFERENCE_MANIFEST])
                    capture["sourceWebSha256"] = verifier.web_source_sha256(members)
                    members[verifier.REFERENCE_MANIFEST] = json.dumps(capture, ensure_ascii=False).encode()
                path = Path(folder) / "undeclared.zip"
                self.archive(path, self.rebuild_manifest(members, manifest))
                with self.assertRaisesRegex(ValueError, "视觉基线对应的共享页面源码不符|历史参考采集清单"):
                    verifier.verify(path)

    def test_historical_visual_assets_fixture_and_scripts_still_require_exact_bytes(self):
        image = next(n for n in self.members if n.startswith("docs/设计/golden/macos-shared-web/") and n.endswith(".png"))
        for name in (image, "docs/设计/golden/fixture/input.json", "scripts/capture_golden.cjs"):
            with self.subTest(name=name), tempfile.TemporaryDirectory(prefix="handoff-history-") as folder:
                members = dict(self.members)
                members[name] += b"\n"
                path = Path(folder) / "changed-reference.zip"
                self.archive(path, self.rebuild_manifest(members))
                with self.assertRaisesRegex(ValueError, "视觉基线清单校验失败|视觉采集脚本摘要不符|视觉基线合成输入摘要不符"):
                    verifier.verify(path)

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
