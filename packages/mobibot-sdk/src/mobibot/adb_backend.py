"""桌面端 ADB 设备后端。"""

from __future__ import annotations

from urllib.parse import quote

from .adb import AdbClient
from .errors import DeviceNotFoundError
from .models import DeviceState, ScreenSize


class AdbBackend:
    """将已有 AdbClient 适配为跨平台 DeviceBackend。"""

    def __init__(self, adb: AdbClient, serial: str) -> None:
        if not isinstance(serial, str) or not serial.strip():
            raise ValueError("设备序列号不能为空")
        self.adb = adb
        self.serial = serial

    def ensure_ready(self) -> None:
        devices = {item.serial: item for item in self.adb.list_devices()}
        info = devices.get(self.serial)
        if info is None or info.state is not DeviceState.DEVICE:
            state = info.state.value if info else "未发现"
            raise DeviceNotFoundError(
                f"设备 {self.serial} 当前不可操作，状态：{state}"
            )

    def tap(self, x: int, y: int) -> None:
        self.adb.shell(self.serial, "input", "tap", str(x), str(y))

    def swipe(
        self, x1: int, y1: int, x2: int, y2: int, duration_ms: int
    ) -> None:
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

    def supported_keycodes(self) -> None:
        """ADB 接受 Android 平台自有 keycode，不声明封闭支持集合。"""
        return None

    def press(self, keycode: str) -> None:
        self.adb.shell(self.serial, "input", "keyevent", keycode)

    def text_input_semantics(self) -> str:
        """ADB input text sends characters at the active cursor/selection."""
        return "insert_at_cursor"

    def text(self, value: str) -> None:
        encoded = quote(value, safe="-_.~").replace("%20", "%s")
        self.adb.shell(self.serial, "input", "text", encoded)

    def screenshot(self) -> bytes:
        return self.adb.screenshot(self.serial)

    def screen_size(self) -> ScreenSize:
        return self.adb.get_screen_size(self.serial)

    def is_app_installed(self, package_name: str) -> bool:
        output = self.adb.shell(self.serial, "pm", "path", package_name)
        return any(line.strip().startswith("package:") for line in output.splitlines())

    def launch_app(self, package_name: str) -> str:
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
        self.adb.shell(self.serial, "am", "force-stop", package_name)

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
            "stop_app": True,
            "recording": False,
            "native_ocr": False,
            "native_find_color": False,
            "native_find_image": False,
        }
