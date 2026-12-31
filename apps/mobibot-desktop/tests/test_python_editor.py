"""Python 编辑器工作区测试。"""

from pathlib import Path

from PySide6.QtWidgets import QApplication

from mobibot_desktop.widgets.python_editor import (
    PythonCodeEditor,
    PythonEditorPanel,
    PythonSyntaxHighlighter,
)


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_breakpoint_toggle_clear_and_line_gutter_click() -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app = _app()
    editor = PythonCodeEditor()
    editor.setPlainText("第一行\n第二行\n第三行\n")
    editor.resize(600, 300)
    editor.show()
    app.processEvents()

    changes = []
    editor.breakpoint_changed.connect(lambda line, enabled: changes.append((line, enabled)))
    assert editor.toggle_breakpoint(2) is True
    assert editor.line_at_viewport_y(editor.fontMetrics().height() // 2) == 1
    assert editor.breakpoints == frozenset({2})
    assert editor.toggle_breakpoint(2) is False
    assert editor.breakpoints == frozenset()
    assert editor.toggle_breakpoint(0) is False
    assert editor.toggle_breakpoint(99) is False

    y = editor.fontMetrics().height() // 2
    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton,
                     pos=editor.line_number_area.rect().center().__class__(8, y))
    app.processEvents()
    assert editor.breakpoints == frozenset({1})
    assert changes == [(2, True), (2, False), (1, True)]

    editor.set_breakpoints([1, 2, 99, 0])
    assert editor.breakpoints == frozenset({1, 2})
    editor.clear_breakpoints()
    assert editor.breakpoints == frozenset()
    editor.close()
    app.processEvents()


def test_python_editor_auto_indents_new_lines_without_misreading_literals() -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app = _app()
    editor = PythonCodeEditor()
    highlighter = PythonSyntaxHighlighter(editor.document())
    for source, indentation in (
        ("if True:  # comment", "    "),
        ("    for item in items:", "        "),
        ("    print('colon:')", "    "),
        ("    value = 42 # comment:", "    "),
        ("if True: pass", ""),
        ("\tif True:", "\t\t"),
        ("doc = '''text\nif False:", ""),
        ("if True:\n    ", "    "),
        ("values = [1,", "    "),
        ("    result = calculate(", "        "),
        ("    result = calculate([1,", "        "),
        ("print('[')  # unmatched-looking bracket", ""),
        ("    value = [1, 2]  # closed expression", "    "),
        ("    value = [1,  # comment with )", "        "),
    ):
        editor.setPlainText(source)
        highlighter.rehighlight()
        cursor = editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        editor.setTextCursor(cursor)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        assert editor.toPlainText() == source + "\n" + indentation, source
        editor.undo()
        assert editor.toPlainText() == source
    editor.close()
    app.processEvents()


def test_editor_can_set_and_insert_python_code() -> None:
    app = _app()
    panel = PythonEditorPanel()
    panel.set_code("from mobibot import Phone\n")
    cursor = panel.editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    panel.editor.setTextCursor(cursor)
    panel.insert_code("phone.tap(10, 20)\n")
    assert panel.code() == "from mobibot import Phone\nphone.tap(10, 20)\n"
    panel.close()
    app.processEvents()


