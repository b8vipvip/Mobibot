"""Windows 原生窗口托管：将官方 scrcpy SDL 窗口挂入 Qt 工作区。"""

from __future__ import annotations

import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QWidget


class WindowEmbedError(RuntimeError):
    """Windows scrcpy 窗口嵌入失败。"""


class Win32WindowHost(QObject):
    """通过 Win32 SetParent 托管 scrcpy 原生窗口，不触碰 scrcpy 私有协议。

    仅支持 Windows。调用方必须保证 scrcpy 窗口标题唯一，并在进程退出时
    调用 detach()。窗口查找采用短轮询，以适配 SDL 窗口创建晚于 QProcess.started
    的情况。
    """

    embedded = Signal()
    failed = Signal(str)

    POLL_INTERVAL_MS = 150
    MAX_WAIT_MS = 10000

    def __init__(
        self,
        container: QWidget,
        window_title: str,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        if sys.platform != "win32":
            raise WindowEmbedError("scrcpy 原生窗口嵌入目前仅支持 Windows。")
        if not window_title.strip():
            raise ValueError("scrcpy 窗口标题不能为空")
        self.container = container
        self.window_title = window_title
        self._hwnd: int | None = None
        self._elapsed_ms = 0
        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._try_embed)
        self.container.installEventFilter(self)

    @property
    def is_embedded(self) -> bool:
        return self._hwnd is not None

    def start(self) -> None:
        if self._hwnd is not None:
            return
        self._elapsed_ms = 0
        self._timer.start()

    def detach(self) -> None:
        self._timer.stop()
        if self._hwnd is None:
            return
        try:
            import ctypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            hwnd = wintypes.HWND(self._hwnd)
            # 恢复为顶层窗口；scrcpy 即将退出时也可安全执行。
            user32.SetParent(hwnd, None)
            style = user32.GetWindowLongW(hwnd, -16)
            style = (style & ~0x40000000) | 0x80000000
            user32.SetWindowLongW(hwnd, -16, style)
            user32.ShowWindow(hwnd, 5)
        except (OSError, AttributeError):
            pass
        self._hwnd = None

    def eventFilter(self, watched: QObject, event: object) -> bool:
        if watched is self.container and self._hwnd is not None:
            self._resize_child()
        return super().eventFilter(watched, event)

    def _try_embed(self) -> None:
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.FindWindowW.restype = wintypes.HWND
        hwnd = user32.FindWindowW(None, self.window_title)
        if hwnd:
            if not self._set_parent(hwnd):
                error = ctypes.get_last_error()
                self._timer.stop()
                self.failed.emit(f"嵌入 scrcpy 窗口失败，Win32 错误码：{error}")
                return
            self._hwnd = int(hwnd)
            self._resize_child()
            self.embedded.emit()
            self._timer.stop()
            return

        self._elapsed_ms += self.POLL_INTERVAL_MS
        if self._elapsed_ms >= self.MAX_WAIT_MS:
            self._timer.stop()
            self.failed.emit(
                "等待 scrcpy 窗口超时。请确认 scrcpy 已启动，且窗口标题未被其他程序占用。"
            )

    def _set_parent(self, hwnd: int) -> bool:
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        handle = wintypes.HWND(hwnd)
        parent = wintypes.HWND(int(self.container.winId()))
        user32.SetLastError(0)
        user32.SetParent(handle, parent)
        if ctypes.get_last_error():
            return False
        GWL_STYLE = -16
        WS_CHILD = 0x40000000
        WS_POPUP = 0x80000000
        style = user32.GetWindowLongW(handle, GWL_STYLE)
        user32.SetWindowLongW(handle, GWL_STYLE, (style & ~WS_POPUP) | WS_CHILD)
        user32.ShowWindow(handle, 5)
        return True

    def _resize_child(self) -> None:
        if self._hwnd is None:
            return
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowPos(
            wintypes.HWND(self._hwnd),
            None,
            0,
            0,
            max(1, self.container.width()),
            max(1, self.container.height()),
            0x0004 | 0x0010,
        )
