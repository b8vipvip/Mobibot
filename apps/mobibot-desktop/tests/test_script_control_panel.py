"""桌面脚本录制面板测试。"""

from PySide6.QtWidgets import QApplication

from mobibot import DeviceInfo, DeviceState, ScreenSize
from mobibot.script import ScriptStep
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


def test_script_panel_exposes_step_editing_controls() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel.add_step_button.text() == "新增步骤"
    assert panel.add_flow_button.text() == "新增流程块"
    assert panel.edit_step_button.text() == "编辑步骤"
    assert panel.delete_step_button.text() == "删除步骤"
    assert panel.move_step_up_button.text() == "上移"
    assert panel.move_step_down_button.text() == "下移"
    assert not panel.edit_step_button.isEnabled()
    panel.close()
    app.quit()


def test_script_panel_keeps_structured_blocks_valid_when_editing_steps() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep(
            "repeat", {"count": 2}
        ),
        ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
        ScriptStep("end_repeat", {}),
    ]
    assert panel._commit_step_changes(steps, 1)
    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == [
        "repeat", "press", "end_repeat"
    ]
    assert panel.step_list.currentRow() == 1
    panel.close()
    app.quit()


def test_script_panel_supports_drag_reordering_and_copying_steps() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
        ScriptStep("wait", {"seconds": 1}),
    ]
    assert panel._commit_step_changes(steps, 0)
    assert panel.step_list.dragEnabled()
    assert panel.step_list.acceptDrops()
    panel._on_steps_reordered([1, 0])
    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == ["wait", "press"]

    panel.step_list.setCurrentRow(0)
    panel.copy_step()
    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == [
        "wait", "wait", "press"
    ]
    assert panel.step_list.currentRow() == 1
    panel.close()
    app.quit()


def test_script_panel_rejects_drag_order_that_breaks_control_flow() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep("repeat", {"count": 2}),
        ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
        ScriptStep("end_repeat", {}),
    ]
    assert panel._commit_step_changes(steps, 0)
    panel._on_steps_reordered([0, 2, 1])
    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == [
        "repeat", "press", "end_repeat"
    ]
    panel.close()
    app.quit()