def test_editor_saves_and_loads_utf8_python_file(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "脚本" / "自动点击.py"
    source = "# 中文脚本\nphone.tap(100, 200)\n"
    panel.set_code(source)

    assert panel.save_file(target)
    assert target.read_text(encoding="utf-8") == source
    assert panel.file_path == target

    panel.set_code("")
    assert panel.load_file(target)
    assert panel.code() == source
    assert panel.file_path == target
    panel.close()
    app.processEvents()


def test_editor_reports_missing_save_path_without_writing() -> None:
    app = _app()
    panel = PythonEditorPanel()
    assert panel.save_file() is False
    panel.close()
    app.processEvents()


def test_editor_new_file_clears_content_and_path(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "existing.py"
    target.write_text("print('hello')\n", encoding="utf-8")
    assert panel.load_file(target)
    panel.new_file()
    assert panel.code() == ""
    assert panel.file_path is None
    assert panel.file_label.text() == "未保存的脚本"
    panel.close()
    app.processEvents()


def test_python_editor_has_line_number_area_and_highlighter() -> None:
    app = _app()
    editor = PythonCodeEditor()
    highlighter = PythonSyntaxHighlighter(editor.document())
    editor.setPlainText("def run():\n    print('ok')\n")
    editor.resize(800, 500)
    editor.show()
    app.processEvents()
    assert editor.line_number_area.width() > 0
    assert editor.line_number_area_width() > 0
    assert highlighter.document() is editor.document()
    editor.close()
    app.processEvents()


def test_python_highlighter_respects_strings_comments_and_multiline_state() -> None:
    app = _app()
    editor = PythonCodeEditor()
    highlighter = PythonSyntaxHighlighter(editor.document())
    source = "\n".join((
        'value = "id#123"  # note 456',
        "doc = r'''first",
        "if 123 # still string",
        "last''' + str(42)",
        'emoji = "😀"; print(42) # comment',
        'escaped = "a\\"#123" # outside',
        'data = """first',
        'second""" + True',
        '',
        'return_value = None',
    ))
    editor.setPlainText(source)
    highlighter.rehighlight()
    app.processEvents()

    def color(line: int, token: str) -> str:
        block = editor.document().findBlockByNumber(line)
        index = block.text().index(token)
        position = len(block.text()[:index].encode("utf-16-le")) // 2
        for run in block.layout().formats():
            if run.start <= position < run.start + run.length:
                return run.format.foreground().color().name()
        return ""

    assert color(0, "#123") == "#ce9178"
    assert color(0, "123") == "#ce9178"
    assert color(0, "# note") == "#6a9955"
    assert color(0, "456") == "#6a9955"
    assert color(1, "r'''") == "#ce9178"
    assert color(2, "if") == "#ce9178"
    assert color(2, "# still") == "#ce9178"
    assert color(3, "last") == "#ce9178"
    assert color(3, "str") == "#dcdcaa"
    assert color(3, "42") == "#b5cea8"
    assert color(4, "😀") == "#ce9178"
    assert color(4, "print") == "#dcdcaa"
    assert color(4, "42") == "#b5cea8"
    assert color(4, "# comment") == "#6a9955"
    assert color(5, "#123") == "#ce9178"
    assert color(5, "# outside") == "#6a9955"
    assert color(7, "second") == "#ce9178"
    assert color(7, "True") == "#c586c0"
    assert color(9, "None") == "#c586c0"

    # Editing an opening delimiter must invalidate downstream block state.
    editor.setPlainText(source.replace("r'''first", "'first'"))
    highlighter.rehighlight()
    assert color(2, "if") == "#c586c0"
    assert color(2, "# still") == "#6a9955"
    editor.close()
    app.processEvents()


def test_editor_failed_save_preserves_existing_script(tmp_path: Path, monkeypatch) -> None:
    from PySide6.QtCore import QSaveFile

    from mobibot_desktop import file_io

    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "existing.py"
    original = "print('原版本')\n"
    draft = "print('新草稿')\n"
    # 显式写入 Windows 换行，断言逐字节保留原文件。
    original_bytes = original.replace("\n", "\r\n").encode("utf-8")
    target.write_bytes(original_bytes)
    assert panel.load_file(target)
    panel.set_code(draft)
    statuses = []
    panel.status_changed.connect(statuses.append)

    class FailedCommit:
        def __init__(self, filename):
            self.file = QSaveFile(filename)

        def __getattr__(self, name):
            return getattr(self.file, name)

        def commit(self):
            self.file.cancelWriting()
            return self.file.commit()

        def errorString(self):
            return "模拟提交失败"

    def interrupted_direct_write(path, text, **kwargs):
        # 若回退到原地写入，模拟开始写入后磁盘异常。
        path.write_bytes(text[:5].encode("utf-8"))
        raise OSError("模拟直接写入中断")

    monkeypatch.setattr(file_io, "QSaveFile", FailedCommit)
    monkeypatch.setattr(Path, "write_text", interrupted_direct_write)
    try:
        assert panel.save_file() is False
        assert target.read_bytes() == original_bytes
        assert panel.code() == draft
        assert panel.file_path == target
        assert "保存脚本失败" in statuses[-1]
        assert list(tmp_path.iterdir()) == [target]
    finally:
        panel.close()
        app.processEvents()


def test_editor_cancelled_or_failed_save_keeps_edited_document(tmp_path: Path, monkeypatch) -> None:
    from mobibot_desktop.widgets import python_editor

    app = _app()
    panel = PythonEditorPanel()
    source = tmp_path / "draft.py"
    selected = tmp_path / "other.py"
    selected.write_text("# 另一份脚本", encoding="utf-8")
    panel.insert_code("# 当前草稿")
    assert panel.editor.document().isModified()
    monkeypatch.setattr(python_editor.QFileDialog, "getOpenFileName", lambda *args: (str(selected), ""))
    try:
        monkeypatch.setattr(panel, "_ask_unsaved_changes", lambda: "cancel", raising=False)
        panel.new_file()
        assert panel.code() == "# 当前草稿"
        panel.open_dialog()
        assert panel.code() == "# 当前草稿"
        assert panel.file_path is None

        monkeypatch.setattr(panel, "_ask_unsaved_changes", lambda: "save")
        monkeypatch.setattr(python_editor.QFileDialog, "getSaveFileName", lambda *args: ("", ""))
        panel.open_dialog()
        assert panel.code() == "# 当前草稿"
        assert panel.editor.document().isModified()

        monkeypatch.setattr(python_editor.QFileDialog, "getSaveFileName", lambda *args: (str(source), ""))
        with monkeypatch.context() as failed:
            failed.setattr(panel, "save_file", lambda *args: False)
            panel.open_dialog()
        assert panel.code() == "# 当前草稿"
        assert not source.exists()

        panel.open_dialog()
        assert source.read_text(encoding="utf-8") == "# 当前草稿"
        assert panel.code() == "# 另一份脚本"
        assert panel.file_path == selected
        assert not panel.editor.document().isModified()

        panel.insert_code("\n# 未保存")
        monkeypatch.setattr(panel, "_ask_unsaved_changes", lambda: "discard")
        panel.new_file()
        assert panel.code() == ""
        assert panel.file_path is None
        assert not panel.editor.document().isModified()
    finally:
        panel.close()
        app.processEvents()


def test_sdk_search_and_signature():
    from mobibot_desktop.widgets.python_editor import SdkDialog

    app = _app()
    dialog = SdkDialog(None, "phone.ta")
    assert dialog.selected_method() == "phone.tap"
    assert "x:" in dialog.detail.toPlainText()
    assert "self" not in dialog.detail.toPlainText()
    dialog.search.setText("定位并点击文字")
    assert dialog.selected_method() == "automation.tap_text"
    dialog.search.setText("无此方法000")
    assert not dialog.insert.isEnabled()
    dialog.close()
    app.processEvents()


def test_sdk_completion_preserves_existing_arguments_and_undo(monkeypatch):
    from PySide6.QtWidgets import QDialog
    from mobibot_desktop.widgets.python_editor import SdkDialog

    app = _app()
    panel = PythonEditorPanel()
    monkeypatch.setattr(SdkDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    panel.set_code("phone.ta(1, 2)")
    cursor = panel.editor.textCursor()
    cursor.setPosition(8)
    panel.editor.setTextCursor(cursor)
    panel.complete_sdk()
    assert panel.code() == "phone.tap(1, 2)"
    panel.editor.undo()
    assert panel.code() == "phone.ta(1, 2)"
    panel.set_code("phone.ta")
    cursor = panel.editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    panel.editor.setTextCursor(cursor)
    panel.complete_sdk()
    assert panel.code() == "phone.tap()"
    assert panel.editor.textCursor().position() == 10
    panel.close()
    app.processEvents()


def test_sdk_cancel_does_not_edit(monkeypatch):
    from PySide6.QtWidgets import QDialog
    from mobibot_desktop.widgets.python_editor import SdkDialog

    app = _app()
    panel = PythonEditorPanel()
    panel.set_code("print(1)")
    monkeypatch.setattr(SdkDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    panel.complete_sdk()
    assert panel.code() == "print(1)"
    panel.close()
    app.processEvents()


def test_project_document_switch_protects_unsaved_edits(tmp_path, monkeypatch):
    app = _app()
    panel = PythonEditorPanel()
    root = tmp_path / "项目"
    root.mkdir()
    first = root / "一.py"
    second = root / "二.py"
    first.write_text("a", encoding="utf-8")
    second.write_text("b", encoding="utf-8")
    assert panel.open_project(root)
    assert panel.project_model.isReadOnly()
    assert panel.project_tree.rootIndex().isValid()
    assert panel.open_project_file(first)
    panel.insert_code("changed")
    pending = panel.code()
    monkeypatch.setattr(panel, "_ask_unsaved_changes", lambda: "cancel")
    assert panel.open_project_file(first)
    assert not panel.open_project_file(second)
    assert panel.code() == pending
    monkeypatch.setattr(panel, "_ask_unsaved_changes", lambda: "save")
    assert panel.open_project_file(second)
    assert first.read_text(encoding="utf-8") == pending
    assert panel.code() == "b"
    panel.close_project()
    assert panel.project_root is None and panel.code() == "b"
    panel.close()
    app.processEvents()


def test_project_root_and_file_boundaries(tmp_path):
    app = _app()
    panel = PythonEditorPanel()
    root = tmp_path / "project"
    root.mkdir()
    other = tmp_path / "outside.py"
    other.write_text("outside", encoding="utf-8")
    data = root / "data.txt"
    data.write_text("data", encoding="utf-8")
    panel.set_code("original")
    assert panel.open_project(root)
    assert not panel.open_project(other)
    assert panel.project_root == root.resolve()
    for path in (data, other, root / "missing.py"):
        assert not panel.open_project_file(path)
    assert panel.code() == "original"
    panel.close()
    app.processEvents()


def test_project_save_default_and_suffix_collision(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    app = _app()
    panel = PythonEditorPanel()
    assert panel.open_project(tmp_path)
    target = tmp_path / "demo.py"
    target.write_text("existing", encoding="utf-8")
    panel.insert_code("new")

    def select(parent, title, suggested, filters, *args):
        assert Path(suggested).parent == tmp_path.resolve()
        return str(tmp_path / "demo"), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", select)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    assert not panel.save_as_dialog()
    assert target.read_text(encoding="utf-8") == "existing"
    assert panel.editor.document().isModified()
    panel.close()
    app.processEvents()


def _run_panel(tmp_path, monkeypatch, source):
    from PySide6.QtWidgets import QMessageBox

    panel = PythonEditorPanel()
    panel.set_code(source)
    assert panel.save_file(tmp_path / "中文 脚本.py")
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    return panel


def _wait_python(panel):
    from PySide6.QtTest import QTest

    for _ in range(500):
        if panel.process is None:
            return
        QTest.qWait(20)
    panel.stop_python()
    raise AssertionError("Python 子进程未按时退出")


def test_run_python_sdk_utf8_and_working_directory(tmp_path, monkeypatch):
    app = _app()
    panel = _run_panel(tmp_path, monkeypatch,
                       "import mobibot\nfrom pathlib import Path\n"
                       "print('中文日志')\nPath('result.txt').write_text('ok')\n")
    panel.run_python()
    _wait_python(panel)
    assert "中文日志" in panel.output.toPlainText()
    assert "运行完成" in panel.output.toPlainText()
    assert (tmp_path / "result.txt").read_text() == "ok"
    assert not panel.editor.isReadOnly()
    panel.close()
    app.processEvents()


def test_run_python_traceback_location(tmp_path, monkeypatch):
    app = _app()
    panel = _run_panel(tmp_path, monkeypatch, "x = 1\ny = x / 0\n")
    panel.resize(900, 600)
    panel.show()
    app.processEvents()
    panel.run_python()
    _wait_python(panel)
    assert "ZeroDivisionError" in panel.output.toPlainText()
    assert panel.editor.textCursor().blockNumber() == 1
    snapshots = list(tmp_path.glob("中文 脚本.run-error-*.png"))
    assert len(snapshots) == 1
    assert snapshots[0].stat().st_size > 0
    assert "运行异常截图" in panel.output.toPlainText()
    panel.close()
    app.processEvents()


def test_run_python_stop_and_busy_guard(tmp_path, monkeypatch):
    app = _app()
    panel = _run_panel(tmp_path, monkeypatch, "import time\ntime.sleep(60)")
    panel.can_run = lambda: False
    panel.run_python()
    assert panel.process is None
    panel.can_run = lambda: True
    panel.run_python()
    assert panel.editor.isReadOnly()
    panel.stop_python()
    _wait_python(panel)
    assert "已停止" in panel.output.toPlainText()
    assert panel.run_button.isEnabled()
    panel.close()
    app.processEvents()


def test_run_log_export_and_clear(tmp_path, monkeypatch):
    from mobibot_desktop.widgets import python_editor

    app = _app()
    panel = PythonEditorPanel()
    panel.output.setPlainText("第一行日志\nTraceback: 错误")
    target = tmp_path / "运行日志.txt"
    monkeypatch.setattr(
        python_editor.QFileDialog, "getSaveFileName",
        lambda *args: (str(target.with_suffix("")), ""),
    )
    assert panel.save_log()
    assert target.read_text(encoding="utf-8") == "第一行日志\nTraceback: 错误\n"
    panel.clear_log()
    assert panel.output.toPlainText() == ""
    panel.close()
    app.processEvents()


def test_run_log_export_empty_and_cancel_are_safe(monkeypatch):
    from mobibot_desktop.widgets import python_editor

    app = _app()
    panel = PythonEditorPanel()
    assert panel.save_log() is False
    panel.output.setPlainText("保留日志")
    monkeypatch.setattr(
        python_editor.QFileDialog, "getSaveFileName", lambda *args: ("", ""),
    )
    assert panel.save_log() is False
    assert panel.output.toPlainText() == "保留日志"
    panel.close()
    app.processEvents()


def test_standalone_syntax_check_reports_valid_script(tmp_path):
    app = _app()
    panel = PythonEditorPanel()
    panel.set_code("def run():\n    return 42\n")
    statuses = []
    panel.status_changed.connect(statuses.append)
    assert panel.check_syntax()
    assert panel.process is None
    assert "语法检查通过" in statuses[-1]
    assert "未发现语法错误" in panel.output.toPlainText()
    panel.close()
    app.processEvents()


def test_run_python_syntax_preflight_focuses_error_line(tmp_path, monkeypatch):
    app = _app()
    panel = _run_panel(tmp_path, monkeypatch, "x = 1\nif True\n    print(x)\n")
    statuses = []
    panel.status_changed.connect(statuses.append)
    panel.run_python()
    assert panel.process is None
    assert panel.editor.textCursor().blockNumber() == 1
    assert "语法检查失败" in statuses[-1]
    assert "第 2 行" in statuses[-1]
    assert "SyntaxError" not in panel.output.toPlainText()
    assert "语法检查失败" in panel.output.toPlainText()
    panel.close()
    app.processEvents()


def test_run_python_refuses_disk_change(tmp_path, monkeypatch):
    app = _app()
    panel = _run_panel(tmp_path, monkeypatch, "print(1)")
    panel.file_path.write_text("print(2)", encoding="utf-8")
    panel.run_python()
    assert panel.process is None
    panel.close()
    app.processEvents()


def test_debugger_controls_start_disabled_and_pause_event_updates_ui() -> None:
    app = _app()
    panel = PythonEditorPanel()
    assert panel.debug_button.isEnabled()
    assert not panel.debug_continue_button.isEnabled()
    assert not panel.debug_step_button.isEnabled()
    assert not panel.debug_next_button.isEnabled()
    assert not panel.debug_stop_button.isEnabled()

    panel.set_code("first = 1\nsecond = first + 1\n")
    panel._handle_debugger_event({
        "type": "paused",
        "filename": "sample.py",
        "line": 2,
        "function": "<module>",
        "locals": {"first": "1"},
        "globals": {"first": "1"},
    })
    assert panel.editor.textCursor().blockNumber() == 1
    assert panel.debug_continue_button.isEnabled()
    assert panel.debug_step_button.isEnabled()
    assert panel.debug_next_button.isEnabled()
    assert "first" in panel.output.toPlainText()
    assert "已暂停" in panel.output.toPlainText()
    panel._handle_debugger_event({"type": "finished"})
    assert panel.debug_button.isEnabled()
    assert not panel.debug_continue_button.isEnabled()
    assert not panel.editor.isReadOnly()
    panel.close()
    app.processEvents()


def test_debugger_requires_breakpoint_before_start(tmp_path: Path, monkeypatch) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "no_breakpoint.py"
    target.write_text("print('hello')\n", encoding="utf-8")
    assert panel.load_file(target)
    statuses = []
    panel.status_changed.connect(statuses.append)
    panel.start_debugging()
    assert panel._debug_session is None
    assert "至少一个断点" in statuses[-1]
    panel.close()
    app.processEvents()


def test_editor_persists_breakpoints_with_script_and_restores_them(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "persistent.py"
    panel.set_code("first = 1\nsecond = 2\nthird = 3\n")
    panel.editor.set_breakpoints([1, 3])
    assert panel.save_file(target)
    metadata = panel._breakpoint_metadata_path(target)
    assert metadata.exists()

    panel.editor.clear_breakpoints()
    assert panel.load_file(target)
    assert panel.editor.breakpoints == frozenset({1, 3})
    panel.close()
    app.processEvents()


def test_editor_missing_or_invalid_breakpoint_metadata_is_safe(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "plain.py"
    target.write_text("print('ok')\n", encoding="utf-8")
    panel.editor.set_breakpoints([1])
    assert panel.load_file(target)
    assert panel.editor.breakpoints == frozenset()

    metadata = panel._breakpoint_metadata_path(target)
    metadata.write_text('{"version": 999, "lines": [1]}', encoding="utf-8")
    statuses = []
    panel.status_changed.connect(statuses.append)
    assert panel.load_file(target)
    assert panel.editor.breakpoints == frozenset()
    assert any("读取断点配置失败" in status for status in statuses)
    panel.close()
    app.processEvents()


def test_debugger_variable_tree_shows_local_and_global_snapshots(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    panel._handle_debugger_event({
        "type": "paused",
        "filename": str(tmp_path / "inspect.py"),
        "line": 3,
        "function": "run",
        "locals": {"counter": "7", "device": "Phone(...)"},
        "globals": {"CONFIG": "{'retry': 3}"},
        "stack": [{"function": "run", "line": 3}],
    })
    tree = panel.variable_tree
    assert not tree.isHidden()
    assert tree.topLevelItemCount() == 2
    local_group = tree.topLevelItem(0)
    global_group = tree.topLevelItem(1)
    assert local_group.text(0) == "局部变量"
    assert local_group.childCount() == 2
    assert local_group.child(0).text(0) == "counter"
    assert local_group.child(0).text(1) == "7"
    assert global_group.text(0) == "全局变量"
    assert global_group.child(0).text(0) == "CONFIG"

    panel._handle_debugger_event({"type": "finished"})
    assert tree.isHidden()
    panel.close()
    app.processEvents()

    
def test_debug_expression_ui_displays_result_and_error() -> None:
    app = _app()
    panel = PythonEditorPanel()
    assert not panel.expression_button.isEnabled()
    panel._handle_debugger_event({"type": "paused", "line": 1, "filename": "sample.py",
                                  "function": "<module>", "locals": {}, "globals": {},
                                  "stack": []})
    assert panel.expression_button.isEnabled()
    panel._handle_debugger_event({"type": "expression_result",
                                  "expression": "count + 1", "result": "8"})
    assert "count + 1 = 8" == panel.expression_result.text()
    panel._handle_debugger_event({"type": "expression_error",
                                  "expression": "unknown", "message": "变量不存在"})
    assert "变量不存在" in panel.expression_result.text()
    panel._handle_debugger_event({"type": "finished"})
    assert not panel.expression_button.isEnabled()
    assert panel.expression_result.text() == ""
    panel.close()
    app.processEvents()


def test_debugger_exception_saves_editor_snapshot(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "failure.py"
    target.write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    assert panel.load_file(target)
    panel.resize(900, 600)
    panel.show()
    app.processEvents()

    panel._handle_debugger_event({
        "type": "exception",
        "exception": "RuntimeError",
        "message": "boom",
        "traceback": "Traceback: RuntimeError: boom",
    })
    snapshots = list(tmp_path.glob("failure.debug-error-*.png"))
    assert len(snapshots) == 1
    assert snapshots[0].stat().st_size > 0
    assert "调试界面截图" in panel.output.toPlainText()
    panel.close()
    app.processEvents()


def test_debug_expression_history_deduplicates_and_limits_to_twenty() -> None:
    app = _app()
    panel = PythonEditorPanel()
    for index in range(25):
        panel._remember_debug_expression(f"value_{index}")
    panel._remember_debug_expression("value_10")
    assert panel.expression_history.count() == 20
    assert panel.expression_history.itemText(0) == "value_10"
    assert panel.expression_history.itemText(1) == "value_24"
    assert panel.expression_history.findText("value_0") == -1
    panel._restore_debug_expression(1)
    assert panel.expression_input.text() == "value_24"
    panel.close()
    app.processEvents()


def test_debug_watch_adds_deduplicates_removes_and_refreshes_results() -> None:
    app = _app()
    panel = PythonEditorPanel()
    panel.watch_input.setText("counter + 1")
    panel._add_debug_watch()
    assert panel.watch_list.count() == 1
    assert not panel.watch_list.isHidden()
    panel.watch_input.setText("counter + 1")
    panel._add_debug_watch()
    assert panel.watch_list.count() == 1
    panel._handle_debugger_event({
        "type": "expression_result",
        "expression": "counter + 1",
        "result": "8",
    })
    assert panel.watch_list.item(0).text() == "counter + 1  =  8"
    panel._handle_debugger_event({
        "type": "expression_error",
        "expression": "counter + 1",
        "message": "变量不存在",
    })
    assert "变量不存在" in panel.watch_list.item(0).text()
    panel.watch_list.setCurrentRow(0)
    panel._remove_debug_watch()
    assert panel.watch_list.count() == 0
    assert panel.watch_list.isHidden()
    panel.close()
    app.processEvents()


def test_debug_watch_refresh_queues_each_expression_when_paused() -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QListWidgetItem

    app = _app()
    panel = PythonEditorPanel()
    class FakeSession:
        is_finished = False
        def __init__(self):
            self.expressions = []
        def evaluate_expression(self, expression):
            self.expressions.append(expression)
    fake = FakeSession()
    panel._debug_session = fake
    panel.watch_input.setText("pending_value")
    panel._add_debug_watch()
    assert fake.expressions == []
    panel.debug_continue_button.setEnabled(True)
    panel.watch_input.setText("active_value")
    panel._add_debug_watch()
    assert fake.expressions == ["active_value"]
    panel.watch_list.clear()
    fake.expressions.clear()
    for expression in ("counter", "device.width"):
        item = QListWidgetItem(expression)
        item.setData(Qt.ItemDataRole.UserRole, expression)
        panel.watch_list.addItem(item)
    panel._refresh_debug_watches()
    assert fake.expressions == ["counter", "device.width"]
    panel._debug_session = None
    panel.close()
    app.processEvents()


def test_editor_persists_and_restores_conditional_breakpoints(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "conditional.py"
    panel.set_code("first = 1\nsecond = 2\nthird = 3\n")
    panel.editor.set_breakpoints([1, 2, 3])
    panel._breakpoint_conditions = {2: "second > 1", 3: "third == 3"}
    assert panel.save_file(target)

    metadata = panel._breakpoint_metadata_path(target)
    payload = __import__("json").loads(metadata.read_text(encoding="utf-8"))
    assert payload["version"] == 4
    assert payload["source_sha256"] == __import__("hashlib").sha256(target.read_bytes()).hexdigest()
    assert payload["lines"] == [1, 2, 3]
    assert payload["conditions"] == {"2": "second > 1", "3": "third == 3"}

    panel.editor.clear_breakpoints()
    panel._breakpoint_conditions.clear()
    assert panel.load_file(target)
    assert panel.editor.breakpoints == frozenset({1, 2, 3})
    assert panel._breakpoint_conditions == {2: "second > 1", 3: "third == 3"}
    panel.close()
    app.processEvents()


def test_editor_loads_legacy_breakpoint_metadata_without_conditions(tmp_path: Path) -> None:
    import json

    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "legacy.py"
    target.write_text("first = 1\nsecond = 2\n", encoding="utf-8")
    panel._breakpoint_metadata_path(target).write_text(
        json.dumps({"version": 1, "lines": [2]}), encoding="utf-8"
    )
    panel._breakpoint_conditions = {2: "stale"}
    assert panel.load_file(target)
    assert panel.editor.breakpoints == frozenset({2})
    assert panel._breakpoint_conditions == {}
    panel.close()
    app.processEvents()


def test_editor_drops_condition_when_breakpoint_is_removed_or_cleared() -> None:
    app = _app()
    panel = PythonEditorPanel()
    panel.set_code("first = 1\nsecond = 2\n")
    panel.editor.set_breakpoints([1, 2])
    panel._breakpoint_conditions = {1: "first == 1", 2: "second == 2"}
    panel.editor.textCursor().setPosition(0)
    panel.toggle_current_breakpoint()
    assert panel.editor.breakpoints == frozenset({2})
    assert panel._breakpoint_conditions == {2: "second == 2"}
    panel.clear_all_breakpoints()
    assert panel.editor.breakpoints == frozenset()
    assert panel._breakpoint_conditions == {}
    panel.close()
    app.processEvents()


def test_editor_gutter_removal_also_removes_condition_expression() -> None:
    app = _app()
    panel = PythonEditorPanel()
    panel.set_code("first = 1\nsecond = 2\n")
    panel.editor.set_breakpoints([1, 2])
    panel._breakpoint_conditions = {1: "first == 1", 2: "second == 2"}
    panel.editor.toggle_breakpoint(1)
    assert panel.editor.breakpoints == frozenset({2})
    assert panel._breakpoint_conditions == {2: "second == 2"}
    panel.close()
    app.processEvents()


def test_editor_persists_and_restores_watch_expressions_per_script(tmp_path: Path) -> None:
    import json

    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "watched.py"
    panel.set_code("counter = 1\n")
    panel.watch_input.setText("counter")
    panel._add_debug_watch()
    panel.watch_input.setText("counter + 1")
    panel._add_debug_watch()
    assert panel.save_file(target)

    metadata = json.loads(
        panel._breakpoint_metadata_path(target).read_text(encoding="utf-8")
    )
    assert metadata["version"] == 4
    assert metadata["source_sha256"] == __import__("hashlib").sha256(target.read_bytes()).hexdigest()
    assert metadata["watch_expressions"] == ["counter", "counter + 1"]

    panel.watch_list.clear()
    panel.watch_list.hide()
    assert panel.load_file(target)
    assert [
        panel.watch_list.item(index).data(__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.ItemDataRole.UserRole)
        for index in range(panel.watch_list.count())
    ] == ["counter", "counter + 1"]
    assert not panel.watch_list.isHidden()

    other = tmp_path / "other.py"
    other.write_text("value = 2\n", encoding="utf-8")
    assert panel.load_file(other)
    assert panel.watch_list.count() == 0
    assert panel.watch_list.isHidden()
    panel.close()
    app.processEvents()


def test_editor_rejects_invalid_watch_metadata_safely(tmp_path: Path) -> None:
    import json

    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "invalid_watch.py"
    target.write_text("value = 1\n", encoding="utf-8")
    panel._breakpoint_metadata_path(target).write_text(
        json.dumps({"version": 3, "lines": [], "conditions": {},
                    "watch_expressions": ["ok", 42]}),
        encoding="utf-8",
    )
    statuses = []
    panel.status_changed.connect(statuses.append)
    assert panel.load_file(target)
    assert panel.watch_list.count() == 0
    assert any("读取断点配置失败" in status for status in statuses)
    panel.close()
    app.processEvents()


def test_script_interpreter_uses_bundled_runtime_when_frozen(tmp_path):
    from mobibot_desktop.widgets.python_editor import PythonEditorPanel

    executable = tmp_path / "Mobibot.exe"
    executable.touch()
    runtime = tmp_path / "runtime" / "python.exe"
    runtime.parent.mkdir()
    runtime.touch()

    assert PythonEditorPanel._resolve_script_interpreter(
        executable, frozen=True
    ) == runtime
    assert PythonEditorPanel._resolve_script_interpreter(
        executable, frozen=False
    ) == executable.resolve()


def test_frozen_script_interpreter_missing_is_detectable(tmp_path):
    from mobibot_desktop.widgets.python_editor import PythonEditorPanel

    executable = tmp_path / "Mobibot.exe"
    executable.touch()
    interpreter = PythonEditorPanel._resolve_script_interpreter(executable, frozen=True)
    assert interpreter == tmp_path / "runtime" / "python.exe"
    assert not interpreter.is_file()


def test_old_process_signals_cannot_clear_replacement_process_or_unlock_editor():
    from PySide6.QtCore import QProcess

    app = _app()
    panel = PythonEditorPanel()
    old = QProcess(panel)
    replacement = QProcess(panel)
    panel._connect_python_process_signals(old)
    panel._connect_python_process_signals(replacement)
    panel.process = replacement
    panel._stopping = False
    panel._lock_python(True)
    panel.output.setPlainText("replacement")
    try:
        old.started.emit()
        old.readyReadStandardOutput.emit()
        old.errorOccurred.emit(QProcess.ProcessError.FailedToStart)
        old.finished.emit(1, QProcess.ExitStatus.CrashExit)

        assert panel.process is replacement
        assert panel.editor.isReadOnly()
        assert panel.output.toPlainText() == "replacement"
    finally:
        panel.process = None
        panel._lock_python(False)
        old.deleteLater()
        replacement.deleteLater()
        panel.close()
        app.processEvents()


def test_run_python_refuses_debug_session_started_during_confirmation(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app = _app()
    panel = _run_panel(tmp_path, monkeypatch, "print('synthetic')")

    def confirm(*args):
        panel._debug_session = object()
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    try:
        panel.run_python()
        assert panel.process is None
    finally:
        panel._debug_session = None
        if panel.process is not None:
            panel.stop_python()
            _wait_python(panel)
        panel.close()
        app.processEvents()


def test_run_terminal_normal_success_is_not_relabelled_after_late_stop():
    import codecs

    from PySide6.QtCore import QProcess

    app = _app()
    panel = PythonEditorPanel()
    process = QProcess(panel)
    panel.process = process
    panel._decoder = codecs.getincrementaldecoder("utf-8")("replace")
    panel._stopping = True
    panel._lock_python(True)
    panel._finish_python(0, QProcess.ExitStatus.NormalExit, owner=process)
    assert panel.process is None
    assert "运行完成" in panel.output.toPlainText()
    assert "停止请求" in panel.output.toPlainText()
    assert not panel.editor.isReadOnly()
    panel.close()
    app.processEvents()


def test_run_python_rejects_editor_and_disk_both_changed_during_confirmation(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app = _app()
    panel = _run_panel(tmp_path, monkeypatch, "print('before')")

    def confirm(*args):
        panel.set_code("print('after')")
        panel.file_path.write_text(panel.code(), encoding="utf-8")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    try:
        panel.run_python()
        assert panel.process is None
    finally:
        if panel.process is not None:
            panel.stop_python()
            _wait_python(panel)
        panel.close()
        app.processEvents()


def test_debugger_ignores_old_owner_terminal_and_paused_events():
    app = _app()
    panel = PythonEditorPanel()
    replacement = object()
    owner = object()
    panel._debug_session = replacement
    panel._debug_session_owner = owner
    panel.editor.setReadOnly(True)
    panel.output.setPlainText("replacement")
    try:
        panel._dispatch_debugger_event((object(), {"type": "finished"}))
        panel._dispatch_debugger_event((object(), {"type": "paused", "line": 1}))
        assert panel._debug_session is replacement
        assert panel._debug_session_owner is owner
        assert panel.editor.isReadOnly()
        assert panel.output.toPlainText() == "replacement"
    finally:
        panel._debug_session = None
        panel._debug_session_owner = None
        panel.editor.setReadOnly(False)
        panel.close()
        app.processEvents()


def test_debugger_rejects_editor_and_disk_changes_during_confirmation(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app = _app()
    panel = _run_panel(tmp_path, monkeypatch, "x = 1\n")
    panel.editor.toggle_breakpoint(1)

    def confirm(*args):
        panel.set_code("x = 2\n")
        panel.file_path.write_text(panel.code(), encoding="utf-8")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    try:
        panel.start_debugging()
        assert panel._debug_session is None
    finally:
        if panel._debug_session is not None:
            panel._debug_session.command("stop")
        panel.close()
        app.processEvents()


def test_python_editor_rejects_external_replacement_and_keeps_draft(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "shared.py"
    target.write_bytes(b"first = 1\r\n")
    assert panel.load_file(target)
    panel.set_code("draft = 2\n")
    panel.editor.document().setModified(True)
    target.write_bytes(b"external = 3\r\n")
    try:
        assert not panel.save_file()
        assert target.read_bytes() == b"external = 3\r\n"
        assert panel.code() == "draft = 2\n"
        assert panel.editor.document().isModified()
        assert panel.save_file(tmp_path / "new.py")
        assert (tmp_path / "new.py").read_text(encoding="utf-8") == "draft = 2\n"
    finally:
        panel.close()
        app.processEvents()


def test_python_editor_rechecks_exact_save_as_confirmation(tmp_path: Path, monkeypatch) -> None:
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "existing.py"
    target.write_text("old = 1\n", encoding="utf-8")
    panel.set_code("draft = 2\n")
    panel.editor.document().setModified(True)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))

    def replace_during_confirmation(*args):
        target.write_text("new = 3\n", encoding="utf-8")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", replace_during_confirmation)
    try:
        assert not panel.save_as_dialog()
        assert target.read_text(encoding="utf-8") == "new = 3\n"
        assert panel.code() == "draft = 2\n"
        assert panel.file_path is None
    finally:
        panel.close()
        app.processEvents()


def test_breakpoints_from_another_source_revision_are_not_applied(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "source.py"
    panel.set_code("line = 1\n")
    panel.editor.set_breakpoints([1])
    assert panel.save_file(target)
    target.write_text("different = 2\n", encoding="utf-8")
    statuses = []
    panel.status_changed.connect(statuses.append)
    try:
        assert panel.load_file(target)
        assert panel.editor.breakpoints == frozenset()
        assert any("断点配置与当前脚本正文不匹配" in item for item in statuses)
    finally:
        panel.close()
        app.processEvents()


def test_external_breakpoint_metadata_is_preserved_and_warning_not_overwritten(tmp_path: Path) -> None:
    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "source.py"
    panel.set_code("line = 1\n")
    panel.editor.set_breakpoints([1])
    assert panel.save_file(target)
    sidecar = panel._breakpoint_metadata_path(target)
    replacement = b'{"version":3,"lines":[],"conditions":{},"watch_expressions":[]}'
    sidecar.write_bytes(replacement)
    panel.set_code("line = 2\n")
    statuses = []
    panel.status_changed.connect(statuses.append)
    try:
        assert panel.save_file()
        assert target.read_text(encoding="utf-8") == "line = 2\n"
        assert sidecar.read_bytes() == replacement
        assert "断点保存失败" in statuses[-1]
    finally:
        panel.close()
        app.processEvents()


def test_breakpoint_metadata_rejects_ambiguous_or_invalid_fields_and_preserves_evidence(tmp_path: Path):
    import hashlib

    app = _app()
    panel = PythonEditorPanel()
    target = tmp_path / "strict.py"
    target.write_text("x = 1\ny = 2\n", encoding="utf-8")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    prefix = '{"version":4,"source_sha256":"' + digest + '",'
    payloads = [
        prefix + '"lines":[1],"lines":[2]}',
        prefix + '"lines":[1],"conditions":{"1":"x","1":"y"}}',
        prefix + '"lines":[1],"extra":NaN}',
        prefix + '"lines":[1],"watch_expressions":["\\ud800"]}',
        prefix + '"lines":[1,1]}',
        prefix + '"lines":[1,999]}',
        prefix + '"lines":[1],"conditions":{"1":"' + "x" * 257 + '"}}',
    ]
    statuses = []
    panel.status_changed.connect(statuses.append)
    sidecar = panel._breakpoint_metadata_path(target)
    try:
        for payload in payloads:
            sidecar.write_text(payload, encoding="utf-8")
            assert panel.load_file(target)
            assert not panel.editor.breakpoints
            assert not panel._breakpoint_conditions
            assert panel.watch_list.count() == 0
            assert "读取断点配置失败" in statuses[-1]
            assert panel._breakpoint_file_identity is None
            assert panel.save_file()
            assert sidecar.read_text(encoding="utf-8") == payload
            assert "断点保存失败" in statuses[-1]
    finally:
        panel.close()
        app.processEvents()


def test_debug_watch_ui_respects_persisted_budget():
    app = _app()
    panel = PythonEditorPanel()
    statuses = []
    panel.status_changed.connect(statuses.append)
    try:
        panel.watch_input.setText("x" * 257)
        panel._add_debug_watch()
        assert panel.watch_list.count() == 0
        assert "256" in statuses[-1]
        for i in range(20):
            panel.watch_input.setText(f"value_{i}")
            panel._add_debug_watch()
        panel.watch_input.setText("extra")
        panel._add_debug_watch()
        assert panel.watch_list.count() == 20
        assert "20" in statuses[-1]
        panel.watch_input.setText("value_0")
        panel._add_debug_watch()
        assert panel.watch_list.currentRow() == 0
    finally:
        panel.close()
        app.processEvents()


def test_run_and_debug_reject_same_normalized_text_replaced_during_confirmation(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app = _app()
    for mode in ("run", "debug"):
        root = tmp_path / mode
        root.mkdir()
        panel = _run_panel(root, monkeypatch, "x = 1\n")
        panel.editor.toggle_breakpoint(1)
        def confirm(*args):
            panel.file_path.write_bytes(b"x = 1\r\n")
            return QMessageBox.StandardButton.Yes
        monkeypatch.setattr(QMessageBox, "question", confirm)
        try:
            if mode == "run":
                panel.run_python()
            else:
                panel.start_debugging()
            assert panel.process is None
            assert panel._debug_session is None
            assert panel.code() == "x = 1\n"
        finally:
            if panel.process is not None:
                panel.stop_python()
                _wait_python(panel)
            if panel._debug_session is not None:
                panel._debug_session.command("stop")
            panel.close()
            app.processEvents()


def test_log_export_confirms_final_suffix_path_before_overwrite(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from mobibot_desktop.widgets import python_editor

    app = _app()
    panel = PythonEditorPanel()
    panel.output.setPlainText("new log")
    target = tmp_path / "existing.txt"
    target.write_text("old log", encoding="utf-8")
    monkeypatch.setattr(
        python_editor.QFileDialog, "getSaveFileName",
        lambda *args: (str(target.with_suffix("")), ""),
    )
    confirmations = []

    def deny(*args):
        confirmations.append(args[2])
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(python_editor.QMessageBox, "question", deny)
    try:
        assert panel.save_log() is False
        assert str(target) in confirmations[0]
        assert target.read_text(encoding="utf-8") == "old log"
        assert panel.output.toPlainText() == "new log"
    finally:
        panel.close()
        app.processEvents()


def test_log_export_approval_never_overwrites_replacement_during_dialog(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from mobibot_desktop.widgets import python_editor

    app = _app()
    panel = PythonEditorPanel()
    panel.output.setPlainText("new log")
    target = tmp_path / "existing.txt"
    target.write_text("old log", encoding="utf-8")
    monkeypatch.setattr(
        python_editor.QFileDialog, "getSaveFileName", lambda *args: (str(target), ""),
    )

    def confirm(*args):
        target.write_text("replacement", encoding="utf-8")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(python_editor.QMessageBox, "question", confirm)
    try:
        assert panel.save_log() is False
        assert target.read_text(encoding="utf-8") == "replacement"
        assert panel.output.toPlainText() == "new log"
        monkeypatch.setattr(
            python_editor.QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes,
        )
        assert panel.save_log()
        assert target.read_text(encoding="utf-8") == "new log\n"
    finally:
        panel.close()
        app.processEvents()
