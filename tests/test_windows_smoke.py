"""Exercise the smoke harness with harmless local subprocesses."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "windows_smoke.py"
SCRIPT_SPEC = importlib.util.spec_from_file_location("windows_smoke", SCRIPT_PATH)
if SCRIPT_SPEC is None or SCRIPT_SPEC.loader is None:
    raise RuntimeError("无法加载 Windows 冒烟脚本")
SMOKE = importlib.util.module_from_spec(SCRIPT_SPEC)
SCRIPT_SPEC.loader.exec_module(SMOKE)
run_smoke = SMOKE.run_smoke


class WindowsSmokeTests(unittest.TestCase):
    def test_record_is_written_only_after_successful_smoke_and_matching_binary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "Mobibot.exe"
            receipt = Path(directory) / "evidence.json"
            exe.write_bytes(b"fixture")
            with patch.object(SMOKE, "run_smoke", side_effect=RuntimeError("failed")):
                with self.assertRaisesRegex(RuntimeError, "failed"):
                    SMOKE.run_and_record(exe, stage="built", commit="a" * 40, output=receipt)
            self.assertFalse(receipt.exists())
            with patch.object(
                SMOKE, "run_smoke", side_effect=lambda *a, **k: exe.write_bytes(b"x"),
            ):
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    SMOKE.run_and_record(exe, stage="built", commit="a" * 40, output=receipt)
            self.assertFalse(receipt.exists())
            with patch.object(SMOKE, "run_smoke"):
                SMOKE.run_and_record(exe, stage="built", commit="a" * 40, output=receipt)
                self.assertEqual("built", json.loads(receipt.read_text(encoding="utf-8"))["stage"])
                with self.assertRaisesRegex(ValueError, "already exists"):
                    SMOKE.run_and_record(exe, stage="built", commit="a" * 40, output=receipt)

    def test_zero_exit_without_application_receipt_fails(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "receipt"):
            run_smoke([sys.executable, "-c", "pass"])

    def test_nonzero_exit_with_receipt_still_fails(self) -> None:
        script = (
            "import os, pathlib, sys; "
            "pathlib.Path(os.environ['MOBIBOT_SMOKE_RECEIPT']).write_text("
            "'mobibot-smoke-ok-v1\\n'); sys.exit(7)"
        )
        with self.assertRaisesRegex(RuntimeError, "exited with 7"):
            run_smoke([sys.executable, "-c", script])

    def test_wrong_receipt_fails(self) -> None:
        script = (
            "import os, pathlib; "
            "pathlib.Path(os.environ['MOBIBOT_SMOKE_RECEIPT']).write_text('wrong')"
        )
        with self.assertRaisesRegex(RuntimeError, "receipt"):
            run_smoke([sys.executable, "-c", script])

    def test_success_requires_fresh_receipt_and_process_completion(self) -> None:
        script = (
            "import os, pathlib; "
            "path = pathlib.Path(os.environ['MOBIBOT_SMOKE_RECEIPT']); "
            "assert not path.exists(); "
            "path.write_text('mobibot-smoke-ok-v1\\n')"
        )
        run_smoke([sys.executable, "-c", script])

    def test_timeout_fails_even_if_process_has_written_receipt(self) -> None:
        script = (
            "import os, pathlib, time; "
            "pathlib.Path(os.environ['MOBIBOT_SMOKE_RECEIPT']).write_text("
            "'mobibot-smoke-ok-v1\\n'); time.sleep(10)"
        )
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            run_smoke([sys.executable, "-c", script], timeout=0.5)


if __name__ == "__main__":
    unittest.main()
