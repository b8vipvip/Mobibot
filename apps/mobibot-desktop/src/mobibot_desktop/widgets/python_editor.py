"""中文 Python 脚本编辑器：行号、语法高亮和文件读写。"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QIODevice, QRect, QSaveFile, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QTextCharFormat,
    QTextFormat,
    QSyntaxHighlighter,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class PythonSyntaxHighlighter(QSyntaxHighlighter):
    """为 Python 关键字、内置函数、字符串、数字和注释着色。"""

    def __init__(self, document) -> None:
        super().__init__(document)
        self._rules: list[tuple[re.Pattern[str], QTextCharFormat]] = []

        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor("#C586C0"))
        keyword_format.setFontWeight(QFont.Weight.Bold)
        keywords = (
            "and as assert async await break class continue def del elif else "
            "except False finally for from global if import in is lambda None "
            "nonlocal not or pass raise return True try while with yield"
        )
        self._rules.append(
            (re.compile(r"\b(?:" + "|".join(keywords.split()) + r")\b"), keyword_format)
        )

        builtin_format = QTextCharFormat()
        builtin_format.setForeground(QColor("#DCDCAA"))
        builtins = (
            "abs all any bool dict enumerate filter float int isinstance len "
            "list map max min print range reversed round set sorted str sum tuple zip"
        )
        self._rules.append(
            (re.compile(r"\b(?:" + "|".join(builtins.split()) + r")\b"), builtin_format)
        )

        string_format = QTextCharFormat()
        string_format.setForeground(QColor("#CE9178"))
        self._rules.append(
            (re.compile(r"""(?:[rRuUbBfF]{0,2})(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""), string_format)
        )

        number_format = QTextCharFormat()
        number_format.setForeground(QColor("#B5CEA8"))
        self._rules.append(
            (re.compile(r"\b(?:0[xX][0-9A-Fa-f]+|\d+(?:\.\d+)?)\b"), number_format)
        )

        comment_format = QTextCharFormat()
        comment_format.setForeground(QColor("#6A9955"))
        self._rules.append((re.compile(r"#.*$"), comment_format))

    def highlightBlock(self, text: str) -> None:
        for pattern, text_format in self._rules:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), text_format)


class _LineNumberArea(QWidget):
    def __init__(self, editor: "PythonCodeEditor") -> None:
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:
        self.editor.line_number_area_paint_event(event)


