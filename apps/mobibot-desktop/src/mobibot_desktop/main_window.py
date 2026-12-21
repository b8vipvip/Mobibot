"""桌面主窗口与设备工作区。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QLabel,
    QMainWindow,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .widgets.device_panel import DevicePanel


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Mobibot 手机自动化工作台")
        self.resize(1280, 800)
        self.setMinimumSize(960, 600)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.device_panel = DevicePanel()
        splitter.addWidget(self.device_panel)

        workspace = QWidget()
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(16, 16, 16, 16)
        title = QLabel("手机工作区")
        title.setObjectName("workspaceTitle")
        title.setStyleSheet("font-size: 20px; font-weight: 600;")
        self.screen_placeholder = QLabel(
            "尚未接入实时视频流\n\n下一阶段将集成 scrcpy 视频传输、画面缩放和鼠标反向触控。"
        )
        self.screen_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen_placeholder.setMinimumSize(480, 360)
        self.screen_placeholder.setStyleSheet(
            "background: #17191d; color: #c7cbd1; border: 1px solid #343941;"
        )
        workspace_layout.addWidget(title)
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
