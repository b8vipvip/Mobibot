import shlex
from unittest.mock import Mock

import pytest
from mobibot.device import Phone
from mobibot.errors import (
    AppNotFoundError,
    DeviceInfoError,
    DeviceNotFoundError,
    ScreenCaptureError,
)
from mobibot.models import DeviceInfo, DeviceState, ScreenSize


def ready_adb():
    adb = Mock()
    adb.list_devices.return_value = [
        DeviceInfo(serial="phone-1", state=DeviceState.DEVICE)
    ]
    adb.get_screen_size.return_value = ScreenSize(1080, 2400)
    return adb


def test_phone_tap_calls_adb():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    phone.tap(120, 340)
    adb.shell.assert_called_with("phone-1", "input", "tap", "120", "340")


def test_phone_double_tap_dispatches_two_taps_with_configured_interval(monkeypatch):
    from mobibot import device as device_module

    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    sleeps = []
    monkeypatch.setattr(device_module.time, "sleep", sleeps.append)

    phone.double_tap(120, 340, interval=0.2)

    assert [call.args for call in adb.shell.call_args_list] == [
        ("phone-1", "input", "tap", "120", "340"),
        ("phone-1", "input", "tap", "120", "340"),
    ]
    assert sleeps == [0.2]


@pytest.mark.parametrize("interval", [0.049, 1.001, True, float("nan"), float("inf")])
def test_phone_double_tap_rejects_invalid_interval(interval):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises((TypeError, ValueError)):
        phone.double_tap(120, 340, interval=interval)


def test_phone_swipe_converts_seconds_to_milliseconds():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    phone.swipe(1, 2, 30, 40, duration=0.45)
    adb.shell.assert_called_with(
        "phone-1", "input", "swipe", "1", "2", "30", "40", "450"
    )


def test_phone_rejects_unavailable_device():
    adb = Mock()
    adb.list_devices.return_value = []
    with pytest.raises(DeviceNotFoundError):
        Phone(adb, "missing")


def test_phone_rejects_negative_coordinates():
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises(ValueError):
        phone.tap(-1, 2)


def test_screen_size_uses_current_orientation_from_adb_client():
    from mobibot.models import ScreenSize

    adb = ready_adb()
    adb.get_screen_size.return_value = ScreenSize(2400, 1080)
    phone = Phone(adb, "phone-1")

    size = phone.screen_size()

    assert (size.width, size.height) == (2400, 1080)
    assert size.is_landscape
    adb.get_screen_size.assert_called_once_with("phone-1")


def test_screen_size_propagates_adb_display_size_errors():
    adb = ready_adb()
    adb.get_screen_size.side_effect = DeviceInfoError("无法解析设备当前屏幕尺寸")
    phone = Phone(adb, "phone-1")

    with pytest.raises(DeviceInfoError, match="无法解析"):
        phone.screen_size()


def test_is_app_installed_returns_true_for_package_path():
    adb = ready_adb()
    adb.shell.return_value = "package:/data/app/example/base.apk"
    phone = Phone(adb, "phone-1")

    assert phone.is_app_installed("com.example.demo")
    adb.shell.assert_called_with("phone-1", "pm", "path", "com.example.demo")


def test_is_app_installed_returns_false_for_missing_package():
    adb = ready_adb()
    adb.shell.return_value = ""
    phone = Phone(adb, "phone-1")

    assert not phone.is_app_installed("com.example.missing")


def test_launch_app_checks_installation_before_launching():
    adb = ready_adb()
    adb.shell.side_effect = ["package:/data/app/example/base.apk", "Events injected: 1"]
    phone = Phone(adb, "phone-1")

    result = phone.launch_app("com.example.demo")

    assert result == "Events injected: 1"
    assert adb.shell.call_args_list[1].args == (
        "phone-1",
        "monkey",
        "-p",
        "com.example.demo",
        "-c",
        "android.intent.category.LAUNCHER",
        "1",
    )


def test_stop_app_uses_force_stop_without_clearing_data():
    adb = ready_adb()
    adb.shell.return_value = "package:/data/app/example/base.apk"
    phone = Phone(adb, "phone-1")

    phone.stop_app("com.example.demo")

    assert adb.shell.call_args_list[1].args == (
        "phone-1", "am", "force-stop", "com.example.demo"
    )


