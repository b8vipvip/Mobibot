"""抓抓工具的截图坐标与区域映射测试。"""

import pytest

from mobibot_desktop.widgets.screen_inspector import ScreenImageView, ScreenInspectorPanel
from PySide6.QtCore import QPointF, QRectF


def test_map_center_of_displayed_screenshot_to_original_pixel() -> None:
    rect = QRectF(50, 25, 400, 300)
    assert ScreenImageView.map_to_image(800, 600, rect, QPointF(250, 175)) == (400, 300)


def test_map_rejects_letterbox_and_outside_points() -> None:
    rect = QRectF(100, 50, 200, 400)
    assert ScreenImageView.map_to_image(100, 200, rect, QPointF(99, 100)) is None
    assert ScreenImageView.map_to_image(100, 200, rect, QPointF(301, 100)) is None


def test_map_clamps_last_pixel_without_exceeding_image_bounds() -> None:
    rect = QRectF(0, 0, 200, 400)
    assert ScreenImageView.map_to_image(100, 200, rect, QPointF(199.9, 399.9)) == (99, 199)


def test_map_rejects_invalid_image_dimensions() -> None:
    assert ScreenImageView.map_to_image(0, 200, QRectF(0, 0, 100, 100), QPointF(1, 1)) is None


def test_map_region_returns_original_image_coordinates_for_reverse_drag() -> None:
    rect = QRectF(50, 25, 400, 300)
    assert ScreenImageView.map_region_to_image(
        800, 600, rect, QPointF(350, 250), QPointF(150, 100)
    ) == (200, 150, 401, 301)


def test_map_region_rejects_selection_crossing_outside_image() -> None:
    rect = QRectF(50, 25, 400, 300)
    assert ScreenImageView.map_region_to_image(
        800, 600, rect, QPointF(100, 100), QPointF(500, 350)
    ) is None


def test_parse_target_rgb_accepts_hex_short_and_long_forms() -> None:
    assert ScreenInspectorPanel.parse_target_rgb("#F80") == (255, 136, 0)
    assert ScreenInspectorPanel.parse_target_rgb("#FF8800") == (255, 136, 0)


def test_parse_target_rgb_accepts_comma_separated_channels() -> None:
    assert ScreenInspectorPanel.parse_target_rgb("255, 136, 0") == (255, 136, 0)


def test_parse_target_rgb_rejects_invalid_values() -> None:
    import pytest

    for value in ("", "#GG0000", "#12", "256,0,0", "1,2", "1,a,3"):
        with pytest.raises(ValueError):
            ScreenInspectorPanel.parse_target_rgb(value)



def test_build_python_snippet_for_picked_coordinate() -> None:
    snippet = ScreenInspectorPanel.build_python_snippet(pixel=(123, 456))
    assert "phone.tap(123, 456)" in snippet
    compile(snippet, "<grab-coordinate>", "exec")


def test_build_python_snippet_for_selected_region() -> None:
    snippet = ScreenInspectorPanel.build_python_snippet(region=(10, 20, 300, 400))
    assert "region = (10, 20, 300, 400)" in snippet
    compile(snippet, "<grab-region>", "exec")


def test_build_python_snippet_for_image_template_uses_safe_path_literal() -> None:
    path = r"C:\Mobibot 项目\模板图片.png"
    snippet = ScreenInspectorPanel.build_python_snippet(
        region=(1, 2, 30, 40),
        image_template_path=path,
        image_threshold=0.87,
        image_template_sha256="a" * 64,
        image_template_size=100,
    )
    assert repr(path) in snippet
    assert "threshold=0.87" in snippet
    assert "region=(1, 2, 30, 40)" in snippet
    compile(snippet, "<grab-image>", "exec")


def test_build_python_snippet_without_selection_is_empty() -> None:
    assert ScreenInspectorPanel.build_python_snippet() == ""



def test_copy_python_snippet_emits_code_for_editor_insertion() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    emitted: list[str] = []
    panel.code_generated.connect(emitted.append)
    panel._selected_pixel = (123, 456)
    panel._copy_python_snippet()

    assert len(emitted) == 1
    assert "phone.tap(123, 456)" in emitted[0]
    assert "phone.tap(123, 456)" in app.clipboard().text()
    panel.close()
    app.processEvents()


@pytest.mark.parametrize(
    "selection",
    ["same", "different", "away-and-back", "offline", "new-transport", "identity-change"],
)
def test_capture_result_only_applies_to_original_device_selection(
    monkeypatch: pytest.MonkeyPatch, selection: str
) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, Signal
    from PySide6.QtWidgets import QApplication

    from mobibot import DeviceInfo, DeviceState
    from mobibot_desktop.widgets import screen_inspector

    class FakeScreenshot(QObject):
        completed = Signal(bytes, str)
        finished = Signal()

        def __init__(self, serial, parent, *, approved_device=None):
            super().__init__(parent)
            self.approved = approved_device
            self.cancelled = False

        def cancel_pending(self):
            self.cancelled = True

        def start(self):
            pass

        def isRunning(self):
            return False  # 工作已结束，但信号仍可能在 GUI 线程队列里。

    monkeypatch.setattr(screen_inspector, "_ScreenshotThread", FakeScreenshot)
    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)
    phone_a = DeviceInfo(serial="A", state=DeviceState.DEVICE, transport_id="1")
    phone_b = DeviceInfo(serial="B", state=DeviceState.DEVICE, transport_id="2")
    panel.set_device(phone_a)
    panel.capture()
    thread = panel._thread
    assert thread is not None

    if selection == "same":
        panel.set_device(DeviceInfo(serial="A", state=DeviceState.DEVICE, transport_id="1"))
    elif selection == "new-transport":
        panel.set_device(DeviceInfo(serial="A", state=DeviceState.DEVICE, transport_id="3"))
    elif selection == "identity-change":
        panel.set_device(DeviceInfo(
            serial="A", state=DeviceState.DEVICE, transport_id="1", model="型号变化"
        ))
    elif selection == "offline":
        panel.set_device(DeviceInfo(serial="A", state=DeviceState.OFFLINE))
    else:
        panel.set_device(phone_b)
        if selection == "away-and-back":
            panel.set_device(phone_a)

    assert thread.cancelled == (selection != "same")
    thread.completed.emit(b"", "测试截图状态")
    assert ("截图失败：测试截图状态" in statuses) == (selection == "same")
    assert not panel.capture_button.isEnabled()
    panel.capture()
    assert panel._thread is thread
    thread.finished.emit()
    assert panel.capture_button.isEnabled() == (selection != "offline")
    # 只处理本用例的对象，避免刷新其他测试留下的延迟销毁事件。
    QCoreApplication.sendPostedEvents(thread, QEvent.Type.DeferredDelete)
    assert not any(isinstance(child, FakeScreenshot) for child in panel.children())
    panel.close()
    app.processEvents()


