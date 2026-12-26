"""桌面主窗口与设备工作区。"""

from __future__ import annotations

import sys
from uuid import uuid4

from PySide6.QtCore import QProcess, Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .scrcpy import ScrcpyConfig, ScrcpyController, ScrcpyError
from .scrcpy.win32_window import Win32WindowHost
from mobibot import DeviceInfo

from .widgets.device_panel import DevicePanel
from .widgets.screen_inspector import ScreenInspectorPanel
from .widgets.script_control_panel import ScriptControlPanel
from .widgets.screen_touch_overlay import ScreenTouchOverlay
from .widgets.touch_controls import TouchControlPanel
from .widgets.python_editor import PythonEditorPanel


class MainWindow(QMainWindow):
    def __init__(self, *, auto_scan_devices: bool = True) -> None:
        super().__init__()
        self.setWindowTitle("Mobibot 手机自动化工作台")
        self.resize(1280, 800)
        self.setMinimumSize(960, 600)

        self.scrcpy = ScrcpyController(parent=self)
        self.scrcpy.started.connect(self._on_scrcpy_started)
        self.scrcpy.failed.connect(self._on_scrcpy_failed)
        self.scrcpy.finished.connect(self._on_scrcpy_finished)
        self.scrcpy.output_received.connect(self._on_scrcpy_output)
        self._scrcpy_window_title = ""
        self._mirroring_serial: str | None = None
        self._mirroring_identity: tuple | None = None
        self._mirroring_selection_revision = 0
        self._closing = False
        self._pending_mirroring_restart = False
        self._pending_rotation_identity: tuple | None = None
        self._pending_device_reconnect_serial: str | None = None
        self._reconnect_start_scheduled = False
        self._window_host: Win32WindowHost | None = None

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.device_panel = DevicePanel()
        splitter.addWidget(self.device_panel)

        workspace = QWidget()
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(16, 16, 16, 16)
        from PySide6.QtWidgets import QLabel

        title = QLabel("手机工作区")
        title.setObjectName("workspaceTitle")
        title.setStyleSheet("font-size: 20px; font-weight: 600;")

        controls = QHBoxLayout()
        self.start_mirroring_button = QPushButton("启动手机投屏")
        self.start_mirroring_button.setEnabled(False)
        self.stop_mirroring_button = QPushButton("停止投屏")
        self.stop_mirroring_button.setEnabled(False)
        self.start_mirroring_button.clicked.connect(self.start_mirroring)
        self.stop_mirroring_button.clicked.connect(self._request_stop_mirroring)
        controls.addWidget(self.start_mirroring_button)
        controls.addWidget(self.stop_mirroring_button)
        controls.addStretch(1)

        self.screen_placeholder = QFrame()
        self.screen_placeholder.setObjectName("screenHost")
        self.screen_placeholder.setMinimumSize(480, 360)
        self.screen_placeholder.setStyleSheet(
            "background: #17191d; border: 1px solid #343941;"
        )
        self.screen_placeholder.setLayout(QVBoxLayout())
        self.touch_controls = TouchControlPanel()
        self.screen_inspector = ScreenInspectorPanel()
        self.script_panel = ScriptControlPanel()
        self.python_editor = PythonEditorPanel()
        self.screen_inspector.code_generated.connect(self._insert_generated_code)
        self.tool_tabs = QTabWidget()
        self.tool_tabs.addTab(self.touch_controls, "手机操作")
        self.tool_tabs.addTab(self.screen_inspector, "抓抓工具")
        self.tool_tabs.addTab(self.script_panel, "脚本录制")
        self.tool_tabs.addTab(self.python_editor, "Python 编辑器")
        self.python_editor.status_changed.connect(self.statusBar().showMessage)
        self.touch_overlay = ScreenTouchOverlay(
            self.screen_placeholder,
            self.touch_controls.tap_at,
            self.touch_controls.long_press_at,
            self.touch_controls.swipe_between,
            lambda message: self.statusBar().showMessage(message, 5000),
        )
        self.touch_overlay.focus_requested.connect(self._focus_scrcpy_window)
        if sys.platform == "win32":
            self._window_host = Win32WindowHost(
                self.screen_placeholder, "", parent=self
            )
            self._window_host.embedded.connect(self._on_scrcpy_embedded)
            self._window_host.viewport_resized.connect(
                self._on_scrcpy_viewport_resized
            )
            self._window_host.failed.connect(self._on_scrcpy_failed)

        workspace_layout.addWidget(title)
        workspace_layout.addLayout(controls)
        workspace_layout.addWidget(self.screen_placeholder, 1)
        self.device_panel.selected_device_changed.connect(self._on_device_selected)
        self.touch_controls.status_changed.connect(self.statusBar().showMessage)
        self.screen_inspector.status_changed.connect(self.statusBar().showMessage)
        self.touch_controls.action_recorded.connect(self.script_panel.record_action)
        self.touch_controls.action_pending_changed.connect(
            self.script_panel.set_action_pending
        )
        self.script_panel.run_pending_changed.connect(
            self.touch_controls.set_script_run_pending
        )
        self.script_panel.run_pending_changed.connect(
            self.touch_overlay.set_script_run_pending
        )
        self.python_editor.can_run = lambda: not (
            self.script_panel.has_pending_run or self.script_panel.has_recording_session
            or self.script_panel._scheduled is not None or self.touch_controls.has_pending_action
            or getattr(self, "_closing", False)
        )
        self.python_editor.running_changed.connect(self.touch_controls.set_script_run_pending)
        self.python_editor.running_changed.connect(self.touch_overlay.set_script_run_pending)
        self.python_editor.running_changed.connect(self.script_panel.setDisabled)
        self.python_editor.running_changed.connect(self.screen_inspector.setDisabled)
        self.script_panel.status_changed.connect(self.statusBar().showMessage)
        self.script_panel.generated_code.connect(self._insert_generated_code)
        workspace_layout.addWidget(self.tool_tabs)
        splitter.addWidget(workspace)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([340, 940])
        self.setCentralWidget(splitter)

        self.statusBar().showMessage("就绪")
        self.device_panel.status_changed.connect(self.statusBar().showMessage)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(2000)
        self.refresh_timer.timeout.connect(self.device_panel.refresh_devices)
        if auto_scan_devices:
            self.refresh_timer.start()
            self.device_panel.refresh_devices()

    def _insert_generated_code(self, source: str) -> None:
        if getattr(self.python_editor, "process", None) is not None:
            self.statusBar().showMessage("请先停止 Python 脚本再插入代码。")
            return
        self.python_editor.insert_code(source)
        self.tool_tabs.setCurrentWidget(self.python_editor)
        self.statusBar().showMessage("抓抓代码已插入 Python 编辑器，可继续编辑和保存。", 5000)

    @staticmethod
    def _connection_identity(device: DeviceInfo | None) -> tuple | None:
        if device is None or not device.is_ready:
            return None
        return getattr(device, "discovery_identity", (getattr(device, "serial", None),))

    def _request_stop_mirroring(self) -> None:
        # QPushButton.clicked carries a bool; never pass it as a timer delay.
        self._pending_mirroring_restart = False
        self._pending_rotation_identity = None
        self._pending_device_reconnect_serial = None
        self._reconnect_start_scheduled = False
        self._mirroring_selection_revision += 1
        self._clear_device_reconnect_target()
        self._mirroring_serial = None
        self._mirroring_identity = None
        self.touch_overlay.hide()
        self.touch_overlay.setEnabled(False)
        if self._window_host is not None:
            self._window_host.detach()
        self.scrcpy.stop()
        self._update_mirroring_controls()

    def start_mirroring(self) -> None:
        self._reconnect_start_scheduled = False
        if getattr(self, "_closing", False) or self.scrcpy.is_running:
            return
        device = self.device_panel.selected_device
        if device is None:
            QMessageBox.warning(self, "无法启动投屏", "请先选择一台已连接并完成授权的手机。")
            return
        try:
            # 每次新建/重建投屏都从锁定状态开始；只有原生窗口嵌入并完成
            # 客户区尺寸同步后，才允许触控覆盖层发送输入。
            self.touch_overlay.set_viewport_ready(False)
            self._scrcpy_window_title = f"Mobibot 投屏 - {device.serial} [{uuid4().hex}]"
            if self._window_host is not None:
                self._window_host.window_title = self._scrcpy_window_title
            self._mirroring_serial = device.serial
            self._mirroring_identity = self._connection_identity(device)
            self.scrcpy.start(
                ScrcpyConfig(
                    serial=device.serial,
                    window_title=self._scrcpy_window_title,
                )
            )
        except (ScrcpyError, ValueError) as exc:
            self._mirroring_serial = None
            self._mirroring_identity = None
            self.statusBar().showMessage(str(exc), 10000)
            QMessageBox.warning(self, "启动投屏失败", str(exc))
            return
        self.start_mirroring_button.setEnabled(False)
        self.statusBar().showMessage(f"正在启动设备 {device.serial} 的 scrcpy 投屏……")

    def _on_scrcpy_started(self) -> None:
        if getattr(self, "_closing", False):
            return
        self.stop_mirroring_button.setEnabled(True)
        if self._window_host is not None:
            process_id = self.scrcpy.process_id
            if process_id is None:
                self._on_scrcpy_failed("无法核实当前 scrcpy 子进程身份，已拒绝嵌入窗口")
                return
            self._window_host.start(process_id)
            self.statusBar().showMessage("scrcpy 已启动，正在嵌入手机工作区……")
        else:
            self.statusBar().showMessage("scrcpy 已启动；当前平台暂不支持窗口内嵌。")

    def _focus_scrcpy_window(self) -> None:
        """鼠标操作覆盖层时，将实体键盘焦点转交给 scrcpy 原生窗口。"""
        host = getattr(self, "_window_host", None)
        if host is None or not host.is_embedded:
            return
        if not host.focus_child():
            self.statusBar().showMessage(
                "无法将键盘焦点传递给投屏窗口；请重新点击手机画面。",
                4000,
            )

    def _on_scrcpy_embedded(self) -> None:
        device = self.device_panel.selected_device
        # FindWindow/窗口托管可能晚于设备切换或进程退出返回；过期窗口不能重新开放触控。
        if (
            not self.scrcpy.is_running
            or self._mirroring_serial is None
            or device is None
            or not device.is_ready
            or device.serial != self._mirroring_serial
            or (
                getattr(self, "_mirroring_identity", None) is not None
                and self._connection_identity(device) != self._mirroring_identity
            )
        ):
            if self._window_host is not None:
                self._window_host.detach()
            self.touch_overlay.hide()
            self.touch_overlay.setEnabled(False)
            return
        self.touch_overlay.setGeometry(self.screen_placeholder.rect())
        self.touch_overlay.raise_()
        self.touch_overlay.show()
        # _resize_child 成功后会在当前 Qt 事件轮次结束时发出 viewport_resized；
        # 不在 embedded 回调里提前开放输入，避免旋转/DPI 重排期间的旧坐标。
        self.touch_overlay.set_viewport_ready(False)
        self.statusBar().showMessage("手机投屏已嵌入，正在校准画面与触控坐标……")


    def _on_scrcpy_viewport_resized(self) -> None:
        """原生 scrcpy 客户区已按当前容器物理像素完成布局后恢复触控。"""
        device = self.device_panel.selected_device
        if (
            getattr(self, "_closing", False)
            or self._window_host is None
            or not self._window_host.is_embedded
            or not self.scrcpy.is_running
            or self._mirroring_serial is None
            or device is None
            or not device.is_ready
            or device.serial != self._mirroring_serial
            or (
                getattr(self, "_mirroring_identity", None) is not None
                and self._connection_identity(device) != self._mirroring_identity
            )
            or device.screen_size is None
        ):
            return
        self.touch_overlay.setGeometry(self.screen_placeholder.rect())
        self.touch_overlay.set_device_size(device.screen_size)
        self.touch_overlay.set_viewport_ready(True)
        self.touch_overlay.raise_()
        self.statusBar().showMessage("投屏画面与触控坐标已重新同步。", 4000)

    def _on_device_selected(self, device: DeviceInfo | None) -> None:
        selected_serial = device.serial if device is not None else None
        # selected_device 对离线/未授权行返回 None；仍需读取行序列号，
        # 才能区分原投屏设备暂时离线与用户主动切换到另一台设备。
        if selected_serial is None:
            panel = getattr(self, "device_panel", None)
            table = getattr(panel, "device_table", None)
            row = table.currentRow() if table is not None else -1
            devices = getattr(panel, "devices", [])
            if 0 <= row < len(devices):
                selected_serial = devices[row].serial

        pending_serial = getattr(self, "_pending_device_reconnect_serial", None)
        if pending_serial is not None and selected_serial is not None and selected_serial != pending_serial:
            self._pending_device_reconnect_serial = None
            self._reconnect_start_scheduled = False
            clear_target = getattr(self.device_panel, "clear_reconnect_target", None)
            if callable(clear_target):
                clear_target()

        previous_device = getattr(self.touch_controls, "_device", None)
        previous_identity = self._connection_identity(previous_device)
        current_identity = self._connection_identity(device)
        if current_identity != previous_identity:
            self._mirroring_selection_revision = (
                getattr(self, "_mirroring_selection_revision", 0) + 1
            )
        if getattr(self, "_pending_mirroring_restart", False) and (
            current_identity != getattr(self, "_pending_rotation_identity", None)
        ):
            self._pending_mirroring_restart = False
            self._pending_rotation_identity = None
        mirror_identity = getattr(self, "_mirroring_identity", None)
        replaced_connection = (
            device is not None and device.is_ready and mirror_identity is not None
            and current_identity != mirror_identity
        )
        rotation_changed = (
            self._mirroring_serial is not None
            and device is not None
            and device.is_ready
            and previous_device is not None
            and previous_identity == current_identity
            and not replaced_connection
            and previous_device.screen_size != device.screen_size
        )
        if rotation_changed and self.scrcpy.is_running:
            # scrcpy 旋转会重建 Android 视频采集会话。先关闭输入并销毁旧窗口，
            # 等旧进程退出后再启动新会话；新窗口嵌入完成前不接受任何触控。
            self._pending_mirroring_restart = True
            self._pending_rotation_identity = current_identity
            previous_serial = self._mirroring_serial
            self._mirroring_serial = None
            self._mirroring_identity = None
            self.touch_overlay.hide()
            self.touch_overlay.setEnabled(False)
            if self._window_host is not None:
                self._window_host.detach()
            self.start_mirroring_button.setEnabled(False)
            self.stop_mirroring_button.setEnabled(False)
            self.scrcpy.stop()
            self.statusBar().showMessage(
                f"检测到设备 {previous_serial} 屏幕方向或分辨率变化，正在重建投屏；重建完成前已暂停触控。"
            )
        if (
            self._mirroring_serial is not None
            and (
                selected_serial != self._mirroring_serial
                or replaced_connection
                or device is None
                or not device.is_ready
            )
        ):
            previous_serial = self._mirroring_serial
            reconnect_same_device = (
                not replaced_connection and selected_serial in (None, previous_serial)
            )
            if reconnect_same_device:
                self._pending_device_reconnect_serial = previous_serial
                self._set_device_reconnect_target(previous_serial)
            else:
                self._pending_device_reconnect_serial = None
                self._reconnect_start_scheduled = False
                self._clear_device_reconnect_target()
            self._mirroring_serial = None
            self._mirroring_identity = None
            self.touch_overlay.hide()
            self.touch_overlay.setEnabled(False)
            if self._window_host is not None:
                self._window_host.detach()
            if self.scrcpy.is_running:
                self.start_mirroring_button.setEnabled(False)
                self.stop_mirroring_button.setEnabled(False)
                self.scrcpy.stop()
                if reconnect_same_device:
                    self.statusBar().showMessage(
                        f"设备 {previous_serial} 已断连，正在等待设备恢复；恢复后将自动重连投屏。"
                    )
                else:
                    self.statusBar().showMessage(
                        f"已切换设备：正在停止 {previous_serial} 的旧投屏。"
                    )
            else:
                self.start_mirroring_button.setEnabled(False if reconnect_same_device else True)
                self.stop_mirroring_button.setEnabled(False)
                if reconnect_same_device:
                    self.statusBar().showMessage(
                        f"设备 {previous_serial} 已断连，等待设备恢复后自动重连投屏。"
                    )
                else:
                    self.statusBar().showMessage(
                        f"已切换设备：{previous_serial} 的旧投屏已停止，请启动新设备投屏。"
                    )
        self.touch_controls.set_device(device)
        self.screen_inspector.set_device(device)
        self.script_panel.set_device(device)
        self.touch_overlay.set_device_size(
            device.screen_size if device is not None and device.is_ready else None
        )
        if getattr(self, "_pending_mirroring_restart", False) or (
            self._mirroring_serial is None and self.scrcpy.is_running
        ):
            self.touch_overlay.setEnabled(False)
        pending_reconnect = getattr(self, "_pending_device_reconnect_serial", None)
        if (
            pending_reconnect is not None
            and device is not None
            and device.is_ready
            and selected_serial == pending_reconnect
            and not self.scrcpy.is_running
        ):
            self._schedule_device_reconnect(pending_reconnect)
        self._update_mirroring_controls()

    def _set_device_reconnect_target(self, serial: str | None) -> None:
        panel = getattr(self, "device_panel", None)
        setter = getattr(panel, "set_reconnect_target", None)
        if callable(setter):
            setter(serial)

    def _clear_device_reconnect_target(self) -> None:
        panel = getattr(self, "device_panel", None)
        clearer = getattr(panel, "clear_reconnect_target", None)
        if callable(clearer):
            clearer()

    def _schedule_device_reconnect(self, serial: str) -> bool:
        """只在原序列号设备重新就绪后启动；延迟回调再次核对设备，防止切换竞态。"""

        if getattr(self, "_closing", False) or self.scrcpy.is_running:
            return False
        device = self.device_panel.selected_device
        if device is None or not device.is_ready or device.serial != serial:
            return False
        self._pending_device_reconnect_serial = None
        self._clear_device_reconnect_target()
        self._reconnect_start_scheduled = True
        self.start_mirroring_button.setEnabled(False)
        self.stop_mirroring_button.setEnabled(False)
        self.statusBar().showMessage(
            f"设备 {serial} 已恢复，正在自动重新启动投屏……"
        )
        identity = self._connection_identity(device)
        revision = getattr(self, "_mirroring_selection_revision", 0)
        QTimer.singleShot(0, lambda: self._start_reconnected_device(serial, identity, revision))
        return True

    def _start_reconnected_device(
        self, serial: str, identity: tuple, revision: int,
    ) -> None:
        self._reconnect_start_scheduled = False
        if getattr(self, "_closing", False):
            return
        device = self.device_panel.selected_device
        if (
            device is None or not device.is_ready or device.serial != serial
            or self._connection_identity(device) != identity
            or getattr(self, "_mirroring_selection_revision", 0) != revision
        ):
            self._update_mirroring_controls()
            return
        self.start_mirroring()

    def _start_rotated_device(self, identity: tuple, revision: int) -> None:
        if (
            getattr(self, "_closing", False) or self.scrcpy.is_running
            or self._connection_identity(self.device_panel.selected_device) != identity
            or getattr(self, "_mirroring_selection_revision", 0) != revision
        ):
            self._update_mirroring_controls()
            return
        self.start_mirroring()

    def _update_mirroring_controls(self) -> None:
        """仅在有已授权在线设备且没有旧投屏进程时允许启动。"""
        device_panel = getattr(self, "device_panel", None)
        selected_device = (
            device_panel.selected_device if device_panel is not None else None
        )
        process_running = self.scrcpy.is_running
        device_ready = (
            selected_device is not None
            and selected_device.is_ready
        )
        reconnect_pending = (
            getattr(self, "_pending_device_reconnect_serial", None) is not None
            or getattr(self, "_reconnect_start_scheduled", False)
        )
        self.start_mirroring_button.setEnabled(
            device_ready and not process_running and not reconnect_pending
        )
        self.stop_mirroring_button.setEnabled(
            process_running and self._mirroring_serial is not None
        )

    def _on_scrcpy_failed(self, message: str) -> None:
        self._mirroring_serial = None
        self._mirroring_identity = None
        self._pending_rotation_identity = None
        # 失败是旋转自动重建流程的终态：清除待重建标记，禁止 finished
        # 回调把一次失败再次当作正常旋转停止并无限自动重试。
        self._pending_mirroring_restart = False
        self._pending_device_reconnect_serial = None
        self._reconnect_start_scheduled = False
        if getattr(self, "device_panel", None) is not None:
            self._clear_device_reconnect_target()
        self.touch_overlay.hide()
        self.touch_overlay.setEnabled(False)
        # 窗口查找/嵌入失败时 scrcpy 子进程可能仍在运行；
        # 必须主动停止，避免按钮恢复后遗留后台投屏进程。
        self.scrcpy.stop()
        if self._window_host is not None:
            self._window_host.detach()
        self._update_mirroring_controls()
        self.statusBar().showMessage(message, 10000)

    def _on_scrcpy_output(self, output: str) -> None:
        line = output.strip().splitlines()
        if line:
            self.statusBar().showMessage(line[-1][:240], 5000)

    def _on_scrcpy_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        if getattr(self, "_closing", False):
            return
        self._mirroring_serial = None
        self._mirroring_identity = None
        self.touch_overlay.hide()
        if self._window_host is not None:
            self._window_host.detach()
        self._update_mirroring_controls()
        if getattr(self, "_pending_mirroring_restart", False):
            identity = getattr(self, "_pending_rotation_identity", None)
            self._pending_mirroring_restart = False
            self._pending_rotation_identity = None
            device = self.device_panel.selected_device
            if identity is not None and identity == self._connection_identity(device):
                revision = getattr(self, "_mirroring_selection_revision", 0)
                self.statusBar().showMessage(
                    "旧投屏已停止，正在以最新屏幕方向重新启动投屏……"
                )
                QTimer.singleShot(0, lambda: self._start_rotated_device(identity, revision))
                return
        pending_reconnect = getattr(self, "_pending_device_reconnect_serial", None)
        if pending_reconnect is not None and self._schedule_device_reconnect(pending_reconnect):
            return
        if status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            self.statusBar().showMessage("scrcpy 已正常退出。")
        else:
            self.statusBar().showMessage(f"scrcpy 已退出，退出码：{exit_code}")

    def closeEvent(self, event: QCloseEvent) -> None:
        if getattr(self.python_editor, "process", None) is not None:
            self.python_editor.stop_python()
            self.statusBar().showMessage("正在停止 Python 脚本，结束后请再次关闭窗口。")
            event.ignore()
            return
        if self.script_panel.has_pending_run:
            # 保留 Qt 对象，直到脚本线程完成且界面处理了结束回调。
            self.script_panel.stop_script()
            self.statusBar().showMessage("正在停止脚本。脚本结束后请再次关闭窗口。", 10000)
            event.ignore()
            return
        if self.touch_controls.has_pending_action:
            # 保留触控线程和录制状态，等当前操作的结果处理完成。
            self.statusBar().showMessage("正在完成手机操作。操作结束后请再次关闭窗口。", 10000)
            event.ignore()
            return
        if self._defer_close_for_background_work(event):
            return
        if not self.python_editor.confirm_replace_document():
            event.ignore()
            return
        # 保存确认对话框会处理定时器事件，期间可能开启了新工作。
        if self._defer_close_for_background_work(event):
            return
        # 关闭确认后，旋转重建或已排队的启动回调不能再创建投屏进程。
        self._closing = True
        self._pending_mirroring_restart = False
        self._pending_device_reconnect_serial = None
        self._reconnect_start_scheduled = False
        self._clear_device_reconnect_target()
        if self.script_panel.has_recording_session:
            self.script_panel.stop_recording()
        self.refresh_timer.stop()
        if self._window_host is not None:
            self._window_host.detach()
        self.scrcpy.stop(0)
        super().closeEvent(event)

    def _defer_close_for_background_work(self, event: QCloseEvent) -> bool:
        if self.device_panel.has_pending_scan:
            message = "正在扫描 Android 设备。扫描结束后请再次关闭窗口。"
        elif self.screen_inspector.has_pending_work:
            message = "正在获取截图或分析图像。任务结束后请再次关闭窗口。"
        else:
            return False
        self.statusBar().showMessage(message, 10000)
        event.ignore()
        return True
