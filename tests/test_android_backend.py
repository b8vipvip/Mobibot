import json
import unittest
from functools import partial
from unittest.mock import Mock

import pytest
from mobibot.android_backend import AndroidRuntimeBackend
from mobibot.device import Phone
from mobibot.models import ScreenSize
from mobibot.ocr import TextMatch
from mobibot.vision import ColorMatch, ImageMatch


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


def ready_bridge():
    bridge = Mock()
    bridge.screen_size.return_value = (1080, 2400)
    bridge.screenshot.return_value = png_fixture()
    bridge.is_app_installed.return_value = True
    bridge.launch_app.return_value = "launched"
    bridge.supported_keycodes.return_value = [
        "KEYCODE_HOME", "KEYCODE_BACK", "KEYCODE_RECENTS",
        "KEYCODE_NOTIFICATIONS", "KEYCODE_QUICK_SETTINGS",
    ]
    return bridge


def test_android_backend_exposes_canonical_supported_keycodes():
    bridge = ready_bridge()
    expected = [
        "KEYCODE_HOME", "KEYCODE_BACK", "KEYCODE_RECENTS",
        "KEYCODE_NOTIFICATIONS", "KEYCODE_QUICK_SETTINGS",
    ]
    bridge.supported_keycodes.return_value = expected
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    assert phone.supported_keycodes() == frozenset(expected)
    bridge.supported_keycodes.assert_called_once_with("android-local")


def test_android_backend_supports_older_bridge_without_keycode_discovery():
    bridge = ready_bridge()
    bridge.supported_keycodes = None
    assert Phone.from_backend(AndroidRuntimeBackend(bridge)).supported_keycodes() is None


def test_android_backend_adapts_phone_operations_without_adb():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)
    phone = Phone.from_backend(backend)

    phone.tap(12, 34)
    phone.swipe(1, 2, 3, 4, duration=0.25)
    phone.long_press(10, 20, duration=1.2)
    phone.press("KEYCODE_HOME")
    phone.text("你好 世界")
    assert phone.screenshot() == png_fixture()
    assert phone.screen_size() == ScreenSize(1080, 2400)
    assert phone.is_app_installed("com.example.demo")
    assert phone.launch_app("com.example.demo") == "launched"
    assert phone.capabilities()["stop_app"] is False
    assert phone.capabilities()["native_ocr"] is True
    with pytest.raises(NotImplementedError, match="不能通过当前无障碍桥接"):
        phone.stop_app("com.example.demo")

    assert phone.adb is None
    bridge.ensure_ready.assert_called_once_with("android-local")
    bridge.tap.assert_called_once_with("android-local", 12, 34)
    bridge.swipe.assert_any_call("android-local", 1, 2, 3, 4, 250)
    bridge.swipe.assert_any_call("android-local", 10, 20, 10, 20, 1200)
    bridge.press.assert_called_once_with("android-local", "KEYCODE_HOME")
    bridge.text.assert_called_once_with("android-local", "你好 世界")
    bridge.screenshot.assert_called_once_with("android-local")
    bridge.screen_size.assert_called_with("android-local")
    assert bridge.screen_size.call_count == 4


def test_android_backend_accepts_kotlin_integer_array_like_dimensions():
    bridge = ready_bridge()
    bridge.screen_size.return_value = [1080, 2400]
    backend = AndroidRuntimeBackend(bridge)

    assert backend.screen_size() == ScreenSize(1080, 2400)


def test_android_backend_rejects_invalid_screen_dimensions():
    bridge = ready_bridge()
    bridge.screen_size.return_value = [1080, "2400"]
    backend = AndroidRuntimeBackend(bridge)

    with unittest.TestCase().assertRaisesRegex(TypeError, "整数序列"):
        backend.screen_size()


def test_android_backend_rejects_empty_serial():
    with unittest.TestCase().assertRaisesRegex(ValueError, "设备标识"):
        AndroidRuntimeBackend(ready_bridge(), serial=" ")


def test_android_backend_rejects_non_bytes_screenshot():
    bridge = ready_bridge()
    bridge.screenshot.return_value = "not bytes"
    backend = AndroidRuntimeBackend(bridge)

    with unittest.TestCase().assertRaisesRegex(TypeError, "PNG 字节"):
        backend.screenshot()


def test_android_backend_propagates_permission_and_bridge_errors():
    bridge = ready_bridge()
    bridge.ensure_ready.side_effect = RuntimeError("无障碍服务尚未授权")
    backend = AndroidRuntimeBackend(bridge)

    with unittest.TestCase().assertRaisesRegex(RuntimeError, "尚未授权"):
        Phone.from_backend(backend)


