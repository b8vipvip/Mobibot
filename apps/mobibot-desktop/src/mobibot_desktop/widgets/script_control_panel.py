"""桌面端脚本录制、保存、加载与执行控制面板。"""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mobibot import AdbClient, DeviceInfo, Phone
from mobibot.errors import ScriptCancelledError
from mobibot.script import AutomationScript, ScriptRecorder, ScriptRunner, ScriptStep


class _ScriptRunThread(QThread):
    completed = Signal(str, bool)
    step_started = Signal(int, str)

    def __init__(
        self,
        serial: str,
        script: AutomationScript,
        asset_directory: Path,
        cancel_event: threading.Event,
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self._serial = serial
        self._script = script
        self._asset_directory = asset_directory
        self._cancel_event = cancel_event

    def _load_asset(self, name: str) -> bytes:
        relative = Path(name)
        if relative.is_absolute():
            raise ValueError("模板资源必须使用相对路径")
        root = self._asset_directory.resolve()
        path = (root / relative).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError("模板资源不能访问脚本目录以外的文件") from exc
        return path.read_bytes()

    def run(self) -> None:
        try:
            phone = Phone(AdbClient(), self._serial)
            runner = ScriptRunner(phone)
            runner.run(
                self._script,
                asset_loader=self._load_asset,
                should_cancel=self._cancel_event.is_set,
                on_step=lambda index, step: self.step_started.emit(index, step.action),
            )
        except ScriptCancelledError as exc:
            self.completed.emit(str(exc), False)
        except Exception as exc:
            self.completed.emit(str(exc), False)
        else:
            self.completed.emit("脚本执行完成。", True)


class ScriptControlPanel(QGroupBox):
    """把触控面板成功执行的操作录制为脚本，并支持回放。"""

    status_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("脚本录制与运行", parent)
        self._device: DeviceInfo | None = None
        self._recorder: ScriptRecorder | None = None
        self._script: AutomationScript | None = None
        self._steps: list[ScriptStep] = []
        self._script_directory = Path.cwd()
        self._run_thread: _ScriptRunThread | None = None
        self._cancel_event = threading.Event()

        layout = QVBoxLayout(self)
        self.device_label = QLabel("请先选择已连接并授权的手机")
        layout.addWidget(self.device_label)

        form = QFormLayout()
        self.script_name_input = QLineEdit("未命名脚本")
        form.addRow("脚本名称：", self.script_name_input)
        layout.addLayout(form)

        record_row = QHBoxLayout()
        self.record_button = QPushButton("开始录制")
        self.stop_record_button = QPushButton("停止录制")
        self.record_button.clicked.connect(self.start_recording)
        self.stop_record_button.clicked.connect(self.stop_recording)
        record_row.addWidget(self.record_button)
        record_row.addWidget(self.stop_record_button)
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
        self.run_button.clicked.connect(self.run_script)
        self.stop_run_button.clicked.connect(self.stop_script)
        run_row.addWidget(self.run_button)
        run_row.addWidget(self.stop_run_button)
        layout.addLayout(run_row)

        self.step_list = QListWidget()
        layout.addWidget(self.step_list, 1)
        self._update_controls()

    @property
    def current_script(self) -> AutomationScript | None:
        return self._script

    @property
    def is_recording(self) -> bool:
        return self._recorder is not None and self._recorder.is_recording

    def set_device(self, device: DeviceInfo | None) -> None:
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
        if self._run_thread is not None and self._run_thread.isRunning():
            self.status_changed.emit("脚本运行期间不能开始录制。")
            return
        name = self.script_name_input.text().strip() or "未命名脚本"
        self._recorder = ScriptRecorder(name)
        self._recorder.start()
        self._script = None
        self._steps = []
        self.step_list.clear()
        self.status_changed.emit("开始录制：请在投屏画面或手机操作面板中执行操作。")
        self._update_controls()

    def record_action(self, action: str, params: object) -> None:
        if not self.is_recording:
            return
        if not isinstance(params, dict):
            self.status_changed.emit("录制失败：动作参数格式不正确。")
            return
        try:
            self._recorder.record(action, **params)
            step = ScriptStep(action, dict(params))
        except (TypeError, ValueError) as exc:
            self.status_changed.emit(f"录制动作失败：{exc}")
            return
        self._steps.append(step)
        self._append_step(len(self._steps) - 1, step)

    def stop_recording(self) -> None:
        if not self.is_recording or self._recorder is None:
            return
        self._script = self._recorder.stop()
        self.script_name_input.setText(self._script.name)
        self.status_changed.emit(f"录制完成，共 {len(self._script.steps)} 个步骤。")
        self._update_controls()

    def _append_step(self, index: int, step: ScriptStep) -> None:
        self.step_list.addItem(
            f"{index + 1}. {step.action}    {step.params}"
        )
        self.step_list.scrollToBottom()

    def save_script(self) -> None:
        if self.is_recording:
            self.status_changed.emit("请先停止录制，再保存脚本。")
            return
        if self._script is None:
            self.status_changed.emit("当前没有可保存的脚本。")
            return
        name = self.script_name_input.text().strip() or self._script.name
        script = AutomationScript(name=name, steps=list(self._script.steps))
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 Mobibot 脚本", f"{name}.json", "Mobibot 脚本 (*.json)"
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".json":
            target = target.with_suffix(".json")
        try:
            target.write_text(script.to_json(), encoding="utf-8")
        except OSError as exc:
            self.status_changed.emit(f"保存脚本失败：{exc}")
            return
        self._script = script
        self._script_directory = target.parent
        self.status_changed.emit(f"脚本已保存：{target}")

    def load_script(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "载入 Mobibot 脚本", "", "Mobibot 脚本 (*.json)"
        )
        if not path:
            return
        source = Path(path)
        try:
            script = AutomationScript.from_json(source.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.status_changed.emit(f"载入脚本失败：{exc}")
            return
        self._script = script
        self._steps = list(script.steps)
        self._recorder = None
        self._script_directory = source.parent
        self.script_name_input.setText(script.name)
        self.step_list.clear()
        for index, step in enumerate(self._steps):
            self._append_step(index, step)
        self.status_changed.emit(f"已载入脚本：{script.name}（{len(script.steps)} 步）")
        self._update_controls()

    def run_script(self) -> None:
        if self._device is None or not self._device.is_ready:
            self.status_changed.emit("请先选择已连接并授权的手机。")
            return
        if self.is_recording:
            self.status_changed.emit("请先停止录制，再运行脚本。")
            return
        if self._script is None or not self._script.steps:
            self.status_changed.emit("请先录制或载入一个非空脚本。")
            return
        if self._run_thread is not None and self._run_thread.isRunning():
            self.status_changed.emit("脚本已经在运行。")
            return

        self._cancel_event = threading.Event()
        thread = _ScriptRunThread(
            self._device.serial,
            self._script,
            self._script_directory,
            self._cancel_event,
            self,
        )
        self._run_thread = thread
        thread.step_started.connect(self._on_step_started)
        thread.completed.connect(self._on_run_completed)
        thread.finished.connect(self._on_run_finished)
        self.status_changed.emit(f"正在运行脚本：{self._script.name}")
        self._update_controls()
        thread.start()

    def stop_script(self) -> None:
        if self._run_thread is None or not self._run_thread.isRunning():
            return
        self._cancel_event.set()
        self.status_changed.emit("已请求停止脚本，将在当前设备操作结束后停止。")
        self.stop_run_button.setEnabled(False)

    def _on_step_started(self, index: int, action: str) -> None:
        self.step_list.setCurrentRow(index)
        self.status_changed.emit(f"正在执行第 {index + 1} 步：{action}")

    def _on_run_completed(self, message: str, success: bool) -> None:
        self.status_changed.emit(message if success else f"脚本未完成：{message}")

    def _on_run_finished(self) -> None:
        self._run_thread = None
        self._update_controls()

    def _update_controls(self) -> None:
        ready = self._device is not None and self._device.is_ready
        running = self._run_thread is not None and self._run_thread.isRunning()
        recording = self.is_recording
        self.record_button.setEnabled(ready and not running and not recording)
        self.stop_record_button.setEnabled(recording)
        self.save_button.setEnabled(self._script is not None and not recording)
        self.load_button.setEnabled(not running and not recording)
        self.run_button.setEnabled(ready and self._script is not None and not recording and not running)
        self.stop_run_button.setEnabled(running)
