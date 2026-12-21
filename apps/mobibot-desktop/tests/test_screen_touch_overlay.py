"""投屏触控覆盖层坐标映射测试。"""

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QWidget

from mobibot import ScreenSize
from mobibot_desktop.widgets.screen_touch_overlay import ScreenTouchOverlay


def test_overlay_maps_viewport_center_to_device_center() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    taps: list[tuple[int, int]] = []
    swipes: list[tuple[int, int, int, int]] = []
    rejected: list[str] = []
    overlay = ScreenTouchOverlay(parent, lambda x, y: taps.append((x, y)), lambda *v: swipes.append(v), rejected.append)
    overlay.setGeometry(parent.rect())
    overlay.set_device_size(ScreenSize(width=1080, height=2400))
    assert overlay._map(QPoint(200, 400)) == (540, 1200)
    parent.close()
    app.quit()


def test_overlay_rejects_letterbox_black_bars() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay = ScreenTouchOverlay(parent, lambda *_: None, lambda *_: None, lambda *_: None)
    overlay.setGeometry(parent.rect())
    overlay.set_device_size(ScreenSize(width=1080, height=2400))
    try:
        overlay._map(QPoint(10, 400))
    except ValueError as exc:
        assert "手机画面之外" in str(exc)
    else:
        raise AssertionError("黑边位置必须拒绝映射")
    parent.close()
    app.quit()