def test_android_backend_exposes_native_region_color_search_with_fingerprint():
    bridge = ready_bridge()
    fingerprint = "a" * 64
    bridge.find_color.return_value = json.dumps(
        {
            "status": "completed",
            "width": 1080,
            "height": 2400,
            "count": 1,
            "image_sha256": fingerprint,
            "matches": [{"x": 12, "y": 34, "r": 255, "g": 0, "b": 0}],
        }
    )
    backend = AndroidRuntimeBackend(bridge)

    matches = backend.find_color(
        (255, 0, 0), tolerance=5, region=(10, 20, 100, 200)
    )

    assert matches == [ColorMatch(12, 34, (255, 0, 0), fingerprint)]
    bridge.find_color.assert_called_once_with(
        "android-local", 255, 0, 0, 5, 100, 10, 20, 100, 200, "channel"
    )


def test_android_backend_exposes_native_template_search_with_fingerprint():
    bridge = ready_bridge()
    fingerprint = "b" * 64
    template = png_fixture()
    bridge.find_image.return_value = json.dumps(
        {
            "status": "completed",
            "width": 1080,
            "height": 2400,
            "count": 1,
            "image_sha256": fingerprint,
            "matches": [
                {"x": 30, "y": 40, "width": 20, "height": 12, "score": 0.98}
            ],
        }
    )
    backend = AndroidRuntimeBackend(bridge)

    matches = backend.find_image(
        template, threshold=0.95, region=(10, 20, 200, 300)
    )

    assert matches == [ImageMatch(30, 40, 20, 12, 0.98, fingerprint)]
    bridge.find_image.assert_called_once_with(
        "android-local", template, 0.95, 20, 10, 20, 200, 300, [1.0]
    )


def test_android_color_results_must_match_region_and_exact_tolerance():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)

    def result(x, y, rgb):
        bridge.find_color.return_value = json.dumps({
            "status": "completed", "width": 1080, "height": 2400,
            "count": 1, "image_sha256": "a" * 64,
            "matches": [{"x": x, "y": y, "r": rgb[0], "g": rgb[1], "b": rgb[2]}],
        })

    result(19, 29, (13, 14, 10))
    assert len(backend.find_color((10, 10, 10), tolerance=5,
                                  region=(10, 20, 10, 10), mode="euclidean")) == 1
    for x, y in [(20, 29), (19, 30), (9, 29), (19, 19)]:
        result(x, y, (10, 10, 10))
        with pytest.raises(ValueError, match="请求搜索区域"):
            backend.find_color((10, 10, 10), region=(10, 20, 10, 10))
    result(19, 29, (16, 10, 10))
    with pytest.raises(ValueError, match="颜色容差"):
        backend.find_color((10, 10, 10), tolerance=5)
    result(19, 29, (14, 14, 10))
    with pytest.raises(ValueError, match="颜色容差"):
        backend.find_color((10, 10, 10), tolerance=5, mode="euclidean")


def test_android_image_results_must_fit_requested_region_and_threshold():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)

    def result(x, y, width, height, score):
        bridge.find_image.return_value = json.dumps({
            "status": "completed", "width": 1080, "height": 2400,
            "count": 1, "image_sha256": "b" * 64,
            "matches": [{"x": x, "y": y, "width": width, "height": height, "score": score}],
        })

    result(15, 25, 5, 5, 0.9)
    assert len(backend.find_image(png_fixture(), region=(10, 20, 10, 10))) == 1
    for x, y, width, height in [(15, 25, 6, 5), (15, 25, 5, 6), (9, 25, 5, 5)]:
        result(x, y, width, height, 0.95)
        with pytest.raises(ValueError, match="请求搜索区域"):
            backend.find_image(png_fixture(), region=(10, 20, 10, 10))
    result(15, 25, 5, 5, 0.89)
    with pytest.raises(ValueError, match="相似度阈值"):
        backend.find_image(png_fixture(), threshold=0.9)


def test_android_backend_rejects_native_vision_results_without_fingerprint():
    bridge = ready_bridge()
    bridge.find_color.return_value = json.dumps(
        {
            "status": "completed",
            "width": 1080,
            "height": 2400,
            "count": 0,
            "matches": [],
        }
    )
    backend = AndroidRuntimeBackend(bridge)
    with unittest.TestCase().assertRaisesRegex(ValueError, "截图指纹"):
        backend.find_color((0, 0, 0))


def test_android_backend_rejects_out_of_bounds_region_before_native_call():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)
    with unittest.TestCase().assertRaisesRegex(ValueError, "搜索区域"):
        backend.find_color((255, 0, 0), region=(1070, 0, 20, 10))
    bridge.find_color.assert_not_called()