@pytest.mark.parametrize("kind", ["color", "image"])
def test_visual_search_drops_result_from_replaced_screenshot(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from PySide6.QtCore import QBuffer, QCoreApplication, QEvent, QIODevice, QObject, Signal
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    from mobibot_desktop.widgets import screen_inspector

    class FakeSearch(QObject):
        completed = Signal(object, str)
        finished = Signal()

        def __init__(self, *args):
            super().__init__(args[-1])

        def start(self):
            pass

        def isRunning(self):
            return False  # 结果可能已产生，但 GUI 尚未收到回调。

    def png(fill: int) -> bytes:
        image = QImage(2, 2, QImage.Format.Format_RGB32)
        image.fill(fill)
        buf = QBuffer()
        assert buf.open(QIODevice.OpenModeFlag.WriteOnly)
        assert image.save(buf, "PNG")
        return bytes(buf.data())

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)
    first = png(0xFF112233)
    second = png(0xFF445566)
    panel._template_payload = first
    panel.target_color_input.setText("#112233")
    panel._apply_capture(first, "")

    if kind == "color":
        monkeypatch.setattr(screen_inspector, "_ColorSearchThread", FakeSearch)
        start = panel._start_color_search
        get_thread = lambda: panel._color_thread
        button = panel.find_color_button
    else:
        monkeypatch.setattr(screen_inspector, "_ImageSearchThread", FakeSearch)
        start = panel._start_image_search
        get_thread = lambda: panel._image_thread
        button = panel.find_image_button

    start()
    old_thread = get_thread()
    assert old_thread is not None
    panel._apply_capture(second, "")
    statuses.clear()
    old_thread.completed.emit([], "旧任务不应提示")
    assert not statuses
    assert not button.isEnabled()
    start()
    assert get_thread() is old_thread
    old_thread.finished.emit()
    assert button.isEnabled()

    start()
    new_thread = get_thread()
    assert new_thread is not None and new_thread is not old_thread
    new_thread.completed.emit([], "")
    assert "完成" in statuses[-1]
    new_thread.finished.emit()
    for finished_worker in (old_thread, new_thread):
        QCoreApplication.sendPostedEvents(finished_worker, QEvent.Type.DeferredDelete)
    assert not any(isinstance(child, FakeSearch) for child in panel.children())
    panel.close()
    app.processEvents()


@pytest.mark.parametrize("replace_template", [False, True])
def test_template_reload_drops_only_results_for_a_replaced_template(
    monkeypatch: pytest.MonkeyPatch, tmp_path, replace_template: bool
) -> None:
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    old_path = tmp_path / "before.png"
    from PIL import Image
    Image.new("RGB", (5, 5), "red").save(old_path)
    new_path = tmp_path / "after.png"
    Image.new("RGB", (5, 5), "blue").save(new_path)
    panel._template_path = str(old_path)
    panel._template_payload = old_path.read_bytes()
    old_match = SimpleNamespace(x=1, y=2, width=3, height=4, score=0.99)
    panel._apply_image_results([old_match], "")
    assert panel.copy_image_result_button.isEnabled()

    path = new_path if replace_template else old_path
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    panel._load_template()

    assert panel.copy_image_result_button.isEnabled() != replace_template
    assert panel.image_results.count() == (0 if replace_template else 1)
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)
    panel._apply_image_results([], "上一份模板的结果")
    assert bool(statuses) != replace_template
    panel.close()
    app.processEvents()


@pytest.mark.parametrize("region_changed", [False, True])
def test_region_change_drops_visual_search_results_and_preserves_region_copy(
    region_changed: bool,
) -> None:
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    panel._select_region(0, 0, 30, 40)
    # 模拟两项搜索都在原区域启动并得到一个可选结果。
    panel._color_search_revision = panel._screenshot_revision
    panel._image_search_revision = panel._screenshot_revision
    panel._apply_color_results([SimpleNamespace(x=1, y=2, rgb=(11, 22, 33))], "")
    panel._apply_image_results(
        [SimpleNamespace(x=1, y=2, width=3, height=4, score=0.99)], ""
    )
    assert panel.copy_image_result_button.isEnabled()

    panel._select_region(10 if region_changed else 0, 0, 30, 40)

    assert panel.copy_region_button.isEnabled()
    assert panel.copy_python_button.isEnabled()
    assert panel.copy_image_result_button.isEnabled() != region_changed
    assert panel.color_results.count() == (0 if region_changed else 1)
    assert panel.image_results.count() == (0 if region_changed else 1)
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)
    panel._apply_color_results([], "旧区域结果")
    panel._apply_image_results([], "旧区域结果")
    assert bool(statuses) != region_changed
    panel.close()
    app.processEvents()


def test_device_switch_clears_old_screenshot_and_visual_results(monkeypatch) -> None:
    from types import SimpleNamespace

    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    from mobibot import DeviceInfo, DeviceState
    from mobibot_desktop.widgets import screen_inspector

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(0xFF112233)
    buffer = QBuffer()
    assert buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    payload = bytes(buffer.data())

    phone_a = DeviceInfo(serial="phone-A", state=DeviceState.DEVICE)
    phone_b = DeviceInfo(serial="phone-B", state=DeviceState.DEVICE)
    panel.set_device(phone_a)
    panel._apply_capture(payload, "")
    panel._select_pixel(1, 1, image.pixelColor(1, 1))
    panel._select_region(0, 0, 2, 2)
    # 通过正常入口登记当前截图版本；同步桩只替代工作线程。
    class SignalStub:
        def __init__(self):
            self.callbacks = []

        def connect(self, callback):
            self.callbacks.append(callback)

        def emit(self, *args):
            for callback in self.callbacks:
                callback(*args)

    class SearchStub:
        def __init__(self, result):
            self.completed = SignalStub()
            self.finished = SignalStub()
            self.result = result

        def start(self):
            self.completed.emit([self.result], "")
            self.finished.emit()

        def deleteLater(self):
            pass

    monkeypatch.setattr(
        screen_inspector,
        "_ColorSearchThread",
        lambda *args: SearchStub(SimpleNamespace(x=1, y=1, rgb=(17, 34, 51))),
    )
    monkeypatch.setattr(
        screen_inspector,
        "_ImageSearchThread",
        lambda *args: SearchStub(SimpleNamespace(x=0, y=0, width=2, height=2, score=0.99)),
    )
    panel.target_color_input.setText("#112233")
    panel._set_template(payload, "test-template.png")
    panel._start_color_search()
    panel._start_image_search()
    assert panel._png_payload == payload
    assert panel.color_results.count() == 1
    assert panel.image_results.count() == 1

    panel.set_device(phone_b)

    assert panel._png_payload is None
    assert panel.image_view.image.isNull()
    assert panel.image_size_label.text() == "尚无截图"
    assert panel.color_results.count() == 0
    assert panel.image_results.count() == 0
    assert not panel.copy_button.isEnabled()
    assert not panel.copy_region_button.isEnabled()
    assert not panel.copy_image_result_button.isEnabled()
    assert not panel.find_color_button.isEnabled()
    assert not panel.find_image_button.isEnabled()
    assert panel._selected_pixel is None
    assert panel._region_bounds is None
    panel.close()
    app.processEvents()


