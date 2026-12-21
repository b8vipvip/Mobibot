"""ADB 设备列表面板。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mobibot import AdbClient
from mobibot.errors import AdbNotFoundError, MobibotError


def device_state_label(state: str) -> str:
    """将 ADB 状态转换为面向用户的中文文案。"""
    return {
        "device": "已连接",
        "offline": "离线",
        "unauthorized": "等待手机授权",
        "unknown": "状态未知",
    }.get(state, "状态未知")


class DevicePanel(QWidget):
    status_changed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.adb: AdbClient | None = None
        self.devices: list[object] = []
        self.setMinimumWidth(300)
        layout = QVBoxLayout(self)

        heading = QLabel("设备管理")
        heading.setStyleSheet("font-size: 18px; font-weight: 600;")
        layout.addWidget(heading)

        self.device_table = QTableWidget(0, 3)
        self.device_table.setHorizontalHeaderLabels(["设备", "型号", "状态"])
        self.device_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.device_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.device_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.device_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.device_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.device_table.itemSelectionChanged.connect(self._show_selected_device)
        layout.addWidget(self.device_table, 1)

        self.refresh_button = QPushButton("刷新设备")
        self.refresh_button.clicked.connect(self.refresh_devices)
        layout.addWidget(self.refresh_button)

        details = QGroupBox("设备详情")
        self.details_form = QFormLayout(details)
        self.serial_value = QLabel("—")
        self.android_value = QLabel("—")
        self.resolution_value = QLabel("—")
        self.state_value = QLabel("—")
        self.details_form.addRow("序列号：", self.serial_value)
        self.details_form.addRow("Android：", self.android_value)
        self.details_form.addRow("分辨率：", self.resolution_value)
        self.details_form.addRow("连接状态：", self.state_value)
        layout.addWidget(details)

    def refresh_devices(self) -> None:
        try:
            if self.adb is None:
                self.adb = AdbClient()
            devices = self.adb.list_devices()
        except AdbNotFoundError:
            self.adb = None
            self.device_table.setRowCount(0)
            self.status_changed.emit("未找到 ADB，请安装 Android Platform Tools 并配置 PATH。")
            return
        except MobibotError as exc:
            self.status_changed.emit(f"读取设备失败：{exc}")
            return

        selected_serial = self.serial_value.text()
        self.devices = devices
        self.device_table.setRowCount(len(devices))
        for row, device in enumerate(devices):
            model = device.model or device.product or "未知型号"
            values = (device.serial, model, device_state_label(device.state.value))
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                self.device_table.setItem(row, column, item)
            self.device_table.item(row, 0).setData(256, device.serial)

        self.status_changed.emit(f"已发现 {len(devices)} 台设备")
        for row, device in enumerate(devices):
            if device.serial == selected_serial:
                self.device_table.selectRow(row)
                break
        if not devices:
            self._clear_details()

    def _show_selected_device(self) -> None:
        row = self.device_table.currentRow()
        if row < 0 or row >= len(self.devices):
            return
        device = self.devices[row]
        self.serial_value.setText(device.serial)
        self.state_value.setText(device_state_label(device.state.value))
        self.android_value.setText(device.android_version or "尚未读取")
        size = device.screen_size
        self.resolution_value.setText(
            f"{size.width} × {size.height}" if size else "尚未读取"
        )
        if device.is_ready and self.adb is not None:
            try:
                details = self.adb.get_device_info(device.serial)
            except MobibotError as exc:
                self.status_changed.emit(f"读取设备详情失败：{exc}")
            else:
                self.android_value.setText(details.android_version or "未知")
                size = details.screen_size
                self.resolution_value.setText(
                    f"{size.width} × {size.height}" if size else "未知"
                )

    def _clear_details(self) -> None:
        self.serial_value.setText("—")
        self.android_value.setText("—")
        self.resolution_value.setText("—")
        self.state_value.setText("—")
