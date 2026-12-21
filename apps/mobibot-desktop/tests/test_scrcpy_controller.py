"""scrcpy 参数、配置和可执行程序发现测试。"""

from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QProcess

from mobibot_desktop.scrcpy import ScrcpyConfig, ScrcpyError
from mobibot_desktop.scrcpy.controller import (\n    ScrcpyController,\n    build_scrcpy_arguments,\n    find_scrcpy,\n)


def test_build_arguments_selects_exact_device_and_disables_audio() -> None:
    config = ScrcpyConfig(
        serial="192.168.1.20:5555",
        max_size=1280,
        max_fps=60,
        video_bit_rate="6M",
        window_title="Mobibot 测试窗口",
    )

    assert build_scrcpy_arguments(config) == [
        "--serial=192.168.1.20:5555",
        "--max-size=1280",
        "--max-fps=60",
        "--video-bit-rate=6M",
        "--window-title=Mobibot 测试窗口",
        "--no-audio",
    ]


def test_audio_can_be_enabled() -> None:
    config = ScrcpyConfig(serial="device-1", no_audio=False)
    assert "--no-audio" not in build_scrcpy_arguments(config)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"serial": ""}, "设备序列号"),
        ({"serial": "device", "max_size": 100}, "最大边长"),
        ({"serial": "device", "max_fps": 0}, "帧率"),
        ({"serial": "device", "video_bit_rate": "8M;bad"}, "码率"),
        ({"serial": "device", "window_title": " "}, "窗口标题"),
    ],
)
def test_invalid_config_is_rejected(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ScrcpyConfig(**kwargs)  # type: ignore[arg-type]


def test_find_scrcpy_accepts_explicit_existing_path(tmp_path: Path) -> None:
    executable = tmp_path / "scrcpy.exe"
    executable.write_bytes(b"test")
    assert find_scrcpy(executable) == str(executable.resolve())


def test_find_scrcpy_rejects_missing_explicit_path(tmp_path: Path) -> None:
    with pytest.raises(ScrcpyError, match="不存在"):
        find_scrcpy(tmp_path / "missing.exe")



def test_stale_stop_timer_cannot_kill_restarted_scrcpy_process() -> None:
    class FakeProcess:
        def __init__(self) -> None:
            self.killed = False

        def state(self) -> QProcess.ProcessState:
            return QProcess.ProcessState.Running

        def kill(self) -> None:
            self.killed = True

    app = QCoreApplication.instance() or QCoreApplication([])
    controller = ScrcpyController()
    process = FakeProcess()
    controller._process = process  # type: ignore[assignment]
    controller._generation = 2

    controller._kill_if_running(1)
    assert not process.killed

    controller._kill_if_running(2)
    assert process.killed
    controller.deleteLater()
    app.processEvents()
