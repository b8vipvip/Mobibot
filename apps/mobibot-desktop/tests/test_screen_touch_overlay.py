"""投屏触控覆盖层坐标映射、黑边与手势测试。"""

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from mobibot import ScreenSize
from mobibot_desktop.widgets.screen_touch_overlay import ScreenTouchOverlay


def _create_overlay(parent: QWidget):
    taps: list[tuple[int, int]] = []
    long_presses: list[tuple[int, int]] = []
    swipes: list[tuple[int, int, int, int]] = []
    rejected: list[str] = []
    overlay = ScreenTouchOverlay(
        parent,
        lambda x, y: taps.append((x, y)),
        lambda x, y: long_presses.append((x, y)),
        lambda *values: swipes.append(values),
        rejected.append,
    )
    overlay.setGeometry(parent.rect())
    overlay.set_device_size(ScreenSize(width=1080, height=2400))
    # 单元测试中的正常交互场景模拟原生 scrcpy 宿主已确认视口就绪。
    overlay.set_viewport_ready(True)
    return overlay, taps, long_presses, swipes, rejected


def test_overlay_maps_viewport_center_to_device_center() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, _, _, _, _ = _create_overlay(parent)
    assert overlay._map(QPoint(200, 400)) == (540, 1200)
    parent.close()
    app.quit()


def test_overlay_rejects_letterbox_black_bars() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, _, _, _, _ = _create_overlay(parent)
    try:
        overlay._map(QPoint(10, 400))
    except ValueError as exc:
        assert "手机画面之外" in str(exc)
    else:
        raise AssertionError("黑边位置必须拒绝映射")
    parent.close()
    app.quit()


def test_overlay_click_and_drag_dispatch_device_coordinates() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, swipes, _ = _create_overlay(parent)
    parent.show()
    overlay.show()
    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    assert taps == [(540, 1200)]
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(100, 200))
    QTest.mouseMove(overlay, QPoint(140, 240), 30)
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(140, 240))
    assert swipes == [(240, 600, 360, 720)]
    assert not long_presses
    parent.close()
    app.quit()


def test_overlay_recognizes_long_press_without_extra_tap() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, _, _ = _create_overlay(parent)
    parent.show()
    overlay.show()
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    QTest.qWait(ScreenTouchOverlay.LONG_PRESS_MS + 80)
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    assert long_presses == [(540, 1200)]
    assert not taps
    parent.close()
    app.quit()


def test_repeated_device_size_does_not_cancel_active_gesture() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, _, _, _ = _create_overlay(parent)
    parent.show()
    overlay.show()
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    overlay.set_device_size(ScreenSize(width=1080, height=2400))
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    assert taps == [(540, 1200)]
    parent.close()
    app.quit()


def test_viewport_resize_cancels_in_flight_gesture_and_updates_mapping() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, _, swipes, _ = _create_overlay(parent)
    parent.show()
    overlay.show()
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    parent.resize(800, 400)
    app.processEvents()
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    assert not taps
    assert not swipes
    assert not overlay.isEnabled()
    try:
        overlay._map(QPoint(400, 200))
    except ValueError as exc:
        assert "尚未同步" in str(exc)
    else:
        raise AssertionError("视口重排完成确认前不能计算触控坐标")
    # 模拟 Win32WindowHost 在原生 SetWindowPos 成功后确认视口就绪。
    overlay.set_viewport_ready(True)
    assert overlay._map(QPoint(400, 200)) == (540, 1200)
    parent.close()
    app.quit()


def test_drag_that_returns_to_start_is_not_misclassified_as_tap() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, _, swipes, _ = _create_overlay(parent)
    parent.show()
    overlay.show()
    start = QPoint(200, 400)
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(overlay, QPoint(240, 440), 20)
    QTest.mouseMove(overlay, start, 20)
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=start)
    assert not taps
    assert swipes == [(540, 1200, 540, 1200)]
    parent.close()
    app.quit()


def test_orientation_change_cancels_active_gesture_and_updates_mapping() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, _, swipes, _ = _create_overlay(parent)
    parent.show()
    overlay.show()

    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    overlay.set_device_size(ScreenSize(width=2400, height=1080))
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))

    assert not taps
    assert not swipes
    assert overlay._map(QPoint(200, 400)) == (1200, 540)
    try:
        overlay._map(QPoint(200, 100))
    except ValueError as exc:
        assert "垂直黑边" in str(exc)
    else:
        raise AssertionError("横屏画面上下黑边必须拒绝触控")

    parent.close()
    app.quit()


def test_clearing_device_size_disables_overlay_and_cancels_gesture() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, _, swipes, _ = _create_overlay(parent)
    parent.show()
    overlay.show()

    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    overlay.set_device_size(None)
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))

    assert not overlay.isEnabled()
    assert not taps
    assert not swipes
    try:
        overlay._map(QPoint(200, 400))
    except ValueError as exc:
        assert "尚未获取" in str(exc)
    else:
        raise AssertionError("设备尺寸清空后不能继续坐标映射")

    parent.close()
    app.quit()


def test_hiding_overlay_cancels_long_press_and_ignores_old_release() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, swipes, rejected = _create_overlay(parent)
    parent.show()
    overlay.show()
    center = QPoint(200, 400)

    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
    assert overlay._long_press_timer.isActive()
    overlay.hide()

    assert not overlay._long_press_timer.isActive()
    # 即使退出前已排队的计时回调随后执行，也不能发出长按。
    overlay._trigger_long_press()
    overlay.show()
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=center)
    assert not (taps or long_presses or swipes or rejected)

    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=center)
    assert taps == [(540, 1200)]
    parent.close()
    app.quit()


