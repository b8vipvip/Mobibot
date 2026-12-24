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


def _validate_png_chunk_stream(png: bytes, *, color_type: int, bit_depth: int) -> None:
    """校验完整 PNG 的 chunk 边界、CRC、顺序及结束标记。"""
    offset = 8
    chunk_index = 0
    seen_idat = False
    idat_finished = False
    seen_iend = False
    seen_plte = False

    while offset < len(png):
        if len(png) - offset < 12:
            raise ValueError("PNG chunk 数据被截断")
        length = struct.unpack(">I", png[offset : offset + 4])[0]
        chunk_type = png[offset + 4 : offset + 8]
        data_start = offset + 8
        data_end = data_start + length
        chunk_end = data_end + 4
        if data_end < data_start or chunk_end > len(png):
            raise ValueError("PNG chunk 长度超出图像数据边界")
        if any(not (65 <= byte <= 90 or 97 <= byte <= 122) for byte in chunk_type):
            raise ValueError("PNG chunk 类型必须由 ASCII 字母组成")
        if chunk_type[2] & 0x20:
            raise ValueError("PNG chunk 类型的保留位必须为大写")
        expected_crc = struct.unpack(">I", png[data_end:chunk_end])[0]
        if zlib.crc32(png[offset + 4 : data_end]) != expected_crc:
            raise ValueError(f"PNG {chunk_type.decode('ascii')} chunk 校验和无效")

        if chunk_index == 0 and chunk_type != b"IHDR":
            raise ValueError("PNG 必须以 IHDR chunk 开始")
        if chunk_type == b"IHDR":
            if chunk_index != 0 or length != 13:
                raise ValueError("PNG IHDR chunk 位置或长度无效")
        elif chunk_type == b"PLTE":
            if seen_plte or seen_idat or length == 0 or length > 768 or length % 3:
                raise ValueError("PNG PLTE chunk 位置或长度无效")
            seen_plte = True
        elif chunk_type == b"IDAT":
            if idat_finished:
                raise ValueError("PNG IDAT chunk 必须连续")
            seen_idat = True
        elif chunk_type == b"IEND":
            if length != 0 or not seen_idat:
                raise ValueError("PNG IEND chunk 无效或缺少 IDAT")
            seen_iend = True
            if chunk_end != len(png):
                raise ValueError("PNG IEND 后不允许存在额外数据")
        else:
            if seen_idat:
                idat_finished = True
            # Unknown critical chunks cannot be safely ignored.
            if not (chunk_type[0] & 0x20):
                raise ValueError(f"PNG 包含不支持的关键 chunk：{chunk_type.decode('ascii')}")

        if seen_idat and chunk_type != b"IDAT" and chunk_type != b"IEND":
            idat_finished = True
        offset = chunk_end
        chunk_index += 1
        if seen_iend:
            break

    if not seen_idat or not seen_iend or offset != len(png):
        raise ValueError("PNG 缺少完整 IDAT 或 IEND chunk")
    if color_type == 3 and not seen_plte:
        raise ValueError("索引颜色 PNG 必须包含 PLTE chunk")
    if color_type in (0, 4) and seen_plte:
        raise ValueError("灰度 PNG 不允许包含 PLTE chunk")
    if seen_plte and color_type == 3:
        palette_length = _png_palette_length(png)
        if palette_length // 3 > 2**bit_depth:
            raise ValueError("PNG PLTE 项数超过位深度允许范围")


def _png_palette_length(png: bytes) -> int:
    offset = 8
    while offset < len(png):
        length = struct.unpack(">I", png[offset : offset + 4])[0]
        chunk_type = png[offset + 4 : offset + 8]
        if chunk_type == b"PLTE":
            return int(length)
        offset += length + 12
    return 0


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
            len(self.png) < 33
            or self.png[:8] != b"\x89PNG\r\n\x1a\n"
            or self.png[12:16] != b"IHDR"
        ):
            raise ValueError("屏幕帧必须包含完整 PNG 图像数据")
        png_width, png_height = struct.unpack(">II", self.png[16:24])
        if (png_width, png_height) != (self.width, self.height):
            raise ValueError("屏幕帧元数据尺寸与 PNG 图像头不一致")
        if self.width > 0x7FFFFFFF or self.height > 0x7FFFFFFF:
            raise ValueError("PNG 图像尺寸超出规范范围")
        if self.png[8:12] != struct.pack(">I", 13):
            raise ValueError("PNG IHDR 数据长度必须是 13")
        ihdr = self.png[12:29]
        expected_crc = struct.unpack(">I", self.png[29:33])[0]
        if zlib.crc32(ihdr) != expected_crc:
            raise ValueError("PNG IHDR 校验和无效")
        bit_depth, color_type = self.png[24], self.png[25]
        valid_depths = {
            0: (1, 2, 4, 8, 16),
            2: (8, 16),
            3: (1, 2, 4, 8),
            4: (8, 16),
            6: (8, 16),
        }
        if color_type not in valid_depths or bit_depth not in valid_depths[color_type]:
            raise ValueError("PNG 颜色类型与位深度组合无效")
        if self.png[26] != 0 or self.png[27] != 0 or self.png[28] not in (0, 1):
            raise ValueError("PNG IHDR 的压缩、过滤和隔行参数无效")
        _validate_png_chunk_stream(self.png, color_type=color_type, bit_depth=bit_depth)


def validate_png_payload(png: bytes) -> tuple[int, int]:
    """Validate a complete PNG container and return its declared dimensions.

    Reuses ScreenFrame's IHDR, chunk ordering, CRC, IDAT and IEND checks so raw
    screenshot/template bytes cannot bypass the SDK's full-container validation.
    """
    if not isinstance(png, bytes):
        raise TypeError("PNG 图像必须是 bytes")
    if len(png) < 24 or png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
        raise ValueError("PNG 图像数据不完整")
    width, height = struct.unpack(">II", png[16:24])
    ScreenFrame(1, 0.0, width, height, png)
    return width, height
