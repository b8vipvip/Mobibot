from __future__ import annotations

import hashlib
import importlib.util
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "android_apk_report.py"
SCRIPT_SPEC = importlib.util.spec_from_file_location("android_apk_report", SCRIPT_PATH)
if SCRIPT_SPEC is None or SCRIPT_SPEC.loader is None:
    raise RuntimeError("无法加载 APK 报告脚本")
APK_REPORT = importlib.util.module_from_spec(SCRIPT_SPEC)
SCRIPT_SPEC.loader.exec_module(APK_REPORT)
inspect_apk = APK_REPORT.inspect_apk
render_markdown = APK_REPORT.render_markdown


class AndroidApkReportTests(unittest.TestCase):
    def test_inspects_size_hash_dex_assets_and_each_native_abi(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            apk = Path(directory) / "sample.apk"
            with zipfile.ZipFile(apk, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("AndroidManifest.xml", b"manifest-data")
                archive.writestr("classes.dex", b"dex-data")
                archive.writestr("assets/script.json", b"{}")
                archive.writestr("lib/arm64-v8a/libpython.so", b"arm64")
                archive.writestr("lib/x86_64/libpython.so", b"x64-data")
                archive.writestr("lib/mips/libunknown.so", b"bad")
                archive.writestr("lib/invalid/", b"")
                archive.writestr("lib/not-an-abi/README.txt", b"not a library")

            report = inspect_apk(apk)

            self.assertEqual(apk.stat().st_size, report["size_bytes"])
            self.assertEqual(hashlib.sha256(apk.read_bytes()).hexdigest(), report["sha256"])
            self.assertEqual(["arm64-v8a", "mips", "x86_64"], report["native_abis"])
            self.assertEqual(16, report["native_library_bytes"])
            unknown_abi = next(
                item for item in report["native_libraries_by_abi"] if item["abi"] == "mips"
            )
            self.assertFalse(unknown_abi["recognized_android_abi"])
            self.assertEqual(len(b"dex-data"), report["dex_bytes"])
            self.assertEqual(len(b"{}"), report["assets_bytes"])
            self.assertEqual(3, len(report["native_libraries_by_abi"]))

    def test_markdown_report_includes_distribution_size_abi_and_hash(self) -> None:
        report = {
            "file": "mobibot.apk",
            "size_bytes": 1024,
            "sha256": "a" * 64,
            "native_abis": ["arm64-v8a"],
            "native_library_bytes": 512,
            "native_libraries_by_abi": [
                {
                    "abi": "arm64-v8a",
                    "recognized_android_abi": True,
                    "library_count": 2,
                    "uncompressed_bytes": 512,
                }
            ],
            "dex_bytes": 128,
            "assets_bytes": 64,
        }

        markdown = render_markdown([report])

        self.assertIn("mobibot.apk", markdown)
        self.assertIn("arm64-v8a", markdown)
        self.assertIn("1.0 KiB", markdown)
        self.assertIn("a" * 64, markdown)

    def test_rejects_zip_without_required_apk_entries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            apk = Path(directory) / "wrong.apk"
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("classes.dex", b"dex-data")
            with self.assertRaisesRegex(ValueError, "AndroidManifest.xml"):
                inspect_apk(apk)
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("AndroidManifest.xml", b"manifest-data")
                archive.writestr("classes.dex", b"")
            with self.assertRaisesRegex(ValueError, "classes.dex"):
                inspect_apk(apk)

    def test_rejects_corrupt_entry_despite_valid_central_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            apk = Path(directory) / "corrupt.apk"
            with zipfile.ZipFile(apk, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("AndroidManifest.xml", b"manifest-data")
                archive.writestr("classes.dex", b"unique-dex-bytes")
            apk.write_bytes(apk.read_bytes().replace(b"unique-dex-bytes", b"broken-dex-bytes"))
            with self.assertRaisesRegex(ValueError, "CRC"):
                inspect_apk(apk)

    def test_rejects_duplicate_entries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            apk = Path(directory) / "duplicate.apk"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with zipfile.ZipFile(apk, "w") as archive:
                    archive.writestr("AndroidManifest.xml", b"manifest-data")
                    archive.writestr("classes.dex", b"first")
                    archive.writestr("classes.dex", b"second")
            with self.assertRaisesRegex(ValueError, "重复"):
                inspect_apk(apk)

    def test_rejects_missing_and_non_zip_apk_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.apk"
            invalid = Path(directory) / "invalid.apk"
            invalid.write_text("not an apk", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "不存在"):
                inspect_apk(missing)
            with self.assertRaisesRegex(ValueError, "不是有效 ZIP"):
                inspect_apk(invalid)


if __name__ == "__main__":
    unittest.main()
