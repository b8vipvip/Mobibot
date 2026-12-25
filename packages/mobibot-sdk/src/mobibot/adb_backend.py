"""桌面端 ADB 设备后端。"""

from __future__ import annotations

import re
import shlex

from .adb import AdbClient, require_device_serial
from .errors import AdbCommandError, DeviceNotFoundError
from .models import DeviceState, ScreenSize


class AdbBackend:
    """将已有 AdbClient 适配为跨平台 DeviceBackend。"""

    def __init__(self, adb: AdbClient, serial: str) -> None:
        require_device_serial(serial)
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
        # A public Phone/AdbBackend session selects one observed connection.
        # Do not widen an already-bound client to a replacement of the same serial.
        if isinstance(self.adb, AdbClient):
            confirmed = self.adb._bound_device
            if confirmed is not None:
                if confirmed.discovery_identity != info.discovery_identity:
                    raise DeviceNotFoundError("已确认的设备连接失效，请重新选择设备")
            elif info.transport_id is not None:
                self.adb = self.adb.bound_to(info)

    @staticmethod
    def _coordinate(value: int) -> str:
        if type(value) is not int or value < 0:
            raise ValueError("ADB 坐标必须是非负整数")
        return str(value)

    @staticmethod
    def _check_package_name(package_name: str) -> None:
        if not isinstance(package_name, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+", package_name
        ):
            raise ValueError("Android 应用包名格式不正确")

    def tap(self, x: int, y: int) -> None:
        self.adb.shell(self.serial, "input", "tap", self._coordinate(x), self._coordinate(y))

    def swipe(
        self, x1: int, y1: int, x2: int, y2: int, duration_ms: int
    ) -> None:
        if type(duration_ms) is not int or not 1 <= duration_ms <= 10_000:
            raise ValueError("ADB 手势时长必须是 1 到 10000 毫秒的整数")
        self.adb.shell(
            self.serial,
            "input",
            "swipe",
            self._coordinate(x1),
            self._coordinate(y1),
            self._coordinate(x2),
            self._coordinate(y2),
            str(duration_ms),
        )

    def supported_keycodes(self) -> None:
        """ADB 接受 Android 平台自有 keycode，不声明封闭支持集合。"""
        return None

    def press(self, keycode: str) -> None:
        if not isinstance(keycode, str) or not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_]*|[0-9]+", keycode
        ):
            raise ValueError("ADB 按键名称或数字编号格式不正确")
        self.adb.shell(self.serial, "input", "keyevent", keycode)

    def text_input_semantics(self) -> str:
        """ADB input text sends characters at the active cursor/selection."""
        return "insert_at_cursor"

    def text(self, value: str) -> None:
        if not isinstance(value, str):
            raise TypeError("输入内容必须是字符串")
        if not value:
            return
        # AOSP input text recognizes %s as a space, not URI percent encoding.
        # Virtual keyboard limitations differ by device; fail closed for
        # unsupported or ambiguous values rather than silently typing URL text.
        if any(not 32 <= ord(char) <= 126 for char in value) or "%s" in value:
            raise ValueError("ADB 文本仅支持可打印 ASCII，且不能包含字面 %s；请使用原生文本输入")
        encoded = value.replace(" ", "%s")
        # ADB joins remote shell arguments. Quote the single text argument for
        # the Android shell while the host subprocess remains an argv list.
        self.adb.shell(self.serial, "input", "text", shlex.quote(encoded))

    def screenshot(self) -> bytes:
        return self.adb.screenshot(self.serial)

    def screen_size(self) -> ScreenSize:
        return self.adb.get_screen_size(self.serial)

    def is_app_installed(self, package_name: str) -> bool:
        self._check_package_name(package_name)
        output = self.adb.shell(self.serial, "pm", "path", package_name)
        return any(line.strip().startswith("package:") for line in output.splitlines())

    def launch_app(self, package_name: str) -> str:
        self._check_package_name(package_name)
        args = (
            "monkey", "-p", package_name, "-c", "android.intent.category.LAUNCHER", "1",
        )
        output = self.adb.shell(self.serial, *args)
        # A zero process exit alone is not a receipt for the requested event.
        # Missing/contradictory receipts must never be treated as successful or replayed.
        receipts = [
            match.group(1) for line in output.splitlines()
            if (match := re.fullmatch(r"Events injected:[ \t]*([0-9]+)", line.strip()))
        ]
        if receipts != ["1"] or re.search(
            r"monkey aborted|no activities found|^\s*\*\*\s*(?:error|crash)",
            output, re.IGNORECASE | re.MULTILINE,
        ):
            raise AdbCommandError(
                ["adb", "-s", self.serial, "shell", *args], 0,
                "应用启动事件未获得可信回执；实际效果未知，请核对设备，不要自动重试",
            )
        return output

    def stop_app(self, package_name: str) -> None:
        self._check_package_name(package_name)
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
