"""Static native template compatibility with real encoded fixtures, no physical device."""

from io import BytesIO

import pytest
from mobibot.android_template_format import validate_android_template
from PIL import Image


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "BMP", "WEBP"])
def test_native_template_accepts_real_static_resource_container(fmt):
    image = Image.new("RGB", (4, 3), "red")
    image.putpixel((3, 2), (0, 255, 0))
    buffer = BytesIO()
    image.save(buffer, fmt)
    raw = buffer.getvalue()
    assert validate_android_template(raw) == fmt
    for damaged in (raw[:-1], raw + b"x"):
        with pytest.raises(ValueError):
            validate_android_template(damaged)


def test_rejects_large_png_header_before_inflate():
    buffer = BytesIO()
    Image.new("RGB", (4, 3)).save(buffer, "PNG")
    raw = buffer.getvalue()
    header = raw[:16] + (4097).to_bytes(4, "big") + (4096).to_bytes(4, "big")
    with pytest.raises(ValueError, match="像素上限"):
        validate_android_template(header)


def test_animated_webp_is_not_silently_used_as_first_frame():
    buffer = BytesIO()
    red = Image.new("RGB", (2, 2), "red")
    red.save(buffer, "WEBP", save_all=True, append_images=[
        Image.new("RGB", (2, 2), "blue"),
    ], duration=100, loop=0)
    with pytest.raises(ValueError, match="动态"):
        validate_android_template(buffer.getvalue())
