"""Launch only the exact initial Python script bytes confirmed in the workbench."""

import hashlib
from pathlib import Path

# The child reads the selected file once, validates the bytes before compiling,
# then executes the same verified bytes. This closes the gap between the editor's
# file check and the interpreter opening the entry script. Imports and child
# processes are outside this initial-entry integrity boundary.
_BOOTSTRAP = """
def _mobibot_run():
    import builtins
    import hashlib
    import os
    import sys
    from importlib.machinery import SourceFileLoader
    from pathlib import Path

    filename, expected, expected_size = sys.argv[1:]
    size = int(expected_size)
    with Path(filename).open("rb") as stream:
        source = stream.read(size + 1)
    if len(source) != size or hashlib.sha256(source).hexdigest() != expected:
        raise SystemExit("已确认的脚本内容发生变化，拒绝执行。请重新检查并确认。")
    code = compile(source.decode("utf-8"), filename, "exec")
    sys.argv = [filename]
    sys.path[0] = os.path.dirname(os.path.realpath(filename))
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
    return ["-X", "utf8", "-u", "-c", _BOOTSTRAP, str(path), expected, str(len(source))]
