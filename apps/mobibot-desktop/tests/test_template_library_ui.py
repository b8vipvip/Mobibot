"""抓抓工具与模板资源库的桌面界面集成测试。"""

from PySide6.QtWidgets import QApplication

from mobibot_desktop.widgets import screen_inspector
from mobibot_desktop.widgets.screen_inspector import ScreenInspectorPanel
from mobibot_desktop.template_library import TemplateLibrary


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_screen_inspector_loads_template_from_local_library(tmp_path) -> None:
    app = _app()
    panel = ScreenInspectorPanel()
    panel._template_library = TemplateLibrary(tmp_path / "templates")
    asset = panel._template_library.add("登录按钮", b"template-bytes")
    panel._refresh_template_library(asset.sha256)

    panel._load_template_from_library()

    assert panel._template_payload == b"template-bytes"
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
    asset = panel._template_library.add("活动模板", b"active-template")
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

    assert panel._template_library.list()[0].name == "新名称"
    assert panel.template_library_combo.currentData() == asset.sha256
    panel.close()
    app.processEvents()
