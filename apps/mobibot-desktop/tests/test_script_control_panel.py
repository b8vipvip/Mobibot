"""桌面脚本录制面板测试。"""

import json
from pathlib import Path
import sys
import threading
import types
from io import BytesIO

from PIL import Image

import pytest

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QInputDialog, QLineEdit, QMessageBox, QPushButton, QSpinBox,
)

from mobibot import DeviceInfo, DeviceState, OperationRecorder, ScreenSize
from mobibot.script import AutomationScript, ScriptExecutionControl, ScriptStep
from mobibot_desktop.template_library import TemplateLibrary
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
    # 调度可能在首个操作之前或两次操作之间插入 wait。
    # 对实际动作同时检查顺序和完整参数，不按时间步的索引取值。
    assert [
        (step.action, step.params) for step in script.steps if step.action != "wait"
    ] == [
        ("tap", {"x": 100, "y": 200}),
        ("swipe", {"x1": 1, "y1": 2, "x2": 30, "y2": 40, "duration": 0.3}),
    ]
    assert panel.step_list.count() == len(script.steps)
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
    panel._on_steps_reordered([2, 1, 0])
    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == [
        "repeat", "press", "end_repeat"
    ]
    panel.close()
    app.quit()



def test_script_panel_exposes_execution_debug_controls() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel.pause_run_button.text() == "暂停"
    assert panel.resume_run_button.text() == "继续"
    assert panel.step_run_button.text() == "单步执行"
    assert not panel.pause_run_button.isEnabled()
    assert not panel.resume_run_button.isEnabled()
    assert not panel.step_run_button.isEnabled()
    panel.close()
    app.quit()


def test_script_panel_wires_pause_resume_and_step_to_execution_control() -> None:
    app = QApplication.instance() or QApplication([])

    class RunningStub:
        def isRunning(self) -> bool:
            return True

    panel = ScriptControlPanel()
    panel._run_thread = RunningStub()  # type: ignore[assignment]
    panel._execution_control = ScriptExecutionControl()
    panel._update_controls()

    assert panel.pause_run_button.isEnabled()
    panel.pause_script()
    assert panel._execution_control.is_paused
    assert panel.resume_run_button.isEnabled()
    assert panel.step_run_button.isEnabled()

    panel.step_script()
    panel.resume_script()
    assert not panel._execution_control.is_paused
    panel._run_thread = None
    panel._execution_control = None
    panel.close()
    app.quit()



def test_script_panel_toggles_and_displays_step_breakpoints() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
        ScriptStep("wait", {"seconds": 1}),
    ]
    assert panel._commit_step_changes(steps, 0)
    assert panel.toggle_breakpoint_button.isEnabled()
    panel.toggle_breakpoint()
    assert panel._breakpoints == {0}
    assert panel.step_list.item(0).text().startswith("● ")
    assert panel.toggle_breakpoint_button.text() == "移除断点"

    panel.toggle_breakpoint()
    assert panel._breakpoints == set()
    assert panel.step_list.item(0).text().startswith("○ ")
    panel.close()
    app.quit()


def test_script_panel_clears_index_breakpoints_after_script_structure_changes() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
        ScriptStep("wait", {"seconds": 1}),
    ]
    assert panel._commit_step_changes(steps, 0)
    panel.toggle_breakpoint()
    assert panel._breakpoints == {0}

    changed = [ScriptStep("wait", {"seconds": 2}), *steps]
    assert panel._commit_step_changes(changed, 1)
    assert panel._breakpoints == set()
    assert all(not panel.step_list.item(i).text().startswith("● ") for i in range(3))
    panel.close()
    app.quit()


def test_script_panel_shows_runtime_variables_and_breakpoint_hit() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._on_variables_changed({"count": 3, "name": "测试"})
    assert panel.variable_table.rowCount() == 2
    rows = {
        panel.variable_table.item(row, 0).text(): panel.variable_table.item(row, 1).text()
        for row in range(panel.variable_table.rowCount())
    }
    assert rows == {"count": "3", "name": '"测试"'}

    panel._commit_step_changes(
        [ScriptStep("wait", {"seconds": 1})], 0
    )
    panel._on_breakpoint_hit(0, "wait")
    assert panel.step_list.currentRow() == 0
    panel.close()
    app.quit()


def test_script_panel_clears_variable_watch_when_loading_new_script(tmp_path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._on_variables_changed({"old_value": 1})
    assert panel.variable_table.rowCount() == 1
    script_path = tmp_path / "new-script.json"
    script_path.write_text(
        AutomationScript(
            "新脚本", [ScriptStep("wait", {"seconds": 1})]
        ).to_json(),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *args: (str(script_path), "")
    )
    panel.load_script()
    assert panel.variable_table.rowCount() == 0
    panel.close()
    app.quit()



def test_script_panel_creates_and_displays_conditional_breakpoint(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes(
        [
            ScriptStep("set_variable", {"name": "count", "value": 3}),
            ScriptStep("wait", {"seconds": 1}),
        ],
        1,
    )
    expression = '{"left":{"$var":"count"},"operator":"gt","right":2}'
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *args, **kwargs: (expression, True)
    )
    panel.toggle_conditional_breakpoint()
    assert panel._conditional_breakpoints == {1: ({"$var": "count"}, "gt", 2)}
    assert panel._breakpoints == set()
    assert panel.step_list.item(1).text().startswith("◆ ")
    assert panel.conditional_breakpoint_button.text() == "编辑条件断点"

    panel.toggle_breakpoint()
    assert panel._conditional_breakpoints == {}
    assert panel._breakpoints == {1}
    assert panel.step_list.item(1).text().startswith("● ")
    panel.close()
    app.quit()


def test_script_panel_rejects_invalid_conditional_breakpoint_expression(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *args, **kwargs: ('{"operator":"invalid"}', True)
    )
    panel.toggle_conditional_breakpoint()
    assert panel._conditional_breakpoints == {}
    assert panel._breakpoints == set()
    panel.close()
    app.quit()


def test_script_panel_clears_conditional_breakpoints_when_script_changes() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    panel._conditional_breakpoints[0] = ({"$var": "ready"}, "truthy", None)
    panel._refresh_step_list(0)
    assert panel.step_list.item(0).text().startswith("◆ ")
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 2})], 0)
    assert panel._conditional_breakpoints == {}
    assert panel.step_list.item(0).text().startswith("○ ")
    panel.close()
    app.quit()



def test_script_panel_displays_step_execution_result_and_error() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._on_step_result(2, "tap", "成功", 12.345, "null")
    panel._on_step_result(3, "wait", "失败", 4.5, "设备连接中断")

    table = panel.execution_log_table
    assert table.rowCount() == 2
    assert [table.item(0, column).text() for column in range(5)] == [
        "3", "tap", "成功", "12.35", "null"
    ]
    assert [table.item(1, column).text() for column in range(5)] == [
        "4", "wait", "失败", "4.50", "设备连接中断"
    ]
    panel.close()
    app.quit()


def test_script_panel_limits_execution_log_to_latest_500_rows() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    for index in range(505):
        panel._on_step_result(index, "tap", "成功", 1.0, "null")
    table = panel.execution_log_table
    assert table.rowCount() == 500
    assert table.item(0, 0).text() == "6"
    assert table.item(499, 0).text() == "505"
    panel.close()
    app.quit()



def _ready_phone(serial: str = "phone-recorder") -> DeviceInfo:
    return DeviceInfo(
        serial=serial,
        state=DeviceState.DEVICE,
        model="录制测试手机",
        screen_size=ScreenSize(1080, 2400),
    )


def test_recording_pause_resume_keeps_same_session_and_ignores_paused_actions() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel.start_recording()
    session_id = panel._operation_recorder.snapshot().session_id

    panel.pause_recording()
    assert panel._recording_paused
    panel.record_action("tap", {"x": 10, "y": 20})
    assert panel.step_list.count() == 0

    panel.resume_recording()
    assert not panel._recording_paused
    panel.record_action("tap", {"x": 30, "y": 40})
    panel.stop_recording()

    snapshot = panel._operation_recorder.snapshot()
    assert snapshot.session_id == session_id
    assert len(snapshot.events) == 1
    assert snapshot.events[0].params == {"x": 30, "y": 40}
    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps if step.action != "wait"] == ["tap"]
    panel.close()
    app.quit()


def test_recording_stops_safely_when_selected_device_changes() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-a"))
    panel.start_recording()
    panel.record_action("tap", {"x": 10, "y": 20})

    panel.set_device(_ready_phone("phone-b"))

    assert not panel.has_recording_session
    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps if step.action != "wait"] == ["tap"]
    assert panel._operation_recorder.snapshot().device_serial == "phone-a"
    assert "设备已切换" in panel.record_status_label.text()
    panel.record_action("tap", {"x": 30, "y": 40}, "phone-b")
    assert [step.action for step in panel.current_script.steps if step.action != "wait"] == ["tap"]
    assert panel._delay_target() is None
    panel.close()
    app.quit()


