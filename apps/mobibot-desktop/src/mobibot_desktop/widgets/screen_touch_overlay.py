"""投屏画面鼠标触控覆盖层：将 Qt 视口坐标转换为 Android 屏幕坐标。"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QWidget

from mobibot import ScreenSize, ViewportTransform


class ScreenTouchOverlay(QWidget):
    """覆盖在 scrcpy 画面上的透明输入层。

    单击转换为 SDK tap；按下后移动再释放转换为 SDK swipe。
    黑边区域拒绝操作。视口使用 Qt 逻辑像素，设备尺寸使用 Android
    逻辑屏幕像素，由 ViewportTransform 负责等比缩放与居中偏移。
    """

    def __init__(
        self,
        parent: QWidget,
        on_tap: Callable[[int, int], None],
        on_swipe: Callable[[int, int, int, int], None],
        on_rejected: Callable[[str], None],
    ) -> None:
        super().__init__(parent)
        self._on_tap = on_tap
        self._on_swipe = on_swipe
        self._on_rejected = on_rejected
        self._device_size: ScreenSize | None = None
        self._press_position: QPoint | None = None
        self._last_position: QPoint | None = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")
        parent.installEventFilter(self)
        self.hide()

    def set_device_size(self, size: ScreenSize | None) -> None:
        self._device_size = size
        self._press_position = None
        self._last_position = None
        self.setEnabled(size is not None)

    def resize_to_parent(self) -> None:
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
            self.raise_()


    def eventFilter(self, watched: object, event: QEvent) -> bool:
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
            self.raise_()
        return super().eventFilter(watched, event)

    def _map(self, point: QPoint) -> tuple[int, int]:
        if self._device_size is None:
            raise ValueError("尚未获取手机屏幕分辨率")
        if self.width() <= 0 or self.height() <= 0:
            raise ValueError("投屏视口尺寸无效")
        transform = ViewportTransform(
            self._device_size,
            self.width(),
            self.height(),
        )
        return transform.to_device(point.x(), point.y())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        self._press_position = event.position().toPoint()
        self._last_position = self._press_position
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press_position is not None:
            self._last_position = event.position().toPoint()
            event.accept()
            return
        event.ignore()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._press_position is None:
            event.ignore()
            return
        start = self._press_position
        end = event.position().toPoint()
        self._press_position = None
        self._last_position = None
        try:
            x1, y1 = self._map(start)
            x2, y2 = self._map(end)
        except ValueError as exc:
            self._on_rejected(str(exc))
            event.accept()
            return

        if (end - start).manhattanLength() <= 8:
            self._on_tap(x2, y2)
        else:
            self._on_swipe(x1, y1, x2, y2)
        event.accept()
