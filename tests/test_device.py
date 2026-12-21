from unittest.mock import Mock

import pytest
from mobibot.device import Phone
from mobibot.errors import (
    AppNotFoundError,
    DeviceInfoError,
    DeviceNotFoundError,
    ScreenCaptureError,
)
from mobibot.models import DeviceInfo, DeviceState


def ready_adb():
    adb = Mock()
    adb.list_devices.return_value = [
        DeviceInfo(serial="phone-1", state=DeviceState.DEVICE)
    ]
    return adb


def test_phone_tap_calls_adb():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    phone.tap(120, 340)
    adb.shell.assert_called_with("phone-1", "input", "tap", "120", "340")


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


def test_screen_size_uses_override_dimensions():
    adb = ready_adb()
    adb.shell.return_value = "Physical size: 1080x2400\nOverride size: 720x1600"
    phone = Phone(adb, "phone-1")

    size = phone.screen_size()

    assert (size.width, size.height) == (720, 1600)
    assert size.is_portrait
    adb.shell.assert_called_with("phone-1", "wm", "size")


def test_screen_size_uses_physical_dimensions_when_no_override():
    adb = ready_adb()
    adb.shell.return_value = "Physical size: 2400x1080"
    phone = Phone(adb, "phone-1")

    size = phone.screen_size()

    assert (size.width, size.height) == (2400, 1080)
    assert size.is_landscape


def test_screen_size_rejects_unparseable_device_output():
    adb = ready_adb()
    adb.shell.return_value = "Physical size: unknown"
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

    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
    )


def test_iter_screenshots_yields_frames_with_dimensions_and_sequence():
    adb = ready_adb()
    adb.screenshot.return_value = png_header(720, 1600)
    phone = Phone(adb, "phone-1")

    frames = list(phone.iter_screenshots(fps=30, max_frames=2))

    assert [frame.sequence for frame in frames] == [1, 2]
    assert [(frame.width, frame.height) for frame in frames] == [
        (720, 1600),
        (720, 1600),
    ]
    assert all(frame.png == png_header(720, 1600) for frame in frames)
    assert all(frame.captured_at > 0 for frame in frames)
    assert adb.screenshot.call_count == 2


def test_iter_screenshots_rejects_invalid_png_header():
    adb = ready_adb()
    adb.screenshot.return_value = b"\x89PNG\r\n\x1a\nnot-an-ihdr"
    phone = Phone(adb, "phone-1")

    with pytest.raises(ScreenCaptureError, match="IHDR"):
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
