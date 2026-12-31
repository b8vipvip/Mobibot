"""桌面端脚本录制、保存、加载与执行控制面板。"""

from __future__ import annotations

import json
import math
import os
from copy import deepcopy
import threading
import time
import traceback
from pathlib import Path
from typing import Any
from queue import Empty, Queue

from mobibot.semantic import SemanticReceiver
from mobibot.semantic_adb import AdbSemanticSession

from PySide6.QtCore import QObject, QStandardPaths, QThread, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QApplication,
    QFileDialog,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mobibot import AdbClient, DeviceInfo, OperationRecorder, Phone, ScreenSize
from mobibot.project_assets import load_relative_template
from ..template_library import TemplateLibrary
from mobibot.recording import RecordingCapacityError
from mobibot.errors import ScriptCancelledError
from mobibot.script import (
    AutomationScript,
    ScriptExecutionControl,
    ScriptRecorder,
    ScriptRunner,
    ScriptStep,
)


from ..file_io import FileIdentity, file_identity, read_utf8_snapshot, write_utf8_atomically
from ..structured_editor_json import parse_editor_object


def _safe_recording_detail_value(value: object) -> object:
    """Recursively remove user-entered and credential-like fields from hover details."""
    if hasattr(value, "items"):
        safe: dict[str, object] = {}
        for raw_key, raw_value in value.items():
            key = str(raw_key)
            normalized = "".join(char for char in key.casefold() if char.isalnum())
            sensitive = (
                normalized in {
                    "value", "text", "contentdescription", "inputtext",
                    "enteredtext", "textinput", "displaytext", "clipboard",
                    "password", "passwd", "apikey", "accesskey", "clientsecret",
                    "cookie", "setcookie", "sessionid", "auth", "hint",
                    "label", "accessibilitylabel", "accessibilitytext",
                }
                or any(
                    marker in normalized
                    for marker in (
                        "password", "passwd", "secret", "token",
                        "authorization", "credential", "clipboard",
                        "apikey", "accesskey", "cookie", "session",
                    )
                )
                or normalized.endswith(("inputvalue", "enteredvalue"))
            )
            if not sensitive:
                safe[key] = _safe_recording_detail_value(raw_value)
        return safe
    if isinstance(value, (list, tuple)):
        return [_safe_recording_detail_value(item) for item in value]
    return value


class _ReorderableStepList(QListWidget):
    """支持拖放排序，并将新的步骤索引顺序交给脚本面板校验。"""

    order_changed = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def dropEvent(self, event: object) -> None:
        super().dropEvent(event)  # type: ignore[arg-type]
        order = [
            self.item(row).data(Qt.ItemDataRole.UserRole)
            for row in range(self.count())
        ]
        self.order_changed.emit(order)


class _ScriptRunThread(QThread):
    completed = Signal(str, bool)
    step_started = Signal(int, str)
    breakpoint_hit = Signal(int, str)
    variables_changed = Signal(dict)
    step_result = Signal(int, str, str, float, str)
    failed = Signal(str)

    def __init__(
        self,
        serial: str,
        script: AutomationScript,
        asset_directory: Path,
        cancel_event: threading.Event,
        execution_control: ScriptExecutionControl,
        parent: QWidget,
        *, approved_device: DeviceInfo | None = None,
    ) -> None:
        super().__init__(parent)
        self._serial = serial
        self._approved_device = approved_device
        self._script = script
        self._asset_directory = asset_directory
        self._cancel_event = cancel_event
        self._execution_control = execution_control

    def _load_asset(self, name: str) -> bytes:
        return load_relative_template(self._asset_directory, name)

    def _emit_step_result(
        self, index: int, step: ScriptStep, result: object,
        duration: float, error: str | None,
    ) -> None:
        detail = (
            error
            if error is not None
            else json.dumps(result, ensure_ascii=False, default=str)
        )
        self.step_result.emit(
            index, step.action, "失败" if error is not None else "成功",
            duration * 1000, detail,
        )

    def run(self) -> None:
        try:
            if self._cancel_event.is_set():
                raise ScriptCancelledError("设备连接或脚本执行已取消")
            adb = AdbClient()
            if self._approved_device is not None:
                adb = adb.bound_to(self._approved_device)
            phone = Phone(adb, self._serial)
            runner = ScriptRunner(phone)
            runner.run(
                self._script,
                asset_loader=self._load_asset,
                should_cancel=self._cancel_event.is_set,
                on_step=lambda index, step: self.step_started.emit(index, step.action),
                execution_control=self._execution_control,
                on_breakpoint=lambda index, step: self.breakpoint_hit.emit(
                    index, step.action
                ),
                on_variables=lambda values: self.variables_changed.emit(dict(values)),
                on_step_result=self._emit_step_result,
            )
        except ScriptCancelledError as exc:
            self.completed.emit(str(exc), False)
        except Exception as exc:
            self.completed.emit(str(exc), False)
            self.failed.emit(traceback.format_exc())
        else:
            self.completed.emit("脚本执行完成。", True)


class _ScriptRunRelay(QObject):
    """GUI-affine signal receiver scoped to one exact structured run."""

    def __init__(self, panel: ScriptControlPanel, owner: _ScriptRunThread) -> None:
        super().__init__(panel)
        self._panel = panel
        self._owner = owner

    def _current(self) -> bool:
        return self._panel._run_thread is self._owner

    @Slot()
    def started(self) -> None:
        if self._current():
            self._panel._update_controls()

    @Slot(int, str)
    def step_started(self, index: int, action: str) -> None:
        if self._current():
            self._panel._on_step_started(index, action)

    @Slot(int, str)
    def breakpoint_hit(self, index: int, action: str) -> None:
        if self._current():
            self._panel._on_breakpoint_hit(index, action)

    @Slot(dict)
    def variables_changed(self, values: dict) -> None:
        if self._current():
            self._panel._on_variables_changed(values)

    @Slot(int, str, str, float, str)
    def step_result(
        self, index: int, action: str, status: str, duration_ms: float, detail: str,
    ) -> None:
        if self._current():
            self._panel._on_step_result(index, action, status, duration_ms, detail)

    @Slot(str, bool)
    def completed(self, message: str, success: bool) -> None:
        if self._current():
            self._panel._on_run_completed(message, success)

    @Slot(str)
    def failed(self, traceback_text: str) -> None:
        if self._current():
            self._panel._on_run_failed(traceback_text)

    @Slot()
    def finished(self) -> None:
        try:
            if self._current():
                self._panel._on_run_finished()
        finally:
            # This GUI receiver may still have old queued events. Once deleted they
            # are discarded; until then each entry also checks exact run ownership.
            self.deleteLater()


class PhoneLink:
    """一次连接独享队列，界面确认后才请求下一页。"""

    def __init__(self, snapshot, code: str, *, approved_device: DeviceInfo | None = None) -> None:
        self.desktop = snapshot.session_id
        self.cancel = threading.Event()
        self.pages = Queue(maxsize=1)
        self.acks = Queue(maxsize=1)
        self.receiver = None
        self._transport_lock = threading.Lock()
        self._transport: AdbSemanticSession | None = None
        threading.Thread(
            target=self._run, args=(snapshot, code, approved_device), daemon=True
        ).start()

    def _register_transport(self, transport: AdbSemanticSession) -> None:
        with self._transport_lock:
            self._transport = transport
            if self.cancel.is_set():
                transport.abort_transport()

    def stop(self) -> None:
        with self._transport_lock:
            if self.cancel.is_set():
                return
            self.cancel.set()
            if self._transport is not None:
                self._transport.abort_transport()
            # A late reply is never retained or offered to the UI after stop.
            while not self.pages.empty():
                try:
                    self.pages.get_nowait()
                except Empty:
                    break

    def _run(self, snapshot, code: str, approved_device: DeviceInfo | None) -> None:
        transport = None
        try:
            local = OperationRecorder()
            local.start(snapshot.device_serial, snapshot.screen_width,
                        snapshot.screen_height, snapshot.orientation)
            transport = AdbSemanticSession(
                local, code, cancel_event=self.cancel, on_connected=self._register_transport,
                approved_device=approved_device,
            )
            cursor = 0
            while not self.cancel.is_set():
                page = transport.read_page(cursor)
                with self._transport_lock:
                    if self.cancel.is_set():
                        break
                    self.pages.put_nowait((transport.android_session, page))
                while not self.cancel.is_set():
                    try:
                        cursor = self.acks.get(timeout=0.1)
                        break
                    except Empty:
                        continue
                if not page["has_more"]:
                    self.cancel.wait(0.4)
        except Exception:
            with self._transport_lock:
                if not self.cancel.is_set() and self.pages.empty():
                    self.pages.put_nowait(None)
        finally:
            try:
                if transport is not None:
                    transport.close()
            finally:
                with self._transport_lock:
                    self._transport = None


