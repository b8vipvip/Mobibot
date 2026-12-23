"""Mobibot 桌面应用入口。"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .main_window import MainWindow


def main() -> int:
    smoke_test = "--smoke-test" in sys.argv
    qt_arguments = [argument for argument in sys.argv if argument != "--smoke-test"]
    app = QApplication(qt_arguments)
    app.setApplicationName("Mobibot")
    app.setOrganizationName("Mobibot")
    window = MainWindow()
    window.show()
    if smoke_test:
        app.processEvents()
        window.close()
        app.processEvents()
        return 0
    return app.exec()
