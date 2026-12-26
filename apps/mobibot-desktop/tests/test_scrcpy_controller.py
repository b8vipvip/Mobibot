"""scrcpy 参数、配置和可执行程序发现测试。"""

from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QProcess

from mobibot_desktop.scrcpy import ScrcpyConfig, ScrcpyError
from mobibot_desktop.scrcpy.controller import (
    ScrcpyController,
    build_scrcpy_arguments,
    find_scrcpy,
)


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


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"serial": 123}, "序列号"),
        ({"serial": "phone", "max_size": 1600.5}, "最大边长"),
        ({"serial": "phone", "max_size": True}, "最大边长"),
        ({"serial": "phone", "max_fps": 30.5}, "帧率"),
        ({"serial": "phone", "max_fps": True}, "帧率"),
        ({"serial": "phone", "video_bit_rate": 8}, "码率"),
        ({"serial": "phone", "no_audio": 1}, "布尔值"),
        ({"serial": "phone", "window_title": 123}, "窗口标题"),
    ],
)
def test_scrcpy_config_rejects_invalid_field_types(
    kwargs: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        ScrcpyConfig(**kwargs)  # type: ignore[arg-type]


def test_repeated_stop_requests_only_terminate_once(monkeypatch) -> None:
    class FakeProcess:
        calls = 0

        def state(self):
            return QProcess.ProcessState.Running

        def terminate(self):
            self.calls += 1

    app = QCoreApplication.instance() or QCoreApplication([])
    controller = ScrcpyController()
    process = FakeProcess()
    controller._process = process
    controller.stop()
    timer = controller._stop_timer
    assert timer is not None and timer.isActive()
    controller.stop()
    assert process.calls == 1
    assert controller._stop_timer is timer
    controller._clear_stop_timer()
    controller.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("delay", [True, 0.5, -1, 10_001, 2**31, "1"])
def test_invalid_stop_timeout_is_rejected_before_terminate(delay):
    class FakeProcess:
        called = False

        def state(self):
            return QProcess.ProcessState.Running

        def terminate(self):
            self.called = True

    app = QCoreApplication.instance() or QCoreApplication([])
    controller = ScrcpyController()
    process = FakeProcess()
    controller._process = process
    try:
        with pytest.raises(ValueError, match="停止等待时间"):
            controller.stop(delay)
        assert not process.called
        assert not controller._stopping
        assert controller._stop_timer is None
    finally:
        controller.deleteLater()
        app.processEvents()


def test_stop_timer_is_parent_owned_and_removed_on_finish():
    class FakeProcess:
        def state(self):
            return QProcess.ProcessState.Running

        def terminate(self):
            pass

    app = QCoreApplication.instance() or QCoreApplication([])
    controller = ScrcpyController()
    process = FakeProcess()
    controller._process = process
    try:
        controller.stop()
        old_timer = controller._stop_timer
        assert old_timer is not None and old_timer.parent() is controller
        controller._on_finished(0, QProcess.ExitStatus.NormalExit, process)
        assert controller._stop_timer is None
        assert not old_timer.isActive()
        controller._generation += 1
        controller.stop()
        new_timer = controller._stop_timer
        assert new_timer is not old_timer
        controller._stop_timeout(old_timer, controller._generation - 1)
        assert controller._stop_timer is new_timer and new_timer.isActive()
        controller._clear_stop_timer()
    finally:
        controller.deleteLater()
        app.processEvents()


def test_window_host_resizes_native_child_on_top_level_screen_change(monkeypatch) -> None:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QWidget

    from mobibot_desktop.scrcpy import win32_window

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(win32_window.sys, "platform", "win32")
    parent = QWidget()
    container = QWidget(parent)
    host = win32_window.Win32WindowHost(container, "Mobibot test", parent)
    calls: list[str] = []
    monkeypatch.setattr(host, "_resize_child", lambda: calls.append("resize") or True)

    try:
        host.eventFilter(parent, QEvent(QEvent.Type.ScreenChangeInternal))
        assert calls == ["resize"]

        dpr_change = getattr(QEvent.Type, "DevicePixelRatioChange", None)
        if dpr_change is not None:
            host.eventFilter(parent, QEvent(dpr_change))
            assert calls == ["resize", "resize"]

        host.eventFilter(container, QEvent(QEvent.Type.Resize))
        assert calls[-1] == "resize"
    finally:
        parent.close()
        host.deleteLater()
        app.processEvents()


def test_intentional_stop_crash_preserves_finish_without_failure() -> None:
    app = QCoreApplication.instance() or QCoreApplication([])
    controller = ScrcpyController()
    process = controller._process
    errors = []
    finishes = []
    starts = []
    controller.failed.connect(errors.append)
    controller.finished.connect(lambda code, status: finishes.append((code, status)))
    controller.started.connect(lambda: starts.append(True))

    controller._stopping = True
    controller._on_started(process)
    controller._on_error(QProcess.ProcessError.Crashed, process)
    assert starts == []
    assert errors == []
    controller._on_finished(1, QProcess.ExitStatus.CrashExit, process)
    assert finishes == [(1, QProcess.ExitStatus.CrashExit)]
    assert not controller._stopping
    controller._on_error(QProcess.ProcessError.Crashed, process)
    assert len(errors) == 1
    controller.deleteLater()
    app.processEvents()


def test_stale_process_signals_cannot_affect_current_projection() -> None:
    app = QCoreApplication.instance() or QCoreApplication([])
    controller = ScrcpyController()
    previous = controller._process
    current = controller._new_process()
    controller._process = current
    controller._stopping = True
    events = []
    controller.started.connect(lambda: events.append("start"))
    controller.output_received.connect(events.append)
    controller.failed.connect(events.append)
    controller.finished.connect(lambda *_: events.append("finish"))

    controller._on_started(previous)
    controller._read_stdout(previous)
    controller._read_stderr(previous)
    controller._on_error(QProcess.ProcessError.FailedToStart, previous)
    controller._on_finished(1, QProcess.ExitStatus.CrashExit, previous)
    assert events == []
    assert controller._stopping

    controller._on_finished(0, QProcess.ExitStatus.NormalExit, current)
    assert events == ["finish"]
    assert not controller._stopping
    controller.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("serial", ["phone 1", "phone\n", "phone\x00"])
def test_scrcpy_requires_an_unambiguous_device_serial(serial) -> None:
    with pytest.raises(ValueError, match="设备序列号"):
        ScrcpyConfig(serial=serial)


def test_scrcpy_process_id_is_live_and_never_reuses_stopped_pid():
    class Process:
        running = True
        pid = 321

        def state(self):
            return QProcess.ProcessState.Running if self.running else QProcess.ProcessState.NotRunning

        def processId(self):
            return self.pid

    app = QCoreApplication.instance() or QCoreApplication([])
    controller = ScrcpyController()
    process = Process()
    controller._process = process
    try:
        assert controller.process_id == 321
        process.running = False
        assert controller.process_id is None
        process.running = True
        process.pid = 777
        assert controller.process_id == 777
    finally:
        controller.deleteLater()
        app.processEvents()
