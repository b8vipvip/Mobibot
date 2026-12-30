"""桌面端设备状态展示测试。"""

from PySide6.QtWidgets import QApplication

from mobibot import DeviceInfo, DeviceState, ScreenSize
from mobibot_desktop.widgets.device_panel import DevicePanel, device_state_label


def test_device_states_are_translated_to_chinese() -> None:
    assert device_state_label("device") == "已连接"
    assert device_state_label("offline") == "离线"
    assert device_state_label("unauthorized") == "等待手机授权"
    assert device_state_label("unknown") == "状态未知"


def test_unknown_device_state_fails_closed() -> None:
    assert device_state_label("future-state") == "状态未知"



def test_device_refresh_republishes_screen_size_for_selected_device() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    selected = []
    panel.selected_device_changed.connect(selected.append)

    portrait = DeviceInfo(
        serial="phone-rotation",
        state=DeviceState.DEVICE,
        screen_size=ScreenSize(1080, 2400),
    )
    landscape = DeviceInfo(
        serial="phone-rotation",
        state=DeviceState.DEVICE,
        screen_size=ScreenSize(2400, 1080),
    )
    panel._apply_scan_result([portrait], "")
    panel._apply_scan_result([landscape], "")

    assert selected[-1] == landscape
    assert panel.resolution_value.text() == "2400 × 1080"
    panel.close()
    app.quit()



def test_unchanged_device_refresh_does_not_reemit_selection() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    emitted: list[DeviceInfo | None] = []
    panel.selected_device_changed.connect(emitted.append)
    device = DeviceInfo(
        serial="phone-1",
        state=DeviceState.DEVICE,
        model="测试手机",
        android_version="15",
        screen_size=ScreenSize(1080, 2400),
    )

    panel._apply_scan_result([device], "")
    panel._apply_scan_result([device], "")

    assert emitted == [device]
    panel.close()
    app.quit()


def test_device_rotation_emits_updated_screen_size_once() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    emitted: list[DeviceInfo | None] = []
    panel.selected_device_changed.connect(emitted.append)
    portrait = DeviceInfo(
        serial="phone-1",
        state=DeviceState.DEVICE,
        screen_size=ScreenSize(1080, 2400),
    )
    landscape = DeviceInfo(
        serial="phone-1",
        state=DeviceState.DEVICE,
        screen_size=ScreenSize(2400, 1080),
    )

    panel._apply_scan_result([portrait], "")
    panel._apply_scan_result([landscape], "")
    panel._apply_scan_result([landscape], "")

    assert emitted == [portrait, landscape]
    panel.close()
    app.quit()


def test_device_disconnect_emits_none_only_when_selection_changes() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    emitted: list[DeviceInfo | None] = []
    panel.selected_device_changed.connect(emitted.append)
    ready = DeviceInfo(serial="phone-1", state=DeviceState.DEVICE)
    offline = DeviceInfo(serial="phone-1", state=DeviceState.OFFLINE)

    panel._apply_scan_result([ready], "")
    panel._apply_scan_result([offline], "")
    panel._apply_scan_result([offline], "")

    assert emitted == [ready, None]
    panel.close()
    app.quit()



def test_device_refresh_preserves_selected_serial_when_order_changes() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    emitted: list[DeviceInfo | None] = []
    panel.selected_device_changed.connect(emitted.append)
    first = DeviceInfo(
        serial="phone-a",
        state=DeviceState.DEVICE,
        screen_size=ScreenSize(1080, 2400),
    )
    second = DeviceInfo(
        serial="phone-b",
        state=DeviceState.DEVICE,
        screen_size=ScreenSize(1440, 3200),
    )

    panel._apply_scan_result([first, second], "")
    panel.device_table.selectRow(1)
    assert panel.selected_device is not None
    assert panel.selected_device.serial == "phone-b"

    panel._apply_scan_result([second, first], "")
    assert panel.selected_device is not None
    assert panel.selected_device.serial == "phone-b"

    panel._apply_scan_result([first, second], "")
    assert panel.selected_device is not None
    assert panel.selected_device.serial == "phone-b"
    assert [device.serial if device else None for device in emitted] == [
        "phone-a", "phone-b"
    ]
    panel.close()
    app.quit()


