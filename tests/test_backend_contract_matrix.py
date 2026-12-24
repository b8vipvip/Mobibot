from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import Mock

from mobibot.adb_backend import AdbBackend
from mobibot.android_backend import AndroidDeviceBridge, AndroidRuntimeBackend
from mobibot.backend import DeviceBackend


def _protocol_methods(protocol: type) -> set[str]:
    return {
        name for name, value in vars(protocol).items()
        if not name.startswith("_") and callable(value)
    }


def test_pc_and_android_backends_implement_the_required_device_backend_contract() -> None:
    required = _protocol_methods(DeviceBackend)
    backends = (
        AdbBackend(Mock(), "adb-test"),
        AndroidRuntimeBackend(Mock(), "android-test"),
    )
    assert required == {
        "ensure_ready", "tap", "swipe", "press", "text", "screenshot",
        "screen_size", "is_app_installed", "launch_app", "stop_app",
    }
    for backend in backends:
        missing = sorted(
            name for name in required
            if not callable(getattr(backend, name, None))
        )
        assert not missing, f"{type(backend).__name__} 缺少 DeviceBackend 方法：{missing}"


def test_android_backend_bridge_calls_are_declared_or_explicitly_optional() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "packages" / "mobibot-sdk" / "src" / "mobibot" / "android_backend.py"
    )
    module = ast.parse(source.read_text(encoding="utf-8"))
    direct_calls: set[str] = set()
    for node in ast.walk(module):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        receiver = node.func.value
        if (
            isinstance(receiver, ast.Attribute)
            and isinstance(receiver.value, ast.Name)
            and receiver.value.id == "self"
            and receiver.attr == "bridge"
        ):
            direct_calls.add(node.func.attr)

    declared = _protocol_methods(AndroidDeviceBridge)
    optional = {"supported_keycodes"}
    assert direct_calls <= declared
    assert optional.isdisjoint(declared)
    source_text = source.read_text(encoding="utf-8")
    assert 'getattr(self.bridge, "supported_keycodes", None)' in source_text


def test_backend_capability_matrix_and_text_semantics_match_the_documented_contract() -> None:
    adb = AdbBackend(Mock(), "adb-test")
    bridge = Mock()
    android = AndroidRuntimeBackend(bridge, "android-test")

    expected_adb = {
        "tap": True,
        "swipe": True,
        "press": True,
        "text": True,
        "screenshot": True,
        "screen_size": True,
        "is_app_installed": True,
        "launch_app": True,
        "stop_app": True,
        "recording": False,
        "native_ocr": False,
        "native_find_color": False,
        "native_find_image": False,
    }
    expected_android = {
        "tap": True,
        "swipe": True,
        "press": True,
        "text": True,
        "screenshot": True,
        "screen_size": True,
        "is_app_installed": True,
        "launch_app": True,
        "stop_app": False,
        "recording": True,
        "native_ocr": True,
        "native_find_color": True,
        "native_find_image": True,
    }

    assert adb.capabilities() == expected_adb
    assert android.capabilities() == expected_android
    assert adb.text_input_semantics() == "insert_at_cursor"
    assert android.text_input_semantics() == "replace_focused_text"


def test_phone_capabilities_are_a_copy_of_the_backend_contract() -> None:
    from mobibot.device import Phone

    bridge = Mock()
    bridge.screen_size.return_value = (1080, 2400)
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    first = phone.capabilities()
    first["stop_app"] = True
    assert phone.capabilities()["stop_app"] is False
