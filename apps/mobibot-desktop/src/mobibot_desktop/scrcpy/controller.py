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
        if not isinstance(self.serial, str) or not self.serial or any(
            char.isspace() or ord(char) < 32 or ord(char) == 127 for char in self.serial
        ):
            raise ValueError("设备序列号必须是明确的非空标识，不能包含空白或控制字符")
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
        self._stop_timer: QTimer | None = None
        self._process = self._new_process()

    def _new_process(self) -> QProcess:
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        # Bind every signal to its own process; a queued callback from a
        # stopped/replaced projection must not change the new session.
        process.started.connect(lambda: self._on_started(process))
        process.readyReadStandardOutput.connect(lambda: self._read_stdout(process))
        process.readyReadStandardError.connect(lambda: self._read_stderr(process))
        process.errorOccurred.connect(lambda error: self._on_error(error, process))
        process.finished.connect(lambda code, status: self._on_finished(code, status, process))
        return process

    @property
    def is_running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    @property
    def process_id(self) -> int | None:
        """PID of the exact currently running child, never a cached prior PID."""
        if self._process.state() != QProcess.ProcessState.Running:
            return None
        pid = int(self._process.processId())
        return pid if pid > 0 else None

    def start(self, config: ScrcpyConfig) -> None:
        if self.is_running:
            raise ScrcpyError("当前 scrcpy 投屏进程仍在运行")
        program = find_scrcpy(self._configured_executable)
        self._clear_stop_timer()
        previous = self._process
        self._process = self._new_process()
        previous.deleteLater()
        self._process.setProgram(program)
        self._process.setArguments(build_scrcpy_arguments(config))
        environment = QProcessEnvironment.systemEnvironment()
        self._process.setProcessEnvironment(environment)
        self._generation += 1
        self._stopping = False
        self._process.start()

    def stop(self, terminate_timeout_ms: int = 1500) -> None:
        # Validate before any side effect: Qt timers require a bounded integer.
        if type(terminate_timeout_ms) is not int or not 0 <= terminate_timeout_ms <= 10_000:
            raise ValueError("停止等待时间必须是 0 到 10000 毫秒的整数")
        if self._process.state() == QProcess.ProcessState.NotRunning:
            return
        if self._stopping:
            return
        generation = self._generation
        self._clear_stop_timer()
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._stop_timeout(timer, generation))
        self._stop_timer = timer
        self._stopping = True
        try:
            # Arm fallback before terminate, whose signals may synchronously
            # finish the old process or allow a replacement to start.
            timer.start(terminate_timeout_ms)
            self._process.terminate()
        except Exception:
            if self._stop_timer is timer:
                self._clear_stop_timer()
                self._stopping = False
            raise

    def _clear_stop_timer(self) -> None:
        timer, self._stop_timer = self._stop_timer, None
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def _stop_timeout(self, owner: QTimer, generation: int) -> None:
        if owner is not self._stop_timer:
            return
        self._clear_stop_timer()
        self._kill_if_running(generation)

    def _kill_if_running(self, expected_generation: int) -> None:
        # 旧进程的延迟强杀回调不能误杀随后启动的新投屏进程。
        if (
            expected_generation == self._generation
            and self._process.state() != QProcess.ProcessState.NotRunning
        ):
            self._process.kill()

    def _on_started(self, owner: QProcess) -> None:
        if owner is self._process and not self._stopping:
            self.started.emit()

    def _read_stdout(self, owner: QProcess) -> None:
        if owner is not self._process:
            return
        data = bytes(owner.readAllStandardOutput()).decode(
            "utf-8", errors="replace"
        )
        if data:
            self.output_received.emit(data)

    def _read_stderr(self, owner: QProcess) -> None:
        if owner is not self._process:
            return
        data = bytes(owner.readAllStandardError()).decode(
            "utf-8", errors="replace"
        )
        if data:
            self.output_received.emit(data)

    def _on_error(self, error: QProcess.ProcessError, owner: QProcess) -> None:
        if owner is not self._process:
            return
        # On Windows an intentional terminate/kill can be reported as Crashed.
        # Preserve the requested rotation/reconnect lifecycle until finished.
        if self._stopping and error == QProcess.ProcessError.Crashed:
            return
        if error == QProcess.ProcessError.FailedToStart:
            self._clear_stop_timer()
            self._stopping = False
        self.failed.emit(f"scrcpy 进程错误：{error.name}")

    def _on_finished(self, exit_code: int, status: QProcess.ExitStatus, owner: QProcess) -> None:
        if owner is not self._process:
            return
        self._clear_stop_timer()
        self._stopping = False
        self.finished.emit(exit_code, status)
