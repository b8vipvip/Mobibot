"""Android distribution contract regression fixtures (no real Android device)."""

import importlib.util
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "android_distribution_report.py"
SCRIPT_SPEC = importlib.util.spec_from_file_location("android_distribution_report", SCRIPT_PATH)
if SCRIPT_SPEC is None or SCRIPT_SPEC.loader is None:
    raise RuntimeError("无法加载 Android 分发报告脚本")
REPORT = importlib.util.module_from_spec(SCRIPT_SPEC)
SCRIPT_SPEC.loader.exec_module(REPORT)

BADGING = "package: name='com.mobibot.android' versionCode='1' versionName='0.1.0'\n"
SIGNER = "Signer #1 certificate SHA-256 digest: " + ("a" * 64) + "\n"


class AndroidDistributionReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write_variant(self, variant: str, abis: set[str], version_name: str = "0.1.0") -> Path:
        directory = self.root / variant
        directory.mkdir()
        apk = directory / "app.apk"
        with zipfile.ZipFile(apk, "w") as archive:
            for abi in abis:
                archive.writestr(f"lib/{abi}/libpython.so", b"native")
        metadata = {
            "applicationId": "com.mobibot.android",
            "variantName": variant,
            "elements": [{
                "outputFile": apk.name,
                "versionCode": 1,
                "versionName": version_name,
            }],
        }
        (directory / "output-metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
        return directory

    def test_passes_expected_development_and_production_abis(self) -> None:
        for variant in REPORT.EXPECTED_ABIS:
            with self.subTest(variant=variant):
                abis = REPORT.EXPECTED_ABIS[variant]
                directory = self.write_variant(variant, abis)
                _, actual = REPORT.verify_metadata(
                    directory, variant, REPORT.parse_badging(BADGING)
                )
                self.assertEqual(abis, actual)

    def test_rejects_manifest_mismatch(self) -> None:
        directory = self.write_variant("productionRelease", {"arm64-v8a"})
        for changed in (BADGING.replace("0.1.0", "0.0.9"), BADGING.replace("mobibot", "other")):
            with self.subTest(badging=changed), self.assertRaisesRegex(ValueError, "版本"):
                REPORT.verify_metadata(
                    directory, "productionRelease", REPORT.parse_badging(changed)
                )

    def test_rejects_unexpected_abi_and_missing_apk(self) -> None:
        directory = self.write_variant("productionRelease", {"arm64-v8a", "x86_64"})
        with self.assertRaisesRegex(ValueError, "ABI"):
            REPORT.verify_metadata(directory, "productionRelease", REPORT.parse_badging(BADGING))
        (directory / "app.apk").unlink()
        with self.assertRaisesRegex(ValueError, "一个 APK"):
            REPORT.verify_metadata(directory, "productionRelease", REPORT.parse_badging(BADGING))

    def test_rejects_badging_without_version(self) -> None:
        with self.assertRaisesRegex(ValueError, "版本"):
            REPORT.parse_badging("package: name='com.mobibot.android'")

    def test_debug_signature_failure_and_unsigned_production(self) -> None:
        dev = self.write_variant("developmentDebug", {"arm64-v8a", "x86_64"})
        prod = self.write_variant("productionRelease", {"arm64-v8a"})
        fake_badging = subprocess.CompletedProcess([], 0, stdout=BADGING, stderr="")
        failed_verification = subprocess.CompletedProcess([], 1, stdout="", stderr="")
        with patch.object(
            REPORT.subprocess, "run", side_effect=[fake_badging, failed_verification]
        ):
            with self.assertRaisesRegex(ValueError, "签名验证未通过"):
                REPORT.inspect_variant(dev, "developmentDebug", self.root)
        with patch.object(
            REPORT.subprocess, "run", side_effect=[fake_badging, failed_verification]
        ):
            result = REPORT.inspect_variant(prod, "productionRelease", self.root)
        self.assertFalse(result["apk_signature_verified"])
        self.assertEqual([], result["signer_certificate_sha256"])

    def test_rejects_inconsistent_versions_between_variants(self) -> None:
        dev = self.write_variant("developmentDebug", {"arm64-v8a", "x86_64"})
        prod = self.write_variant("productionRelease", {"arm64-v8a"}, version_name="0.2.0")
        ok = subprocess.CompletedProcess([], 0, stdout=SIGNER, stderr="")
        badging_dev = subprocess.CompletedProcess([], 0, stdout=BADGING, stderr="")
        badging_prod = subprocess.CompletedProcess(
            [], 0, stdout=BADGING.replace("0.1.0", "0.2.0"), stderr=""
        )
        with patch.object(
            REPORT.subprocess, "run", side_effect=[badging_dev, ok, badging_prod, ok]
        ):
            with self.assertRaisesRegex(ValueError, "版本不一致"):
                REPORT.build_report(dev, prod, self.root, "a" * 40)


    def test_expected_version_is_independent_of_matching_variant_metadata(self) -> None:
        dev = self.write_variant("developmentDebug", {"arm64-v8a", "x86_64"})
        prod = self.write_variant("productionRelease", {"arm64-v8a"})
        ok = subprocess.CompletedProcess([], 0, stdout=SIGNER, stderr="")
        badging = subprocess.CompletedProcess([], 0, stdout=BADGING, stderr="")
        for expected, success in (((1, "0.1.0"), True), ((2, "0.2.0"), False)):
            with self.subTest(expected=expected), patch.object(
                REPORT.subprocess, "run", side_effect=[badging, ok, badging, ok]
            ):
                if success:
                    report = REPORT.build_report(
                        dev, prod, self.root, "a" * 40,
                        expected_version_code=expected[0], expected_version_name=expected[1],
                    )
                    self.assertTrue(report["expected_version_verified"])
                else:
                    with self.assertRaisesRegex(ValueError, "预期版本不一致"):
                        REPORT.build_report(
                            dev, prod, self.root, "a" * 40,
                            expected_version_code=expected[0], expected_version_name=expected[1],
                        )

    def test_expected_version_requires_valid_pair_before_inspection(self) -> None:
        with patch.object(REPORT, "inspect_variant") as inspect:
            for code, name in ((1, None), (None, "0.1.0"), (0, "0.1.0"),
                               (True, "0.1.0"), (2_100_000_001, "0.1.0"), (1, "bad/name")):
                with (
                    self.subTest(code=code, name=name),
                    self.assertRaisesRegex(ValueError, "预期版本"),
                ):
                    REPORT.build_report(
                        self.root, self.root, self.root, "a" * 40,
                        expected_version_code=code, expected_version_name=name,
                    )
            inspect.assert_not_called()

    def test_records_verified_signers_and_ignores_source_stamp(self) -> None:
        dev = self.write_variant("developmentDebug", {"arm64-v8a", "x86_64"})
        badging = subprocess.CompletedProcess([], 0, stdout=BADGING, stderr="")
        certs = SIGNER + "Source Stamp Signer certificate SHA-256 digest: " + ("b" * 64)
        verification = subprocess.CompletedProcess([], 0, stdout=certs, stderr="")
        with patch.object(REPORT.subprocess, "run", side_effect=[badging, verification]) as run:
            result = REPORT.inspect_variant(dev, "developmentDebug", self.root)
        self.assertEqual(["a" * 64], result["signer_certificate_sha256"])
        self.assertIn("--print-certs", run.call_args_list[1].args[0])

    def test_successful_verification_without_signer_fingerprint_fails(self) -> None:
        dev = self.write_variant("developmentDebug", {"arm64-v8a", "x86_64"})
        badging = subprocess.CompletedProcess([], 0, stdout=BADGING, stderr="")
        verification = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with patch.object(REPORT.subprocess, "run", side_effect=[badging, verification]):
            with self.assertRaisesRegex(ValueError, "证书指纹"):
                REPORT.inspect_variant(dev, "developmentDebug", self.root)

    def test_release_report_requires_signed_production_apk_and_expected_identity(self) -> None:
        dev = self.write_variant("developmentDebug", {"arm64-v8a", "x86_64"})
        prod = self.write_variant("productionRelease", {"arm64-v8a"})
        badging = subprocess.CompletedProcess([], 0, stdout=BADGING, stderr="")
        unsigned = subprocess.CompletedProcess([], 1, stdout="", stderr="")
        signed = subprocess.CompletedProcess([], 0, stdout=SIGNER, stderr="")
        with patch.object(
            REPORT.subprocess, "run", side_effect=[badging, signed, badging, unsigned]
        ):
            with self.assertRaisesRegex(ValueError, "必须通过签名验证"):
                REPORT.build_report(
                    dev, prod, self.root, "a" * 40,
                    expected_production_signers=["a" * 64],
                    require_production_signature=True,
                )

        with patch.object(REPORT.subprocess, "run", side_effect=[badging, signed, badging, signed]):
            with self.assertRaisesRegex(ValueError, "预期发布证书"):
                REPORT.build_report(
                    dev, prod, self.root, "a" * 40,
                    require_production_signature=True,
                )

        with patch.object(REPORT.subprocess, "run", side_effect=[badging, signed, badging, signed]):
            report = REPORT.build_report(
                dev, prod, self.root, "a" * 40,
                expected_production_signers=["a" * 64],
                require_production_signature=True,
            )
        self.assertTrue(report["apks"][1]["apk_signature_verified"])
        self.assertTrue(report["expected_production_signer_verified"])

    def test_ci_test_signer_is_not_reported_as_trusted_production_signer(self) -> None:
        dev = self.write_variant("developmentDebug", {"arm64-v8a", "x86_64"})
        prod = self.write_variant("productionRelease", {"arm64-v8a"})
        badging = subprocess.CompletedProcess([], 0, stdout=BADGING, stderr="")
        signed = subprocess.CompletedProcess([], 0, stdout=SIGNER, stderr="")
        with patch.object(
            REPORT.subprocess, "run", side_effect=[badging, signed, badging, signed]
        ):
            report = REPORT.build_report(
                dev, prod, self.root, "a" * 40,
                expected_production_signers=["a" * 64],
                require_production_signature=True,
                allow_ci_test_signer=True,
            )
        self.assertTrue(report["ci_test_signer_verified"])
        self.assertFalse(report["expected_production_signer_verified"])
        self.assertTrue(report["apks"][1]["apk_signature_verified"])

        with patch.object(
            REPORT.subprocess, "run", side_effect=[badging, signed, badging, signed]
        ):
            with self.assertRaisesRegex(ValueError, "实际签名证书与预期发布证书不一致"):
                REPORT.build_report(
                    dev, prod, self.root, "a" * 40,
                    expected_production_signers=["b" * 64],
                    require_production_signature=True,
                    allow_ci_test_signer=True,
                )

    def test_expected_release_identity_requires_exact_signer_set(self) -> None:
        self.assertFalse(REPORT.verify_expected_signers(["a" * 64], []))
        self.assertTrue(REPORT.verify_expected_signers(["a" * 64], ["A" * 64]))
        with self.assertRaisesRegex(ValueError, "不一致"):
            REPORT.verify_expected_signers([], ["a" * 64])
        with self.assertRaisesRegex(ValueError, "不一致"):
            REPORT.verify_expected_signers(["a" * 64, "b" * 64], ["a" * 64])
        with self.assertRaisesRegex(ValueError, "格式"):
            REPORT.verify_expected_signers(["a" * 64], ["not-a-fingerprint"])


if __name__ == "__main__":
    unittest.main()
