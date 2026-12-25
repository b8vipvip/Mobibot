#!/usr/bin/env python3
"""只读核对明确选中的 Windows 安装目录是否匹配可信回滚分发包。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import zipfile
from pathlib import Path
from typing import Any, BinaryIO

from verify_downloaded_artifacts import load_report, verify_downloaded
from windows_artifact_report import REQUIRED_PORTABLE_FILES, check_portable_layout

CHUNK = 1024 * 1024


def regular_path(path: Path, *, is_directory: bool) -> None:
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    valid = stat.S_ISDIR(info.st_mode) if is_directory else stat.S_ISREG(info.st_mode)
    if not valid or path.is_symlink() or reparse or path.resolve(strict=True) != path.absolute():
        raise ValueError(f"安装路径不是直接普通文件或目录：{path}")


def hash_exact(stream: BinaryIO, expected_size: int) -> str:
    size = 0
    digest = hashlib.sha256()
    while True:
        data = stream.read(min(CHUNK, expected_size - size + 1))
        if not data:
            break
        size += len(data)
        if size > expected_size:
            raise ValueError("安装文件超出预期大小")
        digest.update(data)
    if size != expected_size:
        raise ValueError("安装文件大小不一致")
    return digest.hexdigest()


def verify_installation(
    installed_root: Path, report: dict[str, Any], commit: str, version: str,
    portable: Path, installer: Path, *, portable_signer: str, installer_signer: str,
    all_distribution_files: bool = False,
) -> dict[str, Any]:
    installed_root = Path(os.path.abspath(installed_root))
    regular_path(installed_root, is_directory=True)
    trusted = verify_downloaded(
        report, "windows", commit, [portable, installer],
        require_ci_evidence=True, expected_windows_version=version,
        require_release_signing_evidence=True,
        expected_windows_portable_signer=portable_signer,
        expected_windows_installer_signer=installer_signer,
    )
    checked_count = 0
    checked_bytes = 0
    core = {}
    with zipfile.ZipFile(portable) as archive:
        check_portable_layout(archive)
        names = set(REQUIRED_PORTABLE_FILES)
        if not names.issubset({entry.filename for entry in archive.infolist() if not entry.is_dir()}):
            raise ValueError("可信回滚便携包缺少核心文件")
        for entry in archive.infolist():
            if entry.is_dir() or (not all_distribution_files and entry.filename not in names):
                continue
            parts = entry.filename.split("/")[1:]
            current = installed_root
            for part in parts[:-1]:
                current = current / part
                regular_path(current, is_directory=True)
            current = current / parts[-1]
            regular_path(current, is_directory=False)
            if current.stat().st_size != entry.file_size:
                raise ValueError(f"安装文件大小不匹配：{entry.filename}")
            with archive.open(entry, "r") as reference, current.open("rb") as actual:
                expected = hash_exact(reference, entry.file_size)
                observed = hash_exact(actual, entry.file_size)
            if expected != observed:
                raise ValueError(f"安装文件SHA-256与可信回滚包不匹配：{entry.filename}")
            checked_count += 1
            checked_bytes += entry.file_size
            if entry.filename in names:
                core[entry.filename] = {"size_bytes": entry.file_size, "sha256": observed}
    if set(core) != names:
        raise ValueError("安装目录的核心文件核验不完整")
    return {
        "kind": "windows",
        "commit": commit, "version": version,
        "supplied_rollback_artifact_verification": trusted,
        "verified_scope": "all_distribution_files" if all_distribution_files else "core_files_only",
        "installed_selected_files_match_rollback_bytes": True,
        "checked_file_count": checked_count, "checked_bytes": checked_bytes, "core_files": core,
        "installation_performed": False, "execution_authorized": False,
        "note": ("仅当前读取时相符。未扫描额外安装文件、用户数据或运行中进程；"
                 "仍需本机实际签名、用户数据备份、真实升级及回滚验收。"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed-root", required=True, type=Path)
    parser.add_argument("--rollback-report", required=True, type=Path)
    parser.add_argument("--rollback-commit", required=True)
    parser.add_argument("--rollback-version", required=True)
    parser.add_argument("--rollback-portable", required=True, type=Path)
    parser.add_argument("--rollback-installer", required=True, type=Path)
    parser.add_argument("--windows-portable-signer", required=True)
    parser.add_argument("--windows-installer-signer", required=True)
    parser.add_argument("--verify-all-distribution-files", action="store_true")
    args = parser.parse_args()
    result = verify_installation(
        args.installed_root, load_report(args.rollback_report),
        args.rollback_commit, args.rollback_version, args.rollback_portable, args.rollback_installer,
        portable_signer=args.windows_portable_signer, installer_signer=args.windows_installer_signer,
        all_distribution_files=args.verify_all_distribution_files,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
