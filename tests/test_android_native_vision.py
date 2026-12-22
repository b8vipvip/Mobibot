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

    def find_color(
        self, serial, red, green, blue, tolerance, max_results,
        region_x, region_y, region_width, region_height,
    ):
        self.calls.append(
            (serial, red, green, blue, tolerance, max_results,
             region_x, region_y, region_width, region_height)
        )
        return json.dumps(self.payload)


def test_find_screen_color_calls_native_bridge_and_returns_pixel_coordinates():
    bridge = ColorBridge()
    result = json.loads(ENTRY["find_screen_color"](bridge, (255, 0, 0), tolerance=5))
    assert result["status"] == "completed"
    assert result["matches"][0]["x"] == 12
    assert bridge.calls == [("android-local", 255, 0, 0, 5, 100, -1, -1, -1, -1)]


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

class ImageBridge:
    def __init__(self, payload=None):
        self.calls = []
        self.payload = payload or {
            "status": "completed",
            "width": 1080,
            "height": 2400,
            "count": 1,
            "matches": [{"x": 30, "y": 40, "width": 20, "height": 12, "score": 0.98}],
        }

    def ensure_ready(self, serial):
        self.serial = serial

    def find_image(
        self, serial, template_png, threshold, max_results,
        region_x, region_y, region_width, region_height,
    ):
        self.calls.append(
            (serial, template_png, threshold, max_results,
             region_x, region_y, region_width, region_height)
        )
        return json.dumps(self.payload)


PNG_TEMPLATE = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def test_find_screen_image_returns_native_match_box():
    bridge = ImageBridge()
    result = json.loads(ENTRY["find_screen_image"](bridge, PNG_TEMPLATE))
    assert result["matches"][0]["x"] == 30
    assert bridge.calls == [("android-local", PNG_TEMPLATE, 0.9, 5, -1, -1, -1, -1)]


@pytest.mark.parametrize("template", [b"", b"not png"])
def test_find_screen_image_rejects_invalid_template(template):
    with pytest.raises(ValueError, match="PNG"):
        ENTRY["find_screen_image"](ImageBridge(), template)


@pytest.mark.parametrize("kwargs", [
    {"threshold": -0.1},
    {"threshold": 1.1},
    {"threshold": True},
    {"max_results": 0},
    {"max_results": 11},
    {"max_results": True},
])
def test_find_screen_image_rejects_invalid_options(kwargs):
    with pytest.raises(ValueError):
        ENTRY["find_screen_image"](ImageBridge(), PNG_TEMPLATE, **kwargs)


def test_find_screen_image_rejects_invalid_native_coordinates():
    payload = {
        "status": "completed",
        "width": 1080,
        "height": 2400,
        "count": 1,
        "matches": [{"x": -1, "y": 0, "width": 10, "height": 10, "score": 0.99}],
    }
    with pytest.raises(ValueError, match="坐标或相似度无效"):
        ENTRY["find_screen_image"](ImageBridge(payload), PNG_TEMPLATE)


class RegionPhoneBridge(ColorBridge, ImageBridge):
    def screen_size(self, serial):
        return [1080, 2400]


def test_find_screen_color_passes_region_to_native_bridge():
    bridge = RegionPhoneBridge()
    result = json.loads(
        ENTRY["find_screen_color"](
            bridge, (255, 0, 0), region=(100, 200, 300, 400)
        )
    )
    assert result["status"] == "completed"
    assert bridge.calls[0][-4:] == (100, 200, 300, 400)


def test_find_screen_image_passes_region_to_native_bridge():
    bridge = RegionPhoneBridge(payload=ImageBridge().payload)
    ENTRY["find_screen_image"](
        bridge, PNG_TEMPLATE, region=(10, 20, 200, 300)
    )
    assert bridge.calls[0][-4:] == (10, 20, 200, 300)


@pytest.mark.parametrize(
    "region",
    [
        (-1, 0, 10, 10),
        (0, 0, 0, 10),
        (1070, 0, 20, 10),
        (0, 2390, 10, 20),
        [0, 0, 10, 10],
        (0, 0, True, 10),
    ],
)
def test_android_vision_rejects_invalid_regions(region):
    bridge = RegionPhoneBridge()
    with pytest.raises(ValueError, match="搜索区域"):
        ENTRY["find_screen_color"](
            bridge, (255, 0, 0), region=region
        )
    with pytest.raises(ValueError, match="搜索区域"):
        ENTRY["find_screen_image"](
            bridge, PNG_TEMPLATE, region=region
        )


def test_find_screen_color_rejects_out_of_bounds_native_match():
    payload = {
        "status": "completed",
        "width": 1080,
        "height": 2400,
        "count": 1,
        "matches": [{"x": 1080, "y": 0, "r": 255, "g": 0, "b": 0}],
    }
    with pytest.raises(ValueError, match="坐标或颜色值无效"):
        ENTRY["find_screen_color"](ColorBridge(payload), (255, 0, 0))
