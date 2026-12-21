from unittest.mock import Mock

import pytest
from mobibot.device import Phone
from mobibot.errors import DeviceNotFoundError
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
