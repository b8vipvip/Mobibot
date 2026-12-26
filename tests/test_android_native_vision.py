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


def png_fixture(
    width: int = 1,
    height: int = 1,
    color: tuple[int, int, int] = (0, 0, 0),
) -> bytes:
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    rows = b"".join(b"\x00" + bytes(color) * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )




class ColorBridge:
    def __init__(self, payload=None):
        self.calls = []
        self.payload = payload or {
            "status": "completed",
            "width": 1080,
            "height": 2400,
            "count": 1,
            "image_sha256": "a" * 64,
            "matches": [{"x": 12, "y": 30, "r": 255, "g": 0, "b": 0}],
        }

    def ensure_ready(self, serial):
        self.serial = serial

    def screen_size(self, serial):
        return [1080, 2400]

    def find_color(
        self, serial, red, green, blue, tolerance, max_results,
        region_x, region_y, region_width, region_height, mode,
    ):
        self.calls.append(
            (serial, red, green, blue, tolerance, max_results,
             region_x, region_y, region_width, region_height, mode)
        )
        return json.dumps(self.payload)


def test_find_screen_color_calls_native_bridge_and_returns_pixel_coordinates():
    bridge = ColorBridge()
    result = json.loads(ENTRY["find_screen_color"](bridge, (255, 0, 0), tolerance=5))
    assert result["status"] == "completed"
    assert result["matches"][0]["x"] == 12
    assert bridge.calls == [("android-local", 255, 0, 0, 5, 100, -1, -1, -1, -1, "channel")]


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
            "image_sha256": "b" * 64,
            "matches": [{"x": 30, "y": 40, "width": 20, "height": 12, "score": 0.98}],
        }

    def ensure_ready(self, serial):
        self.serial = serial

    def screen_size(self, serial):
        return [1080, 2400]

    def find_image(
        self, serial, template_png, threshold, max_results,
        region_x, region_y, region_width, region_height, scales,
    ):
        self.calls.append(
            (serial, template_png, threshold, max_results,
             region_x, region_y, region_width, region_height, scales)
        )
        return json.dumps(self.payload)


PNG_TEMPLATE = png_fixture()


def test_find_screen_image_returns_native_match_box():
    bridge = ImageBridge()
    result = json.loads(ENTRY["find_screen_image"](bridge, PNG_TEMPLATE))
    assert result["matches"][0]["x"] == 30
    assert bridge.calls == [("android-local", PNG_TEMPLATE, 0.9, 20, -1, -1, -1, -1, [1.0])]


@pytest.mark.parametrize("template", [b"", b"not png"])
def test_find_screen_image_rejects_invalid_template(template):
    with pytest.raises(ValueError, match="PNG"):
        ENTRY["find_screen_image"](ImageBridge(), template)


@pytest.mark.parametrize("kwargs", [
    {"threshold": -0.1},
    {"threshold": 1.1},
    {"threshold": True},
    {"max_results": 0},
    {"max_results": 21},
    {"max_results": True},
    {"scales": ()},
    {"scales": (0.1,)},
    {"scales": (4.1,)},
    {"scales": (float("nan"),)},
    {"scales": (True,)},
    {"scales": [1.0]},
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
        "image_sha256": "b" * 64,
        "matches": [{"x": -1, "y": 0, "width": 10, "height": 10, "score": 0.99}],
    }
    with pytest.raises(ValueError, match="坐标或相似度无效"):
        ENTRY["find_screen_image"](ImageBridge(payload), PNG_TEMPLATE)


class RegionPhoneBridge(ColorBridge, ImageBridge):
    def screen_size(self, serial):
        return [1080, 2400]


def test_find_screen_color_passes_region_to_native_bridge():
    bridge = RegionPhoneBridge()
    bridge.payload["matches"][0].update(x=100, y=200)
    result = json.loads(
        ENTRY["find_screen_color"](
            bridge, (255, 0, 0), region=(100, 200, 300, 400)
        )
    )
    assert result["status"] == "completed"
    assert bridge.calls[0][-5:-1] == (100, 200, 300, 400)


def test_direct_color_entry_rejects_wrong_region_or_color_criteria():
    bridge = ColorBridge()
    with pytest.raises(ValueError, match="请求搜索区域"):
        ENTRY["find_screen_color"](bridge, (255, 0, 0), region=(100, 200, 10, 10))
    with pytest.raises(ValueError, match="颜色容差"):
        ENTRY["find_screen_color"](bridge, (250, 0, 0), tolerance=4)
    bridge.payload["matches"][0].update(r=14, g=14, b=10)
    with pytest.raises(ValueError, match="颜色容差"):
        ENTRY["find_screen_color"](bridge, (10, 10, 10), tolerance=5, mode="euclidean")
    bridge.payload["matches"][0].update(r=13, g=14, b=10)
    result = json.loads(ENTRY["find_screen_color"](
        bridge, (10, 10, 10), tolerance=5, mode="euclidean", region=(12, 30, 1, 1),
    ))
    assert result["count"] == 1


def test_direct_image_entry_rejects_wrong_region_or_score():
    bridge = ImageBridge()
    with pytest.raises(ValueError, match="请求搜索区域"):
        ENTRY["find_screen_image"](bridge, PNG_TEMPLATE, region=(30, 40, 19, 12))
    with pytest.raises(ValueError, match="相似度阈值"):
        ENTRY["find_screen_image"](bridge, PNG_TEMPLATE, threshold=0.99)
    result = json.loads(ENTRY["find_screen_image"](
        bridge, PNG_TEMPLATE, threshold=0.98, region=(30, 40, 20, 12),
    ))
    assert result["count"] == 1


def test_find_screen_image_passes_region_to_native_bridge():
    bridge = RegionPhoneBridge(payload=ImageBridge().payload)
    ENTRY["find_screen_image"](
        bridge, PNG_TEMPLATE, region=(10, 20, 200, 300)
    )
    assert bridge.calls[0][-5:-1] == (10, 20, 200, 300)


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
        "image_sha256": "a" * 64,
        "matches": [{"x": 1080, "y": 0, "r": 255, "g": 0, "b": 0}],
    }
    with pytest.raises(ValueError, match="坐标或颜色值无效"):
        ENTRY["find_screen_color"](ColorBridge(payload), (255, 0, 0))


