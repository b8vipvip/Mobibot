"""抓抓工具与模板资源库的桌面界面集成测试。"""

from io import BytesIO

from PIL import Image
from PySide6.QtWidgets import QApplication

from mobibot_desktop.widgets import screen_inspector
from mobibot_desktop.widgets.screen_inspector import ScreenInspectorPanel
from mobibot_desktop.template_library import TemplateLibrary


def _png(color="red") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (3, 2), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_screen_inspector_loads_template_from_local_library(tmp_path) -> None:
    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    asset = panel._template_library.add("登录按钮", _png())
    panel._refresh_template_library(asset.sha256)

    panel._load_template_from_library()

    assert panel._template_payload == _png()
    assert panel._template_path == str(panel._template_library.file_path(asset.sha256))
    assert panel.template_path_label.text() == "资源库：登录按钮"
    panel.close()
    app.processEvents()


def test_screen_inspector_imports_current_template_into_library(
    tmp_path, monkeypatch
) -> None:
    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    panel._template_payload = b"cropped-template"
    panel._template_path = "模板截图.png"
    monkeypatch.setattr(
        screen_inspector.QInputDialog,
        "getText",
        staticmethod(lambda *args, **kwargs: ("首页按钮", True)),
    )

    panel._import_template_to_library()

    assets = panel._template_library.list()
    assert len(assets) == 1
    assert assets[0].name == "首页按钮"
    assert panel.template_library_combo.currentData() == assets[0].sha256
    panel.close()
    app.processEvents()


def test_deleting_active_library_template_clears_stale_generated_path(
    tmp_path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QMessageBox

    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    asset = panel._template_library.add("活动模板", _png())
    panel._refresh_template_library(asset.sha256)
    panel._load_template_from_library()
    monkeypatch.setattr(
        screen_inspector.QMessageBox,
        "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes),
    )

    panel._delete_template_from_library()

    assert panel._template_payload is None
    assert panel._template_path == ""
    assert panel.template_path_label.text() == "未选择模板图片"
    assert panel._template_library.list() == []
    assert not panel.find_image_button.isEnabled()
    panel.close()
    app.processEvents()


def test_screen_inspector_renames_library_template(tmp_path, monkeypatch) -> None:
    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    asset = panel._template_library.add("旧名称", b"template")
    panel._refresh_template_library(asset.sha256)
    monkeypatch.setattr(
        screen_inspector.QInputDialog,
        "getText",
        staticmethod(lambda *args, **kwargs: ("新名称", True)),
    )

    panel._rename_template_in_library()

    assert panel._template_library.list(include_damaged=True)[0].name == "新名称"
    assert panel.template_library_combo.currentData() == asset.sha256
    panel.close()
    app.processEvents()


def test_failed_replacement_template_load_clears_previous_template(tmp_path) -> None:
    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    old = panel._template_library.add("原模板", _png())
    bad = panel._template_library.add("损坏模板", _png("blue"))
    panel._refresh_template_library(old.sha256)
    panel._load_template_from_library()
    assert panel._template_payload == _png()
    panel._template_library.file_path(bad.sha256).write_bytes(b"modified")
    panel._refresh_template_library(bad.sha256)
    panel._load_template_from_library()
    assert panel._template_payload is None
    assert panel._template_path == ""
    assert not panel.find_image_button.isEnabled()
    panel.close()
    app.processEvents()


def test_explicit_delete_of_corrupted_active_template_checks_current_snapshot(
    tmp_path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QMessageBox

    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    asset = panel._template_library.add("损坏模板", _png())
    panel._refresh_template_library(asset.sha256)
    panel._load_template_from_library()
    panel._template_library.file_path(asset.sha256).write_bytes(b"modified")
    monkeypatch.setattr(
        panel._template_library, "file_path",
        lambda *args: (_ for _ in ()).throw(ValueError("文件校验失败")),
    )
    monkeypatch.setattr(
        screen_inspector.QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes),
    )
    panel._delete_template_from_library()
    assert panel._template_library.list() == []
    assert panel._template_payload is None
    assert not panel.find_image_button.isEnabled()
    panel.close()
    app.processEvents()


def test_rename_of_corrupted_active_template_invalidates_current_selection(tmp_path, monkeypatch):
    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    asset = panel._template_library.add("原名", _png())
    panel._refresh_template_library(asset.sha256)
    panel._load_template_from_library()
    panel._template_library.file_path(asset.sha256).write_bytes(b"modified")
    monkeypatch.setattr(
        screen_inspector.QInputDialog, "getText",
        staticmethod(lambda *args, **kwargs: ("新名", True)),
    )
    panel._rename_template_in_library()
    assert panel._template_library.list(include_damaged=True)[0].name == "新名"
    assert panel._template_payload is None
    assert not panel.find_image_button.isEnabled()
    panel.close()
    app.processEvents()


def test_confirmed_damaged_cleanup_rejects_replacement_during_dialog(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    asset = panel._template_library.add("损坏模板", _png())
    panel._refresh_template_library(asset.sha256)
    panel._load_template_from_library()
    path = panel._template_library.directory / asset.file_name
    path.write_bytes(b"modified")

    def confirm(*args, **kwargs):
        assert "校验失败" in args[2]
        path.write_bytes(b"replaced")
        return QMessageBox.StandardButton.Yes

    try:
        monkeypatch.setattr(screen_inspector.QMessageBox, "question", confirm)
        panel._delete_template_from_library()
        assert path.read_bytes() == b"replaced"
        assert panel._template_library.list(include_damaged=True)[0].name == "损坏模板"
        assert panel._template_payload is None
    finally:
        panel.close()
        app.processEvents()


def test_load_integrity_valid_but_invalid_image_from_library(tmp_path):
    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    asset = panel._template_library.add("非图片", b"not an image")
    panel._refresh_template_library(asset.sha256)
    try:
        panel._load_template_from_library()
        assert panel._template_payload is None
        assert not panel.import_template_button.isEnabled()
    finally:
        panel.close()
        app.processEvents()
