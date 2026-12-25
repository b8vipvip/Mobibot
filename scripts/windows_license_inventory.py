"""Inventory license metadata and notice bytes actually shipped in a Windows portable ZIP."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

if __package__:
    from .windows_artifact_report import check_portable_layout, digest_file
else:
    from windows_artifact_report import check_portable_layout, digest_file

MAX_METADATA_BYTES = 2 * 1024 * 1024
MAX_NOTICE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_EVIDENCE_BYTES = 64 * 1024 * 1024
MAX_DISTRIBUTIONS = 1024
MAX_NOTICE_FILES = 8192
MAX_FIELD_CHARS = 2048
MAX_HEADER_ITEMS = 256
SCOPES = ("script_runtime", "desktop_gui", "other")


def scope_for(path: str) -> str:
    normalized = path.casefold()
    if normalized.startswith("mobibot/runtime/lib/site-packages/"):
        return "script_runtime"
    if normalized.startswith("mobibot/_internal/"):
        return "desktop_gui"
    return "other"


def distribution_root(path: str) -> str | None:
    parts = path.split("/")
    for index, part in enumerate(parts):
        if part.casefold().endswith(".dist-info"):
            return "/".join(parts[:index + 1])
    return None


def notice_name(path: str) -> bool:
    # Includes wheel conventions plus notices shipped beside native libraries.
    parts = path.casefold().split("/")
    if any(part in {"licenses", "licences", "notices", "third_party_licenses",
                    "third_party_notices"} for part in parts[:-1]):
        return True
    return bool(re.fullmatch(
        r"(?:third[ _-]party[ _-])?(?:licen[cs]es?|copying|notices?|copyrights?)(?:[._ -].*)?",
        parts[-1],
    ))


def safe_declared_file(path: str) -> bool:
    return (
        bool(path) and not path.startswith("/") and "\\" not in path and ":" not in path
        and all(part not in {"", ".", ".."} for part in path.split("/"))
    )


def bounded_headers(message: Any, key: str) -> tuple[list[str], bool]:
    raw = message.get_all(key, [])
    values: list[str] = []
    truncated = len(raw) > MAX_HEADER_ITEMS
    for item in raw[:MAX_HEADER_ITEMS]:
        value = str(item).strip().encode("utf-8", errors="replace").decode("utf-8")
        truncated = truncated or len(value) > MAX_FIELD_CHARS
        if value:
            values.append(value[:MAX_FIELD_CHARS])
    return values, truncated


class EvidenceReader:
    def __init__(self, archive: zipfile.ZipFile) -> None:
        self.archive = archive
        self.remaining = MAX_TOTAL_EVIDENCE_BYTES

    def read(self, entry: zipfile.ZipInfo, limit: int) -> tuple[str, bytes | None]:
        if entry.file_size > limit:
            return "oversize", None
        if entry.file_size > self.remaining:
            return "budget_exhausted", None
        # Charge the declared bytes even if corrupt; failed reads cannot bypass the budget.
        self.remaining -= entry.file_size
        try:
            with self.archive.open(entry) as stream:
                data = stream.read(min(limit, entry.file_size) + 1)
            if len(data) != entry.file_size:
                return "unreadable", None
        except (OSError, RuntimeError, zipfile.BadZipFile):
            return "unreadable", None
        return "present", data

    def notice(self, entry: zipfile.ZipInfo) -> dict[str, Any]:
        status, data = self.read(entry, MAX_NOTICE_BYTES)
        if data == b"":
            status = "empty"
        return {
            "path": entry.filename,
            "size_bytes": entry.file_size,
            "status": status,
            "sha256": hashlib.sha256(data).hexdigest() if data is not None else None,
        }


def parse_metadata(reader: EvidenceReader, entry: zipfile.ZipInfo | None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "metadata_status": "missing", "name": None, "version": None,
        "license_expression": [], "license": [], "license_classifiers": [],
        "declared_license_files": [], "headers_truncated": False,
        "declared_license_headers_truncated": False,
        "metadata_sha256": None,
    }
    if entry is None:
        return result
    status, content = reader.read(entry, MAX_METADATA_BYTES)
    result["metadata_status"] = status
    if content is None:
        return result
    result["metadata_sha256"] = hashlib.sha256(content).hexdigest()
    try:
        message = BytesParser(policy=policy.default).parsebytes(content, headersonly=True)
        for key, header in (
            ("name", "Name"), ("version", "Version"),
            ("license_expression", "License-Expression"), ("license", "License"),
            ("license_classifiers", "Classifier"), ("declared_license_files", "License-File"),
        ):
            values, truncated = bounded_headers(message, header)
            result["headers_truncated"] = result["headers_truncated"] or truncated
            if key == "declared_license_files":
                result["declared_license_headers_truncated"] = truncated
            if key in {"name", "version"}:
                result[key] = values[0] if len(values) == 1 else None
            elif key == "license_classifiers":
                result[key] = [value for value in values if value.startswith("License ::")]
            else:
                result[key] = values
        if not result["name"] or not result["version"] or message.defects:
            result["metadata_status"] = "malformed"
    except (ValueError, UnicodeError, TypeError):
        result["metadata_status"] = "malformed"
    return result


def build_inventory(portable: Path, commit: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Git 提交 SHA 无效")
    artifact = digest_file(portable)
    with zipfile.ZipFile(portable) as archive:
        check_portable_layout(archive)
        entries = {entry.filename: entry for entry in archive.infolist() if not entry.is_dir()}
        grouped: dict[str, list[str]] = {}
        for entry in archive.infolist():
            path = entry.filename.rstrip("/")
            root = distribution_root(path)
            if root:
                paths = grouped.setdefault(root, [])
                if not entry.is_dir():
                    paths.append(path)
        if len(grouped) > MAX_DISTRIBUTIONS:
            raise ValueError("便携包 dist-info 数量超过清点限制")
        reader = EvidenceReader(archive)
        distributions: list[dict[str, Any]] = []
        claimed_notices: set[str] = set()
        notice_count = 0
        for root, paths in sorted(grouped.items()):
            metadata = parse_metadata(reader, entries.get(root + "/METADATA"))
            declared = metadata["declared_license_files"]
            candidates = {
                path for path in paths
                if notice_name(path) or path.startswith(root + "/licenses/")
            }
            declared_paths: dict[str, str | None] = {}
            for relative in declared:
                actual = None
                if (
                    not metadata["declared_license_headers_truncated"]
                    and safe_declared_file(relative)
                ):
                    for candidate in (root + "/licenses/" + relative, root + "/" + relative):
                        if candidate in entries:
                            actual = candidate
                            candidates.add(candidate)
                            break
                declared_paths[relative] = actual
            notice_count += len(candidates)
            if notice_count > MAX_NOTICE_FILES:
                raise ValueError("便携包许可证材料数量超过清点限制")
            notices = [reader.notice(entries[path]) for path in sorted(candidates)]
            claimed_notices.update(candidates)
            available = {item["path"] for item in notices if item["status"] == "present"}
            metadata.update({
                "scope": scope_for(root), "dist_info": root,
                "license_declared": metadata["metadata_status"] == "present" and bool(
                    metadata["license_expression"] or metadata["license"]
                    or metadata["license_classifiers"]
                ),
                "notice_files": notices,
                "declared_license_files_without_verified_bytes": [
                    relative for relative, actual in declared_paths.items()
                    if actual not in available
                ],
            })
            distributions.append(metadata)

        extra_paths = sorted(
            path for path in entries
            if path not in claimed_notices and notice_name(path)
        )
        if notice_count + len(extra_paths) > MAX_NOTICE_FILES:
            raise ValueError("便携包许可证材料数量超过清点限制")
        extra_notices = [
            dict(reader.notice(entries[path]), scope=scope_for(path))
            for path in extra_paths
        ]
        summary: dict[str, dict[str, int]] = {}
        for scope in SCOPES:
            packages = [item for item in distributions if item["scope"] == scope]
            summary[scope] = {
                "dist_info_count": len(packages),
                "valid_metadata": sum(item["metadata_status"] == "present" for item in packages),
                "declared": sum(item["license_declared"] for item in packages),
                "with_notice_bytes": sum(
                    any(n["status"] == "present" for n in item["notice_files"])
                    for item in packages
                ),
                "declared_files_without_verified_bytes": sum(
                    len(item["declared_license_files_without_verified_bytes"]) for item in packages
                ),
            }
    return {
        "component": "mobibot-desktop-windows-license-inventory",
        "commit": commit, "portable": artifact, "summary": summary,
        "distributions": distributions, "other_notice_files": extra_notices,
        "cpython_license_present": any(
            item["path"] == "Mobibot/runtime/LICENSE.txt" and item["status"] == "present"
            for item in extra_notices
        ),
        "evidence_budget_remaining": reader.remaining,
        "note": (
            "仅盘点实际 ZIP 中可读的 dist-info 声明和许可证材料字节摘要；"
            "缺少元数据不等于没有组件，PyInstaller 或原生依赖可能未保留元数据。"
            "不构成完整许可证/NOTICE/再分发义务审计或法律合规结论。"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--distribution-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.distribution_report.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("分发报告超过大小限制")
    distribution = json.loads(raw.decode("utf-8"))
    inventory = build_inventory(args.portable, args.commit)
    if (
        not isinstance(distribution, dict)
        or distribution.get("component") != "mobibot-desktop"
        or distribution.get("commit") != args.commit
        or distribution.get("portable") != inventory["portable"]
    ):
        raise ValueError("许可证清点的便携 ZIP 与分发报告不一致")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
