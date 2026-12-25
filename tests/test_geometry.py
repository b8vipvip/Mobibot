import math

import pytest
from mobibot.geometry import ViewportTransform
from mobibot.models import ScreenSize


def test_portrait_device_is_centered_with_horizontal_letterbox():
    transform = ViewportTransform(
        device_size=ScreenSize(width=1080, height=2400),
        viewport_width=1000,
        viewport_height=1000,
    )

    assert transform.scale == pytest.approx(1000 / 2400)
    assert transform.offset_x == pytest.approx(275)
    assert transform.offset_y == pytest.approx(0)


def test_landscape_device_is_centered_with_vertical_letterbox():
    transform = ViewportTransform(
        device_size=ScreenSize(width=2400, height=1080),
        viewport_width=1000,
        viewport_height=1000,
    )

    assert transform.offset_x == pytest.approx(0)
    assert transform.offset_y == pytest.approx(275)


def test_device_to_viewport_and_back_round_trip():
    transform = ViewportTransform(
        device_size=ScreenSize(width=1080, height=2400),
        viewport_width=1000,
        viewport_height=1000,
    )

    viewport_point = transform.to_viewport(540, 1200)

    assert viewport_point == pytest.approx((500, 500))
    assert transform.to_device(*viewport_point) == (540, 1200)


def test_viewport_rejects_click_in_letterbox():
    transform = ViewportTransform(
        device_size=ScreenSize(width=1080, height=2400),
        viewport_width=1000,
        viewport_height=1000,
    )

    with pytest.raises(ValueError, match="水平黑边"):
        transform.to_device(100, 500)


def test_viewport_rejects_device_coordinates_outside_screen():
    transform = ViewportTransform(
        device_size=ScreenSize(width=1080, height=2400),
        viewport_width=1000,
        viewport_height=1000,
    )

    with pytest.raises(ValueError, match="设备 X"):
        transform.to_viewport(1080, 100)


@pytest.mark.parametrize("width,height", [(0, 100), (100, 0), (-1, 100), (True, 100)])
def test_viewport_rejects_invalid_dimensions(width, height):
    with pytest.raises(ValueError, match="视口"):
        ViewportTransform(
            device_size=ScreenSize(width=100, height=200),
            viewport_width=width,
            viewport_height=height,
        )


def test_viewport_rejects_non_finite_coordinates():
    transform = ViewportTransform(
        device_size=ScreenSize(width=100, height=200),
        viewport_width=100,
        viewport_height=200,
    )

    with pytest.raises(TypeError, match="有限数字"):
        transform.to_device(float("nan"), 20)


@pytest.mark.parametrize(
    "width,height",
    [
        (True, 200),
        (100, False),
        (100.5, 200),
        (100, 200.5),
        ("1080", 2400),
    ],
)
def test_screen_size_rejects_non_integer_dimensions(width, height):
    with pytest.raises(TypeError, match="必须是整数"):
        ScreenSize(width=width, height=height)


@pytest.mark.parametrize("width,height", [(0, 200), (100, 0), (-1, 200)])
def test_screen_size_rejects_non_positive_dimensions(width, height):
    with pytest.raises(ValueError, match="必须大于 0"):
        ScreenSize(width=width, height=height)


@pytest.mark.parametrize("width,height,vw,vh", [
    (1080, 2400, 1000, 1000),
    (2400, 1080, 1000, 1000),
    (720, 1600, 503, 891),
    (1080, 1920, 613, 777),
])
def test_fractional_scale_round_trip_preserves_every_device_pixel(width, height, vw, vh):
    transform = ViewportTransform(ScreenSize(width, height), vw, vh)
    for x in range(width):
        assert transform.to_device(*transform.to_viewport(x, 0)) == (x, 0)
    for y in range(height):
        assert transform.to_device(*transform.to_viewport(0, y)) == (0, y)
    for x in (1, width // 2, width - 1):
        boundary, y = transform.to_viewport(x, 0)
        assert transform.to_device(math.nextafter(boundary, -math.inf), y) == (x - 1, 0)
    for y in (1, height // 2, height - 1):
        x, boundary = transform.to_viewport(0, y)
        assert transform.to_device(x, math.nextafter(boundary, -math.inf)) == (0, y - 1)