def test_recorded_code_preview_emits_code_for_editor_without_execution(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel.start_recording()
    panel.record_action("tap", {"x": 100, "y": 200})
    panel.stop_recording()

    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    panel.preview_recorded_code()

    assert len(emitted) == 1
    assert "phone.tap(100, 200)" in emitted[0]
    assert "time.sleep" in emitted[0] or "phone.tap" in emitted[0]
    panel.close()
    app.quit()



def test_recording_rejects_touch_event_from_another_device() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-current"))
    panel.start_recording()

    panel.record_action(
        "tap", {"x": 10, "y": 20}, "phone-previous", 1080, 2400, 0
    )

    assert panel.step_list.count() == 0
    assert len(panel._operation_recorder.snapshot().events) == 0
    panel.close()
    app.quit()


def test_recording_rejects_touch_event_started_before_session() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel.start_recording()

    panel.record_action(
        "tap", {"x": 10, "y": 20}, "phone-recorder", 1080, 2400,
        panel._recording_started_ns - 1,
    )

    assert panel.step_list.count() == 0
    assert len(panel._operation_recorder.snapshot().events) == 0
    panel.close()
    app.quit()



def test_recording_inserts_wait_steps_for_elapsed_action_intervals() -> None:
    app = QApplication.instance() or QApplication([])

    class FakeClock:
        now = 0

        def __call__(self) -> int:
            return self.now

    clock = FakeClock()
    panel = ScriptControlPanel()
    panel._operation_recorder = OperationRecorder(clock_ns=clock)
    panel.set_device(_ready_phone())
    panel.start_recording()

    clock.now = 100_000_000
    panel.record_action("tap", {"x": 10, "y": 20})
    clock.now = 600_000_000
    panel.record_action("tap", {"x": 30, "y": 40})
    panel.stop_recording()

    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == [
        "wait", "tap", "wait", "tap"
    ]
    assert panel.current_script.steps[0].params == {"seconds": 0.1}
    assert panel.current_script.steps[2].params == {"seconds": 0.5}
    generated = panel._operation_recorder.to_python()
    assert "time.sleep(0.100)" in generated
    assert "time.sleep(0.500)" in generated
    panel.close()
    app.quit()



def test_deleting_recorded_action_preserves_its_wait_before_next_action() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep("wait", {"seconds": 0.1}),
        ScriptStep("tap", {"x": 10, "y": 20}),
        ScriptStep("wait", {"seconds": 0.5}),
        ScriptStep("tap", {"x": 30, "y": 40}),
    ]
    assert panel._commit_step_changes(steps, 1)
    panel.step_list.setCurrentRow(1)

    panel.delete_step()

    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == ["wait", "tap"]
    assert panel.current_script.steps[0].params == {"seconds": 0.6}
    panel.close()
    app.quit()


def test_deleting_last_recorded_action_discards_only_its_unneeded_wait() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep("tap", {"x": 10, "y": 20}),
        ScriptStep("wait", {"seconds": 0.5}),
        ScriptStep("tap", {"x": 30, "y": 40}),
    ]
    assert panel._commit_step_changes(steps, 2)
    panel.step_list.setCurrentRow(2)

    panel.delete_step()

    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == ["tap"]
    panel.close()
    app.quit()


def test_paused_recording_cannot_run_or_save_script(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel.start_recording()
    panel.pause_recording()

    panel.run_script()
    panel.save_script()

    assert panel.has_recording_session
    assert panel._run_thread is None
    panel.close()
    app.quit()



def test_recorded_code_preview_reflects_deleted_steps_and_merged_waits(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])

    class FakeClock:
        now = 0

        def __call__(self) -> int:
            return self.now

    clock = FakeClock()
    panel = ScriptControlPanel()
    panel._operation_recorder = OperationRecorder(clock_ns=clock)
    panel.set_device(_ready_phone())
    panel.start_recording()
    clock.now = 100_000_000
    panel.record_action("tap", {"x": 10, "y": 20})
    clock.now = 600_000_000
    panel.record_action("tap", {"x": 30, "y": 40})
    panel.stop_recording()

    panel.step_list.setCurrentRow(1)
    panel.delete_step()
    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    panel.preview_recorded_code()

    assert len(emitted) == 1
    assert "phone.tap(10, 20)" not in emitted[0]
    assert "phone.tap(30, 40)" in emitted[0]
    assert "time.sleep(0.6)" in emitted[0]
    assert "\\n" not in emitted[0]
    panel.close()
    app.quit()



def test_clear_recording_clears_script_after_step_edits() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes(
        [ScriptStep("tap", {"x": 10, "y": 20})], 0
    )
    assert panel.current_script is not None
    assert panel.clear_record_button.isEnabled()

    panel.clear_recording()

    assert panel.current_script is None
    assert panel.step_list.count() == 0
    assert not panel.clear_record_button.isEnabled()
    panel.close()
    app.quit()



def test_loaded_script_can_preview_python_without_recording_metadata(
    monkeypatch, tmp_path
) -> None:
    app = QApplication.instance() or QApplication([])
    source = tmp_path / "loaded-script.json"
    script = AutomationScript(
        name="载入后预览",
        steps=[
            ScriptStep("wait", {"seconds": 0.25}),
            ScriptStep("tap", {"x": 120, "y": 240}),
        ],
    )
    source.write_text(script.to_json(), encoding="utf-8")
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(source), "Mobibot 脚本 (*.json)"),
    )
    monkeypatch.setattr(
        QDialog, "exec", lambda self: QDialog.DialogCode.Accepted
    )

    panel = ScriptControlPanel()
    panel.load_script()

    assert panel.current_script is not None
    assert panel.preview_code_button.isEnabled()
    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    panel.preview_recorded_code()

    assert len(emitted) == 1
    assert 'DEVICE_SERIAL = "请填写已授权设备序列号"' in emitted[0]
    assert "time.sleep(0.25)" in emitted[0]
    assert "phone.tap(120, 240)" in emitted[0]
    panel.close()
    app.quit()


def test_loaded_script_preview_uses_selected_device_serial(
    monkeypatch, tmp_path
) -> None:
    app = QApplication.instance() or QApplication([])
    source = tmp_path / "loaded-script-device.json"
    source.write_text(
        AutomationScript(
            name="当前设备预览",
            steps=[ScriptStep("tap", {"x": 1, "y": 2})],
        ).to_json(),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(source), "Mobibot 脚本 (*.json)"),
    )
    monkeypatch.setattr(
        QDialog, "exec", lambda self: QDialog.DialogCode.Accepted
    )

    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-loaded"))
    panel.load_script()
    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    panel.preview_recorded_code()

    assert len(emitted) == 1
    assert "Phone(AdbClient(), 'phone-loaded')" in emitted[0]
    assert "DEVICE_SERIAL" not in emitted[0]
    panel.close()
    app.quit()



def test_desktop_recorder_uses_action_dispatch_timestamp(monkeypatch) -> None:
    import time

    import mobibot_desktop.widgets.script_control_panel as panel_module

    app = QApplication.instance() or QApplication([])

    class FakeClock:
        def __init__(self) -> None:
            self.now = time.monotonic_ns()

        def __call__(self) -> int:
            return self.now

    clock = FakeClock()
    monkeypatch.setattr(panel_module.time, "monotonic_ns", clock)
    panel = ScriptControlPanel()
    panel._operation_recorder = OperationRecorder(clock_ns=clock)
    panel.set_device(_ready_phone())
    panel.start_recording()

    dispatch_at = clock.now + 200_000_000
    clock.now += 500_000_000
    panel.record_action(
        "tap", {"x": 10, "y": 20}, "phone-recorder", 1080, 2400, dispatch_at
    )

    snapshot = panel._operation_recorder.snapshot()
    assert len(snapshot.events) == 1
    assert snapshot.events[0].timestamp_ns == dispatch_at
    assert snapshot.events[0].elapsed_ms == 200
    panel.close()
    app.quit()


def test_recording_boundaries_are_locked_while_phone_action_is_pending() -> None:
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
    assert panel.stop_record_button.isEnabled()
    panel.set_action_pending(True)
    assert not panel.pause_record_button.isEnabled()
    assert not panel.stop_record_button.isEnabled()
    assert not panel.clear_record_button.isEnabled()
    panel.set_action_pending(False)
    assert panel.stop_record_button.isEnabled()
    panel.stop_recording()
    panel.close()
    app.quit()


def test_running_script_is_cancelled_when_selected_device_changes() -> None:
    import threading

    app = QApplication.instance() or QApplication([])

    class RunningStub:
        def isRunning(self) -> bool:
            return True

    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-old"))
    cancel = threading.Event()
    panel._cancel_event = cancel
    panel._run_thread = RunningStub()  # type: ignore[assignment]

    panel.set_device(_ready_phone("phone-new"))

    assert cancel.is_set()
    assert panel._device is not None
    assert panel._device.serial == "phone-new"
    panel._run_thread = None
    panel.close()
    app.quit()


def test_running_script_is_cancelled_when_device_screen_size_changes() -> None:
    import threading

    app = QApplication.instance() or QApplication([])

    class RunningStub:
        def isRunning(self) -> bool:
            return True

    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-rotate"))
    cancel = threading.Event()
    panel._cancel_event = cancel
    panel._run_thread = RunningStub()  # type: ignore[assignment]

    rotated = DeviceInfo(
        serial="phone-rotate",
        state=DeviceState.DEVICE,
        model="录制测试手机",
        screen_size=ScreenSize(2400, 1080),
    )
    panel.set_device(rotated)

    assert cancel.is_set()
    assert panel._device is rotated
    panel._run_thread = None
    panel.close()
    app.quit()


def test_invalid_script_action_does_not_partially_commit_recording_event() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel.start_recording()

    # OperationRecorder 接受未知扩展字段，但 ScriptStep 必须拒绝；
    # 验证 ScriptStep 预校验先发生，不留下只有底层事件的半提交状态。
    panel.record_action("tap", {"x": 10, "y": 20, "unexpected": True})

    assert len(panel._operation_recorder.snapshot().events) == 0
    assert panel.step_list.count() == 0
    assert panel.current_script is None
    panel.close()
    app.quit()


def test_script_launch_and_edit_stay_locked_until_pending_finished_signal(monkeypatch) -> None:
    from PySide6.QtCore import QObject, Signal

    from mobibot_desktop.widgets import script_control_panel

    class FinishingThread(QObject):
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
            self.delete_later_requested = False

        def deleteLater(self):
            self.delete_later_requested = True
            super().deleteLater()

        def start(self):
            pass

        def isRunning(self):
            return False

    monkeypatch.setattr(script_control_panel, "_ScriptRunThread", FinishingThread)
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel._script = AutomationScript(
        name="测试脚本", steps=[ScriptStep(action="wait", params={"seconds": 0.1})]
    )
    panel._steps = list(panel._script.steps)
    panel.run_script()
    first = panel._run_thread
    control = panel._execution_control
    assert first is not None

    assert not panel.run_button.isEnabled()
    assert not panel.add_step_button.isEnabled()
    panel.run_script()
    assert panel._run_thread is first
    assert panel._execution_control is control

    first.finished.emit()
    assert first.delete_later_requested
    assert panel.run_button.isEnabled()
    panel.run_script()
    second = panel._run_thread
    assert second is not None and second is not first
    second.finished.emit()
    assert second.delete_later_requested
    panel.close()
    app.processEvents()


