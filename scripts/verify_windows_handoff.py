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
SOURCE_COMMIT = "3f0383c7c23dd6a626755b8cf6b42aa4f74cb34e"
AUTHORIZATION_FILE = "docs/Windows共享修复授权-20261205.json"
REVIEWED_SHARED_HASHES = {
    "backend/task_log.py": "c58e944b2a57748e63fd73a4be7e31f21126dac23995852b61675f9a21a6039a",
    "backend/export_service.py": "ad47b4351f91bb0ad69eb5372e1d49e8d8d121b40b97ee8e51a3d667c0d60b9b",
    "backend/profit_store.py": "20dcff9e43e1fb491e697608a80f42b6e77b4bf8cea31fc2b559881ce130b9b8",
    "backend/dataset_service.py": "c61a4774cd7063bf80bb0a09f15e746a09c8812d08ce64687db32ed0c6a0c203",
    "web/dataset.js": "a8c82b6c41033e5c170a1a1461235ae373873d472c842b0f3d595ebea681aae0",
}
HISTORICAL_WEB_PATH = "web/dataset.js"
HISTORICAL_WEB_SHA256 = "da7e2ca9875c0955b8f19c0a6d7f348e49667be1d745992394399182e14fd29a"
HISTORICAL_WEB_ARTIFACT = f"docs/设计/golden/reference-sources/{SOURCE_COMMIT}/web/dataset.js"
REFERENCE_MANIFEST = "docs/设计/golden/macos-shared-web/manifest.json"
REFERENCE_MANIFEST_SHA256 = "5922e288dfd127bcf9ce2d6cf84b84111a5f9ad4bec36544fbd05ced99cff754"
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


def web_source_sha256(members, replacements=None):
    replacements = replacements or {}
    names = [n for n in sorted(members) if n.startswith("web/")
             and PurePosixPath(n).suffix in {".js", ".css", ".html", ".svg"}]
    encoded = "\n".join(n + "\0" + hashlib.sha256(replacements.get(n, members[n])).hexdigest() for n in names)
    return hashlib.sha256(encoded.encode()).hexdigest()


def verify_shared_override_record(members, manifest, require_five=False):
    record = manifest.get("authorizedSharedOverrideRecord")
    declared = manifest.get("authorizedSharedOverrides")
    if record is None and declared is None and not require_five:
        return "not-declared/legacy"
    if record != AUTHORIZATION_FILE or AUTHORIZATION_FILE not in members:
        raise ValueError("历史参考例外缺少精确共享修复授权记录。")
    authorization = json.loads(members[AUTHORIZATION_FILE])
    entries = authorization.get("files", {})
    legacy_names = {"backend/task_log.py", "backend/export_service.py", "backend/profit_store.py"}
    allowed_scopes = [set(REVIEWED_SHARED_HASHES)] if require_five else [set(REVIEWED_SHARED_HASHES), legacy_names]
    if (authorization != declared or authorization.get("schemaVersion") != 1
            or authorization.get("baseSourceCommit") != SOURCE_COMMIT
            or not isinstance(entries, dict) or set(entries) not in allowed_scopes):
        raise ValueError("历史参考例外的共享修复授权范围不符。")
    for name, entry in entries.items():
        expected_sha = REVIEWED_SHARED_HASHES[name]
        data = members.get(name)
        if (not isinstance(entry, dict) or entry.get("sha256") != expected_sha
                or data is None or hashlib.sha256(data).hexdigest() != expected_sha):
            raise ValueError("历史参考例外的候选共享源偏离精确授权：" + name)
    return "verified/five-exact-sources" if len(entries) == 5 else "verified/legacy-three-exact-sources"


