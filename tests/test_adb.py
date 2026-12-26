from unittest.mock import patch

import pytest
from mobibot.adb import AdbClient
from mobibot.errors import AdbCommandError, DeviceInfoError, DeviceNotFoundError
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
    assert devices[0].transport_id is None
    assert devices[2].transport_id == "4"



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

    with pytest.raises(AdbCommandError, match="不是完整有效 PNG"):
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
def test_get_device_info_reads_current_orientation_from_display_viewport(run):
    run.side_effect = [
        "List of devices attached\nserial-1 device product:demo model:Pixel_8 device:shiba\n",
        "15\n",
        "35\n",
        (
            "DISPLAY MANAGER\\nmViewports=[DisplayViewport{type=INTERNAL, valid=true, "
            "isActive=true, displayId=0, orientation=1, "
            "logicalFrame=Rect(0, 0 - 1600, 720), "
            "physicalFrame=Rect(0, 0 - 1600, 720), "
            "deviceWidth=1600, deviceHeight=720}]"
        ),
        "List of devices attached\nserial-1 device product:demo model:Pixel_8 device:shiba\n",
    ]

    info = client().get_device_info("serial-1")

    assert info.model == "Pixel_8"
    assert info.android_version == "15"
    assert info.android_api_level == 35
    assert info.screen_size is not None
    assert (info.screen_size.width, info.screen_size.height) == (1600, 720)
    assert info.screen_size.is_landscape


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
        "display service output without a viewport",
        "Physical size: unavailable\n",
        "List of devices attached\nserial-1 device model:Pixel_8\n",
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


def test_parse_current_display_size_uses_active_default_logical_frame():
    from mobibot.adb import parse_current_display_size

    output = """
    mViewports=[
      DisplayViewport{type=EXTERNAL, valid=true, isActive=false, displayId=2,
        logicalFrame=Rect(0, 0 - 1920, 1080), deviceWidth=1920, deviceHeight=1080},
      DisplayViewport{type=INTERNAL, valid=false, isActive=true, displayId=0,
        logicalFrame=Rect(0, 0 - 1080, 2400)},
      DisplayViewport{type=INTERNAL, valid=true, isActive=true, displayId=0,
        orientation=1, logicalFrame=Rect(0, 0 - 2400, 1080),
        physicalFrame=Rect(0, 0 - 2400, 1080), deviceWidth=2400, deviceHeight=1080}
    ]
    """

    size = parse_current_display_size(output)

    assert size is not None
    assert (size.width, size.height) == (2400, 1080)
    assert size.is_landscape


def test_parse_current_display_size_supports_legacy_default_viewport():
    from mobibot.adb import parse_current_display_size

    output = (
        "mDefaultViewport=DisplayViewport{valid=true, displayId=0, "
        "orientation=1, logicalFrame=Rect(0, 0 - 2340, 1080), "
        "physicalFrame=Rect(0, 0 - 2340, 1080), deviceWidth=2340, "
        "deviceHeight=1080}"
    )

    size = parse_current_display_size(output)

    assert size is not None
    assert (size.width, size.height) == (2340, 1080)


def test_parse_current_display_size_ignores_inactive_viewports():
    from mobibot.adb import parse_current_display_size

    output = (
        "mViewports=[DisplayViewport{type=INTERNAL, valid=true, "
        "isActive=false, displayId=0, logicalFrame=Rect(0, 0 - 1080, 2400), "
        "deviceWidth=1080, deviceHeight=2400}]"
    )

    assert parse_current_display_size(output) is None


@pytest.mark.parametrize(
    "fields",
    [
        "valid=false, isActive=true, displayId=0",
        "valid=true, isActive=true, displayId=-1",
        "valid=true, isActive=true",
    ],
)
def test_get_screen_size_falls_back_for_invalid_or_unknown_default_viewport(fields):
    with patch.object(AdbClient, "_run") as run:
        run.side_effect = [
            f"mViewports=[DisplayViewport{{type=INTERNAL, {fields}, "
            "logicalFrame=Rect(0, 0 - 2400, 1080)}]",
            "Physical size: 1080x2400",
        ]
        size = client().get_screen_size("serial-1")

    assert (size.width, size.height) == (1080, 2400)
    assert [call.args[0] for call in run.call_args_list] == [
        ["shell", "dumpsys", "display"],
        ["shell", "wm", "size"],
    ]