def test_offline_transition_invalidates_pending_visual_search_results() -> None:
    from PySide6.QtWidgets import QApplication

    from mobibot import DeviceInfo, DeviceState

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    phone = DeviceInfo(serial="phone-A", state=DeviceState.DEVICE)
    panel.set_device(phone)
    panel._png_payload = b"old screenshot"
    panel._screenshot_revision = 4
    panel._color_search_revision = 4
    panel._image_search_revision = 4
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)

    panel.set_device(DeviceInfo(serial="phone-A", state=DeviceState.OFFLINE))
    statuses.clear()
    panel._apply_color_results([], "旧设备找色失败")
    panel._apply_image_results([], "旧设备找图失败")

    assert not statuses
    assert panel._png_payload is None
    assert panel._color_search_revision == -1
    assert panel._image_search_revision == -1
    panel.close()
    app.processEvents()


def test_set_empty_image_clears_previous_pixmap_and_display_mapping() -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.resize(400, 200)
    view.set_image(image)
    assert not view.pixmap().isNull()

    view.set_image(QImage())

    assert view.image.isNull()
    assert view.pixmap().isNull()
    assert view._display_rect.isEmpty()
    assert "获取截图" in view.text()
    view.close()
    app.processEvents()


def test_ocr_results_are_drawn_and_generate_python_text_locator() -> None:
    from PySide6.QtWidgets import QApplication

    from mobibot import TextMatch

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    emitted: list[str] = []
    panel.code_generated.connect(emitted.append)
    panel.ocr_confidence_input.setValue(55)
    panel._region_bounds = (1, 2, 30, 40)
    panel._apply_text_results(
        [TextMatch("登录", 12, 34, 40, 18, 96.5)], ""
    )

    assert panel.text_results.count() == 1
    assert "登录" in panel.text_results.item(0).text()
    assert panel.image_view._text_matches == [
        TextMatch("登录", 12, 34, 40, 18, 96.5)
    ]
    assert panel.copy_text_result_button.isEnabled()

    panel._copy_text_result()

    assert len(emitted) == 1
    assert "AutomationSession(phone).tap_text('登录', exact=True" in emitted[0]
    assert "min_confidence=55" in emitted[0]
    assert "region=(1, 2, 30, 40)" in emitted[0]
    assert "phone.tap(" not in emitted[0]
    panel.close()
    app.processEvents()


def test_ocr_search_drops_result_from_replaced_screenshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from PySide6.QtCore import QBuffer, QObject, QIODevice, Signal
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    from mobibot import TextMatch
    from mobibot_desktop.widgets import screen_inspector

    class FakeOCRSearch(QObject):
        completed = Signal(object, str)
        finished = Signal()

        def __init__(self, *args):
            super().__init__(args[-1])

        def start(self):
            pass

    def png(color: int) -> bytes:
        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(color)
        buffer = QBuffer()
        assert buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        assert image.save(buffer, "PNG")
        return bytes(buffer.data())

    monkeypatch.setattr(screen_inspector, "_OCRSearchThread", FakeOCRSearch)
    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    first, second = png(0xFF112233), png(0xFF445566)
    panel._apply_capture(first, "")
    panel._start_text_search()
    old_thread = panel._ocr_thread
    assert old_thread is not None

    panel._apply_capture(second, "")
    old_thread.completed.emit([TextMatch("旧截图", 1, 1, 2, 2, 99.0)], "")

    assert panel.text_results.count() == 0
    assert panel._text_matches == []
    assert panel._ocr_search_revision != panel._screenshot_revision
    old_thread.finished.emit()
    assert panel.find_text_button.isEnabled()
    panel.close()
    app.processEvents()


def test_ocr_results_are_invalidated_when_device_screen_size_changes() -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    from mobibot import DeviceInfo, DeviceState, ScreenSize, TextMatch

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    portrait = DeviceInfo(
        serial="phone-rotate",
        state=DeviceState.DEVICE,
        model="测试手机",
        screen_size=ScreenSize(1080, 2400),
    )
    landscape = DeviceInfo(
        serial="phone-rotate",
        state=DeviceState.DEVICE,
        model="测试手机",
        screen_size=ScreenSize(2400, 1080),
    )
    panel.set_device(portrait)
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    from PySide6.QtCore import QBuffer, QIODevice

    buffer = QBuffer()
    assert buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    panel._apply_capture(bytes(buffer.data()), "")
    panel._ocr_search_revision = panel._screenshot_revision
    panel._apply_text_results([TextMatch("确认", 1, 1, 2, 2, 95.0)], "")
    assert panel.text_results.count() == 1

    panel.set_device(landscape)

    assert panel._png_payload is None
    assert panel.text_results.count() == 0
    assert panel.image_view._text_matches == []
    assert not panel.copy_text_result_button.isEnabled()
    panel.close()
    app.processEvents()


def test_color_matching_mode_updates_tolerance_range() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()

    assert panel.color_mode_combo.currentData() == "channel"
    assert panel.tolerance_input.maximum() == 255
    assert panel.tolerance_label.text() == "通道容差："

    panel.color_mode_combo.setCurrentIndex(1)
    assert panel.color_mode_combo.currentData() == "euclidean"
    assert panel.tolerance_input.maximum() == 442
    assert panel.tolerance_label.text() == "综合色差："

    panel.tolerance_input.setValue(300)
    panel.color_mode_combo.setCurrentIndex(0)
    assert panel.tolerance_input.maximum() == 255
    assert panel.tolerance_input.value() == 255
    panel.close()
    app.processEvents()


