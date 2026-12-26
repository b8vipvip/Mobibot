"""Chaquopy runtime entry points for the Android prototype."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import sys
import threading
import time
import weakref
from typing import Any

import mobibot
from mobibot.android_backend import _android_bridge_bytes
from mobibot.android_template_format import validate_android_template
from mobibot.errors import ScriptCancelledError
from mobibot.script import _MAX_SCRIPT_STEPS
from mobibot.vision import _validate_image_dimensions


def runtime_info() -> str:
    """Return a JSON-serializable description of the embedded Python runtime."""
    return json.dumps(
        {
            "runtime": "chaquopy",
            "python_version": sys.version.split()[0],
            "platform": sys.platform,
            "mobibot_sdk_import": "ok",
        },
        ensure_ascii=False,
    )


_PHONE_CACHE: weakref.WeakValueDictionary[tuple[str, int], mobibot.Phone] = (
    weakref.WeakValueDictionary()
)
_RECORDING_PHONES: dict[tuple[str, int], mobibot.Phone] = {}
_RETIRED_RECORDING_PHONES: dict[str, mobibot.Phone] = {}
_RETIRED_RECORDING_CLAIMS: dict[str, str] = {}
_MAX_PINNED_RECORDING_HOSTS = 32
_PHONE_LOCK = threading.RLock()
_SCRIPT_EXECUTION_CONTROL: mobibot.ScriptExecutionControl | None = None
_SCRIPT_EXECUTION_OWNER: str | None = None
_SCRIPT_EXECUTION_HOST: str | None = None
_SCRIPT_EXECUTION_STEP_COUNT: int | None = None
_SCRIPT_CONTROL_LOCK = threading.RLock()
_UNSCOPED_CONTROL = object()
_PENDING_SCRIPT_BREAKPOINTS: dict[str | None, set[int]] = {}
_MAX_PENDING_CONTROL_HOSTS = 64


class _EntryPhone(mobibot.Phone):
    """Keep explicit recording ownership across otherwise stateless host calls."""

    def _entry_cache_key(self) -> tuple[str, int]:
        if not isinstance(self.backend, mobibot.AndroidRuntimeBackend):
            raise RuntimeError("当前设备后端不支持原生录制")
        return (self.serial, id(self.backend.bridge))

    def start_recording(self) -> str:
        with _PHONE_LOCK:
            key = self._entry_cache_key()
            if key not in _RECORDING_PHONES and len(_RECORDING_PHONES) >= _MAX_PINNED_RECORDING_HOSTS:
                raise RuntimeError("待确认录制数量已达上限，请先人工复核旧录制")
            session = super().start_recording()
            _RECORDING_PHONES[key] = self
            return session

    def stop_recording_json(self, name: str = "录制脚本") -> str:
        with _PHONE_LOCK:
            result = super().stop_recording_json(name)
            self._release_recording_pin()
            return result

    def _release_recording_pin(self) -> None:
        key = self._entry_cache_key()
        if _RECORDING_PHONES.get(key) is self:
            del _RECORDING_PHONES[key]
        for session, retired in tuple(_RETIRED_RECORDING_PHONES.items()):
            if retired is self:
                del _RETIRED_RECORDING_PHONES[session]
                _RETIRED_RECORDING_CLAIMS.pop(session, None)


def create_phone(bridge: Any, serial: str = "android-local") -> mobibot.Phone:
    """Share live Phones by exact bridge identity, without retaining idle hosts forever."""
    cache_key = (serial, id(bridge))
    with _PHONE_LOCK:
        cached = _PHONE_CACHE.get(cache_key)
        if (
            cached is not None
            and isinstance(cached.backend, mobibot.AndroidRuntimeBackend)
            and cached.backend.bridge is bridge
        ):
            return cached
        backend = mobibot.AndroidRuntimeBackend(bridge, serial=serial)
        phone = _EntryPhone.from_backend(backend)
        _PHONE_CACHE[cache_key] = phone
        return phone


def recording_status(bridge: Any, serial: str = "android-local") -> str:
    """Report only this host's pinned recording state, without reading content or a device."""
    with _PHONE_LOCK:
        phone = _RECORDING_PHONES.get((serial, id(bridge)))
        state = "idle"
        if phone is not None:
            backend = phone.backend
            if not isinstance(backend, mobibot.AndroidRuntimeBackend) or backend.bridge is not bridge:
                raise RuntimeError("录制宿主身份不匹配")
            state = backend.recorder.state
            if state == "stopped":
                state = "review"
            if state not in {"recording", "paused", "review"}:
                raise RuntimeError("当前录制状态未知")
        return json.dumps({"status": state}, ensure_ascii=False)


def finalize_recording_host(
    bridge: Any, serial: str = "android-local", review_host_id: str | None = None,
) -> str:
    """Freeze the retiring host and release only its review claims after work drains."""
    _validate_control_host(review_host_id)
    with _PHONE_LOCK:
        if review_host_id is not None:
            for session, owner in tuple(_RETIRED_RECORDING_CLAIMS.items()):
                if owner == review_host_id:
                    del _RETIRED_RECORDING_CLAIMS[session]
        phone = _RECORDING_PHONES.get((serial, id(bridge)))
        if phone is None:
            return json.dumps({"status": "idle"}, ensure_ascii=False)
        backend = phone.backend
        if not isinstance(backend, mobibot.AndroidRuntimeBackend) or backend.bridge is not bridge:
            raise RuntimeError("录制宿主身份不匹配")
        backend.finalize_recording_host()
        if backend.recorder.state == "stopped":
            session = backend.recorder.session_id
            if session is None or (
                session in _RETIRED_RECORDING_PHONES and _RETIRED_RECORDING_PHONES[session] is not phone
            ):
                raise RuntimeError("中断录制身份无效")
            _RETIRED_RECORDING_PHONES[session] = phone
        return recording_status(bridge, serial)


