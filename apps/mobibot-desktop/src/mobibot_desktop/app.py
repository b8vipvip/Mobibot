"""Mobibot 桌面应用入口。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .main_window import MainWindow


def main() -> int:
    smoke_test = "--smoke-test" in sys.argv
    qt_arguments = [argument for argument in sys.argv if argument != "--smoke-test"]
    app = QApplication(qt_arguments)
    app.setApplicationName("Mobibot")
    app.setOrganizationName("Mobibot")
    window = MainWindow(auto_scan_devices=not smoke_test)
    window.show()
    if smoke_test:
        app.processEvents()
        if not window.isVisible() or not window.close():
            return 1
        app.processEvents()
        if window.isVisible():
            return 1
        # The CI harness uses a fresh path. A zero exit without this receipt
        # cannot establish that the packaged GUI actually opened and closed.
        receipt = os.environ.get("MOBIBOT_SMOKE_RECEIPT")
        if receipt:
            with Path(receipt).open("x", encoding="utf-8") as stream:
                stream.write("mobibot-smoke-ok-v1\n")
        return 0
    return app.exec()
