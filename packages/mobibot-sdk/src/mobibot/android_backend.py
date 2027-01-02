"""Android 原生运行时桥接后端。"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Iterable, Mapping, Set
from dataclasses import dataclass
from importlib import import_module
from itertools import islice
from typing import Any, Protocol, cast

from .android_template_format import validate_android_template
from .errors import ScreenSizeChangedError, ScriptCancelledError
from .models import ScreenSize, validate_png_payload
from .ocr import TextMatch
from .recording import OperationRecorder, RecordedAction, RecordingSnapshot
from .vision import ColorMatch, ImageMatch, _validate_image_dimensions

_MAX_NATIVE_VISION_JSON_BYTES = 4 * 1024 * 1024


def _android_bridge_bytes(value: object, *, max_bytes: int, label: str) -> bytes:
    """Snapshot native Chaquopy byte[] without accepting arbitrary iterable values.

    Chaquopy 17.2 represents Java arrays as jarray objects. Its byte[]
    conversion preserves the original unsigned bytes (e.g. PNG magic 0x89).
    """
    if isinstance(value, bytes):
        if len(value) > max_bytes:
            raise ValueError(f"{label}超过字节上限")
        return value
    try:
        java = import_module("java")
    except ImportError:
        raise TypeError(f"{label}必须返回图片字节或原生 byte[]") from None
    java_bytes = java.jarray(java.jbyte)
    if not isinstance(value, java_bytes):
        raise TypeError(f"{label}必须返回原生图片字节或 byte[]")
    # Reject oversized Java arrays before creating a second allocation.
    if len(cast(Any, value)) > max_bytes:
        raise ValueError(f"{label}超过字节上限")
    return bytes(cast(Any, value))


def _decode_native_vision(result: str, label: str) -> dict[str, Any]:
    """Require one unambiguous bounded JSON reply before using native pixels."""
    def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        fields: dict[str, object] = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError("重复 JSON 字段")
            fields[key] = value
        return fields

    def finite_number(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("非有限 JSON 数值")
        return number

    try:
        if (
            type(result) is not str or len(result) > _MAX_NATIVE_VISION_JSON_BYTES
            or len(result.encode("utf-8")) > _MAX_NATIVE_VISION_JSON_BYTES
        ):
            raise ValueError("JSON 大小或类型无效")
        payload = json.loads(
            result, object_pairs_hook=unique_fields,
            parse_float=finite_number, parse_constant=finite_number,
        )
        if not isinstance(payload, dict):
            raise ValueError("JSON 根节点必须是对象")
        return payload
    except (ValueError, TypeError, RecursionError) as error:
        raise ValueError(f"Android {label}返回了无效 JSON") from error


class AndroidDeviceBridge(Protocol):
    """由 Kotlin 宿主实现的窄接口；不在 Python 中访问 Android SDK。"""

    def ensure_ready(self, serial: str) -> None: ...
    def tap(self, serial: str, x: int, y: int) -> None: ...
    def swipe(
        self, serial: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int
    ) -> None: ...
    def press(self, serial: str, keycode: str) -> None: ...
    def text(self, serial: str, value: str) -> None: ...
    def screenshot(self, serial: str) -> bytes: ...
    def recognize_text(
        self, serial: str, language: str, max_results: int,
        region_x: int, region_y: int, region_width: int, region_height: int,
    ) -> str: ...
    def find_color(
        self, serial: str, red: int, green: int, blue: int, tolerance: int,
        max_results: int, region_x: int, region_y: int, region_width: int,
        region_height: int, mode: str,
    ) -> str: ...
    def find_image(
        self, serial: str, template_png: bytes, threshold: float,
        max_results: int, region_x: int, region_y: int, region_width: int,
        region_height: int, scales: list[float],
    ) -> str: ...
    def screen_size(self, serial: str) -> Iterable[int]: ...
    def is_app_installed(self, serial: str, package_name: str) -> bool: ...
    def launch_app(self, serial: str, package_name: str) -> str: ...
    def stop_app(self, serial: str, package_name: str) -> None: ...


@dataclass(frozen=True, slots=True)
class AndroidRecordingExport:
    session_id: str
    name: str
    script_json: str
    stop_reason: str | None


class AndroidRuntimeBackend:
    """将 Kotlin 原生设备桥接对象适配为 DeviceBackend。

    bridge 由 Android 宿主注入。权限检查和系统 API 调用必须由宿主执行；
    Python SDK 不尝试绕过 Android 的用户授权。
    """

    def __init__(self, bridge: AndroidDeviceBridge, serial: str = "android-local") -> None:
        if not isinstance(serial, str) or not serial.strip():
            raise ValueError("设备标识不能为空")
        self.bridge = bridge
        self.serial = serial
        self.recorder = OperationRecorder()
        self.recording_error: str | None = None
        self._recording_host_closed = False
        self._export_pending = False
        self._pending_report: AndroidRecordingExport | None = None

    def ensure_ready(self) -> None:
        self.bridge.ensure_ready(self.serial)

    def tap(self, x: int, y: int) -> None:
        timestamp_ns = time.monotonic_ns()
        self.bridge.tap(self.serial, x, y)
        self._record_operation(RecordedAction.TAP, {"x": x, "y": y}, timestamp_ns)

    def swipe(
        self, x1: int, y1: int, x2: int, y2: int, duration_ms: int
    ) -> None:
        timestamp_ns = time.monotonic_ns()
        self.bridge.swipe(self.serial, x1, y1, x2, y2, duration_ms)
        self._record_swipe(x1, y1, x2, y2, duration_ms, timestamp_ns)

    def _record_swipe(
        self, x1: int, y1: int, x2: int, y2: int, duration_ms: int,
        timestamp_ns: int, *, known_size: ScreenSize | None = None,
    ) -> None:
        if (x1, y1) == (x2, y2):
            self._record_operation(RecordedAction.LONG_PRESS, {
                "x": x1, "y": y1, "duration": duration_ms / 1000,
            }, timestamp_ns, known_size=known_size)
        else:
            self._record_operation(RecordedAction.SWIPE, {
                "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                "duration": duration_ms / 1000,
            }, timestamp_ns, known_size=known_size)

    def _bound_native_method(self, name: str) -> Callable[..., bool] | None:
        discover = getattr(self.bridge, "supports_screen_bound_gestures", None)
        if not callable(discover) or discover(self.serial) is not True:
            return None
        method = getattr(self.bridge, name, None)
        if not callable(method):
            raise RuntimeError("Android 桥接声明支持尺寸绑定却缺少对应方法")
        return cast(Callable[..., bool], method)

    @staticmethod
    def _bound_cancel(should_cancel: Callable[[], bool] | None) -> None:
        if should_cancel is not None and should_cancel():
            raise ScriptCancelledError("设备操作发送前已取消")

    @staticmethod
    def _bound_result(accepted: bool) -> None:
        if type(accepted) is not bool:
            raise RuntimeError("Android 尺寸绑定回执无效，设备操作结果未知，请核对设备")
        if not accepted:
            raise ScreenSizeChangedError("设备逻辑屏幕尺寸已改变，已阻止旧坐标手势。")

    def _legacy_bound_check(
        self, size: ScreenSize, should_cancel: Callable[[], bool] | None,
    ) -> None:
        if self.screen_size() != size:
            raise ScreenSizeChangedError("设备逻辑屏幕尺寸已改变，已阻止旧坐标手势。")
        self._bound_cancel(should_cancel)

    def tap_at_screen_size(
        self, x: int, y: int, size: ScreenSize, *,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        self._bound_cancel(should_cancel)
        self._validate_bound_points(size, (x, y))
        native = self._bound_native_method("tap_at_screen_size")
        self._bound_cancel(should_cancel)
        if native is None:
            self._legacy_bound_check(size, should_cancel)
            self.tap(x, y)
            return
        timestamp_ns = time.monotonic_ns()
        self._bound_result(native(self.serial, x, y, size.width, size.height))
        self._record_operation(
            RecordedAction.TAP, {"x": x, "y": y}, timestamp_ns, known_size=size,
        )

    def swipe_at_screen_size(
        self, x1: int, y1: int, x2: int, y2: int, duration_ms: int, size: ScreenSize, *,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        self._bound_cancel(should_cancel)
        self._validate_bound_points(size, (x1, y1), (x2, y2))
        if type(duration_ms) is not int or not 1 <= duration_ms <= 10_000:
            raise ValueError("手势时长必须在 1 到 10000 毫秒之间")
        native = self._bound_native_method("swipe_at_screen_size")
        self._bound_cancel(should_cancel)
        if native is None:
            self._legacy_bound_check(size, should_cancel)
            self.swipe(x1, y1, x2, y2, duration_ms)
            return
        timestamp_ns = time.monotonic_ns()
        self._bound_result(native(
            self.serial, x1, y1, x2, y2, duration_ms, size.width, size.height,
        ))
        self._record_swipe(
            x1, y1, x2, y2, duration_ms, timestamp_ns, known_size=size,
        )

    @staticmethod
    def _validate_bound_points(size: ScreenSize, *points: tuple[int, int]) -> None:
        if not isinstance(size, ScreenSize):
            raise TypeError("预期屏幕尺寸必须为 ScreenSize")
        if any(
            type(x) is not int or type(y) is not int
            or not (0 <= x < size.width and 0 <= y < size.height)
            for x, y in points
        ):
            raise ValueError("旧坐标不属于预期屏幕范围")

    def supported_keycodes(self) -> tuple[str, ...] | None:
        provider = getattr(self.bridge, "supported_keycodes", None)
        if not callable(provider):
            return None
        values = provider(self.serial)
        if values is None:
            return None
        # Chaquopy may expose a Java List as an iterable proxy, not a
        # Python list. Consume a bounded ordered sequence, never mapping keys.
        if isinstance(values, (str, bytes, bytearray, Mapping, Set)):
            raise TypeError("Android 按键桥接必须返回字符串序列或 None")
        try:
            result = tuple(islice(iter(values), 513))
        except TypeError as error:
            raise TypeError("Android 按键桥接必须返回字符串序列或 None") from error
        if len(result) > 512:
            raise TypeError("Android 按键桥接返回的按键数量超过限制")
        if (
            any(
                not isinstance(value, str)
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", value)
                for value in result
            )
            or len({value.upper() for value in result}) != len(result)
        ):
            raise TypeError("Android 按键桥接返回了无效或重复的按键名称")
        return tuple(value.upper() for value in result)

    def press(self, keycode: str) -> None:
        timestamp_ns = time.monotonic_ns()
        self.bridge.press(self.serial, keycode)
        self._record_operation(RecordedAction.PRESS, {"keycode": keycode}, timestamp_ns)

    def text_input_semantics(self) -> str:
        """Android ACTION_SET_TEXT replaces the focused node's entire text."""
        return "replace_focused_text"

    def text(self, value: str) -> None:
        timestamp_ns = time.monotonic_ns()
        self.bridge.text(self.serial, value)
        self._record_operation(RecordedAction.TEXT, {"value": value}, timestamp_ns)

    def start_recording(self) -> str:
        """Start recording successful operations issued through this backend."""
        if self._export_pending:
            raise RuntimeError("上次录制结果尚待确认，请先停止并查看录制结果")
        size = self.screen_size()
        orientation = "portrait" if size.is_portrait else "landscape"
        session_id = self.recorder.start(self.serial, size.width, size.height, orientation)
        self.recording_error = None
        self._recording_host_closed = False
        return session_id

    def pause_recording(self) -> None:
        self.recorder.pause()

    def resume_recording(self) -> None:
        size = self.screen_size()
        orientation = "portrait" if size.is_portrait else "landscape"
        snapshot = self.recorder.snapshot()
        if (
            snapshot.device_serial != self.serial
            or snapshot.screen_width != size.width
            or snapshot.screen_height != size.height
            or snapshot.orientation != orientation
        ):
            self.recorder.stop()
            self.recording_error = "设备屏幕尺寸或方向已变化，录制已自动停止"
            self._export_pending = True
            raise RuntimeError(self.recording_error)
        self.recorder.resume()

    def stop_recording(self) -> RecordingSnapshot:
        return self.recorder.stop()

    def stop_recording_json(self, name: str = "录制脚本") -> str:
        # Legacy callers expect an ordinary complete script, not a silently
        # truncated recording. Interrupted results require explicit review.
        if self._export_pending and (
            self.recording_error is not None or self._pending_report is not None
        ):
            raise RuntimeError("录制结果需要人工复核，请使用 stop_recording_report")
        report = self.stop_recording_report(name)
        self.acknowledge_recording_report(report.session_id)
        return report.script_json

    def finalize_recording_host(self) -> None:
        """Freeze this retiring host's recording without exporting or deleting its events."""
        if self.recorder.state in {"recording", "paused"}:
            self.recorder.stop()
            self.recording_error = "录制所属界面已关闭"
            self._recording_host_closed = True
            self._export_pending = True

    def stop_recording_report(self, name: str = "录制脚本") -> AndroidRecordingExport:
        """Freeze prior successful events for explicit review; never replay them."""
        if self._pending_report is not None:
            return self._pending_report
        if self.recorder.state in {"recording", "paused"}:
            self.recorder.stop()
            self._export_pending = True
        if self.recorder.state != "stopped" or not self._export_pending:
            raise RuntimeError("当前没有可查看的录制结果")
        if not isinstance(name, str) or not name.strip() or len(name) > 256:
            raise ValueError("录制名称必须为 1 到 256 字符的非空字符串")
        snapshot = self.recorder.snapshot()
        script_json = self.recorder.to_script_json(name)
        reason = None
        if self._recording_host_closed:
            reason = "录制所属界面已关闭，仅保留此前成功记录的动作，请人工检查。"
        elif self.recording_error is not None:
            reason = "录制因设备状态或时间线变化提前停止，仅保留此前成功记录的动作，请人工检查。"
        self._pending_report = AndroidRecordingExport(
            snapshot.session_id, name, script_json, reason,
        )
        return self._pending_report

    def acknowledge_recording_report(self, session_id: str) -> None:
        """Release only the exact reviewed result after the user loads or discards it."""
        if self._pending_report is None or self._pending_report.session_id != session_id:
            raise RuntimeError("录制结果身份已变化，请重新查看")
        self._pending_report = None
        self._export_pending = False

    def _record_operation(
        self, action: RecordedAction, params: dict[str, object], timestamp_ns: int, *,
        known_size: ScreenSize | None = None,
    ) -> None:
        if self.recorder.state != "recording":
            return
        try:
            size = known_size if known_size is not None else self.screen_size()
            orientation = "portrait" if size.is_portrait else "landscape"
            self.recorder.record(
                action, params, device_serial=self.serial,
                screen_width=size.width, screen_height=size.height,
                orientation=orientation, timestamp_ns=timestamp_ns,
            )
        except (TypeError, ValueError, RuntimeError) as error:
            if self.recorder.state in {"recording", "paused"}:
                self.recorder.stop()
            self.recording_error = f"录制已自动停止：{error}"
            self._export_pending = True

    def screenshot(self) -> bytes:
        image = _android_bridge_bytes(
            self.bridge.screenshot(self.serial),
            max_bytes=64 * 1024 * 1024, label="Android 屏幕桥接 PNG 字节",
        )
        try:
            width, height = validate_png_payload(image)
            _validate_image_dimensions(width, height, "Android 屏幕截图")
        except (TypeError, ValueError) as error:
            raise ValueError("Android 屏幕桥接必须返回完整有效的 PNG 图片") from error
        return image

    def recognize_text(
        self,
        *,
        language: str = "zh",
        region: tuple[int, int, int, int] | None = None,
        min_confidence: float = 0.0,
        max_results: int = 100,
    ) -> list[TextMatch]:
        if language not in {"zh", "zh-CN", "chi_sim", "chi_sim+eng", "eng"}:
            raise ValueError("Android 内置 OCR 当前支持中文和拉丁文字")
        if (
            isinstance(min_confidence, bool)
            or not isinstance(min_confidence, (int, float))
            or not math.isfinite(min_confidence)
            or not 0 <= min_confidence <= 100
        ):
            raise ValueError("OCR 最低置信度必须在 0～100 之间")
        if (
            isinstance(max_results, bool)
            or not isinstance(max_results, int)
            or not 1 <= max_results <= 500
        ):
            raise ValueError("OCR 最大结果数必须在 1 到 500 之间")
        if min_confidence != 0:
            raise ValueError("Android ML Kit 当前不提供置信度，min_confidence 必须为 0")
        bounds = self._region_args(region)
        result = self.bridge.recognize_text(
            self.serial, language, max_results, *bounds
        )
        payload = _decode_native_vision(result, "OCR ")
        if (
            not isinstance(payload, dict)
            or payload.get("status") != "recognized"
            or not isinstance(payload.get("items"), list)
            or type(payload.get("width")) is not int
            or type(payload.get("height")) is not int
            or payload["width"] <= 0
            or payload["height"] <= 0
            or payload.get("language") != language
            or type(payload.get("count")) is not int
            or payload["count"] != len(payload["items"])
            or payload["count"] > max_results
        ):
            raise ValueError("Android OCR 返回了无效识别结果")
        if "truncated" in payload and (
            type(payload["truncated"]) is not bool
            or (payload["truncated"] and payload["count"] != max_results)
        ):
            raise ValueError("Android OCR 原生截断标记无效")
        captured_at = payload.get("captured_at")
        if captured_at is not None and (
            isinstance(captured_at, bool)
            or not isinstance(captured_at, (int, float))
            or not math.isfinite(captured_at)
            or captured_at < 0
        ):
            raise ValueError("Android OCR 采集时间戳无效")
        fingerprint = payload.get("image_sha256")
        if (
            not isinstance(fingerprint, str)
            or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)
        ):
            raise ValueError("Android OCR 缺少有效截图指纹")
        width, height = payload["width"], payload["height"]
        screen = self.screen_size()
        if (width, height) != (screen.width, screen.height):
            raise ValueError("Android OCR 截图尺寸与设备逻辑屏幕尺寸不一致")
        if region is not None:
            x0, y0, rw, rh = bounds
        else:
            x0, y0, rw, rh = 0, 0, width, height
        output: list[TextMatch] = []
        for item in payload["items"]:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("text"), str)
                or not item["text"].strip()
                or any(
                    type(item.get(key)) is not int
                    for key in ("x", "y", "width", "height")
                )
            ):
                raise ValueError("Android OCR 文字记录无效")
            try:
                item["text"].encode("utf-8")
            except UnicodeEncodeError as error:
                raise ValueError("Android OCR 文字记录无效") from error
            x, y, box_width, box_height = (
                item["x"], item["y"], item["width"], item["height"]
            )
            if (
                x < 0 or y < 0 or box_width <= 0 or box_height <= 0
                or x > width or y > height
                or box_width > width - x or box_height > height - y
            ):
                raise ValueError("Android OCR 坐标超出截图范围")
            if not (
                x0 <= x + box_width // 2 < x0 + rw
                and y0 <= y + box_height // 2 < y0 + rh
            ):
                continue
            # ML Kit bridge currently provides no per-line confidence.
            output.append(
                TextMatch(
                    text=item["text"],
                    x=x,
                    y=y,
                    width=box_width,
                    height=box_height,
                    confidence=None,
                    frame_sha256=fingerprint,
                    frame_sequence=None,
                    captured_at=float(captured_at) if captured_at is not None else None,
                )
            )
            if len(output) >= max_results:
                break
        if payload.get("truncated") and len(output) != payload["count"]:
            raise ValueError("Android OCR 截断结果与请求区域不一致，无法确认完整性")
        return output

    def _region_args(
        self, region: tuple[int, int, int, int] | None
    ) -> tuple[int, int, int, int]:
        if region is None:
            return (-1, -1, -1, -1)
        if (
            not isinstance(region, tuple)
            or len(region) != 4
            or any(type(value) is not int for value in region)
        ):
            raise ValueError("搜索区域必须是 (x, y, width, height) 整数元组")
        x, y, width, height = region
        size = self.screen_size()
        if (
            x < 0 or y < 0 or width <= 0 or height <= 0
            or x > size.width or y > size.height
            or width > size.width - x or height > size.height - y
        ):
            raise ValueError("搜索区域超出屏幕范围或尺寸无效")
        return region

    def find_color(
        self,
        target_rgb: tuple[int, int, int],
        *,
        tolerance: int = 0,
        region: tuple[int, int, int, int] | None = None,
        max_results: int = 100,
        mode: str = "channel",
    ) -> list[ColorMatch]:
        if mode not in ("channel", "euclidean"):
            raise ValueError("找色模式必须是 channel 或 euclidean")
        max_tolerance = 255 if mode == "channel" else 442
        if (
            not isinstance(target_rgb, tuple)
            or len(target_rgb) != 3
            or any(type(channel) is not int or not 0 <= channel <= 255 for channel in target_rgb)
        ):
            raise ValueError("目标颜色必须是 0～255 整数组成的 RGB 三元组")
        if (
            isinstance(tolerance, bool)
            or not isinstance(tolerance, int)
            or not 0 <= tolerance <= max_tolerance
        ):
            raise ValueError(f"当前找色模式的容差必须是 0～{max_tolerance} 的整数")
        if (
            isinstance(max_results, bool)
            or not isinstance(max_results, int)
            or not 1 <= max_results <= 5000
        ):
            raise ValueError("最大结果数必须是 1 到 5000 之间的整数")
        bounds = self._region_args(region)
        result = self.bridge.find_color(
            self.serial, *target_rgb, tolerance, max_results, *bounds, mode
        )
        payload = _decode_native_vision(result, "找色")
        self._validate_vision_payload(payload, "找色", max_results)
        width, height = payload["width"], payload["height"]
        fingerprint = payload.get("image_sha256")
        if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise ValueError("Android 找色缺少有效截图指纹")
        output = []
        for item in payload["matches"]:
            if (
                not isinstance(item, dict)
                or any(type(item.get(key)) is not int for key in ("x", "y", "r", "g", "b"))
                or not (0 <= item["x"] < width and 0 <= item["y"] < height)
                or any(not 0 <= item[key] <= 255 for key in ("r", "g", "b"))
            ):
                raise ValueError("Android 找色坐标或颜色值无效")
            if region is not None:
                rx, ry, rw, rh = bounds
                if not (rx <= item["x"] < rx + rw and ry <= item["y"] < ry + rh):
                    raise ValueError("Android 找色结果超出请求搜索区域")
            actual = (item["r"], item["g"], item["b"])
            deltas = [abs(value - target) for value, target in zip(actual, target_rgb, strict=True)]
            if (
                (mode == "channel" and max(deltas) > tolerance)
                or (mode == "euclidean" and sum(delta * delta for delta in deltas) > tolerance ** 2)
            ):
                raise ValueError("Android 找色结果不满足请求的颜色容差")
            output.append(ColorMatch(item["x"], item["y"], actual, fingerprint))
        return output

    def find_image(
        self,
        template: bytes,
        *,
        threshold: float = 0.90,
        region: tuple[int, int, int, int] | None = None,
        max_results: int = 20,
        scales: tuple[float, ...] = (1.0,),
    ) -> list[ImageMatch]:
        try:
            validate_android_template(template)
        except (TypeError, ValueError) as error:
            raise ValueError("找图模板必须是完整有效的 PNG、JPEG、BMP 或静态 WebP 图片") from error
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not 0.0 <= threshold <= 1.0
        ):
            raise ValueError("模板相似度阈值必须在 0 到 1 之间")
        if (
            isinstance(max_results, bool)
            or not isinstance(max_results, int)
            or not 1 <= max_results <= 20
        ):
            raise ValueError("找图结果数量必须在 1 到 20 之间")
        if (
            not isinstance(scales, tuple)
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
            raise ValueError("多尺度参数必须是 1～15 个 0.25～4.0 之间的有限数值元组")
        bounds = self._region_args(region)
        payload = _decode_native_vision(
            self.bridge.find_image(
                self.serial, template, float(threshold), max_results, *bounds,
                list(dict.fromkeys(float(scale) for scale in scales)),
            ),
            "找图",
        )
        self._validate_vision_payload(payload, "找图", max_results)
        width, height = payload["width"], payload["height"]
        fingerprint = payload.get("image_sha256")
        if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise ValueError("Android 找图缺少有效截图指纹")
        output = []
        for item in payload["matches"]:
            if (
                not isinstance(item, dict)
                or any(type(item.get(key)) is not int for key in ("x", "y", "width", "height"))
                or item["x"] < 0 or item["y"] < 0
                or item["width"] <= 0 or item["height"] <= 0
                or item["x"] + item["width"] > width
                or item["y"] + item["height"] > height
                or not isinstance(item.get("score"), (int, float))
                or isinstance(item.get("score"), bool)
                or not 0.0 <= item["score"] <= 1.0
            ):
                raise ValueError("Android 找图坐标或相似度无效")
            if region is not None:
                rx, ry, rw, rh = bounds
                if (
                    item["x"] < rx or item["y"] < ry
                    or item["x"] + item["width"] > rx + rw
                    or item["y"] + item["height"] > ry + rh
                ):
                    raise ValueError("Android 找图结果超出请求搜索区域")
            if item["score"] < threshold:
                raise ValueError("Android 找图结果低于请求相似度阈值")
            output.append(
                ImageMatch(
                    item["x"], item["y"], item["width"], item["height"],
                    float(item["score"]), fingerprint,
                )
            )
        return output

    def _validate_vision_payload(
        self, payload: object, label: str, max_results: int
    ) -> None:
        if (
            not isinstance(payload, dict)
            or payload.get("status") != "completed"
            or not isinstance(payload.get("matches"), list)
            or type(payload.get("count")) is not int
            or payload["count"] != len(payload["matches"])
            or payload["count"] > max_results
            or type(payload.get("width")) is not int
            or type(payload.get("height")) is not int
            or payload["width"] <= 0
            or payload["height"] <= 0
        ):
            raise ValueError(f"Android {label}返回了无效结果")
        screen = self.screen_size()
        if (payload["width"], payload["height"]) != (screen.width, screen.height):
            raise ValueError(f"Android {label}截图尺寸与设备逻辑屏幕尺寸不一致")

    def screen_size(self) -> ScreenSize:
        dimensions = self.bridge.screen_size(self.serial)
        if isinstance(dimensions, (str, bytes, bytearray, Mapping, Set)):
            raise TypeError("Android 屏幕桥接必须返回包含宽度和高度的整数序列")
        try:
            # Read two values plus one sentinel; a malformed/unbounded bridge
            # iterable must not consume arbitrary memory or stall on expansion.
            values = tuple(islice(iter(dimensions), 3))
        except TypeError as error:
            raise TypeError("Android 屏幕桥接必须返回包含宽度和高度的整数序列") from error
        if (
            len(values) != 2
            or any(
                isinstance(value, bool) or not isinstance(value, int)
                for value in values
            )
        ):
            raise TypeError("Android 屏幕桥接必须返回 (宽度, 高度) 整数序列")
        return ScreenSize(*values)

    def is_app_installed(self, package_name: str) -> bool:
        installed = self.bridge.is_app_installed(self.serial, package_name)
        if type(installed) is not bool:
            raise TypeError("Android 应用安装状态必须是布尔值")
        return installed

    def launch_app(self, package_name: str) -> str:
        receipt = self.bridge.launch_app(self.serial, package_name)
        if not isinstance(receipt, str) or not receipt.strip():
            raise ValueError("Android 应用启动回执无效；实际效果未知，请核对设备")
        return receipt

    def stop_app(self, package_name: str) -> None:
        if not self.capabilities()["stop_app"]:
            raise NotImplementedError(
                "Android 普通应用不能通过当前无障碍桥接强制停止其他应用"
            )
        self.bridge.stop_app(self.serial, package_name)

    def capabilities(self) -> dict[str, bool]:
        return {
            "tap": True,
            "swipe": True,
            "press": True,
            "text": True,
            "screenshot": True,
            "screen_size": True,
            "is_app_installed": True,
            "launch_app": True,
            "stop_app": False,
            "recording": True,
            "native_ocr": True,
            "native_find_color": True,
            "native_find_image": True,
        }