def test_refresh_waits_for_previous_scan_finished_callback(monkeypatch) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, Signal

    from mobibot_desktop.widgets import device_panel

    scans = []

    class ScanStub(QObject):
        completed = Signal(object, str)
        finished = Signal()

        def __init__(self, parent):
            super().__init__(parent)
            scans.append(self)

        def isRunning(self):
            return False

        def start(self):
            pass

    monkeypatch.setattr(device_panel, "DeviceScanThread", ScanStub)
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    try:
        panel.refresh_devices()
        first = scans[0]
        panel.refresh_devices()
        assert scans == [first]
        assert not panel.refresh_button.isEnabled()

        first.completed.emit([DeviceInfo(serial="phone-test", state=DeviceState.DEVICE)], "")
        panel.refresh_devices()
        assert scans == [first]
        assert panel.selected_device.serial == "phone-test"

        first.finished.emit()
        assert panel.refresh_button.isEnabled()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert panel.findChildren(ScanStub) == []
        panel.refresh_devices()
        assert len(scans) == 2
        assert panel._scan_thread is scans[1]
        scans[1].finished.emit()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert panel.findChildren(ScanStub) == []
    finally:
        panel.close()
        app.processEvents()


def test_device_refresh_does_not_publish_intermediate_row_selection(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    other = DeviceInfo(serial="phone-other", state=DeviceState.DEVICE)
    removed = DeviceInfo(serial="phone-removed", state=DeviceState.DEVICE)
    selected = DeviceInfo(serial="phone-selected", state=DeviceState.DEVICE)
    panel._apply_scan_result([other, removed, selected], "")
    panel.device_table.selectRow(2)
    assert panel.selected_device == selected

    emitted = []
    panel.selected_device_changed.connect(emitted.append)
    real_set_row_count = panel.device_table.setRowCount

    def change_to_intermediate_row(count):
        real_set_row_count(count)
        # 模拟 Qt 更新表格时自动选择了中间行；最终应恢复原序列号。
        panel.device_table.clearSelection()
        panel.device_table.selectRow(0)

    monkeypatch.setattr(panel.device_table, "setRowCount", change_to_intermediate_row)
    try:
        panel._apply_scan_result([other, selected], "")
        assert panel.selected_device == selected
        assert emitted == []
        assert not panel.device_table.signalsBlocked()

        panel.device_table.selectRow(0)
        assert emitted == [other]
    finally:
        panel.close()
        app.processEvents()


def test_device_loss_requires_explicit_selection_of_another_phone() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    first = DeviceInfo(serial="phone-original", state=DeviceState.DEVICE)
    other = DeviceInfo(serial="phone-other", state=DeviceState.DEVICE)
    emitted = []
    statuses = []
    panel.selected_device_changed.connect(emitted.append)
    panel.status_changed.connect(statuses.append)
    try:
        panel._apply_scan_result([first, other], "")
        assert panel.selected_device == first

        panel._apply_scan_result([other], "")
        assert panel.selected_device is None
        assert "请重新选择" in statuses[-1]
        panel._apply_scan_result([other], "")
        panel._apply_scan_result([first, other], "")
        assert panel.selected_device is None
        assert emitted == [first, None]

        panel.device_table.selectRow(1)
        panel._apply_scan_result([other, first], "")
        assert panel.selected_device == other
        assert emitted == [first, None, other]
    finally:
        panel.close()
        app.processEvents()


def test_reconnect_target_is_reselected_after_temporary_device_disappearance() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    emitted: list[DeviceInfo | None] = []
    panel.selected_device_changed.connect(emitted.append)
    original = DeviceInfo(serial="phone-reconnect", state=DeviceState.DEVICE)
    other = DeviceInfo(serial="phone-other", state=DeviceState.DEVICE)
    try:
        panel._apply_scan_result([original, other], "")
        assert panel.selected_device == original
        panel.set_reconnect_target(original.serial)

        panel._apply_scan_result([other], "")
        assert panel.selected_device is None

        panel._apply_scan_result([], "")
        assert panel.selected_device is None
        panel._apply_scan_result([other, original], "")

        assert panel.selected_device == original
        assert [item.serial if item is not None else None for item in emitted] == [
            "phone-reconnect", None, "phone-reconnect"
        ]
        assert panel._reconnect_target_serial == original.serial
    finally:
        panel.close()
        app.processEvents()


def test_manual_selection_of_another_device_clears_reconnect_target() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    first = DeviceInfo(serial="phone-reconnect", state=DeviceState.DEVICE)
    other = DeviceInfo(serial="phone-other", state=DeviceState.DEVICE)
    try:
        panel._apply_scan_result([first, other], "")
        panel.set_reconnect_target(first.serial)
        panel.device_table.selectRow(1)
        assert panel.selected_device == other
        assert panel._reconnect_target_serial is None
    finally:
        panel.close()
        app.processEvents()


def test_current_index_without_selected_row_cannot_authorize_device() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    first = DeviceInfo(serial="phone-first", state=DeviceState.DEVICE)
    second = DeviceInfo(serial="phone-second", state=DeviceState.DEVICE)
    emitted = []
    panel.selected_device_changed.connect(emitted.append)
    try:
        panel._apply_scan_result([first, second], "")
        panel.set_reconnect_target(first.serial)
        panel.device_table.clearSelection()
        assert panel.device_table.currentRow() == 0
        assert panel.selected_device is None
        assert panel._reconnect_target_serial is None
        assert emitted == [first, None]
        panel._apply_scan_result([first, second], "")
        assert panel.selected_device is None
        assert emitted == [first, None]
        panel.device_table.selectRow(1)
        assert panel.selected_device == second
        assert emitted == [first, None, second]
    finally:
        panel.close()
        app.processEvents()


def test_failed_scan_preserves_explicit_projection_reconnect_target() -> None:
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    first = DeviceInfo(serial="phone-first", state=DeviceState.DEVICE)
    second = DeviceInfo(serial="phone-second", state=DeviceState.DEVICE)
    try:
        panel._apply_scan_result([first, second], "")
        panel.set_reconnect_target(first.serial)
        panel._apply_scan_result([], "temporary scan failure")
        assert panel.selected_device is None
        assert panel._reconnect_target_serial == first.serial
        panel._apply_scan_result([second, first], "")
        assert panel.selected_device == first
    finally:
        panel.close()
        app.processEvents()


def test_scan_rechecks_ready_state_after_failed_or_stale_detail_calls():
    from mobibot.errors import DeviceNotFoundError
    from mobibot_desktop.widgets.device_panel import scan_device_snapshot

    old = DeviceInfo(serial="old", state=DeviceState.DEVICE, model="old-model")
    changed = DeviceInfo(serial="changed", state=DeviceState.DEVICE)
    same = DeviceInfo(serial="same", state=DeviceState.DEVICE, model="model")
    unauthorized = DeviceInfo(serial="changed", state=DeviceState.UNAUTHORIZED)
    new = DeviceInfo(serial="new", state=DeviceState.DEVICE)
    detailed_same = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, model="model",
        android_version="15", screen_size=ScreenSize(1080, 2400),
    )

    class Adb:
        def __init__(self):
            self.calls = 0

        def list_devices(self):
            self.calls += 1
            return [old, changed, same] if self.calls == 1 else [unauthorized, same, new]

        def get_device_info(self, serial):
            if serial == "old":
                raise DeviceNotFoundError("disconnected")
            if serial == "changed":
                return changed
            return detailed_same

    adb = Adb()
    assert scan_device_snapshot(adb) == [unauthorized, detailed_same, new]
    assert adb.calls == 2


