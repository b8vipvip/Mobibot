# ruff: noqa: I001
import hashlib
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
ANDROID_ENTRY = runpy.run_path(str(ENTRYPOINT))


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


class FakeBridge:
    def __init__(self, result=None):
        self.screenshot_bytes = png_fixture(1080, 2400)
        self.result = result or json.dumps(
            {
                "status": "recognized",
                "image_sha256": hashlib.sha256(self.screenshot_bytes).hexdigest(),
                "language": "zh",
                "width": 1080,
                "height": 2400,
                "count": 1,
                "items": [{"text": "登录", "x": 30, "y": 60, "width": 90, "height": 36}],
            },
            ensure_ascii=False,
        )
        self.serial = None

    def ensure_ready(self, serial):
        self.serial = serial

    def screenshot(self, serial):
        return self.screenshot_bytes

    def screen_size(self, serial):
        return [1080, 2400]

    def recognize_text(self, serial, language, max_results):
        assert serial == "android-local"
        assert language == "zh"
        assert max_results in (100, 500)
        return self.result


def test_android_ocr_bridge_returns_text_and_original_screen_coordinates():
    bridge = FakeBridge()
    payload = json.loads(ANDROID_ENTRY["recognize_screen_text"](bridge))
    assert payload["status"] == "recognized"
    assert payload["items"][0] == {
        "text": "登录",
        "x": 30,
        "y": 60,
        "width": 90,
        "height": 36,
    }
    assert bridge.serial == "android-local"


@pytest.mark.parametrize("language", ["", "ja", "zh; injection"])
def test_android_ocr_bridge_rejects_unsupported_language(language):
    with pytest.raises(ValueError, match="支持中文和拉丁文字"):
        ANDROID_ENTRY["recognize_screen_text"](FakeBridge(), language=language)


@pytest.mark.parametrize("max_results", [0, 501, True, 1.5])
def test_android_ocr_bridge_rejects_invalid_result_limit(max_results):
    with pytest.raises((TypeError, ValueError)):
        ANDROID_ENTRY["recognize_screen_text"](
            FakeBridge(),
            max_results=max_results,
        )


def test_android_ocr_bridge_rejects_malformed_native_response():
    with pytest.raises(ValueError, match="无效识别结果"):
        ANDROID_ENTRY["recognize_screen_text"](
            FakeBridge(result='{"status":"error","items":null}')
        )


def test_locate_screen_text_returns_center():
    result = json.loads(ANDROID_ENTRY["locate_screen_text"](FakeBridge(), "登录"))
    assert result["status"] == "found"
    assert result["matches"] == [{"text": "登录", "x": 75, "y": 78}]


def test_locate_screen_text_missing():
    result = json.loads(ANDROID_ENTRY["locate_screen_text"](FakeBridge(), "不存在"))
    assert result["status"] == "not_found"


def test_locate_screen_text_ambiguous():
    payload = json.loads(FakeBridge().result)
    payload["items"] *= 2
    payload["count"] = len(payload["items"])
    result = json.loads(
        ANDROID_ENTRY["locate_screen_text"](FakeBridge(json.dumps(payload)), "登录")
    )
    assert result["status"] == "ambiguous"


def test_locate_screen_text_rejects_out_of_bounds():
    payload = json.loads(FakeBridge().result)
    payload["items"][0]["x"] = 1080
    with pytest.raises(ValueError, match="超出屏幕范围"):
        ANDROID_ENTRY["locate_screen_text"](FakeBridge(json.dumps(payload)), "登录")


class TapBridge(FakeBridge):
    def __init__(self, result=None, dimensions=(1080, 2400)):
        super().__init__(result)
        self.dimensions = dimensions
        self.taps = []

    def screen_size(self, serial):
        return self.dimensions

    def tap(self, serial, x, y):
        self.taps.append((serial, x, y))


def test_tap_screen_text_unique():
    bridge = TapBridge()
    result = json.loads(ANDROID_ENTRY["tap_screen_text"](bridge, "登录"))
    assert result["status"] == "tapped"
    assert bridge.taps == [("android-local", 75, 78)]


@pytest.mark.parametrize(
    "stage", ["before_ocr", "after_ocr", "after_screenshot", "before_dispatch"],
)
def test_manual_ocr_tap_cancelled_at_device_boundary(stage):
    from mobibot.errors import ScriptCancelledError

    class Cancellation:
        cancelled = stage == "before_ocr"

        def isCancelled(self):
            return self.cancelled

    cancellation = Cancellation()

    class CancelBridge(TapBridge):
        screenshots = 0
        screen_sizes = 0

        def recognize_text(self, serial, language, max_results):
            result = super().recognize_text(serial, language, max_results)
            if stage == "after_ocr":
                cancellation.cancelled = True
            return result

        def screenshot(self, serial):
            result = super().screenshot(serial)
            if stage == "after_screenshot":
                cancellation.cancelled = True
            self.screenshots += 1
            return result

        def screen_size(self, serial):
            result = super().screen_size(serial)
            # The final Phone.tap point validation reads the size again.
            if stage == "before_dispatch" and self.screenshots:
                cancellation.cancelled = True
            self.screen_sizes += 1
            return result

    bridge = CancelBridge()
    with pytest.raises(ScriptCancelledError):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录", cancellation=cancellation)
    assert bridge.taps == []
    if stage == "before_ocr":
        assert bridge.serial is None


