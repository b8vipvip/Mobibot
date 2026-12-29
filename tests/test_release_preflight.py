from __future__ import annotations

import base64
import unittest

from scripts.release_preflight import validate_release_preflight


class ReleasePreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = {
            "MOBIBOT_ANDROID_KEYSTORE_BASE64": base64.b64encode(b"android-keystore-fixture").decode(),
            "MOBIBOT_ANDROID_KEYSTORE_PASSWORD": "fixture-password",
            "MOBIBOT_ANDROID_KEY_ALIAS": "mobibot-release",
            "MOBIBOT_ANDROID_KEY_PASSWORD": "fixture-key-password",
            "MOBIBOT_ANDROID_EXPECTED_CERT_SHA256": "a" * 64,
            "MOBIBOT_WINDOWS_PFX_BASE64": base64.b64encode(b"windows-pfx-fixture").decode(),
            "MOBIBOT_WINDOWS_PFX_PASSWORD": "fixture-pfx-password",
            "MOBIBOT_WINDOWS_EXPECTED_CERT_SHA256": "b" * 64,
            "MOBIBOT_WINDOWS_TIMESTAMP_URL": "https://timestamp.example.test",
        }

    def test_accepts_complete_release_inputs_without_returning_secrets(self) -> None:
        result = validate_release_preflight(self.environment, "1.0.0", "a" * 40)
        self.assertTrue(result["ready_for_signed_build"])
        self.assertNotIn("MOBIBOT_ANDROID_KEYSTORE_PASSWORD", result)
        self.assertNotIn("MOBIBOT_WINDOWS_PFX_PASSWORD", result)

    def test_rejects_missing_credentials(self) -> None:
        environment = dict(self.environment)
        environment.pop("MOBIBOT_WINDOWS_PFX_PASSWORD")
        with self.assertRaisesRegex(ValueError, "凭据缺失"):
            validate_release_preflight(environment, "1.0.0", "a" * 40)

    def test_rejects_invalid_base64(self) -> None:
        environment = dict(self.environment)
        environment["MOBIBOT_ANDROID_KEYSTORE_BASE64"] = "not base64!"
        with self.assertRaisesRegex(ValueError, "Base64"):
            validate_release_preflight(environment, "1.0.0", "a" * 40)

    def test_rejects_wrong_certificate_fingerprint(self) -> None:
        environment = dict(self.environment)
        environment["MOBIBOT_WINDOWS_EXPECTED_CERT_SHA256"] = "b" * 63
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            validate_release_preflight(environment, "1.0.0", "a" * 40)

    def test_rejects_non_https_timestamp_service(self) -> None:
        environment = dict(self.environment)
        environment["MOBIBOT_WINDOWS_TIMESTAMP_URL"] = "http://timestamp.example.test"
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            validate_release_preflight(environment, "1.0.0", "a" * 40)

    def test_rejects_short_commit_and_invalid_version(self) -> None:
        with self.assertRaisesRegex(ValueError, "40 位"):
            validate_release_preflight(self.environment, "1.0.0", "abc")
        with self.assertRaisesRegex(ValueError, "版本格式"):
            validate_release_preflight(self.environment, "../1.0", "a" * 40)


if __await__ if False else False:
    pass


if __name__ == "__main__":
    unittest.main()
