"""ADB 设备列表面板；设备扫描在工作线程执行，避免阻塞桌面事件循环。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal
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

from mobibot import AdbClient, DeviceInfo
from mobibot.errors import MobibotError


def device_state_label(state: str) -> str:
    """将 ADB 状态转换为面向用户的中文文案。"""
    return {
        "device": "已连接",
        "offline": "离线",
        "unauthorized": "等待手机授权",
        "unknown": "状态未知",
    }.get(state, "状态未知")


def scan_device_snapshot(adb: AdbClient) -> list[DeviceInfo]:
    """Use the final discovery result as the authority for operation readiness."""
    initial = adb.list_devices()
    details: dict[str, DeviceInfo] = {}
    attempted = False
    for device in initial:
        if not device.is_ready:
            continue
        attempted = True
        try:
            detail = adb.get_device_info(device.serial)
        except MobibotError:
            # Detail calls can fail during disconnect or authorization changes.
            # Never reuse the earlier ready record as final authorization.
            continue
        if detail.is_ready and detail.discovery_identity == device.discovery_identity:
            details[device.serial] = detail
    if not attempted:
        return initial
    latest = adb.list_devices()
    result: list[DeviceInfo] = []
    for device in latest:
        detail = details.get(device.serial)
        if (
            device.is_ready and detail is not None
            and device.discovery_identity == detail.discovery_identity
        ):
            result.append(detail)
        else:
            result.append(device)
    return result


class DeviceScanThread(QThread):
    """扫描设备并读取详情，不在 GUI 主线程执行 ADB 阻塞调用。"""

    completed = Signal(object, str)

    def run(self) -> None:
        try:
            adb = AdbClient()
            self.completed.emit(scan_device_snapshot(adb), "")
        except MobibotError as exc:
            self.completed.emit([], str(exc))
        except Exception as exc:
            # Unexpected failures must still complete the scan so the UI can
            # release its worker thread and allow a subsequent retry. Avoid
            # exposing arbitrary exception payloads in the device panel.
            self.completed.emit([], f"设备扫描发生意外错误（{type(exc).__name__}）")


class DevicePanel(QWidget):
    status_changed = Signal(str)
    selected_device_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.devices: list[DeviceInfo] = []
        self._scan_thread: DeviceScanThread | None = None
        self._last_emitted_device: DeviceInfo | None = None
        self._has_emitted_device_selection = False
        self._has_selected_device = False
        # 仅在投屏中断后由主窗口设置；普通设备消失仍要求用户明确选择。
        self._reconnect_target_serial: str | None = None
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
        self.device_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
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

    @property
    def selected_device(self) -> DeviceInfo | None:
        """返回当前选中设备；仅允许对已授权在线设备启动投屏。"""
        row = self._selected_row()
        if row is None:
            return None
        device = self.devices[row]
        return device if device.is_ready else None

    def _selected_row(self) -> int | None:
        # Qt's current index may remain after a row is explicitly deselected.
        # Only an actual unique selected row may authorize the current target.
        rows = self.device_table.selectionModel().selectedRows(0)
        if len(rows) != 1:
            return None
        row = rows[0].row()
        return row if 0 <= row < len(self.devices) else None

    @property
    def has_pending_scan(self) -> bool:
        """扫描结束回调处理前，面板仍持有线程。"""
        return self._scan_thread is not None

    def set_reconnect_target(self, serial: str | None) -> None:
        """仅为正在投屏的设备保留自动重连目标。"""
        if serial is not None and (not isinstance(serial, str) or not serial.strip()):
            raise ValueError("自动重连设备序列号不能为空")
        self._reconnect_target_serial = serial

    def clear_reconnect_target(self) -> None:
        self._reconnect_target_serial = None

    def refresh_devices(self) -> None:
        # 扫描线程退出后，旧结果/结束信号仍可能在界面队列中.
        if self._scan_thread is not None:
            return
        thread = DeviceScanThread(self)
        self._scan_thread = thread
        thread.completed.connect(
            lambda payload, error, source=thread: self._apply_scan_result_from(
                source, payload, error
            )
        )
        thread.finished.connect(lambda source=thread: self._scan_finished_from(source))
        # 每两秒轮询一次，结束后释放父面板持有的 Qt 线程对象。
        thread.finished.connect(thread.deleteLater)
        self.refresh_button.setEnabled(False)
        self.status_changed.emit("正在扫描 Android 设备……")
        thread.start()

    def _scan_finished(self) -> None:
        # The legacy direct callback is also used by window-close guards.
        # Production signals use the identity-checked wrapper below.
        self._scan_thread = None
        self.refresh_button.setEnabled(True)

    def _scan_finished_from(self, source: DeviceScanThread) -> None:
        # An older queued finish must never unlock a newer scan.
        if self._scan_thread is not source:
            return
        self._scan_thread = None
        self.refresh_button.setEnabled(True)

    def _apply_scan_result_from(
        self, source: DeviceScanThread, payload: object, error: str
    ) -> None:
        # Ignore stale results, including stale error callbacks.
        if self._scan_thread is not source:
            return
        self._apply_scan_result(payload, error)

    def _apply_scan_result(self, payload: object, error: str) -> None:
        if error:
            previous_block = self.device_table.blockSignals(True)
            try:
                self.device_table.setRowCount(0)
                self.devices = []
            finally:
                self.device_table.blockSignals(previous_block)
            self._clear_details()
            if "adb" in error.lower():
                self.status_changed.emit(
                    "无法启动 ADB，请安装 Android Platform Tools 并配置 PATH。"
                )
            else:
                self.status_changed.emit(f"读取设备失败：{error}")
            return

        devices = payload if isinstance(payload, list) else []
        previous_row = self._selected_row()
        previous_serial = (
            self.devices[previous_row].serial
            if previous_row is not None
            else self._reconnect_target_serial
        )
        selected_row = next(
            (index for index, device in enumerate(devices) if device.serial == previous_serial),
            None,
        )
        # 仅首次发现设备时自动选中；原设备消失后必须由用户重新选择。
        if selected_row is None and devices and not self._has_selected_device:
            selected_row = 0
        # 更新行数、内容和最终选中行是同一次刷新，不能向工作区发布中间行。
        previous_block = self.device_table.blockSignals(True)
        try:
            self.devices = devices
            self.device_table.setRowCount(len(devices))
            for row, device in enumerate(devices):
                model = device.model or device.product or "未知型号"
                values = (device.serial, model, device_state_label(device.state.value))
                for column, value in enumerate(values):
                    self.device_table.setItem(row, column, QTableWidgetItem(value))

            if selected_row is not None:
                self.device_table.selectRow(selected_row)
            else:
                self.device_table.selectionModel().clear()
        finally:
            self.device_table.blockSignals(previous_block)

        status = f"已发现 {len(devices)} 台设备"
        if devices and selected_row is None:
            status += "，请重新选择要操作的设备"
        self.status_changed.emit(status)
        if selected_row is not None:
            # 即使选中行未变化，也要检查最终设备的最新信息。
            self._show_selected_device()
        else:
            self._clear_details()

    def _show_selected_device(self) -> None:
        row = self._selected_row()
        if row is None:
            # User deselection revokes old target; automatic refresh blocks
            # intermediate signals and keeps an explicit reconnect target.
            self._reconnect_target_serial = None
            self._clear_details()
            return
        device = self.devices[row]
        self._has_selected_device = True
        if (
            self._reconnect_target_serial is not None
            and device.serial != self._reconnect_target_serial
        ):
            # 用户主动选择其它设备时，取消旧设备自动重连目标。
            self._reconnect_target_serial = None
        self._emit_selection_if_changed(device if device.is_ready else None)
        self.serial_value.setText(device.serial)
        self.state_value.setText(device_state_label(device.state.value))
        self.android_value.setText(device.android_version or "未知")
        size = device.screen_size
        self.resolution_value.setText(
            f"{size.width} × {size.height}" if size else "未知"
        )

    def _emit_selection_if_changed(self, device: DeviceInfo | None) -> None:
        # 设备扫描每 2 秒刷新一次；同一设备上下文不变时不重复通知工作区，
        # 否则触控覆盖层会不断取消正在进行的长按/滑动手势。
        if (
            self._has_emitted_device_selection
            and device == self._last_emitted_device
        ):
            return
        self._has_emitted_device_selection = True
        self._last_emitted_device = device
        self.selected_device_changed.emit(device)

    def _clear_details(self) -> None:
        self._emit_selection_if_changed(None)
        self.serial_value.setText("—")
        self.android_value.setText("—")
        self.resolution_value.setText("—")
        self.state_value.setText("—")