@pytest.mark.parametrize("target, dimensions, status", [
    ("不存在", (1080, 2400), "not_found"),
    ("登录", (2400, 1080), "screen_changed"),
])
def test_tap_screen_text_skips_invalid_target(target, dimensions, status):
    bridge = TapBridge(dimensions=dimensions)
    result = json.loads(ANDROID_ENTRY["tap_screen_text"](bridge, target))
    assert result["status"] == status
    assert bridge.taps == []


def test_tap_screen_text_skips_ambiguous_target():
    payload = json.loads(FakeBridge().result)
    payload["items"] *= 2
    payload["count"] = len(payload["items"])
    bridge = TapBridge(json.dumps(payload))
    result = json.loads(ANDROID_ENTRY["tap_screen_text"](bridge, "登录"))
    assert result["status"] == "ambiguous"
    assert bridge.taps == []


def test_tap_screen_text_rejects_same_size_changed_screen():
    bridge = TapBridge()
    bridge.screenshot_bytes = png_fixture(1080, 2400, (1, 2, 3))
    result = json.loads(ANDROID_ENTRY["tap_screen_text"](bridge, "登录"))
    assert result["status"] == "screen_changed"
    assert bridge.taps == []


def test_tap_screen_text_rejects_missing_fingerprint():
    payload = json.loads(FakeBridge().result)
    payload.pop("image_sha256")
    bridge = TapBridge(json.dumps(payload))
    with pytest.raises(ValueError, match="截图指纹"):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录")
    assert bridge.taps == []


def test_capture_screen_reports_valid_png_dimensions():
    payload = json.loads(ANDROID_ENTRY["capture_screen"](FakeBridge()))
    assert payload["status"] == "captured"
    assert (payload["width"], payload["height"]) == (1080, 2400)


def test_capture_screen_rejects_header_only_png():
    bridge = FakeBridge()
    bridge.screenshot_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16

    with pytest.raises(ValueError, match="完整有效|完整 PNG"):
        ANDROID_ENTRY["capture_screen"](bridge)



def test_tap_screen_text_rejects_header_only_screenshot_before_tapping():
    bridge = TapBridge()
    bridge.screenshot_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16

    with pytest.raises(ValueError, match="完整有效"):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录")
    assert bridge.taps == []


def test_manual_ocr_tap_rejects_rotation_after_fingerprint_still_in_bounds():
    from mobibot.errors import ScreenCaptureError

    class RotatingBridge(TapBridge):
        final_screenshot = False

        def screenshot(self, serial):
            payload = super().screenshot(serial)
            self.final_screenshot = True
            return payload

        def screen_size(self, serial):
            return (2400, 1080) if self.final_screenshot else (1080, 2400)

    bridge = RotatingBridge()
    with pytest.raises(ScreenCaptureError, match="尺寸已改变"):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录")
    assert bridge.taps == []


def test_manual_ocr_bridge_rejects_duplicate_json_coordinates_before_dispatch():
    bridge = TapBridge()
    bridge.result = bridge.result.replace('"x": 30', '"x": 30, "x": 90')
    with pytest.raises(ValueError, match="重复字段"):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录")
    assert bridge.taps == []


def test_manual_ocr_bridge_rejects_count_mismatch_and_unmatched_invalid_box():
    bridge = TapBridge()
    payload = json.loads(bridge.result)
    payload["count"] = 2
    bridge.result = json.dumps(payload)
    with pytest.raises(ValueError, match="无效识别结果"):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录")
    payload["items"].append({"text": "other", "x": -1, "y": 2, "width": 3, "height": 4})
    bridge.result = json.dumps(payload)
    with pytest.raises(ValueError, match="超出屏幕范围"):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录")
    assert bridge.taps == []


def test_direct_unique_ocr_checks_beyond_default_display_page():
    class ManyLines(TapBridge):
        def recognize_text(self, serial, language, max_results):
            payload = json.loads(self.result)
            first = payload["items"][0]
            other = {"text": "other", "x": 1, "y": 1, "width": 2, "height": 2}
            full = [first] + [other] * 99 + [first]
            payload["items"] = full[:max_results]
            payload["count"] = len(payload["items"])
            payload["truncated"] = len(full) > max_results
            return json.dumps(payload)
    bridge = ManyLines()
    result = json.loads(ANDROID_ENTRY["tap_screen_text"](bridge, "登录"))
    assert result["status"] == "ambiguous"
    assert bridge.taps == []


@pytest.mark.parametrize("truncated", [True, False, None])
def test_direct_unique_ocr_rejects_result_cap_even_for_legacy_bridge(truncated):
    bridge = TapBridge()
    payload = json.loads(bridge.result)
    payload["items"] += [{"text": "other", "x": 1, "y": 1, "width": 2, "height": 2}] * 499
    payload["count"] = len(payload["items"])
    if truncated is not None:
        payload["truncated"] = truncated
    bridge.result = json.dumps(payload)
    with pytest.raises(RuntimeError, match="无法确认目标唯一性"):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录")
    assert bridge.taps == []


def test_direct_ocr_rejects_inconsistent_native_truncation():
    bridge = TapBridge()
    payload = json.loads(bridge.result)
    payload["truncated"] = True
    bridge.result = json.dumps(payload)
    with pytest.raises(ValueError, match="截断标记"):
        ANDROID_ENTRY["tap_screen_text"](bridge, "登录")
    assert bridge.taps == []
