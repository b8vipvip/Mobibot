"""中文 Python 脚本编辑器：行号、语法高亮和文件读写。"""

from __future__ import annotations

import codecs
import os
import sys
import inspect
import io
import json
import re
import tokenize
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QDir, QRect, QSize, Qt, Signal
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
    QComboBox,
    QTreeView,
    QSplitter,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QInputDialog,
    QVBoxLayout,
    QWidget,
)


try:
    from PySide6.QtGui import QFileSystemModel
except ImportError:
    from PySide6.QtWidgets import QFileSystemModel

import mobibot
from mobibot import AutomationSession, Phone

from ..file_io import (
    FileIdentity, file_identity, read_bytes_snapshot, read_utf8_snapshot, write_utf8_atomically,
)
from ..process_outcome import describe_python_exit
from ..verified_script import verified_script_arguments
from ..python_debugger import PythonDebugSession
from ..structured_editor_json import parse_editor_object


_AUTO_SAVE_IDENTITY = object()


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

        self._string_format = QTextCharFormat()
        self._string_format.setForeground(QColor("#CE9178"))

        number_format = QTextCharFormat()
        number_format.setForeground(QColor("#B5CEA8"))
        self._rules.append(
            (re.compile(r"\b(?:0[xX][0-9A-Fa-f]+|\d+(?:\.\d+)?)\b"), number_format)
        )

        self._comment_format = QTextCharFormat()
        self._comment_format.setForeground(QColor("#6A9955"))

    # Match a quote (optionally preceded by a Python string prefix) or a
    # comment marker, in source order. A marker inside a string is skipped.
    _literal_start = re.compile(
        r"(?:(?<!\w)(?i:br|rb|fr|rf|r|u|b|f))?"
        r"(?P<quote>\"\"\"|'''|\"|')|(?P<comment>#)"
    )
    _multiline_quotes = ("", "'''", '"""')

    @staticmethod
    def _string_end(text: str, start: int, quote: str) -> int | None:
        """Return the exclusive end of an unescaped closing delimiter."""
        index = start
        while index < len(text):
            if text[index] == "\\":
                index += 2
            elif text.startswith(quote, index):
                return index + len(quote)
            else:
                index += 1
        return None

    def highlightBlock(self, text: str) -> None:
        # Python indexes Unicode code points, whereas Qt formats UTF-16
        # offsets. Emoji and other supplementary characters take two units.
        offsets = [0]
        for character in text:
            offsets.append(offsets[-1] + (2 if ord(character) > 0xFFFF else 1))

        def apply(start: int, end: int, text_format: QTextCharFormat) -> None:
            self.setFormat(offsets[start], offsets[end] - offsets[start], text_format)

        for pattern, text_format in self._rules:
            for match in pattern.finditer(text):
                apply(match.start(), match.end(), text_format)

        previous = self.previousBlockState()
        self.setCurrentBlockState(0)
        index = 0
        if 0 < previous < len(self._multiline_quotes):
            quote = self._multiline_quotes[previous]
            end = self._string_end(text, 0, quote)
            if end is None:
                apply(0, len(text), self._string_format)
                self.setCurrentBlockState(previous)
                return
            apply(0, end, self._string_format)
            index = end

        # Strings and comments override keyword/number matches. Processing
        # the next lexical marker in sequence also handles trailing comments.
        while match := self._literal_start.search(text, index):
            if match.group("comment"):
                apply(match.start(), len(text), self._comment_format)
                return
            quote = match.group("quote")
            end = self._string_end(text, match.end(), quote)
            if end is None:
                apply(match.start(), len(text), self._string_format)
                if len(quote) == 3:
                    self.setCurrentBlockState(self._multiline_quotes.index(quote))
                return
            apply(match.start(), end, self._string_format)
            index = end


