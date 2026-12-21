"""面向脚本作者的手机自动化高层接口。"""

import re
from urllib.parse import quote

from .adb import AdbClient
from .errors import DeviceInfoError, DeviceNotFoundError
from .models import DeviceState, ScreenSize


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
        for value in (x1, y1, x2, y2):
            if value < 0:
                raise ValueError("坐标不能为负数")
        if duration <= 0:
            raise ValueError("滑动时长必须大于 0")
        duration_ms = max(1, round(duration * 1000))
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
