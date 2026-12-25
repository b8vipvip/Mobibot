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


def test_recorder_captures_all_manual_action_types_only_after_success(monkeypatch) -> None:
    from types import SimpleNamespace

    from PySide6.QtCore import QObject, Signal

    from mobibot_desktop.widgets import touch_controls

    class ActionThreadStub(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", ActionThreadStub)
    ticks = iter([100, 200, 300, 400, 500, 600])
    monkeypatch.setattr(
        touch_controls, "time", SimpleNamespace(monotonic_ns=lambda: next(ticks))
    )
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    panel.set_device(
        DeviceInfo(
            serial="phone-record",
            state=DeviceState.DEVICE,
            model="录制测试手机",
            screen_size=ScreenSize(1080, 2400),
        )
    )
    records = []
    panel.action_recorded.connect(lambda *args: records.append(args))
    try:
        panel.long_press_at(10, 20)
        first = panel._thread
        assert first is not None
        first.completed.emit("长按失败", False)
        first.finished.emit()
        assert records == []

        panel.long_press_at(10, 20)
        second = panel._thread
        assert second is not None
        second.completed.emit("长按成功", True)
        second.finished.emit()

        panel.swipe_between(1, 2, 30, 40)
        third = panel._thread
        assert third is not None
        third.completed.emit("滑动成功", True)
        third.finished.emit()

        panel.drag()
        fourth = panel._thread
        assert fourth is not None
        fourth.completed.emit("拖动成功", True)
        fourth.finished.emit()

        panel.key("KEYCODE_BACK")
        fifth = panel._thread
        assert fifth is not None
        fifth.completed.emit("按键成功", True)
        fifth.finished.emit()

        panel.text_input.setText("中文输入")
        panel.record_text_content_checkbox.setChecked(True)
        panel.send_text()
        sixth = panel._thread
        assert sixth is not None
        sixth.completed.emit("文本输入成功", True)
        sixth.finished.emit()

        assert [item[0] for item in records] == [
            "long_press", "swipe", "swipe", "press", "text"
        ]
        assert [item[1] for item in records] == [
            {"x": 10, "y": 20, "duration": 1.0},
            {"x1": 1, "y1": 2, "x2": 30, "y2": 40, "duration": 0.3},
            {"x1": 0, "y1": 0, "x2": 0, "y2": 0, "duration": 0.5},
            {"keycode": "KEYCODE_BACK"},
            {"value": "中文输入"},
        ]
        assert [item[2] for item in records] == ["phone-record"] * 5
        assert [item[3:5] for item in records] == [(1080, 2400)] * 5
        assert [item[5] for item in records] == [200, 300, 400, 500, 600]
    finally:
        if panel._thread is not None:
            panel._thread.finished.emit()
        panel.close()
        app.processEvents()


def test_text_content_is_not_recorded_by_default(monkeypatch) -> None:
    from PySide6.QtCore import QObject, Signal
    from mobibot_desktop.widgets import touch_controls

    class ActionThreadStub(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", ActionThreadStub)
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    panel.set_device(
        DeviceInfo(
            serial="phone-privacy",
            state=DeviceState.DEVICE,
            model="隐私测试手机",
            screen_size=ScreenSize(1080, 2400),
        )
    )
    records = []
    statuses = []
    panel.action_recorded.connect(lambda *args: records.append(args))
    panel.status_changed.connect(statuses.append)
    try:
        assert not panel.record_text_content_checkbox.isChecked()
        panel.text_input.setText("不应进入录制文件的敏感文本")
        panel.send_text()
        thread = panel._thread
        assert thread is not None
        thread.completed.emit("手机操作已执行", True)
        thread.finished.emit()

        assert records == []
        assert any("文本内容未写入录制脚本" in message for message in statuses)
        assert not panel.record_text_content_checkbox.isChecked()
    finally:
        if panel._thread is not None:
            panel._thread.finished.emit()
        panel.close()
        app.processEvents()


def test_text_content_can_be_recorded_only_after_explicit_opt_in(monkeypatch) -> None:
    from PySide6.QtCore import QObject, Signal
    from mobibot_desktop.widgets import touch_controls

    class ActionThreadStub(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", ActionThreadStub)
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    panel.set_device(
        DeviceInfo(
            serial="phone-opt-in",
            state=DeviceState.DEVICE,
            model="授权测试手机",
            screen_size=ScreenSize(1080, 2400),
        )
    )
    records = []
    panel.action_recorded.connect(lambda *args: records.append(args))
    try:
        panel.text_input.setText("用户明确允许记录的文本")
        panel.record_text_content_checkbox.setChecked(True)
        panel.send_text()
        thread = panel._thread
        assert thread is not None
        thread.completed.emit("手机操作已执行", True)
        thread.finished.emit()

        assert len(records) == 1
        assert records[0][0] == "text"
        assert records[0][1] == {"value": "用户明确允许记录的文本"}
    finally:
        if panel._thread is not None:
            panel._thread.finished.emit()
        panel.close()
        app.processEvents()


def test_queued_manual_action_is_cancelled_on_target_or_script_ownership_change(monkeypatch):
    from unittest.mock import Mock
    from PySide6.QtCore import QObject, Signal
    from mobibot_desktop.widgets import touch_controls

    class PendingThread(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)
            self.action = action

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", PendingThread)
    phone_factory = Mock()
    monkeypatch.setattr(touch_controls, "Phone", phone_factory)
    monkeypatch.setattr(touch_controls, "AdbClient", Mock())
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    first = DeviceInfo(serial="one", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400))
    second = DeviceInfo(serial="two", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400))
    records = []
    panel.action_recorded.connect(lambda *args: records.append(args))
    try:
        panel.set_device(first)
        panel.tap_at(10, 20)
        thread = panel._thread
        panel.set_device(second)
        try:
            thread.action()
        except ValueError as exc:
            assert "阻止未发送" in str(exc)
        else:
            raise AssertionError("已切换设备不能派发旧请求")
        phone_factory.assert_not_called()
        thread.completed.emit("取消", False)
        thread.finished.emit()
        assert records == []

        panel.tap_at(10, 20)
        thread = panel._thread
        panel.set_script_run_pending(True)
        try:
            thread.action()
        except ValueError:
            pass
        else:
            raise AssertionError("脚本占用后不能派发旧请求")
        phone_factory.assert_not_called()
        thread.completed.emit("取消", False)
        thread.finished.emit()
    finally:
        panel.close()
        app.processEvents()


def test_manual_gesture_rechecks_actual_screen_size_before_dispatch(monkeypatch):
    from unittest.mock import Mock
    from PySide6.QtCore import QObject, Signal
    from mobibot_desktop.widgets import touch_controls

    class PendingThread(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)
            self.action = action

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", PendingThread)
    phone = Mock()
    phone.screen_size.return_value = ScreenSize(2400, 1080)
    monkeypatch.setattr(touch_controls, "Phone", Mock(return_value=phone))
    monkeypatch.setattr(touch_controls, "AdbClient", Mock())
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    try:
        panel.set_device(DeviceInfo(
            serial="one", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
        ))
        panel.tap_at(10, 20)
        thread = panel._thread
        try:
            thread.action()
        except ValueError as exc:
            assert "屏幕尺寸已变化" in str(exc)
        else:
            raise AssertionError("逻辑屏幕改变不能沿用旧坐标")
        phone.tap_at_screen_size.assert_not_called()
        thread.completed.emit("取消", False)
        thread.finished.emit()
        phone.screen_size.return_value = ScreenSize(1080, 2400)
        panel.tap_at(10, 20)
        thread = panel._thread
        thread.action()
        phone.tap_at_screen_size.assert_called_once()
        assert phone.tap_at_screen_size.call_args.args == (10, 20, ScreenSize(1080, 2400))
        assert phone.tap_at_screen_size.call_args.kwargs["should_cancel"]() is False
        thread.completed.emit("完成", True)
        thread.finished.emit()
    finally:
        panel.close()
        app.processEvents()


def test_manual_coordinates_bind_second_sdk_measurement_to_selected_size(monkeypatch):
    from unittest.mock import Mock

    from PySide6.QtCore import QObject, Signal
    import pytest

    from mobibot import Phone
    from mobibot.errors import ScreenCaptureError
    from mobibot_desktop.widgets import touch_controls

    class PendingThread(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)
            self.action = action

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", PendingThread)
    backend = Mock()
    backend.serial = "one"
    expected = ScreenSize(1080, 2400)
    actual = ScreenSize(2400, 1080)
    phone = Phone.from_backend(backend)
    monkeypatch.setattr(touch_controls, "Phone", Mock(return_value=phone))
    monkeypatch.setattr(touch_controls, "AdbClient", Mock())
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    panel.set_device(DeviceInfo(serial="one", state=DeviceState.DEVICE, screen_size=expected))
    try:
        for action in (
            lambda: panel.tap_at(10, 20), lambda: panel.long_press_at(10, 20),
            lambda: panel.swipe_between(10, 20, 30, 40), panel.drag,
        ):
            backend.screen_size.side_effect = [expected, actual]
            action()
            thread = panel._thread
            with pytest.raises(ScreenCaptureError, match="屏幕尺寸已改变"):
                thread.action()
            thread.completed.emit("拒绝", False)
            thread.finished.emit()
        backend.tap.assert_not_called()
        backend.swipe.assert_not_called()
        backend.screen_size.side_effect = [expected, expected]
        panel.swipe_between(10, 20, 30, 40)
        thread = panel._thread
        thread.action()
        backend.swipe.assert_called_once_with(10, 20, 30, 40, 300)
        thread.completed.emit("成功", True)
        thread.finished.emit()
    finally:
        panel.close()
        app.processEvents()


def test_pending_text_record_consent_revocation_is_irreversible_for_that_action(monkeypatch):
    from PySide6.QtCore import QObject, Signal
    from mobibot_desktop.widgets import touch_controls

    class PendingThread(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", PendingThread)
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    first = DeviceInfo(serial="one", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400))
    second = DeviceInfo(serial="two", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400))
    records, statuses = [], []
    panel.action_recorded.connect(lambda *args: records.append(args))
    panel.status_changed.connect(statuses.append)
    try:
        panel.set_device(first)
        panel.text_input.setText("synthetic text")
        panel.record_text_content_checkbox.setChecked(True)
        panel.send_text()
        thread = panel._thread
        panel.record_text_content_checkbox.setChecked(False)
        panel.record_text_content_checkbox.setChecked(True)
        thread.completed.emit("sent", True)
        thread.finished.emit()
        assert records == []
        assert "文本内容未写入录制脚本" in statuses[-1]

        panel.send_text()
        thread = panel._thread
        panel.set_device(second)
        assert not panel.record_text_content_checkbox.isChecked()
        thread.completed.emit("sent", True)
        thread.finished.emit()
        assert records == []

        panel.record_text_content_checkbox.setChecked(True)
        panel.send_text()
        thread = panel._thread
        thread.completed.emit("sent", True)
        thread.finished.emit()
        assert len(records) == 1 and records[0][2] == "two"
    finally:
        if panel._thread is not None:
            panel._thread.finished.emit()
        panel.close()
        app.processEvents()


