"""Python 源码级调试后端测试。"""
from __future__ import annotations

import threading
from pathlib import Path

import pytest

from mobibot_desktop.python_debugger import PythonDebugSession


def _wait_event(events: list[dict], lock: threading.Lock, kind: str, timeout: float = 3) -> dict:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with lock:
            for event in events:
                if event["type"] == kind:
                    events.remove(event)
                    return event
        time.sleep(0.01)
    raise AssertionError(f"等待调试事件超时：{kind}; events={events!r}")


def test_debugger_pauses_at_breakpoint_and_exposes_variables(tmp_path: Path) -> None:
    source = "first = 10\nsecond = first + 5\nthird = second * 2\n"
    events: list[dict] = []
    lock = threading.Lock()

    def on_event(event: dict) -> None:
        with lock:
            events.append(event)

    session = PythonDebugSession(source, str(tmp_path / "script.py"), {2}, on_event)
    session.start()
    paused = _wait_event(events, lock, "paused")
    assert paused["line"] == 2
    assert paused["locals"]["first"] == "10"
    assert paused["function"] == "<module>"

    session.command("continue")
    assert session.wait(3)
    _wait_event(events, lock, "finished")


def test_debugger_step_and_next_commands_pause_execution(tmp_path: Path) -> None:
    source = (
        "value = 1\n"
        "def calculate():\n"
        "    local_value = value + 1\n"
        "    return local_value\n"
        "result = calculate()\n"
    )
    events: list[dict] = []
    lock = threading.Lock()

    def on_event(event: dict) -> None:
        with lock:
            events.append(event)

    session = PythonDebugSession(source, str(tmp_path / "step.py"), {1}, on_event)
    session.start()
    first = _wait_event(events, lock, "paused")
    assert first["line"] == 1

    session.command("step")
    second = _wait_event(events, lock, "paused")
    assert second["line"] == 2

    session.command("next")
    third = _wait_event(events, lock, "paused")
    assert third["line"] == 5
    assert third["locals"]["value"] == "1"

    session.command("continue")
    assert session.wait(3)
    _wait_event(events, lock, "finished")


def test_debugger_reports_script_exception(tmp_path: Path) -> None:
    events: list[dict] = []
    session = PythonDebugSession(
        "value = 1\nraise ValueError('bad script')\n",
        str(tmp_path / "error.py"),
        {1},
        events.append,
    )
    session.start()
    _wait_event(events, threading.Lock(), "paused")
    session.command("continue")
    assert session.wait(3)
    error = _wait_event(events, threading.Lock(), "exception")
    assert error["exception"] == "ValueError"
    assert "bad script" in error["traceback"]


def test_debugger_stop_command_terminates_paused_script(tmp_path: Path) -> None:
    events: list[dict] = []
    session = PythonDebugSession(
        "value = 1\nvalue += 1\n",
        str(tmp_path / "stop.py"),
        {1},
        events.append,
    )
    session.start()
    _wait_event(events, threading.Lock(), "paused")
    session.command("stop")
    assert session.wait(3)
    _wait_event(events, threading.Lock(), "stopped")


