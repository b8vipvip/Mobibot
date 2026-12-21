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
        for label, value in (("宽度", self.width), ("高度", self.height)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"屏幕{label}必须是整数")
            if value <= 0:
                raise ValueError(f"屏幕{label}必须大于 0")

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


@dataclass(frozen=True, slots=True)
class ScreenFrame:
    """一帧手机屏幕图像及采集元数据。"""

    sequence: int
    captured_at: float
    width: int
    height: int
    png: bytes

    def __post_init__(self) -> None:
        if self.sequence < 1:
            raise ValueError("屏幕帧序号必须大于 0")
        if self.width <= 0 or self.height <= 0:
            raise ValueError("屏幕帧尺寸必须大于 0")
        if not self.png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("屏幕帧必须包含 PNG 图片数据")
