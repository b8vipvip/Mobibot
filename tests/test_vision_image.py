"""截图模板找图算法测试。"""

from io import BytesIO

import pytest
from mobibot.models import ScreenFrame
from mobibot.vision import _decode_bgr, _validate_image_dimensions, find_image
from PIL import Image, ImageDraw


def _png(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _sample() -> tuple[bytes, bytes]:
    source = Image.new("RGB", (40, 30), (20, 20, 20))
    template = Image.new("RGB", (6, 6), (0, 0, 0))
    draw = ImageDraw.Draw(template)
    draw.rectangle((0, 0, 2, 5), fill=(255, 0, 0))
    draw.rectangle((3, 0, 5, 2), fill=(0, 255, 0))
    source.paste(template, (12, 9))
    return _png(source), _png(template)


def test_find_image_detects_exact_template_and_returns_box() -> None:
    source, template = _sample()
    matches = find_image(source, template, threshold=0.99)
    assert matches
    assert matches[0].x == 12
    assert matches[0].y == 9
    assert matches[0].width == 6
    assert matches[0].height == 6
    assert matches[0].score == pytest.approx(1.0)


def test_find_image_accepts_screen_frame_and_region_offset() -> None:
    source, template = _sample()
    frame = ScreenFrame(1, 1.0, 40, 30, source)
    matches = find_image(
        frame, template, threshold=0.99, region=(8, 5, 20, 18)
    )
    assert matches
    assert matches[0].x == 12
    assert matches[0].y == 9
    import hashlib

    assert matches[0].frame_sha256 == hashlib.sha256(source).hexdigest()
    assert matches[0].frame_sequence == 1
    assert matches[0].captured_at == 1.0


def test_find_image_returns_no_match_when_template_is_different() -> None:
    source, template = _sample()
    from PIL import ImageOps

    different_template = BytesIO()
    ImageOps.invert(Image.open(BytesIO(template)).convert("RGB")).save(
        different_template, format="PNG"
    )
    assert find_image(source, different_template.getvalue(), threshold=0.90) == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"threshold": -0.1},
        {"threshold": 1.1},
        {"max_results": 0},
        {"max_results": 21},
        {"max_results": True},
        {"region": (-1, 0, 10, 10)},
        {"region": (0, 0, 2, 2)},
    ],
)
def test_find_image_rejects_invalid_options(kwargs) -> None:
    source, template = _sample()
    with pytest.raises(ValueError):
        find_image(source, template, **kwargs)


def test_find_image_rejects_template_larger_than_screenshot() -> None:
    source, _ = _sample()
    template = _png(Image.new("RGB", (60, 60), (1, 2, 3)))
    with pytest.raises(ValueError):
        find_image(source, template)


def test_find_image_rejects_low_texture_template() -> None:
    source, _ = _sample()
    flat_template = _png(Image.new("RGB", (6, 6), (128, 128, 128)))
    with pytest.raises(ValueError, match="纹理信息不足"):
        find_image(source, flat_template)


def test_find_image_matches_template_at_explicit_larger_scale() -> None:
    source, template = _sample()
    scaled_template = Image.open(BytesIO(template)).resize((9, 9), Image.Resampling.NEAREST)
    canvas = Image.new("RGB", (60, 50), (20, 20, 20))
    canvas.paste(scaled_template, (23, 17))
    matches = find_image(
        _png(canvas), template, threshold=0.90, scales=(1.0, 1.5)
    )
    assert matches
    assert (matches[0].x, matches[0].y) == (23, 17)
    assert (matches[0].width, matches[0].height) == (9, 9)
    assert matches[0].score >= 0.90


def test_find_image_matches_template_at_explicit_smaller_scale() -> None:
    source, template = _sample()
    scaled_template = Image.open(BytesIO(template)).resize((3, 3), Image.Resampling.NEAREST)
    canvas = Image.new("RGB", (40, 30), (20, 20, 20))
    canvas.paste(scaled_template, (15, 11))
    matches = find_image(
        _png(canvas), template, threshold=0.80, scales=(0.5, 1.0)
    )
    assert matches
    assert (matches[0].x, matches[0].y) == (15, 11)
    assert (matches[0].width, matches[0].height) == (3, 3)


@pytest.mark.parametrize(
    "scales",
    [(), (0.1,), (4.1,), (float("nan"),), (True,), (1.0,) * 16, [1.0]],
)
def test_find_image_rejects_invalid_multiscale_options(scales) -> None:
    source, template = _sample()
    with pytest.raises(ValueError, match="多尺度参数"):
        find_image(source, template, scales=scales)


def test_find_image_deduplicates_same_target_across_scales() -> None:
    source, template = _sample()
    matches = find_image(source, template, threshold=0.98, scales=(0.9, 1.0, 1.1))
    assert len(matches) == 1
    assert (matches[0].x, matches[0].y) == (12, 9)

@pytest.mark.parametrize("width,height", [(0, 1), (1, 0), (-1, 10), (4097, 4097)])
def test_find_image_dimension_guard_rejects_invalid_or_oversized_images(
    width: int, height: int
) -> None:
    with pytest.raises(ValueError, match="尺寸无效|像素上限"):
        _validate_image_dimensions(width, height, "找图截图")


def test_find_image_dimension_guard_accepts_exact_pixel_limit() -> None:
    _validate_image_dimensions(4096, 4096, "找图截图")


def test_find_image_rejects_oversized_screenshot_and_template_before_opencv_decode() -> None:
    oversized = _png(Image.new("RGB", (4097, 4097), (20, 20, 20)))
    source, template = _sample()

    with pytest.raises(ValueError, match="像素上限"):
        find_image(oversized, template)

    with pytest.raises(ValueError, match="像素上限"):
        find_image(source, oversized)


def test_find_image_rejects_trailing_png_data_in_either_image():
    source, template = _sample()
    with pytest.raises(ValueError, match="PNG"):
        find_image(source + b"trailing", template)
    with pytest.raises(ValueError, match="PNG"):
        find_image(source, template + b"trailing")


def test_find_image_uses_stored_jpeg_pixels_despite_exif_orientation():
    image = Image.new("RGB", (9, 5), (120, 30, 80))
    exif = Image.Exif()
    exif[274] = 6  # display orientation is rotated 90 degrees
    payload = BytesIO()
    image.save(payload, "JPEG", exif=exif)
    _, decoded = _decode_bgr(payload.getvalue(), label="模板")
    assert decoded.shape == (5, 9, 3)


def test_image_decoder_rejects_decoded_dimension_identity_mismatch(monkeypatch):
    import cv2
    import numpy as np

    source, _ = _sample()
    monkeypatch.setattr(
        cv2, "imdecode", lambda payload, flags: np.zeros((40, 30, 3), dtype=np.uint8)
    )
    with pytest.raises(ValueError, match="实际解码尺寸"):
        _decode_bgr(source, label="截图")


def test_find_image_rejects_animated_webp_before_native_decode():
    source, _ = _sample()
    buffer = BytesIO()
    Image.new("RGB", (4, 3), "red").save(
        buffer, "WEBP", save_all=True,
        append_images=[Image.new("RGB", (4, 3), "blue")], duration=100, loop=0,
    )
    with pytest.raises(ValueError, match="静态单帧"):
        find_image(source, buffer.getvalue())
