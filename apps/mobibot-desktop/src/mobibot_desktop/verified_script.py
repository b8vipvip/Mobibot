"""Launch only the exact initial Python script bytes confirmed in the workbench."""

import hashlib
from pathlib import Path

# The child reads the selected file once, validates the bytes before compiling,
# then executes the same verified bytes. This closes the gap between the editor's
# file check and the interpreter opening the entry script. Imports and child
# processes are outside this initial-entry integrity boundary.
_BOOTSTRAP = """
def _mobibot_run():
    # -c normally puts the working directory first. Do not import helper
    # modules from the selected project before its entry bytes are checked.
    import sys
    original_path = sys.path[:]
    sys.path[:] = [item for item in original_path if item not in ("", ".")]
    import os
    filename, expected, expected_size = sys.argv[1:]
    project_dirs = {
        os.path.normcase(os.path.realpath(os.getcwd())),
        os.path.normcase(os.path.realpath(os.path.dirname(filename))),
    }
    sys.path[:] = [
        item for item in sys.path
        if os.path.normcase(os.path.realpath(item)) not in project_dirs
    ]
    import builtins
    import hashlib
    # -S skips automatic .pth/sitecustomize execution until the exact entry
    # bytes have passed verification. Import the standard site module while
    # project directories are still removed; invoke its normal setup below.
    import site
    from importlib.machinery import SourceFileLoader
    from pathlib import Path
    size = int(expected_size)
    with Path(filename).open("rb") as stream:
        source = stream.read(size + 1)
    if len(source) != size or hashlib.sha256(source).hexdigest() != expected:
        raise SystemExit("已确认的脚本内容发生变化，拒绝执行。请重新检查并确认。")
    code = compile(source.decode("utf-8"), filename, "exec")
    sys.argv = [filename]
    # Normal CPython runs site before adding the command/script path at
    # sys.path[0]. Reproduce that order so ordinary cwd-only sitecustomize
    # is not imported, and keep explicitly configured dependencies.
    normal_entry = bool(original_path and original_path[0] == "")
    sys.path[:] = original_path[1:] if normal_entry else original_path
    site.main()
    if normal_entry:
        sys.path.insert(0, os.path.dirname(os.path.realpath(filename)))
    loader = SourceFileLoader("__main__", filename)
    namespace = sys.modules["__main__"].__dict__
    namespace.clear()
    namespace.update({
        "__name__": "__main__",
        "__file__": filename,
        "__cached__": None,
        "__package__": None,
        "__spec__": None,
        "__loader__": loader,
        "__builtins__": builtins,
    })
    exec(code, namespace, namespace)

_mobibot_run()
"""


def verified_script_arguments(path: Path, source: bytes) -> list[str]:
    """Build interpreter arguments containing only the expected source digest and path."""
    if not path.is_absolute():
        raise ValueError("脚本路径必须为绝对路径")
    expected = hashlib.sha256(source).hexdigest()
    return ["-X", "utf8", "-u", "-S", "-c", _BOOTSTRAP, str(path), expected, str(len(source))]
