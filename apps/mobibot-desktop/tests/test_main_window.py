"""主窗口投屏失败后的进程清理测试。"""

from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton

from mobibot_desktop.main_window import MainWindow


def test_scrcpy_embedding_failure_stops_process_and_detaches_window() -> None:
    app = QApplication.instance() or QApplication([])

    class OverlayStub:
        hidden = False
        enabled = True

        def hide(self) -> None:
            self.hidden = True

        def setEnabled(self, enabled: bool) -> None:
            self.enabled = enabled

    class ScrcpyStub:
        stopped = False
        is_running = False

        def stop(self) -> None:
            self.stopped = True

    class WindowHostStub:
        detached = False

        def detach(self) -> None:
            self.detached = True

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window.touch_overlay = OverlayStub()
    window.scrcpy = ScrcpyStub()
    window.device_panel = type("DevicePanelStub", (), {"selected_device": None})()
    window._window_host = WindowHostStub()
    window._mirroring_serial = None
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    window.start_mirroring_button.setEnabled(False)
    window.stop_mirroring_button.setEnabled(True)

    window._on_scrcpy_failed("窗口嵌入超时")

    assert window.touch_overlay.hidden
    assert window.scrcpy.stopped
    assert window._window_host.detached
    assert not window.start_mirroring_button.isEnabled()
    assert not window.stop_mirroring_button.isEnabled()

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_switching_selected_device_stops_old_device_mirroring() -> None:
    from types import SimpleNamespace

    app = QApplication.instance() or QApplication([])

    class OverlayStub:
        hidden = False

        def hide(self) -> None:
            self.hidden = True

        def set_device_size(self, size) -> None:
            self.device_size = size

        def setEnabled(self, enabled):
            self.enabled = enabled

    class ControlsStub:
        def set_device(self, device) -> None:
            self.device = device

    class ScrcpyStub:
        is_running = True
        stopped = False

        def stop(self) -> None:
            self.stopped = True

    class HostStub:
        detached = False

        def detach(self) -> None:
            self.detached = True

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._mirroring_serial = "phone-old"
    window.touch_overlay = OverlayStub()
    window.touch_controls = ControlsStub()
    window.screen_inspector = ControlsStub()
    window.script_panel = ControlsStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = HostStub()
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    window.start_mirroring_button.setEnabled(False)
    window.stop_mirroring_button.setEnabled(True)

    new_device = SimpleNamespace(serial="phone-new", screen_size=None, is_ready=True)
    window._on_device_selected(new_device)

    assert window._mirroring_serial is None
    assert window.scrcpy.stopped
    assert window.touch_overlay.hidden
    assert window._window_host.detached
    assert not window.start_mirroring_button.isEnabled()
    assert not window.stop_mirroring_button.isEnabled()
    assert window.touch_controls.device is new_device
    assert window.screen_inspector.device is new_device
    assert window.script_panel.device is new_device

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_selecting_same_device_keeps_current_mirroring_session() -> None:
    from types import SimpleNamespace

    app = QApplication.instance() or QApplication([])

    class OverlayStub:
        def set_device_size(self, size) -> None:
            self.device_size = size

        def setEnabled(self, enabled):
            self.enabled = enabled

    class ControlsStub:
        def set_device(self, device) -> None:
            self.device = device

    class ScrcpyStub:
        is_running = True
        stopped = False

        def stop(self) -> None:
            self.stopped = True

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._mirroring_serial = "phone-same"
    window.touch_overlay = OverlayStub()
    window.touch_controls = ControlsStub()
    window.screen_inspector = ControlsStub()
    window.script_panel = ControlsStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = None
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    device = SimpleNamespace(serial="phone-same", screen_size=None, is_ready=True)

    window._on_device_selected(device)

    assert window._mirroring_serial == "phone-same"
    assert not window.scrcpy.stopped
    assert window.touch_controls.device is device

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_offline_selected_device_stops_mirroring_and_disables_overlay() -> None:
    from types import SimpleNamespace

    from mobibot import DeviceState, ScreenSize

    app = QApplication.instance() or QApplication([])

    class OverlayStub:
        hidden = False
        device_size = "unset"

        def hide(self) -> None:
            self.hidden = True

        def set_device_size(self, size) -> None:
            self.device_size = size

        def setEnabled(self, enabled):
            self.enabled = enabled

    class ControlsStub:
        def set_device(self, device) -> None:
            self.device = device

    class ScrcpyStub:
        is_running = True
        stopped = False

        def stop(self) -> None:
            self.stopped = True

    class HostStub:
        detached = False

        def detach(self) -> None:
            self.detached = True

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._mirroring_serial = "phone-disconnected"
    window.touch_overlay = OverlayStub()
    window.touch_controls = ControlsStub()
    window.screen_inspector = ControlsStub()
    window.script_panel = ControlsStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = HostStub()
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    window.start_mirroring_button.setEnabled(False)
    window.stop_mirroring_button.setEnabled(True)

    offline = SimpleNamespace(
        serial="phone-disconnected",
        state=DeviceState.OFFLINE,
        screen_size=ScreenSize(1080, 2400),
        is_ready=False,
    )
    window._on_device_selected(offline)

    assert window.scrcpy.stopped
    assert window.touch_overlay.hidden
    assert window.touch_overlay.device_size is None
    assert window._mirroring_serial is None
    assert not window.start_mirroring_button.isEnabled()

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_mirroring_start_is_disabled_without_ready_selected_device() -> None:
    from types import SimpleNamespace

    app = QApplication.instance() or QApplication([])

    class DevicePanelStub:
        selected_device = None

    class ScrcpyStub:
        is_running = False

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window.device_panel = DevicePanelStub()
    window.scrcpy = ScrcpyStub()
    window._mirroring_serial = None
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()

    window._update_mirroring_controls()
    assert not window.start_mirroring_button.isEnabled()
    assert not window.stop_mirroring_button.isEnabled()

    window.device_panel.selected_device = SimpleNamespace(is_ready=True)
    window._update_mirroring_controls()
    assert window.start_mirroring_button.isEnabled()

    window.scrcpy.is_running = True
    window._mirroring_serial = "phone-1"
    window._update_mirroring_controls()
    assert not window.start_mirroring_button.isEnabled()
    assert window.stop_mirroring_button.isEnabled()

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_scrcpy_finished_keeps_start_disabled_if_device_is_offline() -> None:
    from types import SimpleNamespace

    from PySide6.QtCore import QProcess

    app = QApplication.instance() or QApplication([])

    class DevicePanelStub:
        selected_device = None

    class OverlayStub:
        def hide(self) -> None:
            pass

    class ScrcpyStub:
        is_running = False

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window.device_panel = DevicePanelStub()
    window.touch_overlay = OverlayStub()
    window.scrcpy = ScrcpyStub()
    window._mirroring_serial = None
    window._window_host = None
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    window.start_mirroring_button.setEnabled(False)
    window.stop_mirroring_button.setEnabled(False)

    window._on_scrcpy_finished(1, QProcess.ExitStatus.NormalExit)

    assert not window.start_mirroring_button.isEnabled()
    assert not window.stop_mirroring_button.isEnabled()

    window.device_panel.selected_device = SimpleNamespace(is_ready=True)
    window._on_scrcpy_finished(0, QProcess.ExitStatus.NormalExit)
    assert window.start_mirroring_button.isEnabled()

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_mirroring_controls_reject_selected_but_not_ready_device() -> None:
    from types import SimpleNamespace

    app = QApplication.instance() or QApplication([])

    class DevicePanelStub:
        selected_device = SimpleNamespace(is_ready=False)

    class ScrcpyStub:
        is_running = False

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window.device_panel = DevicePanelStub()
    window.scrcpy = ScrcpyStub()
    window._mirroring_serial = None
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()

    window._update_mirroring_controls()

    assert not window.start_mirroring_button.isEnabled()
    assert not window.stop_mirroring_button.isEnabled()

    window.device_panel.selected_device = SimpleNamespace(is_ready=True)
    window._update_mirroring_controls()
    assert window.start_mirroring_button.isEnabled()

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_selected_device_rotation_stops_scrcpy_and_disables_touch_until_reembedded() -> None:
    from types import SimpleNamespace

    from mobibot import ScreenSize
    from PySide6.QtWidgets import QWidget

    app = QApplication.instance() or QApplication([])

    class OverlayStub:
        def __init__(self) -> None:
            self.device_size = None
            self.enabled = True
            self.hidden = False

        def set_device_size(self, size) -> None:
            self.device_size = size
            self.enabled = size is not None

        def setEnabled(self, enabled: bool) -> None:
            self.enabled = enabled

        def hide(self) -> None:
            self.hidden = True

    class ControlsStub:
        def __init__(self, device=None) -> None:
            self._device = device

        def set_device(self, device) -> None:
            self._device = device

    class ScrcpyStub:
        is_running = True
        stopped = False

        def stop(self) -> None:
            self.stopped = True

    class DevicePanelStub:
        selected_device = None

    class HostStub:
        detached = False

        def detach(self) -> None:
            self.detached = True

    portrait_size = ScreenSize(1080, 2400)
    landscape_size = ScreenSize(2400, 1080)
    portrait = SimpleNamespace(
        serial="phone-rotation", is_ready=True, screen_size=portrait_size
    )
    landscape = SimpleNamespace(
        serial="phone-rotation", is_ready=True, screen_size=landscape_size
    )
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._mirroring_serial = "phone-rotation"
    window._pending_mirroring_restart = False
    window.device_panel = DevicePanelStub()
    window.device_panel.selected_device = landscape
    window.touch_overlay = OverlayStub()
    window.touch_controls = ControlsStub(portrait)
    window.screen_inspector = ControlsStub()
    window.script_panel = ControlsStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = HostStub()
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    window.start_mirroring_button.setEnabled(False)
    window.stop_mirroring_button.setEnabled(True)

    window._on_device_selected(landscape)

    assert window.scrcpy.stopped
    assert window._pending_mirroring_restart
    assert window._mirroring_serial is None
    assert window.touch_overlay.hidden
    assert not window.touch_overlay.enabled
    assert window._window_host.detached
    assert window.touch_controls._device is landscape

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_rotation_restart_requires_original_selected_connection(monkeypatch) -> None:
    from types import SimpleNamespace

    from mobibot import ScreenSize
    from PySide6.QtCore import QProcess, QTimer

    app = QApplication.instance() or QApplication([])

    class OverlayStub:
        def __init__(self) -> None:
            self.enabled = True

        def hide(self) -> None:
            pass

        def setEnabled(self, enabled: bool) -> None:
            self.enabled = enabled

        def set_device_size(self, size) -> None:
            self.enabled = size is not None

    class ControlsStub:
        def __init__(self, device=None) -> None:
            self._device = device

        def set_device(self, device) -> None:
            self._device = device

    class ScrcpyStub:
        is_running = True

        def stop(self) -> None:
            pass

    portrait = SimpleNamespace(
        serial="phone-A", is_ready=True, screen_size=ScreenSize(1080, 2400)
    )
    rotated = SimpleNamespace(
        serial="phone-A", is_ready=True, screen_size=ScreenSize(2400, 1080)
    )
    phone_b = SimpleNamespace(
        serial="phone-B", is_ready=True, screen_size=ScreenSize(1080, 2400)
    )
    class DevicePanelStub:
        selected_device = rotated

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._mirroring_serial = "phone-A"
    window._pending_mirroring_restart = False
    window.device_panel = DevicePanelStub()
    window.touch_overlay = OverlayStub()
    window.touch_controls = ControlsStub(portrait)
    window.screen_inspector = ControlsStub()
    window.script_panel = ControlsStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = None
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()

    window._on_device_selected(rotated)
    assert window._pending_mirroring_restart
    window.device_panel.selected_device = phone_b
    window._on_device_selected(phone_b)
    assert not window.touch_overlay.enabled
    assert not window._pending_mirroring_restart

    restarted: list[str] = []
    window.start_mirroring = lambda: restarted.append(
        window.device_panel.selected_device.serial
    )
    monkeypatch.setattr(QTimer, "singleShot", lambda delay, callback: callback())
    window._on_scrcpy_finished(0, QProcess.ExitStatus.NormalExit)

    assert restarted == []
    assert not window._pending_mirroring_restart
    window.deleteLater()
    app.processEvents()
    app.quit()