def _require_review_host(host_id: str) -> None:
    _validate_control_host(host_id)
    if host_id is None:
        raise ValueError("复核宿主 ID 无效")


def list_retired_recording_sessions(host_id: str) -> str:
    """List opaque identities only, never automatically expose recorded text."""
    _require_review_host(host_id)
    with _PHONE_LOCK:
        sessions = [
            session for session in _RETIRED_RECORDING_PHONES
            if _RETIRED_RECORDING_CLAIMS.get(session) in (None, host_id)
        ]
    return json.dumps({"sessions": sessions}, ensure_ascii=False)


def _validate_retired_session_id(session_id: str) -> None:
    if type(session_id) is not str or not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", session_id,
    ):
        raise ValueError("中断录制身份格式无效")


def inspect_retired_recording_report(session_id: str, host_id: str) -> str:
    """Open one explicitly selected frozen session, claiming review for this host."""
    _require_review_host(host_id)
    _validate_retired_session_id(session_id)
    with _PHONE_LOCK:
        phone = _RETIRED_RECORDING_PHONES.get(session_id)
        if phone is None or _RETIRED_RECORDING_CLAIMS.get(session_id) not in (None, host_id):
            raise RuntimeError("中断录制不存在或正在其他窗口复核")
        backend = phone.backend
        if not isinstance(backend, mobibot.AndroidRuntimeBackend) or backend.recorder.state != "stopped":
            raise RuntimeError("中断录制尚未安全停止")
        report = backend.stop_recording_report("中断录制")
        if report.session_id != session_id:
            raise RuntimeError("中断录制身份已变化")
        _RETIRED_RECORDING_CLAIMS[session_id] = host_id
        return json.dumps({
            "session_id": report.session_id,
            "name": report.name,
            "script_json": report.script_json,
            "stop_reason": report.stop_reason,
        }, ensure_ascii=False)


def acknowledge_retired_recording_report(session_id: str, host_id: str) -> str:
    """Release the selected frozen report only after its claimant explicitly confirms."""
    _require_review_host(host_id)
    _validate_retired_session_id(session_id)
    with _PHONE_LOCK:
        phone = _RETIRED_RECORDING_PHONES.get(session_id)
        if (
            not isinstance(phone, _EntryPhone)
            or _RETIRED_RECORDING_CLAIMS.get(session_id) != host_id
        ):
            raise RuntimeError("中断录制复核身份已变化")
        backend = phone.backend
        if not isinstance(backend, mobibot.AndroidRuntimeBackend):
            raise RuntimeError("中断录制后端无效")
        backend.acknowledge_recording_report(session_id)
        phone._release_recording_pin()
    return json.dumps({"status": "acknowledged"}, ensure_ascii=False)


def start_recording(bridge: Any, serial: str = "android-local") -> str:
    """Start recording native Phone actions for the current Android session."""
    return create_phone(bridge, serial).start_recording()


def pause_recording(bridge: Any, serial: str = "android-local") -> str:
    with _PHONE_LOCK:
        create_phone(bridge, serial).pause_recording()
    return json.dumps({"status": "paused"}, ensure_ascii=False)


def resume_recording(bridge: Any, serial: str = "android-local") -> str:
    with _PHONE_LOCK:
        create_phone(bridge, serial).resume_recording()
    return json.dumps({"status": "recording"}, ensure_ascii=False)


def stop_recording(bridge: Any, name: str = "录制脚本", serial: str = "android-local") -> str:
    """Stop recording and return the generated editable JSON script."""
    return create_phone(bridge, serial).stop_recording_json(name)


def stop_recording_report(
    bridge: Any, name: str = "录制脚本", serial: str = "android-local",
) -> str:
    """Return the frozen review envelope, keeping it pending until explicitly acknowledged."""
    with _PHONE_LOCK:
        phone = create_phone(bridge, serial)
        backend = phone.backend
        if not isinstance(backend, mobibot.AndroidRuntimeBackend):
            raise RuntimeError("当前录制后端不支持结果复核")
        report = backend.stop_recording_report(name)
    return json.dumps({
        "session_id": report.session_id,
        "name": report.name,
        "script_json": report.script_json,
        "stop_reason": report.stop_reason,
    }, ensure_ascii=False)


def acknowledge_recording_report(
    bridge: Any, session_id: str, serial: str = "android-local",
) -> str:
    with _PHONE_LOCK:
        phone = create_phone(bridge, serial)
        backend = phone.backend
        if (
            not isinstance(backend, mobibot.AndroidRuntimeBackend)
            or not isinstance(phone, _EntryPhone)
        ):
            raise RuntimeError("当前录制后端不支持结果复核")
        backend.acknowledge_recording_report(session_id)
        phone._release_recording_pin()
    return json.dumps({"status": "acknowledged"}, ensure_ascii=False)


