"""Classify observed Python process exit without inferring a successful cancellation."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PythonProcessOutcome:
    message: str
    diagnostic: bool


def describe_python_exit(
    code: int, *, started: bool, normal_exit: bool, stop_requested: bool
) -> PythonProcessOutcome:
    if not started:
        return PythonProcessOutcome("Python 解释器启动失败", False)
    if normal_exit and code == 0:
        suffix = "（已收到停止请求，但主进程正常完成）" if stop_requested else ""
        return PythonProcessOutcome("Python 脚本运行完成" + suffix, False)
    if stop_requested and not normal_exit:
        return PythonProcessOutcome(
            "Python 脚本已停止（主进程异常退出，子进程和设备动作状态仍需核对）",
            False,
        )
    suffix = "（停止请求已发送，但进程仍以错误码退出）" if stop_requested else ""
    return PythonProcessOutcome(f"Python 脚本退出，退出码 {code}" + suffix, True)
