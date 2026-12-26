"""可序列化的自动化脚本、动作录制器和流程控制执行器。"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from .automation import AutomationSession
from .device import Phone
from .errors import ScriptCancelledError, ScriptExecutionError
from .project_assets import MAX_TEMPLATE_ASSET_BYTES

_MAX_SCRIPT_STEPS = 10_000
_MAX_SCRIPT_JSON_BYTES = 16 * 1024 * 1024
_MAX_SCRIPT_JSON_DEPTH = 64

_VARIABLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_CONTROL_ACTIONS = {"repeat", "end_repeat", "if", "else", "end_if"}
_REPLAY_SAFE_ACTIONS = {
    "wait", "wait_image", "wait_color", "wait_text", "set_variable",
    "repeat", "end_repeat", "if", "else", "end_if",
}
_ACTION_FIELDS: dict[str, tuple[set[str], set[str]]] = {
    "tap": ({"x", "y"}, set()),
    "double_tap": ({"x", "y"}, {"interval"}),
    "long_press": ({"x", "y", "duration"}, set()),
    "swipe": ({"x1", "y1", "x2", "y2", "duration"}, set()),
    "drag": ({"x1", "y1", "x2", "y2", "duration"}, set()),
    "text": ({"value"}, set()),
    "press": ({"keycode"}, set()),
    "wait": ({"seconds"}, set()),
    "tap_image": ({"template"}, {"threshold", "region", "scales"}),
    "wait_image": ({"template"}, {"threshold", "timeout", "interval", "region", "scales"}),
    "tap_color": ({"rgb"}, {"tolerance", "region", "mode"}),
    "wait_color": ({"rgb"}, {"tolerance", "timeout", "interval", "region", "mode"}),
    "tap_text": ({"target"}, {"exact", "language", "region"}),
    "wait_text": ({"target"}, {"exact", "language", "timeout", "interval", "region"}),
    "set_variable": ({"name", "value"}, set()),
    "repeat": ({"count"}, set()),
    "end_repeat": (set(), set()),
    "if": ({"left", "operator", "right"}, set()),
    "else": (set(), set()),
    "end_if": (set(), set()),
}


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("脚本 JSON 包含重复字段")
        result[key] = value
    return result


def _finite_json_number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("脚本 JSON 数字必须有限")
    return number


def _validate_script_json_value(value: Any, depth: int = 0) -> None:
    """Validate decoded UTF-8 text, unambiguous object keys and bounded nesting."""
    if depth > _MAX_SCRIPT_JSON_DEPTH:
        raise ValueError("脚本 JSON 嵌套过深")
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeError as exc:
            raise ValueError("脚本 JSON 必须是有效 UTF-8 文本") from exc
    elif isinstance(value, dict):
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("脚本 JSON 对象键必须为字符串")
            _validate_script_json_value(key, depth + 1)
            _validate_script_json_value(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _validate_script_json_value(item, depth + 1)


def _positive_number(value: Any, label: str, *, allow_zero: bool = False) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError(f"{label}必须是有限数字")
    if value < 0 or (value == 0 and not allow_zero):
        raise ValueError(f"{label}必须大于 0")


def _coordinate(value: Any, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label}必须是非负整数")


def _validate_region(value: Any) -> None:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 4
        or any(isinstance(item, bool) or not isinstance(item, int) for item in value)
    ):
        raise ValueError("region 必须是 [x, y, width, height] 整数数组")
    x, y, width, height = value
    if x < 0 or y < 0 or width <= 0 or height <= 0:
        raise ValueError("region 坐标和尺寸无效")


def _is_variable_ref(value: Any) -> bool:
    return isinstance(value, dict) and set(value) == {"$var"} and isinstance(
        value["$var"], str
    )


def _validate_step(action: str, params: Mapping[str, Any]) -> None:
    if action not in _ACTION_FIELDS:
        raise ValueError(f"不支持的脚本动作：{action}")
    required, optional = _ACTION_FIELDS[action]
    keys = set(params)
    missing = required - keys
    unknown = keys - required - optional
    if missing:
        raise ValueError(f"{action} 缺少参数：{', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"{action} 包含未知参数：{', '.join(sorted(unknown))}")

    if action in {"tap", "double_tap", "long_press"}:
        _coordinate(params["x"], "x")
        _coordinate(params["y"], "y")
    elif action in {"swipe", "drag"}:
        for key in ("x1", "y1", "x2", "y2"):
            _coordinate(params[key], key)

    if action == "double_tap":
        interval = params.get("interval", 0.1)
        _positive_number(interval, "interval")
        if interval < 0.05 or interval > 1.0:
            raise ValueError("double_tap.interval 必须在 0.05～1.0 秒之间")

    if action in {"long_press", "swipe", "drag"}:
        _positive_number(params["duration"], "duration")
    elif action == "wait":
        _positive_number(params["seconds"], "seconds", allow_zero=True)
    elif action == "text":
        if not isinstance(params["value"], str) and not _is_variable_ref(params["value"]):
            raise ValueError("text.value 必须是字符串或变量引用")
    elif action == "press":
        if not isinstance(params["keycode"], str) or not params["keycode"]:
            raise ValueError("press.keycode 必须是非空字符串")

    if action in {"tap_image", "wait_image"}:
        if not isinstance(params["template"], str) or not params["template"].strip():
            raise ValueError("template 必须是非空资源标识")
        if "threshold" in params and (
            isinstance(params["threshold"], bool)
            or not isinstance(params["threshold"], (int, float))
            or not 0 <= params["threshold"] <= 1
        ):
            raise ValueError("threshold 必须在 0～1 之间")
        if "scales" in params:
            scales = params["scales"]
            if (
                not isinstance(scales, (list, tuple))
                or not scales
                or len(scales) > 15
                or any(
                    isinstance(scale, bool)
                    or not isinstance(scale, (int, float))
                    or not math.isfinite(float(scale))
                    or not 0.25 <= float(scale) <= 4.0
                    for scale in scales
                )
            ):
                raise ValueError("scales 必须是 1～15 个 0.25～4.0 之间的有限数字数组")
        if action == "wait_image":
            _positive_number(params.get("timeout", 10), "timeout")
            _positive_number(params.get("interval", 0.5), "interval")

    if action in {"tap_color", "wait_color"}:
        rgb = params["rgb"]
        if (
            not isinstance(rgb, (list, tuple))
            or len(rgb) != 3
            or any(
                isinstance(channel, bool)
                or not isinstance(channel, int)
                or not 0 <= channel <= 255
                for channel in rgb
            )
        ):
            raise ValueError("rgb 必须是 0～255 整数组成的三通道数组")
        mode = params.get("mode", "channel")
        if mode not in ("channel", "euclidean"):
            raise ValueError("mode 必须是 channel 或 euclidean")
        max_tolerance = 255 if mode == "channel" else 442
        if "tolerance" in params and (
            isinstance(params["tolerance"], bool)
            or not isinstance(params["tolerance"], int)
            or not 0 <= params["tolerance"] <= max_tolerance
        ):
            raise ValueError(f"当前找色模式的 tolerance 必须是 0～{max_tolerance} 的整数")
        if action == "wait_color":
            _positive_number(params.get("timeout", 10), "timeout")
            _positive_number(params.get("interval", 0.5), "interval")

    if action in {"tap_text", "wait_text"}:
        if not isinstance(params["target"], str) or not params["target"].strip():
            raise ValueError("target 必须是非空文字")
        if "exact" in params and not isinstance(params["exact"], bool):
            raise ValueError("exact 必须是布尔值")
        if "language" in params and (
            not isinstance(params["language"], str)
            or params["language"] not in {
                "zh", "zh-CN", "chi_sim", "chi_sim+eng", "eng"
            }
        ):
            raise ValueError("Android OCR language 不受支持")
        if action == "wait_text":
            _positive_number(params.get("timeout", 10), "timeout")
            _positive_number(params.get("interval", 0.5), "interval")

    if "region" in params:
        _validate_region(params["region"])

    if action == "set_variable":
        name = params["name"]
        if not isinstance(name, str) or not _VARIABLE_NAME.fullmatch(name):
            raise ValueError("变量名必须以字母或下划线开头，且只包含字母、数字和下划线")
        try:
            json.dumps(params["value"], allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("变量值必须是有效 JSON 数据") from exc
    elif action == "repeat":
        count = params["count"]
        if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 10000:
            raise ValueError("repeat.count 必须是 0～10000 的整数")
    elif action == "if":
        operators = {"eq", "ne", "gt", "gte", "lt", "lte", "contains", "not_contains", "truthy"}
        if not isinstance(params["operator"], str) or params["operator"] not in operators:
            raise ValueError("if.operator 不受支持")
        for key in ("left", "right"):
            try:
                json.dumps(params[key], allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"if.{key} 必须是有效 JSON 数据") from exc


def _compile_control_flow(steps: list[ScriptStep]) -> dict[int, int]:
    """预编译结构化控制块的跳转位置，并拒绝不完整/交叉嵌套。"""
    stack: list[tuple[str, int, int | None]] = []
    jumps: dict[int, int] = {}
    for index, step in enumerate(steps):
        action = step.action
        if action == "repeat":
            stack.append(("repeat", index, None))
        elif action == "end_repeat":
            if not stack or stack[-1][0] != "repeat":
                raise ValueError(f"第 {index + 1} 步 end_repeat 没有匹配的 repeat")
            _, start, _ = stack.pop()
            jumps[start] = index
            jumps[index] = start
        elif action == "if":
            stack.append(("if", index, None))
        elif action == "else":
            if not stack or stack[-1][0] != "if":
                raise ValueError(f"第 {index + 1} 步 else 没有匹配的 if，或重复出现")
            kind, start, else_index = stack.pop()
            if else_index is not None:
                raise ValueError(f"第 {index + 1} 步 if 不能包含多个 else")
            stack.append((kind, start, index))
        elif action == "end_if":
            if not stack or stack[-1][0] != "if":
                raise ValueError(f"第 {index + 1} 步 end_if 没有匹配的 if")
            _, start, else_index = stack.pop()
            # 条件为 false 时跳到 else 之后；没有 else 才跳过整个 if。
            jumps[start] = else_index if else_index is not None else index
            if else_index is not None:
                jumps[else_index] = index
    if stack:
        kind, start, _ = stack[-1]
        raise ValueError(f"第 {start + 1} 步 {kind} 缺少结束标记")
    return jumps


@dataclass(frozen=True, slots=True)
class ScriptStep:
    """一个可保存的自动化动作或流程控制步骤。"""

    action: str
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.params, dict):
            raise ValueError("步骤参数必须是对象")
        normalized = dict(self.params)
        for key in ("rgb", "region"):
            if isinstance(normalized.get(key), tuple):
                normalized[key] = list(normalized[key])
        # A params object is three levels below the complete script envelope.
        _validate_script_json_value(self.action, 3)
        _validate_script_json_value(normalized, 3)
        object.__setattr__(self, "params", normalized)
        _validate_step(self.action, normalized)

    @property
    def replay_policy(self) -> str:
        """返回步骤被重新执行时的安全策略，不代表整个脚本可自动续跑。"""
        return "safe" if self.action in _REPLAY_SAFE_ACTIONS else "confirm"


@dataclass(frozen=True, slots=True)
class AutomationScript:
    """Mobibot JSON 脚本文件模型。"""

    name: str
    steps: list[ScriptStep]
    version: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("脚本名称不能为空")
        _validate_script_json_value(self.name, 1)
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version != 1:
            raise ValueError("不支持的脚本版本")
        if not isinstance(self.steps, list):
            raise ValueError("steps 必须是数组")
        if len(self.steps) > _MAX_SCRIPT_STEPS:
            raise ValueError("单个脚本最多允许 10000 个步骤")
        _compile_control_flow(self.steps)

    def to_json(self, *, indent: int = 2) -> str:
        payload = {
            "version": self.version,
            "name": self.name,
            "steps": [
                {"action": step.action, "params": step.params} for step in self.steps
            ],
        }
        # Frozen dataclasses contain mutable parameter collections; recheck
        # the exact data being serialized rather than relying on construction.
        _validate_script_json_value(payload)
        encoded = json.dumps(payload, ensure_ascii=False, indent=indent, allow_nan=False)
        if len(encoded.encode("utf-8")) > _MAX_SCRIPT_JSON_BYTES:
            raise ValueError("脚本 JSON 超过 16 MiB 限制")
        return encoded

    @classmethod
    def from_json(cls, payload: str) -> AutomationScript:
        if not isinstance(payload, str):
            raise TypeError("脚本 JSON 必须是文本")
        if len(payload) > _MAX_SCRIPT_JSON_BYTES:
            raise ValueError("脚本 JSON 超过 16 MiB 限制")
        try:
            if len(payload.encode("utf-8")) > _MAX_SCRIPT_JSON_BYTES:
                raise ValueError("脚本 JSON 超过 16 MiB 限制")
        except UnicodeError as exc:
            raise ValueError("脚本 JSON 必须是有效 UTF-8 文本") from exc
        try:
            data = json.loads(
                payload,
                object_pairs_hook=_unique_json_object,
                parse_float=_finite_json_number,
                parse_constant=_finite_json_number,
            )
        except json.JSONDecodeError as exc:
            raise ValueError(f"脚本 JSON 格式错误：{exc.msg}") from exc
        except RecursionError as exc:
            raise ValueError("脚本 JSON 嵌套过深") from exc
        if not isinstance(data, dict):
            raise ValueError("脚本根节点必须是对象")
        if set(data) != {"version", "name", "steps"}:
            raise ValueError("脚本必须且只能包含 version、name、steps")
        # Reject the envelope and oversized step list before constructing even
        # one ScriptStep; otherwise hostile input can allocate/validate all steps.
        if type(data["version"]) is not int or data["version"] != 1:
            raise ValueError("脚本流程结构错误：不支持的脚本版本")
        if not isinstance(data["name"], str) or not data["name"].strip():
            raise ValueError("脚本流程结构错误：脚本名称不能为空")
        if not isinstance(data["steps"], list):
            raise ValueError("steps 必须是数组")
        if len(data["steps"]) > _MAX_SCRIPT_STEPS:
            raise ValueError("单个脚本最多允许 10000 个步骤")
        steps: list[ScriptStep] = []
        for index, item in enumerate(data["steps"]):
            if not isinstance(item, dict) or set(item) != {"action", "params"}:
                raise ValueError(f"第 {index + 1} 步格式错误")
            try:
                steps.append(ScriptStep(action=item["action"], params=item["params"]))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"第 {index + 1} 步参数错误：{exc}") from exc
        try:
            return cls(name=data["name"], steps=steps, version=data["version"])
        except ValueError as exc:
            raise ValueError(f"脚本流程结构错误：{exc}") from exc


class ScriptRecorder:
    """记录桌面端或用户代码转发来的动作，生成可保存脚本。"""

    def __init__(self, name: str = "未命名脚本") -> None:
        self.name = name
        self._steps: list[ScriptStep] = []
        self._recording = False

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start(self, *, clear: bool = True) -> None:
        if clear:
            self._steps.clear()
        self._recording = True

    def record(self, action: str, **params: Any) -> None:
        if not self._recording:
            return
        if len(self._steps) >= _MAX_SCRIPT_STEPS:
            raise ValueError("录制脚本最多允许 10000 个步骤；已保留此前步骤，请停止并保存")
        self._steps.append(ScriptStep(action=action, params=dict(params)))

    def stop(self) -> AutomationScript:
        self._recording = False
        return AutomationScript(name=self.name, steps=list(self._steps))


def _snapshot_breakpoint_operands(left: Any, right: Any) -> tuple[Any, Any]:
    """Capture one bounded, exact JSON-domain condition before acquiring the control lock."""
    remaining_nodes = 4096
    remaining_bytes = 64 * 1024

    def consume_text(value: str) -> None:
        nonlocal remaining_bytes
        if len(value) > remaining_bytes:
            raise ValueError("条件断点参数超过安全预算")
        remaining_bytes -= len(value.encode("utf-8"))
        if remaining_bytes < 0:
            raise ValueError("条件断点参数超过安全预算")

    def clone(value: Any, depth: int = 0) -> Any:
        nonlocal remaining_nodes
        remaining_nodes -= 1
        if remaining_nodes < 0 or depth > 32:
            raise ValueError("条件断点参数超过安全预算")
        kind = type(value)
        if value is None or kind is bool:
            return value
        if kind is int:
            if value.bit_length() > 4096:
                raise ValueError("条件断点整数超过安全预算")
            consume_text(str(value))
            return value
        if kind is float:
            if not math.isfinite(value):
                raise ValueError("条件断点数字必须有限")
            return value
        if kind is str:
            consume_text(value)
            return value
        if kind is list or kind is tuple:
            if len(value) > remaining_nodes:
                raise ValueError("条件断点参数超过安全预算")
            return [clone(item, depth + 1) for item in value]
        if kind is dict:
            if len(value) > remaining_nodes:
                raise ValueError("条件断点参数超过安全预算")
            result: dict[str, Any] = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("条件断点对象键必须为字符串")
                consume_text(key)
                result[key] = clone(item, depth + 1)
            return result
        raise ValueError("条件断点参数必须是有效 JSON 数据")

    try:
        return clone(left), clone(right)
    except (UnicodeError, RuntimeError) as exc:
        raise ValueError("条件断点参数编码无效或正在变化") from exc


class ScriptExecutionControl:
    """线程安全的脚本暂停、继续和单步执行控制器。"""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._paused = False
        self._step_permits = 0
        self._breakpoints: set[int] = set()
        self._conditional_breakpoints: dict[int, tuple[Any, str, Any]] = {}
        self._paused_at_breakpoint: int | None = None
        self._skip_breakpoint_once: int | None = None

    @property
    def breakpoints(self) -> tuple[int, ...]:
        with self._condition:
            return tuple(sorted(self._breakpoints | set(self._conditional_breakpoints)))

    def add_breakpoint(self, step_index: int) -> None:
        self._validate_breakpoint_index(step_index)
        with self._condition:
            self._conditional_breakpoints.pop(step_index, None)
            self._breakpoints.add(step_index)

    def add_conditional_breakpoint(
        self, step_index: int, *, left: Any, operator: str, right: Any = None
    ) -> None:
        """当步骤执行前条件表达式为真时暂停；表达式支持 $var 变量引用。"""
        self._validate_breakpoint_index(step_index)
        operators = {
            "eq", "ne", "gt", "gte", "lt", "lte",
            "contains", "not_contains", "truthy",
        }
        if type(operator) is not str or operator not in operators:
            raise ValueError("条件断点运算符不受支持")
        selected_left, selected_right = _snapshot_breakpoint_operands(left, right)
        with self._condition:
            self._breakpoints.discard(step_index)
            self._conditional_breakpoints[step_index] = (selected_left, operator, selected_right)

    def remove_breakpoint(self, step_index: int) -> None:
        self._validate_breakpoint_index(step_index)
        with self._condition:
            self._breakpoints.discard(step_index)
            self._conditional_breakpoints.pop(step_index, None)

    def toggle_breakpoint(self, step_index: int) -> bool:
        self._validate_breakpoint_index(step_index)
        with self._condition:
            if step_index in self._breakpoints or step_index in self._conditional_breakpoints:
                self._breakpoints.discard(step_index)
                self._conditional_breakpoints.pop(step_index, None)
                return False
            self._breakpoints.add(step_index)
            return True

    @staticmethod
    def _validate_breakpoint_index(step_index: int) -> None:
        if type(step_index) is not int or not 0 <= step_index < _MAX_SCRIPT_STEPS:
            raise ValueError("断点步骤索引必须是脚本允许范围内的非负整数")

    @staticmethod
    def _variables_available(value: Any, variables: Mapping[str, Any]) -> bool:
        if _is_variable_ref(value):
            return value["$var"] in variables
        if isinstance(value, dict):
            return all(
                ScriptExecutionControl._variables_available(item, variables)
                for item in value.values()
            )
        if isinstance(value, list):
            return all(
                ScriptExecutionControl._variables_available(item, variables)
                for item in value
            )
        return True

    @property
    def is_paused(self) -> bool:
        with self._condition:
            return self._paused

    def pause(self) -> None:
        """在当前动作完成后暂停后续步骤。"""
        with self._condition:
            self._paused = True
            # Pause overrides any unconsumed single-step click.
            self._step_permits = 0

    def resume(self) -> None:
        """继续执行，并清除尚未消费的单步许可。"""
        with self._condition:
            if self._paused_at_breakpoint is not None:
                self._skip_breakpoint_once = self._paused_at_breakpoint
            self._paused_at_breakpoint = None
            self._paused = False
            self._step_permits = 0
            self._condition.notify_all()

    def step(self) -> None:
        """暂停状态下只放行一个脚本步骤。"""
        with self._condition:
            self._paused = True
            # A double click or delayed UI retry must not build a backlog
            # of future device operations. Keep at most one unconsumed permit.
            self._step_permits = 1
            self._condition.notify_all()

    def wait_for_permission(
        self,
        should_cancel: Callable[[], bool] | None = None,
        *,
        step_index: int | None = None,
        variables: Mapping[str, Any] | None = None,
        on_breakpoint: Callable[[int], None] | None = None,
    ) -> bool:
        """等待运行许可；命中断点时暂停；返回 False 表示执行已取消。"""
        breakpoint_notification: int | None = None
        # Cancellation predicates can call or synchronously wait for host UI
        # code. Keep them outside the control condition, like breakpoint callbacks.
        if should_cancel is not None and should_cancel():
            return False
        with self._condition:
            should_break = step_index is not None and step_index in self._breakpoints
            if step_index is not None and step_index in self._conditional_breakpoints:
                left, operator, right = self._conditional_breakpoints[step_index]
                current_variables = variables or {}
                if self._variables_available(left, current_variables) and self._variables_available(
                    right, current_variables
                ):
                    resolved_left = ScriptRunner._resolve(left, current_variables)
                    resolved_right = ScriptRunner._resolve(right, current_variables)
                    should_break = ScriptRunner._compare(
                        resolved_left, operator, resolved_right
                    )
            if (
                should_break
                and step_index is not None
                and self._skip_breakpoint_once != step_index
                and self._paused_at_breakpoint != step_index
            ):
                self._paused = True
                self._paused_at_breakpoint = step_index
                breakpoint_notification = step_index

        # User callbacks may synchronously wait for another UI thread to resume
        # or step. Never hold the control condition while invoking that callback.
        if breakpoint_notification is not None and on_breakpoint is not None:
            on_breakpoint(breakpoint_notification)

        while True:
            if should_cancel is not None and should_cancel():
                return False
            with self._condition:
                if self._paused and self._step_permits == 0:
                    self._condition.wait(timeout=0.05)
                    continue
                if self._paused and self._step_permits > 0:
                    self._step_permits = 0
                    # Permit consumes this particular breakpoint visit. A loop
                    # returning to the same index must be allowed to break again.
                    if self._paused_at_breakpoint == step_index:
                        self._paused_at_breakpoint = None
                if self._skip_breakpoint_once == step_index:
                    self._skip_breakpoint_once = None
                return True


class ScriptRunner:
    """按顺序执行脚本，支持变量、条件和有限次数循环。"""

    def __init__(self, phone: Phone) -> None:
        self.phone = phone
        self.automation = AutomationSession(phone)

    def run(
        self,
        script: AutomationScript,
        *,
        asset_loader: Callable[[str], bytes] | None = None,
        should_cancel: Callable[[], bool] | None = None,
        on_step: Callable[[int, ScriptStep], None] | None = None,
        on_step_result: Callable[
            [int, ScriptStep, Any, float, str | None], None
        ] | None = None,
        execution_control: ScriptExecutionControl | None = None,
        on_breakpoint: Callable[[int, ScriptStep], None] | None = None,
        on_variables: Callable[[Mapping[str, Any]], None] | None = None,
        max_executed_steps: int = 100000,
        collect_results: bool = True,
    ) -> list[Any]:
        """Execute the validated plan, optionally streaming receipts without retaining results.

        The default preserves the public list-return contract. Hosts consuming
        per-step events can set collect_results=False to avoid retaining every
        visual/control result for the lifetime of a long-running script.
        """
        if type(collect_results) is not bool:
            raise TypeError("collect_results 必须是布尔值")
        if type(max_executed_steps) is not int or not 1 <= max_executed_steps <= 1_000_000:
            raise ValueError("最大执行步骤数必须是 1 到 1000000 的整数")
        # A frozen dataclass still exposes mutable lists/dictionaries. Capture
        # and revalidate the complete JSON program before delivering callbacks,
        # so editing the source model or a callback's copy cannot change the
        # already-reviewed execution plan or its control-flow jumps.
        steps = AutomationScript.from_json(script.to_json()).steps
        jumps = _compile_control_flow(steps)
        results: list[Any] = []
        variables: dict[str, Any] = {}
        if on_variables is not None:
            on_variables({})
        loop_remaining: dict[int, int] = {}
        pc = 0
        executed = 0

        while pc < len(steps):
            step = steps[pc]
            # Do not wait at a breakpoint or publish a step that the budget cannot execute.
            if executed >= max_executed_steps:
                self._check_cancel(should_cancel)
                raise ScriptExecutionError(pc, step.action, "超过最大执行步骤数限制")
            breakpoint_callback: Callable[[int], None] | None = None
            if on_breakpoint is not None:
                def notify_breakpoint(
                    index: int, current_step: ScriptStep = step
                ) -> None:
                    on_breakpoint(index, deepcopy(current_step))

                breakpoint_callback = notify_breakpoint
            if execution_control is not None and not execution_control.wait_for_permission(
                should_cancel,
                step_index=pc,
                variables=variables,
                on_breakpoint=breakpoint_callback,
            ):
                raise ScriptCancelledError("脚本已取消")
            if should_cancel is not None and should_cancel():
                raise ScriptCancelledError("脚本已取消")
            executed += 1
            if on_step is not None:
                on_step(pc, deepcopy(step))
            self._check_cancel(should_cancel)
            step_started_at = time.perf_counter()
            next_pc: int | None = None
            try:
                action = step.action
                params = step.params
                if action == "set_variable":
                    variables[params["name"]] = self._resolve(params["value"], variables)
                    if on_variables is not None:
                        on_variables(deepcopy(variables))
                    result = None
                elif action == "repeat":
                    count = params["count"]
                    if count == 0:
                        next_pc = jumps[pc] + 1
                    else:
                        loop_remaining[pc] = count
                    result = None
                elif action == "end_repeat":
                    start = jumps[pc]
                    remaining = loop_remaining.get(start, 0) - 1
                    if remaining > 0:
                        loop_remaining[start] = remaining
                        next_pc = start + 1
                    else:
                        loop_remaining.pop(start, None)
                    result = None
                elif action == "if":
                    left = self._resolve(params["left"], variables)
                    right = self._resolve(params["right"], variables)
                    result = None
                    if not self._compare(left, params["operator"], right):
                        next_pc = jumps[pc] + 1
                elif action == "else":
                    result = None
                    next_pc = jumps[pc] + 1
                elif action == "end_if":
                    result = None
                else:
                    resolved = self._resolve(params, variables)
                    result = self._execute_step(
                        action,
                        resolved,
                        asset_loader=asset_loader,
                        should_cancel=should_cancel,
                    )
            except ScriptCancelledError:
                raise
            except Exception as exc:
                if on_step_result is not None:
                    on_step_result(
                        pc, deepcopy(step), None,
                        max(0.0, time.perf_counter() - step_started_at),
                        str(exc),
                    )
                raise ScriptExecutionError(pc, step.action, str(exc)) from exc
            duration = max(0.0, time.perf_counter() - step_started_at)
            if on_step_result is not None:
                on_step_result(pc, deepcopy(step), result, duration, None)
            if collect_results:
                results.append(result)
            pc = next_pc if next_pc is not None else pc + 1
        return results

    @staticmethod
    def _resolve(value: Any, variables: Mapping[str, Any]) -> Any:
        if _is_variable_ref(value):
            name = value["$var"]
            if name not in variables:
                raise ValueError(f"变量尚未赋值：{name}")
            return variables[name]
        if isinstance(value, dict):
            return {key: ScriptRunner._resolve(item, variables) for key, item in value.items()}
        if isinstance(value, list):
            return [ScriptRunner._resolve(item, variables) for item in value]
        return value

    @staticmethod
    def _compare(left: Any, operator: str, right: Any) -> bool:
        if operator == "eq":
            return bool(left == right)
        if operator == "ne":
            return bool(left != right)
        if operator == "gt":
            return bool(left > right)
        if operator == "gte":
            return bool(left >= right)
        if operator == "lt":
            return bool(left < right)
        if operator == "lte":
            return bool(left <= right)
        if operator == "contains":
            return bool(right in left)
        if operator == "not_contains":
            return bool(right not in left)
        if operator == "truthy":
            return bool(left)
        raise ValueError(f"不支持的条件运算符：{operator}")

    @staticmethod
    def _check_cancel(should_cancel: Callable[[], bool] | None) -> None:
        if should_cancel is not None and should_cancel():
            raise ScriptCancelledError("脚本动作发送前已取消")

    def _call_with_cancel(
        self, method: Callable[..., Any], *args: Any,
        should_cancel: Callable[[], bool] | None, **kwargs: Any,
    ) -> Any:
        self._check_cancel(should_cancel)
        if should_cancel is None:
            return method(*args, **kwargs)
        return method(*args, should_cancel=should_cancel, **kwargs)

    def _execute_step(
        self,
        action: str,
        params: Mapping[str, Any],
        *,
        asset_loader: Callable[[str], bytes] | None,
        should_cancel: Callable[[], bool] | None,
    ) -> Any:
        self._check_cancel(should_cancel)
        if action == "tap":
            return self._call_with_cancel(
                self.phone.tap, params["x"], params["y"], should_cancel=should_cancel,
            )
        if action == "double_tap":
            return self._call_with_cancel(
                self.phone.double_tap, params["x"], params["y"],
                interval=params.get("interval", 0.1), should_cancel=should_cancel,
            )
        if action == "long_press":
            return self._call_with_cancel(
                self.phone.long_press, params["x"], params["y"],
                duration=params["duration"], should_cancel=should_cancel,
            )
        if action == "swipe":
            return self._call_with_cancel(
                self.phone.swipe, params["x1"], params["y1"], params["x2"], params["y2"],
                duration=params["duration"], should_cancel=should_cancel,
            )
        if action == "drag":
            return self._call_with_cancel(
                self.phone.drag, params["x1"], params["y1"], params["x2"], params["y2"],
                duration=params["duration"], should_cancel=should_cancel,
            )
        if action == "text":
            if not isinstance(params["value"], str):
                raise ValueError("text.value 变量解析后必须是字符串")
            return self._call_with_cancel(
                self.phone.text, params["value"], should_cancel=should_cancel,
            )
        if action == "press":
            return self._call_with_cancel(
                self.phone.press, params["keycode"], should_cancel=should_cancel,
            )
        if action == "wait":
            self._wait(params["seconds"], should_cancel)
            return None

        if action in {"tap_image", "wait_image"}:
            if asset_loader is None:
                raise ValueError("视觉脚本步骤需要提供 asset_loader 读取模板资源")
            template = asset_loader(params["template"])
            self._check_cancel(should_cancel)
            if type(template) is not bytes or not 0 < len(template) <= MAX_TEMPLATE_ASSET_BYTES:
                raise ValueError("模板资源必须是非空不可变 bytes，且不超过 5 MiB")
            if action == "tap_image":
                match = self._call_with_cancel(
                    self.automation.tap_image, template, threshold=params.get("threshold", 0.90),
                    region=params.get("region"),
                    scales=tuple(params.get("scales", (1.0,))), should_cancel=should_cancel,
                )
            else:
                deadline = time.monotonic() + params.get("timeout", 10)
                while True:
                    if should_cancel is not None and should_cancel():
                        raise ScriptCancelledError("等待模板图片期间被取消")
                    if time.monotonic() >= deadline:
                        raise TimeoutError("等待模板图片超时或未找到模板")
                    matches = self.automation.find_image(
                        template, threshold=params.get("threshold", 0.90),
                        region=params.get("region"), max_results=1,
                        scales=tuple(params.get("scales", (1.0,))),
                    )
                    self._check_cancel(should_cancel)
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("等待模板图片超时或未找到模板")
                    if matches:
                        return matches[0]
                    self._wait(min(params.get("interval", 0.5), remaining), should_cancel)
            if match is None:
                raise TimeoutError("未找到模板图片")
            return match

        if action == "tap_text":
            text_match = self._call_with_cancel(
                self.automation.tap_text, params["target"],
                should_cancel=should_cancel,
                exact=params.get("exact", True),
                language=params.get("language", "zh"),
                region=params.get("region"),
            )
            if text_match is None:
                raise TimeoutError(f"未找到文字：{params['target']}")
            return text_match

        if action == "wait_text":
            deadline = time.monotonic() + params.get("timeout", 10)
            while True:
                if should_cancel is not None and should_cancel():
                    raise ScriptCancelledError("等待屏幕文字期间被取消")
                target = params["target"].strip()
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"等待屏幕文字超时：{target}")
                text_matches = self.automation.find_text(
                    language=params.get("language", "zh"),
                    region=params.get("region"),
                    min_confidence=0,
                )
                self._check_cancel(should_cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"等待屏幕文字超时：{target}")
                text_found = [
                    item for item in text_matches
                    if (
                        item.text.strip() == target
                        if params.get("exact", True)
                        else target in item.text
                    )
                ]
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"等待屏幕文字超时：{target}")
                if len(text_found) == 1:
                    return text_found[0]
                if len(text_found) > 1:
                    raise RuntimeError(f"OCR 目标文字存在多个匹配项：{target}")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"等待屏幕文字超时：{target}")
                self._wait(min(params.get("interval", 0.5), remaining), should_cancel)

        if action in {"tap_color", "wait_color"}:
            rgb = tuple(params["rgb"])
            if action == "tap_color":
                color_match = self._call_with_cancel(
                    self.automation.tap_color, rgb, tolerance=params.get("tolerance", 0),
                    should_cancel=should_cancel,
                    region=params.get("region"),
                    mode=params.get("mode", "channel"),
                )
                if color_match is None:
                    raise TimeoutError("未找到目标颜色")
                return color_match
            deadline = time.monotonic() + params.get("timeout", 10)
            while True:
                if should_cancel is not None and should_cancel():
                    raise ScriptCancelledError("等待目标颜色期间被取消")
                if time.monotonic() >= deadline:
                    raise TimeoutError("等待目标颜色超时或未找到颜色")
                color_matches = self.automation.find_color(
                    rgb, tolerance=params.get("tolerance", 0),
                    region=params.get("region"), max_results=1,
                    mode=params.get("mode", "channel"),
                )
                self._check_cancel(should_cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("等待目标颜色超时或未找到颜色")
                if color_matches:
                    return color_matches[0]
                self._wait(min(params.get("interval", 0.5), remaining), should_cancel)
        raise ValueError(f"不支持的脚本动作：{action}")

    @staticmethod
    def _wait(seconds: float, should_cancel: Callable[[], bool] | None) -> None:
        deadline = time.monotonic() + seconds
        while True:
            if should_cancel is not None and should_cancel():
                raise ScriptCancelledError("脚本等待期间被取消")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.05, remaining))
