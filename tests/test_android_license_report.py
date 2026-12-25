from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "android_license_report.py"
SCRIPT_SPEC = importlib.util.spec_from_file_location("android_license_report", SCRIPT_PATH)
if SCRIPT_SPEC is None or SCRIPT_SPEC.loader is None:
    raise RuntimeError("无法加载许可证报告脚本")
LICENSE_REPORT = importlib.util.module_from_spec(SCRIPT_SPEC)
SCRIPT_SPEC.loader.exec_module(LICENSE_REPORT)
build_report = LICENSE_REPORT.build_report
render_markdown = LICENSE_REPORT.render_markdown


class AndroidLicenseReportTests(unittest.TestCase):
    def write_pom(self, cache: Path, group: str, artifact: str, version: str, xml: str) -> None:
        directory = cache / group / artifact / version / "hash"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{artifact}-{version}.pom").write_text(xml, encoding="utf-8")

    def test_reports_declared_inherited_missing_and_unavailable_licenses(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            self.write_pom(
                cache,
                "com.example",
                "parent",
                "1.0",
                """<project><licenses><license>
                <name>Apache License, Version 2.0</name>
                <url>https://www.apache.org/licenses/LICENSE-2.0.txt</url>
                </license></licenses></project>""",
            )
            self.write_pom(
                cache,
                "com.example",
                "child",
                "1.0",
                """<project><parent>
                <groupId>com.example</groupId><artifactId>parent</artifactId><version>1.0</version>
                </parent></project>""",
            )
            self.write_pom(
                cache,
                "com.example",
                "unknown",
                "1.0",
                "<project><modelVersion>4.0.0</modelVersion></project>",
            )

            report = build_report(
                cache,
                [
                    "com.example:child:1.0",
                    "com.example:unknown:1.0",
                    "com.example:missing:2.0",
                ],
            )

            self.assertEqual(
                {
                    "total": 3,
                    "declared": 1,
                    "without_declaration": 1,
                    "pom_missing": 1,
                    "pom_unreadable": 0,
                },
                report["summary"],
            )
            inherited = next(
                item for item in report["dependencies"]
                if item["coordinate"] == "com.example:child:1.0"
            )
            self.assertEqual("inherited-from-parent", inherited["status"])
            self.assertEqual(
                "Apache License, Version 2.0",
                inherited["licenses"][0]["name"],
            )

            markdown = render_markdown(report)
            self.assertIn("com.example:child:1.0", markdown)
            self.assertIn("Apache License, Version 2.0", markdown)
            self.assertIn("未找到 POM", markdown)
            self.assertIn("不是法律合规结论", markdown)

    def test_empty_license_elements_do_not_count_as_declared(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            self.write_pom(
                cache, "com.example", "empty", "1.0",
                "<project><licenses><license/><license>"
                "<distribution>repo</distribution></license></licenses></project>",
            )
            report = build_report(cache, ["com.example:empty:1.0"])
            self.assertEqual(0, report["summary"]["declared"])
            self.assertEqual(1, report["summary"]["without_declaration"])

    def test_runtime_rows_precede_plugin_table(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            report = build_report(
                cache,
                ["com.example:runtime:1.0"],
                "+--- com.example:plugin:1.0",
            )
            markdown = render_markdown(report)
            self.assertLess(
                markdown.index("| com.example:runtime:1.0 |"),
                markdown.index("## Gradle 构建插件"),
            )
            self.assertGreater(
                markdown.index("| com.example:plugin:1.0 |"),
                markdown.index("## Gradle 构建插件"),
            )

    def test_empty_runtime_report_explicitly_warns_about_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report = build_report(Path(directory), [])
            self.assertIn("运行时依赖坐标为空", render_markdown(report))

    def test_deduplicates_coordinates_and_rejects_invalid_entries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            self.write_pom(
                cache,
                "com.example",
                "demo",
                "1.0",
                """<project><licenses><license><name>MIT</name></license>
                </licenses></project>""",
            )

            report = build_report(
                cache,
                ["com.example:demo:1.0", "com.example:demo:1.0", ""],
            )
            self.assertEqual(1, report["summary"]["total"])
            with self.assertRaisesRegex(ValueError, "无效 Maven 坐标"):
                LICENSE_REPORT.inspect_coordinate(cache, "not-a-coordinate")


    def test_parses_resolved_gradle_build_environment_coordinates(self) -> None:
        output = """
        Root project 'MobibotAndroid'
        classpath
        +--- com.android.tools.build:gradle:8.13.2
        |    +--- org.jetbrains.kotlin:kotlin-gradle-plugin:2.2.20
        +--- com.example:conflict:1.0 -> 2.0
        \\--- com.example:conflict:1.0 -> 2.0
        """
        self.assertEqual(
            [
                "com.android.tools.build:gradle:8.13.2",
                "com.example:conflict:2.0",
                "org.jetbrains.kotlin:kotlin-gradle-plugin:2.2.20",
            ],
            LICENSE_REPORT.parse_gradle_build_environment(output),
        )

    def test_resolved_substitutions_and_unresolved_rows(self) -> None:
        output = """
        +--- old.group:old-artifact:1.0 -> new.group:new-artifact:2.1
        +--- com.example:no-version -> 4.0
        +--- com.example:range:[1.0,3.0] -> 2.0
        +--- com.example:strict:{strictly 1.0} -> 1.0
        +--- com.example:constraint:7.0 (c)
        +--- com.example:failed:9.0 FAILED
        +--- com.example:dynamic:1.+
        +--- project :other
        \\--- com.example:resolved:1.0 (*)
        warning: misleading.group:module:9.0
        """
        self.assertEqual(
            [
                "com.example:no-version:4.0", "com.example:range:2.0",
                "com.example:resolved:1.0", "com.example:strict:1.0",
                "new.group:new-artifact:2.1",
            ],
            LICENSE_REPORT.parse_gradle_build_environment(output),
        )

    def test_rejects_non_coordinate_path_components(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for coordinate in ("../x:a:1.0", "example:..:1.0", "example:a:/tmp"):
                with self.subTest(coordinate=coordinate), self.assertRaises(ValueError):
                    LICENSE_REPORT.inspect_coordinate(Path(directory), coordinate)

    def test_prefetch_and_report_share_resolved_coordinates(self) -> None:
        runtime = ["com.example:runtime:1.0", "com.example:runtime:1.0", ""]
        plugin_tree = (
            "+--- old.group:old-plugin:1.0 -> actual.group:plugin:2.0\n"
            "+--- com.example:runtime:1.0\n"
            "+--- com.example:failed:3.0 FAILED\n"
        )
        requests = LICENSE_REPORT.resolved_coordinate_requests(runtime, plugin_tree)
        self.assertEqual(["actual.group:plugin:2.0", "com.example:runtime:1.0"], requests)
        with tempfile.TemporaryDirectory() as directory:
            report = build_report(Path(directory), runtime, plugin_tree)
        coordinates = {
            row["coordinate"] for row in report["dependencies"] + report["build_plugins"]
        }
        self.assertEqual(set(requests), coordinates)
        with self.assertRaisesRegex(ValueError, "无效 Maven 坐标"):
            LICENSE_REPORT.resolved_coordinate_requests(["../bad:a:1"], plugin_tree)

    def test_includes_build_plugin_dependencies_in_report_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            self.write_pom(
                cache,
                "com.example",
                "gradle-plugin",
                "1.0",
                "<project><licenses><license><name>Apache-2.0</name></license></licenses></project>",
            )
            report = build_report(
                cache,
                [],
                "+--- com.example:gradle-plugin:1.0\n",
            )
            self.assertEqual(1, report["build_plugin_summary"]["total"])
            self.assertEqual("declared", report["build_plugins"][0]["status"])
            self.assertIn("Gradle 构建插件 classpath", render_markdown(report))
            self.assertIn("com.example:gradle-plugin:1.0", render_markdown(report))


if __name__ == "__main__":
    unittest.main()
