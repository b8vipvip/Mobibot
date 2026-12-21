"""SDK 统一异常定义。"""


class MobibotError(Exception):
    """所有 Mobibot 可预期错误的基类。"""


class AdbNotFoundError(MobibotError):
    """系统中找不到 ADB 可执行文件。"""


class AdbCommandError(MobibotError):
    """ADB 命令执行失败。"""

    def __init__(self, command: list[str], returncode: int, stderr: str) -> None:
        self.command = command
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(
            f"ADB 命令执行失败（退出码 {returncode}）：{' '.join(command)}；{stderr.strip()}"
        )


class DeviceNotFoundError(MobibotError):
    """指定序列号的设备不存在或未处于可操作状态。"""


class DeviceInfoError(MobibotError):
    """无法从设备读取或解析设备信息。"""


class AppNotFoundError(MobibotError):
    """设备上不存在指定 Android 应用包。"""


class ScreenCaptureError(MobibotError):
    """设备屏幕截图不是有效的 PNG 图像或无法解析图像尺寸。"""
