"""可观测手机操作录制模型与 Python 代码生成。"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from uuid import uuid4


class RecordedAction(str, Enum):
    TAP = "tap"
    LONG_PRESS = "long_press"
    SWIPE = "swipe"
    PRESS = "press"
    TEXT = "text"
    OBSERVATION = "observation"


class RecordingSource(str, Enum):
    """事件来源；desktop_injected 表示桌面端映射坐标后经 ADB 注入。"""

    MOBIBOT_API = "mobibot_api"
    DESKTOP_INJECTED = "desktop_injected"


class CoordinatePrecision(str, Enum):
    DEVICE_LOGICAL_EXACT = "device_logical_exact"
    NOT_APPLICABLE = "not_applicable"
    ESTIMATED_VIEW_BOUNDS = "estimated_view_bounds"
    SEMANTIC_ONLY = "semantic_only"


@dataclass(frozen=True, slots=True)
class RecordingEvent:
    """一次已成功执行的手机操作及其设备坐标上下文。"""

    action: RecordedAction
    params: Mapping[str, object]
    elapsed_ms: int
    timestamp_ns: int
    device_serial: str
    screen_width: int
    screen_height: int
    orientation: str
    source: str = RecordingSource.MOBIBOT_API.value
    coordinate_precision: str = CoordinatePrecision.NOT_APPLICABLE.value
    replayable: bool = True


@dataclass(frozen=True, slots=True)
class RecordingSnapshot:
    session_id: str
    device_serial: str
    screen_width: int
    screen_height: int
    orientation: str
    events: tuple[RecordingEvent, ...]
    state: str


class RecordingCapacityError(ValueError):
    """Recording cannot accept another event without exceeding its export budget."""


class OperationRecorder:
    """只记录 Mobibot 自身成功下发的操作，不捕获 Android 全局触摸。"""

    MAX_EVENTS = 5_000  # at most two editable script steps per replayable event
    MAX_SCRIPT_BYTES = 1_048_576  # Android persisted script limit
    MAX_TEXT_BYTES = 64 * 1024
    _SCRIPT_HEADER_RESERVE = 4096
    _WAIT_STEP_RESERVE = 160

    def __init__(self, clock_ns: Callable[[], int] = time.monotonic_ns) -> None:
        self._clock_ns = clock_ns
        self._session_id: str | None = None
        self._device_serial = ""
        self._screen_width = 0
        self._screen_height = 0
        self._orientation = "unknown"
        self._events: list[RecordingEvent] = []
        self._export_bytes = self._SCRIPT_HEADER_RESERVE
        self._state = "idle"
        self._last_timestamp_ns: int | None = None
        self._paused_at_ns: int | None = None
        self._paused_total_ns = 0
        self._resumed_at_ns: int | None = None

    @property
    def state(self) -> str:
        return self._state

    @property
    def session_id(self) -> str | None:
        """Current opaque identity without copying or revealing recorded events."""
        return self._session_id

    @property
    def remaining_event_capacity(self) -> int:
        return max(0, self.MAX_EVENTS - len(self._events))

    def start(
        self,
        device_serial: str,
        screen_width: int,
        screen_height: int,
        orientation: str = "unknown",
    ) -> str:
        if self._state in {"recording", "paused"}:
            raise RuntimeError("当前录制尚未结束")
        if not isinstance(device_serial, str) or not device_serial.strip():
            raise ValueError("设备序列号不能为空")
        if any(ord(char) < 32 or ord(char) == 127 for char in device_serial):
            raise ValueError("设备序列号不能包含控制字符")
        if (
            type(screen_width) is not int or type(screen_height) is not int
            or screen_width <= 0 or screen_height <= 0
        ):
            raise ValueError("屏幕宽高必须大于零")
        if orientation not in {"portrait", "landscape", "unknown"}:
            raise ValueError("屏幕方向必须是 portrait、landscape 或 unknown")
        self._session_id = str(uuid4())
        self._device_serial = device_serial
        self._screen_width = screen_width
        self._screen_height = screen_height
        self._orientation = orientation
        self._events = []
        self._export_bytes = self._SCRIPT_HEADER_RESERVE
        self._last_timestamp_ns = self._clock()
        self._paused_at_ns = None
        self._paused_total_ns = 0
        self._resumed_at_ns = None
        self._state = "recording"
        return self._session_id

    def pause(self) -> None:
        self._require_state("recording")
        self._paused_at_ns = self._clock()
        self._state = "paused"

    def resume(self) -> None:
        self._require_state("paused")
        now = self._clock()
        if self._paused_at_ns is not None:
            self._paused_total_ns += max(0, now - self._paused_at_ns)
        self._paused_at_ns = None
        self._resumed_at_ns = now
        self._state = "recording"

    def stop(self) -> RecordingSnapshot:
        if self._state not in {"recording", "paused"}:
            raise RuntimeError("当前没有正在进行的录制")
        self._state = "stopped"
        return self.snapshot()

    def clear(self) -> None:
        self._events = []
        self._export_bytes = self._SCRIPT_HEADER_RESERVE
        self._session_id = None
        self._last_timestamp_ns = None
        self._paused_at_ns = None
        self._paused_total_ns = 0
        self._resumed_at_ns = None
        self._state = "idle"

    def record(
        self,
        action: RecordedAction | str,
        params: dict[str, object],
        *,
        device_serial: str,
        screen_width: int,
        screen_height: int,
        orientation: str = "unknown",
        timestamp_ns: int | None = None,
        source: str = "mobibot_api",
    ) -> RecordingEvent:
        self._require_state("recording")
        try:
            source_kind = RecordingSource(source)
        except ValueError as exc:
            raise ValueError(
                "录制事件来源必须是 mobibot_api 或 desktop_injected"
            ) from exc
        if device_serial != self._device_serial:
            raise ValueError("操作设备与当前录制设备不一致")
        if (screen_width, screen_height) != (self._screen_width, self._screen_height):
            raise ValueError("屏幕尺寸发生变化，请先结束当前录制并重新开始")
        if orientation != self._orientation:
            raise ValueError("屏幕方向发生变化，请先结束当前录制并重新开始")
        try:
            kind = RecordedAction(action)
        except ValueError as exc:
            raise ValueError("不支持的录制操作类型") from exc
        if kind is RecordedAction.OBSERVATION:
            raise ValueError("观察事件必须通过不可回放的语义记录入口")
        self._validate_params(kind, params)
        coordinate_pairs = {
            RecordedAction.TAP: (("x", "y"),),
            RecordedAction.LONG_PRESS: (("x", "y"),),
            RecordedAction.SWIPE: (("x1", "y1"), ("x2", "y2")),
        }.get(kind, ())
        for x_key, y_key in coordinate_pairs:
            x_value = params[x_key]
            y_value = params[y_key]
            if not isinstance(x_value, int) or not isinstance(y_value, int):
                raise ValueError("操作坐标必须是整数")
            if x_value >= screen_width or y_value >= screen_height:
                raise ValueError("操作坐标超出当前手机屏幕范围")
        now = self._clock()
        event_time = now if timestamp_ns is None else timestamp_ns
        if (
            isinstance(event_time, bool)
            or not isinstance(event_time, int)
            or event_time < 0
        ):
            raise ValueError("操作时间戳必须是非负单调时钟整数")
        previous = self._last_timestamp_ns if self._last_timestamp_ns is not None else event_time
        if (
            event_time < previous or event_time > now
            or (self._resumed_at_ns is not None and event_time < self._resumed_at_ns)
        ):
            raise ValueError("操作时间戳超出当前录制时间线")
        elapsed_ms = max(0, (event_time - previous - self._paused_total_ns) // 1_000_000)
        event = RecordingEvent(
            action=kind,
            params=MappingProxyType(dict(params)),
            elapsed_ms=int(elapsed_ms),
            timestamp_ns=event_time,
            device_serial=device_serial,
            screen_width=screen_width,
            screen_height=screen_height,
            orientation=orientation,
            source=source_kind.value,
            coordinate_precision=(
                CoordinatePrecision.DEVICE_LOGICAL_EXACT.value
                if coordinate_pairs
                else CoordinatePrecision.NOT_APPLICABLE.value
            ),
            replayable=True,
        )
        self._append_event(event)
        self._last_timestamp_ns = event_time
        self._paused_total_ns = 0
        return event

    def record_observation(
        self,
        semantic_action: str,
        metadata: dict[str, object],
        *,
        device_serial: str,
        screen_width: int,
        screen_height: int,
        orientation: str = "unknown",
        timestamp_ns: int | None = None,
        source: str = "accessibility_semantic",
    ) -> RecordingEvent:
        """记录不可回放的观察事件；只允许明确白名单元数据，不保存文本内容。"""
        self._require_state("recording")
        if source != "accessibility_semantic":
            raise ValueError("观察事件来源必须是 accessibility_semantic")
        allowed_actions = {
            "view_clicked", "view_scrolled",
            "touch_interaction_start", "touch_interaction_end",
        }
        if semantic_action not in allowed_actions:
            raise ValueError("不支持的无障碍语义事件类型")
        if device_serial != self._device_serial:
            raise ValueError("操作设备与当前录制设备不一致")
        if (screen_width, screen_height) != (self._screen_width, self._screen_height):
            raise ValueError("屏幕尺寸发生变化，请先结束当前录制并重新开始")
        if orientation != self._orientation:
            raise ValueError("屏幕方向发生变化，请先结束当前录制并重新开始")
        allowed_metadata = {
            "package_name", "view_bounds", "scroll_x", "scroll_y",
            "max_scroll_x", "max_scroll_y", "source_elapsed_realtime_ns",
        }
        if set(metadata) - allowed_metadata:
            raise ValueError("语义事件包含不允许保存的字段")
        package_name = metadata.get("package_name")
        if (
            not isinstance(package_name, str) or len(package_name) > 255
            or not re.fullmatch(
                r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*", package_name,
            )
        ):
            raise ValueError("语义事件缺少有效应用包名")
        params: dict[str, object] = {
            "semantic_action": semantic_action,
            "package_name": package_name,
        }
        bounds = metadata.get("view_bounds")
        if bounds is not None:
            if not isinstance(bounds, dict) or set(bounds) != {"left", "top", "right", "bottom"}:
                raise ValueError("控件边界格式不正确")
            if any(type(value) is not int for value in bounds.values()):
                raise ValueError("控件边界必须是整数")
            left, top, right, bottom = (bounds[key] for key in ("left", "top", "right", "bottom"))
            if left < 0 or top < 0 or right < left or bottom < top:
                raise ValueError("控件边界超出有效范围")
            if right > screen_width or bottom > screen_height:
                raise ValueError("控件边界超出当前手机屏幕范围")
            # A frozen event must not expose mutable nested evidence.
            params["view_bounds"] = MappingProxyType(dict(bounds))
        source_timestamp = metadata.get("source_elapsed_realtime_ns")
        if source_timestamp is not None:
            if type(source_timestamp) is not int or not 0 <= source_timestamp < 2**63:
                raise ValueError("Android 来源时间戳必须是非负整数")
            params["source_elapsed_realtime_ns"] = source_timestamp
        for key in ("scroll_x", "scroll_y", "max_scroll_x", "max_scroll_y"):
            value = metadata.get(key)
            if value is not None:
                if type(value) is not int or not 0 <= value < 2**31:
                    raise ValueError("滚动元数据必须是非负 32 位整数")
                params[key] = value

        now = self._clock()
        event_time = now if timestamp_ns is None else timestamp_ns
        if isinstance(event_time, bool) or not isinstance(event_time, int) or event_time < 0:
            raise ValueError("操作时间戳必须是非负单调时钟整数")
        previous = self._last_timestamp_ns if self._last_timestamp_ns is not None else event_time
        if (
            event_time < previous or event_time > now
            or (self._resumed_at_ns is not None and event_time < self._resumed_at_ns)
        ):
            raise ValueError("操作时间戳超出当前录制时间线")
        elapsed_ms = max(0, (event_time - previous - self._paused_total_ns) // 1_000_000)
        precision = (
            CoordinatePrecision.ESTIMATED_VIEW_BOUNDS.value
            if "view_bounds" in params
            else CoordinatePrecision.SEMANTIC_ONLY.value
        )
        event = RecordingEvent(
            action=RecordedAction.OBSERVATION,
            params=MappingProxyType(params),
            elapsed_ms=int(elapsed_ms),
            timestamp_ns=event_time,
            device_serial=device_serial,
            screen_width=screen_width,
            screen_height=screen_height,
            orientation=orientation,
            source=source,
            coordinate_precision=precision,
            replayable=False,
        )
        self._append_event(event)
        self._last_timestamp_ns = event_time
        self._paused_total_ns = 0
        return event

    def snapshot(self) -> RecordingSnapshot:
        if self._session_id is None:
            raise RuntimeError("当前没有录制会话")
        return RecordingSnapshot(
            session_id=self._session_id,
            device_serial=self._device_serial,
            screen_width=self._screen_width,
            screen_height=self._screen_height,
            orientation=self._orientation,
            events=tuple(self._events),
            state=self._state,
        )

    def remove_event(self, index: int) -> RecordingEvent:
        self._require_state("stopped")
        if type(index) is not int or not 0 <= index < len(self._events):
            raise IndexError("录制事件索引超出范围")
        removed = self._events.pop(index)
        if index < len(self._events):
            following = self._events[index]
            self._events[index] = RecordingEvent(
                action=following.action,
                params=following.params,
                elapsed_ms=following.elapsed_ms + removed.elapsed_ms,
                timestamp_ns=following.timestamp_ns,
                device_serial=following.device_serial,
                screen_width=following.screen_width,
                screen_height=following.screen_height,
                orientation=following.orientation,
                source=following.source,
                coordinate_precision=following.coordinate_precision,
                replayable=following.replayable,
            )
        return removed

    def to_script_json(self, name: str = "录制脚本") -> str:
        """将录制事件转换为 Mobibot 可编辑 JSON 脚本，不执行任何操作。"""
        self._require_state("stopped")
        from .script import AutomationScript, ScriptStep

        steps: list[ScriptStep] = []
        pending_wait_ms = 0
        for event in self.snapshot().events:
            pending_wait_ms += event.elapsed_ms
            if not event.replayable:
                continue
            if pending_wait_ms > 0:
                steps.append(ScriptStep("wait", {"seconds": pending_wait_ms / 1000}))
            pending_wait_ms = 0
            params = dict(event.params)
            if event.action is RecordedAction.TAP:
                steps.append(ScriptStep("tap", params))
            elif event.action is RecordedAction.LONG_PRESS:
                steps.append(ScriptStep("long_press", {
                    "x": params["x"], "y": params["y"],
                    "duration": params.get("duration", 1.0),
                }))
            elif event.action is RecordedAction.SWIPE:
                steps.append(ScriptStep("swipe", {
                    "x1": params["x1"], "y1": params["y1"],
                    "x2": params["x2"], "y2": params["y2"],
                    "duration": params.get("duration", 0.3),
                }))
            elif event.action is RecordedAction.PRESS:
                steps.append(ScriptStep("press", params))
            elif event.action is RecordedAction.TEXT:
                steps.append(ScriptStep("text", params))
        if not isinstance(name, str) or not name.strip() or len(name) > 256:
            raise ValueError("录制脚本名称必须为 1 到 256 字符的非空字符串")
        exported = AutomationScript(name=name, steps=steps).to_json()
        if len(exported.encode("utf-8")) > self.MAX_SCRIPT_BYTES:
            raise RecordingCapacityError("录制脚本超过 1 MiB，请先精简录制内容")
        return exported

    def to_python(self) -> str:
        self._require_state("stopped")
        snapshot = self.snapshot()
        lines = [
            "# 由 Mobibot 录制器生成；请检查后再运行。",
            f"# 设备：{snapshot.device_serial!r}",
            (
                f"# 录制屏幕：{snapshot.screen_width}x{snapshot.screen_height}，"
                f"方向：{snapshot.orientation}"
            ),
            "import time",
            "",
            "from mobibot import AdbClient, Phone",
            "",
            f"phone = Phone(AdbClient(), {snapshot.device_serial!r})",
        ]
        pending_wait_ms = 0
        for event in snapshot.events:
            pending_wait_ms += event.elapsed_ms
            if not event.replayable:
                continue
            if pending_wait_ms > 0:
                lines.append(f"time.sleep({pending_wait_ms / 1000:.3f})")
            pending_wait_ms = 0
            p = event.params
            if event.action is RecordedAction.TAP:
                lines.append(f"phone.tap({p['x']}, {p['y']})")
            elif event.action is RecordedAction.LONG_PRESS:
                lines.append(
                    f"phone.long_press({p['x']}, {p['y']}, duration={p.get('duration', 1.0)!r})"
                )
            elif event.action is RecordedAction.SWIPE:
                lines.append(
                    "phone.swipe("
                    f"{p['x1']}, {p['y1']}, {p['x2']}, {p['y2']}, "
                    f"duration={p.get('duration', 0.3)!r})"
                )
            elif event.action is RecordedAction.PRESS:
                lines.append(f"phone.press({p['keycode']!r})")
            elif event.action is RecordedAction.TEXT:
                lines.append(f"phone.text({p['value']!r})")
        return "\n".join(lines) + "\n"

    def _append_event(self, event: RecordingEvent) -> None:
        if self.remaining_event_capacity <= 0:
            raise RecordingCapacityError("录制事件达到上限，已保留此前事件")
        if event.replayable:
            params = dict(event.params)
            if event.action is RecordedAction.LONG_PRESS:
                params.setdefault("duration", 1.0)
            elif event.action is RecordedAction.SWIPE:
                params.setdefault("duration", 0.3)
            # Each action can add a wait step. Reserve its worst-case ordinary
            # serialized size and exact indentation/newline overhead for the action.
            step = json.dumps({"action": event.action.value, "params": params},
                              ensure_ascii=False, indent=2, allow_nan=False)
            try:
                step_size = len(step.encode("utf-8")) + 4 * len(step.splitlines()) + 2
            except UnicodeEncodeError as error:
                raise ValueError("录制参数必须是有效 UTF-8 文本") from error
            total = self._export_bytes + step_size + self._WAIT_STEP_RESERVE
            if total > self.MAX_SCRIPT_BYTES:
                raise RecordingCapacityError("录制脚本达到大小上限，已保留此前事件")
            self._export_bytes = total
        self._events.append(event)

    def _clock(self) -> int:
        return self._clock_ns()

    def _require_state(self, expected: str) -> None:
        if self._state != expected:
            raise RuntimeError(f"当前录制状态为 {self._state}，要求状态为 {expected}")

    @staticmethod
    def _validate_params(action: RecordedAction, params: dict[str, object]) -> None:
        required: dict[RecordedAction, tuple[str, ...]] = {
            RecordedAction.TAP: ("x", "y"),
            RecordedAction.LONG_PRESS: ("x", "y"),
            RecordedAction.SWIPE: ("x1", "y1", "x2", "y2"),
            RecordedAction.PRESS: ("keycode",),
            RecordedAction.TEXT: ("value",),
        }
        if any(key not in params for key in required[action]):
            raise ValueError(f"{action.value} 操作缺少必要参数")
        allowed: dict[RecordedAction, set[str]] = {
            RecordedAction.TAP: {"x", "y"},
            RecordedAction.LONG_PRESS: {"x", "y", "duration"},
            RecordedAction.SWIPE: {"x1", "y1", "x2", "y2", "duration"},
            RecordedAction.PRESS: {"keycode"},
            RecordedAction.TEXT: {"value"},
        }
        if any(not isinstance(key, str) for key in params):
            raise ValueError("操作参数名称必须是字符串")
        unknown = set(params) - allowed[action]
        if unknown:
            raise ValueError(
                f"{action.value} 操作包含未知参数：{', '.join(sorted(unknown))}"
            )
        coordinates: tuple[object, ...]
        if action in {RecordedAction.TAP, RecordedAction.LONG_PRESS}:
            coordinates = (params["x"], params["y"])
        elif action is RecordedAction.SWIPE:
            coordinates = (params["x1"], params["y1"], params["x2"], params["y2"])
        else:
            coordinates = ()
        if any(type(value) is not int or value < 0 for value in coordinates):
            raise ValueError("坐标必须是非负整数")
        if action is RecordedAction.PRESS and (
            not isinstance(params["keycode"], str) or not params["keycode"].strip()
        ):
            raise ValueError("按键名称必须是非空字符串")
        if action is RecordedAction.TEXT:
            value = params["value"]
            if not isinstance(value, str):
                raise ValueError("输入文本必须是字符串")
            if len(value) > OperationRecorder.MAX_TEXT_BYTES:
                raise RecordingCapacityError("单个录制文本超过大小上限")
            try:
                if len(value.encode("utf-8")) > OperationRecorder.MAX_TEXT_BYTES:
                    raise RecordingCapacityError("单个录制文本超过大小上限")
            except UnicodeEncodeError as error:
                raise ValueError("输入文本必须是有效 UTF-8 文本") from error
        if action in {RecordedAction.LONG_PRESS, RecordedAction.SWIPE}:
            duration = params.get("duration", 1.0 if action is RecordedAction.LONG_PRESS else 0.3)
            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration <= 0
            ):
                raise ValueError("操作时长必须大于零")