def test_pending_manual_phone_action_blocks_script_launch(monkeypatch) -> None:
    from mobibot_desktop.widgets import script_control_panel

    def unexpected_launch(*args):
        raise AssertionError("手动操作结束前不能启动脚本线程")

    monkeypatch.setattr(script_control_panel, "_ScriptRunThread", unexpected_launch)
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel._script = AutomationScript(
        name="测试脚本", steps=[ScriptStep(action="wait", params={"seconds": 0.1})]
    )
    panel.set_action_pending(False)
    assert panel.run_button.isEnabled()

    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)
    panel.set_action_pending(True)
    assert not panel.run_button.isEnabled()
    panel.run_script()
    assert not panel.has_pending_run
    assert "手动操作" in statuses[-1]

    panel.set_action_pending(False)
    assert panel.run_button.isEnabled()
    panel.close()
    app.processEvents()


def test_json_script_save_failure_keeps_previous_file_and_state(tmp_path, monkeypatch) -> None:
    from mobibot_desktop.widgets import script_control_panel

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    previous_directory = panel._script_directory
    original = AutomationScript(name="旧脚本", steps=[ScriptStep(action="wait", params={"seconds": 1})])
    target = tmp_path / "脚本.json"
    target.write_bytes(original.to_json().encode("utf-8"))
    previous_bytes = target.read_bytes()
    panel._script = original
    panel.script_name_input.setText("新脚本")
    monkeypatch.setattr(
        script_control_panel.QFileDialog, "getSaveFileName", lambda *args: (str(target), "")
    )
    monkeypatch.setattr(
        script_control_panel.QMessageBox, "question",
        lambda *args: script_control_panel.QMessageBox.StandardButton.Yes,
    )
    statuses = []
    panel.status_changed.connect(statuses.append)

    def failed_write(*args, **kwargs):
        raise OSError("模拟写入失败")

    try:
        with monkeypatch.context() as failed:
            failed.setattr(script_control_panel, "write_utf8_atomically", failed_write, raising=False)
            panel.save_script()
        assert target.read_bytes() == previous_bytes
        assert panel._script is original
        assert panel._script_directory == previous_directory
        assert "保存脚本失败" in statuses[-1]

        panel.save_script()
        saved = AutomationScript.from_json(target.read_text(encoding="utf-8"))
        assert saved.name == "新脚本"
        assert saved.steps == original.steps
        assert panel._script_directory == tmp_path
    finally:
        panel.close()
        app.processEvents()


def test_load_script_invalidates_both_breakpoint_types_only_on_success(
    tmp_path, monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [ScriptStep("wait", {"seconds": 1}), ScriptStep("wait", {"seconds": 2})]
    assert panel._commit_step_changes(steps, 0)
    original = panel.current_script
    panel._conditional_breakpoints[0] = ({"$var": "old_ready"}, "truthy", None)
    panel._breakpoints.add(1)
    panel._refresh_step_list(0)

    source = tmp_path / "loaded.json"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(source), ""))
    monkeypatch.setattr(panel, "_confirm_discard_structured_changes", lambda: True)
    try:
        source.write_text("无效 JSON", encoding="utf-8")
        panel.load_script()
        assert panel.current_script is original
        assert set(panel._conditional_breakpoints) == {0}
        assert panel._breakpoints == {1}

        source.write_text(AutomationScript("独立脚本", steps).to_json(), encoding="utf-8")
        panel.load_script()
        assert panel.current_script.name == "独立脚本"
        assert not panel._conditional_breakpoints
        assert not panel._breakpoints
        assert panel.step_list.item(0).text().startswith("○ ")
        assert panel.step_list.item(1).text().startswith("○ ")
    finally:
        panel.deleteLater()
        app.processEvents()


def test_loading_script_does_not_close_dirty_document_without_consent(
    tmp_path, monkeypatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    source = tmp_path / "new.json"
    source.write_text(
        AutomationScript("新脚本", [ScriptStep("wait", {"seconds": 1})]).to_json(),
        encoding="utf-8",
    )
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(source), ""))
    from mobibot_desktop.widgets import script_control_panel

    decisions = []
    accepted = False
    discard_button = object()
    cancel_button = object()

    class DialogStub:
        def __init__(self, *_):
            pass

        def setWindowTitle(self, *_):
            pass

        def setText(self, *_):
            pass

        def addButton(self, text, *_):
            return cancel_button if text == "取消" else discard_button

        def setDefaultButton(self, button):
            assert button is cancel_button

        def setEscapeButton(self, button):
            assert button is cancel_button

        def exec(self):
            decisions.append(accepted)

        def clickedButton(self):
            return discard_button if accepted else cancel_button

        def deleteLater(self):
            pass

        ButtonRole = script_control_panel.QMessageBox.ButtonRole

    monkeypatch.setattr(script_control_panel, "QMessageBox", DialogStub)
    try:
        panel.load_script()
        assert decisions == []
        original = panel.current_script
        panel.script_name_input.setText("未保存的重命名")
        panel.load_script()
        assert panel.current_script is original
        assert panel.script_name_input.text() == "未保存的重命名"
        assert decisions == [False]

        accepted = True
        panel.load_script()
        assert panel.script_name_input.text() == "新脚本"
        assert decisions == [False, True]

        assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 3})], 0)
        accepted = False
        panel.load_script()
        assert panel.current_script.steps[0].params == {"seconds": 3}
        assert decisions == [False, True, False]
    finally:
        panel.deleteLater()
        app.processEvents()


def test_start_recording_preserves_draft_on_cancel_or_device_switch(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-A"))
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    original = panel.current_script
    decisions = []
    mode = "cancel"

    def confirm(*, starting_recording: bool) -> bool:
        decisions.append(starting_recording)
        if mode == "switch":
            panel.set_device(_ready_phone("phone-B"))
        return mode != "cancel"

    monkeypatch.setattr(panel, "_confirm_discard_structured_changes", confirm)
    try:
        panel.start_recording()
        assert not panel.has_recording_session
        assert panel.current_script is original
        assert panel.step_list.count() == 1

        mode = "switch"
        panel.start_recording()
        assert not panel.has_recording_session
        assert panel.current_script is original
        assert panel.step_list.count() == 1

        mode = "confirm"
        panel.start_recording()
        assert panel.has_recording_session
        assert panel.current_script is None
        assert panel.step_list.count() == 0
        assert decisions == [True, True, True]
    finally:
        if panel.has_recording_session:
            panel.stop_recording()
        panel.deleteLater()
        app.processEvents()


def test_semantic_observations_appear_in_timeline_but_not_replayable_steps() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-semantic"))
    panel.start_recording()
    panel.record_semantic_observation(
        "view_clicked",
        {
            "package_name": "com.example.app",
            "view_bounds": {"left": 10, "top": 20, "right": 110, "bottom": 70},
        },
        device_serial="phone-semantic",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )

    assert panel.event_timeline_table.rowCount() == 1
    assert [
        panel.event_timeline_table.item(0, column).text()
        for column in range(6)
    ] == [
        "1", "view_clicked", "accessibility_semantic",
        "estimated_view_bounds", "0", "否",
    ]
    tooltip = panel.event_timeline_table.item(0, 1).toolTip()
    assert "com.example.app" in tooltip
    assert "view_bounds" in tooltip and '"left": 10' in tooltip
    assert "content_description" not in tooltip and '"text"' not in tooltip
    panel._append_event_timeline_row(
        "text", "desktop_injected", "not_applicable", 0, True,
        details={
            "x": 10, "value": "sensitive input",
            "text": "private text", "content_description": "private label",
        },
    )
    private_tooltip = panel.event_timeline_table.item(1, 1).toolTip()
    assert '"x": 10' in private_tooltip
    assert "sensitive input" not in private_tooltip
    assert "private text" not in private_tooltip
    assert "private label" not in private_tooltip
    panel._append_event_timeline_row(
        "view_clicked", "accessibility_semantic", "estimated_view_bounds", 0, False,
        details={
            "package_name": "com.example.app",
            "nested": {
                "contentDescription": "private nested label",
                "enteredText": "private nested input",
                "view_bounds": {"left": 10, "top": 20},
            },
            "children": [
                {"password": "do-not-show", "class_name": "Button"},
                {
                    "access_token": "do-not-show-either",
                    "apiKey": "do-not-show-api-key",
                    "session_id": "do-not-show-session",
                    "accessibilityLabel": "private accessibility label",
                    "resource_id": "ok",
                },
            ],
        },
    )
    nested_tooltip = panel.event_timeline_table.item(2, 1).toolTip()
    assert "com.example.app" in nested_tooltip
    assert '"left": 10' in nested_tooltip
    assert "private nested label" not in nested_tooltip
    assert "private nested input" not in nested_tooltip
    assert "do-not-show" not in nested_tooltip
    assert "do-not-show-either" not in nested_tooltip
    assert "do-not-show-api-key" not in nested_tooltip
    assert "do-not-show-session" not in nested_tooltip
    assert "private accessibility label" not in nested_tooltip
    assert panel.step_list.count() == 0
    assert panel._steps == []

    panel.stop_recording()
    assert panel.current_script is not None
    assert panel.current_script.steps == []
    panel.close()
    app.quit()


def test_semantic_observation_rejects_cross_device_and_does_not_mutate_timeline() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-current"))
    panel.start_recording()
    panel.record_semantic_observation(
        "view_clicked",
        {"package_name": "com.example.app"},
        device_serial="phone-other",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )
    assert panel.event_timeline_table.rowCount() == 0
    assert len(panel._operation_recorder.snapshot().events) == 0
    panel.close()
    app.quit()


def test_semantic_observation_time_is_carried_into_next_replayable_action() -> None:
    class FakeClock:
        now = 1_000_000_000

        def __call__(self) -> int:
            return self.now

        def advance(self, milliseconds: int) -> None:
            self.now += milliseconds * 1_000_000

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    clock = FakeClock()
    panel._operation_recorder = OperationRecorder(clock)
    panel.set_device(_ready_phone("phone-timeline"))
    panel.start_recording()

    panel.record_action("tap", {"x": 10, "y": 20})
    clock.advance(100)
    panel.record_semantic_observation(
        "view_scrolled",
        {"package_name": "com.example.app"},
        device_serial="phone-timeline",
        screen_width=1080,
        screen_height=2400,
        orientation="portrait",
    )
    clock.advance(200)
    panel.record_action("tap", {"x": 30, "y": 40})

    assert [
        panel.event_timeline_table.item(row, 4).text()
        for row in range(panel.event_timeline_table.rowCount())
    ] == ["0", "100", "200"]
    assert [step.action for step in panel._steps] == ["tap", "wait", "tap"]
    assert panel._steps[1].params == {"seconds": 0.3}
    panel.stop_recording()
    assert panel.current_script is not None
    assert [step.action for step in panel.current_script.steps] == ["tap", "wait", "tap"]
    assert panel.current_script.steps[1].params == {"seconds": 0.3}
    panel.close()
    app.quit()


def test_phone_pairing_lifecycle(monkeypatch) -> None:
    from queue import Queue
    from threading import Event
    from types import SimpleNamespace

    from mobibot_desktop.widgets import script_control_panel as module

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    now = 1_000_000_000
    panel._operation_recorder = OperationRecorder(clock_ns=lambda: now)
    panel.set_device(_ready_phone("phone"))
    panel.start_recording()
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("0" * 16, True))
    def fake_link(snapshot, code, *, approved_device=None):
        assert approved_device == panel._device
        cancel = Event()
        return SimpleNamespace(
            desktop=snapshot.session_id, cancel=cancel, pages=Queue(), acks=Queue(),
            receiver=None, stop=cancel.set,
        )

    monkeypatch.setattr(module, "PhoneLink", fake_link)
    panel.phone_button.click()
    link = panel._link
    page = dict(version=1, source="accessibility_semantic", session_id="android",
                coordinate_precision="estimated_view_bounds_or_semantic_only",
                replayable=False, dropped_events=0, lost_since_cursor=0,
                next_cursor=1, has_more=False,
                events=[dict(sequence=1, source="accessibility_semantic",
                             action="view_clicked", package_name="app",
                             device_serial="phone", screen_width=1080,
                             screen_height=2400, orientation="portrait",
                             coordinate_kind="none", confidence="semantic_only",
                             elapsed_realtime_ns=99)])
    link.pages.put(("android", page))
    panel.set_action_pending(True)
    panel._receive_phone()
    assert panel.event_timeline_table.rowCount() == 0
    panel.set_action_pending(False)
    now += 25_000_000
    panel._receive_phone()
    assert link.acks.get_nowait() == 1
    assert panel.event_timeline_table.rowCount() == 1
    # The first observation is anchored to the desktop receipt clock.
    assert panel.event_timeline_table.item(0, 4).text() == "25"
    second_page = {
        **page,
        "next_cursor": 2,
        "events": [{
            **page["events"][0],
            "sequence": 2,
            "elapsed_realtime_ns": 100_000_099,
        }],
    }
    link.pages.put(("android", second_page))
    # Subsequent elapsed values use Android source deltas, not host polling.
    now += 10_000_000
    panel._receive_phone()
    assert link.acks.get_nowait() == 2
    assert panel.event_timeline_table.rowCount() == 2
    assert panel.event_timeline_table.item(1, 4).text() == "100"
    assert panel.step_list.count() == 0
    panel.pause_recording()
    assert link.cancel.is_set() and not panel._phone_timer.isActive()
    link.pages.put(("android", page))
    panel.resume_recording()
    panel.phone_button.click()
    second = panel._link
    panel._receive_phone()
    assert panel.event_timeline_table.rowCount() == 2
    panel.set_device(_ready_phone("new"))
    assert second.cancel.is_set() and panel._link is None
    panel.close()
    app.quit()


