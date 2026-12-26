"""设备数据模型。"""

from __future__ import annotations

import math
import re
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
            if value > 0x7FFFFFFF:
                raise ValueError(f"屏幕{label}超出 Android 有符号整数范围")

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
    # ADB daemon-local connection identity; not a hardware or account identity.
    transport_id: str | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.serial, str) or not self.serial
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in self.serial)
            or "\ufffd" in self.serial
        ):
            raise ValueError("设备序列号必须是明确的非空标识，不能包含空白或控制字符")
        if not isinstance(self.state, DeviceState):
            raise TypeError("设备状态必须是 DeviceState")
        for label, value in (
            ("型号", self.model), ("产品", self.product), ("设备代号", self.device),
            ("Android 版本", self.android_version),
        ):
            if value is not None and (
                not isinstance(value, str)
                or any(ord(char) < 32 or ord(char) == 127 for char in value)
            ):
                raise ValueError(f"设备{label}必须是无控制字符的文本")
        if self.android_api_level is not None and (
            isinstance(self.android_api_level, bool)
            or not isinstance(self.android_api_level, int)
            or not 1 <= self.android_api_level <= 0x7FFFFFFF
        ):
            raise ValueError("Android API 级别必须是有效的正整数")
        if self.screen_size is not None and not isinstance(self.screen_size, ScreenSize):
            raise TypeError("设备屏幕尺寸必须是 ScreenSize")
        if self.transport_id is not None and (
            not isinstance(self.transport_id, str)
            or not re.fullmatch(r"[1-9][0-9]{0,19}", self.transport_id)
            or int(self.transport_id) > 0xFFFFFFFFFFFFFFFF
        ):
            raise ValueError("ADB 传输标识必须是有效的 64 位正整数文本")

    @property
    def discovery_identity(self) -> tuple[str, str | None, str | None, str | None, str | None]:
        return (self.serial, self.model, self.product, self.device, self.transport_id)

    @property
    def is_ready(self) -> bool:
        return self.state is DeviceState.DEVICE


_MAX_PNG_BYTES = 64 * 1024 * 1024
_MAX_PNG_SCANLINE_BYTES = 256 * 1024 * 1024
_PNG_DIMENSION_LIMIT = 32_768
_PNG_DECODE_BLOCK = 64 * 1024


def _validate_png_scanlines(
    png: bytes, segments: list[tuple[int, int]], *,
    width: int, height: int, color_type: int, bit_depth: int, interlace: int,
) -> None:
    """Validate one complete zlib stream, bounded to its declared PNG scanlines."""
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    # Adam7 visits these seven non-overlapping pixel lattices in order.
    lattice = (
        ((0, 0, 1, 1),) if interlace == 0 else
        ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
         (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
    )
    passes: list[tuple[int, int]] = []
    for x, y, dx, dy in lattice:
        columns = (width - x + dx - 1) // dx
        rows = (height - y + dy - 1) // dy
        if columns > 0 and rows > 0:
            passes.append((rows, 1 + (columns * channels * bit_depth + 7) // 8))
    expected = sum(rows * stride for rows, stride in passes)
    if expected > _MAX_PNG_SCANLINE_BYTES:
        raise ValueError("PNG 解压后的扫描行超过 256 MiB 限制")
    decoder = zlib.decompressobj()
    decoded = 0
    pass_index = 0
    pass_rows, stride = passes[0]
    next_filter = 0

    def consume(block: bytes) -> None:
        nonlocal decoded, pass_index, pass_rows, stride, next_filter
        end = decoded + len(block)
        if end > expected:
            raise ValueError("PNG IDAT 解压数据超过声明的扫描行长度")
        while next_filter < end:
            if block[next_filter - decoded] > 4:
                raise ValueError("PNG 扫描行过滤类型无效")
            next_filter += stride
            pass_rows -= 1
            if pass_rows == 0:
                pass_index += 1
                if pass_index < len(passes):
                    pass_rows, stride = passes[pass_index]
        decoded = end

    try:
        for start, end in segments:
            for offset in range(start, end, _PNG_DECODE_BLOCK):
                remaining = png[offset:min(end, offset + _PNG_DECODE_BLOCK)]
                while remaining:
                    consume(decoder.decompress(remaining, _PNG_DECODE_BLOCK))
                    if decoder.unused_data:
                        raise ValueError("PNG IDAT 包含额外 zlib 数据")
                    remaining = decoder.unconsumed_tail
        # Drain only bounded blocks; flush() can allocate an unbounded result.
        while not decoder.eof:
            block = decoder.decompress(b"", _PNG_DECODE_BLOCK)
            if not block:
                break
            consume(block)
    except zlib.error as error:
        raise ValueError("PNG IDAT zlib 压缩流无效") from error
    if not decoder.eof or decoded != expected:
        raise ValueError("PNG IDAT 解压数据不完整或扫描行长度不一致")


def _validate_png_chunk_stream(
    png: bytes, *, color_type: int, bit_depth: int, width: int, height: int, interlace: int,
) -> None:
    """校验完整 PNG 的 chunk 边界、CRC、顺序及结束标记。"""
    offset = 8
    chunk_index = 0
    seen_idat = False
    idat_finished = False
    seen_iend = False
    seen_plte = False
    segments: list[tuple[int, int]] = []

    while offset < len(png):
        if chunk_index >= 65_536:
            raise ValueError("PNG chunk 数量超过 65536 限制")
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
        if zlib.crc32(memoryview(png)[offset + 4 : data_end]) != expected_crc:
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
            if length:
                segments.append((data_start, data_end))
        elif chunk_type in {b"acTL", b"fcTL", b"fdAT"}:
            raise ValueError("PNG 必须是静态单帧图片，不支持 APNG 动画")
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
    _validate_png_scanlines(
        png, segments, width=width, height=height, color_type=color_type,
        bit_depth=bit_depth, interlace=interlace,
    )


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
        try:
            finite_timestamp = (
                not isinstance(self.captured_at, bool)
                and isinstance(self.captured_at, (int, float))
                and math.isfinite(self.captured_at)
            )
        except OverflowError:
            finite_timestamp = False
        if not finite_timestamp or self.captured_at < 0:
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
        if len(self.png) > _MAX_PNG_BYTES:
            raise ValueError("PNG 数据超过 64 MiB 限制")
        if max(self.width, self.height) > _PNG_DIMENSION_LIMIT:
            raise ValueError("PNG 图像宽高超过 32768 像素限制")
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
        _validate_png_chunk_stream(
            self.png, color_type=color_type, bit_depth=bit_depth,
            width=self.width, height=self.height, interlace=self.png[28],
        )


def validate_png_payload(png: bytes) -> tuple[int, int]:
    """Validate a complete PNG container and return its declared dimensions.

    Reuses ScreenFrame's container and bounded zlib scanline checks so raw
    screenshot/template bytes cannot bypass compressed-stream validation.
    """
    if not isinstance(png, bytes):
        raise TypeError("PNG 图像必须是 bytes")
    if len(png) < 24 or png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
        raise ValueError("PNG 图像数据不完整")
    width, height = struct.unpack(">II", png[16:24])
    ScreenFrame(1, 0.0, width, height, png)
    return width, height
