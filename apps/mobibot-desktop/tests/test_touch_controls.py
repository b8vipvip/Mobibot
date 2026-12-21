"""桌面触控面板设备绑定与坐标边界测试。"""

from PySide6.QtWidgets import QApplication

from mobibot import DeviceInfo, DeviceState, ScreenSize
from mobibot_desktop.widgets.touch_controls import TouchControlPanel


def test_touch_controls_require_ready_device() -> None:
    app = QApplication.instance() or QApplication([])
    panel = TouchControlPanel()
    assert not panel.isEnabled()

    unauthorized = DeviceInfo(serial="phone-1", state=DeviceState.UNAUTHORIZED)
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