def test_breakpoint_navigation_and_direct_removal() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [ScriptStep("wait", {"seconds": n}) for n in (1, 2, 3)]
    assert panel._commit_step_changes(steps, 0)
    panel.toggle_breakpoint()
    panel._conditional_breakpoints[2] = ({"$var": "ready"}, "truthy", None)
    panel._refresh_step_list(0)
    assert panel.breakpoint_summary.text() == "普通断点 1  ·  条件断点 1"
    for button, expected in [(panel.next_breakpoint_button, 2),
                             (panel.next_breakpoint_button, 0),
                             (panel.previous_breakpoint_button, 2)]:
        button.click()
        assert panel.step_list.currentRow() == expected
    panel.remove_breakpoint_button.click()
    assert not panel._conditional_breakpoints and panel._breakpoints == {0}
    assert not panel.remove_breakpoint_button.isEnabled()
    panel.next_breakpoint_button.click()
    panel.remove_breakpoint_button.click()
    assert not panel.next_breakpoint_button.isEnabled()
    assert panel._steps == steps
    panel.close()
    app.quit()


def test_clear_breakpoints_confirmation_and_run_guard(monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    panel.toggle_breakpoint()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    panel.clear_breakpoints_button.click()
    assert panel._breakpoints == {0}
    panel._run_thread = object()
    panel._remove_breakpoint()
    panel.toggle_breakpoint()
    assert panel._breakpoints == {0}
    panel._run_thread = None
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    panel.clear_breakpoints_button.click()
    assert not panel._breakpoints
    assert panel.step_list.currentRow() == 0
    panel.close()
    app.quit()


def test_paused_recording_blocks_breakpoint_changes(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("debug"))
    panel.start_recording()
    panel.record_action("tap", {"x": 10, "y": 20})
    panel.pause_recording()
    panel.step_list.setCurrentRow(0)
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kwargs: (None, False))
    panel.toggle_breakpoint()
    panel.toggle_conditional_breakpoint()
    assert not panel._breakpoints and not panel._conditional_breakpoints
    assert not panel.toggle_breakpoint_button.isEnabled()
    panel.stop_recording()
    panel.close()
    app.quit()


def test_step_history_branch_selection_and_breakpoints() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [ScriptStep("wait", {"seconds": n}) for n in (1, 2)]
    assert panel._commit_step_changes(steps, 1)
    panel.copy_step()
    panel.toggle_breakpoint()
    panel._conditional_breakpoints[0] = ({"$var": "count"}, "gt", 0)
    panel.undo_steps_button.click()
    assert panel._steps == steps and panel.step_list.currentRow() == 1
    assert not panel._breakpoints and not panel._conditional_breakpoints
    assert panel._commit_step_changes(steps, 1)
    panel.redo_steps_button.click()
    assert len(panel._steps) == 3 and panel.step_list.currentRow() == 2
    panel.undo_steps_button.click()
    panel.move_step(-1)
    assert panel._steps == steps[::-1]
    assert not panel.redo_steps_button.isEnabled()
    panel.close()
    app.quit()


def test_step_history_save_load_and_recording(tmp_path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    target = str(tmp_path / "history.json")
    panel.script_name_input.setText("历史")
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (target, ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (target, ""))
    panel.save_script()
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "exec", lambda *_: 0)
    panel.copy_step()
    panel.undo_steps_button.click()
    assert panel._confirm_discard_structured_changes()
    panel.load_script()
    assert not panel._undo_steps and not panel._redo_steps
    panel.copy_step()
    panel.undo_steps_button.click()
    panel.set_device(_ready_phone("history"))
    panel.start_recording()
    assert panel.is_recording and not panel._redo_steps
    panel.pause_recording()
    assert not panel._commit_step_changes([], None)
    panel.stop_recording()
    panel.close()
    app.quit()


def test_step_history_limit_and_empty_document() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    panel.undo_steps_button.click()
    assert panel.current_script is None and not panel._steps
    panel.redo_steps_button.click()
    assert len(panel._steps) == 1
    for n in range(2, 25):
        assert panel._commit_step_changes([ScriptStep("wait", {"seconds": n})], 0)
    assert len(panel._undo_steps) == 20
    panel.clear_recording()
    assert not panel._undo_steps and not panel._redo_steps
    panel.close()
    app.quit()


def _nested_flow():
    return [
        ScriptStep("repeat", {"count": 2}),
        ScriptStep("if", {"left": 1, "operator": "eq", "right": 1}),
        ScriptStep("wait", {"seconds": 1}),
        ScriptStep("else", {}),
        ScriptStep("wait", {"seconds": 2}),
        ScriptStep("end_if", {}),
        ScriptStep("end_repeat", {}),
    ]


def test_nested_flow_navigation_and_indentation() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes(_nested_flow(), 3)
    assert panel.flow_button.isEnabled()
    assert panel.step_list.item(2).text().count("│") == 2
    assert panel.step_list.item(3).text().count("│") == 1
    panel.flow_button.menu().actions()[0].trigger()
    assert panel.step_list.currentRow() == 1
    panel._flow_operation("end")
    assert panel.step_list.currentRow() == 5
    panel.step_list.setCurrentRow(6)
    panel._flow_operation("start")
    assert panel.step_list.currentRow() == 0
    panel.step_list.setCurrentRow(2)
    assert not panel.flow_button.isEnabled()
    panel.close()
    app.quit()


def test_flow_copy_is_one_history_entry() -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = _nested_flow()
    assert panel._commit_step_changes(steps, 3)
    panel._flow_operation("copy")
    assert panel._steps == steps[:6] + steps[1:6] + steps[6:]
    assert panel._steps[1].params is not panel._steps[6].params
    assert panel.step_list.currentRow() == 6
    panel.undo_steps_button.click()
    assert panel._steps == steps
    panel.redo_steps_button.click()
    assert panel._flow_ranges[8] == (6, 10)
    panel.close()
    app.quit()


def test_flow_remove_entire_script_and_restore(monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = _nested_flow()
    assert panel._commit_step_changes(steps, 6)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    panel._flow_operation("delete")
    assert panel._steps == steps
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    panel._flow_operation("delete")
    assert not panel._steps and not panel.flow_button.isEnabled()
    panel.undo_steps_button.click()
    assert panel._steps == steps and panel._flow_ranges[6] == (0, 6)
    panel.close()
    app.quit()


def _delay_panel(monkeypatch):
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("delay-device"))
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    monkeypatch.setattr(QInputDialog, "getInt", lambda *args: (30, True))
    panel.delay_button.click()
    assert panel._scheduled is not None
    return panel


def test_delay_runs_once_and_stops_timer(monkeypatch) -> None:
    import time

    app = QApplication.instance() or QApplication([])
    panel = _delay_panel(monkeypatch)
    calls = []
    monkeypatch.setattr(panel, "run_script", lambda: calls.append(True))
    monkeypatch.setattr(panel, "isVisible", lambda: True)
    panel._scheduled = (panel._scheduled[0], time.monotonic())
    panel._delay_tick()
    panel._delay_tick()
    assert calls == [True] and not panel._delay_timer.isActive()
    panel.close()
    app.quit()


