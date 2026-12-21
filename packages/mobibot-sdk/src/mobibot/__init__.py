"""Mobibot：以 Python 为核心的 Android 手机自动化 SDK。"""

from .adb import AdbClient
from .device import Phone
from .errors import (
    AdbCommandError,
    AdbNotFoundError,
    AppNotFoundError,
    DeviceNotFoundError,
    MobibotError,
)
from .models import DeviceInfo, DeviceState

__all__ = [
    "AdbClient",
    "Phone",
    "DeviceInfo",
    "DeviceState",
    "MobibotError",
    "AdbNotFoundError",
    "AdbCommandError",
    "AppNotFoundError",
    "DeviceNotFoundError",
]

__version__ = "0.1.0"
