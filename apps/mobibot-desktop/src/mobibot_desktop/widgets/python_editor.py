"""中文 Python 脚本编辑器：行号、语法高亮和文件读写。"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QTextCharFormat,
    QTextFormat,
    QSyntaxHighlighter,
)
from PySide6.QtWidgets import (
    QDialog,
    QLineEdit,
    QListWidget,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


from mobibot import AutomationSession, Phone

from ..file_io import write_utf8_atomically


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


_HELP = {
    "tap": "点击指定屏幕像素坐标", "swipe": "从起点滑动到终点，时长单位为秒",
    "press": "发送 Android 按键，例如 KEYCODE_BACK", "text": "输入文字",
    "screenshot": "获取 PNG 截图", "screen_size": "读取屏幕尺寸",
    "find_image": "查找模板图像", "find_color": "查找颜色", "find_text": "识别文字",
    "wait_for_text": "等待文字出现", "wait_for_image": "等待图像出现",
    "wait_for_color": "等待颜色出现", "tap_text": "定位并点击文字",
    "tap_image": "定位并点击图像", "tap_color": "定位并点击颜色",
    "is_app_installed": "检查应用是否安装", "launch_app": "启动应用", "stop_app": "停止应用",
}


class SdkDialog(QDialog):
    def __init__(self, parent, prefix=""):
        super().__init__(parent)
        self.setWindowTitle("SDK 补全与 API 帮助")
        self.resize(600, 440)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索方法名或中文用途")
        self.options = QListWidget()
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.insert = QPushButton("插入调用")
        for widget in (self.search, self.options, self.detail, self.insert):
            layout.addWidget(widget)
        self.entries = {}
        for receiver, cls in (("phone", Phone), ("automation", AutomationSession)):
            for name, method in inspect.getmembers(cls, inspect.isfunction):
                if name.startswith("_"):
                    continue
                key = f"{receiver}.{name}"
                sig = inspect.signature(method)
                sig = sig.replace(parameters=list(sig.parameters.values())[1:])
                doc = inspect.getdoc(method) or ""
                summary = _HELP.get(name) or (doc.splitlines() or ["设备操作"])[0]
                self.entries[key] = (summary, f"{key}{sig}\n{summary}\n{doc}")
        self.search.textChanged.connect(self.filter_methods)
        self.options.currentRowChanged.connect(self.show_help)
        self.options.itemDoubleClicked.connect(lambda *_: self.accept())
        self.insert.clicked.connect(self.accept)
        self.search.setText(prefix)
        self.filter_methods(prefix)
        self.search.selectAll()

    def filter_methods(self, text):
        self.options.clear()
        for key, (summary, _) in self.entries.items():
            if text.strip().lower() in f"{key} {summary}".lower():
                self.options.addItem(f"{key}  ·  {summary}")
        self.options.setCurrentRow(0)
        self.show_help()

    def selected_method(self):
        item = self.options.currentItem()
        return item.text().split()[0] if item else None

    def show_help(self, *_):
        key = self.selected_method()
        self.detail.setPlainText(self.entries[key][1] if key else "没有匹配的方法")
        self.insert.setEnabled(bool(key))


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
        self.sdk_button = QPushButton("SDK 补全与帮助")
        self.sdk_button.setShortcut("Ctrl+Space")
        self.sdk_button.clicked.connect(self.complete_sdk)
        toolbar.addWidget(self.sdk_button)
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

    def complete_sdk(self) -> None:
        cursor = self.editor.textCursor()
        if cursor.hasSelection():
            self.status_changed.emit("请先取消选区，再定位到方法名。")
            return
        start = cursor.position()
        cursor.movePosition(cursor.MoveOperation.StartOfBlock, cursor.MoveMode.KeepAnchor)
        match = re.search(r"(?<![\w.])(?:phone|automation)\.[a-zA-Z_0-9]*$", cursor.selectedText())
        prefix = match.group() if match else ""
        cursor.setPosition(start)
        cursor.movePosition(cursor.MoveOperation.EndOfBlock, cursor.MoveMode.KeepAnchor)
        suffix = re.match(r"[a-zA-Z_0-9]*", cursor.selectedText())[0] if prefix else ""
        has_args = cursor.selectedText()[len(suffix):].startswith("(")
        revision = self.editor.document().revision()
        dialog = SdkDialog(self, prefix)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            method = dialog.selected_method()
            if not method or revision != self.editor.document().revision():
                return
            cursor.setPosition(start - len(prefix))
            cursor.setPosition(start + len(suffix), cursor.MoveMode.KeepAnchor)
            cursor.insertText(method if has_args else method + "()")
            if not has_args:
                cursor.movePosition(cursor.MoveOperation.Left)
            self.editor.setTextCursor(cursor)
            self.editor.setFocus()
        finally:
            dialog.deleteLater()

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
            write_utf8_atomically(target, self.code())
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
