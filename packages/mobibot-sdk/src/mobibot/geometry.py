"""投屏画面与设备原始坐标之间的几何映射。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .models import ScreenSize


@dataclass(frozen=True, slots=True)
class ViewportTransform:
    """将手机画面等比居中显示在桌面视口中，并提供双向坐标映射。

    视口中因宽高比不同产生的黑边（letterbox）不属于手机画面，
    反向映射时会被拒绝，避免把黑边点击误发送到手机。
    """

    device_size: ScreenSize
    viewport_width: int
    viewport_height: int
    scale: float = field(init=False)
    offset_x: float = field(init=False)
    offset_y: float = field(init=False)

    def __post_init__(self) -> None:
        if (
            isinstance(self.viewport_width, bool)
            or not isinstance(self.viewport_width, int)
            or isinstance(self.viewport_height, bool)
            or not isinstance(self.viewport_height, int)
            or self.viewport_width <= 0
            or self.viewport_height <= 0
        ):
            raise ValueError("桌面视口宽度和高度必须是正整数")

        scale = min(
            self.viewport_width / self.device_size.width,
            self.viewport_height / self.device_size.height,
        )
        content_width = self.device_size.width * scale
        content_height = self.device_size.height * scale
        object.__setattr__(self, "scale", scale)
        object.__setattr__(self, "offset_x", (self.viewport_width - content_width) / 2)
        object.__setattr__(self, "offset_y", (self.viewport_height - content_height) / 2)

    def to_viewport(self, device_x: float, device_y: float) -> tuple[float, float]:
        """将设备像素坐标映射为视口坐标。"""
        self._validate_finite(device_x, device_y)
        if not (0 <= device_x < self.device_size.width):
            raise ValueError("设备 X 坐标超出屏幕范围")
        if not (0 <= device_y < self.device_size.height):
            raise ValueError("设备 Y 坐标超出屏幕范围")
        return (
            self.offset_x + device_x * self.scale,
            self.offset_y + device_y * self.scale,
        )

    def to_device(self, viewport_x: float, viewport_y: float) -> tuple[int, int]:
        """将视口坐标映射为设备像素坐标；点击黑边时拒绝映射。"""
        self._validate_finite(viewport_x, viewport_y)
        right = self.offset_x + self.device_size.width * self.scale
        bottom = self.offset_y + self.device_size.height * self.scale
        if not (self.offset_x <= viewport_x < right):
            raise ValueError("点击位置位于手机画面之外（水平黑边）")
        if not (self.offset_y <= viewport_y < bottom):
            raise ValueError("点击位置位于手机画面之外（垂直黑边）")

        return (
            self._device_pixel(viewport_x, self.offset_x, self.device_size.width),
            self._device_pixel(viewport_y, self.offset_y, self.device_size.height),
        )

    def _device_pixel(self, point: float, offset: float, size: int) -> int:
        # Division can round an exact displayed pixel boundary down (or an
        # immediately preceding point up). Compare with the same displayed
        # boundaries used by to_viewport; preserve floor semantics otherwise.
        pixel = min(int((point - offset) / self.scale), size - 1)
        if pixel > 0 and point < offset + pixel * self.scale:
            pixel -= 1
        elif pixel + 1 < size and point >= offset + (pixel + 1) * self.scale:
            pixel += 1
        return pixel

    @staticmethod
    def _validate_finite(x: float, y: float) -> None:
        if (
            isinstance(x, bool)
            or isinstance(y, bool)
            or not isinstance(x, (int, float))
            or not isinstance(y, (int, float))
            or not math.isfinite(x)
            or not math.isfinite(y)
        ):
            raise TypeError("坐标必须是有限数字")
