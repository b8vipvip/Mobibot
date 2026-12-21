"""Windows scrcpy 窗口托管边界测试。"""

import sys

import pytest

from mobibot_desktop.scrcpy.win32_window import Win32WindowHost, WindowEmbedError


def test_non_windows_platform_is_rejected(qtbot) -> None:
    if sys.platform == "win32":
        pytest.skip("该测试只验证非 Windows 平台拒绝行为")
    from PySide6.QtWidgets import QWidget

    container = QWidget()
    qtbot.addWidget(container)
    with pytest.raises(WindowEmbedError, match="仅支持 Windows"):
        Win32WindowHost(container, "Mobibot")
