"""投屏画面鼠标触控覆盖层：将 Qt 视口坐标转换为 Android 屏幕坐标。"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QHideEvent, QMouseEvent
from PySide6.QtWidgets import QWidget

from mobibot import ScreenSize, ViewportTransform


class ScreenTouchOverlay(QWidget):
    """覆盖 scrcpy 画面的透明输入层，支持点击、长按和拖动。"""

    LONG_PRESS_MS = 650
    MOVE_THRESHOLD = 8
    focus_requested = Signal()

    def __init__(
        self,
        parent: QWidget,
        on_tap: Callable[[int, int], None],
        on_long_press: Callable[[int, int], None],
        on_swipe: Callable[[int, int, int, int], None],
        on_rejected: Callable[[str], None],
    ) -> None:
        super().__init__(parent)
        self._on_tap = on_tap
        self._on_long_press = on_long_press
        self._on_swipe = on_swipe
        self._on_rejected = on_rejected
        self._device_size: ScreenSize | None = None
        self._script_run_pending = False
        # 原生 scrcpy 子窗口完成当前容器/DPI 尺寸同步前，禁止派发输入。
        self._viewport_ready = False
        self._last_viewport_size = parent.size()
        self._gesture_epoch = 0
        self._press_position: QPoint | None = None
        self._long_press_triggered = False
        self._gesture_moved = False
        self._long_press_timer = QTimer(self)
        self._long_press_timer.setSingleShot(True)
        self._long_press_timer.setInterval(self.LONG_PRESS_MS)
        self._long_press_timer.timeout.connect(self._trigger_long_press)
        self.setMouseTracking(True)
        # 覆盖层只接管鼠标手势，不应成为键盘焦点目标；点击后由宿主将
        # Windows 键盘焦点显式交还给 scrcpy 原生子窗口。
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")
        parent.installEventFilter(self)
        # ScreenChangeInternal 通常投递给顶层窗口，而不是嵌入容器本身。
        self._top_level = parent.window()
        if self._top_level is not parent:
            self._top_level.installEventFilter(self)
        self.hide()

    def set_script_run_pending(self, pending: bool) -> None:
        """脚本占用期间不保留投屏手势，避免脚本结束后误派发。"""
        if self._script_run_pending != pending:
            self._script_run_pending = pending
            self._cancel_gesture()

    def set_device_size(self, size: ScreenSize | None) -> None:
        # 设备扫描会周期性重复发布同一尺寸；不能因此取消用户正在进行的手势。
        if size == self._device_size:
            return
        self._device_size = size
        self._cancel_gesture()
        self.setEnabled(size is not None and self._viewport_ready)

    def set_viewport_ready(self, ready: bool) -> None:
        """仅在 scrcpy 原生窗口完成当前视口尺寸同步后开放触控。"""
        if self._viewport_ready == ready:
            return
        self._viewport_ready = ready
        self._cancel_gesture()
        self.setEnabled(self._device_size is not None and ready)
        if not ready:
            self._on_rejected("投屏画面正在重新布局，触控已暂时暂停。")

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        parent = self.parentWidget()
        if parent is not None:
            event_type = event.type()
            screen_change_types = {QEvent.Type.ScreenChangeInternal}
            # DevicePixelRatioChange 仅在较新的 Qt 6 版本提供，保持旧版兼容。
            dpr_change = getattr(QEvent.Type, "DevicePixelRatioChange", None)
            if dpr_change is not None:
                screen_change_types.add(dpr_change)
            is_container_resize = (
                watched is parent and event_type == QEvent.Type.Resize
            )
            is_screen_change = (
                watched is self._top_level and event_type in screen_change_types
            )
            if is_container_resize or is_screen_change:
                new_size = parent.size()
                if is_screen_change or new_size != self._last_viewport_size:
                    # 显示器/DPI/容器尺寸改变时，原生 scrcpy 子窗口可能尚未完成
                    # 物理客户区重排。立即禁用输入，等待宿主确认 SetWindowPos 成功。
                    self.set_viewport_ready(False)
                    self._last_viewport_size = new_size
                    if is_screen_change:
                        self._on_rejected("显示器或缩放比例发生变化，正在同步投屏视口。")
                self.setGeometry(parent.rect())
                self.raise_()
        return super().eventFilter(watched, event)

    def event(self, event: QEvent) -> bool:
        # A native mouse grab can be lost without a release or hide event.
        # Cancel the timer so it cannot emit a late long press.
        if hasattr(self, "_long_press_timer") and (
            event.type() == QEvent.Type.UngrabMouse
            or (event.type() == QEvent.Type.EnabledChange and not self.isEnabled())
        ):
            # Disabling a parent/container also disables this native overlay.
            # A timer armed before that transition must not dispatch while disabled.
            self._cancel_gesture()
        return super().event(event)

    def hideEvent(self, event: QHideEvent) -> None:
        # 停止投屏或关闭工作区时，不能再派发之前尚未完成的触控。
        self._cancel_gesture()
        super().hideEvent(event)

    def _map(self, point: QPoint) -> tuple[int, int]:
        if not self._viewport_ready:
            raise ValueError("投屏视口尚未同步完成，暂时不能触控")
        if self._device_size is None:
            raise ValueError("尚未获取手机屏幕分辨率")
        if self.width() <= 0 or self.height() <= 0:
            raise ValueError("投屏视口尺寸无效")
        transform = ViewportTransform(self._device_size, self.width(), self.height())
        return transform.to_device(point.x(), point.y())

    def _cancel_gesture(self) -> None:
        self._gesture_epoch += 1
        self._long_press_timer.stop()
        self._press_position = None
        self._long_press_triggered = False
        self._gesture_moved = False

    def _trigger_long_press(self) -> None:
        if (
            self._press_position is None or self._long_press_triggered
            or self._script_run_pending or self._gesture_moved
            or not self.isEnabled() or not self.isVisible()
        ):
            return
        try:
            x, y = self._map(self._press_position)
        except ValueError as exc:
            self._on_rejected(str(exc))
            return
        self._long_press_triggered = True
        self._on_long_press(x, y)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        if self._script_run_pending:
            event.accept()
            return
        self._cancel_gesture()
        position = event.position().toPoint()
        try:
            self._map(position)
        except ValueError as exc:
            self._on_rejected(str(exc))
            event.accept()
            return
        # Focus transfer is synchronous; the host may switch the device,
        # invalidate the viewport or start a script during that callback.
        epoch = self._gesture_epoch
        self.focus_requested.emit()
        if epoch != self._gesture_epoch or self._script_run_pending:
            event.accept()
            return
        self._press_position = position
        self._long_press_triggered = False
        self._gesture_moved = False
        self._long_press_timer.start()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press_position is None:
            event.ignore()
            return
        current = event.position().toPoint()
        if (current - self._press_position).manhattanLength() > self.MOVE_THRESHOLD:
            self._gesture_moved = True
            self._long_press_timer.stop()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._press_position is None:
            event.ignore()
            return
        start = self._press_position
        end = event.position().toPoint()
        was_long_press = self._long_press_triggered
        was_moved = self._gesture_moved
        self._cancel_gesture()
        if was_long_press:
            event.accept()
            return
        try:
            x1, y1 = self._map(start)
            x2, y2 = self._map(end)
        except ValueError as exc:
            self._on_rejected(str(exc))
            event.accept()
            return

        if not was_moved and (end - start).manhattanLength() <= self.MOVE_THRESHOLD:
            self._on_tap(x2, y2)
        else:
            self._on_swipe(x1, y1, x2, y2)
        event.accept()