def test_app_lifecycle_rejects_missing_package():
    adb = ready_adb()
    adb.shell.return_value = ""
    phone = Phone(adb, "phone-1")

    with pytest.raises(AppNotFoundError):
        phone.launch_app("com.example.missing")


@pytest.mark.parametrize("package_name", ["", "com..demo", "com.demo;id", "com.demo && id"])
def test_app_lifecycle_rejects_invalid_package_name(package_name):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises(ValueError, match="包名"):
        phone.is_app_installed(package_name)



def png_header(width: int, height: int) -> bytes:
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    scanline = b"\x00" + b"\x00" * (width * 3)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(scanline * height))
        + chunk(b"IEND", b"")
    )

def test_iter_screenshots_yields_frames_with_dimensions_and_sequence():
    adb = ready_adb()
    adb.screenshot.return_value = png_header(1080, 2400)
    phone = Phone(adb, "phone-1")

    frames = list(phone.iter_screenshots(fps=30, max_frames=2))

    assert [frame.sequence for frame in frames] == [1, 2]
    assert [(frame.width, frame.height) for frame in frames] == [
        (1080, 2400),
        (1080, 2400),
    ]
    assert all(frame.png == png_header(1080, 2400) for frame in frames)
    assert all(frame.captured_at > 0 for frame in frames)
    assert adb.screenshot.call_count == 2


def test_iter_screenshots_rejects_invalid_png_header():
    adb = ready_adb()
    adb.screenshot.return_value = b"\x89PNG\r\n\x1a\nnot-an-ihdr"
    phone = Phone(adb, "phone-1")

    with pytest.raises(ScreenCaptureError, match="PNG 图像不完整或无效"):
        next(phone.iter_screenshots(max_frames=1))


@pytest.mark.parametrize("fps", [0, -1, 31, float("inf"), float("nan")])
def test_iter_screenshots_rejects_invalid_frame_rate(fps):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises(ValueError, match="帧率"):
        next(phone.iter_screenshots(fps=fps, max_frames=1))


@pytest.mark.parametrize("max_frames", [0, -1, True, 1.5])
def test_iter_screenshots_rejects_invalid_frame_limit(max_frames):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises(ValueError, match="最大帧数"):
        next(phone.iter_screenshots(max_frames=max_frames))


def test_phone_long_press_uses_same_point_with_requested_duration():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")

    phone.long_press(120, 340, duration=1.25)

    adb.shell.assert_called_with(
        "phone-1", "input", "swipe", "120", "340", "120", "340", "1250"
    )


def test_phone_drag_uses_swipe_with_requested_duration():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")

    phone.drag(10, 20, 300, 400, duration=0.75)

    adb.shell.assert_called_with(
        "phone-1", "input", "swipe", "10", "20", "300", "400", "750"
    )


@pytest.mark.parametrize("point", [(True, 1), (1, False), (1.5, 2), ("1", 2)])
def test_phone_swipe_rejects_non_integer_coordinates(point):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises(TypeError, match="整数"):
        phone.swipe(point[0], point[1], 3, 4)


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan"), True])
def test_phone_swipe_rejects_invalid_duration(duration):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises((TypeError, ValueError)):
        phone.swipe(1, 2, 3, 4, duration=duration)


@pytest.mark.parametrize("duration", [0, -1, float("inf"), float("nan"), True])
def test_phone_long_press_rejects_invalid_duration(duration):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises((TypeError, ValueError)):
        phone.long_press(1, 2, duration=duration)