def inspect_android_device(bridge: Any, serial: str = "android-local") -> str:
    """Exercise the real Kotlin bridge through the public Phone API.

    This is deliberately read-only: it checks permission, screen dimensions and
    app package lookup without injecting taps or launching/stopping other apps.
    """
    phone = create_phone(bridge, serial=serial)
    size = phone.screen_size()
    return json.dumps(
        {
            "status": "connected",
            "serial": phone.serial,
            "screen": {"width": size.width, "height": size.height},
            "portrait": size.is_portrait,
            "landscape": size.is_landscape,
        },
        ensure_ascii=False,
    )


def capture_screen(bridge: Any, serial: str = "android-local") -> str:
    """Capture one user-authorized screen frame through the public Phone API."""
    phone = create_phone(bridge, serial=serial)
    png = phone.screenshot()
    width, height = mobibot.validate_png_payload(png)
    _validate_image_dimensions(width, height, "Android 屏幕采集")
    size = phone.screen_size()
    if (width, height) != (size.width, size.height):
        raise ValueError("Android 屏幕采集 PNG 尺寸与设备逻辑屏幕尺寸不一致")
    return json.dumps(
        {
            "status": "captured",
            "serial": phone.serial,
            "bytes": len(png),
            "width": width,
            "height": height,
        },
        ensure_ascii=False,
    )


_MAX_PREVIEW_JPEG_BYTES = 4 * 1024 * 1024
_MAX_PREVIEW_JPEG_DIMENSION = 720  # same bound as native previewFrameDimensions