def test_scrcpy_finished_restarts_pending_rotation_and_waits_for_embed(monkeypatch) -> None:
    from types import SimpleNamespace

    from PySide6.QtCore import QProcess, QTimer

    app = QApplication.instance() or QApplication([])
    actions: list[str] = []

    class OverlayStub:
        def hide(self) -> None:
            actions.append("hide")

    class ScrcpyStub:
        is_running = False

    class DevicePanelStub:
        selected_device = SimpleNamespace(serial="phone-A", is_ready=True)

    class HostStub:
        def detach(self) -> None:
            actions.append("detach")

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._mirroring_serial = None
    window._pending_mirroring_restart = True
    window.device_panel = DevicePanelStub()
    window._pending_rotation_identity = window._connection_identity(window.device_panel.selected_device)
    window.touch_overlay = OverlayStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = HostStub()
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    monkeypatch.setattr(QTimer, "singleShot", lambda delay, callback: actions.append("restart"))
    window.start_mirroring = lambda: actions.append("start-mirroring")

    window._on_scrcpy_finished(0, QProcess.ExitStatus.NormalExit)

    assert actions == ["hide", "detach", "restart"]
    assert not window._pending_mirroring_restart
    window.deleteLater()
    app.processEvents()
    app.quit()


def test_scrcpy_failure_clears_pending_rotation_restart() -> None:
    from types import SimpleNamespace

    from PySide6.QtCore import QProcess

    app = QApplication.instance() or QApplication([])
    actions: list[str] = []

    class OverlayStub:
        def hide(self) -> None:
            actions.append("hide")

        def setEnabled(self, enabled: bool) -> None:
            actions.append(f"enabled:{enabled}")

    class ScrcpyStub:
        is_running = True

        def stop(self) -> None:
            actions.append("stop")

    class DevicePanelStub:
        selected_device = SimpleNamespace(serial="phone-A", is_ready=True)

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._mirroring_serial = "phone-A"
    window._pending_mirroring_restart = True
    window.device_panel = DevicePanelStub()
    window.touch_overlay = OverlayStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = None
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()

    window._on_scrcpy_failed("旋转重建窗口嵌入失败")
    assert not window._pending_mirroring_restart
    assert window._mirroring_serial is None
    assert actions == ["hide", "enabled:False", "stop"]

    window._on_scrcpy_finished(1, QProcess.ExitStatus.NormalExit)
    assert actions == ["hide", "enabled:False", "stop", "hide"]
    window.deleteLater()
    app.processEvents()
    app.quit()


