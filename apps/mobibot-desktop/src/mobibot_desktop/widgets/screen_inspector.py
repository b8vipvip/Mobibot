"""抓抓工具：设备截图、坐标拾取、像素放大镜、取色和区域框选。"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
import os
from pathlib import Path
import tempfile
from threading import Event

from mobibot import AdbClient, DeviceInfo, Phone, TextMatch, find_text
from mobibot.errors import MobibotError
from mobibot.project_assets import load_relative_template
from mobibot.vision import ColorMatch, ImageMatch, find_color, find_image
from mobibot_desktop.template_library import TemplateLibrary
from mobibot_desktop.visual_payloads import validate_screenshot_png, validate_template_image
from PySide6.QtCore import (
    QBuffer, QIODevice, QObject, QPointF, QRectF, QSaveFile, QStandardPaths, QThread, Signal, Slot, Qt,
)
from PySide6.QtGui import QFont, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class _ScreenshotThread(QThread):
    completed = Signal(bytes, str)

    def __init__(
        self, serial: str, parent: QWidget, *, approved_device: DeviceInfo | None = None,
    ) -> None:
        super().__init__(parent)
        self._serial = serial
        self._approved_device = approved_device
        self._cancelled = Event()

    def cancel_pending(self) -> None:
        self._cancelled.set()

    def run(self) -> None:
        try:
            if self._cancelled.is_set():
                return
            adb = AdbClient()
            approved = self._approved_device
            if approved is not None:
                if approved.serial != self._serial or not approved.is_ready:
                    raise ValueError("截图设备与确认连接不一致")
                if approved.transport_id is not None:
                    adb = adb.bound_to(approved)
            if self._cancelled.is_set():
                return
            phone = Phone(adb, self._serial)
            if self._cancelled.is_set():
                return
            image = phone.screenshot()
        except (MobibotError, OSError, ValueError) as exc:
            if not self._cancelled.is_set():
                self.completed.emit(b"", str(exc))
        else:
            # A sent screenshot cannot be undone; do not publish it after revocation.
            if not self._cancelled.is_set():
                self.completed.emit(image, "")


class _ColorSearchThread(QThread):
    completed = Signal(object, str)

    def __init__(self, payload, target_rgb, tolerance, region, mode, parent):
        super().__init__(parent)
        self.payload = payload
        self.target_rgb = target_rgb
        self.tolerance = tolerance
        self.region = region
        self.mode = mode

    def run(self) -> None:
        try:
            matches = find_color(
                self.payload,
                self.target_rgb,
                tolerance=self.tolerance,
                region=self.region,
                max_results=500,
                mode=self.mode,
            )
        except (RuntimeError, ValueError, OSError) as exc:
            self.completed.emit([], str(exc))
        else:
            self.completed.emit(matches, "")


class _ImageSearchThread(QThread):
    completed = Signal(object, str)

    def __init__(self, payload, template, threshold, region, parent):
        super().__init__(parent)
        self.payload = payload
        self.template = template
        self.threshold = threshold
        self.region = region

    def run(self) -> None:
        try:
            matches = find_image(
                self.payload,
                self.template,
                threshold=self.threshold,
                region=self.region,
                max_results=20,
            )
        except (RuntimeError, ValueError, OSError) as exc:
            self.completed.emit([], str(exc))
        else:
            self.completed.emit(matches, "")


class _OCRSearchThread(QThread):
    completed = Signal(object, str)

    def __init__(self, payload, language, min_confidence, region, parent):
        super().__init__(parent)
        self.payload = payload
        self.language = language
        self.min_confidence = min_confidence
        self.region = region

    def run(self) -> None:
        try:
            matches = find_text(
                self.payload,
                language=self.language,
                min_confidence=self.min_confidence,
                region=self.region,
                max_results=100,
                timeout=10.0,
            )
        except (RuntimeError, TimeoutError, ValueError, OSError) as exc:
            self.completed.emit([], str(exc))
        else:
            self.completed.emit(matches, "")


@dataclass(frozen=True)
class ScreenshotAnnotation:
    kind: str
    x1: int
    y1: int
    x2: int
    y2: int
    text: str = ""


class ScreenImageView(QLabel):
    """按比例显示截图，支持像素拾取和矩形区域选择。"""

    pixel_hovered = Signal(int, int, object)
    pixel_selected = Signal(int, int, object)
    region_selected = Signal(int, int, int, int)
    annotation_added = Signal(int, int, int, int)
    annotation_text_requested = Signal(int, int)
    annotation_changed = Signal()
    annotation_error = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._image = QImage()
        self._image_revision = 0
        self._display_rect = QRectF()
        self._press_point: QPointF | None = None
        self._current_point: QPointF | None = None
        self._selected_region: tuple[int, int, int, int] | None = None
        self._annotation_mode = False
        self._annotation_tool = "rectangle"
        self._annotations: list[ScreenshotAnnotation] = []
        self._redo_annotations: list[ScreenshotAnnotation] = []
        self._image_matches: list[ImageMatch] = []
        self._text_matches: list[TextMatch] = []
        self.setMinimumSize(360, 260)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMouseTracking(True)
        self.setStyleSheet(
            "background: #17191d; color: #d8dee9; border: 1px solid #343941;"
        )
        self.setText("点击“获取手机截图”后，可移动鼠标拾取像素，拖动框选区域。")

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

    @classmethod
    def map_region_to_image(
        cls,
        image_width: int,
        image_height: int,
        display_rect: QRectF,
        start: QPointF,
        end: QPointF,
    ) -> tuple[int, int, int, int] | None:
        first = cls.map_to_image(image_width, image_height, display_rect, start)
        last = cls.map_to_image(image_width, image_height, display_rect, end)
        if first is None or last is None:
            return None
        x1, y1 = first
        x2, y2 = last
        left, top = min(x1, x2), min(y1, y2)
        return left, top, abs(x2 - x1) + 1, abs(y2 - y1) + 1

    @property
    def image(self) -> QImage:
        return self._image

    @property
    def image_revision(self) -> int:
        return self._image_revision

    def set_image(self, image: QImage) -> None:
        self._image_revision += 1
        self._image = image
        self._press_point = None
        self._current_point = None
        self._selected_region = None
        self._image_matches = []
        self._text_matches = []
        self._annotations = []
        self._redo_annotations = []
        self._color_matches: list[ColorMatch] = []
        self._selected_color_point: tuple[int, int] | None = None
        # QLabel.setPixmap 不会在后续 QImage 变为空时自动清除旧 pixmap。
        # 设备切换时必须先清空控件，避免界面仍显示上一台手机的截图。
        self.clear()
        if self._image.isNull():
            self.setText("请先选择已连接设备并获取截图。")
            self._display_rect = QRectF()
            return
        self._render_image()

    def set_image_matches(self, matches: list[ImageMatch]) -> None:
        self._image_matches = matches
        self.update()

    def set_text_matches(self, matches: list[TextMatch]) -> None:
        self._text_matches = matches
        self.update()

    def set_color_matches(
        self, matches: list[ColorMatch], selected: tuple[int, int] | None = None
    ) -> None:
        self._color_matches = list(matches)
        self._selected_color_point = selected
        self.update()

    @property
    def annotations(self) -> tuple[tuple[int, int, int, int], ...]:
        return tuple(
            (item.x1, item.y1, item.x2 - item.x1, item.y2 - item.y1)
            for item in self._annotations
            if item.kind == "rectangle"
        )

    @property
    def annotation_items(self) -> tuple[ScreenshotAnnotation, ...]:
        return tuple(self._annotations)

    def set_annotation_mode(self, enabled: bool) -> None:
        self._annotation_mode = bool(enabled)
        self._press_point = None
        self._current_point = None
        self.update()

    def set_annotation_tool(self, tool: str) -> None:
        if tool not in {"rectangle", "arrow", "text"}:
            raise ValueError("不支持的截图标注工具")
        if tool != self._annotation_tool:
            # A pending drag belongs to the tool active at press time.
            self._press_point = None
            self._current_point = None
            self._annotation_tool = tool
            self.update()

    @property
    def can_undo_annotation(self) -> bool:
        return bool(self._annotations)

    @property
    def can_redo_annotation(self) -> bool:
        return bool(self._redo_annotations)

    def _append_annotation(self, item: ScreenshotAnnotation) -> None:
        if len(self._annotations) >= 1000:
            raise ValueError("单张截图最多允许 1000 项标注")
        self._annotations.append(item)
        self._redo_annotations.clear()
        self.annotation_changed.emit()
        self.update()

    def add_annotation(self, bounds: tuple[int, int, int, int]) -> None:
        x, y, width, height = bounds
        if (
            self._image.isNull()
            or x < 0
            or y < 0
            or width <= 0
            or height <= 0
            or x + width > self._image.width()
            or y + height > self._image.height()
        ):
            raise ValueError("标注矩形必须位于截图范围内且宽高大于零")
        self._append_annotation(ScreenshotAnnotation("rectangle", x, y, x + width, y + height))

    def add_arrow_annotation(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        x1, y1 = start
        x2, y2 = end
        if (
            self._image.isNull()
            or min(x1, y1, x2, y2) < 0
            or max(x1, x2) >= self._image.width()
            or max(y1, y2) >= self._image.height()
            or (x1 == x2 and y1 == y2)
        ):
            raise ValueError("箭头起点和终点必须位于截图范围内且不能重合")
        self._append_annotation(ScreenshotAnnotation("arrow", x1, y1, x2, y2))

    def add_text_annotation(self, x: int, y: int, text: str) -> None:
        value = text.strip()
        if (
            self._image.isNull()
            or x < 0
            or y < 0
            or x >= self._image.width()
            or y >= self._image.height()
            or not value
            or len(value) > 500
        ):
            raise ValueError("文字标注需要有效截图坐标和 1～500 字符的文字")
        self._append_annotation(ScreenshotAnnotation("text", x, y, x, y, value))

    def undo_annotation(self) -> bool:
        if not self._annotations:
            return False
        self._redo_annotations.append(self._annotations.pop())
        self.annotation_changed.emit()
        self.update()
        return True

    def redo_annotation(self) -> bool:
        if not self._redo_annotations:
            return False
        self._annotations.append(self._redo_annotations.pop())
        self.annotation_changed.emit()
        self.update()
        return True

    def _screenshot_identity(self) -> str:
        """Hash the visible image pixels, independent of Qt's storage format."""
        width, height = self._image.width(), self._image.height()
        if self._image.isNull() or not (0 < width * height <= 32_000_000):
            raise ValueError("截图为空或超过标注身份校验的像素限制")
        normalized = self._image.convertToFormat(QImage.Format.Format_RGBA8888)
        if normalized.isNull():
            raise ValueError("无法转换截图像素以校验身份")
        pixels = normalized.constBits()
        stride = normalized.bytesPerLine()
        row_bytes = width * 4
        digest = hashlib.sha256(b"mobibot-annotation-rgba8888-v2\0")
        digest.update(width.to_bytes(4, "big"))
        digest.update(height.to_bytes(4, "big"))
        if stride == row_bytes:
            digest.update(pixels[: row_bytes * height])
        else:
            for row in range(height):
                start = row * stride
                digest.update(pixels[start: start + row_bytes])
        return digest.hexdigest()

    def annotation_project_data(self) -> dict:
        if self._image.isNull():
            raise ValueError("没有可保存标注的截图")
        return {
            "schema_version": 2,
            "screenshot_sha256": self._screenshot_identity(),
            "screenshot_width": self._image.width(),
            "screenshot_height": self._image.height(),
            "annotations": [
                {
                    "kind": item.kind,
                    "x1": item.x1,
                    "y1": item.y1,
                    "x2": item.x2,
                    "y2": item.y2,
                    "text": item.text,
                }
                for item in self._annotations
            ],
        }

    def load_annotation_project_data(
        self, data: object, *, allow_legacy: bool = False
    ) -> None:
        if (
            not isinstance(data, dict)
            or type(data.get("schema_version")) is not int
            or data.get("schema_version") not in {1, 2}
        ):
            raise ValueError("不支持的截图标注文件版本")
        version = data["schema_version"]
        if version == 1 and not allow_legacy:
            raise ValueError("旧标注文件没有截图身份，需要明确确认后才能加载")
        if self._image.isNull():
            raise ValueError("请先获取与标注文件对应的手机截图")
        saved_size = (data.get("screenshot_width"), data.get("screenshot_height"))
        current_size = (self._image.width(), self._image.height())
        if any(type(value) is not int for value in saved_size) or saved_size != current_size:
            raise ValueError("标注文件的截图尺寸与当前截图不一致，已拒绝加载")
        if version == 2:
            identity = data.get("screenshot_sha256")
            if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{64}", identity):
                raise ValueError("标注文件缺少有效截图身份")
            if identity != self._screenshot_identity():
                raise ValueError("标注文件的截图像素与当前截图不一致，已拒绝加载")
        raw_items = data.get("annotations")
        if not isinstance(raw_items, list) or len(raw_items) > 1000:
            raise ValueError("标注列表格式无效或超过 1000 项限制")
        parsed: list[ScreenshotAnnotation] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                raise ValueError("标注项目格式无效")
            kind = raw.get("kind")
            coords = [raw.get(key) for key in ("x1", "y1", "x2", "y2")]
            if (
                not isinstance(kind, str)
                or kind not in {"rectangle", "arrow", "text"}
                or any(type(value) is not int for value in coords)
            ):
                raise ValueError("标注类型或坐标格式无效")
            x1, y1, x2, y2 = coords
            if not (0 <= x1 < self._image.width() and 0 <= y1 < self._image.height()):
                raise ValueError("标注起点超出当前截图范围")
            if kind == "rectangle":
                valid = x1 < x2 <= self._image.width() and y1 < y2 <= self._image.height()
            elif kind == "arrow":
                valid = (
                    0 <= x2 < self._image.width()
                    and 0 <= y2 < self._image.height()
                    and (x1, y1) != (x2, y2)
                )
            else:
                valid = (
                    x2 == x1
                    and y2 == y1
                    and isinstance(raw.get("text"), str)
                    and 0 < len(raw["text"].strip()) <= 500
                )
            label = raw.get("text", "")
            if not valid or not isinstance(label, str) or (kind != "text" and label):
                raise ValueError("标注坐标或文字内容无效")
            parsed.append(ScreenshotAnnotation(kind, x1, y1, x2, y2, label))
        self._annotations = parsed
        self._redo_annotations.clear()
        self.annotation_changed.emit()
        self.update()

    def add_gesture_rectangle(self, bounds: tuple[int, int, int, int]) -> bool:
        try:
            self.add_annotation(bounds)
        except ValueError as exc:
            self.annotation_error.emit(str(exc))
            return False
        return True

    def add_gesture_arrow(self, start: tuple[int, int], end: tuple[int, int]) -> bool:
        try:
            self.add_arrow_annotation(start, end)
        except ValueError as exc:
            self.annotation_error.emit(str(exc))
            return False
        return True

    def clear_annotations(self) -> None:
        self._annotations.clear()
        self._redo_annotations.clear()
        self.annotation_changed.emit()
        self.update()

    def _render_image(self) -> None:
        if self._image.isNull():
            return
        content_rect = self.contentsRect()
        pixmap = QPixmap.fromImage(self._image).scaled(
            content_rect.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = content_rect.x() + (content_rect.width() - pixmap.width()) / 2
        y = content_rect.y() + (content_rect.height() - pixmap.height()) / 2
        self._display_rect = QRectF(x, y, pixmap.width(), pixmap.height())
        self.setPixmap(pixmap)
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        before = self._display_rect
        self._render_image()
        if self._display_rect != before:
            # Viewport coordinates captured before resizing no longer refer
            # to the same image pixels. Cancel an unfinished gesture.
            self._press_point = None
            self._current_point = None
            self.update()

    def _read_pixel(self, point: QPointF) -> None:
        mapped = self.map_to_image(
            self._image.width(), self._image.height(), self._display_rect, point
        )
        if mapped is None:
            return
        x, y = mapped
        self.pixel_hovered.emit(x, y, self._image.pixelColor(x, y))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press_point is not None:
            self._current_point = event.position()
            self.update()
        else:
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
                self._press_point = event.position()
                self._current_point = event.position()
                self._selected_region = None
                self.update()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._press_point is None:
            super().mouseReleaseEvent(event)
            return
        start = self._press_point
        end = event.position()
        self._press_point = None
        self._current_point = None
        if (end - start).manhattanLength() >= 5:
            region = self.map_region_to_image(
                self._image.width(), self._image.height(), self._display_rect, start, end
            )
            if region is not None:
                if self._annotation_mode and self._annotation_tool == "rectangle":
                    if self.add_gesture_rectangle(region):
                        self.annotation_added.emit(*region)
                elif self._annotation_mode and self._annotation_tool == "arrow":
                    first = self.map_to_image(
                        self._image.width(), self._image.height(), self._display_rect, start
                    )
                    last = self.map_to_image(
                        self._image.width(), self._image.height(), self._display_rect, end
                    )
                    if first is not None and last is not None and first != last:
                        self.add_gesture_arrow(first, last)
                elif not self._annotation_mode:
                    self._selected_region = region
                    self.region_selected.emit(*region)
                # Text annotations are click-only. A drag in text mode must
                # not silently fall through into the ordinary region picker.
                self.update()
                event.accept()
                return
        mapped = self.map_to_image(
            self._image.width(), self._image.height(), self._display_rect, end
        )
        if mapped is not None and self._annotation_mode and self._annotation_tool == "text":
            self.annotation_text_requested.emit(*mapped)
        elif mapped is not None and not self._annotation_mode:
            x, y = mapped
            self.pixel_selected.emit(x, y, self._image.pixelColor(x, y))
        self.update()
        event.accept()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        region = self._selected_region
        if (
            region is None and self._press_point is not None and self._current_point is not None
            and not (self._annotation_mode and self._annotation_tool == "text")
        ):
            region = self.map_region_to_image(
                self._image.width(),
                self._image.height(),
                self._display_rect,
                self._press_point,
                self._current_point,
            )
        if self._image.isNull():
            return
        scale_x = self._display_rect.width() / self._image.width()
        scale_y = self._display_rect.height() / self._image.height()
        painter = QPainter(self)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if region is not None:
            x, y, width, height = region
            rect = QRectF(
                self._display_rect.x() + x * scale_x,
                self._display_rect.y() + y * scale_y,
                width * scale_x,
                height * scale_y,
            )
            painter.setPen(
                QPen(
                    Qt.GlobalColor.red if self._annotation_mode else Qt.GlobalColor.yellow,
                    2,
                )
            )
            painter.drawRect(rect)
        painter.setPen(QPen(Qt.GlobalColor.red, 2))
        painter.setFont(QFont("Microsoft YaHei", 10, QFont.Weight.Bold))
        for index, item in enumerate(self._annotations, start=1):
            first = QPointF(
                self._display_rect.x() + item.x1 * scale_x,
                self._display_rect.y() + item.y1 * scale_y,
            )
            last = QPointF(
                self._display_rect.x() + item.x2 * scale_x,
                self._display_rect.y() + item.y2 * scale_y,
            )
            if item.kind == "rectangle":
                painter.drawRect(QRectF(first, last).normalized())
                painter.drawText(first + QPointF(4, 16), str(index))
            elif item.kind == "arrow":
                painter.drawLine(first, last)
                import math
                angle = math.atan2(last.y() - first.y(), last.x() - first.x())
                for delta in (-0.45, 0.45):
                    point = QPointF(
                        last.x() - 12 * math.cos(angle + delta),
                        last.y() - 12 * math.sin(angle + delta),
                    )
                    painter.drawLine(last, point)
                painter.drawText(first + QPointF(4, -4), str(index))
            elif item.kind == "text":
                painter.drawText(first + QPointF(4, -4), f"{index}. {item.text}")
        painter.setPen(QPen(Qt.GlobalColor.green, 2))
        for match in self._image_matches:
            match_rect = QRectF(
                self._display_rect.x() + match.x * scale_x,
                self._display_rect.y() + match.y * scale_y,
                match.width * scale_x,
                match.height * scale_y,
            )
            painter.drawRect(match_rect)
        painter.setPen(QPen(Qt.GlobalColor.magenta, 2))
        for match in self._color_matches:
            center_x = self._display_rect.x() + (match.x + 0.5) * scale_x
            center_y = self._display_rect.y() + (match.y + 0.5) * scale_y
            painter.drawEllipse(QPointF(center_x, center_y), 4, 4)
        if self._selected_color_point is not None:
            x, y = self._selected_color_point
            center_x = self._display_rect.x() + (x + 0.5) * scale_x
            center_y = self._display_rect.y() + (y + 0.5) * scale_y
            painter.setPen(QPen(Qt.GlobalColor.yellow, 3))
            painter.drawEllipse(QPointF(center_x, center_y), 7, 7)
        painter.setPen(QPen(Qt.GlobalColor.cyan, 2))
        for match in self._text_matches:
            text_rect = QRectF(
                self._display_rect.x() + match.x * scale_x,
                self._display_rect.y() + match.y * scale_y,
                match.width * scale_x,
                match.height * scale_y,
            )
            painter.drawRect(text_rect)
        painter.end()


class _VisualWorkerRelay(QObject):
    """Deliver queued GUI callbacks only while the exact visual worker owns its slot."""

    def __init__(self, panel, owner, attribute, on_result, on_finished):
        super().__init__(panel)
        self._panel = panel
        self._owner = owner
        self._attribute = attribute
        self._on_result = on_result
        self._on_finished = on_finished

    def _is_current(self):
        return getattr(self._panel, self._attribute) is self._owner

    @Slot(bytes, str)
    def capture_result(self, payload, error):
        if self._is_current():
            self._on_result(payload, error)

    @Slot(object, str)
    def search_result(self, matches, error):
        if self._is_current():
            self._on_result(matches, error)

    @Slot()
    def finished(self):
        try:
            if self._is_current():
                self._on_finished()
        finally:
            if self._panel._visual_worker_relays.get(self._attribute) is self:
                self._panel._visual_worker_relays.pop(self._attribute, None)
            self.deleteLater()


class ScreenInspectorPanel(QGroupBox):
    """从已连接设备获取截图，拾取像素坐标与颜色并框选区域。"""

    status_changed = Signal(str)
    code_generated = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("抓抓工具", parent)
        self._device: DeviceInfo | None = None
        self._thread: _ScreenshotThread | None = None
        self._visual_worker_relays: dict[str, _VisualWorkerRelay] = {}
        self._capture_invalidated = False
        self._last_selection = ""
        self._last_region = ""
        self._region_bounds = None
        self._png_payload = None
        self._screenshot_revision = 0
        self._color_search_revision = 0
        self._image_search_revision = 0
        self._color_thread = None
        self._color_matches: list[ColorMatch] = []
        self._selected_color_match: ColorMatch | None = None
        self._color_search_options: (
            tuple[tuple[int, int, int], int, str, tuple[int, int, int, int] | None]
            | None
        ) = None
        self._ocr_search_options: (
            tuple[str, int, tuple[int, int, int, int] | None] | None
        ) = None
        self._template_payload: bytes | None = None
        self._template_path = ""
        self._image_search_options: (
            tuple[str, float, tuple[int, int, int, int] | None, str, int] | None
        ) = None
        app_data = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        ) or str(Path.home() / ".mobibot")
        self._template_library = TemplateLibrary(Path(app_data) / "templates")
        self._image_thread: _ImageSearchThread | None = None
        self._ocr_thread: _OCRSearchThread | None = None
        self._ocr_search_revision = 0
        self._ocr_search_options: tuple[str, int, tuple[int, int, int, int] | None] | None = None
        self._text_matches: list[TextMatch] = []
        self._selected_text_match: TextMatch | None = None
        self._image_matches: list[ImageMatch] = []
        self._selected_image_match: ImageMatch | None = None
        self._selected_pixel: tuple[int, int] | None = None
        layout = QVBoxLayout(self)

        toolbar = QHBoxLayout()
        self.capture_button = QPushButton("获取手机截图")
        self.capture_button.clicked.connect(self.capture)
        self.image_size_label = QLabel("尚无截图")
        toolbar.addWidget(self.capture_button)
        toolbar.addWidget(self.image_size_label)
        self.interaction_mode_combo = QComboBox()
        self.interaction_mode_combo.addItem("像素拾取 / 区域框选", "inspect")
        self.interaction_mode_combo.addItem("截图标注", "annotate")
        self.interaction_mode_combo.currentIndexChanged.connect(
            lambda _index: self.image_view.set_annotation_mode(
                self.interaction_mode_combo.currentData() == "annotate"
            )
        )
        toolbar.addWidget(self.interaction_mode_combo)
        self.annotation_tool_combo = QComboBox()
        self.annotation_tool_combo.addItem("矩形", "rectangle")
        self.annotation_tool_combo.addItem("箭头", "arrow")
        self.annotation_tool_combo.addItem("文字", "text")
        self.annotation_tool_combo.currentIndexChanged.connect(
            lambda _index: self.image_view.set_annotation_tool(self.annotation_tool_combo.currentData())
        )
        toolbar.addWidget(self.annotation_tool_combo)
        self.export_annotations_button = QPushButton("导出标注截图")
        self.export_annotations_button.clicked.connect(self._export_annotated_screenshot)
        self.export_annotations_button.setEnabled(False)
        toolbar.addWidget(self.export_annotations_button)
        self.save_annotation_project_button = QPushButton("保存标注项目")
        self.save_annotation_project_button.clicked.connect(self._save_annotation_project)
        self.save_annotation_project_button.setEnabled(False)
        toolbar.addWidget(self.save_annotation_project_button)
        self.load_annotation_project_button = QPushButton("加载标注项目")
        self.load_annotation_project_button.clicked.connect(self._load_annotation_project)
        self.load_annotation_project_button.setEnabled(False)
        toolbar.addWidget(self.load_annotation_project_button)
        self.clear_annotations_button = QPushButton("清除标注")
        self.clear_annotations_button.clicked.connect(self._clear_annotations)
        self.clear_annotations_button.setEnabled(False)
        toolbar.addWidget(self.clear_annotations_button)
        self.undo_annotation_button = QPushButton("撤销标注")
        self.undo_annotation_button.clicked.connect(self._undo_annotation)
        self.undo_annotation_button.setEnabled(False)
        toolbar.addWidget(self.undo_annotation_button)
        self.redo_annotation_button = QPushButton("恢复标注")
        self.redo_annotation_button.clicked.connect(self._redo_annotation)
        self.redo_annotation_button.setEnabled(False)
        toolbar.addWidget(self.redo_annotation_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        content = QHBoxLayout()
        self.image_view = ScreenImageView()
        self.image_view.pixel_hovered.connect(self._show_hover)
        self.image_view.pixel_selected.connect(self._select_pixel)
        self.image_view.region_selected.connect(self._select_region)
        self.image_view.annotation_added.connect(self._on_annotation_added)
        self.image_view.annotation_error.connect(self.status_changed.emit)
        self.image_view.annotation_text_requested.connect(self._request_annotation_text)
        self.image_view.annotation_changed.connect(self._sync_annotation_controls)
        content.addWidget(self.image_view, 3)

        side_widget = QWidget()
        side_widget.setMinimumWidth(260)
        side = QVBoxLayout(side_widget)
        self.coordinate_value = QLabel("—")
        self.color_value = QLabel("—")
        self.hex_value = QLabel("—")
        self.region_value = QLabel("未框选")
        self.magnifier = QLabel("移动鼠标查看像素颜色")
        self.magnifier.setFixedSize(168, 168)
        self.magnifier.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.magnifier.setStyleSheet("background: #20242a; border: 1px solid #555;")
        form = QFormLayout()
        form.addRow("图像坐标：", self.coordinate_value)
        form.addRow("RGB：", self.color_value)
        form.addRow("HEX：", self.hex_value)
        form.addRow("区域 (x,y,w,h)：", self.region_value)
        side.addLayout(form)
        side.addWidget(self.magnifier)
        self.copy_button = QPushButton("复制拾取结果")
        self.copy_button.clicked.connect(self._copy_selection)
        self.copy_button.setEnabled(False)
        side.addWidget(self.copy_button)
        self.copy_region_button = QPushButton("复制区域坐标")
        self.copy_region_button.clicked.connect(self._copy_region)
        self.copy_region_button.setEnabled(False)
        side.addWidget(self.copy_region_button)
        self.copy_python_button = QPushButton("生成并插入 Python 代码")
        self.copy_python_button.clicked.connect(self._copy_python_snippet)
        self.copy_python_button.setEnabled(False)
        side.addWidget(self.copy_python_button)

        color_form = QFormLayout()
        self.target_color_input = QLineEdit("#FF5020")
        self.target_color_input.setPlaceholderText("#RRGGBB 或 R,G,B")
        self.color_mode_combo = QComboBox()
        self.color_mode_combo.addItem("逐通道容差", "channel")
        self.color_mode_combo.addItem("综合色差（RGB 欧氏距离）", "euclidean")
        self.color_mode_combo.currentIndexChanged.connect(
            self._update_color_tolerance_range
        )
        self.tolerance_label = QLabel("通道容差：")
        self.tolerance_input = QSpinBox()
        self.tolerance_input.setRange(0, 255)
        self.tolerance_input.setValue(12)
        color_form.addRow("目标颜色：", self.target_color_input)
        color_form.addRow("匹配模式：", self.color_mode_combo)
        color_form.addRow(self.tolerance_label, self.tolerance_input)
        self._update_color_tolerance_range()
        side.addLayout(color_form)
        self.find_color_button = QPushButton("在截图中找色")
        self.find_color_button.clicked.connect(self._start_color_search)
        self.find_color_button.setEnabled(False)
        side.addWidget(self.find_color_button)
        self.color_results = QListWidget()
        self.color_results.setMaximumHeight(150)
        self.color_results.currentRowChanged.connect(self._select_color_result)
        side.addWidget(self.color_results)
        self.copy_color_result_button = QPushButton("生成并插入找色定位代码")
        self.copy_color_result_button.clicked.connect(self._copy_color_result)
        self.copy_color_result_button.setEnabled(False)
        side.addWidget(self.copy_color_result_button)

        ocr_form = QFormLayout()
        self.ocr_language_input = QLineEdit("chi_sim+eng")
        self.ocr_language_input.setPlaceholderText("例如 chi_sim+eng")
        self.ocr_confidence_input = QSpinBox()
        self.ocr_confidence_input.setRange(0, 100)
        self.ocr_confidence_input.setValue(40)
        ocr_form.addRow("OCR 语言：", self.ocr_language_input)
        ocr_form.addRow("最低置信度：", self.ocr_confidence_input)
        side.addLayout(ocr_form)
        self.find_text_button = QPushButton("识别截图文字")
        self.find_text_button.clicked.connect(self._start_text_search)
        self.find_text_button.setEnabled(False)
        side.addWidget(self.find_text_button)
        self.text_results = QListWidget()
        self.text_results.setMaximumHeight(150)
        self.text_results.currentRowChanged.connect(self._select_text_result)
        side.addWidget(self.text_results)
        self.copy_text_result_button = QPushButton("生成并插入文字定位代码")
        self.copy_text_result_button.clicked.connect(self._copy_text_result)
        self.copy_text_result_button.setEnabled(False)
        side.addWidget(self.copy_text_result_button)

        image_form = QFormLayout()
        self.template_path_label = QLabel("未选择模板图片")
        self.template_path_label.setWordWrap(True)
        image_form.addRow("模板图片：", self.template_path_label)
        self.image_threshold_input = QDoubleSpinBox()
        self.image_threshold_input.setRange(0.0, 1.0)
        self.image_threshold_input.setSingleStep(0.01)
        self.image_threshold_input.setDecimals(2)
        self.image_threshold_input.setValue(0.90)
        image_form.addRow("相似度阈值：", self.image_threshold_input)
        side.addLayout(image_form)
        template_actions = QHBoxLayout()
        self.load_template_button = QPushButton("选择模板")
        self.load_template_button.clicked.connect(self._load_template)
        self.save_template_button = QPushButton("框选保存模板")
        self.save_template_button.clicked.connect(self._save_region_as_template)
        template_actions.addWidget(self.load_template_button)
        template_actions.addWidget(self.save_template_button)
        side.addLayout(template_actions)
        self.template_library_combo = QComboBox()
        self.template_library_combo.setPlaceholderText("选择资源库中的模板")
        self.template_library_combo.activated.connect(self._load_template_from_library)
        self.template_library_combo.currentIndexChanged.connect(
            self._update_template_library_actions
        )
        side.addWidget(self.template_library_combo)
        library_actions = QHBoxLayout()
        self.import_template_button = QPushButton("保存到资源库")
        self.import_template_button.clicked.connect(self._import_template_to_library)
        self.import_template_button.setEnabled(False)
        self.rename_template_button = QPushButton("重命名")
        self.rename_template_button.clicked.connect(self._rename_template_in_library)
        self.rename_template_button.setEnabled(False)
        self.delete_template_button = QPushButton("删除库内模板")
        self.delete_template_button.clicked.connect(self._delete_template_from_library)
        self.delete_template_button.setEnabled(False)
        library_actions.addWidget(self.import_template_button)
        library_actions.addWidget(self.rename_template_button)
        library_actions.addWidget(self.delete_template_button)
        side.addLayout(library_actions)
        self._refresh_template_library()
        self.find_image_button = QPushButton("在截图中找图")
        self.find_image_button.clicked.connect(self._start_image_search)
        self.find_image_button.setEnabled(False)
        side.addWidget(self.find_image_button)
        self.image_results = QListWidget()
        self.image_results.setMaximumHeight(140)
        self.image_results.currentRowChanged.connect(self._select_image_result)
        side.addWidget(self.image_results)
        self.copy_image_result_button = QPushButton("复制找图坐标")
        self.copy_image_result_button.clicked.connect(self._copy_image_result)
        self.copy_image_result_button.setEnabled(False)
        side.addWidget(self.copy_image_result_button)
        self.generate_image_script_button = QPushButton("生成并插入找图操作代码")
        self.generate_image_script_button.clicked.connect(self._generate_image_script)
        self.generate_image_script_button.setEnabled(False)
        side.addWidget(self.generate_image_script_button)
        side.addStretch(1)
        side_scroll = QScrollArea()
        side_scroll.setWidgetResizable(True)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_scroll.setWidget(side_widget)
        content.addWidget(side_scroll, 1)
        layout.addLayout(content, 1)


    @staticmethod
    def build_python_snippet(
        *,
        pixel: tuple[int, int] | None = None,
        region: tuple[int, int, int, int] | None = None,
        image_template_path: str = "",
        image_threshold: float = 0.90,
        image_template_sha256: str | None = None,
        image_template_size: int | None = None,
        match_bounds: tuple[int, int, int, int] | None = None,
    ) -> str:
        """将抓抓选区转换为可粘贴到 Mobibot 脚本中的 Python 代码。"""
        if image_template_path:
            if (
                not isinstance(image_template_sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", image_template_sha256)
                or type(image_template_size) is not int
                or not 1 <= image_template_size <= TemplateLibrary.MAX_TEMPLATE_BYTES
            ):
                raise ValueError("生成找图脚本需要当次模板的有效 SHA-256 和字节数")
            template_path = repr(image_template_path)
            return (
                "# 需要先在脚本中定义 phone（当前设备的 Phone 实例）\n"
                "import hashlib\n"
                "from pathlib import Path\n"
                "from mobibot import AutomationSession\n"
                "from mobibot.project_assets import load_relative_template\n\n"
                f"template_path = Path({template_path})\n"
                "try:\n"
                "    template = load_relative_template(template_path.parent, template_path.name)\n"
                "except (OSError, ValueError) as exc:\n"
                "    raise RuntimeError('模板图片已变化，请重新选择并生成脚本') from exc\n"
                f"if len(template) != {image_template_size} or "
                f"hashlib.sha256(template).hexdigest() != {image_template_sha256!r}:\n"
                "    raise RuntimeError('模板图片已变化，请重新选择并生成脚本')\n"
                "match = AutomationSession(phone).tap_image(\n"
                f"    template, threshold={image_threshold!r},\n"
                f"    region={region!r}, match_bounds={match_bounds!r},\n"
                ")\n"
                "if match is None:\n"
                "    print('未找到所选模板位置')\n"
            )
        if pixel is not None:
            x, y = pixel
            return (
                "# 需要先在脚本中定义 phone（当前设备的 Phone 实例）\n"
                f"phone.tap({x}, {y})\n"
            )
        if region is not None:
            return (
                "# 手机截图中的区域坐标（x, y, width, height）\n"
                f"region = {region!r}\n"
            )
        return ""

    @staticmethod
    def build_image_python_snippet(
        *,
        template_path: str,
        threshold: float,
        match_bounds: tuple[int, int, int, int],
        template_sha256: str,
        template_size: int,
        region: tuple[int, int, int, int] | None = None,
    ) -> str:
        """只点击当次选择的匹配框，并重新验证模板和当前截图。"""
        return ScreenInspectorPanel.build_python_snippet(
            image_template_path=template_path, image_threshold=threshold,
            region=region, image_template_sha256=template_sha256,
            image_template_size=template_size, match_bounds=match_bounds,
        )

    @staticmethod
    def build_color_python_snippet(
        *,
        target_rgb: tuple[int, int, int],
        tolerance: int,
        mode: str,
        match_xy: tuple[int, int],
        region: tuple[int, int, int, int] | None = None,
    ) -> str:
        """将已选找色结果转换为安全的定位与点击代码。"""
        return (
            "from mobibot import AutomationSession\n"
            "target = AutomationSession(phone).tap_color(\n"
            f"    {target_rgb!r}, tolerance={tolerance}, mode={mode!r},\n"
            f"    region={region!r}, match_xy={match_xy!r},\n"
            ")\n"
        )

    @staticmethod
    def parse_target_rgb(value: str) -> tuple[int, int, int]:
        text = value.strip()
        if text.startswith("#"):
            text = text[1:]
            if len(text) == 3:
                text = "".join(channel * 2 for channel in text)
            if len(text) != 6:
                raise ValueError("HEX 颜色请使用 #RGB 或 #RRGGBB 格式")
            try:
                return tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))
            except ValueError as exc:
                raise ValueError("HEX 颜色包含无效字符") from exc
        parts = [part.strip() for part in text.split(",")]
        if len(parts) != 3:
            raise ValueError("RGB 颜色请使用 R,G,B 格式")
        try:
            channels = tuple(int(part) for part in parts)
        except ValueError as exc:
            raise ValueError("RGB 颜色必须是 0～255 的整数") from exc
        if any(channel < 0 or channel > 255 for channel in channels):
            raise ValueError("RGB 每个通道必须在 0～255 之间")
        return channels

    @property
    def has_pending_work(self) -> bool:
        """结果和结束回调处理前，抓抓面板仍持有工作线程。"""
        return any(
            thread is not None
            for thread in (
                self._thread, self._color_thread, self._image_thread, self._ocr_thread
            )
        )

    def set_device(self, device: DeviceInfo | None) -> None:
        previous_context = (
            (self._device.discovery_identity, self._device.screen_size)
            if self._device is not None and self._device.is_ready
            else None
        )
        next_context = (
            (device.discovery_identity, device.screen_size)
            if device is not None and device.is_ready
            else None
        )
        ready_serial = device.serial if device is not None and device.is_ready else None
        if next_context != previous_context:
            # 截图、坐标和视觉匹配都属于具体设备；切换设备或离线后必须整体失效，
            # 防止把旧手机的找色/找图结果复制成新手机的自动化坐标。
            self._clear_device_capture()
            if self._thread is not None:
                self._capture_invalidated = True
                self._thread.cancel_pending()
        self._device = device
        self.capture_button.setEnabled(ready_serial is not None and self._thread is None)
        if device is None:
            self.status_changed.emit("抓抓工具：请先选择已连接并授权的手机。")

    def _clear_device_capture(self) -> None:
        """设备身份变化时清除旧截图及其所有派生坐标/匹配结果。"""
        self._screenshot_revision += 1
        self._color_search_revision = -1
        self._color_search_options = None
        self._color_matches = []
        self._selected_color_match = None
        self._image_search_revision = -1
        self._image_search_options = None
        self._ocr_search_revision = -1
        self._ocr_search_options = None
        self._png_payload = None
        self.image_view.clear_annotations()
        self.export_annotations_button.setEnabled(False)
        self.clear_annotations_button.setEnabled(False)
        self.undo_annotation_button.setEnabled(False)
        self.redo_annotation_button.setEnabled(False)
        self.image_view.set_image(QImage())
        self.image_size_label.setText("尚无截图")
        self.coordinate_value.setText("—")
        self.color_value.setText("—")
        self.hex_value.setText("—")
        self.region_value.setText("未框选")
        self.magnifier.clear()
        self.magnifier.setPixmap(QPixmap())
        self.magnifier.setStyleSheet(
            "background: #20242a; border: 1px solid #555;"
        )
        self._last_selection = ""
        self._last_region = ""
        self._region_bounds = None
        self._selected_pixel = None
        self._selected_image_match = None
        self._image_matches = []
        self._text_matches = []
        self._selected_text_match = None
        self.color_results.clear()
        self.copy_color_result_button.setEnabled(False)
        self.image_results.clear()
        self.text_results.clear()
        self.image_view.set_image_matches([])
        self.image_view.set_text_matches([])
        self.image_view.set_color_matches([])
        self.copy_button.setEnabled(False)
        self.copy_region_button.setEnabled(False)
        self.copy_python_button.setEnabled(False)
        self.copy_image_result_button.setEnabled(False)
        self.generate_image_script_button.setEnabled(False)
        self.copy_text_result_button.setEnabled(False)
        self.find_color_button.setEnabled(False)
        self.find_image_button.setEnabled(False)
        self.find_text_button.setEnabled(False)
        self.status_changed.emit("设备已变化，旧截图和视觉识别结果已清除，请重新获取截图。")

    def _bind_visual_worker(self, thread, attribute, on_result, on_finished, *, capture=False):
        relay = _VisualWorkerRelay(self, thread, attribute, on_result, on_finished)
        self._visual_worker_relays[attribute] = relay
        thread.completed.connect(relay.capture_result if capture else relay.search_result)
        thread.finished.connect(relay.finished)
        thread.finished.connect(thread.deleteLater)

    def capture(self) -> None:
        if self._device is None or not self._device.is_ready:
            self.status_changed.emit("请先选择已连接并授权的手机。")
            return
        if self._thread is not None:
            self.status_changed.emit("正在获取截图，请稍候。")
            return
        approved = self._device
        self.capture_button.setEnabled(False)
        thread = _ScreenshotThread(approved.serial, self, approved_device=approved)
        self._thread = thread
        self._capture_invalidated = False
        self.status_changed.emit(
            f"正在获取设备 {approved.serial} 的屏幕截图……"
        )
        self._bind_visual_worker(
            thread, "_thread", self._apply_capture, self._capture_finished, capture=True,
        )
        thread.start()

    def _capture_finished(self) -> None:
        self._thread = None
        self.capture_button.setEnabled(
            self._device is not None and self._device.is_ready
        )

    def _apply_capture(self, payload: bytes, error: str) -> None:
        if self._capture_invalidated:
            return
        if error:
            self.status_changed.emit(f"截图失败：{error}")
            return
        try:
            dimensions = validate_screenshot_png(payload)
            image = QImage.fromData(payload, "PNG")
            if image.isNull() or (image.width(), image.height()) != dimensions:
                raise ValueError("设备返回的 PNG 无法解码或解码尺寸不一致")
        except (ValueError, TypeError, OSError) as exc:
            self.status_changed.emit(f"截图失败：{exc}")
            return
        self._png_payload = payload
        self._screenshot_revision += 1
        self.image_view.clear_annotations()
        self.export_annotations_button.setEnabled(True)
        self.clear_annotations_button.setEnabled(False)
        self._selected_pixel = None
        self._last_selection = ""
        self.copy_button.setEnabled(False)
        self.coordinate_value.setText("—")
        self.color_value.setText("—")
        self.hex_value.setText("—")
        self.magnifier.clear()
        self.magnifier.setToolTip("")
        self.magnifier.setStyleSheet("background: #20242a; border: 1px solid #555;")
        self.find_color_button.setEnabled(self._color_thread is None)
        self.find_image_button.setEnabled(
            self._template_payload is not None and self._image_thread is None
        )
        self.find_text_button.setEnabled(self._ocr_thread is None)
        self.image_view.set_image(image)
        self.image_size_label.setText(f"{image.width()} × {image.height()}")
        self.region_value.setText("未框选")
        self.copy_region_button.setEnabled(False)
        self._last_region = ""
        self._region_bounds = None
        self.color_results.clear()
        self._color_matches = []
        self._selected_color_match = None
        self._color_search_options = None
        self.copy_color_result_button.setEnabled(False)
        self.image_results.clear()
        self.text_results.clear()
        self._image_matches = []
        self._selected_image_match = None
        self._image_search_options = None
        self._text_matches = []
        self._selected_text_match = None
        self._ocr_search_options = None
        self.image_view.set_image_matches([])
        self.image_view.set_text_matches([])
        self.image_view.set_color_matches([])
        self.copy_image_result_button.setEnabled(False)
        self.generate_image_script_button.setEnabled(False)
        self.copy_text_result_button.setEnabled(False)
        self.copy_python_button.setEnabled(False)
        self.status_changed.emit("截图已更新，可拾取像素或拖动框选区域。")

    def _sync_annotation_controls(self) -> None:
        has_annotations = bool(self.image_view.annotation_items)
        self.clear_annotations_button.setEnabled(has_annotations)
        self.export_annotations_button.setEnabled(not self.image_view.image.isNull())
        self.save_annotation_project_button.setEnabled(not self.image_view.image.isNull())
        self.load_annotation_project_button.setEnabled(not self.image_view.image.isNull())
        self.undo_annotation_button.setEnabled(self.image_view.can_undo_annotation)
        self.redo_annotation_button.setEnabled(self.image_view.can_redo_annotation)

    def _annotation_scope(self) -> tuple[int, tuple[ScreenshotAnnotation, ...]]:
        return (self.image_view.image_revision, self.image_view.annotation_items)

    def _annotation_scope_current(
        self, scope: tuple[int, tuple[ScreenshotAnnotation, ...]],
    ) -> bool:
        if scope == self._annotation_scope():
            return True
        self.status_changed.emit("截图或标注在对话框打开期间已变化，请重新选择后操作。")
        return False

    def _request_annotation_text(self, x: int, y: int) -> None:
        scope = self._annotation_scope()
        dialog = QInputDialog(self)
        dialog.setInputMode(QInputDialog.InputMode.TextInput)
        dialog.setWindowTitle("添加文字标注")
        dialog.setLabelText("输入标注文字（最多 500 字符）：")
        editor = dialog.findChild(QLineEdit)
        if editor is not None:
            editor.setMaxLength(500)
        if dialog.exec() != QInputDialog.DialogCode.Accepted:
            return
        if not self._annotation_scope_current(scope):
            return
        text = dialog.textValue()
        if text.strip():
            try:
                self.image_view.add_text_annotation(x, y, text)
            except ValueError as exc:
                self.status_changed.emit(str(exc))

    def _on_annotation_added(
        self, x: int, y: int, width: int, height: int
    ) -> None:
        self.clear_annotations_button.setEnabled(True)
        self.undo_annotation_button.setEnabled(self.image_view.can_undo_annotation)
        self.redo_annotation_button.setEnabled(self.image_view.can_redo_annotation)
        self.status_changed.emit(
            f"已添加标注 #{len(self.image_view.annotation_items)}：({x}, {y}, {width}, {height})"
        )

    def _undo_annotation(self) -> None:
        self.image_view.undo_annotation()
        self.clear_annotations_button.setEnabled(bool(self.image_view.annotation_items))
        self.undo_annotation_button.setEnabled(self.image_view.can_undo_annotation)
        self.redo_annotation_button.setEnabled(self.image_view.can_redo_annotation)
        self.status_changed.emit("已撤销最近一次截图标注。")

    def _redo_annotation(self) -> None:
        self.image_view.redo_annotation()
        self.clear_annotations_button.setEnabled(bool(self.image_view.annotation_items))
        self.undo_annotation_button.setEnabled(self.image_view.can_undo_annotation)
        self.redo_annotation_button.setEnabled(self.image_view.can_redo_annotation)
        self.status_changed.emit("已恢复最近一次撤销的截图标注。")

    def _clear_annotations(self) -> None:
        self.image_view.clear_annotations()
        self.clear_annotations_button.setEnabled(False)
        self.undo_annotation_button.setEnabled(False)
        self.redo_annotation_button.setEnabled(False)
        self.status_changed.emit("已清除全部截图标注。")

    def _save_annotation_project(self) -> None:
        scope = self._annotation_scope()
        try:
            data = self.image_view.annotation_project_data()
            serialized = json.dumps(data, ensure_ascii=False, indent=2)
            if len(serialized.encode("utf-8")) > 256 * 1024:
                raise ValueError("标注项目文件超过 256 KiB 限制，请减少标注内容")
        except (ValueError, UnicodeError) as exc:
            self.status_changed.emit(str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "保存截图标注项目", "mobibot-annotations.json", "JSON 文件 (*.json)"
        )
        if not path or not self._annotation_scope_current(scope):
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        target = Path(path)
        temporary_path: str | None = None
        try:
            # 同目录唯一临时文件避免并发保存互相覆盖；fsync 后关闭文件再原子替换。
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = temporary.name
                temporary.write(serialized)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, target)
            temporary_path = None
        except OSError as exc:
            if temporary_path is not None:
                try:
                    Path(temporary_path).unlink(missing_ok=True)
                except OSError:
                    pass
            self.status_changed.emit(f"保存标注项目失败：{exc}")
            return
        self.status_changed.emit(f"标注项目已保存：{path}")

    def _load_annotation_project(self) -> None:
        scope = self._annotation_scope()
        path, _ = QFileDialog.getOpenFileName(
            self, "加载截图标注项目", "", "JSON 文件 (*.json)"
        )
        if not path or not self._annotation_scope_current(scope):
            return
        try:
            project_path = Path(path)
            with project_path.open("rb") as stream:
                payload = stream.read(256 * 1024 + 1)
            if len(payload) > 256 * 1024:
                raise ValueError("标注项目文件超过 256 KiB 限制")
            data = json.loads(payload.decode("utf-8"))
            legacy = (
                isinstance(data, dict)
                and type(data.get("schema_version")) is int
                and data["schema_version"] == 1
            )
            if legacy:
                answer = QMessageBox.question(
                    self, "旧标注文件",
                    "旧文件没有截图身份。确认将标注应用到当前截图？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                if not self._annotation_scope_current(scope):
                    return
            self.image_view.load_annotation_project_data(data, allow_legacy=legacy)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            self.status_changed.emit(f"加载标注项目失败：{exc}")
            return
        self.status_changed.emit(f"已加载 {len(self.image_view.annotation_items)} 项截图标注。")

    def _export_annotated_screenshot(self) -> None:
        scope = self._annotation_scope()
        if self.image_view.image.isNull():
            self.status_changed.emit("请先获取手机截图。")
            return
        if not self.image_view.annotation_items:
            self.status_changed.emit("请先添加截图标注。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出标注截图", "mobibot-annotations.png", "PNG 图片 (*.png)"
        )
        if not path or not self._annotation_scope_current(scope):
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        output = self.image_view.image.copy()
        painter = QPainter(output)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(Qt.GlobalColor.red, max(2, output.width() // 500)))
        font = QFont("Microsoft YaHei", max(10, output.width() // 100), QFont.Weight.Bold)
        painter.setFont(font)
        for index, item in enumerate(self.image_view.annotation_items, start=1):
            if item.kind == "rectangle":
                painter.drawRect(item.x1, item.y1, item.x2 - item.x1, item.y2 - item.y1)
                painter.drawText(item.x1 + 4, item.y1 + max(14, output.width() // 60), str(index))
            elif item.kind == "arrow":
                painter.drawLine(item.x1, item.y1, item.x2, item.y2)
                import math
                angle = math.atan2(item.y2 - item.y1, item.x2 - item.x1)
                head = max(10, output.width() // 100)
                for delta in (-0.45, 0.45):
                    painter.drawLine(
                        item.x2,
                        item.y2,
                        round(item.x2 - head * math.cos(angle + delta)),
                        round(item.y2 - head * math.sin(angle + delta)),
                    )
                painter.drawText(item.x1 + 4, item.y1 - 4, str(index))
            elif item.kind == "text":
                painter.drawText(item.x1 + 4, item.y1 - 4, f"{index}. {item.text}")
        painter.end()
        if not output.save(path, "PNG"):
            self.status_changed.emit("导出标注截图失败，请检查目标路径和权限。")
            return
        self.status_changed.emit(f"标注截图已导出：{path}")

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
        text_color = "#000" if red + green + blue > 380 else "#fff"
        self.magnifier.setStyleSheet(
            "background: " + hex_color + "; color: " + text_color + "; border: 1px solid #777;"
        )
        self.magnifier.setToolTip(hex_color + " (" + str(x) + ", " + str(y) + ")")
        if selected:
            self._last_selection = result
            self._selected_pixel = (x, y)
            self._selected_image_match = None
            self.copy_image_result_button.setEnabled(False)
            self.copy_button.setEnabled(True)
            self.copy_python_button.setEnabled(True)
            self.status_changed.emit(f"已拾取：{result}")

    def _select_region(self, x: int, y: int, width: int, height: int) -> None:
        bounds = (x, y, width, height)
        if bounds != self._region_bounds:
            self._region_bounds = bounds
            self._color_search_revision = -1
            self._color_search_options = None
            self._color_matches = []
            self._selected_color_match = None
            self.image_view.set_color_matches([])
            self.copy_color_result_button.setEnabled(False)
            self.color_results.clear()
            self._invalidate_image_search()
            self._invalidate_text_search()
        self._selected_pixel = None
        self._last_region = f"({x}, {y}, {width}, {height})"
        self.region_value.setText(self._last_region)
        self.copy_region_button.setEnabled(True)
        self.copy_python_button.setEnabled(True)
        self.status_changed.emit(f"已框选区域：{self._last_region}")

    def _copy_python_snippet(self) -> None:
        if self._selected_image_match is not None:
            self._generate_image_script()
            return
        snippet = self.build_python_snippet(
            pixel=self._selected_pixel,
            region=self._region_bounds,
        )
        if not snippet:
            self.status_changed.emit("请先拾取坐标、框选区域或选择找图结果。")
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(snippet)
        self.code_generated.emit(snippet)
        self.status_changed.emit("已将 Python 代码插入编辑器，并复制到剪贴板。")

    def _copy_selection(self) -> None:
        if not self._last_selection:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self._last_selection)
        self.status_changed.emit("已复制坐标与颜色信息。")


    def _update_color_tolerance_range(self, _index: int | None = None) -> None:
        mode = self.color_mode_combo.currentData()
        if mode == "euclidean":
            self.tolerance_input.setRange(0, 442)
            self.tolerance_label.setText("综合色差：")
        else:
            self.tolerance_input.setRange(0, 255)
            self.tolerance_label.setText("通道容差：")

    def _start_color_search(self) -> None:
        if not self._png_payload:
            self.status_changed.emit("请先获取手机截图，再执行找色。")
            return
        if self._color_thread is not None:
            self.status_changed.emit("正在执行找色，请稍候。")
            return
        try:
            target_rgb = self.parse_target_rgb(self.target_color_input.text())
        except ValueError as exc:
            self.status_changed.emit(f"颜色格式错误：{exc}")
            return
        self.find_color_button.setEnabled(False)
        self.color_results.clear()
        self._color_matches = []
        self._selected_color_match = None
        self.copy_color_result_button.setEnabled(False)
        scope = "当前框选区域" if self._region_bounds else "整张截图"
        mode = self.color_mode_combo.currentData()
        mode_label = "逐通道" if mode == "channel" else "综合色差"
        self.status_changed.emit(
            f"正在{scope}中按{mode_label}模式查找 RGB {target_rgb}……"
        )
        thread = _ColorSearchThread(
            self._png_payload,
            target_rgb,
            self.tolerance_input.value(),
            self._region_bounds,
            mode,
            self,
        )
        self._color_thread = thread
        self._color_search_revision = self._screenshot_revision
        self._color_search_options = (
            target_rgb, self.tolerance_input.value(), mode, self._region_bounds
        )
        self._bind_visual_worker(thread, "_color_thread", self._apply_color_results, self._color_search_finished)
        thread.start()

    def _select_color_result(self, row: int) -> None:
        if row < 0 or row >= len(self._color_matches):
            self._selected_color_match = None
            self.copy_color_result_button.setEnabled(False)
            self.image_view.set_color_matches(self._color_matches)
            return
        self._selected_color_match = self._color_matches[row]
        self.image_view.set_color_matches(
            self._color_matches, (self._selected_color_match.x, self._selected_color_match.y)
        )
        self.copy_color_result_button.setEnabled(True)
        match = self._selected_color_match
        self.status_changed.emit(
            f"选中找色结果：({match.x}, {match.y}) RGB{match.rgb}"
        )

    def _copy_color_result(self) -> None:
        if self._selected_color_match is None or self._color_search_options is None:
            return
        from PySide6.QtWidgets import QApplication

        target_rgb, tolerance, mode, region = self._color_search_options
        match = self._selected_color_match
        snippet = self.build_color_python_snippet(
            target_rgb=target_rgb,
            tolerance=tolerance,
            mode=mode,
            match_xy=(match.x, match.y),
            region=region,
        )
        QApplication.clipboard().setText(snippet)
        self.code_generated.emit(snippet)
        self.status_changed.emit("找色定位代码已复制并插入 Python 编辑器；未自动执行。")

    def _color_search_finished(self) -> None:
        self._color_thread = None
        self.find_color_button.setEnabled(self._png_payload is not None)

    def _apply_color_results(self, matches: list[ColorMatch], error: str) -> None:
        if self._color_search_revision != self._screenshot_revision:
            return
        if error:
            self.status_changed.emit(f"找色失败：{error}")
            return
        self.color_results.clear()
        self._color_matches = list(matches)
        self._selected_color_match = None
        self.image_view.set_color_matches(self._color_matches)
        self.copy_color_result_button.setEnabled(False)
        for match in matches:
            red, green, blue = match.rgb
            self.color_results.addItem(
                f"({match.x}, {match.y}) RGB({red}, {green}, {blue}) "
                f"#{red:02X}{green:02X}{blue:02X}"
            )
        if matches:
            self.status_changed.emit(
                f"找色完成：找到 {len(matches)} 个匹配像素（最多显示 500 个）。"
            )
        else:
            self.status_changed.emit("找色完成：当前截图/区域没有匹配像素。")


    def _load_template(self) -> None:
        approved = (self._template_path, self._template_payload)
        path, _ = QFileDialog.getOpenFileName(
            self, "选择找图模板", "", "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if not path:
            return
        if approved != (self._template_path, self._template_payload):
            self.status_changed.emit("选择期间当前模板已变化，请重新选择。")
            return
        try:
            selected = Path(path)
            payload = load_relative_template(selected.parent, selected.name)
            validate_template_image(payload, selected.suffix)
        except (OSError, ValueError) as exc:
            self._clear_current_template()
            self.status_changed.emit(f"读取模板失败：{exc}")
            return
        self._set_template(payload, path)
        self.status_changed.emit("模板图片已载入，可以执行找图。")

    def _set_template(self, payload: bytes, path: str) -> None:
        if payload != self._template_payload or path != self._template_path:
            # 模板可以在找图过程中改变；旧任务不能替新模板公布匹配结果。
            self._invalidate_image_search()
        self._template_payload = payload
        self._template_path = path
        self.template_path_label.setText(path)
        if hasattr(self, "import_template_button"):
            self.import_template_button.setEnabled(bool(payload))
        self.find_image_button.setEnabled(
            self._png_payload is not None and self._image_thread is None
        )

    def _clear_current_template(self) -> None:
        self._template_payload = None
        self._template_path = ""
        self.template_path_label.setText("未选择模板图片")
        self.find_image_button.setEnabled(False)
        self.import_template_button.setEnabled(False)
        self._invalidate_image_search()

    def _refresh_template_library(self, selected_sha256: str | None = None) -> None:
        self.template_library_combo.blockSignals(True)
        self.template_library_combo.clear()
        selected_index = -1
        for asset in self._template_library.list(include_damaged=True):
            self.template_library_combo.addItem(
                f"{asset.name}（{asset.size_bytes // 1024} KB）", asset.sha256
            )
            if asset.sha256 == selected_sha256:
                selected_index = self.template_library_combo.count() - 1
        self.template_library_combo.setCurrentIndex(selected_index)
        self.template_library_combo.blockSignals(False)
        if selected_sha256 is not None and selected_index < 0:
            # A requested replacement disappeared or grew beyond the safe inspection limit.
            self._clear_current_template()
        self._update_template_library_actions()

    def _update_template_library_actions(self, _index: int | None = None) -> None:
        selected = isinstance(self.template_library_combo.currentData(), str)
        self.delete_template_button.setEnabled(selected)
        self.rename_template_button.setEnabled(selected)

    def _import_template_to_library(self) -> None:
        if not self._template_payload:
            self.status_changed.emit("请先选择或框选保存一张模板图片。")
            return
        default_name = Path(self._template_path).stem or "模板"
        name, accepted = QInputDialog.getText(
            self, "保存模板资源", "模板名称（最多 40 个字符）：",
            text=default_name[:40],
        )
        if not accepted:
            return
        extension = Path(self._template_path).suffix.lower() or ".png"
        try:
            asset = self._template_library.add(
                name, self._template_payload, extension=extension
            )
        except (OSError, ValueError) as exc:
            self.status_changed.emit(f"保存模板资源失败：{exc}")
            return
        self._refresh_template_library(asset.sha256)
        self.status_changed.emit(f"模板“{asset.name}”已保存到资源库（SHA-256 去重）。")

    def _load_template_from_library(self, _index: int | None = None) -> None:
        sha256 = self.template_library_combo.currentData()
        if not isinstance(sha256, str):
            return
        try:
            payload = self._template_library.read(sha256)
            asset = next(
                item for item in self._template_library.list()
                if item.sha256 == sha256
            )
            path = str(self._template_library.file_path(sha256))
            validate_template_image(payload, Path(path).suffix)
        except (OSError, ValueError, StopIteration) as exc:
            # Never leave a prior template executable after a replacement failed to load.
            self._clear_current_template()
            self.status_changed.emit(f"读取模板资源失败：{exc}")
            self._refresh_template_library()
            return
        self._set_template(payload, path)
        self.template_path_label.setText(f"资源库：{asset.name}")
        self.status_changed.emit(f"已从资源库载入模板“{asset.name}”。")

    def _clear_unverified_active_library_template(self, asset) -> None:
        if not self._template_path:
            return
        try:
            active = Path(self._template_path).resolve()
            selected = (self._template_library.directory / asset.file_name).resolve()
        except (OSError, RuntimeError):
            return
        if active == selected:
            try:
                self._template_library.read(asset.sha256)
            except (OSError, ValueError):
                self._clear_current_template()

    def _rename_template_in_library(self) -> None:
        sha256 = self.template_library_combo.currentData()
        if not isinstance(sha256, str):
            return
        try:
            snapshot = self._template_library.prepare_mutation(sha256)
        except (OSError, ValueError) as exc:
            self.status_changed.emit(f"无法核对模板资源：{exc}")
            return
        asset = snapshot.asset
        label = "新模板名称："
        if snapshot.damaged:
            self._clear_unverified_active_library_template(asset)
            label = "图片校验失败，改名不会恢复图片。新模板名称："
        name, accepted = QInputDialog.getText(
            self, "重命名模板资源", label, text=asset.name
        )
        if not accepted:
            return
        try:
            updated = self._template_library.rename(sha256, name, expected=snapshot)
        except (OSError, ValueError) as exc:
            self._clear_unverified_active_library_template(asset)
            self.status_changed.emit(f"重命名模板资源失败：{exc}")
            return
        self._refresh_template_library(updated.sha256)
        if self._template_path:
            try:
                active_path = Path(self._template_path).resolve()
                library_path = (self._template_library.directory / updated.file_name).resolve()
            except (OSError, RuntimeError):
                active_path = None
                library_path = None
            if active_path is not None and active_path == library_path:
                try:
                    self._template_library.read(sha256)
                except (OSError, ValueError) as exc:
                    self._clear_current_template()
                    self.status_changed.emit(f"已重命名，但当前模板文件校验失败：{exc}")
                    return
                self.template_path_label.setText(f"资源库：{updated.name}")
        self.status_changed.emit(f"模板资源已重命名为“{updated.name}”。")

    def _delete_template_from_library(self) -> None:
        sha256 = self.template_library_combo.currentData()
        if not isinstance(sha256, str):
            return
        try:
            snapshot = self._template_library.prepare_mutation(sha256)
        except (OSError, ValueError) as exc:
            self.status_changed.emit(f"无法核对模板资源：{exc}")
            return
        asset = snapshot.asset
        question = f"确定从资源库删除“{asset.name}”吗？不会删除原始图片文件。"
        if snapshot.damaged:
            self._clear_unverified_active_library_template(asset)
            question = (
                f"资源库副本“{asset.name}”校验失败。"
                "是否清理当前已核对的损坏副本及元数据？不会删除原始图片文件。"
            )
        answer = QMessageBox.question(
            self, "删除模板资源", question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            # A damaged ordinary file can be explicitly removed, but only the
            # exact current entry observed before the confirmation, not a replacement.
            deleted_path = self._template_library.directory / asset.file_name
            self._template_library.delete(sha256, expected=snapshot)
        except (OSError, ValueError) as exc:
            self._clear_unverified_active_library_template(asset)
            self.status_changed.emit(f"删除模板资源失败：{exc}")
            return
        if self._template_path:
            try:
                active_path = Path(self._template_path).resolve()
            except OSError:
                active_path = None
            if active_path == deleted_path.resolve():
                self._clear_current_template()
        self._refresh_template_library()
        self.status_changed.emit(f"已从资源库删除模板“{asset.name}”。")

    def _invalidate_image_search(self) -> None:
        self._image_search_revision = -1
        self._image_search_options = None
        self._image_matches = []
        self.image_results.clear()
        self.image_view.set_image_matches([])
        self._select_image_result(-1)

    def _invalidate_text_search(self) -> None:
        self._ocr_search_revision = -1
        self._ocr_search_options = None
        self._text_matches = []
        self._selected_text_match = None
        self.text_results.clear()
        self.image_view.set_text_matches([])
        self.copy_text_result_button.setEnabled(False)

    def _save_region_as_template(self) -> None:
        if self.image_view.image.isNull():
            self.status_changed.emit("请先获取手机截图。")
            return
        if self._region_bounds is None:
            self.status_changed.emit("请先在截图上框选要保存的模板区域。")
            return
        scope = (
            self.image_view.image_revision, self._region_bounds,
            self._template_path, self._template_payload,
        )
        x, y, width, height = self._region_bounds
        cropped = self.image_view.image.copy(x, y, width, height)
        path, selected_filter = QFileDialog.getSaveFileName(
            self, "保存模板图片", "模板.png", "PNG 图片 (*.png);;JPEG 图片 (*.jpg *.jpeg)"
        )
        if not path:
            return
        if scope != (
            self.image_view.image_revision, self._region_bounds,
            self._template_path, self._template_payload,
        ):
            self.status_changed.emit("截图、框选区域或模板在对话框期间已变化，请重新选择。")
            return
        if not path.lower().endswith((".png", ".jpg", ".jpeg")):
            path += ".jpg" if "JPEG" in selected_filter else ".png"
        image_format = "PNG" if path.lower().endswith(".png") else "JPEG"
        # Encode the selected crop once. Never re-read a potentially replaced
        # destination and silently install its unrelated bytes as the template.
        buffer = QBuffer()
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
            self.status_changed.emit("无法创建模板图片编码缓冲区。")
            return
        try:
            encoded = cropped.save(buffer, image_format)
            payload = bytes(buffer.data()) if encoded else b""
        finally:
            buffer.close()
        if not payload or len(payload) > TemplateLibrary.MAX_TEMPLATE_BYTES:
            self.status_changed.emit("模板图片为空、编码失败或超过 5 MiB，请选择较小区域。")
            return
        output = QSaveFile(path)
        output.setDirectWriteFallback(False)
        if not output.open(QIODevice.OpenModeFlag.WriteOnly):
            self.status_changed.emit("保存模板图片失败，请检查目标路径和权限。")
            return
        if output.write(payload) != len(payload):
            output.cancelWriting()
            self.status_changed.emit("保存模板图片失败，未提交不完整内容。")
            return
        if not output.commit():
            self.status_changed.emit("保存模板图片失败，请检查目标路径和权限。")
            return
        self._set_template(payload, path)
        self.status_changed.emit("已将框选区域保存为找图模板。")

    def _start_image_search(self) -> None:
        if not self._png_payload:
            self.status_changed.emit("请先获取手机截图，再执行找图。")
            return
        if not self._template_payload:
            self.status_changed.emit("请先选择模板图片或将框选区域保存为模板。")
            return
        if self._image_thread is not None:
            self.status_changed.emit("正在执行找图，请稍候。")
            return
        self.find_image_button.setEnabled(False)
        self.image_results.clear()
        self._image_matches = []
        self._selected_image_match = None
        self.image_view.set_image_matches([])
        self.copy_image_result_button.setEnabled(False)
        scope = "当前框选区域" if self._region_bounds else "整张截图"
        self.status_changed.emit(f"正在{scope}中搜索模板图片……")
        thread = _ImageSearchThread(
            self._png_payload,
            self._template_payload,
            self.image_threshold_input.value(),
            self._region_bounds,
            self,
        )
        self._image_thread = thread
        self._image_search_revision = self._screenshot_revision
        self._image_search_options = (
            self._template_path, self.image_threshold_input.value(), self._region_bounds,
            hashlib.sha256(self._template_payload).hexdigest(), len(self._template_payload),
        )
        self._bind_visual_worker(thread, "_image_thread", self._apply_image_results, self._image_search_finished)
        thread.start()

    def _start_text_search(self) -> None:
        if not self._png_payload:
            self.status_changed.emit("请先获取手机截图，再执行文字识别。")
            return
        if self._ocr_thread is not None:
            self.status_changed.emit("正在识别截图文字，请稍候。")
            return
        language = self.ocr_language_input.text().strip()
        if not language:
            self.status_changed.emit("请填写 OCR 语言，例如 chi_sim+eng。")
            return
        self.find_text_button.setEnabled(False)
        self.text_results.clear()
        self._text_matches = []
        self._selected_text_match = None
        self.image_view.set_text_matches([])
        self.copy_text_result_button.setEnabled(False)
        scope = "当前框选区域" if self._region_bounds else "整张截图"
        self.status_changed.emit(f"正在{scope}中识别文字……")
        thread = _OCRSearchThread(
            self._png_payload,
            language,
            self.ocr_confidence_input.value(),
            self._region_bounds,
            self,
        )
        self._ocr_thread = thread
        self._ocr_search_revision = self._screenshot_revision
        self._ocr_search_options = (
            language, self.ocr_confidence_input.value(), self._region_bounds
        )
        self._bind_visual_worker(thread, "_ocr_thread", self._apply_text_results, self._text_search_finished)
        thread.start()

    def _text_search_finished(self) -> None:
        self._ocr_thread = None
        self.find_text_button.setEnabled(self._png_payload is not None)

    def _apply_text_results(self, matches: list[TextMatch], error: str) -> None:
        if self._ocr_search_revision != self._screenshot_revision:
            return
        if error:
            self.status_changed.emit(f"文字识别失败：{error}")
            return
        self._text_matches = matches
        self._selected_text_match = None
        self.image_view.set_text_matches(matches)
        for index, match in enumerate(matches, start=1):
            self.text_results.addItem(
                f"#{index} {match.text}  ({match.x}, {match.y}, "
                f"{match.width}×{match.height}) 置信度 {match.confidence:.1f}"
            )
        if matches:
            self.text_results.setCurrentRow(0)
            self.status_changed.emit(f"文字识别完成：找到 {len(matches)} 个文字区域。")
        else:
            self.status_changed.emit("文字识别完成：没有达到最低置信度的文字区域。")

    def _select_text_result(self, row: int) -> None:
        if row < 0 or row >= len(self._text_matches):
            self._selected_text_match = None
            self.copy_text_result_button.setEnabled(False)
            return
        self._selected_text_match = self._text_matches[row]
        self.copy_text_result_button.setEnabled(True)
        match = self._selected_text_match
        self.status_changed.emit(
            f"选中文字：{match.text}，坐标框 "
            f"({match.x}, {match.y}, {match.width}, {match.height})"
        )

    def _copy_text_result(self) -> None:
        if self._selected_text_match is None:
            return
        from PySide6.QtWidgets import QApplication

        match = self._selected_text_match
        search_options = self._ocr_search_options
        if search_options is not None:
            language, min_confidence, region = search_options
        else:
            language = self.ocr_language_input.text().strip() or "chi_sim+eng"
            min_confidence = self.ocr_confidence_input.value()
            region = self._region_bounds
        options = [f"language={language!r}", f"min_confidence={min_confidence}"]
        if region is not None:
            options.append(f"region={region!r}")
        snippet = (
            "from mobibot import AutomationSession\n"
            f"target = AutomationSession(phone).tap_text({match.text!r}, exact=True, "
            + ", ".join(options)
            + ")\n"
        )
        QApplication.clipboard().setText(snippet)
        self.code_generated.emit(snippet)
        self.status_changed.emit("文字定位代码已复制并插入 Python 编辑器；未自动执行。")

    def _image_search_finished(self) -> None:
        self._image_thread = None
        self.find_image_button.setEnabled(
            self._png_payload is not None and self._template_payload is not None
        )

    def _apply_image_results(self, matches: list[ImageMatch], error: str) -> None:
        if self._image_search_revision != self._screenshot_revision:
            return
        if error:
            self.status_changed.emit(f"找图失败：{error}")
            return
        self._image_matches = matches
        self.image_view.set_image_matches(matches)
        for index, match in enumerate(matches, start=1):
            self.image_results.addItem(
                f"#{index} ({match.x}, {match.y}) {match.width}×{match.height} "
                f"相似度 {match.score:.3f}"
            )
        if matches:
            self.image_results.setCurrentRow(0)
            self.status_changed.emit(f"找图完成：找到 {len(matches)} 个匹配位置。")
        else:
            self.status_changed.emit("找图完成：没有达到相似度阈值的匹配位置。")

    def _select_image_result(self, row: int) -> None:
        if row < 0 or row >= len(self._image_matches):
            self._selected_image_match = None
            self.copy_image_result_button.setEnabled(False)
            self.generate_image_script_button.setEnabled(False)
            self.copy_python_button.setEnabled(
                self._selected_pixel is not None or self._region_bounds is not None
            )
            return
        self._selected_image_match = self._image_matches[row]
        self._selected_pixel = None
        self.copy_image_result_button.setEnabled(True)
        self.generate_image_script_button.setEnabled(True)
        self.copy_python_button.setEnabled(True)
        match = self._selected_image_match
        self.status_changed.emit(
            f"选中找图结果：({match.x}, {match.y}, {match.width}, {match.height}) "
            f"相似度 {match.score:.3f}"
        )

    def _generate_image_script(self) -> None:
        if self._selected_image_match is None or self._image_search_options is None:
            self.status_changed.emit("找图结果已失效，请重新搜索后生成脚本。")
            return
        template_path, threshold, region, template_sha256, template_size = (
            self._image_search_options
        )
        if not template_path:
            self.status_changed.emit("当前模板没有可复用的文件路径，请重新选择或保存模板。")
            return
        match = self._selected_image_match
        snippet = self.build_image_python_snippet(
            template_path=template_path,
            threshold=threshold,
            match_bounds=(match.x, match.y, match.width, match.height),
            template_sha256=template_sha256,
            template_size=template_size,
            region=region,
        )
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(snippet)
        self.code_generated.emit(snippet)
        self.status_changed.emit("找图操作代码已复制并插入 Python 编辑器；未自动执行。")

    def _copy_image_result(self) -> None:
        if self._selected_image_match is None:
            return
        from PySide6.QtWidgets import QApplication

        match = self._selected_image_match
        QApplication.clipboard().setText(
            f"({match.x}, {match.y}, {match.width}, {match.height})"
        )
        self.status_changed.emit("已复制找图坐标。")

    def _copy_region(self) -> None:
        if not self._last_region:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self._last_region)
        self.status_changed.emit("已复制区域坐标。")
