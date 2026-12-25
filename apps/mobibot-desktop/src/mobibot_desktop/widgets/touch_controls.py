"""基于 Mobibot SDK 的桌面触控控制面板。"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from mobibot import AdbClient, DeviceInfo, Phone, ScreenSize
from mobibot.errors import MobibotError


class _ActionThread(QThread):
    completed = Signal(str, bool)

    def __init__(self, action: Callable[[], None], parent: QWidget) -> None:
        super().__init__(parent)
        self._action = action

    def run(self) -> None:
        try:
            self._action()
        except (MobibotError, ValueError, TypeError, OSError) as exc:
            self.completed.emit(str(exc), False)
        else:
            self.completed.emit("手机操作已执行", True)


class TouchControlPanel(QGroupBox):
    """显式坐标触控与 Android 导航按键；所有 ADB 操作在后台线程执行。"""

    status_changed = Signal(str)
    # monotonic_ns 是 Python 整数；Qt 的 int 参数只有 32 位。
    action_recorded = Signal(str, object, str, int, int, object)
    action_pending_changed = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("手机操作")
        self.setParent(parent)
        self._device: DeviceInfo | None = None
        self._thread: _ActionThread | None = None
        self._pending_dispatch_cancel: threading.Event | None = None
        self._script_run_pending = False
        self._pending_record: tuple[str, dict[str, object], str, int, int, int] | None = None
        self._pending_text_redacted = False
        self._pending_record_invalidated = False

        layout = QVBoxLayout(self)
        self.device_label = QLabel("尚未选择设备")
        layout.addWidget(self.device_label)

        form = QFormLayout()
        self.x = self._coordinate()
        self.y = self._coordinate()
        self.end_x = self._coordinate()
        self.end_y = self._coordinate()
        form.addRow("起点 X：", self.x)
        form.addRow("起点 Y：", self.y)
        form.addRow("终点 X：", self.end_x)
        form.addRow("终点 Y：", self.end_y)
        layout.addLayout(form)

        grid = QGridLayout()
        self.tap_button = QPushButton("点击")
        self.long_press_button = QPushButton("长按 1 秒")
        self.swipe_button = QPushButton("滑动")
        self.drag_button = QPushButton("拖动")
        self.home_button = QPushButton("主页")
        self.back_button = QPushButton("返回")
        for button, callback, row, column in [
            (self.tap_button, self.tap, 0, 0),
            (self.long_press_button, self.long_press, 0, 1),
            (self.swipe_button, self.swipe, 1, 0),
            (self.drag_button, self.drag, 1, 1),
            (self.home_button, lambda: self.key("HOME"), 2, 0),
            (self.back_button, lambda: self.key("BACK"), 2, 1),
        ]:
            button.clicked.connect(callback)
            grid.addWidget(button, row, column)
        layout.addLayout(grid)

        text_row = QHBoxLayout()
        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("输入要发送到手机的文本")
        self.text_button = QPushButton("输入文本")
        self.text_button.clicked.connect(self.send_text)
        text_row.addWidget(self.text_input, 1)
        text_row.addWidget(self.text_button)
        self.record_text_content_checkbox = QCheckBox("将文本内容写入录制脚本")
        self.record_text_content_checkbox.setChecked(False)
        self.record_text_content_checkbox.toggled.connect(self._on_record_text_consent_changed)
        self.record_text_content_checkbox.setToolTip(
            "默认关闭：只执行文本输入，不保存文本内容。勾选后，输入内容会明文写入本地录制脚本。"
        )
        layout.addWidget(self.record_text_content_checkbox)
        layout.addLayout(text_row)
        self.setEnabled(False)

    @staticmethod
    def _coordinate() -> QSpinBox:
        field = QSpinBox()
        field.setRange(0, 20000)
        field.setValue(0)
        return field

    def set_device(self, device: DeviceInfo | None) -> None:
        def target(info: DeviceInfo | None) -> tuple | None:
            return (
                (info.discovery_identity, info.is_ready, info.screen_size)
                if info is not None else None
            )
        if target(self._device) != target(device) and self._pending_dispatch_cancel is not None:
            self._pending_dispatch_cancel.set()
        if self._device is not None and (
            device is None or not device.is_ready
            or device.discovery_identity != self._device.discovery_identity
        ):
            # Opt-in is for the exact observed connection, not a replacement.
            self.record_text_content_checkbox.setChecked(False)
            if self._pending_record is not None:
                self._pending_record = None
                self._pending_record_invalidated = True
        self._device = device
        if device is None:
            self.device_label.setText("尚未选择已授权设备")
            self.setEnabled(False)
        else:
            size = device.screen_size
            dimensions = f"（{size.width} × {size.height}）" if size else ""
            self.device_label.setText(f"{device.model or device.serial} {dimensions}")
            if size:
                for field in (self.x, self.end_x):
                    field.setMaximum(size.width - 1)
                for field in (self.y, self.end_y):
                    field.setMaximum(size.height - 1)
            self.setEnabled(device.is_ready and size is not None)
            if not device.is_ready:
                self.device_label.setText(
                    f"{device.model or device.serial}（设备未授权或已离线，无法操作）"
                )
            elif size is None:
                self.device_label.setText(
                    f"{device.model or device.serial}（正在获取屏幕分辨率）"
                )

        self._set_buttons_enabled(self._thread is None)

    @property
    def has_pending_action(self) -> bool:
        """手动操作尚在运行，或界面还未处理其结束回调。"""
        return self._thread is not None

    def set_script_run_pending(self, pending: bool) -> None:
        """脚本退出回调处理之前，手动操作不得占用设备。"""
        self._script_run_pending = pending
        if pending and self._pending_dispatch_cancel is not None:
            self._pending_dispatch_cancel.set()
        self._set_buttons_enabled(self._thread is None)

    def _run_action(
        self,
        action: Callable[[Phone, ScreenSize, Callable[[], bool]], None],
        *,
        record: tuple[str, dict[str, object]] | None = None,
        text_redacted: bool = False,
    ) -> None:
        if (
            self._device is None
            or not self._device.is_ready
            or self._device.screen_size is None
        ):
            self.status_changed.emit("请先选择已连接、已授权且已获取屏幕分辨率的手机。")
            return
        if self._script_run_pending:
            self.status_changed.emit("请等待脚本结束，再操作手机。")
            return
        # 原生线程可能已退出，但界面还没有处理录制和结束回调。
        if self._thread is not None:
            self.status_changed.emit("上一条手机操作尚未完成，请稍候。")
            return
        approved = self._device
        serial = approved.serial
        size = approved.screen_size
        width = size.width if size is not None else 0
        height = size.height if size is not None else 0
        dispatched_at_ns = time.monotonic_ns()

        cancelled = threading.Event()
        self._pending_dispatch_cancel = cancelled

        def execute() -> None:
            if cancelled.is_set():
                raise ValueError("设备选择、屏幕或脚本占用已变化，阻止未发送的手机操作")
            adb = AdbClient()
            guard = (
                AdbClient(executable=adb.executable, timeout=3.0)
                if approved.transport_id is not None else None
            )

            def target_revoked() -> bool:
                if cancelled.is_set():
                    return True
                # On modern ADB, reject a changed or missing transport even
                # before the next UI scan. This is observation, not a hardware
                # identity proof or atomic binding of the later adb command.
                if guard is not None:
                    current = next(
                        (item for item in guard.list_devices() if item.serial == serial), None
                    )
                    if (
                        current is None or not current.is_ready
                        or current.discovery_identity != approved.discovery_identity
                    ):
                        cancelled.set()
                return cancelled.is_set()

            if target_revoked():
                raise ValueError("设备连接身份已变化，阻止未发送的手机操作")
            phone = Phone(adb, serial)
            if target_revoked() or phone.screen_size() != size:
                raise ValueError("设备选择或逻辑屏幕尺寸已变化，阻止未发送的手机操作")
            # The SDK checks this predicate again before dispatch. A command
            # already handed off cannot be undone; never replay it automatically.
            action(phone, size, target_revoked)

        self._pending_record = (
            (record[0], record[1], serial, width, height, dispatched_at_ns)
            if record else None
        )
        self._pending_text_redacted = text_redacted
        self._pending_record_invalidated = False
        thread = _ActionThread(execute, self)
        self._thread = thread
        thread.completed.connect(self._on_completed)
        thread.finished.connect(self._on_finished)
        thread.finished.connect(thread.deleteLater)
        self._set_buttons_enabled(False)
        self.action_pending_changed.emit(True)
        self.status_changed.emit(f"正在向设备 {serial} 发送操作……")
        thread.start()

    def _set_buttons_enabled(self, enabled: bool) -> None:
        for button in (
            self.tap_button,
            self.long_press_button,
            self.swipe_button,
            self.drag_button,
            self.home_button,
            self.back_button,
            self.text_button,
        ):
            button.setEnabled(
                enabled
                and not self._script_run_pending
                and self._device is not None
                and self._device.is_ready
                and self._device.screen_size is not None
            )

    def _on_record_text_consent_changed(self, allowed: bool) -> None:
        if not allowed and self._pending_record is not None and self._pending_record[0] == "text":
            # The physical send may already have happened. Revocation still prevents
            # an uncommitted text record from reaching the recorder, even if re-enabled later.
            self._pending_record = None
            self._pending_text_redacted = True

    def _on_completed(self, message: str, success: bool) -> None:
        if success and self._pending_record is not None:
            action, params, serial, width, height, dispatched_at_ns = self._pending_record
            self.action_recorded.emit(
                action, params, serial, width, height, dispatched_at_ns
            )
        redacted_text = success and self._pending_text_redacted
        invalidated_record = success and self._pending_record_invalidated
        self._pending_record = None
        self._pending_text_redacted = False
        self._pending_record_invalidated = False
        if redacted_text:
            self.status_changed.emit(
                "手机操作已执行；文本内容未写入录制脚本（隐私保护）。"
            )
        elif invalidated_record:
            self.status_changed.emit("旧连接操作已返回成功；连接身份已变化，未纳入当前录制。")
        else:
            self.status_changed.emit(message if success else f"手机操作失败：{message}")

    def _on_finished(self) -> None:
        self._pending_record = None
        self._pending_text_redacted = False
        self._pending_record_invalidated = False
        self._thread = None
        self._pending_dispatch_cancel = None
        self._set_buttons_enabled(True)
        self.action_pending_changed.emit(False)

    def tap_at(self, x: int, y: int) -> None:
        self._run_action(
            lambda phone, size, cancel: phone.tap_at_screen_size(x, y, size, should_cancel=cancel),
            record=("tap", {"x": x, "y": y}),
        )

    def long_press_at(self, x: int, y: int) -> None:
        self._run_action(
            lambda phone, size, cancel: phone.swipe_at_screen_size(
                x, y, x, y, size, duration=1.0, should_cancel=cancel,
            ),
            record=("long_press", {"x": x, "y": y, "duration": 1.0}),
        )

    def swipe_between(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self._run_action(
            lambda phone, size, cancel: phone.swipe_at_screen_size(
                x1, y1, x2, y2, size, should_cancel=cancel,
            ),
            record=("swipe", {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "duration": 0.3}),
        )

    def tap(self) -> None:
        x, y = self.x.value(), self.y.value()
        self.tap_at(x, y)

    def long_press(self) -> None:
        x, y = self.x.value(), self.y.value()
        self.long_press_at(x, y)

    def swipe(self) -> None:
        x1, y1 = self.x.value(), self.y.value()
        x2, y2 = self.end_x.value(), self.end_y.value()
        self.swipe_between(x1, y1, x2, y2)

    def drag(self) -> None:
        x1, y1 = self.x.value(), self.y.value()
        x2, y2 = self.end_x.value(), self.end_y.value()
        self._run_action(
            lambda phone, size, cancel: phone.swipe_at_screen_size(
                x1, y1, x2, y2, size, duration=0.5, should_cancel=cancel,
            ),
            record=("swipe", {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "duration": 0.5}),
        )

    def key(self, keycode: str) -> None:
        self._run_action(
            lambda phone, _size, cancel: phone.press(keycode, should_cancel=cancel),
            record=("press", {"keycode": keycode}),
        )

    def send_text(self) -> None:
        value = self.text_input.text()
        if not value:
            self.status_changed.emit("请输入要发送的文本。")
            return
        include_text = self.record_text_content_checkbox.isChecked()
        self._run_action(
            lambda phone, _size, cancel: phone.text(value, should_cancel=cancel),
            record=("text", {"value": value}) if include_text else None,
            text_redacted=not include_text,
        )
