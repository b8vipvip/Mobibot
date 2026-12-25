"""Actual local file hash verification of isolated distribution fixtures."""

import hashlib
import importlib.util
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_downloaded_artifacts.py"
SPEC = importlib.util.spec_from_file_location("verify_downloaded_artifacts", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("无法加载下载产物校验脚本")
VERIFY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFY)

COMMIT = "a" * 40


class VerifyDownloadedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def file_record(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return path, {
            "file": name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()
        }

    def windows(self):
        portable, p = self.file_record("Mobibot-Windows-x64.zip", b"portable")
        setup, s = self.file_record("Mobibot-Setup-x64.exe", b"installer")
        return {"component": "mobibot-desktop", "commit": COMMIT, "portable": p, "installer": s}, [
            portable, setup
        ]

    def test_matches_windows_bytes_against_report(self):
        report, paths = self.windows()
        result = VERIFY.verify_downloaded(report, "windows", COMMIT, paths)
        self.assertEqual("verified", result["integrity_against_supplied_report"])
        self.assertEqual(2, len(result["files"]))

    def test_later_evidence_cannot_accept_changed_hashed_installer(self):
        report, paths = self.windows()

        def later_evidence(*args):
            paths[1].write_bytes(b"tampered!")
            os.utime(paths[1], (100, 100))
            return "fixture_evidence"

        with patch.object(VERIFY, "verify_ci_evidence", side_effect=later_evidence):
            with self.assertRaisesRegex(ValueError, "核验期间发生变化"):
                VERIFY.verify_downloaded(report, "windows", COMMIT, paths, require_ci_evidence=True)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO not supported")
    def test_report_fifo_is_rejected_before_read(self):
        path = self.root / "report.json"
        os.mkfifo(path)
        with self.assertRaisesRegex(ValueError, "文件类型"):
            VERIFY.load_report(path)

    def test_detects_same_size_replacement_and_wrong_commit(self):
        report, paths = self.windows()
        paths[0].write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            VERIFY.verify_downloaded(report, "windows", COMMIT, paths)
        with self.assertRaisesRegex(ValueError, "提交"):
            VERIFY.verify_downloaded(report, "windows", "b" * 40, paths)

    def test_missing_extra_and_duplicate_selected_paths_fail(self):
        report, paths = self.windows()
        extra, _ = self.file_record("extra", b"x")
        for selected in [paths[:1], [*paths, extra], [*paths, paths[0]]]:
            with self.subTest(paths=selected):
                with self.assertRaisesRegex(ValueError, "缺失、重复"):
                    VERIFY.verify_downloaded(report, "windows", COMMIT, selected)

    def test_report_cannot_supply_arbitrary_paths_or_boolean_sizes(self):
        report, paths = self.windows()
        report["portable"]["file"] = "../outside.zip"
        with self.assertRaisesRegex(ValueError, "文件名"):
            VERIFY.verify_downloaded(report, "windows", COMMIT, paths)
        report["portable"]["file"] = paths[0].name
        report["portable"]["size_bytes"] = True
        with self.assertRaisesRegex(ValueError, "大小"):
            VERIFY.verify_downloaded(report, "windows", COMMIT, paths)

    def test_matches_development_and_production_apk_bytes(self):
        dev, d = self.file_record("dev.apk", b"dev")
        prod, p = self.file_record("prod.apk", b"prod")
        report = {
            "commit": COMMIT,
            "apks": [
                {**d, "variant": "developmentDebug"},
                {**p, "variant": "productionRelease"},
            ],
        }
        result = VERIFY.verify_downloaded(report, "android", COMMIT, [dev, prod])
        self.assertEqual(2, len(result["files"]))
        report["apks"][1]["variant"] = "developmentDebug"
        with self.assertRaisesRegex(ValueError, "变体"):
            VERIFY.verify_downloaded(report, "android", COMMIT, [dev, prod])

    def test_windows_strict_receipts_bind_to_actual_downloaded_exe(self):
        report, paths = self.windows()
        executable = b"fixture"
        with zipfile.ZipFile(paths[0], "w") as archive:
            archive.writestr("Mobibot/Mobibot.exe", executable)
        report["portable"].update(
            size_bytes=paths[0].stat().st_size,
            sha256=hashlib.sha256(paths[0].read_bytes()).hexdigest(),
        )
        with self.assertRaisesRegex(ValueError, "缺少"):
            VERIFY.verify_downloaded(
                report, "windows", COMMIT, paths, require_ci_evidence=True,
            )
        report["gui_smoke_verified"] = True
        report["gui_smoke_evidence"] = [
            {
                "stage": stage, "commit": COMMIT, "exit_code": 0,
                "application_receipt_verified": True,
                "executable_size": len(executable),
                "executable_sha256": hashlib.sha256(executable).hexdigest(),
            }
            for stage in ["built", "portable", "installed"]
        ]
        result = VERIFY.verify_downloaded(
            report, "windows", COMMIT, paths, require_ci_evidence=True,
        )
        self.assertEqual(
            "windows_gui_receipts_bound_to_downloaded_executable",
            result["ci_evidence_against_supplied_report"],
        )
        report["gui_smoke_evidence"][-1]["executable_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            VERIFY.verify_downloaded(
                report, "windows", COMMIT, paths, require_ci_evidence=True,
            )
        report["gui_smoke_evidence"].pop()
        with self.assertRaisesRegex(ValueError, "不完整"):
            VERIFY.verify_downloaded(
                report, "windows", COMMIT, paths, require_ci_evidence=True,
            )

    def test_android_strict_evidence_requires_expected_versions(self):
        dev, d = self.file_record("dev.apk", b"dev")
        prod, p = self.file_record("prod.apk", b"prod")
        report = {
            "commit": COMMIT,
            "apks": [
                {**item, "variant": variant, "application_id": "com.mobibot.android",
                 "version_code": 2, "version_name": "0.1.1-test"}
                for item, variant in [(d, "developmentDebug"), (p, "productionRelease")]
            ],
        }
        with self.assertRaisesRegex(ValueError, "需明确"):
            VERIFY.verify_downloaded(report, "android", COMMIT, [dev, prod],
                                      require_ci_evidence=True)
        with self.assertRaisesRegex(ValueError, "证据与预期"):
            VERIFY.verify_downloaded(report, "android", COMMIT, [dev, prod],
                                      require_ci_evidence=True, expected_version_code=2,
                                      expected_version_name="0.1.1-test")
        report["expected_version_verified"] = True
        result = VERIFY.verify_downloaded(
            report, "android", COMMIT, [dev, prod], require_ci_evidence=True,
            expected_version_code=2, expected_version_name="0.1.1-test",
        )
        self.assertEqual(
            "android_expected_version_verified_against_report",
            result["ci_evidence_against_supplied_report"],
        )
        with self.assertRaisesRegex(ValueError, "不一致"):
            VERIFY.verify_downloaded(
                report, "android", COMMIT, [dev, prod], require_ci_evidence=True,
                expected_version_code=3, expected_version_name="0.1.1-test",
            )

    def test_rejects_casefolded_filename_collision(self):
        report, _ = self.windows()
        report["installer"]["file"] = report["portable"]["file"].upper()
        with self.assertRaisesRegex(ValueError, "重复"):
            VERIFY.expected_artifacts(report, "windows")

    def test_windows_license_inventory_identity_matches_only_verified_portable(self):
        report, paths = self.windows()
        inventory = {
            "component": "mobibot-desktop-windows-license-inventory",
            "commit": COMMIT, "portable": dict(report["portable"]),
        }
        result = VERIFY.verify_downloaded(
            report, "windows", COMMIT, paths, license_inventory=inventory,
        )
        self.assertEqual("identity_matched_to_verified_distribution",
                         result["license_inventory_identity"])
        for bad in (
            dict(inventory, commit="b" * 40),
            dict(inventory, component="mobibot-android-embedded-python-license-inventory"),
            dict(inventory, portable=dict(inventory["portable"], sha256="0" * 64)),
            dict(inventory, portable=dict(inventory["portable"], size_bytes=True)),
        ):
            with self.assertRaisesRegex(ValueError, "许可证材料盘点"):
                VERIFY.verify_downloaded(
                    report, "windows", COMMIT, paths, license_inventory=bad,
                )

    def test_android_license_inventory_requires_both_exact_variants(self):
        dev, d = self.file_record("dev.apk", b"dev")
        prod, p = self.file_record("prod.apk", b"prod")
        report = {"commit": COMMIT, "apks": [
            dict(d, variant="developmentDebug"), dict(p, variant="productionRelease"),
        ]}
        inventory = {
            "component": "mobibot-android-embedded-python-license-inventory",
            "commit": COMMIT, "apks": [dict(row) for row in report["apks"]],
        }
        result = VERIFY.verify_downloaded(
            report, "android", COMMIT, [dev, prod], license_inventory=inventory,
        )
        self.assertEqual("identity_matched_to_verified_distribution",
                         result["license_inventory_identity"])
        for bad_rows in (
            inventory["apks"][:1],
            [inventory["apks"][0], inventory["apks"][0]],
            [dict(inventory["apks"][0], file="prod.apk"), inventory["apks"][1]],
            [dict(inventory["apks"][0], variant="productionRelease"),
             dict(inventory["apks"][1], variant="developmentDebug")],
        ):
            with self.assertRaisesRegex(ValueError, "许可证材料盘点"):
                VERIFY.verify_downloaded(
                    report, "android", COMMIT, [dev, prod],
                    license_inventory=dict(inventory, apks=bad_rows),
                )

    def test_release_windows_requires_actual_build_version_and_pinned_report_signers(self):
        report, paths = self.windows()
        executable = b"fixture"
        with zipfile.ZipFile(paths[0], "w") as archive:
            archive.writestr("Mobibot/Mobibot.exe", executable)
            archive.writestr("Mobibot/BUILD_INFO.txt", f"版本：0.1.1\n构建提交：{COMMIT}\n")
        report["portable"].update(
            size_bytes=paths[0].stat().st_size,
            sha256=hashlib.sha256(paths[0].read_bytes()).hexdigest(),
        )
        report.update(version="0.1.1", gui_smoke_verified=True)
        report["gui_smoke_evidence"] = [
            {"stage": stage, "commit": COMMIT, "exit_code": 0,
             "application_receipt_verified": True, "executable_size": len(executable),
             "executable_sha256": hashlib.sha256(executable).hexdigest()}
            for stage in ["built", "portable", "installed"]
        ]
        opts = dict(require_ci_evidence=True, expected_windows_version="0.1.1",
                    require_release_signing_evidence=True,
                    expected_windows_portable_signer="b" * 64,
                    expected_windows_installer_signer="c" * 64)
        with self.assertRaisesRegex(ValueError, "签名证据"):
            VERIFY.verify_downloaded(report, "windows", COMMIT, paths, **opts)
        report.update(expected_release_signers_verified=True,
                      authenticode_status={"portable_executable": "Valid", "installer": "Valid"},
                      signer_certificate_sha256={
                          "portable_executable": "b" * 64, "installer": "c" * 64
                      })
        result = VERIFY.verify_downloaded(report, "windows", COMMIT, paths, **opts)
        self.assertEqual(result["release_signing_evidence_against_supplied_report"],
                         "windows_reported_release_signers_match")
        with self.assertRaisesRegex(ValueError, "版本"):
            VERIFY.verify_downloaded(report, "windows", COMMIT, paths,
                                       **dict(opts, expected_windows_version="0.1.2"))
        with self.assertRaisesRegex(ValueError, "证书"):
            VERIFY.verify_downloaded(report, "windows", COMMIT, paths,
                                       **dict(opts, expected_windows_installer_signer="d" * 64))
        # A conflicting inner version cannot be hidden by a newly hashed report.
        with zipfile.ZipFile(paths[0], "w") as archive:
            archive.writestr("Mobibot/Mobibot.exe", executable)
            archive.writestr(
                "Mobibot/BUILD_INFO.txt",
                f"版本：0.1.1\n版本：0.1.0\n构建提交：{COMMIT}\n",
            )
        report["portable"].update(size_bytes=paths[0].stat().st_size,
                                  sha256=hashlib.sha256(paths[0].read_bytes()).hexdigest())
        with self.assertRaisesRegex(ValueError, "包内实际版本"):
            VERIFY.verify_downloaded(report, "windows", COMMIT, paths, **opts)

    def test_release_android_requires_production_signature_and_exact_pins(self):
        dev, d = self.file_record("dev.apk", b"dev")
        prod, p = self.file_record("prod.apk", b"prod")
        report = {"commit": COMMIT, "expected_version_verified": True,
                  "expected_production_signer_verified": False,
                  "apks": [{**item, "variant": variant, "application_id": "com.mobibot.android",
                             "version_code": 2, "version_name": "0.1.1",
                             "apk_signature_verified": False, "signer_certificate_sha256": []}
                            for item, variant in [
                                (d, "developmentDebug"), (p, "productionRelease")
                            ]]}
        opts = dict(require_ci_evidence=True, expected_version_code=2,
                    expected_version_name="0.1.1", require_release_signing_evidence=True,
                    expected_android_production_signers=["d" * 64])
        with self.assertRaisesRegex(ValueError, "生产签名"):
            VERIFY.verify_downloaded(report, "android", COMMIT, [dev, prod], **opts)
        report["expected_production_signer_verified"] = True
        report["apks"][1].update(apk_signature_verified=True, signer_certificate_sha256=["d" * 64])
        result = VERIFY.verify_downloaded(report, "android", COMMIT, [dev, prod], **opts)
        self.assertEqual(result["release_signing_evidence_against_supplied_report"],
                         "android_reported_release_signers_match")
        report["apks"][1]["signer_certificate_sha256"].append("e" * 64)
        with self.assertRaisesRegex(ValueError, "生产签名"):
            VERIFY.verify_downloaded(report, "android", COMMIT, [dev, prod], **opts)

    def test_report_parser_rejects_duplicate_keys_and_nonfinite_values(self):
        path = self.root / "report.json"
        path.write_text('{"commit":"old","co\\u006dmit":"new"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重复"):
            VERIFY.load_report(path)
        path.write_text('{"version":NaN}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "非有限"):
            VERIFY.load_report(path)

    def test_oversized_report_is_rejected_before_parsing(self):
        path = self.root / "report.json"
        path.write_bytes(b"x" * (VERIFY.MAX_REPORT_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "超过"):
            VERIFY.load_report(path)


if __name__ == "__main__":
    unittest.main()