def test_stale_scrcpy_embedded_callback_cannot_enable_touch() -> None:
    from types import SimpleNamespace

    app = QApplication.instance() or QApplication([])
    actions: list[str] = []

    class OverlayStub:
        def setGeometry(self, rect) -> None:
            actions.append("geometry")

        def setEnabled(self, enabled: bool) -> None:
            actions.append(f"enabled:{enabled}")

        def hide(self) -> None:
            actions.append("hide")

        def raise_(self) -> None:
            actions.append("raise")

        def show(self) -> None:
            actions.append("show")

    class ScrcpyStub:
        is_running = True

    class HostStub:
        def detach(self) -> None:
            actions.append("detach")

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._mirroring_serial = "phone-A"
    window.device_panel = SimpleNamespace(
        selected_device=SimpleNamespace(
            serial="phone-B", is_ready=True, screen_size=object()
        )
    )
    window.scrcpy = ScrcpyStub()
    window.touch_overlay = OverlayStub()
    window._window_host = HostStub()

    window._on_scrcpy_embedded()

    assert actions == ["detach", "hide", "enabled:False"]
    window.deleteLater()
    app.processEvents()
    app.quit()


def test_close_defers_teardown_until_script_finished() -> None:
    from types import SimpleNamespace

    from PySide6.QtGui import QCloseEvent

    app = QApplication.instance() or QApplication([])
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    actions: list[str] = []
    window.script_panel = SimpleNamespace(
        has_pending_run=True,
        has_recording_session=False,
        stop_script=lambda: actions.append("cancel-script"),
    )
    window.touch_controls = SimpleNamespace(has_pending_action=False)
    window.python_editor = SimpleNamespace(confirm_replace_document=lambda: True)
    window.device_panel = SimpleNamespace(has_pending_scan=False)
    window.screen_inspector = SimpleNamespace(has_pending_work=False)
    window.refresh_timer = SimpleNamespace(stop=lambda: actions.append("stop-refresh"))
    window._window_host = SimpleNamespace(detach=lambda: actions.append("detach"))
    window.scrcpy = SimpleNamespace(stop=lambda _: actions.append("stop-scrcpy"))

    pending = QCloseEvent()
    window.closeEvent(pending)
    assert not pending.isAccepted()
    assert actions == ["cancel-script"]

    window.script_panel.has_pending_run = False
    final = QCloseEvent()
    window.closeEvent(final)
    assert final.isAccepted()
    assert actions == ["cancel-script", "stop-refresh", "detach", "stop-scrcpy"]

    window.deleteLater()
    app.processEvents()
    app.quit()


