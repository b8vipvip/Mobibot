from unittest.mock import Mock

import pytest

from mobibot.device import Phone
from mobibot.errors import DeviceInfoError, DeviceNotFoundError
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
    adb.shell.return_value = "Physical size: 1080x2400\\nOverride size: 720x1600"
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
