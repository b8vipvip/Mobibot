"""Validate the APKs produced by the Android build, independently of artifact names."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any

APP_ID = "com.mobibot.android"
EXPECTED_ABIS = {
    "developmentDebug": {"arm64-v8a", "x86_64"},
    "productionRelease": {"arm64-v8a"},
}


def parse_badging(text: str) -> dict[str, str]:
    package = next((line for line in text.splitlines() if line.startswith("package: ")), "")
    fields = dict(re.findall(r"([A-Za-z]+)='([^']*)'", package))
    keys = ("name", "versionCode", "versionName")
    if not all(fields.get(key) for key in keys):
        raise ValueError("APK 未提供完整的包名和版本信息")
    return {key: fields[key] for key in keys}


def verify_metadata(
    directory: Path, variant: str, badging: dict[str, str]
) -> tuple[Path, set[str]]:
    apks = list(directory.glob("*.apk"))
    if len(apks) != 1:
        raise ValueError(f"{variant} 必须构建且仅构建一个 APK")
    apk = apks[0]
    data = json.loads((directory / "output-metadata.json").read_text(encoding="utf-8"))
    elements = data.get("elements", [])
    if (
        data.get("applicationId") != APP_ID
        or data.get("variantName") != variant
        or len(elements) != 1
        or elements[0].get("outputFile") != apk.name
    ):
        raise ValueError(f"{variant} 的 AGP 产物元数据不匹配")
    entry = elements[0]
    if (
        badging["name"] != APP_ID
        or badging["versionCode"] != str(entry.get("versionCode"))
        or badging["versionName"] != entry.get("versionName")
        or not badging["versionCode"].isdigit()
        or int(badging["versionCode"]) <= 0
    ):
        raise ValueError(f"{variant} 实际 APK 包名或版本与构建元数据不符")
    with zipfile.ZipFile(apk) as archive:
        abis = {
            parts[1]
            for item in archive.infolist()
            if len(parts := item.filename.split("/")) == 3
            and parts[0] == "lib"
            and parts[2].endswith(".so")
            and item.file_size > 0
        }
    if abis != EXPECTED_ABIS[variant]:
        raise ValueError(f"{variant} 实际 ABI 不符合预期：{sorted(abis)}")
    return apk, abis


def inspect_variant(directory: Path, variant: str, sdk_tools: Path) -> dict[str, Any]:
    apks = list(directory.glob("*.apk"))
    if len(apks) != 1:
        raise ValueError(f"{variant} 必须构建且仅构建一个 APK")
    output = subprocess.run(
        [str(sdk_tools / "aapt"), "dump", "badging", str(apks[0])],
        check=True,
        capture_output=True,
        text=True,
    )
    badging = parse_badging(output.stdout)
    apk, abis = verify_metadata(directory, variant, badging)
    signature = subprocess.run(
        [str(sdk_tools / "apksigner"), "verify", str(apk)],
        check=False,
        capture_output=True,
        text=True,
    )
    if variant == "developmentDebug" and signature.returncode != 0:
        raise ValueError("开发版 APK 签名验证未通过")
    digest = hashlib.sha256()
    with apk.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "variant": variant,
        "file": apk.name,
        "sha256": digest.hexdigest(),
        "size_bytes": apk.stat().st_size,
        "application_id": badging["name"],
        "version_code": int(badging["versionCode"]),
        "version_name": badging["versionName"],
        "abis": sorted(abis),
        "apk_signature_verified": signature.returncode == 0,
    }


def build_report(
    development: Path, production: Path, sdk_tools: Path, commit: str
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("构建提交 SHA 无效")
    dev = inspect_variant(development, "developmentDebug", sdk_tools)
    prod = inspect_variant(production, "productionRelease", sdk_tools)
    if (dev["version_code"], dev["version_name"]) != (prod["version_code"], prod["version_name"]):
        raise ValueError("开发版和生产版 APK 版本不一致")
    return {
        "commit": commit,
        "apks": [dev, prod],
        "note": (
            "签名验证不代表正式发布证书身份、升级兼容或真机验收。"
            "生产 APK 签名未验证时不得作为正式安装包发布。"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-dir", type=Path, required=True)
    parser.add_argument("--production-dir", type=Path, required=True)
    parser.add_argument("--sdk-tools", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.development_dir, args.production_dir, args.sdk_tools, args.commit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
