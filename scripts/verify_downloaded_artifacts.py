#!/usr/bin/env python3
"""Verify explicitly selected distribution files against a trusted CI artifact report."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import zipfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Iterator

MAX_REPORT_BYTES = 1024 * 1024
MAX_LICENSE_INVENTORY_BYTES = 16 * 1024 * 1024


def _unique_report_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("构建报告包含重复字段")
        result[key] = value
    return result


def _reject_nonfinite(value: str) -> None:
    raise ValueError(f"构建报告包含非有限值：{value}")


def _file_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_size,
        info.st_mtime_ns, info.st_ctime_ns,
    )


@contextmanager
def _verified_file(path: Path, expected_size: int | None = None) -> Iterator[BinaryIO]:
    """Keep evidence reads on the hashed descriptor and reject observable replacement."""
    def open_nonblocking(name: str, flags: int) -> int:
        return os.open(name, flags | getattr(os, "O_NONBLOCK", 0) |
                       getattr(os, "O_NOFOLLOW", 0))

    try:
        initial_path = path.lstat()
        if (not stat.S_ISREG(initial_path.st_mode)
                or expected_size is not None and initial_path.st_size != expected_size):
            raise ValueError(f"{path.name} 文件类型或实际大小不匹配")
        with open(path, "rb", opener=open_nonblocking) as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_size != initial_path.st_size
                    or os.name != "nt" and _file_identity(before) != _file_identity(initial_path)):
                raise ValueError(f"{path.name} 文件身份在打开时发生变化")
            yield stream
            if (_file_identity(os.fstat(stream.fileno())) != _file_identity(before)
                    or _file_identity(path.lstat()) != _file_identity(initial_path)):
                raise ValueError(f"{path.name} 文件在核验期间发生变化")
    except OSError as error:
        raise ValueError(f"{path.name} 文件无法安全读取或已经变化") from error


def load_report(path: Path, *, max_bytes: int = MAX_REPORT_BYTES) -> dict[str, Any]:
    with _verified_file(path) as stream:
        content = stream.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise ValueError("构建报告超过大小限制")
    try:
        report = json.loads(
            content.decode("utf-8"), object_pairs_hook=_unique_report_object,
            parse_constant=_reject_nonfinite,
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("构建报告 JSON 格式无效") from error
    if not isinstance(report, dict):
        raise ValueError("构建报告格式无效")
    return report


def expected_artifacts(report: dict[str, Any], kind: str) -> dict[str, dict[str, Any]]:
    if kind == "windows":
        if report.get("component") != "mobibot-desktop":
            raise ValueError("不是 Windows 桌面端构建报告")
        records = [report.get("portable"), report.get("installer")]
    elif kind == "android":
        records = report.get("apks")
        if not isinstance(records, list) or len(records) != 2:
            raise ValueError("Android 报告必须包含开发与生产两个 APK")
        if any(
            not isinstance(record, dict) or not isinstance(record.get("variant"), str)
            for record in records
        ) or {record["variant"] for record in records} != {"developmentDebug", "productionRelease"}:
            raise ValueError("Android 报告 APK 变体不匹配")
    else:
        raise ValueError("未知分发类型")

    expected: dict[str, dict[str, Any]] = {}
    names_casefolded: set[str] = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("分发文件记录缺失或格式无效")
        name = record.get("file")
        size = record.get("size_bytes")
        sha = record.get("sha256")
        if (
            not isinstance(name, str)
            or not name
            or name in {".", ".."}
            or any(char in name for char in ("/", "\\", ":", "\x00"))
            or name.casefold() in names_casefolded
            or type(size) is not int
            or size <= 0
            or not isinstance(sha, str)
            or not re.fullmatch(r"[0-9a-f]{64}", sha)
        ):
            raise ValueError("分发文件名、大小或 SHA-256 无效或重复")
        names_casefolded.add(name.casefold())
        expected[name] = {"file": name, "size_bytes": size, "sha256": sha}
    return expected


def verify_ci_evidence(
    report: dict[str, Any],
    kind: str,
    commit: str,
    selected: dict[str, Path | BinaryIO],
    expected_version_code: int | None,
    expected_version_name: str | None,
) -> str:
    """Optional stricter receipt verification; not signature or real-device verification."""
    if kind == "android":
        if (
            type(expected_version_code) is not int
            or not 1 <= expected_version_code <= 2_100_000_000
            or not isinstance(expected_version_name, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", expected_version_name)
        ):
            raise ValueError("Android CI 证据需明确提供有效预期版本号和名称")
        if report.get("expected_version_verified") is not True or any(
            record.get("application_id") != "com.mobibot.android"
            or type(record.get("version_code")) is not int
            or record.get("version_code") != expected_version_code
            or record.get("version_name") != expected_version_name
            for record in report["apks"]
        ):
            raise ValueError("Android CI 实际 APK 版本证据与预期不一致")
        return "android_expected_version_verified_against_report"

    if expected_version_code is not None or expected_version_name is not None:
        raise ValueError("Windows CI 证据不使用 Android 版本参数")
    receipts = report.get("gui_smoke_evidence")
    if report.get("gui_smoke_verified") is not True or not isinstance(receipts, list):
        raise ValueError("Windows 构建报告缺少三阶段 GUI 启动回执")
    by_stage: dict[str, dict[str, Any]] = {}
    for receipt in receipts:
        if not isinstance(receipt, dict):
            raise ValueError("Windows GUI 回执格式无效")
        stage = receipt.get("stage")
        if (
            stage not in ("built", "portable", "installed")
            or stage in by_stage
            or receipt.get("commit") != commit
            or type(receipt.get("exit_code")) is not int
            or receipt.get("exit_code") != 0
            or receipt.get("application_receipt_verified") is not True
            or type(receipt.get("executable_size")) is not int
            or receipt["executable_size"] <= 0
            or not isinstance(receipt.get("executable_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", receipt["executable_sha256"])
        ):
            raise ValueError("Windows GUI 回执身份或状态无效")
        by_stage[stage] = receipt
    if set(by_stage) != {"built", "portable", "installed"}:
        raise ValueError("Windows GUI 回执阶段不完整")
    portable = selected[report["portable"]["file"]]
    with zipfile.ZipFile(portable) as archive:
        entries = [
            i for i in archive.infolist()
            if i.filename.casefold() == "mobibot/mobibot.exe"
        ]
        if len(entries) != 1 or entries[0].filename != "Mobibot/Mobibot.exe":
            raise ValueError("Windows 便携程序缺失或重复")
        entry = entries[0]
        if entry.is_dir() or any(
            item["executable_size"] != entry.file_size for item in receipts
        ):
            raise ValueError("Windows GUI 回执与便携程序大小不一致")
        digest = hashlib.sha256()
        with archive.open(entry) as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    if any(item["executable_sha256"] != digest.hexdigest() for item in receipts):
        raise ValueError("Windows GUI 回执与实际便携程序 SHA-256 不一致")
    return "windows_gui_receipts_bound_to_downloaded_executable"


def verify_license_inventory_identity(
    report: dict[str, Any], kind: str, expected_commit: str,
    inventory: dict[str, Any],
) -> str:
    """Match the supplied evidence report's scope and artifact identity, not license compliance."""
    components = {
        "windows": "mobibot-desktop-windows-license-inventory",
        "android": "mobibot-android-embedded-python-license-inventory",
    }
    if inventory.get("component") != components[kind] or inventory.get("commit") != expected_commit:
        raise ValueError("许可证材料盘点报告的构建身份或平台不一致")

    def same_file(actual: Any, expected: dict[str, Any]) -> bool:
        return (
            isinstance(actual, dict)
            and type(actual.get("size_bytes")) is int
            and actual.get("file") == expected["file"]
            and actual["size_bytes"] == expected["size_bytes"]
            and actual.get("sha256") == expected["sha256"]
        )

    if kind == "windows":
        if not same_file(inventory.get("portable"), report["portable"]):
            raise ValueError("许可证材料盘点报告与已核验便携 ZIP 不一致")
    else:
        rows = inventory.get("apks")
        if not isinstance(rows, list) or len(rows) != 2 or any(
            not isinstance(row, dict) or not isinstance(row.get("variant"), str)
            for row in rows
        ):
            raise ValueError("许可证材料盘点报告缺少两个 APK 构建变体")
        by_variant = {row["variant"]: row for row in rows}
        if set(by_variant) != {"developmentDebug", "productionRelease"} or any(
            not same_file(by_variant.get(row["variant"]), row) for row in report["apks"]
        ):
            raise ValueError("许可证材料盘点报告与已核验 APK 变体或文件不一致")
    return "identity_matched_to_verified_distribution"