def test_scan_does_not_publish_old_ready_list_if_final_discovery_fails():
    import pytest
    from mobibot.errors import DeviceInfoError
    from mobibot_desktop.widgets.device_panel import scan_device_snapshot

    device = DeviceInfo(serial="phone", state=DeviceState.DEVICE)

    class Adb:
        calls = 0

        def list_devices(self):
            self.calls += 1
            if self.calls == 1:
                return [device]
            raise DeviceInfoError("final discovery unavailable")

        def get_device_info(self, serial):
            return device

    with pytest.raises(DeviceInfoError):
        scan_device_snapshot(Adb())


def test_scan_does_not_reuse_details_for_replaced_adb_transport():
    from mobibot_desktop.widgets.device_panel import scan_device_snapshot

    initial = DeviceInfo(serial="phone", state=DeviceState.DEVICE, transport_id="1")
    detailed = DeviceInfo(
        serial="phone", state=DeviceState.DEVICE, transport_id="1",
        screen_size=ScreenSize(1080, 2400),
    )
    replacement = DeviceInfo(serial="phone", state=DeviceState.DEVICE, transport_id="2")

    class Adb:
        calls = 0

        def list_devices(self):
            self.calls += 1
            return [initial] if self.calls == 1 else [replacement]

        def get_device_info(self, serial):
            assert serial == "phone"
            return detailed

    assert scan_device_snapshot(Adb()) == [replacement]


