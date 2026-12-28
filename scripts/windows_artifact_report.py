"""Report integrity and provenance for the actual Windows distribution files."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

MAX_PORTABLE_ENTRIES = 50_000
MAX_PORTABLE_TOTAL_BYTES = 8 * 1024 * 1024 * 1024
MAX_PORTABLE_FILE_BYTES = 2 * 1024 * 1024 * 1024
MAX_PORTABLE_PATH_CHARS = 1024
MAX_PORTABLE_PATH_DEPTH = 64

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


def check_portable_layout(archive: zipfile.ZipFile) -> dict[str, int]:
    """Reject ambiguous Windows paths and bound extraction before any payload decompression."""
    seen: dict[str, tuple[str, bool]] = {}
    entries: set[str] = set()
    records = archive.infolist()
    if len(records) > MAX_PORTABLE_ENTRIES:
        raise ValueError("便携版 ZIP 条目数量超过限制")
    total_size = 0
    largest = 0
    for entry in records:
        # ZipInfo.filename may truncate a NUL; check the original name as well.
        name = entry.orig_filename
        directory = entry.is_dir()
        if (
            entry.flag_bits & 1
            or entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
            or type(entry.file_size) is not int or entry.file_size < 0
            or entry.file_size > MAX_PORTABLE_FILE_BYTES
            or (directory and entry.file_size != 0)
        ):
            raise ValueError(f"便携版 ZIP 条目加密、压缩方式或解压大小无效：{name!r}")
        total_size += entry.file_size
        largest = max(largest, entry.file_size)
        if total_size > MAX_PORTABLE_TOTAL_BYTES:
            raise ValueError("便携版 ZIP 解压总大小超过限制")
        parts = name.removesuffix("/").split("/") if directory else name.split("/")
        if (
            not parts
            or len(name) > MAX_PORTABLE_PATH_CHARS
            or len(parts) > MAX_PORTABLE_PATH_DEPTH
            or parts[0] != "Mobibot"
            or (len(parts) == 1 and not directory)
            or any(
                not part
                or part in {".", ".."}
                or part[-1] in {" ", "."}
                or len(part.encode("utf-16-le")) > 510
                or any(char in '<>:"\\|?*' or ord(char) < 32 for char in part)
                or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])",
                                part.split(".")[0].upper())
                for part in parts
            )
        ):
            raise ValueError(f"便携版 ZIP 包含不安全的 Windows 路径：{name!r}")
        if entry.create_system == 3:
            mode = (entry.external_attr >> 16) & 0o170000
            if mode not in {0, 0o040000 if directory else 0o100000}:
                raise ValueError(f"便携版 ZIP 包含特殊文件：{name!r}")
        for index in range(1, len(parts) + 1):
            path = "/".join(parts[:index])
            is_dir = index < len(parts) or directory
            key = path.casefold()
            if key in seen and seen[key] != (path, is_dir):
                raise ValueError(f"便携版 ZIP 路径存在大小写或文件目录冲突：{name!r}")
            seen[key] = (path, is_dir)
        if key in entries:
            raise ValueError("便携版 ZIP 包含重复或大小写冲突的条目")
        entries.add(key)

    return {"entry_count": len(records), "uncompressed_bytes": total_size, "largest_file_bytes": largest}


def check_portable_before_extraction(path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        check_portable_layout(archive)


def check_portable(path: Path, version: str, commit: str) -> dict[str, int]:
    with zipfile.ZipFile(path) as archive:
        layout = check_portable_layout(archive)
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
        return layout


def verify_gui_evidence(
    portable: Path, commit: str, receipts: list[Path],
) -> list[dict[str, Any]]:
    if not receipts:
        return []
    with zipfile.ZipFile(portable) as archive, archive.open("Mobibot/Mobibot.exe") as stream:
        digest = hashlib.sha256()
        size = 0
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    expected_hash = digest.hexdigest()
    by_stage: dict[str, dict[str, Any]] = {}
    for path in receipts:
        if not path.is_file() or not 0 < path.stat().st_size <= 16 * 1024:
            raise ValueError("GUI smoke 证据缺失或大小异常")
        evidence = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(evidence, dict) or set(evidence) != {
            "stage", "commit", "executable_size", "executable_sha256",
            "exit_code", "application_receipt_verified",
        }:
            raise ValueError("GUI smoke 证据格式异常")
        stage = evidence.get("stage")
        if (
            stage not in ("built", "portable", "installed")
            or stage in by_stage
            or evidence.get("commit") != commit
            or type(evidence.get("executable_size")) is not int
            or evidence.get("executable_size") != size
            or evidence.get("executable_sha256") != expected_hash
            or type(evidence.get("exit_code")) is not int
            or evidence.get("exit_code") != 0
            or evidence.get("application_receipt_verified") is not True
        ):
            raise ValueError("GUI smoke 证据与实际分发程序不一致")
        by_stage[stage] = evidence
    if set(by_stage) != {"built", "portable", "installed"}:
        raise ValueError("GUI smoke 缺少构建、便携或安装阶段证据")
    return [by_stage[stage] for stage in ("built", "portable", "installed")]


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


def verify_expected_test_signers(
    portable_status: str,
    installer_status: str,
    portable_cert: str | None,
    installer_cert: str | None,
    expected_portable: str | None,
    expected_installer: str | None,
) -> bool:
    """Verify CI-only self-signed artifacts without claiming trusted release signing."""
    if not expected_portable and not expected_installer:
        return False
    if not expected_portable or not expected_installer:
        raise ValueError("CI 测试构建必须同时提供便携程序与安装程序的预期签名证书")
    if (
        portable_status != "UnknownError"
        or installer_status != "UnknownError"
        or portable_cert != normalize_cert_sha256(expected_portable)
        or installer_cert != normalize_cert_sha256(expected_installer)
    ):
        raise ValueError("Windows CI 测试签名状态或证书身份与预期不匹配")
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
    *,
    smoke_evidence: list[Path] | None = None,
    allow_untrusted_test_signatures: bool = False,
) -> dict[str, Any]:
    if not version or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("版本为空或 Git 提交 SHA 无效")
    portable_info = digest_file(portable)
    installer_info = digest_file(installer)
    portable_layout = check_portable(portable, version, commit)
    verified_smoke = verify_gui_evidence(portable, commit, smoke_evidence or [])
    with installer.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("安装程序不是有效的 Windows 可执行文件头")
    portable_cert = normalize_cert_sha256(portable_certificate_sha256)
    installer_cert = normalize_cert_sha256(installer_certificate_sha256)
    if (portable_signature_status == "Valid" and portable_cert is None) or (
        installer_signature_status == "Valid" and installer_cert is None
    ):
        raise ValueError("Authenticode 验证已通过但缺少签名证书指纹")
    test_signers_verified = False
    if allow_untrusted_test_signatures:
        test_signers_verified = verify_expected_test_signers(
            portable_signature_status, installer_signature_status, portable_cert, installer_cert,
            expected_portable_certificate_sha256, expected_installer_certificate_sha256,
        )
        expected_signers_verified = False
    else:
        expected_signers_verified = verify_expected_signers(
            portable_signature_status, installer_signature_status, portable_cert, installer_cert,
            expected_portable_certificate_sha256, expected_installer_certificate_sha256,
        )
    return {
        "component": "mobibot-desktop",
        "version": version,
        "commit": commit,
        "portable": portable_info,
        "portable_layout": portable_layout,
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
        "ci_test_signers_verified": test_signers_verified,
        "gui_smoke_verified": bool(verified_smoke),
        "gui_smoke_evidence": verified_smoke,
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
    parser.add_argument("--allow-untrusted-test-signatures", action="store_true",
                        help="仅 CI 自签测试使用；不会标记为正式可信签名")
    parser.add_argument("--smoke-evidence", action="append", type=Path, default=[])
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
        smoke_evidence=args.smoke_evidence,
        allow_untrusted_test_signatures=args.allow_untrusted_test_signatures,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
