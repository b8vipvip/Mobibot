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


def test_resize_uses_native_client_rect_pixels_not_qt_logical_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes
    from ctypes import wintypes

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    class FakeUser32:
        def __init__(self):
            self.position = None
            self.IsWindow = FakeFunction(lambda hwnd: 1)
            self.GetClientRect = FakeFunction(self.get_client_rect)
            self.SetWindowPos = FakeFunction(self.set_window_pos)

        @staticmethod
        def get_client_rect(hwnd, rect_pointer):
            rect = ctypes.cast(
                rect_pointer, ctypes.POINTER(wintypes.RECT)
            ).contents
            rect.left = 0
            rect.top = 0
            rect.right = 1600
            rect.bottom = 1200
            return 1

        def set_window_pos(self, hwnd, after, x, y, width, height, flags):
            self.position = (x, y, width, height)
            return 1

    monkeypatch.setattr(sys, "platform", "win32")
    fake = FakeUser32()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: fake, raising=False)
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    container.resize(800, 600)  # Qt logical pixels at 200% DPI.
    host = Win32WindowHost(container, "Mobibot")
    resized_events: list[str] = []
    host.viewport_resized.connect(lambda: resized_events.append("ready"))
    host._expected_pid = 321
    monkeypatch.setattr(host, "_window_process_id", lambda hwnd: 321)
    host._hwnd = 123
    host._resize_child()
    assert fake.position == (0, 0, 1600, 1200)
    assert not resized_events
    app.processEvents()
    assert resized_events == ["ready"]
    host._hwnd = None
    container.close()
    app.quit()


def test_resize_reports_set_window_pos_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes
    from ctypes import wintypes

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    class FakeUser32:
        def __init__(self):
            self.IsWindow = FakeFunction(lambda hwnd: 1)
            self.GetClientRect = FakeFunction(self.get_client_rect)
            self.SetWindowPos = FakeFunction(lambda *args: 0)

        @staticmethod
        def get_client_rect(hwnd, rect_pointer):
            rect = ctypes.cast(
                rect_pointer, ctypes.POINTER(wintypes.RECT)
            ).contents
            rect.left = 0
            rect.top = 0
            rect.right = 800
            rect.bottom = 600
            return 1

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: FakeUser32(), raising=False)
    monkeypatch.setattr(ctypes, "set_last_error", lambda value: None, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 1400, raising=False)
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "Mobibot")
    failures: list[str] = []
    host.failed.connect(failures.append)
    host._expected_pid = 321
    monkeypatch.setattr(host, "_window_process_id", lambda hwnd: 321)
    host._hwnd = 123

    host._resize_child()

    assert failures == ["调整 scrcpy 投屏窗口尺寸失败，Win32 错误码：1400"]
    assert host._hwnd == 123
    host._hwnd = None
    container.close()
    app.quit()


def test_stale_window_handle_does_not_block_a_new_embed_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    class FakeUser32:
        def __init__(self):
            self.IsWindow = FakeFunction(lambda hwnd: 0)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: FakeUser32(), raising=False)
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "Mobibot")
    host._expected_pid = 321
    monkeypatch.setattr(host, "_window_process_id", lambda hwnd: 321)
    host._hwnd = 123
    assert not host.is_embedded
    assert host._hwnd is None
    host.start(321)
    assert host._timer.isActive()
    host._timer.stop()
    container.close()
    app.quit()


def test_resize_reports_destroyed_scrcpy_window_and_clears_handle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    class FakeUser32:
        def __init__(self):
            self.IsWindow = FakeFunction(lambda hwnd: 0)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: FakeUser32(), raising=False)
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "Mobibot")
    failures: list[str] = []
    host.failed.connect(failures.append)
    host._expected_pid = 321
    monkeypatch.setattr(host, "_window_process_id", lambda hwnd: 321)
    host._hwnd = 123
    host._resize_child()
    assert host._hwnd is None
    assert failures == ["scrcpy 投屏窗口已意外关闭，正在清理投屏进程。"]
    container.close()
    app.quit()


@pytest.mark.parametrize("resize_succeeds", [False, True])
def test_initial_resize_controls_embedded_signal(
    monkeypatch: pytest.MonkeyPatch, resize_succeeds: bool
) -> None:
    import ctypes
    from unittest.mock import Mock

    user32 = Mock()
    user32.FindWindowW.return_value = 123
    user32.IsWindow.return_value = 1
    user32.GetClientRect.return_value = 1
    user32.SetWindowPos.return_value = int(resize_succeeds)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: user32, raising=False)
    monkeypatch.setattr(ctypes, "set_last_error", lambda value: None, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 1400, raising=False)
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "Mobibot")
    monkeypatch.setattr(host, "_set_parent", lambda hwnd: True)
    events: list[str] = []
    viewport_events: list[str] = []
    host.embedded.connect(lambda: events.append("embedded"))
    host.viewport_resized.connect(lambda: viewport_events.append("ready"))
    host.failed.connect(events.append)

    monkeypatch.setattr(host, "_window_process_id", lambda hwnd: 321)
    host.start(321)
    host._try_embed()

    if resize_succeeds:
        assert events == ["embedded"]
        assert not viewport_events
        app.processEvents()
        assert viewport_events == ["ready"]
    else:
        app.processEvents()
        assert events == ["调整 scrcpy 投屏窗口尺寸失败，Win32 错误码：1400"]
        assert not viewport_events
    assert not host._timer.isActive()
    host._hwnd = None
    container.close()
    app.quit()


