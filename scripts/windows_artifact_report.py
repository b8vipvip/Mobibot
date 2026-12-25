"""Report integrity and provenance for the actual Windows distribution files."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

REQUIRED_PORTABLE_FILES = (
    "Mobibot/Mobibot.exe",
    "Mobibot/runtime/python.exe",
    "Mobibot/BUILD_INFO.txt",
)


def digest_file(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"分发文件缺失或为空：{path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"file": path.name, "size_bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def check_portable(path: Path, version: str, commit: str) -> None:
    with zipfile.ZipFile(path) as archive:
        names = [entry.filename.casefold() for entry in archive.infolist()]
        if len(set(names)) != len(names):
            raise ValueError("便携版 ZIP 包含重复或大小写冲突的条目")
        for name in REQUIRED_PORTABLE_FILES:
            try:
                entry = archive.getinfo(name)
            except KeyError as error:
                raise ValueError(f"便携版 ZIP 缺少 {name}") from error
            if entry.is_dir() or entry.file_size == 0:
                raise ValueError(f"便携版 ZIP 条目为空：{name}")
        info_entry = archive.getinfo("Mobibot/BUILD_INFO.txt")
        if info_entry.file_size > 16 * 1024:
            raise ValueError("便携版构建信息超过大小限制")
        build_info = archive.read(info_entry).decode("utf-8-sig").splitlines()
        if f"版本：{version}" not in build_info or f"构建提交：{commit}" not in build_info:
            raise ValueError("便携版构建版本或提交与本次 CI 不一致")
        bad_entry = archive.testzip()
        if bad_entry is not None:
            raise ValueError(f"便携版 ZIP CRC 校验失败：{bad_entry}")


def normalize_cert_sha256(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", normalized):
        raise ValueError("Authenticode 证书 SHA-256 格式无效")
    return normalized


def verify_expected_signers(
    portable_status: str,
    installer_status: str,
    portable_cert: str | None,
    installer_cert: str | None,
    expected_portable: str | None,
    expected_installer: str | None,
) -> bool:
    if not expected_portable and not expected_installer:
        return False
    if not expected_portable or not expected_installer:
        raise ValueError("正式构建必须同时提供便携程序与安装程序的预期签名证书")
    if (
        portable_status != "Valid"
        or installer_status != "Valid"
        or portable_cert != normalize_cert_sha256(expected_portable)
        or installer_cert != normalize_cert_sha256(expected_installer)
    ):
        raise ValueError("Windows 实际签名状态或证书身份与预期不匹配")
    return True


def build_report(
    portable: Path,
    installer: Path,
    version: str,
    commit: str,
    portable_signature_status: str,
    installer_signature_status: str,
    portable_certificate_sha256: str | None = None,
    installer_certificate_sha256: str | None = None,
    expected_portable_certificate_sha256: str | None = None,
    expected_installer_certificate_sha256: str | None = None,
) -> dict[str, Any]:
    if not version or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("版本为空或 Git 提交 SHA 无效")
    portable_info = digest_file(portable)
    installer_info = digest_file(installer)
    check_portable(portable, version, commit)
    with installer.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("安装程序不是有效的 Windows 可执行文件头")
    portable_cert = normalize_cert_sha256(portable_certificate_sha256)
    installer_cert = normalize_cert_sha256(installer_certificate_sha256)
    if (portable_signature_status == "Valid" and portable_cert is None) or (
        installer_signature_status == "Valid" and installer_cert is None
    ):
        raise ValueError("Authenticode 验证已通过但缺少签名证书指纹")
    expected_signers_verified = verify_expected_signers(
        portable_signature_status, installer_signature_status, portable_cert, installer_cert,
        expected_portable_certificate_sha256, expected_installer_certificate_sha256,
    )
    return {
        "component": "mobibot-desktop",
        "version": version,
        "commit": commit,
        "portable": portable_info,
        "installer": installer_info,
        "authenticode_status": {
            "portable_executable": portable_signature_status,
            "installer": installer_signature_status,
        },
        "signer_certificate_sha256": {
            "portable_executable": portable_cert,
            "installer": installer_cert,
        },
        "expected_release_signers_verified": expected_signers_verified,
        "note": "只有实际 Authenticode 验证和预期证书匹配均通过才确认发布签名身份；仍需真机及升级验收。",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", type=Path, required=True)
    parser.add_argument("--installer", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--portable-signature-status", required=True)
    parser.add_argument("--installer-signature-status", required=True)
    parser.add_argument("--portable-certificate-sha256")
    parser.add_argument("--installer-certificate-sha256")
    parser.add_argument("--expected-portable-certificate-sha256")
    parser.add_argument("--expected-installer-certificate-sha256")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(
        args.portable,
        args.installer,
        args.version,
        args.commit,
        args.portable_signature_status,
        args.installer_signature_status,
        args.portable_certificate_sha256,
        args.installer_certificate_sha256,
        args.expected_portable_certificate_sha256,
        args.expected_installer_certificate_sha256,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
