"""Read-only installed identity verification against synthetic trusted-report fixtures."""

import hashlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    from verify_windows_installed_identity import verify_installation
finally:
    sys.path.pop(0)


COMMIT = "a" * 40
VERSION = "0.1.0"
FILES = {"Mobibot.exe": b"executable", "runtime/python.exe": b"python",
         "BUILD_INFO.txt": f"版本：{VERSION}\n构建提交：{COMMIT}\n".encode(),
         "runtime/library.dll": b"library"}


def record(path):
    data = path.read_bytes()
    return {"file": path.name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class VerifyWindowsInstallationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.installed = self.root / "installed"
        self.installed.mkdir()
        self.portable = self.root / "Mobibot-Windows-x64.zip"
        self.installer = self.root / "Mobibot-Setup-x64.exe"
        self.installer.write_bytes(b"MZfixture")
        with zipfile.ZipFile(self.portable, "w") as archive:
            for name, content in FILES.items():
                archive.writestr("Mobibot/" + name, content)
                actual = self.installed / name
                actual.parent.mkdir(parents=True, exist_ok=True)
                actual.write_bytes(content)
        exe = FILES["Mobibot.exe"]
        self.report = {
            "component": "mobibot-desktop", "version": VERSION, "commit": COMMIT,
            "portable": record(self.portable), "installer": record(self.installer),
            "gui_smoke_verified": True,
            "gui_smoke_evidence": [
                {"stage": stage, "commit": COMMIT, "exit_code": 0,
                 "application_receipt_verified": True, "executable_size": len(exe),
                 "executable_sha256": hashlib.sha256(exe).hexdigest()}
                for stage in ("built", "portable", "installed")
            ],
            "expected_release_signers_verified": True,
            "authenticode_status": {"portable_executable": "Valid", "installer": "Valid"},
            "signer_certificate_sha256": {"portable_executable": "b" * 64, "installer": "c" * 64},
        }

    def verify(self, *, full=False):
        return verify_installation(
            self.installed, self.report, COMMIT, VERSION, self.portable, self.installer,
            portable_signer="b" * 64, installer_signer="c" * 64,
            all_distribution_files=full,
        )

    def test_core_and_full_distribution_are_distinct_read_only_scopes(self):
        private = self.installed / "local-user-data.txt"
        private.write_text("not scanned", encoding="utf-8")
        core = self.verify()
        self.assertEqual("core_files_only", core["verified_scope"])
        self.assertEqual(3, core["checked_file_count"])
        full = self.verify(full=True)
        self.assertEqual("all_distribution_files", full["verified_scope"])
        self.assertEqual(4, full["checked_file_count"])
        self.assertFalse(full["execution_authorized"])
        self.assertEqual(private.read_text(encoding="utf-8"), "not scanned")

    def test_modified_core_file_is_not_a_verified_rollback_baseline(self):
        target = self.installed / "Mobibot.exe"
        target.write_bytes(b"x" * len(FILES["Mobibot.exe"]))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.verify()

    def test_optional_full_check_rejects_modified_runtime_library(self):
        target = self.installed / "runtime/library.dll"
        target.write_bytes(b"x" * len(FILES["runtime/library.dll"]))
        self.assertTrue(self.verify()["installed_selected_files_match_rollback_bytes"])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.verify(full=True)


if __name__ == "__main__":
    unittest.main()
