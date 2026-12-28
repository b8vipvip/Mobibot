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


def parse_signer_fingerprints(output: str) -> list[str]:
    """Only signer certificates reported by apksigner, never source-stamp digests."""
    return sorted({
        match.lower()
        for match in re.findall(
            r"^Signer #\d+ certificate SHA-256 digest:\s*([0-9a-fA-F]{64})\s*$",
            output,
            flags=re.MULTILINE,
        )
    })


def verify_expected_signers(actual: list[str], expected: list[str]) -> bool:
    if not expected:
        return False
    normalized = {item.strip().lower() for item in expected}
    if any(not re.fullmatch(r"[0-9a-f]{64}", item) for item in normalized):
        raise ValueError("预期发布证书 SHA-256 格式无效")
    if set(actual) != normalized:
        raise ValueError("生产 APK 实际签名证书与预期发布证书不一致")
    return True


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
        [str(sdk_tools / "apksigner"), "verify", "--print-certs", str(apk)],
        check=False,
        capture_output=True,
        text=True,
    )
    if variant == "developmentDebug" and signature.returncode != 0:
        raise ValueError("开发版 APK 签名验证未通过")
    signer_fingerprints = (
        parse_signer_fingerprints(signature.stdout) if signature.returncode == 0 else []
    )
    if signature.returncode == 0 and not signer_fingerprints:
        raise ValueError(f"{variant} 签名已通过但缺少可核对的签名证书指纹")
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
        "signer_certificate_sha256": signer_fingerprints,
    }


def build_report(
    development: Path, production: Path, sdk_tools: Path, commit: str,
    expected_production_signers: list[str] | None = None,
    *,
    expected_version_code: int | None = None,
    expected_version_name: str | None = None,
    require_production_signature: bool = False,
    allow_ci_test_signer: bool = False,
) -> dict[str, Any]:
    if (expected_version_code is None) != (expected_version_name is None):
        raise ValueError("预期版本号与名称必须成对提供")
    if expected_version_code is not None and (
        type(expected_version_code) is not int
        or not 1 <= expected_version_code <= 2_100_000_000
        or expected_version_name is None
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", expected_version_name)
    ):
        raise ValueError("预期版本号或名称无效")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("构建提交 SHA 无效")
    dev = inspect_variant(development, "developmentDebug", sdk_tools)
    prod = inspect_variant(production, "productionRelease", sdk_tools)
    if (dev["version_code"], dev["version_name"]) != (prod["version_code"], prod["version_name"]):
        raise ValueError("开发版和生产版 APK 版本不一致")
    expected_version_verified = expected_version_code is not None
    if expected_version_verified and (dev["version_code"], dev["version_name"]) != (
        expected_version_code, expected_version_name
    ):
        raise ValueError("实际 APK 版本与明确指定的预期版本不一致")
    if require_production_signature and not prod["apk_signature_verified"]:
        raise ValueError("正式生产 APK 必须通过签名验证")
    signer_identity_matches = verify_expected_signers(
        prod["signer_certificate_sha256"], expected_production_signers or []
    )
    if allow_ci_test_signer:
        if not signer_identity_matches:
            raise ValueError("CI 临时签名证书指纹与本次构建预期不一致")
        production_signer_matches = False
        ci_test_signer_verified = True
    else:
        production_signer_matches = signer_identity_matches
        ci_test_signer_verified = False
    if require_production_signature and not prod["apk_signature_verified"]:
        raise ValueError("正式生产 APK 必须通过签名验证")
    if require_production_signature and not (production_signer_matches or ci_test_signer_verified):
        raise ValueError("正式生产 APK 必须核对预期发布证书指纹")
    return {
        "commit": commit,
        "apks": [dev, prod],
        "expected_production_signer_verified": production_signer_matches,
        "ci_test_signer_verified": ci_test_signer_verified,
        "expected_version_verified": expected_version_verified,
        "note": (
            "签名验证不代表升级兼容或真机验收。"
            "仅在提供预期发布证书且实际指纹完全匹配时才确认发布签名身份；否则不得作为正式安装包发布。"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-dir", type=Path, required=True)
    parser.add_argument("--production-dir", type=Path, required=True)
    parser.add_argument("--sdk-tools", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument(
        "--expected-production-cert-sha256", action="append", default=[],
        help="正式构建必须与预期发布证书指纹（可多次提供）完全匹配；原型构建可省略",
    )
    parser.add_argument("--expected-version-code", type=int)
    parser.add_argument("--expected-version-name")
    parser.add_argument(
        "--require-production-signature", action="store_true",
        help="必须验证生产 APK 签名并匹配独立提供的预期证书指纹",
    )
    parser.add_argument(
        "--allow-ci-test-signer", action="store_true",
        help="仅 CI 临时测试证书使用；验证实际指纹但不标记为正式发布证书",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(
        args.development_dir, args.production_dir, args.sdk_tools, args.commit,
        args.expected_production_cert_sha256,
        expected_version_code=args.expected_version_code,
        expected_version_name=args.expected_version_name,
        require_production_signature=args.require_production_signature,
        allow_ci_test_signer=args.allow_ci_test_signer,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
