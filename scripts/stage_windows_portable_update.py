#!/usr/bin/env python3
"""把已核对的 Windows 候选与回滚便携包解压到全新隔离目录，不安装或运行。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from verify_downloaded_artifacts import load_report
from verify_update_pair import verify_update_pair
from windows_artifact_report import REQUIRED_PORTABLE_FILES, check_portable_layout

CHUNK = 1024 * 1024
FREE_RESERVE = 128 * 1024 * 1024
PORTABLE_NAME = "Mobibot-Windows-x64.zip"
INSTALLER_NAME = "Mobibot-Setup-x64.exe"


def file_hash(path: Path) -> tuple[int, str]:
    size = 0
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def copy_verified(source: Path, target: Path, record: dict[str, Any]) -> None:
    """Pin the actual copied bytes; source replacement after preflight cannot publish."""
    expected_size = record["size_bytes"]
    expected_hash = record["sha256"]
    if source.is_symlink() or not source.is_file():
        raise ValueError("原分发产物已变化或不是普通文件")
    size = 0
    digest = hashlib.sha256()
    with source.open("rb") as inp, target.open("xb") as out:
        while True:
            data = inp.read(min(CHUNK, expected_size - size + 1))
            if not data:
                break
            size += len(data)
            if size > expected_size:
                raise ValueError("原分发产物大小已变化")
            digest.update(data)
            out.write(data)
        out.flush()
        os.fsync(out.fileno())
    if (size, digest.hexdigest()) != (expected_size, expected_hash):
        raise ValueError("原分发产物摘要已变化")
    if file_hash(target) != (expected_size, expected_hash):
        raise ValueError("暂存分发产物写入后摘要不一致")


def layout_for(portable: Path) -> dict[str, int]:
    with zipfile.ZipFile(portable) as archive:
        layout = check_portable_layout(archive)
        for name in REQUIRED_PORTABLE_FILES:
            try:
                item = archive.getinfo(name)
            except KeyError as error:
                raise ValueError(f"便携 ZIP 缺少必要文件：{name}") from error
            if item.is_dir() or item.file_size <= 0:
                raise ValueError(f"便携 ZIP 必要文件无效：{name}")
        return layout


def extract_verified(portable: Path, root: Path, manifest_path: Path) -> dict[str, Any]:
    root.mkdir()
    root_resolved = root.resolve(strict=True)
    extracted_count = 0
    extracted_bytes = 0
    with (
        zipfile.ZipFile(portable) as archive,
        manifest_path.open("x", encoding="utf-8") as manifest,
    ):
        layout = check_portable_layout(archive)
        for item in archive.infolist():
            destination = root.joinpath(*item.filename.rstrip("/").split("/"))
            if item.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                if not destination.resolve(strict=True).is_relative_to(root_resolved):
                    raise ValueError("暂存目录路径越界")
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.parent.resolve(strict=True).is_relative_to(root_resolved):
                raise ValueError("暂存文件路径越界")
            size = 0
            digest = hashlib.sha256()
            with archive.open(item, "r") as inp, destination.open("xb") as out:
                while True:
                    data = inp.read(min(CHUNK, item.file_size - size + 1))
                    if not data:
                        break
                    size += len(data)
                    if size > item.file_size:
                        raise ValueError("解压条目超出声明大小")
                    digest.update(data)
                    out.write(data)
            sha = digest.hexdigest()
            if size != item.file_size or file_hash(destination) != (size, sha):
                raise ValueError("暂存解压文件字节校验失败")
            extracted_count += 1
            extracted_bytes += size
            manifest.write(json.dumps({"file": item.filename, "size_bytes": size, "sha256": sha},
                                      ensure_ascii=False) + "\n")
        manifest.flush()
        os.fsync(manifest.fileno())
    if extracted_bytes != layout["uncompressed_bytes"]:
        raise ValueError("暂存解压文件总量不一致")
    info_size, info_hash = file_hash(manifest_path)
    return {"file_count": extracted_count, "uncompressed_bytes": extracted_bytes,
            "file_manifest": {"file": manifest_path.name, "size_bytes": info_size,
                              "sha256": info_hash}}


def selected_paths(report: dict[str, Any], paths: list[Path]) -> tuple[Path, Path]:
    if report["portable"]["file"] != PORTABLE_NAME or report["installer"]["file"] != INSTALLER_NAME:
        raise ValueError("Windows 暂存仅接受当前正式分发文件名")
    selected = {p.name: p for p in paths}
    return selected[PORTABLE_NAME], selected[INSTALLER_NAME]


def stage_windows_pair(
    destination: Path, old_report: dict[str, Any], new_report: dict[str, Any],
    old_commit: str, new_commit: str, old_paths: list[Path], new_paths: list[Path],
    *, old_version: str, new_version: str, portable_signer: str, installer_signer: str,
) -> dict[str, Any]:
    """Stage only a new directory. Never overwrite an installed or pre-existing folder."""
    destination = Path(os.path.abspath(destination))
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("暂存目录已经存在；不会覆盖")
    parent = destination.parent
    if not parent.is_dir() or parent.resolve(strict=True) != parent:
        raise ValueError("暂存父目录必须是已存在的普通目录")

    plan = verify_update_pair(
        "windows", old_report, new_report, old_commit, new_commit, old_paths, new_paths,
        old_version=old_version, new_version=new_version,
        windows_portable_signer=portable_signer, windows_installer_signer=installer_signer,
    )
    pairs = [("rollback", old_report, old_paths), ("candidate", new_report, new_paths)]
    required = FREE_RESERVE
    for _, report, paths in pairs:
        portable, _ = selected_paths(report, paths)
        layout = layout_for(portable)
        required += (layout["uncompressed_bytes"] + report["portable"]["size_bytes"]
                     + report["installer"]["size_bytes"])
    if shutil.disk_usage(parent).free < required:
        raise OSError("暂存两套产物的磁盘剩余空间不足")

    # The temporary directory is created by this operation, on the same filesystem.
    temporary = Path(tempfile.mkdtemp(prefix=".mobibot-stage-", dir=parent))
    published = False
    try:
        staged = {}
        for label, report, paths in pairs:
            group = temporary / label
            artifacts = group / "artifacts"
            artifacts.mkdir(parents=True)
            portable, installer = selected_paths(report, paths)
            copied = artifacts / PORTABLE_NAME
            copy_verified(portable, copied, report["portable"])
            copy_verified(installer, artifacts / INSTALLER_NAME, report["installer"])
            layout_for(copied)
            staged[label] = extract_verified(copied, group / "tree", group / "files.jsonl")

        result = {
            "format_version": 1, "plan": plan, "staged": staged, "installation_performed": False,
            "rollback_performed": False, "execution_authorized": False,
            "note": ("仅隔离暂存。使用前须重新核验暂存清单、系统真实签名、当前安装与用户数据；"
                     "不保证断电或外部修改后的可用性。"),
        }
        with (temporary / "stage-manifest.json").open("x", encoding="utf-8") as out:
            json.dump(result, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        # Create the new destination exclusively only after staging succeeds.
        destination.mkdir(exist_ok=False)
        try:
            target = destination / "verified"
            if target.exists() or target.is_symlink():
                raise FileExistsError("暂存发布路径已经存在")
            temporary.rename(target)
            published = True
        finally:
            if not published:
                # Never recursively remove the destination or any externally created files.
                try:
                    destination.rmdir()
                except OSError:
                    pass
        return result
    finally:
        if not published:
            shutil.rmtree(temporary)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", required=True, type=Path)
    for prefix in ("old", "new"):
        parser.add_argument(f"--{prefix}-report", required=True, type=Path)
        parser.add_argument(f"--{prefix}-commit", required=True)
        parser.add_argument(f"--{prefix}-version", required=True)
        parser.add_argument(f"--{prefix}-artifact", required=True, action="append", type=Path)
    parser.add_argument("--windows-portable-signer", required=True)
    parser.add_argument("--windows-installer-signer", required=True)
    args = parser.parse_args()
    result = stage_windows_pair(
        args.destination, load_report(args.old_report), load_report(args.new_report),
        args.old_commit, args.new_commit, args.old_artifact, args.new_artifact,
        old_version=args.old_version, new_version=args.new_version,
        portable_signer=args.windows_portable_signer,
        installer_signer=args.windows_installer_signer,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
