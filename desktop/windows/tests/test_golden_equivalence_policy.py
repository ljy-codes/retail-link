"""Explicit platform-version policy must preserve the strict visual gate.

These are synthetic PNG/DOM fixtures, never browser captures or acceptance
evidence. All 20 states use the real 1440x900 dimensions and known text masks.
"""
from __future__ import annotations

import copy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import compare_golden as golden


POLICY_PATH = ROOT / "docs/设计/golden/policies/bridge-equivalent-v1.json"
SRGB_POLICY_PATH = ROOT / "docs/设计/golden/policies/bridge-equivalent-srgb-v2.json"
PAGE_ROUTES = (
    ("dashboard", "dashboard"),
    ("inventory", "inventory-overview"),
    ("profit", "profit-overview"),
    ("prices", "price-records"),
    ("history", "history"),
    ("settings", "config"),
    ("import-1", "import-1"),
    ("import-2", "import-2"),
    ("import-3", "import-3"),
    ("import-4", "import-4"),
)
WEB_SHA = "701631f309d67203954f5eaee628a39dcdb67f2f297d74af3673936513200a0b"
FIXTURE_SHA = "9904ad225b141aea561b57ab8dfa35618a6fdd047b41dd8e978f2ce37da42fa4"


def element(selector, text, *, tag="button", x=10, y=80, width=100, height=24):
    return {
        "selector": selector, "tag": tag, "text": text, "role": None,
        "disabled": False, "checked": None, "value": None,
        "box": {"x": x, "y": y, "width": width, "height": height},
        "style": {"color": "rgb(0, 0, 0)", "backgroundColor": "rgb(255, 255, 255)",
                  "fontSize": "12px", "fontFamily": "sans-serif", "fontWeight": "400", "lineHeight": "18px"},
    }


def png_bytes(image=None):
    stream = BytesIO()
    (image or Image.new("RGB", (1440, 900), "white")).save(stream, format="PNG")
    return stream.getvalue()


class GoldenEquivalencePolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="golden-policy-")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.reference = self.folder / "reference"
        self.candidate = self.folder / "candidate"
        self.reference.mkdir(); self.candidate.mkdir()
        self.comparisons = 0
        self.policy_bytes = POLICY_PATH.read_bytes()
        self.policy = json.loads(self.policy_bytes)
        self.documents = {}
        blank = png_bytes()
        for kind, folder, version, platform, engine, bridge_kind in (
            ("reference", self.reference, "0.2.25", "mac", "Chromium", "stub"),
            ("candidate", self.candidate, "0.2.26", "windows", "WebView2", "native"),
        ):
            self.documents[kind] = {}
            for index, (page, route) in enumerate(PAGE_ROUTES):
                for theme in ("light", "dark"):
                    stem = f"{page}-{theme}"
                    text = f"经营数据\n业务合计 100.00\nv{version}"
                    elements = [element("#page-title", "经营数据", tag="h2"),
                                element("#refresh", "刷新", x=200),
                                element("#app-version", "v"+version, tag="span", y=860)]
                    if page == "import-1":
                        text += "\n选择"
                        elements.append(element("#ds-directory", "合并导入目录", tag="input", x=10, y=300, width=900))
                        elements.append(element("#desktop-choose-ds-directory", "选择", x=918, y=300, width=62))
                    health = {"app": "零售通", "version": version, "platform": platform}
                    doc = {
                        "page": page, "theme": theme,
                        "viewport": {"width": 1440, "height": 900, "deviceScaleFactor": 1},
                        "route": self.policy["capture"]["routeByPage"][page], "text": text, "elements": elements,
                        "textRects": [{"x": 10, "y": 860, "width": 100, "height": 14}],
                        "captureMetadata": {
                            "health": health,
                            "versionNode": {"selector": "#app-version", "count": 1, "text": "v"+version,
                                            "tag": "span", "lineIndex": 2},
                            "bridge": {"enabled": True, "kind": bridge_kind},
                            "interaction": {"pointer": {"x": 0, "y": 0}, "hoverControls": [],
                                            "activeElement": "body", "scroll": {"x": 0, "y": 0}},
                            "navigationSequence": self.policy["capture"]["navigationSequence"][:index+1],
                        },
                    }
                    self.documents[kind][stem] = doc
                    (folder/(stem+".png")).write_bytes(blank)
                    self.write_document(kind, stem)
            manifest = {
                "schemaVersion": 2, "capturePolicyId": "bridge-equivalent-v1",
                "capturePolicySha256": hashlib.sha256(self.policy_bytes).hexdigest(),
                "platform": "darwin" if kind == "reference" else "win32", "engine": engine,
                "nativeMacApp": False, "nativeWindowsApp": kind == "candidate",
                "sourceWebSha256": WEB_SHA, "fixtureSha256": FIXTURE_SHA,
                "clock": "2026-12-02T02:00:00.000Z", "locale": "zh-CN", "timezone": "Asia/Shanghai",
                "viewport": {"width": 1440, "height": 900, "deviceScaleFactor": 1},
                "runtimeMetadata": {"health": health},
                "capabilities": {"nativeBridge": True, "bridgeKind": bridge_kind},
                "failures": [],
            }
            (folder/"manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            self.refresh_manifest(folder)

    def refresh_manifest(self, folder):
        """Rehash mutations so each test reaches the intended semantic gate."""
        target = folder/"manifest.json"
        if not target.exists():
            return
        manifest = json.loads(target.read_text(encoding="utf-8"))
        artifacts = []
        for file in sorted(folder.iterdir()):
            if file.name.endswith((".png", ".dom.json", ".txt")):
                data = file.read_bytes()
                artifacts.append({"file": file.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        manifest["artifacts"] = artifacts
        target.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def write_document(self, kind, stem):
        folder = self.reference if kind == "reference" else self.candidate
        doc = self.documents[kind][stem]
        (folder/(stem+".dom.json")).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        (folder/(stem+".txt")).write_text(doc["text"]+"\n", encoding="utf-8")
        self.refresh_manifest(folder)

    def compare(self, policy=POLICY_PATH):
        kwargs = {"cross_platform": True}
        if policy is not None:
            kwargs["policy"] = policy
        self.comparisons += 1
        return golden.compare(self.reference, self.candidate, self.folder/f"report-{self.comparisons}", **kwargs)

    def assert_rejected(self, *, expected_issue=None, policy=POLICY_PATH):
        """Policy preflight can reject before report creation or in its report."""
        try:
            result = self.compare(policy)
        except ValueError as error:
            if expected_issue:
                self.assertIn(expected_issue, str(error))
            return
        self.assertEqual(result["status"], "failed", result)
        if expected_issue:
            text = json.dumps(result, ensure_ascii=False)
            self.assertIn(expected_issue, text)

    def mutate_document(self, kind, stem, fn):
        fn(self.documents[kind][stem])
        self.write_document(kind, stem)

    def test_platform_versions_fail_in_unchanged_default_mode(self):
        result = self.compare(policy=None)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(result["pages"]), 20)
        self.assertTrue(all(row["status"] == "failed" for row in result["pages"]))
        self.assertTrue(all("text: 与基线不同" in row["issues"] for row in result["pages"]))

    def test_explicit_policy_accepts_only_the_expected_platform_version_difference(self):
        originals = {p: p.read_bytes() for folder in (self.reference, self.candidate) for p in folder.iterdir()}
        result = self.compare()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(len(result["pages"]), 20)
        self.assertTrue(all(row["pixelChangedRatio"] == 0 for row in result["pages"]))
        self.assertTrue(all(p.read_bytes() == data for p, data in originals.items()), "Comparison must not rewrite a reference or candidate artifact")

    def test_wrong_health_version_cannot_be_normalized(self):
        self.mutate_document("candidate", "dashboard-light", lambda doc: doc["captureMetadata"]["health"].update(version="0.2.25"))
        self.assert_rejected()

    def test_wrong_manifest_health_version_cannot_be_normalized(self):
        path = self.candidate/"manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["runtimeMetadata"]["health"]["version"] = "0.2.25"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_rejected()

    def test_wrong_version_node_cannot_be_normalized(self):
        def change(doc):
            doc["captureMetadata"]["versionNode"]["text"] = "v0.2.27"
            doc["elements"][2]["text"] = "v0.2.27"
            doc["text"] = doc["text"].replace("\nv0.2.26", "\nv0.2.27")
        self.mutate_document("candidate", "dashboard-light", change)
        self.assert_rejected()

    def test_missing_native_picker_fails_even_when_both_captures_match(self):
        for kind in ("reference", "candidate"):
            self.mutate_document(kind, "import-1-light", lambda doc: doc.update(elements=[e for e in doc["elements"] if e["selector"] != "#desktop-choose-ds-directory"]))
        self.assert_rejected()

    def test_duplicate_version_selectors_fail_even_when_metadata_claims_one(self):
        for kind in ("reference", "candidate"):
            self.mutate_document(kind, "dashboard-light", lambda doc: doc["elements"].append(copy.deepcopy(doc["elements"][2])))
        self.assert_rejected()

    def test_two_matching_version_lines_are_rejected_as_ambiguous(self):
        for kind in ("reference", "candidate"):
            self.mutate_document(kind, "dashboard-light", lambda doc: doc.update(text=doc["text"]+"\n"+doc["captureMetadata"]["versionNode"]["text"]))
        self.assert_rejected()

    def test_geometry_over_two_css_pixels_still_fails(self):
        self.mutate_document("candidate", "dashboard-light", lambda doc: doc["elements"][1]["box"].update(x=202.01))
        self.assert_rejected(expected_issue="2px")

    def test_geometry_at_two_css_pixels_remains_allowed(self):
        self.mutate_document("candidate", "dashboard-light", lambda doc: doc["elements"][1]["box"].update(x=202))
        self.assertEqual(self.compare()["status"], "passed")

    def test_platform_version_node_layout_is_not_ignored(self):
        self.mutate_document("candidate", "dashboard-light", lambda doc: doc["elements"][2]["box"].update(width=102.01))
        self.assert_rejected(expected_issue="2px")

    def test_platform_version_node_color_is_not_normalized(self):
        self.mutate_document("candidate", "dashboard-light", lambda doc: doc["elements"][2]["style"].update(color="rgb(255, 0, 0)"))
        self.assert_rejected(expected_issue="color")

    def test_unmasked_pixel_change_over_half_percent_still_fails(self):
        image = Image.new("RGB", (1440, 900), "white")
        ImageDraw.Draw(image).rectangle((100, 100, 199, 169), fill="black")
        (self.candidate/"dashboard-light.png").write_bytes(png_bytes(image))
        self.refresh_manifest(self.candidate)
        self.assert_rejected(expected_issue="0.5%")

    def test_channel_difference_eight_is_not_changed_but_nine_is_changed(self):
        image = Image.new("RGB", (1440, 900), "white")
        ImageDraw.Draw(image).rectangle((100, 100, 199, 169), fill=(247, 255, 255))
        (self.candidate/"dashboard-light.png").write_bytes(png_bytes(image))
        self.refresh_manifest(self.candidate)
        self.assertEqual(self.compare()["status"], "passed")
        image = Image.new("RGB", (1440, 900), "white")
        ImageDraw.Draw(image).rectangle((100, 100, 199, 169), fill=(246, 255, 255))
        (self.candidate/"dashboard-light.png").write_bytes(png_bytes(image))
        self.refresh_manifest(self.candidate)
        self.assert_rejected(expected_issue="0.5%")

    def test_same_business_text_containing_reference_version_is_preserved(self):
        for kind in ("reference", "candidate"):
            self.mutate_document(kind, "dashboard-light", lambda doc: doc.update(text=doc["text"].replace("业务合计 100.00", "业务档案版本v0.2.25 金额100.00")))
        self.assertEqual(self.compare()["status"], "passed")

    def test_business_version_change_is_not_erased_with_the_platform_version(self):
        self.mutate_document("reference", "dashboard-light", lambda doc: doc.update(text=doc["text"].replace("业务合计 100.00", "业务档案版本v0.2.25 金额100.00")))
        self.mutate_document("candidate", "dashboard-light", lambda doc: doc.update(text=doc["text"].replace("业务合计 100.00", "业务档案版本v0.2.26 金额100.00")))
        self.assert_rejected(expected_issue="text")

    def test_hovered_control_is_not_accepted_as_equivalent_capture_state(self):
        self.mutate_document("candidate", "dashboard-light", lambda doc: doc["captureMetadata"]["interaction"].update(hoverControls=["#refresh"]))
        self.assert_rejected()

    def test_navigation_must_replay_the_policy_sequence_not_merely_match_each_other(self):
        for kind in ("reference", "candidate"):
            self.mutate_document(kind, "import-1-light", lambda doc: doc["captureMetadata"].update(navigationSequence=["dashboard", "import-1"]))
        self.assert_rejected()

    def test_weakening_policy_thresholds_is_rejected(self):
        policy = copy.deepcopy(self.policy)
        policy["thresholds"]["geometryCssPx"] = 3
        policy["thresholds"]["pixelChangedRatio"] = .01
        changed = self.folder/"weaker-policy.json"
        raw = json.dumps(policy).encode()
        changed.write_bytes(raw)
        for folder in (self.reference, self.candidate):
            path = folder/"manifest.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifest["capturePolicySha256"] = hashlib.sha256(raw).hexdigest()
            path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_rejected(policy=changed)

    def test_under_threshold_pixel_tampering_still_fails_the_capture_manifest(self):
        # One changed pixel would satisfy the pixel gate, so rejection must come
        # from the unchanged capture manifest rather than a visual threshold.
        image = Image.new("RGB", (1440, 900), "white")
        image.putpixel((100, 100), (246, 255, 255))
        (self.candidate/"dashboard-light.png").write_bytes(png_bytes(image))
        self.assert_rejected()

    def test_matching_small_pngs_cannot_claim_policy_canvas_size(self):
        # Identical images would pass a comparison that checked only equality
        # between the two PNG sizes and trusted 1440x900 in the JSON metadata.
        small = png_bytes(Image.new("RGB", (64, 64), "white"))
        for folder in (self.reference, self.candidate):
            (folder/"dashboard-light.png").write_bytes(small)
            self.refresh_manifest(folder)
        self.assert_rejected(expected_issue="1440")


class GoldenSrgbOutputEvidenceTests(GoldenEquivalencePolicyTests):
    """Repeat v1 visual semantics under v2, then test actual-process evidence.

    These process records are explicit synthetic unit fixtures. They never start
    or query a browser, and are not runtime provenance or acceptance evidence.
    """

    def setUp(self):
        super().setUp()
        self.policy_bytes = SRGB_POLICY_PATH.read_bytes()
        self.policy = json.loads(self.policy_bytes)
        for kind, folder in (("reference", self.reference), ("candidate", self.candidate)):
            reference = kind == "reference"
            executable = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
                          if reference else "C:/Program Files/Edge/msedgewebview2.exe")
            process = {
                "pid": 8001 if reference else 10001,
                "parentPid": 7001 if reference else 9001,
                "sessionId": None if reference else 1,
                "executable": executable,
                "arguments": [executable, "--headless" if reference else "--embedded-browser-webview=1",
                              "--force-color-profile=srgb"],
            }
            evidence = {
                "schemaVersion": 1,
                "method": self.policy["captureEnvironment"]["evidenceMethods"][kind],
                "observedAt": "2026-12-05T02:00:00.000Z",
                "browserProcess": copy.deepcopy(process),
                "osProcessTrace": {"pid": process["pid"], "parentPid": process["parentPid"],
                                   "sessionId": process["sessionId"],
                                   "commandLine": self.command_line(process["arguments"])},
            }
            manifest = self.manifest(kind)
            manifest["capturePolicyId"] = self.policy["id"]
            manifest["capturePolicySha256"] = hashlib.sha256(self.policy_bytes).hexdigest()
            manifest["captureEnvironment"] = {
                "colorOutputSpace": "srgb", "rawPixelsUnmodified": True, "postprocessing": "none",
                "browserProcess": copy.deepcopy(process),
            }
            if reference:
                evidence["kernProcArgs2Arguments"] = copy.deepcopy(process["arguments"])
                evidence["cdpBrowserPid"] = process["pid"]
            else:
                app = {"pid": process["parentPid"], "sha256": "a"*64}
                manifest.update(appSha256=app["sha256"], appProcess=copy.deepcopy(app))
                evidence["appProcess"] = copy.deepcopy(app)
            self.write_manifest(kind, manifest)
            self.write_evidence(kind, evidence)

    @staticmethod
    def command_line(arguments):
        return " ".join('"'+arg+'"' if " " in arg else arg for arg in arguments)

    def manifest(self, kind):
        folder = self.reference if kind == "reference" else self.candidate
        return json.loads((folder/"manifest.json").read_text(encoding="utf-8"))

    def write_manifest(self, kind, manifest):
        folder = self.reference if kind == "reference" else self.candidate
        (folder/"manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def evidence(self, kind):
        folder = self.reference if kind == "reference" else self.candidate
        return json.loads((folder/"browser-arguments.json").read_text(encoding="utf-8"))

    def write_evidence(self, kind, evidence):
        """Rehash a semantic evidence mutation in both digest locations."""
        folder = self.reference if kind == "reference" else self.candidate
        raw = (json.dumps(evidence, ensure_ascii=False, indent=2)+"\n").encode()
        (folder/"browser-arguments.json").write_bytes(raw)
        manifest = self.manifest(kind)
        manifest["captureEnvironment"]["browserArgumentsEvidence"] = {
            "file": "browser-arguments.json", "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
        }
        self.write_manifest(kind, manifest)
        self.refresh_manifest(folder)

    def refresh_manifest(self, folder):
        super().refresh_manifest(folder)
        evidence = folder/"browser-arguments.json"
        if not evidence.exists():
            return
        target = folder/"manifest.json"
        manifest = json.loads(target.read_text(encoding="utf-8"))
        raw = evidence.read_bytes()
        manifest["artifacts"].append({"file": evidence.name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
        target.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def compare(self, policy=SRGB_POLICY_PATH):
        # The inherited v1 assertion helper has a v1 default argument; selecting
        # v2 here makes all inherited semantics run against v2, while None still
        # exercises the original default gate and temporary policies stay exact.
        return super().compare(SRGB_POLICY_PATH if policy == POLICY_PATH else policy)

    def set_arguments(self, kind, force_arguments):
        manifest, evidence = self.manifest(kind), self.evidence(kind)
        process = manifest["captureEnvironment"]["browserProcess"]
        process["arguments"] = [a for a in process["arguments"] if not a.startswith("--force-color-profile")]+force_arguments
        evidence["browserProcess"] = copy.deepcopy(process)
        evidence["osProcessTrace"]["commandLine"] = self.command_line(process["arguments"])
        if kind == "reference":
            evidence["kernProcArgs2Arguments"] = copy.deepcopy(process["arguments"])
        self.write_manifest(kind, manifest)
        self.write_evidence(kind, evidence)

    def assert_flag_rejected_for_both_sides(self, arguments):
        for kind in ("reference", "candidate"):
            with self.subTest(side=kind):
                self.set_arguments(kind, arguments)
                self.assert_rejected()
                self.set_arguments(kind, ["--force-color-profile=srgb"])

    def test_missing_actual_force_color_profile_argument_is_rejected(self):
        self.assert_flag_rejected_for_both_sides([])

    def test_wrong_actual_force_color_profile_argument_is_rejected(self):
        self.assert_flag_rejected_for_both_sides(["--force-color-profile=display-p3"])

    def test_duplicate_srgb_arguments_are_rejected(self):
        self.assert_flag_rejected_for_both_sides(["--force-color-profile=srgb", "--force-color-profile=srgb"])

    def test_conflicting_color_profile_arguments_are_rejected(self):
        self.assert_flag_rejected_for_both_sides(["--force-color-profile=srgb", "--force-color-profile=display-p3"])

    def test_flag_in_a_different_argument_value_is_not_a_browser_switch(self):
        self.assert_flag_rejected_for_both_sides(["--launch-config=--force-color-profile=srgb"])

    def test_color_output_claim_without_process_record_is_rejected(self):
        manifest = self.manifest("candidate")
        del manifest["captureEnvironment"]["browserProcess"]
        self.write_manifest("candidate", manifest)
        self.assert_rejected()

    def test_launch_options_are_not_an_actual_process_observation(self):
        for kind in ("reference", "candidate"):
            with self.subTest(side=kind):
                evidence = self.evidence(kind)
                expected = evidence["method"]
                evidence["method"] = "launch-options"
                self.write_evidence(kind, evidence)
                self.assert_rejected()
                evidence["method"] = expected
                self.write_evidence(kind, evidence)

    def test_evidence_process_identity_must_match_manifest(self):
        changes = {"pid": 10002, "parentPid": 9002, "sessionId": 0,
                   "executable": "C:/other/msedgewebview2.exe",
                   "arguments": ["C:/other/msedgewebview2.exe", "--force-color-profile=srgb"]}
        original = self.manifest("candidate")
        for field, value in changes.items():
            with self.subTest(field=field):
                manifest = copy.deepcopy(original)
                manifest["captureEnvironment"]["browserProcess"][field] = value
                self.write_manifest("candidate", manifest)
                self.assert_rejected()
        self.write_manifest("candidate", original)

    def test_browser_executable_must_be_an_absolute_path(self):
        for kind in ("reference", "candidate"):
            original_manifest, original_evidence = self.manifest(kind), self.evidence(kind)
            with self.subTest(side=kind):
                manifest, evidence = copy.deepcopy(original_manifest), copy.deepcopy(original_evidence)
                process = manifest["captureEnvironment"]["browserProcess"]
                process["executable"] = "Google Chrome" if kind == "reference" else "msedgewebview2.exe"
                process["arguments"][0] = process["executable"]
                evidence["browserProcess"] = copy.deepcopy(process)
                evidence["osProcessTrace"]["commandLine"] = self.command_line(process["arguments"])
                if kind == "reference":
                    evidence["kernProcArgs2Arguments"] = copy.deepcopy(process["arguments"])
                self.write_manifest(kind, manifest)
                self.write_evidence(kind, evidence)
                self.assert_rejected()
            self.write_manifest(kind, original_manifest)
            self.write_evidence(kind, original_evidence)

    def test_actual_os_process_identity_must_match_the_browser_record(self):
        evidence = self.evidence("candidate")
        evidence["osProcessTrace"]["pid"] += 1
        self.write_evidence("candidate", evidence)
        self.assert_rejected()

    def test_actual_os_command_line_must_also_contain_the_single_srgb_flag(self):
        for kind in ("reference", "candidate"):
            with self.subTest(side=kind):
                evidence = self.evidence(kind)
                original = evidence["osProcessTrace"]["commandLine"]
                evidence["osProcessTrace"]["commandLine"] = original.replace(" --force-color-profile=srgb", "")
                self.write_evidence(kind, evidence)
                self.assert_rejected()
                evidence["osProcessTrace"]["commandLine"] = original
                self.write_evidence(kind, evidence)

    def test_reference_kernel_arguments_must_match_the_actual_process(self):
        evidence = self.evidence("reference")
        evidence["kernProcArgs2Arguments"] = [a for a in evidence["kernProcArgs2Arguments"] if not a.startswith("--force-color-profile")]
        self.write_evidence("reference", evidence)
        self.assert_rejected()

    def test_reference_cdp_browser_pid_must_bind_the_observed_process(self):
        original = self.evidence("reference")
        for case in ("missing", "wrong"):
            with self.subTest(case=case):
                evidence = copy.deepcopy(original)
                if case == "missing":
                    del evidence["cdpBrowserPid"]
                else:
                    evidence["cdpBrowserPid"] = evidence["browserProcess"]["pid"]+1
                self.write_evidence("reference", evidence)
                self.assert_rejected()
        self.write_evidence("reference", original)

    def test_candidate_color_evidence_must_come_from_session_one(self):
        manifest, evidence = self.manifest("candidate"), self.evidence("candidate")
        manifest["captureEnvironment"]["browserProcess"]["sessionId"] = 0
        evidence["browserProcess"]["sessionId"] = 0
        evidence["osProcessTrace"]["sessionId"] = 0
        self.write_manifest("candidate", manifest)
        self.write_evidence("candidate", evidence)
        self.assert_rejected()

    def test_browser_parent_must_be_the_identified_native_app(self):
        manifest, evidence = self.manifest("candidate"), self.evidence("candidate")
        manifest["appProcess"]["pid"] += 1
        evidence["appProcess"] = copy.deepcopy(manifest["appProcess"])
        self.write_manifest("candidate", manifest)
        self.write_evidence("candidate", evidence)
        self.assert_rejected()

    def test_native_app_evidence_must_bind_to_the_selected_executable_sha(self):
        manifest, evidence = self.manifest("candidate"), self.evidence("candidate")
        manifest["appProcess"]["sha256"] = "b"*64
        evidence["appProcess"] = copy.deepcopy(manifest["appProcess"])
        self.write_manifest("candidate", manifest)
        self.write_evidence("candidate", evidence)
        self.assert_rejected()

    def test_process_evidence_must_be_listed_in_artifacts(self):
        manifest = self.manifest("candidate")
        manifest["artifacts"] = [a for a in manifest["artifacts"] if a["file"] != "browser-arguments.json"]
        self.write_manifest("candidate", manifest)
        self.assert_rejected()

    def test_process_evidence_bytes_cannot_change_after_capture(self):
        path = self.candidate/"browser-arguments.json"
        evidence = self.evidence("candidate")
        evidence["unreviewed"] = "changed after capture"
        path.write_text(json.dumps(evidence), encoding="utf-8")
        self.assert_rejected()

    def test_v2_does_not_accept_postprocessed_pixels(self):
        for field, value in (("rawPixelsUnmodified", False), ("postprocessing", "icc-to-srgb")):
            with self.subTest(field=field):
                manifest = self.manifest("candidate")
                old = manifest["captureEnvironment"][field]
                manifest["captureEnvironment"][field] = value
                self.write_manifest("candidate", manifest)
                self.assert_rejected()
                manifest["captureEnvironment"][field] = old
                self.write_manifest("candidate", manifest)

    def test_v2_output_space_declaration_must_agree_with_the_srgb_contract(self):
        manifest = self.manifest("candidate")
        manifest["captureEnvironment"]["colorOutputSpace"] = "display-p3"
        self.write_manifest("candidate", manifest)
        self.assert_rejected()


if __name__ == "__main__":
    unittest.main()
