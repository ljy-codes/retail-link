"""Compare shared-web captures: exact copy/geometry/tokens and screenshot pixels."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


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


def compare(reference, candidate, output, *, cross_platform=False):
    reference, candidate, output = map(Path, (reference, candidate, output))
    pages = sorted(reference.glob("*.dom.json"))
    if len(pages) < 20:
        raise ValueError("基线至少需要十类页面的深浅两套DOM/截图。")
    report = {"status": "passed", "mode": "cross-platform-text-raster-mask" if cross_platform else "same-environment", "pages": []}
    for path in pages:
        stem = path.name.removesuffix(".dom.json")
        row = {"page": stem, "issues": []}
        try:
            a, b = load(path), load(candidate / path.name)
            row["issues"].extend(compare_dom(a, b))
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
    args = parser.parse_args()
    if args.output.exists():
        parser.error("报告目录已存在；请指定新的目录，避免覆盖。")
    try:
        result = compare(args.reference, args.candidate, args.output, cross_platform=args.cross_platform)
    except (ImportError, ValueError) as error:
        parser.exit(1, f"对比失败：{error}\n")
    print(json.dumps({"status": result["status"], "pages": len(result["pages"])}, ensure_ascii=False))
    raise SystemExit(0 if result["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