def test_phone_from_backend_uses_platform_backend_without_adb() -> None:
    from mobibot.device import Phone
    from mobibot.models import ScreenSize

    class NativeBackend:
        serial = "android-local"

        def __init__(self):
            self.calls = []

        def ensure_ready(self):
            self.calls.append(("ready",))

        def tap(self, x, y):
            self.calls.append(("tap", x, y))

        def swipe(self, x1, y1, x2, y2, duration_ms):
            self.calls.append(("swipe", x1, y1, x2, y2, duration_ms))

        def press(self, keycode):
            self.calls.append(("press", keycode))

        def text(self, value):
            self.calls.append(("text", value))

        def screenshot(self):
            self.calls.append(("screenshot",))
            return b"png"

        def screen_size(self):
            self.calls.append(("screen_size",))
            return ScreenSize(1080, 2400)

        def is_app_installed(self, package_name):
            self.calls.append(("is_app_installed", package_name))
            return True

        def launch_app(self, package_name):
            self.calls.append(("launch_app", package_name))
            return "launched"

        def stop_app(self, package_name):
            self.calls.append(("stop_app", package_name))

    backend = NativeBackend()
    phone = Phone.from_backend(backend)

    assert phone.capabilities()["tap"] is True
    assert phone.capabilities()["stop_app"] is True
    assert phone.capabilities()["recording"] is False
    assert phone.capabilities()["native_ocr"] is False

    phone.tap(12, 34)
    phone.swipe(1, 2, 3, 4, duration=0.25)
    phone.long_press(10, 20, duration=1.2)
    phone.press("KEYCODE_HOME")
    phone.text("你好 世界")
    assert phone.screenshot() == b"png"
    assert phone.screen_size() == ScreenSize(1080, 2400)
    assert phone.is_app_installed("com.example.demo")
    assert phone.launch_app("com.example.demo") == "launched"
    phone.stop_app("com.example.demo")

    assert phone.adb is None
    assert backend.calls == [
        ("ready",),
        ("screen_size",),
        ("tap", 12, 34),
        ("screen_size",),
        ("swipe", 1, 2, 3, 4, 250),
        ("screen_size",),
        ("swipe", 10, 20, 10, 20, 1200),
        ("press", "KEYCODE_HOME"),
        ("text", "你好 世界"),
        ("screenshot",),
        ("screen_size",),
        ("is_app_installed", "com.example.demo"),
        ("is_app_installed", "com.example.demo"),
        ("launch_app", "com.example.demo"),
        ("is_app_installed", "com.example.demo"),
        ("stop_app", "com.example.demo"),
    ]



def test_phone_supported_keycodes_adb_backend_does_not_claim_closed_set():
    assert Phone(ready_adb(), "phone-1").supported_keycodes() is None


def test_phone_supported_keycodes_validates_backend_contract():
    class Backend:
        serial = "test"
        def ensure_ready(self): pass
        def supported_keycodes(self): return ["KEYCODE_HOME", "KEYCODE_BACK"]
    assert Phone.from_backend(Backend()).supported_keycodes() == frozenset(
        {"KEYCODE_HOME", "KEYCODE_BACK"}
    )


@pytest.mark.parametrize(
    "values",
    [["HOME", "HOME"], ["HOME", 1], "HOME", ["bad key"], ["HOME", "home"]],
)
def test_phone_supported_keycodes_rejects_invalid_backend_values(values):
    class Backend:
        serial = "test"
        def ensure_ready(self): pass
        def supported_keycodes(self): return values
    with pytest.raises(TypeError, match="按键能力"):
        Phone.from_backend(Backend()).supported_keycodes()


def test_phone_capabilities_report_adb_backend_features():
    phone = Phone(ready_adb(), "phone-1")

    capabilities = phone.capabilities()

    assert capabilities["tap"] is True
    assert capabilities["stop_app"] is True
    assert capabilities["recording"] is False
    assert capabilities["native_ocr"] is False
    capabilities["stop_app"] = False
    assert phone.capabilities()["stop_app"] is True


@pytest.mark.parametrize("duration", [10.001, 10.5, 60])
def test_phone_swipe_rejects_duration_above_android_gesture_limit(duration):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises(ValueError, match="不能超过 10 秒"):
        phone.swipe(1, 2, 3, 4, duration=duration)


@pytest.mark.parametrize("duration", [10.001, 10.5, 60])
def test_phone_long_press_rejects_duration_above_android_gesture_limit(duration):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises(ValueError, match="不能超过 10 秒"):
        phone.long_press(1, 2, duration=duration)


def test_phone_swipe_accepts_exact_android_gesture_duration_limit():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    phone.swipe(1, 2, 3, 4, duration=10.0)
    adb.shell.assert_called_with(
        "phone-1", "input", "swipe", "1", "2", "3", "4", "10000"
    )


def test_phone_long_press_accepts_exact_android_gesture_duration_limit():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    phone.long_press(1, 2, duration=10.0)
    adb.shell.assert_called_with(
        "phone-1", "input", "swipe", "1", "2", "1", "2", "10000"
    )


@pytest.mark.parametrize("duration", [10.001, 10.5, 60])
def test_phone_drag_rejects_duration_above_android_gesture_limit(duration):
    phone = Phone(ready_adb(), "phone-1")
    with pytest.raises(ValueError, match="不能超过 10 秒"):
        phone.drag(1, 2, 3, 4, duration=duration)