class ScriptControlPanel(QGroupBox):
    """把触控面板成功执行的操作录制为脚本，并支持回放。"""

    status_changed = Signal(str)
    generated_code = Signal(str)
    run_pending_changed = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("脚本录制与运行", parent)
        self._device: DeviceInfo | None = None
        self._recorder: ScriptRecorder | None = None
        self._operation_recorder = OperationRecorder()
        self._recording_paused = False
        self._interrupted_recording: tuple[str, ScreenSize | None] | None = None
        self._action_pending = False
        self._recording_started_ns = 0
        self._pending_observation_elapsed_ms = 0
        self._script: AutomationScript | None = None
        self._saved_script_snapshot: tuple[str, str] | None = None
        self._saved_script_file: Path | None = None
        self._saved_script_identity: FileIdentity | None = None
        self._steps: list[ScriptStep] = []
        self._undo_steps: list[tuple[bytes | None, int | None]] = []
        self._redo_steps: list[tuple[bytes | None, int | None]] = []
        self._script_directory = Path.cwd()
        self._run_thread: _ScriptRunThread | None = None
        self._run_relay: _ScriptRunRelay | None = None
        self._cancel_event = threading.Event()
        self._execution_control: ScriptExecutionControl | None = None
        self._last_step_index = -1
        self._breakpoints: set[int] = set()
        self._conditional_breakpoints: dict[int, tuple[object, str, object]] = {}

        layout = QVBoxLayout(self)
        self.device_label = QLabel("请先选择已连接并授权的手机")
        layout.addWidget(self.device_label)

        form = QFormLayout()
        self.script_name_input = QLineEdit("未命名脚本")
        form.addRow("脚本名称：", self.script_name_input)
        layout.addLayout(form)

        record_row = QHBoxLayout()
        self.record_button = QPushButton("开始录制")
        self.pause_record_button = QPushButton("暂停录制")
        self.resume_record_button = QPushButton("继续录制")
        self.stop_record_button = QPushButton("停止录制")
        self.clear_record_button = QPushButton("清空录制")
        self.preview_code_button = QPushButton("预览并插入代码")
        self.record_status_label = QLabel("录制状态：未开始")
        self.record_button.clicked.connect(self.start_recording)
        self.pause_record_button.clicked.connect(self.pause_recording)
        self.resume_record_button.clicked.connect(self.resume_recording)
        self.stop_record_button.clicked.connect(self.stop_recording)
        self.clear_record_button.clicked.connect(self.clear_recording)
        self.preview_code_button.clicked.connect(self.preview_recorded_code)
        for button in (
            self.record_button, self.pause_record_button, self.resume_record_button,
            self.stop_record_button, self.clear_record_button, self.preview_code_button,
        ):
            record_row.addWidget(button)
        layout.addWidget(self.record_status_label)
        self._link = None
        self._seen_sessions = set()
        self._phone_timer = QTimer(self)
        self._phone_timer.setInterval(50)
        self._phone_timer.timeout.connect(self._receive_phone)
        self.phone_button = QPushButton("连接手机语义录制")
        self.phone_button.clicked.connect(self._toggle_phone)
        layout.addWidget(self.phone_button)
        layout.addLayout(record_row)

        file_row = QHBoxLayout()
        self.save_button = QPushButton("保存脚本")
        self.load_button = QPushButton("载入脚本")
        self.save_button.clicked.connect(self.save_script)
        self.load_button.clicked.connect(self.load_script)
        file_row.addWidget(self.save_button)
        file_row.addWidget(self.load_button)
        layout.addLayout(file_row)

        run_row = QHBoxLayout()
        self.run_button = QPushButton("运行脚本")
        self.stop_run_button = QPushButton("停止运行")
        self.pause_run_button = QPushButton("暂停")
        self.resume_run_button = QPushButton("继续")
        self.step_run_button = QPushButton("单步执行")
        self.run_button.clicked.connect(self.run_script)
        self.stop_run_button.clicked.connect(self.stop_script)
        self.pause_run_button.clicked.connect(self.pause_script)
        self.resume_run_button.clicked.connect(self.resume_script)
        self.step_run_button.clicked.connect(self.step_script)
        self._scheduled = None
        self._delay_snapshot = None
        self._delay_revision = 0
        self._delay_timer = QTimer(self)
        self._delay_timer.setInterval(250)
        self._delay_timer.timeout.connect(self._delay_tick)
        self.delay_button = QPushButton("延时运行")
        self.delay_button.clicked.connect(self._toggle_delay)
        self.script_name_input.textChanged.connect(self._cancel_delay)
        run_row.addWidget(self.run_button)
        run_row.addWidget(self.delay_button)
        run_row.addWidget(self.pause_run_button)
        run_row.addWidget(self.resume_run_button)
        run_row.addWidget(self.step_run_button)
        run_row.addWidget(self.stop_run_button)
        layout.addLayout(run_row)

        edit_row = QHBoxLayout()
        self.add_step_button = QPushButton("新增步骤")
        self.add_flow_button = QPushButton("新增流程块")
        self.flow_button = QPushButton("流程块操作")
        self._flow_ranges: dict[int, tuple[int, int]] = {}
        self._flow_stack: list[tuple[int, int | None]] = []
        menu = QMenu(self.flow_button)
        for label, operation in (("定位到块首", "start"), ("定位到块尾", "end"),
                                 ("复制整个流程块", "copy"), ("删除整个流程块", "delete")):
            menu.addAction(label).triggered.connect(
                lambda checked=False, op=operation: self._flow_operation(op)
            )
        self.flow_button.setMenu(menu)
        self.edit_step_button = QPushButton("编辑步骤")
        self.delete_step_button = QPushButton("删除步骤")
        self.move_step_up_button = QPushButton("上移")
        self.move_step_down_button = QPushButton("下移")
        self.copy_step_button = QPushButton("复制步骤")
        self.toggle_breakpoint_button = QPushButton("切换断点")
        self.conditional_breakpoint_button = QPushButton("条件断点")
        self.add_step_button.clicked.connect(self.add_step)
        self.add_flow_button.clicked.connect(self.add_flow_block)
        self.edit_step_button.clicked.connect(self.edit_step)
        self.delete_step_button.clicked.connect(self.delete_step)
        self.move_step_up_button.clicked.connect(lambda: self.move_step(-1))
        self.move_step_down_button.clicked.connect(lambda: self.move_step(1))
        self.copy_step_button.clicked.connect(self.copy_step)
        self.toggle_breakpoint_button.clicked.connect(self.toggle_breakpoint)
        self.conditional_breakpoint_button.clicked.connect(self.toggle_conditional_breakpoint)
        for button in (
            self.add_step_button, self.add_flow_button, self.flow_button, self.edit_step_button,
            self.delete_step_button, self.move_step_up_button, self.move_step_down_button,
            self.copy_step_button, self.toggle_breakpoint_button,
            self.conditional_breakpoint_button,
        ):
            edit_row.addWidget(button)
        layout.addLayout(edit_row)

        debug_row = QHBoxLayout()
        self.undo_steps_button = QPushButton("撤销步骤")
        self.redo_steps_button = QPushButton("重做步骤")
        self.undo_steps_button.clicked.connect(lambda: self._restore_steps(False))
        self.redo_steps_button.clicked.connect(lambda: self._restore_steps(True))
        debug_row.addWidget(self.undo_steps_button)
        debug_row.addWidget(self.redo_steps_button)
        self.breakpoint_summary = QLabel()
        self.previous_breakpoint_button = QPushButton("上一个断点")
        self.next_breakpoint_button = QPushButton("下一个断点")
        self.remove_breakpoint_button = QPushButton("移除当前断点")
        self.clear_breakpoints_button = QPushButton("清空断点")
        self.previous_breakpoint_button.clicked.connect(lambda: self._jump_breakpoint(-1))
        self.next_breakpoint_button.clicked.connect(lambda: self._jump_breakpoint(1))
        self.remove_breakpoint_button.clicked.connect(self._remove_breakpoint)
        self.clear_breakpoints_button.clicked.connect(self._clear_breakpoints)
        for widget in (
            self.breakpoint_summary, self.previous_breakpoint_button,
            self.next_breakpoint_button, self.remove_breakpoint_button,
            self.clear_breakpoints_button,
        ):
            debug_row.addWidget(widget)
        layout.addLayout(debug_row)

        step_workspace = QHBoxLayout()
        self.step_list = _ReorderableStepList()
        self.step_list.currentRowChanged.connect(lambda _row: self._update_controls())
        self.step_list.order_changed.connect(self._on_steps_reordered)
        step_workspace.addWidget(self.step_list, 3)

        variable_group = QGroupBox("运行时变量")
        variable_layout = QVBoxLayout(variable_group)
        self.variable_table = QTableWidget(0, 2)
        self.variable_table.setHorizontalHeaderLabels(["变量名", "当前值"])
        self.variable_table.horizontalHeader().setStretchLastSection(True)
        self.variable_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.variable_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        variable_layout.addWidget(self.variable_table)
        step_workspace.addWidget(variable_group, 2)
        layout.addLayout(step_workspace, 1)

        timeline_group = QGroupBox("录制事件时间线（包含不可回放观察事件）")
        timeline_layout = QVBoxLayout(timeline_group)
        self.event_timeline_table = QTableWidget(0, 6)
        self.event_timeline_table.setHorizontalHeaderLabels(
            ["序号", "事件", "来源", "坐标精度", "间隔（毫秒）", "可回放"]
        )
        self.event_timeline_table.horizontalHeader().setStretchLastSection(True)
        self.event_timeline_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.event_timeline_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.event_timeline_table.setMaximumHeight(150)
        timeline_layout.addWidget(self.event_timeline_table)
        layout.addWidget(timeline_group)

        log_group = QGroupBox("步骤执行记录")
        log_layout = QVBoxLayout(log_group)
        self.execution_log_table = QTableWidget(0, 5)
        self.execution_log_table.setHorizontalHeaderLabels(
            ["步骤", "动作", "状态", "耗时（毫秒）", "结果 / 错误"]
        )
        self.execution_log_table.horizontalHeader().setStretchLastSection(True)
        self.execution_log_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.execution_log_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.execution_log_table.setMaximumHeight(190)
        log_layout.addWidget(self.execution_log_table)
        layout.addWidget(log_group)
        self._update_controls()

    @property
    def current_script(self) -> AutomationScript | None:
        return self._script

    @property
    def is_recording(self) -> bool:
        return (
            self._recorder is not None
            and self._recorder.is_recording
            and not self._recording_paused
        )

    @property
    def has_recording_session(self) -> bool:
        return self._operation_recorder.state in {"recording", "paused"}

    @property
    def has_pending_run(self) -> bool:
        """脚本运行或结束回调尚未由界面处理。"""
        return self._run_thread is not None

    def set_action_pending(self, pending: bool) -> None:
        if pending:
            self._delay_revision += 1
        self._action_pending = pending
        self._update_controls()

    def set_device(self, device: DeviceInfo | None) -> None:
        if (device is None or not device.is_ready or self._device is None
                or device.discovery_identity != self._device.discovery_identity
                or device.screen_size != self._device.screen_size):
            self._delay_revision += 1
        if (
            self._run_thread is not None
            and self._device is not None
            and (
                device is None
                or device.discovery_identity != self._device.discovery_identity
                or device.screen_size != self._device.screen_size
                or not device.is_ready
            )
        ):
            self.stop_script()
            self.status_changed.emit(
                "设备已切换、离线或屏幕尺寸发生变化，正在安全停止原设备脚本。"
            )
        if (
            self.has_recording_session
            and self._device is not None
            and (
                device is None
                or device.discovery_identity != self._device.discovery_identity
                or device.screen_size != self._device.screen_size
                or not device.is_ready
            )
        ):
            # Stop and preserve only already-confirmed actions from the old device.
            # Switching devices must never silently erase the user's recording.
            original = (self._device.serial, self._device.screen_size)
            self._interrupted_recording = original
            self.stop_recording()
            self.record_status_label.setText("录制状态：设备已切换或尺寸变化，原录制待人工复核")
            self.status_changed.emit("录制因设备状态变化安全终止，已保留原有步骤；不会自动回放。")

        self._device = device
        if device is None:
            self.device_label.setText("请先选择已连接并授权的手机")
        else:
            self.device_label.setText(
                f"当前设备：{device.model or device.serial}"
            )
        self._update_controls()

    def start_recording(self) -> None:
        if self._device is None or not self._device.is_ready:
            self.status_changed.emit("请先选择已连接并授权的手机。")
            return
        if self._run_thread is not None:
            self.status_changed.emit("脚本运行期间不能开始录制。")
            return
        if self._device.screen_size is None:
            self.status_changed.emit("无法开始录制：尚未获取手机逻辑屏幕分辨率。")
            return
        device = self._device
        size = device.screen_size
        if self.has_recording_session or self._action_pending:
            self.status_changed.emit("请先结束当前录制或手机操作。")
            return
        revision = self._delay_revision
        approved_editor = self._structured_editor_token()
        if not self._confirm_discard_structured_changes(starting_recording=True):
            return
        # 确认对话框期间轮询仍可能报告断连、切换或屏幕旋转。
        current = self._device
        if (
            current is None or not current.is_ready
            or current.discovery_identity != device.discovery_identity
            or current.screen_size != size or self._delay_revision != revision
            or self._structured_editor_token() != approved_editor
            or self.has_recording_session or self._action_pending
            or self._run_thread is not None
        ):
            self.status_changed.emit("设备或操作状态已变化，请重新确认后开始录制。")
            return
        name = self.script_name_input.text().strip() or "未命名脚本"
        orientation = "landscape" if size.is_landscape else "portrait"
        try:
            self._operation_recorder.start(
                current.serial, size.width, size.height, orientation
            )
        except (RuntimeError, ValueError) as exc:
            self.status_changed.emit(f"无法开始录制：{exc}")
            return
        self._recorder = ScriptRecorder(name)
        self._recorder.start()
        self._pending_observation_elapsed_ms = 0
        self.event_timeline_table.setRowCount(0)
        self._recording_paused = False
        self._recording_started_ns = time.monotonic_ns()
        self._interrupted_recording = None
        self._script = None
        self._clear_saved_script_identity()
        self._reset_step_history()
        self._steps = []
        self._breakpoints.clear()
        self._conditional_breakpoints.clear()
        self.variable_table.setRowCount(0)
        self.step_list.clear()
        self.record_status_label.setText("录制状态：正在录制")
        self.status_changed.emit("开始录制：请在投屏画面或手机操作面板中执行操作。")
        self._update_controls()

    def pause_recording(self) -> None:
        if not self.is_recording:
            return
        try:
            self._disconnect_phone()
            self._operation_recorder.pause()
        except RuntimeError as exc:
            self.status_changed.emit(f"暂停录制失败：{exc}")
            return
        self._recording_paused = True
        self.record_status_label.setText("录制状态：已暂停")
        self.status_changed.emit("录制已暂停，暂停期间的操作不会写入录制记录。")
        self._update_controls()

    def resume_recording(self) -> None:
        if not self._recording_paused:
            return
        try:
            self._operation_recorder.resume()
        except RuntimeError as exc:
            self.status_changed.emit(f"继续录制失败：{exc}")
            return
        self._recording_paused = False
        self.record_status_label.setText("录制状态：正在录制")
        self.status_changed.emit("录制已继续，仍使用当前录制会话。")
        self._update_controls()

    def clear_recording(self) -> None:
        if self._run_thread is not None:
            self.status_changed.emit("脚本运行期间不能清空录制内容。")
            return
        if (
            not self.has_recording_session
            and self._recorder is None
            and self._script is None
        ):
            self._disconnect_phone()
            self._operation_recorder.clear()
            self.event_timeline_table.setRowCount(0)
            self._reset_step_history()
            self._update_controls()
            self.status_changed.emit("当前没有可清空的录制记录。")
            return
        self._disconnect_phone()
        self._operation_recorder.clear()
        self._pending_observation_elapsed_ms = 0
        self.event_timeline_table.setRowCount(0)
        self._recorder = None
        self._recording_paused = False
        self._interrupted_recording = None
        self._script = None
        self._clear_saved_script_identity()
        self._reset_step_history()
        self._steps = []
        self._breakpoints.clear()
        self._conditional_breakpoints.clear()
        self.step_list.clear()
        self.record_status_label.setText("录制状态：已清空")
        self.status_changed.emit("录制记录已清空。")
        self._update_controls()

    def preview_recorded_code(self) -> None:
        if self.has_recording_session:
            self.status_changed.emit("请先停止当前录制，再预览生成代码。")
            return
        if self._script is None:
            self.status_changed.emit("当前没有可预览的脚本。")
            return
        try:
            snapshot = (
                self._operation_recorder.snapshot()
                if self._operation_recorder.state == "stopped"
                else None
            )
            device_serial = (
                snapshot.device_serial
                if snapshot is not None
                else self._device.serial
                if self._device is not None
                else None
            )
            lines = [
                "# 由 Mobibot 桌面工作台生成；请检查设备信息后再运行。",
            ]
            if snapshot is not None:
                lines.extend([
                    f"# 设备：{snapshot.device_serial}",
                    (
                        f"# 录制屏幕：{snapshot.screen_width}x{snapshot.screen_height}，"
                        f"方向：{snapshot.orientation}"
                    ),
                ])
            elif self._device is not None and self._device.screen_size is not None:
                size = self._device.screen_size
                lines.extend([
                    f"# 当前选中设备：{self._device.serial}",
                    f"# 当前屏幕：{size.width}x{size.height}",
                ])
            lines.extend([
                "import time",
                "",
                "from mobibot import AdbClient, Phone",
                "",
                (
                    f"phone = Phone(AdbClient(), {device_serial!r})"
                    if device_serial
                    else 'DEVICE_SERIAL = "请填写已授权设备序列号"'
                    "\nphone = Phone(AdbClient(), DEVICE_SERIAL)"
                ),
            ])
            visual_actions = {
                "tap_image", "wait_image", "tap_color", "wait_color", "tap_text", "wait_text"
            }
            image_actions = {"tap_image", "wait_image"}
            if any(step.action in visual_actions for step in self._script.steps):
                lines.insert(
                    lines.index("from mobibot import AdbClient, Phone"),
                    "from mobibot import AutomationSession",
                )
                lines.extend(["", "automation = AutomationSession(phone)"])
            if any(step.action in image_actions for step in self._script.steps):
                lines.insert(lines.index("import time"), "from pathlib import Path")
                lines.insert(
                    lines.index("from mobibot import AdbClient, Phone"),
                    "from mobibot.project_assets import load_relative_template",
                )

            used_names: set[str] = set()
            for step in self._script.steps:
                if step.action == "set_variable":
                    used_names.add(str(step.params.get("name", "")))

                def collect_variable_refs(value: object) -> None:
                    if isinstance(value, dict):
                        if set(value) == {"$var"} and isinstance(value["$var"], str):
                            used_names.add(value["$var"])
                        else:
                            for item in value.values():
                                collect_variable_refs(item)
                    elif isinstance(value, list):
                        for item in value:
                            collect_variable_refs(item)

                collect_variable_refs(step.params)

            def python_value(value: object) -> str:
                if isinstance(value, dict):
                    if set(value) == {"$var"}:
                        name = value["$var"]
                        if not isinstance(name, str) or not name.isidentifier():
                            raise ValueError("脚本变量引用无效")
                        return name
                    return "{" + ", ".join(
                        f"{key!r}: {python_value(item)}" for key, item in value.items()
                    ) + "}"
                if isinstance(value, list):
                    return "[" + ", ".join(python_value(item) for item in value) + "]"
                if value is None or isinstance(value, (str, int, float, bool)):
                    return repr(value)
                raise ValueError("脚本参数包含无法转换为 Python 的数据类型")

            operators = {
                "eq": "==", "ne": "!=", "gt": ">", "gte": ">=",
                "lt": "<", "lte": "<=", "contains": "in",
                "not_contains": "not in",
            }
            indent = 0
            blocks: list[dict[str, object]] = []
            repeat_index = 0
            template_index = 0

            def emit(statement: str) -> None:
                lines.append("    " * indent + statement)

            def mark_parent_body() -> None:
                if blocks:
                    blocks[-1]["body"] = True

            def emit_pass_for_empty_block() -> None:
                if blocks and not blocks[-1]["body"]:
                    emit("pass")
                    blocks[-1]["body"] = True

            for step in self._script.steps:
                params = step.params
                action = step.action
                if action == "repeat":
                    mark_parent_body()
                    repeat_index += 1
                    variable = f"_mobibot_repeat_{repeat_index}"
                    while variable in used_names:
                        repeat_index += 1
                        variable = f"_mobibot_repeat_{repeat_index}"
                    emit(f"for {variable} in range({params['count']}):")
                    blocks.append({"kind": "repeat", "body": False})
                    indent += 1
                    continue
                if action == "end_repeat":
                    if not blocks or blocks[-1]["kind"] != "repeat":
                        raise ValueError("脚本 repeat/end_repeat 结构不完整")
                    emit_pass_for_empty_block()
                    blocks.pop()
                    indent -= 1
                    continue
                if action == "if":
                    mark_parent_body()
                    operator = params["operator"]
                    left = python_value(params["left"])
                    if operator == "truthy":
                        condition = f"bool({left})"
                    else:
                        symbol = operators.get(operator)
                        if symbol is None:
                            raise ValueError(f"不支持生成条件运算符：{operator}")
                        right = python_value(params["right"])
                        if operator in {"contains", "not_contains"}:
                            condition = f"({right} {symbol} {left})"
                        else:
                            condition = f"({left} {symbol} {right})"
                    emit(f"if {condition}:")
                    blocks.append({"kind": "if", "body": False, "else_seen": False})
                    indent += 1
                    continue
                if action == "else":
                    if not blocks or blocks[-1]["kind"] != "if" or blocks[-1]["else_seen"]:
                        raise ValueError("脚本 if/else 结构不完整")
                    emit_pass_for_empty_block()
                    indent -= 1
                    emit("else:")
                    indent += 1
                    blocks[-1]["body"] = False
                    blocks[-1]["else_seen"] = True
                    continue
                if action == "end_if":
                    if not blocks or blocks[-1]["kind"] != "if":
                        raise ValueError("脚本 if/end_if 结构不完整")
                    emit_pass_for_empty_block()
                    blocks.pop()
                    indent -= 1
                    continue

                mark_parent_body()
                if action == "set_variable":
                    emit(f"{params['name']} = {python_value(params['value'])}")
                elif action == "wait":
                    emit(f"time.sleep({float(params['seconds'])!r})")
                elif action == "tap":
                    emit(f"phone.tap({params['x']}, {params['y']})")
                elif action == "double_tap":
                    emit(
                        f"phone.double_tap({params['x']}, {params['y']}, "
                        f"interval={params.get('interval', 0.1)!r})"
                    )
                elif action == "long_press":
                    emit(
                        f"phone.long_press({params['x']}, {params['y']}, "
                        f"duration={params.get('duration', 1.0)!r})"
                    )
                elif action in {"swipe", "drag"}:
                    emit(
                        f"phone.{action}("
                        f"{params['x1']}, {params['y1']}, {params['x2']}, {params['y2']}, "
                        f"duration={params.get('duration', 0.3)!r})"
                    )
                elif action == "press":
                    emit(f"phone.press({params['keycode']!r})")
                elif action == "text":
                    emit(f"phone.text({params['value']!r})")
                elif action in {"tap_image", "wait_image"}:
                    template_index += 1
                    template_name = f"_mobibot_template_{template_index}"
                    while template_name in used_names:
                        template_index += 1
                        template_name = f"_mobibot_template_{template_index}"
                    used_names.add(template_name)
                    emit(
                        f"{template_name} = load_relative_template("
                        f"Path(__file__).resolve().parent, {params['template']!r})"
                    )
                    kwargs = [
                        f"threshold={params.get('threshold', 0.90)!r}",
                        f"scales=tuple({python_value(params.get('scales', [1.0]))})",
                    ]
                    if "region" in params:
                        kwargs.append(f"region=tuple({python_value(params['region'])})")
                    if action == "tap_image":
                        emit(f"if automation.tap_image({template_name}, {', '.join(kwargs)}) is None:")
                    else:
                        kwargs.extend([
                            f"timeout={params.get('timeout', 10)!r}",
                            f"interval={params.get('interval', 0.5)!r}",
                        ])
                        emit(
                            f"if automation.wait_for_image({template_name}, "
                            f"{', '.join(kwargs)}) is None:"
                        )
                    indent += 1
                    emit('raise TimeoutError("未找到模板图片")')
                    indent -= 1
                elif action in {"tap_color", "wait_color"}:
                    kwargs = [
                        f"tolerance={params.get('tolerance', 0)!r}",
                        f"mode={params.get('mode', 'channel')!r}",
                    ]
                    if "region" in params:
                        kwargs.append(f"region=tuple({python_value(params['region'])})")
                    if action == "tap_color":
                        call = f"automation.tap_color(tuple({python_value(params['rgb'])}), {', '.join(kwargs)})"
                    else:
                        kwargs.extend([
                            f"timeout={params.get('timeout', 10)!r}",
                            f"interval={params.get('interval', 0.5)!r}",
                        ])
                        call = f"automation.wait_for_color(tuple({python_value(params['rgb'])}), {', '.join(kwargs)})"
                    emit(f"if {call} is None:")
                    indent += 1
                    emit('raise TimeoutError("未找到目标颜色")')
                    indent -= 1
                elif action in {"tap_text", "wait_text"}:
                    kwargs = [
                        f"exact={params.get('exact', True)!r}",
                        f"language={params.get('language', 'zh')!r}",
                    ]
                    if "region" in params:
                        kwargs.append(f"region=tuple({python_value(params['region'])})")
                    if action == "tap_text":
                        call = f"automation.tap_text({params['target']!r}, {', '.join(kwargs)})"
                    else:
                        kwargs.extend([
                            f"timeout={params.get('timeout', 10)!r}",
                            f"interval={params.get('interval', 0.5)!r}",
                        ])
                        call = f"automation.wait_for_text({params['target']!r}, {', '.join(kwargs)})"
                    emit(f"if {call} is None:")
                    indent += 1
                    emit(f"raise TimeoutError({('未找到文字：' + str(params['target']))!r})")
                    indent -= 1
                else:
                    raise ValueError(
                        f"步骤动作 {action} 暂不支持直接生成 Python API 代码"
                    )

            if blocks or indent != 0:
                raise ValueError("脚本流程块缺少结束标记，无法生成 Python 代码")
            source = "\n".join(lines) + "\n"
        except (RuntimeError, ValueError, KeyError, TypeError) as exc:
            self.status_changed.emit(f"生成代码失败：{exc}")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("录制代码预览")
        dialog.resize(760, 560)
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit(dialog)
        editor.setReadOnly(True)
        editor.setPlainText(source)
        layout.addWidget(editor, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, parent=dialog)
        insert_button = buttons.addButton("插入 Python 编辑器", QDialogButtonBox.ButtonRole.AcceptRole)
        insert_button.clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.generated_code.emit(source)
            self.status_changed.emit("录制代码已插入 Python 编辑器；未自动执行。")

    def record_action(
        self,
        action: str,
        params: object,
        device_serial: str | None = None,
        screen_width: int | None = None,
        screen_height: int | None = None,
        dispatched_at_ns: int | None = None,
    ) -> None:
        if not self.is_recording:
            return
        if not isinstance(params, dict):
            self.status_changed.emit("录制失败：动作参数格式不正确。")
            return
        if device_serial is not None and device_serial != self._device.serial:
            self.status_changed.emit("已忽略设备切换前发起的操作，防止跨设备混录。")
            return
        if dispatched_at_ns is not None and dispatched_at_ns < self._recording_started_ns:
            self.status_changed.emit("已忽略录制开始前发起的操作。")
            return
        if self._device is None or self._device.screen_size is None:
            self.status_changed.emit("录制动作失败：当前设备屏幕信息不可用。")
            return
        size = self._device.screen_size
        width = screen_width if screen_width is not None else size.width
        height = screen_height if screen_height is not None else size.height
        orientation = "landscape" if width > height else "portrait"
        try:
            # 先用脚本模型完整校验动作，避免后续 ScriptStep 校验失败时，
            # OperationRecorder 已经写入事件而界面步骤却没有提交。
            step = ScriptStep(action, dict(params))
            event = self._operation_recorder.record(
                action, params,
                device_serial=self._device.serial,
                screen_width=width,
                screen_height=height,
                orientation=orientation,
                timestamp_ns=dispatched_at_ns,
                source="desktop_injected",
            )
            replay_elapsed_ms = event.elapsed_ms + self._pending_observation_elapsed_ms
            wait_step = (
                ScriptStep("wait", {"seconds": replay_elapsed_ms / 1000})
                if replay_elapsed_ms > 0
                else None
            )
            if wait_step is not None:
                self._recorder.record("wait", seconds=replay_elapsed_ms / 1000)
            self._recorder.record(step.action, **step.params)
        except RecordingCapacityError as exc:
            self.stop_recording()
            self.status_changed.emit(f"录制提前停止：{exc}；仅保留此前已记录步骤，当前操作可能已发生。")
            return
        except (TypeError, ValueError, RuntimeError) as exc:
            self.status_changed.emit(f"录制动作失败：{exc}")
            return
        self._pending_observation_elapsed_ms = 0
        if wait_step is not None:
            self._steps.append(wait_step)
            self._append_step(len(self._steps) - 1, wait_step)
        self._steps.append(step)
        self._append_step(len(self._steps) - 1, step)
        self._append_event_timeline_row(
            step.action.value if hasattr(step.action, "value") else str(step.action),
            event.source,
            event.coordinate_precision,
            event.elapsed_ms,
            event.replayable,
            details=event.params,
        )
        self.status_changed.emit(
            f"已记录动作：{step.action}；来源：{event.source}；"
            f"坐标精度：{event.coordinate_precision}；"
            f"可回放：{'是' if event.replayable else '否'}。"
        )
        self._update_controls()

    def _toggle_phone(self) -> None:
        if self._link is not None:
            self._disconnect_phone()
            return
        if not self.is_recording or self._device is None or not self._device.is_ready:
            return
        approved = self._device
        revision = self._delay_revision
        snapshot = self._operation_recorder.snapshot()
        code, accepted = QInputDialog.getText(
            self, "连接手机语义录制", "请在手机启动新的语义录制并允许共享，输入 16 位配对码",
            QLineEdit.EchoMode.Password,
        )
        if not accepted or not self.is_recording:
            return
        if (
            self._operation_recorder.snapshot().session_id != snapshot.session_id
            or self._link is not None or self._device is None or not self._device.is_ready
            or self._device.discovery_identity != approved.discovery_identity
            or self._delay_revision != revision
        ):
            self.status_changed.emit("设备或录制会话已变化，请在手机重新确认共享。")
            return
        if len(code) != 16 or not code.isascii() or not code.isdigit():
            self.status_changed.emit("配对码必须为 16 位数字。")
            return
        link = PhoneLink(snapshot, code, approved_device=approved)
        self._link = link
        self.phone_button.setText("取消连接")
        self._phone_timer.start()
        self.destroyed.connect(lambda *_args, cancel=link.cancel: cancel.set())

    def _disconnect_phone(self) -> None:
        if self._link is not None:
            if self._link.receiver is not None:
                self._link.receiver.close()
            self._link.stop()
            self._link = None
        self._phone_timer.stop()
        self.phone_button.setText("连接手机语义录制")

    def _receive_phone(self) -> None:
        # 等待更早派发的桌面操作完成，避免其时间戳落后于手机观察。
        if self._action_pending:
            return
        link = self._link
        if link is None:
            return
        try:
            item = link.pages.get_nowait()
        except Empty:
            return
        try:
            if item is None or not self.is_recording:
                raise RuntimeError
            android, page = item
            if link.receiver is None:
                if android in self._seen_sessions:
                    raise ValueError
                link.receiver = SemanticReceiver(self._operation_recorder, android)
            receiver = link.receiver
            events = receiver.accept(page, desktop_session=link.desktop)
            self._seen_sessions.add(android)
            for event in events:
                self._pending_observation_elapsed_ms += event.elapsed_ms
                self._append_event_timeline_row(
                    str(event.params["semantic_action"]), event.source,
                    event.coordinate_precision, event.elapsed_ms, event.replayable,
                    details=event.params,
                )
            self.phone_button.setText(
                f"断开手机共享（收到 {receiver.cursor - receiver.lost}，丢失 {receiver.lost}）"
            )
            link.acks.put_nowait(receiver.cursor)
        except RecordingCapacityError as exc:
            self.stop_recording()
            self.status_changed.emit(f"录制提前停止：{exc}；未写入超限批次，请人工检查。")
        except (RuntimeError, ValueError, TypeError, KeyError):
            self._disconnect_phone()
            self.status_changed.emit("手机共享已断开，请检查设备并用新的手机录制会话配对。")

    def closeEvent(self, event) -> None:
        self._cancel_delay()
        self._disconnect_phone()
        super().closeEvent(event)

    def record_semantic_observation(
        self,
        semantic_action: str,
        metadata: object,
        *,
        device_serial: str,
        screen_width: int,
        screen_height: int,
        orientation: str,
        timestamp_ns: int | None = None,
    ) -> None:
        """接收 Android 无障碍语义观察；只进入时间线，不生成可回放脚本步骤。"""
        if not self.is_recording:
            return
        if not isinstance(metadata, dict):
            self.status_changed.emit("语义事件未记录：事件元数据格式不正确。")
            return
        if self._device is None or device_serial != self._device.serial:
            self.status_changed.emit("语义事件未记录：设备与当前录制设备不一致。")
            return
        try:
            event = self._operation_recorder.record_observation(
                semantic_action,
                metadata,
                device_serial=device_serial,
                screen_width=screen_width,
                screen_height=screen_height,
                orientation=orientation,
                timestamp_ns=timestamp_ns,
            )
        except RecordingCapacityError as exc:
            self.stop_recording()
            self.status_changed.emit(f"录制提前停止：{exc}；仅保留此前已记录事件。")
            return
        except (RuntimeError, ValueError, TypeError) as exc:
            self.status_changed.emit(f"语义事件未记录：{exc}")
            return
        self._pending_observation_elapsed_ms += event.elapsed_ms
        self._append_event_timeline_row(
            semantic_action,
            event.source,
            event.coordinate_precision,
            event.elapsed_ms,
            event.replayable,
            details=event.params,
        )
        self.status_changed.emit(
            f"已接收语义观察：{semantic_action}；来源：{event.source}；"
            f"坐标精度：{event.coordinate_precision}；不可直接回放。"
        )

    def _append_event_timeline_row(
        self,
        action: str,
        source: str,
        precision: str,
        elapsed_ms: int,
        replayable: bool,
        *,
        details: object | None = None,
    ) -> None:
        table = self.event_timeline_table
        row = table.rowCount()
        table.insertRow(row)
        values = (
            str(row + 1),
            action,
            source,
            precision,
            str(elapsed_ms),
            "是" if replayable else "否",
        )
        detail_text = ""
        if hasattr(details, "items"):
            # Keep useful diagnostic facts available on hover without exposing
            # explicitly recorded text input or accessibility text content.
            safe_details = _safe_recording_detail_value(details)
            if safe_details:
                detail_text = "事件详情：" + json.dumps(
                    safe_details, ensure_ascii=False,
                    default=lambda value: dict(value) if hasattr(value, "items") else str(value),
                    sort_keys=True,
                )
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if detail_text:
                item.setToolTip(detail_text)
            table.setItem(row, column, item)
        table.scrollToBottom()

    def stop_recording(self) -> None:
        if not self.has_recording_session or self._recorder is None:
            return
        self._disconnect_phone()
        self._script = self._recorder.stop()
        try:
            self._operation_recorder.stop()
        except RuntimeError as exc:
            self.status_changed.emit(f"停止录制时出现异常：{exc}")
            return
        self._recording_paused = False
        self.script_name_input.setText(self._script.name)
        self.record_status_label.setText("录制状态：已停止")
        self.status_changed.emit(f"录制完成，共 {len(self._script.steps)} 个步骤。")
        self._update_controls()

    def _append_step(self, index: int, step: ScriptStep) -> None:
        marker = (
            "◆ " if index in self._conditional_breakpoints
            else "● " if index in self._breakpoints
            else "○ "
        )
        if index == 0:
            self._flow_ranges.clear()
            self._flow_stack.clear()
        depth = len(self._flow_stack)
        if step.action in ("repeat", "if"):
            self._flow_stack.append((index, None))
        elif step.action == "else" and self._flow_stack:
            depth -= 1
            self._flow_stack[-1] = (self._flow_stack[-1][0], index)
        elif step.action in ("end_repeat", "end_if") and self._flow_stack:
            depth -= 1
            start, branch = self._flow_stack.pop()
            self._flow_ranges[start] = self._flow_ranges[index] = (start, index)
            if branch is not None:
                self._flow_ranges[branch] = (start, index)
        indent = "│  " * min(depth, 12)
        if depth > 12:
            indent += f"第{depth}层 "
        item = QListWidgetItem(f"{marker}{index + 1}. {indent}{step.action}    {step.params}")
        item.setData(Qt.ItemDataRole.UserRole, index)
        self.step_list.addItem(item)
        self.step_list.scrollToBottom()

    def _on_steps_reordered(self, order: list) -> None:
        if self.is_recording or (
            self._run_thread is not None
        ):
            self.status_changed.emit("录制或运行期间不能调整步骤顺序。")
            self._refresh_step_list()
            return
        if (
            len(order) != len(self._steps)
            or set(order) != set(range(len(self._steps)))
            or any(not isinstance(index, int) for index in order)
        ):
            self.status_changed.emit("拖放排序结果无效，已恢复原顺序。")
            self._refresh_step_list()
            return
        reordered = [self._steps[index] for index in order]
        selected = self.step_list.currentRow()
        if not self._commit_step_changes(reordered, selected):
            self._refresh_step_list()

    def copy_step(self) -> None:
        index = self._selected_step_index()
        if index is None:
            self.status_changed.emit("请先选择一个步骤。")
            return
        if self.is_recording or (
            self._run_thread is not None
        ):
            self.status_changed.emit("录制或运行期间不能复制步骤。")
            return
        steps = list(self._steps)
        steps.insert(index + 1, ScriptStep(
            self._steps[index].action, dict(self._steps[index].params)
        ))
        self._commit_step_changes(steps, index + 1)

    def _refresh_step_list(self, selected: int | None = None) -> None:
        self._flow_ranges.clear()
        self._flow_stack.clear()
        self.step_list.clear()
        for index, step in enumerate(self._steps):
            self._append_step(index, step)
        if selected is not None and 0 <= selected < len(self._steps):
            self.step_list.setCurrentRow(selected)
        self._update_controls()

    def _reset_step_history(self) -> None:
        self._undo_steps.clear()
        self._redo_steps.clear()

    def _remember_steps(self, stack: list) -> None:
        payload = self._script.to_json(indent=0).encode("utf-8") if self._script else None
        stack.append((payload, self._selected_step_index()))
        while len(stack) > 20 or sum(len(data or b"") for data, _ in stack) > 4_000_000:
            stack.pop(0)

    def _restore_steps(self, redo: bool) -> None:
        source = self._redo_steps if redo else self._undo_steps
        if not source or self._run_thread is not None or self.has_recording_session:
            return
        payload, selected = source[-1]
        restored = None
        if payload is not None:
            previous = AutomationScript.from_json(payload.decode("utf-8"))
            name = self.script_name_input.text().strip() or previous.name
            restored = AutomationScript(name=name, steps=previous.steps)
        self._remember_steps(self._undo_steps if redo else self._redo_steps)
        source.pop()
        self._script = restored
        self._steps = list(restored.steps) if restored is not None else []
        self._recorder = None
        self._breakpoints.clear()
        self._conditional_breakpoints.clear()
        self.variable_table.setRowCount(0)
        self._refresh_step_list(selected)
        action = "重做" if redo else "撤销"
        self.status_changed.emit(f"已{action}步骤编辑，当前共 {len(self._steps)} 步。")

    def _commit_step_changes(self, steps: list[ScriptStep], selected: int | None) -> bool:
        if self._run_thread is not None or self.has_recording_session:
            return False
        name = self.script_name_input.text().strip() or "未命名脚本"
        try:
            script = AutomationScript(name=name, steps=steps)
        except ValueError as exc:
            self.status_changed.emit(f"步骤修改未保存：{exc}")
            return False
        if self._script is not None and script.to_json() == self._script.to_json():
            self._refresh_step_list(selected)
            return True
        self._remember_steps(self._undo_steps)
        self._redo_steps.clear()
        self._steps = list(steps)
        self._script = script
        self._recorder = None
        had_breakpoints = bool(self._breakpoints or self._conditional_breakpoints)
        self._breakpoints.clear()
        self._conditional_breakpoints.clear()
        self._refresh_step_list(selected)
        suffix = "；脚本结构已变化，旧断点已清除" if had_breakpoints else ""
        self.status_changed.emit(f"脚本已更新，共 {len(self._steps)} 个步骤{suffix}。")
        return True

    def _selected_step_index(self) -> int | None:
        index = self.step_list.currentRow()
        return index if 0 <= index < len(self._steps) else None

    def _step_dialog_scope(self) -> tuple:
        return (
            self._structured_editor_token(), self._selected_step_index(), self._script_directory,
            tuple(id(step) for step in self._steps),
            frozenset(self._breakpoints), deepcopy(self._conditional_breakpoints),
        )

    def _step_dialog_current(self, approved: tuple) -> bool:
        if self._structured_editor_busy() or self._step_dialog_scope() != approved:
            self.status_changed.emit("确认期间脚本、所选步骤或运行状态已变化，请重新操作。")
            return False
        return True

    def _visual_step_params_dialog(
        self, action: str, defaults: dict[str, object]
    ) -> tuple[dict[str, object] | None, bool]:
        dialog = QDialog(self)
        dialog.setWindowTitle("视觉步骤参数")
        dialog.setMinimumWidth(420)
        form = QFormLayout(dialog)
        fields: dict[str, Any] = {}

        def text_field(key: str, label: str, value: str = "") -> QLineEdit:
            widget = QLineEdit(value, dialog)
            widget.setObjectName(key)
            form.addRow(label, widget)
            fields[key] = widget
            return widget

        def int_field(key: str, label: str, value: int, maximum: int = 10000) -> QSpinBox:
            widget = QSpinBox(dialog)
            widget.setObjectName(key)
            widget.setRange(0, maximum)
            widget.setValue(value)
            form.addRow(label, widget)
            fields[key] = widget
            return widget

        def float_field(
            key: str, label: str, value: float, minimum: float, maximum: float
        ) -> QDoubleSpinBox:
            widget = QDoubleSpinBox(dialog)
            widget.setObjectName(key)
            widget.setDecimals(3)
            widget.setRange(minimum, maximum)
            widget.setValue(value)
            form.addRow(label, widget)
            fields[key] = widget
            return widget

        if action in {"tap_image", "wait_image"}:
            template_row = QWidget(dialog)
            template_layout = QHBoxLayout(template_row)
            template_layout.setContentsMargins(0, 0, 0, 0)
            template_input = QLineEdit(str(defaults.get("template", "")), template_row)
            template_input.setObjectName("template")
            browse_button = QPushButton("浏览…", template_row)
            browse_button.setObjectName("browse_template")
            library_button = QPushButton("从抓抓资源库导入", template_row)
            library_button.setObjectName("import_library_template")
            template_layout.addWidget(template_input, 1)
            template_layout.addWidget(browse_button)
            template_layout.addWidget(library_button)
            form.addRow("模板资源路径：", template_row)
            fields["template"] = template_input

            def browse_template() -> None:
                selected, _ = QFileDialog.getOpenFileName(
                    dialog, "选择项目内模板图片", str(self._script_directory),
                    "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp)",
                )
                if not selected:
                    return
                try:
                    root = self._script_directory.resolve(strict=True)
                    candidate = Path(selected).resolve(strict=True)
                    relative = candidate.relative_to(root)
                    relative_name = relative.as_posix()
                    # Reuse the SDK's exact runtime loader so the editor and
                    # runtime enforce the same project-root and file-safety rules.
                    load_relative_template(root, relative_name)
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(
                        dialog, "模板路径无效",
                        f"所选模板必须位于当前脚本项目目录内（项目目录以外的文件不允许使用），"
                        f"并且必须通过 SDK 资源安全校验：{exc}",
                    )
                    return
                template_input.setText(relative_name)

            def import_library_template() -> None:
                approved = self._step_dialog_scope()
                if not self._step_dialog_current(approved):
                    return
                try:
                    app_data = QStandardPaths.writableLocation(
                        QStandardPaths.StandardLocation.AppDataLocation
                    ) or str(Path.home() / ".mobibot")
                    library = TemplateLibrary(Path(app_data) / "templates")
                    assets = library.list()
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(dialog, "读取模板资源库失败", str(exc))
                    return
                if not assets:
                    QMessageBox.information(
                        dialog, "模板资源库为空",
                        "请先在“抓抓工具”中保存模板图片，再从资源库导入。",
                    )
                    return
                labels = {
                    f"{asset.name}（{asset.size_bytes // 1024} KB，{asset.sha256[:8]}）": asset
                    for asset in assets
                }
                selected, accepted = QInputDialog.getItem(
                    dialog, "从抓抓资源库导入模板", "选择模板：",
                    list(labels), 0, False,
                )
                if (not accepted or selected not in labels
                        or not self._step_dialog_current(approved)):
                    return
                asset = labels[selected]
                try:
                    payload = library.read(asset.sha256)
                    root = self._script_directory.resolve(strict=True)
                    if not root.is_dir():
                        raise ValueError("当前脚本项目目录无效")
                    assets_dir = root / "assets"
                    if assets_dir.is_symlink():
                        raise ValueError("项目 assets 目录不能是符号链接")
                    assets_dir.mkdir(exist_ok=True)
                    resolved_assets = assets_dir.resolve(strict=True)
                    resolved_assets.relative_to(root)
                    if not resolved_assets.is_dir():
                        raise ValueError("项目 assets 路径不是目录")
                    extension = Path(asset.file_name).suffix.lower()
                    safe_stem = f"{asset.name[:30]}-{asset.sha256[:8]}"
                    filename = f"{safe_stem}{extension}"
                    target = resolved_assets / filename
                    # Create exclusively: never overwrite a project asset or follow a link.
                    descriptor = os.open(
                        target,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL
                        | getattr(os, "O_NOFOLLOW", 0),
                        0o600,
                    )
                    try:
                        with os.fdopen(descriptor, "wb") as stream:
                            stream.write(payload)
                            stream.flush()
                            os.fsync(stream.fileno())
                    except Exception:
                        target.unlink(missing_ok=True)
                        raise
                    relative_name = target.relative_to(root).as_posix()
                    load_relative_template(root, relative_name)
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(dialog, "导入模板失败", str(exc))
                    return
                template_input.setText(relative_name)

            browse_button.clicked.connect(browse_template)
            library_button.clicked.connect(import_library_template)
            float_field("threshold", "匹配阈值：", float(defaults.get("threshold", 0.9)), 0.0, 1.0)
            text_field(
                "scales", "多尺度（逗号分隔，可选）：",
                ",".join(str(x) for x in defaults.get("scales", [])),
            )
        elif action in {"tap_color", "wait_color"}:
            rgb = defaults.get("rgb", [255, 0, 0])
            if not isinstance(rgb, (list, tuple)) or len(rgb) != 3:
                rgb = [255, 0, 0]
            for key, label, value in zip(("red", "green", "blue"), ("红色 R：", "绿色 G：", "蓝色 B："), rgb):
                int_field(key, label, int(value), 255)
            int_field("tolerance", "颜色容差：", int(defaults.get("tolerance", 10)), 442)
            mode = QComboBox(dialog)
            mode.setObjectName("mode")
            mode.addItem("通道差值", "channel")
            mode.addItem("欧氏距离", "euclidean")
            mode.setCurrentIndex(max(0, mode.findData(defaults.get("mode", "channel"))))
            form.addRow("匹配模式：", mode)
            fields["mode"] = mode
        else:
            text_field("target", "目标文字：", str(defaults.get("target", "")))
            exact = QCheckBox("要求完全匹配", dialog)
            exact.setObjectName("exact")
            exact.setChecked(bool(defaults.get("exact", True)))
            form.addRow("文字匹配：", exact)
            fields["exact"] = exact
            language = QComboBox(dialog)
            language.setObjectName("language")
            for label, code in (("简体中文", "zh"), ("中文（简体）", "zh-CN"), ("Tesseract 简中", "chi_sim"), ("简中+英文", "chi_sim+eng"), ("英文", "eng")):
                language.addItem(label, code)
            language.setCurrentIndex(max(0, language.findData(defaults.get("language", "zh"))))
            form.addRow("OCR 语言：", language)
            fields["language"] = language

        if action in {"wait_image", "wait_color", "wait_text"}:
            float_field("timeout", "最长等待（秒）：", float(defaults.get("timeout", 10)), 0.1, 3600)
            float_field("interval", "轮询间隔（秒）：", float(defaults.get("interval", 0.5)), 0.05, 60)
        text_field("region", "搜索区域 JSON（可选）：", json.dumps(defaults["region"]) if "region" in defaults else "")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None, False

        params: dict[str, object] = {}
        if action in {"tap_image", "wait_image"}:
            params["template"] = fields["template"].text().strip()
            params["threshold"] = fields["threshold"].value()
            scales_raw = fields["scales"].text().strip()
            if scales_raw:
                try:
                    params["scales"] = [float(part.strip()) for part in scales_raw.split(",")]
                except ValueError as exc:
                    raise ValueError("多尺度必须是逗号分隔的数字") from exc
        elif action in {"tap_color", "wait_color"}:
            params["rgb"] = [fields[key].value() for key in ("red", "green", "blue")]
            params["tolerance"] = fields["tolerance"].value()
            params["mode"] = fields["mode"].currentData()
        else:
            params["target"] = fields["target"].text().strip()
            params["exact"] = fields["exact"].isChecked()
            params["language"] = fields["language"].currentData()
        if action in {"wait_image", "wait_color", "wait_text"}:
            params["timeout"] = fields["timeout"].value()
            params["interval"] = fields["interval"].value()
        region_raw = fields["region"].text().strip()
        if region_raw:
            try:
                params["region"] = json.loads(region_raw)
            except json.JSONDecodeError as exc:
                raise ValueError("搜索区域必须是 [x, y, width, height] JSON 数组") from exc
        return params, True

    def add_step(self) -> None:
        if self._structured_editor_busy():
            self.status_changed.emit("录制或运行期间不能编辑步骤。")
            return
        approved = self._step_dialog_scope()
        actions = [
            "tap", "double_tap", "long_press", "swipe", "drag", "text", "press", "wait",
            "tap_image", "wait_image", "tap_color", "wait_color", "tap_text", "wait_text",
            "set_variable",
        ]
        action, accepted = QInputDialog.getItem(
            self, "新增脚本步骤", "选择动作类型：", actions, 0, False
        )
        if not accepted or not self._step_dialog_current(approved):
            return
        examples = {
            "tap": {"x": 100, "y": 200},
            "double_tap": {"x": 100, "y": 200, "interval": 0.1},
            "long_press": {"x": 100, "y": 200, "duration": 1.0},
            "swipe": {"x1": 100, "y1": 200, "x2": 300, "y2": 600, "duration": 0.3},
            "drag": {"x1": 100, "y1": 200, "x2": 300, "y2": 600, "duration": 0.5},
            "text": {"value": "请输入文本"},
            "press": {"keycode": "KEYCODE_BACK"},
            "wait": {"seconds": 1.0},
            "tap_image": {"template": "images/button.png", "threshold": 0.9},
            "wait_image": {"template": "images/button.png", "threshold": 0.9, "timeout": 10},
            "tap_color": {"rgb": [255, 0, 0], "tolerance": 10},
            "wait_color": {"rgb": [255, 0, 0], "tolerance": 10, "timeout": 10},
            "tap_text": {"target": "确认", "exact": True, "language": "zh"},
            "wait_text": {
                "target": "登录成功", "exact": True, "language": "zh",
                "timeout": 10, "interval": 0.5,
            },
            "set_variable": {"name": "username", "value": "小明"},
        }
        try:
            if action in {"tap_image", "wait_image", "tap_color", "wait_color", "tap_text", "wait_text"}:
                params, accepted = self._visual_step_params_dialog(action, examples[action])
                if not accepted or params is None or not self._step_dialog_current(approved):
                    return
            else:
                raw, accepted = QInputDialog.getMultiLineText(
                    self, "编辑步骤参数", "JSON 参数：按键动作会按 Phone.supported_keycodes() 校验当前后端能力；None 表示后端未声明封闭集合。",
                    json.dumps(examples[action], ensure_ascii=False, indent=2),
                )
                if not accepted or not self._step_dialog_current(approved):
                    return
                params = parse_editor_object(raw)
            step = ScriptStep(action, params)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self.status_changed.emit(f"步骤参数无效：{exc}")
            return
        index = self._selected_step_index()
        insert_at = len(self._steps) if index is None else index + 1
        steps = list(self._steps)
        steps.insert(insert_at, step)
        self._commit_step_changes(steps, insert_at)

    def _flow_operation(self, operation: str) -> None:
        if self.has_recording_session or self._run_thread is not None:
            return
        bounds = self._flow_ranges.get(self.step_list.currentRow())
        if bounds is None:
            return
        start, end = bounds
        if operation in ("start", "end"):
            row = start if operation == "start" else end
            self.step_list.setCurrentRow(row)
            self.step_list.scrollToItem(self.step_list.item(row))
            return
        if operation == "copy":
            if len(self._steps) + end - start + 1 > 10000:
                self.status_changed.emit("复制后将超过 10000 步，已取消复制。")
                return
            steps = list(self._steps)
            steps[end + 1:end + 1] = deepcopy(steps[start:end + 1])
            self._commit_step_changes(steps, end + 1)
        elif operation == "delete":
            approved = self._step_dialog_scope()
            answer = QMessageBox.question(
                self, "删除整个流程块",
                f"确认删除第 {start + 1} 至 {end + 1} 步及其中所有嵌套动作？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes or not self._step_dialog_current(approved):
                return
            steps = self._steps[:start] + self._steps[end + 1:]
            self._commit_step_changes(steps, min(start, len(steps) - 1) if steps else None)

    def add_flow_block(self) -> None:
        if self._structured_editor_busy():
            self.status_changed.emit("录制或运行期间不能编辑流程块。")
            return
        approved = self._step_dialog_scope()
        choices = ["重复执行块", "条件分支块"]
        choice, accepted = QInputDialog.getItem(
            self, "新增流程块", "选择流程结构：", choices, 0, False
        )
        if not accepted or not self._step_dialog_current(approved):
            return
        if choice == "重复执行块":
            count, accepted = QInputDialog.getInt(
                self, "重复执行块", "循环次数：", 3, 0, 10000
            )
            if not accepted or not self._step_dialog_current(approved):
                return
            block = [
                ScriptStep("repeat", {"count": count}),
                ScriptStep("end_repeat", {}),
            ]
        else:
            block = [
                ScriptStep("if", {"left": 1, "operator": "eq", "right": 1}),
                ScriptStep("else", {}),
                ScriptStep("end_if", {}),
            ]
        index = self._selected_step_index()
        insert_at = len(self._steps) if index is None else index + 1
        steps = list(self._steps)
        steps[insert_at:insert_at] = block
        if self._commit_step_changes(steps, insert_at):
            self.status_changed.emit("流程块已添加；选择 if 或 repeat 步骤可编辑条件或次数。")

    def edit_step(self) -> None:
        index = self._selected_step_index()
        if index is None:
            self.status_changed.emit("请先选择一个步骤。")
            return
        if self._structured_editor_busy():
            self.status_changed.emit("录制或运行期间不能编辑步骤。")
            return
        approved = self._step_dialog_scope()
        step = self._steps[index]
        try:
            if step.action in {
                "tap_image", "wait_image", "tap_color", "wait_color",
                "tap_text", "wait_text",
            }:
                # Keep editing on the same typed form used by Add Step. This
                # preserves safe project-relative template browsing/import and
                # avoids forcing routine visual edits through raw JSON.
                params, accepted = self._visual_step_params_dialog(
                    step.action, deepcopy(step.params),
                )
                if not accepted or params is None or not self._step_dialog_current(approved):
                    return
            else:
                raw, accepted = QInputDialog.getMultiLineText(
                    self, f"编辑第 {index + 1} 步", "JSON 参数：",
                    json.dumps(step.params, ensure_ascii=False, indent=2),
                )
                if not accepted or not self._step_dialog_current(approved):
                    return
                params = parse_editor_object(raw)
            updated = ScriptStep(step.action, params)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self.status_changed.emit(f"步骤参数无效：{exc}")
            return
        steps = list(self._steps)
        steps[index] = updated
        self._commit_step_changes(steps, index)

    def delete_step(self) -> None:
        index = self._selected_step_index()
        if index is None:
            self.status_changed.emit("请先选择一个步骤。")
            return
        if self.is_recording or self._run_thread is not None:
            self.status_changed.emit("录制或运行期间不能删除步骤。")
            return
        steps = list(self._steps)
        selected = min(index, len(steps) - 2)
        removed = steps[index]
        if removed.action != "wait":
            # 每个动作前的 wait 属于该动作的录制间隔。
            # 删除动作时把它的间隔合并到下一动作前，避免时间线被压缩。
            previous_wait = 0.0
            if index > 0 and steps[index - 1].action == "wait":
                previous_wait = float(steps[index - 1].params.get("seconds", 0))
                del steps[index - 1]
                index -= 1
            del steps[index]
            if previous_wait > 0 and index < len(steps) and steps[index].action == "wait":
                next_wait = float(steps[index].params.get("seconds", 0))
                steps[index] = ScriptStep(
                    "wait", {"seconds": previous_wait + next_wait}
                )
            elif previous_wait > 0 and index < len(steps):
                steps.insert(index, ScriptStep("wait", {"seconds": previous_wait}))
        else:
            del steps[index]
        self._commit_step_changes(steps, min(max(selected, 0), len(steps) - 1))

    def move_step(self, offset: int) -> None:
        index = self._selected_step_index()
        if index is None:
            self.status_changed.emit("请先选择一个步骤。")
            return
        target = index + offset
        if not 0 <= target < len(self._steps):
            return
        if self.is_recording or self._run_thread is not None:
            self.status_changed.emit("录制或运行期间不能调整步骤顺序。")
            return
        steps = list(self._steps)
        steps[index], steps[target] = steps[target], steps[index]
        self._commit_step_changes(steps, target)

    def _can_edit_breakpoints(self) -> bool:
        return self._run_thread is None and not self.has_recording_session

    def _jump_breakpoint(self, direction: int) -> None:
        if not self._can_edit_breakpoints():
            return
        indices = sorted(self._breakpoints.union(self._conditional_breakpoints),
                         reverse=direction < 0)
        if not indices:
            return
        current = self.step_list.currentRow()
        target = next((i for i in indices if (i - current) * direction > 0), indices[0])
        self.step_list.setCurrentRow(target)
        self.step_list.scrollToItem(self.step_list.item(target))
        kind = "条件断点" if target in self._conditional_breakpoints else "普通断点"
        self.status_changed.emit(f"已定位第 {target + 1} 步{kind}。")

    def _remove_breakpoint(self) -> None:
        index = self._selected_step_index()
        if index is None or not self._can_edit_breakpoints():
            return
        if index not in self._breakpoints and index not in self._conditional_breakpoints:
            return
        self._breakpoints.discard(index)
        self._conditional_breakpoints.pop(index, None)
        self._refresh_step_list(index)
        self.status_changed.emit(f"已移除第 {index + 1} 步断点。")

    def _clear_breakpoints(self) -> None:
        if not self._can_edit_breakpoints():
            return
        count = len(self._breakpoints) + len(self._conditional_breakpoints)
        if not count:
            return
        approved = self._step_dialog_scope()
        answer = QMessageBox.question(
            self, "清空断点", f"确认移除全部 {count} 个断点及其条件？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if (answer != QMessageBox.StandardButton.Yes or not self._can_edit_breakpoints()
                or not self._step_dialog_current(approved)):
            return
        self._breakpoints.clear()
        self._conditional_breakpoints.clear()
        self._refresh_step_list(self._selected_step_index())
        self.status_changed.emit(f"已清空 {count} 个断点。")

    def toggle_breakpoint(self) -> None:
        if not self._can_edit_breakpoints():
            return
        index = self._selected_step_index()
        if index is None:
            self.status_changed.emit("请先选择一个步骤，再设置断点。")
            return
        if index in self._breakpoints:
            self._breakpoints.remove(index)
            message = f"已移除第 {index + 1} 步普通断点。"
        elif index in self._conditional_breakpoints:
            self._conditional_breakpoints.pop(index)
            self._breakpoints.add(index)
            message = f"已将第 {index + 1} 步条件断点切换为普通断点。"
        else:
            self._breakpoints.add(index)
            message = f"已在第 {index + 1} 步设置普通断点。"
        self._refresh_step_list(index)
        self.status_changed.emit(message)

    def toggle_conditional_breakpoint(self) -> None:
        if not self._can_edit_breakpoints():
            return
        approved = self._step_dialog_scope()
        index = self._selected_step_index()
        if index is None:
            self.status_changed.emit("请先选择一个步骤，再设置条件断点。")
            return
        current = self._conditional_breakpoints.get(index)
        default = (
            json.dumps(
                {"left": current[0], "operator": current[1], "right": current[2]},
                ensure_ascii=False,
            )
            if current is not None
            else json.dumps(
                {"left": {"$var": "count"}, "operator": "gt", "right": 0},
                ensure_ascii=False,
            )
        )
        payload, accepted = QInputDialog.getText(
            self,
            "设置条件断点",
            "输入 JSON 条件（left/operator/right），支持 {\"$var\":\"变量名\"}：",
            text=default,
        )
        if not accepted or not self._can_edit_breakpoints() or not self._step_dialog_current(approved):
            return
        try:
            expression = parse_editor_object(payload)
            if not isinstance(expression, dict) or set(expression) != {
                "left", "operator", "right"
            }:
                raise ValueError("条件必须且只能包含 left、operator、right")
            if not isinstance(expression["operator"], str):
                raise ValueError("operator 必须是字符串")
            validator = ScriptExecutionControl()
            validator.add_conditional_breakpoint(
                index,
                left=expression["left"],
                operator=expression["operator"],
                right=expression["right"],
            )
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self.status_changed.emit(f"条件断点设置失败：{exc}")
            return
        self._breakpoints.discard(index)
        self._conditional_breakpoints[index] = (
            expression["left"], expression["operator"], expression["right"]
        )
        self._refresh_step_list(index)
        self.status_changed.emit(f"已设置第 {index + 1} 步条件断点。")

    def _on_breakpoint_hit(self, index: int, action: str) -> None:
        self._last_step_index = index
        self.step_list.setCurrentRow(index)
        self.status_changed.emit(f"命中断点：第 {index + 1} 步（{action}），脚本已暂停。")
        self._update_controls()

    def _on_step_result(
        self, index: int, action: str, status: str, duration_ms: float, detail: str
    ) -> None:
        table = self.execution_log_table
        if table.rowCount() >= 500:
            table.removeRow(0)
        row = table.rowCount()
        table.insertRow(row)
        values = (
            str(index + 1), action, status, f"{duration_ms:.2f}", detail
        )
        for column, value in enumerate(values):
            table.setItem(row, column, QTableWidgetItem(value))
        table.scrollToBottom()

    def _on_variables_changed(self, values: dict) -> None:
        self.variable_table.setRowCount(len(values))
        for row, (name, value) in enumerate(sorted(values.items())):
            self.variable_table.setItem(row, 0, QTableWidgetItem(str(name)))
            self.variable_table.setItem(
                row, 1,
                QTableWidgetItem(json.dumps(value, ensure_ascii=False, sort_keys=True)),
            )

    def _clear_saved_script_identity(self) -> None:
        self._saved_script_snapshot = None
        self._saved_script_file = None
        self._saved_script_identity = None

    def _structured_editor_token(self) -> tuple:
        script = self._script
        return (id(script), self.script_name_input.text(), script.to_json() if script else None)

    def _structured_editor_busy(self) -> bool:
        return self.has_recording_session or self._run_thread is not None or self._action_pending

    def save_script(self) -> None:
        if self._structured_editor_busy():
            self.status_changed.emit("请先停止录制、脚本运行或手机操作，再保存脚本。")
            return
        if self._script is None:
            self.status_changed.emit("当前没有可保存的脚本。")
            return
        approved = self._structured_editor_token()
        name = self.script_name_input.text().strip() or self._script.name
        script = AutomationScript(name=name, steps=list(self._script.steps))
        snapshot = script.to_json()
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 Mobibot 脚本", f"{name}.json", "Mobibot 脚本 (*.json)",
            "", QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".json":
            target = target.with_suffix(".json")
        try:
            if self._saved_script_file is not None and target.absolute() == self._saved_script_file.absolute():
                expected = self._saved_script_identity
            else:
                expected = file_identity(target)
                if expected is not None and QMessageBox.question(
                    self, "确认覆盖", f"实际保存文件已存在，是否覆盖此次选择的版本？\n{target}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                ) != QMessageBox.StandardButton.Yes:
                    return
            if self._structured_editor_busy() or self._structured_editor_token() != approved:
                raise OSError("确认期间脚本或运行状态已变化，请重新保存。")
            committed = write_utf8_atomically(target, snapshot, expected_identity=expected)
        except (OSError, UnicodeError, RuntimeError) as exc:
            self.status_changed.emit(f"保存脚本失败：{exc}")
            return
        self._script = script
        self._cancel_delay()
        self._saved_script_snapshot = (script.name, snapshot)
        self._saved_script_file = target
        self._saved_script_identity = committed
        self._script_directory = target.parent
        self.status_changed.emit(f"脚本已保存：{target}")

    def _confirm_discard_structured_changes(self, *, starting_recording: bool = False) -> bool:
        if self._script is None:
            return True
        name = self.script_name_input.text().strip() or self._script.name
        if (name, self._script.to_json()) == self._saved_script_snapshot:
            return True
        dialog = QMessageBox(self)
        dialog.setWindowTitle("脚本有未保存的修改")
        action = "开始新录制" if starting_recording else "载入其他脚本"
        dialog.setText(f"{action}会丢弃当前修改。若要保留，请取消并先保存。")
        discard_label = "丢弃修改并录制" if starting_recording else "丢弃修改并载入"
        discard = dialog.addButton(discard_label, QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        accepted = dialog.clickedButton() is discard
        dialog.deleteLater()
        return accepted

    def load_script(self) -> None:
        if self._structured_editor_busy():
            self.status_changed.emit("请先停止录制、脚本运行或手机操作，再载入脚本。")
            return
        approved = self._structured_editor_token()
        path, _ = QFileDialog.getOpenFileName(
            self, "载入 Mobibot 脚本", "", "Mobibot 脚本 (*.json)"
        )
        if not path:
            return
        source = Path(path)
        try:
            content, selected = read_utf8_snapshot(source)
            script = AutomationScript.from_json(content)
        except (OSError, ValueError, RuntimeError) as exc:
            self.status_changed.emit(f"载入脚本失败：{exc}")
            return
        if self._structured_editor_busy() or self._structured_editor_token() != approved:
            self.status_changed.emit("选择期间脚本或运行状态已变化，请重新载入。")
            return
        if not self._confirm_discard_structured_changes():
            return
        try:
            if (self._structured_editor_busy() or self._structured_editor_token() != approved
                    or file_identity(source) != selected):
                raise OSError("确认期间编辑器或所选文件已变化，请重新载入。")
        except (OSError, RuntimeError) as exc:
            self.status_changed.emit(f"载入脚本失败：{exc}")
            return
        self._cancel_delay()
        self._script = script
        self._interrupted_recording = None
        self._saved_script_snapshot = (script.name, script.to_json())
        self._saved_script_file = source
        self._saved_script_identity = selected
        self._reset_step_history()
        self._steps = list(script.steps)
        self._breakpoints.clear()
        # 断点按步号绑定到旧脚本，载入后不能沿用旧脚本的调试状态。
        self._conditional_breakpoints.clear()
        self.variable_table.setRowCount(0)
        self._recorder = None
        self._disconnect_phone()
        self._operation_recorder.clear()
        self._recording_paused = False
        self.record_status_label.setText("录制状态：已载入脚本（非录制会话）")
        self._script_directory = source.parent
        self.script_name_input.setText(script.name)
        self.step_list.clear()
        for index, step in enumerate(self._steps):
            self._append_step(index, step)
        self.status_changed.emit(f"已载入脚本：{script.name}（{len(script.steps)} 步）")
        self._update_controls()

    def _delay_target(self):
        if (self._device is None or not self._device.is_ready
                or self._script is None or not self._script.steps
                or self._run_thread is not None or self.has_recording_session
                or self._action_pending or self._interrupted_recording is not None):
            return None
        return (self._device.serial, self._device.screen_size, id(self._script),
                self._script_directory, self.script_name_input.text(),
                self._device.discovery_identity)

    def _reset_delay(self) -> None:
        self._scheduled = None
        self._delay_snapshot = None
        self._delay_timer.stop()
        self.delay_button.setText("延时运行")
        self.delay_button.setEnabled(self._delay_target() is not None)
        self.stop_run_button.setEnabled(self._is_running())

    def _cancel_delay(self, *_args, reason: str = "") -> None:
        if self._scheduled is None:
            return
        self._reset_delay()
        self.status_changed.emit(f"延时运行已取消（{reason}）。" if reason else "延时运行已取消。")

    def _delay_content(self) -> str | None:
        try:
            return self._script.to_json() if self._script is not None else None
        except (ValueError, TypeError, RecursionError):
            return None

    def _toggle_delay(self) -> None:
        if self._scheduled is not None:
            self._cancel_delay()
            return
        target = self._delay_target()
        if target is None:
            return
        revision = self._delay_revision
        snapshot = self._delay_content()
        if snapshot is None:
            self.status_changed.emit("无法校验脚本内容，请检查步骤参数。")
            return
        seconds, accepted = QInputDialog.getInt(
            self, "单次延时运行", f"设备 {target[0]}，脚本 {target[4]}，延时秒数：",
            30, 1, 86400,
        )
        if not accepted:
            return
        if (revision != self._delay_revision or target != self._delay_target()
                or snapshot != self._delay_content()):
            self.status_changed.emit("设备或脚本状态发生变化，请重新设置延时。")
            return
        self._delay_snapshot = snapshot
        self.stop_run_button.setEnabled(True)
        self._scheduled = (target, time.monotonic() + seconds)
        self._delay_timer.start()
        self._delay_tick()

    def _delay_tick(self) -> None:
        if self._scheduled is None:
            return
        target, deadline = self._scheduled
        remaining = deadline - time.monotonic()
        if target != self._delay_target() or remaining < -2:
            self._cancel_delay(reason="超过执行时间" if remaining < -2 else "运行条件变化")
            return
        if remaining > 0:
            self.delay_button.setText(f"取消延时（{math.ceil(remaining)} 秒）")
            return
        if QApplication.activeModalWidget() is not None or not self.isVisible():
            self._cancel_delay(reason="面板不可见或有弹窗")
            return
        if self._delay_snapshot is None or self._delay_snapshot != self._delay_content():
            self._cancel_delay(reason="脚本内容变化")
            return
        self._reset_delay()
        self.run_script()

    def hideEvent(self, event) -> None:
        self._cancel_delay()
        super().hideEvent(event)

    def run_script(self) -> None:
        self._cancel_delay()
        if self._device is None or not self._device.is_ready:
            self.status_changed.emit("请先选择已连接并授权的手机。")
            return
        if self.has_recording_session:
            self.status_changed.emit("请先停止录制，再运行脚本。")
            return
        if self._action_pending:
            self.status_changed.emit("请等待当前手动操作结束，再运行脚本。")
            return
        if self._script is None or not self._script.steps:
            self.status_changed.emit("请先录制或载入一个非空脚本。")
            return
        if self._run_thread is not None:
            self.status_changed.emit("脚本已经在运行。")
            return

        if self._interrupted_recording is not None:
            origin = self._interrupted_recording
            device = self._device
            approved = self._structured_editor_token()
            revision = self._delay_revision
            if QMessageBox.question(
                self, "确认中断录制",
                f"原设备 {origin[0]} 的录制已因设备状态变化提前停止，仅保留已确认步骤。\n"
                "请核对当前设备、屏幕尺寸及脚本内容；确认后才会执行当前脚本。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            if (
                self._interrupted_recording != origin or self._structured_editor_busy()
                or self._device != device or self._delay_revision != revision
                or self._structured_editor_token() != approved
            ):
                self.status_changed.emit("复核期间设备或脚本已变化，请重新确认。")
                return
            self._interrupted_recording = None
            self.record_status_label.setText("录制状态：已人工复核中断结果")

        self._cancel_event = threading.Event()
        self._execution_control = ScriptExecutionControl()
        for index in self._breakpoints:
            self._execution_control.add_breakpoint(index)
        for index, (left, operator, right) in self._conditional_breakpoints.items():
            self._execution_control.add_conditional_breakpoint(
                index, left=left, operator=operator, right=right
            )
        self._last_step_index = -1
        self.variable_table.setRowCount(0)
        self.execution_log_table.setRowCount(0)
        binding = (
            {"approved_device": self._device} if self._device.transport_id is not None else {}
        )
        thread = _ScriptRunThread(
            self._device.serial,
            self._script,
            self._script_directory,
            self._cancel_event,
            self._execution_control or ScriptExecutionControl(),
            self,
            **binding,
        )
        self._run_thread = thread
        relay = _ScriptRunRelay(self, thread)
        self._run_relay = relay
        # QObject receiver lives on the GUI thread; AutoConnection queues worker
        # emissions instead of running widget code from an arbitrary lambda.
        thread.started.connect(relay.started)
        thread.step_started.connect(relay.step_started)
        thread.breakpoint_hit.connect(relay.breakpoint_hit)
        thread.variables_changed.connect(relay.variables_changed)
        thread.step_result.connect(relay.step_result)
        thread.completed.connect(relay.completed)
        thread.failed.connect(relay.failed)
        thread.finished.connect(relay.finished)
        thread.finished.connect(thread.deleteLater)
        self.run_pending_changed.emit(True)
        self.status_changed.emit(f"正在运行脚本：{self._script.name}")
        self._update_controls()
        thread.start()

    def pause_script(self) -> None:
        if self._execution_control is None or not self._is_running():
            return
        self._execution_control.pause()
        self.status_changed.emit("已请求暂停：当前设备操作完成后暂停。")
        self._update_controls()

    def resume_script(self) -> None:
        if self._execution_control is None or not self._is_running():
            return
        self._execution_control.resume()
        self.status_changed.emit("脚本继续执行。")
        self._update_controls()

    def step_script(self) -> None:
        if self._execution_control is None or not self._is_running():
            return
        self._execution_control.step()
        self.status_changed.emit("已放行一个步骤。")
        self._update_controls()

    def stop_script(self) -> None:
        self._cancel_delay()
        if self._run_thread is None:
            return
        self._cancel_event.set()
        self.status_changed.emit("已请求停止脚本，将在当前设备操作结束后停止。")
        self.stop_run_button.setEnabled(False)

    def _is_running(self) -> bool:
        return self._run_thread is not None and self._run_thread.isRunning()

    def _on_step_started(self, index: int, action: str) -> None:
        self._last_step_index = index
        self.step_list.setCurrentRow(index)
        self.status_changed.emit(f"正在执行第 {index + 1} 步：{action}")
        self._update_controls()

    def _on_run_completed(self, message: str, success: bool) -> None:
        self.status_changed.emit(message if success else f"脚本未完成：{message}")

    def _on_run_failed(self, traceback_text: str) -> None:
        """将未被步骤日志覆盖的运行异常保存为本地诊断报告。"""
        timestamp = time.time_ns()
        screenshot_path = self._script_directory / f"mobibot-run-error-{timestamp}.png"
        saved_screenshot: Path | None = None
        try:
            # 仅截取 Mobibot 脚本工作区，避免采集桌面其它应用或系统敏感内容。
            screenshot = self.grab()
            if not screenshot.isNull() and screenshot.save(str(screenshot_path), "PNG"):
                saved_screenshot = screenshot_path
        except (OSError, RuntimeError):
            # 截图失败不应覆盖原始异常；完整 traceback 仍必须保存。
            saved_screenshot = None

        report = (
            "Mobibot 脚本运行异常诊断报告\n"
            f"脚本名称：{self._script.name if self._script is not None else '未命名脚本'}\n"
            f"发生时间：{time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"工作区截图：{saved_screenshot if saved_screenshot is not None else '未能生成'}\n"
            "\n"
            "完整 Python traceback：\n"
            f"{traceback_text}"
        )
        target = self._script_directory / f"mobibot-run-error-{timestamp}.txt"
        try:
            write_utf8_atomically(target, report)
        except (OSError, ValueError) as exc:
            self.status_changed.emit(f"脚本运行失败，诊断报告保存失败：{exc}")
            return
        screenshot_note = (
            f"；工作区截图：{saved_screenshot}"
            if saved_screenshot is not None
            else "；工作区截图未能生成"
        )
        self.status_changed.emit(f"脚本运行异常，完整诊断报告已保存：{target}{screenshot_note}")

    def _on_run_finished(self) -> None:
        self._run_thread = None
        self._run_relay = None
        self._execution_control = None
        self._update_controls()
        self.run_pending_changed.emit(False)

    def _update_controls(self) -> None:
        ready = self._device is not None and self._device.is_ready
        # QThread 可能已退出，但此前的状态和 finished 回调尚未送到界面。
        # 收到 finished 前仍由原任务持有运行状态，不能编辑或启动另一脚本。
        running = self._run_thread is not None
        active = self._is_running()
        recording = self.is_recording
        session_active = self.has_recording_session
        editable = not running and not session_active
        has_selection = self._selected_step_index() is not None
        self.undo_steps_button.setEnabled(editable and bool(self._undo_steps))
        self.redo_steps_button.setEnabled(editable and bool(self._redo_steps))
        self.add_step_button.setEnabled(editable)
        self.add_flow_button.setEnabled(editable)
        self.flow_button.setEnabled(editable and self.step_list.currentRow() in self._flow_ranges)
        self.edit_step_button.setEnabled(editable and has_selection)
        self.delete_step_button.setEnabled(editable and has_selection)
        self.copy_step_button.setEnabled(editable and has_selection)
        normal = len(self._breakpoints)
        conditional = len(self._conditional_breakpoints)
        self.breakpoint_summary.setText(f"普通断点 {normal}  ·  条件断点 {conditional}")
        for button in (self.previous_breakpoint_button, self.next_breakpoint_button,
                       self.clear_breakpoints_button):
            button.setEnabled(editable and normal + conditional > 0)
        row = self.step_list.currentRow()
        self.remove_breakpoint_button.setEnabled(
            editable and (row in self._breakpoints or row in self._conditional_breakpoints)
        )
        self.toggle_breakpoint_button.setEnabled(editable and has_selection)
        self.conditional_breakpoint_button.setEnabled(editable and has_selection)
        if has_selection and self.step_list.currentRow() in self._conditional_breakpoints:
            self.conditional_breakpoint_button.setText("编辑条件断点")
        else:
            self.conditional_breakpoint_button.setText("条件断点")
        if has_selection:
            self.toggle_breakpoint_button.setText(
                "移除断点"
                if self.step_list.currentRow() in self._breakpoints
                else "切换为普通断点"
                if self.step_list.currentRow() in self._conditional_breakpoints
                else "设置断点"
            )
        else:
            self.toggle_breakpoint_button.setText("设置断点")
        self.move_step_up_button.setEnabled(editable and has_selection and self.step_list.currentRow() > 0)
        self.move_step_down_button.setEnabled(
            editable and has_selection and self.step_list.currentRow() < len(self._steps) - 1
        )
        self.record_button.setEnabled(
            ready and not running and not session_active and not self._action_pending
        )
        self.phone_button.setEnabled(recording)
        self.pause_record_button.setEnabled(recording and not self._action_pending)
        self.resume_record_button.setEnabled(
            session_active and self._recording_paused and not self._action_pending
        )
        self.stop_record_button.setEnabled(session_active and not self._action_pending)
        self.clear_record_button.setEnabled(
            not running and not self._action_pending
            and (session_active or self._script is not None)
        )
        self.preview_code_button.setEnabled(
            not running and not session_active and self._script is not None
        )
        self.save_button.setEnabled(self._script is not None and not session_active)
        self.load_button.setEnabled(not running and not session_active)
        self.run_button.setEnabled(
            ready and self._script is not None and not session_active and not running
            and not self._action_pending
        )
        if self._scheduled is not None and self._scheduled[0] != self._delay_target():
            self._cancel_delay()
        self.delay_button.setEnabled(self._delay_target() is not None)
        self.stop_run_button.setEnabled(self._scheduled is not None or active)
        paused = (
            active
            and self._execution_control is not None
            and self._execution_control.is_paused
        )
        self.pause_run_button.setEnabled(active and not paused)
        self.resume_run_button.setEnabled(paused)
        self.step_run_button.setEnabled(paused)
