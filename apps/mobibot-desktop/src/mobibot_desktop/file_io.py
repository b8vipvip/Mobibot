"""桌面端 UTF-8 文件的安全写入。"""

from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile


def write_utf8_atomically(target: Path, content: str) -> None:
    """完整写入并提交后才替换目标；失败时不回退到原地覆盖。"""
    payload = content.encode("utf-8")
    output = QSaveFile(str(target))
    output.setDirectWriteFallback(False)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    if output.write(payload) != len(payload):
        error = output.errorString()
        output.cancelWriting()
        raise OSError(error)
    if not output.commit():
        raise OSError(output.errorString())
