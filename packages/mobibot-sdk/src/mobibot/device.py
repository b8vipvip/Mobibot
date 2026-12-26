"""面向脚本作者的手机自动化高层接口。"""

from __future__ import annotations

import math
import re
import struct
import time
from collections.abc import Callable, Iterator, Mapping
from itertools import islice
from threading import TIMEOUT_MAX

from .adb import AdbClient
from .adb_backend import AdbBackend
from .backend import DeviceBackend
from .errors import (
    AppNotFoundError,
    ScreenCaptureError,
    ScreenSizeChangedError,
    ScriptCancelledError,
)
from .models import ScreenFrame, ScreenSize


class Phone:
    def __init__(self, adb: AdbClient, serial: str) -> None:
        backend = AdbBackend(adb, serial)
        self.backend: DeviceBackend = backend
        self.serial = serial
        self._ensure_ready()
        # Expose the same confirmed ADB client used by the backend, rather
        # than leaving a serial-only convenience handle after binding.
        self.adb: AdbClient | None = backend.adb

    @classmethod
    def from_backend(cls, backend: DeviceBackend) -> Phone:
        """从平台原生后端创建 Phone，例如 Android Kotlin/Python 桥接后端。"""
        instance = cls.__new__(cls)
        instance.adb = None
        instance.backend = backend
        instance.serial = backend.serial
        instance._ensure_ready()
        return instance

    def _ensure_ready(self) -> None:
        self.backend.ensure_ready()

    def capabilities(self) -> dict[str, bool]:
        """返回当前平台后端明确声明的能力；不以可调用方法推断系统权限。"""
        provider = getattr(self.backend, "capabilities", None)
        if not callable(provider):
            # 兼容早期第三方 DeviceBackend：协议要求的基础操作可用，
            # 可选能力默认关闭，避免旧后端升级后突然失效。
            return {
                "tap": True,
                "swipe": True,
                "press": True,
                "text": True,
                "screenshot": True,
                "screen_size": True,
                "is_app_installed": True,
                "launch_app": True,
                "stop_app": True,
                "recording": False,
                "native_ocr": False,
                "native_find_color": False,
                "native_find_image": False,
            }
        capabilities = provider()
        if (
            not isinstance(capabilities, dict)
            or any(not isinstance(key, str) or type(value) is not bool
                   for key, value in capabilities.items())
        ):
            raise TypeError("设备后端能力清单必须是字符串到布尔值的字典")
        return dict(capabilities)

    @staticmethod
    def _check_cancel(should_cancel: Callable[[], bool] | None) -> None:
        if should_cancel is not None and should_cancel():
            raise ScriptCancelledError("设备操作发送前已取消")

    def tap(
        self, x: int, y: int, *, should_cancel: Callable[[], bool] | None = None
    ) -> None:
        self._tap_checked(x, y, should_cancel=should_cancel)

    def tap_at_screen_size(
        self, x: int, y: int, expected_size: ScreenSize, *,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """Send a coordinate only if its exact logical display size is still current."""
        if not isinstance(expected_size, ScreenSize):
            raise TypeError("预期屏幕尺寸必须为 ScreenSize")
        self._tap_checked(x, y, expected_size=expected_size, should_cancel=should_cancel)

    def _tap_checked(
        self, x: int, y: int, *,
        should_cancel: Callable[[], bool] | None = None,
        expected_size: ScreenSize | None = None,
        size_change_message: str | None = None,
    ) -> ScreenSize:
        self._check_cancel(should_cancel)
        size = self._validate_points(
            (x, y), expected_size=expected_size, size_change_message=size_change_message,
        )
        self._check_cancel(should_cancel)
        # An explicitly implemented backend capability can carry the coordinate
        # identity into its native input layer. Legacy backends retain the SDK fence.
        bound_tap = getattr(type(self.backend), "tap_at_screen_size", None)
        if expected_size is not None and callable(bound_tap):
            try:
                bound_tap(self.backend, x, y, size, should_cancel=should_cancel)
            except ScreenSizeChangedError as exc:
                if size_change_message is not None:
                    raise ScreenSizeChangedError(size_change_message) from exc
                raise
        else:
            self.backend.tap(x, y)
        return size

    def double_tap(
        self, x: int, y: int, *, interval: float = 0.1,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """在指定坐标双击；interval 为两次点击之间的秒数。"""
        if (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float))
            or not math.isfinite(interval)
        ):
            raise TypeError("双击间隔必须是有限数字")
        if interval < 0.05 or interval > 1.0:
            raise ValueError("双击间隔必须在 0.05～1.0 秒之间")
        size = self._tap_checked(x, y, should_cancel=should_cancel)
        if should_cancel is None:
            time.sleep(float(interval))
            self._tap_checked(
                x, y, expected_size=size,
                size_change_message=(
                    "双击第一次点击可能已产生设备效果；"
                    "屏幕尺寸已变化，第二次点击未发送。"
                ),
            )
            return
        deadline = time.monotonic() + interval
        while True:
            if should_cancel():
                raise ScriptCancelledError(
                    "双击在第一次点击后取消，可能已有部分操作",
                    partial_effect_possible=True,
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.05, remaining))
        try:
            self._tap_checked(
                x, y, should_cancel=should_cancel, expected_size=size,
                size_change_message=(
                    "双击第一次点击可能已产生设备效果；"
                    "屏幕尺寸已变化，第二次点击未发送。"
                ),
            )
        except ScriptCancelledError as exc:
            raise ScriptCancelledError(
                "双击在第一次点击后取消，可能已有部分操作",
                partial_effect_possible=True,
            ) from exc

    def swipe(
        self, x1: int, y1: int, x2: int, y2: int, *, duration: float = 0.3,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        self._swipe_checked(
            x1, y1, x2, y2, duration=duration, should_cancel=should_cancel,
        )

    def swipe_at_screen_size(
        self, x1: int, y1: int, x2: int, y2: int, expected_size: ScreenSize, *,
        duration: float = 0.3, should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """仅在坐标来源对应的逻辑屏幕尺寸仍匹配时发送滑动。"""
        if not isinstance(expected_size, ScreenSize):
            raise TypeError("预期屏幕尺寸必须为 ScreenSize")
        self._swipe_checked(
            x1, y1, x2, y2, duration=duration, expected_size=expected_size,
            should_cancel=should_cancel,
        )

    def _swipe_checked(
        self, x1: int, y1: int, x2: int, y2: int, *, duration: float,
        expected_size: ScreenSize | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        duration_ms = self._duration_ms(duration, "滑动时长")
        self._check_cancel(should_cancel)
        size = self._validate_points(
            (x1, y1), (x2, y2), expected_size=expected_size,
            size_change_message="设备逻辑屏幕尺寸已改变，已阻止旧坐标滑动。",
        )
        self._check_cancel(should_cancel)
        bound_swipe = getattr(type(self.backend), "swipe_at_screen_size", None)
        if expected_size is not None and callable(bound_swipe):
            bound_swipe(
                self.backend, x1, y1, x2, y2, duration_ms, size,
                should_cancel=should_cancel,
            )
        else:
            self.backend.swipe(x1, y1, x2, y2, duration_ms)

    def long_press(
        self, x: int, y: int, *, duration: float = 1.0,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """在指定屏幕坐标长按；具体手势由当前设备后端实现。"""
        duration_ms = self._duration_ms(duration, "长按时长")
        self._check_cancel(should_cancel)
        self._validate_points((x, y))
        self._check_cancel(should_cancel)
        self.backend.swipe(x, y, x, y, duration_ms)

    def drag(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        *,
        duration: float = 0.5,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """从起点拖动到终点；坐标使用设备当前逻辑屏幕像素。"""
        if should_cancel is None:
            self.swipe(x1, y1, x2, y2, duration=duration)
        else:
            self.swipe(x1, y1, x2, y2, duration=duration, should_cancel=should_cancel)

    def supported_keycodes(self) -> frozenset[str] | None:
        """返回规范化的后端按键 allowlist；None 表示不声明封闭集合。

        None 不代表所有 Android keycode 都可用，只表示该后端不提供
        有限 allowlist，最终仍由设备系统决定是否接受。
        """
        provider = getattr(self.backend, "supported_keycodes", None)
        if not callable(provider):
            return None
        values = provider()
        if values is None:
            return None
        if isinstance(values, (str, bytes, bytearray, Mapping)):
            raise TypeError("设备后端按键能力必须是字符串集合或 None")
        try:
            items = tuple(islice(iter(values), 513))
        except TypeError as error:
            raise TypeError("设备后端按键能力必须是可迭代字符串集合或 None") from error
        if len(items) > 512:
            raise TypeError("设备后端按键能力数量超过限制")
        if any(
            not isinstance(value, str)
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", value)
            for value in items
        ):
            raise TypeError("设备后端按键能力只能包含有效的按键名称字符串")
        normalized = tuple(value.upper() for value in items)
        if len(set(normalized)) != len(normalized):
            raise TypeError("设备后端按键能力不能包含重复名称")
        return frozenset(normalized)

    def press(
        self, keycode: str, *, should_cancel: Callable[[], bool] | None = None
    ) -> None:
        if not isinstance(keycode, str):
            raise TypeError("按键名称必须是字符串")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", keycode):
            raise ValueError("按键名称格式不正确")
        supported = self.supported_keycodes()
        if supported is not None:
            normalized = keycode.upper()
            canonical = (
                normalized
                if normalized.startswith("KEYCODE_")
                else f"KEYCODE_{normalized}"
            )
            if normalized not in supported and canonical not in supported:
                available = "、".join(sorted(supported))
                raise ValueError(
                    f"当前设备后端不支持按键 {keycode}；"
                    f"可用按键：{available or '无'}"
                )
        self._check_cancel(should_cancel)
        self.backend.press(keycode)

    def text_input_semantics(self) -> str | None:
        """查询文本输入方式；None 表示旧版或自定义后端未声明语义。

        insert_at_cursor：在当前光标/选区位置输入；
        replace_focused_text：替换当前焦点输入控件的全部文本。
        """
        provider = getattr(self.backend, "text_input_semantics", None)
        if not callable(provider):
            return None
        semantics = provider()
        if semantics is None:
            return None
        if not isinstance(semantics, str):
            raise TypeError("设备后端文本输入语义必须是字符串或 None")
        if semantics not in ("insert_at_cursor", "replace_focused_text"):
            raise TypeError("设备后端文本输入语义必须是受支持的标识或 None")
        return semantics

    def text(
        self, value: str, *, should_cancel: Callable[[], bool] | None = None
    ) -> None:
        if not isinstance(value, str):
            raise TypeError("输入内容必须是字符串")
        self._check_cancel(should_cancel)
        self.backend.text(value)

    def start_recording(self) -> str:
        """开始录制当前设备上由 Mobibot 下发的操作。"""
        start = getattr(self.backend, "start_recording", None)
        if not callable(start):
            raise RuntimeError("当前设备后端尚不支持操作录制")
        session_id = start()
        if not isinstance(session_id, str):
            raise TypeError("录制后端必须返回字符串会话 ID")
        return session_id

    def pause_recording(self) -> None:
        """暂停记录；暂停期间的设备操作不会写入录制事件。"""
        pause = getattr(self.backend, "pause_recording", None)
        if not callable(pause):
            raise RuntimeError("当前设备后端尚不支持操作录制")
        pause()

    def resume_recording(self) -> None:
        """继续录制；设备尺寸或方向变化时拒绝跨坐标空间续录。"""
        resume = getattr(self.backend, "resume_recording", None)
        if not callable(resume):
            raise RuntimeError("当前设备后端尚不支持操作录制")
        resume()

    def stop_recording_json(self, name: str = "录制脚本") -> str:
        """停止录制并返回可编辑 Mobibot JSON 脚本，不会执行脚本。"""
        stop = getattr(self.backend, "stop_recording_json", None)
        if not callable(stop):
            raise RuntimeError("当前设备后端尚不支持操作录制")
        script_json = stop(name)
        if not isinstance(script_json, str):
            raise TypeError("录制后端必须返回 JSON 字符串")
        return script_json

    def screenshot(self) -> bytes:
        return self.backend.screenshot()

    def iter_screenshots(
        self, *, fps: float = 5.0, max_frames: int | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> Iterator[ScreenFrame]:
        """按指定帧率持续采集屏幕，关闭迭代器或请求协作取消即可停止。

        可选 should_cancel 在等待、采集前及采集后检查；不能强制中断
        已经开始的底层截图，但取消后不会继续发布迟到帧。

        ADB screencap 属于轮询式采集，不是视频编码流；帧率受设备、
        USB/网络 ADB 和主机性能影响。fps 上限为 30，避免无意中压垮设备。
        """
        if isinstance(fps, bool) or not isinstance(fps, (int, float)):
            raise TypeError("采集帧率必须是数字")
        if fps <= 0 or fps > 30 or not math.isfinite(fps):
            raise ValueError("采集帧率必须大于 0 且不超过 30 FPS")
        if max_frames is not None and (
            not isinstance(max_frames, int)
            or isinstance(max_frames, bool)
            or max_frames < 1
        ):
            raise ValueError("最大帧数必须是大于 0 的整数")

        if should_cancel is not None and not callable(should_cancel):
            raise TypeError("截图取消检查必须为可调用对象")

        interval = 1.0 / fps
        if not math.isfinite(interval) or interval > TIMEOUT_MAX:
            raise ValueError("采集帧率过低，等待间隔超出可表示范围")
        next_capture = time.monotonic()
        sequence = 0
        stale_frames = 0
        while max_frames is None or sequence < max_frames:
            if should_cancel is not None and should_cancel():
                return
            delay = next_capture - time.monotonic()
            if should_cancel is None:
                if delay > 0:
                    time.sleep(delay)
            else:
                while delay > 0:
                    time.sleep(min(0.05, delay))
                    if should_cancel():
                        return
                    delay = next_capture - time.monotonic()
                if should_cancel():
                    return

            try:
                png = self.screenshot()
            except Exception:
                if should_cancel is not None and should_cancel():
                    # A requested stop can arrive while the transport is waiting.
                    # No frame exists to publish; only uncancelled failures escape.
                    return
                raise
            captured_at = time.time()
            if should_cancel is not None and should_cancel():
                return
            try:
                if not isinstance(png, bytes) or len(png) < 24:
                    raise ValueError("PNG 图像数据不完整")
                # The header only supplies candidate dimensions. ScreenFrame verifies
                # the complete PNG once; the same immutable object is later yielded.
                width, height = struct.unpack_from(">II", png, 16)
                frame = ScreenFrame(sequence + 1, captured_at, width, height, png)
            except (TypeError, ValueError) as error:
                raise ScreenCaptureError("设备返回的 PNG 图像不完整或无效") from error

            # A rotation/display-mode change can occur between capture and
            # metadata reads. Never publish a frame whose coordinate space is
            # stale relative to the device's current logical display.
            try:
                size = self.screen_size()
            except Exception:
                if should_cancel is not None and should_cancel():
                    return
                raise
            if should_cancel is not None and should_cancel():
                return
            if (width, height) != (size.width, size.height):
                stale_frames += 1
                if stale_frames >= 3:
                    raise ScreenCaptureError(
                        "连续 3 帧截图尺寸与当前逻辑屏幕尺寸不一致；请检查设备显示状态"
                    )
                # A rotation may rebuild the capture surface asynchronously.
                # Drop the stale frame and retry at the requested cadence.
                next_capture = max(
                    next_capture + interval,
                    time.monotonic() + interval,
                )
                continue

            stale_frames = 0
            sequence += 1
            yield frame
            next_capture = max(next_capture + interval, time.monotonic())

    def screen_size(self) -> ScreenSize:
        """读取 Android 当前方向的逻辑显示尺寸。"""
        return self.backend.screen_size()

    def is_app_installed(self, package_name: str) -> bool:
        """检查应用包是否安装；不会启动或修改目标应用。"""
        self._validate_package_name(package_name)
        return self.backend.is_app_installed(package_name)

    def launch_app(self, package_name: str) -> str:
        """启动应用的 Launcher 入口，返回 Android monkey 命令输出。"""
        self._validate_package_name(package_name)
        if not self.is_app_installed(package_name):
            raise AppNotFoundError(f"设备 {self.serial} 未安装应用：{package_name}")
        return self.backend.launch_app(package_name)

    def stop_app(self, package_name: str) -> None:
        """强制停止指定应用；不会清除应用数据。"""
        self._validate_package_name(package_name)
        if not self.is_app_installed(package_name):
            raise AppNotFoundError(f"设备 {self.serial} 未安装应用：{package_name}")
        self.backend.stop_app(package_name)

    @staticmethod
    def _validate_package_name(package_name: str) -> None:
        if not isinstance(package_name, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+",
            package_name,
        ):
            raise ValueError("Android 应用包名格式不正确")

    @staticmethod
    def _duration_ms(duration: float, label: str) -> int:
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
        ):
            raise TypeError(f"{label}必须是有限数字")
        if duration <= 0:
            raise ValueError(f"{label}必须大于 0")
        if duration > 10.0:
            raise ValueError(f"{label}不能超过 10 秒（Android 手势上限为 10000 毫秒）")
        return max(1, round(duration * 1000))

    def _validate_points(
        self, *points: tuple[int, int], expected_size: ScreenSize | None = None,
        size_change_message: str | None = None,
    ) -> ScreenSize:
        """Validate a gesture against one fresh logical-screen measurement.

        Do not cache dimensions: rotation, display mode changes and foldable
        posture changes can invalidate the previous coordinate space.
        """
        for x, y in points:
            if (
                not isinstance(x, int)
                or isinstance(x, bool)
                or not isinstance(y, int)
                or isinstance(y, bool)
            ):
                raise TypeError("屏幕坐标必须是整数")
            if x < 0 or y < 0:
                raise ValueError("屏幕坐标不能为负数")

        size = self.screen_size()
        if not isinstance(size, ScreenSize):
            raise TypeError("设备后端必须返回有效的 ScreenSize 屏幕尺寸")
        if expected_size is not None and size != expected_size:
            raise ScreenSizeChangedError(
                size_change_message or "设备逻辑屏幕尺寸已改变，已阻止旧坐标点击。"
            )
        for x, y in points:
            if x >= size.width or y >= size.height:
                raise ValueError(
                    f"屏幕坐标超出当前屏幕范围：({x}, {y})，"
                    f"屏幕尺寸：{size.width}x{size.height}"
                )
        return size
