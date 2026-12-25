"""Upgrade/rollback preflight verifies actual local fixture artifacts, not OS signatures."""
import hashlib
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import verify_update_pair as PAIR
    from verify_update_pair import verify_update_pair
finally:
    sys.path.pop(0)


def record(path: Path) -> dict:
    data = path.read_bytes()
    return {"file": path.name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class UpdatePairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.old_commit = "a" * 40
        self.new_commit = "b" * 40

    def windows(self, folder, version, commit):
        root = self.root / folder
        root.mkdir()
        portable = root / "Mobibot-Windows-x64.zip"
        installer = root / "Mobibot-Setup-x64.exe"
        exe = ("exe-" + version).encode()
        with zipfile.ZipFile(portable, "w") as archive:
            archive.writestr("Mobibot/Mobibot.exe", exe)
            archive.writestr("Mobibot/BUILD_INFO.txt", f"版本：{version}\n构建提交：{commit}\n")
        installer.write_bytes(b"MZ" + exe)
        report = {
            "component": "mobibot-desktop", "version": version, "commit": commit,
            "portable": record(portable), "installer": record(installer),
            "gui_smoke_verified": True,
            "gui_smoke_evidence": [
                {"stage": stage, "commit": commit, "exit_code": 0,
                 "application_receipt_verified": True,
                 "executable_size": len(exe), "executable_sha256": hashlib.sha256(exe).hexdigest()}
                for stage in ("built", "portable", "installed")
            ],
            "expected_release_signers_verified": True,
            "authenticode_status": {"portable_executable": "Valid", "installer": "Valid"},
            "signer_certificate_sha256": {"portable_executable": "c" * 64, "installer": "d" * 64},
        }
        return report, [portable, installer]

    def android(self, folder, version, code, commit, abis):
        root = self.root / folder
        root.mkdir()
        dev, prod = root / "dev.apk", root / "prod.apk"
        dev.write_bytes(b"dev" + bytes([code]))
        prod.write_bytes(b"prod" + bytes([code]))
        report = {
            "commit": commit, "expected_version_verified": True,
            "expected_production_signer_verified": True,
            "apks": [
                {**record(path), "variant": variant, "application_id": "com.mobibot.android",
                 "version_code": code, "version_name": version, "abis": abis,
                 "apk_signature_verified": True, "signer_certificate_sha256": ["e" * 64]}
                for path, variant in [(dev, "developmentDebug"), (prod, "productionRelease")]
            ],
        }
        return report, [dev, prod]

    def test_windows_pair_keeps_verified_rollback_without_execution(self):
        old, op = self.windows("old", "0.1.0", self.old_commit)
        new, np = self.windows("new", "0.1.1", self.new_commit)
        opts = dict(old_version="0.1.0", new_version="0.1.1",
                    windows_portable_signer="c" * 64, windows_installer_signer="d" * 64)
        result = verify_update_pair(
            "windows", old, new, self.old_commit, self.new_commit, op, np, **opts
        )
        self.assertTrue(result["rollback_files_verified_present"])
        self.assertFalse(result["installation_performed"])
        self.assertFalse(result["execution_authorized"])
        with self.assertRaisesRegex(ValueError, "严格高于"):
            verify_update_pair("windows", old, new, self.old_commit, self.new_commit, op, np,
                               **dict(opts, new_version="0.1.0"))
        op[1].write_bytes(b"corrupted")
        with self.assertRaises(ValueError):
            verify_update_pair(
                "windows", old, new, self.old_commit, self.new_commit, op, np, **opts
            )

    def test_rollback_file_must_remain_present_after_candidate_verification(self):
        old, op = self.windows("old", "0.1.0", self.old_commit)
        new, np = self.windows("new", "0.1.1", self.new_commit)
        verify = PAIR.verify_downloaded

        def verify_and_remove(report, kind, commit, paths, **options):
            result = verify(report, kind, commit, paths, **options)
            if commit == self.new_commit:
                op[1].unlink()
            return result

        with patch.object(PAIR, "verify_downloaded", side_effect=verify_and_remove):
            with self.assertRaisesRegex(ValueError, "产物缺失"):
                verify_update_pair(
                    "windows", old, new, self.old_commit, self.new_commit, op, np,
                    old_version="0.1.0", new_version="0.1.1",
                    windows_portable_signer="c" * 64, windows_installer_signer="d" * 64,
                )

    def test_upgrade_and_rollback_cannot_share_hardlinked_installer(self):
        old, op = self.windows("old", "0.1.0", self.old_commit)
        new, np = self.windows("new", "0.1.1", self.new_commit)
        np[1].unlink()
        try:
            os.link(op[1], np[1])
        except OSError:
            self.skipTest("hard links unavailable")
        new["installer"] = record(np[1])
        self.assertNotEqual(op[1].resolve(), np[1].resolve())
        with self.assertRaisesRegex(ValueError, "硬链接别名"):
            verify_update_pair(
                "windows", old, new, self.old_commit, self.new_commit, op, np,
                old_version="0.1.0", new_version="0.1.1",
                windows_portable_signer="c" * 64, windows_installer_signer="d" * 64,
            )

    def test_android_code_abi_and_signer_are_required(self):
        old, op = self.android("old", "0.1.0", 1, self.old_commit, ["arm64-v8a", "x86_64"])
        new, np = self.android("new", "0.1.1", 2, self.new_commit, ["arm64-v8a", "x86_64"])
        opts = dict(old_version="0.1.0", new_version="0.1.1", old_version_code=1,
                    new_version_code=2, android_production_signers=["e" * 64])
        result = verify_update_pair(
            "android", old, new, self.old_commit, self.new_commit, op, np, **opts
        )
        self.assertEqual(result["android_previous_abis_preserved"], ["arm64-v8a", "x86_64"])
        with self.assertRaisesRegex(ValueError, "严格高于"):
            verify_update_pair("android", old, new, self.old_commit, self.new_commit, op, np,
                               **dict(opts, new_version_code=1))
        new["apks"][1]["abis"] = ["arm64-v8a"]
        with self.assertRaisesRegex(ValueError, "ABI"):
            verify_update_pair(
                "android", old, new, self.old_commit, self.new_commit, op, np, **opts
            )
        new["apks"][1]["abis"] = ["arm64-v8a", "x86_64"]
        new["apks"][1]["signer_certificate_sha256"] = ["f" * 64]
        with self.assertRaisesRegex(ValueError, "签名证书"):
            verify_update_pair(
                "android", old, new, self.old_commit, self.new_commit, op, np, **opts
            )


if __name__ == "__main__":
    unittest.main()
