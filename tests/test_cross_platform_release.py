"""Regression tests for cross-platform release candidate report pairing."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_cross_platform_release.py"
SPEC = importlib.util.spec_from_file_location("verify_cross_platform_release", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("无法加载跨平台发布校验脚本")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

COMMIT = "a" * 40
VERSION = "0.1.0"
CERT = "b" * 64


def android_report():
    return {
        "commit": COMMIT,
        "expected_version_verified": True,
        "expected_production_signer_verified": True,
        "apks": [
            {
                "variant": "developmentDebug",
                "version_code": 1,
                "version_name": VERSION,
                "apk_signature_verified": True,
                "signer_certificate_sha256": [CERT],
                "sha256": "c" * 64,
                "size_bytes": 100,
                "application_id": "com.mobibot.android",
            },
            {
                "variant": "productionRelease",
                "version_code": 1,
                "version_name": VERSION,
                "apk_signature_verified": True,
                "signer_certificate_sha256": [CERT],
                "sha256": "d" * 64,
                "size_bytes": 200,
                "application_id": "com.mobibot.android",
            },
        ],
    }


def windows_report():
    return {
        "component": "mobibot-desktop",
        "commit": COMMIT,
        "version": VERSION,
        "expected_release_signers_verified": True,
        "gui_smoke_verified": True,
        "authenticode_status": {
            "portable_executable": "Valid",
            "installer": "Valid",
        },
        "signer_certificate_sha256": {
            "portable_executable": CERT,
            "installer": CERT,
        },
        "portable": {"sha256": "e" * 64, "size_bytes": 300},
        "installer": {"sha256": "f" * 64, "size_bytes": 400},
    }


class CrossPlatformReleaseTests(unittest.TestCase):
    def test_accepts_matching_signed_reports(self):
        report = MODULE.verify_release_pair(android_report(), windows_report(), COMMIT, VERSION)
        self.assertTrue(report["release_candidate"])
        self.assertEqual(COMMIT, report["commit"])
        self.assertEqual(VERSION, report["version"])
        self.assertEqual("d" * 64, report["android"]["production_apk"]["sha256"])
        self.assertEqual("f" * 64, report["windows"]["installer"]["sha256"])

    def test_rejects_different_commits_and_versions(self):
        for platform in ("android", "windows"):
            with self.subTest(platform=platform):
                android, windows = android_report(), windows_report()
                (android if platform == "android" else windows)["commit"] = "9" * 40
                with self.assertRaisesRegex(ValueError, "提交"):
                    MODULE.verify_release_pair(android, windows, COMMIT, VERSION)
        with self.assertRaisesRegex(ValueError, "版本"):
            MODULE.verify_release_pair(android_report(), windows_report(), COMMIT, "0.1.1")

    def test_rejects_android_ci_test_signer_as_release_identity(self):
        report = android_report()
        report["ci_test_signer_verified"] = True
        report["expected_production_signer_verified"] = False
        with self.assertRaisesRegex(ValueError, "未验证预期生产签名证书"):
            MODULE.verify_release_pair(report, windows_report(), COMMIT, VERSION)

    def test_rejects_missing_or_unverified_android_signer(self):
        for mutate in (
            lambda report: report.update(expected_production_signer_verified=False),
            lambda report: report["apks"][1].update(apk_signature_verified=False),
            lambda report: report["apks"][1].update(signer_certificate_sha256=[]),
            lambda report: report["apks"][1].update(sha256="not-a-digest"),
            lambda report: report["apks"][1].update(size_bytes=0),
            lambda report: report["apks"][1].update(version_name="0.1.1"),
            lambda report: report["apks"][1].update(application_id="com.other.app"),
        ):
            with self.subTest(mutate=mutate):
                report = android_report()
                mutate(report)
                with self.assertRaises(ValueError):
                    MODULE.verify_release_pair(report, windows_report(), COMMIT, VERSION)

    def test_rejects_missing_or_unverified_windows_signer(self):
        for mutate in (
            lambda report: report.update(component="other"),
            lambda report: report.update(expected_release_signers_verified=False),
            lambda report: report.update(gui_smoke_verified=False),
            lambda report: report["authenticode_status"].update(installer="NotSigned"),
            lambda report: report["signer_certificate_sha256"].update(portable_executable="bad"),
            lambda report: report["portable"].update(sha256="bad"),
            lambda report: report["installer"].update(size_bytes=-1),
        ):
            with self.subTest(mutate=mutate):
                report = windows_report()
                mutate(report)
                with self.assertRaises(ValueError):
                    MODULE.verify_release_pair(android_report(), report, COMMIT, VERSION)

    def test_requires_exactly_one_production_variant(self):
        report = android_report()
        report["apks"].append(dict(report["apks"][1]))
        with self.assertRaisesRegex(ValueError, "productionRelease"):
            MODULE.verify_release_pair(report, windows_report(), COMMIT, VERSION)

    def test_cli_writes_manifest_only_after_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            android = root / "android.json"
            windows = root / "windows.json"
            output = root / "release.json"
            import json
            android.write_text(json.dumps(android_report()), encoding="utf-8")
            windows.write_text(json.dumps(windows_report()), encoding="utf-8")
            report = MODULE.verify_release_pair(
                MODULE._read_report(android, "Android"),
                MODULE._read_report(windows, "Windows"),
                COMMIT,
                VERSION,
            )
            output.write_text(json.dumps(report), encoding="utf-8")
            self.assertTrue(output.is_file())
            self.assertTrue(json.loads(output.read_text(encoding="utf-8"))["release_candidate"])


if __name__ == "__main__":
    unittest.main()
