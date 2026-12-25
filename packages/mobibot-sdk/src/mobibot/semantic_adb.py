"""通过本机已运行的 ADB 服务连接手机主动授权的语义录制。"""

import json
import re
import socket
from collections.abc import Callable
from threading import Event
from typing import Any
from uuid import UUID

from mobibot.recording import OperationRecorder, RecordingEvent
from mobibot.semantic import SemanticReceiver


def _read(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("手机已停止共享或连接中断")
        data.extend(chunk)
    return bytes(data)


def _service(sock: socket.socket, name: str) -> None:
    command = name.encode("ascii")
    sock.sendall(f"{len(command):04x}".encode("ascii") + command)
    if _read(sock, 4) != b"OKAY":
        raise ConnectionError("ADB 设备未授权、离线或配对已失效")


class AdbSemanticSession:
    """在录制器所属工作线程串行调用，停止录制前显式关闭。"""

    def __init__(
        self, recorder: OperationRecorder, code: str, *,
        cancel_event: Event | None = None,
        on_connected: Callable[["AdbSemanticSession"], None] | None = None,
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
        self._desktop = snapshot.session_id
        self._recorder = recorder
        self._sock = socket.create_connection(("127.0.0.1", 5037), timeout=3)
        try:
            if on_connected is not None:
                on_connected(self)
            self._ensure_active()
            _service(self._sock, "host:transport:" + self._serial)
            self._ensure_active()
            _service(self._sock, "localabstract:mobibot.semantic." + code[:8])
            self._ensure_active()
            self._sock.sendall(int(code[8:]).to_bytes(4, "big"))
            android = str(UUID(_read(self._sock, 36).decode("ascii")))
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
            sock.sendall(cursor.to_bytes(8, "big"))
            size = int.from_bytes(_read(sock, 4), "big")
            if not 0 < size <= 262144:
                raise ValueError("语义事件帧长度无效")
            page = json.loads(_read(sock, size).decode("utf-8"))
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
