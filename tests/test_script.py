"""脚本模型、录制器和执行器测试。"""

import pytest
from mobibot.errors import ScriptCancelledError, ScriptExecutionError
from mobibot.script import (
    AutomationScript,
    ScriptExecutionControl,
    ScriptRecorder,
    ScriptRunner,
    ScriptStep,
)


class FakePhone:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def tap(self, x: int, y: int, *, should_cancel=None) -> None:
        self.calls.append(("tap", x, y))

    def double_tap(self, x: int, y: int, *, interval: float = 0.1,
                   should_cancel=None) -> None:
        self.calls.append(("double_tap", x, y, interval))

    def long_press(self, x: int, y: int, *, duration: float = 1.0,
                   should_cancel=None) -> None:
        self.calls.append(("long_press", x, y, duration))

    def swipe(
        self, x1: int, y1: int, x2: int, y2: int, *, duration: float = 0.3,
        should_cancel=None,
    ) -> None:
        self.calls.append(("swipe", x1, y1, x2, y2, duration))

    def drag(
        self, x1: int, y1: int, x2: int, y2: int, *, duration: float = 0.5,
        should_cancel=None,
    ) -> None:
        self.calls.append(("drag", x1, y1, x2, y2, duration))

    def text(self, value: str, *, should_cancel=None) -> None:
        self.calls.append(("text", value))

    def press(self, keycode: str, *, should_cancel=None) -> None:
        self.calls.append(("press", keycode))


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("wait", {"seconds": 0}),
        ("wait_image", {"template": "button.png"}),
        ("wait_color", {"rgb": [1, 2, 3]}),
        ("wait_text", {"target": "继续"}),
        ("set_variable", {"name": "ready", "value": True}),
        ("repeat", {"count": 2}),
        ("end_repeat", {}),
        ("if", {"left": 1, "operator": "eq", "right": 1}),
        ("else", {}),
        ("end_if", {}),
    ],
)
def test_replay_policy_marks_only_observation_and_control_steps_safe(action, params):
    assert ScriptStep(action, params).replay_policy == "safe"


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("tap", {"x": 1, "y": 2}),
        ("double_tap", {"x": 1, "y": 2}),
        ("long_press", {"x": 1, "y": 2, "duration": 1}),
        ("swipe", {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "duration": 1}),
        ("drag", {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "duration": 1}),
        ("text", {"value": "submit"}),
        ("press", {"keycode": "KEYCODE_ENTER"}),
        ("tap_image", {"template": "button.png"}),
        ("tap_color", {"rgb": [1, 2, 3]}),
        ("tap_text", {"target": "提交"}),
    ],
)
def test_replay_policy_requires_confirmation_for_device_side_effects(action, params):
    assert ScriptStep(action, params).replay_policy == "confirm"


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


def test_script_runner_executes_double_tap_action_with_default_and_custom_interval():
    phone = FakePhone()
    runner = ScriptRunner(phone)  # type: ignore[arg-type]
    script = AutomationScript(
        "双击流程",
        [
            ScriptStep("double_tap", {"x": 10, "y": 20}),
            ScriptStep("double_tap", {"x": 30, "y": 40, "interval": 0.25}),
        ],
    )

    results = runner.run(script)

    assert results == [None, None]
    assert phone.calls == [
        ("double_tap", 10, 20, 0.1),
        ("double_tap", 30, 40, 0.25),
    ]


@pytest.mark.parametrize("params", [
    {"x": 1, "y": 2, "interval": 0.01},
    {"x": 1, "y": 2, "interval": 1.5},
    {"x": 1, "y": 2, "interval": True},
])
def test_script_step_rejects_invalid_double_tap_interval(params):
    with pytest.raises(ValueError):
        ScriptStep("double_tap", params)


def test_script_runner_executes_drag_action_with_duration():
    phone = FakePhone()
    runner = ScriptRunner(phone)  # type: ignore[arg-type]
    script = AutomationScript(
        "拖动流程",
        [ScriptStep("drag", {"x1": 10, "y1": 20, "x2": 30, "y2": 40, "duration": 0.6})],
    )

    results = runner.run(script)

    assert results == [None]
    assert phone.calls == [("drag", 10, 20, 30, 40, 0.6)]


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
        ("tap_image", {"template": "button.png", "scales": []}),
        ("wait_image", {"template": "button.png", "scales": [0.1]}),
        ("tap_image", {"template": "button.png", "scales": [True]}),
        ("tap_color", {"rgb": [0, 0, 0], "mode": "invalid"}),
        ("wait_color", {"rgb": [0, 0, 0], "mode": "euclidean", "tolerance": 443}),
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


