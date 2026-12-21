from unittest.mock import patch

import pytest
from mobibot.adb import AdbClient
from mobibot.errors import AdbCommandError, DeviceNotFoundError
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
    assert "shell" not in run.call_args.kwargs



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


@patch.object(AdbClient, "_run")
def test_wait_for_device_returns_ready_device(run):
    run.side_effect = [
        "",
        "List of devices attached\nserial-1 device model:Pixel_8\n",
    ]

    device = client().wait_for_device("serial-1", timeout=12)

    assert device.serial == "serial-1"
    assert device.is_ready
    assert run.call_args_list[0].args == (["wait-for-device"],)
    assert run.call_args_list[0].kwargs == {
        "serial": "serial-1",
        "timeout": 12,
    }


@patch.object(AdbClient, "_run")
def test_wait_for_device_rejects_unauthorized_device(run):
    run.side_effect = [
        "",
        "List of devices attached\nserial-1 unauthorized\n",
    ]

    with pytest.raises(DeviceNotFoundError, match="unauthorized"):
        client().wait_for_device("serial-1")


@patch.object(AdbClient, "_run")
def test_wait_for_device_rejects_missing_device(run):
    run.side_effect = [
        "",
        "List of devices attached\n",
    ]

    with pytest.raises(DeviceNotFoundError, match="未发现"):
        client().wait_for_device("serial-1")


@pytest.mark.parametrize("serial, timeout", [("", 10), ("serial-1", 0), ("serial-1", -1)])
def test_wait_for_device_validates_arguments(serial, timeout):
    with pytest.raises(ValueError):
        client().wait_for_device(serial, timeout=timeout)



@patch.object(AdbClient, "_run")
def test_get_device_info_reads_android_version_api_and_override_size(run):
    run.side_effect = [
        "List of devices attached\nserial-1 device product:demo model:Pixel_8 device:shiba\n",
        "15\n",
        "35\n",
        "Physical size: 1080x2400\nOverride size: 720x1600\n",
    ]

    info = client().get_device_info("serial-1")

    assert info.model == "Pixel_8"
    assert info.android_version == "15"
    assert info.android_api_level == 35
    assert info.screen_size is not None
    assert (info.screen_size.width, info.screen_size.height) == (720, 1600)
    assert info.screen_size.is_portrait


@patch.object(AdbClient, "_run")
def test_get_device_info_does_not_shell_into_unauthorized_device(run):
    run.return_value = (
        "List of devices attached\nserial-1 unauthorized usb:1-2\n"
    )

    info = client().get_device_info("serial-1")

    assert info.state is DeviceState.UNAUTHORIZED
    assert info.android_version is None
    assert info.screen_size is None
    run.assert_called_once_with(["devices", "-l"])


@patch.object(AdbClient, "_run")
def test_get_device_info_returns_none_for_unavailable_optional_properties(run):
    run.side_effect = [
        "List of devices attached\nserial-1 device model:Pixel_8\n",
        "\n",
        "not-a-number\n",
        "Physical size: unavailable\n",
    ]

    info = client().get_device_info("serial-1")

    assert info.android_version is None
    assert info.android_api_level is None
    assert info.screen_size is None


@patch.object(AdbClient, "_run")
def test_get_device_info_rejects_unknown_serial(run):
    run.return_value = "List of devices attached\n"

    with pytest.raises(DeviceNotFoundError, match="未发现设备"):
        client().get_device_info("missing")
