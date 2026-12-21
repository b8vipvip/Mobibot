"""主窗口投屏失败后的进程清理测试。"""

from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton

from mobibot_desktop.main_window import MainWindow


def test_scrcpy_embedding_failure_stops_process_and_detaches_window() -> None:
    app = QApplication.instance() or QApplication([])

    class OverlayStub:
        hidden = False

        def hide(self) -> None:
            self.hidden = True

    class ScrcpyStub:
        stopped = False

        def stop(self) -> None:
            self.stopped = True

    class WindowHostStub:
        detached = False

        def detach(self) -> None:
            self.detached = True

    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    window.touch_overlay = OverlayStub()
    window.scrcpy = ScrcpyStub()
    window._window_host = WindowHostStub()
    window.start_mirroring_button = QPushButton()
    window.stop_mirroring_button = QPushButton()
    window.start_mirroring_button.setEnabled(False)
    window.stop_mirroring_button.setEnabled(True)

    window._on_scrcpy_failed("窗口嵌入超时")

    assert window.touch_overlay.hidden
    assert window.scrcpy.stopped
    assert window._window_host.detached
    assert window.start_mirroring_button.isEnabled()
    assert not window.stop_mirroring_button.isEnabled()

    window.deleteLater()
    app.processEvents()
    app.quit()
