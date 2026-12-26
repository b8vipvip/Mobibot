"""Validate visual bytes before the desktop allocates or publishes a decoded image."""

from io import BytesIO

from mobibot.models import validate_png_payload
from mobibot.project_assets import MAX_TEMPLATE_ASSET_BYTES
from mobibot.vision import _validate_image_dimensions

_IMAGE_FORMATS = {
    ".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".bmp": "BMP", ".webp": "WEBP",
}


def validate_screenshot_png(payload: bytes) -> tuple[int, int]:
    if not isinstance(payload, bytes) or len(payload) < 24:
        raise ValueError("截图 PNG 数据不完整")
    if payload[:8] != b"\x89PNG\r\n\x1a\n" or payload[12:16] != b"IHDR":
        raise ValueError("截图 PNG 图片头无效")
    width = int.from_bytes(payload[16:20], "big")
    height = int.from_bytes(payload[20:24], "big")
    # Check the pixel budget before the shared PNG validator inflates scanlines.
    _validate_image_dimensions(width, height, "截图")
    return validate_png_payload(payload)


def validate_template_image(payload: bytes, extension: str) -> tuple[int, int]:
    if not isinstance(payload, bytes) or not 0 < len(payload) <= MAX_TEMPLATE_ASSET_BYTES:
        raise ValueError("模板资源为空或超过 5 MiB")
    expected = _IMAGE_FORMATS.get(extension.lower())
    if expected is None:
        raise ValueError("模板图片扩展名不受支持")
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(BytesIO(payload), formats=[expected]) as image:
            if image.format != expected:
                raise ValueError("模板图片格式与扩展名不一致")
            _validate_image_dimensions(image.width, image.height, "模板")
            if getattr(image, "is_animated", False):
                raise ValueError("模板必须是静态单帧图片")
            dimensions = image.size
            if expected == "PNG" and validate_screenshot_png(payload) != dimensions:
                raise ValueError("模板 PNG 尺寸不一致")
            image.load()
            return dimensions
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("模板图片无法解码或格式与扩展名不一致") from exc
