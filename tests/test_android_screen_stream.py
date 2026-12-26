# ruff: noqa: I001
import base64
import json
import runpy
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest


ENTRYPOINT = (
    Path(__file__).resolve().parents[1]
    / "apps"
    / "mobibot-android"
    / "app"
    / "src"
    / "main"
    / "python"
    / "mobibot_android_entry.py"
)
ANDROID_ENTRY = runpy.run_path(str(ENTRYPOINT))


_VALID_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAsICAoIBwsKCQoNDAsNERwSEQ8PESIZGhQcKSQrKigkJyct"
    "MkA3LTA9MCcnOEw5PUNFSElIKzZPVU5GVEBHSEX/2wBDAQwNDREPESESEiFFLicuRUVFRUVFRUVFRUVF"
    "RUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUX/wAARCAAIABADASIAAhEBAxEB/8QA"
    "FQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAA"
    "AAAAA//EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAMAwEAAhEDEQA/AJeAUb//2Q=="
)
_OVERSIZED_DIMENSION_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAsICAoIBwsKCQoNDAsNERwSEQ8PESIZGhQcKSQrKigkJyct"
    "MkA3LTA9MCcnOEw5PUNFSElIKzZPVU5GVEBHSEX/2wBDAQwNDREPESESEiFFLicuRUVFRUVFRUVFRUVF"
    "RUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUVFRUX/wAARCAAIAtEDASIAAhEBAxEB/8QA"
    "FQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAA"
    "AAAAAAP/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwCXgKpgAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP/Z"
)


@contextmanager
def preview_clock():
    clock = [0.0]

    def sleep(delay):
        clock[0] += delay

    with patch.object(time, "monotonic", lambda: clock[0]), patch.object(time, "sleep", sleep):
        yield clock


class FakeBridge:
    def __init__(self, frame=_VALID_JPEG):
        self.frame = frame
        self.serials = []

    def ensure_ready(self, serial):
        self.serials.append(serial)

    def screenshot_jpeg(self, serial, quality):
        assert quality == 65
        self.serials.append(serial)
        return self.frame


class FakeCancellation:
    def __init__(self, progress):
        self.progress = progress

    def isCancelled(self):
        return len(self.progress.frames) >= 2


class FakeProgress:
    def __init__(self):
        self.frames = []

    def onFrame(self, frame):
        self.frames.append(frame)


def test_stream_screen_emits_jpeg_frames_and_stops_cooperatively():
    bridge = FakeBridge()
    progress = FakeProgress()
    cancellation = FakeCancellation(progress)

    with preview_clock():
        result = ANDROID_ENTRY["stream_screen"](
            bridge,
            cancellation,
            progress,
            fps=5,
            jpeg_quality=65,
        )

    payload = json.loads(result)
    assert payload == {"status": "cancelled", "frames": 2, "fps_limit": 5}
    assert len(progress.frames) == 2
    assert all(base64.b64decode(frame) == bridge.frame for frame in progress.frames)
    assert bridge.serials == ["android-local", "android-local", "android-local"]


@pytest.mark.parametrize("fps", [0, 6, True, 1.5])
def test_stream_screen_rejects_invalid_frame_rates(fps):
    with pytest.raises(ValueError, match="1 到 5 FPS"):
        ANDROID_ENTRY["stream_screen"](
            FakeBridge(),
            FakeCancellation(FakeProgress()),
            FakeProgress(),
            fps=fps,
        )


def test_stream_screen_rejects_invalid_jpeg_frames():
    with pytest.raises(ValueError, match="不完整或无效 JPEG"):
        ANDROID_ENTRY["stream_screen"](
            FakeBridge(frame=b"not-a-jpeg"),
            FakeCancellation(FakeProgress()),
            FakeProgress(),
            fps=5,
        )


@pytest.mark.parametrize(
    "frame",
    [
        b"",
        b"\xff\xd8",
        b"\xff\xd8jpeg-frame",
        b"\xff\xd9jpeg-frame\xff\xd9",
        b"\xff\xd8jpeg-frame\xff\xd9",
        b"\xff\xd8\xff\xd9",
        b"\xff\xd8\xff\xe0\xff\xff\xff\xd9",
        _OVERSIZED_DIMENSION_JPEG,
        b"\xff\xd8" + b"x" * (4 * 1024 * 1024) + b"\xff\xd9",
    ],
)
def test_stream_screen_rejects_truncated_or_malformed_jpeg_frames(frame):
    with pytest.raises(ValueError, match="不完整或无效 JPEG"):
        ANDROID_ENTRY["stream_screen"](
            FakeBridge(frame=frame),
            FakeCancellation(FakeProgress()),
            FakeProgress(),
            fps=5,
        )


