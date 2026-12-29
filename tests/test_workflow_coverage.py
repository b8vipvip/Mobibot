"""Keep build workflows gated on every shared source and packaging input."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow_paths(filename: str, event: str) -> set[str]:
    # BaseLoader preserves "on" as a string rather than a YAML 1.1 boolean.
    workflow = yaml.load(
        (ROOT / ".github" / "workflows" / filename).read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    return set(workflow["on"][event]["paths"])


def test_android_pr_and_main_cover_runtime_and_report_inputs() -> None:
    paths = {
        "apps/mobibot-android/**",
        "packages/mobibot-sdk/**",
        "tests/test_android*.py",
        "scripts/android_*_report.py",
        "pyproject.toml",
        ".github/workflows/android-runtime.yml",
        ".github/workflows/release-v1.yml",
    }
    pr = workflow_paths("android-runtime.yml", "pull_request")
    push = workflow_paths("android-runtime.yml", "push")
    assert paths <= pr
    assert pr == push


def test_windows_pr_and_main_cover_installer_and_shared_sdk() -> None:
    paths = {
        "apps/mobibot-desktop/**",
        "packages/mobibot-sdk/**",
        "packaging/windows/**",
        "pyproject.toml",
        ".github/workflows/desktop-app.yml",
        ".github/workflows/release-v1.yml",
    }
    pr = workflow_paths("desktop-app.yml", "pull_request")
    push = workflow_paths("desktop-app.yml", "push")
    assert paths <= pr
    assert pr == push
