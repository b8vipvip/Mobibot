"""Android 原生运行时桥接后端。"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from .models import ScreenSize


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
    def screen_size(self, serial: str) -> Iterable[int]: ...
    def is_app_installed(self, serial: str, package_name: str) -> bool: ...
    def launch_app(self, serial: str, package_name: str) -> str: ...
    def stop_app(self, serial: str, package_name: str) -> None: ...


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

    def ensure_ready(self) -> None:
        self.bridge.ensure_ready(self.serial)

    def tap(self, x: int, y: int) -> None:
        self.bridge.tap(self.serial, x, y)

    def swipe(
        self, x1: int, y1: int, x2: int, y2: int, duration_ms: int
    ) -> None:
        self.bridge.swipe(self.serial, x1, y1, x2, y2, duration_ms)

    def press(self, keycode: str) -> None:
        self.bridge.press(self.serial, keycode)

    def text(self, value: str) -> None:
        self.bridge.text(self.serial, value)

    def screenshot(self) -> bytes:
        image = self.bridge.screenshot(self.serial)
        if not isinstance(image, bytes):
            raise TypeError("Android 屏幕桥接必须返回 PNG 字节")
        return image

    def screen_size(self) -> ScreenSize:
        dimensions = self.bridge.screen_size(self.serial)
        try:
            values = tuple(dimensions)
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
        return self.bridge.is_app_installed(self.serial, package_name)

    def launch_app(self, package_name: str) -> str:
        return self.bridge.launch_app(self.serial, package_name)

    def stop_app(self, package_name: str) -> None:
        self.bridge.stop_app(self.serial, package_name)
