"""Bound static template bytes before Android native decoding, without Pillow on-device."""

from __future__ import annotations

from .models import validate_png_payload
from .vision import _validate_image_dimensions

_MAX_TEMPLATE_BYTES = 64 * 1024 * 1024


def _uint32le(payload: bytes, offset: int) -> int:
    return int.from_bytes(payload[offset:offset + 4], "little")


def validate_android_template(payload: bytes) -> str:
    """Return container identity; native BitmapFactory must validate MIME/pixel decoding.

    PNG uses the SDK's complete PNG container and bounded scanline check.
    No project resource is mutated, transcoded, or substituted.
    """
    if not isinstance(payload, bytes) or not 0 < len(payload) <= _MAX_TEMPLATE_BYTES:
        raise ValueError("模板图片为空或超过 64 MiB")
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(payload) < 24 or payload[12:16] != b"IHDR":
            raise ValueError("模板 PNG 图片头无效")
        _validate_image_dimensions(
            int.from_bytes(payload[16:20], "big"),
            int.from_bytes(payload[20:24], "big"),
            "找图模板",
        )
        validate_png_payload(payload)
        return "PNG"
    if payload.startswith(b"\xff\xd8\xff"):
        if len(payload) < 4 or not payload.endswith(b"\xff\xd9"):
            raise ValueError("模板 JPEG 图片容器不完整")
        return "JPEG"
    if payload.startswith(b"BM"):
        if len(payload) < 26 or _uint32le(payload, 2) != len(payload):
            raise ValueError("模板 BMP 图片文件长度无效")
        dib_length = _uint32le(payload, 14)
        pixel_offset = _uint32le(payload, 10)
        if dib_length < 12 or not 14 + dib_length <= pixel_offset < len(payload):
            raise ValueError("模板 BMP 图片头或像素偏移无效")
        return "BMP"
    if payload.startswith(b"RIFF"):
        if (
            len(payload) < 20 or payload[8:12] != b"WEBP"
            or _uint32le(payload, 4) + 8 != len(payload)
        ):
            raise ValueError("模板 WebP 图片容器不完整")
        kind = payload[12:16]
        length = _uint32le(payload, 16)
        if not length or 20 + length + length % 2 > len(payload):
            raise ValueError("模板 WebP 数据块长度无效")
        if kind not in {b"VP8 ", b"VP8L", b"VP8X"}:
            raise ValueError("模板 WebP 图片头无效")
        if kind == b"VP8X" and (length != 10 or payload[20] & 0x02):
            raise ValueError("找图模板不支持动态 WebP 图片")
        return "WEBP"
    raise ValueError("找图模板必须是 PNG、JPEG、BMP 或静态 WebP 图片")
