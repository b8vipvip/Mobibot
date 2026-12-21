"""基于截图的基础视觉查找能力。"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Any

from .models import ScreenFrame


@dataclass(frozen=True, slots=True)
class ColorMatch:
    """截图中命中的像素坐标与实际颜色。"""

    x: int
    y: int
    rgb: tuple[int, int, int]


def _load_rgb(image: bytes | ScreenFrame) -> Any:
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise RuntimeError(
            "找色功能需要安装视觉依赖，请执行 pip install 'mobibot[vision]'"
        ) from exc

    payload = image.png if isinstance(image, ScreenFrame) else image
    if not isinstance(payload, bytes) or not payload.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("输入必须是有效 PNG 图片数据或 ScreenFrame")
    try:
        with Image.open(BytesIO(payload)) as source:
            source.load()
            return source.convert("RGB")
    except (OSError, UnidentifiedImageError) as exc:
        raise ValueError("无法解码输入的 PNG 图片") from exc


def _validate_rgb(rgb: tuple[int, int, int]) -> None:
    if (
        not isinstance(rgb, tuple)
        or len(rgb) != 3
        or any(
            isinstance(channel, bool)
            or not isinstance(channel, int)
            or not 0 <= channel <= 255
            for channel in rgb
        )
    ):
        raise ValueError("目标颜色必须是由 0～255 整数组成的 RGB 三元组")


def find_color(
    image: bytes | ScreenFrame,
    target_rgb: tuple[int, int, int],
    *,
    tolerance: int = 0,
    region: tuple[int, int, int, int] | None = None,
    max_results: int = 100,
) -> list[ColorMatch]:
    """在 PNG 截图中按逐通道容差查找颜色，按从上到下、从左到右返回。

    region 为 (x, y, width, height)，坐标使用原始截图像素。
    tolerance 是每个 RGB 通道允许的最大绝对误差，不是综合色差。
    """
    _validate_rgb(target_rgb)
    if (
        isinstance(tolerance, bool)
        or not isinstance(tolerance, int)
        or not 0 <= tolerance <= 255
    ):
        raise ValueError("颜色容差必须是 0～255 的整数")
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or max_results < 1
    ):
        raise ValueError("最大结果数必须是正整数")

    pixels = _load_rgb(image)
    image_width, image_height = pixels.size
    if region is None:
        left, top, width, height = 0, 0, image_width, image_height
    else:
        if (
            not isinstance(region, tuple)
            or len(region) != 4
            or any(isinstance(v, bool) or not isinstance(v, int) for v in region)
        ):
            raise ValueError("搜索区域必须是 (x, y, width, height) 整数元组")
        left, top, width, height = region
        if (
            left < 0
            or top < 0
            or width <= 0
            or height <= 0
            or left + width > image_width
            or top + height > image_height
        ):
            raise ValueError("搜索区域超出截图范围或尺寸无效")

    matches: list[ColorMatch] = []
    for y in range(top, top + height):
        for x in range(left, left + width):
            actual = pixels.getpixel((x, y))
            if all(abs(actual[i] - target_rgb[i]) <= tolerance for i in range(3)):
                matches.append(ColorMatch(x=x, y=y, rgb=actual))
                if len(matches) >= max_results:
                    return matches
    return matches