def test_runner_supports_variables_and_safe_text_interpolation() -> None:
    phone = FakePhone()
    script = AutomationScript(
        "变量流程",
        [
            ScriptStep("set_variable", {"name": "username", "value": "小明"}),
            ScriptStep("text", {"value": {"$var": "username"}}),
        ],
    )
    ScriptRunner(phone).run(script)  # type: ignore[arg-type]
    assert phone.calls == [("text", "小明")]


def test_runner_supports_if_else_and_comparison_operators() -> None:
    phone = FakePhone()
    script = AutomationScript(
        "条件流程",
        [
            ScriptStep("set_variable", {"name": "level", "value": 3}),
            ScriptStep(
                "if",
                {
                    "left": {"$var": "level"},
                    "operator": "gte",
                    "right": 3,
                },
            ),
            ScriptStep("text", {"value": "满足条件"}),
            ScriptStep("else"),
            ScriptStep("text", {"value": "不满足条件"}),
            ScriptStep("end_if"),
        ],
    )
    ScriptRunner(phone).run(script)  # type: ignore[arg-type]
    assert phone.calls == [("text", "满足条件")]


def test_runner_supports_repeat_and_nested_repeat_blocks() -> None:
    phone = FakePhone()
    script = AutomationScript(
        "循环流程",
        [
            ScriptStep("repeat", {"count": 2}),
            ScriptStep("repeat", {"count": 2}),
            ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
            ScriptStep("end_repeat"),
            ScriptStep("end_repeat"),
        ],
    )
    ScriptRunner(phone).run(script)  # type: ignore[arg-type]
    assert phone.calls == [("press", "KEYCODE_BACK")] * 4


def test_zero_repeat_skips_body_and_false_if_without_else_skips_block() -> None:
    phone = FakePhone()
    script = AutomationScript(
        "跳过流程",
        [
            ScriptStep("repeat", {"count": 0}),
            ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
            ScriptStep("end_repeat"),
            ScriptStep("if", {"left": 1, "operator": "eq", "right": 2}),
            ScriptStep("text", {"value": "不应执行"}),
            ScriptStep("end_if"),
            ScriptStep("text", {"value": "完成"}),
        ],
    )
    ScriptRunner(phone).run(script)  # type: ignore[arg-type]
    assert phone.calls == [("text", "完成")]


@pytest.mark.parametrize(
    "steps",
    [
        [ScriptStep("end_repeat")],
        [ScriptStep("repeat", {"count": 2})],
        [ScriptStep("else")],
        [ScriptStep("if", {"left": 1, "operator": "eq", "right": 1})],
        [
            ScriptStep("if", {"left": 1, "operator": "eq", "right": 1}),
            ScriptStep("else"),
            ScriptStep("else"),
            ScriptStep("end_if"),
        ],
    ],
)
def test_script_rejects_malformed_control_flow(steps) -> None:
    with pytest.raises(ValueError):
        AutomationScript("结构错误", steps)


def test_runner_rejects_unassigned_variable_with_step_context() -> None:
    script = AutomationScript(
        "未定义变量",
        [ScriptStep("text", {"value": {"$var": "missing"}})],
    )
    with pytest.raises(ScriptExecutionError, match="变量尚未赋值"):
        ScriptRunner(FakePhone()).run(script)  # type: ignore[arg-type]


def test_runner_enforces_execution_step_budget_for_nested_loops() -> None:
    script = AutomationScript(
        "执行预算",
        [
            ScriptStep("repeat", {"count": 100}),
            ScriptStep("press", {"keycode": "KEYCODE_BACK"}),
            ScriptStep("end_repeat"),
        ],
    )
    with pytest.raises(ScriptExecutionError, match="最大执行步骤数"):
        ScriptRunner(FakePhone()).run(  # type: ignore[arg-type]
            script, max_executed_steps=10
        )



def test_runner_can_pause_and_resume_between_steps() -> None:
    import threading

    started = threading.Event()
    finished = threading.Event()

    class ObservablePhone(FakePhone):
        def tap(self, x: int, y: int) -> None:
            super().tap(x, y)
            started.set()

    phone = ObservablePhone()
    control = ScriptExecutionControl()
    control.pause()
    script = AutomationScript(
        "暂停恢复",
        [
            ScriptStep("tap", {"x": 1, "y": 1}),
            ScriptStep("tap", {"x": 2, "y": 2}),
        ],
    )

    def run() -> None:
        ScriptRunner(phone).run(script, execution_control=control)  # type: ignore[arg-type]
        finished.set()

    worker = threading.Thread(target=run)
    worker.start()
    assert not started.wait(0.1)
    assert not finished.is_set()
    control.resume()
    assert started.wait(1)
    worker.join(timeout=1)
    assert finished.is_set()
    assert phone.calls == [("tap", 1, 1), ("tap", 2, 2)]


