"""桌面端设备状态展示测试。"""

from mobibot_desktop.widgets.device_panel import device_state_label


def test_device_states_are_translated_to_chinese() -> None:
    assert device_state_label("device") == "已连接"
    assert device_state_label("offline") == "离线"
    assert device_state_label("unauthorized") == "等待手机授权"
    assert device_state_label("unknown") == "状态未知"


def test_unknown_device_state_fails_closed() -> None:
    assert device_state_label("future-state") == "状态未知"