@patch.object(AdbClient, "_run")
def test_get_screen_size_prefers_current_rotation_to_wm_size(run):
    run.return_value = (
        "mViewports=[DisplayViewport{type=INTERNAL, valid=true, isActive=true, "
        "displayId=0, orientation=1, logicalFrame=Rect(0, 0 - 2400, 1080), "
        "deviceWidth=2400, deviceHeight=1080}]"
    )

    size = client().get_screen_size("serial-1")

    assert (size.width, size.height) == (2400, 1080)
    run.assert_called_once_with(
        ["shell", "dumpsys", "display"], serial="serial-1", timeout=None
    )


@patch.object(AdbClient, "_run")
def test_get_screen_size_falls_back_to_wm_size_when_viewport_is_unavailable(run):
    run.side_effect = [
        "display service output without a viewport",
        "Physical size: 1080x2400\nOverride size: 720x1600\n",
    ]

    size = client().get_screen_size("serial-1")

    assert (size.width, size.height) == (720, 1600)
    assert [call.args[0] for call in run.call_args_list] == [
        ["shell", "dumpsys", "display"],
        ["shell", "wm", "size"],
    ]


@patch.object(AdbClient, "_run")
def test_get_screen_size_falls_back_when_display_service_is_unavailable(run):
    run.side_effect = [
        AdbCommandError(["adb", "shell", "dumpsys", "display"], 1, "unknown service"),
        "Physical size: 1080x2400",
    ]

    size = client().get_screen_size("serial-1")

    assert (size.width, size.height) == (1080, 2400)


@patch("mobibot.adb.subprocess.run")
def test_screenshot_rejects_header_only_png_output(run):
    run.return_value.stdout = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    run.return_value.stderr = b""
    run.return_value.returncode = 0

    with pytest.raises(AdbCommandError, match="完整有效 PNG"):
        client().screenshot("serial-1")



@pytest.mark.parametrize("serial", ["", " ", None, 0, "serial-1\n", "serial 1", "serial\x00"])
def test_device_calls_never_fall_back_to_an_ambient_adb_target(serial):
    adb = client()
    with patch("mobibot.adb.subprocess.run") as run:
        for call in (
            lambda: adb.shell(serial, "getprop", "ro.build.version.release"),
            lambda: adb.screenshot(serial),
            lambda: adb.get_screen_size(serial),
            lambda: adb.wait_for_device(serial),
            lambda: adb.get_device_info(serial),
        ):
            with pytest.raises(ValueError, match="设备序列号"):
                call()
        run.assert_not_called()


def test_unscoped_private_device_command_cannot_invoke_subprocess():
    with patch("mobibot.adb.subprocess.run") as run:
        with pytest.raises(ValueError, match="明确的设备序列号"):
            client()._run(["shell", "getprop", "ro.build.version.release"])
        run.assert_not_called()


@patch.object(AdbClient, "_run")
def test_device_list_requires_header_and_rejects_duplicate_identity(run):
    run.return_value = "* daemon started successfully\nunexpected device\n"
    with pytest.raises(DeviceInfoError, match="缺少有效表头"):
        client().list_devices()
    run.return_value = (
        "* daemon started successfully\nList of devices attached\n"
        "serial-1 device model:one\nserial-1 unauthorized model:two\n"
    )
    with pytest.raises(DeviceInfoError, match="重复序列号"):
        client().list_devices()


@patch.object(AdbClient, "_run")
def test_device_list_ignores_daemon_diagnostics_around_header(run):
    run.return_value = (
        "* daemon not running; starting now at tcp:5037\n"
        "List of devices attached\n"
        "* daemon started successfully\nserial-1 device model:one\n"
    )
    assert [device.serial for device in client().list_devices()] == ["serial-1"]