def test_runner_single_step_releases_exactly_one_step() -> None:
    import threading

    first = threading.Event()
    second = threading.Event()
    finished = threading.Event()

    class ObservablePhone(FakePhone):
        def tap(self, x: int, y: int) -> None:
            super().tap(x, y)
            (first if x == 1 else second).set()

    phone = ObservablePhone()
    control = ScriptExecutionControl()
    control.pause()
    script = AutomationScript(
        "单步执行",
        [
            ScriptStep("tap", {"x": 1, "y": 1}),
            ScriptStep("tap", {"x": 2, "y": 2}),
        ],
    )

    def run() -> None:
        ScriptRunner(phone).run(script, execution_control=control)  # type: ignore[arg-type]
        finished.set()

    worker = threading.Thread(target=run)
    worker.start()
    control.step()
    assert first.wait(1)
    assert not second.wait(0.1)
    assert not finished.is_set()
    control.step()
    assert second.wait(1)
    worker.join(timeout=1)
    assert finished.is_set()
    assert phone.calls == [("tap", 1, 1), ("tap", 2, 2)]


def test_runner_can_cancel_while_paused() -> None:
    import threading

    cancelled = threading.Event()
    control = ScriptExecutionControl()
    control.pause()
    script = AutomationScript(
        "暂停时取消", [ScriptStep("tap", {"x": 1, "y": 1})]
    )

    def run() -> None:
        with pytest.raises(ScriptCancelledError):
            ScriptRunner(FakePhone()).run(  # type: ignore[arg-type]
                script,
                execution_control=control,
                should_cancel=cancelled.is_set,
            )

    worker = threading.Thread(target=run)
    worker.start()
    cancelled.set()
    worker.join(timeout=1)
    assert not worker.is_alive()



def test_execution_control_manages_breakpoint_indices() -> None:
    control = ScriptExecutionControl()
    assert control.breakpoints == ()
    assert control.toggle_breakpoint(2)
    assert control.breakpoints == (2,)
    control.add_breakpoint(0)
    assert control.breakpoints == (0, 2)
    assert not control.toggle_breakpoint(2)
    assert control.breakpoints == (0,)
    control.remove_breakpoint(0)
    assert control.breakpoints == ()
    with pytest.raises(ValueError, match="非负整数"):
        control.add_breakpoint(-1)
    with pytest.raises(ValueError, match="非负整数"):
        control.add_breakpoint(True)


def test_runner_pauses_before_breakpoint_and_resumes_exact_step() -> None:
    import threading

    hit = threading.Event()
    finished = threading.Event()
    phone = FakePhone()
    control = ScriptExecutionControl()
    control.add_breakpoint(1)
    script = AutomationScript(
        "断点暂停",
        [
            ScriptStep("tap", {"x": 1, "y": 1}),
            ScriptStep("tap", {"x": 2, "y": 2}),
            ScriptStep("tap", {"x": 3, "y": 3}),
        ],
    )

    def run() -> None:
        ScriptRunner(phone).run(  # type: ignore[arg-type]
            script,
            execution_control=control,
            on_breakpoint=lambda index, step: hit.set(),
        )
        finished.set()

    worker = threading.Thread(target=run)
    worker.start()
    assert hit.wait(1)
    assert phone.calls == [("tap", 1, 1)]
    assert control.is_paused
    assert not finished.is_set()
    control.resume()
    worker.join(timeout=1)
    assert finished.is_set()
    assert phone.calls == [
        ("tap", 1, 1), ("tap", 2, 2), ("tap", 3, 3)
    ]


def test_runner_single_step_from_breakpoint_executes_only_one_step() -> None:
    import threading

    hit = threading.Event()
    second_hit = threading.Event()
    finished = threading.Event()
    phone = FakePhone()
    control = ScriptExecutionControl()
    control.add_breakpoint(1)
    control.add_breakpoint(2)
    script = AutomationScript(
        "断点单步",
        [
            ScriptStep("tap", {"x": 1, "y": 1}),
            ScriptStep("tap", {"x": 2, "y": 2}),
            ScriptStep("tap", {"x": 3, "y": 3}),
        ],
    )

    def on_breakpoint(index: int, step: ScriptStep) -> None:
        (hit if index == 1 else second_hit).set()

    def run() -> None:
        ScriptRunner(phone).run(  # type: ignore[arg-type]
            script,
            execution_control=control,
            on_breakpoint=on_breakpoint,
        )
        finished.set()

    worker = threading.Thread(target=run)
    worker.start()
    assert hit.wait(1)
    control.step()
    assert second_hit.wait(1)
    assert phone.calls == [("tap", 1, 1), ("tap", 2, 2)]
    assert control.is_paused
    assert not finished.is_set()
    control.resume()
    worker.join(timeout=1)
    assert finished.is_set()
    assert phone.calls == [
        ("tap", 1, 1), ("tap", 2, 2), ("tap", 3, 3)
    ]