class PythonCodeEditor(QPlainTextEdit):
    """带行号和当前行高亮的 Python 代码编辑器。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.line_number_area = _LineNumberArea(self)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(QFont("Consolas", 10))
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setStyleSheet(
            "QPlainTextEdit { background: #1e1e1e; color: #d4d4d4; "
            "selection-background-color: #264f78; border: 1px solid #3c3c3c; }"
        )
        self.blockCountChanged.connect(self._update_line_number_area_width)
        self.updateRequest.connect(self._update_line_number_area)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self._update_line_number_area_width()
        self._highlight_current_line()

    def line_number_area_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_line_number_area_width(self, _count: int = 0) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_line_number_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(
                0, rect.y(), self.line_number_area.width(), rect.height()
            )
        if rect.contains(self.viewport().rect()):
            self._update_line_number_area_width()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        contents = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(contents.left(), contents.top(), self.line_number_area_width(), contents.height())
        )

    def line_number_area_paint_event(self, event) -> None:
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor("#252526"))
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + int(self.blockBoundingRect(block).height())

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.setPen(QColor("#858585"))
                painter.drawText(
                    0, top, self.line_number_area.width() - 6,
                    self.fontMetrics().height(), Qt.AlignmentFlag.AlignRight,
                    str(block_number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + int(self.blockBoundingRect(block).height())
            block_number += 1

    def _highlight_current_line(self) -> None:
        selections = []
        if not self.isReadOnly():
            from PySide6.QtWidgets import QTextEdit

            selection = QTextEdit.ExtraSelection()
            selection.format.setBackground(QColor("#2a2d2e"))
            selection.format.setProperty(
                QTextFormat.Property.FullWidthSelection, True
            )
            selection.cursor = self.textCursor()
            selection.cursor.clearSelection()
            selections.append(selection)
        self.setExtraSelections(selections)


class PythonEditorPanel(QWidget):
    """可编辑、插入、打开和保存 Python 文件的桌面工作区。"""

    status_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._file_path: Path | None = None

        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.new_button = QPushButton("新建")
        self.open_button = QPushButton("打开")
        self.save_button = QPushButton("保存")
        self.save_as_button = QPushButton("另存为")
        self.file_label = QLabel("未保存的脚本")
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.new_button.clicked.connect(self.new_file)
        self.open_button.clicked.connect(self.open_dialog)
        self.save_button.clicked.connect(self.save_current)
        self.save_as_button.clicked.connect(self.save_as_dialog)
        for button in (self.new_button, self.open_button, self.save_button, self.save_as_button):
            toolbar.addWidget(button)
        toolbar.addWidget(self.file_label, 1)
        layout.addLayout(toolbar)

        self.editor = PythonCodeEditor()
        self.highlighter = PythonSyntaxHighlighter(self.editor.document())
        self.editor.setPlaceholderText(
            "# 在这里编写 Mobibot Python 自动化脚本\n"
            "from mobibot import AdbClient, Phone\n\n"
            "phone = Phone(AdbClient(), \"设备序列号\")\n"
            "phone.tap(100, 200)\n"
        )
        layout.addWidget(self.editor, 1)

    @property
    def file_path(self) -> Path | None:
        return self._file_path

    def code(self) -> str:
        return self.editor.toPlainText()

    def set_code(self, source: str) -> None:
        self.editor.setPlainText(source)

    def insert_code(self, source: str) -> None:
        cursor = self.editor.textCursor()
        cursor.insertText(source)
        self.editor.setTextCursor(cursor)
        self.editor.setFocus()

    def _ask_unsaved_changes(self) -> str:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("脚本有未保存的修改")
        dialog.setText("要先保存当前 Python 脚本的修改吗？")
        save = dialog.addButton("保存", QMessageBox.ButtonRole.AcceptRole)
        discard = dialog.addButton("不保存", QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        clicked = dialog.clickedButton()
        decision = "save" if clicked is save else "discard" if clicked is discard else "cancel"
        dialog.deleteLater()
        return decision

    def confirm_replace_document(self) -> bool:
        if not self.editor.document().isModified():
            return True
        decision = self._ask_unsaved_changes()
        if decision == "save":
            return self.save_current()
        return decision == "discard"

    def new_file(self) -> None:
        if not self.confirm_replace_document():
            return
        self._file_path = None
        self.file_label.setText("未保存的脚本")
        self.editor.clear()
        self.editor.document().setModified(False)
        self.status_changed.emit("已新建 Python 脚本。")

    def load_file(self, path: str | Path) -> bool:
        source = Path(path)
        try:
            content = source.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            self.status_changed.emit(f"打开脚本失败：{exc}")
            return False
        self.set_code(content)
        self.editor.document().setModified(False)
        self._file_path = source
        self.file_label.setText(str(source))
        self.status_changed.emit(f"已打开 Python 脚本：{source}")
        return True

    def save_file(self, path: str | Path | None = None) -> bool:
        target = Path(path) if path is not None else self._file_path
        if target is None:
            self.status_changed.emit("请先选择脚本保存位置。")
            return False
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            payload = self.code().encode("utf-8")
            output = QSaveFile(str(target))
            output.setDirectWriteFallback(False)
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())
            if output.write(payload) != len(payload):
                error = output.errorString()
                output.cancelWriting()
                raise OSError(error)
            if not output.commit():
                raise OSError(output.errorString())
        except (OSError, UnicodeError) as exc:
            self.status_changed.emit(f"保存脚本失败：{exc}")
            return False
        self.editor.document().setModified(False)
        self._file_path = target
        self.file_label.setText(str(target))
        self.status_changed.emit(f"Python 脚本已保存：{target}")
        return True

    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 Python 脚本", "", "Python 文件 (*.py);;所有文件 (*)"
        )
        if path and self.confirm_replace_document():
            self.load_file(path)

    def save_current(self) -> bool:
        if self._file_path is None:
            return self.save_as_dialog()
        return self.save_file()

    def save_as_dialog(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 Python 脚本", "未命名.py", "Python 文件 (*.py)"
        )
        if not path:
            return False
        target = Path(path)
        if target.suffix.lower() != ".py":
            target = target.with_suffix(".py")
        return self.save_file(target)
