"""Verify a fresh Windows handoff ZIP or extracted directory, without executing it."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat
import struct
import zipfile

MANIFEST = "windows-handoff-manifest.json"
MAX_FILE = 300 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
MAX_FILES = 4096
ICON = "docs/设计/图标概念/零售通-A02-通路.ico"
ICON_SHA = "8ec24664d2f69f78d3a860eea68a5ab2c37b6355f53c5fe7ae803db97ecdb314"
SVG = "docs/设计/图标概念/零售通-A02-通路.svg"
REQUIRED = {
    "README.md", "AGENTS.md", "LICENSE", "server.py", "requirements.txt", "版本.json",
    "desktop/shared_payload.py", "desktop/release.json", "backend/inventory.py",
    "backend/profit.py", "backend/price_jobs.py", "web/index.html", "web/brand-a02.svg",
    "docs/Windows实现规格书.md", "docs/Windows重写对接说明.md",
    "docs/Windows旗舰版傻瓜实现手册.md",
    "docs/Windows交付材料清单.md", "docs/功能清单与跨端契约.md", "docs/视觉与质量基线.md",
    "scripts/export_windows_handoff.py", "scripts/verify_windows_handoff.py",
    "scripts/run_windows_acceptance.py", "scripts/capture_golden.cjs",
    "scripts/seed_golden_fixture.py", "scripts/compare_golden.py",
    "docs/设计/golden/README.md", "docs/设计/golden/fixture/input.json",
    "docs/设计/golden/repeatability.json",
    "docs/设计/golden/macos-shared-web/manifest.json", ICON, SVG,
}


def safe_name(name):
    parts = PurePosixPath(name).parts
    if (not name or name != PurePosixPath(name).as_posix() or "\\" in name
            or PurePosixPath(name).is_absolute() or PureWindowsPath(name).drive
            or any(p in {".", ".."} or ":" in p or "\x00" in p or p.endswith((" ", ".")) for p in parts)):
        raise ValueError(f"非法载荷路径：{name!r}")
    return name


def read_members(source):
    """Preflight all entries and sizes before reading their contents."""
    source = Path(source)
    if source.is_dir():
        candidates = list(source.rglob("*"))
        if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in candidates):
            raise ValueError("交付材料中不允许符号链接或目录联接。")
        files = {p.relative_to(source).as_posix(): p for p in candidates if p.is_file()}
        sizes = {name: p.stat().st_size for name, p in files.items()}
        read = lambda name: files[name].read_bytes()
        archive = None
    else:
        if source.stat().st_size > MAX_TOTAL:
            raise ValueError("交付包超过总大小限制。")
        archive = zipfile.ZipFile(source)
        infos = archive.infolist()
        names = [i.filename for i in infos]
        if len(names) != len(set(names)):
            archive.close()
            raise ValueError("交付包包含重复文件。")
        if any(i.is_dir() or (stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG)) or i.flag_bits & 1 for i in infos):
            archive.close()
            raise ValueError("交付包包含目录、特殊文件或加密条目。")
        sizes = {i.filename: i.file_size for i in infos}
        read = archive.read
    try:
        if len(sizes) > MAX_FILES or sum(sizes.values()) > MAX_TOTAL or any(n > MAX_FILE for n in sizes.values()):
            raise ValueError("交付材料文件数量或大小超限。")
        for name in sizes:
            safe_name(name)
        if len({n.casefold() for n in sizes}) != len(sizes):
            raise ValueError("交付材料包含大小写冲突路径。")
        return {name: read(name) for name in sizes}
    finally:
        if archive is not None:
            archive.close()


def verify(source):
    members = read_members(source)
    if MANIFEST not in members:
        raise ValueError("缺少交付清单。")
    manifest = json.loads(members.pop(MANIFEST))
    if manifest.get("schemaVersion") != 1 or manifest.get("scope") != "fresh-windows-only":
        raise ValueError("交付清单版本或范围不符。")
    entries = manifest.get("files")
    if not isinstance(entries, dict) or set(entries) != set(members):
        raise ValueError("清单与实际文件不一致（缺失或多余文件）。")
    missing = REQUIRED - set(members)
    if missing:
        raise ValueError(f"缺少必需材料：{sorted(missing)}")
    for name, data in members.items():
        expected = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        if entries[name] != expected:
            raise ValueError(f"文件校验失败：{name}")
    shared = {n: meta for n, meta in sorted(entries.items()) if n == "server.py" or n.startswith(("backend/", "web/"))}
    digest = hashlib.sha256(json.dumps(shared, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if digest != manifest.get("sharedTreeSha256"):
        raise ValueError("共享源码树摘要不符。")
    if any(n.startswith(("desktop/windows/", "desktop/macos/", "本地数据/", "原始资料/")) for n in members):
        raise ValueError("起步包不包含平台旧实现、业务原件或本地数据。")
    ico = members[ICON]
    if hashlib.sha256(ico).hexdigest() != ICON_SHA or len(ico) < 6:
        raise ValueError("A02 图标哈希不符。")
    reserved, kind, count = struct.unpack_from("<HHH", ico)
    if (reserved, kind, count) != (0, 1, 7) or len(ico) < 6 + count * 16:
        raise ValueError("A02 图标必须包含七帧。")
    sizes = {(ico[6 + i * 16] or 256, ico[7 + i * 16] or 256) for i in range(count)}
    if sizes != {(n, n) for n in (16, 24, 32, 48, 64, 128, 256)}:
        raise ValueError("A02 图标尺寸不符。")
    if members[SVG] != members["web/brand-a02.svg"]:
        raise ValueError("设计 SVG 与应用 SVG 不一致。")
    images = [n for n in members if n.startswith("docs/设计/golden/") and n.endswith(".png")]
    if len(images) < 20:
        raise ValueError("缺少十类页面的深浅两套实际截图。")
    if not any(n.startswith("docs/设计/golden/") and n.endswith(".json") for n in members):
        raise ValueError("缺少视觉采集元数据。")
    for name in images:
        data = members[name]
        if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack_from(">II", data, 16) != (1440, 900):
            raise ValueError(f"截图必须为实际1440×900 PNG：{name}")
        stem = name.removesuffix(".png")
        if stem + ".dom.json" not in members or stem + ".txt" not in members:
            raise ValueError(f"截图缺少配对DOM/文案：{name}")
    capture_root = "docs/设计/golden/macos-shared-web/"
    capture = json.loads(members[capture_root + "manifest.json"])
    if capture.get("failures") != [] or capture.get("viewport") != {"width": 1440, "height": 900, "deviceScaleFactor": 1}:
        raise ValueError("截图采集存在错误或视口不符。")
    for entry in capture.get("artifacts", []):
        filename = safe_name(entry["file"])
        data = members.get(capture_root + filename)
        if data is None or entry["bytes"] != len(data) or entry["sha256"] != hashlib.sha256(data).hexdigest():
            raise ValueError(f"视觉基线清单校验失败：{filename}")
    if len(capture.get("artifacts", [])) != 60:
        raise ValueError("视觉基线应包含20图、20文案与20DOM快照。")
    for field, script in (("captureScriptSha256", "scripts/capture_golden.cjs"), ("seedScriptSha256", "scripts/seed_golden_fixture.py")):
        if capture.get(field) != hashlib.sha256(members[script]).hexdigest():
            raise ValueError(f"视觉采集脚本摘要不符：{script}")
    fixture = members["docs/设计/golden/fixture/input.json"]
    if capture.get("fixtureSha256") != hashlib.sha256(fixture).hexdigest():
        raise ValueError("视觉基线合成输入摘要不符。")
    web = [n for n in sorted(members) if n.startswith("web/") and PurePosixPath(n).suffix in {".js", ".css", ".html", ".svg"}]
    captured_web = "\n".join(n + "\0" + hashlib.sha256(members[n]).hexdigest() for n in web)
    if capture.get("sourceWebSha256") != hashlib.sha256(captured_web.encode()).hexdigest():
        raise ValueError("视觉基线对应的共享页面源码不符。")
    repeated = json.loads(members["docs/设计/golden/repeatability.json"])
    if repeated.get("counts") != {"png": 20, "dom": 20, "text": 20, "identical": 60, "different": 0}:
        raise ValueError("视觉材料缺少完整的独立重采一致性验证。")
    for entry in repeated.get("files", []):
        data = members.get(capture_root + safe_name(entry["file"]))
        if data is None or entry.get("identical") is not True or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError("重采记录与当前截图/快照不一致。")
    return {"status": "verified", "sourceCommit": manifest["sourceCommit"],
            "sharedTreeSha256": manifest["sharedTreeSha256"],
            "files": len(members), "screenshots": len(images),
            "bytes": sum(map(len, members.values())),
            "note": "仅证明材料完整性；不表示 Windows 实现或实机验收通过。"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="交付 ZIP 或已解压目录")
    args = parser.parse_args()
    try:
        result = verify(args.source)
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as error:
        parser.exit(1, f"校验失败：{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
