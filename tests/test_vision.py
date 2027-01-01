"""截图找色算法测试。"""

from io import BytesIO

import pytest
from mobibot.models import ScreenFrame
from mobibot.vision import ColorMatch, _validate_image_dimensions, find_color


def _png() -> bytes:
    from PIL import Image

    image = Image.new("RGB", (4, 3), (0, 0, 0))
    image.putpixel((1, 0), (255, 0, 0))
    image.putpixel((2, 1), (250, 4, 3))
    image.putpixel((3, 2), (0, 255, 0))
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_find_color_exact_match_returns_row_major_coordinates() -> None:
    matches = find_color(_png(), (255, 0, 0))
    assert matches == [ColorMatch(1, 0, (255, 0, 0))]


def test_find_color_applies_per_channel_tolerance() -> None:
    matches = find_color(_png(), (255, 0, 0), tolerance=5)
    assert matches == [
        ColorMatch(1, 0, (255, 0, 0)),
        ColorMatch(2, 1, (250, 4, 3)),
    ]


def test_find_color_respects_search_region_and_result_limit() -> None:
    matches = find_color(
        _png(), (0, 0, 0), region=(0, 0, 2, 2), max_results=2
    )
    assert matches == [
        ColorMatch(0, 0, (0, 0, 0)),
        ColorMatch(0, 1, (0, 0, 0)),
    ]


def test_find_color_accepts_screen_frame() -> None:
    payload = _png()
    frame = ScreenFrame(1, 1.0, 4, 3, payload)
    import hashlib

    assert find_color(frame, (0, 255, 0)) == [
        ColorMatch(3, 2, (0, 255, 0), hashlib.sha256(payload).hexdigest(), 1, 1.0)
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tolerance": -1},
        {"tolerance": 256},
        {"max_results": 0},
        {"max_results": 5001},
        {"max_results": True},
        {"region": (-1, 0, 2, 2)},
        {"region": (0, 0, 10, 2)},
    ],
)
def test_find_color_rejects_invalid_search_options(kwargs) -> None:
    with pytest.raises(ValueError):
        find_color(_png(), (255, 0, 0), **kwargs)


def test_find_color_rejects_invalid_rgb_and_png() -> None:
    with pytest.raises(ValueError):
        find_color(_png(), (256, 0, 0))
    with pytest.raises(ValueError):
        find_color(b"not png", (255, 0, 0))


def test_find_color_supports_combined_rgb_euclidean_distance() -> None:
    channel_matches = find_color(_png(), (255, 0, 0), tolerance=5, mode="channel")
    distance_matches = find_color(
        _png(), (255, 0, 0), tolerance=6, mode="euclidean"
    )
    assert ColorMatch(2, 1, (250, 4, 3)) in channel_matches
    assert ColorMatch(2, 1, (250, 4, 3)) not in distance_matches

    inclusive_matches = find_color(
        _png(), (255, 0, 0), tolerance=8, mode="euclidean"
    )
    assert ColorMatch(2, 1, (250, 4, 3)) in inclusive_matches


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": "unknown"},
        {"mode": "euclidean", "tolerance": 443},
        {"mode": "channel", "tolerance": 256},
        {"mode": "euclidean", "tolerance": -1},
    ],
)
def test_find_color_rejects_invalid_mode_and_mode_specific_tolerance(kwargs) -> None:
    with pytest.raises(ValueError):
        find_color(_png(), (255, 0, 0), **kwargs)

@pytest.mark.parametrize("width,height", [(0, 10), (10, 0), (-1, 10), (4097, 4097)])
def test_vision_image_dimension_guard_rejects_invalid_or_oversized_images(
    width: int, height: int
) -> None:
    with pytest.raises(ValueError, match="尺寸无效|像素上限"):
        _validate_image_dimensions(width, height, "测试图片")


def test_vision_image_dimension_guard_accepts_android_pixel_limit() -> None:
    _validate_image_dimensions(4096, 4096, "测试图片")


def test_find_color_rejects_oversized_png_before_loading_pixel_data() -> None:
    from PIL import Image

    oversized = BytesIO()
    Image.new("RGB", (4097, 4097), (0, 0, 0)).save(oversized, format="PNG")

    with pytest.raises(ValueError, match="像素上限"):
        find_color(oversized.getvalue(), (0, 0, 0))


def test_raw_color_png_rejects_trailing_data_and_preserves_valid_screen_frame():
    png = _png()
    with pytest.raises(ValueError, match="PNG"):
        find_color(png + b"trailing", (255, 0, 0))
    frame = ScreenFrame(1, 0.0, 4, 3, png)
    import hashlib

    matches = find_color(frame, (255, 0, 0))
    assert matches
    assert all(
        match.frame_sha256 == hashlib.sha256(png).hexdigest() for match in matches
    )
