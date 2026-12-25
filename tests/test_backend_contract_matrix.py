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
    literal_lookups: set[str] = set()
    bound_names: set[str] = set()
    dynamic_lookups: list[tuple[str, str]] = []

    def is_bridge(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
            and node.attr == "bridge"
        )

    for method in (node for node in ast.walk(module) if isinstance(node, ast.FunctionDef)):
        for node in ast.walk(method):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Attribute) and is_bridge(node.func.value):
                direct_calls.add(node.func.attr)
            if (
                isinstance(node.func, ast.Name) and node.func.id == "getattr"
                and len(node.args) >= 2 and is_bridge(node.args[0])
            ):
                field = node.args[1]
                if isinstance(field, ast.Constant) and isinstance(field.value, str):
                    literal_lookups.add(field.value)
                elif isinstance(field, ast.Name):
                    dynamic_lookups.append((method.name, field.id))
                else:
                    raise AssertionError("未登记动态桥接查找")
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "self"
                and node.func.attr == "_bound_native_method"
            ):
                assert len(node.args) == 1
                name = node.args[0]
                assert isinstance(name, ast.Constant) and isinstance(name.value, str)
                bound_names.add(name.value)

    declared = _protocol_methods(AndroidDeviceBridge)
    optional = {
        "supported_keycodes", "supports_screen_bound_gestures",
        "tap_at_screen_size", "swipe_at_screen_size",
    }
    assert direct_calls <= declared
    assert optional.isdisjoint(declared)
    assert literal_lookups == {"supported_keycodes", "supports_screen_bound_gestures"}
    assert dynamic_lookups == [("_bound_native_method", "name")]
    assert bound_names == {"tap_at_screen_size", "swipe_at_screen_size"}
    assert literal_lookups | bound_names == optional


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