def test_runner_can_cancel_while_stopped_at_breakpoint() -> None:
    import threading

    hit = threading.Event()
    cancelled = threading.Event()
    control = ScriptExecutionControl()
    control.add_breakpoint(0)
    script = AutomationScript(
        "断点取消", [ScriptStep("tap", {"x": 1, "y": 1})]
    )

    def run() -> None:
        with pytest.raises(ScriptCancelledError):
            ScriptRunner(FakePhone()).run(  # type: ignore[arg-type]
                script,
                execution_control=control,
                should_cancel=cancelled.is_set,
                on_breakpoint=lambda index, step: hit.set(),
            )

    worker = threading.Thread(target=run)
    worker.start()
    assert hit.wait(1)
    cancelled.set()
    worker.join(timeout=1)
    assert not worker.is_alive()



def test_runner_emits_initial_and_updated_variable_snapshots() -> None:
    snapshots: list[dict[str, object]] = []
    script = AutomationScript(
        "变量监视",
        [
            ScriptStep("set_variable", {"name": "count", "value": 1}),
            ScriptStep("set_variable", {"name": "label", "value": "ready"}),
            ScriptStep(
                "set_variable",
                {"name": "next_count", "value": {"$var": "count"}},
            ),
        ],
    )

    ScriptRunner(FakePhone()).run(  # type: ignore[arg-type]
        script,
        on_variables=lambda values: snapshots.append(dict(values)),
    )

    assert snapshots == [
        {},
        {"count": 1},
        {"count": 1, "label": "ready"},
        {"count": 1, "label": "ready", "next_count": 1},
    ]


def test_runner_variable_snapshots_do_not_mutate_runner_state() -> None:
    snapshots: list[dict[str, object]] = []

    def observe(values: object) -> None:
        from copy import deepcopy

        snapshots.append(deepcopy(dict(values)))  # type: ignore[arg-type]
        if "items" in values:  # type: ignore[operator]
            values["items"].append("external")  # type: ignore[index]

    script = AutomationScript(
        "变量快照隔离",
        [
            ScriptStep("set_variable", {"name": "items", "value": ["internal"]}),
            ScriptStep(
                "set_variable",
                {"name": "copy", "value": {"$var": "items"}},
            ),
        ],
    )
    ScriptRunner(FakePhone()).run(  # type: ignore[arg-type]
        script,
        on_variables=observe,  # type: ignore[arg-type]
    )
    assert snapshots[-1]["copy"] == ["internal"]



def test_runner_pauses_when_conditional_breakpoint_expression_is_true() -> None:
    import threading

    hit = threading.Event()
    finished = threading.Event()
    phone = FakePhone()
    control = ScriptExecutionControl()
    control.add_conditional_breakpoint(
        1, left={"$var": "count"}, operator="gt", right=1
    )
    assert control.breakpoints == (1,)
    script = AutomationScript(
        "条件断点命中",
        [
            ScriptStep("set_variable", {"name": "count", "value": 2}),
            ScriptStep("tap", {"x": 10, "y": 20}),
        ],
    )

    def run() -> None:
        ScriptRunner(phone).run(  # type: ignore[arg-type]
            script,
            execution_control=control,
            on_breakpoint=lambda index, step: hit.set(),
        )
        finished.set()

    worker = threading.Thread(target=run)
    worker.start()
    assert hit.wait(1)
    assert phone.calls == []
    assert control.is_paused
    control.resume()
    worker.join(timeout=1)
    assert finished.is_set()
    assert phone.calls == [("tap", 10, 20)]


def test_runner_does_not_pause_when_conditional_breakpoint_is_false() -> None:
    import threading

    hit = threading.Event()
    phone = FakePhone()
    control = ScriptExecutionControl()
    control.add_conditional_breakpoint(
        1, left={"$var": "count"}, operator="gte", right=5
    )
    script = AutomationScript(
        "条件断点不命中",
        [
            ScriptStep("set_variable", {"name": "count", "value": 2}),
            ScriptStep("tap", {"x": 10, "y": 20}),
        ],
    )
    ScriptRunner(phone).run(  # type: ignore[arg-type]
        script,
        execution_control=control,
        on_breakpoint=lambda index, step: hit.set(),
    )
    assert not hit.is_set()
    assert not control.is_paused
    assert phone.calls == [("tap", 10, 20)]