def test_same_serial_replacement_revokes_queued_action_and_text_consent(monkeypatch):
    from unittest.mock import Mock
    from PySide6.QtCore import QObject, Signal
    import pytest
    from mobibot_desktop.widgets import touch_controls

    class PendingThread(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)
            self.action = action

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", PendingThread)
    phone_factory = Mock()
    monkeypatch.setattr(touch_controls, "Phone", phone_factory)
    monkeypatch.setattr(touch_controls, "AdbClient", Mock())
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    first = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
        transport_id="1",
    )
    second = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
        transport_id="2",
    )
    records = []
    panel.action_recorded.connect(lambda *args: records.append(args))
    try:
        panel.set_device(first)
        panel.record_text_content_checkbox.setChecked(True)
        panel.text_input.setText("synthetic")
        panel.send_text()
        thread = panel._thread
        panel.set_device(second)
        assert not panel.record_text_content_checkbox.isChecked()
        with pytest.raises(ValueError, match="阻止未发送"):
            thread.action()
        phone_factory.assert_not_called()
        # An already-issued action might still report success, but must not
        # join the replacement recorder or reinstate the old text consent.
        thread.completed.emit("old completion", True)
        thread.finished.emit()
        assert records == []
    finally:
        panel.close()
        app.processEvents()


