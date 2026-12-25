"""通过本机已运行的 ADB 服务连接手机主动授权的语义录制。"""

import json
import math
import os
import re
import socket
from collections.abc import Callable
from threading import Event
from time import monotonic
from typing import Any
from uuid import UUID

from mobibot.adb import AdbClient
from mobibot.models import DeviceInfo
from mobibot.recording import OperationRecorder, RecordingEvent
from mobibot.semantic import SemanticReceiver

_TRANSPORT_TIMEOUT_SECONDS = 3.0


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("语义录制传输超过单次操作时间限制")
    return remaining


def _send(sock: socket.socket, data: bytes, deadline: float) -> None:
    sock.settimeout(_remaining(deadline))
    sock.sendall(data)
    _remaining(deadline)


def _read(sock: socket.socket, size: int, deadline: float) -> bytes:
    data = bytearray()
    while len(data) < size:
        sock.settimeout(_remaining(deadline))
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("手机已停止共享或连接中断")
        data.extend(chunk)
    _remaining(deadline)
    return bytes(data)


def _service(sock: socket.socket, name: str, deadline: float) -> None:
    command = name.encode("ascii")
    _send(sock, f"{len(command):04x}".encode("ascii") + command, deadline)
    if _read(sock, 4, deadline) != b"OKAY":
        raise ConnectionError("ADB 设备未授权、离线或配对已失效")


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("语义事件批次包含重复字段")
        result[name] = value
    return result


def _reject_nonfinite(value: str) -> None:
    raise ValueError("语义事件批次包含非有限数值")


def _finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("语义事件批次包含非有限数值")
    return parsed


def _decode_page(payload: bytes) -> Any:
    try:
        return json.loads(
            payload.decode("utf-8"), object_pairs_hook=_unique_fields,
            parse_constant=_reject_nonfinite, parse_float=_finite_float,
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("语义事件批次格式错误") from None


def _require_local_adb_config() -> None:
    # This socket client intentionally uses the local IPv4 server. The CLI's
    # discovery must refer to that same endpoint, not an environment override.
    spec = os.environ.get("ADB_SERVER_SOCKET")
    if spec is not None:
        valid = spec in {"tcp:5037", "tcp:localhost:5037", "tcp:127.0.0.1:5037"}
    else:
        host = os.environ.get("ANDROID_ADB_SERVER_ADDRESS")
        port = os.environ.get("ANDROID_ADB_SERVER_PORT")
        valid = host in (None, "localhost", "127.0.0.1") and port in (None, "", "5037")
    if not valid:
        raise ValueError("语义共享仅支持本机 ADB 5037 服务，请核对连接配置")


def _approved_transport(device: DeviceInfo, serial: str) -> str:
    if device.serial != serial or not device.is_ready:
        raise ValueError("语义录制设备与已确认连接不一致")
    transport = device.transport_id
    if transport is not None and (
        not isinstance(transport, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", transport)
        or int(transport) > 2**64 - 1
    ):
        raise ValueError("语义录制设备传输身份无效")
    current = next(
        (item for item in AdbClient(timeout=3.0).list_devices() if item.serial == serial),
        None,
    )
    if (
        current is None or not current.is_ready
        or current.discovery_identity != device.discovery_identity
    ):
        raise ConnectionError("语义录制已确认连接失效，请重新选择并在手机明确配对")
    if transport is not None:
        # AOSP adb_client.cpp selects a known transport with this service;
        # refusal is terminal. Never fall back to a replacement by serial.
        return "host:transport-id:" + transport
    return "host:transport:" + serial


class AdbSemanticSession:
    """在录制器所属工作线程串行调用，停止录制前显式关闭。"""

    def __init__(
        self, recorder: OperationRecorder, code: str, *,
        cancel_event: Event | None = None,
        on_connected: Callable[["AdbSemanticSession"], None] | None = None,
        approved_device: DeviceInfo | None = None,
    ) -> None:
        snapshot = recorder.snapshot()
        if (
            snapshot.state != "recording" or not isinstance(code, str)
            or not re.fullmatch("[0-9]{16}", code)
        ):
            raise ValueError("请启动录制并输入手机上的 16 位配对码")
        self._serial = snapshot.device_serial
        if (
            not self._serial or not self._serial.isascii() or len(self._serial) > 1024
            or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in self._serial)
        ):
            raise ValueError("语义录制需要明确的设备序列号")
        self._closed = False
        self._cancel_event = cancel_event
        self._ensure_active()
        _require_local_adb_config()
        selector = (
            _approved_transport(approved_device, self._serial)
            if approved_device is not None else "host:transport:" + self._serial
        )
        self._ensure_active()
        self._desktop = snapshot.session_id
        self._recorder = recorder
        self._sock = socket.create_connection(("127.0.0.1", 5037), timeout=3)
        try:
            deadline = monotonic() + _TRANSPORT_TIMEOUT_SECONDS
            if on_connected is not None:
                on_connected(self)
            self._ensure_active()
            _service(self._sock, selector, deadline)
            self._ensure_active()
            _service(self._sock, "localabstract:mobibot.semantic." + code[:8], deadline)
            self._ensure_active()
            _send(self._sock, int(code[8:]).to_bytes(4, "big"), deadline)
            android = str(UUID(_read(self._sock, 36, deadline).decode("ascii")))
            self._ensure_active()
            self.android_session = android
            self.receiver = SemanticReceiver(recorder, android)
        except Exception:
            self._closed = True
            self._sock.close()
            raise

    def _ensure_active(self) -> None:
        if self._closed or (self._cancel_event is not None and self._cancel_event.is_set()):
            raise RuntimeError("语义录制连接已取消或关闭")

    def abort_transport(self) -> None:
        """线程安全地唤醒在途 socket IO；接收器仍由所属工作线程释放。"""
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def poll(self) -> tuple[RecordingEvent, ...]:
        try:
            if self._recorder.state != "recording" or self._recorder._session_id != self._desktop:
                raise RuntimeError("桌面录制已停止或切换")
            page = self.read_page(self.receiver.cursor)
            return self.receiver.accept(page, desktop_session=self._desktop)
        except Exception:
            self.close()
            raise

    def read_page(self, cursor: int) -> dict[str, Any]:
        """仅执行传输，调用方须在录制器线程通过 SemanticReceiver 验证后提交。"""
        try:
            self._ensure_active()
            if type(cursor) is not int or not 0 <= cursor < 2**63:
                raise ValueError("语义事件游标无效")
            sock = self._sock
            deadline = monotonic() + _TRANSPORT_TIMEOUT_SECONDS
            _send(sock, cursor.to_bytes(8, "big"), deadline)
            size = int.from_bytes(_read(sock, 4, deadline), "big")
            if not 0 < size <= 262144:
                raise ValueError("语义事件帧长度无效")
            page = _decode_page(_read(sock, size, deadline))
            self._ensure_active()
            if not isinstance(page, dict) or not isinstance(page.get("events"), list):
                raise ValueError("语义事件批次格式错误")
            rows = page["events"]
            if len(rows) > 128 or any(
                not isinstance(row, dict) or row.get("device_serial") != "android-local"
                for row in rows
            ):
                raise ValueError("手机事件来源或批次长度不匹配")
            page["events"] = [{**row, "device_serial": self._serial} for row in rows]
            self._ensure_active()
            return page
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if getattr(self, "_closed", False):
            return
        self._closed = True
        try:
            self.receiver.close()
        finally:
            self._sock.close()