def test_manual_input_waits_until_script_finished_signal(monkeypatch) -> None:
    from PySide6.QtCore import QObject, Signal

    from mobibot import DeviceInfo, DeviceState, ScreenSize
    from mobibot.script import AutomationScript, ScriptStep
    from mobibot_desktop.widgets import script_control_panel, touch_controls
    from mobibot_desktop.widgets.device_panel import DevicePanel

    class ScriptThreadStub(QObject):
        started = Signal()
        step_started = Signal(int, str)
        breakpoint_hit = Signal(int, str)
        variables_changed = Signal(dict)
        step_result = Signal(int, str, str, float, str)
        completed = Signal(str, bool)
        failed = Signal(str)
        finished = Signal()

        def __init__(self, *args):
            super().__init__(args[-1])

        def isRunning(self):
            return False

        def start(self):
            pass

    def unexpected_manual_dispatch(*args):
        raise AssertionError("脚本结束回调之前不能派发手动操作")

    monkeypatch.setattr(DevicePanel, "refresh_devices", lambda self: None)
    monkeypatch.setattr(script_control_panel, "_ScriptRunThread", ScriptThreadStub)
    monkeypatch.setattr(touch_controls, "_ActionThread", unexpected_manual_dispatch)
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.refresh_timer.stop()
    device = DeviceInfo(
        serial="phone-fake",
        state=DeviceState.DEVICE,
        model="测试手机",
        screen_size=ScreenSize(1080, 2400),
    )
    controls = window.touch_controls
    panel = window.script_panel
    try:
        window._on_device_selected(device)
        assert controls.tap_button.isEnabled()
        panel._script = AutomationScript(
            name="测试脚本", steps=[ScriptStep(action="wait", params={"seconds": 0.1})]
        )
        panel.run_script()
        thread = panel._run_thread
        assert thread is not None
        assert not controls.tap_button.isEnabled()
        controls.tap_at(10, 20)  # 投屏直调入口，不能仅依赖按钮禁用
        assert "等待脚本结束" in window.statusBar().currentMessage()

        thread.completed.emit("完成", True)
        window._on_device_selected(None)
        window._on_device_selected(device)
        assert not controls.tap_button.isEnabled()
        controls.key("KEYCODE_HOME")
        assert controls._thread is None

        window._on_device_selected(None)
        thread.finished.emit()
        assert not controls.tap_button.isEnabled()
        window._on_device_selected(device)
        assert controls.tap_button.isEnabled()
    finally:
        if panel.has_pending_run:
            panel._run_thread.finished.emit()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_close_waits_for_manual_input_before_stopping_recording() -> None:
    from types import SimpleNamespace

    from PySide6.QtGui import QCloseEvent

    from mobibot_desktop.widgets.touch_controls import TouchControlPanel

    app = QApplication.instance() or QApplication([])
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    actions: list[str] = []
    window.script_panel = SimpleNamespace(
        has_pending_run=False,
        has_recording_session=True,
        stop_recording=lambda: actions.append("stop-recording"),
    )
    window.touch_controls = TouchControlPanel(window)
    window.touch_controls._thread = SimpleNamespace(isRunning=lambda: False)
    window.python_editor = SimpleNamespace(confirm_replace_document=lambda: True)
    window.device_panel = SimpleNamespace(has_pending_scan=False)
    window.screen_inspector = SimpleNamespace(has_pending_work=False)
    window.refresh_timer = SimpleNamespace(stop=lambda: actions.append("stop-refresh"))
    window._window_host = SimpleNamespace(detach=lambda: actions.append("detach"))
    window.scrcpy = SimpleNamespace(stop=lambda _: actions.append("stop-scrcpy"))

    try:
        pending = QCloseEvent()
        window.closeEvent(pending)
        assert not pending.isAccepted()
        assert not actions
        assert "手机操作" in window.statusBar().currentMessage()

        window.touch_controls._on_finished()
        final = QCloseEvent()
        window.closeEvent(final)
        assert final.isAccepted()
        assert actions == ["stop-recording", "stop-refresh", "detach", "stop-scrcpy"]
    finally:
        window.deleteLater()
        app.processEvents()


