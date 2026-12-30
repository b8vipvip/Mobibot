from __future__ import annotations

import unittest
from pathlib import Path


class ReleasePreflightWorkflowContractTests(unittest.TestCase):
    def test_preflight_uses_the_commit_actually_checked_out(self) -> None:
        workflow = Path(".github/workflows/release-preflight.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("refs/heads/main", workflow)
        self.assertNotIn("inputs.ref", workflow)
        self.assertIn('checked_out_commit="$(git rev-parse HEAD)"', workflow)
        self.assertIn('--commit "$checked_out_commit"', workflow)
        self.assertIn("RELEASE_VERSION: ${{ inputs.version }}", workflow)
        self.assertIn('--version "$RELEASE_VERSION"', workflow)
        self.assertNotIn('--version "${{ inputs.version }}"', workflow)

    def test_preflight_credentials_and_version_share_one_step_environment(self) -> None:
        workflow = Path(".github/workflows/release-preflight.yml").read_text(encoding="utf-8")
        step = workflow.split("- name: 验证正式发行凭据完整性", 1)[1].split("\\n      - ", 1)[0]
        self.assertEqual(1, step.count("        env:"))
        self.assertIn("MOBIBOT_ANDROID_KEYSTORE_BASE64:", step)
        self.assertIn("MOBIBOT_WINDOWS_PFX_BASE64:", step)
        self.assertIn("RELEASE_VERSION: ${{ inputs.version }}", step)
        self.assertNotIn('--commit "$GITHUB_SHA"', workflow)

    def test_preflight_does_not_persist_checkout_credentials(self) -> None:
        workflow = Path(".github/workflows/release-preflight.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("environment: production", workflow)

    def test_preflight_is_main_only_and_does_not_accept_an_arbitrary_ref(self) -> None:
        workflow = Path(".github/workflows/release-preflight.yml").read_text(encoding="utf-8")
        self.assertIn("refs/heads/main", workflow)
        self.assertNotIn("inputs.ref", workflow)
        self.assertIn("environment: production", workflow)

    def test_v1_all_release_jobs_are_restricted_to_main(self) -> None:
        workflow = Path(".github/workflows/release-v1.yml").read_text(encoding="utf-8")
        self.assertEqual(4, workflow.count("refs/heads/main"))
        setup = Path("docs/RELEASE_CREDENTIAL_SETUP.md").read_text(encoding="utf-8")
        self.assertIn("Selected branches and tags", setup)
        self.assertIn("只允许 main 分支", setup)

    def test_release_workflows_pin_every_external_action_to_a_full_commit_sha(self) -> None:
        import re

        for relative in (
            ".github/workflows/release-preflight.yml",
            ".github/workflows/release-v1.yml",
        ):
            workflow = Path(relative).read_text(encoding="utf-8")
            references = re.findall(r"(?m)^\s+uses:\s+([^\s]+)", workflow)
            self.assertTrue(references, relative)
            for reference in references:
                self.assertRegex(reference, r"^[^@]+@[0-9a-f]{40}$", reference)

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