def _mutate_jpeg_marker(frame, marker, relative_offset, value):
    changed = bytearray(frame)
    position = changed.index(bytes((0xFF, marker)))
    changed[position + relative_offset] = value
    return bytes(changed)


def _mutate_jpeg_scan_field(frame, field_offset, value):
    changed = bytearray(frame)
    position = changed.index(b"\xff\xda")
    components = changed[position + 4]
    changed[position + 5 + 2 * components + field_offset] = value
    return bytes(changed)


def _duplicate_first_jpeg_component(frame):
    changed = bytearray(frame)
    position = changed.index(b"\xff\xc0")
    changed[position + 10] = changed[position + 13]
    return bytes(changed)


@pytest.mark.parametrize(
    "frame",
    [
        _duplicate_first_jpeg_component(_VALID_JPEG),  # duplicate component id
        _mutate_jpeg_marker(_VALID_JPEG, 0xC0, 11, 0),  # zero horizontal/vertical sampling
        _mutate_jpeg_marker(_VALID_JPEG, 0xC0, 12, 4),  # unsupported quantization table
        _mutate_jpeg_marker(_VALID_JPEG, 0xDA, 5, 0xFE),  # scan references unknown component
        _mutate_jpeg_marker(_VALID_JPEG, 0xDA, 6, 0x40),  # unsupported Huffman table selector
        _mutate_jpeg_scan_field(_VALID_JPEG, 0, 1),  # invalid baseline spectral start
    ],
)
def test_stream_screen_rejects_invalid_jpeg_component_and_scan_contracts(frame):
    with pytest.raises(ValueError, match="不完整或无效 JPEG"):
        ANDROID_ENTRY["stream_screen"](
            FakeBridge(frame=frame),
            FakeCancellation(FakeProgress()),
            FakeProgress(),
            fps=5,
        )


def test_stream_screen_discards_frame_when_cancelled_during_capture():
    class ManualCancellation:
        cancelled = False

        def isCancelled(self):
            return self.cancelled

    cancellation = ManualCancellation()

    class CancellingBridge(FakeBridge):
        def screenshot_jpeg(self, serial, quality):
            cancellation.cancelled = True
            return self.frame

    progress = FakeProgress()
    with preview_clock():
        result = ANDROID_ENTRY["stream_screen"](
            CancellingBridge(frame=_VALID_JPEG),
            cancellation,
            progress,
            fps=5,
            jpeg_quality=65,
        )

    assert json.loads(result) == {"status": "cancelled", "frames": 0, "fps_limit": 5}
    assert progress.frames == []


def test_stream_screen_retries_temporary_frame_timeouts_until_frame_arrives():
    class RecoveringBridge(FakeBridge):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def screenshot_jpeg(self, serial, quality):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("等待屏幕帧超时，请确认设备屏幕处于唤醒状态")
            return super().screenshot_jpeg(serial, quality)

    bridge = RecoveringBridge()
    progress = FakeProgress()
    cancellation = FakeCancellation(progress)

    with preview_clock():
        result = ANDROID_ENTRY["stream_screen"](
            bridge, cancellation, progress, fps=5, jpeg_quality=65
        )

    assert json.loads(result) == {"status": "cancelled", "frames": 2, "fps_limit": 5}
    assert bridge.calls == 3
    assert len(progress.frames) == 2


@pytest.mark.parametrize(
    "message",
    [
        "等待屏幕帧超时",
        "等待屏幕帧超时：采集器仍在处理上一请求",
        "等待屏幕帧超时，请确认设备屏幕处于唤醒状态",
    ],
)
def test_stream_screen_retries_only_documented_native_capture_timeouts(message):
    class RecoveringBridge(FakeBridge):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def screenshot_jpeg(self, serial, quality):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError(message)
            return super().screenshot_jpeg(serial, quality)

    bridge = RecoveringBridge()
    progress = FakeProgress()
    with preview_clock():
        result = ANDROID_ENTRY["stream_screen"](
            bridge, FakeCancellation(progress), progress, fps=5,
        )
    assert json.loads(result)["frames"] == 2
    assert bridge.calls == 3


