from __future__ import annotations

import unittest
from pathlib import Path


class ReleasePreflightWorkflowContractTests(unittest.TestCase):
    def test_preflight_uses_the_commit_actually_checked_out(self) -> None:
        workflow = Path(".github/workflows/release-preflight.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("ref: ${{ inputs.ref || github.sha }}", workflow)
        self.assertIn('checked_out_commit="$(git rev-parse HEAD)"', workflow)
        self.assertIn('--commit "$checked_out_commit"', workflow)
        self.assertNotIn('--commit "$GITHUB_SHA"', workflow)

    def test_preflight_does_not_persist_checkout_credentials(self) -> None:
        workflow = Path(".github/workflows/release-preflight.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("environment: production", workflow)

    def test_v1_release_is_gated_on_production_environment_and_all_platform_jobs(self) -> None:
        workflow = Path(".github/workflows/release-v1.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("environment: production", workflow)
        self.assertIn("needs: [validate, android, windows]", workflow)
        self.assertIn("contents: write", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("tag_name: v${{ needs.validate.outputs.version }}", workflow)

    def test_v1_release_requires_independent_android_and_windows_signer_identity(self) -> None:
        workflow = Path(".github/workflows/release-v1.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("MOBIBOT_ANDROID_EXPECTED_CERT_SHA256", workflow)
        self.assertIn("--expected-production-cert-sha256", workflow)
        self.assertIn("MOBIBOT_WINDOWS_EXPECTED_CERT_SHA256", workflow)
        self.assertIn("-RequireSignature -RequireTimestamp", workflow)
        self.assertIn("MOBIBOT_WINDOWS_TIMESTAMP_URL", workflow)
        self.assertNotIn("--allow-ci-test-signer", workflow)
        self.assertNotIn("--allow-untrusted-test-signatures", workflow)

    def test_cross_platform_release_uses_the_same_commit_and_publishes_checksums(self) -> None:
        workflow = Path(".github/workflows/release-v1.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn('--commit "$GITHUB_SHA"', workflow)
        self.assertIn('--expected-commit "$GITHUB_SHA"', workflow)
        self.assertIn("verify_cross_platform_release.py", workflow)
        self.assertIn("sha256sum * > SHA256SUMS.txt", workflow)
        self.assertIn("release/SHA256SUMS.txt", workflow)


if __name__ == "__main__":
    unittest.main()
