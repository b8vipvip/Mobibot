"""Wait for the actual Windows GUI process and require a fresh app-level receipt."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

RECEIPT = "mobibot-smoke-ok-v1\n"
STAGES = ("built", "portable", "installed")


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


def executable_identity(executable: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with executable.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    if not size:
        raise ValueError("Mobibot executable is empty")
    return size, digest.hexdigest()


def run_and_record(executable: Path, *, stage: str, commit: str, output: Path) -> None:
    if stage not in STAGES or len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("Invalid GUI smoke stage or build commit")
    if output.exists():
        raise ValueError("GUI smoke evidence already exists")
    before = executable_identity(executable)
    run_smoke([str(executable)], cwd=executable.parent)
    if executable_identity(executable) != before:
        raise RuntimeError("Mobibot executable changed during GUI smoke")
    size, sha256 = before
    evidence = {
        "stage": stage,
        "commit": commit,
        "executable_size": size,
        "executable_sha256": sha256,
        "exit_code": 0,
        "application_receipt_verified": True,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(evidence, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--commit")
    parser.add_argument("--evidence-output", type=Path)
    args = parser.parse_args()
    if any(value is not None for value in (args.stage, args.commit, args.evidence_output)) and not all(
        value is not None for value in (args.stage, args.commit, args.evidence_output)
    ):
        parser.error("--stage, --commit and --evidence-output must be provided together")
    executable = args.exe.resolve(strict=True)
    if not executable.is_file():
        raise ValueError("Mobibot executable is not a file")
    if args.evidence_output is not None:
        run_and_record(
            executable, stage=args.stage, commit=args.commit, output=args.evidence_output,
        )
    else:
        run_smoke([str(executable)], cwd=executable.parent)
    print("Mobibot GUI smoke confirmed process exit and application receipt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
