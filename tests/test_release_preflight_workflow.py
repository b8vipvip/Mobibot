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


if __name__ == "__main__":
    unittest.main()
