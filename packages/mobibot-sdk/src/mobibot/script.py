"""可序列化的自动化脚本、动作录制器和顺序执行器。"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .automation import AutomationSession
from .device import Phone
from .errors import ScriptCancelledError, ScriptExecutionError

_ACTION_FIELDS: dict[str, tuple[set[str], set[str]]] = {
    "tap": ({"x", "y"}, set()),
    "long_press": ({"x", "y", "duration"}, set()),
    "swipe": ({"x1", "y1", "x2", "y2", "duration"}, set()),
    "text": ({"value"}, set()),
    "press": ({"keycode"}, set()),
    "wait": ({"seconds"}, set()),
    "tap_image": ({"template"}, {"threshold", "region"}),
    "wait_image": ({"template"}, {"threshold", "timeout", "interval", "region"}),
    "tap_color": ({"rgb"}, {"tolerance", "region"}),
    "wait_color": ({"rgb"}, {"tolerance", "timeout", "interval", "region"}),
}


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

    if action in {"tap", "long_press"}:
        _coordinate(params["x"], "x")
        _coordinate(params["y"], "y")
    elif action == "swipe":
        for key in ("x1", "y1", "x2", "y2"):
            _coordinate(params[key], key)

    if action in {"long_press", "swipe"}:
        _positive_number(params["duration"], "duration")
    elif action == "wait":
        _positive_number(params["seconds"], "seconds", allow_zero=True)
    elif action == "text":
        if not isinstance(params["value"], str):
            raise ValueError("text.value 必须是字符串")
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
        if "tolerance" in params and (
            isinstance(params["tolerance"], bool)
            or not isinstance(params["tolerance"], int)
            or not 0 <= params["tolerance"] <= 255
        ):
            raise ValueError("tolerance 必须是 0～255 的整数")
        if action == "wait_color":
            _positive_number(params.get("timeout", 10), "timeout")
            _positive_number(params.get("interval", 0.5), "interval")

    if "region" in params:
        _validate_region(params["region"])


@dataclass(frozen=True, slots=True)
class ScriptStep:
    """一个可保存的自动化动作步骤。"""

    action: str
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.params, dict):
            raise ValueError("步骤参数必须是对象")
        normalized = dict(self.params)
        for key in ("rgb", "region"):
            if isinstance(normalized.get(key), tuple):
                normalized[key] = list(normalized[key])
        object.__setattr__(self, "params", normalized)
        _validate_step(self.action, normalized)


@dataclass(frozen=True, slots=True)
class AutomationScript:
    """Mobibot JSON 脚本文件模型。"""

    name: str
    steps: list[ScriptStep]
    version: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("脚本名称不能为空")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version != 1:
            raise ValueError("不支持的脚本版本")
        if not isinstance(self.steps, list):
            raise ValueError("steps 必须是数组")
        if len(self.steps) > 10000:
            raise ValueError("单个脚本最多允许 10000 个步骤")

    def to_json(self, *, indent: int = 2) -> str:
        payload = {
            "version": self.version,
            "name": self.name,
            "steps": [
                {"action": step.action, "params": step.params} for step in self.steps
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=indent, allow_nan=False)

    @classmethod
    def from_json(cls, payload: str) -> AutomationScript:
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError(f"脚本 JSON 格式错误：{exc.msg}") from exc
        if not isinstance(data, dict):
            raise ValueError("脚本根节点必须是对象")
        if set(data) != {"version", "name", "steps"}:
            raise ValueError("脚本必须且只能包含 version、name、steps")
        if not isinstance(data["steps"], list):
            raise ValueError("steps 必须是数组")
        steps: list[ScriptStep] = []
        for index, item in enumerate(data["steps"]):
            if not isinstance(item, dict) or set(item) != {"action", "params"}:
                raise ValueError(f"第 {index + 1} 步格式错误")
            try:
                steps.append(ScriptStep(action=item["action"], params=item["params"]))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"第 {index + 1} 步参数错误：{exc}") from exc
        return cls(name=data["name"], steps=steps, version=data["version"])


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
        self._steps.append(ScriptStep(action=action, params=dict(params)))

    def stop(self) -> AutomationScript:
        self._recording = False
        return AutomationScript(name=self.name, steps=list(self._steps))


class ScriptRunner:
    """按顺序执行脚本；桌面端应将 run 放入工作线程。"""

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
    ) -> list[Any]:
        results: list[Any] = []
        for index, step in enumerate(script.steps):
            if should_cancel is not None and should_cancel():
                raise ScriptCancelledError("脚本已取消")
            if on_step is not None:
                on_step(index, step)
            try:
                result = self._execute_step(
                    step,
                    asset_loader=asset_loader,
                    should_cancel=should_cancel,
                )
            except ScriptCancelledError:
                raise
            except Exception as exc:
                raise ScriptExecutionError(index, step.action, str(exc)) from exc
            results.append(result)
        return results

    def _execute_step(
        self,
        step: ScriptStep,
        *,
        asset_loader: Callable[[str], bytes] | None,
        should_cancel: Callable[[], bool] | None,
    ) -> Any:
        params = step.params
        action = step.action
        if action == "tap":
            return self.phone.tap(params["x"], params["y"])
        if action == "long_press":
            return self.phone.long_press(
                params["x"], params["y"], duration=params["duration"]
            )
        if action == "swipe":
            return self.phone.swipe(
                params["x1"],
                params["y1"],
                params["x2"],
                params["y2"],
                duration=params["duration"],
            )
        if action == "text":
            return self.phone.text(params["value"])
        if action == "press":
            return self.phone.press(params["keycode"])
        if action == "wait":
            self._wait(params["seconds"], should_cancel)
            return None

        if action in {"tap_image", "wait_image"}:
            if asset_loader is None:
                raise ValueError("视觉脚本步骤需要提供 asset_loader 读取模板资源")
            template = asset_loader(params["template"])
            if action == "tap_image":
                match = self.automation.tap_image(
                    template,
                    threshold=params.get("threshold", 0.90),
                    region=params.get("region"),
                )
            else:
                deadline = time.monotonic() + params.get("timeout", 10)
                while True:
                    if should_cancel is not None and should_cancel():
                        raise ScriptCancelledError("等待模板图片期间被取消")
                    matches = self.automation.find_image(
                        template,
                        threshold=params.get("threshold", 0.90),
                        region=params.get("region"),
                        max_results=1,
                    )
                    if matches:
                        return matches[0]
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("等待模板图片超时或未找到模板")
                    self._wait(
                        min(params.get("interval", 0.5), remaining), should_cancel
                    )
            if match is None:
                raise TimeoutError("未找到模板图片")
            return match

        if action in {"tap_color", "wait_color"}:
            rgb = tuple(params["rgb"])
            if action == "tap_color":
                color_match = self.automation.tap_color(
                    rgb,
                    tolerance=params.get("tolerance", 0),
                    region=params.get("region"),
                )
                if color_match is None:
                    raise TimeoutError("未找到目标颜色")
                return color_match
            else:
                deadline = time.monotonic() + params.get("timeout", 10)
                while True:
                    if should_cancel is not None and should_cancel():
                        raise ScriptCancelledError("等待目标颜色期间被取消")
                    color_matches = self.automation.find_color(
                        rgb,
                        tolerance=params.get("tolerance", 0),
                        region=params.get("region"),
                        max_results=1,
                    )
                    if color_matches:
                        return color_matches[0]
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("等待目标颜色超时或未找到颜色")
                    self._wait(
                        min(params.get("interval", 0.5), remaining), should_cancel
                    )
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