def test_close_keeps_unsaved_python_draft_until_confirmed(monkeypatch) -> None:
    from types import SimpleNamespace

    from PySide6.QtGui import QCloseEvent

    from mobibot_desktop.widgets.python_editor import PythonEditorPanel

    app = QApplication.instance() or QApplication([])
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    actions: list[str] = []
    window.script_panel = SimpleNamespace(
        has_pending_run=False,
        has_recording_session=True,
        stop_recording=lambda: actions.append("stop-recording"),
    )
    window.touch_controls = SimpleNamespace(has_pending_action=False)
    window.python_editor = PythonEditorPanel(window)
    window.python_editor.insert_code("# 未保存草稿")
    window.device_panel = SimpleNamespace(has_pending_scan=False)
    window.screen_inspector = SimpleNamespace(has_pending_work=False)
    window.refresh_timer = SimpleNamespace(stop=lambda: actions.append("stop-refresh"))
    window._window_host = SimpleNamespace(detach=lambda: actions.append("detach"))
    window.scrcpy = SimpleNamespace(stop=lambda _: actions.append("stop-scrcpy"))

    try:
        monkeypatch.setattr(window.python_editor, "_ask_unsaved_changes", lambda: "cancel")
        cancelled = QCloseEvent()
        window.closeEvent(cancelled)
        assert not cancelled.isAccepted()
        assert actions == []
        assert window.python_editor.code() == "# 未保存草稿"
        assert window.python_editor.editor.document().isModified()

        monkeypatch.setattr(window.python_editor, "_ask_unsaved_changes", lambda: "save")
        monkeypatch.setattr(window.python_editor, "save_current", lambda: False)
        failed_save = QCloseEvent()
        window.closeEvent(failed_save)
        assert not failed_save.isAccepted()
        assert actions == []
        assert window.python_editor.code() == "# 未保存草稿"

        monkeypatch.setattr(window.python_editor, "_ask_unsaved_changes", lambda: "discard")
        confirmed = QCloseEvent()
        window.closeEvent(confirmed)
        assert confirmed.isAccepted()
        assert actions == ["stop-recording", "stop-refresh", "detach", "stop-scrcpy"]
    finally:
        window.deleteLater()
        app.processEvents()


