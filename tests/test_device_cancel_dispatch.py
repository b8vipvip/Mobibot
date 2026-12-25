import threading
from unittest.mock import Mock

import pytest
from mobibot.device import Phone
from mobibot.errors import ScriptCancelledError
from mobibot.models import DeviceInfo, DeviceState, ScreenSize


def ready_adb():
    adb = Mock()
    adb.list_devices.return_value = [DeviceInfo(serial="phone-1", state=DeviceState.DEVICE)]
    adb.get_screen_size.return_value = ScreenSize(1080, 2400)
    return adb


@pytest.mark.parametrize("method", ["tap", "swipe", "long_press", "drag"])
def test_phone_cancelled_while_checking_screen_size_never_dispatches_gesture(method):
    adb = ready_adb()
    cancelled = threading.Event()
    phone = Phone(adb, "phone-1")

    def size(serial):
        cancelled.set()
        return ScreenSize(1080, 2400)

    adb.get_screen_size.side_effect = size
    params = (1, 2, 3, 4) if method in ("swipe", "drag") else (1, 2)
    with pytest.raises(ScriptCancelledError):
        getattr(phone, method)(*params, should_cancel=cancelled.is_set)
    adb.shell.assert_not_called()


def test_cancel_after_first_double_tap_prevents_second():
    adb = ready_adb()
    phone = Phone(adb, "phone-1")
    cancelled = threading.Event()
    adb.shell.side_effect = lambda *args: cancelled.set()
    with pytest.raises(ScriptCancelledError, match="第一次点击后取消"):
        phone.double_tap(1, 2, should_cancel=cancelled.is_set)
    adb.shell.assert_called_once_with("phone-1", "input", "tap", "1", "2")
