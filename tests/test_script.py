"""脚本模型、录制器和执行器测试。"""

import pytest
from mobibot.errors import ScriptCancelledError, ScriptExecutionError
from mobibot.script import AutomationScript, ScriptRecorder, ScriptRunner, ScriptStep


class FakePhone:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def tap(self, x: int, y: int) -> None:
        self.calls.append(("tap", x, y))

    def long_press(self, x: int, y: int, *, duration: float = 1.0) -> None:
        self.calls.append(("long_press", x, y, duration))

    def swipe(
        self, x1: int, y1: int, x2: int, y2: int, *, duration: float = 0.3
    ) -> None:
        self.calls.append(("swipe", x1, y1, x2, y2, duration))

    def text(self, value: str) -> None:
        self.calls.append(("text", value))

    def press(self, keycode: str) -> None:
        self.calls.append(("press", keycode))


def test_script_json_round_trip_preserves_chinese_and_steps() -> None:
    script = AutomationScript(
        name="登录流程",
        steps=[
            ScriptStep("tap", {"x": 10, "y": 20}),
            ScriptStep("text", {"value": "测试账号"}),
            ScriptStep("wait", {"seconds": 0.2}),
        ],
    )
    restored = AutomationScript.from_json(script.to_json())
    assert restored == script


def test_recorder_only_records_while_active_and_can_append() -> None:
    recorder = ScriptRecorder("录制流程")
    recorder.record("tap", x=1, y=2)
    recorder.start()
    recorder.record("tap", x=1, y=2)
    recorder.record("text", value="你好")
    first = recorder.stop()
    assert len(first.steps) == 2
    recorder.start(clear=False)
    recorder.record("press", keycode="KEYCODE_BACK")
    second = recorder.stop()
    assert len(second.steps) == 3


def test_runner_executes_steps_in_order_and_reports_progress() -> None:
    phone = FakePhone()
    runner = ScriptRunner(phone)  # type: ignore[arg-type]
    script = AutomationScript(
        name="基本操作",
        steps=[
            ScriptStep("tap", {"x": 4, "y": 8}),
            ScriptStep("text", {"value": "hello"}),
            ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
        ],
    )
    progress: list[int] = []
    results = runner.run(script, on_step=lambda index, step: progress.append(index))
    assert results == [None, None, None]
    assert progress == [0, 1, 2]
    assert phone.calls == [
        ("tap", 4, 8),
        ("text", "hello"),
        ("press", "KEYCODE_BACK"),
    ]


def test_runner_wraps_action_failure_with_step_number() -> None:
    class BrokenPhone(FakePhone):
        def tap(self, x: int, y: int) -> None:
            raise RuntimeError("设备断开")

    runner = ScriptRunner(BrokenPhone())  # type: ignore[arg-type]
    script = AutomationScript("错误流程", [ScriptStep("tap", {"x": 1, "y": 2})])
    with pytest.raises(ScriptExecutionError, match="第 1 步") as error:
        runner.run(script)
    assert error.value.step_index == 0
    assert error.value.action == "tap"


def test_runner_can_cancel_before_next_step() -> None:
    runner = ScriptRunner(FakePhone())  # type: ignore[arg-type]
    script = AutomationScript(
        "取消流程",
        [ScriptStep("tap", {"x": 1, "y": 2}), ScriptStep("tap", {"x": 3, "y": 4})],
    )
    with pytest.raises(ScriptCancelledError):
        runner.run(script, should_cancel=lambda: True)


@pytest.mark.parametrize(
    "action, params",
    [
        ("tap", {"x": -1, "y": 0}),
        ("tap", {"x": True, "y": 0}),
        ("swipe", {"x1": 0, "y1": 0, "x2": 2, "y2": 2, "duration": 0}),
        ("wait", {"seconds": -1}),
        ("text", {"value": 123}),
        ("press", {"keycode": ""}),
        ("tap_image", {"template": ""}),
        ("wait_color", {"rgb": [256, 0, 0]}),
        ("tap", {"x": 1, "y": 2, "unexpected": True}),
    ],
)
def test_script_step_rejects_invalid_action_parameters(action, params) -> None:
    with pytest.raises(ValueError):
        ScriptStep(action, params)


def test_script_loader_rejects_invalid_document_shape() -> None:
    with pytest.raises(ValueError):
        AutomationScript.from_json('{"version":1,"name":"x","steps":[],"extra":1}')
    with pytest.raises(ValueError):
        AutomationScript.from_json('{"version":2,"name":"x","steps":[]}')


def test_script_step_normalizes_tuple_parameters_for_json_round_trip() -> None:
    step = ScriptStep("tap_color", {"rgb": (10, 20, 30)})
    assert step.params["rgb"] == [10, 20, 30]


def test_visual_wait_step_can_be_cancelled_while_waiting() -> None:
    runner = ScriptRunner(FakePhone())  # type: ignore[arg-type]
    script = AutomationScript(
        "等待取消",
        [ScriptStep("wait_image", {"template": "button.png", "timeout": 10})],
    )
    checks = 0

    def should_cancel() -> bool:
        nonlocal checks
        checks += 1
        return checks > 1

    with pytest.raises(ScriptCancelledError):
        runner.run(
            script,
            asset_loader=lambda name: b"template",
            should_cancel=should_cancel,
        )
