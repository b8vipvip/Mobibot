#!/usr/bin/env python3
"""重新核验隔离暂存树与可信报告及实际便携 ZIP；不运行或安装文件。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import zipfile
from pathlib import Path
from typing import Any, BinaryIO

from stage_windows_portable_update import CHUNK, INSTALLER_NAME, PORTABLE_NAME
from verify_downloaded_artifacts import load_report
from verify_update_pair import verify_update_pair
from windows_artifact_report import check_portable_layout

MAX_MANIFEST_LINE = 8192
MAX_FILE_MANIFEST_BYTES = 256 * 1024 * 1024


def ordinary_path(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid or path.is_symlink() or reparse or path.resolve(strict=True) != path.absolute():
        raise ValueError(f"暂存路径不是直接普通文件或目录：{path}")


def require_children(path: Path, expected: set[str]) -> None:
    seen: set[str] = set()
    with os.scandir(path) as entries:
        for entry in entries:
            if entry.name not in expected:
                raise ValueError(f"暂存目录存在未声明路径：{entry.name}")
            seen.add(entry.name)
    if seen != expected:
        raise ValueError("暂存目录缺少声明的项目")


def bounded_hash(stream: BinaryIO, expected_size: int) -> tuple[int, str]:
    size = 0
    digest = hashlib.sha256()
    while True:
        data = stream.read(min(CHUNK, expected_size - size + 1))
        if not data:
            break
        size += len(data)
        if size > expected_size:
            raise ValueError("暂存文件大小超过预期")
        digest.update(data)
    if size != expected_size:
        raise ValueError("暂存文件大小与预期不一致")
    return size, digest.hexdigest()


def expected_zip_tree(
    portable: Path, expected_record: dict[str, Any],
) -> tuple[dict[str, tuple[int, str]], set[str]]:
    files: dict[str, tuple[int, str]] = {}
    directories: set[str] = set()
    ordinary_path(portable, directory=False)
    expected = (expected_record["size_bytes"], expected_record["sha256"])

    def path_identity() -> tuple[int, int, int, int, int]:
        info = portable.stat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    before = path_identity()
    with portable.open("rb") as source:
        # Decode the actual archive descriptor whose compressed bytes are trusted,
        # not a fresh pathname after verify_update_pair has returned.
        if bounded_hash(source, expected[0]) != expected:
            raise ValueError("暂存便携 ZIP 与可信报告摘要不一致")
        source.seek(0)
        with zipfile.ZipFile(source) as archive:
            check_portable_layout(archive)
            for item in archive.infolist():
                name = item.filename.rstrip("/")
                parts = name.split("/")
                for count in range(1, len(parts)):
                    directories.add("/".join(parts[:count]))
                if item.is_dir():
                    directories.add(name)
                    continue
                with archive.open(item, "r") as stream:
                    files[name] = bounded_hash(stream, item.file_size)
        source.seek(0)
        if bounded_hash(source, expected[0]) != expected:
            raise ValueError("暂存便携 ZIP 在读取时变化")
    ordinary_path(portable, directory=False)
    if path_identity() != before:
        raise ValueError("暂存便携 ZIP 路径在读取时变化")
    return files, directories


def verify_extracted_tree(root: Path, files: dict[str, tuple[int, str]], directories: set[str]) -> None:
    ordinary_path(root, directory=True)
    seen_files: set[str] = set()
    seen_directories: set[str] = set()
    stack = [root]
    while stack:
        parent = stack.pop()
        with os.scandir(parent) as entries:
            for entry in entries:
                path = Path(entry.path)
                relative = path.relative_to(root).as_posix()
                if relative in directories:
                    ordinary_path(path, directory=True)
                    seen_directories.add(relative)
                    stack.append(path)
                elif relative in files:
                    ordinary_path(path, directory=False)
                    expected = files[relative]
                    if path.stat().st_size != expected[0]:
                        raise ValueError(f"暂存文件大小不一致：{relative}")
                    with path.open("rb") as stream:
                        if bounded_hash(stream, expected[0]) != expected:
                            raise ValueError(f"暂存文件SHA-256不一致：{relative}")
                    seen_files.add(relative)
                else:
                    raise ValueError(f"暂存树存在未声明路径：{relative}")
    if seen_files != set(files) or seen_directories != directories:
        raise ValueError("暂存树缺少必要文件或目录")


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("暂存逐文件清单包含重复字段")
        result[key] = value
    return result


def verify_file_manifest(path: Path, expected: dict[str, tuple[int, str]]) -> dict[str, Any]:
    ordinary_path(path, directory=False)
    if not 0 < path.stat().st_size <= MAX_FILE_MANIFEST_BYTES:
        raise ValueError("暂存逐文件清单大小无效")
    digest = hashlib.sha256()
    consumed = 0
    seen: set[str] = set()
    with path.open("rb") as stream:
        while True:
            line = stream.readline(MAX_MANIFEST_LINE + 1)
            if not line:
                break
            if len(line) > MAX_MANIFEST_LINE or not line.endswith(b"\n"):
                raise ValueError("暂存逐文件清单行过长或未结束")
            consumed += len(line)
            if consumed > MAX_FILE_MANIFEST_BYTES:
                raise ValueError("暂存逐文件清单超过大小限制")
            digest.update(line)
            try:
                row = json.loads(line.decode("utf-8"), object_pairs_hook=unique_keys)
            except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
                raise ValueError("暂存逐文件清单格式无效") from error
            if not isinstance(row, dict) or set(row) != {"file", "size_bytes", "sha256"}:
                raise ValueError("暂存逐文件记录格式无效")
            name, size, sha = row["file"], row["size_bytes"], row["sha256"]
            if (
                not isinstance(name, str) or name in seen or name not in expected
                or type(size) is not int or (size, sha) != expected[name]
            ):
                raise ValueError("暂存逐文件记录与可信 ZIP 字节不一致")
            seen.add(name)
    if seen != set(expected):
        raise ValueError("暂存逐文件清单记录不完整")
    return {"file": path.name, "size_bytes": consumed, "sha256": digest.hexdigest()}


def verify_staged_pair(
    destination: Path, old_report: dict[str, Any], new_report: dict[str, Any],
    old_commit: str, new_commit: str, *, old_version: str, new_version: str,
    portable_signer: str, installer_signer: str,
) -> dict[str, Any]:
    destination = Path(os.path.abspath(destination))
    ordinary_path(destination, directory=True)
    require_children(destination, {"verified"})
    root = destination / "verified"
    ordinary_path(root, directory=True)
    require_children(root, {"stage-manifest.json", "rollback", "candidate"})
    manifest_path = root / "stage-manifest.json"
    ordinary_path(manifest_path, directory=False)
    manifest = load_report(manifest_path)
    if (
        type(manifest.get("format_version")) is not int or manifest["format_version"] != 1
        or manifest.get("installation_performed") is not False
        or manifest.get("rollback_performed") is not False
        or manifest.get("execution_authorized") is not False
    ):
        raise ValueError("暂存清单不是支持的未执行格式")
    artifacts: dict[str, list[Path]] = {}
    for role in ("rollback", "candidate"):
        group = root / role
        ordinary_path(group, directory=True)
        require_children(group, {"artifacts", "tree", "files.jsonl"})
        folder = group / "artifacts"
        ordinary_path(folder, directory=True)
        require_children(folder, {PORTABLE_NAME, INSTALLER_NAME})
        artifacts[role] = [folder / PORTABLE_NAME, folder / INSTALLER_NAME]
        for path in artifacts[role]:
            ordinary_path(path, directory=False)
    plan = verify_update_pair(
        "windows", old_report, new_report, old_commit, new_commit,
        artifacts["rollback"], artifacts["candidate"],
        old_version=old_version, new_version=new_version,
        windows_portable_signer=portable_signer, windows_installer_signer=installer_signer,
    )
    if manifest.get("plan") != plan:
        raise ValueError("暂存主清单与重新核验的可信产物对不一致")
    staged = {}
    for role in ("rollback", "candidate"):
        group = root / role
        report = old_report if role == "rollback" else new_report
        files, directories = expected_zip_tree(artifacts[role][0], report["portable"])
        verify_extracted_tree(group / "tree", files, directories)
        listing = verify_file_manifest(group / "files.jsonl", files)
        staged[role] = {"file_count": len(files),
                        "uncompressed_bytes": sum(size for size, _ in files.values()),
                        "file_manifest": listing}
    if manifest.get("staged") != staged:
        raise ValueError("暂存主清单与重新核验的实际文件不一致")
    return {"verified_against_supplied_reports_and_actual_zip_tree": True,
            "execution_authorized": False, "installation_performed": False,
            "rollback_performed": False, "staged": staged,
            "note": "仅检查当前读取时的文件字节；仍需系统真实签名、目标设备备份及受控升级验收。"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", required=True, type=Path)
    for prefix in ("old", "new"):
        parser.add_argument(f"--{prefix}-report", required=True, type=Path)
        parser.add_argument(f"--{prefix}-commit", required=True)
        parser.add_argument(f"--{prefix}-version", required=True)
    parser.add_argument("--windows-portable-signer", required=True)
    parser.add_argument("--windows-installer-signer", required=True)
    args = parser.parse_args()
    result = verify_staged_pair(
        args.destination, load_report(args.old_report), load_report(args.new_report),
        args.old_commit, args.new_commit, old_version=args.old_version, new_version=args.new_version,
        portable_signer=args.windows_portable_signer, installer_signer=args.windows_installer_signer,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
