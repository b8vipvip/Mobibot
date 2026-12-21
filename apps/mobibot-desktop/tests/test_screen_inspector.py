"""抓抓工具的截图坐标与区域映射测试。"""

from mobibot_desktop.widgets.screen_inspector import ScreenImageView, ScreenInspectorPanel
from PySide6.QtCore import QPointF, QRectF


def test_map_center_of_displayed_screenshot_to_original_pixel() -> None:
    rect = QRectF(50, 25, 400, 300)
    assert ScreenImageView.map_to_image(800, 600, rect, QPointF(250, 175)) == (400, 300)


def test_map_rejects_letterbox_and_outside_points() -> None:
    rect = QRectF(100, 50, 200, 400)
    assert ScreenImageView.map_to_image(100, 200, rect, QPointF(99, 100)) is None
    assert ScreenImageView.map_to_image(100, 200, rect, QPointF(301, 100)) is None


def test_map_clamps_last_pixel_without_exceeding_image_bounds() -> None:
    rect = QRectF(0, 0, 200, 400)
    assert ScreenImageView.map_to_image(100, 200, rect, QPointF(199.9, 399.9)) == (99, 199)


def test_map_rejects_invalid_image_dimensions() -> None:
    assert ScreenImageView.map_to_image(0, 200, QRectF(0, 0, 100, 100), QPointF(1, 1)) is None


def test_map_region_returns_original_image_coordinates_for_reverse_drag() -> None:
    rect = QRectF(50, 25, 400, 300)
    assert ScreenImageView.map_region_to_image(
        800, 600, rect, QPointF(350, 250), QPointF(150, 100)
    ) == (200, 150, 401, 301)


def test_map_region_rejects_selection_crossing_outside_image() -> None:
    rect = QRectF(50, 25, 400, 300)
    assert ScreenImageView.map_region_to_image(
        800, 600, rect, QPointF(100, 100), QPointF(500, 350)
    ) is None


def test_parse_target_rgb_accepts_hex_short_and_long_forms() -> None:
    assert ScreenInspectorPanel.parse_target_rgb("#F80") == (255, 136, 0)
    assert ScreenInspectorPanel.parse_target_rgb("#FF8800") == (255, 136, 0)


def test_parse_target_rgb_accepts_comma_separated_channels() -> None:
    assert ScreenInspectorPanel.parse_target_rgb("255, 136, 0") == (255, 136, 0)


def test_parse_target_rgb_rejects_invalid_values() -> None:
    import pytest

    for value in ("", "#GG0000", "#12", "256,0,0", "1,2", "1,a,3"):
        with pytest.raises(ValueError):
            ScreenInspectorPanel.parse_target_rgb(value)