def test_delay_device_edit_and_busy_cancel(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = _delay_panel(monkeypatch)
    panel.set_device(_ready_phone("delay-device"))
    assert panel._scheduled is not None
    panel.set_device(_ready_phone("different"))
    assert panel._scheduled is None
    panel.delay_button.click()
    assert panel._scheduled is not None
    panel.copy_step()
    assert panel._scheduled is None
    panel.delay_button.click()
    panel.set_action_pending(True)
    assert panel._scheduled is None and not panel.delay_button.isEnabled()
    panel.close()
    app.quit()


def test_delay_cancel_and_expired_callback(monkeypatch) -> None:
    import time

    app = QApplication.instance() or QApplication([])
    panel = _delay_panel(monkeypatch)
    panel.delay_button.click()
    assert panel._scheduled is None
    panel.delay_button.click()
    panel._scheduled = (panel._scheduled[0], time.monotonic() - 10)
    panel._delay_tick()
    assert panel._scheduled is None and not panel._delay_timer.isActive()
    panel.close()
    app.quit()


def test_stop_cancels_delay_and_late_timer(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = _delay_panel(monkeypatch)
    calls = []
    monkeypatch.setattr(panel, "run_script", lambda: calls.append(True))
    panel.set_device(_ready_phone("delay-device"))
    assert panel.stop_run_button.isEnabled()
    panel.stop_run_button.click()
    panel._delay_tick()
    assert not calls and not panel._delay_timer.isActive()
    assert panel._scheduled is None and panel._delay_snapshot is None
    assert not panel.stop_run_button.isEnabled()
    panel.close()
    app.quit()


def test_delay_rejects_parameter_mutation(monkeypatch) -> None:
    import time

    app = QApplication.instance() or QApplication([])
    panel = _delay_panel(monkeypatch)
    calls = []
    monkeypatch.setattr(panel, "run_script", lambda: calls.append(True))
    monkeypatch.setattr(panel, "isVisible", lambda: True)
    panel.current_script.steps[0].params["seconds"] = 9
    panel._scheduled = (panel._scheduled[0], time.monotonic())
    panel._delay_tick()
    assert not calls and panel._scheduled is None
    assert panel._delay_snapshot is None
    panel.close()
    app.quit()


def test_delay_dialog_rejects_transient_disconnect_or_manual_input(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = _delay_panel(monkeypatch)
    panel.stop_script()

    def reconnect(*args):
        panel.set_device(None)
        panel.set_device(_ready_phone("delay-device"))
        return 30, True

    def manual_input(*args):
        panel.set_action_pending(True)
        panel.set_action_pending(False)
        return 30, True

    for event in (reconnect, manual_input):
        monkeypatch.setattr(QInputDialog, "getInt", event)
        panel.delay_button.click()
        assert panel._scheduled is None and not panel._delay_timer.isActive()
    panel.close()
    app.quit()


def test_run_failure_saves_full_traceback_report(tmp_path) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._script_directory = tmp_path
    panel.resize(720, 480)
    panel.show()
    app.processEvents()
    panel._script = AutomationScript(
        name="诊断测试脚本",
        steps=[ScriptStep(action="wait", params={"seconds": 0.1})],
    )
    statuses = []
    panel.status_changed.connect(statuses.append)

    panel._on_run_completed("设备连接中断", False)
    panel._on_run_failed(
        "Traceback (most recent call last):\n"
        '  File "runner.py", line 42, in run\n'
        "RuntimeError: 设备连接中断\n"
    )

    reports = list(tmp_path.glob("mobibot-run-error-*.txt"))
    screenshots = list(tmp_path.glob("mobibot-run-error-*.png"))
    assert len(reports) == 1
    assert len(screenshots) == 1
    assert screenshots[0].stat().st_size > 0
    content = reports[0].read_text(encoding="utf-8")
    assert str(screenshots[0]) in content
    assert "诊断测试脚本" in content
    assert 'File "runner.py", line 42' in content
    assert "RuntimeError: 设备连接中断" in content
    assert str(reports[0]) in statuses[-1]
    panel.close()
    app.quit()


def test_run_failure_report_write_error_does_not_raise(tmp_path, monkeypatch) -> None:
    from mobibot_desktop.widgets import script_control_panel

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._script_directory = tmp_path
    statuses = []
    panel.status_changed.connect(statuses.append)

    def fail_write(*args, **kwargs):
        raise OSError("只读目录")

    monkeypatch.setattr(script_control_panel, "write_utf8_atomically", fail_write)
    panel._on_run_failed("RuntimeError: boom")
    assert "诊断报告保存失败" in statuses[-1]
    panel.close()
    app.quit()


def test_script_run_thread_emits_traceback_for_unhandled_exception(monkeypatch, tmp_path) -> None:
    from mobibot_desktop.widgets import script_control_panel

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    script = AutomationScript(
        name="线程异常测试",
        steps=[ScriptStep(action="wait", params={"seconds": 0.1})],
    )

    def fail_phone(*args, **kwargs):
        raise RuntimeError("ADB 初始化失败")

    monkeypatch.setattr(script_control_panel, "AdbClient", lambda: object())
    monkeypatch.setattr(script_control_panel, "Phone", fail_phone)
    thread = script_control_panel._ScriptRunThread(
        "test-device",
        script,
        tmp_path,
        threading.Event(),
        ScriptExecutionControl(),
        panel,
    )
    completed = []
    failures = []
    thread.completed.connect(lambda message, success: completed.append((message, success)))
    thread.failed.connect(failures.append)
    thread.run()

    assert completed == [("ADB 初始化失败", False)]
    assert len(failures) == 1
    assert "Traceback (most recent call last)" in failures[0]
    assert "RuntimeError: ADB 初始化失败" in failures[0]
    panel.close()
    app.quit()


def test_user_cancelled_script_does_not_emit_failure_traceback(monkeypatch, tmp_path) -> None:
    from mobibot.errors import ScriptCancelledError
    from mobibot_desktop.widgets import script_control_panel

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    script = AutomationScript(
        name="用户取消测试",
        steps=[ScriptStep(action="wait", params={"seconds": 0.1})],
    )

    class CancelledRunner:
        def __init__(self, phone) -> None:
            pass

        def run(self, *args, **kwargs) -> None:
            raise ScriptCancelledError("用户停止脚本")

    monkeypatch.setattr(script_control_panel, "AdbClient", lambda: object())
    monkeypatch.setattr(script_control_panel, "Phone", lambda *args: object())
    monkeypatch.setattr(script_control_panel, "ScriptRunner", CancelledRunner)
    thread = script_control_panel._ScriptRunThread(
        "test-device",
        script,
        tmp_path,
        threading.Event(),
        ScriptExecutionControl(),
        panel,
    )
    completed = []
    failures = []
    thread.completed.connect(lambda message, success: completed.append((message, success)))
    thread.failed.connect(failures.append)
    thread.run()

    assert completed == [("用户停止脚本", False)]
    assert failures == []
    panel.close()
    app.quit()


def test_recorded_code_preview_generates_double_tap_api_call(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel._commit_step_changes(
        [ScriptStep("double_tap", {"x": 120, "y": 340, "interval": 0.2})], 0
    )
    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)

    panel.preview_recorded_code()

    assert len(emitted) == 1
    assert "phone.double_tap(120, 340, interval=0.2)" in emitted[0]
    panel.close()
    app.quit()


def test_add_step_dialog_includes_double_tap_action(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    selected = {}

    def select_action(parent, title, label, items, current, editable):
        selected["items"] = items
        return "double_tap", True

    def edit_params(parent, title, label, text):
        selected["params"] = json.loads(text)
        return json.dumps({"x": 100, "y": 200, "interval": 0.15}), True

    monkeypatch.setattr(QInputDialog, "getItem", select_action)
    monkeypatch.setattr(QInputDialog, "getMultiLineText", edit_params)
    panel.add_step()

    assert "double_tap" in selected["items"]
    assert selected["params"] == {"x": 100, "y": 200, "interval": 0.1}
    assert panel.current_script is not None
    assert panel.current_script.steps[-1].action == "double_tap"
    panel.close()
    app.quit()


def test_recorded_code_preview_generates_drag_api_call(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel._commit_step_changes(
        [ScriptStep("drag", {"x1": 10, "y1": 20, "x2": 30, "y2": 40, "duration": 0.6})],
        0,
    )
    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)

    panel.preview_recorded_code()

    assert len(emitted) == 1
    assert "phone.drag(10, 20, 30, 40, duration=0.6)" in emitted[0]
    panel.close()
    app.quit()


def test_add_step_dialog_includes_drag_action(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    selected = {}

    def select_action(parent, title, label, items, current, editable):
        selected["items"] = items
        return "drag", True

    def edit_params(parent, title, label, text):
        selected["params"] = json.loads(text)
        return json.dumps({"x1": 10, "y1": 20, "x2": 30, "y2": 40, "duration": 0.6}), True

    monkeypatch.setattr(QInputDialog, "getItem", select_action)
    monkeypatch.setattr(QInputDialog, "getMultiLineText", edit_params)
    panel.add_step()

    assert "drag" in selected["items"]
    assert selected["params"] == {
        "x1": 100, "y1": 200, "x2": 300, "y2": 600, "duration": 0.5
    }
    assert panel.current_script is not None
    assert panel.current_script.steps[-1].action == "drag"
    panel.close()
    app.quit()


def test_run_failure_keeps_traceback_when_workspace_screenshot_fails(
    tmp_path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._script_directory = tmp_path

    class NullScreenshot:
        def isNull(self):
            return True

    monkeypatch.setattr(panel, "grab", lambda: NullScreenshot())
    statuses = []
    panel.status_changed.connect(statuses.append)

    panel._on_run_failed("RuntimeError: screenshot unavailable")

    reports = list(tmp_path.glob("mobibot-run-error-*.txt"))
    assert len(reports) == 1
    assert "未能生成" in reports[0].read_text(encoding="utf-8")
    assert "RuntimeError: screenshot unavailable" in reports[0].read_text(encoding="utf-8")
    assert "截图未能生成" in statuses[-1]
    assert not list(tmp_path.glob("mobibot-run-error-*.png"))
    panel.close()
    app.quit()


def test_phone_link_stop_aborts_inflight_socket_and_discards_queued_page(monkeypatch) -> None:
    from types import SimpleNamespace
    from unittest.mock import Mock

    from mobibot import OperationRecorder
    from mobibot_desktop.widgets import script_control_panel as module

    recorder = OperationRecorder()
    recorder.start("phone", 100, 200, "portrait")
    monkeypatch.setattr(
        module.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None),
    )
    link = module.PhoneLink(recorder.snapshot(), "0" * 16)
    transport = Mock()
    link._register_transport(transport)
    link.pages.put_nowait(("old-session", {"events": []}))
    link.stop()
    assert link.cancel.is_set()
    assert link.pages.empty()
    transport.abort_transport.assert_called_once()
    link.stop()
    transport.abort_transport.assert_called_once()
    late_transport = Mock()
    link._register_transport(late_transport)
    late_transport.abort_transport.assert_called_once()


def test_structured_editor_stale_file_survives_and_current_draft_is_preserved(tmp_path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    target = tmp_path / "shared.json"
    original = AutomationScript("original", [ScriptStep("wait", {"seconds": 1})])
    external = AutomationScript("external", [ScriptStep("wait", {"seconds": 3})])
    target.write_text(original.to_json(), encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(target), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    try:
        panel.load_script()
        panel.script_name_input.setText("draft")
        target.write_text(external.to_json(), encoding="utf-8")
        panel.save_script()
        assert AutomationScript.from_json(target.read_text(encoding="utf-8")).name == "external"
        assert panel.script_name_input.text() == "draft"
        assert panel.current_script.name == "original"
        assert panel._saved_script_snapshot[0] == "original"
    finally:
        panel.close()
        app.processEvents()


def test_structured_editor_load_confirmation_rechecks_selected_bytes(tmp_path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    original = panel.current_script
    target = tmp_path / "selected.json"
    target.write_text(AutomationScript("selected", [ScriptStep("wait", {"seconds": 2})]).to_json(),
                      encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(target), ""))

    def replace_after_selection():
        target.write_text(AutomationScript("replacement", [ScriptStep("wait", {"seconds": 3})]).to_json(),
                          encoding="utf-8")
        return True

    monkeypatch.setattr(panel, "_confirm_discard_structured_changes", replace_after_selection)
    try:
        panel.load_script()
        assert panel.current_script is original
        assert panel._saved_script_snapshot is None
    finally:
        panel.close()
        app.processEvents()


def test_structured_editor_save_as_confirmation_rejects_replacement(tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)
    original = panel.current_script
    target = tmp_path / "selected.json"
    target.write_text(AutomationScript("selected", [ScriptStep("wait", {"seconds": 2})]).to_json(), encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))

    def replace_during_confirmation(*args):
        target.write_text(AutomationScript("replacement", [ScriptStep("wait", {"seconds": 3})]).to_json(), encoding="utf-8")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", replace_during_confirmation)
    try:
        panel.save_script()
        assert AutomationScript.from_json(target.read_text(encoding="utf-8")).name == "replacement"
        assert panel.current_script is original
        assert panel._saved_script_snapshot is None
    finally:
        panel.close()
        app.processEvents()


def test_recording_capacity_stops_and_preserves_prior_editable_steps(monkeypatch):
    monkeypatch.setattr(OperationRecorder, "MAX_EVENTS", 1)
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(DeviceInfo(
        serial="phone-1", state=DeviceState.DEVICE, screen_size=ScreenSize(1080, 2400),
    ))
    statuses = []
    panel.status_changed.connect(statuses.append)
    try:
        panel.start_recording()
        panel.record_action("tap", {"x": 100, "y": 200})
        panel.record_action("tap", {"x": 300, "y": 400})
        assert not panel.has_recording_session
        assert [(step.action, step.params) for step in panel.current_script.steps
                if step.action != "wait"] == [("tap", {"x": 100, "y": 200})]
        assert "提前停止" in statuses[-1] and "当前操作可能已发生" in statuses[-1]
    finally:
        panel.close()
        app.processEvents()


def test_step_edit_rejects_replacement_script_during_modal_dialog(monkeypatch):
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    statuses = []
    panel.status_changed.connect(statuses.append)
    panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)

    def replace_during_dialog(*args, **kwargs):
        panel._commit_step_changes([ScriptStep("tap", {"x": 10, "y": 20})], 0)
        return '{"seconds":2}', True

    monkeypatch.setattr(QInputDialog, "getMultiLineText", replace_during_dialog)
    panel.edit_step()
    assert panel.current_script.steps == [ScriptStep("tap", {"x": 10, "y": 20})]
    assert "已变化" in statuses[-1]
    panel.close()
    app.quit()


def test_add_step_rejects_replaced_editor_before_parameter_dialog(monkeypatch):
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._commit_step_changes([ScriptStep("wait", {"seconds": 1})], 0)

    def replace_in_picker(*args, **kwargs):
        panel._commit_step_changes([ScriptStep("wait", {"seconds": 3})], 0)
        return "tap", True

    def must_not_edit(*args, **kwargs):
        raise AssertionError("stale picker must not open the next dialog")

    monkeypatch.setattr(QInputDialog, "getItem", replace_in_picker)
    monkeypatch.setattr(QInputDialog, "getMultiLineText", must_not_edit)
    panel.add_step()
    assert panel.current_script.steps == [ScriptStep("wait", {"seconds": 3})]
    panel.close()
    app.quit()


def test_step_edit_and_condition_reject_duplicate_json_without_losing_prior_steps(monkeypatch):
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    statuses = []
    panel.status_changed.connect(statuses.append)
    prior = ScriptStep("tap", {"x": 10, "y": 20})
    panel._commit_step_changes([prior], 0)
    monkeypatch.setattr(
        QInputDialog, "getMultiLineText", lambda *args, **kwargs: ('{"x":1,"x":99,"y":2}', True),
    )
    panel.edit_step()
    assert panel.current_script.steps == [prior]
    assert "重复字段" in statuses[-1]

    monkeypatch.setattr(
        QInputDialog, "getText",
        lambda *args, **kwargs: ('{"left":1,"operator":"eq","operator":"gt","right":0}', True),
    )
    panel.toggle_conditional_breakpoint()
    assert panel._conditional_breakpoints == {}
    assert "重复字段" in statuses[-1]
    panel.close()
    app.quit()


def test_interrupted_recording_requires_manual_review_before_run(monkeypatch):
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone("phone-a"))
    panel.start_recording()
    panel.record_action("tap", {"x": 10, "y": 20})
    panel.set_device(_ready_phone("phone-b"))

    calls = []
    def decline(*args):
        calls.append(args)
        return QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", decline)
    try:
        panel.run_script()
        assert calls and panel._run_thread is None
        assert panel._interrupted_recording is not None
        assert panel.current_script is not None
        assert panel._delay_target() is None

        def change_device_during_review(*args):
            panel.set_device(_ready_phone("phone-c"))
            return QMessageBox.StandardButton.Yes
        monkeypatch.setattr(QMessageBox, "question", change_device_during_review)
        panel.run_script()
        assert panel._run_thread is None
        assert panel._interrupted_recording is not None
    finally:
        panel.close()
        app.processEvents()


def test_transport_replacement_preserves_stopped_recording_and_cancels_pending_script():
    from dataclasses import replace

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    first = replace(_ready_phone(), transport_id="1")
    replacement = replace(first, transport_id="2")
    try:
        panel.set_device(first)
        panel.start_recording()
        assert panel.has_recording_session
        panel.record_action("tap", {"x": 10, "y": 20})
        panel.set_device(replacement)
        assert not panel.has_recording_session
        assert panel._interrupted_recording is not None
        assert panel._script is not None and panel._script.steps

        class Pending:
            def isRunning(self):
                return False

        panel._run_thread = Pending()
        panel._cancel_event.clear()
        panel.set_device(first)
        assert panel._cancel_event.is_set()
        panel._run_thread = None
    finally:
        panel._run_thread = None
        panel.close()
        app.processEvents()


def test_recording_confirmation_rejects_same_serial_transport_swap(monkeypatch):
    from dataclasses import replace

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    first = replace(_ready_phone(), transport_id="1")
    replacement = replace(first, transport_id="2")
    panel.set_device(first)

    def confirm(*, starting_recording):
        panel.set_device(replacement)
        return True

    try:
        monkeypatch.setattr(panel, "_confirm_discard_structured_changes", confirm)
        panel.start_recording()
        assert not panel.has_recording_session
    finally:
        panel.close()
        app.processEvents()


def test_pairing_dialog_rejects_replaced_transport_before_creating_link(monkeypatch):
    from dataclasses import replace
    from unittest.mock import Mock
    from mobibot_desktop.widgets import script_control_panel as module

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    first = replace(_ready_phone("phone"), transport_id="1")
    second = replace(first, transport_id="2")
    panel.set_device(first)
    panel.start_recording()
    link_factory = Mock()
    monkeypatch.setattr(module, "PhoneLink", link_factory)

    def confirm(*args):
        panel.set_device(second)
        return "0" * 16, True

    try:
        monkeypatch.setattr(QInputDialog, "getText", confirm)
        panel._toggle_phone()
        link_factory.assert_not_called()
        assert not panel.has_recording_session
    finally:
        panel.close()
        app.processEvents()


def test_script_run_thread_template_resource_uses_bounded_regular_file_read(tmp_path):
    from mobibot.project_assets import MAX_TEMPLATE_ASSET_BYTES
    from mobibot_desktop.widgets import script_control_panel

    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    root = tmp_path / "project"
    root.mkdir()
    script = AutomationScript(name="模板读取", steps=[ScriptStep("wait", {"seconds": 0.1})])
    thread = script_control_panel._ScriptRunThread(
        "test-device", script, root, threading.Event(), ScriptExecutionControl(), panel,
    )
    try:
        (root / "valid.png").write_bytes(b"template")
        (root / "oversize.png").write_bytes(b"x" * (MAX_TEMPLATE_ASSET_BYTES + 1))
        (root / "empty.png").touch()
        (root / "directory.png").mkdir()
        (tmp_path / "outside.png").write_bytes(b"outside")
        assert thread._load_asset("valid.png") == b"template"
        for name in ("oversize.png", "empty.png", "directory.png", "../outside.png"):
            with pytest.raises(ValueError):
                thread._load_asset(name)
    finally:
        panel.close()
        app.quit()


def test_old_structured_run_callbacks_cannot_mutate_replacement(monkeypatch):
    from PySide6.QtCore import QObject, Signal
    from mobibot_desktop.widgets import script_control_panel

    class TestRun(QObject):
        started = Signal()
        step_started = Signal(int, str)
        breakpoint_hit = Signal(int, str)
        variables_changed = Signal(dict)
        step_result = Signal(int, str, str, float, str)
        completed = Signal(str, bool)
        failed = Signal(str)
        finished = Signal()

        def __init__(self, *args, **kwargs):
            super().__init__(args[-1])

        def start(self):
            pass

        def isRunning(self):
            return False

    monkeypatch.setattr(script_control_panel, "_ScriptRunThread", TestRun)
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel.set_device(_ready_phone())
    panel._script = AutomationScript(
        name="测试", steps=[ScriptStep(action="wait", params={"seconds": 0.1})],
    )
    panel._steps = list(panel._script.steps)
    old_failures = []
    monkeypatch.setattr(panel, "_on_run_failed", old_failures.append)
    panel.run_script()
    old = panel._run_thread
    old.finished.emit()
    panel.run_script()
    new = panel._run_thread
    assert new is not old
    try:
        old.step_started.emit(0, "stale")
        old.variables_changed.emit({"stale": 1})
        old.step_result.emit(0, "stale", "成功", 1.0, "late")
        old.failed.emit("late error")
        old.completed.emit("late done", True)
        old.finished.emit()
        assert panel._run_thread is new
        assert panel.variable_table.rowCount() == 0
        assert panel.execution_log_table.rowCount() == 0
        assert old_failures == []
        new.step_result.emit(0, "wait", "成功", 1.0, "actual")
        assert panel.execution_log_table.rowCount() == 1
    finally:
        new.finished.emit()
        panel.close()
        app.processEvents()

def test_recorded_code_preview_exports_variables_and_nested_control_flow(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep("set_variable", {"name": "_mobibot_repeat_1", "value": 0}),
        ScriptStep("set_variable", {"name": "count", "value": 2}),
        ScriptStep("repeat", {"count": 2}),
        ScriptStep("if", {"left": {"$var": "count"}, "operator": "gte", "right": 1}),
        ScriptStep("tap", {"x": 100, "y": 200}),
        ScriptStep("else", {}),
        ScriptStep("text", {"value": "未满足"}),
        ScriptStep("end_if", {}),
        ScriptStep("end_repeat", {}),
        ScriptStep("if", {"left": {"$var": "count"}, "operator": "truthy", "right": None}),
        ScriptStep("end_if", {}),
    ]
    assert panel._commit_step_changes(steps, 0)
    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)

    panel.preview_recorded_code()

    assert len(emitted) == 1
    source = emitted[0]
    compile(source, "<mobibot-generated-flow>", "exec")
    assert "_mobibot_repeat_2 in range(2):" in source
    assert "count = 2" in source
    assert "if (count >= 1):" in source
    assert "phone.tap(100, 200)" in source
    assert "else:" in source
    assert "phone.text('未满足')" in source
    assert "if bool(count):" in source
    panel.close()
    app.processEvents()


def test_recorded_code_preview_emits_pass_for_empty_flow_blocks(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes(
        [
            ScriptStep("repeat", {"count": 0}),
            ScriptStep("end_repeat", {}),
            ScriptStep("if", {"left": False, "operator": "truthy", "right": None}),
            ScriptStep("else", {}),
            ScriptStep("end_if", {}),
        ],
        0,
    )
    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)

    panel.preview_recorded_code()

    assert len(emitted) == 1
    compile(emitted[0], "<mobibot-generated-empty-flow>", "exec")
    assert "for _mobibot_repeat_1 in range(0):" in emitted[0]
    assert "if bool(False):" in emitted[0]
    assert "else:" in emitted[0]
    assert emitted[0].count("    pass") == 3
    panel.close()
    app.processEvents()

def test_recorded_code_preview_exports_visual_actions_and_project_templates(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    steps = [
        ScriptStep("repeat", {"count": 1}),
        ScriptStep("if", {"left": True, "operator": "truthy", "right": None}),
        ScriptStep("tap_image", {
            "template": "assets/confirm.png", "threshold": 0.82,
            "scales": [1.0, 1.5], "region": [0, 0, 400, 300],
        }),
        ScriptStep("wait_image", {
            "template": "assets/loaded.png", "timeout": 8, "interval": 0.2,
        }),
        ScriptStep("tap_color", {
            "rgb": [255, 128, 0], "tolerance": 12, "mode": "euclidean",
        }),
        ScriptStep("wait_color", {
            "rgb": [0, 255, 0], "timeout": 6, "interval": 0.3,
            "region": [10, 20, 200, 100],
        }),
        ScriptStep("tap_text", {
            "target": "确认", "exact": True, "language": "zh",
        }),
        ScriptStep("wait_text", {
            "target": "已完成", "exact": False, "timeout": 9, "interval": 0.4,
        }),
        ScriptStep("end_if", {}),
        ScriptStep("end_repeat", {}),
    ]
    assert panel._commit_step_changes(steps, 0)
    emitted: list[str] = []
    panel.generated_code.connect(emitted.append)
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)

    panel.preview_recorded_code()

    assert len(emitted) == 1
    source = emitted[0]
    compile(source, "<mobibot-generated-visual-actions>", "exec")
    assert "from mobibot import AutomationSession" in source
    assert "from mobibot.project_assets import load_relative_template" in source
    assert "automation = AutomationSession(phone)" in source
    assert "Path(__file__).resolve().parent, 'assets/confirm.png'" in source
    assert "automation.tap_image(" in source
    assert "automation.wait_for_image(" in source
    assert "automation.tap_color(tuple([255, 128, 0])" in source
    assert "automation.wait_for_color(tuple([0, 255, 0])" in source
    assert "automation.tap_text('确认'" in source
    assert "automation.wait_for_text('已完成'" in source
    assert "raise TimeoutError" in source

    # Execute the generated program against a deterministic fake device session.
    calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    class FakeAutomation:
        def __getattr__(self, name: str):
            def invoke(*args: object, **kwargs: object) -> object:
                calls.append((name, args, kwargs))
                return object()
            return invoke

    fake_automation = FakeAutomation()
    fake_phone = object()
    fake_mobibot = types.ModuleType("mobibot")
    fake_mobibot.__path__ = []  # type: ignore[attr-defined]
    fake_mobibot.AdbClient = lambda: object()  # type: ignore[attr-defined]
    fake_mobibot.Phone = lambda *_args: fake_phone  # type: ignore[attr-defined]
    fake_mobibot.AutomationSession = lambda phone: fake_automation  # type: ignore[attr-defined]
    fake_assets = types.ModuleType("mobibot.project_assets")
    fake_assets.load_relative_template = lambda _root, name: name.encode()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "mobibot", fake_mobibot)
    monkeypatch.setitem(sys.modules, "mobibot.project_assets", fake_assets)

    exec(compile(source, "generated_visual_script.py", "exec"), {
        "__file__": "C:/mobibot/project/generated_visual_script.py",
        "__name__": "__main__",
    })
    assert [call[0] for call in calls] == [
        "tap_image", "wait_for_image", "tap_color", "wait_for_color",
        "tap_text", "wait_for_text",
    ]
    assert calls[0][1] == (b"assets/confirm.png",)
    assert calls[0][2]["threshold"] == 0.82
    assert calls[0][2]["scales"] == (1.0, 1.5)
    assert calls[0][2]["region"] == (0, 0, 400, 300)
    assert calls[1][2]["timeout"] == 8
    assert calls[2][1] == ((255, 128, 0),)
    assert calls[2][2]["tolerance"] == 12
    assert calls[3][2]["region"] == (10, 20, 200, 100)
    assert calls[4][1] == ("确认",)
    assert calls[5][2]["exact"] is False

    class MissingAutomation:
        def tap_image(self, *_args: object, **_kwargs: object) -> None:
            return None

    fake_mobibot.AutomationSession = lambda _phone: MissingAutomation()  # type: ignore[attr-defined]
    with pytest.raises(TimeoutError, match="未找到模板图片"):
        exec(compile(source, "generated_visual_script_missing_target.py", "exec"), {
            "__file__": "C:/mobibot/project/generated_visual_script.py",
            "__name__": "__main__",
        })
    panel.close()
    app.processEvents()

def test_add_step_dialog_exposes_ocr_actions_with_valid_defaults(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    selected = {}

    def select_action(parent, title, label, items, current, editable):
        selected["items"] = items
        return "wait_text", True

    def edit_params(action, defaults):
        selected["action"] = action
        selected["params"] = defaults
        return defaults, True

    monkeypatch.setattr(QInputDialog, "getItem", select_action)
    # Visual actions now use a typed QDialog, not the legacy JSON text editor.
    # Stub that boundary here so this test covers action wiring/defaults only;
    # the dedicated form tests exercise the real dialog widgets separately.
    monkeypatch.setattr(panel, "_visual_step_params_dialog", edit_params)
    panel.add_step()

    assert "tap_text" in selected["items"]
    assert "wait_text" in selected["items"]
    assert selected["params"] == {
        "target": "登录成功", "exact": True, "language": "zh",
        "timeout": 10, "interval": 0.5,
    }
    assert panel.current_script is not None
    assert panel.current_script.steps[-1] == ScriptStep(
        "wait_text", selected["params"]
    )
    panel.close()
    app.quit()

@pytest.mark.parametrize(
    ("action", "initial", "updated"),
    [
        ("tap_image", {"template": "assets/a.png", "threshold": 0.8},
         {"template": "assets/b.png", "threshold": 0.91}),
        ("wait_image", {"template": "assets/a.png", "threshold": 0.8, "timeout": 5, "interval": 0.5},
         {"template": "assets/b.png", "threshold": 0.91, "timeout": 12, "interval": 0.2}),
        ("tap_color", {"rgb": [1, 2, 3], "tolerance": 5},
         {"rgb": [11, 22, 33], "tolerance": 9, "mode": "euclidean"}),
        ("wait_color", {"rgb": [1, 2, 3], "tolerance": 5, "timeout": 5, "interval": 0.5},
         {"rgb": [11, 22, 33], "tolerance": 9, "mode": "euclidean", "timeout": 15, "interval": 0.25}),
        ("tap_text", {"target": "旧文字", "exact": True, "language": "zh"},
         {"target": "新文字", "exact": False, "language": "chi_sim+eng"}),
        ("wait_text", {"target": "旧文字", "exact": True, "language": "zh", "timeout": 5, "interval": 0.5},
         {"target": "新文字", "exact": False, "language": "chi_sim+eng", "timeout": 15, "interval": 0.25}),
    ],
)
def test_edit_visual_step_uses_typed_form_and_commits_updated_params(
    monkeypatch, action, initial, updated
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    assert panel._commit_step_changes([ScriptStep(action, initial)], 0)
    selected = {}
    def edit_form(selected_action, defaults):
        selected["action"] = selected_action
        selected["defaults"] = defaults
        return updated, True
    monkeypatch.setattr(panel, "_visual_step_params_dialog", edit_form)
    monkeypatch.setattr(
        QInputDialog, "getMultiLineText",
        lambda *_args: (_ for _ in ()).throw(AssertionError("visual edit must not use raw JSON")),
    )

    panel.edit_step()

    assert selected["action"] == action
    assert selected["defaults"] == initial
    assert panel.current_script is not None
    assert panel.current_script.steps[0] == ScriptStep(action, updated)
    panel.close()
    app.processEvents()


@pytest.mark.parametrize(
    ("action", "configure", "expected"),
    [
        (
            "wait_image",
            lambda dialog: (
                dialog.findChild(QLineEdit, "template").setText("assets/ok.png"),
                dialog.findChild(QDoubleSpinBox, "threshold").setValue(0.83),
                dialog.findChild(QLineEdit, "scales").setText("0.8,1.2"),
                dialog.findChild(QDoubleSpinBox, "timeout").setValue(12.0),
                dialog.findChild(QDoubleSpinBox, "interval").setValue(0.4),
                dialog.findChild(QLineEdit, "region").setText("[1,2,30,40]"),
            ),
            {
                "template": "assets/ok.png", "threshold": 0.83,
                "scales": [0.8, 1.2], "timeout": 12.0, "interval": 0.4,
                "region": [1, 2, 30, 40],
            },
        ),
        (
            "tap_color",
            lambda dialog: (
                dialog.findChild(QSpinBox, "red").setValue(12),
                dialog.findChild(QSpinBox, "green").setValue(34),
                dialog.findChild(QSpinBox, "blue").setValue(56),
                dialog.findChild(QSpinBox, "tolerance").setValue(20),
                dialog.findChild(QComboBox, "mode").setCurrentIndex(1),
            ),
            {"rgb": [12, 34, 56], "tolerance": 20, "mode": "euclidean"},
        ),
        (
            "wait_text",
            lambda dialog: (
                dialog.findChild(QLineEdit, "target").setText("支付成功"),
                dialog.findChild(QCheckBox, "exact").setChecked(False),
                dialog.findChild(QComboBox, "language").setCurrentIndex(3),
                dialog.findChild(QDoubleSpinBox, "timeout").setValue(15.0),
                dialog.findChild(QDoubleSpinBox, "interval").setValue(0.25),
            ),
            {
                "target": "支付成功", "exact": False, "language": "chi_sim+eng",
                "timeout": 15.0, "interval": 0.25,
            },
        ),
    ],
)
def test_visual_step_editor_uses_typed_fields_and_builds_valid_params(
    monkeypatch, action, configure, expected
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: (action, True))

    def accept_visual_dialog(dialog):
        configure(dialog)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept_visual_dialog)
    panel.add_step()

    assert panel.current_script is not None
    assert panel.current_script.steps[-1] == ScriptStep(action, expected)
    panel.close()
    app.processEvents()

def test_visual_image_form_browse_selects_only_safe_project_relative_template(
    tmp_path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._script_directory = tmp_path
    assets = tmp_path / "assets"
    assets.mkdir()
    selected = assets / "confirm.png"
    selected.write_bytes(b"valid bounded template bytes")

    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *args, **kwargs: (str(selected), "图片文件 (*.png)")),
    )

    def accept_with_browse(dialog):
        dialog.findChild(QPushButton, "browse_template").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept_with_browse)
    params, accepted = panel._visual_step_params_dialog(
        "wait_image", {"template": "images/old.png", "threshold": 0.9, "timeout": 10, "interval": 0.5}
    )

    assert accepted
    assert params is not None
    assert params["template"] == "assets/confirm.png"
    assert params["threshold"] == 0.9
    assert params["timeout"] == 10
    panel.close()
    app.processEvents()


def test_visual_image_form_rejects_template_outside_project_directory(
    tmp_path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._script_directory = tmp_path / "project"
    panel._script_directory.mkdir()
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside template")
    warnings = []
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *args, **kwargs: (str(outside), "图片文件 (*.png)")),
    )
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda *args, **kwargs: warnings.append(args[2])),
    )

    def accept_with_browse(dialog):
        dialog.findChild(QPushButton, "browse_template").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept_with_browse)
    params, accepted = panel._visual_step_params_dialog(
        "tap_image", {"template": "assets/previous.png", "threshold": 0.9}
    )

    assert accepted
    assert params is not None
    assert params["template"] == "assets/previous.png"
    assert warnings and "项目目录以外" in warnings[0]
    panel.close()
    app.processEvents()