def test_manual_dispatch_rechecks_known_transport_before_phone_construction(monkeypatch):
    from unittest.mock import Mock
    from PySide6.QtCore import QObject, Signal
    import pytest
    from mobibot_desktop.widgets import touch_controls

    class PendingThread(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)
            self.action = action

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", PendingThread)
    phone_factory = Mock()
    monkeypatch.setattr(touch_controls, "Phone", phone_factory)
    first = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
        transport_id="1",
    )
    replacement = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
        transport_id="2",
    )
    adb = Mock()
    adb.list_devices.return_value = [replacement]
    monkeypatch.setattr(touch_controls, "AdbClient", Mock(return_value=adb))
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    try:
        panel.set_device(first)
        panel.tap_at(10, 20)
        thread = panel._thread
        with pytest.raises(ValueError, match="连接身份已变化"):
            thread.action()
        phone_factory.assert_not_called()
        thread.finished.emit()
    finally:
        panel.close()
        app.processEvents()


def test_manual_known_transport_uses_dedicated_bound_adb_client(monkeypatch):
    from unittest.mock import Mock
    from PySide6.QtCore import QObject, Signal
    from mobibot_desktop.widgets import touch_controls

    class PendingThread(QObject):
        completed = Signal(str, bool)
        finished = Signal()

        def __init__(self, action, parent):
            super().__init__(parent)
            self.action = action

        def start(self):
            pass

    monkeypatch.setattr(touch_controls, "_ActionThread", PendingThread)
    approved = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
        transport_id="7",
    )
    adb = Mock()
    adb.executable = "fixture-adb"
    guard = Mock()
    guard.list_devices.return_value = [approved]
    bound = Mock()
    adb.bound_to.return_value = bound
    adb_factory = Mock(side_effect=[adb, guard])
    monkeypatch.setattr(touch_controls, "AdbClient", adb_factory)
    phone = Mock()
    phone.screen_size.return_value = approved.screen_size
    phone_factory = Mock(return_value=phone)
    monkeypatch.setattr(touch_controls, "Phone", phone_factory)
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    try:
        panel.set_device(approved)
        panel.tap_at(10, 20)
        thread = panel._thread
        thread.action()
        adb.bound_to.assert_called_once_with(approved)
        phone_factory.assert_called_once_with(bound, "same")
        guard.list_devices.assert_called_once()
        phone.tap_at_screen_size.assert_called_once()
        assert not phone.tap_at_screen_size.call_args.kwargs["should_cancel"]()
        thread.finished.emit()
    finally:
        panel.close()
        app.processEvents()
