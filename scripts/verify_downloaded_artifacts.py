#!/usr/bin/env python3
"""Verify explicitly selected distribution files against a trusted CI artifact report."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

MAX_REPORT_BYTES = 1024 * 1024


def load_report(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        content = stream.read(MAX_REPORT_BYTES + 1)
    if len(content) > MAX_REPORT_BYTES:
        raise ValueError("构建报告超过大小限制")
    report = json.loads(content.decode("utf-8"))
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
    selected: dict[str, Path],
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


def verify_downloaded(
    report: dict[str, Any], kind: str, expected_commit: str, paths: list[Path],
    *,
    require_ci_evidence: bool = False,
    expected_version_code: int | None = None,
    expected_version_name: str | None = None,
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
        raise ValueError("必须提供完整的预期主线提交 SHA")
    if report.get("commit") != expected_commit:
        raise ValueError("构建报告提交与预期提交不一致")
    expected = expected_artifacts(report, kind)
    selected = {path.name: path for path in paths}
    if len(selected) != len(paths) or set(selected) != set(expected):
        raise ValueError("实际选中的文件缺失、重复或不属于报告")

    verified = []
    for name, record in sorted(expected.items()):
        path = selected[name]
        expected_size = record["size_bytes"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size != expected_size:
            raise ValueError(f"{name} 文件类型或实际大小不匹配")
        digest = hashlib.sha256()
        actual_size = 0
        with path.open("rb") as stream:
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
            report, kind, expected_commit, selected, expected_version_code, expected_version_name,
        )
    elif expected_version_code is not None or expected_version_name is not None:
        raise ValueError("必须启用 CI 证据校验才可指定预期版本")
    return {
        "kind": kind,
        "commit": expected_commit,
        "integrity_against_supplied_report": "verified",
        "files": verified,
        "ci_evidence_against_supplied_report": evidence,
        "note": (
            "仅证明选中文件与所提供报告一致；须另行验证报告来源和归档摘要，"
            "实际签名证书身份、升级兼容性与真机验收仍需独立确认。"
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
    args = parser.parse_args()
    result = verify_downloaded(
        load_report(args.report), args.kind, args.expected_commit, args.artifact,
        require_ci_evidence=args.require_ci_evidence,
        expected_version_code=args.expected_version_code,
        expected_version_name=args.expected_version_name,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