def _validate_preview_jpeg(frame: bytes) -> None:
    """Check the bounded JPEG marker header before sending bytes to the UI.

    The native decoder still owns full entropy/pixel decoding; this only
    validates the encoded byte budget, segment bounds, and frame dimensions.
    """
    def invalid() -> None:
        raise ValueError("Android 实时预览返回了不完整或无效 JPEG 帧")

    if (
        type(frame) is not bytes or not 4 < len(frame) <= _MAX_PREVIEW_JPEG_BYTES
        or not frame.startswith(b"\xff\xd8") or not frame.endswith(b"\xff\xd9")
    ):
        invalid()
    end = len(frame) - 2
    cursor = 2
    dimensions: tuple[int, int] | None = None
    frame_components: set[int] = set()
    frame_marker: int | None = None
    # Validate the frame/scan component relationship before forwarding a frame.
    while cursor < end:
        if frame[cursor] != 0xFF:
            invalid()
        while cursor < end and frame[cursor] == 0xFF:
            cursor += 1
        if cursor >= end:
            invalid()
        marker = frame[cursor]
        cursor += 1
        if marker in (0x00, 0x01, 0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            invalid()
        if cursor + 2 > end:
            invalid()
        length = int.from_bytes(frame[cursor:cursor + 2], "big")
        segment_end = cursor + length
        if length < 2 or segment_end > end:
            invalid()
        if marker in (0xC0, 0xC1, 0xC2):
            if dimensions is not None or length < 11 or frame[cursor + 2] != 8:
                invalid()
            height = int.from_bytes(frame[cursor + 3:cursor + 5], "big")
            width = int.from_bytes(frame[cursor + 5:cursor + 7], "big")
            components = frame[cursor + 7]
            if (
                components not in (1, 3, 4) or length != 8 + 3 * components
                or not 1 <= width <= _MAX_PREVIEW_JPEG_DIMENSION
                or not 1 <= height <= _MAX_PREVIEW_JPEG_DIMENSION
            ):
                invalid()
            for index in range(components):
                offset = cursor + 8 + 3 * index
                component_id, sampling, quant_table = frame[offset:offset + 3]
                horizontal, vertical = sampling >> 4, sampling & 0x0F
                if (
                    component_id in frame_components
                    or not 1 <= horizontal <= 4
                    or not 1 <= vertical <= 4
                    or quant_table > 3
                ):
                    invalid()
                frame_components.add(component_id)
            frame_marker = marker
            dimensions = (width, height)
        if marker == 0xDA:
            if dimensions is None or frame_marker is None or length < 6 or segment_end >= end:
                invalid()
            scan_components = frame[cursor + 2]
            if not 1 <= scan_components <= len(frame_components) or length != 6 + 2 * scan_components:
                invalid()
            scan_ids: set[int] = set()
            for index in range(scan_components):
                offset = cursor + 3 + 2 * index
                component_id, selectors = frame[offset:offset + 2]
                if (
                    component_id not in frame_components
                    or component_id in scan_ids
                    or selectors >> 4 > 3
                    or selectors & 0x0F > 3
                ):
                    invalid()
                scan_ids.add(component_id)
            spectral_start = frame[cursor + 3 + 2 * scan_components]
            spectral_end = frame[cursor + 4 + 2 * scan_components]
            approximation = frame[cursor + 5 + 2 * scan_components]
            high, low = approximation >> 4, approximation & 0x0F
            if frame_marker in (0xC0, 0xC1):
                if spectral_start != 0 or spectral_end != 63 or approximation != 0:
                    invalid()
            elif (
                spectral_start > spectral_end or spectral_end > 63
                or high > 13 or low > 13
                or (spectral_start == 0 and spectral_end != 0)
                or (spectral_start != 0 and scan_components != 1)
            ):
                invalid()
            return
        cursor = segment_end
    invalid()


def _wait_preview_deadline(deadline: float, cancellation: Any) -> bool:
    """Wait cooperatively; a native capture already in progress is not interrupted."""
    while not cancellation.isCancelled():
        delay = deadline - time.monotonic()
        if delay <= 0:
            return True
        time.sleep(min(0.05, delay))
    return False


def _is_preview_frame_timeout(error: BaseException) -> bool:
    """Recognize only the native capture service's documented timeout messages.

    Other errors that merely mention a frame timeout must fail closed rather
    than being retried indefinitely as if the capture surface were idle.
    """
    return str(error) in {
        "等待屏幕帧超时",
        "等待屏幕帧超时：采集器仍在处理上一请求",
        "等待屏幕帧超时，请确认设备屏幕处于唤醒状态",
    }


def stream_screen(
    bridge: Any,
    cancellation: Any,
    progress: Any,
    fps: int = 3,
    jpeg_quality: int = 65,
) -> str:
    """Stream user-authorized JPEG frames to the native preview until cancelled."""
    if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 5:
        raise ValueError("实时预览帧率必须在 1 到 5 FPS 之间")
    if (
        isinstance(jpeg_quality, bool)
        or not isinstance(jpeg_quality, int)
        or not 30 <= jpeg_quality <= 85
    ):
        raise ValueError("实时预览 JPEG 质量必须在 30 到 85 之间")
    if cancellation.isCancelled():
        return json.dumps({"status": "cancelled", "frames": 0, "fps_limit": fps}, ensure_ascii=False)
    phone = create_phone(bridge)
    capture = getattr(bridge, "screenshot_jpeg", None)
    if not callable(capture):
        raise RuntimeError("Android 原生桥接尚未提供 JPEG 屏幕采集")
    interval = 1.0 / fps
    frames = 0
    next_frame_at = time.monotonic()
    while not cancellation.isCancelled():
        try:
            frame = capture(phone.serial, jpeg_quality)
        except Exception as error:
            # MediaProjection can temporarily stop producing frames (for
            # example while the display sleeps). Retry at the requested cadence
            # instead of failing the preview, and re-check cancellation after
            # each short native wait.
            if cancellation.isCancelled():
                break
            if not _is_preview_frame_timeout(error):
                raise
            next_frame_at = max(next_frame_at + interval, time.monotonic())
            if not _wait_preview_deadline(next_frame_at, cancellation):
                break
            continue
        # Cancellation may arrive while the native capture call is waiting for
        # the next ImageReader frame. Do not publish a late frame after stop.
        if cancellation.isCancelled():
            break
        try:
            frame = _android_bridge_bytes(
                frame, max_bytes=_MAX_PREVIEW_JPEG_BYTES, label="Android 预览 JPEG 字节",
            )
        except (TypeError, ValueError) as error:
            raise ValueError("Android 预览返回不完整或无效 JPEG 数据") from error
        if cancellation.isCancelled():
            break
        _validate_preview_jpeg(frame)
        if cancellation.isCancelled():
            break
        encoded = base64.b64encode(frame).decode("ascii")
        if cancellation.isCancelled():
            break
        progress.onFrame(encoded)
        frames += 1
        # The frame callback may synchronously request stop. Avoid adding one
        # more frame interval to an already-cancelled preview session.
        if cancellation.isCancelled():
            break
        next_frame_at = max(next_frame_at + interval, time.monotonic())
        if not _wait_preview_deadline(next_frame_at, cancellation):
            break
    return json.dumps(
        {"status": "cancelled", "frames": frames, "fps_limit": fps},
        ensure_ascii=False,
    )


_MAX_NATIVE_VISION_JSON_BYTES = 4 * 1024 * 1024


def _decode_native_vision_object(raw: str, *, label: str = "视觉") -> dict:
    def unique_fields(pairs: list[tuple[str, Any]]) -> dict:
        result: dict = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Android 视觉 JSON 包含重复字段")
            result[key] = value
        return result

    def finite(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            prefix = "Android 找图坐标或相似度无效；" if label == "找图" else "Android 视觉 "
            raise ValueError(prefix + "JSON 数字必须有限")
        return number

    if not isinstance(raw, str) or len(raw) > _MAX_NATIVE_VISION_JSON_BYTES:
        raise ValueError("Android 视觉 JSON 格式或大小无效")
    try:
        if len(raw.encode("utf-8")) > _MAX_NATIVE_VISION_JSON_BYTES:
            raise ValueError("Android 视觉 JSON 超过 4 MiB 限制")
        payload = json.loads(
            raw, object_pairs_hook=unique_fields, parse_float=finite, parse_constant=finite,
        )
    except (UnicodeError, RecursionError, json.JSONDecodeError) as error:
        raise ValueError("Android 视觉返回了无效 JSON") from error
    if not isinstance(payload, dict):
        raise ValueError("Android 视觉结果必须为 JSON 对象")
    return payload


def recognize_screen_text(
    bridge: Any,
    serial: str = "android-local",
    language: str = "zh",
    max_results: int = 100,
) -> str:
    """Recognize visible screen text using the Android bundled ML Kit model."""
    if language not in {"zh", "zh-CN", "chi_sim", "chi_sim+eng", "eng"}:
        raise ValueError("Android 内置 OCR 当前支持中文和拉丁文字")
    if isinstance(max_results, bool) or not isinstance(max_results, int):
        raise TypeError("OCR 最大结果数必须是整数")
    if not 1 <= max_results <= 500:
        raise ValueError("OCR 最大结果数必须在 1 到 500 之间")
    phone = create_phone(bridge, serial=serial)
    recognize = getattr(bridge, "recognize_text", None)
    if not callable(recognize):
        raise RuntimeError("Android 原生桥接尚未提供内置 OCR")
    result = recognize(phone.serial, language, max_results)
    payload = _decode_native_vision_object(result)
    items = payload.get("items")
    width, height = payload.get("width"), payload.get("height")
    if (
        payload.get("status") != "recognized" or payload.get("language") != language
        or not isinstance(items, list)
        or type(payload.get("count")) is not int or payload["count"] != len(items)
        or len(items) > max_results
        or type(width) is not int or type(height) is not int
    ):
        raise ValueError("Android OCR 返回了无效识别结果")
    _validate_image_dimensions(width, height, "OCR 图像")
    if "truncated" in payload and (
        type(payload["truncated"]) is not bool
        or (payload["truncated"] and payload["count"] != max_results)
    ):
        raise ValueError("OCR 原生截断标记无效")
    fingerprint = payload.get("image_sha256")
    if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError("OCR 缺少有效截图指纹")
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise ValueError("OCR 文字记录无效")
        x, y, w, h = (item.get(key) for key in ("x", "y", "width", "height"))
        if (
            any(type(value) is not int for value in (x, y, w, h))
            or x < 0 or y < 0 or w <= 0 or h <= 0
            or x + w > width or y + h > height
        ):
            raise ValueError("OCR 坐标超出屏幕范围")
    return json.dumps(payload, ensure_ascii=False)


def locate_screen_text(
    bridge: Any,
    target: str,
    serial: str = "android-local",
    exact: bool = True,
) -> str:
    """Locate a unique visible text line without injecting input."""
    if not isinstance(target, str) or not target.strip():
        raise ValueError("目标文字不能为空")
    uniqueness_limit = 500
    payload = json.loads(recognize_screen_text(
        bridge, serial=serial, max_results=uniqueness_limit,
    ))
    if payload.get("truncated") or payload["count"] >= uniqueness_limit:
        raise RuntimeError("OCR 结果达到识别上限，无法确认目标唯一性；请缩小搜索区域")
    width, height = payload.get("width"), payload.get("height")
    if any(type(v) is not int or v <= 0 for v in (width, height)):
        raise ValueError("OCR 图像尺寸无效")
    matches = []
    for item in payload["items"]:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise ValueError("OCR 文字记录无效")
        label = item["text"].strip()
        if not (label == target.strip() if exact else target.strip() in label):
            continue
        x, y, w, h = (item.get(k) for k in ("x", "y", "width", "height"))
        if (
            any(type(v) is not int for v in (x, y, w, h))
            or x < 0 or y < 0 or w <= 0 or h <= 0
            or x + w > width or y + h > height
        ):
            raise ValueError("OCR 坐标超出屏幕范围")
        matches.append({"text": label, "x": x + w // 2, "y": y + h // 2})
    status = "found" if len(matches) == 1 else "ambiguous" if matches else "not_found"
    return json.dumps(
        {
            "status": status,
            "matches": matches,
            "width": width,
            "height": height,
            "image_sha256": payload.get("image_sha256"),
        },
        ensure_ascii=False,
    )


def tap_screen_text(
    bridge: Any,
    target: str,
    serial: str = "android-local",
    exact: bool = True,
    cancellation: Any = None,
) -> str:
    """Tap a uniquely matched text line after checking current screen dimensions."""
    should_cancel = cancellation.isCancelled if cancellation is not None else None

    def check_cancel() -> None:
        if should_cancel is not None and should_cancel():
            raise ScriptCancelledError("文字点击已取消，未继续发送设备动作")

    check_cancel()
    payload = json.loads(locate_screen_text(bridge, target, serial, exact))
    check_cancel()
    if payload["status"] != "found":
        return json.dumps(payload, ensure_ascii=False)
    phone = create_phone(bridge, serial=serial)
    size = phone.screen_size()
    check_cancel()
    if (size.width, size.height) != (payload["width"], payload["height"]):
        payload["status"] = "screen_changed"
        return json.dumps(payload, ensure_ascii=False)
    expected_fingerprint = payload.get("image_sha256")
    if (
        not isinstance(expected_fingerprint, str)
        or len(expected_fingerprint) != 64
        or any(char not in "0123456789abcdef" for char in expected_fingerprint)
    ):
        raise ValueError("OCR 缺少有效的截图指纹，拒绝执行点击")
    current_png = phone.screenshot()
    check_cancel()
    current_width, current_height = mobibot.validate_png_payload(current_png)
    _validate_image_dimensions(current_width, current_height, "点击前屏幕截图")
    if (current_width, current_height) != (size.width, size.height):
        payload["status"] = "screen_changed"
        return json.dumps(payload, ensure_ascii=False)
    current_fingerprint = hashlib.sha256(current_png).hexdigest()
    if current_fingerprint != expected_fingerprint:
        payload["status"] = "screen_changed"
        return json.dumps(payload, ensure_ascii=False)
    match = payload["matches"][0]
    check_cancel()
    # Bind the final SDK measurement to the exact display that produced the
    # accepted OCR frame; still-in-bounds coordinates after rotation are stale.
    phone.tap_at_screen_size(match["x"], match["y"], size, should_cancel=should_cancel)
    payload["status"] = "tapped"
    return json.dumps(payload, ensure_ascii=False)


def _android_region_bounds(
    phone: mobibot.Phone,
    region: tuple[int, int, int, int] | None,
) -> tuple[int, int, int, int]:
    if region is None:
        return (-1, -1, -1, -1)
    if (
        not isinstance(region, tuple)
        or len(region) != 4
        or any(type(value) is not int for value in region)
    ):
        raise ValueError("搜索区域必须是 (x, y, width, height) 整数元组")
    x, y, width, height = region
    size = phone.screen_size()
    if (
        x < 0 or y < 0 or width <= 0 or height <= 0
        or x + width > size.width or y + height > size.height
    ):
        raise ValueError("搜索区域超出屏幕范围或尺寸无效")
    return region


def _validate_android_vision_payload(
    phone: mobibot.Phone,
    payload: Any,
    label: str,
    max_results: int,
) -> tuple[int, int, str]:
    if (
        not isinstance(payload, dict)
        or payload.get("status") != "completed"
        or not isinstance(payload.get("matches"), list)
        or type(payload.get("count")) is not int
        or payload["count"] != len(payload["matches"])
        or payload["count"] > max_results
        or type(payload.get("width")) is not int
        or type(payload.get("height")) is not int
        or payload["width"] <= 0
        or payload["height"] <= 0
    ):
        raise ValueError(f"Android {label}返回了无效结果")
    size = phone.screen_size()
    width, height = payload["width"], payload["height"]
    if (width, height) != (size.width, size.height):
        raise ValueError(f"Android {label}截图尺寸与设备逻辑屏幕尺寸不一致")
    fingerprint = payload.get("image_sha256")
    if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError(f"Android {label}缺少有效截图指纹")
    return width, height, fingerprint


def find_screen_color(
    bridge: Any,
    target_rgb: tuple[int, int, int],
    serial: str = "android-local",
    tolerance: int = 0,
    max_results: int = 100,
    region: tuple[int, int, int, int] | None = None,
    mode: str = "channel",
) -> str:
    """Find RGB pixels on the authorized Android screenshot using native bitmap APIs."""
    if (
        not isinstance(target_rgb, tuple)
        or len(target_rgb) != 3
        or any(type(channel) is not int or not 0 <= channel <= 255 for channel in target_rgb)
    ):
        raise ValueError("目标颜色必须是 0～255 整数组成的 RGB 三元组")
    if mode not in ("channel", "euclidean"):
        raise ValueError("找色模式必须是 channel 或 euclidean")
    max_tolerance = 255 if mode == "channel" else 442
    if (
        isinstance(tolerance, bool)
        or not isinstance(tolerance, int)
        or not 0 <= tolerance <= max_tolerance
    ):
        raise ValueError(f"当前找色模式的容差必须是 0～{max_tolerance} 的整数")
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or not 1 <= max_results <= 5000
    ):
        raise ValueError("最大结果数必须是 1 到 5000 之间的整数")
    phone = create_phone(bridge, serial=serial)
    find_color = getattr(bridge, "find_color", None)
    if not callable(find_color):
        raise RuntimeError("Android 原生桥接尚未提供找色能力")
    region_bounds = _android_region_bounds(phone, region)
    try:
        result = find_color(
            phone.serial, *target_rgb, tolerance, max_results, *region_bounds, mode
        )
        payload = _decode_native_vision_object(result)
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("Android 找色返回了无效 JSON") from error
    width, height, _ = _validate_android_vision_payload(
        phone, payload, "找色", max_results
    )
    for item in payload["matches"]:
        if (
            not isinstance(item, dict)
            or any(type(item.get(key)) is not int for key in ("x", "y", "r", "g", "b"))
            or not all(0 <= item[key] <= 255 for key in ("r", "g", "b"))
            or item["x"] < 0 or item["y"] < 0
            or item["x"] >= width or item["y"] >= height
        ):
            raise ValueError("Android 找色坐标或颜色值无效")
        if region is not None:
            rx, ry, rw, rh = region_bounds
            if not (rx <= item["x"] < rx + rw and ry <= item["y"] < ry + rh):
                raise ValueError("Android 找色结果超出请求搜索区域")
        actual = (item["r"], item["g"], item["b"])
        deltas = [abs(value - target) for value, target in zip(actual, target_rgb, strict=True)]
        if (
            (mode == "channel" and max(deltas) > tolerance)
            or (mode == "euclidean" and sum(delta * delta for delta in deltas) > tolerance ** 2)
        ):
            raise ValueError("Android 找色结果不满足请求的颜色容差")
    return json.dumps(payload, ensure_ascii=False)


def find_screen_image(
    bridge: Any,
    template_png: bytes,
    serial: str = "android-local",
    threshold: float = 0.90,
    max_results: int = 20,
    region: tuple[int, int, int, int] | None = None,
    scales: tuple[float, ...] = (1.0,),
) -> str:
    """Match a static project template on the authorized Android screen."""
    try:
        template_png = _android_bridge_bytes(
            template_png, max_bytes=64 * 1024 * 1024, label="Android 找图模板字节",
        )
        validate_android_template(template_png)
    except (TypeError, ValueError) as error:
        raise ValueError("找图模板必须是完整有效的 PNG、JPEG、BMP 或静态 WebP 图片") from error
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(threshold)
        or not 0.0 <= threshold <= 1.0
    ):
        raise ValueError("模板相似度阈值必须是 0 到 1 之间的有限数字")
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or not 1 <= max_results <= 20
    ):
        raise ValueError("找图结果数量必须在 1 到 20 之间")
    if (
        not isinstance(scales, tuple)
        or not scales
        or len(scales) > 15
        or any(
            isinstance(scale, bool)
            or not isinstance(scale, (int, float))
            or not math.isfinite(float(scale))
            or not 0.25 <= float(scale) <= 4.0
            for scale in scales
        )
    ):
        raise ValueError("多尺度参数必须是 1～15 个 0.25～4.0 之间的有限数值元组")
    normalized_scales = list(dict.fromkeys(float(scale) for scale in scales))
    phone = create_phone(bridge, serial=serial)
    find_image = getattr(bridge, "find_image", None)
    if not callable(find_image):
        raise RuntimeError("Android 原生桥接尚未提供找图能力")
    region_bounds = _android_region_bounds(phone, region)
    try:
        result = find_image(
            phone.serial, template_png, float(threshold), max_results,
            *region_bounds, normalized_scales,
        )
        payload = _decode_native_vision_object(result, label="找图")
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("Android 找图返回了无效 JSON") from error
    screen_width, screen_height, _ = _validate_android_vision_payload(
        phone, payload, "找图", max_results
    )
    for item in payload["matches"]:
        if (
            not isinstance(item, dict)
            or any(type(item.get(key)) is not int for key in ("x", "y", "width", "height"))
            or item["x"] < 0
            or item["y"] < 0
            or item["width"] <= 0
            or item["height"] <= 0
            or item["x"] + item["width"] > screen_width
            or item["y"] + item["height"] > screen_height
            or not isinstance(item.get("score"), (int, float))
            or isinstance(item.get("score"), bool)
            or not math.isfinite(item["score"])
            or not 0.0 <= item["score"] <= 1.0
        ):
            raise ValueError("Android 找图坐标或相似度无效")
        if region is not None:
            rx, ry, rw, rh = region_bounds
            if (
                item["x"] < rx or item["y"] < ry
                or item["x"] + item["width"] > rx + rw
                or item["y"] + item["height"] > ry + rh
            ):
                raise ValueError("Android 找图结果超出请求搜索区域")
        if item["score"] < threshold:
            raise ValueError("Android 找图结果低于请求相似度阈值")
    return json.dumps(payload, ensure_ascii=False)


def run_probe(
    steps: int,
    cancellation: Any,
    progress: Any,
) -> str:
    """Run a small cooperative task to verify progress and cancellation bridge."""
    if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 1000:
        raise ValueError("steps 必须是 1 到 1000 之间的整数")

    completed = 0
    for index in range(steps):
        if cancellation.isCancelled():
            return json.dumps(
                {"status": "cancelled", "completed": completed, "total": steps},
                ensure_ascii=False,
            )
        time.sleep(0.1)
        completed = index + 1
        progress.onProgress(
            json.dumps(
                {
                    "status": "running",
                    "completed": completed,
                    "total": steps,
                },
                ensure_ascii=False,
            )
        )

    return json.dumps(
        {"status": "completed", "completed": completed, "total": steps},
        ensure_ascii=False,
    )


def _validate_control_host(host_id: str | None) -> None:
    if host_id is not None and (
        type(host_id) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", host_id)
    ):
        raise ValueError("脚本控制宿主 ID 无效")


def clear_pending_script_breakpoints(host_id: str | None) -> str:
    """Forget only this host's unfinished editor controls, never an active task."""
    _validate_control_host(host_id)
    with _SCRIPT_CONTROL_LOCK:
        removed = len(_PENDING_SCRIPT_BREAKPOINTS.pop(host_id, set()))
    return json.dumps({"status": "cleared", "removed": removed}, ensure_ascii=False)


def control_script(
    action: str,
    step_index: int | None = None,
    expected_task_id: Any = _UNSCOPED_CONTROL,
    host_id: str | None = None,
) -> str:
    """Control an explicitly identified Android script; legacy SDK calls remain compatible."""
    _validate_control_host(host_id)
    with _SCRIPT_CONTROL_LOCK:
        control = _SCRIPT_EXECUTION_CONTROL
        if control is not None and _SCRIPT_EXECUTION_HOST != host_id:
            raise RuntimeError("脚本控制请求属于其他宿主")
        if expected_task_id is not _UNSCOPED_CONTROL:
            if expected_task_id is None:
                if control is not None:
                    raise RuntimeError("断点请求已过期：当前已启动脚本")
            elif control is None or _SCRIPT_EXECUTION_OWNER != expected_task_id:
                raise RuntimeError("脚本控制请求已过期")
        if action == "toggle_breakpoint":
            limit = _MAX_SCRIPT_STEPS if control is None else _SCRIPT_EXECUTION_STEP_COUNT
            if (
                type(step_index) is not int or limit is None
                or not 0 <= step_index < limit
            ):
                raise ValueError("断点步骤索引超出当前脚本允许范围")
        if action == "toggle_breakpoint" and control is None:
            pending = _PENDING_SCRIPT_BREAKPOINTS.get(host_id)
            if pending is None:
                if len(_PENDING_SCRIPT_BREAKPOINTS) >= _MAX_PENDING_CONTROL_HOSTS:
                    raise RuntimeError("待设断点宿主数量超过限制")
                pending = set()
                _PENDING_SCRIPT_BREAKPOINTS[host_id] = pending
            if step_index in pending:
                pending.remove(step_index)
                if not pending:
                    _PENDING_SCRIPT_BREAKPOINTS.pop(host_id, None)
                enabled = False
            else:
                pending.add(step_index)
                enabled = True
            return json.dumps(
                {"status": "breakpoint_updated", "index": step_index + 1, "enabled": enabled, "pending": True},
                ensure_ascii=False,
            )
    # The captured control object belongs to the checked owner. Release the registry
    # lock before acquiring its condition lock to avoid lock-order inversion.
    if control is None:
        raise RuntimeError("当前没有可控制的脚本任务")
    if action == "pause":
        control.pause()
    elif action == "resume":
        control.resume()
    elif action == "step":
        control.step()
    elif action == "toggle_breakpoint":
        if isinstance(step_index, bool) or not isinstance(step_index, int) or step_index < 0:
            raise ValueError("断点步骤索引必须是从 0 开始的非负整数")
        enabled = control.toggle_breakpoint(step_index)
        return json.dumps(
            {"status": "breakpoint_updated", "index": step_index + 1, "enabled": enabled},
            ensure_ascii=False,
        )
    else:
        raise ValueError(f"不支持的脚本控制操作：{action}")
    return json.dumps(
        {
            "status": action,
            "breakpoints": [index + 1 for index in control.breakpoints],
        },
        ensure_ascii=False,
    )


def run_script(
    bridge: Any,
    script_json: str,
    cancellation: Any,
    progress: Any,
    project_assets_json: str = "[]",
    serial: str = "android-local",
    task_id: str | None = None,
    host_id: str | None = None,
) -> str:
    """Validate and execute a user-authored Mobibot JSON script on this device."""
    global _SCRIPT_EXECUTION_CONTROL, _SCRIPT_EXECUTION_OWNER, _SCRIPT_EXECUTION_STEP_COUNT
    global _SCRIPT_EXECUTION_HOST
    _validate_control_host(host_id)
    if task_id is not None and (not isinstance(task_id, str) or not task_id):
        raise ValueError("脚本任务 ID 无效")
    if not isinstance(script_json, str) or not script_json.strip():
        raise ValueError("脚本内容不能为空")
    script = mobibot.AutomationScript.from_json(script_json)
    phone = create_phone(bridge, serial=serial)
    project_assets = mobibot.ProjectAssetLoader.from_json(project_assets_json)
    asset_loader = project_assets if len(project_assets) else None
    executed = 0
    control = mobibot.ScriptExecutionControl()
    with _SCRIPT_CONTROL_LOCK:
        if _SCRIPT_EXECUTION_CONTROL is not None:
            raise RuntimeError("已有脚本控制会话；拒绝替换活动任务")
        for breakpoint_index in sorted(_PENDING_SCRIPT_BREAKPOINTS.pop(host_id, set())):
            if breakpoint_index < len(script.steps):
                control.add_breakpoint(breakpoint_index)
        _SCRIPT_EXECUTION_CONTROL = control
        _SCRIPT_EXECUTION_OWNER = task_id
        _SCRIPT_EXECUTION_HOST = host_id
        _SCRIPT_EXECUTION_STEP_COUNT = len(script.steps)

    def report_step(index: int, step: mobibot.ScriptStep) -> None:
        progress.onProgress(
            json.dumps(
                {
                    "type": "step",
                    "index": index + 1,
                    "total": len(script.steps),
                    "action": step.action,
                    "name": script.name,
                },
                ensure_ascii=False,
            )
        )

    def report_step_result(
        index: int,
        step: mobibot.ScriptStep,
        result: Any,
        duration: float,
        error: str | None,
    ) -> None:
        nonlocal executed
        if error is None:
            executed += 1
        event: dict[str, Any] = {
            "type": "step_result",
            "index": index + 1,
            "total": len(script.steps),
            "action": step.action,
            "status": "failed" if error is not None else "completed",
            "replay_policy": step.replay_policy,
            "duration_ms": round(duration * 1000),
        }
        if error is not None:
            event["error"] = error[:300]
        progress.onProgress(json.dumps(event, ensure_ascii=False))

    def report_breakpoint(index: int, step: mobibot.ScriptStep) -> None:
        progress.onProgress(
            json.dumps(
                {
                    "type": "breakpoint",
                    "index": index + 1,
                    "total": len(script.steps),
                    "action": step.action,
                    "name": script.name,
                    "status": "paused",
                },
                ensure_ascii=False,
            )
        )

    try:
        mobibot.ScriptRunner(phone).run(
            script,
            asset_loader=asset_loader,
            should_cancel=cancellation.isCancelled,
            on_step=report_step,
            on_step_result=report_step_result,
            execution_control=control,
            on_breakpoint=report_breakpoint,
            collect_results=False,
        )
    except ScriptCancelledError as exc:
        terminal: dict[str, Any] = {"status": "cancelled", "name": script.name, "executed_steps": executed}
        # Only report a positive fact for an interrupted multi-action step. Its
        # actual device effect is still unknown; absence is not proof of rollback.
        if exc.partial_effect_possible:
            terminal["partial_effect_possible"] = True
        return json.dumps(terminal, ensure_ascii=False)
    finally:
        with _SCRIPT_CONTROL_LOCK:
            if _SCRIPT_EXECUTION_CONTROL is control:
                _SCRIPT_EXECUTION_CONTROL = None
                _SCRIPT_EXECUTION_OWNER = None
                _SCRIPT_EXECUTION_HOST = None
                _SCRIPT_EXECUTION_STEP_COUNT = None
    return json.dumps(
        {
            "status": "completed",
            "name": script.name,
            "steps": len(script.steps),
            "executed_steps": executed,
            # Each successful step receipt already updates executed; the Android
            # host does not retain the result objects for the entire run.
            "results": executed,
        },
        ensure_ascii=False,
    )
