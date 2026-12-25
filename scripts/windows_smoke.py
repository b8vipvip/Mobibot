"""Wait for the actual Windows GUI process and require a fresh app-level receipt."""
from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

RECEIPT = "mobibot-smoke-ok-v1\n"


def run_smoke(command: list[str], *, cwd: Path | None = None, timeout: float = 60) -> None:
    with tempfile.TemporaryDirectory(prefix="mobibot-smoke-") as temporary:
        receipt = Path(temporary) / "receipt.txt"
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["MOBIBOT_SMOKE_RECEIPT"] = str(receipt)
        try:
            result = subprocess.run(
                [*command, "--smoke-test"], cwd=cwd, env=env, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise RuntimeError("Mobibot GUI smoke timed out") from error
        if result.returncode != 0:
            raise RuntimeError(f"Mobibot GUI smoke exited with {result.returncode}")
        if not receipt.is_file() or receipt.read_text(encoding="utf-8") != RECEIPT:
            raise RuntimeError("Mobibot GUI smoke did not produce the expected application receipt")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    args = parser.parse_args()
    executable = args.exe.resolve(strict=True)
    if not executable.is_file():
        raise ValueError("Mobibot executable is not a file")
    run_smoke([str(executable)], cwd=executable.parent)
    print("Mobibot GUI smoke confirmed process exit and application receipt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
