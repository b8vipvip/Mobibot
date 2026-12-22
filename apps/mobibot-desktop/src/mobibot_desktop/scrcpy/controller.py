"""scrcpy 进程适配层：只调用官方可执行程序，不复制其私有 socket 协议。"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal


class ScrcpyError(RuntimeError):
    """scrcpy 配置或进程生命周期错误。"""


@dataclass(frozen=True, slots=True)
class ScrcpyConfig:
    """单设备投屏启动参数。"""

    serial: str
    max_size: int = 1600
    max_fps: int = 30
    video_bit_rate: str = "8M"
    no_audio: bool = True
    window_title: str = "Mobibot 手机投屏"

    def __post_init__(self) -> None:
        if not isinstance(self.serial, str) or not self.serial.strip():
            raise ValueError("设备序列号必须是非空字符串")
        if (
            isinstance(self.max_size, bool)
            or not isinstance(self.max_size, int)
            or not 256 <= self.max_size <= 8192
        ):
            raise ValueError("投屏最大边长必须是 256 到 8192 之间的整数")
        if (
            isinstance(self.max_fps, bool)
            or not isinstance(self.max_fps, int)
            or not 1 <= self.max_fps <= 240
        ):
            raise ValueError("投屏帧率必须是 1 到 240 之间的整数")
        if not isinstance(self.video_bit_rate, str) or not re.fullmatch(
            r"[1-9]\d*(?:K|M|G)?", self.video_bit_rate, re.IGNORECASE
        ):
            raise ValueError("视频码率格式无效，例如 8M 或 8000000")
        if not isinstance(self.no_audio, bool):
            raise ValueError("是否关闭音频必须是布尔值")
        if not isinstance(self.window_title, str) or not self.window_title.strip():
            raise ValueError("投屏窗口标题必须是非空字符串")


def build_scrcpy_arguments(config: ScrcpyConfig) -> list[str]:
    """构造参数数组；禁止 shell 拼接，避免序列号/标题注入命令。"""
    args = [
        f"--serial={config.serial}",
        f"--max-size={config.max_size}",
        f"--max-fps={config.max_fps}",
        f"--video-bit-rate={config.video_bit_rate}",
        f"--window-title={config.window_title}",
    ]
    if config.no_audio:
        args.append("--no-audio")
    return args


def find_scrcpy(executable: str | Path | None = None) -> str:
    """查找 scrcpy 可执行程序，支持显式路径和 PATH。"""
    if executable is not None:
        candidate = Path(executable).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        raise ScrcpyError(f"指定的 scrcpy 程序不存在：{candidate}")
    discovered = shutil.which("scrcpy") or shutil.which("scrcpy.exe")
    if discovered:
        return discovered
    raise ScrcpyError(
        "未找到 scrcpy。请安装官方 scrcpy，并将 scrcpy.exe 所在目录加入 PATH。"
    )


def get_scrcpy_version(executable: str | Path | None = None) -> str:
    """读取客户端版本；不解析或依赖 scrcpy 私有协议。"""
    program = find_scrcpy(executable)
    try:
        result = subprocess.run(
            [program, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ScrcpyError(f"读取 scrcpy 版本失败：{exc}") from exc
    output = (result.stdout or result.stderr).strip()
    if result.returncode != 0 or not output:
        raise ScrcpyError(f"scrcpy 版本检测失败：{output or result.returncode}")
    return output.splitlines()[0]


class ScrcpyController(QObject):
    """使用 Qt QProcess 管理 scrcpy，避免阻塞 GUI 线程。"""

    started = Signal()
    output_received = Signal(str)
    failed = Signal(str)
    finished = Signal(int, QProcess.ExitStatus)

    def __init__(
        self,
        executable: str | Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._configured_executable = executable
        self._generation = 0
        self._stopping = False
        self._process = QProcess(self)
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self._process.started.connect(self.started)
        self._process.readyReadStandardOutput.connect(self._read_stdout)
        self._process.readyReadStandardError.connect(self._read_stderr)
        self._process.errorOccurred.connect(self._on_error)
        self._process.finished.connect(self._on_finished)

    @property
    def is_running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    def start(self, config: ScrcpyConfig) -> None:
        if self.is_running:
            raise ScrcpyError("当前 scrcpy 投屏进程仍在运行")
        program = find_scrcpy(self._configured_executable)
        self._process.setProgram(program)
        self._process.setArguments(build_scrcpy_arguments(config))
        environment = QProcessEnvironment.systemEnvironment()
        self._process.setProcessEnvironment(environment)
        self._generation += 1
        self._stopping = False
        self._process.start()

    def stop(self, terminate_timeout_ms: int = 1500) -> None:
        if terminate_timeout_ms < 0:
            raise ValueError("停止等待时间不能为负数")
        if self._process.state() == QProcess.ProcessState.NotRunning:
            return
        if self._stopping:
            return
        self._stopping = True
        generation = self._generation
        self._process.terminate()
        QTimer.singleShot(
            terminate_timeout_ms,
            lambda: self._kill_if_running(generation),
        )

    def _kill_if_running(self, expected_generation: int) -> None:
        # 旧进程的延迟强杀回调不能误杀随后启动的新投屏进程。
        if (
            expected_generation == self._generation
            and self._process.state() != QProcess.ProcessState.NotRunning
        ):
            self._process.kill()

    def _read_stdout(self) -> None:
        data = bytes(self._process.readAllStandardOutput()).decode(
            "utf-8", errors="replace"
        )
        if data:
            self.output_received.emit(data)

    def _read_stderr(self) -> None:
        data = bytes(self._process.readAllStandardError()).decode(
            "utf-8", errors="replace"
        )
        if data:
            self.output_received.emit(data)

    def _on_error(self, error: QProcess.ProcessError) -> None:
        self.failed.emit(f"scrcpy 进程错误：{error.name}")

    def _on_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        self.finished.emit(exit_code, status)
