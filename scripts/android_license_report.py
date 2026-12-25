#!/usr/bin/env python3
"""从 Gradle 缓存的 Maven POM 生成 Android 运行时依赖许可证清单。"""

from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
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
    if not valid_coordinate([group, artifact, version]):
        return None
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
            declaration = {
                "name": child_text(item, "name"),
                "url": child_text(item, "url"),
                "distribution": child_text(item, "distribution"),
            }
            # Empty or distribution-only elements identify no actual license.
            if declaration["name"] or declaration["url"]:
                licenses.append(declaration)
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



_MAVEN_PART = re.compile(r"[A-Za-z0-9_.+-]+")
_GRADLE_TREE_ROW = re.compile(r"^\s*(?:\|\s*)*(?:\+---|\\---)\s+(.+)$")


def valid_coordinate(parts: list[str]) -> bool:
    return len(parts) == 3 and all(
        part not in {".", ".."} and _MAVEN_PART.fullmatch(part) for part in parts
    )


def parse_gradle_build_environment(content: str) -> list[str]:
    """Record resolved modules, not requested versions, constraints or failed rows."""
    coordinates: set[str] = set()
    for line in content.splitlines():
        row = _GRADLE_TREE_ROW.match(line)
        if row is None:
            continue
        entry = row.group(1).strip()
        if entry.endswith((" FAILED", " (c)", " (n)")):
            continue
        entry = entry.removesuffix(" (*)").strip()
        requested, separator, resolved = entry.partition(" -> ")
        requested_parts = requested.split(":")
        if separator:
            if ":" in resolved:
                parts = resolved.split(":")
            else:
                parts = requested_parts[:2] + [resolved]
        else:
            parts = requested_parts
        if not valid_coordinate(parts):
            continue
        version = parts[2]
        if version.lower() in {"unspecified", "latest.integration", "latest.release"} or version.endswith("+"):
            continue
        coordinates.add(":".join(parts))
    return sorted(coordinates)


def resolved_coordinate_requests(runtime: list[str], build_environment: str) -> list[str]:
    """One authoritative list for Maven POM prefetch and the license report."""
    coordinates = {line.strip() for line in runtime if line.strip()}
    for coordinate in coordinates:
        if not valid_coordinate(coordinate.split(":")):
            raise ValueError(f"无效 Maven 坐标：{coordinate}")
    coordinates.update(parse_gradle_build_environment(build_environment))
    return sorted(coordinates)


def inspect_coordinate(cache: Path, coordinate: str) -> dict[str, Any]:
    parts = coordinate.strip().split(":")
    if not valid_coordinate(parts):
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


def build_report(
    cache: Path,
    coordinates: list[str],
    build_environment: str | None = None,
) -> dict[str, Any]:
    unique = sorted({item.strip() for item in coordinates if item.strip()})
    dependencies = [inspect_coordinate(cache, item) for item in unique]
    counts = {
        "total": len(dependencies),
        "declared": sum(item["status"] in {"declared", "inherited-from-parent"} for item in dependencies),
        "without_declaration": sum(item["status"] == "no-license-declaration" for item in dependencies),
        "pom_missing": sum(item["status"] == "pom-not-found" for item in dependencies),
        "pom_unreadable": sum(item["status"] == "pom-unreadable" for item in dependencies),
    }
    report: dict[str, Any] = {"summary": counts, "dependencies": dependencies}
    if build_environment is not None:
        plugin_coordinates = parse_gradle_build_environment(build_environment)
        plugin_dependencies = [
            inspect_coordinate(cache, coordinate) for coordinate in plugin_coordinates
        ]
        report["build_plugin_summary"] = {
            "total": len(plugin_dependencies),
            "declared": sum(
                item["status"] in {"declared", "inherited-from-parent"}
                for item in plugin_dependencies
            ),
            "without_declaration": sum(
                item["status"] == "no-license-declaration"
                for item in plugin_dependencies
            ),
            "pom_missing": sum(
                item["status"] == "pom-not-found" for item in plugin_dependencies
            ),
            "pom_unreadable": sum(
                item["status"] == "pom-unreadable" for item in plugin_dependencies
            ),
        }
        report["build_plugins"] = plugin_dependencies
        report["build_environment_coordinates_found"] = bool(plugin_coordinates)
    return report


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

    if summary["total"] == 0:
        lines.extend(["", "注意：运行时依赖坐标为空，不能据此判断许可证覆盖完整。"])

    if "build_plugins" in report:
        plugin_summary = report["build_plugin_summary"]
        lines.extend(
            [
                "",
                "## Gradle 构建插件 classpath（buildEnvironment）",
                "",
                f"- 解析坐标数：{plugin_summary['total']}",
                f"- POM 声明或继承许可证：{plugin_summary['declared']}",
                f"- POM 未声明许可证：{plugin_summary['without_declaration']}",
                f"- 未找到 POM：{plugin_summary['pom_missing']}",
                f"- POM 无法解析：{plugin_summary['pom_unreadable']}",
                "",
                "| 构建插件依赖坐标 | POM 许可证声明 | 许可证名称 | 许可证 URL |",
                "|---|---|---|---|",
            ]
        )
        for item in report["build_plugins"]:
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
        if not report["build_environment_coordinates_found"]:
            lines.extend(
                [
                    "",
                    "注意：Gradle buildEnvironment 输出中未识别到 Maven 坐标；"
                    "这不表示没有构建插件依赖，需检查 Gradle 输出格式及插件解析方式。",
                ]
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
    parser.add_argument("--plugin-environment", type=Path)
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path.home() / ".gradle/caches/modules-2/files-2.1",
    )
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--json", dest="json_path", type=Path)
    parser.add_argument("--export-resolved-coordinates", type=Path)
    args = parser.parse_args()

    coordinates = args.coordinates.read_text(encoding="utf-8").splitlines()
    build_environment = (
        args.plugin_environment.read_text(encoding="utf-8", errors="replace")
        if args.plugin_environment is not None
        else None
    )
    if args.export_resolved_coordinates is not None:
        if args.markdown is not None or args.json_path is not None or build_environment is None:
            parser.error("导出预取坐标需提供构建插件依赖树，且不能同时生成报告")
        output = args.export_resolved_coordinates
        output.parent.mkdir(parents=True, exist_ok=True)
        requests = resolved_coordinate_requests(coordinates, build_environment)
        if not requests:
            raise ValueError("无有效 Maven 坐标，不能假定依赖为空")
        output.write_text("\n".join(requests) + "\n", encoding="utf-8")
        return 0
    if args.markdown is None or args.json_path is None:
        parser.error("生成报告必须同时提供 --markdown 和 --json")
    report = build_report(args.cache, coordinates, build_environment)
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.json_path.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text(render_markdown(report), encoding="utf-8")
    args.json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"已生成 Android 运行时许可证元数据清单：{args.markdown}")
    print(json.dumps(report["summary"], ensure_ascii=False))
    if "build_plugin_summary" in report:
        print("Gradle 构建插件许可证元数据：" + json.dumps(report["build_plugin_summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
