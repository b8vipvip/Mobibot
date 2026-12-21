"""桌面主窗口与设备工作区。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QProcess
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .scrcpy import ScrcpyConfig, ScrcpyController, ScrcpyError
from .widgets.device_panel import DevicePanel


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Mobibot 手机自动化工作台")
        self.resize(1280, 800)
        self.setMinimumSize(960, 600)

        self.scrcpy = ScrcpyController(parent=self)
        self.scrcpy.started.connect(self._on_scrcpy_started)
        self.scrcpy.failed.connect(self._on_scrcpy_failed)
        self.scrcpy.finished.connect(self._on_scrcpy_finished)
        self.scrcpy.output_received.connect(self._on_scrcpy_output)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.device_panel = DevicePanel()
        splitter.addWidget(self.device_panel)

        workspace = QWidget()
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(16, 16, 16, 16)
        title = QLabel("手机工作区")
        title.setObjectName("workspaceTitle")
        title.setStyleSheet("font-size: 20px; font-weight: 600;")

        controls = QHBoxLayout()
        self.start_mirroring_button = QPushButton("启动手机投屏")
        self.stop_mirroring_button = QPushButton("停止投屏")
        self.stop_mirroring_button.setEnabled(False)
        self.start_mirroring_button.clicked.connect(self.start_mirroring)
        self.stop_mirroring_button.clicked.connect(self.scrcpy.stop)
        controls.addWidget(self.start_mirroring_button)
        controls.addWidget(self.stop_mirroring_button)
        controls.addStretch(1)

        self.screen_placeholder = QLabel(
            "投屏将由官方 scrcpy 客户端启动独立窗口。\n"
            "当前阶段已接入进程管理；Qt 内嵌画面、触控映射仍在开发。"
        )
        self.screen_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen_placeholder.setMinimumSize(480, 360)
        self.screen_placeholder.setStyleSheet(
            "background: #17191d; color: #c7cbd1; border: 1px solid #343941;"
        )
        workspace_layout.addWidget(title)
        workspace_layout.addLayout(controls)
        workspace_layout.addWidget(self.screen_placeholder, 1)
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
        self.refresh_timer.start()
        self.device_panel.refresh_devices()

    def start_mirroring(self) -> None:
        device = self.device_panel.selected_device
        if device is None:
            QMessageBox.warning(self, "无法启动投屏", "请先选择一台已连接并完成授权的手机。")
            return
        try:
            self.scrcpy.start(ScrcpyConfig(serial=device.serial))
        except (ScrcpyError, ValueError) as exc:
            self.statusBar().showMessage(str(exc), 10000)
            QMessageBox.warning(self, "启动投屏失败", str(exc))
            return
        self.start_mirroring_button.setEnabled(False)
        self.statusBar().showMessage(f"正在启动设备 {device.serial} 的 scrcpy 投屏……")

    def _on_scrcpy_started(self) -> None:
        self.stop_mirroring_button.setEnabled(True)
        self.statusBar().showMessage("scrcpy 已启动；画面显示在独立窗口中。")

    def _on_scrcpy_failed(self, message: str) -> None:
        self.start_mirroring_button.setEnabled(True)
        self.stop_mirroring_button.setEnabled(False)
        self.statusBar().showMessage(message, 10000)

    def _on_scrcpy_output(self, output: str) -> None:
        line = output.strip().splitlines()
        if line:
            self.statusBar().showMessage(line[-1][:240], 5000)

    def _on_scrcpy_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        self.start_mirroring_button.setEnabled(True)
        self.stop_mirroring_button.setEnabled(False)
        if status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            self.statusBar().showMessage("scrcpy 已正常退出。")
        else:
            self.statusBar().showMessage(f"scrcpy 已退出，退出码：{exit_code}")

    def closeEvent(self, event: QCloseEvent) -> None:
        self.refresh_timer.stop()
        self.scrcpy.stop(0)
        super().closeEvent(event)