def test_android_backend_exposes_native_ocr_with_source_frame_fingerprint():
    bridge = ready_bridge()
    fingerprint = "c" * 64
    bridge.recognize_text.return_value = json.dumps(
        {
            "status": "recognized",
            "language": "zh",
            "width": 1080,
            "height": 2400,
            "count": 1,
            "image_sha256": fingerprint,
            "items": [
                {"text": "登录", "x": 20, "y": 30, "width": 80, "height": 40}
            ],
        },
        ensure_ascii=False,
    )
    backend = AndroidRuntimeBackend(bridge)

    matches = backend.recognize_text(language="zh", region=(0, 0, 200, 200))

    assert matches == [TextMatch("登录", 20, 30, 80, 40, None, fingerprint)]
    bridge.recognize_text.assert_called_once_with(
        "android-local", "zh", 100, 0, 0, 200, 200
    )


def test_android_backend_filters_native_ocr_by_region_center():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps(
        {
            "status": "recognized",
            "language": "zh",
            "width": 1080,
            "height": 2400,
            "count": 2,
            "image_sha256": "d" * 64,
            "items": [
                {"text": "区域内", "x": 30, "y": 40, "width": 20, "height": 20},
                {"text": "区域外", "x": 500, "y": 500, "width": 20, "height": 20},
            ],
        },
        ensure_ascii=False,
    )
    backend = AndroidRuntimeBackend(bridge)

    matches = backend.recognize_text(region=(0, 0, 100, 100))

    assert [match.text for match in matches] == ["区域内"]


def test_android_backend_rejects_ocr_confidence_filter_not_supported_by_mlkit():
    backend = AndroidRuntimeBackend(ready_bridge())
    with unittest.TestCase().assertRaisesRegex(ValueError, "不提供置信度"):
        backend.recognize_text(min_confidence=40)


def test_android_backend_rejects_ocr_response_without_valid_fingerprint():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps(
        {
            "status": "recognized",
            "language": "zh",
            "width": 1080,
            "height": 2400,
            "count": 0,
            "items": [],
        }
    )
    backend = AndroidRuntimeBackend(bridge)
    with unittest.TestCase().assertRaisesRegex(ValueError, "截图指纹"):
        backend.recognize_text()


def test_android_backend_rejects_ocr_count_mismatch():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps(
        {
            "status": "recognized",
            "language": "zh",
            "width": 1080,
            "height": 2400,
            "count": 2,
            "image_sha256": "e" * 64,
            "items": [
                {"text": "登录", "x": 20, "y": 30, "width": 80, "height": 40}
            ],
        }
    )
    backend = AndroidRuntimeBackend(bridge)
    with unittest.TestCase().assertRaisesRegex(ValueError, "无效识别结果"):
        backend.recognize_text()


def test_android_backend_rejects_ocr_dimensions_that_differ_from_device():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps(
        {
            "status": "recognized",
            "language": "zh",
            "width": 2400,
            "height": 1080,
            "count": 0,
            "image_sha256": "f" * 64,
            "items": [],
        }
    )
    backend = AndroidRuntimeBackend(bridge)
    with unittest.TestCase().assertRaisesRegex(ValueError, "尺寸与设备"):
        backend.recognize_text()

def test_android_backend_records_only_successful_actions_as_script_json():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)
    phone = Phone.from_backend(backend)

    session_id = backend.start_recording()
    phone.tap(12, 34)
    phone.long_press(10, 20, duration=1.2)
    phone.swipe(1, 2, 30, 40, duration=0.25)
    phone.press("KEYCODE_BACK")
    phone.text("你好")
    snapshot = backend.stop_recording()

    assert snapshot.session_id == session_id
    assert snapshot.device_serial == "android-local"
    assert [event.action.value for event in snapshot.events] == [
        "tap", "long_press", "swipe", "press", "text"
    ]
    payload = json.loads(backend.recorder.to_script_json("Android录制"))
    actions = [step["action"] for step in payload["steps"]]
    assert actions.count("tap") == 1
    assert actions.count("long_press") == 1
    assert actions.count("swipe") == 1
    assert actions.count("press") == 1
    assert actions.count("text") == 1


def test_android_backend_does_not_record_failed_native_actions():
    bridge = ready_bridge()
    bridge.tap.side_effect = RuntimeError("设备断开")
    backend = AndroidRuntimeBackend(bridge)
    phone = Phone.from_backend(backend)
    backend.start_recording()

    with unittest.TestCase().assertRaisesRegex(RuntimeError, "设备断开"):
        phone.tap(10, 20)

    snapshot = backend.stop_recording()
    assert snapshot.events == ()