def test_conflicting_active_default_viewports_do_not_fall_back_to_physical_size():
    from mobibot.adb import parse_current_display_size

    viewports = (
        "DisplayViewport{type=INTERNAL, valid=true, isActive=true, displayId=0, "
        "logicalFrame=Rect(0, 0 - 1080, 2400)}\n"
        "DisplayViewport{type=INTERNAL, valid=true, isActive=true, displayId=0, "
        "logicalFrame=Rect(0, 0 - 2400, 1080)}"
    )
    with pytest.raises(DeviceInfoError, match="冲突"):
        parse_current_display_size(viewports)
    with patch.object(AdbClient, "shell", return_value=viewports) as shell:
        with pytest.raises(DeviceInfoError, match="冲突"):
            client().get_screen_size("serial-1")
        shell.assert_called_once_with("serial-1", "dumpsys", "display")


def test_wm_override_size_wins_independently_of_line_order():
    from mobibot.models import ScreenSize

    with patch.object(AdbClient, "shell", side_effect=[
        "", "Override size: 720x1600\nPhysical size: 1080x2400",
    ]):
        assert client().get_screen_size("serial-1") == ScreenSize(720, 1600)


@pytest.mark.parametrize("output", [
    "Physical size: 1080x2400\nOverride size: unknown",
    "Override size: 720x1600\nOverride size: 1600x720",
    "Physical size: 1080x2400\nPhysical size: 2400x1080",
])
def test_wm_ambiguous_or_invalid_size_fails_closed(output):
    with patch.object(AdbClient, "shell", side_effect=["", output]):
        with pytest.raises(DeviceInfoError):
            client().get_screen_size("serial-1")


@pytest.mark.parametrize(
    "timeout", [True, float("nan"), float("inf"), -1, 0, "10", 86401, 1e300, 10**500],
)
def test_invalid_timeout_never_starts_adb(timeout):
    with patch("mobibot.adb.subprocess.run") as run:
        with pytest.raises(ValueError):
            AdbClient(executable="/usr/bin/adb", timeout=timeout)
        with pytest.raises(ValueError):
            client().shell("serial-1", "wm", "size", timeout=timeout)
        with pytest.raises(ValueError):
            client().wait_for_device("serial-1", timeout=timeout)
        run.assert_not_called()


@pytest.mark.parametrize("raw", [
    b"List of devices attached\nserial-\xff device\n",
    b"List of devices attached\nserial-\x00 device\n",
    b"List of devices attached\nserial-1 device model:a model:b\n",
    b"List of devices attached\nserial-1 device transport_id:1 transport_id:2\n",
    b"List of devices attached\nserial-1 device transport_id:0\n",
    b"List of devices attached\nserial-1 device transport_id:xx\n",
    b"List of devices attached\nserial-1 device transport_id:18446744073709551616\n",
    b"List of devices attached\nserial-1 device transport_id:4\nserial-2 device transport_id:4\n",
])
@patch("mobibot.adb.subprocess.run")
def test_discovery_rejects_malformed_or_ambiguous_device_identity(run, raw):
    run.return_value.stdout = raw
    run.return_value.stderr = b""
    run.return_value.returncode = 0
    with pytest.raises(DeviceInfoError):
        client().list_devices()


@pytest.mark.parametrize("api", ["²", "9" * 5000, "0", "١٥"])
@patch.object(AdbClient, "_run")
def test_optional_android_api_level_never_raises_from_malformed_text(run, api):
    run.side_effect = [
        "List of devices attached\nserial-1 device\n", "15", api,
        "DisplayViewport{displayId=0, logicalFrame=Rect(0, 0 - 1080, 2400)}",
        "List of devices attached\nserial-1 device\n",
    ]
    info = client().get_device_info("serial-1")
    assert info.android_api_level is None
    assert info.screen_size is not None


@pytest.mark.parametrize("coordinate", ["9" * 5000, "2147483648"])
def test_display_dimensions_reject_overflow_without_falling_back(coordinate):
    from mobibot.adb import parse_current_display_size

    with pytest.raises(DeviceInfoError):
        parse_current_display_size(
            "DisplayViewport{displayId=0, logicalFrame=Rect(0, 0 - "
            + coordinate + ", 1080)}"
        )
    with patch.object(AdbClient, "_run") as run:
        run.side_effect = ["no viewport", "Physical size: " + coordinate + "x1080"]
        with pytest.raises(DeviceInfoError):
            client().get_screen_size("serial-1")


