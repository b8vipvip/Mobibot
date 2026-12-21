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
