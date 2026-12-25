"""App launch must report a dispatch receipt, never a guessed success."""

from unittest.mock import Mock

import pytest
from mobibot import Phone
from mobibot.adb_backend import AdbBackend
from mobibot.android_backend import AndroidRuntimeBackend
from mobibot.errors import AdbCommandError


@pytest.mark.parametrize("output", [
    "", "Events injected: 0", "Events injected: 2",
    "Events injected: 1\nEvents injected: 0",
    "** No activities found to run, monkey aborted.",
    "Events injected: 1\n** Error: monkey aborted",
    "Events injected: 1\nEvents injected: 1",
])
def test_adb_launch_without_exact_uncontradicted_receipt_fails(output):
    adb = Mock()
    adb.shell.return_value = output
    backend = AdbBackend(adb, "fixture")
    with pytest.raises(AdbCommandError, match="实际效果未知"):
        backend.launch_app("com.example.demo")
    adb.shell.assert_called_once()


def test_adb_launch_accepts_one_reported_event_without_claiming_foreground():
    adb = Mock()
    output = ":Monkey: seed=1\r\nEvents injected: 1\r\n## Network stats: elapsed time=10ms"
    adb.shell.return_value = output
    assert AdbBackend(adb, "fixture").launch_app("com.example.demo") == output
    adb.shell.assert_called_once()


@pytest.mark.parametrize("value", ["false", "true", 0, 1, None, []])
def test_native_installation_status_does_not_coerce_invalid_bridge_values(value):
    bridge = Mock()
    bridge.is_app_installed.return_value = value
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    with pytest.raises(TypeError, match="布尔值"):
        phone.launch_app("com.example.demo")
    bridge.launch_app.assert_not_called()


@pytest.mark.parametrize("value", ["", " ", None, False, 1])
def test_native_launch_rejects_missing_or_non_string_receipt(value):
    bridge = Mock()
    bridge.is_app_installed.return_value = True
    bridge.launch_app.return_value = value
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    with pytest.raises(ValueError, match="实际效果未知"):
        phone.launch_app("com.example.demo")
    bridge.launch_app.assert_called_once()


def test_native_launch_returns_valid_bridge_receipt():
    bridge = Mock()
    bridge.is_app_installed.return_value = True
    bridge.launch_app.return_value = "launched"
    phone = Phone.from_backend(AndroidRuntimeBackend(bridge))
    assert phone.launch_app("com.example.demo") == "launched"
