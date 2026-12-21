"""Mobibot 桌面应用入口。"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Mobibot")
    app.setOrganizationName("Mobibot")
    window = MainWindow()
    window.show()
    return app.exec()
