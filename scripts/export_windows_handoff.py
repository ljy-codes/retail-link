"""Freeze shared sources, requirements and synthetic visual inputs for a fresh Windows build."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile

from verify_windows_handoff import MANIFEST, MAX_FILE, MAX_TOTAL, REQUIRED, safe_name, verify
from run_windows_acceptance import EXCLUDED_MODULES

ROOT = Path(__file__).resolve().parents[1]
SOURCE_COMMIT = "3f0383c7c23dd6a626755b8cf6b42aa4f74cb34e"
UPSTREAM_COMMIT = "c3a0e37588927579e01ec7afeca9f7faa75d77f4"
SINGLE = {
    "AGENTS.md", "LICENSE", "server.py", "requirements.txt", "版本.json",
    "desktop/shared_payload.py", "desktop/release.json", "desktop/licenses/Python-LICENSE.txt",
    "docs/Windows实现规格书.md", "docs/Windows重写对接说明.md", "docs/Windows交付材料清单.md",
    "docs/Windows旗舰版傻瓜实现手册.md",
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
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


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
    shared_dirty = git("status", "--porcelain", "--", "server.py", "backend", "web")
    if shared_dirty:
        raise ValueError("共享生产代码存在未提交改动，无法以源码提交冻结：" + shared_dirty)
    changed = git("diff", "--name-only", SOURCE_COMMIT, "--", "server.py", "backend", "web")
    if changed:
        raise ValueError("共享源码偏离已定Mac基线，须先更新规范和黄金材料：" + changed)
    names = selected_files()
    members = {name: (ROOT / name).read_bytes() for name in names}
    members["README.md"] = (
        "# Windows 全新实现起步材料\n\n"
        "先读 docs/Windows实现规格书.md，再读 docs/Windows交付材料清单.md。\n"
        "这是规范、共享源码、合成数据和视觉基线包；Windows 原生壳与安装器由 Windows 端新建。\n"
        "不包含旧 Windows 实现、用户数据、运行时二进制或已构建安装包。\n"
        "校验：python scripts/verify_windows_handoff.py .\n"
        "验收入口：python scripts/run_windows_acceptance.py --help\n"
        "Windows 文档高于旧代码与旧测试。无旧版本兼容、旧数据迁移、覆盖升级或降级计划。\n"
    ).encode("utf-8")
    missing = REQUIRED - set(members)
    if missing:
        raise ValueError(f"材料不完整：{sorted(missing)}")
    files = {n: {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()} for n, b in sorted(members.items())}
    shared_files = {n: meta for n, meta in files.items() if n == "server.py" or n.startswith(("backend/", "web/"))}
    shared_digest = hashlib.sha256(json.dumps(shared_files, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    manifest = {
        "schemaVersion": 1, "scope": "fresh-windows-only", "sourceCommit": SOURCE_COMMIT,
        "materialWorkspaceCommit": git("rev-parse", "HEAD"),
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