def test_stream_screen_does_not_retry_unrelated_error_containing_timeout_phrase():
    class MisleadingBridge(FakeBridge):
        def screenshot_jpeg(self, serial, quality):
            raise RuntimeError("传输层故障：等待屏幕帧超时后连接已断开")

    with pytest.raises(RuntimeError, match="传输层故障"):
        ANDROID_ENTRY["stream_screen"](
            MisleadingBridge(), FakeCancellation(FakeProgress()), FakeProgress(), fps=5,
        )


def test_stream_screen_skips_frame_pacing_when_callback_requests_cancellation():
    class ManualCancellation:
        cancelled = False

        def isCancelled(self):
            return self.cancelled

    class StopAfterFrame(FakeProgress):
        def onFrame(self, frame):
            super().onFrame(frame)
            cancellation.cancelled = True

    cancellation = ManualCancellation()
    progress = StopAfterFrame()
    bridge = FakeBridge()
    with preview_clock() as clock:
        result = ANDROID_ENTRY["stream_screen"](
            bridge, cancellation, progress, fps=1,
        )
    assert json.loads(result) == {"status": "cancelled", "frames": 1, "fps_limit": 1}
    assert len(progress.frames) == 1
    assert bridge.serials == ["android-local", "android-local"]
    assert clock[0] == 0.0


def test_stream_screen_stops_after_cancellation_during_native_frame_timeout():
    class ManualCancellation:
        cancelled = False

        def isCancelled(self):
            return self.cancelled

    cancellation = ManualCancellation()

    class CancellingTimeoutBridge(FakeBridge):
        def screenshot_jpeg(self, serial, quality):
            cancellation.cancelled = True
            raise RuntimeError("等待屏幕帧超时，请确认设备屏幕处于唤醒状态")

    progress = FakeProgress()
    with preview_clock():
        result = ANDROID_ENTRY["stream_screen"](
            CancellingTimeoutBridge(),
            cancellation,
            progress,
            fps=5,
            jpeg_quality=65,
        )

    assert json.loads(result) == {"status": "cancelled", "frames": 0, "fps_limit": 5}
    assert progress.frames == []


def test_stream_screen_cancellation_before_start_does_not_access_bridge():
    class Stopped:
        def isCancelled(self):
            return True

    progress = FakeProgress()
    bridge = FakeBridge()
    result = ANDROID_ENTRY["stream_screen"](bridge, Stopped(), progress)
    assert json.loads(result) == {"status": "cancelled", "frames": 0, "fps_limit": 3}
    assert bridge.serials == []


def test_stream_screen_cancellation_during_pacing_does_not_wait_full_frame_interval():
    class ManualCancellation:
        stopped = False

        def isCancelled(self):
            return self.stopped

    cancellation = ManualCancellation()
    progress = FakeProgress()
    bridge = FakeBridge()
    clock = [0.0]
    sleeps = []
    def sleep(delay):
        sleeps.append(delay)
        clock[0] += delay
        cancellation.stopped = True
    with patch.object(time, "monotonic", lambda: clock[0]), patch.object(time, "sleep", sleep):
        result = ANDROID_ENTRY["stream_screen"](bridge, cancellation, progress, fps=1)
    assert json.loads(result) == {"status": "cancelled", "frames": 1, "fps_limit": 1}
    assert sleeps == [0.05]
    assert len(bridge.serials) == 2  # ready and one capture


def test_stream_screen_accepts_native_signed_java_byte_array(monkeypatch):
    from array import array
    import sys
    from types import SimpleNamespace

    class JavaByteArray(array):
        pass

    monkeypatch.setitem(sys.modules, "java", SimpleNamespace(
        jbyte=object(), jarray=lambda kind: JavaByteArray,
    ))
    native = JavaByteArray("b", [x if x < 128 else x - 256 for x in _VALID_JPEG])
    progress = FakeProgress()
    with preview_clock():
        result = ANDROID_ENTRY["stream_screen"](
            FakeBridge(frame=native), FakeCancellation(progress), progress, fps=5,
        )
    assert json.loads(result)["frames"] == 2
    assert all(base64.b64decode(frame) == _VALID_JPEG for frame in progress.frames)