def test_close_waits_for_device_scan_including_one_started_during_confirmation() -> None:
    from types import SimpleNamespace

    from PySide6.QtGui import QCloseEvent

    from mobibot_desktop.widgets.device_panel import DevicePanel

    app = QApplication.instance() or QApplication([])
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    actions: list[str] = []
    window.script_panel = SimpleNamespace(
        has_pending_run=False,
        has_recording_session=True,
        stop_recording=lambda: actions.append("stop-recording"),
    )
    window.touch_controls = SimpleNamespace(has_pending_action=False)
    window.device_panel = DevicePanel()
    window.screen_inspector = SimpleNamespace(has_pending_work=False)
    window.refresh_timer = SimpleNamespace(stop=lambda: actions.append("stop-refresh"))
    window._window_host = SimpleNamespace(detach=lambda: actions.append("detach"))
    window.scrcpy = SimpleNamespace(stop=lambda _: actions.append("stop-scrcpy"))

    def confirm() -> bool:
        actions.append("confirm")
        # 模拟确认对话框嵌套事件循环触发设备扫描。
        window.device_panel._scan_thread = SimpleNamespace(isRunning=lambda: False)
        return True

    window.python_editor = SimpleNamespace(confirm_replace_document=confirm)
    try:
        window.device_panel._scan_thread = SimpleNamespace(isRunning=lambda: False)
        pending = QCloseEvent()
        window.closeEvent(pending)
        assert not pending.isAccepted()
        assert actions == []
        assert "正在扫描" in window.statusBar().currentMessage()

        window.device_panel._scan_finished()
        nested = QCloseEvent()
        window.closeEvent(nested)
        assert not nested.isAccepted()
        assert actions == ["confirm"]

        window.device_panel._scan_finished()
        window.python_editor.confirm_replace_document = lambda: True
        final = QCloseEvent()
        window.closeEvent(final)
        assert final.isAccepted()
        assert actions == ["confirm", "stop-recording", "stop-refresh", "detach", "stop-scrcpy"]
    finally:
        window.device_panel.deleteLater()
        window.deleteLater()
        app.processEvents()


def test_close_waits_for_screenshot_and_both_search_workers() -> None:
    from types import SimpleNamespace

    from PySide6.QtGui import QCloseEvent

    from mobibot_desktop.widgets.screen_inspector import ScreenInspectorPanel

    app = QApplication.instance() or QApplication([])
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    actions: list[str] = []
    window.script_panel = SimpleNamespace(
        has_pending_run=False,
        has_recording_session=False,
    )
    window.touch_controls = SimpleNamespace(has_pending_action=False)
    window.device_panel = SimpleNamespace(has_pending_scan=False)
    window.screen_inspector = ScreenInspectorPanel(window)
    window.refresh_timer = SimpleNamespace(stop=lambda: actions.append("stop-refresh"))
    window._window_host = None
    window.scrcpy = SimpleNamespace(stop=lambda _: actions.append("stop-scrcpy"))
    window.python_editor = SimpleNamespace(
        confirm_replace_document=lambda: actions.append("confirm") or True
    )

    inspector = window.screen_inspector
    try:
        for name in ("_thread", "_color_thread", "_image_thread"):
            # 线程已退出，但结束回调仍排队；不能只查询 isRunning()。
            setattr(inspector, name, SimpleNamespace(isRunning=lambda: False))
            pending = QCloseEvent()
            window.closeEvent(pending)
            assert not pending.isAccepted()
            assert actions == []
            assert "分析图像" in window.statusBar().currentMessage()
            setattr(inspector, name, None)

        def confirm() -> bool:
            inspector._thread = SimpleNamespace(isRunning=lambda: False)
            return True

        window.python_editor.confirm_replace_document = confirm
        nested = QCloseEvent()
        window.closeEvent(nested)
        assert not nested.isAccepted()
        assert actions == []

        inspector._thread = None
        window.python_editor.confirm_replace_document = lambda: True
        final = QCloseEvent()
        window.closeEvent(final)
        assert final.isAccepted()
        assert actions == ["stop-refresh", "stop-scrcpy"]
    finally:
        window.deleteLater()
        app.processEvents()


def test_close_disarms_pending_and_queued_mirroring_restarts() -> None:
    from types import SimpleNamespace

    from PySide6.QtGui import QCloseEvent

    app = QApplication.instance() or QApplication([])
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    actions: list[str] = []
    window.script_panel = SimpleNamespace(
        has_pending_run=False, has_recording_session=False
    )
    window.touch_controls = SimpleNamespace(has_pending_action=False)
    window.device_panel = SimpleNamespace(
        has_pending_scan=False, selected_device=SimpleNamespace(serial="authorized-phone")
    )
    window.screen_inspector = SimpleNamespace(has_pending_work=False)
    window.refresh_timer = SimpleNamespace(stop=lambda: actions.append("stop-refresh"))
    window._window_host = None
    window._pending_mirroring_restart = True
    window.scrcpy = SimpleNamespace(
        stop=lambda _: actions.append("stop-scrcpy"),
        start=lambda _config: actions.append("start-scrcpy"),
    )
    window.python_editor = SimpleNamespace(confirm_replace_document=lambda: False)
    queued_restart = window.start_mirroring
    try:
        cancelled = QCloseEvent()
        window.closeEvent(cancelled)
        assert not cancelled.isAccepted()
        assert window._pending_mirroring_restart
        assert not actions

        window.python_editor.confirm_replace_document = lambda: True
        accepted = QCloseEvent()
        window.closeEvent(accepted)
        assert accepted.isAccepted()
        assert not window._pending_mirroring_restart

        queued_restart()
        window._on_scrcpy_started()
        assert actions == ["stop-refresh", "stop-scrcpy"]
    finally:
        window.deleteLater()
        app.processEvents()


