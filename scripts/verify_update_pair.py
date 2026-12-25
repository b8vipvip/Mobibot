#!/usr/bin/env python3
"""只读核对 Mobibot 升级与回滚所需的两套已验证分发产物，不执行安装。"""

from __future__ import annotations

import argparse
import json
import re
import stat
from pathlib import Path
from typing import Any

from verify_downloaded_artifacts import load_report, verify_downloaded

_ANDROID_ABIS = {"arm64-v8a", "armeabi-v7a", "x86", "x86_64"}


def stable_windows_version(value: str) -> tuple[int, ...]:
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", value
    ):
        raise ValueError("Windows 正式升级只接受三段稳定数字版本")
    parts = tuple(int(part) for part in value.split("."))
    if any(part > 65535 for part in parts):
        raise ValueError("Windows 版本段超出范围")
    return parts


def production_abis(report: dict[str, Any]) -> set[str]:
    record = next(row for row in report["apks"] if row["variant"] == "productionRelease")
    abis = record.get("abis")
    if (
        not isinstance(abis, list) or not abis
        or any(not isinstance(abi, str) or abi not in _ANDROID_ABIS for abi in abis)
        or len(set(abis)) != len(abis)
    ):
        raise ValueError("Android 生产 ABI 证据缺失或无效")
    return set(abis)


def _pair_identity(
    old_paths: list[Path], new_paths: list[Path],
) -> dict[Path, tuple[int, int, int, int, int, int]]:
    if {p.resolve() for p in old_paths} & {p.resolve() for p in new_paths}:
        raise ValueError("升级与回滚必须保留不同的实际产物文件")
    for previous in old_paths:
        for candidate in new_paths:
            try:
                same = previous.samefile(candidate)
            except OSError as error:
                raise ValueError("升级或回滚实际产物缺失或无法核验") from error
            if same:
                raise ValueError("升级与回滚必须保留不同的实际产物文件（禁止硬链接别名）")
    result = {}
    for path in old_paths + new_paths:
        try:
            info = path.lstat()
        except OSError as error:
            raise ValueError("升级或回滚实际产物缺失或无法核验") from error
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("升级或回滚实际产物不是普通文件")
        result[path] = (
            info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns,
        )
    return result


def verify_update_pair(
    kind: str, old_report: dict[str, Any], new_report: dict[str, Any],
    old_commit: str, new_commit: str, old_paths: list[Path], new_paths: list[Path],
    *, old_version: str, new_version: str,
    old_version_code: int | None = None, new_version_code: int | None = None,
    windows_portable_signer: str | None = None, windows_installer_signer: str | None = None,
    android_production_signers: list[str] | None = None,
) -> dict[str, Any]:
    """Require trusted CI reports and actual selected bytes for both upgrade and rollback."""
    if old_commit == new_commit:
        raise ValueError("升级及回滚提交必须不同")
    pair_before = _pair_identity(old_paths, new_paths)
    if kind == "windows":
        if old_version_code is not None or new_version_code is not None:
            raise ValueError("Windows 升级不使用 Android 版本号")
        if stable_windows_version(new_version) <= stable_windows_version(old_version):
            raise ValueError("Windows 新版本必须严格高于回滚版本")
    elif kind == "android":
        if (
            type(old_version_code) is not int or type(new_version_code) is not int
            or not 1 <= old_version_code < new_version_code <= 2_100_000_000
        ):
            raise ValueError("Android 新版本号必须严格高于回滚版本号")
    else:
        raise ValueError("未知升级类型")

    signer_options = {
        "expected_windows_portable_signer": windows_portable_signer,
        "expected_windows_installer_signer": windows_installer_signer,
        "expected_android_production_signers": android_production_signers,
    }
    previous = verify_downloaded(
        old_report, kind, old_commit, old_paths,
        require_ci_evidence=True, require_release_signing_evidence=True,
        expected_windows_version=old_version if kind == "windows" else None,
        expected_version_code=old_version_code,
        expected_version_name=old_version if kind == "android" else None,
        **signer_options,
    )
    candidate = verify_downloaded(
        new_report, kind, new_commit, new_paths,
        require_ci_evidence=True, require_release_signing_evidence=True,
        expected_windows_version=new_version if kind == "windows" else None,
        expected_version_code=new_version_code,
        expected_version_name=new_version if kind == "android" else None,
        **signer_options,
    )
    if _pair_identity(old_paths, new_paths) != pair_before:
        raise ValueError("升级或回滚实际产物在配对核验期间发生变化")
    abi_note: list[str] | None = None
    if kind == "android":
        old_abis = production_abis(old_report)
        new_abis = production_abis(new_report)
        if not old_abis.issubset(new_abis):
            raise ValueError("Android 新生产包不再覆盖回滚包的全部 ABI")
        abi_note = sorted(old_abis)

    return {
        "kind": kind,
        "artifact_pair_verified_against_supplied_reports": True,
        "rollback_files_verified_present": True,
        "execution_authorized": False,
        "installation_performed": False,
        "rollback_performed": False,
        "rollback": {
            "version": old_version, "version_code": old_version_code, "verification": previous
        },
        "candidate": {
            "version": new_version, "version_code": new_version_code, "verification": candidate
        },
        "android_previous_abis_preserved": abi_note,
        "remaining_checks": [
            "确认报告来源和SHA已由发布者独立核验；在目标系统重新验证实际包签名与预期证书。",
            "验证目标主机/设备当前安装身份、用户数据备份和升级兼容性，停止所有正在执行的任务。",
            "实际升级与回滚需分别核验，Android 降级限制及数据迁移不可假定可逆。",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=("windows", "android"), required=True)
    for prefix in ("old", "new"):
        parser.add_argument(f"--{prefix}-report", type=Path, required=True)
        parser.add_argument(f"--{prefix}-commit", required=True)
        parser.add_argument(f"--{prefix}-version", required=True)
        parser.add_argument(f"--{prefix}-version-code", type=int)
        parser.add_argument(f"--{prefix}-artifact", action="append", type=Path, required=True)
    parser.add_argument("--windows-portable-signer")
    parser.add_argument("--windows-installer-signer")
    parser.add_argument("--android-production-signer", action="append")
    args = parser.parse_args()
    result = verify_update_pair(
        args.kind, load_report(args.old_report), load_report(args.new_report),
        args.old_commit, args.new_commit, args.old_artifact, args.new_artifact,
        old_version=args.old_version, new_version=args.new_version,
        old_version_code=args.old_version_code, new_version_code=args.new_version_code,
        windows_portable_signer=args.windows_portable_signer,
        windows_installer_signer=args.windows_installer_signer,
        android_production_signers=args.android_production_signer,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
