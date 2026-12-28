"""Verify that Android and Windows distribution reports form one release candidate."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


def _read_report(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{label} 报告无法读取或不是有效 JSON") from error
    if not isinstance(value, dict):
        raise ValueError(f"{label} 报告根节点必须是对象")
    return value


def _valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def verify_release_pair(
    android_report: dict[str, Any],
    windows_report: dict[str, Any],
    expected_commit: str,
    expected_version: str,
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
        raise ValueError("预期 Git 提交 SHA 无效")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", expected_version):
        raise ValueError("预期发布版本无效")

    if android_report.get("commit") != expected_commit:
        raise ValueError("Android 报告提交与本次发布提交不一致")
    if windows_report.get("commit") != expected_commit:
        raise ValueError("Windows 报告提交与本次发布提交不一致")
    if windows_report.get("component") != "mobibot-desktop":\n        raise ValueError("Windows 报告组件身份无效")\n    if windows_report.get("version") != expected_version:
        raise ValueError("Windows 报告版本与本次发布版本不一致")
    if android_report.get("expected_version_verified") is not True:
        raise ValueError("Android 报告未验证显式预期版本")
    if android_report.get("expected_production_signer_verified") is not True:
        raise ValueError("Android 报告未验证预期生产签名证书")

    android_variants = android_report.get("apks")
    if not isinstance(android_variants, list):
        raise ValueError("Android 报告缺少 APK 变体清单")
    production = [
        row for row in android_variants
        if isinstance(row, dict) and row.get("variant") == "productionRelease"
    ]
    if len(production) != 1:
        raise ValueError("Android 报告必须且仅包含一个 productionRelease APK")
    apk = production[0]
    if (
        apk.get("application_id") != "com.mobibot.android"
        or apk.get("version_name") != expected_version
        or type(apk.get("version_code")) is not int
        or apk["version_code"] <= 0
        or apk.get("apk_signature_verified") is not True
        or not isinstance(apk.get("signer_certificate_sha256"), list)
        or not apk["signer_certificate_sha256"]
        or any(not _valid_sha256(item) for item in apk["signer_certificate_sha256"])
        or not _valid_sha256(apk.get("sha256"))
        or type(apk.get("size_bytes")) is not int
        or apk["size_bytes"] <= 0
    ):
        raise ValueError("Android productionRelease APK 版本、签名或文件摘要无效")

    if windows_report.get("expected_release_signers_verified") is not True:
        raise ValueError("Windows 报告未验证预期 Authenticode 证书")
    if windows_report.get("gui_smoke_verified") is not True:
        raise ValueError("Windows 报告未完成构建、便携和安装 GUI 冒烟证据")
    statuses = windows_report.get("authenticode_status")
    signers = windows_report.get("signer_certificate_sha256")
    if not isinstance(statuses, dict) or not isinstance(signers, dict):
        raise ValueError("Windows 报告缺少 Authenticode 状态或证书身份")
    if (
        statuses.get("portable_executable") != "Valid"
        or statuses.get("installer") != "Valid"
        or not _valid_sha256(signers.get("portable_executable"))
        or not _valid_sha256(signers.get("installer"))
    ):
        raise ValueError("Windows 便携程序或安装程序签名状态/证书指纹无效")

    artifacts = {}
    for label in ("portable", "installer"):
        row = windows_report.get(label)
        if (
            not isinstance(row, dict)
            or not _valid_sha256(row.get("sha256"))
            or type(row.get("size_bytes")) is not int
            or row["size_bytes"] <= 0
        ):
            raise ValueError(f"Windows {label} 产物摘要无效")
        artifacts[label] = {"sha256": row["sha256"], "size_bytes": row["size_bytes"]}

    return {
        "schema_version": 1,
        "release_candidate": True,
        "commit": expected_commit,
        "version": expected_version,
        "android": {
            "application_id": apk.get("application_id"),
            "version_code": apk["version_code"],
            "production_apk": {
                "sha256": apk["sha256"],
                "size_bytes": apk["size_bytes"],
                "signer_certificate_sha256": sorted(apk["signer_certificate_sha256"]),
            },
        },
        "windows": {
            "portable": artifacts["portable"],
            "installer": artifacts["installer"],
            "authenticode_status": statuses,
            "signer_certificate_sha256": signers,
            "gui_smoke_verified": True,
        },
        "note": (
            "该清单证明两个平台报告来自同一提交和版本，并通过报告级签名/产物检查；"
            "不替代真实发布证书配置、真机兼容性、安装升级、数据迁移和回滚验收。"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--android-report", type=Path, required=True)
    parser.add_argument("--windows-report", type=Path, required=True)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = verify_release_pair(
        _read_report(args.android_report, "Android"),
        _read_report(args.windows_report, "Windows"),
        args.expected_commit,
        args.expected_version,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