def test_find_screen_color_passes_euclidean_mode_and_extended_tolerance():
    bridge = ColorBridge()
    ENTRY["find_screen_color"](
        bridge, (10, 20, 30), tolerance=300, mode="euclidean"
    )
    assert bridge.calls[0][-1] == "euclidean"


def test_find_screen_image_passes_deduplicated_multiscale_options():
    bridge = ImageBridge()
    ENTRY["find_screen_image"](
        bridge, PNG_TEMPLATE, scales=(0.8, 1.0, 1.0, 1.2)
    )
    assert bridge.calls[0][-1] == [0.8, 1.0, 1.2]


@pytest.mark.parametrize("bridge_type", [ColorBridge, ImageBridge])
def test_android_entry_vision_rejects_result_dimensions_different_from_device(bridge_type):
    bridge = bridge_type()
    bridge.payload["width"] = 2400
    bridge.payload["height"] = 1080
    operation = (
        ENTRY["find_screen_color"]
        if bridge_type is ColorBridge
        else ENTRY["find_screen_image"]
    )
    args = (bridge, (255, 0, 0)) if bridge_type is ColorBridge else (bridge, PNG_TEMPLATE)
    with pytest.raises(ValueError, match="尺寸与设备"):
        operation(*args)


def test_android_entry_vision_rejects_results_exceeding_requested_limit():
    bridge = ColorBridge()
    bridge.payload["count"] = 2
    bridge.payload["matches"] *= 2
    with pytest.raises(ValueError, match="无效结果"):
        ENTRY["find_screen_color"](bridge, (255, 0, 0), max_results=1)


def test_android_entry_vision_requires_native_frame_fingerprint():
    bridge = ImageBridge()
    bridge.payload.pop("image_sha256")
    with pytest.raises(ValueError, match="截图指纹"):
        ENTRY["find_screen_image"](bridge, PNG_TEMPLATE)


@pytest.mark.parametrize("kwargs", [{"mode": "unknown"}, {"mode": "euclidean", "tolerance": 443}])
def test_find_screen_color_rejects_invalid_mode_options(kwargs):
    with pytest.raises(ValueError):
        ENTRY["find_screen_color"](ColorBridge(), (0, 0, 0), **kwargs)


def test_find_screen_image_rejects_results_exceeding_requested_limit():
    bridge = ImageBridge()
    bridge.payload["count"] = 2
    bridge.payload["matches"] *= 2
    with pytest.raises(ValueError, match="无效结果"):
        ENTRY["find_screen_image"](bridge, PNG_TEMPLATE, max_results=1)


def test_find_screen_image_rejects_non_finite_native_match_score():
    bridge = ImageBridge()
    bridge.payload["matches"][0]["score"] = float("nan")
    with pytest.raises(ValueError, match="坐标或相似度无效"):
        ENTRY["find_screen_image"](bridge, PNG_TEMPLATE)


def test_find_screen_image_rejects_header_only_template_before_bridge_call():
    bridge = ImageBridge()
    with pytest.raises(ValueError, match="PNG"):
        ENTRY["find_screen_image"](
            bridge, b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        )
    assert bridge.calls == []


def test_find_screen_image_rejects_non_bytes_template_as_value_error():
    with pytest.raises(ValueError, match="完整有效"):
        ENTRY["find_screen_image"](ImageBridge(), "not bytes")


def test_direct_image_entry_converts_exact_native_byte_array(monkeypatch):
    import sys
    from array import array
    from types import SimpleNamespace

    class JavaByteArray(array):
        pass

    monkeypatch.setitem(sys.modules, "java", SimpleNamespace(
        jbyte=object(), jarray=lambda kind: JavaByteArray,
    ))
    native = JavaByteArray("b", [x if x < 128 else x - 256 for x in PNG_TEMPLATE])
    bridge = ImageBridge()
    result = json.loads(ENTRY["find_screen_image"](bridge, native))
    assert result["count"] == 1
    assert bridge.calls[0][1] == PNG_TEMPLATE


@pytest.mark.parametrize("fmt", ["JPEG", "BMP", "WEBP"])
def test_direct_android_template_entry_preserves_original_static_image(fmt):
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (4, 3), "red").save(buffer, fmt)
    raw = buffer.getvalue()
    bridge = ImageBridge()
    result = json.loads(ENTRY["find_screen_image"](bridge, raw))
    assert result["count"] == 1
    assert bridge.calls[0][1] == raw