def test_visual_image_form_imports_grabber_library_template_into_project_assets(
    tmp_path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    project = tmp_path / "project"
    project.mkdir()
    panel._script_directory = project
    app_data = tmp_path / "appdata"
    monkeypatch.setattr(
        QStandardPaths, "writableLocation",
        staticmethod(lambda _location: str(app_data)),
    )
    library = TemplateLibrary(app_data / "templates")
    buffer = BytesIO()
    Image.new("RGB", (4, 3), "blue").save(buffer, format="PNG")
    payload = buffer.getvalue()
    asset = library.add("登录按钮", payload, extension=".png")
    monkeypatch.setattr(
        QInputDialog, "getItem",
        staticmethod(lambda _parent, _title, _label, items, *_args: (items[0], True)),
    )

    def accept_with_library_import(dialog):
        dialog.findChild(QPushButton, "import_library_template").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept_with_library_import)
    params, accepted = panel._visual_step_params_dialog(
        "tap_image", {"template": "", "threshold": 0.9}
    )

    assert accepted and params is not None
    relative = params["template"]
    assert relative.startswith("assets/")
    assert relative.endswith(".png")
    assert (project / relative).read_bytes() == payload
    from mobibot.project_assets import load_relative_template
    assert load_relative_template(project, relative) == payload
    assert asset.sha256[:8] in Path(relative).stem
    panel.close()
    app.processEvents()