def test_android_backend_pauses_recording_and_excludes_paused_actions():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)
    phone = Phone.from_backend(backend)
    backend.start_recording()
    phone.tap(1, 2)
    backend.pause_recording()
    phone.tap(3, 4)
    backend.resume_recording()
    phone.tap(5, 6)

    events = backend.stop_recording().events
    assert [dict(event.params) for event in events] == [
        {"x": 1, "y": 2}, {"x": 5, "y": 6}
    ]


def test_android_backend_stops_recording_when_screen_orientation_changes():
    bridge = ready_bridge()
    bridge.screen_size.side_effect = [(1080, 2400), (1080, 2400), (2400, 1080)]
    backend = AndroidRuntimeBackend(bridge)
    phone = Phone.from_backend(backend)
    backend.start_recording()

    phone.tap(10, 20)

    assert backend.recorder.state == "stopped"
    assert backend.recording_error is not None
    assert "自动停止" in backend.recording_error
    assert len(backend.recorder.snapshot().events) == 0

def test_phone_exposes_android_operation_recording_api():
    bridge = ready_bridge()
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))

    session_id = phone.start_recording()
    phone.tap(40, 50)
    phone.pause_recording()
    phone.text("暂停期间不记录")
    phone.resume_recording()
    phone.press("BACK")
    script = json.loads(phone.stop_recording_json("手机录制"))

    assert session_id
    assert script["name"] == "手机录制"
    assert [step["action"] for step in script["steps"] if step["action"] != "wait"] == [
        "tap", "press"
    ]



def test_android_backend_passes_euclidean_color_mode_and_extended_tolerance():
    bridge = ready_bridge()
    fingerprint = "1" * 64
    bridge.find_color.return_value = json.dumps(
        {
            "status": "completed",
            "width": 1080,
            "height": 2400,
            "count": 0,
            "image_sha256": fingerprint,
            "matches": [],
        }
    )
    backend = AndroidRuntimeBackend(bridge)

    assert backend.find_color((10, 20, 30), tolerance=300, mode="euclidean") == []
    bridge.find_color.assert_called_once_with(
        "android-local", 10, 20, 30, 300, 100, -1, -1, -1, -1, "euclidean"
    )


def test_android_backend_passes_multiscale_template_options():
    bridge = ready_bridge()
    fingerprint = "2" * 64
    template = png_fixture()
    bridge.find_image.return_value = json.dumps(
        {
            "status": "completed",
            "width": 1080,
            "height": 2400,
            "count": 0,
            "image_sha256": fingerprint,
            "matches": [],
        }
    )
    backend = AndroidRuntimeBackend(bridge)

    assert backend.find_image(template, scales=(0.8, 1.0, 1.2)) == []
    bridge.find_image.assert_called_once_with(
        "android-local", template, 0.90, 20, -1, -1, -1, -1, [0.8, 1.0, 1.2]
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": "unknown"},
        {"mode": "euclidean", "tolerance": 443},
        {"mode": "channel", "tolerance": 256},
    ],
)
def test_android_backend_rejects_invalid_color_mode_options(kwargs):
    backend = AndroidRuntimeBackend(ready_bridge())
    with unittest.TestCase().assertRaises(ValueError):
        backend.find_color((0, 0, 0), **kwargs)


@pytest.mark.parametrize("scales", [(), (0.1,), (4.1,), (float("nan"),), (True,), [1.0]])
def test_android_backend_rejects_invalid_multiscale_options(scales):
    backend = AndroidRuntimeBackend(ready_bridge())
    with unittest.TestCase().assertRaises(ValueError):
        backend.find_image(png_fixture(), scales=scales)


@pytest.mark.parametrize("operation", ["find_color", "find_image"])
def test_android_backend_rejects_non_hex_vision_fingerprints(operation):
    bridge = ready_bridge()
    payload = {
        "status": "completed",
        "width": 1080,
        "height": 2400,
        "count": 0,
        "image_sha256": "g" * 64,
        "matches": [],
    }
    if operation == "find_color":
        bridge.find_color.return_value = json.dumps(payload)
    else:
        bridge.find_image.return_value = json.dumps(payload)
    backend = AndroidRuntimeBackend(bridge)

    with unittest.TestCase().assertRaisesRegex(ValueError, "截图指纹"):
        if operation == "find_color":
            backend.find_color((0, 0, 0))
        else:
            backend.find_image(png_fixture())