def test_conditional_breakpoint_waits_until_referenced_variables_exist() -> None:
    control = ScriptExecutionControl()
    control.add_conditional_breakpoint(
        0, left={"$var": "not_ready"}, operator="eq", right=True
    )
    assert control.breakpoints == (0,)
    assert control.remove_breakpoint(0) is None
    assert control.breakpoints == ()


@pytest.mark.parametrize(
    "operator",
    ["unknown", "", None],
)
def test_conditional_breakpoint_rejects_unsupported_operators(operator) -> None:
    control = ScriptExecutionControl()
    with pytest.raises(ValueError, match="运算符"):
        control.add_conditional_breakpoint(
            0, left=1, operator=operator, right=1
        )


def test_regular_breakpoint_replaces_conditional_breakpoint_at_same_step() -> None:
    control = ScriptExecutionControl()
    control.add_conditional_breakpoint(3, left=1, operator="eq", right=1)
    control.add_breakpoint(3)
    assert control.breakpoints == (3,)
    assert control.toggle_breakpoint(3) is False
    assert control.breakpoints == ()



def test_runner_emits_step_success_result_and_duration_events() -> None:
    events: list[tuple[int, str, object, float, str | None]] = []
    script = AutomationScript(
        "逐步骤成功事件",
        [
            ScriptStep("set_variable", {"name": "count", "value": 2}),
            ScriptStep("tap", {"x": 12, "y": 34}),
        ],
    )
    results = ScriptRunner(FakePhone()).run(  # type: ignore[arg-type]
        script,
        on_step_result=lambda index, step, result, duration, error: events.append(
            (index, step.action, result, duration, error)
        ),
    )
    assert len(events) == 2
    assert [event[0:2] for event in events] == [
        (0, "set_variable"),
        (1, "tap"),
    ]
    assert all(event[3] >= 0 for event in events)
    assert all(event[4] is None for event in events)
    assert results == [None, None]


def test_runner_emits_step_failure_event_before_raising() -> None:
    class FailingPhone(FakePhone):
        def tap(self, x: int, y: int) -> None:
            raise RuntimeError("设备连接中断")

    events: list[tuple[int, str, object, float, str | None]] = []
    script = AutomationScript(
        "逐步骤失败事件", [ScriptStep("tap", {"x": 12, "y": 34})]
    )
    with pytest.raises(ScriptExecutionError, match="设备连接中断"):
        ScriptRunner(FailingPhone()).run(  # type: ignore[arg-type]
            script,
            on_step_result=lambda index, step, result, duration, error: events.append(
                (index, step.action, result, duration, error)
            ),
        )
    assert len(events) == 1
    index, action, result, duration, error = events[0]
    assert (index, action, result) == (0, "tap", None)
    assert duration >= 0
    assert error == "设备连接中断"


def test_runner_emits_events_for_control_flow_steps_that_jump() -> None:
    events: list[tuple[int, str, str | None]] = []
    script = AutomationScript(
        "流程跳转事件",
        [
            ScriptStep("if", {"left": 1, "operator": "eq", "right": 2}),
            ScriptStep("tap", {"x": 1, "y": 1}),
            ScriptStep("else", {}),
            ScriptStep("tap", {"x": 2, "y": 2}),
            ScriptStep("end_if", {}),
        ],
    )
    ScriptRunner(FakePhone()).run(  # type: ignore[arg-type]
        script,
        on_step_result=lambda index, step, result, duration, error: events.append(
            (index, step.action, error)
        ),
    )
    assert events == [
        (0, "if", None),
        (3, "tap", None),
        (4, "end_if", None),
    ]



def test_runner_emits_only_executed_true_if_branch_steps() -> None:
    events: list[tuple[int, str]] = []
    phone = FakePhone()
    script = AutomationScript(
        "真分支执行记录",
        [
            ScriptStep("if", {"left": 2, "operator": "eq", "right": 2}),
            ScriptStep("tap", {"x": 1, "y": 1}),
            ScriptStep("else", {}),
            ScriptStep("tap", {"x": 2, "y": 2}),
            ScriptStep("end_if", {}),
        ],
    )
    ScriptRunner(phone).run(  # type: ignore[arg-type]
        script,
        on_step_result=lambda index, step, result, duration, error: events.append(
            (index, step.action)
        ),
    )
    assert events == [(0, "if"), (1, "tap"), (2, "else")]
    assert phone.calls == [("tap", 1, 1)]


