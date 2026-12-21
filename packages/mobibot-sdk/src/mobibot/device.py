"""面向脚本作者的手机自动化高层接口。"""

import math
import re
import struct
import time
from collections.abc import Iterator
from urllib.parse import quote

from .adb import AdbClient
from .errors import (
    AppNotFoundError,
    DeviceInfoError,
    DeviceNotFoundError,
    ScreenCaptureError,
)
from .models import DeviceState, ScreenFrame, ScreenSize


class Phone:
    def __init__(self, adb: AdbClient, serial: str) -> None:
        self.adb = adb
        self.serial = serial
        self._ensure_ready()

    def _ensure_ready(self) -> None:
        devices = {item.serial: item for item in self.adb.list_devices()}
        info = devices.get(self.serial)
        if info is None or info.state is not DeviceState.DEVICE:
            state = info.state.value if info else "未发现"
            raise DeviceNotFoundError(f"设备 {self.serial} 当前不可操作，状态：{state}")

    def tap(self, x: int, y: int) -> None:
        self._validate_point(x, y)
        self.adb.shell(self.serial, "input", "tap", str(x), str(y))

    def swipe(
        self, x1: int, y1: int, x2: int, y2: int, *, duration: float = 0.3
    ) -> None:
        self._validate_point(x1, y1)
        self._validate_point(x2, y2)
        duration_ms = self._duration_ms(duration, "滑动时长")
        self.adb.shell(
            self.serial,
            "input",
            "swipe",
            str(x1),
            str(y1),
            str(x2),
            str(y2),
            str(duration_ms),
        )

    def long_press(self, x: int, y: int, *, duration: float = 1.0) -> None:
        """在指定屏幕坐标长按；时长由 Android input swipe 模拟。"""
        self._validate_point(x, y)
        duration_ms = self._duration_ms(duration, "长按时长")
        self.adb.shell(
            self.serial,
            "input",
            "swipe",
            str(x),
            str(y),
            str(x),
            str(y),
            str(duration_ms),
        )

    def drag(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        *,
        duration: float = 0.5,
    ) -> None:
        """从起点拖动到终点；坐标使用设备当前逻辑屏幕像素。"""
        self.swipe(x1, y1, x2, y2, duration=duration)

    def press(self, keycode: str) -> None:
        if not keycode or not keycode.replace("_", "").isalnum():
            raise ValueError("按键名称格式不正确")
        self.adb.shell(self.serial, "input", "keyevent", keycode)

    def text(self, value: str) -> None:
        if not isinstance(value, str):
            raise TypeError("输入内容必须是字符串")
        encoded = quote(value, safe="-_.~").replace("%20", "%s")
        self.adb.shell(self.serial, "input", "text", encoded)

    def screenshot(self) -> bytes:
        return self.adb.screenshot(self.serial)

    def iter_screenshots(
        self, *, fps: float = 5.0, max_frames: int | None = None
    ) -> Iterator[ScreenFrame]:
        """按指定帧率持续采集屏幕，关闭迭代器即可停止。

        ADB screencap 属于轮询式采集，不是视频编码流；帧率受设备、
        USB/网络 ADB 和主机性能影响。fps 上限为 30，避免无意中压垮设备。
        """
        if isinstance(fps, bool) or not isinstance(fps, (int, float)):
            raise TypeError("采集帧率必须是数字")
        if not math.isfinite(fps) or fps <= 0 or fps > 30:
            raise ValueError("采集帧率必须大于 0 且不超过 30 FPS")
        if max_frames is not None and (
            not isinstance(max_frames, int)
            or isinstance(max_frames, bool)
            or max_frames < 1
        ):
            raise ValueError("最大帧数必须是大于 0 的整数")

        interval = 1.0 / fps
        next_capture = time.monotonic()
        sequence = 0
        while max_frames is None or sequence < max_frames:
            delay = next_capture - time.monotonic()
            if delay > 0:
                time.sleep(delay)

            png = self.screenshot()
            if len(png) < 24 or png[12:16] != b"IHDR":
                raise ScreenCaptureError("设备返回的 PNG 缺少有效 IHDR 图像头")
            width, height = struct.unpack(">II", png[16:24])
            if width <= 0 or height <= 0:
                raise ScreenCaptureError("设备返回的 PNG 图像尺寸无效")

            sequence += 1
            yield ScreenFrame(
                sequence=sequence,
                captured_at=time.time(),
                width=width,
                height=height,
                png=png,
            )
            next_capture = max(next_capture + interval, time.monotonic())

    def screen_size(self) -> ScreenSize:
        """读取 Android 当前逻辑显示尺寸，优先采用系统覆盖尺寸。"""
        output = self.adb.shell(self.serial, "wm", "size")
        matches = re.findall(r"(?:Physical|Override) size:\s*(\d+)x(\d+)", output)
        if not matches:
            raise DeviceInfoError(f"无法解析设备屏幕尺寸：{output.strip()}")
        width, height = (int(value) for value in matches[-1])
        try:
            return ScreenSize(width=width, height=height)
        except ValueError as exc:
            raise DeviceInfoError(f"设备返回了无效屏幕尺寸：{output.strip()}") from exc

    def is_app_installed(self, package_name: str) -> bool:
        """检查应用包是否安装；不会启动或修改目标应用。"""
        self._validate_package_name(package_name)
        output = self.adb.shell(self.serial, "pm", "path", package_name)
        return any(line.strip().startswith("package:") for line in output.splitlines())

    def launch_app(self, package_name: str) -> str:
        """启动应用的 Launcher 入口，返回 Android monkey 命令输出。"""
        self._validate_package_name(package_name)
        if not self.is_app_installed(package_name):
            raise AppNotFoundError(f"设备 {self.serial} 未安装应用：{package_name}")
        return self.adb.shell(
            self.serial,
            "monkey",
            "-p",
            package_name,
            "-c",
            "android.intent.category.LAUNCHER",
            "1",
        )

    def stop_app(self, package_name: str) -> None:
        """强制停止指定应用；不会清除应用数据。"""
        self._validate_package_name(package_name)
        if not self.is_app_installed(package_name):
            raise AppNotFoundError(f"设备 {self.serial} 未安装应用：{package_name}")
        self.adb.shell(self.serial, "am", "force-stop", package_name)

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
        return max(1, round(duration * 1000))

    @staticmethod
    def _validate_point(x: int, y: int) -> None:
        if (
            not isinstance(x, int)
            or isinstance(x, bool)
            or not isinstance(y, int)
            or isinstance(y, bool)
        ):
            raise TypeError("屏幕坐标必须是整数")
        if x < 0 or y < 0:
            raise ValueError("屏幕坐标不能为负数")