def test_build_color_python_snippet_preserves_search_options_and_selected_pixel() -> None:
    snippet = ScreenInspectorPanel.build_color_python_snippet(
        target_rgb=(17, 34, 51),
        tolerance=12,
        mode="euclidean",
        match_xy=(123, 456),
        region=(10, 20, 300, 400),
    )

    assert "AutomationSession(phone).tap_color(" in snippet
    assert "(17, 34, 51)" in snippet
    assert "tolerance=12" in snippet
    assert "mode='euclidean'" in snippet
    assert "region=(10, 20, 300, 400)" in snippet
    assert "match_xy=(123, 456)" in snippet
    assert "phone.tap(" not in snippet
    compile(snippet, "<grab-color>", "exec")


def test_selected_color_result_generates_code_using_original_search_parameters() -> None:
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    emitted: list[str] = []
    panel.code_generated.connect(emitted.append)
    panel._color_search_options = ((17, 34, 51), 22, "channel", (2, 3, 40, 50))
    panel._apply_color_results(
        [SimpleNamespace(x=123, y=456, rgb=(18, 35, 52))], ""
    )

    panel.color_results.setCurrentRow(0)
    assert panel.copy_color_result_button.isEnabled()

    # 搜索完成后用户可能改变控件；生成代码必须仍使用当次搜索的参数。
    panel.target_color_input.setText("#ABCDEF")
    panel.tolerance_input.setValue(99)
    panel.color_mode_combo.setCurrentIndex(1)
    panel._region_bounds = (0, 0, 1, 1)
    panel._copy_color_result()

    assert len(emitted) == 1
    assert "(17, 34, 51)" in emitted[0]
    assert "tolerance=22" in emitted[0]
    assert "mode='channel'" in emitted[0]
    assert "region=(2, 3, 40, 50)" in emitted[0]
    assert "match_xy=(123, 456)" in emitted[0]
    assert app.clipboard().text() == emitted[0]
    panel.close()
    app.processEvents()


def test_ocr_code_generation_uses_parameters_from_the_completed_search() -> None:
    from PySide6.QtWidgets import QApplication

    from mobibot import TextMatch

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    emitted: list[str] = []
    panel.code_generated.connect(emitted.append)
    panel._ocr_search_options = ("chi_sim+eng", 72, (10, 20, 300, 400))
    panel._apply_text_results([TextMatch("立即登录", 20, 30, 80, 24, 98.0)], "")
    panel.text_results.setCurrentRow(0)

    # 搜索完成后修改界面参数，不能改变已经返回的结果所对应的搜索条件。
    panel.ocr_language_input.setText("eng")
    panel.ocr_confidence_input.setValue(10)
    panel._region_bounds = (0, 0, 5, 5)
    panel._copy_text_result()

    assert len(emitted) == 1
    assert "language='chi_sim+eng'" in emitted[0]
    assert "min_confidence=72" in emitted[0]
    assert "region=(10, 20, 300, 400)" in emitted[0]
    assert "立即登录" in emitted[0]
    compile(emitted[0], "<grab-ocr>", "exec")
    panel.close()
    app.processEvents()


def test_color_matches_are_drawn_and_selected_match_is_highlighted() -> None:
    from mobibot.vision import ColorMatch

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    view.resize(400, 300)
    from PySide6.QtGui import QImage

    image = QImage(100, 100, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)
    matches = [
        ColorMatch(12, 34, (17, 34, 51)),
        ColorMatch(56, 78, (17, 34, 51)),
    ]

    view.set_color_matches(matches, selected=(56, 78))

    assert view._color_matches == matches
    assert view._selected_color_point == (56, 78)
    view.set_color_matches([])
    assert view._color_matches == []
    assert view._selected_color_point is None
    view.close()
    app.processEvents()


def test_build_image_python_snippet_preserves_match_and_search_parameters() -> None:
    snippet = ScreenInspectorPanel.build_image_python_snippet(
        template_path="C:/Mobibot/templates/login button.png",
        threshold=0.87,
        match_bounds=(12, 34, 56, 78),
        template_sha256="b" * 64,
        template_size=32,
        region=(5, 6, 700, 800),
    )

    assert "from mobibot import AutomationSession" in snippet
    assert "hashlib.sha256(template)" in snippet
    assert "C:/Mobibot/templates/login button.png" in snippet
    assert "threshold=0.87" in snippet
    assert "region=(5, 6, 700, 800)" in snippet
    assert "match_bounds=(12, 34, 56, 78)" in snippet
    assert "phone.tap(" not in snippet
    compile(snippet, "<grab-image>", "exec")


def test_selected_image_result_generates_script_with_original_search_snapshot() -> None:
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    emitted: list[str] = []
    panel.code_generated.connect(emitted.append)
    panel._image_search_options = (
        "C:/Mobibot/templates/original.png", 0.83, (10, 20, 300, 400), "a" * 64, 42,
    )
    panel._apply_image_results(
        [SimpleNamespace(x=12, y=34, width=56, height=78, score=0.91)], ""
    )
    panel.image_results.setCurrentRow(0)
    assert panel.generate_image_script_button.isEnabled()

    # 搜索后改变模板、阈值和区域，不得污染本次命中对应的脚本参数。
    panel._template_path = "C:/Mobibot/templates/changed.png"
    panel.image_threshold_input.setValue(0.99)
    panel._region_bounds = (0, 0, 1, 1)
    panel._generate_image_script()

    assert len(emitted) == 1
    assert "original.png" in emitted[0]
    assert "threshold=0.83" in emitted[0]
    assert "region=(10, 20, 300, 400)" in emitted[0]
    assert "(12, 34, 56, 78)" in emitted[0]
    assert app.clipboard().text() == emitted[0]
    compile(emitted[0], "<selected-image>", "exec")
    panel.close()
    app.processEvents()


def test_screenshot_annotation_bounds_clear_and_reset() -> None:
    import pytest

    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    image = QImage(120, 80, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)

    view.add_annotation((10, 12, 30, 24))
    view.add_annotation((50, 40, 60, 40))
    assert view.annotations == ((10, 12, 30, 24), (50, 40, 60, 40))

    with pytest.raises(ValueError, match="标注矩形"):
        view.add_annotation((100, 70, 30, 20))
    with pytest.raises(ValueError, match="标注矩形"):
        view.add_annotation((0, 0, 0, 10))

    view.clear_annotations()
    assert view.annotations == ()
    view.add_annotation((1, 2, 3, 4))
    view.set_image(QImage())
    assert view.annotations == ()
    view.close()
    app.processEvents()


def test_annotation_mode_does_not_change_region_mode_default() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    assert view._annotation_mode is False
    view.set_annotation_mode(True)
    assert view._annotation_mode is True
    view.set_annotation_mode(False)
    assert view._annotation_mode is False
    view.close()
    app.processEvents()