def test_debugger_continue_hits_second_breakpoint(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()
    def emit(event):
        with lock:
            events.append(event)
    session = PythonDebugSession("a = 1\nb = 2\nc = 3\n", str(tmp_path / "multi.py"), {1, 3}, emit)
    session.start()
    try:
        assert _wait_event(events, lock, "paused")["line"] == 1
        session.command("continue")
        assert _wait_event(events, lock, "paused")["line"] == 3
        session.command("continue")
        assert session.wait(3)
    finally:
        session.command("stop")


def test_debugger_can_stop_running_loop(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()
    def emit(event):
        with lock:
            events.append(event)
    session = PythonDebugSession("a = 0\nwhile True:\n    a += 1\n", str(tmp_path / "loop.py"), {1}, emit)
    session.start()
    try:
        _wait_event(events, lock, "paused")
        session.command("continue")
        session.command("stop")
        assert session.wait(3)
        _wait_event(events, lock, "stopped")
    finally:
        session.command("stop")


def test_debugger_pause_includes_nested_script_call_stack(tmp_path: Path) -> None:
    source = (
        "def outer():\n"
        "    inner()\n"
        "def inner():\n"
        "    value = 42\n"
        "    return value\n"
        "outer()\n"
    )
    events: list[dict] = []
    lock = threading.Lock()
    def emit(event):
        with lock:
            events.append(event)
    session = PythonDebugSession(source, str(tmp_path / "nested.py"), {5}, emit)
    session.start()
    try:
        paused = _wait_event(events, lock, "paused")
        assert paused["function"] == "inner"
        assert [frame["function"] for frame in paused["stack"]] == ["<module>", "outer", "inner"]
        assert paused["stack"][-1]["line"] == 5
        assert paused["stack"][-1]["locals"]["value"] == "42"
        session.command("continue")
        assert session.wait(3)
    finally:
        session.command("stop")


def test_safe_expression_evaluator_supports_read_only_arithmetic_and_lookup() -> None:
    from mobibot_desktop.python_debugger import safe_evaluate_expression
    assert safe_evaluate_expression("count + offset * 2", {"count": 3}, {"offset": 4}) == 11
    assert safe_evaluate_expression("items[1]", {"items": [10, 20, 30]}) == 20
    assert safe_evaluate_expression("ready and count >= 2", {"ready": True, "count": 3}) is True
    assert safe_evaluate_expression("False and missing_name", {}) is False
    assert safe_evaluate_expression("'yes' if ready else 'no'", {"ready": False}) == "no"


def test_safe_expression_evaluator_rejects_code_execution_and_unsafe_access() -> None:
    import pytest
    from mobibot_desktop.python_debugger import DebugExpressionError, safe_evaluate_expression
    for expression in (
        "__import__('os').system('whoami')",
        "object.__class__",
        "open('secret.txt')",
        "[0] * 100000000",
        "unknown_name",
    ):
        with pytest.raises(DebugExpressionError):
            safe_evaluate_expression(expression, {})


def test_safe_expression_evaluator_enforces_size_and_complexity_limits() -> None:
    import pytest
    from mobibot_desktop.python_debugger import DebugExpressionError, safe_evaluate_expression
    with pytest.raises(DebugExpressionError):
        safe_evaluate_expression("1" * 257, {})
    with pytest.raises(DebugExpressionError):
        safe_evaluate_expression(" + ".join(["1"] * 40), {})

    
def test_debugger_evaluates_expression_against_paused_frame(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()
    def emit(event):
        with lock:
            events.append(event)
    source = "count = 7\nresult = count + 1\nprint(result)\n"
    session = PythonDebugSession(source, str(tmp_path / "evaluate.py"), {2}, emit)
    session.start()
    try:
        _wait_event(events, lock, "paused")
        session.evaluate_expression("count * 3")
        evaluated = _wait_event(events, lock, "expression_result")
        assert evaluated["result"] == "21"
        session.evaluate_expression("__import__('os')")
        rejected = _wait_event(events, lock, "expression_error")
        assert "不支持的表达式语法" in rejected["message"]
        session.command("continue")
        assert session.wait(3)
    finally:
        session.command("stop")


def test_conditional_breakpoint_skips_when_condition_is_false(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()
    def emit(event):
        with lock:
            events.append(event)
    source = "count = 1\ncount = 2\ncount = 3\n"
    session = PythonDebugSession(
        source, str(tmp_path / "conditional.py"), {2, 3}, emit,
        {2: "count > 10"},
    )
    session.start()
    try:
        paused = _wait_event(events, lock, "paused")
        assert paused["line"] == 3
        assert paused["locals"]["count"] == "2"
        session.command("continue")
        assert session.wait(3)
        _wait_event(events, lock, "finished")
    finally:
        session.command("stop")


def test_conditional_breakpoint_pauses_when_condition_is_true(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()
    def emit(event):
        with lock:
            events.append(event)
    source = "count = 1\ncount = 2\ncount = 3\n"
    session = PythonDebugSession(
        source, str(tmp_path / "conditional_true.py"), {2, 3}, emit,
        {2: "count == 1"},
    )
    session.start()
    try:
        paused = _wait_event(events, lock, "paused")
        assert paused["line"] == 2
        session.command("continue")
        assert _wait_event(events, lock, "paused")["line"] == 3
        session.command("continue")
        assert session.wait(3)
    finally:
        session.command("stop")


def test_conditional_breakpoint_reports_invalid_condition_and_pauses(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()
    def emit(event):
        with lock:
            events.append(event)
    session = PythonDebugSession(
        "count = 1\ncount = 2\n", str(tmp_path / "conditional_error.py"),
        {2}, emit, {2: "unknown_name > 1"},
    )
    session.start()
    try:
        error = _wait_event(events, lock, "breakpoint_condition_error")
        assert error["line"] == 2
        paused = _wait_event(events, lock, "paused")
        assert paused["line"] == 2
        session.command("continue")
        assert session.wait(3)
    finally:
        session.command("stop")


def test_debugger_step_skips_external_module_frames(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    helper = tmp_path / "helper_module.py"
    helper.write_text(
        "def calculate():\n    external_value = 41\n    return external_value + 1\n",
        encoding="utf-8",
    )
    source_path = tmp_path / "main_script.py"
    source = (
        "import helper_module\n"
        "start = 1\n"
        "result = helper_module.calculate()\n"
        "after = result + 1\n"
    )
    events: list[dict] = []
    lock = threading.Lock()

    def emit(event: dict) -> None:
        with lock:
            events.append(event)

    session = PythonDebugSession(source, str(source_path), {2}, emit)
    session.start()
    try:
        first = _wait_event(events, lock, "paused")
        assert first["filename"] == str(source_path.resolve())
        assert first["line"] == 2
        session.command("step")
        assert _wait_event(events, lock, "paused")["line"] == 3
        session.command("step")
        next_pause = _wait_event(events, lock, "paused")
        assert next_pause["filename"] == str(source_path.resolve())
        assert next_pause["line"] == 4
        assert [frame["filename"] for frame in next_pause["stack"]] == [
            str(source_path.resolve())
        ]
        session.command("continue")
        assert session.wait(3)
    finally:
        session.command("stop")


def test_debugger_snapshot_never_calls_user_repr_and_bounds_containers() -> None:
    class Dangerous:
        def __init__(self):
            self.called = False

        def __repr__(self):
            self.called = True
            raise AssertionError("repr must not be called")

    dangerous = Dangerous()
    snapshot = PythonDebugSession._snapshot({
        "dangerous": dangerous,
        "items": [1, dangerous, 3],
        "large": list(range(100)),
        "long_text": "x" * 1000,
    })
    assert dangerous.called is False
    assert "对象预览已禁用" in snapshot["dangerous"]
    assert "对象预览已禁用" in snapshot["items"]
    assert snapshot["large"].count(",") < 25
    assert len(snapshot["long_text"]) < 300


def test_debugger_rejects_resume_and_evaluation_commands_while_running(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()

    def emit(event: dict) -> None:
        with lock:
            events.append(event)

    source = "first = 1\nsecond = 2\nthird = 3\n"
    session = PythonDebugSession(source, str(tmp_path / "commands.py"), {1, 3}, emit)
    session.start()
    try:
        assert _wait_event(events, lock, "paused")["line"] == 1
        assert session.command("continue") is True
        assert session.command("step") is False
        assert session.evaluate_expression("first + 1") is False
        assert _wait_event(events, lock, "paused")["line"] == 3
        assert session.command("continue") is True
        assert session.wait(3)
    finally:
        session.command("stop")


def test_debugger_accepts_only_one_pending_resume_command(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()

    def emit(event: dict) -> None:
        with lock:
            events.append(event)

    session = PythonDebugSession(
        "first = 1\nsecond = 2\n",
        str(tmp_path / "duplicate_commands.py"),
        {1},
        emit,
    )
    session.start()
    try:
        _wait_event(events, lock, "paused")
        assert session.command("continue") is True
        assert session.command("continue") is False
        assert session.wait(3)
    finally:
        session.command("stop")


def test_debugger_expression_type_errors_do_not_terminate_paused_session(tmp_path: Path) -> None:
    events: list[dict] = []
    lock = threading.Lock()

    def emit(event: dict) -> None:
        with lock:
            events.append(event)

    session = PythonDebugSession(
        "value = 1\nother = 2\n",
        str(tmp_path / "bad_expression.py"),
        {2},
        emit,
    )
    session.start()
    try:
        _wait_event(events, lock, "paused")
        assert session.evaluate_expression("{[]: 1}") is True
        error = _wait_event(events, lock, "expression_error")
        assert "表达式求值失败" in error["message"]
        assert session.is_running
        assert session.command("continue") is True
        assert session.wait(3)
        _wait_event(events, lock, "finished")
    finally:
        session.command("stop")


def test_terminal_event_is_emitted_only_after_debugger_cleanup(tmp_path):
    import bdb
    import linecache

    path = tmp_path / "cleanup.py"
    path.write_text("value = 1\n", encoding="utf-8")
    key = bdb.Bdb().canonic(str(path.resolve()))
    previous = (9, None, ["old line\n"], str(path))
    linecache.cache[key] = previous
    terminal = threading.Event()
    observed = []

    def receive(event):
        if event.get("type") in {"finished", "stopped", "exception"}:
            observed.append((event["type"], session.is_finished, linecache.cache.get(key)))
            terminal.set()

    session = PythonDebugSession("value = 1\n", str(path), set(), receive)
    try:
        session.start()
        assert terminal.wait(3)
        assert observed == [("finished", True, previous)]
    finally:
        linecache.cache.pop(key, None)


def test_debugger_does_not_evaluate_unused_objects_or_metaclass_hooks():
    import pytest
    from mobibot_desktop.python_debugger import DebugExpressionError, safe_evaluate_expression

    calls = []

    class Meta(type):
        def __eq__(self, other):
            calls.append("eq")
            raise AssertionError("metaclass equality")

        def __getattribute__(self, name):
            if name == "__name__":
                calls.append("name")
                raise AssertionError("metaclass name")
            return super().__getattribute__(name)

    class Object(metaclass=Meta):
        pass

    value = Object()
    assert safe_evaluate_expression("x + 1", {"x": 2, "unused": value}) == 3
    with pytest.raises(DebugExpressionError):
        safe_evaluate_expression("unused", {"unused": value})
    assert "对象预览已禁用" in PythonDebugSession._snapshot({"unused": value})["unused"]
    assert not calls


def test_debugger_rejects_inexact_or_over_budget_variables():
    import pytest
    from mobibot_desktop.python_debugger import DebugExpressionError, safe_evaluate_expression

    nested = [[list(range(100))] * 100] * 100
    for value in (nested, 1 << 20000, float("inf"), "x" * 1001, list(range(101))):
        with pytest.raises(DebugExpressionError):
            safe_evaluate_expression("value == 1", {"value": value})
    assert safe_evaluate_expression("True or unused", {"unused": nested}) is True
    preview = PythonDebugSession._snapshot({"huge": 1 << 20000, "nested": nested})
    assert "整数过大" in preview["huge"]
    assert len(preview["nested"]) <= 1000


def test_debugger_process_lease_prevents_global_breakpoint_and_cache_collision(tmp_path):
    events, next_events = [], []
    lock = threading.Lock()
    path = str(tmp_path / "shared.py")

    def emit(event):
        with lock:
            events.append(event)

    first = PythonDebugSession("a = 1\nb = 2\nc = 3\n", path, {1, 3}, emit)
    second = PythonDebugSession("x = 1\ny = 2\n", path, {2}, next_events.append)
    first.start()
    try:
        assert _wait_event(events, lock, "paused")["line"] == 1
        with pytest.raises(RuntimeError, match="另一个 Python 调试会话"):
            second.start()
        assert not second.is_running
        assert first.command("continue")
        assert _wait_event(events, lock, "paused")["line"] == 3
        assert first.command("continue")
        assert first.wait(3)
        second.start()
        assert _wait_event(next_events, threading.Lock(), "paused")["line"] == 2
        assert second.command("continue")
        assert second.wait(3)
    finally:
        first.command("stop")
        second.command("stop")


def test_debugger_stop_preempts_bounded_evaluation_queue(tmp_path, monkeypatch):
    from mobibot_desktop import python_debugger

    entered = threading.Event()
    release = threading.Event()
    observed = []
    original = python_debugger.safe_evaluate_expression

    def blocked(expression, *args):
        observed.append(expression)
        entered.set()
        assert release.wait(3)
        return original(expression, *args)

    monkeypatch.setattr(python_debugger, "safe_evaluate_expression", blocked)
    events = []
    session = PythonDebugSession("value = 1\nother = 2\n", str(tmp_path / "stop_queue.py"), {2}, events.append)
    session.start()
    try:
        _wait_event(events, threading.Lock(), "paused")
        assert session.evaluate_expression("value")
        assert entered.wait(3)
        assert all(session.evaluate_expression("value") for _ in range(128))
        assert session.evaluate_expression("value") is False
        assert session.command("stop")
        assert session.evaluate_expression("value") is False
        release.set()
        assert session.wait(3)
        _wait_event(events, threading.Lock(), "stopped")
        assert observed == ["value"]
        assert not any(event["type"] == "expression_result" for event in events)
    finally:
        release.set()
        session.command("stop")