@pytest.mark.parametrize("operation", ["find_color", "find_image"])
def test_android_backend_rejects_vision_results_with_mismatched_screen_size(operation):
    bridge = ready_bridge()
    bridge.find_color.return_value = json.dumps({
        "status": "completed", "width": 2400, "height": 1080,
        "count": 0, "image_sha256": "a" * 64, "matches": [],
    })
    bridge.find_image.return_value = json.dumps({
        "status": "completed", "width": 2400, "height": 1080,
        "count": 0, "image_sha256": "a" * 64, "matches": [],
    })
    backend = AndroidRuntimeBackend(bridge)

    with unittest.TestCase().assertRaisesRegex(ValueError, "尺寸与设备"):
        if operation == "find_color":
            backend.find_color((0, 0, 0))
        else:
            backend.find_image(png_fixture())


@pytest.mark.parametrize("operation", ["find_color", "find_image"])
def test_android_backend_rejects_vision_result_count_above_requested_limit(operation):
    bridge = ready_bridge()
    payload = {
        "status": "completed", "width": 1080, "height": 2400,
        "count": 2, "image_sha256": "b" * 64,
        "matches": [
            {"x": 1, "y": 1, "r": 0, "g": 0, "b": 0},
            {"x": 2, "y": 2, "r": 0, "g": 0, "b": 0},
        ],
    }
    bridge.find_color.return_value = json.dumps(payload)
    bridge.find_image.return_value = json.dumps(payload)
    backend = AndroidRuntimeBackend(bridge)

    with unittest.TestCase().assertRaisesRegex(ValueError, "无效结果"):
        if operation == "find_color":
            backend.find_color((0, 0, 0), max_results=1)
        else:
            backend.find_image(png_fixture(), max_results=1)


def test_android_backend_rejects_header_only_screenshot():
    bridge = ready_bridge()
    bridge.screenshot.return_value = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    backend = AndroidRuntimeBackend(bridge)

    with pytest.raises(ValueError, match="完整有效"):
        backend.screenshot()


def test_android_backend_rejects_header_only_image_template_before_bridge_call():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)

    with pytest.raises(ValueError, match="完整有效"):
        backend.find_image(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    bridge.find_image.assert_not_called()



def test_android_backend_rejects_scalar_keycode_bridge_response():
    bridge = ready_bridge()
    bridge.supported_keycodes.return_value = "KEYCODE_HOME"

    with pytest.raises(TypeError, match="字符串序列"):
        Phone.from_backend(AndroidRuntimeBackend(bridge)).supported_keycodes()


def test_android_backend_reports_replace_focused_text_semantics():
    phone = Phone.from_backend(AndroidRuntimeBackend(ready_bridge()))

    assert phone.text_input_semantics() == "replace_focused_text"


def test_android_text_semantics_query_does_not_read_or_mutate_focused_field():
    bridge = ready_bridge()
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))

    assert phone.text_input_semantics() == "replace_focused_text"
    bridge.text.assert_not_called()


def test_android_backend_rejects_unsupported_key_before_bridge_call():
    bridge = ready_bridge()
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))

    with pytest.raises(ValueError, match="不支持按键 ENTER") as error:
        phone.press("ENTER")

    assert "KEYCODE_HOME" in str(error.value)
    bridge.press.assert_not_called()


@pytest.mark.parametrize("keycode", ["BACK", "KEYCODE_BACK", "home", "KEYCODE_HOME"])
def test_android_backend_accepts_supported_keycode_and_short_alias(keycode):
    bridge = ready_bridge()
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))

    phone.press(keycode)

    bridge.press.assert_called_once_with("android-local", keycode)


def test_android_backend_without_keycode_discovery_keeps_legacy_passthrough():
    bridge = ready_bridge()
    bridge.supported_keycodes = None
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))

    phone.press("ENTER")

    bridge.press.assert_called_once_with("android-local", "ENTER")


def test_interrupted_recording_review_keeps_prior_actions_until_exact_acknowledgement():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)
    phone = Phone.from_backend(backend)
    session_id = backend.start_recording()
    phone.tap(10, 20)
    bridge.screen_size.side_effect = [(1080, 2400), (2400, 1080)]
    phone.tap(30, 40)
    bridge.screen_size.side_effect = None
    assert backend.recorder.state == "stopped"
    with pytest.raises(RuntimeError, match="人工复核"):
        phone.stop_recording_json()
    with pytest.raises(RuntimeError, match="尚待确认"):
        backend.start_recording()

    report = backend.stop_recording_report("部分录制")
    assert report.session_id == session_id and report.stop_reason is not None
    assert backend.stop_recording_report("不同名称") == report
    steps = [step for step in json.loads(report.script_json)["steps"] if step["action"] != "wait"]
    assert steps == [{"action": "tap", "params": {"x": 10, "y": 20}}]
    with pytest.raises(RuntimeError, match="身份已变化"):
        backend.acknowledge_recording_report("not-current")
    assert backend.stop_recording_report() == report
    assert bridge.tap.call_count == 2  # review must not dispatch anything
    backend.acknowledge_recording_report(session_id)
    assert backend.start_recording() != session_id