def test_script_run_discards_gestures_that_cross_its_boundary() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, swipes, rejected = _create_overlay(parent)
    parent.show()
    overlay.show()
    center = QPoint(200, 400)
    try:
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert overlay._long_press_timer.isActive()
        overlay.set_script_run_pending(True)
        assert not overlay._long_press_timer.isActive()
        overlay._trigger_long_press()
        overlay.set_script_run_pending(False)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=center)

        overlay.set_script_run_pending(True)
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert not overlay._long_press_timer.isActive()
        overlay.set_script_run_pending(False)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert not (taps or long_presses or swipes or rejected)

        QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert taps == [(540, 1200)]
    finally:
        parent.close()
        app.processEvents()


def test_screen_change_cancels_gesture_and_resynchronizes_overlay_geometry() -> None:
    from PySide6.QtCore import QEvent

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, swipes, rejected = _create_overlay(parent)
    parent.show()
    overlay.show()
    try:
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
        assert overlay._long_press_timer.isActive()

        # 模拟窗口跨显示器或 DPI 环境变化；即使逻辑尺寸未变化，也必须取消旧手势。
        QEventType = QEvent.Type.ScreenChangeInternal
        app.sendEvent(parent.window(), QEvent(QEventType))

        assert not overlay._long_press_timer.isActive()
        assert overlay.geometry() == parent.rect()
        assert rejected == ["投屏画面正在重新布局，触控已暂时暂停。",
                            "显示器或缩放比例发生变化，正在同步投屏视口。"]
        assert not overlay.isEnabled()

        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
        assert not (taps or long_presses or swipes)
        try:
            overlay._map(QPoint(200, 400))
        except ValueError as exc:
            assert "尚未同步" in str(exc)
        else:
            raise AssertionError("DPI 同步完成前不能计算触控坐标")
        overlay.set_viewport_ready(True)
        QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
        assert taps == [(540, 1200)]
    finally:
        parent.close()
        app.processEvents()


def test_viewport_readiness_gate_cancels_gesture_and_blocks_new_input() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, swipes, _ = _create_overlay(parent)
    parent.show()
    overlay.show()
    center = QPoint(200, 400)

    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
    assert overlay._long_press_timer.isActive()
    overlay.set_viewport_ready(False)

    assert not overlay.isEnabled()
    assert not overlay._long_press_timer.isActive()
    QTest.qWait(ScreenTouchOverlay.LONG_PRESS_MS + 30)
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=center)
    assert not (taps or long_presses or swipes)

    overlay.set_viewport_ready(True)
    QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=center)
    assert taps == [(540, 1200)]
    parent.close()
    app.quit()


def test_mouse_press_requests_native_keyboard_focus() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, _, _, _, _ = _create_overlay(parent)
    requested: list[bool] = []
    overlay.focus_requested.connect(lambda: requested.append(True))
    parent.show()
    overlay.show()

    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))

    assert requested == [True]
    assert overlay.focusPolicy() == Qt.FocusPolicy.NoFocus
    parent.close()
    app.quit()


def test_script_busy_overlay_does_not_request_keyboard_focus() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, _, _, _, _ = _create_overlay(parent)
    requested: list[bool] = []
    overlay.focus_requested.connect(lambda: requested.append(True))
    overlay.set_script_run_pending(True)
    parent.show()
    overlay.show()

    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(200, 400))

    assert requested == []
    parent.close()
    app.quit()


def test_native_grab_loss_cancels_pending_long_press_and_stale_release() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, swipes, _ = _create_overlay(parent)
    parent.show()
    overlay.show()
    center = QPoint(200, 400)
    try:
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert overlay._long_press_timer.isActive()
        app.sendEvent(overlay, QEvent(QEvent.Type.UngrabMouse))
        assert not overlay._long_press_timer.isActive()
        QTest.qWait(ScreenTouchOverlay.LONG_PRESS_MS + 20)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert not (taps or long_presses or swipes)
        QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert taps == [(540, 1200)]
    finally:
        parent.close()
        app.processEvents()


def test_focus_transfer_cannot_rearm_gesture_after_owner_change() -> None:
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, swipes, rejected = _create_overlay(parent)
    parent.show()
    overlay.show()
    center = QPoint(200, 400)
    requested = []
    def focus_and_change_owner():
        requested.append(True)
        overlay.set_device_size(ScreenSize(2400, 1080))
    overlay.focus_requested.connect(focus_and_change_owner)
    try:
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=QPoint(10, 400))
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(10, 400))
        assert rejected and requested == []
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert requested == [True]
        assert not overlay._long_press_timer.isActive()
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert not (taps or long_presses or swipes)
    finally:
        parent.close()
        app.processEvents()


def test_parent_disable_cancels_long_press_and_old_release():
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(400, 800)
    overlay, taps, long_presses, swipes, _ = _create_overlay(parent)
    parent.show()
    overlay.show()
    center = QPoint(200, 400)
    try:
        QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert overlay._long_press_timer.isActive()
        parent.setEnabled(False)
        app.processEvents()
        assert not overlay.isEnabled()
        assert not overlay._long_press_timer.isActive()
        overlay._trigger_long_press()
        parent.setEnabled(True)
        QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert not (taps or long_presses or swipes)
        QTest.mouseClick(overlay, Qt.MouseButton.LeftButton, pos=center)
        assert taps == [(540, 1200)]
    finally:
        parent.close()
        app.processEvents()
