"""Regression checks for actual distribution ZIP completeness and provenance."""

import hashlib
import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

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
        self.assertIsNone(report["signer_certificate_sha256"]["installer"])
        self.assertFalse(report["expected_release_signers_verified"])
        self.assertFalse(report["gui_smoke_verified"])
        for key, path in (("portable", self.portable), ("installer", self.installer)):
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), report[key]["sha256"])
            self.assertEqual(path.stat().st_size, report[key]["size_bytes"])

    def write_smoke_evidence(self) -> list[Path]:
        result = []
        for phase in ("built", "portable", "installed"):
            path = self.root / f"{phase}.json"
            path.write_text(json.dumps({
                "stage": phase,
                "commit": COMMIT,
                "executable_size": len(b"app"),
                "executable_sha256": hashlib.sha256(b"app").hexdigest(),
                "exit_code": 0,
                "application_receipt_verified": True,
            }), encoding="utf-8")
            result.append(path)
        return result

    def test_gui_evidence_binds_all_stages_to_actual_portable_executable(self) -> None:
        self.write_portable()
        evidence = self.write_smoke_evidence()
        report = build_report(
            self.portable, self.installer, VERSION, COMMIT, "NotSigned", "NotSigned",
            smoke_evidence=evidence,
        )
        self.assertTrue(report["gui_smoke_verified"])
        self.assertEqual(
            ["built", "portable", "installed"],
            [item["stage"] for item in report["gui_smoke_evidence"]],
        )

    def test_gui_evidence_rejects_incomplete_duplicate_and_stale_receipts(self) -> None:
        self.write_portable()
        evidence = self.write_smoke_evidence()
        for receipts in (evidence[:-1], evidence[:2] + evidence[:1]):
            with self.assertRaisesRegex(ValueError, "GUI smoke"):
                build_report(self.portable, self.installer, VERSION, COMMIT,
                             "NotSigned", "NotSigned", smoke_evidence=receipts)
        for key, value in (
            ("commit", "b" * 40), ("executable_sha256", "0" * 64),
            ("executable_size", 4), ("exit_code", 1), ("application_receipt_verified", False),
            ("exit_code", False), ("application_receipt_verified", 1),
        ):
            with self.subTest(key=key, value=value):
                evidence = self.write_smoke_evidence()
                data = json.loads(evidence[-1].read_text(encoding="utf-8"))
                data[key] = value
                evidence[-1].write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "GUI smoke"):
                    build_report(self.portable, self.installer, VERSION, COMMIT,
                                 "NotSigned", "NotSigned", smoke_evidence=evidence)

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

    def test_rejects_ambiguous_windows_paths_before_extraction(self) -> None:
        unsafe = [
            "../outside.txt", "/absolute.txt", "Other/file.txt",
            "Mobibot/../outside.txt",
            "Mobibot/a.txt:stream", "Mobibot/runtime./bad.txt",
            "Mobibot/CON.txt", "Mobibot/runtime /bad.txt",
            "Mobibot/RUNTIME/other.txt", "Mobibot/Mobibot.exe/child",
        ]
        for name in unsafe:
            with self.subTest(name=name):
                self.write_portable()
                with zipfile.ZipFile(self.portable, "a") as archive:
                    archive.writestr(name, b"fixture")
                with self.assertRaises(ValueError):
                    REPORT.check_portable_before_extraction(self.portable)

    def test_rejects_raw_backslash_in_zip_directory_on_every_host(self) -> None:
        self.write_portable()
        with zipfile.ZipFile(self.portable, "a") as archive:
            archive.writestr("Mobibot/a/b.txt", b"fixture")
        # ZipInfo normalizes the host separator when writing on Windows; create
        # the same raw local-header/central-directory name on all platforms.
        original = self.portable.read_bytes()
        raw_name = b"Mobibot/a/b.txt"
        self.assertEqual(2, original.count(raw_name))
        self.portable.write_bytes(original.replace(raw_name, b"Mobibot/a\\b.txt"))
        with zipfile.ZipFile(self.portable) as archive:
            self.assertTrue(any(info.orig_filename == "Mobibot/a\\b.txt"
                                for info in archive.infolist()))
        with self.assertRaisesRegex(ValueError, "不安全"):
            REPORT.check_portable_before_extraction(self.portable)

    def test_rejects_special_file_without_extracting(self) -> None:
        self.write_portable()
        with zipfile.ZipFile(self.portable, "a") as archive:
            info = zipfile.ZipInfo("Mobibot/link")
            info.create_system = 3
            info.external_attr = 0o120777 << 16
            archive.writestr(info, "fixture")
        with self.assertRaisesRegex(ValueError, "特殊文件"):
            REPORT.check_portable_before_extraction(self.portable)

    def test_accepts_explicit_and_implicit_directories_in_any_order(self) -> None:
        self.write_portable()
        with zipfile.ZipFile(self.portable, "a") as archive:
            archive.writestr("Mobibot/", b"")
            archive.writestr("Mobibot/runtime/", b"")
        REPORT.check_portable_before_extraction(self.portable)
        self.report()

    def test_portable_reports_and_enforces_pre_extraction_budgets(self) -> None:
        self.write_portable()
        with zipfile.ZipFile(self.portable) as archive:
            records = archive.infolist()
            expected_total = sum(row.file_size for row in records)
            expected_largest = max(row.file_size for row in records)
            self.assertEqual({"entry_count": len(records), "uncompressed_bytes": expected_total,
                              "largest_file_bytes": expected_largest},
                             REPORT.check_portable_layout(archive))
        self.assertEqual(expected_total, self.report()["portable_layout"]["uncompressed_bytes"])
        for name, limit, message in [
            ("MAX_PORTABLE_ENTRIES", len(records) - 1, "条目数量"),
            ("MAX_PORTABLE_FILE_BYTES", expected_largest - 1, "大小无效"),
            ("MAX_PORTABLE_TOTAL_BYTES", expected_total - 1, "总大小"),
        ]:
            with self.subTest(name=name), patch.object(REPORT, name, limit):
                with self.assertRaisesRegex(ValueError, message):
                    REPORT.check_portable_before_extraction(self.portable)

    def test_rejects_directory_data_and_unsupported_compression_before_extraction(self) -> None:
        self.write_portable()
        with zipfile.ZipFile(self.portable, "a") as archive:
            archive.writestr("Mobibot/data/", b"unexpected")
        with self.assertRaisesRegex(ValueError, "大小无效"):
            REPORT.check_portable_before_extraction(self.portable)
        self.write_portable()
        with zipfile.ZipFile(self.portable, "a") as archive:
            archive.writestr("Mobibot/unsupported.txt", b"fixture", compress_type=zipfile.ZIP_BZIP2)
        with self.assertRaisesRegex(ValueError, "压缩方式"):
            REPORT.check_portable_before_extraction(self.portable)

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


    def test_signed_report_requires_actual_certificate_evidence(self) -> None:
        self.write_portable()
        with self.assertRaisesRegex(ValueError, "证书指纹"):
            build_report(self.portable, self.installer, VERSION, COMMIT, "Valid", "NotSigned")

    def test_expected_release_signer_pair_must_match_valid_actual_signatures(self) -> None:
        self.write_portable()
        report = build_report(
            self.portable, self.installer, VERSION, COMMIT, "Valid", "Valid",
            "a" * 64, "b" * 64, "A" * 64, "b" * 64,
        )
        self.assertTrue(report["expected_release_signers_verified"])
        self.assertEqual("a" * 64, report["signer_certificate_sha256"]["portable_executable"])
        with self.assertRaisesRegex(ValueError, "不匹配"):
            build_report(
                self.portable, self.installer, VERSION, COMMIT, "Valid", "HashMismatch",
                "a" * 64, "b" * 64, "a" * 64, "b" * 64,
            )
        with self.assertRaisesRegex(ValueError, "不匹配"):
            build_report(
                self.portable, self.installer, VERSION, COMMIT, "Valid", "Valid",
                "a" * 64, "b" * 64, "b" * 64, "b" * 64,
            )

    def test_ci_self_signed_artifacts_are_reported_separately_from_release_signing(self) -> None:
        self.write_portable()
        report = build_report(
            self.portable, self.installer, VERSION, COMMIT, "UnknownError", "UnknownError",
            "a" * 64, "a" * 64, "A" * 64, "a" * 64,
            allow_untrusted_test_signatures=True,
        )
        self.assertTrue(report["ci_test_signers_verified"])
        self.assertFalse(report["expected_release_signers_verified"])
        with self.assertRaisesRegex(ValueError, "签名状态或证书身份"):
            build_report(
                self.portable, self.installer, VERSION, COMMIT, "UnknownError", "UnknownError",
                "a" * 64, "b" * 64, "a" * 64, "a" * 64,
                allow_untrusted_test_signatures=True,
            )
        with self.assertRaisesRegex(ValueError, "不匹配"):
            build_report(
                self.portable, self.installer, VERSION, COMMIT, "UnknownError", "UnknownError",
                "a" * 64, "a" * 64, "a" * 64, "a" * 64,
            )

    def test_release_gate_rejects_partial_or_malformed_expected_identity(self) -> None:
        self.write_portable()
        with self.assertRaisesRegex(ValueError, "同时提供"):
            build_report(
                self.portable, self.installer, VERSION, COMMIT, "Valid", "Valid",
                "a" * 64, "b" * 64, "a" * 64,
            )
        with self.assertRaisesRegex(ValueError, "格式"):
            build_report(
                self.portable, self.installer, VERSION, COMMIT, "Valid", "Valid",
                "a" * 64, "b" * 64, "invalid", "b" * 64,
            )


if __name__ == "__main__":
    unittest.main()
