"""Stage synthetic signed-report fixtures into an isolated local directory only."""

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import stage_windows_portable_update as STAGE
    import verify_staged_windows_update as RECHECK
finally:
    sys.path.pop(0)


def record(path):
    data = path.read_bytes()
    return {"file": path.name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class WindowsStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.old_commit = "a" * 40
        self.new_commit = "b" * 40
        self.old, self.op = self.fixture("old", "0.1.0", self.old_commit)
        self.new, self.np = self.fixture("new", "0.1.1", self.new_commit)
        self.target = self.root / "staging"

    def fixture(self, folder, version, commit):
        root = self.root / folder
        root.mkdir()
        portable = root / STAGE.PORTABLE_NAME
        installer = root / STAGE.INSTALLER_NAME
        exe = ("exe-" + version).encode()
        with zipfile.ZipFile(portable, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Mobibot/Mobibot.exe", exe)
            archive.writestr("Mobibot/runtime/python.exe", b"python-fixture")
            archive.writestr("Mobibot/BUILD_INFO.txt", f"版本：{version}\n构建提交：{commit}\n")
        installer.write_bytes(b"MZ" + exe)
        report = {
            "component": "mobibot-desktop", "version": version, "commit": commit,
            "portable": record(portable), "installer": record(installer),
            "gui_smoke_verified": True,
            "gui_smoke_evidence": [
                {"stage": stage, "commit": commit, "exit_code": 0,
                 "application_receipt_verified": True, "executable_size": len(exe),
                 "executable_sha256": hashlib.sha256(exe).hexdigest()}
                for stage in ("built", "portable", "installed")
            ],
            "expected_release_signers_verified": True,
            "authenticode_status": {"portable_executable": "Valid", "installer": "Valid"},
            "signer_certificate_sha256": {"portable_executable": "c" * 64, "installer": "d" * 64},
        }
        return report, [portable, installer]

    def stage(self):
        with patch.object(STAGE, "FREE_RESERVE", 0):
            return STAGE.stage_windows_pair(
                self.target, self.old, self.new, self.old_commit, self.new_commit, self.op, self.np,
                old_version="0.1.0", new_version="0.1.1",
                portable_signer="c" * 64, installer_signer="d" * 64,
            )

    def test_stage_both_versions_and_readable_actual_file_hashes(self):
        before = [p.read_bytes() for p in self.op + self.np]
        result = self.stage()
        self.assertFalse(result["installation_performed"])
        manifest_path = self.target / "verified/stage-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest, result)
        for role, expected_exe in (("rollback", b"exe-0.1.0"), ("candidate", b"exe-0.1.1")):
            group = self.target / "verified" / role
            self.assertEqual((group / "tree/Mobibot/Mobibot.exe").read_bytes(), expected_exe)
            for line in (group / "files.jsonl").read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                data = (group / "tree" / rec["file"]).read_bytes()
                self.assertEqual(rec["sha256"], hashlib.sha256(data).hexdigest())
                self.assertEqual(rec["size_bytes"], len(data))
        self.assertEqual([p.read_bytes() for p in self.op + self.np], before)

    def recheck(self):
        return RECHECK.verify_staged_pair(
            self.target, self.old, self.new, self.old_commit, self.new_commit,
            old_version="0.1.0", new_version="0.1.1",
            portable_signer="c" * 64, installer_signer="d" * 64,
        )

    def test_independent_recheck_detects_stage_tree_tampering(self):
        self.stage()
        result = self.recheck()
        self.assertTrue(result["verified_against_supplied_reports_and_actual_zip_tree"])
        self.assertFalse(result["execution_authorized"])
        exe = self.target / "verified/candidate/tree/Mobibot/Mobibot.exe"
        original = exe.read_bytes()
        exe.write_bytes(b"x" * len(original))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.recheck()
        exe.write_bytes(original)
        extra = exe.parent / "unexpected.exe"
        extra.write_bytes(b"not declared")
        with self.assertRaisesRegex(ValueError, "未声明"):
            self.recheck()
        extra.unlink()
        exe.unlink()
        with self.assertRaisesRegex(ValueError, "缺少"):
            self.recheck()

    def test_recheck_rejects_replaced_manifest_even_when_tree_is_valid(self):
        self.stage()
        listing = self.target / "verified/rollback/files.jsonl"
        content = listing.read_text(encoding="utf-8")
        row = json.loads(content.splitlines()[0])
        row["sha256"] = "0" * 64
        lines = content.splitlines()
        lines[0] = json.dumps(row)
        listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "可信 ZIP 字节"):
            self.recheck()

    def test_recheck_rejects_zip_swap_after_trusted_pair_verification(self):
        import shutil

        self.stage()
        original = RECHECK.verify_update_pair
        group = self.target / "verified/candidate"
        portable = group / "artifacts" / STAGE.PORTABLE_NAME
        trusted_bytes = portable.read_bytes()
        with zipfile.ZipFile(portable, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Mobibot/Mobibot.exe", b"changed after preflight")
            archive.writestr("Mobibot/runtime/python.exe", b"python-fixture")
            archive.writestr("Mobibot/BUILD_INFO.txt", "unexpected build")
        replacement_bytes = portable.read_bytes()
        # Prepare a consistent but untrusted replacement tree, listing and manifest.
        shutil.rmtree(group / "tree")
        (group / "files.jsonl").unlink()
        staged = STAGE.extract_verified(portable, group / "tree", group / "files.jsonl")
        manifest_path = self.target / "verified/stage-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["staged"]["candidate"] = staged
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        portable.write_bytes(trusted_bytes)

        def replace_after_preflight(*args, **kwargs):
            verified_plan = original(*args, **kwargs)
            portable.write_bytes(replacement_bytes)
            return verified_plan

        with patch.object(RECHECK, "verify_update_pair", replace_after_preflight):
            with self.assertRaisesRegex(ValueError, "暂存文件大小|可信报告|读取时变化"):
                self.recheck()

    def test_existing_destination_is_never_overwritten(self):
        self.target.mkdir()
        sentinel = self.target / "keep.txt"
        sentinel.write_text("existing", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.stage()
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "existing")

    def test_malicious_zip_path_refuses_publish_even_when_report_hash_matches(self):
        with zipfile.ZipFile(self.np[0], "a") as archive:
            archive.writestr("Mobibot/../outside.exe", b"not executed")
        self.new["portable"] = record(self.np[0])
        with self.assertRaisesRegex(ValueError, "不安全"):
            self.stage()
        self.assertFalse(self.target.exists())
        self.assertFalse((self.root / "outside.exe").exists())

    def test_copy_failure_after_preflight_never_publishes_partial_tree(self):
        original = STAGE.copy_verified

        def replace_between_preflight_and_copy(source, target, expected):
            if source == self.np[0]:
                source.write_bytes(b"replaced")
            return original(source, target, expected)

        with patch.object(STAGE, "copy_verified", replace_between_preflight_and_copy):
            with self.assertRaisesRegex(ValueError, "变化"):
                self.stage()
        self.assertFalse(self.target.exists())
        self.assertFalse(any(p.name.startswith(".mobibot-stage-") for p in self.root.iterdir()))


if __name__ == "__main__":
    unittest.main()
