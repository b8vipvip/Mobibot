"""基于截图的基础视觉查找能力。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from io import BytesIO
from typing import Any

from .models import ScreenFrame, validate_png_payload

_MAX_VISION_PIXELS = 16_777_216


def _validate_image_dimensions(width: int, height: int, label: str) -> None:
    """Match the Android decoder's 16 Mi-pixel allocation ceiling."""
    if width <= 0 or height <= 0:
        raise ValueError(f"{label}尺寸无效")
    if width * height > _MAX_VISION_PIXELS:
        raise ValueError(f"{label}超过视觉处理像素上限（{_MAX_VISION_PIXELS}），请先缩小图片")


@dataclass(frozen=True, slots=True)
class ColorMatch:
    """截图中命中的像素坐标与实际颜色。"""

    x: int
    y: int
    rgb: tuple[int, int, int]
    frame_sha256: str | None = None
    frame_sequence: int | None = None
    captured_at: float | None = None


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
            _validate_image_dimensions(source.width, source.height, "找色截图")
            if not isinstance(image, ScreenFrame):
                validate_png_payload(payload)
            source.load()
            return source.convert("RGB")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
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
    mode: str = "channel",
) -> list[ColorMatch]:
    """在 PNG 截图中查找目标颜色，按从上到下、从左到右返回。

    mode="channel" 时 tolerance 是每个 RGB 通道允许的最大绝对误差（0～255）；
    mode="euclidean" 时 tolerance 是 RGB 三维欧氏距离上限（0～442）。
    region 为 (x, y, width, height)，坐标使用原始截图像素。
    """
    _validate_rgb(target_rgb)
    if mode not in ("channel", "euclidean"):
        raise ValueError("找色模式必须是 channel 或 euclidean")
    max_tolerance = 255 if mode == "channel" else 442
    if (
        isinstance(tolerance, bool)
        or not isinstance(tolerance, int)
        or not 0 <= tolerance <= max_tolerance
    ):
        raise ValueError(f"当前找色模式的容差必须是 0～{max_tolerance} 的整数")
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or not 1 <= max_results <= 5000
    ):
        raise ValueError("最大结果数必须是 1 到 5000 之间的整数")

    payload = image.png if isinstance(image, ScreenFrame) else image
    frame_sha256 = hashlib.sha256(payload).hexdigest() if isinstance(image, ScreenFrame) else None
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
            if mode == "channel":
                matched = all(
                    abs(actual[i] - target_rgb[i]) <= tolerance for i in range(3)
                )
            else:
                distance_squared = sum(
                    (actual[i] - target_rgb[i]) ** 2 for i in range(3)
                )
                matched = distance_squared <= tolerance * tolerance
            if matched:
                matches.append(
                    ColorMatch(
                        x=x,
                        y=y,
                        rgb=actual,
                        frame_sha256=frame_sha256,
                    frame_sequence=image.sequence if isinstance(image, ScreenFrame) else None,
                    captured_at=image.captured_at if isinstance(image, ScreenFrame) else None,
                        frame_sequence=image.sequence if isinstance(image, ScreenFrame) else None,
                        captured_at=image.captured_at if isinstance(image, ScreenFrame) else None,
                    )
                )
                if len(matches) >= max_results:
                    return matches
    return matches


@dataclass(frozen=True, slots=True)
class ImageMatch:
    """模板图片在截图中的匹配位置和相似度。"""

    x: int
    y: int
    width: int
    height: int
    score: float
    frame_sha256: str | None = None
    frame_sequence: int | None = None
    captured_at: float | None = None


def _decode_bgr(
    payload: bytes, *, label: str, validated_png: bool = False,
) -> tuple[Any, Any]:
    try:
        import cv2
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "找图功能需要安装视觉依赖，请执行 pip install 'mobibot[vision]'"
        ) from exc
    if not isinstance(payload, bytes) or not payload:
        raise ValueError(f"{label}必须是非空图片字节")
    if len(payload) > 64 * 1024 * 1024:
        raise ValueError(f"{label}超过 64 MiB 图片字节上限")
    try:
        with Image.open(BytesIO(payload)) as source:
            _validate_image_dimensions(source.width, source.height, label)
            if getattr(source, "is_animated", False):
                raise ValueError(f"{label}必须是静态单帧图片")
            declared_dimensions = source.size
            if payload.startswith(b"\x89PNG\r\n\x1a\n") and not validated_png:
                validate_png_payload(payload)
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"无法读取{label}尺寸") from exc
    # Pixel coordinates are those of the stored image, not a viewer's EXIF
    # presentation orientation. OpenCV IMREAD_COLOR alone may rotate JPEGs.
    flags = cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION
    image = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), flags)
    if image is None:
        raise ValueError(f"无法解码{label}")
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"{label}实际解码颜色格式无效")
    height, width = image.shape[:2]
    _validate_image_dimensions(width, height, label)
    if (width, height) != declared_dimensions:
        raise ValueError(f"{label}实际解码尺寸与图片头不一致")
    return cv2, image


