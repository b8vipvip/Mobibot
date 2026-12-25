#!/usr/bin/env python3
"""Verify explicitly selected distribution files against a trusted CI artifact report."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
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
            or name in expected
            or type(size) is not int
            or size <= 0
            or not isinstance(sha, str)
            or not re.fullmatch(r"[0-9a-f]{64}", sha)
        ):
            raise ValueError("分发文件名、大小或 SHA-256 无效或重复")
        expected[name] = {"file": name, "size_bytes": size, "sha256": sha}
    return expected


def verify_downloaded(
    report: dict[str, Any], kind: str, expected_commit: str, paths: list[Path]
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

    return {
        "kind": kind,
        "commit": expected_commit,
        "integrity_against_supplied_report": "verified",
        "files": verified,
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
    args = parser.parse_args()
    result = verify_downloaded(
        load_report(args.report), args.kind, args.expected_commit, args.artifact
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
