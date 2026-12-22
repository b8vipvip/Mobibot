import base64
import json
import runpy
import time
from pathlib import Path
from types import SimpleNamespace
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


class FakeBridge:
    def __init__(self, frame=b"\\xff\\xd8jpeg-frame"):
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

    with patch.object(time, "sleep", lambda _delay: None):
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
    with pytest.raises(ValueError, match="无效 JPEG"):
        ANDROID_ENTRY["stream_screen"](
            FakeBridge(frame=b"not-a-jpeg"),
            FakeCancellation(FakeProgress()),
            FakeProgress(),
            fps=5,
        )
