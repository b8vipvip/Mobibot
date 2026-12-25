"""Execution must remain bound to a validated program and isolated event data."""

import pytest
from mobibot import AutomationScript, ScriptRunner, ScriptStep


class RecordingPhone:
    def __init__(self) -> None:
        self.taps: list[tuple[int, int]] = []

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))


def test_source_and_step_callback_mutation_cannot_change_execution() -> None:
    phone = RecordingPhone()
    script = AutomationScript("demo", [
        ScriptStep("tap", {"x": 10, "y": 20}),
        ScriptStep("tap", {"x": 30, "y": 40}),
    ])

    def callback(index: int, step: ScriptStep) -> None:
        step.params["x"] = 999
        if index == 0:
            script.steps[1].params["x"] = 888
            script.steps.append(ScriptStep("tap", {"x": 777, "y": 777}))

    results = ScriptRunner(phone).run(script, on_step=callback)  # type: ignore[arg-type]
    assert phone.taps == [(10, 20), (30, 40)]
    assert len(results) == 2


def test_result_callback_mutation_cannot_change_later_loop_visit() -> None:
    phone = RecordingPhone()
    script = AutomationScript("loop", [
        ScriptStep("repeat", {"count": 2}),
        ScriptStep("tap", {"x": 1, "y": 2}),
        ScriptStep("end_repeat", {}),
    ])

    def callback(index, step, result, duration, error) -> None:
        if step.action == "tap":
            step.params["x"] = 99

    ScriptRunner(phone).run(script, on_step_result=callback)  # type: ignore[arg-type]
    assert phone.taps == [(1, 2), (1, 2)]


def test_in_memory_invalid_step_is_rejected_before_any_action() -> None:
    phone = RecordingPhone()
    script = AutomationScript("demo", [
        ScriptStep("tap", {"x": 1, "y": 2}),
        ScriptStep("tap", {"x": 3, "y": 4}),
    ])
    script.steps[1].params["x"] = -1
    with pytest.raises(ValueError, match="非负整数"):
        ScriptRunner(phone).run(script)  # type: ignore[arg-type]
    assert phone.taps == []