class _LineNumberArea(QWidget):
    def __init__(self, editor: "PythonCodeEditor") -> None:
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:
        self.editor.line_number_area_paint_event(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            line = self.editor.line_at_viewport_y(event.position().y())
            if line is not None:
                self.editor.toggle_breakpoint(line)
                event.accept()
                return
        super().mousePressEvent(event)


class PythonCodeEditor(QPlainTextEdit):
    """带行号、当前行高亮和断点标记的 Python 代码编辑器。"""

    breakpoint_changed = Signal(int, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.line_number_area = _LineNumberArea(self)
        self._breakpoints: set[int] = set()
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

    @staticmethod
    def _indent_after_line(prefix: str, *, inside_string: bool = False) -> str:
        """Preserve indentation for ordinary lines and continue Python suites/expressions."""
        indentation = re.match(r"[ \t]*", prefix).group()
        if inside_string:
            return indentation
        code = prefix[len(indentation):]
        meaningful = []
        delimiters: list[str] = []
        pairs = {")": "(", "]": "[", "}": "{"}
        try:
            for token in tokenize.generate_tokens(io.StringIO(code).readline):
                if token.type == tokenize.OP:
                    if token.string in {"(", "[", "{"}:
                        delimiters.append(token.string)
                    elif token.string in pairs and delimiters and delimiters[-1] == pairs[token.string]:
                        delimiters.pop()
                if token.type not in {
                    tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
                    tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER,
                }:
                    meaningful.append(token)
        except (tokenize.TokenError, IndentationError):
            # An unfinished bracketed expression is a normal editor state.
            # Keep the delimiters already yielded by tokenize instead of
            # discarding them along with the incomplete-statement exception.
            pass
        headers = {
            "if", "elif", "else", "for", "while", "try", "except", "finally",
            "def", "class", "with", "async", "match", "case",
        }
        if delimiters:
            return indentation + ("\t" if indentation and not indentation.strip("\t") else "    ")
        if (
            meaningful and meaningful[0].type == tokenize.NAME
            and meaningful[0].string in headers
            and meaningful[-1].type == tokenize.OP and meaningful[-1].string == ":"
        ):
            indentation += "\t" if indentation and not indentation.strip("\t") else "    "
        return indentation
    def keyPressEvent(self, event) -> None:
        if (
            not self.isReadOnly()
            and event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter}
            and event.modifiers() in {Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier}
        ):
            cursor = self.textCursor()
            if not cursor.hasSelection():
                previous = cursor.block().previous()
                inside_string = previous.isValid() and previous.userState() > 0
                cursor.movePosition(cursor.MoveOperation.StartOfBlock, cursor.MoveMode.KeepAnchor)
                prefix = cursor.selectedText()
                cursor = self.textCursor()
                indentation = self._indent_after_line(prefix, inside_string=inside_string)
                cursor.beginEditBlock()
                cursor.insertText("\n" + indentation)
                cursor.endEditBlock()
                self.setTextCursor(cursor)
                event.accept()
                return
        super().keyPressEvent(event)

    @property
    def breakpoints(self) -> frozenset[int]:
        """返回当前文档中以 1 为起始的断点行号。"""
        return frozenset(self._breakpoints)

    def set_breakpoints(self, lines) -> None:
        valid = {int(line) for line in lines if 1 <= int(line) <= self.blockCount()}
        if valid == self._breakpoints:
            return
        self._breakpoints = valid
        self.line_number_area.update()

    def toggle_breakpoint(self, line: int) -> bool:
        """切换指定源码行的断点，返回切换后的启用状态。"""
        if line < 1 or line > self.blockCount():
            return False
        enabled = line not in self._breakpoints
        if enabled:
            self._breakpoints.add(line)
        else:
            self._breakpoints.remove(line)
        self.line_number_area.update()
        self.breakpoint_changed.emit(line, enabled)
        return enabled

    def clear_breakpoints(self) -> None:
        if not self._breakpoints:
            return
        self._breakpoints.clear()
        self.line_number_area.update()

    def line_at_viewport_y(self, y: float) -> int | None:
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid():
            height = self.blockBoundingRect(block).height()
            if top <= y < top + height:
                return block.blockNumber() + 1
            top += height
            block = block.next()
        return None

    def line_number_area_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 22 + self.fontMetrics().horizontalAdvance("9") * digits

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
                if block_number + 1 in self._breakpoints:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor("#E74856"))
                    center_y = top + self.fontMetrics().height() // 2
                    painter.drawEllipse(4, center_y - 4, 8, 8)
                painter.setPen(QColor("#858585"))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawText(
                    15, top, self.line_number_area.width() - 20,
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
    "press": "发送 Android 系统按键；受限平台以 Phone.supported_keycodes() 为准", "text": "输入文字",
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
    running_changed = Signal(bool)
    debugger_event = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._file_path: Path | None = None
        self._file_identity: FileIdentity | None = None
        self._breakpoint_identity_path: Path | None = None
        self._breakpoint_file_identity: FileIdentity | None = None
        self._breakpoint_conditions: dict[int, str] = {}

        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.project_root: Path | None = None
        self.project_model = None
        self.project_button = QPushButton("打开项目")
        self.close_project_button = QPushButton("关闭项目")
        self.close_project_button.setEnabled(False)
        self.project_button.clicked.connect(self.choose_project)
        self.close_project_button.clicked.connect(self.close_project)
        toolbar.addWidget(self.project_button)
        toolbar.addWidget(self.close_project_button)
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
        self.editor.breakpoint_changed.connect(self._on_breakpoint_changed)
        self.highlighter = PythonSyntaxHighlighter(self.editor.document())
        self.editor.setPlaceholderText(
            "# 在这里编写 Mobibot Python 自动化脚本\n"
            "from mobibot import AdbClient, Phone\n\n"
            "phone = Phone(AdbClient(), \"设备序列号\")\n"
            "phone.tap(100, 200)\n"
        )
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.project_tree = QTreeView()
        self.project_tree.setHeaderHidden(True)
        self.project_tree.doubleClicked.connect(self._open_project_index)
        splitter.addWidget(self.project_tree)
        splitter.addWidget(self.editor)
        splitter.setStretchFactor(1, 1)
        splitter.setCollapsible(1, False)
        self.project_tree.hide()
        layout.addWidget(splitter, 1)
        self.process = None
        self._debug_session: PythonDebugSession | None = None
        self._debug_session_owner: object | None = None
        self._debug_path: Path | None = None
        self.debugger_event.connect(self._dispatch_debugger_event)
        self.can_run = lambda: True
        row = QHBoxLayout()
        self.check_syntax_button = QPushButton("检查语法")
        self.run_button = QPushButton("运行 Python")
        self.stop_button = QPushButton("停止 Python")
        self.stop_button.setEnabled(False)
        self.debug_button = QPushButton("调试运行")
        self.debug_continue_button = QPushButton("继续")
        self.debug_step_button = QPushButton("单步")
        self.debug_next_button = QPushButton("步过")
        self.debug_stop_button = QPushButton("停止调试")
        for button in (self.debug_continue_button, self.debug_step_button,
                       self.debug_next_button, self.debug_stop_button):
            button.setEnabled(False)
        self.debug_button.clicked.connect(self.start_debugging)
        self.debug_continue_button.clicked.connect(lambda: self._debug_command("continue"))
        self.debug_step_button.clicked.connect(lambda: self._debug_command("step"))
        self.debug_next_button.clicked.connect(lambda: self._debug_command("next"))
        self.debug_stop_button.clicked.connect(lambda: self._debug_command("stop"))
        self.toggle_breakpoint_button = QPushButton("切换断点")
        self.clear_breakpoints_button = QPushButton("清空断点")
        self.condition_breakpoint_button = QPushButton("条件断点")
        self.condition_breakpoint_button.setToolTip("为当前行设置安全表达式条件；条件为真时暂停")
        self.condition_breakpoint_button.clicked.connect(self.configure_current_breakpoint_condition)
        self.toggle_breakpoint_button.setToolTip("F9：在当前行设置或取消断点")
        self.toggle_breakpoint_button.setShortcut("F9")
        self.toggle_breakpoint_button.clicked.connect(self.toggle_current_breakpoint)
        self.clear_breakpoints_button.clicked.connect(self.clear_all_breakpoints)
        self.check_syntax_button.clicked.connect(self.check_syntax)
        self.run_button.clicked.connect(self.run_python)
        self.stop_button.clicked.connect(self.stop_python)
        row.addWidget(self.check_syntax_button)
        row.addWidget(self.run_button)
        row.addWidget(self.stop_button)
        row.addWidget(self.debug_button)
        row.addWidget(self.debug_continue_button)
        row.addWidget(self.debug_step_button)
        row.addWidget(self.debug_next_button)
        row.addWidget(self.debug_stop_button)
        row.addWidget(self.toggle_breakpoint_button)
        row.addWidget(self.clear_breakpoints_button)
        row.addWidget(self.condition_breakpoint_button)
        layout.addLayout(row)
        log_toolbar = QHBoxLayout()
        self.clear_log_button = QPushButton("清空日志")
        self.save_log_button = QPushButton("导出日志")
        self.clear_log_button.clicked.connect(self.clear_log)
        self.save_log_button.clicked.connect(self.save_log)
        log_toolbar.addWidget(QLabel("运行日志"))
        log_toolbar.addStretch(1)
        log_toolbar.addWidget(self.clear_log_button)
        log_toolbar.addWidget(self.save_log_button)
        layout.addLayout(log_toolbar)
        self.call_stack = QListWidget()
        self.call_stack.setMaximumHeight(110)
        self.call_stack.setToolTip("调试暂停时显示当前脚本调用栈；双击可定位源码行")
        self.call_stack.itemDoubleClicked.connect(self._navigate_call_stack)
        self.call_stack.hide()
        layout.addWidget(self.call_stack)
        self.variable_tree = QTreeWidget()
        self.variable_tree.setColumnCount(2)
        self.variable_tree.setHeaderLabels(["变量", "值"])
        self.variable_tree.setMaximumHeight(190)
        self.variable_tree.setToolTip("调试暂停时显示局部变量和全局变量快照；快照为只读")
        self.variable_tree.hide()
        layout.addWidget(self.variable_tree)
        expression_row = QHBoxLayout()
        self.expression_input = QLineEdit()
        self.expression_input.setPlaceholderText("调试表达式（只读安全子集，例如 count + 1 或 items[0]）")
        self.expression_history = QComboBox()
        self.expression_history.setToolTip("最近 20 条表达式；选择后可再次求值")
        self.expression_history.setMinimumWidth(130)
        self.expression_history.activated.connect(self._restore_debug_expression)
        self.expression_button = QPushButton("求值")
        self.expression_button.setEnabled(False)
        self.expression_result = QLabel("")
        self.expression_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.expression_button.clicked.connect(self._evaluate_debug_expression)
        self.expression_input.returnPressed.connect(self._evaluate_debug_expression)
        expression_row.addWidget(self.expression_input, 2)
        expression_row.addWidget(self.expression_history)
        expression_row.addWidget(self.expression_button)
        expression_row.addWidget(self.expression_result, 3)
        layout.addLayout(expression_row)
        watch_row = QHBoxLayout()
        self.watch_input = QLineEdit()
        self.watch_input.setPlaceholderText("监视表达式（在每次断点暂停时自动重新求值）")
        self.watch_add_button = QPushButton("添加监视")
        self.watch_remove_button = QPushButton("移除选中")
        self.watch_list = QListWidget()
        self.watch_list.setMaximumHeight(100)
        self.watch_add_button.clicked.connect(self._add_debug_watch)
        self.watch_input.returnPressed.connect(self._add_debug_watch)
        self.watch_remove_button.clicked.connect(self._remove_debug_watch)
        watch_row.addWidget(self.watch_input, 2)
        watch_row.addWidget(self.watch_add_button)
        watch_row.addWidget(self.watch_remove_button)
        layout.addLayout(watch_row)
        layout.addWidget(self.watch_list)
        self.watch_list.hide()
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(1500)
        self.output.hide()
        layout.addWidget(self.output)

    def _debug_command(self, action: str) -> None:
        session = self._debug_session
        if session is None or session.is_finished:
            return
        session.command(action)
        if action == "stop":
            self.debug_stop_button.setEnabled(False)
            self.status_changed.emit("正在停止 Python 调试会话……")

    def start_debugging(self) -> None:
        if self.process is not None or self._debug_session is not None or not self.can_run():
            self.status_changed.emit("请先结束其他脚本或设备操作。")
            return
        if self._file_path is None or self.editor.document().isModified():
            if not self.save_current():
                return
        path = self._file_path.absolute()
        if path.suffix.lower() != ".py":
            self.status_changed.emit("请选择 Python .py 脚本进行调试。")
            return
        approved_code = self.code()
        approved_identity = self._file_identity
        if not self.check_syntax():
            return
        if self.code() != approved_code:
            self.status_changed.emit("脚本在检查过程中变化，请重新检查。")
            return
        approved_breakpoints = self.editor.breakpoints
        approved_conditions = dict(self._breakpoint_conditions)
        if not approved_breakpoints:
            self.status_changed.emit("请先在行号栏设置至少一个断点。")
            return
        answer = QMessageBox.question(
            self, "确认调试 Python 脚本",
            f"{path}\n调试脚本将以当前用户权限运行，可读写文件并控制设备。仅调试可信代码。继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if (answer != QMessageBox.StandardButton.Yes or self.process is not None
                or self._debug_session is not None):
            return
        try:
            if (not self.can_run() or self._file_path is None
                    or self._file_path.absolute() != path
                    or self.code() != approved_code
                    or self.editor.breakpoints != approved_breakpoints
                    or self._breakpoint_conditions != approved_conditions):
                self.status_changed.emit("确认期间脚本、断点或运行状态已变化，请重新检查。")
                return
            raw, identity = read_bytes_snapshot(path)
            disk_text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            if (
                approved_identity is None or self._file_identity != approved_identity
                or identity != approved_identity or disk_text != approved_code
            ):
                self.status_changed.emit("脚本或运行状态已变化，请重新检查后调试。")
                return
        except (OSError, UnicodeError) as exc:
            self.status_changed.emit(f"无法核对脚本：{exc}")
            return
        self._debug_path = path
        owner = object()
        session = PythonDebugSession(
            approved_code, str(path), approved_breakpoints,
            lambda event: self.debugger_event.emit((owner, event)),
            approved_conditions,
        )
        self._debug_session_owner = owner
        self._debug_session = session
        self._set_debug_controls(active=True, paused=False)
        self.editor.setReadOnly(True)
        self.running_changed.emit(True)
        self.output.clear()
        self.output.show()
        self.output.setPlainText("Python 调试会话已启动，等待断点……")
        try:
            session.start()
        except Exception as exc:
            self._debug_session = None
            self._debug_session_owner = None
            self._debug_path = None
            self._set_debug_controls(active=False, paused=False)
            self.editor.setReadOnly(False)
            self.running_changed.emit(False)
            self.status_changed.emit(f"启动调试器失败：{exc}")

    def _restore_debug_expression(self, index: int) -> None:
        expression = self.expression_history.itemText(index)
        if expression:
            self.expression_input.setText(expression)

    def _remember_debug_expression(self, expression: str) -> None:
        expression = expression.strip()
        if not expression:
            return
        existing = [
            self.expression_history.itemText(index)
            for index in range(self.expression_history.count())
            if self.expression_history.itemText(index) != expression
        ]
        self.expression_history.clear()
        self.expression_history.addItem(expression)
        for previous in existing[:19]:
            self.expression_history.addItem(previous)
        self.expression_history.setCurrentIndex(0)

    def _evaluate_debug_expression(self) -> None:
        session = self._debug_session
        expression = self.expression_input.text().strip()
        if session is None or session.is_finished or not expression:
            return
        self.expression_button.setEnabled(False)
        self.expression_result.setText("正在求值……")
        self._remember_debug_expression(expression)
        try:
            if session.evaluate_expression(expression) is False:
                self.expression_button.setEnabled(True)
                self.expression_result.setText("求值请求未接受：调试未暂停或队列已满。")
        except Exception as exc:
            self.expression_button.setEnabled(True)
            self.expression_result.setText(f"求值请求失败：{exc}")

    def _add_debug_watch(self) -> None:
        expression = self.watch_input.text().strip()
        if not expression:
            return
        if len(expression) > 256:
            self.status_changed.emit("变量监视表达式不能超过 256 个字符。")
            return
        for index in range(self.watch_list.count()):
            if self.watch_list.item(index).data(Qt.ItemDataRole.UserRole) == expression:
                self.watch_list.setCurrentRow(index)
                self.watch_input.clear()
                return
        if self.watch_list.count() >= 20:
            self.status_changed.emit("最多添加 20 条变量监视表达式。")
            return
        item = QListWidgetItem(f"{expression}  =  （等待断点）")
        item.setData(Qt.ItemDataRole.UserRole, expression)
        self.watch_list.addItem(item)
        self.watch_list.show()
        self.watch_input.clear()
        session = self._debug_session
        if (session is not None and not session.is_finished
                and self.debug_continue_button.isEnabled()):
            try:
                accepted = session.evaluate_expression(expression)
                item.setText(f"{expression}  =  （暂未接受求值）" if accepted is False
                             else f"{expression}  =  （求值中）")
            except Exception as exc:
                item.setText(f"{expression}  =  求值请求失败：{exc}")

    def _remove_debug_watch(self) -> None:
        row = self.watch_list.currentRow()
        if row >= 0:
            self.watch_list.takeItem(row)
        self.watch_list.setVisible(self.watch_list.count() > 0)

    def _refresh_debug_watches(self) -> None:
        session = self._debug_session
        if session is None or session.is_finished:
            return
        for index in range(self.watch_list.count()):
            item = self.watch_list.item(index)
            expression = item.data(Qt.ItemDataRole.UserRole)
            item.setText(f"{expression}  =  （求值中）")
            if session.evaluate_expression(expression) is False:
                item.setText(f"{expression}  =  （暂未接受求值）")

    def _update_debug_watch_result(self, event: dict) -> bool:
        expression = event.get("expression")
        for index in range(self.watch_list.count()):
            item = self.watch_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == expression:
                if event.get("type") == "expression_result":
                    item.setText(f"{expression}  =  {event.get('result')}")
                else:
                    item.setText(f"{expression}  =  错误：{event.get('message')}")
                return True
        return False

    def _navigate_call_stack(self, item) -> None:
        line = item.data(Qt.ItemDataRole.UserRole)
        if line is not None:
            self._focus_script_line(int(line))

    def _set_debug_controls(self, active: bool, paused: bool) -> None:
        self.debug_button.setEnabled(not active)
        self.debug_continue_button.setEnabled(active and paused)
        self.debug_step_button.setEnabled(active and paused)
        self.debug_next_button.setEnabled(active and paused)
        self.debug_stop_button.setEnabled(active)

    def _populate_variable_tree(self, event: dict) -> None:
        self.variable_tree.clear()
        for title, key in (("局部变量", "locals"), ("全局变量", "globals")):
            values = event.get(key, {})
            if not isinstance(values, dict):
                continue
            group = QTreeWidgetItem([title, f"{len(values)} 项"])
            self.variable_tree.addTopLevelItem(group)
            for name, value in sorted(values.items(), key=lambda pair: str(pair[0])):
                item = QTreeWidgetItem([str(name), str(value)])
                item.setToolTip(1, str(value))
                group.addChild(item)
            group.setExpanded(title == "局部变量")
        self.variable_tree.setVisible(self.variable_tree.topLevelItemCount() > 0)

    def _save_debug_exception_snapshot(self, kind: str = "debug-error") -> Path | None:
        """异常时保存当前编辑器工作区截图，不包含桌面其他应用。"""
        if self._file_path is None:
            return None
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = self._file_path.with_name(
            f"{self._file_path.stem}.{kind}-{timestamp}.png"
        )
        try:
            pixmap = self.grab()
            if pixmap.isNull() or not pixmap.save(str(target), "PNG"):
                return None
        except (OSError, RuntimeError):
            return None
        return target

    def _dispatch_debugger_event(self, payload: object) -> None:
        if not isinstance(payload, tuple) or len(payload) != 2:
            return
        owner, event = payload
        if owner is not self._debug_session_owner or self._debug_session is None:
            return
        if isinstance(event, dict):
            self._handle_debugger_event(event)

    def _handle_debugger_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "paused":
            line = int(event.get("line", 1))
            self._focus_script_line(line)
            stack = event.get("stack", [])
            self.call_stack.clear()
            for index, frame in enumerate(stack):
                item = QListWidgetItem(
                    f"{index + 1}. {frame.get('function')}  —  "
                    f"第 {frame.get('line')} 行"
                )
                item.setData(Qt.ItemDataRole.UserRole, int(frame.get("line", 1)))
                self.call_stack.addItem(item)
            self.call_stack.setCurrentRow(max(0, len(stack) - 1))
            self.call_stack.setVisible(bool(stack))
            self._populate_variable_tree(event)
            self.output.setPlainText(
                f"已暂停：{event.get('filename')}:{line}\n"
                f"函数：{event.get('function')}\n\n"
                f"局部变量：\n{event.get('locals', {})!r}\n\n"
                f"全局变量：\n{event.get('globals', {})!r}"
            )
            self._set_debug_controls(active=True, paused=True)
            self.expression_button.setEnabled(True)
            self._refresh_debug_watches()
            self.status_changed.emit(f"Python 调试已在第 {line} 行暂停。")
            return
        if kind == "expression_result":
            self.expression_button.setEnabled(True)
            self.expression_result.setText(f"{event.get('expression')} = {event.get('result')}")
            self._update_debug_watch_result(event)
            return
        if kind == "expression_error":
            self.expression_button.setEnabled(True)
            self.expression_result.setText(f"求值失败：{event.get('message')}")
            self._update_debug_watch_result(event)
            return
        if kind == "exception":
            self.output.setPlainText(
                f"{event.get('exception')}: {event.get('message')}\n"
                f"{event.get('traceback', '')}"
            )
            snapshot = self._save_debug_exception_snapshot()
            if snapshot is not None:
                self.output.appendPlainText(f"\n调试界面截图：{snapshot}")
            self.status_changed.emit("Python 调试遇到异常。")
        elif kind in {"finished", "stopped"}:
            message = "Python 调试正常结束。" if kind == "finished" else "Python 调试已停止。"
            self.output.appendPlainText(message)
            self.status_changed.emit(message)
        else:
            return
        self._debug_session = None
        self._debug_session_owner = None
        self._debug_path = None
        self.call_stack.clear()
        self.call_stack.hide()
        self.variable_tree.clear()
        self.variable_tree.hide()
        self._set_debug_controls(active=False, paused=False)
        self.expression_button.setEnabled(False)
        self.expression_result.clear()
        self.editor.setReadOnly(False)
        self.running_changed.emit(False)

    def configure_current_breakpoint_condition(self) -> None:
        line = self.editor.textCursor().blockNumber() + 1
        if line not in self.editor.breakpoints:
            self.status_changed.emit("请先在当前行设置普通断点，再配置条件。")
            return
        current = self._breakpoint_conditions.get(line, "")
        condition, accepted = QInputDialog.getText(
            self, "设置条件断点",
            f"第 {line} 行：条件表达式为真时暂停（留空则取消条件）",
            QLineEdit.EchoMode.Normal, current,
        )
        if not accepted:
            return
        condition = condition.strip()
        if condition:
            from ..python_debugger import safe_evaluate_expression, DebugExpressionError
            try:
                # 先用空上下文做语法/危险语法预检；未知变量在运行时再解析。
                safe_evaluate_expression(condition, {})
            except DebugExpressionError as exc:
                if "变量不存在" not in str(exc):
                    self.status_changed.emit(f"条件表达式不合法：{exc}")
                    return
            self._breakpoint_conditions[line] = condition
            self.status_changed.emit(f"已为第 {line} 行设置条件断点：{condition}")
        else:
            self._breakpoint_conditions.pop(line, None)
            self.status_changed.emit(f"已取消第 {line} 行的条件断点。")

    def _on_breakpoint_changed(self, line: int, enabled: bool) -> None:
        if not enabled:
            self._breakpoint_conditions.pop(line, None)

    def toggle_current_breakpoint(self) -> None:
        line = self.editor.textCursor().blockNumber() + 1
        enabled = self.editor.toggle_breakpoint(line)
        if not enabled:
            self._breakpoint_conditions.pop(line, None)
        self.status_changed.emit(
            f"已在第 {line} 行设置断点。" if enabled else f"已取消第 {line} 行断点。"
        )

    def clear_all_breakpoints(self) -> None:
        self.editor.clear_breakpoints()
        self._breakpoint_conditions.clear()
        self.status_changed.emit("已清空全部断点及其条件。")

    def clear_log(self) -> None:
        """清空当前运行日志，不影响脚本文件或运行中的子进程。"""
        self.output.clear()
        self.status_changed.emit("运行日志已清空。")

    def save_log(self) -> bool:
        """将当前运行日志以 UTF-8 保存到用户选择的位置。"""
        content = self.output.toPlainText()
        if not content:
            self.status_changed.emit("当前没有可导出的运行日志。")
            return False
        path, _ = QFileDialog.getSaveFileName(
            self, "导出运行日志", "Mobibot-运行日志.txt",
            "文本文件 (*.txt);;所有文件 (*)", "",
            QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return False
        target = Path(path)
        if target.suffix.lower() != ".txt":
            target = target.with_suffix(".txt")
        try:
            expected = file_identity(target)
            # Confirm the FINAL normalized path, not the dialog's pre-suffix name.
            if expected is not None:
                choice = QMessageBox.question(
                    self, "确认覆盖日志",
                    f"目标日志已存在，是否替换？\n{target}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if choice != QMessageBox.StandardButton.Yes:
                    return False
            write_utf8_atomically(target, content + "\n", expected_identity=expected)
        except (OSError, UnicodeError, RuntimeError) as exc:
            self.status_changed.emit(f"导出运行日志失败：{exc}")
            return False
        self.status_changed.emit(f"运行日志已导出：{target}")
        return True

    @property
    def file_path(self) -> Path | None:
        return self._file_path

    def code(self) -> str:
        return self.editor.toPlainText()

    def set_code(self, source: str) -> None:
        self.editor.setPlainText(source)

    @staticmethod
    def _resolve_script_interpreter(executable: str | Path, *, frozen: bool) -> Path:
        """返回脚本解释器；打包版使用随应用分发的独立 CPython。"""
        current = Path(executable).resolve()
        if frozen:
            return current.parent / "runtime" / "python.exe"
        return current

    def run_python(self) -> None:
        if self.process is not None or self._debug_session is not None or not self.can_run():
            self.status_changed.emit("请先结束录制、延时任务或其他设备操作。")
            return
        if self._file_path is None or self.editor.document().isModified():
            if not self.save_current():
                return
        path = self._file_path.absolute()
        if path.suffix.lower() != ".py":
            self.status_changed.emit("请选择 Python .py 脚本。")
            return
        approved_code = self.code()
        approved_identity = self._file_identity
        if not self.check_syntax():
            return
        if self.code() != approved_code:
            self.status_changed.emit("脚本在检查过程中变化，请重新检查。")
            return
        frozen = bool(getattr(sys, "frozen", False))
        interpreter = self._resolve_script_interpreter(sys.executable, frozen=frozen)
        if not interpreter.is_file():
            self.status_changed.emit(
                "独立 Python 运行环境缺失，请重新安装完整的 Mobibot Windows 安装包。"
                if frozen else f"找不到 Python 解释器：{interpreter}"
            )
            return
        answer = QMessageBox.question(
            self, "确认运行 Python 脚本",
            f"{path}\n脚本将以当前用户权限运行，可读写文件并控制设备。仅运行可信代码。继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if (answer != QMessageBox.StandardButton.Yes or self.process is not None
                or self._debug_session is not None):
            return
        try:
            if not self.can_run() or self._file_path is None or self._file_path.absolute() != path:
                self.status_changed.emit("脚本或运行状态已变化，请重新检查后运行。")
                return
            if self.code() != approved_code:
                self.status_changed.emit("确认期间脚本已变化，请重新检查后运行。")
                return
            source_bytes, identity = read_bytes_snapshot(path)
            disk_text = source_bytes.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            if (
                approved_identity is None or self._file_identity != approved_identity
                or identity != approved_identity or disk_text != approved_code
            ):
                self.status_changed.emit("脚本或运行状态已变化，请重新检查后运行。")
                return
        except (OSError, UnicodeError) as exc:
            self.status_changed.emit(f"无法核对脚本：{exc}")
            return
        process = QProcess(self)
        self.process = process
        self._running_path = path
        self._stopping = False
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.output.clear()
        self.output.show()
        process.setWorkingDirectory(str(path.parent))
        env = QProcessEnvironment.systemEnvironment()
        if not frozen:
            sdk = str(Path(mobibot.__file__).resolve().parent.parent)
            env.insert("PYTHONPATH", os.pathsep.join(filter(None, [sdk, env.value("PYTHONPATH")])))
        env.insert("PYTHONIOENCODING", "utf-8")
        process.setProcessEnvironment(env)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._connect_python_process_signals(process)
        self._lock_python(True)
        process.start(str(interpreter), verified_script_arguments(path, source_bytes))

    def check_syntax(self) -> bool:
        """检查当前编辑器脚本语法；失败时显示诊断并定位错误行。"""
        if self.process is not None:
            self.status_changed.emit("脚本运行期间不能检查语法。")
            return False
        path = str(self._file_path or "未保存的脚本")
        try:
            compile(self.code(), path, "exec")
        except SyntaxError as exc:
            line = exc.lineno or 1
            self._focus_script_line(line)
            detail = exc.msg or "语法错误"
            message = f"Python 语法检查失败：第 {line} 行：{detail}"
            self.status_changed.emit(message)
            self.output.setPlainText(
                f"语法检查失败：{path}\n第 {line} 行：{detail}"
                + (f"（第 {exc.offset} 列）" if exc.offset else "")
            )
            self.output.show()
            return False
        self.status_changed.emit("Python 语法检查通过。")
        self.output.setPlainText("Python 语法检查通过，未发现语法错误。")
        self.output.show()
        return True

    def _focus_script_line(self, line: int) -> None:
        """将编辑器光标定位到指定的 1-based 源码行。"""
        block = self.editor.document().findBlockByNumber(max(0, line - 1))
        if not block.isValid():
            return
        cursor = self.editor.textCursor()
        cursor.setPosition(block.position())
        self.editor.setTextCursor(cursor)
        self.editor.centerCursor()
        self.editor.setFocus()

    def _lock_python(self, active: bool) -> None:
        for widget in (self.project_button, self.close_project_button, self.new_button,
                       self.open_button, self.save_button, self.save_as_button,
                       self.sdk_button, self.project_tree, self.check_syntax_button,
                       self.run_button, self.debug_button, self.toggle_breakpoint_button,
                       self.clear_breakpoints_button):
            widget.setEnabled(not active)
        self.close_project_button.setEnabled(not active and self.project_root is not None)
        self.editor.setReadOnly(active)
        self.stop_button.setEnabled(active)
        self.running_changed.emit(active)

    def _connect_python_process_signals(self, process: QProcess) -> None:
        # QProcess signals can be queued when a prior process has already ended.
        # Bind each callback to its original process instead of the mutable current slot.
        process.readyReadStandardOutput.connect(lambda: self._read_output(owner=process))
        process.started.connect(lambda: self._started(owner=process))
        process.finished.connect(
            lambda code, state: self._finish_python(code, state, owner=process)
        )
        process.errorOccurred.connect(lambda error: self._process_error(error, owner=process))

    def _started(self, *, owner: QProcess | None = None) -> None:
        if owner is not None and self.process is not owner:
            return
        if self.process is not None:
            self.process.closeWriteChannel()
            if self._stopping:
                self.process.kill()

    def _read_output(self, final=False, *, owner: QProcess | None = None) -> None:
        if self.process is None or (owner is not None and self.process is not owner):
            return
        raw = bytes(self.process.readAllStandardOutput())
        text = self._decoder.decode(raw, final=final)
        if not text:
            return
        cursor = self.output.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text[-100000:])
        if self.output.document().characterCount() > 200000:
            self.output.setPlainText(self.output.toPlainText()[-100000:])
            cursor = self.output.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
        self.output.setTextCursor(cursor)

    def stop_python(self) -> None:
        if self.process is not None:
            self._stopping = True
            self.stop_button.setEnabled(False)
            self.process.kill()

    def _process_error(self, error, *, owner: QProcess | None = None) -> None:
        if owner is not None and self.process is not owner:
            return
        if error == QProcess.ProcessError.FailedToStart:
            self._finish_python(-1, None, owner=owner)

    def _finish_python(
        self, code, state=QProcess.ExitStatus.NormalExit, *, owner: QProcess | None = None
    ) -> None:
        process = self.process
        if process is None or (owner is not None and process is not owner):
            return
        self._read_output(True, owner=process)
        outcome = describe_python_exit(
            code,
            started=state is not None,
            normal_exit=state == QProcess.ExitStatus.NormalExit,
            stop_requested=self._stopping,
        )
        message = outcome.message
        if outcome.diagnostic:
            frames = re.findall(r'File "([^"]+)", line (\d{1,8})', self.output.toPlainText())
            for filename, number in reversed(frames):
                if Path(filename) == self._running_path:
                    block = self.editor.document().findBlockByNumber(int(number) - 1)
                    if block.isValid():
                        cursor = self.editor.textCursor()
                        cursor.setPosition(block.position())
                        self.editor.setTextCursor(cursor)
                        self.editor.centerCursor()
                        message += f"，已定位第 {number} 行"
                    break
        self.output.appendPlainText(message)
        if outcome.diagnostic:
            snapshot = self._save_debug_exception_snapshot("run-error")
            if snapshot is not None:
                self.output.appendPlainText(f"\n运行异常截图：{snapshot}")
        self.process = None
        process.deleteLater()
        self._lock_python(False)
        self.status_changed.emit(message)

    def closeEvent(self, event) -> None:
        if self._debug_session is not None:
            self._debug_command("stop")
            event.ignore()
            return
        if self.process is not None:
            self.stop_python()
            event.ignore()
            return
        super().closeEvent(event)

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
        self._file_identity = None
        self._breakpoint_identity_path = None
        self._breakpoint_file_identity = None
        self.file_label.setText("未保存的脚本")
        self.editor.clear()
        self.editor.clear_breakpoints()
        self._breakpoint_conditions.clear()
        self.watch_list.clear()
        self.watch_list.hide()
        self.editor.document().setModified(False)
        self.status_changed.emit("已新建 Python 脚本。")

    def load_file(self, path: str | Path) -> bool:
        source = Path(path)
        try:
            content, identity = read_utf8_snapshot(source)
        except (OSError, UnicodeError, RuntimeError) as exc:
            self.status_changed.emit(f"打开脚本失败：{exc}")
            return False
        self.set_code(content)
        self.editor.document().setModified(False)
        self._file_path = source
        self._file_identity = identity
        metadata_loaded = self._load_breakpoints(source)
        self.file_label.setText(str(source))
        if metadata_loaded:
            self.status_changed.emit(f"已打开 Python 脚本：{source}")
        return True

    def save_file(
        self, path: str | Path | None = None, expected_identity: FileIdentity | None | object = _AUTO_SAVE_IDENTITY,
    ) -> bool:
        target = Path(path) if path is not None else self._file_path
        if target is None:
            self.status_changed.emit("请先选择脚本保存位置。")
            return False
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            expected = expected_identity
            if expected is _AUTO_SAVE_IDENTITY:
                same = self._file_path is not None and target.absolute() == self._file_path.absolute()
                expected = self._file_identity if same else None
            committed = write_utf8_atomically(target, self.code(), expected_identity=expected)
        except (OSError, UnicodeError, RuntimeError) as exc:
            self.status_changed.emit(f"保存脚本失败：{exc}")
            return False
        self.editor.document().setModified(False)
        self._file_path = target
        self._file_identity = committed
        metadata_saved = self._save_breakpoints(target)
        self.file_label.setText(str(target))
        if metadata_saved:
            self.status_changed.emit(f"Python 脚本已保存：{target}")
        return True

    @staticmethod
    def _breakpoint_metadata_path(path: Path) -> Path:
        return path.with_name(path.name + ".mobibot-breakpoints.json")

    def _save_breakpoints(self, path: Path) -> bool:
        metadata = self._breakpoint_metadata_path(path)
        conditions = {
            str(line): condition
            for line, condition in sorted(self._breakpoint_conditions.items())
            if line in self.editor.breakpoints and isinstance(condition, str) and condition.strip()
        }
        if self._file_identity is None:
            self.status_changed.emit("脚本已保存，但无法核对正文身份，断点配置未写入。")
            return False
        payload = json.dumps(
            {
                "version": 4,
                "source_sha256": self._file_identity.sha256,
                "lines": sorted(self.editor.breakpoints),
                "conditions": conditions,
                "watch_expressions": [
                    self.watch_list.item(index).data(Qt.ItemDataRole.UserRole)
                    for index in range(self.watch_list.count())
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        try:
            if file_identity(path) != self._file_identity:
                raise OSError("脚本在保存断点前已变化，拒绝写入错配配置。")
            expected = (
                self._breakpoint_file_identity
                if self._breakpoint_identity_path is not None
                and metadata.absolute() == self._breakpoint_identity_path.absolute()
                else None
            )
            committed = write_utf8_atomically(metadata, payload + "\n", expected_identity=expected)
            self._breakpoint_identity_path = metadata
            self._breakpoint_file_identity = committed
            if file_identity(path) != self._file_identity:
                raise OSError("脚本在保存断点后已变化，旧配置将不会用于新正文。")
        except (OSError, UnicodeError, RuntimeError) as exc:
            self.status_changed.emit(f"脚本已保存，但断点保存失败：{exc}")
            return False
        return True

    def _load_breakpoints(self, path: Path) -> bool:
        metadata = self._breakpoint_metadata_path(path)
        self._breakpoint_identity_path = metadata
        self._breakpoint_file_identity = None
        try:
            raw, identity = read_utf8_snapshot(metadata)
            payload = parse_editor_object(raw)
            if (not isinstance(payload, dict) or type(payload.get("version")) is not int
                    or payload.get("version") not in (1, 2, 3, 4)):
                raise ValueError("不支持的断点文件版本")
            if payload.get("version") == 4 and (
                self._file_identity is None or payload.get("source_sha256") != self._file_identity.sha256
            ):
                raise ValueError("断点配置与当前脚本正文不匹配")
            lines = payload.get("lines")
            if not isinstance(lines, list) or any(
                not isinstance(line, int) or isinstance(line, bool) for line in lines
            ):
                raise ValueError("断点行号格式无效")
            if payload["version"] == 4 and (
                len(set(lines)) != len(lines)
                or any(not 1 <= line <= self.editor.blockCount() for line in lines)
            ):
                raise ValueError("断点行号重复或超出当前正文")
            valid_lines = {line for line in lines if 1 <= line <= self.editor.blockCount()}
            raw_conditions = payload.get("conditions", {}) if payload.get("version") in (2, 3, 4) else {}
            if not isinstance(raw_conditions, dict):
                raise ValueError("条件断点配置格式无效")
            conditions: dict[int, str] = {}
            for raw_line, condition in raw_conditions.items():
                try:
                    line = int(raw_line)
                except (TypeError, ValueError):
                    raise ValueError("条件断点行号格式无效") from None
                if (str(line) != str(raw_line) or line not in valid_lines
                        or not isinstance(condition, str) or not condition.strip()
                        or len(condition.strip()) > 256):
                    raise ValueError("条件断点内容无效")
                condition.encode("utf-8")
                conditions[line] = condition.strip()
            raw_watches = payload.get("watch_expressions", []) if payload.get("version") in (3, 4) else []
            if (not isinstance(raw_watches, list) or len(raw_watches) > 20
                    or any(
                        not isinstance(item, str) or not item.strip() or len(item.strip()) > 256
                        for item in raw_watches
                    )):
                raise ValueError("变量监视表达式配置无效")
            for expression in raw_watches:
                expression.encode("utf-8")
            self.editor.set_breakpoints(valid_lines)
            self._breakpoint_conditions = conditions
            self.watch_list.clear()
            seen: set[str] = set()
            for expression in raw_watches:
                expression = expression.strip()
                if expression not in seen:
                    seen.add(expression)
                    item = QListWidgetItem(f"{expression}  =  （等待断点）")
                    item.setData(Qt.ItemDataRole.UserRole, expression)
                    self.watch_list.addItem(item)
            self.watch_list.setVisible(self.watch_list.count() > 0)
            self._breakpoint_file_identity = identity
            return True
        except FileNotFoundError:
            self.editor.clear_breakpoints()
            self._breakpoint_conditions.clear()
            self.watch_list.clear()
            self.watch_list.hide()
            return True
        except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
            self.editor.clear_breakpoints()
            self._breakpoint_conditions.clear()
            self.watch_list.clear()
            self.watch_list.hide()
            self.status_changed.emit(f"脚本已打开，但读取断点配置失败，已忽略旧配置：{exc}")
            return False

    def choose_project(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "打开 Python 项目目录", str(self.project_root or Path.cwd())
        )
        if path:
            self.open_project(Path(path))

    def open_project(self, folder: Path) -> bool:
        try:
            root = folder.resolve(strict=True)
            if not root.is_dir():
                raise NotADirectoryError(str(root))
        except (OSError, RuntimeError) as exc:
            self.status_changed.emit(f"项目目录不可用：{exc}")
            return False
        model = QFileSystemModel(self)
        model.setReadOnly(True)
        model.setFilter(QDir.Filter.AllDirs | QDir.Filter.Files |
                        QDir.Filter.NoDotAndDotDot | QDir.Filter.NoSymLinks)
        model.setNameFilters(["*.py"])
        model.setNameFilterDisables(False)
        index = model.setRootPath(str(root))
        if not index.isValid():
            model.deleteLater()
            self.status_changed.emit("无法读取项目目录。")
            return False
        old = self.project_model
        self.project_root = root
        self.project_model = model
        self.project_tree.setModel(model)
        self.project_tree.setRootIndex(index)
        for column in range(1, model.columnCount()):
            self.project_tree.hideColumn(column)
        self.project_tree.setToolTip(str(root))
        self.project_tree.show()
        self.close_project_button.setEnabled(True)
        if old is not None:
            old.deleteLater()
        self.status_changed.emit(f"已打开项目目录：{root}。当前文档保持不变。")
        return True

    def close_project(self) -> None:
        self.project_tree.hide()
        self.project_tree.setModel(None)
        if self.project_model is not None:
            self.project_model.deleteLater()
        self.project_model = None
        self.project_root = None
        self.close_project_button.setEnabled(False)
        self.status_changed.emit("已关闭项目目录，当前文档保持不变。")

    def _open_project_index(self, index) -> None:
        model = self.project_model
        if model is None or index.model() is not model or model.isDir(index):
            return
        self.open_project_file(Path(model.filePath(index)))

    def open_project_file(self, path: Path) -> bool:
        root = self.project_root
        if root is None:
            return False
        try:
            source = path.resolve(strict=True)
            if (not source.is_relative_to(root) or source.suffix.lower() != ".py"
                    or not source.is_file()):
                self.status_changed.emit("只允许打开当前项目内的 Python 文件。")
                return False
            if self._file_path is not None and self._file_path.resolve() == source:
                return True
            if not self.confirm_replace_document():
                return False
            if root != self.project_root or source.resolve(strict=True) != source:
                self.status_changed.emit("项目或文件路径发生变化，请重新选择。")
                return False
        except (OSError, RuntimeError) as exc:
            self.status_changed.emit(f"项目文件不可用：{exc}")
            return False
        return self.load_file(source)

    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 Python 脚本", str(self.project_root or ""), "Python 文件 (*.py);;所有文件 (*)"
        )
        if path and self.confirm_replace_document():
            self.load_file(path)

    def save_current(self) -> bool:
        if self._file_path is None:
            return self.save_as_dialog()
        return self.save_file()

    def save_as_dialog(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 Python 脚本", str((self.project_root or Path()) / "未命名.py"), "Python 文件 (*.py)",
            "", QFileDialog.Option.DontConfirmOverwrite,
        )
        if not path:
            return False
        target = Path(path)
        if target.suffix.lower() != ".py":
            target = target.with_suffix(".py")
        try:
            selected = file_identity(target)
        except (OSError, RuntimeError) as exc:
            self.status_changed.emit(f"读取选定保存路径失败：{exc}")
            return False
        if selected is not None and QMessageBox.question(
            self, "确认覆盖", f"实际保存路径已存在，是否覆盖此次选中的文件？\n{target}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return False
        return self.save_file(target, selected)
