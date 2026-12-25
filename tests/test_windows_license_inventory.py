"""License inventory uses actual archive entries and reports evidence gaps."""

import hashlib
import importlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# pytest's executable may not put the repository root on sys.path.
sys.path.insert(0, str(ROOT))
try:
    INVENTORY = importlib.import_module("scripts.windows_license_inventory")
    ARTIFACT_REPORT = importlib.import_module("scripts.windows_artifact_report")
finally:
    sys.path.pop(0)
build_inventory = INVENTORY.build_inventory

COMMIT = "a" * 40


class WindowsLicenseInventoryTests(unittest.TestCase):
    def fixture(self, files: dict[str, bytes]) -> dict:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "portable.zip"
            with zipfile.ZipFile(path, "w") as archive:
                for name, data in files.items():
                    archive.writestr(name, data)
            return build_inventory(path, COMMIT)

    def test_separate_gui_runtime_and_actual_notice_hashes(self) -> None:
        runtime = "Mobibot/runtime/Lib/site-packages/example-1.dist-info/"
        gui = "Mobibot/_internal/example-1.dist-info/"
        report = self.fixture({
            runtime + "METADATA": (
                b"Name: example\nVersion: 1\nLicense-Expression: MIT\n"
                b"License-File: LICENSE\nLicense-File: NOTICE\n\n"
            ),
            runtime + "licenses/LICENSE": b"actual license",
            gui + "METADATA": b"Name: example\nVersion: 1\nLicense: BSD\n",
            gui + "LICENSE.txt": b"gui notice",
            "Mobibot/runtime/LICENSE.txt": b"python license",
            "Mobibot/_internal/native/NOTICE.txt": b"native notice",
        })
        self.assertEqual(COMMIT, report["commit"])
        self.assertEqual(1, report["summary"]["script_runtime"]["dist_info_count"])
        self.assertEqual(1, report["summary"]["desktop_gui"]["dist_info_count"])
        self.assertTrue(report["cpython_license_present"])
        package = next(x for x in report["distributions"] if x["scope"] == "script_runtime")
        self.assertEqual(["MIT"], package["license_expression"])
        self.assertEqual(["NOTICE"], package["declared_license_files_without_verified_bytes"])
        self.assertEqual(hashlib.sha256(b"actual license").hexdigest(),
                         package["notice_files"][0]["sha256"])
        self.assertTrue(any(n["path"].endswith("/native/NOTICE.txt")
                            for n in report["other_notice_files"]))

    def test_missing_malformed_and_empty_evidence_are_not_success(self) -> None:
        prefix = "Mobibot/runtime/Lib/site-packages/"
        report = self.fixture({
            prefix + "missing.dist-info/RECORD": b"fixture",
            prefix + "bad.dist-info/METADATA": b"Name: one\nName: two\nVersion: 1\n",
            prefix + "empty.dist-info/METADATA": (
                b"Name: empty\nVersion: 1\nLicense-File: copy.txt\n"
            ),
            prefix + "empty.dist-info/licenses/copy.txt": b"",
        })
        packages = {x["dist_info"].split("/")[-1]: x for x in report["distributions"]}
        self.assertEqual("missing", packages["missing.dist-info"]["metadata_status"])
        self.assertEqual("malformed", packages["bad.dist-info"]["metadata_status"])
        self.assertEqual("empty", packages["empty.dist-info"]["notice_files"][0]["status"])
        self.assertEqual(
            ["copy.txt"],
            packages["empty.dist-info"]["declared_license_files_without_verified_bytes"],
        )
        self.assertFalse(report["cpython_license_present"])

    def test_declared_path_cannot_escape_dist_info(self) -> None:
        root = "Mobibot/_internal/demo.dist-info/"
        report = self.fixture({
            root + "METADATA": b"Name: demo\nVersion: 1\nLicense-File: ../NOTICE\n",
            "Mobibot/_internal/NOTICE": b"other component",
        })
        package = report["distributions"][0]
        self.assertEqual(["../NOTICE"], package["declared_license_files_without_verified_bytes"])
        self.assertEqual([], package["notice_files"])

    def test_oversized_metadata_and_notice_are_explicit(self) -> None:
        from unittest.mock import patch

        root = "Mobibot/runtime/Lib/site-packages/example.dist-info/"
        with patch("scripts.windows_license_inventory.MAX_METADATA_BYTES", 8), patch(
            "scripts.windows_license_inventory.MAX_NOTICE_BYTES", 4
        ):
            report = self.fixture({
                root + "METADATA": b"Name: example\nVersion: 1\n",
                root + "LICENSE": b"large license",
            })
        package = report["distributions"][0]
        self.assertEqual("oversize", package["metadata_status"])
        self.assertEqual("oversize", package["notice_files"][0]["status"])
        self.assertIsNone(package["notice_files"][0]["sha256"])

    def test_cli_binds_inventory_to_distribution_report(self) -> None:
        digest_file = ARTIFACT_REPORT.digest_file

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            portable = root / "portable.zip"
            output = root / "license.json"
            report = root / "artifact.json"
            with zipfile.ZipFile(portable, "w") as archive:
                archive.writestr("Mobibot/runtime/LICENSE.txt", b"actual")
            report.write_text(json.dumps({
                "component": "mobibot-desktop", "commit": COMMIT,
                "portable": digest_file(portable),
            }), encoding="utf-8")
            script = Path(__file__).resolve().parents[1] / "scripts/windows_license_inventory.py"
            args = [
                sys.executable, str(script), "--portable", str(portable), "--commit", COMMIT,
                "--distribution-report", str(report), "--output", str(output),
            ]
            result = subprocess.run(args, capture_output=True, timeout=10)
            self.assertEqual(0, result.returncode, result.stderr.decode("utf-8"))
            inventory = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(inventory["cpython_license_present"])
            report.write_text(json.dumps({
                "component": "mobibot-desktop", "commit": COMMIT,
                "portable": dict(digest_file(portable), sha256="0" * 64),
            }), encoding="utf-8")
            result = subprocess.run(args, capture_output=True, timeout=10)
            self.assertNotEqual(0, result.returncode)

    def test_rejects_ambiguous_archive_layout(self) -> None:
        with self.assertRaisesRegex(ValueError, "大小写"):
            self.fixture({
                "Mobibot/runtime/Lib/site-packages/x.dist-info/METADATA": b"a",
                "Mobibot/runtime/Lib/site-packages/X.dist-info/METADATA": b"b",
            })


if __name__ == "__main__":
    unittest.main()