def verify_visual_source_relation(members, manifest, capture):
    """Keep historical reference provenance separate from exact candidate bytes."""
    for name in members:
        for root in ("backend/", "web/", "docs/设计/golden/reference-sources/"):
            if name.casefold().startswith(root.casefold()) and not name.startswith(root):
                raise ValueError("固定源路径大小写不符，不能在Windows解压时合并未授权目录：" + name)
    # This fixed baseline has no other web assets. Do not let unhashed font/image
    # additions bypass the unchanged historical four-suffix screenshot algorithm.
    if any(n.startswith("web/") and PurePosixPath(n).suffix not in {".js", ".css", ".html", ".svg"} for n in members):
        raise ValueError("固定基线不含这些未授权web资产，不能借历史参考例外加入。")
    candidate_sha = web_source_sha256(members)
    reference_sha = capture.get("sourceWebSha256")
    relation = manifest.get("visualSourceRelation")
    reference_artifacts = {n for n in members if n.startswith("docs/设计/golden/reference-sources/")}
    if hashlib.sha256(members[REFERENCE_MANIFEST]).hexdigest() != REFERENCE_MANIFEST_SHA256:
        raise ValueError("历史参考采集清单偏离原始字节，不能重写其来源摘要。")
    if relation is None:
        if reference_artifacts:
            raise ValueError("历史参考源存在但未声明候选与参考的来源关系。")
        if reference_sha != candidate_sha:
            raise ValueError("视觉基线对应的共享页面源码不符。")
        return {"visualCandidateStatus": "pending/source-matched",
                "authorizedSharedSourcesStatus": verify_shared_override_record(members, manifest),
                "candidateSourceWebSha256": candidate_sha, "referenceSourceWebSha256": reference_sha,
                "visualSourceRelation": "legacy strict source equality; no Windows visual pass implied"}
    if (not isinstance(relation, dict) or relation.get("schemaVersion") != 1
            or relation.get("kind") != "historical-reference-with-authorized-source-difference"
            or manifest.get("sourceCommit") != SOURCE_COMMIT
            or relation.get("referenceSourceCommit") != SOURCE_COMMIT
            or relation.get("referenceManifest") != REFERENCE_MANIFEST
            or relation.get("referenceManifestSha256") != REFERENCE_MANIFEST_SHA256
            or relation.get("candidateSourceWebSha256") != candidate_sha
            or relation.get("referenceSourceWebSha256") != reference_sha
            or relation.get("sourceDifferent") is not True or candidate_sha == reference_sha
            or relation.get("visualCandidateStatus") != "pending/source-different"):
        raise ValueError("候选与历史参考的来源关系声明不符；不能宣称同源或视觉通过。")
    authorization_status = verify_shared_override_record(members, manifest, require_five=True)
    historical = members.get(HISTORICAL_WEB_ARTIFACT)
    if (reference_artifacts != {HISTORICAL_WEB_ARTIFACT} or historical is None
            or hashlib.sha256(historical).hexdigest() != HISTORICAL_WEB_SHA256):
        raise ValueError("历史参考源缺失或偏离固定提交的原始字节。")
    expected_artifact = {HISTORICAL_WEB_PATH: {"file": HISTORICAL_WEB_ARTIFACT,
                                            "bytes": len(historical), "sha256": HISTORICAL_WEB_SHA256}}
    if relation.get("historicalSourceArtifacts") != expected_artifact:
        raise ValueError("历史参考源清单或路径不符。")
    if web_source_sha256(members, {HISTORICAL_WEB_PATH: historical}) != reference_sha:
        raise ValueError("历史参考源仅允许替回web/dataset.js；其余共享页面源码不符。")
    return {"visualCandidateStatus": "pending/source-different",
            "authorizedSharedSourcesStatus": authorization_status,
            "candidateSourceWebSha256": candidate_sha, "referenceSourceWebSha256": reference_sha,
            "historicalReferenceSourceCommit": SOURCE_COMMIT, "historicalReferenceIntegrity": "verified"}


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
    visual_source = verify_visual_source_relation(members, manifest, capture)
    repeated = json.loads(members["docs/设计/golden/repeatability.json"])
    if repeated.get("counts") != {"png": 20, "dom": 20, "text": 20, "identical": 60, "different": 0}:
        raise ValueError("视觉材料缺少完整的独立重采一致性验证。")
    for entry in repeated.get("files", []):
        data = members.get(capture_root + safe_name(entry["file"]))
        if data is None or entry.get("identical") is not True or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError("重采记录与当前截图/快照不一致。")
    return {"status": "verified", "materialsIntegrity": "verified", **visual_source,
            "sourceCommit": manifest["sourceCommit"],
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