@pytest.mark.parametrize("point", [(1080, 0), (0, 2400), (1080, 2400)])
def test_phone_tap_rejects_coordinates_outside_current_screen(point):
    adb = ready_adb()
    phone = Phone(adb, "phone-1")

    with pytest.raises(ValueError, match="超出当前屏幕范围"):
        phone.tap(*point)

    adb.shell.assert_not_called()
    adb.get_screen_size.assert_called_once_with("phone-1")


@pytest.mark.parametrize("point", [(0, 0), (1079, 2399)])
def test_phone_tap_accepts_coordinates_on_screen_edges(point):
    adb = ready_adb()
    phone = Phone(adb, "phone-1")

    phone.tap(*point)

    adb.shell.assert_called_once_with(
        "phone-1", "input", "tap", str(point[0]), str(point[1])
    )
    adb.get_screen_size.assert_called_once_with("phone-1")


def test_phone_swipe_checks_both_endpoints_against_one_screen_measurement():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")

    with pytest.raises(ValueError, match="超出当前屏幕范围"):
        phone.swipe(10, 10, 1080, 100)

    adb.get_screen_size.assert_called_once_with("phone-1")
    adb.shell.assert_not_called()


def test_phone_uses_fresh_screen_dimensions_after_rotation():
    adb = ready_adb()
    adb.get_screen_size.side_effect = [
        ScreenSize(1080, 2400),
        ScreenSize(2400, 1080),
        ScreenSize(2400, 1080),
    ]
    phone = Phone(adb, "phone-1")

    phone.tap(1000, 2300)
    phone.tap(2300, 1000)

    assert adb.get_screen_size.call_count == 2
    assert adb.shell.call_count == 2
    with pytest.raises(ValueError, match="超出当前屏幕范围"):
        phone.tap(1000, 2000)


def test_phone_rejects_invalid_screen_dimensions_from_backend():
    adb = ready_adb()
    adb.get_screen_size.return_value = (1080, 2400)
    phone = Phone(adb, "phone-1")

    with pytest.raises(TypeError, match="ScreenSize"):
        phone.tap(1, 1)


@pytest.mark.parametrize("keycode", [None, 1, True, [], {}])
def test_phone_press_rejects_non_string_keycodes(keycode):
    phone = Phone(ready_adb(), "phone-1")

    with pytest.raises(TypeError, match="按键名称必须是字符串"):
        phone.press(keycode)


@pytest.mark.parametrize("keycode", ["", "_HOME", "KEYCODE HOME", "HOME;id"])
def test_phone_press_rejects_malformed_keycode_names(keycode):
    phone = Phone(ready_adb(), "phone-1")

    with pytest.raises(ValueError, match="按键名称格式"):
        phone.press(keycode)


def test_phone_reports_adb_text_input_semantics_without_reading_field_content():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")

    assert phone.text_input_semantics() == "insert_at_cursor"
    adb.shell.assert_not_called()


def test_phone_returns_none_when_legacy_backend_does_not_declare_text_semantics():
    class LegacyBackend:
        serial = "legacy"
        def ensure_ready(self): pass
        def text(self, value): pass

    phone = Phone.from_backend(LegacyBackend())
    assert phone.text_input_semantics() is None


@pytest.mark.parametrize("semantics", [123, [], "append_or_replace"])
def test_phone_rejects_unknown_backend_text_input_semantics(semantics):
    phone = Phone(ready_adb(), "phone-1")
    phone.backend.text_input_semantics = lambda: semantics

    with pytest.raises(TypeError, match="文本输入语义"):
        phone.text_input_semantics()


def test_iter_screenshots_skips_stale_frame_and_recovers_after_rotation(monkeypatch):
    from mobibot import device as device_module

    adb = ready_adb()
    adb.screenshot.side_effect = [
        png_header(720, 1600),
        png_header(2400, 1080),
    ]
    # The capture surface returns one old portrait frame after rotation.
    adb.get_screen_size.return_value = ScreenSize(2400, 1080)
    monkeypatch.setattr(device_module.time, "sleep", lambda _delay: None)
    phone = Phone(adb, "phone-1")

    frame = next(phone.iter_screenshots(max_frames=1))

    assert (frame.width, frame.height) == (2400, 1080)
    assert adb.screenshot.call_count == 2