def test_annotation_text_drag_does_not_emit_region_or_text_request() -> None:
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    view.resize(420, 320)
    view.show()
    image = QImage(120, 80, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)
    app.processEvents()
    regions = []
    text_requests = []
    view.region_selected.connect(lambda *args: regions.append(args))
    view.annotation_text_requested.connect(lambda *args: text_requests.append(args))
    point = view._display_rect.center().toPoint()
    end = point + QPoint(30, 20)
    view.set_annotation_mode(True)
    view.set_annotation_tool("text")
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert regions == []
    assert text_requests == []
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point)
    assert len(text_requests) == 1
    view.set_annotation_mode(False)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert len(regions) == 1
    view.close()
    app.processEvents()


def test_annotation_gesture_is_cancelled_on_tool_or_viewport_change() -> None:
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    view.resize(420, 320)
    view.show()
    image = QImage(120, 80, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)
    app.processEvents()
    view.set_annotation_mode(True)
    point = view._display_rect.center().toPoint()
    end = point + QPoint(30, 20)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=point)
    assert view._press_point is not None
    view.set_annotation_tool("arrow")
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert view.annotation_items == ()

    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=point)
    assert view._press_point is not None
    view.resize(600, 480)
    app.processEvents()
    assert view._press_point is None
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert view.annotation_items == ()

    # A fresh gesture in the new viewport still works normally.
    point = view._display_rect.center().toPoint()
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=point + QPoint(30, 20))
    assert len(view.annotation_items) == 1
    assert view.annotation_items[0].kind == "arrow"
    view.close()
    app.processEvents()


def test_screenshot_annotations_support_undo_redo_and_new_edit_clears_redo() -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    image = QImage(120, 80, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)

    first = (10, 12, 30, 24)
    second = (50, 40, 60, 40)
    third = (1, 2, 3, 4)
    view.add_annotation(first)
    view.add_annotation(second)
    assert view.can_undo_annotation is True
    assert view.can_redo_annotation is False

    assert view.undo_annotation() is True
    assert view.annotations == (first,)
    assert view.can_redo_annotation is True
    assert view.undo_annotation() is True
    assert view.annotations == ()
    assert view.can_undo_annotation is False
    assert view.redo_annotation() is True
    assert view.annotations == (first,)

    view.add_annotation(third)
    assert view.annotations == (first, third)
    assert view.can_redo_annotation is False
    assert view.redo_annotation() is False

    assert view.undo_annotation() is True
    assert view.redo_annotation() is True
    assert view.annotations == (first, third)
    view.clear_annotations()
    assert view.annotations == ()
    assert view.can_undo_annotation is False
    assert view.can_redo_annotation is False
    view.add_annotation(first)
    view.undo_annotation()
    assert view.can_redo_annotation is True
    view.set_image(image)
    assert view.annotations == ()
    assert view.can_redo_annotation is False
    view.close()
    app.processEvents()


def test_screenshot_arrow_and_text_annotations_validate_and_share_history() -> None:
    import pytest

    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    image = QImage(120, 80, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)

    view.add_arrow_annotation((10, 12), (90, 60))
    view.add_text_annotation(20, 25, "点击登录")
    assert [item.kind for item in view.annotation_items] == ["arrow", "text"]
    assert view.annotation_items[1].text == "点击登录"
    assert view.can_undo_annotation is True

    with pytest.raises(ValueError, match="箭头"):
        view.add_arrow_annotation((10, 12), (10, 12))
    with pytest.raises(ValueError, match="箭头"):
        view.add_arrow_annotation((10, 12), (120, 80))
    with pytest.raises(ValueError, match="文字标注"):
        view.add_text_annotation(20, 25, "   ")
    with pytest.raises(ValueError, match="文字标注"):
        view.add_text_annotation(120, 80, "超出边界")

    assert view.undo_annotation() is True
    assert [item.kind for item in view.annotation_items] == ["arrow"]
    assert view.redo_annotation() is True
    assert [item.kind for item in view.annotation_items] == ["arrow", "text"]
    view.clear_annotations()
    assert view.annotation_items == ()
    view.close()
    app.processEvents()


def test_annotation_project_round_trip_and_dimension_validation() -> None:
    import copy

    import pytest

    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    source = ScreenImageView()
    target = ScreenImageView()
    image = QImage(120, 80, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    source.set_image(image)
    target.set_image(image)

    source.add_annotation((1, 2, 30, 20))
    source.add_arrow_annotation((5, 6), (90, 60))
    source.add_text_annotation(20, 25, "点击登录")
    data = source.annotation_project_data()
    target.load_annotation_project_data(data)

    assert target.annotations == ((1, 2, 30, 20),)
    assert [item.kind for item in target.annotation_items] == [
        "rectangle", "arrow", "text"
    ]
    assert target.annotation_items[2].text == "点击登录"
    assert target.can_undo_annotation is True
    assert target.can_redo_annotation is False

    original = target.annotation_items
    wrong_size = copy.deepcopy(data)
    wrong_size["screenshot_width"] = 121
    with pytest.raises(ValueError, match="尺寸"):
        target.load_annotation_project_data(wrong_size)
    assert target.annotation_items == original

    invalid_kind = copy.deepcopy(data)
    invalid_kind["annotations"][0]["kind"] = []
    with pytest.raises(ValueError, match="类型或坐标"):
        target.load_annotation_project_data(invalid_kind)
    assert target.annotation_items == original

    invalid_text = copy.deepcopy(data)
    invalid_text["annotations"][2]["text"] = " " * 501
    with pytest.raises(ValueError, match="坐标或文字"):
        target.load_annotation_project_data(invalid_text)
    assert target.annotation_items == original

    target.close()
    source.close()
    app.processEvents()


def test_annotation_project_save_uses_atomic_replace(monkeypatch, tmp_path) -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    panel.image_view.set_image(image)
    target = tmp_path / "annotations.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)

    panel._save_annotation_project()

    assert target.exists()
    assert '"schema_version": 2' in target.read_text(encoding="utf-8")
    assert not (tmp_path / ".annotations.json.tmp").exists()
    assert statuses and "已保存" in statuses[-1]
    panel.close()
    app.processEvents()


def test_annotation_project_load_rejects_oversized_file_without_mutation(
    monkeypatch, tmp_path
) -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    panel.image_view.set_image(image)
    panel.image_view.add_annotation((1, 1, 5, 5))
    original = panel.image_view.annotation_items
    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b" " * (256 * 1024 + 1))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(oversized), ""))
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)

    panel._load_annotation_project()

    assert panel.image_view.annotation_items == original
    assert statuses and "超过 256 KiB" in statuses[-1]
    panel.close()
    app.processEvents()


