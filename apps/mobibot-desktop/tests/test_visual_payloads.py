"""Decode budgets for screenshot and template payloads without physical devices."""

from io import BytesIO

import pytest
from PIL import Image

from mobibot_desktop.visual_payloads import validate_screenshot_png, validate_template_image


def _image(fmt="PNG", size=(3, 2)):
    buffer = BytesIO()
    Image.new("RGB", size, "red").save(buffer, format=fmt)
    return buffer.getvalue()


def test_screenshot_rejects_trailing_corruption_and_oversized_header():
    good = _image()
    assert validate_screenshot_png(good) == (3, 2)
    with pytest.raises(ValueError):
        validate_screenshot_png(good + b"invalid")
    header = good[:16] + (4097).to_bytes(4, "big") + (4096).to_bytes(4, "big")
    with pytest.raises(ValueError, match="像素上限"):
        validate_screenshot_png(header)


@pytest.mark.parametrize("fmt,ext", [("PNG", ".png"), ("JPEG", ".jpeg"), ("BMP", ".bmp")])
def test_template_checks_format_and_decoded_bytes(fmt, ext):
    payload = _image(fmt)
    assert validate_template_image(payload, ext) == (3, 2)
    with pytest.raises(ValueError):
        validate_template_image(payload, ".webp")
    with pytest.raises(ValueError):
        validate_template_image(payload[:20], ext)


def test_template_checks_pixel_budget_before_decoding():
    payload = _image(size=(4097, 4096))
    with pytest.raises(ValueError, match="像素上限"):
        validate_template_image(payload, ".png")


def test_template_rejects_animated_webp_instead_of_selecting_first_frame():
    buffer = BytesIO()
    Image.new("RGB", (4, 3), "red").save(
        buffer, "WEBP", save_all=True,
        append_images=[Image.new("RGB", (4, 3), "blue")], duration=100, loop=0,
    )
    with pytest.raises(ValueError, match="静态单帧"):
        validate_template_image(buffer.getvalue(), ".webp")