def test_iter_screenshots_fails_after_repeated_stale_display_frames(monkeypatch):
    from mobibot import device as device_module

    adb = ready_adb()
    adb.screenshot.return_value = png_header(720, 1600)
    adb.get_screen_size.return_value = ScreenSize(2400, 1080)
    monkeypatch.setattr(device_module.time, "sleep", lambda _delay: None)
    phone = Phone(adb, "phone-1")

    with pytest.raises(ScreenCaptureError, match="连续 3 帧"):
        next(phone.iter_screenshots(max_frames=1))

    assert adb.screenshot.call_count == 3


def test_iter_screenshots_accepts_frame_after_display_rotation():
    adb = ready_adb()
    adb.screenshot.return_value = png_header(2400, 1080)
    adb.get_screen_size.return_value = ScreenSize(2400, 1080)
    phone = Phone(adb, "phone-1")

    frame = next(phone.iter_screenshots(max_frames=1))

    assert (frame.width, frame.height) == (2400, 1080)


@pytest.mark.parametrize("value", ["hello world", "a&b!", "a'b", 'a"b', "100% ready", "x/y\\z"])
def test_adb_text_preserves_literal_printable_characters_as_one_remote_argument(value):
    from mobibot.adb_backend import AdbBackend

    adb = ready_adb()
    AdbBackend(adb, "phone-1").text(value)
    target, *remote = adb.shell.call_args.args
    assert target == "phone-1"
    args = shlex.split(" ".join(remote))
    assert args[:2] == ["input", "text"]
    assert len(args) == 3
    assert args[2].replace("%s", " ") == value


@pytest.mark.parametrize("value", ["你好", "hello\nworld", "literal %s", "\x00"])
def test_adb_text_fails_before_any_unsupported_or_ambiguous_input(value):
    from mobibot.adb_backend import AdbBackend

    adb = ready_adb()
    with pytest.raises(ValueError, match="ADB 文本"):
        AdbBackend(adb, "phone-1").text(value)
    adb.shell.assert_not_called()


def test_adb_backend_empty_text_and_invalid_direct_arguments_do_not_send_commands():
    from mobibot.adb_backend import AdbBackend

    adb = ready_adb()
    backend = AdbBackend(adb, "phone-1")
    backend.text("")
    for call in (
        lambda: backend.tap("not a coordinate", 1),
        lambda: backend.swipe(1, 2, 3, 4, "not a duration"),
        lambda: backend.press("invalid key"),
        lambda: backend.is_app_installed("not a package"),
        lambda: backend.launch_app("not a package"),
        lambda: backend.stop_app("not a package"),
    ):
        with pytest.raises(ValueError):
            call()
    adb.shell.assert_not_called()


@pytest.mark.parametrize("second_size", [ScreenSize(2400, 1080), ScreenSize(720, 1600)])
def test_double_tap_rejects_second_dispatch_after_screen_size_change(monkeypatch, second_size):
    from mobibot import device as device_module

    adb = ready_adb()
    adb.get_screen_size.side_effect = [ScreenSize(1080, 2400), second_size]
    phone = Phone(adb, "phone-1")
    monkeypatch.setattr(device_module.time, "sleep", lambda _: None)
    with pytest.raises(ScreenCaptureError, match="第一次点击可能已产生"):
        phone.double_tap(120, 340)
    adb.shell.assert_called_once_with("phone-1", "input", "tap", "120", "340")


def test_double_tap_cancel_during_second_screen_measurement_has_partial_effect(monkeypatch):
    import threading

    from mobibot import device as device_module
    from mobibot.errors import ScriptCancelledError

    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    cancelled = threading.Event()
    results = iter([ScreenSize(1080, 2400), ScreenSize(1080, 2400)])
    def measure(_serial):
        result = next(results)
        if adb.shell.called:
            cancelled.set()
        return result
    adb.get_screen_size.side_effect = measure
    times = iter([0.0, 1.0])
    monkeypatch.setattr(device_module.time, "monotonic", lambda: next(times))
    with pytest.raises(ScriptCancelledError) as error:
        phone.double_tap(120, 340, should_cancel=cancelled.is_set)
    assert error.value.partial_effect_possible is True
    adb.shell.assert_called_once_with("phone-1", "input", "tap", "120", "340")


