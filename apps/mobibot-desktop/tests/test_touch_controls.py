"""桌面触控面板设备绑定与坐标边界测试。"""

from PySide6.QtWidgets import QApplication

from mobibot import DeviceInfo, DeviceState, ScreenSize
from mobibot_desktop.widgets.touch_controls import TouchControlPanel


def test_touch_controls_require_ready_device() -> None:
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    assert not panel.isEnabled()

    panel.set_device(None)
    assert not panel.isEnabled()

    ready = DeviceInfo(
        serial="phone-2",
        state=DeviceState.DEVICE,
        model="测试手机",
        screen_size=ScreenSize(width=1080, height=2400),
    )
    panel.set_device(ready)
    assert panel.isEnabled()
    assert panel.x.maximum() == 1079
    assert panel.y.maximum() == 2399
    assert panel.end_x.maximum() == 1079
    assert panel.end_y.maximum() == 2399
    panel.close()
    app.quit()


def test_touch_controls_reject_offline_and_unauthorized_devices() -> None:
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    for state in (DeviceState.OFFLINE, DeviceState.UNAUTHORIZED, DeviceState.UNKNOWN):
        device = DeviceInfo(
            serial=f"phone-{state.value}",
            state=state,
            model="不可操作设备",
            screen_size=ScreenSize(1080, 2400),
        )
        panel.set_device(device)
        assert not panel.isEnabled()
        assert not panel.tap_button.isEnabled()
        panel.tap_at(10, 20)
        assert panel._thread is None
    panel.close()
    app.quit()


def test_touch_controls_require_screen_size_before_enabling_actions() -> None:
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    device = DeviceInfo(
        serial="phone-no-size",
        state=DeviceState.DEVICE,
        model="尚未读取分辨率",
        screen_size=None,
    )
    panel.set_device(device)
    assert not panel.isEnabled()
    assert not panel.tap_button.isEnabled()
    panel.tap_at(10, 20)
    assert panel._thread is None
    panel.close()
    app.quit()


def test_touch_controls_disable_actions_when_device_goes_offline() -> None:
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    ready = DeviceInfo(
        serial="phone-online",
        state=DeviceState.DEVICE,
        model="在线手机",
        screen_size=ScreenSize(1080, 2400),
    )
    offline = DeviceInfo(
        serial="phone-online",
        state=DeviceState.OFFLINE,
        model="在线手机",
        screen_size=ScreenSize(1080, 2400),
    )
    panel.set_device(ready)
    assert panel.isEnabled()
    panel.set_device(offline)
    assert not panel.isEnabled()
    panel.close()
    app.quit()


def test_manual_input_waits_for_original_finished_callback(monkeypatch) -> None:
    from types import SimpleNamespace

    from PySide6.QtCore import QObject, Signal

    from mobibot_desktop.widgets import touch_controls

    class ActionThreadStub(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)
            self.delete_later_requested = False

        def deleteLater(self):
            self.delete_later_requested = True
            super().deleteLater()

        def start(self):
            pass

        def isRunning(self):
            # 原生线程已经退出，但界面还没有收到完成和结束信号。
            return False

    monkeypatch.setattr(touch_controls, "_ActionThread", ActionThreadStub)
    first_ns, second_ns = 713_937_000_000, 713_937_123_456
    timestamps = iter((first_ns, second_ns))
    monkeypatch.setattr(touch_controls, "time", SimpleNamespace(monotonic_ns=lambda: next(timestamps)))
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    device = DeviceInfo(
        serial="phone-test",
        state=DeviceState.DEVICE,
        model="测试手机",
        screen_size=ScreenSize(1080, 2400),
    )
    panel.set_device(device)
    records = []
    pending = []
    panel.action_recorded.connect(lambda *args: records.append(args))
    panel.action_pending_changed.connect(lambda active: pending.append((active, panel._thread)))
    try:
        panel.tap_at(10, 20)
        first = panel._thread
        assert first is not None
        panel.set_device(device)
        assert not panel.tap_button.isEnabled()

        panel.tap_at(30, 40)
        assert panel._thread is first
        first.completed.emit("完成", True)
        panel.tap_at(50, 60)
        assert panel._thread is first
        assert [record[:2] for record in records] == [("tap", {"x": 10, "y": 20})]
        assert pending == [(True, first)]
        first.finished.emit()
        assert pending == [(True, first), (False, None)]
        assert first.delete_later_requested
        assert panel.tap_button.isEnabled()

        panel.tap_at(30, 40)
        second = panel._thread
        assert second is not None and second is not first
        second.completed.emit("完成", True)
        second.finished.emit()
        assert second.delete_later_requested
        assert [record[1] for record in records] == [{"x": 10, "y": 20}, {"x": 30, "y": 40}]
        assert [record[-1] for record in records] == [first_ns, second_ns]
    finally:
        if panel._thread is not None:
            panel._thread.finished.emit()
        panel.close()
        app.processEvents()
