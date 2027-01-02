"""可选 Tesseract OCR 适配：将截图文字转换为原始设备像素坐标框。"""

from __future__ import annotations

import hashlib
import math
import re
import subprocess
from dataclasses import dataclass
from importlib import import_module
from io import BytesIO
from typing import Any

from .models import ScreenFrame, validate_png_payload
from .vision import _validate_image_dimensions


@dataclass(frozen=True, slots=True)
class TextMatch:
    """OCR 识别出的文字、置信度及原始截图像素边界框。"""

    text: str
    x: int
    y: int
    width: int
    height: int
    confidence: float | None
    frame_sha256: str | None = None
    frame_sequence: int | None = None
    captured_at: float | None = None


def find_text(
    image: bytes | ScreenFrame,
    *,
    language: str = "chi_sim+eng",
    region: tuple[int, int, int, int] | None = None,
    min_confidence: float = 40.0,
    max_results: int = 100,
    timeout: float = 10.0,
) -> list[TextMatch]:
    """识别截图中的文字并返回原始图像像素坐标。

    需要安装可选依赖 `pip install 'mobibot[ocr]'`，并单独安装 Tesseract
    OCR 引擎及对应语言包。region 使用原始截图空间的 (x, y, width, height)。
    """
    if not isinstance(language, str) or not re.fullmatch(
        r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:\+[A-Za-z0-9_][A-Za-z0-9_.-]*)*", language
    ):
        raise ValueError("OCR 语言格式无效，例如 chi_sim+eng")
    if (
        isinstance(min_confidence, bool)
        or not isinstance(min_confidence, (int, float))
        or not math.isfinite(min_confidence)
        or not 0 <= min_confidence <= 100
    ):
        raise ValueError("OCR 最低置信度必须在 0～100 之间")
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or not 1 <= max_results <= 500
    ):
        raise ValueError("OCR 最大结果数必须是 1 到 500 之间的整数")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("OCR 超时时间必须是大于零的有限数字")

    frame = image if isinstance(image, ScreenFrame) else None
    payload = frame.png if frame is not None else image
    if not isinstance(payload, bytes) or not payload.startswith(
        b"\x89PNG\r\n\x1a\n"
    ):
        raise ValueError("OCR 输入必须是有效 PNG 图片数据或 ScreenFrame")

    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise RuntimeError(
            "OCR 功能缺少 Pillow 依赖，请执行 pip install 'mobibot[ocr]'"
        ) from exc

    try:
        with Image.open(BytesIO(payload)) as source:
            _validate_image_dimensions(source.width, source.height, "OCR 截图")
            if frame is None:
                validate_png_payload(payload)
            source.load()
            screenshot = source.convert("RGB")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("无法解码 OCR 输入的 PNG 图片") from exc

    image_width, image_height = screenshot.size
    if frame is not None and (
        frame.width != image_width or frame.height != image_height
    ):
        raise ValueError(
            "ScreenFrame 元数据尺寸与 PNG 实际尺寸不一致，拒绝返回可能错位的坐标"
        )
    frame_sha256 = hashlib.sha256(payload).hexdigest()
    left, top = 0, 0
    if region is not None:
        if (
            not isinstance(region, tuple)
            or len(region) != 4
            or any(type(value) is not int for value in region)
        ):
            raise ValueError("OCR 搜索区域必须是 (x, y, width, height) 整数元组")
        left, top, width, height = region
        if (
            left < 0
            or top < 0
            or width <= 0
            or height <= 0
            or left + width > image_width
            or top + height > image_height
        ):
            raise ValueError("OCR 搜索区域超出截图范围或尺寸无效")
        screenshot = screenshot.crop((left, top, left + width, top + height))

    try:
        pytesseract = import_module("pytesseract")
    except ImportError as exc:
        raise RuntimeError(
            "OCR 功能缺少 pytesseract 依赖，请执行 pip install 'mobibot[ocr]'"
        ) from exc

    try:
        # 先检测可执行文件，避免把未安装 Tesseract 的问题误报为空识别结果。
        pytesseract.get_tesseract_version()
        # Tesseract 在部分语言缺失时仍可能返回成功。
        available = set(pytesseract.get_languages())
        missing = [name for name in language.split("+") if name not in available]
        if missing:
            raise RuntimeError("缺少 OCR 语言包：" + "、".join(missing))
        data: dict[str, Any] = pytesseract.image_to_data(
            screenshot,
            lang=language,
            output_type=pytesseract.Output.DICT,
            config="--psm 6",
            timeout=float(timeout),
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"OCR 识别超过 {timeout:g} 秒，已终止本次识别") from exc
    except Exception as exc:
        message = str(exc)
        if "timeout" in message.lower():
            raise TimeoutError(f"OCR 识别超过 {timeout:g} 秒，已终止本次识别") from exc
        if "failed loading language" in message.lower() or "traineddata" in message.lower():
            raise RuntimeError(
                f"未安装 OCR 语言包 {language}，请安装对应的 Tesseract traineddata"
            ) from exc
        if "not installed" in message.lower() or "not found" in message.lower():
            raise RuntimeError(
                "未检测到 Tesseract OCR 引擎，请安装 Tesseract 并配置 PATH"
            ) from exc
        raise RuntimeError(f"OCR 识别失败：{message}") from exc

    # TSV 的行列必须对应；非整数像素不得被 int() 向零截断，
    # 否则错误的识别结果可能被当成合法点击坐标。
    fields = ("text", "conf", "left", "top", "width", "height")
    if not isinstance(data, dict) or any(
        not isinstance(data.get(field), list) for field in fields
    ):
        raise RuntimeError("OCR 引擎返回了不完整或无效的结果数据")
    count = len(data["text"])
    if any(len(data[field]) != count for field in fields):
        raise RuntimeError("OCR 引擎返回了不完整或无效的结果数据")

    def exact_pixel(value: Any) -> int:
        if type(value) is int:
            return value
        if type(value) is str and re.fullmatch(r"-?[0-9]+", value):
            return int(value)
        raise ValueError("OCR 像素坐标不是整数")

    results: list[TextMatch] = []
    for index in range(count):
        raw_text = data["text"][index]
        if not isinstance(raw_text, str):
            raise RuntimeError("OCR 引擎返回了不完整或无效的结果数据")
        text = raw_text.strip()
        if not text:
            continue
        try:
            raw_confidence = data["conf"][index]
            if type(raw_confidence) not in (int, float, str):
                raise ValueError("OCR 置信度格式无效")
            confidence = float(raw_confidence)
            x, y, width, height = (
                exact_pixel(data["left"][index]),
                exact_pixel(data["top"][index]),
                exact_pixel(data["width"][index]),
                exact_pixel(data["height"][index]),
            )
        except (OverflowError, TypeError, ValueError) as exc:
            raise RuntimeError("OCR 引擎返回了不完整或无效的结果数据") from exc
        if not math.isfinite(confidence) or not min_confidence <= confidence <= 100:
            continue
        if x < 0 or y < 0 or width <= 0 or height <= 0:
            continue
        if x + width > screenshot.width or y + height > screenshot.height:
            continue
        results.append(
            TextMatch(
                text=text,
                x=left + x,
                y=top + y,
                width=width,
                height=height,
                confidence=confidence,
                frame_sha256=frame_sha256,
                frame_sequence=frame.sequence if frame is not None else None,
                captured_at=frame.captured_at if frame is not None else None,
            )
        )
        if len(results) >= max_results:
            break
    return results