def test_visual_image_form_library_import_does_not_overwrite_existing_asset(
    tmp_path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    project = tmp_path / "project"
    (project / "assets").mkdir(parents=True)
    panel._script_directory = project
    app_data = tmp_path / "appdata"
    monkeypatch.setattr(
        QStandardPaths, "writableLocation",
        staticmethod(lambda _location: str(app_data)),
    )
    library = TemplateLibrary(app_data / "templates")
    buffer = BytesIO()
    Image.new("RGB", (2, 2), "green").save(buffer, format="PNG")
    payload = buffer.getvalue()
    asset = library.add("主页图标", payload, extension=".png")
    filename = f"{asset.name[:30]}-{asset.sha256[:8]}.png"
    existing = project / "assets" / filename
    existing.write_bytes(b"keep existing bytes")
    warnings = []
    monkeypatch.setattr(
        QInputDialog, "getItem",
        staticmethod(lambda _parent, _title, _label, items, *_args: (items[0], True)),
    )
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda *_args: warnings.append(_args[2])),
    )

    def accept_with_library_import(dialog):
        dialog.findChild(QPushButton, "import_library_template").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept_with_library_import)
    params, accepted = panel._visual_step_params_dialog(
        "wait_image", {"template": "assets/original.png", "threshold": 0.9}
    )

    assert accepted and params is not None
    assert params["template"] == "assets/original.png"
    assert existing.read_bytes() == b"keep existing bytes"
    assert warnings
    panel.close()
    app.processEvents()

