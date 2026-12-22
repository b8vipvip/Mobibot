# ruff: noqa: I001
import json
import runpy
from pathlib import Path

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
ENTRY = runpy.run_path(str(ENTRYPOINT))


class ColorBridge:
    def __init__(self, payload=None):
        self.calls = []
        self.payload = payload or {
            "status": "completed",
            "width": 1080,
            "height": 2400,
            "count": 1,
            "matches": [{"x": 12, "y": 30, "r": 255, "g": 0, "b": 0}],
        }

    def ensure_ready(self, serial):
        self.serial = serial

    def find_color(self, serial, red, green, blue, tolerance, max_results):
        self.calls.append((serial, red, green, blue, tolerance, max_results))
        return json.dumps(self.payload)


def test_find_screen_color_calls_native_bridge_and_returns_pixel_coordinates():
    bridge = ColorBridge()
    result = json.loads(ENTRY["find_screen_color"](bridge, (255, 0, 0), tolerance=5))
    assert result["status"] == "completed"
    assert result["matches"][0]["x"] == 12
    assert bridge.calls == [("android-local", 255, 0, 0, 5, 100)]


@pytest.mark.parametrize("rgb", [(256, 0, 0), (-1, 0, 0), (True, 0, 0), [255, 0, 0]])
def test_find_screen_color_rejects_invalid_rgb(rgb):
    with pytest.raises(ValueError, match="RGB"):
        ENTRY["find_screen_color"](ColorBridge(), rgb)


@pytest.mark.parametrize("kwargs", [
    {"tolerance": -1},
    {"tolerance": 256},
    {"max_results": 0},
    {"max_results": 5001},
    {"max_results": True},
])
def test_find_screen_color_rejects_invalid_options(kwargs):
    with pytest.raises(ValueError):
        ENTRY["find_screen_color"](ColorBridge(), (255, 0, 0), **kwargs)


def test_find_screen_color_rejects_malformed_native_response():
    bridge = ColorBridge({"status": "error", "count": 2, "matches": []})
    with pytest.raises(ValueError, match="无效结果"):
        ENTRY["find_screen_color"](bridge, (255, 0, 0))
