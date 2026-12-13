"""Freeze shared sources, requirements and synthetic visual inputs for a fresh Windows build."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile

from verify_windows_handoff import (
    HISTORICAL_WEB_ARTIFACT, HISTORICAL_WEB_PATH, HISTORICAL_WEB_SHA256,
    MANIFEST, MAX_FILE, MAX_TOTAL, REFERENCE_MANIFEST, REFERENCE_MANIFEST_SHA256,
    REQUIRED, REVIEWED_SHARED_HASHES,
    safe_name, verify, web_source_sha256,
)
from run_windows_acceptance import EXCLUDED_MODULES

ROOT = Path(__file__).resolve().parents[1]
SOURCE_COMMIT = "3f0383c7c23dd6a626755b8cf6b42aa4f74cb34e"
UPSTREAM_COMMIT = "c3a0e37588927579e01ec7afeca9f7faa75d77f4"
AUTHORIZATION_FILE = "docs/Windows共享修复授权-20261205.json"
SINGLE = {
    "AGENTS.md", "LICENSE", "server.py", "requirements.txt", "版本.json",
    "desktop/shared_payload.py", "desktop/release.json", "desktop/licenses/Python-LICENSE.txt",
    "docs/Windows实现规格书.md", "docs/Windows重写对接说明.md", "docs/Windows交付材料清单.md",
    "docs/Windows旗舰版傻瓜实现手册.md",
    "docs/Windows视觉等价参考政策-20261205.md", "docs/Windows视觉参考授权-20261205.json",
    "docs/Windows视觉等价性诊断-20261205.md", "docs/Windows视觉差异评审-20261205.md",
    AUTHORIZATION_FILE,
    "docs/功能清单与跨端契约.md", "docs/视觉与质量基线.md", "docs/GitHub分支与版本规定.md",
}
TREES = {
    "backend": {".py"},
    "web": {".js", ".css", ".html", ".svg", ".png", ".ico", ".woff", ".woff2", ".ttf"},
    "tests": {".py", ".cjs", ".html", ".json"},
    "scripts": {".py", ".cjs", ".mjs", ".js", ".json"},
    "docs/设计": {".svg", ".ico", ".png", ".json", ".md", ".txt", ".xlsx", ".csv"},
}


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).rstrip()


def reviewed_shared_overrides():
    """Explicit reviewed byte exceptions; retain the real baseline commit."""
    path = ROOT / AUTHORIZATION_FILE
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE:
        raise ValueError("共享修复授权记录缺失或无效。")
    authorization = json.loads(path.read_bytes())
    entries = authorization.get("files", {})
    if (authorization.get("schemaVersion") != 1
            or authorization.get("baseSourceCommit") != SOURCE_COMMIT
            or set(entries) != set(REVIEWED_SHARED_HASHES)):
        raise ValueError("共享修复授权范围不符。")
    for name, expected in entries.items():
        if not isinstance(expected, dict) or expected.get("sha256") != REVIEWED_SHARED_HASHES[name]:
            raise ValueError("共享修复授权摘要偏离已评审字节：" + name)
        source = ROOT / name
        if source.is_symlink() or source.stat().st_size > MAX_FILE:
            raise ValueError("共享修复文件不可读取：" + name)
        if hashlib.sha256(source.read_bytes()).hexdigest() != expected.get("sha256"):
            raise ValueError("共享修复字节偏离用户授权的评审补丁：" + name)
    return authorization


def historical_reference_source(require_git=False):
    """Use the pinned packaged artifact offline; exports read the fixed Git blob."""
    artifact = ROOT / HISTORICAL_WEB_ARTIFACT
    if not require_git and artifact.exists():
        if artifact.is_symlink() or not artifact.is_file() or artifact.stat().st_size > MAX_FILE:
            raise ValueError("历史参考源artifact不可读取。")
        data = artifact.read_bytes()
        if hashlib.sha256(data).hexdigest() != HISTORICAL_WEB_SHA256:
            raise ValueError("历史参考源artifact偏离固定提交的已知摘要。")
        return data
    object_name = f"{SOURCE_COMMIT}:{HISTORICAL_WEB_PATH}"
    size = int(git("cat-file", "-s", object_name))
    if size > MAX_FILE:
        raise ValueError("历史参考源过大，不可读取。")
    data = subprocess.check_output(["git", "-C", str(ROOT), "show", object_name])
    if len(data) != size or hashlib.sha256(data).hexdigest() != HISTORICAL_WEB_SHA256:
        raise ValueError("历史参考源与固定提交的已知摘要不符。")
    return data


def historical_visual_relation(members, historical):
    reference_sha = json.loads(members[REFERENCE_MANIFEST])["sourceWebSha256"]
    candidate_sha = web_source_sha256(members)
    if (hashlib.sha256(historical).hexdigest() != HISTORICAL_WEB_SHA256
            or web_source_sha256(members, {HISTORICAL_WEB_PATH: historical}) != reference_sha):
        raise ValueError("历史参考源无法重建旧视觉基线对应的共享页面摘要。")
    if candidate_sha == reference_sha:
        raise ValueError("五源候选的共享页面应与历史参考明确区分。")
    return {"schemaVersion": 1, "kind": "historical-reference-with-authorized-source-difference",
            "referenceManifest": REFERENCE_MANIFEST, "referenceManifestSha256": REFERENCE_MANIFEST_SHA256,
            "referenceSourceCommit": SOURCE_COMMIT,
            "referenceSourceWebSha256": reference_sha, "candidateSourceWebSha256": candidate_sha,
            "historicalSourceArtifacts": {HISTORICAL_WEB_PATH: {"file": HISTORICAL_WEB_ARTIFACT,
                                                                 "bytes": len(historical), "sha256": HISTORICAL_WEB_SHA256}},
            "sourceDifferent": True, "visualCandidateStatus": "pending/source-different"}


def selected_files():
    names = set(SINGLE)
    for tree, suffixes in TREES.items():
        for path in (ROOT / tree).rglob("*"):
            if any(p in {"__pycache__", "node_modules", ".DS_Store"} for p in path.parts):
                continue
            if path.is_symlink():
                raise ValueError(f"交付材料不允许链接：{path.relative_to(ROOT)}")
            if path.is_file() and path.suffix in suffixes:
                if tree == "tests" and path.parent != ROOT / "tests" and "fixtures" != path.relative_to(ROOT / "tests").parts[0]:
                    # Test runs may create disposable JSON/workbooks below tests/.
                    continue
                if tree == "tests" and path.stem in EXCLUDED_MODULES:
                    continue
                names.add(path.relative_to(ROOT).as_posix())
    for name in sorted(names):
        safe_name(name)
        path = ROOT / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE:
            raise ValueError(f"文件缺失、过大或含链接：{name}")
    if sum((ROOT / n).stat().st_size for n in names) > MAX_TOTAL:
        raise ValueError("材料总大小超限。")
    return sorted(names)


def export(output):
    output = Path(output).expanduser().absolute()
    if output.exists():
        raise ValueError("目标已存在；请指定新文件名。")
    # Uncommitted documentation/fixture edits are allowed and separately hashed.
    authorization = reviewed_shared_overrides()
    overrides = authorization["files"]
    shared_dirty = git("status", "--porcelain", "--", "server.py", "backend", "web")
    unexpected_dirty = [line for line in shared_dirty.splitlines() if line[3:] not in overrides]
    if unexpected_dirty:
        raise ValueError("共享生产代码存在未授权未提交改动，无法冻结：" + "\n".join(unexpected_dirty))
    changed = git("diff", "--name-only", SOURCE_COMMIT, "--", "server.py", "backend", "web")
    unexpected_changed = [name for name in changed.splitlines() if name not in overrides]
    if unexpected_changed:
        raise ValueError("共享源码偏离已定Mac基线，须先更新规范和黄金材料：" + "\n".join(unexpected_changed))
    names = selected_files()
    members = {name: (ROOT / name).read_bytes() for name in names}
    historical = historical_reference_source(require_git=True)
    members[HISTORICAL_WEB_ARTIFACT] = historical
    visual_relation = historical_visual_relation(members, historical)
    members["README.md"] = (
        "# Windows 全新实现起步材料\n\n"
        "先读 docs/Windows实现规格书.md，再读 docs/Windows交付材料清单.md。\n"
        "这是规范、共享源码、合成数据和视觉基线包；Windows 原生壳与安装器由 Windows 端新建。\n"
        "不包含旧 Windows 实现、用户数据、运行时二进制或已构建安装包。\n"
        "校验：python scripts/verify_windows_handoff.py .\n"
        "验收入口：python scripts/run_windows_acceptance.py --help\n"
        "Windows 文档高于旧代码与旧测试。无旧版本兼容、旧数据迁移、覆盖升级或降级计划。\n"
    ).encode("utf-8")
    if sum(map(len, members.values())) > MAX_TOTAL:
        raise ValueError("加入历史参考源后的材料总大小超限。")
    missing = REQUIRED - set(members)
    if missing:
        raise ValueError(f"材料不完整：{sorted(missing)}")
    files = {n: {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()} for n, b in sorted(members.items())}
    shared_files = {n: meta for n, meta in files.items() if n == "server.py" or n.startswith(("backend/", "web/"))}
    shared_digest = hashlib.sha256(json.dumps(shared_files, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    manifest = {
        "schemaVersion": 1, "scope": "fresh-windows-only", "sourceCommit": SOURCE_COMMIT,
        "materialWorkspaceCommit": git("rev-parse", "HEAD"),
        "authorizedSharedOverrideRecord": AUTHORIZATION_FILE,
        "authorizedSharedOverrides": authorization,
        "visualSourceRelation": visual_relation,
        "upstreamMainCommit": UPSTREAM_COMMIT, "sharedTreeSha256": shared_digest,
        "sourceVersion": json.loads(members["版本.json"])["version"], "targetWindowsVersion": "0.2.26",
        "documentationAndFixtureState": "exact bytes listed below; may include reviewed local additions",
        "sharedDifferencesFromMain": git("diff", "--name-only", UPSTREAM_COMMIT, SOURCE_COMMIT, "--", "server.py", "backend", "web").splitlines(),
        "excluded": ["desktop/windows (new implementation required)", "desktop/macos", "user business data", "runtime binaries", "old-version upgrade/compatibility plans"],
        "excludedPlatformTestModules": EXCLUDED_MODULES,
        "files": files,
    }
    members[MANIFEST] = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    created_identity = None
    try:
        with output.open("xb") as stream, zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            metadata = os.fstat(stream.fileno())
            created_identity = (metadata.st_dev, metadata.st_ino)
            for name, data in sorted(members.items()):
                info = zipfile.ZipInfo(name, date_time=(2026, 12, 2, 0, 0, 0))
                info.external_attr = 0o100644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data)
        return verify(output)
    except BaseException:
        # Remove only this newly created incomplete archive, never a prior file.
        if created_identity is not None and output.exists():
            metadata = output.stat()
            if (metadata.st_dev, metadata.st_ino) == created_identity:
                output.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="新 ZIP 路径；不覆盖现有文件")
    args = parser.parse_args()
    try:
        result = export(args.output)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"生成失败：{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