@pytest.mark.parametrize("mode", ["exit", "timeout", "oserror"])
def test_text_input_failure_diagnostics_never_expose_input_or_echo(mode):
    import subprocess
    import traceback

    from mobibot.errors import AdbNotFoundError

    text = "synthetic-private-text"
    with patch("mobibot.adb.subprocess.run") as run:
        if mode == "exit":
            run.return_value.returncode = 1
            run.return_value.stderr = text.encode()
        elif mode == "timeout":
            run.side_effect = subprocess.TimeoutExpired(
                ["adb", "shell", "input", "text", text], 1,
                output=text.encode(), stderr=text.encode(),
            )
        else:
            run.side_effect = OSError(text)
        expected = AdbNotFoundError if mode == "oserror" else AdbCommandError
        with pytest.raises(expected) as caught:
            client().shell("serial-1", "input", "text", text)
        error = caught.value
        assert text not in str(error)
        assert text not in "".join(traceback.format_exception(error))
        assert error.__context__ is None and error.__cause__ is None
        if isinstance(error, AdbCommandError):
            assert text not in error.stderr and text not in error.command
            assert error.command[-1] == "<文本已隐藏>"
        assert run.call_args.args[0][-1] == text


def test_non_text_command_error_preserves_normal_diagnostics():
    with patch("mobibot.adb.subprocess.run") as run:
        run.return_value.returncode = 1
        run.return_value.stderr = b"device offline"
        with pytest.raises(AdbCommandError) as caught:
            client().shell("serial-1", "input", "tap", "1", "2")
        assert caught.value.stderr == "device offline"
        assert caught.value.command[-2:] == ["1", "2"]


@pytest.mark.parametrize("state", ["offline", "unauthorized"])
def test_detail_query_returns_final_unready_state_without_stale_properties(state):
    with patch.object(AdbClient, "_run") as run:
        run.side_effect = [
            "List of devices attached\nserial-1 device model:one transport_id:1\n",
            "15", "35", "DisplayViewport{displayId=0, logicalFrame=Rect(0, 0 - 1080, 2400)}",
            f"List of devices attached\nserial-1 {state} transport_id:1\n",
        ]
        info = client().get_device_info("serial-1")
        assert not info.is_ready and info.state.value == state
        assert info.android_version is None and info.screen_size is None
        assert run.call_args.args == (["devices", "-l"],)


@pytest.mark.parametrize("last", [
    "serial-1 device model:one transport_id:2",
    "serial-1 device model:two transport_id:1",
    "serial-1 device model:one",
])
def test_detail_query_rejects_replacement_transport_or_identity(last):
    with patch.object(AdbClient, "_run") as run:
        run.side_effect = [
            "List of devices attached\nserial-1 device model:one transport_id:1\n",
            "15", "35", "DisplayViewport{displayId=0, logicalFrame=Rect(0, 0 - 1080, 2400)}",
            "List of devices attached\n" + last + "\n",
        ]
        with pytest.raises(DeviceInfoError, match="身份已变化"):
            client().get_device_info("serial-1")


def test_detail_query_rejects_disappeared_device_at_final_discovery():
    with patch.object(AdbClient, "_run") as run:
        run.side_effect = [
            "List of devices attached\nserial-1 device transport_id:1\n",
            "15", "35", "DisplayViewport{displayId=0, logicalFrame=Rect(0, 0 - 1080, 2400)}",
            "List of devices attached\n",
        ]
        with pytest.raises(DeviceNotFoundError, match="已断开"):
            client().get_device_info("serial-1")


def test_detail_query_keeps_stable_transport_metadata():
    listing = "List of devices attached\nserial-1 device transport_id:7\n"
    with patch.object(AdbClient, "_run") as run:
        run.side_effect = [
            listing, "15", "35",
            "DisplayViewport{displayId=0, logicalFrame=Rect(0, 0 - 1080, 2400)}",
            listing,
        ]
        info = client().get_device_info("serial-1")
        assert info.transport_id == "7" and info.is_ready
        assert info.android_api_level == 35 and info.screen_size is not None


def test_bound_adb_uses_exact_transport_selector_and_no_serial_fallback():
    import subprocess

    from mobibot.models import DeviceInfo

    approved = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, model="one", transport_id="7"
    )
    adb = client().bound_to(approved)
    with patch("mobibot.adb.subprocess.run") as run:
        run.side_effect = [
            subprocess.CompletedProcess(
                [], 0, b"List of devices attached\nsame device model:one transport_id:7\n", b"",
            ),
            subprocess.CompletedProcess([], 0, b"", b""),
        ]
        adb.shell("same", "input", "tap", "1", "2")
        assert run.call_args_list[0].args[0] == ["/usr/bin/adb", "devices", "-l"]
        assert run.call_args_list[1].args[0] == [
            "/usr/bin/adb", "-t", "7", "shell", "input", "tap", "1", "2",
        ]


