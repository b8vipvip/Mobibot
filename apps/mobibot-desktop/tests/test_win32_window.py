"""Windows scrcpy 窗口托管平台边界测试。"""

import sys

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from mobibot_desktop.scrcpy.win32_window import Win32WindowHost, WindowEmbedError


def test_non_windows_platform_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    with pytest.raises(WindowEmbedError, match="仅支持 Windows"):
        Win32WindowHost(container, "Mobibot")
    container.close()
    app.quit()


def test_empty_title_can_be_initialized_but_cannot_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "")
    with pytest.raises(ValueError, match="必须设置 scrcpy 窗口标题"):
        host.start()
    container.close()
    app.quit()
