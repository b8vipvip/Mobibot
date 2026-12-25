"""Inspect license evidence within the actual APK's Chaquopy ZIP assets without executing code."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

MAX_NESTED_BYTES = 32 * 1024 * 1024
MAX_TOTAL_NESTED_BYTES = 96 * 1024 * 1024
MAX_ENTRY_BYTES = 4 * 1024 * 1024
MAX_EVIDENCE_BYTES = 32 * 1024 * 1024
MAX_NESTED_ARCHIVES = 64
MAX_EVIDENCE_ENTRIES = 4096
VARIANTS = ("developmentDebug", "productionRelease")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def checked_files(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    result: dict[str, zipfile.ZipInfo] = {}
    for entry in archive.infolist():
        name = entry.orig_filename
        parts = name.rstrip("/").split("/")
        if (
            name.startswith("/") or "\\" in name or "\x00" in name
            or any(part in {"", ".", ".."} for part in parts)
        ):
            raise ValueError("APK/内嵌 ZIP 含不明确路径")
        if entry.is_dir():
            continue
        if name in result:
            raise ValueError("APK/内嵌 ZIP 含重复路径")
        result[name] = entry
    return result


def notice_name(path: str) -> bool:
    parts = path.lower().split("/")
    return (
        any(part in {"licenses", "licences", "notices", "third_party_licenses",
                     "third_party_notices"} for part in parts[:-1])
        or bool(re.fullmatch(
            r"(?:third[ _-]party[ _-])?(?:licen[cs]es?|copying|notices?|copyrights?)(?:[._ -].*)?",
            parts[-1],
        ))
    )


class Budget:
    def __init__(self, limit: int) -> None:
        self.remaining = limit

    def read(
        self, archive: zipfile.ZipFile, entry: zipfile.ZipInfo, limit: int,
    ) -> tuple[str, bytes | None]:
        if entry.file_size > limit:
            return "oversize", None
        if entry.file_size > self.remaining:
            return "budget_exhausted", None
        self.remaining -= entry.file_size
        try:
            with archive.open(entry) as stream:
                data = stream.read(entry.file_size + 1)
            if len(data) != entry.file_size:
                return "unreadable", None
        except (OSError, RuntimeError, zipfile.BadZipFile):
            return "unreadable", None
        return "present", data


def notice(
    archive: zipfile.ZipFile, entry: zipfile.ZipInfo, budget: Budget,
) -> dict[str, Any]:
    status, data = budget.read(archive, entry, MAX_ENTRY_BYTES)
    return {
        "path": entry.filename, "size_bytes": entry.file_size,
        "status": "empty" if data == b"" else status,
        "sha256": hashlib.sha256(data).hexdigest() if data is not None else None,
    }


def metadata(
    archive: zipfile.ZipFile, entry: zipfile.ZipInfo, budget: Budget,
) -> dict[str, Any]:
    status, data = budget.read(archive, entry, MAX_ENTRY_BYTES)
    result: dict[str, Any] = {
        "path": entry.filename, "status": status, "sha256": None,
        "name": None, "version": None, "license_expression": [], "license": [],
        "license_classifiers": [], "license_files": [], "headers_truncated": False,
        "license_file_headers_truncated": False,
    }
    if data is None:
        return result
    result["sha256"] = hashlib.sha256(data).hexdigest()
    try:
        msg = BytesParser(policy=policy.default).parsebytes(data, headersonly=True)
        for field, header in (
            ("name", "Name"), ("version", "Version"), ("license_expression", "License-Expression"),
            ("license", "License"), ("license_classifiers", "Classifier"),
            ("license_files", "License-File"),
        ):
            raw = msg.get_all(header, [])
            values = [
                str(value).strip().encode("utf-8", errors="replace").decode("utf-8")
                for value in raw[:256]
            ]
            if len(raw) > 256 or any(len(value) > 2048 for value in values):
                result["headers_truncated"] = True
                if field == "license_files":
                    result["license_file_headers_truncated"] = True
            values = [value[:2048] for value in values if value]
            if field in {"name", "version"}:
                result[field] = values[0] if len(values) == 1 else None
            elif field == "license_classifiers":
                result[field] = [value for value in values if value.startswith("License ::")]
            else:
                result[field] = values
        if not result["name"] or not result["version"] or msg.defects:
            result["status"] = "malformed"
    except (ValueError, UnicodeError, TypeError):
        result["status"] = "malformed"
    return result


def inspect_nested(
    apk: zipfile.ZipFile,
    entry: zipfile.ZipInfo,
    nested_budget: Budget,
    evidence_budget: Budget,
) -> dict[str, Any]:
    status, data = nested_budget.read(apk, entry, MAX_NESTED_BYTES)
    result: dict[str, Any] = {
        "path": entry.filename, "size_bytes": entry.file_size, "status": status,
        "sha256": None, "file_count": None, "dist_info_metadata": [], "notice_files": [],
    }
    if data is None:
        return result
    result["sha256"] = hashlib.sha256(data).hexdigest()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as inner:
            entries = checked_files(inner)
            result["file_count"] = len(entries)
            metadata_names = sorted(n for n in entries if n.endswith(".dist-info/METADATA"))
            notice_names = {n for n in entries if notice_name(n)}
            if len(metadata_names) + len(notice_names) > MAX_EVIDENCE_ENTRIES:
                result["status"] = "too_many_evidence_entries"
                return result
            records = [metadata(inner, entries[name], evidence_budget) for name in metadata_names]
            declared_by_package: list[dict[str, str | None]] = []
            for record in records:
                root = record["path"].rsplit("/", 1)[0]
                declared: dict[str, str | None] = {}
                for relative in record["license_files"]:
                    found = None
                    if (
                        not record["license_file_headers_truncated"]
                        and relative and not relative.startswith("/")
                        and "\\" not in relative and ":" not in relative
                        and all(part not in {"", ".", ".."} for part in relative.split("/"))
                    ):
                        for candidate in (root + "/licenses/" + relative, root + "/" + relative):
                            if candidate in entries:
                                found = candidate
                                notice_names.add(candidate)
                                break
                    declared[relative] = found
                declared_by_package.append(declared)
            if len(metadata_names) + len(notice_names) > MAX_EVIDENCE_ENTRIES:
                result["status"] = "too_many_evidence_entries"
                return result
            notices = [
                notice(inner, entries[name], evidence_budget) for name in sorted(notice_names)
            ]
            available = {item["path"] for item in notices if item["status"] == "present"}
            for record, declared in zip(records, declared_by_package, strict=True):
                record["declared_license_files_without_verified_bytes"] = [
                    relative for relative, actual in declared.items() if actual not in available
                ]
            result["dist_info_metadata"] = records
            result["notice_files"] = notices
            result["status"] = "inspected"
    except (ValueError, OSError, RuntimeError, zipfile.BadZipFile):
        result["status"] = "unreadable_or_ambiguous"
    return result


def inspect_apk(path: Path, expected: dict[str, Any]) -> dict[str, Any]:
    digest = sha256_file(path)
    size = path.stat().st_size
    if expected.get("file") != path.name or expected.get("sha256") != digest or (
        expected.get("size_bytes") != size or type(expected.get("size_bytes")) is not int
    ):
        raise ValueError("内嵌许可证清点 APK 与实际分发报告不一致")
    nested_budget, evidence_budget = Budget(MAX_TOTAL_NESTED_BYTES), Budget(MAX_EVIDENCE_BYTES)
    with zipfile.ZipFile(path) as apk:
        entries = checked_files(apk)
        build_info = entries.get("assets/chaquopy/build.json")
        python_version = None
        if build_info is not None:
            status, raw = evidence_budget.read(apk, build_info, MAX_ENTRY_BYTES)
            if raw is not None:
                try:
                    build = json.loads(raw.decode("utf-8"))
                    version = build.get("python_version") if isinstance(build, dict) else None
                    if isinstance(version, str) and re.fullmatch(r"\d+\.\d+(?:\.\d+)?", version):
                        python_version = version
                except (ValueError, UnicodeError):
                    pass
        nested_paths = sorted(
            name for name in entries
            if name.startswith("assets/chaquopy/") and name.endswith(".imy")
        )
        if len(nested_paths) > MAX_NESTED_ARCHIVES:
            raise ValueError("APK 内嵌 Python 归档数量超过清点限制")
        nested = [
            inspect_nested(apk, entries[name], nested_budget, evidence_budget)
            for name in nested_paths
        ]
        notice_paths = sorted(name for name in entries if notice_name(name))
        if len(notice_paths) > MAX_EVIDENCE_ENTRIES:
            raise ValueError("APK 许可证材料数量超过清点限制")
        notices = [notice(apk, entries[name], evidence_budget) for name in notice_paths]
    return {
        "variant": expected["variant"], "file": path.name, "sha256": digest, "size_bytes": size,
        "python_version_from_packaged_build_json": python_version,
        "nested_archives": nested, "outer_notice_files": notices,
        "summary": {
            "nested_archive_count": len(nested),
            "inspected_nested_archives": sum(item["status"] == "inspected" for item in nested),
            "nested_dist_info_metadata": sum(len(item["dist_info_metadata"]) for item in nested),
            "nested_notice_files_with_bytes": sum(
                n["status"] == "present" for item in nested for n in item["notice_files"]
            ),
            "outer_notice_files_with_bytes": sum(n["status"] == "present" for n in notices),
        },
        "evidence_budget_remaining": evidence_budget.remaining,
    }


def build_inventory(
    apks: list[Path], distribution: dict[str, Any], commit: str,
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or distribution.get("commit") != commit:
        raise ValueError("APK 内嵌证据构建 SHA 不匹配")
    rows = distribution.get("apks")
    if not isinstance(rows, list) or len(rows) != 2 or not all(isinstance(r, dict) for r in rows):
        raise ValueError("APK 分发报告缺少两个构建变体")
    if {row.get("variant") for row in rows} != set(VARIANTS):
        raise ValueError("APK 分发报告变体不匹配")
    paths = {path.name: path for path in apks}
    if len(apks) != 2 or len(paths) != 2 or set(paths) != {row.get("file") for row in rows}:
        raise ValueError("必须提供准确的两个 APK 分发产物")
    results = [
        inspect_apk(paths[row["file"]], row) for row in sorted(rows, key=lambda r: r["variant"])
    ]
    return {
        "component": "mobibot-android-embedded-python-license-inventory",
        "commit": commit, "apks": results,
        "note": (
            "仅盘点实际 APK 内的 Python ZIP 元数据和可识别许可证材料字节摘要；"
            "无 dist-info/NOTICE 不代表没有 CPython、Chaquopy、原生库或其他依赖。"
            "不能替代 Maven POM、上游版权材料、NOTICE 与再分发义务的独立人工审计。"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apks", type=Path, nargs=2)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--distribution-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.distribution_report.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("APK 分发报告超过大小限制")
    distribution = json.loads(raw.decode("utf-8"))
    if not isinstance(distribution, dict):
        raise ValueError("APK 分发报告格式无效")
    report = build_inventory(args.apks, distribution, args.commit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
