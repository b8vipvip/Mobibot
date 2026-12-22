import unittest
from unittest.mock import Mock

from mobibot.android_backend import AndroidRuntimeBackend
from mobibot.device import Phone
from mobibot.models import ScreenSize


def ready_bridge():
    bridge = Mock()
    bridge.screen_size.return_value = (1080, 2400)
    bridge.screenshot.return_value = b"\x89PNG\r\n\x1a\nimage"
    bridge.is_app_installed.return_value = True
    bridge.launch_app.return_value = "launched"
    return bridge


def test_android_backend_adapts_phone_operations_without_adb():
    bridge = ready_bridge()
    backend = AndroidRuntimeBackend(bridge)
    phone = Phone.from_backend(backend)

    phone.tap(12, 34)
    phone.swipe(1, 2, 3, 4, duration=0.25)
    phone.long_press(10, 20, duration=1.2)
    phone.press("KEYCODE_HOME")
    phone.text("你好 世界")
    assert phone.screenshot() == b"\x89PNG\r\n\x1a\nimage"
    assert phone.screen_size() == ScreenSize(1080, 2400)
    assert phone.is_app_installed("com.example.demo")
    assert phone.launch_app("com.example.demo") == "launched"
    phone.stop_app("com.example.demo")

    assert phone.adb is None
    bridge.ensure_ready.assert_called_once_with("android-local")
    bridge.tap.assert_called_once_with("android-local", 12, 34)
    bridge.swipe.assert_any_call("android-local", 1, 2, 3, 4, 250)
    bridge.swipe.assert_any_call("android-local", 10, 20, 10, 20, 1200)
    bridge.press.assert_called_once_with("android-local", "KEYCODE_HOME")
    bridge.text.assert_called_once_with("android-local", "你好 世界")
    bridge.screenshot.assert_called_once_with("android-local")
    bridge.screen_size.assert_called_once_with("android-local")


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