def find_image(
    image: bytes | ScreenFrame,
    template: bytes,
    *,
    threshold: float = 0.90,
    region: tuple[int, int, int, int] | None = None,
    max_results: int = 20,
    scales: tuple[float, ...] = (1.0,),
) -> list[ImageMatch]:
    """在截图中查找模板图，支持显式多尺度匹配。

    threshold 范围为 0～1；region 为原始截图像素空间的
    (x, y, width, height)。scales 是相对原模板尺寸的缩放比例，
    例如 (0.8, 1.0, 1.2)。每个尺度均使用 TM_CCOEFF_NORMED，
    跨尺度结果按 IoU 邻域抑制去重，最终按相似度降序返回。
    """
    import math

    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(float(threshold))
        or not 0.0 <= threshold <= 1.0
    ):
        raise ValueError("相似度阈值必须在 0～1 之间")
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or not 1 <= max_results <= 20
    ):
        raise ValueError("最大结果数必须是 1 到 20 之间的整数")
    if (
        not isinstance(scales, tuple)
        or not scales
        or len(scales) > 15
        or any(
            isinstance(scale, bool)
            or not isinstance(scale, (int, float))
            or not math.isfinite(float(scale))
            or not 0.25 <= float(scale) <= 4.0
            for scale in scales
        )
    ):
        raise ValueError("多尺度参数必须是 1～15 个 0.25～4.0 之间的有限数值元组")
    normalized_scales = tuple(dict.fromkeys(float(scale) for scale in scales))

    payload = image.png if isinstance(image, ScreenFrame) else image
    frame_sha256 = hashlib.sha256(payload).hexdigest() if isinstance(image, ScreenFrame) else None
    cv2, source = _decode_bgr(
        payload, label="截图", validated_png=isinstance(image, ScreenFrame),
    )
    _, original_target = _decode_bgr(template, label="模板图片")
    source_height, source_width = source.shape[:2]
    original_height, original_width = original_target.shape[:2]
    if float(original_target.std()) < 1.0:
        raise ValueError("模板图片纹理信息不足，无法可靠执行模板匹配")

    if region is None:
        left, top, width, height = 0, 0, source_width, source_height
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
            or left + width > source_width
            or top + height > source_height
        ):
            raise ValueError("搜索区域超出截图范围或尺寸无效")

    roi = source[top:top + height, left:left + width]
    candidates: list[ImageMatch] = []
    valid_scale_found = False
    for scale in normalized_scales:
        scaled_width = max(1, round(original_width * scale))
        scaled_height = max(1, round(original_height * scale))
        if scaled_width > width or scaled_height > height:
            continue
        valid_scale_found = True
        if (scaled_width, scaled_height) == (original_width, original_height):
            target = original_target
        else:
            interpolation = (
                cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
            )
            target = cv2.resize(
                original_target,
                (scaled_width, scaled_height),
                interpolation=interpolation,
            )
        if float(target.std()) < 1.0:
            continue
        try:
            scores = cv2.matchTemplate(roi, target, cv2.TM_CCOEFF_NORMED)
        except cv2.error as exc:
            raise ValueError(f"模板匹配失败：{exc}") from exc

        suppress_x = max(1, scaled_width // 2)
        suppress_y = max(1, scaled_height // 2)
        for _ in range(max_results):
            _, max_score, _, max_location = cv2.minMaxLoc(scores)
            if max_score < threshold:
                break
            match_x, match_y = max_location
            candidates.append(
                ImageMatch(
                    x=left + match_x,
                    y=top + match_y,
                    width=scaled_width,
                    height=scaled_height,
                    score=float(max_score),
                    frame_sha256=frame_sha256,
                )
            )
            x1 = max(0, match_x - suppress_x)
            y1 = max(0, match_y - suppress_y)
            x2 = min(scores.shape[1], match_x + suppress_x + 1)
            y2 = min(scores.shape[0], match_y + suppress_y + 1)
            scores[y1:y2, x1:x2] = -1.0

    if not valid_scale_found:
        raise ValueError("模板图片尺寸不能大于指定搜索区域")
    candidates.sort(key=lambda match: match.score, reverse=True)

    def overlap_ratio(first: ImageMatch, second: ImageMatch) -> float:
        x1 = max(first.x, second.x)
        y1 = max(first.y, second.y)
        x2 = min(first.x + first.width, second.x + second.width)
        y2 = min(first.y + first.height, second.y + second.height)
        intersection = max(0, x2 - x1) * max(0, y2 - y1)
        if not intersection:
            return 0.0
        union = first.width * first.height + second.width * second.height - intersection
        return intersection / union

    results: list[ImageMatch] = []
    for candidate in candidates:
        overlapping = [
            index for index, kept in enumerate(results)
            if overlap_ratio(candidate, kept) >= 0.20
        ]
        if not overlapping:
            results.append(candidate)
        else:
            candidate_area = candidate.width * candidate.height
            for index in overlapping:
                kept = results[index]
                kept_area = kept.width * kept.height
                # 尺度间的局部高分误匹配可能落在真实目标内部。
                # 当更大候选的分数接近时优先保留覆盖完整目标的框。
                if (
                    candidate_area > kept_area
                    and candidate.score >= kept.score - 0.10
                ):
                    results[index] = candidate
    results.sort(key=lambda match: match.score, reverse=True)
    return results[:max_results]