def test_annotation_project_replace_failure_preserves_existing_file_and_cleans_temp(
    monkeypatch, tmp_path
) -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog
    from mobibot_desktop.widgets import screen_inspector

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    panel.image_view.set_image(image)
    target = tmp_path / "annotations.json"
    target.write_text("previous valid project", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    real_replace = screen_inspector.os.replace

    def fail_replace(source, destination):
        raise PermissionError("simulated destination lock")

    monkeypatch.setattr(screen_inspector.os, "replace", fail_replace)
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)

    panel._save_annotation_project()

    assert target.read_text(encoding="utf-8") == "previous valid project"
    assert list(tmp_path.glob(".annotations.json.*.tmp")) == []
    assert statuses and "保存标注项目失败" in statuses[-1]
    monkeypatch.setattr(screen_inspector.os, "replace", real_replace)
    panel.close()
    app.processEvents()


def test_annotation_creation_enforces_project_round_trip_limits() -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)

    with pytest.raises(ValueError, match="1～500"):
        view.add_text_annotation(1, 1, "字" * 501)
    view.add_text_annotation(1, 1, "字" * 500)
    for _ in range(999):
        view.add_annotation((1, 1, 2, 2))
    assert len(view.annotation_items) == 1000
    with pytest.raises(ValueError, match="最多允许 1000"):
        view.add_annotation((2, 2, 2, 2))
    assert len(view.annotation_items) == 1000
    project = view.annotation_project_data()
    restored = ScreenImageView()
    restored.set_image(image)
    restored.load_annotation_project_data(project)
    assert restored.annotation_items == view.annotation_items
    view.close()
    restored.close()
    app.processEvents()


def test_annotation_text_dialog_enforces_500_character_limit(monkeypatch) -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    panel.image_view.set_image(image)
    observed: list[int] = []

    def accept(dialog):
        editor = dialog.findChild(QLineEdit)
        assert editor is not None
        observed.append(editor.maxLength())
        dialog.setTextValue("标" * 600)
        return QInputDialog.DialogCode.Accepted

    monkeypatch.setattr(QInputDialog, "exec", accept)
    panel._request_annotation_text(1, 1)

    assert observed == [500]
    assert len(panel.image_view.annotation_items) == 1
    assert len(panel.image_view.annotation_items[0].text) == 500
    panel.close()
    app.processEvents()


def test_annotation_gesture_reports_limit_errors_without_raising() -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)
    errors: list[str] = []
    view.annotation_error.connect(errors.append)

    def reject(_bounds):
        raise ValueError("单张截图最多允许 1000 项标注")

    view.add_annotation = reject
    assert not view.add_gesture_rectangle((1, 1, 2, 2))
    assert errors == ["单张截图最多允许 1000 项标注"]
    view.close()
    app.processEvents()


def test_arrow_gesture_reports_limit_errors_without_raising() -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    view = ScreenImageView()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    view.set_image(image)
    errors: list[str] = []
    view.annotation_error.connect(errors.append)

    def reject(_start, _end):
        raise ValueError("单张截图最多允许 1000 项标注")

    view.add_arrow_annotation = reject
    assert not view.add_gesture_arrow((1, 1), (5, 5))
    assert errors == ["单张截图最多允许 1000 项标注"]
    view.close()
    app.processEvents()


@pytest.mark.parametrize("kind", ["arrow", "text"])
def test_export_screenshot_supports_non_rectangle_annotations(
    monkeypatch, tmp_path, kind: str
) -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    panel.image_view.set_image(image)
    if kind == "arrow":
        panel.image_view.add_arrow_annotation((2, 2), (20, 20))
    else:
        panel.image_view.add_text_annotation(3, 15, "标注文字")
    target = tmp_path / f"{kind}.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    statuses: list[str] = []
    panel.status_changed.connect(statuses.append)

    panel._export_annotated_screenshot()

    assert target.exists()
    exported = QImage(str(target))
    assert not exported.isNull()
    assert (exported.width(), exported.height()) == (40, 30)
    assert statuses and "已导出" in statuses[-1]
    panel.close()
    app.processEvents()


def test_undo_arrow_or_text_keeps_clear_button_state_consistent() -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    panel.image_view.set_image(image)
    panel.image_view.add_text_annotation(3, 15, "标注")
    panel._sync_annotation_controls()
    assert panel.clear_annotations_button.isEnabled()

    panel._undo_annotation()

    assert not panel.image_view.annotation_items
    assert not panel.clear_annotations_button.isEnabled()
    assert panel.redo_annotation_button.isEnabled()

    panel._redo_annotation()

    assert len(panel.image_view.annotation_items) == 1
    assert panel.clear_annotations_button.isEnabled()
    assert not panel.redo_annotation_button.isEnabled()
    panel.close()
    app.processEvents()


def test_generated_template_code_rejects_disk_replacement_before_any_phone_action(tmp_path):
    import hashlib

    template = tmp_path / "template.png"
    original = b"original"
    template.write_bytes(b"modified")
    snippet = ScreenInspectorPanel.build_image_python_snippet(
        template_path=str(template), threshold=0.9, match_bounds=(1, 2, 3, 4),
        template_sha256=hashlib.sha256(original).hexdigest(), template_size=len(original),
    )
    # No phone supplied: a changed template must fail before any device access.
    with pytest.raises(RuntimeError, match="模板图片已变化"):
        exec(snippet, {})


def test_failed_external_template_load_clears_previous_selection(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    panel._set_template(b"old", "old.png")
    missing = tmp_path / "missing.png"
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(missing), ""))
    panel._load_template()
    assert panel._template_payload is None
    assert panel._template_path == ""
    assert not panel.find_image_button.isEnabled()
    panel.close()
    app.processEvents()


def test_annotation_dialog_rejects_replaced_frame_without_writing(monkeypatch, tmp_path):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    replacement = QImage(20, 20, QImage.Format.Format_RGB32)
    replacement.fill(0xFF654321)
    statuses = []
    panel.status_changed.connect(statuses.append)
    panel.image_view.set_image(image)
    panel.image_view.add_annotation((1, 1, 5, 5))
    target = tmp_path / "annotation.png"

    def save(*args):
        panel.image_view.set_image(replacement)
        return str(target), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", save)
    panel._export_annotated_screenshot()
    assert not target.exists()
    assert "已变化" in statuses[-1]

    panel.image_view.set_image(image)
    panel.image_view.add_annotation((1, 1, 5, 5))
    target = tmp_path / "annotation.json"
    panel._save_annotation_project()
    assert not target.exists()

    def accept(dialog):
        panel.image_view.set_image(replacement)
        dialog.setTextValue("旧截图标注")
        return QInputDialog.DialogCode.Accepted

    panel.image_view.set_image(image)
    monkeypatch.setattr(QInputDialog, "exec", accept)
    panel._request_annotation_text(1, 1)
    assert not panel.image_view.annotation_items
    assert "已变化" in statuses[-1]
    panel.close()
    app.processEvents()