def test_unexpected_scan_failure_completes_worker_with_safe_diagnostic(monkeypatch) -> None:
    from mobibot_desktop.widgets import device_panel

    class BrokenAdb:
        def list_devices(self):
            raise RuntimeError("sensitive command output must not be displayed")

    monkeypatch.setattr(device_panel, "AdbClient", BrokenAdb)
    thread = device_panel.DeviceScanThread()
    results = []
    thread.completed.connect(lambda devices, error: results.append((devices, error)))

    # Invoke run directly: the signal contract is synchronous and deterministic.
    thread.run()

    assert results == [([], "设备扫描发生意外错误（RuntimeError）")]


def test_stale_scan_callbacks_cannot_override_newer_device_snapshot(monkeypatch) -> None:
    from PySide6.QtCore import QObject, Signal
    from mobibot_desktop.widgets import device_panel

    workers = []

    class ScanStub(QObject):
        completed = Signal(object, str)
        finished = Signal()

        def __init__(self, parent):
            super().__init__(parent)
            workers.append(self)

        def start(self):
            pass

    monkeypatch.setattr(device_panel, "DeviceScanThread", ScanStub)
    app = QApplication.instance() or QApplication([])
    panel = DevicePanel()
    try:
        old = DeviceInfo(serial="old-phone", state=DeviceState.DEVICE)
        newer = DeviceInfo(serial="new-phone", state=DeviceState.DEVICE)
        panel.refresh_devices()
        first = workers[0]
        first.completed.emit([old], "")
        first.finished.emit()
        panel.refresh_devices()
        second = workers[1]
        second.completed.emit([newer], "")
        assert [device.serial for device in panel.devices] == ["new-phone"]
        assert not panel.refresh_button.isEnabled()

        # Simulate callbacks still queued when the old worker finished.
        panel._apply_scan_result_from(first, [old], "")
        panel._apply_scan_result_from(first, [], "old failure")
        panel._scan_finished_from(first)
        assert [device.serial for device in panel.devices] == ["new-phone"]
        assert not panel.refresh_button.isEnabled()
        assert panel._scan_thread is second

        second.finished.emit()
        assert panel.refresh_button.isEnabled()
        from PySide6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    finally:
        panel.close()
        app.processEvents()