def test_normal_recording_report_is_not_replaced_until_confirmed():
    backend = AndroidRuntimeBackend(ready_bridge())
    session_id = backend.start_recording()
    report = backend.stop_recording_report("正常录制")
    assert report.stop_reason is None
    with pytest.raises(RuntimeError, match="尚待确认"):
        backend.start_recording()
    assert backend.stop_recording_report() == report
    backend.acknowledge_recording_report(session_id)
    with pytest.raises(RuntimeError, match="没有可查看"):
        backend.stop_recording_report()
    backend.start_recording()
    assert json.loads(backend.stop_recording_json())["steps"] == []


@pytest.mark.parametrize("dimensions", [{1080: 2400, 2400: 1080}, {1080, 2400}, b"ab"])
def test_native_screen_dimensions_reject_unordered_or_byte_iterables(dimensions):
    bridge = Mock()
    bridge.screen_size.return_value = dimensions
    with pytest.raises(TypeError, match="整数序列"):
        AndroidRuntimeBackend(bridge).screen_size()


def test_native_screen_dimensions_consume_at_most_three_values():
    bridge = Mock()
    consumed = []

    def oversized():
        for value in (1080, 2400, 99):
            consumed.append(value)
            yield value
        raise AssertionError("must not consume a fourth dimension")

    bridge.screen_size.return_value = oversized()
    with pytest.raises(TypeError, match="整数序列"):
        AndroidRuntimeBackend(bridge).screen_size()
    assert consumed == [1080, 2400, 99]
    bridge.screen_size.return_value = iter([1080, 2400])
    assert AndroidRuntimeBackend(bridge).screen_size() == ScreenSize(1080, 2400)


def test_native_keycodes_supports_ordered_java_like_iterable_but_rejects_overrun():
    bridge = Mock()

    class ListProxy:
        def __iter__(self):
            return iter(["KEYCODE_HOME", "back"])

    bridge.supported_keycodes.return_value = ListProxy()
    assert AndroidRuntimeBackend(bridge).supported_keycodes() == ("KEYCODE_HOME", "BACK")
    consumed = []

    def too_many():
        for index in range(513):
            consumed.append(index)
            yield f"KEYCODE_{index}"
        raise AssertionError("must not consume beyond ability limit")

    bridge.supported_keycodes.return_value = too_many()
    with pytest.raises(TypeError, match="数量超过"):
        AndroidRuntimeBackend(bridge).supported_keycodes()
    assert len(consumed) == 513


def test_bound_android_bridge_requires_exact_native_receipt_and_does_not_fallback():
    from mobibot.errors import ScreenCaptureError

    bridge = ready_bridge()
    bridge.supports_screen_bound_gestures.return_value = True
    bridge.tap_at_screen_size.return_value = True
    bridge.swipe_at_screen_size.return_value = True
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    size = ScreenSize(1080, 2400)
    phone.tap_at_screen_size(10, 20, size)
    bridge.tap_at_screen_size.assert_called_once_with("android-local", 10, 20, 1080, 2400)
    phone.swipe_at_screen_size(10, 20, 30, 40, size, duration=0.5)
    bridge.swipe_at_screen_size.assert_called_once_with(
        "android-local", 10, 20, 30, 40, 500, 1080, 2400,
    )
    bridge.tap.assert_not_called()
    bridge.swipe.assert_not_called()
    bridge.tap_at_screen_size.return_value = False
    with pytest.raises(ScreenCaptureError, match="尺寸已改变"):
        phone.tap_at_screen_size(10, 20, size)
    bridge.tap.assert_not_called()
    bridge.tap_at_screen_size.return_value = "true"
    with pytest.raises(RuntimeError, match="结果未知"):
        phone.tap_at_screen_size(10, 20, size)
    bridge.tap.assert_not_called()


def test_native_bound_gesture_cancellation_after_discovery_prevents_dispatch():
    from mobibot.errors import ScriptCancelledError

    bridge = ready_bridge()
    cancelled = False

    def discover(_serial):
        nonlocal cancelled
        cancelled = True
        return True

    bridge.supports_screen_bound_gestures.side_effect = discover
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    with pytest.raises(ScriptCancelledError):
        phone.tap_at_screen_size(10, 20, ScreenSize(1080, 2400),
                                 should_cancel=lambda: cancelled)
    bridge.tap_at_screen_size.assert_not_called()
    bridge.tap.assert_not_called()


