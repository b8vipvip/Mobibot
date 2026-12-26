"""Windows 原生窗口托管：将官方 scrcpy SDL 窗口挂入 Qt 工作区。"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QObject, QTimer, Signal
from PySide6.QtWidgets import QWidget


class WindowEmbedError(RuntimeError):
    """Windows scrcpy 窗口嵌入失败。"""


class Win32WindowHost(QObject):
    """通过 Win32 SetParent 托管 scrcpy 原生窗口，不触碰 scrcpy 私有协议。"""

    embedded = Signal()
    viewport_resized = Signal()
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
        # 主窗口可先创建托管器，再在用户选择设备时设置唯一窗口标题。
        self.container = container
        self.window_title = window_title
        self._hwnd: int | None = None
        self._expected_pid: int | None = None
        self._expected_title: str | None = None
        self._generation = 0
        self._elapsed_ms = 0
        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._try_embed)
        self.container.installEventFilter(self)
        # DPI/显示器变化事件通常发给顶层窗口；客户区物理像素可能改变，
        # 即使嵌入容器的 Qt 逻辑尺寸没有变化，也必须重新调整原生子窗口。
        self._top_level = self.container.window()
        if self._top_level is not self.container:
            self._top_level.installEventFilter(self)

    @property
    def is_embedded(self) -> bool:
        if self._hwnd is None:
            return False
        if not self._owns_window(self._hwnd):
            self._hwnd = None
            return False
        return True

    def start(self, process_id: int | None = None) -> None:
        if not self.window_title.strip():
            raise ValueError("启动窗口托管前必须设置 scrcpy 窗口标题")
        if type(process_id) is not int or not 0 < process_id <= 0xFFFFFFFF:
            raise ValueError("启动窗口托管前必须核实当前 scrcpy 子进程 PID")
        if (
            self._hwnd is not None and self._expected_pid == process_id
            and self._expected_title == self.window_title and self._owns_window(self._hwnd)
        ):
            return
        self.detach()
        self._expected_pid = process_id
        self._expected_title = self.window_title
        self._generation += 1
        self._elapsed_ms = 0
        self._timer.start()

    def focus_child(self) -> bool:
        """把键盘焦点交给已嵌入的 scrcpy 原生子窗口。"""
        if not self.is_embedded or self._hwnd is None:
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        hwnd = wintypes.HWND(self._hwnd)
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.AttachThreadInput.argtypes = [
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.BOOL,
        ]
        user32.AttachThreadInput.restype = wintypes.BOOL
        user32.SetFocus.argtypes = [wintypes.HWND]
        user32.SetFocus.restype = wintypes.HWND
        user32.GetFocus.argtypes = []
        user32.GetFocus.restype = wintypes.HWND
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD

        current_thread = kernel32.GetCurrentThreadId()
        target_thread = user32.GetWindowThreadProcessId(hwnd, None)
        if not target_thread or not self._owns_window(self._hwnd):
            return False
        attached = target_thread != current_thread
        if attached and not user32.AttachThreadInput(
            current_thread, target_thread, True
        ):
            return False
        try:
            if not self._owns_window(self._hwnd):
                return False
            user32.SetFocus(hwnd)
            focused = user32.GetFocus()
            return int(focused or 0) == self._hwnd
        finally:
            if attached:
                user32.AttachThreadInput(current_thread, target_thread, False)

    def detach(self) -> None:
        self._timer.stop()
        self._generation += 1
        if self._hwnd is None or not self._owns_window(self._hwnd):
            self._hwnd = None
            self._expected_pid = None
            self._expected_title = None
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            hwnd = wintypes.HWND(self._hwnd)
            user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
            user32.SetParent.restype = wintypes.HWND
            get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
            set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            get_style.argtypes = [wintypes.HWND, ctypes.c_int]
            get_style.restype = ctypes.c_ssize_t
            set_style.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            set_style.restype = ctypes.c_ssize_t
            user32.SetParent(hwnd, None)
            style = get_style(hwnd, -16)
            set_style(hwnd, -16, (style & ~0x40000000) | 0x80000000)
            user32.ShowWindow(hwnd, 5)
        except (OSError, AttributeError):
            pass
        finally:
            self._hwnd = None
            self._expected_pid = None
            self._expected_title = None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        # Qt 对象销毁/延迟删除时，原生事件队列可能晚于 Python 属性清理；
        # 防御性读取，避免析构阶段的 resize 事件抛出异常。
        container = getattr(self, "container", None)
        top_level = getattr(self, "_top_level", None)
        if container is None:
            return super().eventFilter(watched, event)
        event_type = event.type()
        if watched is container and event_type == QEvent.Type.Resize:
            self._resize_child()
        elif watched is top_level:
            screen_change_types = {QEvent.Type.ScreenChangeInternal}
            dpr_change = getattr(QEvent.Type, "DevicePixelRatioChange", None)
            if dpr_change is not None:
                screen_change_types.add(dpr_change)
            if event_type in screen_change_types:
                self._resize_child()
        return super().eventFilter(watched, event)

    def _try_embed(self) -> None:
        if self._expected_pid is None or self._expected_title is None:
            return
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        hwnd = user32.FindWindowW(None, self._expected_title)
        if hwnd and self._owns_window(int(hwnd)):
            if not self._set_parent(int(hwnd)):
                error = ctypes.get_last_error()
                self._timer.stop()
                self.failed.emit(f"嵌入 scrcpy 窗口失败，Win32 错误码：{error}")
                return
            self._hwnd = int(hwnd)
            self._timer.stop()
            if self._resize_child():
                self.embedded.emit()
            return

        self._elapsed_ms += self.POLL_INTERVAL_MS
        if self._elapsed_ms >= self.MAX_WAIT_MS:
            self._timer.stop()
            self.failed.emit(
                "等待当前 scrcpy 子进程的专属窗口超时，未嵌入其他进程窗口。"
            )

    def _set_parent(self, hwnd: int) -> bool:
        if not self._owns_window(hwnd):
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        handle = wintypes.HWND(hwnd)
        parent = wintypes.HWND(int(self.container.winId()))
        user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
        user32.SetParent.restype = wintypes.HWND
        get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_style.argtypes = [wintypes.HWND, ctypes.c_int]
        get_style.restype = ctypes.c_ssize_t
        set_style.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_style.restype = ctypes.c_ssize_t
        ctypes.set_last_error(0)
        user32.SetParent(handle, parent)
        if ctypes.get_last_error():
            return False
        style = get_style(handle, -16)
        set_style(handle, -16, (style & ~0x80000000) | 0x40000000)
        user32.ShowWindow(handle, 5)
        return True

    @staticmethod
    def _window_process_id(hwnd: int) -> int | None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        pid = wintypes.DWORD()
        thread_id = user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value) if thread_id and pid.value else None

    def _owns_window(self, hwnd: int) -> bool:
        return (
            self._expected_pid is not None and self._is_window_valid(hwnd)
            and self._window_process_id(hwnd) == self._expected_pid
        )

    @staticmethod
    def _is_window_valid(hwnd: int) -> bool:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsWindow.restype = wintypes.BOOL
        return bool(user32.IsWindow(wintypes.HWND(hwnd)))

    def _resize_child(self) -> bool:
        if self._hwnd is None:
            return False
        if not self._owns_window(self._hwnd):
            self._hwnd = None
            self.failed.emit("scrcpy 投屏窗口已意外关闭，正在清理投屏进程。")
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        rect = wintypes.RECT()
        user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetClientRect.restype = wintypes.BOOL
        if not user32.GetClientRect(wintypes.HWND(int(self.container.winId())), ctypes.byref(rect)):
            error = ctypes.get_last_error()
            self.failed.emit(f"读取投屏容器客户区失败，Win32 错误码：{error}")
            return False
        # QWidget.width()/height() 是 Qt 逻辑像素；Win32 SetWindowPos 需要
        # 原生客户区物理像素。高 DPI 缩放时必须使用 GetClientRect 的结果。
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        ctypes.set_last_error(0)
        resized = user32.SetWindowPos(
            wintypes.HWND(self._hwnd),
            None,
            0,
            0,
            max(1, rect.right - rect.left),
            max(1, rect.bottom - rect.top),
            0x0004 | 0x0010,
        )
        if not resized:
            error = ctypes.get_last_error()
            self.failed.emit(
                f"调整 scrcpy 投屏窗口尺寸失败，Win32 错误码：{error}"
            )
            return False
        # 延迟到所有 Qt resize/screen-change 事件过滤器执行完毕后再确认。
        # 否则宿主先发出 ready，覆盖层随后处理同一事件又会立即锁住输入。
        revision, hwnd = self._generation, self._hwnd
        QTimer.singleShot(0, lambda: self._publish_viewport_ready(revision, hwnd))
        return True

    def _publish_viewport_ready(self, generation: int, hwnd: int | None) -> None:
        if (
            hwnd is not None and self._generation == generation
            and self._hwnd == hwnd and self._owns_window(hwnd)
        ):
            self.viewport_resized.emit()
