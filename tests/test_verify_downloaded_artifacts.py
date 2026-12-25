"""Actual local file hash verification of isolated distribution fixtures."""

import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path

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

    def test_oversized_report_is_rejected_before_parsing(self):
        path = self.root / "report.json"
        path.write_bytes(b"x" * (VERIFY.MAX_REPORT_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "超过"):
            VERIFY.load_report(path)


if __name__ == "__main__":
    unittest.main()
