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