def test_viewport_resize_reopens_touch_only_for_current_embedded_device() -> None:
    from types import SimpleNamespace

    from mobibot import ScreenSize
    from PySide6.QtWidgets import QWidget

    app = QApplication.instance() or QApplication([])
    actions: list[object] = []

    class OverlayStub:
        def setGeometry(self, rect) -> None:
            actions.append("geometry")

        def set_device_size(self, size) -> None:
            actions.append(("device-size", size))

        def set_viewport_ready(self, ready: bool) -> None:
            actions.append(("ready", ready))

        def raise_(self) -> None:
            actions.append("raise")

        def setEnabled(self, enabled):
            self.enabled = enabled

    class HostStub:
        is_embedded = True

    class ScrcpyStub:
        is_running = True

    device = SimpleNamespace(
        serial="phone-current",
        is_ready=True,
        screen_size=ScreenSize(1080, 2400),
    )
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._closing = False
    window.device_panel = SimpleNamespace(selected_device=device)
    window._window_host = HostStub()
    window.scrcpy = ScrcpyStub()
    window._mirroring_serial = "phone-current"
    window.screen_placeholder = QWidget()
    window.touch_overlay = OverlayStub()

    window._on_scrcpy_viewport_resized()

    assert actions == [
        "geometry",
        ("device-size", device.screen_size),
        ("ready", True),
        "raise",
    ]
    window.deleteLater()
    app.processEvents()
    app.quit()


def test_viewport_resize_does_not_reopen_touch_for_stale_device() -> None:
    from types import SimpleNamespace

    app = QApplication.instance() or QApplication([])
    actions: list[object] = []

    class OverlayStub:
        def set_viewport_ready(self, ready: bool) -> None:
            actions.append(ready)

    class HostStub:
        is_embedded = True

    class ScrcpyStub:
        is_running = True

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window._closing = False
    window.device_panel = SimpleNamespace(
        selected_device=SimpleNamespace(
            serial="phone-new", is_ready=True, screen_size=object()
        )
    )
    window._window_host = HostStub()
    window.scrcpy = ScrcpyStub()
    window._mirroring_serial = "phone-old"
    window.touch_overlay = OverlayStub()

    window._on_scrcpy_viewport_resized()

    assert actions == []
    window.deleteLater()
    app.processEvents()
    app.quit()


def test_disconnected_mirroring_device_reconnects_only_after_same_serial_returns(
    monkeypatch,
) -> None:
    from PySide6.QtCore import QProcess, QTimer
    from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton

    app = QApplication.instance() or QApplication([])

    class DeviceTableStub:
        def currentRow(self):
            return 0

    class DevicePanelStub:
        def __init__(self):
            self.devices = [type("Offline", (), {"serial": "phone-reconnect"})()]
            self.device_table = DeviceTableStub()
            self.selected_device = None
            self.reconnect_target = None

        def set_reconnect_target(self, serial):
            self.reconnect_target = serial

        def clear_reconnect_target(self):
            self.reconnect_target = None

    class OverlayStub:
        def hide(self):
            pass

        def set_device_size(self, size):
            self.device_size = size

        def setEnabled(self, enabled):
            self.enabled = enabled

    class ControlsStub:
        def set_device(self, device):
            self.device = device

    class ScrcpyStub:
        is_running = True

        def __init__(self):
            self.stopped = False

        def stop(self):
            self.stopped = True

    class HostStub:
        def detach(self):
            pass

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window.device_panel = DevicePanelStub()
    window.touch_overlay = OverlayStub()
    window.touch_controls = ControlsStub()
    window.screen_inspector = ControlsStub()
    window.script_panel = ControlsStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = HostStub()
    window._mirroring_serial = "phone-reconnect"
    window._pending_mirroring_restart = False
    window._pending_device_reconnect_serial = None
    window._reconnect_start_scheduled = False
    window._closing = False
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    window.start_mirroring_button.setEnabled(False)
    window.stop_mirroring_button.setEnabled(True)

    window._on_device_selected(None)

    assert window._mirroring_serial is None
    assert window._pending_device_reconnect_serial == "phone-reconnect"
    assert window.device_panel.reconnect_target == "phone-reconnect"
    assert window.scrcpy.stopped

    ready = type(
        "ReadyDevice",
        (),
        {"serial": "phone-reconnect", "is_ready": True, "screen_size": None},
    )()
    window.device_panel.devices = [ready]
    window.device_panel.selected_device = ready
    window.scrcpy.is_running = True
    window._on_device_selected(ready)
    assert window._pending_device_reconnect_serial == "phone-reconnect"
    assert not window._reconnect_start_scheduled

    window.scrcpy.is_running = False
    callbacks = []
    monkeypatch.setattr(QTimer, "singleShot", lambda delay, callback: callbacks.append(callback))
    started = []

    def start_reconnected():
        window._reconnect_start_scheduled = False
        started.append(window.device_panel.selected_device.serial)

    window.start_mirroring = start_reconnected

    window._on_scrcpy_finished(0, QProcess.ExitStatus.NormalExit)

    assert window._reconnect_start_scheduled
    assert window._pending_device_reconnect_serial is None
    assert window.device_panel.reconnect_target is None
    assert len(callbacks) == 1
    callbacks[0]()

    assert started == ["phone-reconnect"]
    assert not window._reconnect_start_scheduled
    window.deleteLater()
    app.processEvents()
    app.quit()