def test_new_screenshot_clears_old_pixel_copy_selection():
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    payload = bytes(buffer.data())
    panel._apply_capture(payload, "")
    panel._select_pixel(1, 1, QColor(1, 2, 3))
    assert panel.copy_button.isEnabled()
    panel._apply_capture(payload, "")
    assert panel._last_selection == ""
    assert not panel.copy_button.isEnabled()
    assert panel.coordinate_value.text() == "—"
    panel.close()
    app.processEvents()


def test_annotation_identity_rejects_same_size_different_pixels_and_legacy() -> None:
    import copy

    import pytest

    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    source, target = ScreenImageView(), ScreenImageView()
    image = QImage(21, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    source.set_image(image)
    source.add_annotation((1, 1, 5, 5))
    data = source.annotation_project_data()
    assert data["schema_version"] == 2
    assert len(data["screenshot_sha256"]) == 64
    target.set_image(image.convertToFormat(QImage.Format.Format_RGBA8888))
    target.load_annotation_project_data(data)
    assert target.annotation_items == source.annotation_items
    different = image.copy()
    different.setPixel(20, 19, 0xFF123457)
    target.set_image(different)
    target.add_annotation((2, 2, 4, 4))
    original = target.annotation_items
    with pytest.raises(ValueError, match="像素"):
        target.load_annotation_project_data(data)
    assert target.annotation_items == original
    legacy = copy.deepcopy(data)
    legacy["schema_version"] = 1
    legacy.pop("screenshot_sha256")
    with pytest.raises(ValueError, match="明确确认"):
        target.load_annotation_project_data(legacy)
    assert target.annotation_items == original
    target.load_annotation_project_data(legacy, allow_legacy=True)
    assert target.annotation_items == source.annotation_items
    assert target.annotation_project_data()["screenshot_sha256"] != data["screenshot_sha256"]
    source.close()
    target.close()
    app.processEvents()


def test_legacy_annotation_confirmation_rechecks_screenshot(monkeypatch, tmp_path) -> None:
    import json

    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    replacement = image.copy()
    replacement.setPixel(0, 0, 0xFF654321)
    panel.image_view.set_image(image)
    panel.image_view.add_annotation((1, 1, 5, 5))
    data = panel.image_view.annotation_project_data()
    data["schema_version"] = 1
    data.pop("screenshot_sha256")
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    panel.image_view.clear_annotations()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    panel._load_annotation_project()
    assert not panel.image_view.annotation_items

    def replace_during_confirmation(*args):
        panel.image_view.set_image(replacement)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", replace_during_confirmation)
    panel._load_annotation_project()
    assert not panel.image_view.annotation_items
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    panel._load_annotation_project()
    assert panel.image_view.annotations == ((1, 1, 5, 5),)
    panel.close()
    app.processEvents()


def test_annotation_save_rejects_unreadable_size_before_replacing_file(
    monkeypatch, tmp_path
) -> None:
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(20, 20, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    panel.image_view.set_image(image)
    for _ in range(200):
        panel.image_view.add_text_annotation(1, 1, "字" * 500)
    path = tmp_path / "existing.json"
    path.write_bytes(b"previous")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    statuses = []
    panel.status_changed.connect(statuses.append)
    panel._save_annotation_project()
    assert path.read_bytes() == b"previous"
    assert "超过 256 KiB" in statuses[-1]
    panel.close()
    app.processEvents()


@pytest.mark.parametrize("changed", ["image", "region", "template"])
def test_save_selected_crop_rejects_stale_dialog_scope(tmp_path, monkeypatch, changed):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    first = QImage(12, 12, QImage.Format.Format_RGB32)
    first.fill(0xFF0000)
    panel.image_view.set_image(first)
    panel._region_bounds = (1, 1, 4, 5)
    panel._set_template(b"previous", "previous.png")
    target = tmp_path / "crop.png"

    def save(*args):
        if changed == "image":
            replacement = QImage(12, 12, QImage.Format.Format_RGB32)
            replacement.fill(0x00FF00)
            panel.image_view.set_image(replacement)
        elif changed == "region":
            panel._region_bounds = (2, 2, 4, 5)
        else:
            panel._set_template(b"newer", "newer.png")
        return str(target), ""

    try:
        monkeypatch.setattr(QFileDialog, "getSaveFileName", save)
        panel._save_region_as_template()
        assert not target.exists()
        assert panel._template_payload == (b"newer" if changed == "template" else b"previous")
    finally:
        panel.close()
        app.processEvents()


@pytest.mark.parametrize("suffix", [".png", ".jpg"])
def test_save_selected_crop_uses_exact_committed_payload(tmp_path, monkeypatch, suffix):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    image = QImage(12, 12, QImage.Format.Format_RGB32)
    image.fill(0xFF0000)
    panel.image_view.set_image(image)
    panel._region_bounds = (1, 2, 4, 5)
    target = tmp_path / ("crop" + suffix)
    try:
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
        panel._save_region_as_template()
        assert panel._template_payload == target.read_bytes()
        restored = QImage.fromData(panel._template_payload)
        assert (restored.width(), restored.height()) == (4, 5)
        assert panel._template_path == str(target)
    finally:
        panel.close()
        app.processEvents()


def test_same_serial_transport_replacement_clears_image_and_derived_coordinates():
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from mobibot import DeviceInfo, DeviceState, ScreenSize

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    first = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(12, 12),
        transport_id="1",
    )
    replacement = DeviceInfo(
        serial="same", state=DeviceState.DEVICE, screen_size=ScreenSize(12, 12),
        transport_id="2",
    )
    image = QImage(12, 12, QImage.Format.Format_RGB32)
    image.fill(0xFF123456)
    buffer = QBuffer()
    assert buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    try:
        panel.set_device(first)
        panel._apply_capture(bytes(buffer.data()), "")
        panel._region_bounds = (1, 2, 4, 5)
        panel._selected_pixel = (1, 2)
        assert not panel.image_view.image.isNull()
        panel.set_device(replacement)
        assert panel.image_view.image.isNull()
        assert panel._png_payload is None
        assert panel._region_bounds is None and panel._selected_pixel is None
        assert not panel.find_color_button.isEnabled()
        assert not panel.copy_region_button.isEnabled()
    finally:
        panel.close()
        app.processEvents()


def test_screenshot_worker_uses_selected_transport_and_discard_on_cancel(monkeypatch):
    from unittest.mock import Mock
    from PySide6.QtWidgets import QApplication
    from mobibot import DeviceInfo, DeviceState
    from mobibot_desktop.widgets import screen_inspector as module

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    approved = DeviceInfo("same", DeviceState.DEVICE, transport_id="7")
    adb = Mock()
    bound = Mock()
    adb.bound_to.return_value = bound
    phone = Mock()
    phone.screenshot.return_value = b"fixture"
    phone_factory = Mock(return_value=phone)
    monkeypatch.setattr(module, "AdbClient", Mock(return_value=adb))
    monkeypatch.setattr(module, "Phone", phone_factory)
    reports = []
    try:
        thread = module._ScreenshotThread("same", panel, approved_device=approved)
        thread.completed.connect(lambda *args: reports.append(args))
        thread.run()
        adb.bound_to.assert_called_once_with(approved)
        phone_factory.assert_called_once_with(bound, "same")
        assert reports == [(b"fixture", "")]
        second = module._ScreenshotThread("same", panel, approved_device=approved)
        second.completed.connect(lambda *args: reports.append(args))
        second.cancel_pending()
        second.run()
        phone.screenshot.assert_called_once()
        assert reports == [(b"fixture", "")]
    finally:
        panel.close()
        app.processEvents()


def test_external_template_dialog_does_not_replace_newer_selection(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    panel._set_template(b"original", "old.png")
    chosen = tmp_path / "chosen.png"
    chosen.write_bytes(b"selected")

    def select(*args):
        panel._set_template(b"replacement", "new.png")
        return str(chosen), ""

    try:
        monkeypatch.setattr(QFileDialog, "getOpenFileName", select)
        panel._load_template()
        assert panel._template_payload == b"replacement"
        assert panel._template_path == "new.png"
    finally:
        panel.close()
        app.processEvents()


def test_generated_template_code_refuses_fifo_without_waiting_for_writer(tmp_path):
    import hashlib
    import os
    import subprocess
    import sys

    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFO unsupported")
    template = tmp_path / "template.png"
    os.mkfifo(template)
    snippet = ScreenInspectorPanel.build_image_python_snippet(
        template_path=str(template), threshold=0.9, match_bounds=(1, 2, 3, 4),
        template_sha256=hashlib.sha256(b"selected").hexdigest(), template_size=8,
    )
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", snippet], capture_output=True, timeout=5,
    )
    assert result.returncode != 0
    assert "模板图片已变化" in result.stderr.decode("utf-8")


def test_invalid_capture_does_not_publish_or_replace_previous_frame():
    from io import BytesIO
    from PIL import Image
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    buffer = BytesIO()
    Image.new("RGB", (3, 2), "red").save(buffer, format="PNG")
    good = buffer.getvalue()
    statuses = []
    panel.status_changed.connect(statuses.append)
    try:
        panel._apply_capture(good, "")
        revision = panel._screenshot_revision
        panel._apply_capture(good + b"trailing bytes", "")
        assert panel._png_payload == good
        assert panel._screenshot_revision == revision
        assert "截图失败" in statuses[-1]
        assert panel.image_view.image.width() == 3
    finally:
        panel.close()
        app.processEvents()


def test_external_template_rejects_decodable_wrong_format(tmp_path, monkeypatch):
    from PIL import Image
    from PySide6.QtWidgets import QApplication, QFileDialog

    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    bad = tmp_path / "wrong.png"
    Image.new("RGB", (3, 2)).save(bad, format="JPEG")
    panel._set_template(b"old", "old.png")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(bad), ""))
    try:
        panel._load_template()
        assert panel._template_payload is None
        assert not panel.import_template_button.isEnabled()
    finally:
        panel.close()
        app.processEvents()


