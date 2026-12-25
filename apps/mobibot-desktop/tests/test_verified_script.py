"""Exercise the actual child interpreter using isolated synthetic scripts."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mobibot_desktop.verified_script import verified_script_arguments


class VerifiedScriptTests(unittest.TestCase):
    def test_confirmed_script_keeps_normal_entry_context(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "中文 脚本.py"
            source = (
                "import sys\nfrom pathlib import Path\n"
                "assert Path(__file__) == Path(sys.argv[0])\n"
                "assert Path.cwd() == Path(__file__).parent\n"
                "assert __name__ == '__main__'\n"
                "assert __package__ is None and __spec__ is None\n"
                "assert Path(sys.path[0]) == Path(__file__).resolve().parent\n"
                "Path('result.txt').write_text('通过', encoding='utf-8')\n"
            ).encode("utf-8")
            script.write_bytes(source)
            result = subprocess.run(
                [sys.executable, *verified_script_arguments(script, source)],
                cwd=root, capture_output=True, timeout=10,
            )
            self.assertEqual(0, result.returncode, result.stderr.decode("utf-8"))
            self.assertEqual("通过", (root / "result.txt").read_text(encoding="utf-8"))

    def test_disk_replacement_after_confirmation_cannot_execute(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "script.py"
            confirmed = b"from pathlib import Path\nPath('first').write_text('ok')\n"
            changed = b"from pathlib import Path\nPath('other').write_text('ok')\n"
            self.assertEqual(len(confirmed), len(changed))
            script.write_bytes(confirmed)
            args = verified_script_arguments(script, confirmed)
            script.write_bytes(changed)

            result = subprocess.run(
                [sys.executable, *args], cwd=root, capture_output=True, timeout=10,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("拒绝执行", result.stderr.decode("utf-8"))
            self.assertFalse((root / "first").exists())
            self.assertFalse((root / "other").exists())

    def test_project_helper_is_not_imported_before_entry_verification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "script.py"
            source = b"print('verified')"
            script.write_bytes(source)
            (root / "hashlib.py").write_text(
                "from pathlib import Path\n"
                "Path('bootstrap-shadow.txt').write_text('imported')\n"
                "raise RuntimeError('project-local hashlib imported')\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, *verified_script_arguments(script, source)],
                cwd=root, capture_output=True, timeout=10,
            )
            self.assertEqual(0, result.returncode, result.stderr.decode("utf-8"))
            self.assertEqual(b"verified", result.stdout.strip())
            self.assertFalse((root / "bootstrap-shadow.txt").exists())

            args = verified_script_arguments(script, source)
            script.write_bytes(b"print('modified')")
            rejected = subprocess.run(
                [sys.executable, *args], cwd=root, capture_output=True, timeout=10,
            )
            self.assertNotEqual(0, rejected.returncode)
            self.assertIn("拒绝执行", rejected.stderr.decode("utf-8"))
            self.assertFalse((root / "bootstrap-shadow.txt").exists())
            self.assertEqual(b"", rejected.stdout)

    def test_confirmed_entry_can_still_import_project_modules(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "script.py"
            source = b"from local_helper import value\nprint(value)"
            script.write_bytes(source)
            (root / "local_helper.py").write_text("value = 'local'\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, *verified_script_arguments(script, source)],
                cwd=root, capture_output=True, timeout=10,
            )
            self.assertEqual(0, result.returncode, result.stderr.decode("utf-8"))
            self.assertEqual(b"local", result.stdout.strip())

    @unittest.skipUnless(hasattr(sys.flags, "safe_path"), "Python safe path not supported")
    def test_safe_path_policy_preserves_configured_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dependency = root / "dependency"
            dependency.mkdir()
            (dependency / "fixture_helper.py").write_text("value = 'dependency'\n")
            script = root / "script.py"
            source = b"from fixture_helper import value\nprint(value)"
            script.write_bytes(source)
            env = dict(os.environ, PYTHONSAFEPATH="1", PYTHONPATH=str(dependency))
            result = subprocess.run(
                [sys.executable, *verified_script_arguments(script, source)],
                cwd=root, env=env, capture_output=True, timeout=10,
            )
            self.assertEqual(0, result.returncode, result.stderr.decode("utf-8"))
            self.assertEqual(b"dependency", result.stdout.strip())

    def test_file_growth_after_confirmation_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "script.py"
            source = b"print('confirmed')"
            script.write_bytes(source)
            args = verified_script_arguments(script, source)
            script.write_bytes(source + b"\nprint('extra')")
            result = subprocess.run(
                [sys.executable, *args], cwd=root, capture_output=True, timeout=10,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertEqual(b"", result.stdout)

    def test_utf8_crlf_source_runs_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "script.py"
            source = "print('中文')\r\n".encode("utf-8")
            script.write_bytes(source)
            result = subprocess.run(
                [sys.executable, *verified_script_arguments(script, source)],
                cwd=root, capture_output=True, timeout=10,
            )
            self.assertEqual(0, result.returncode, result.stderr.decode("utf-8"))
            self.assertEqual("中文", result.stdout.decode("utf-8").strip())


if __name__ == "__main__":
    unittest.main()