def test_switching_to_another_device_cancels_pending_auto_reconnect() -> None:
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton

    app = QApplication.instance() or QApplication([])

    class DevicePanelStub:
        devices = []

        def set_reconnect_target(self, serial):
            self.reconnect_target = serial

        def clear_reconnect_target(self):
            self.reconnect_target = None

    class OverlayStub:
        def hide(self):
            pass

        def set_device_size(self, size):
            pass

        def setEnabled(self, enabled):
            self.enabled = enabled

    class ControlsStub:
        def set_device(self, device):
            self.device = device

    class ScrcpyStub:
        is_running = True

        def stop(self):
            pass

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window.device_panel = DevicePanelStub()
    window.touch_overlay = OverlayStub()
    window.touch_controls = ControlsStub()
    window.screen_inspector = ControlsStub()
    window.script_panel = ControlsStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = None
    window._mirroring_serial = "phone-old"
    window._pending_mirroring_restart = False
    window._pending_device_reconnect_serial = "phone-old"
    window._reconnect_start_scheduled = False
    window._closing = False
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    window.device_panel.reconnect_target = "phone-old"

    new_device = SimpleNamespace(serial="phone-new", is_ready=True, screen_size=None)
    window.device_panel.selected_device = new_device
    window._on_device_selected(new_device)

    assert window._pending_device_reconnect_serial is None
    assert window.device_panel.reconnect_target is None
    assert window.touch_controls.device is new_device
    window.deleteLater()
    app.processEvents()
    app.quit()


def test_user_stop_click_does_not_pass_qt_boolean_as_timeout(monkeypatch):
    from unittest.mock import Mock

    app = QApplication.instance() or QApplication([])
    window = MainWindow(auto_scan_devices=False)
    try:
        stop = Mock()
        monkeypatch.setattr(window.scrcpy, "stop", stop)
        window.stop_mirroring_button.setEnabled(True)
        window.stop_mirroring_button.click()
        stop.assert_called_once_with()
        assert not window._pending_mirroring_restart
        assert not window.touch_overlay.isEnabled()
    finally:
        window.deleteLater()
        app.processEvents()


def test_same_serial_new_transport_stops_old_projection_without_auto_restart():
    from mobibot import DeviceInfo, DeviceState, ScreenSize
    from unittest.mock import Mock

    app = QApplication.instance() or QApplication([])
    window = MainWindow(auto_scan_devices=False)
    first = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
        transport_id="1",
    )
    replacement = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
        transport_id="2",
    )
    try:
        window._on_device_selected(first)
        window._mirroring_serial = first.serial
        window._mirroring_identity = first.discovery_identity
        old = window.scrcpy
        window.scrcpy = Mock(is_running=True)
        window._on_device_selected(replacement)
        window.scrcpy.stop.assert_called_once()
        assert window._mirroring_serial is None
        assert not window._pending_mirroring_restart
        assert window._pending_device_reconnect_serial is None
        assert not window.touch_overlay.isEnabled()
        window.scrcpy = old
    finally:
        window.deleteLater()
        app.processEvents()


def test_scrcpy_started_passes_exact_process_id_to_window_host():
    from types import SimpleNamespace
    from unittest.mock import Mock

    app = QApplication.instance() or QApplication([])
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window.scrcpy = SimpleNamespace(process_id=321)
    window._window_host = SimpleNamespace(start=Mock())
    window.stop_mirroring_button = QPushButton()
    window._on_scrcpy_started()
    window._window_host.start.assert_called_once_with(321)
    assert window.stop_mirroring_button.isEnabled()
    window.deleteLater()
    app.processEvents()
    app.quit()
