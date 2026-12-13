"""Compare shared-web captures: exact copy/geometry/tokens and screenshot pixels."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def compare_dom(reference, candidate, tolerance=2):
    issues = []
    for field in ("page", "theme", "viewport", "text"):
        if reference.get(field) != candidate.get(field):
            issues.append(f"{field}: 与基线不同")
    left, right = reference.get("elements", []), candidate.get("elements", [])
    if not left or len(left) != len(right):
        issues.append(f"可见控件数量不同或为空：{len(left)} / {len(right)}")
    for index, (a, b) in enumerate(zip(left, right)):
        prefix = f"控件{index}({a.get('selector', a.get('tag', ''))})"
        for field in ("selector", "tag", "text", "role", "disabled", "checked", "value"):
            if a.get(field) != b.get(field):
                issues.append(f"{prefix} {field} 不同")
        for field in ("x", "y", "width", "height"):
            one, two = a.get("box", {}).get(field), b.get("box", {}).get(field)
            if one is None or two is None or abs(one - two) > tolerance:
                issues.append(f"{prefix} {field} 超过 {tolerance}px")
        for field in ("color", "backgroundColor", "fontSize", "fontWeight", "lineHeight"):
            if a.get("style", {}).get(field) != b.get("style", {}).get(field):
                issues.append(f"{prefix} {field} 不同")
    return issues


def pixel_diff(reference, candidate, output, masks=()):
    from PIL import Image, ImageChops, ImageDraw
    with Image.open(reference) as image:
        left = image.convert("RGB")
    with Image.open(candidate) as image:
        right = image.convert("RGB")
    if left.size != right.size:
        raise ValueError(f"截图尺寸不同：{left.size} / {right.size}")
    difference = ImageChops.difference(left, right)
    channels = difference.split()
    changed = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2]).point(lambda n: 255 if n > 8 else 0)
    keep = Image.new("L", left.size, 255)
    draw = ImageDraw.Draw(keep)
    for box in masks:
        x, y, width, height = (box[k] for k in ("x", "y", "width", "height"))
        # Only captured text-node rectangles, plus one rasterization pixel.
        draw.rectangle((x - 1, y - 1, x + width + 1, y + height + 1), fill=0)
    changed = ImageChops.multiply(changed, keep)
    total = sum(keep.histogram()[1:])
    if total < left.width * left.height * .25:
        raise ValueError("文字掩码覆盖过多，至少保留25%图像接受像素校验。")
    ratio = sum(changed.histogram()[1:]) / total
    output.parent.mkdir(parents=True, exist_ok=True)
    difference.save(output)
    return ratio


def load_equivalence_policy(path):
    """The explicit policy may normalize one prevalidated version field only."""
    path = Path(path)
    policy = load(path)
    required = {"geometryCssPx": 2, "pixelChangedRatio": .005, "channelDifference": 8,
                "textRasterBorderPx": 1, "minimumRetainedCanvasFraction": .25}
    if policy.get("schemaVersion") != 1 or policy.get("thresholds") != required:
        raise ValueError("等价政策不得修改既有几何/像素/文字掩码阈值")
    if policy.get("id") not in {"bridge-equivalent-v1", "bridge-equivalent-srgb-v2"}:
        raise ValueError("不支持的等价政策ID")
    if policy["id"] == "bridge-equivalent-srgb-v2":
        environment = policy.get("captureEnvironment", {})
        if (environment.get("colorOutputSpace") != "srgb"
                or environment.get("requiredBrowserArgument") != "--force-color-profile=srgb"
                or environment.get("evidenceFile") != "browser-arguments.json"
                or environment.get("rawPixelsUnmodified") is not True
                or environment.get("postprocessing") != "none"
                or environment.get("evidenceMethods") != {"reference": "macos-ps-and-kern-procargs2", "candidate": "windows-session1-cim-process-commandline"}):
            raise ValueError("sRGB政策必须保留唯一实际浏览器flag、原始像素及进程取证条件")
    normalization = policy.get("normalization", {})
    if (normalization.get("kind") != "exact-platform-version-node-v1"
            or normalization.get("versionSelector") != "#app-version"
            or normalization.get("canonicalText") != "__PLATFORM_APP_VERSION__"):
        raise ValueError("等价政策只允许精确的#app-version字段规范化")
    if policy["capture"].get("pointer") != {"x": 0, "y": 0} or policy["capture"].get("activeElement") != "body":
        raise ValueError("等价政策必须固定中性指针和body焦点")
    if policy["capture"].get("viewport") != {"width": 1440, "height": 900, "deviceScaleFactor": 1}:
        raise ValueError("等价政策不得修改1440×900/DPR1视口")
    pickers = policy["capture"].get("requiredVisibleSelectorsByPage", {}).get("import-1", [])
    if not {"#ds-directory", "#desktop-choose-ds-directory"}.issubset(pickers):
        raise ValueError("等价政策必须验证导入页原生选择组件")
    policy["_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return policy


def validate_policy_health(health, expected, label):
    if not isinstance(health, dict):
        raise ValueError(f"{label} 缺少真实health元数据")
    for field, value in {"app": "零售通", "version": expected["expectedHealthVersion"],
                         "platform": expected["expectedHealthPlatform"]}.items():
        if health.get(field) != value:
            raise ValueError(f"{label} health.{field} 实际{health.get(field)!r}，预期{value!r}")


def validate_policy_manifest(folder, policy, side):
    manifest = load(folder / "manifest.json")
    expected = policy["platforms"][side]
    if manifest.get("capturePolicyId") != policy["id"] or manifest.get("capturePolicySha256") != policy["_sha256"]:
        raise ValueError(f"{side} manifest等价政策ID/SHA不匹配")
    for field, value in expected["manifest"].items():
        if manifest.get(field) != value:
            raise ValueError(f"{side} manifest.{field} 与平台政策不符")
    for field in ("viewport", "locale", "timezone", "clock", "fixtureSha256", "sourceWebSha256"):
        if manifest.get(field) != policy["capture"][field]:
            raise ValueError(f"{side} manifest.{field} 与冻结采集条件不符")
    capabilities = manifest.get("capabilities", {})
    if capabilities.get("nativeBridge") is not True or capabilities.get("bridgeKind") != expected["bridgeKind"]:
        raise ValueError(f"{side} manifest桥能力不等价")
    validate_policy_health(manifest.get("runtimeMetadata", {}).get("health"), expected, side+" manifest")
    rows = manifest.get("artifacts", [])
    artifacts = {row["file"]: row for row in rows}
    if len(artifacts) != len(rows):
        raise ValueError(f"{side} manifest有重复artifact")
    expected_stems = {page+"-"+theme for page in policy["capture"]["navigationSequence"] for theme in policy["capture"]["themes"]}
    actual_stems = {p.name.removesuffix(".dom.json") for p in folder.glob("*.dom.json")}
    if actual_stems != expected_stems:
        raise ValueError(f"{side} 必须是政策定义的十页深浅20图，缺图/额外图均拒绝")
    for stem in expected_stems:
        for suffix in (".png", ".dom.json", ".txt"):
            name = stem+suffix
            row, file = artifacts.get(name), folder/name
            if not row or not file.is_file():
                raise ValueError(f"{side} manifest缺少{name}")
            if file.stat().st_size > 314572800:
                raise ValueError(f"{side} artifact超过文件读取上限：{name}")
            if row.get("bytes") != file.stat().st_size or row.get("sha256") != hashlib.sha256(file.read_bytes()).hexdigest():
                raise ValueError(f"{side} artifact摘要不匹配：{name}")
            if suffix == ".png":
                from PIL import Image
                with Image.open(file) as image:
                    if image.size != (1440, 900):
                        raise ValueError(f"{side} {name}实际PNG尺寸不为1440×900")
    if policy["id"] == "bridge-equivalent-srgb-v2":
        validate_srgb_process_evidence(folder, manifest, artifacts, policy, side)
    return manifest


def validate_srgb_process_evidence(folder, manifest, artifacts, policy, side):
    """Accept observed OS process arguments, never launch-options declarations."""
    environment = manifest.get("captureEnvironment", {})
    if (environment.get("colorOutputSpace") != "srgb" or environment.get("rawPixelsUnmodified") is not True
            or environment.get("postprocessing") != "none"):
        raise ValueError(f"{side} sRGB输出/无后处理条件缺失")
    evidence_meta = environment.get("browserArgumentsEvidence", {})
    name = policy["captureEnvironment"]["evidenceFile"]
    if evidence_meta.get("file") != name or artifacts.get(name) != evidence_meta:
        raise ValueError(f"{side} 实际浏览器argv证据未被manifest精确绑定")
    file = folder/name
    if (not file.is_file() or file.is_symlink() or file.stat().st_size > 314572800
            or evidence_meta.get("bytes") != file.stat().st_size
            or evidence_meta.get("sha256") != hashlib.sha256(file.read_bytes()).hexdigest()):
        raise ValueError(f"{side} 实际浏览器argv证据摘要错误")
    proof = load(file)
    if proof.get("schemaVersion") != 1 or proof.get("method") != policy["captureEnvironment"]["evidenceMethods"][side]:
        raise ValueError(f"{side} 颜色flag必须来自实际OS进程取证，拒绝配置声明")
    process = environment.get("browserProcess", {})
    if process != proof.get("browserProcess"):
        raise ValueError(f"{side} 浏览器进程身份/argv与原始取证不符")
    for key in ("pid", "parentPid"):
        if type(process.get(key)) is not int or process[key] <= 0:
            raise ValueError(f"{side} 浏览器{key}无效")
    expected_session = None if side == "reference" else 1
    if process.get("sessionId") != expected_session:
        raise ValueError(f"{side} 浏览器session不符，Windows必须实际Session1")
    executable, arguments = process.get("executable"), process.get("arguments")
    if (not isinstance(executable, str) or not isinstance(arguments, list) or not arguments
            or any(not isinstance(x, str) for x in arguments) or arguments[0] != executable):
        raise ValueError(f"{side} 缺少实际浏览器executable/argv")
    if not (PurePosixPath(executable).is_absolute() if side == "reference" else PureWindowsPath(executable).is_absolute()):
        raise ValueError(f"{side} 浏览器executable必须为实际绝对路径")
    if side == "candidate" and not executable.lower().endswith("msedgewebview2.exe"):
        raise ValueError(f"{side} 取证目标不是WebView2浏览器")
    flags = [x for x in arguments if x.startswith("--force-color-profile")]
    if flags != [policy["captureEnvironment"]["requiredBrowserArgument"]]:
        raise ValueError(f"{side} 实际浏览器颜色flag缺失/错误/重复/冲突")
    trace = proof.get("osProcessTrace", {})
    if any(trace.get(key) != process.get(key) for key in ("pid", "parentPid", "sessionId")):
        raise ValueError(f"{side} OS进程trace身份不符")
    command_line = trace.get("commandLine")
    if not isinstance(command_line, str) or executable not in command_line:
        raise ValueError(f"{side} 缺少实际OS完整命令行")
    raw_flags = re.findall(r'(?<!\S)"?(--force-color-profile(?:=(?:"[^"]*"|[^\s"]+))?)"?(?=\s|$)', command_line)
    if len(raw_flags) != 1 or raw_flags[0] not in {"--force-color-profile=srgb", '--force-color-profile="srgb"'}:
        raise ValueError(f"{side} OS实际命令行颜色flag不符")
    if side == "reference" and (proof.get("kernProcArgs2Arguments") != arguments or proof.get("cdpBrowserPid") != process["pid"]):
        raise ValueError(f"{side} 内核真实argv/CDP browser PID与OS进程证据不符")
    if side == "candidate":
        app = manifest.get("appProcess", {})
        if (app != proof.get("appProcess") or app.get("pid") != process["parentPid"]
                or app.get("sha256", "").lower() != manifest.get("appSha256", "").lower()
                or not re.fullmatch(r"[0-9a-fA-F]{64}", app.get("sha256", ""))):
            raise ValueError(f"{side} 实际浏览器不属于本次App PID/SHA")


def normalize_policy_version(snapshot, policy, side):
    """Validate provenance/state, then alter comparison copies, never source DOM."""
    expected = policy["platforms"][side]
    capture = policy["capture"]
    meta = snapshot.get("captureMetadata", {})
    validate_policy_health(meta.get("health"), expected, side+" DOM")
    if snapshot.get("viewport") != capture["viewport"]:
        raise ValueError(f"{side} DOM视口不符")
    page = snapshot.get("page")
    if page not in capture["navigationSequence"] or snapshot.get("theme") not in capture["themes"]:
        raise ValueError(f"{side} 页面/主题不在政策中")
    prefix = capture["navigationSequence"][:capture["navigationSequence"].index(page)+1]
    if meta.get("navigationSequence") != prefix or snapshot.get("route") != capture["routeByPage"][page]:
        raise ValueError(f"{side} 未完整重放原导航顺序/路由状态")
    bridge = meta.get("bridge", {})
    if bridge.get("enabled") is not True or bridge.get("kind") != expected["bridgeKind"]:
        raise ValueError(f"{side} DOM桥能力不等价")
    interaction = meta.get("interaction", {})
    if (interaction.get("pointer") != capture["pointer"] or interaction.get("hoverControls") != []
            or interaction.get("activeElement") != capture["activeElement"]):
        raise ValueError(f"{side} 指针/hover/focus状态不等价")
    elements = snapshot.get("elements", [])
    counts = {}
    for element in elements:
        selector = element.get("selector")
        counts[selector] = counts.get(selector, 0)+1
    if any(n != 1 for n in counts.values()):
        raise ValueError(f"{side} 存在重复selector，拒绝含糊配对")
    for selector in capture["requiredVisibleSelectorsByPage"].get(page, []):
        if counts.get(selector) != 1:
            raise ValueError(f"{side} 缺少必需可见组件{selector}")
    selector = policy["normalization"]["versionSelector"]
    node = meta.get("versionNode", {})
    text = "v"+expected["expectedHealthVersion"]
    if node.get("selector") != selector or node.get("count") != 1 or node.get("text") != text or counts.get(selector) != 1:
        raise ValueError(f"{side} 唯一版本节点实际值/数量与预期不符")
    element = next(e for e in elements if e.get("selector") == selector)
    if element.get("text") != text:
        raise ValueError(f"{side} 控件版本文案与真实metadata不符")
    lines = snapshot.get("text", "").split("\n")
    line_index = node.get("lineIndex")
    if type(line_index) is not int or not 0 <= line_index < len(lines) or lines[line_index] != text or lines.count(text) != 1:
        raise ValueError(f"{side} 版本节点正文行缺失或歧义，禁止泛化擦字")
    normalized = copy.deepcopy(snapshot)
    canonical = policy["normalization"]["canonicalText"]
    lines[line_index] = canonical
    normalized["text"] = "\n".join(lines)
    next(e for e in normalized["elements"] if e.get("selector") == selector)["text"] = canonical
    evidence = {"healthVersion": meta["health"]["version"], "healthPlatform": meta["health"]["platform"],
                "versionNode": node, "validated": True, "normalizedSelector": selector,
                "normalizedBodyLineIndex": line_index, "canonicalComparisonText": canonical}
    return normalized, evidence


def compare(reference, candidate, output, *, cross_platform=False, policy=None):
    reference, candidate, output = map(Path, (reference, candidate, output))
    pages = sorted(reference.glob("*.dom.json"))
    if len(pages) < 20:
        raise ValueError("基线至少需要十类页面的深浅两套DOM/截图。")
    report = {"status": "passed", "mode": "cross-platform-text-raster-mask" if cross_platform else "same-environment", "pages": []}
    equivalence = None
    if policy is not None:
        if not cross_platform:
            raise ValueError("等价政策必须显式搭配--cross-platform，不能改变默认门禁")
        equivalence = load_equivalence_policy(policy)
        validate_policy_manifest(reference, equivalence, "reference")
        validate_policy_manifest(candidate, equivalence, "candidate")
        report.update(mode="explicit-bridge-equivalent-platform-version-v1", policyId=equivalence["id"],
                      policySha256=equivalence["_sha256"], thresholds=equivalence["thresholds"])
    for path in pages:
        stem = path.name.removesuffix(".dom.json")
        row = {"page": stem, "issues": []}
        try:
            a, b = load(path), load(candidate / path.name)
            compare_a, compare_b = a, b
            if equivalence is not None:
                compare_a, checked_a = normalize_policy_version(a, equivalence, "reference")
                compare_b, checked_b = normalize_policy_version(b, equivalence, "candidate")
                row["platformVersionValidation"] = {"reference": checked_a, "candidate": checked_b}
            row["issues"].extend(compare_dom(compare_a, compare_b))
            masks = []
            if cross_platform:
                if not a.get("textRects") or not b.get("textRects"):
                    raise ValueError("跨系统对比缺少实际文本矩形，禁止猜测掩码。")
                masks = a["textRects"] + b["textRects"]
            ratio = pixel_diff(reference / f"{stem}.png", candidate / f"{stem}.png", output / f"{stem}-diff.png", masks)
            row["pixelChangedRatio"] = ratio
            if ratio > .005:
                row["issues"].append("像素差异超过0.5%（单通道差>8/255，跨系统仅屏蔽实际文字矩形）")
        except (OSError, KeyError, ValueError) as error:
            row["issues"].append(str(error))
        row["status"] = "failed" if row["issues"] else "passed"
        report["pages"].append(row)
    if any(p["issues"] for p in report["pages"]):
        report["status"] = "failed"
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="基线PNG和.dom.json所在目录")
    parser.add_argument("candidate", type=Path, help="候选PNG和.dom.json所在目录")
    parser.add_argument("--output", required=True, type=Path, help="新建的差异报告目录")
    parser.add_argument("--cross-platform", action="store_true", help="只屏蔽实际文字栅格；文案/位置/样式仍必须一致")
    parser.add_argument("--policy", type=Path, help="显式等价政策；先核真实平台版本/桥/采集条件，仅规范化唯一版本节点。默认不启用。")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("报告目录已存在；请指定新的目录，避免覆盖。")
    try:
        result = compare(args.reference, args.candidate, args.output, cross_platform=args.cross_platform, policy=args.policy)
    except (ImportError, ValueError) as error:
        parser.exit(1, f"对比失败：{error}\n")
    print(json.dumps({"status": result["status"], "pages": len(result["pages"])}, ensure_ascii=False))
    raise SystemExit(0 if result["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