def test_queued_old_capture_callbacks_cannot_publish_or_release_new_capture(monkeypatch):
    from mobibot import DeviceInfo, DeviceState
    from mobibot_desktop.widgets import screen_inspector
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication

    class FakeCapture(QObject):
        completed = Signal(bytes, str)
        finished = Signal()

        def __init__(self, serial, parent, **kwargs):
            super().__init__(parent)

        def start(self):
            pass

        def cancel_pending(self):
            pass

        def isRunning(self):
            return False

    monkeypatch.setattr(screen_inspector, "_ScreenshotThread", FakeCapture)
    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    panel.set_device(DeviceInfo("fixture", DeviceState.DEVICE, transport_id="7"))
    statuses = []
    panel.status_changed.connect(statuses.append)
    panel.capture()
    old = panel._thread
    old.finished.emit()
    panel.capture()
    new = panel._thread
    try:
        assert new is not old
        statuses.clear()
        old.completed.emit(b"late", "stale capture")
        old.finished.emit()
        assert panel._thread is new
        assert not statuses
        assert not panel.capture_button.isEnabled()
        new.completed.emit(b"", "actual capture failure")
        assert "actual capture failure" in statuses[-1]
    finally:
        new.finished.emit()
        panel.close()
        app.processEvents()


def test_queued_old_search_callbacks_cannot_publish_or_release_new_search(monkeypatch):
    from mobibot_desktop.widgets import screen_inspector
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication

    class FakeSearch(QObject):
        completed = Signal(object, str)
        finished = Signal()

        def __init__(self, *args):
            super().__init__(args[-1])

        def start(self):
            pass

        def isRunning(self):
            return False

    monkeypatch.setattr(screen_inspector, "_ColorSearchThread", FakeSearch)
    app = QApplication.instance() or QApplication([])
    panel = ScreenInspectorPanel()
    panel._png_payload = b"test-frame"
    panel.target_color_input.setText("#ffffff")
    statuses = []
    panel.status_changed.connect(statuses.append)
    panel._start_color_search()
    old = panel._color_thread
    old.finished.emit()
    panel._start_color_search()
    new = panel._color_thread
    try:
        assert new is not old
        statuses.clear()
        old.completed.emit([], "stale search")
        old.finished.emit()
        assert panel._color_thread is new
        assert not statuses
        assert not panel.find_color_button.isEnabled()
        new.completed.emit([], "actual search failure")
        assert "actual search failure" in statuses[-1]
    finally:
        new.finished.emit()
        panel.close()
        app.processEvents()