@pytest.mark.parametrize("listing", [
    "same device model:one transport_id:8",
    "same unauthorized transport_id:7",
    "other device model:one transport_id:7",
    "same device model:two transport_id:7",
])
def test_bound_adb_rejects_replacement_without_dispatch(listing):
    from mobibot.models import DeviceInfo

    adb = client().bound_to(DeviceInfo(
        serial="same", state=DeviceState.DEVICE, model="one", transport_id="7",
    ))
    with patch("mobibot.adb.subprocess.run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ("List of devices attached\n" + listing + "\n").encode()
        run.return_value.stderr = b""
        with pytest.raises(DeviceNotFoundError, match="连接失效"):
            adb.shell("same", "input", "tap", "1", "2")
        run.assert_called_once()
        with pytest.raises(ValueError, match="绑定与请求设备不一致"):
            adb.shell("other", "input", "tap", "1", "2")
        run.assert_called_once()


def test_detail_queries_with_known_transport_never_fall_back_to_serial():
    import subprocess

    listing = b"List of devices attached\nserial-1 device model:one transport_id:7\n"
    commands = []
    def respond(args, **kwargs):
        commands.append(args)
        if args[-2:] == ["devices", "-l"]:
            payload = listing
        elif args[-2:] == ["getprop", "ro.build.version.release"]:
            payload = b"15"
        elif args[-2:] == ["getprop", "ro.build.version.sdk"]:
            payload = b"35"
        else:
            payload = b"DisplayViewport{displayId=0, logicalFrame=Rect(0, 0 - 1080, 2400)}"
        return subprocess.CompletedProcess(args, 0, payload, b"")
    with patch("mobibot.adb.subprocess.run", side_effect=respond):
        info = client().get_device_info("serial-1")
    detail_commands = [args for args in commands if "shell" in args]
    assert len(detail_commands) == 3
    assert all(args[1:3] == ["-t", "7"] for args in detail_commands)
    assert info.transport_id == "7" and info.android_api_level == 35


def test_detail_query_rejects_transport_replacement_before_any_later_shell_dispatch():
    import subprocess

    commands = []
    transport = 7
    def respond(args, **kwargs):
        nonlocal transport
        commands.append(args)
        if args[-2:] == ["devices", "-l"]:
            payload = (
                f"List of devices attached\nserial-1 device model:one transport_id:{transport}\n"
            )
            return subprocess.CompletedProcess(args, 0, payload.encode(), b"")
        transport = 8
        return subprocess.CompletedProcess(args, 0, b"15", b"")
    with patch("mobibot.adb.subprocess.run", side_effect=respond):
        with pytest.raises(DeviceNotFoundError, match="连接失效"):
            client().get_device_info("serial-1")
    assert [args[1:3] for args in commands if "shell" in args] == [["-t", "7"]]


@pytest.mark.parametrize(("wait_time", "discover_time", "expected"), [
    (0.6, 0.2, "ready"),
    (1.0, 0.0, "timeout"),
    (0.6, 0.5, "timeout"),
])
def test_wait_for_device_uses_one_deadline_including_final_discovery(
    monkeypatch, wait_time, discover_time, expected,
):
    from types import SimpleNamespace

    import mobibot.adb as adb_module

    clock = [0.0]
    calls = []
    monkeypatch.setattr(adb_module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    def fake_run(args, **kwargs):
        calls.append(kwargs["timeout"])
        if args == ["wait-for-device"]:
            clock[0] += wait_time
            return ""
        clock[0] += discover_time
        return "List of devices attached\nserial-1 device\n"
    with patch.object(AdbClient, "_run", side_effect=fake_run):
        if expected == "ready":
            assert client().wait_for_device("serial-1", timeout=1).is_ready
        else:
            with pytest.raises(AdbCommandError, match="超时"):
                client().wait_for_device("serial-1", timeout=1)
    assert calls[0] == 1
    if wait_time >= 1:
        assert len(calls) == 1
    else:
        assert calls[1] == pytest.approx(1 - wait_time)


def test_bound_command_never_dispatches_after_preflight_deadline(monkeypatch):
    import subprocess
    from types import SimpleNamespace

    import mobibot.adb as adb_module
    from mobibot.models import DeviceInfo

    clock = [0.0]
    monkeypatch.setattr(adb_module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    adb = client().bound_to(DeviceInfo("serial-1", DeviceState.DEVICE, transport_id="7"))
    def fake_subprocess(args, **kwargs):
        clock[0] = 1.0
        listing = b"List of devices attached\nserial-1 device transport_id:7\n"
        return subprocess.CompletedProcess(args, 0, listing, b"")
    with patch("mobibot.adb.subprocess.run", side_effect=fake_subprocess) as run:
        with pytest.raises(AdbCommandError, match="核验超时"):
            adb.shell("serial-1", "input", "tap", "1", "2", timeout=1)
        run.assert_called_once()
        assert run.call_args.args[0][-2:] == ["devices", "-l"]
        assert run.call_args.kwargs["timeout"] == 1


@pytest.mark.parametrize("replace", [False, True])
def test_bound_wait_for_device_rejects_same_serial_replacement_after_command(replace):
    import subprocess

    from mobibot.models import DeviceInfo

    approved = DeviceInfo("serial-1", DeviceState.DEVICE, transport_id="7")
    adb = client().bound_to(approved)
    first = b"List of devices attached\nserial-1 device transport_id:7\n"
    last = b"List of devices attached\nserial-1 device transport_id:8\n" if replace else first

    def completed(output=b""):
        return subprocess.CompletedProcess([], 0, output, b"")

    with patch("mobibot.adb.subprocess.run", side_effect=[
        completed(first), completed(), completed(last),
    ]) as run:
        if replace:
            with pytest.raises(DeviceNotFoundError, match="拒绝使用替换连接"):
                adb.wait_for_device("serial-1", timeout=1)
        else:
            result = adb.wait_for_device("serial-1", timeout=1)
            assert result.discovery_identity == approved.discovery_identity
        assert [call.args[0][1:] for call in run.call_args_list] == [
            ["devices", "-l"], ["-t", "7", "wait-for-device"], ["devices", "-l"],
        ]



@pytest.mark.parametrize("fields", [
    "type=INTERNAL2, valid=true, isActive=true, displayId=0",
    "type=INTERNAL, valid=true, isActive=trueish, displayId=0",
    "type=INTERNAL, valid=unknown, isActive=true, displayId=0",
    "type=INTERNAL, valid=true, isActive=true, isActive=false, displayId=0",
    "type=INTERNAL, valid=true, isActive=true, displayId=0, displayId=2",
    "type=INTERNAL, valid=true, isActive=true, displayId=0, type=EXTERNAL",
])
def test_parse_current_display_size_rejects_ambiguous_viewport_identity(fields):
    from mobibot.adb import parse_current_display_size

    output = (
        "mViewports=[DisplayViewport{" + fields +
        ", logicalFrame=Rect(0, 0 - 1080, 2400)}]"
    )
    assert parse_current_display_size(output) is None


def test_parse_current_display_size_accepts_exact_identity_fields_with_whitespace():
    from mobibot.adb import parse_current_display_size

    output = (
        "DisplayViewport{ type=INTERNAL , valid=true , isActive=true , "
        "displayId=0 , logicalFrame=Rect(0, 0 - 1080, 2400) }"
    )
    size = parse_current_display_size(output)
    assert size is not None
    assert (size.width, size.height) == (1080, 2400)



@pytest.mark.parametrize("frame_fields", [
    "logicalFrame=Rect(0, 0 - 1080, 2400)trailing",
    "logicalFrame=Rect(0, 0 - 1080, 2400), logicalFrame=Rect(0, 0 - 2400, 1080)",
])
def test_parse_current_display_size_rejects_ambiguous_logical_frame(frame_fields):
    from mobibot.adb import parse_current_display_size

    output = (
        "DisplayViewport{type=INTERNAL, valid=true, isActive=true, "
        "displayId=0, " + frame_fields + "}"
    )
    assert parse_current_display_size(output) is None