def test_swipe_at_screen_size_rejects_rotation_even_when_points_still_fit():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    expected = ScreenSize(1080, 2400)
    adb.get_screen_size.return_value = ScreenSize(2400, 1080)
    with pytest.raises(ScreenCaptureError, match="旧坐标滑动"):
        phone.swipe_at_screen_size(1, 2, 30, 40, expected)
    adb.shell.assert_not_called()
    adb.get_screen_size.return_value = expected
    phone.swipe_at_screen_size(1, 2, 30, 40, expected, duration=0.5)
    adb.shell.assert_called_once_with(
        "phone-1", "input", "swipe", "1", "2", "30", "40", "500",
    )


def test_bound_swipe_cancellation_during_screen_query_prevents_dispatch():
    from mobibot.errors import ScriptCancelledError

    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    cancelled = False

    def measure(_serial):
        nonlocal cancelled
        cancelled = True
        return ScreenSize(1080, 2400)

    adb.get_screen_size.side_effect = measure
    with pytest.raises(ScriptCancelledError):
        phone.swipe_at_screen_size(
            1, 2, 30, 40, ScreenSize(1080, 2400),
            should_cancel=lambda: cancelled,
        )
    adb.shell.assert_not_called()


def test_iter_screenshots_validates_each_candidate_once_without_stale_publication(monkeypatch):
    from mobibot import device as device_module
    from mobibot import models

    adb = ready_adb()
    portrait = png_header(20, 40)
    landscape = png_header(40, 20)
    adb.screenshot.side_effect = [portrait, landscape]
    adb.get_screen_size.return_value = ScreenSize(40, 20)
    original = models._validate_png_chunk_stream
    validated = []

    def validate(payload, **kwargs):
        validated.append(payload)
        return original(payload, **kwargs)

    monkeypatch.setattr(models, "_validate_png_chunk_stream", validate)
    monkeypatch.setattr(device_module.time, "sleep", lambda _: None)
    frame = next(Phone(adb, "phone-1").iter_screenshots(max_frames=1))
    assert frame.sequence == 1
    assert frame.png is landscape
    assert (frame.width, frame.height) == (40, 20)
    assert validated == [portrait, landscape]


def test_iter_screenshots_timestamp_reflects_capture_not_later_screen_query(monkeypatch):
    from types import SimpleNamespace

    from mobibot import device as device_module

    adb = ready_adb()
    adb.screenshot.return_value = png_header(20, 40)
    timeline = []

    def capture_time():
        timeline.append("capture")
        return 123.0

    def screen_query(_serial):
        timeline.append("query")
        return ScreenSize(20, 40)

    monkeypatch.setattr(device_module, "time", SimpleNamespace(
        time=capture_time, monotonic=device_module.time.monotonic,
        sleep=device_module.time.sleep,
    ))
    adb.get_screen_size.side_effect = screen_query
    frame = next(Phone(adb, "phone-1").iter_screenshots(max_frames=1))
    assert frame.captured_at == 123.0
    assert timeline == ["capture", "query"]


def test_phone_keycode_capability_rejects_mapping_and_bounds_iterables():
    class Backend:
        serial = "fixture"

        def ensure_ready(self): pass

        def supported_keycodes(self): return self.values

    backend = Backend()
    phone = Phone.from_backend(backend)
    backend.values = {"KEYCODE_BACK": True}
    with pytest.raises(TypeError, match="字符串集合"):
        phone.supported_keycodes()
    consumed = []

    def too_many():
        for index in range(513):
            consumed.append(index)
            yield f"KEYCODE_{index}"
        raise AssertionError("unexpected unbounded consumption")

    backend.values = too_many()
    with pytest.raises(TypeError, match="数量超过"):
        phone.supported_keycodes()
    assert len(consumed) == 513
    backend.values = frozenset({"KEYCODE_HOME", "BACK"})
    assert phone.supported_keycodes() == backend.values