def test_focus_child_attaches_foreign_input_thread_and_sets_focus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    class FakeUser32:
        def __init__(self):
            self.focused = 0
            self.attach_calls = []
            self.IsWindow = FakeFunction(lambda hwnd: 1)
            self.GetWindowThreadProcessId = FakeFunction(lambda hwnd, process: 200)
            self.AttachThreadInput = FakeFunction(self.attach)
            self.SetFocus = FakeFunction(self.set_focus)
            self.GetFocus = FakeFunction(lambda: self.focused)

        def attach(self, current, target, attach):
            self.attach_calls.append((current, target, bool(attach)))
            return 1

        def set_focus(self, hwnd):
            self.focused = int(hwnd.value or 0)
            return 0

    class FakeKernel32:
        GetCurrentThreadId = FakeFunction(lambda: 100)

    fake_user32 = FakeUser32()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        ctypes,
        "WinDLL",
        lambda name, **kwargs: fake_user32 if name == "user32" else FakeKernel32(),
        raising=False,
    )
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "Mobibot")
    host._expected_pid = 321
    monkeypatch.setattr(host, "_window_process_id", lambda hwnd: 321)
    host._hwnd = 123

    assert host.focus_child()
    assert fake_user32.focused == 123
    assert fake_user32.attach_calls == [(100, 200, True), (100, 200, False)]
    host._hwnd = None
    container.close()
    app.quit()


def test_focus_child_returns_false_when_input_thread_cannot_attach(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    class FakeUser32:
        def __init__(self):
            self.SetFocus = FakeFunction(lambda hwnd: 0)
            self.GetFocus = FakeFunction(lambda: 0)
            self.IsWindow = FakeFunction(lambda hwnd: 1)
            self.GetWindowThreadProcessId = FakeFunction(lambda hwnd, process: 200)
            self.AttachThreadInput = FakeFunction(lambda *args: 0)

    class FakeKernel32:
        GetCurrentThreadId = FakeFunction(lambda: 100)

    fake = FakeUser32()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        ctypes,
        "WinDLL",
        lambda name, **kwargs: fake if name == "user32" else FakeKernel32(),
        raising=False,
    )
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "Mobibot")
    host._expected_pid = 321
    monkeypatch.setattr(host, "_window_process_id", lambda hwnd: 321)
    host._hwnd = 123

    assert not host.focus_child()
    host._hwnd = None
    container.close()
    app.quit()


def test_matching_title_from_wrong_pid_is_never_embedded(monkeypatch):
    import ctypes
    from ctypes import wintypes
    from unittest.mock import Mock

    user32 = Mock()
    user32.FindWindowW.return_value = 123
    user32.IsWindow.return_value = 1

    def wrong_pid(hwnd, pointer):
        ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD)).contents.value = 456
        return 20

    user32.GetWindowThreadProcessId.side_effect = wrong_pid
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: user32, raising=False)
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "same title")
    attach = Mock(return_value=True)
    monkeypatch.setattr(host, "_set_parent", attach)
    host.start(321)
    try:
        host._try_embed()
        attach.assert_not_called()
        assert not host.is_embedded
        assert host._timer.isActive()
    finally:
        host.detach()
        container.close()
        app.quit()


def test_reused_hwnd_cannot_resize_focus_or_detach_other_pid(monkeypatch):
    import ctypes
    from ctypes import wintypes
    from unittest.mock import Mock

    user32 = Mock()
    user32.IsWindow.return_value = 1

    def replaced_pid(hwnd, pointer):
        ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD)).contents.value = 456
        return 20

    user32.GetWindowThreadProcessId.side_effect = replaced_pid
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: user32, raising=False)
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "Mobibot")
    host.start(321)
    try:
        host._hwnd = 123
        assert not host.focus_child()
        host._hwnd = 123
        assert not host._resize_child()
        host._hwnd = 123
        host.detach()
        user32.SetFocus.assert_not_called()
        user32.SetWindowPos.assert_not_called()
        user32.SetParent.assert_not_called()
    finally:
        host.detach()
        container.close()
        app.quit()


def test_old_resize_ready_signal_cannot_authorize_replacement(monkeypatch):
    from unittest.mock import Mock

    monkeypatch.setattr(sys, "platform", "win32")
    app = QApplication.instance() or QApplication([])
    container = QWidget()
    host = Win32WindowHost(container, "Mobibot")
    host.start(321)
    host._hwnd = 123
    monkeypatch.setattr(host, "_owns_window", lambda hwnd: True)
    ready = Mock()
    host.viewport_resized.connect(ready)
    old_generation = host._generation
    host._generation += 1
    host._hwnd = 456
    host._publish_viewport_ready(old_generation, 123)
    ready.assert_not_called()
    host._hwnd = None
    host.detach()
    container.close()
    app.quit()
