"""设备数据模型。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class DeviceState(str, Enum):
    DEVICE = "device"
    OFFLINE = "offline"
    UNAUTHORIZED = "unauthorized"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ScreenSize:
    """设备当前逻辑显示区域的像素尺寸。"""

    width: int
    height: int

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("屏幕宽度和高度必须大于 0")

    @property
    def is_landscape(self) -> bool:
        return self.width > self.height

    @property
    def is_portrait(self) -> bool:
        return self.height > self.width


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    serial: str
    state: DeviceState
    model: str | None = None
    product: str | None = None
    device: str | None = None
    android_version: str | None = None
    android_api_level: int | None = None
    screen_size: ScreenSize | None = None

    @property
    def is_ready(self) -> bool:
        return self.state is DeviceState.DEVICE
