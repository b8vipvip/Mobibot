"""桌面脚本录制面板测试。"""

from PySide6.QtWidgets import QApplication

from mobibot import DeviceInfo, DeviceState, ScreenSize
from mobibot_desktop.widgets.script_control_panel import ScriptControlPanel


def test_script_panel_records_successful_manual_actions() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(
        DeviceInfo(
            serial="phone-1",
            state=DeviceState.DEVICE,
            model="测试手机",
            screen_size=ScreenSize(1080, 2400),
        )
    )
    panel.start_recording()
    panel.record_action("tap", {"x": 100, "y": 200})
    panel.record_action("swipe", {"x1": 1, "y1": 2, "x2": 30, "y2": 40, "duration": 0.3})
    panel.stop_recording()

    script = panel.current_script
    assert script is not None
    assert script.name == "未命名脚本"
    assert [step.action for step in script.steps] == ["tap", "swipe"]
    assert script.steps[0].params == {"x": 100, "y": 200}
    assert panel.step_list.count() == 2
    assert panel.run_button.isEnabled()
    panel.close()
    app.quit()


def test_script_panel_ignores_actions_outside_recording() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.record_action("tap", {"x": 1, "y": 2})
    assert panel.current_script is None
    assert panel.step_list.count() == 0
    panel.close()
    app.quit()
