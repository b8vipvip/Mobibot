"""Evidence for the real embedded Python archives, without extracting or running them."""

import hashlib
import importlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
# pytest's executable may not put the repository root on sys.path.
sys.path.insert(0, str(ROOT))
try:
    INVENTORY = importlib.import_module("scripts.android_embedded_license_inventory")
finally:
    sys.path.pop(0)
build_inventory = INVENTORY.build_inventory
inspect_apk = INVENTORY.inspect_apk

COMMIT = "a" * 40


def inner_zip(files: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


class AndroidEmbeddedLicenseInventoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def apk(self, name: str, variant: str, files: dict[str, bytes]) -> tuple[Path, dict]:
        path = self.root / name
        path.write_bytes(inner_zip(files))
        return path, {
            "file": path.name, "variant": variant, "size_bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }

    def test_reports_actual_embedded_bootstrap_and_empty_requirements(self) -> None:
        files = {
            "assets/chaquopy/build.json": json.dumps({"python_version": "3.13"}).encode(),
            "assets/chaquopy/bootstrap.imy": inner_zip({
                "vendor/demo-1.dist-info/METADATA": (
                    b"Name: demo\nVersion: 1\nLicense: MIT\nLicense-File: LICENSE.txt\n"
                    b"License-File: missing.txt\n"
                ),
                "vendor/demo-1.dist-info/LICENSE.txt": b"actual license",
            }),
            "assets/chaquopy/requirements-common.imy": inner_zip({}),
            "assets/chaquopy/stdlib-common.imy": inner_zip({"os.pyc": b"fixture"}),
        }
        dev, row1 = self.apk("development.apk", "developmentDebug", files)
        prod, row2 = self.apk("production.apk", "productionRelease", files)
        result = build_inventory([dev, prod], {"commit": COMMIT, "apks": [row1, row2]}, COMMIT)
        self.assertEqual(2, len(result["apks"]))
        for item in result["apks"]:
            self.assertEqual("3.13", item["python_version_from_packaged_build_json"])
            self.assertEqual(1, item["summary"]["nested_dist_info_metadata"])
            self.assertEqual(1, item["summary"]["nested_notice_files_with_bytes"])
            self.assertEqual(0, item["summary"]["outer_notice_files_with_bytes"])
            req = next(a for a in item["nested_archives"] if "requirements-common" in a["path"])
            self.assertEqual(0, req["file_count"])
            boot = next(a for a in item["nested_archives"] if "bootstrap" in a["path"])
            self.assertEqual(hashlib.sha256(b"actual license").hexdigest(),
                             boot["notice_files"][0]["sha256"])
            self.assertEqual(["MIT"], boot["dist_info_metadata"][0]["license"])
            self.assertEqual(
                ["missing.txt"],
                boot["dist_info_metadata"][0]["declared_license_files_without_verified_bytes"],
            )

    def test_corrupt_ambiguous_and_oversized_nested_archives_report_gaps(self) -> None:
        path, row = self.apk("one.apk", "developmentDebug", {
            "assets/chaquopy/bootstrap.imy": b"not a ZIP",
            "assets/chaquopy/app.imy": inner_zip({"../escape": b"fixture"}),
            "assets/chaquopy/stdlib-common.imy": b"x" * 500,
        })
        with patch("scripts.android_embedded_license_inventory.MAX_NESTED_BYTES", 200):
            report = inspect_apk(path, row)
        statuses = {item["path"].rsplit("/", 1)[-1]: item["status"]
                    for item in report["nested_archives"]}
        self.assertEqual("unreadable_or_ambiguous", statuses["bootstrap.imy"])
        self.assertEqual("unreadable_or_ambiguous", statuses["app.imy"])
        self.assertEqual("oversize", statuses["stdlib-common.imy"])

    def test_rejects_wrong_apk_hash_or_size(self) -> None:
        path, row = self.apk("one.apk", "developmentDebug", {})
        for bad in (dict(row, sha256="0" * 64), dict(row, size_bytes=0)):
            with self.assertRaisesRegex(ValueError, "不一致"):
                inspect_apk(path, bad)

    def test_rejects_missing_variant_or_commit(self) -> None:
        dev, row1 = self.apk("development.apk", "developmentDebug", {})
        prod, row2 = self.apk("production.apk", "productionRelease", {})
        with self.assertRaisesRegex(ValueError, "SHA"):
            build_inventory([dev, prod], {"commit": "b" * 40, "apks": [row1, row2]}, COMMIT)
        with self.assertRaisesRegex(ValueError, "变体"):
            build_inventory([dev, prod], {"commit": COMMIT, "apks": [row1, row1]}, COMMIT)


if __name__ == "__main__":
    unittest.main()
