"""抓抓工具：设备截图、坐标拾取、像素放大镜和取色。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QThread, Signal, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mobibot import AdbClient, DeviceInfo, Phone
from mobibot.errors import MobibotError


class _ScreenshotThread(QThread):
    completed = Signal(bytes, str)

    def __init__(self, serial: str, parent: QWidget) -> None:
        super().__init__(parent)
        self._serial = serial

    def run(self) -> None:
        try:
            image = Phone(AdbClient(), self._serial).screenshot()
        except (MobibotError, OSError, ValueError) as exc:
            self.completed.emit(b"", str(exc))
        else:
            self.completed.emit(image, "")


class ScreenImageView(QLabel):
    """按比例显示截图，并把鼠标位置映射回原始图像像素。"""

    pixel_hovered = Signal(int, int, object)
    pixel_selected = Signal(int, int, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._image = QImage()
        self._display_rect = QRectF()
        self.setMinimumSize(360, 260)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMouseTracking(True)
        self.setStyleSheet(
            "background: #17191d; color: #d8dee9; border: 1px solid #343941;"
        )
        self.setText("点击“获取手机截图”后，在图像上移动或点击拾取坐标与颜色。")

    @staticmethod
    def map_to_image(
        image_width: int,
        image_height: int,
        display_rect: QRectF,
        point: QPointF,
    ) -> tuple[int, int] | None:
        if image_width <= 0 or image_height <= 0 or display_rect.isEmpty():
            return None
        if not display_rect.contains(point):
            return None
        x = int((point.x() - display_rect.x()) * image_width / display_rect.width())
        y = int((point.y() - display_rect.y()) * image_height / display_rect.height())
        return min(x, image_width - 1), min(y, image_height - 1)

    @property
    def image(self) -> QImage:
        return self._image

    def set_image(self, image: QImage) -> None:
        self._image = image
        self._render_image()

    def _render_image(self) -> None:
        if self._image.isNull():
            return
        pixmap = QPixmap.fromImage(self._image).scaled(
            self.contentsRect().size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = (self.width() - pixmap.width()) / 2
        y = (self.height() - pixmap.height()) / 2
        self._display_rect = QRectF(x, y, pixmap.width(), pixmap.height())
        self.setPixmap(pixmap)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._render_image()

    def _read_pixel(self, point: QPointF) -> None:
        mapped = self.map_to_image(
            self._image.width(), self._image.height(), self._display_rect, point
        )
        if mapped is None:
            return
        x, y = mapped
        self.pixel_hovered.emit(x, y, self._image.pixelColor(x, y))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._read_pixel(event.position())
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            mapped = self.map_to_image(
                self._image.width(),
                self._image.height(),
                self._display_rect,
                event.position(),
            )
            if mapped is not None:
                x, y = mapped
                self.pixel_selected.emit(x, y, self._image.pixelColor(x, y))
                event.accept()
                return
        super().mousePressEvent(event)


class ScreenInspectorPanel(QGroupBox):
    """从已连接设备获取截图，拾取像素坐标与颜色。"""

    status_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("抓抓工具", parent)
        self._device: DeviceInfo | None = None
        self._thread: _ScreenshotThread | None = None
        self._last_selection = ""
        layout = QVBoxLayout(self)

        toolbar = QHBoxLayout()
        self.capture_button = QPushButton("获取手机截图")
        self.capture_button.clicked.connect(self.capture)
        self.image_size_label = QLabel("尚无截图")
        toolbar.addWidget(self.capture_button)
        toolbar.addWidget(self.image_size_label)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        content = QHBoxLayout()
        self.image_view = ScreenImageView()
        self.image_view.pixel_hovered.connect(self._show_hover)
        self.image_view.pixel_selected.connect(self._select_pixel)
        content.addWidget(self.image_view, 3)

        side = QVBoxLayout()
        self.coordinate_value = QLabel("—")
        self.color_value = QLabel("—")
        self.hex_value = QLabel("—")
        self.magnifier = QLabel("移动鼠标查看像素颜色")
        self.magnifier.setFixedSize(168, 168)
        self.magnifier.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.magnifier.setStyleSheet("background: #20242a; border: 1px solid #555;")
        form = QFormLayout()
        form.addRow("图像坐标：", self.coordinate_value)
        form.addRow("RGB：", self.color_value)
        form.addRow("HEX：", self.hex_value)
        side.addLayout(form)
        side.addWidget(self.magnifier)
        self.copy_button = QPushButton("复制拾取结果")
        self.copy_button.clicked.connect(self._copy_selection)
        self.copy_button.setEnabled(False)
        side.addWidget(self.copy_button)
        side.addStretch(1)
        content.addLayout(side)
        layout.addLayout(content, 1)

    def set_device(self, device: DeviceInfo | None) -> None:
        self._device = device
        self.capture_button.setEnabled(device is not None and device.is_ready)
        if device is None:
            self.status_changed.emit("抓抓工具：请先选择已连接并授权的手机。")

    def capture(self) -> None:
        if self._device is None or not self._device.is_ready:
            self.status_changed.emit("请先选择已连接并授权的手机。")
            return
        if self._thread is not None and self._thread.isRunning():
            self.status_changed.emit("正在获取截图，请稍候。")
            return
        self.capture_button.setEnabled(False)
        self.status_changed.emit(
            f"正在获取设备 {self._device.serial} 的屏幕截图……"
        )
        thread = _ScreenshotThread(self._device.serial, self)
        self._thread = thread
        thread.completed.connect(self._apply_capture)
        thread.finished.connect(self._capture_finished)
        thread.start()

    def _capture_finished(self) -> None:
        self._thread = None
        self.capture_button.setEnabled(
            self._device is not None and self._device.is_ready
        )

    def _apply_capture(self, payload: bytes, error: str) -> None:
        if error:
            self.status_changed.emit(f"截图失败：{error}")
            return
        image = QImage.fromData(payload, "PNG")
        if image.isNull():
            self.status_changed.emit("截图失败：设备返回的 PNG 无法解码。")
            return
        self.image_view.set_image(image)
        self.image_size_label.setText(f"{image.width()} × {image.height()}")
        self.status_changed.emit("截图已更新，可移动鼠标拾取坐标和颜色。")

    def _show_hover(self, x: int, y: int, color) -> None:
        self._show_pixel(x, y, color, selected=False)

    def _select_pixel(self, x: int, y: int, color) -> None:
        self._show_pixel(x, y, color, selected=True)

    def _show_pixel(self, x: int, y: int, color, *, selected: bool) -> None:
        red, green, blue = color.red(), color.green(), color.blue()
        hex_color = f"#{red:02X}{green:02X}{blue:02X}"
        result = (
            f"坐标=({x}, {y}) RGB=({red}, {green}, {blue}) HEX={hex_color}"
        )
        self.coordinate_value.setText(f"({x}, {y})")
        self.color_value.setText(f"({red}, {green}, {blue})")
        self.hex_value.setText(hex_color)
        text_color = "#000" if red + green + blue > 380 else "#fff"
        image = self.image_view.image
        if not image.isNull():
            radius = 8
            left = max(0, x - radius)
            top = max(0, y - radius)
            right = min(image.width(), x + radius + 1)
            bottom = min(image.height(), y + radius + 1)
            sample = image.copy(left, top, right - left, bottom - top)
            zoomed = sample.scaled(
                self.magnifier.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            self.magnifier.setPixmap(QPixmap.fromImage(zoomed))
        self.magnifier.setStyleSheet(
            "background: " + hex_color + "; color: " + text_color + "; border: 1px solid #777;"
        )
        self.magnifier.setToolTip(hex_color + " (" + str(x) + ", " + str(y) + ")")
        if selected:
            self._last_selection = result
            self.copy_button.setEnabled(True)
            self.status_changed.emit(f"已拾取：{result}")

    def _copy_selection(self) -> None:
        if not self._last_selection:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self._last_selection)
        self.status_changed.emit("已复制坐标与颜色信息。")
