"""ADB 命令封装：所有调用均使用参数数组，不经由本地 Shell。"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
import time
from collections.abc import Sequence

from . import errors, models

_DISPLAY_VIEWPORT_BLOCK = re.compile(r"DisplayViewport\{([^}]*)\}")
_LOGICAL_FRAME = re.compile(
    r"\blogicalFrame=Rect\(\s*(-?\d+)\s*,\s*(-?\d+)\s*-\s*(-?\d+)\s*,\s*(-?\d+)\s*\)\s*(?=,|$)"
)


def _viewport_field_values(fields: str, name: str) -> list[str]:
    """Return exact comma-delimited field values without prefix or duplicate folding."""
    return re.findall(rf"(?:^\s*|,\s*){re.escape(name)}=([^,\s]+)", fields)


def parse_current_display_size(output: str) -> models.ScreenSize | None:
    """从 dumpsys display 的默认活动显示 viewport 读取当前方向逻辑尺寸。"""
    candidates: set[models.ScreenSize] = set()
    for match in _DISPLAY_VIEWPORT_BLOCK.finditer(output):
        fields = match.group(1)
        # Treat viewport identity fields as exact comma-delimited values.
        # Prefix matches and duplicate/conflicting fields cannot select a
        # potentially different coordinate space.
        display_ids = _viewport_field_values(fields, "displayId")
        if len(display_ids) != 1 or display_ids[0] != "0":
            continue
        valid_values = _viewport_field_values(fields, "valid")
        if len(valid_values) > 1 or (
            valid_values and valid_values[0].lower() != "true"
        ):
            continue
        active_values = _viewport_field_values(fields, "isActive")
        if len(active_values) > 1 or (
            active_values and active_values[0].lower() != "true"
        ):
            continue
        display_types = _viewport_field_values(fields, "type")
        if len(display_types) > 1 or (
            display_types and display_types[0] != "INTERNAL"
        ):
            continue
        frames = list(_LOGICAL_FRAME.finditer(fields))
        if len(frames) != 1:
            continue
        values = frames[0].groups()
        if any(not re.fullmatch(r"-?[0-9]{1,10}", value) for value in values):
            raise errors.DeviceInfoError("默认显示逻辑坐标不是有效的 Android 整数")
        left, top, right, bottom = (int(value) for value in values)
        if any(not -(2**31) <= value < 2**31 for value in (left, top, right, bottom)):
            raise errors.DeviceInfoError("默认显示逻辑坐标超出 Android 整数范围")
        width, height = right - left, bottom - top
        if width > 2**31 - 1 or height > 2**31 - 1:
            raise errors.DeviceInfoError("默认显示逻辑尺寸超出 Android 整数范围")
        if width > 0 and height > 0:
            candidates.add(models.ScreenSize(width=width, height=height))
    if len(candidates) > 1:
        raise errors.DeviceInfoError("默认活动显示存在冲突的逻辑尺寸，无法安全确定操作坐标")
    return next(iter(candidates), None)


def require_device_serial(serial: str) -> None:
    """拒绝空或歧义目标，不允许 ADB 隐式选择当前设备。"""
    if not isinstance(serial, str) or not serial or any(
        char.isspace() or ord(char) < 32 or ord(char) == 127 for char in serial
    ):
        raise ValueError("设备序列号必须是明确的非空标识，不能包含空白或控制字符")


# ADB's host subprocess/select timeout must also be representable on Windows.
# A single command can wait at most a full day; reject instead of leaking an
# OverflowError from the host wait implementation.
_MAX_ADB_TIMEOUT_SECONDS = 86_400


def _require_timeout(timeout: float) -> None:
    try:
        valid = (
            not isinstance(timeout, bool) and isinstance(timeout, (int, float))
            and math.isfinite(timeout) and 0 < timeout <= _MAX_ADB_TIMEOUT_SECONDS
        )
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError("ADB 超时时间必须为大于零且不超过 86400 秒的有限数字")


class AdbClient:
    def __init__(
        self, executable: str = "adb", timeout: float = 15.0,
        *, bound_device: models.DeviceInfo | None = None,
    ) -> None:
        resolved = shutil.which(executable) or (
            executable if executable != "adb" else None
        )
        if resolved is None:
            raise errors.AdbNotFoundError("未找到 adb，请安装 Android Platform Tools 并配置 PATH。")
        self.executable: str = resolved
        _require_timeout(timeout)
        self.timeout = timeout
        if bound_device is not None:
            require_device_serial(bound_device.serial)
            transport = bound_device.transport_id
            if (
                not bound_device.is_ready or not isinstance(transport, str)
                or not re.fullmatch(r"[1-9][0-9]{0,19}", transport)
                or int(transport) > 2**64 - 1
            ):
                raise ValueError("绑定 ADB 连接需要已授权设备和明确传输标识")
        self._bound_device = bound_device

    def bound_to(self, device: models.DeviceInfo) -> AdbClient:
        """Create a separate, exact daemon-transport client; never fall back to serial."""
        return AdbClient(self.executable, self.timeout, bound_device=device)

    def _run(
        self,
        args: Sequence[str],
        *,
        serial: str | None = None,
        timeout: float | None = None,
        binary: bool = False,
    ) -> bytes | str:
        actual_timeout = timeout if timeout is not None else self.timeout
        _require_timeout(actual_timeout)
        command = [self.executable]
        if serial is None:
            # Only the discovery command is deliberately unscoped. A device
            # operation must never fall back to whichever handset ADB selects.
            if tuple(args) != ("devices", "-l"):
                raise ValueError("ADB 设备命令必须指定明确的设备序列号")
        else:
            require_device_serial(serial)
            bound = self._bound_device
            if bound is None:
                command.extend(["-s", serial])
            else:
                if serial != bound.serial:
                    raise ValueError("ADB 连接绑定与请求设备不一致")
                # The verification query consumes the same command budget.
                # Do not begin a device operation when that budget has expired.
                deadline = time.monotonic() + actual_timeout
                current = next(
                    (item for item in self.list_devices(timeout=actual_timeout)
                     if item.serial == serial), None
                )
                actual_timeout = deadline - time.monotonic()
                if actual_timeout <= 0:
                    raise errors.AdbCommandError(
                        [self.executable, "-t", str(bound.transport_id)], -1,
                        "ADB 连接核验超时，未发送设备命令",
                    )
                if (
                    current is None or not current.is_ready
                    or current.discovery_identity != bound.discovery_identity
                ):
                    raise errors.DeviceNotFoundError("已确认的设备连接失效，禁止向替换连接发送命令")
                assert bound.transport_id is not None
                # adb(1) -t ID selects a transport in this ADB daemon, not
                # simply whichever device now has the same serial.
                command.extend(["-t", bound.transport_id])
        command.extend(args)
        # ADB may echo input text in stderr and TimeoutExpired retains the
        # actual argv. Diagnostics must never persist text merely because sending failed.
        sensitive_text = tuple(args[:3]) == ("shell", "input", "text")
        diagnostic_command = (
            command[:len(command) - len(args) + 3] + ["<文本已隐藏>"]
            if sensitive_text else command
        )
        failure: errors.MobibotError | None = None
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                check=False,
                timeout=actual_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            if not sensitive_text:
                raise errors.AdbCommandError(command, -1, "ADB 命令执行超时") from exc
            failure = errors.AdbCommandError(diagnostic_command, -1, "ADB 文本输入超时")
        except OSError as exc:
            if not sensitive_text:
                raise errors.AdbNotFoundError(f"无法启动 ADB：{exc}") from exc
            failure = errors.AdbNotFoundError("无法启动 ADB 文本输入命令（详细输出已隐藏）")
        # Raise outside the exception handler so the original subprocess
        # exception with unredacted command/output is not a chained context.
        if failure is not None:
            raise failure

        if result.returncode != 0:
            stderr = (
                "设备端文本输入失败（详细输出已隐藏）"
                if sensitive_text else result.stderr.decode("utf-8", errors="replace")
            )
            raise errors.AdbCommandError(diagnostic_command, result.returncode, stderr)
        if binary:
            return result.stdout
        if serial is None:
            try:
                return result.stdout.decode("utf-8", errors="strict")
            except UnicodeDecodeError as exc:
                raise errors.DeviceInfoError("ADB 设备发现返回无效 UTF-8") from exc
        return result.stdout.decode("utf-8", errors="replace")

    def list_devices(self, *, timeout: float | None = None) -> list[models.DeviceInfo]:
        output = (
            self._run(["devices", "-l"]) if timeout is None
            else self._run(["devices", "-l"], timeout=timeout)
        )
        assert isinstance(output, str)
        lines = output.splitlines()
        header = next(
            (
                index for index, line in enumerate(lines)
                if line.strip() == "List of devices attached"
            ),
            None,
        )
        if header is None:
            raise errors.DeviceInfoError("ADB 设备列表缺少有效表头")
        devices: list[models.DeviceInfo] = []
        seen_serials: set[str] = set()
        seen_transport_ids: set[str] = set()
        for line in lines[header + 1:]:
            fields = line.split()
            if len(fields) < 2:
                continue
            serial, raw_state = fields[0], fields[1]
            # Daemon diagnostics are not device records.
            if serial == "*":
                continue
            try:
                require_device_serial(serial)
                if "\ufffd" in serial:
                    raise ValueError("设备标识包含替换字符")
            except ValueError as exc:
                raise errors.DeviceInfoError("ADB 设备列表包含无效序列号") from exc
            if serial in seen_serials:
                raise errors.DeviceInfoError("ADB 设备列表包含重复序列号，无法唯一确认设备")
            seen_serials.add(serial)
            state = {
                "device": models.DeviceState.DEVICE,
                "offline": models.DeviceState.OFFLINE,
                "unauthorized": models.DeviceState.UNAUTHORIZED,
            }.get(raw_state, models.DeviceState.UNKNOWN)
            metadata: dict[str, str] = {}
            for item in fields[2:]:
                if ":" not in item:
                    continue
                key, value = item.split(":", 1)
                if key in {"model", "product", "device", "transport_id"} and (
                    key in metadata and metadata[key] != value
                ):
                    raise errors.DeviceInfoError("ADB 设备列表包含歧义身份字段")
                metadata[key] = value
            transport = metadata.get("transport_id")
            if transport is not None:
                if (
                    not re.fullmatch(r"[1-9][0-9]{0,19}", transport)
                    or int(transport) > 2**64 - 1
                    or transport in seen_transport_ids
                ):
                    raise errors.DeviceInfoError("ADB 设备列表包含无效或重复传输标识")
                seen_transport_ids.add(transport)
            devices.append(
                models.DeviceInfo(
                    serial=serial,
                    state=state,
                    model=metadata.get("model"),
                    product=metadata.get("product"),
                    device=metadata.get("device"),
                    transport_id=transport,
                )
            )
        return devices

    def get_device_info(self, serial: str) -> models.DeviceInfo:
        """获取设备连接状态及 Android 版本、API 级别和逻辑屏幕尺寸。

        未授权或离线设备只返回 ADB 可见的基础信息，不对其执行 shell 命令。
        """
        require_device_serial(serial)
        device = next(
            (item for item in self.list_devices() if item.serial == serial),
            None,
        )
        if device is None:
            raise errors.DeviceNotFoundError(f"未发现设备：{serial}")
        if not device.is_ready:
            return device

        # Freeze a known transport for the whole detail request, not just the
        # eventual result. A serial can refer to a replacement before the
        # final discovery check; never query that replacement by accident.
        detail_client = (
            self.bound_to(device)
            if self._bound_device is None and device.transport_id is not None else self
        )
        android_version = (
            detail_client.shell(serial, "getprop", "ro.build.version.release").strip() or None
        )
        api_output = detail_client.shell(serial, "getprop", "ro.build.version.sdk").strip()
        android_api_level = (
            int(api_output) if re.fullmatch(r"[0-9]{1,9}", api_output) else None
        )
        if android_api_level == 0:
            android_api_level = None

        try:
            screen_size = detail_client.get_screen_size(serial)
        except errors.DeviceInfoError:
            # 屏幕尺寸属于可选详情；尺寸解析失败不能丢失其他设备信息。
            screen_size = None

        # Detail queries can span disconnect, revocation or reconnection.
        # The final discovery result is authoritative; never attach previous
        # transport details to a replacement sharing the same serial.
        latest = next(
            (item for item in self.list_devices() if item.serial == serial),
            None,
        )
        if latest is None:
            raise errors.DeviceNotFoundError(f"读取详情期间设备已断开：{serial}")
        if not latest.is_ready:
            return latest
        if latest.discovery_identity != device.discovery_identity:
            raise errors.DeviceInfoError("读取详情期间设备连接身份已变化，请重新读取")

        return models.DeviceInfo(
            serial=latest.serial,
            state=latest.state,
            model=latest.model,
            product=latest.product,
            device=latest.device,
            android_version=android_version,
            android_api_level=android_api_level,
            screen_size=screen_size,
            transport_id=latest.transport_id,
        )

    def wait_for_device(self, serial: str, *, timeout: float = 60.0) -> models.DeviceInfo:
        """等待指定设备恢复为可操作状态，并返回最新设备信息。

        timeout 覆盖等待命令和最终授权状态检查；超时抛出 errors.AdbCommandError。
        命令返回后再次检查设备授权状态，避免把 unauthorized 或迟到结果当作已连接。
        """
        require_device_serial(serial)
        _require_timeout(timeout)

        deadline = time.monotonic() + timeout
        self._run(["wait-for-device"], serial=serial, timeout=timeout)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise errors.AdbCommandError(
                [self.executable, "wait-for-device"], -1, "ADB 等待设备及授权核验超时",
            )
        device = next(
            (item for item in self.list_devices(timeout=remaining) if item.serial == serial),
            None,
        )
        if time.monotonic() >= deadline:
            raise errors.AdbCommandError(
                [self.executable, "wait-for-device"], -1, "ADB 等待设备及授权核验超时",
            )
        if device is None or not device.is_ready:
            state = device.state.value if device else "未发现"
            raise errors.DeviceNotFoundError(
                f"设备 {serial} 等待重连后仍不可操作，状态：{state}"
            )
        if self._bound_device is not None and (
            device.discovery_identity != self._bound_device.discovery_identity
        ):
            # wait-for-device was sent to the approved transport; a subsequent
            # discovery with the same serial is not proof that transport survived.
            raise errors.DeviceNotFoundError("设备等待期间已确认的连接发生变化，拒绝使用替换连接")
        return device

    def get_screen_size(self, serial: str) -> models.ScreenSize:
        """读取当前方向的默认显示逻辑尺寸，优先解析 DisplayViewport。

        wm size 描述 WindowManager 的尺寸配置，不能单独保证宽高顺序
        已按当前旋转调整。优先使用 dumpsys display 的 logicalFrame；
        不支持该格式的旧系统再回退到 wm size。
        """
        require_device_serial(serial)
        display_output = ""
        try:
            display_output = self.shell(serial, "dumpsys", "display")
        except errors.AdbCommandError:
            # 部分 OEM/旧系统可能不允许读取 display 服务，保留 wm size 兼容路径。
            pass
        current_size = parse_current_display_size(display_output)
        if current_size is not None:
            return current_size

        size_output = self.shell(serial, "wm", "size")
        # Override explicitly supersedes physical size regardless of output order.
        # Conflicting or malformed values cannot safely define a coordinate space.
        matches: dict[str, set[tuple[int, int]]] = {"Physical": set(), "Override": set()}
        for line in size_output.splitlines():
            field = re.fullmatch(r"\s*(Physical|Override) size:\s*(.*?)\s*", line)
            if field is None:
                continue
            dimensions = re.fullmatch(r"([0-9]{1,10})x([0-9]{1,10})", field.group(2))
            if dimensions is None:
                raise errors.DeviceInfoError("wm size 返回了无效屏幕尺寸")
            width, height = (int(value) for value in dimensions.groups())
            if width >= 2**31 or height >= 2**31:
                raise errors.DeviceInfoError("wm size 屏幕尺寸超出 Android 整数范围")
            matches[field.group(1)].add((width, height))
        selected = matches["Override"] or matches["Physical"]
        if not selected:
            raise errors.DeviceInfoError(
                "无法解析设备当前屏幕尺寸；dumpsys display 与 wm size 均未提供有效尺寸。"
                f" wm size 输出：{size_output.strip()}"
            )
        if len(selected) != 1:
            raise errors.DeviceInfoError("wm size 返回冲突的屏幕尺寸，无法安全确定操作坐标")
        width, height = next(iter(selected))
        try:
            return models.ScreenSize(width=width, height=height)
        except ValueError as exc:
            raise errors.DeviceInfoError(
                f"设备返回了无效屏幕尺寸：{size_output.strip()}"
            ) from exc

    def shell(
        self, serial: str, *args: str, timeout: float | None = None
    ) -> str:
        require_device_serial(serial)
        output = self._run(["shell", *args], serial=serial, timeout=timeout)
        assert isinstance(output, str)
        return output

    def screenshot(self, serial: str) -> bytes:
        require_device_serial(serial)
        output = self._run(["exec-out", "screencap", "-p"], serial=serial, binary=True)
        assert isinstance(output, bytes)
        try:
            models.validate_png_payload(output)
        except (TypeError, ValueError) as error:
            raise errors.AdbCommandError(
                [self.executable, "-s", serial, "exec-out", "screencap", "-p"],
                0,
                f"设备返回内容不是完整有效 PNG 图片：{error}",
            ) from error
        return output