def test_visual_image_form_rejects_stale_project_library_selection(
    tmp_path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    project = tmp_path / "project"
    other_project = tmp_path / "other-project"
    project.mkdir()
    other_project.mkdir()
    panel._script_directory = project
    app_data = tmp_path / "appdata"
    monkeypatch.setattr(
        QStandardPaths, "writableLocation",
        staticmethod(lambda _location: str(app_data)),
    )
    library = TemplateLibrary(app_data / "templates")
    buffer = BytesIO()
    Image.new("RGB", (2, 2), "green").save(buffer, format="PNG")
    library.add("测试图标", buffer.getvalue(), extension=".png")

    def change_project(_parent, _title, _label, items, *_args):
        panel._script_directory = other_project
        return items[0], True

    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(change_project))

    def accept_with_library_import(dialog):
        dialog.findChild(QPushButton, "import_library_template").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept_with_library_import)
    params, accepted = panel._visual_step_params_dialog(
        "wait_image", {"template": "assets/original.png", "threshold": 0.9}
    )

    assert accepted and params is not None
    assert params["template"] == "assets/original.png"
    assert not (project / "assets").exists()
    assert not (other_project / "assets").exists()
    panel.close()
    app.processEvents()


def test_visual_image_form_handles_unavailable_library_directory(
    tmp_path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    panel = ScriptControlPanel()
    panel._script_directory = tmp_path
    app_data = tmp_path / "appdata"
    app_data.mkdir()
    (app_data / "templates").write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(
        QStandardPaths, "writableLocation",
        staticmethod(lambda _location: str(app_data)),
    )
    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda *_args: warnings.append(_args[1])),
    )

    def accept_with_library_import(dialog):
        dialog.findChild(QPushButton, "import_library_template").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept_with_library_import)
    params, accepted = panel._visual_step_params_dialog(
        "tap_image", {"template": "assets/original.png", "threshold": 0.9}
    )

    assert accepted and params is not None
    assert params["template"] == "assets/original.png"
    assert warnings == ["读取模板资源库失败"]
    assert not (tmp_path / "assets").exists()
    panel.close()
    app.processEvents()
