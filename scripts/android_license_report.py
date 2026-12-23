#!/usr/bin/env python3
"""从 Gradle 缓存的 Maven POM 生成 Android 运行时依赖许可证清单。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from typing import Any


def child(element: ET.Element, name: str) -> ET.Element | None:
    return next(
        (item for item in element if item.tag.rsplit("}", 1)[-1] == name),
        None,
    )


def child_text(element: ET.Element, name: str) -> str | None:
    item = child(element, name)
    if item is None or item.text is None:
        return None
    value = item.text.strip()
    return value or None


def find_pom(cache: Path, group: str, artifact: str, version: str) -> Path | None:
    directory = cache / group / artifact / version
    if not directory.is_dir():
        return None
    expected = f"{artifact}-{version}.pom"
    matches = sorted(directory.rglob(expected))
    return matches[0] if matches else None


def read_declared_licenses(
    pom_path: Path,
    cache: Path,
    visited: set[tuple[str, str, str]] | None = None,
) -> tuple[list[dict[str, str | None]], str]:
    visited = visited or set()
    try:
        root = ET.parse(pom_path).getroot()
    except (ET.ParseError, OSError):
        return [], "pom-unreadable"

    licenses_node = child(root, "licenses")
    licenses: list[dict[str, str | None]] = []
    if licenses_node is not None:
        for item in licenses_node:
            if item.tag.rsplit("}", 1)[-1] != "license":
                continue
            licenses.append(
                {
                    "name": child_text(item, "name"),
                    "url": child_text(item, "url"),
                    "distribution": child_text(item, "distribution"),
                }
            )
    if licenses:
        return licenses, "declared"

    parent = child(root, "parent")
    if parent is not None:
        group = child_text(parent, "groupId")
        artifact = child_text(parent, "artifactId")
        version = child_text(parent, "version")
        if group and artifact and version:
            coordinate = (group, artifact, version)
            if coordinate not in visited:
                visited.add(coordinate)
                parent_pom = find_pom(cache, group, artifact, version)
                if parent_pom is not None:
                    inherited, status = read_declared_licenses(parent_pom, cache, visited)
                    if inherited:
                        return inherited, "inherited-from-parent"
                    if status == "pom-unreadable":
                        return [], status
    return [], "no-license-declaration"


def inspect_coordinate(cache: Path, coordinate: str) -> dict[str, Any]:
    parts = coordinate.strip().split(":")
    if len(parts) != 3 or not all(parts):
        raise ValueError(f"无效 Maven 坐标：{coordinate}")
    group, artifact, version = parts
    pom = find_pom(cache, group, artifact, version)
    if pom is None:
        return {
            "coordinate": coordinate,
            "status": "pom-not-found",
            "licenses": [],
            "pom_path": None,
        }
    licenses, status = read_declared_licenses(pom, cache)
    return {
        "coordinate": coordinate,
        "status": status,
        "licenses": licenses,
        "pom_path": str(pom),
    }


def build_report(cache: Path, coordinates: list[str]) -> dict[str, Any]:
    unique = sorted({item.strip() for item in coordinates if item.strip()})
    dependencies = [inspect_coordinate(cache, item) for item in unique]
    counts = {
        "total": len(dependencies),
        "declared": sum(item["status"] in {"declared", "inherited-from-parent"} for item in dependencies),
        "without_declaration": sum(item["status"] == "no-license-declaration" for item in dependencies),
        "pom_missing": sum(item["status"] == "pom-not-found" for item in dependencies),
        "pom_unreadable": sum(item["status"] == "pom-unreadable" for item in dependencies),
    }
    return {"summary": counts, "dependencies": dependencies}


def render_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# Mobibot Android 运行时依赖许可证清单",
        "",
        f"- 解析依赖数：{summary['total']}",
        f"- POM 声明或继承许可证：{summary['declared']}",
        f"- POM 未声明许可证：{summary['without_declaration']}",
        f"- 未找到 POM：{summary['pom_missing']}",
        f"- POM 无法解析：{summary['pom_unreadable']}",
        "",
        "| Maven 坐标 | POM 许可证声明 | 许可证名称 | 许可证 URL |",
        "|---|---|---|---|",
    ]
    for item in report["dependencies"]:
        names = "; ".join(
            license_item["name"] or "未提供名称"
            for license_item in item["licenses"]
        ) or "未声明"
        urls = "; ".join(
            license_item["url"] or "未提供 URL"
            for license_item in item["licenses"]
        ) or "—"
        lines.append(
            f"| {item['coordinate']} | {item['status']} | {names} | {urls} |"
        )
    lines.extend(
        [
            "",
            "注意：本报告只提取 Gradle 解析到的运行时 Maven POM 元数据；"
            "“未声明”或“未找到 POM”不代表该依赖没有许可证。"
            "该报告不是法律合规结论，正式发布前仍需人工核对上游许可证文本、"
            "NOTICE、源码包及 Chaquopy/Python 依赖的分发义务。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coordinates", type=Path, required=True)
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path.home() / ".gradle/caches/modules-2/files-2.1",
    )
    parser.add_argument("--markdown", type=Path, required=True)
    parser.add_argument("--json", dest="json_path", type=Path, required=True)
    args = parser.parse_args()

    coordinates = args.coordinates.read_text(encoding="utf-8").splitlines()
    report = build_report(args.cache, coordinates)
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.json_path.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text(render_markdown(report), encoding="utf-8")
    args.json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已生成 Android 运行时许可证元数据清单：{args.markdown}")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
