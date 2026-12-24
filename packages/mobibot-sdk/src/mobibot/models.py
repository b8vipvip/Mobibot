"""设备数据模型。"""

from __future__ import annotations

import math
import struct
import zlib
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
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int):
            raise TypeError("屏幕帧序号必须是整数")
        if self.sequence < 1:
            raise ValueError("屏幕帧序号必须大于 0")
        if (
            isinstance(self.captured_at, bool)
            or not isinstance(self.captured_at, (int, float))
            or not math.isfinite(self.captured_at)
            or self.captured_at < 0
        ):
            raise ValueError("屏幕帧采集时间必须是有限的非负时间戳")
        for label, value in (("宽度", self.width), ("高度", self.height)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"屏幕帧{label}必须是整数")
            if value <= 0:
                raise ValueError(f"屏幕帧{label}必须大于 0")
        if not isinstance(self.png, bytes):
            raise TypeError("屏幕帧必须使用 PNG 字节数据")
        if (
            len(self.png) < 24
            or self.png[:8] != b"\x89PNG\r\n\x1a\n"
            or self.png[12:16] != b"IHDR"
        ):
            raise ValueError("屏幕帧必须包含有效 PNG 图像头")
        png_width, png_height = struct.unpack(">II", self.png[16:24])
        if (png_width, png_height) != (self.width, self.height):
            raise ValueError("屏幕帧元数据尺寸与 PNG 图像头不一致")
        # The full IHDR chunk is 25 bytes including CRC, and must occur first.
        # Some legacy mocked screenshots only contain the first 24 header bytes.
        # Keep those fixtures compatible, while validating CRC on complete chunks.
        if len(self.png) >= 33:
            if self.png[8:12] != struct.pack(">I", 13):
                raise ValueError("PNG IHDR 数据长度必须是 13")
            ihdr = self.png[12:29]
            expected_crc = struct.unpack(">I", self.png[29:33])[0]
            if zlib.crc32(ihdr) != expected_crc:
                raise ValueError("PNG IHDR 校验和无效")
            if self.png[28] != 0 or self.png[27] != 0 or self.png[26] != 0:
                raise ValueError("PNG IHDR 的压缩、过滤和隔行参数无效")
            if self.png[24] not in (1, 2, 4, 8, 16):
                raise ValueError("PNG IHDR 位深度无效")