def test_runner_emits_each_repeat_iteration_step_event() -> None:
    events: list[tuple[int, str]] = []
    phone = FakePhone()
    script = AutomationScript(
        "循环执行记录",
        [
            ScriptStep("repeat", {"count": 2}),
            ScriptStep("tap", {"x": 5, "y": 6}),
            ScriptStep("end_repeat", {}),
        ],
    )
    ScriptRunner(phone).run(  # type: ignore[arg-type]
        script,
        on_step_result=lambda index, step, result, duration, error: events.append(
            (index, step.action)
        ),
    )
    assert events == [
        (0, "repeat"), (1, "tap"), (2, "end_repeat"),
        (1, "tap"), (2, "end_repeat"),
    ]
    assert phone.calls == [("tap", 5, 6), ("tap", 5, 6)]


def test_script_runner_supports_ocr_text_tap_and_wait():
    phone = FakePhone()
    runner = ScriptRunner(phone)  # type: ignore[arg-type]
    runner.automation.tap_text = lambda target, **kwargs: {"text": target}
    runner.automation.find_text = lambda **kwargs: [
        type("Match", (), {"text": "登录"})()
    ]
    script = AutomationScript(
        "OCR 登录",
        [
            ScriptStep("wait_text", {"target": "登录", "timeout": 1}),
            ScriptStep("tap_text", {"target": "登录"}),
        ],
    )
    results = runner.run(script)
    assert results[0].text == "登录"
    assert results[1] == {"text": "登录"}


def test_script_runner_can_cancel_while_waiting_for_ocr_text():
    runner = ScriptRunner(FakePhone())  # type: ignore[arg-type]
    runner.automation.find_text = lambda **kwargs: []
    checks = 0

    def should_cancel():
        nonlocal checks
        checks += 1
        return checks > 1

    script = AutomationScript(
        "等待文字取消",
        [ScriptStep("wait_text", {"target": "继续", "timeout": 10})],
    )
    with pytest.raises(ScriptCancelledError):
        runner.run(script, should_cancel=should_cancel)


@pytest.mark.parametrize(
    "action, params",
    [
        ("tap_text", {"target": ""}),
        ("wait_text", {"target": "登录", "exact": "yes"}),
        ("tap_text", {"target": "登录", "language": "ja"}),
        ("wait_text", {"target": "登录", "timeout": 0}),
    ],
)
def test_script_rejects_invalid_ocr_text_steps(action, params):
    with pytest.raises(ValueError):
        ScriptStep(action, params)


def test_script_runner_passes_multiscale_and_euclidean_options_to_automation() -> None:
    runner = ScriptRunner(FakePhone())  # type: ignore[arg-type]
    observed: list[tuple[str, dict[str, object]]] = []
    match = object()
    runner.automation.tap_image = lambda template, **kwargs: (
        observed.append(("tap_image", kwargs)) or match
    )
    runner.automation.find_image = lambda template, **kwargs: (
        observed.append(("find_image", kwargs)) or [match]
    )
    runner.automation.tap_color = lambda rgb, **kwargs: (
        observed.append(("tap_color", kwargs)) or match
    )
    runner.automation.find_color = lambda rgb, **kwargs: (
        observed.append(("find_color", kwargs)) or [match]
    )
    script = AutomationScript(
        "跨平台视觉选项",
        [
            ScriptStep("tap_image", {"template": "button.png", "scales": [0.8, 1.0, 1.2]}),
            ScriptStep("wait_image", {"template": "button.png", "scales": [1.5]}),
            ScriptStep(
                "tap_color",
                {"rgb": [10, 20, 30], "mode": "euclidean", "tolerance": 300},
            ),
            ScriptStep(
                "wait_color",
                {"rgb": [10, 20, 30], "mode": "euclidean", "tolerance": 350},
            ),
        ],
    )

    results = runner.run(script, asset_loader=lambda _name: b"template")

    assert results == [match, match, match, match]
    assert observed[0] == (
        "tap_image",
        {"threshold": 0.90, "region": None, "scales": (0.8, 1.0, 1.2)},
    )
    assert observed[1] == (
        "find_image",
        {"threshold": 0.90, "region": None, "max_results": 1, "scales": (1.5,)},
    )
    assert observed[2] == (
        "tap_color", {"tolerance": 300, "region": None, "mode": "euclidean"}
    )
    assert observed[3] == (
        "find_color",
        {"tolerance": 350, "region": None, "max_results": 1, "mode": "euclidean"},
    )


def test_script_cancelled_by_step_callback_does_not_dispatch_action():
    import threading

    phone = FakePhone()
    cancelled = threading.Event()
    script = AutomationScript("cancel", [ScriptStep("tap", {"x": 1, "y": 2})])
    with pytest.raises(ScriptCancelledError):
        ScriptRunner(phone).run(
            script, should_cancel=cancelled.is_set,
            on_step=lambda *_: cancelled.set(),
        )
    assert phone.calls == []