def test_legacy_bridge_size_fallback_does_not_coerce_capability():
    bridge = ready_bridge()
    bridge.supports_screen_bound_gestures.return_value = "true"
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    phone.tap_at_screen_size(10, 20, ScreenSize(1080, 2400))
    bridge.tap.assert_called_once_with("android-local", 10, 20)
    bridge.tap_at_screen_size.assert_not_called()


def test_native_bound_double_tap_reports_partial_if_second_preflight_rejects(monkeypatch):
    import time

    from mobibot.errors import ScreenCaptureError

    bridge = ready_bridge()
    bridge.supports_screen_bound_gestures.return_value = True
    bridge.tap_at_screen_size.return_value = False
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    monkeypatch.setattr(time, "sleep", lambda _: None)
    with pytest.raises(ScreenCaptureError, match="第一次点击可能已产生"):
        phone.double_tap(10, 20)
    bridge.tap.assert_called_once_with("android-local", 10, 20)
    bridge.tap_at_screen_size.assert_called_once()



def test_native_bound_recording_retains_dispatch_display_not_later_rotation():
    bridge = ready_bridge()
    bridge.supports_screen_bound_gestures.return_value = True
    backend = AndroidRuntimeBackend(bridge)
    phone = Phone.from_backend(backend)
    backend.start_recording()

    def dispatch(*args):
        bridge.screen_size.return_value = (2400, 1080)
        return True

    bridge.tap_at_screen_size.side_effect = dispatch
    phone.tap_at_screen_size(10, 20, ScreenSize(1080, 2400))
    snapshot = backend.stop_recording()
    assert len(snapshot.events) == 1
    event = snapshot.events[0]
    assert (event.screen_width, event.screen_height) == (1080, 2400)
    assert dict(event.params) == {"x": 10, "y": 20}


@pytest.mark.parametrize("operation", ["ocr", "color", "image"])
@pytest.mark.parametrize("ambiguity", ["duplicate", "nonfinite", "oversize"])
def test_native_visual_json_must_be_unambiguous_and_bounded(operation, ambiguity):
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)
    if operation == "ocr":
        row = '{"text":"继续","x":12,"y":34,"width":10,"height":12}'
        root = '{"status":"recognized","language":"zh","items":[' + row + ']'
        method = bridge.recognize_text
        invoke = backend.recognize_text
    elif operation == "color":
        row = '{"x":12,"y":34,"r":255,"g":0,"b":0}'
        root = '{"status":"completed","matches":[' + row + ']'
        method = bridge.find_color
        invoke = partial(backend.find_color, (255, 0, 0))
    else:
        row = '{"x":12,"y":34,"width":10,"height":12,"score":0.98}'
        root = '{"status":"completed","matches":[' + row + ']'
        method = bridge.find_image
        invoke = partial(backend.find_image, png_fixture())
    root += ',"width":1080,"height":2400,"count":1,"image_sha256":"' + "a" * 64 + '"'
    method.return_value = root + "}"
    assert len(invoke()) == 1
    if ambiguity == "duplicate":
        invalid = root.replace('"x":12', '"x":9999,"x":12') + "}"
    elif ambiguity == "nonfinite":
        invalid = root + ',"unused":1e999}'
    else:
        invalid = root + ',"unused":"' + "a" * (4 * 1024 * 1024) + '"}'
    method.return_value = invalid
    with pytest.raises(ValueError, match="无效 JSON"):
        invoke()


def test_android_native_ocr_preserves_monotonic_capture_timestamp():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps({
        "status": "recognized", "language": "zh", "width": 1080, "height": 2400,
        "count": 1, "image_sha256": "a" * 64, "captured_at": 123.456,
        "items": [{"text": "登录", "x": 12, "y": 34, "width": 10, "height": 12}],
    })
    matches = AndroidRuntimeBackend(bridge).recognize_text()
    assert matches == [
        TextMatch("登录", 12, 34, 10, 12, None, "a" * 64, None, 123.456)
    ]


def test_android_native_ocr_legacy_response_keeps_capture_timestamp_optional():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps({
        "status": "recognized", "language": "zh", "width": 1080, "height": 2400,
        "count": 1, "image_sha256": "a" * 64,
        "items": [{"text": "登录", "x": 12, "y": 34, "width": 10, "height": 12}],
    })
    match = AndroidRuntimeBackend(bridge).recognize_text()[0]
    assert match.captured_at is None
    assert match.frame_sequence is None


@pytest.mark.parametrize("captured_at", [True, -1, "123.4"])
def test_android_native_ocr_rejects_invalid_capture_timestamp(captured_at):
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps({
        "status": "recognized", "language": "zh", "width": 1080, "height": 2400,
        "count": 1, "image_sha256": "a" * 64, "captured_at": captured_at,
        "items": [{"text": "登录", "x": 12, "y": 34, "width": 10, "height": 12}],
    })
    with pytest.raises(ValueError, match="采集时间戳"):
        AndroidRuntimeBackend(bridge).recognize_text()


