#!/usr/bin/env python3
"""生成 Mobibot Android APK 的体积、ABI 和 SHA-256 报告。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile
from typing import Any

ABI_NAMES = {
    "armeabi-v7a",
    "arm64-v8a",
    "x86",
    "x86_64",
    "riscv64",
}


def inspect_apk(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ValueError(f"APK 文件不存在：{path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)

    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            names = {entry.filename for entry in infos}
            if len(names) != len(infos):
                raise ValueError(f"APK 包含重复 ZIP 条目：{path}")
            for required in ("AndroidManifest.xml", "classes.dex"):
                if required not in names or archive.getinfo(required).file_size == 0:
                    raise ValueError(f"APK 缺少有效必需条目 {required}：{path}")
            corrupt = archive.testzip()
            if corrupt is not None:
                raise ValueError(f"APK ZIP 条目 CRC 校验失败：{corrupt}")
            abi_bytes: dict[str, int] = {}
            abi_files: dict[str, int] = {}
            dex_bytes = 0
            asset_bytes = 0
            native_bytes = 0
            for entry in infos:
                parts = entry.filename.split("/")
                if (
                    len(parts) == 3
                    and parts[0] == "lib"
                    and parts[2].endswith(".so")
                    and not entry.is_dir()
                ):
                    abi_bytes[parts[1]] = abi_bytes.get(parts[1], 0) + entry.file_size
                    abi_files[parts[1]] = abi_files.get(parts[1], 0) + 1
                    native_bytes += entry.file_size
                if len(parts) == 1 and parts[0].startswith("classes") and parts[0].endswith(".dex"):
                    dex_bytes += entry.file_size
                if parts[0] == "assets":
                    asset_bytes += entry.file_size
            return {
                "file": path.name,
                "size_bytes": path.stat().st_size,
                "sha256": digest.hexdigest(),
                "zip_entries": len(infos),
                "uncompressed_bytes": sum(item.file_size for item in infos),
                "native_library_bytes": native_bytes,
                "native_abis": sorted(abi_bytes),
                "native_libraries_by_abi": [
                    {
                        "abi": abi,
                        "recognized_android_abi": abi in ABI_NAMES,
                        "library_count": abi_files[abi],
                        "uncompressed_bytes": abi_bytes[abi],
                    }
                    for abi in sorted(abi_bytes)
                ],
                "dex_bytes": dex_bytes,
                "assets_bytes": asset_bytes,
            }
    except (OSError, zipfile.BadZipFile) as error:
        raise ValueError(f"APK 不是有效 ZIP 文件：{path}") from error


def render_markdown(reports: list[dict[str, Any]]) -> str:
    lines = [
        "# Mobibot Android APK 构建报告",
        "",
        "| APK | 文件大小 | ABI | Native 库 | DEX | Assets | SHA-256 |",
        "|---|---:|---|---:|---:|---:|---|",
    ]
    for report in reports:
        abi = ", ".join(report["native_abis"]) or "未发现 native ABI"
        lines.append(
            "| {file} | {size} | {abi} | {native} | {dex} | {assets} | {sha} |".format(
                file=report["file"],
                size=format_bytes(report["size_bytes"]),
                abi=abi,
                native=format_bytes(report["native_library_bytes"]),
                dex=format_bytes(report["dex_bytes"]),
                assets=format_bytes(report["assets_bytes"]),
                sha=report["sha256"],
            )
        )
    lines.extend(["", "## ABI 明细", ""])
    for report in reports:
        lines.append(f"### {report['file']}")
        if not report["native_libraries_by_abi"]:
            lines.append("- 未发现 native library 条目。")
        for item in report["native_libraries_by_abi"]:
            lines.append(
                f"- {item['abi']}：{item['library_count']} 个库，"
                f"{format_bytes(item['uncompressed_bytes'])}（ZIP 解压后大小）"
                + ("" if item["recognized_android_abi"] else "；警告：非标准 Android ABI 目录")
            )
        lines.append("")
    lines.extend(
        [
            "说明：APK 文件大小为实际分发文件大小；Native/DEX/Assets 为 ZIP 条目解压后大小，"
            "不同分类之间不应直接相加推算最终 APK 大小。",
            "",
        ]
    )
    return "\n".join(lines)


def format_bytes(value: int) -> str:
    units = ("B", "KiB", "MiB", "GiB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}" if unit != "B" else f"{value} B"
        amount /= 1024
    return f"{value} B"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apks", nargs="+", type=Path, help="待分析的 APK 文件")
    parser.add_argument("--markdown", type=Path, required=True, help="Markdown 报告输出路径")
    parser.add_argument("--json", dest="json_path", type=Path, required=True, help="JSON 报告输出路径")
    args = parser.parse_args()

    reports = [inspect_apk(path) for path in args.apks]
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.json_path.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text(render_markdown(reports), encoding="utf-8")
    args.json_path.write_text(
        json.dumps({"apks": reports}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已生成 Android APK 报告：{args.markdown}")
    for report in reports:
        print(f"{report['file']}: {format_bytes(report['size_bytes'])} · SHA-256 {report['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