def test_script_cancelled_during_asset_load_does_not_dispatch_vision():
    import threading

    phone = FakePhone()
    runner = ScriptRunner(phone)
    cancelled = threading.Event()

    def loader(name):
        cancelled.set()
        return b"fixture"

    runner.automation.tap_image = lambda *a, **k: pytest.fail("late vision dispatch")
    script = AutomationScript("cancel", [ScriptStep("tap_image", {"template": "sample.png"})])
    with pytest.raises(ScriptCancelledError):
        runner.run(script, asset_loader=loader, should_cancel=cancelled.is_set)
    assert phone.calls == []


@pytest.mark.parametrize("limit", [True, 0, -1, float("nan"), float("inf"), 1.5, 1_000_001])
def test_invalid_execution_budget_is_rejected_before_callbacks_or_input(limit):
    phone = FakePhone()
    callbacks = []
    program = AutomationScript("fixture", [ScriptStep("tap", {"x": 1, "y": 2})])
    with pytest.raises(ValueError, match="最大执行步骤数"):
        ScriptRunner(phone).run(
            program, max_executed_steps=limit,
            on_step=lambda *args: callbacks.append(args),
            on_variables=callbacks.append,
        )
    assert phone.calls == [] and callbacks == []


def test_exhausted_execution_budget_does_not_enter_next_breakpoint():
    phone = FakePhone()
    control = ScriptExecutionControl()
    control.add_breakpoint(1)
    program = AutomationScript("fixture", [
        ScriptStep("tap", {"x": 1, "y": 2}),
        ScriptStep("tap", {"x": 3, "y": 4}),
    ])
    hits = []
    def break_callback(index, _step):
        # Avoid a hanging regression test on old code.
        hits.append(index)
        control.resume()
    with pytest.raises(ScriptExecutionError, match="超过最大执行步骤数"):
        ScriptRunner(phone).run(
            program, max_executed_steps=1,
            execution_control=control, on_breakpoint=break_callback,
        )
    assert phone.calls == [("tap", 1, 2)]
    assert hits == []


def test_breakpoint_callback_does_not_hold_control_condition():
    import threading

    control = ScriptExecutionControl()
    control.add_breakpoint(0)
    resumed = threading.Event()
    worker = None
    def callback(_index):
        nonlocal worker
        def resume():
            control.resume()
            resumed.set()
        worker = threading.Thread(target=resume, daemon=True)
        worker.start()
        assert resumed.wait(2), "复核回调等待另一个线程时，控制锁不应阻止继续"
    try:
        assert control.wait_for_permission(step_index=0, on_breakpoint=callback)
    finally:
        if worker is not None:
            worker.join(timeout=2)


def test_legacy_recorder_capacity_preserves_valid_prior_steps():
    recorder = ScriptRecorder("capacity")
    recorder.start()
    for _ in range(10_000):
        recorder.record("wait", seconds=0)
    with pytest.raises(ValueError, match="已保留"):
        recorder.record("tap", x=1, y=2)
    assert recorder.is_recording
    saved = recorder.stop()
    assert len(saved.steps) == 10_000
    assert all(step.action == "wait" for step in saved.steps)
    recorder.start(clear=False)
    with pytest.raises(ValueError, match="10000"):
        recorder.record("wait", seconds=0)
    assert recorder.stop() == saved


def test_conditional_breakpoint_normalizes_json_arrays_and_detaches_snapshot():
    control = ScriptExecutionControl()
    source = ({"$var": "count"},)
    control.add_conditional_breakpoint(0, left=source, operator="eq", right=[2])
    source[0]["$var"] = "changed"
    hits = []
    def on_breakpoint(index):
        hits.append(index)
        control.resume()
    assert control.wait_for_permission(
        step_index=0, variables={"count": 2}, on_breakpoint=on_breakpoint
    )
    assert hits == [0]


def test_conditional_breakpoint_rejects_ambiguous_and_resource_heavy_data_before_replacement():
    control = ScriptExecutionControl()
    control.add_breakpoint(0)
    cycle = []
    cycle.append(cycle)
    for value in ({1: "number", "1": "string"}, cycle, "x" * 65537,
                  1 << 5000, float("inf"), [0] * 4097, "\ud800"):
        with pytest.raises(ValueError):
            control.add_conditional_breakpoint(0, left=value, operator="eq", right=None)
        assert control.breakpoints == (0,)
    with pytest.raises(ValueError):
        control.add_conditional_breakpoint(0, left=1, operator=[], right=1)
    with pytest.raises(ValueError):
        control.add_breakpoint(10000)
    with pytest.raises(ValueError):
        control.toggle_breakpoint(10000)
    assert control.breakpoints == (0,)


