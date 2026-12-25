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


class ScreenSizeChangedError(ScreenCaptureError):
    """已确认设备尺寸变化，尚未派发对应的旧坐标操作。"""


class ScriptExecutionError(MobibotError):
    """自动化脚本在指定步骤执行失败。"""

    def __init__(self, step_index: int, action: str, message: str) -> None:
        self.step_index = step_index
        self.action = action
        super().__init__(f"脚本第 {step_index + 1} 步（{action}）执行失败：{message}")


class ScriptCancelledError(MobibotError):
    """自动化脚本被用户或运行控制器主动取消。"""

    def __init__(self, message: str = "", *, partial_effect_possible: bool = False) -> None:
        super().__init__(message)
        self.partial_effect_possible = partial_effect_possible
