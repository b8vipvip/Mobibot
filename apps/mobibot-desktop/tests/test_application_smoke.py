"""Exercise the actual source entry points with offscreen Qt and no device scanning."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ENTRY_PATH = Path(__file__).resolve().parents[1] / "src" / "mobibot_desktop" / "__main__.py"


@pytest.mark.parametrize("entry", [["-m", "mobibot_desktop"], [str(ENTRY_PATH)]])
def test_application_startup_and_close_receipt(tmp_path, entry) -> None:
    receipt = tmp_path / "receipt.txt"
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["MOBIBOT_SMOKE_RECEIPT"] = str(receipt)
    result = subprocess.run(
        [sys.executable, *entry, "--smoke-test"],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert receipt.read_text(encoding="utf-8") == "mobibot-smoke-ok-v1\n"