def verify_windows_version(
    report: dict[str, Any], commit: str, portable: Path | BinaryIO, expected_version: str,
) -> None:
    if (
        not isinstance(expected_version, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", expected_version)
        or report.get("version") != expected_version
    ):
        raise ValueError("Windows 构建报告版本与预期不一致")
    with zipfile.ZipFile(portable) as archive:
        entries = [
            i for i in archive.infolist() if i.filename.casefold() == "mobibot/build_info.txt"
        ]
        if (
            len(entries) != 1 or entries[0].filename != "Mobibot/BUILD_INFO.txt"
            or entries[0].is_dir() or not 0 < entries[0].file_size <= 16 * 1024
        ):
            raise ValueError("Windows 便携构建信息缺失、重复或过大")
        lines = archive.read(entries[0]).decode("utf-8-sig").splitlines()
        if (
            [line for line in lines if line.startswith("版本：")] != [f"版本：{expected_version}"]
            or [line for line in lines if line.startswith("构建提交：")] != [f"构建提交：{commit}"]
        ):
            raise ValueError("Windows 便携包内实际版本或构建提交不一致")


def _expected_fingerprint(value: str | None) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
        raise ValueError("必须明确提供有效的预期发布证书 SHA-256")
    return value.lower()


def verify_reported_release_signers(
    report: dict[str, Any], kind: str, *,
    windows_portable_signer: str | None,
    windows_installer_signer: str | None,
    android_production_signers: list[str] | None,
) -> str:
    """Match caller-pinned certificate identities against trusted CI evidence, not OS signatures."""
    if kind == "windows":
        if android_production_signers is not None:
            raise ValueError("Windows 发布证据不能使用 Android 证书参数")
        portable = _expected_fingerprint(windows_portable_signer)
        installer = _expected_fingerprint(windows_installer_signer)
        if (
            report.get("expected_release_signers_verified") is not True
            or report.get("authenticode_status") != {
                "portable_executable": "Valid", "installer": "Valid"
            }
            or report.get("signer_certificate_sha256") != {
                "portable_executable": portable, "installer": installer
            }
        ):
            raise ValueError("Windows CI 发布证书身份或签名证据与预期不一致")
        return "windows_reported_release_signers_match"
    if windows_portable_signer is not None or windows_installer_signer is not None:
        raise ValueError("Android 发布证据不能使用 Windows 证书参数")
    if not android_production_signers:
        raise ValueError("必须明确提供 Android 生产签名证书 SHA-256")
    expected = [_expected_fingerprint(value) for value in android_production_signers]
    if len(set(expected)) != len(expected):
        raise ValueError("预期 Android 生产签名证书重复")
    production = next(row for row in report["apks"] if row["variant"] == "productionRelease")
    actual = production.get("signer_certificate_sha256")
    if (
        report.get("expected_production_signer_verified") is not True
        or production.get("apk_signature_verified") is not True
        or not isinstance(actual, list)
        or not all(isinstance(value, str) for value in actual)
        or sorted(actual) != sorted(expected)
    ):
        raise ValueError("Android CI 生产签名证书身份或签名证据与预期不一致")
    return "android_reported_release_signers_match"


def verify_downloaded(
    report: dict[str, Any], kind: str, expected_commit: str, paths: list[Path],
    *,
    require_ci_evidence: bool = False,
    expected_version_code: int | None = None,
    expected_version_name: str | None = None,
    license_inventory: dict[str, Any] | None = None,
    expected_windows_version: str | None = None,
    require_release_signing_evidence: bool = False,
    expected_windows_portable_signer: str | None = None,
    expected_windows_installer_signer: str | None = None,
    expected_android_production_signers: list[str] | None = None,
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
        raise ValueError("必须提供完整的预期主线提交 SHA")
    if report.get("commit") != expected_commit:
        raise ValueError("构建报告提交与预期提交不一致")
    expected = expected_artifacts(report, kind)
    selected = {path.name: path for path in paths}
    if len(selected) != len(paths) or set(selected) != set(expected):
        raise ValueError("实际选中的文件缺失、重复或不属于报告")

    with ExitStack() as stack:
        opened = {
            name: stack.enter_context(_verified_file(selected[name], record["size_bytes"]))
            for name, record in expected.items()
        }
        verified = []
        for name, record in sorted(expected.items()):
            stream = opened[name]
            expected_size = record["size_bytes"]
            digest = hashlib.sha256()
            actual_size = 0
            while True:
                chunk = stream.read(min(1024 * 1024, expected_size - actual_size + 1))
                if not chunk:
                    break
                actual_size += len(chunk)
                if actual_size > expected_size:
                    raise ValueError(f"{name} 文件实际大小不匹配")
                digest.update(chunk)
            if actual_size != expected_size or digest.hexdigest() != record["sha256"]:
                raise ValueError(f"{name} SHA-256 或实际大小校验失败")
            verified.append(record)

        evidence = "not_requested"
        if require_ci_evidence:
            evidence = verify_ci_evidence(
                report, kind, expected_commit, opened, expected_version_code, expected_version_name,
            )
        elif expected_version_code is not None or expected_version_name is not None:
            raise ValueError("必须启用 CI 证据校验才可指定预期版本")
        windows_version_evidence = "not_requested"
        if expected_windows_version is not None:
            if kind != "windows" or not require_ci_evidence:
                raise ValueError("预期 Windows 版本仅在 Windows CI 证据校验下使用")
            verify_windows_version(
                report, expected_commit, opened[report["portable"]["file"]],
                expected_windows_version,
            )
            windows_version_evidence = "windows_expected_version_and_build_commit_verified"
        signing_evidence = "not_requested"
        if require_release_signing_evidence:
            if not require_ci_evidence or (kind == "windows" and expected_windows_version is None):
                raise ValueError("发布签名证据必须同时启用 CI 证据和明确的预期版本")
            signing_evidence = verify_reported_release_signers(
                report, kind, windows_portable_signer=expected_windows_portable_signer,
                windows_installer_signer=expected_windows_installer_signer,
                android_production_signers=expected_android_production_signers,
            )
        elif any(value is not None for value in (
            expected_windows_portable_signer, expected_windows_installer_signer,
            expected_android_production_signers,
        )):
            raise ValueError("必须启用发布签名证据校验才可指定证书")
        inventory_evidence = (
            verify_license_inventory_identity(report, kind, expected_commit, license_inventory)
            if license_inventory is not None else "not_requested"
        )
    return {
        "kind": kind,
        "commit": expected_commit,
        "integrity_against_supplied_report": "verified",
        "files": verified,
        "ci_evidence_against_supplied_report": evidence,
        "license_inventory_identity": inventory_evidence,
        "windows_version_evidence": windows_version_evidence,
        "release_signing_evidence_against_supplied_report": signing_evidence,
        "note": (
            "仅证明选中文件与所提供报告一致；须另行验证报告来源和归档摘要，"
            "许可证材料附加检查仅匹配报告身份，不重新盘点文件或确认法律合规；"
            "证书证据仅与可信报告比对，未重新运行操作系统签名验证；"
            "实际签名、升级兼容性与真机验收仍需独立确认。"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=("windows", "android"), required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--artifact", type=Path, action="append", required=True)
    parser.add_argument("--require-ci-evidence", action="store_true")
    parser.add_argument("--expected-version-code", type=int)
    parser.add_argument("--expected-version-name")
    parser.add_argument("--expected-windows-version")
    parser.add_argument("--require-release-signing-evidence", action="store_true")
    parser.add_argument("--expected-windows-portable-signer")
    parser.add_argument("--expected-windows-installer-signer")
    parser.add_argument("--expected-android-production-signer", action="append")
    parser.add_argument("--license-inventory", type=Path,
                        help="可选：对应构建的独立 Windows/Android 许可证材料盘点报告")
    args = parser.parse_args()
    result = verify_downloaded(
        load_report(args.report), args.kind, args.expected_commit, args.artifact,
        require_ci_evidence=args.require_ci_evidence,
        expected_version_code=args.expected_version_code,
        expected_version_name=args.expected_version_name,
        expected_windows_version=args.expected_windows_version,
        require_release_signing_evidence=args.require_release_signing_evidence,
        expected_windows_portable_signer=args.expected_windows_portable_signer,
        expected_windows_installer_signer=args.expected_windows_installer_signer,
        expected_android_production_signers=args.expected_android_production_signer,
        license_inventory=(
            load_report(args.license_inventory, max_bytes=MAX_LICENSE_INVENTORY_BYTES)
            if args.license_inventory is not None else None
        ),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
