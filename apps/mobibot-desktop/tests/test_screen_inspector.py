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



def test_build_python_snippet_for_picked_coordinate() -> None:
    snippet = ScreenInspectorPanel.build_python_snippet(pixel=(123, 456))
    assert "phone.tap(123, 456)" in snippet
    compile(snippet, "<grab-coordinate>", "exec")


def test_build_python_snippet_for_selected_region() -> None:
    snippet = ScreenInspectorPanel.build_python_snippet(region=(10, 20, 300, 400))
    assert "region = (10, 20, 300, 400)" in snippet
    compile(snippet, "<grab-region>", "exec")


def test_build_python_snippet_for_image_template_uses_safe_path_literal() -> None:
    path = r"C:\Mobibot 项目\模板图片.png"
    snippet = ScreenInspectorPanel.build_python_snippet(
        region=(1, 2, 30, 40),
        image_template_path=path,
        image_threshold=0.87,
    )
    assert repr(path) in snippet
    assert "threshold=0.87" in snippet
    assert "region=(1, 2, 30, 40)" in snippet
    compile(snippet, "<grab-image>", "exec")


def test_build_python_snippet_without_selection_is_empty() -> None:
    assert ScreenInspectorPanel.build_python_snippet() == ""



def test_copy_python_snippet_emits_code_for_editor_insertion() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    emitted: list[str] = []
    panel.code_generated.connect(emitted.append)
    panel._selected_pixel = (123, 456)
    panel._copy_python_snippet()

    assert len(emitted) == 1
    assert "phone.tap(123, 456)" in emitted[0]
    assert "phone.tap(123, 456)" in app.clipboard().text()
    panel.close()
    app.processEvents()