def test_cancellation_predicate_can_wait_for_cross_thread_control_without_deadlock():
    import threading

    control = ScriptExecutionControl()
    control.pause()
    calls = 0
    threads = []

    def should_cancel():
        nonlocal calls
        calls += 1
        if calls == 2:
            worker = threading.Thread(target=control.resume)
            threads.append(worker)
            worker.start()
            worker.join(timeout=1)
            assert not worker.is_alive(), "cancellation predicate ran under control lock"
        return False

    try:
        assert control.wait_for_permission(should_cancel, step_index=0)
        assert calls >= 2
        assert not control.is_paused
    finally:
        control.resume()
        for worker in threads:
            worker.join(timeout=1)


def test_cancelled_wait_does_not_consume_pending_single_step_permission():
    control = ScriptExecutionControl()
    control.pause()
    control.step()
    calls = 0

    def cancel_on_second_check():
        nonlocal calls
        calls += 1
        return calls == 2

    assert not control.wait_for_permission(cancel_on_second_check, step_index=0)
    assert control.wait_for_permission(lambda: False, step_index=0)
    assert control.is_paused
    assert not control.wait_for_permission(lambda: True, step_index=1)


@pytest.mark.parametrize("action", ["tap_image", "wait_image"])
@pytest.mark.parametrize(
    "invalid", [b"", bytearray(b"x"), "not-bytes", b"x" * (5 * 1024 * 1024 + 1)],
)
def test_visual_runner_rejects_invalid_asset_before_device_access(action, invalid):
    runner = ScriptRunner(FakePhone())
    called = []
    runner.automation.tap_image = lambda *args, **kwargs: called.append("tap")
    runner.automation.find_image = lambda *args, **kwargs: called.append("find")
    script = AutomationScript("bad asset", [ScriptStep(action, {"template": "button.png"})])
    with pytest.raises(ScriptExecutionError, match="模板资源必须"):
        runner.run(script, asset_loader=lambda name: invalid)
    assert called == []


@pytest.mark.parametrize(("action", "params", "method"), [
    ("wait_image", {"template": "button.png"}, "find_image"),
    ("wait_color", {"rgb": [1, 2, 3]}, "find_color"),
    ("wait_text", {"target": "继续"}, "find_text"),
])
@pytest.mark.parametrize("elapsed", [0.5, 1.0, 1.5])
def test_visual_script_wait_does_not_accept_late_match_or_run_next_action(
    monkeypatch, action, params, method, elapsed,
):
    from types import SimpleNamespace

    import mobibot.script as script_module

    clock = [0.0]
    monkeypatch.setattr(script_module, "time", SimpleNamespace(
        monotonic=lambda: clock[0], perf_counter=lambda: clock[0],
    ))
    phone = FakePhone()
    runner = ScriptRunner(phone)
    def recognize(*args, **kwargs):
        clock[0] += elapsed
        return [SimpleNamespace(text="继续")]
    monkeypatch.setattr(runner.automation, method, recognize)
    script = AutomationScript("视觉等待", [
        ScriptStep(action, {**params, "timeout": 1}),
        ScriptStep("tap", {"x": 1, "y": 2}),
    ])
    if elapsed < 1:
        runner.run(script, asset_loader=lambda name: b"template")
        assert phone.calls == [("tap", 1, 2)]
    else:
        with pytest.raises(ScriptExecutionError, match="超时"):
            runner.run(script, asset_loader=lambda name: b"template")
        assert phone.calls == []


def test_runner_streaming_receipts_does_not_retain_result_objects(monkeypatch):
    import weakref

    class Result:
        pass

    runner = ScriptRunner(FakePhone())
    plan = AutomationScript("stream", [
        ScriptStep("repeat", {"count": 100}),
        ScriptStep("wait", {"seconds": 0}),
        ScriptStep("end_repeat"),
    ])
    live = weakref.WeakSet()
    events = []

    def make_result(*args, **kwargs):
        result = Result()
        live.add(result)
        return result

    def receive(index, step, result, duration, error):
        events.append(index)
        assert error is None
        assert len(live) <= 1

    monkeypatch.setattr(runner, "_execute_step", make_result)
    assert runner.run(plan, collect_results=False, on_step_result=receive) == []
    assert len(events) == 201
    assert len(live) == 0
    with pytest.raises(TypeError, match="collect_results"):
        runner.run(plan, collect_results=1)


def test_runner_default_still_returns_results():
    runner = ScriptRunner(FakePhone())
    plan = AutomationScript("default", [ScriptStep("wait", {"seconds": 0})])
    assert runner.run(plan) == [None]