def test_android_native_ocr_rejects_nonfinite_capture_timestamp_json():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = (
        '{"status":"recognized","language":"zh","width":1080,"height":2400,'
        '"count":1,"image_sha256":"' + "a" * 64 + '","captured_at":1e999,'
        '"items":[{"text":"登录","x":12,"y":34,"width":10,"height":12}]}'
    )
    with pytest.raises(ValueError, match="无效 JSON"):
        AndroidRuntimeBackend(bridge).recognize_text()


def test_native_ocr_rejects_invalid_unicode_before_returning_text():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps({
        "status": "recognized", "language": "zh", "width": 1080, "height": 2400,
        "count": 1, "image_sha256": "a" * 64,
        "items": [{"text": "\ud800", "x": 12, "y": 34, "width": 10, "height": 12}],
    })
    with pytest.raises(ValueError, match="文字记录无效"):
        AndroidRuntimeBackend(bridge).recognize_text()


def test_android_native_java_byte_array_screenshot_preserves_signed_bytes(monkeypatch):
    import sys
    from array import array
    from types import SimpleNamespace

    class JavaByteArray(array):
        pass

    java_byte = object()
    monkeypatch.setitem(sys.modules, "java", SimpleNamespace(
        jbyte=java_byte, jarray=lambda kind: JavaByteArray if kind is java_byte else None,
    ))
    payload = png_fixture()
    native = JavaByteArray("b", [x if x < 128 else x - 256 for x in payload])
    assert not isinstance(native, bytes)
    bridge = ready_bridge()
    bridge.screenshot.return_value = native
    assert AndroidRuntimeBackend(bridge).screenshot() == payload
    bridge.screenshot.return_value = list(native)
    with pytest.raises(TypeError):
        AndroidRuntimeBackend(bridge).screenshot()


def test_android_native_bridge_rejects_oversized_java_bytes_before_snapshot(monkeypatch):
    import sys
    from types import SimpleNamespace

    from mobibot.android_backend import _android_bridge_bytes

    class JavaByteArray:
        def __len__(self):
            return 5

        def __bytes__(self):
            raise AssertionError("must not copy an oversized Java array")

    monkeypatch.setitem(sys.modules, "java", SimpleNamespace(
        jbyte=object(), jarray=lambda kind: JavaByteArray,
    ))
    with pytest.raises(ValueError, match="字节上限"):
        _android_bridge_bytes(JavaByteArray(), max_bytes=4, label="测试")


@pytest.mark.parametrize("flag", [True, 1, "false"])
def test_android_backend_rejects_inconsistent_ocr_truncation(flag):
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps({
        "status": "recognized", "language": "zh", "width": 1080, "height": 2400,
        "count": 1, "image_sha256": "c" * 64, "truncated": flag,
        "items": [{"text": "登录", "x": 20, "y": 30, "width": 80, "height": 40}],
    })
    with pytest.raises(ValueError, match="截断标记"):
        AndroidRuntimeBackend(bridge).recognize_text(max_results=2)


def test_android_backend_rejects_truncated_response_filtered_by_wrong_region():
    bridge = ready_bridge()
    bridge.recognize_text.return_value = json.dumps({
        "status": "recognized", "language": "zh", "width": 1080, "height": 2400,
        "count": 2, "image_sha256": "c" * 64, "truncated": True,
        "items": [
            {"text": "区域内", "x": 20, "y": 30, "width": 10, "height": 10},
            {"text": "区域外", "x": 200, "y": 300, "width": 10, "height": 10},
        ],
    })
    with pytest.raises(ValueError, match="无法确认完整性"):
        AndroidRuntimeBackend(bridge).recognize_text(
            region=(0, 0, 100, 100), max_results=2,
        )


@pytest.mark.parametrize("fmt", ["JPEG", "BMP", "WEBP"])
def test_android_backend_passes_original_static_template_bytes(fmt):
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (4, 3), "red").save(buffer, fmt)
    raw = buffer.getvalue()
    bridge = ready_bridge()
    bridge.find_image.return_value = json.dumps({
        "status": "completed", "width": 1080, "height": 2400,
        "count": 0, "image_sha256": "c" * 64, "matches": [],
    })
    assert AndroidRuntimeBackend(bridge).find_image(raw) == []
    assert bridge.find_image.call_args.args[1] == raw
    with pytest.raises(ValueError):
        AndroidRuntimeBackend(bridge).find_image(raw[:-1])