@pytest.mark.parametrize("replace", [False, True])
def test_public_phone_pins_known_transport_before_device_input(replace):
    import subprocess
    from unittest.mock import patch

    from mobibot.adb import AdbClient

    transport = 7
    commands = []
    def response(args, **kwargs):
        nonlocal transport
        commands.append(args)
        if args[-2:] == ["devices", "-l"]:
            payload = (
                f"List of devices attached\nphone-1 device transport_id:{transport}\n"
            ).encode()
        elif args[-3:] == ["shell", "dumpsys", "display"]:
            payload = b"DisplayViewport{displayId=0, logicalFrame=Rect(0, 0 - 1080, 2400)}"
            if replace:
                transport = 8
        else:
            payload = b""
        return subprocess.CompletedProcess(args, 0, payload, b"")
    with patch("mobibot.adb.subprocess.run", side_effect=response):
        source = AdbClient("/usr/bin/adb")
        phone = Phone(source, "phone-1")
        assert phone.adb is phone.backend.adb and phone.adb is not source
        if replace:
            with pytest.raises(DeviceNotFoundError, match="连接失效"):
                phone.tap(1, 2)
        else:
            phone.tap(1, 2)
    operations = [args for args in commands if "shell" in args]
    assert all(args[1:3] == ["-t", "7"] for args in operations)
    taps = [args for args in operations if "tap" in args]
    assert len(taps) == (0 if replace else 1)


def test_public_phone_refuses_to_rebind_previously_confirmed_client():
    import subprocess
    from unittest.mock import patch

    from mobibot.adb import AdbClient

    source = AdbClient("/usr/bin/adb").bound_to(
        DeviceInfo("phone-1", DeviceState.DEVICE, transport_id="7")
    )
    listing = b"List of devices attached\nphone-1 device transport_id:8\n"
    listing_result = subprocess.CompletedProcess([], 0, listing, b"")
    with patch("mobibot.adb.subprocess.run", return_value=listing_result):
        with pytest.raises(DeviceNotFoundError, match="连接失效"):
            Phone(source, "phone-1")


@pytest.mark.parametrize("fps", [5e-324, 1e-30, 10**1000])
def test_iter_screenshots_rejects_unrepresentable_rate_before_any_capture(fps):
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    with pytest.raises(ValueError, match="采集帧率"):
        next(phone.iter_screenshots(fps=fps))
    adb.screenshot.assert_not_called()


def test_iter_screenshots_cancellation_before_or_during_capture_never_publishes_late_frame():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    assert list(phone.iter_screenshots(should_cancel=lambda: True)) == []
    adb.screenshot.assert_not_called()
    cancelled = False
    def capture(_serial):
        nonlocal cancelled
        cancelled = True
        return png_header(1080, 2400)
    adb.screenshot.side_effect = capture
    assert list(phone.iter_screenshots(should_cancel=lambda: cancelled)) == []
    adb.screenshot.assert_called_once()
    adb.get_screen_size.assert_not_called()


def test_iter_screenshots_cooperative_cancel_during_frame_delay(monkeypatch):
    from types import SimpleNamespace

    import mobibot.device as device_module

    adb = ready_adb()
    adb.screenshot.return_value = png_header(1080, 2400)
    phone = Phone(adb, "phone-1")
    clock = [0.0]
    sleeps = []
    def sleep(delay):
        sleeps.append(delay)
        clock[0] += delay
    monkeypatch.setattr(device_module, "time", SimpleNamespace(
        monotonic=lambda: clock[0], time=lambda: clock[0], sleep=sleep,
    ))
    frames = phone.iter_screenshots(fps=1, should_cancel=lambda: clock[0] >= 0.05)
    assert next(frames).sequence == 1
    assert list(frames) == []
    assert sleeps == [0.05]
    adb.screenshot.assert_called_once()


@pytest.mark.parametrize("stage", ["capture", "size"])
def test_continuous_capture_cancel_during_native_failure_ends_without_late_error(stage):
    adb = ready_adb()
    adb.screenshot.return_value = png_header(1080, 2400)
    phone = Phone(adb, "phone-1")
    cancelled = False

    def fail():
        nonlocal cancelled
        cancelled = True
        raise RuntimeError("native capture stopped")

    if stage == "capture":
        phone.screenshot = fail
    else:
        phone.screen_size = fail
    assert list(phone.iter_screenshots(should_cancel=lambda: cancelled)) == []


@pytest.mark.parametrize("stage", ["capture", "size"])
def test_continuous_capture_preserves_failure_without_cancellation(stage):
    adb = ready_adb()
    adb.screenshot.return_value = png_header(1080, 2400)
    phone = Phone(adb, "phone-1")

    def fail():
        raise RuntimeError("native capture failure")

    if stage == "capture":
        phone.screenshot = fail
    else:
        phone.screen_size = fail
    with pytest.raises(RuntimeError, match="native capture failure"):
        next(phone.iter_screenshots(should_cancel=lambda: False))
