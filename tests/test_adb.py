from unittest.mock import patch

import pytest

from mobibot.adb import AdbClient
from mobibot.errors import AdbCommandError
from mobibot.models import DeviceState


def client() -> AdbClient:
    return AdbClient(executable="/usr/bin/adb")


@patch("mobibot.adb.subprocess.run")
def test_list_devices_parses_states_and_metadata(run):
    run.return_value.stdout = (
        b"List of devices attached\n"
        b"serial-1 device product:demo model:Pixel_8 device:shiba\n"
        b"serial-2 unauthorized usb:1-2\n"
        b"serial-3 offline transport_id:4\n"
    )
    run.return_value.stderr = b""
    run.return_value.returncode = 0

    devices = client().list_devices()

    assert [item.state for item in devices] == [
        DeviceState.DEVICE,
        DeviceState.UNAUTHORIZED,
        DeviceState.OFFLINE,
    ]
    assert devices[0].model == "Pixel_8"


@patch("mobibot.adb.subprocess.run")
def test_shell_uses_argument_list_and_device_serial(run):
    run.return_value.stdout = b""
    run.return_value.stderr = b""
    run.return_value.returncode = 0

    client().shell("serial-1", "input", "tap", "10", "20")

    command = run.call_args.args[0]
    assert command == ["/usr/bin/adb", "-s", "serial-1", "shell", "input", "tap", "10", "20"]
    assert run.call_args.kwargs["shell"] is not True


@patch("mobibot.adb.subprocess.run")
def test_failed_command_raises_structured_error(run):
    run.return_value.stdout = b""
    run.return_value.stderr = b"device offline"
    run.return_value.returncode = 1

    with pytest.raises(AdbCommandError, match="ADB 命令执行失败"):
        client().shell("serial-1", "input", "tap", "1", "2")


@patch("mobibot.adb.subprocess.run")
def test_screenshot_rejects_non_png_output(run):
    run.return_value.stdout = b"not-an-image"
    run.return_value.stderr = b""
    run.return_value.returncode = 0

    with pytest.raises(AdbCommandError, match="不是有效 PNG"):
        client().screenshot("serial-1")
