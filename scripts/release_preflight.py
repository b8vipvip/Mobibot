"""Fail-closed validation of real cross-platform release credentials."""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import re
from typing import Mapping


ANDROID_KEYS = (
    "MOBIBOT_ANDROID_KEYSTORE_BASE64",
    "MOBIBOT_ANDROID_KEYSTORE_PASSWORD",
    "MOBIBOT_ANDROID_KEY_ALIAS",
    "MOBIBOT_ANDROID_KEY_PASSWORD",
    "MOBIBOT_ANDROID_EXPECTED_CERT_SHA256",
)
WINDOWS_KEYS = (
    "MOBIBOT_WINDOWS_PFX_BASE64",
    "MOBIBOT_WINDOWS_PFX_PASSWORD",
    "MOBIBOT_WINDOWS_EXPECTED_CERT_SHA256",
    "MOBIBOT_WINDOWS_TIMESTAMP_URL",
)


def _decode_nonempty_base64(value: str, label: str) -> int:
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError(f"{label} 必须是有效的 Base64 文件内容") from error
    if not decoded:
        raise ValueError(f"{label} 解码后不能为空")
    return len(decoded)


def validate_release_preflight(
    environment: Mapping[str, str],
    version: str,
    commit: str,
) -> dict[str, object]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("发布提交必须是完整的 40 位小写 Git SHA")
    if not re.fullmatch(r"[0-9][A-Za-z0-9._+-]{0,63}", version):
        raise ValueError("发布版本格式无效")

    missing = [key for key in ANDROID_KEYS + WINDOWS_KEYS if not environment.get(key)]
    if missing:
        raise ValueError("正式发布凭据缺失：" + "、".join(missing))

    android_keystore_bytes = _decode_nonempty_base64(
        environment["MOBIBOT_ANDROID_KEYSTORE_BASE64"], "Android keystore"
    )
    windows_pfx_bytes = _decode_nonempty_base64(
        environment["MOBIBOT_WINDOWS_PFX_BASE64"], "Windows PFX"
    )
    for key in (
        "MOBIBOT_ANDROID_EXPECTED_CERT_SHA256",
        "MOBIBOT_WINDOWS_EXPECTED_CERT_SHA256",
    ):
        if not re.fullmatch(r"[0-9a-fA-F]{64}", environment[key]):
            raise ValueError(f"{key} 必须是 64 位 SHA-256 指纹")
    if not environment["MOBIBOT_ANDROID_KEY_ALIAS"].strip():
        raise ValueError("Android 签名别名不能为空")
    timestamp_url = environment["MOBIBOT_WINDOWS_TIMESTAMP_URL"]
    if not re.fullmatch(r"https://[^\s]+", timestamp_url):
        raise ValueError("Windows RFC 3161 时间戳服务必须使用 HTTPS")

    return {
        "schema_version": 1,
        "ready_for_signed_build": True,
        "version": version,
        "commit": commit,
        "android_keystore_bytes": android_keystore_bytes,
        "windows_pfx_bytes": windows_pfx_bytes,
        "android_signer_fingerprint_configured": True,
        "windows_signer_fingerprint_configured": True,
        "windows_https_timestamp_configured": True,
        "note": "仅验证凭据输入完整性；不证明证书有效、私钥可用、签名成功或产物可发布。",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    report = validate_release_preflight(os.environ, args.version, args.commit)
    print(
        "正式签名凭据完整性预检通过："
        f"version={report['version']} commit={report['commit']}；"
        "未输出或记录任何凭据内容。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
