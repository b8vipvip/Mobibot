"""Windows scrcpy 窗口托管平台边界测试。"""

import sys

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from mobibot_desktop.scrcpy.win32_window import Win32WindowHost, WindowEmbedError


def test_non_windows_platform_is_rejected() -> None:
    if sys.platform == "win32":
        pytest.skip("该测试只验证非 Windows 平台拒绝行为")
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    with pytest.raises(WindowEmbedError, match="仅支持 Windows"):
        Win32WindowHost(container, "Mobibot")
    container.close()
    app.quit()
