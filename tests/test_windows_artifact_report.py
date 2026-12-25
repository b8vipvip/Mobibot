"""Regression checks for actual distribution ZIP completeness and provenance."""

import hashlib
import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "windows_artifact_report.py"
SCRIPT_SPEC = importlib.util.spec_from_file_location("windows_artifact_report", SCRIPT_PATH)
if SCRIPT_SPEC is None or SCRIPT_SPEC.loader is None:
    raise RuntimeError("无法加载 Windows 分发报告脚本")
REPORT = importlib.util.module_from_spec(SCRIPT_SPEC)
SCRIPT_SPEC.loader.exec_module(REPORT)
build_report = REPORT.build_report

VERSION = "0.1.0"
COMMIT = "a" * 40


class WindowsArtifactReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.portable = self.root / "Mobibot-Windows-x64.zip"
        self.installer = self.root / "Mobibot-Setup-x64.exe"
        self.installer.write_bytes(b"MZsample")

    def write_portable(
        self, *, include_runtime: bool = True, commit: str = COMMIT, collision: bool = False
    ) -> None:
        with zipfile.ZipFile(self.portable, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("Mobibot/Mobibot.exe", b"app")
            if include_runtime:
                archive.writestr("Mobibot/runtime/python.exe", b"unique-runtime-bytes")
            archive.writestr(
                "Mobibot/BUILD_INFO.txt", f"版本：{VERSION}\n构建提交：{commit}\n"
            )
            if collision:
                archive.writestr("Mobibot/MOBIBOT.exe", b"replacement")

    def report(self) -> dict:
        return build_report(
            self.portable, self.installer, VERSION, COMMIT, "NotSigned", "NotSigned"
        )

    def test_hashes_real_distribution_files_and_keeps_signature_status(self) -> None:
        self.write_portable()
        report = self.report()
        self.assertEqual(COMMIT, report["commit"])
        self.assertEqual(VERSION, report["version"])
        self.assertEqual("NotSigned", report["authenticode_status"]["installer"])
        for key, path in (("portable", self.portable), ("installer", self.installer)):
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), report[key]["sha256"])
            self.assertEqual(path.stat().st_size, report[key]["size_bytes"])

    def test_rejects_missing_runtime(self) -> None:
        self.write_portable(include_runtime=False)
        with self.assertRaisesRegex(ValueError, "runtime/python.exe"):
            self.report()

    def test_rejects_stale_build_commit(self) -> None:
        self.write_portable(commit="b" * 40)
        with self.assertRaisesRegex(ValueError, "提交"):
            self.report()

    def test_rejects_case_collisions(self) -> None:
        self.write_portable(collision=True)
        with self.assertRaisesRegex(ValueError, "大小写"):
            self.report()

    def test_rejects_corrupt_payload_despite_zip_directory(self) -> None:
        self.write_portable()
        self.portable.write_bytes(
            self.portable.read_bytes().replace(b"unique-runtime-bytes", b"broken-runtime-bytes")
        )
        with self.assertRaisesRegex(ValueError, "CRC"):
            self.report()

    def test_rejects_empty_or_wrong_installer(self) -> None:
        self.write_portable()
        self.installer.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "为空"):
            self.report()
        self.installer.write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "Windows"):
            self.report()


if __name__ == "__main__":
    unittest.main()
