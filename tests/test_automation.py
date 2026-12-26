"""视觉自动化动作的坐标安全校验测试。"""

import hashlib
from io import BytesIO

import pytest
from mobibot.automation import AutomationSession
from mobibot.models import ScreenSize
from mobibot.ocr import TextMatch
from mobibot.vision import ColorMatch, ImageMatch
from PIL import Image, ImageDraw


class FakePhone:
    def __init__(self, payload: bytes, size: ScreenSize | None = None) -> None:
        self.payload = payload
        self.size = size or ScreenSize(40, 30)
        self.taps: list[tuple[int, int]] = []

    def screenshot(self) -> bytes:
        return self.payload

    def screen_size(self) -> ScreenSize:
        return self.size

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))


def _png(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _sample() -> tuple[bytes, bytes]:
    source = Image.new("RGB", (40, 30), (20, 20, 20))
    template = Image.new("RGB", (6, 6), (0, 0, 0))
    draw = ImageDraw.Draw(template)
    draw.rectangle((0, 0, 2, 5), fill=(255, 0, 0))
    draw.rectangle((3, 0, 5, 2), fill=(0, 255, 0))
    source.paste(template, (12, 9))
    source.putpixel((3, 4), (0, 0, 255))
    return _png(source), _png(template)


def test_tap_image_clicks_match_center_after_size_validation() -> None:
    screenshot, template = _sample()
    phone = FakePhone(screenshot)
    match = AutomationSession(phone).tap_image(template, threshold=0.99)
    assert match is not None
    assert phone.taps == [(15, 12)]


def test_tap_color_clicks_first_matching_pixel() -> None:
    screenshot, _ = _sample()
    phone = FakePhone(screenshot)
    match = AutomationSession(phone).tap_color((0, 0, 255))
    assert match is not None
    assert phone.taps == [(3, 4)]


def test_visual_tap_is_blocked_when_screenshot_and_screen_size_differ() -> None:
    screenshot, template = _sample()
    phone = FakePhone(screenshot, ScreenSize(1080, 1920))
    with pytest.raises(ValueError, match="尺寸与设备逻辑屏幕尺寸不一致"):
        AutomationSession(phone).tap_image(template, threshold=0.99)
    assert phone.taps == []


def test_visual_tap_does_nothing_when_target_is_not_found() -> None:
    screenshot, _ = _sample()
    phone = FakePhone(screenshot)
    assert AutomationSession(phone).tap_color((1, 2, 3)) is None
    assert phone.taps == []


@pytest.mark.parametrize(
    "timeout, interval",
    [(0, 0.1), (1, 0), (-1, 0.1), (1, float("inf"))],
)
def test_wait_methods_reject_invalid_polling_options(timeout, interval) -> None:
    screenshot, template = _sample()
    session = AutomationSession(FakePhone(screenshot))
    with pytest.raises((TypeError, ValueError)):
        session.wait_for_image(template, timeout=timeout, interval=interval)


class NativeVisionPhone(FakePhone):
    def __init__(self, payload: bytes, *, stale: bool = False) -> None:
        super().__init__(payload)
        fingerprint = hashlib.sha256(payload).hexdigest()
        self.backend = type(
            "NativeBackend",
            (),
            {
                "find_image": lambda _self, template, **kwargs: [
                    ImageMatch(12, 9, 6, 6, 0.99, fingerprint)
                ],
                "find_color": lambda _self, rgb, **kwargs: [
                    ColorMatch(3, 4, rgb, fingerprint)
                ],
            },
        )()
        if stale:
            self.payload = payload + b"changed"


def test_automation_uses_android_native_image_match_and_checks_frame_fingerprint():
    screenshot, template = _sample()
    phone = NativeVisionPhone(screenshot)
    match = AutomationSession(phone).tap_image(template)
    assert match == ImageMatch(
        12, 9, 6, 6, 0.99, hashlib.sha256(screenshot).hexdigest()
    )
    assert phone.taps == [(15, 12)]


def test_automation_blocks_native_image_tap_when_frame_changed():
    screenshot, template = _sample()
    phone = NativeVisionPhone(screenshot, stale=True)
    with pytest.raises(RuntimeError, match="屏幕内容已变化"):
        AutomationSession(phone).tap_image(template)
    assert phone.taps == []


def test_automation_blocks_native_color_tap_when_frame_changed():
    screenshot, _ = _sample()
    phone = NativeVisionPhone(screenshot, stale=True)
    with pytest.raises(RuntimeError, match="屏幕内容已变化"):
        AutomationSession(phone).tap_color((0, 0, 255))
    assert phone.taps == []


class NativeOcrPhone(FakePhone):
    def __init__(self, payload: bytes, *, stale: bool = False, matches=None):
        super().__init__(payload)
        fingerprint = hashlib.sha256(payload).hexdigest()
        self.backend = type(
            "NativeOcrBackend",
            (),
            {
                "recognize_text": lambda _self, **kwargs: matches or [
                    TextMatch("登录", 10, 8, 12, 6, None, fingerprint)
                ],
            },
        )()
        if stale:
            self.payload = payload + b"changed"


def test_android_automation_taps_unique_ocr_text_with_frame_fingerprint():
    screenshot, _ = _sample()
    phone = NativeOcrPhone(screenshot)
    match = AutomationSession(phone).tap_text("登录")
    assert match == TextMatch(
        "登录", 10, 8, 12, 6, None, hashlib.sha256(screenshot).hexdigest()
    )
    assert phone.taps == [(16, 11)]


def test_android_automation_blocks_ocr_tap_when_frame_changed():
    screenshot, _ = _sample()
    phone = NativeOcrPhone(screenshot, stale=True)
    with pytest.raises(RuntimeError, match="OCR 识别后屏幕内容已变化"):
        AutomationSession(phone).tap_text("登录")
    assert phone.taps == []


def test_android_automation_rejects_ambiguous_ocr_text():
    screenshot, _ = _sample()
    fingerprint = hashlib.sha256(screenshot).hexdigest()
    phone = NativeOcrPhone(
        screenshot,
        matches=[
            TextMatch("登录", 2, 2, 8, 6, None, fingerprint),
            TextMatch("登录", 20, 2, 8, 6, None, fingerprint),
        ],
    )
    with pytest.raises(RuntimeError, match="存在多个匹配项"):
        AutomationSession(phone).tap_text("登录")
    assert phone.taps == []


def test_android_automation_waits_for_native_ocr_text():
    screenshot, _ = _sample()
    phone = NativeOcrPhone(screenshot)
    match = AutomationSession(phone).wait_for_text("登录", timeout=0.1)
    assert match is not None
    assert match.text == "登录"


def test_automation_supports_euclidean_color_mode() -> None:
    image = Image.new("RGB", (40, 30), (20, 20, 20))
    image.putpixel((7, 8), (5, 5, 250))
    phone = FakePhone(_png(image))
    session = AutomationSession(phone)

    assert session.find_color((0, 0, 255), tolerance=8, mode="channel")
    assert session.find_color((0, 0, 255), tolerance=8, mode="euclidean") == []


def test_automation_supports_multiscale_image_matching_and_tap() -> None:
    _, template = _sample()
    template_image = Image.open(BytesIO(template))
    scaled = template_image.resize((12, 12), Image.Resampling.NEAREST)
    screenshot = Image.new("RGB", (60, 50), (20, 20, 20))
    screenshot.paste(scaled, (23, 17))
    phone = FakePhone(_png(screenshot), ScreenSize(60, 50))

    match = AutomationSession(phone).tap_image(
        template, threshold=0.90, scales=(1.0, 2.0)
    )

    assert match is not None
    assert (match.x, match.y, match.width, match.height) == (23, 17, 12, 12)
    assert phone.taps == [(29, 23)]


def test_automation_forwards_vision_options_to_native_backend() -> None:
    screenshot, template = _sample()
    phone = NativeVisionPhone(screenshot)
    observed = {}

    def find_image(_template, **kwargs):
        observed["image"] = kwargs
        return [ImageMatch(12, 9, 6, 6, 0.99, hashlib.sha256(screenshot).hexdigest())]

    def find_color(_rgb, **kwargs):
        observed["color"] = kwargs
        return [ColorMatch(3, 4, (0, 0, 255), hashlib.sha256(screenshot).hexdigest())]

    phone.backend.find_image = find_image
    phone.backend.find_color = find_color
    session = AutomationSession(phone)

    session.find_image(template, scales=(0.8, 1.0, 1.2))
    session.find_color((0, 0, 255), tolerance=12, mode="euclidean")

    assert observed["image"]["scales"] == (0.8, 1.0, 1.2)
    assert observed["color"]["mode"] == "euclidean"


@pytest.mark.parametrize("method", ["tap_image", "tap_color"])
def test_visual_match_cancelled_during_screen_size_check_never_taps(method):
    import threading

    from mobibot.errors import ScriptCancelledError

    screenshot, template = _sample()
    cancelled = threading.Event()

    class SlowSizePhone(FakePhone):
        def screen_size(self):
            cancelled.set()
            return super().screen_size()

    phone = SlowSizePhone(screenshot)
    session = AutomationSession(phone)
    with pytest.raises(ScriptCancelledError):
        if method == "tap_image":
            session.tap_image(template, threshold=0.99, should_cancel=cancelled.is_set)
        else:
            session.tap_color((0, 0, 255), should_cancel=cancelled.is_set)
    assert phone.taps == []


def test_ocr_cancelled_during_detection_never_taps():
    import threading

    from mobibot.errors import ScriptCancelledError

    screenshot, _ = _sample()
    cancelled = threading.Event()
    phone = NativeOcrPhone(screenshot)
    session = AutomationSession(phone)
    original = session.find_text

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        cancelled.set()
        return result

    session.find_text = delayed
    with pytest.raises(ScriptCancelledError):
        session.tap_text("登录", should_cancel=cancelled.is_set)
    assert phone.taps == []


@pytest.mark.parametrize("method", ["tap_image", "tap_color"])
def test_pc_visual_tap_revalidates_same_size_frame_before_dispatch(method):
    screenshot, template = _sample()
    changed = _png(Image.new("RGB", (40, 30), (1, 2, 3)))

    class ChangingPhone(FakePhone):
        reads = 0

        def screenshot(self):
            self.reads += 1
            return screenshot if self.reads == 1 else changed

    phone = ChangingPhone(screenshot)
    session = AutomationSession(phone)
    with pytest.raises(RuntimeError, match="屏幕内容已变化"):
        if method == "tap_image":
            session.tap_image(template, threshold=0.99)
        else:
            session.tap_color((0, 0, 255))
    assert phone.taps == []


def test_selected_image_and_color_never_fall_back_to_other_matching_positions():
    screenshot, template = _sample()
    phone = NativeVisionPhone(screenshot)
    session = AutomationSession(phone)
    assert session.tap_image(template, match_bounds=(1, 2, 6, 6)) is None
    assert session.tap_color((0, 0, 255), match_xy=(1, 2)) is None
    assert phone.taps == []
    assert session.tap_image(template, match_bounds=(12, 9, 6, 6)) is not None
    assert session.tap_color((0, 0, 255), match_xy=(3, 4)) is not None
    assert phone.taps == [(15, 12), (3, 4)]


def test_ocr_tap_preserves_requested_confidence_and_rejects_duplicate_text():
    screenshot, _ = _sample()
    phone = NativeOcrPhone(screenshot)
    seen = []
    fingerprint = hashlib.sha256(screenshot).hexdigest()

    def recognize(**kwargs):
        seen.append(kwargs["min_confidence"])
        return [
            TextMatch("登录", 10, 8, 12, 6, 99.0, fingerprint),
            TextMatch("登录", 20, 8, 12, 6, 99.0, fingerprint),
        ]

    phone.backend.recognize_text = recognize
    with pytest.raises(RuntimeError, match="多个匹配"):
        AutomationSession(phone).tap_text("登录", min_confidence=55)
    assert seen == [55]
    assert phone.taps == []


def test_visual_tap_blocks_second_display_measurement_after_match():
    from mobibot.device import Phone
    from mobibot.errors import ScreenCaptureError

    screenshot, _ = _sample()

    class Backend:
        serial = "test-device"

        def __init__(self):
            self.sizes = iter([ScreenSize(40, 30), ScreenSize(30, 40)])
            self.taps = []

        def ensure_ready(self):
            pass

        def screenshot(self):
            return screenshot

        def screen_size(self):
            return next(self.sizes)

        def tap(self, x, y):
            self.taps.append((x, y))

    backend = Backend()
    phone = Phone.from_backend(backend)
    with pytest.raises(ScreenCaptureError, match="屏幕尺寸已改变"):
        AutomationSession(phone).tap_color((0, 0, 255))
    assert backend.taps == []


def test_visual_tap_bound_to_same_frame_dimensions_still_sends_valid_coordinate():
    from mobibot.device import Phone

    screenshot, _ = _sample()

    class Backend:
        serial = "test-device"

        def __init__(self):
            self.taps = []

        def ensure_ready(self):
            pass

        def screenshot(self):
            return screenshot

        def screen_size(self):
            return ScreenSize(40, 30)

        def tap(self, x, y):
            self.taps.append((x, y))

    backend = Backend()
    match = AutomationSession(Phone.from_backend(backend)).tap_color((0, 0, 255))
    assert match is not None
    assert backend.taps == [(3, 4)]


def test_native_visual_fingerprint_cannot_authorize_truncated_png():
    screenshot, template = _sample()
    truncated = screenshot[:-12]
    phone = NativeVisionPhone(truncated)
    session = AutomationSession(phone)
    with pytest.raises(ValueError, match="PNG"):
        session.tap_color((0, 0, 255))
    with pytest.raises(ValueError, match="PNG"):
        session.tap_image(template)
    assert not phone.taps


def test_native_image_and_ocr_cannot_click_center_of_out_of_frame_box():
    screenshot, template = _sample()
    fingerprint = hashlib.sha256(screenshot).hexdigest()
    image_phone = NativeVisionPhone(screenshot)
    image_phone.backend.find_image = lambda *args, **kwargs: [
        ImageMatch(35, 9, 8, 6, 0.99, fingerprint),
    ]
    # The center (39, 12) fits, but the complete rightedge (43) does not.
    with pytest.raises(ValueError, match="匹配框"):
        AutomationSession(image_phone).tap_image(template)
    assert not image_phone.taps
    ocr_phone = NativeOcrPhone(
        screenshot, matches=[TextMatch("登录", -2, 8, 8, 6, None, fingerprint)],
    )
    with pytest.raises(ValueError, match="匹配框"):
        AutomationSession(ocr_phone).tap_text("登录")
    assert not ocr_phone.taps


def test_native_color_boolean_coordinate_is_not_a_pixel_identity():
    screenshot, _ = _sample()
    phone = NativeVisionPhone(screenshot)
    fingerprint = hashlib.sha256(screenshot).hexdigest()
    phone.backend.find_color = lambda *args, **kwargs: [
        ColorMatch(True, 4, (0, 0, 255), fingerprint),
    ]
    with pytest.raises(ValueError, match="坐标必须是整数"):
        AutomationSession(phone).tap_color((0, 0, 255))
    assert not phone.taps


@pytest.mark.parametrize(("language", "expected"), [
    ("zh", "chi_sim+eng"), ("zh-CN", "chi_sim+eng"), ("eng", "eng"), ("chi_sim", "chi_sim"),
])
def test_pc_automation_translates_only_portable_chinese_ocr_aliases(
    monkeypatch, language, expected,
):
    import mobibot.automation as automation_module

    phone = FakePhone(_sample()[0])
    calls = []
    def recognize(payload, **kwargs):
        calls.append((payload, kwargs["language"]))
        return [TextMatch("继续", 1, 2, 3, 4, 90.0)]
    monkeypatch.setattr(automation_module, "find_text", recognize)
    assert AutomationSession(phone).find_text("继续", language=language)
    assert calls == [(phone.payload, expected)]


def test_native_ocr_keeps_portable_language_and_blank_target_does_not_capture(monkeypatch):
    phone = FakePhone(_sample()[0])
    calls = []
    class Native:
        def recognize_text(self, **kwargs):
            calls.append(kwargs["language"])
            return [TextMatch("继续", 1, 2, 3, 4, None)]
    phone.backend = Native()
    assert AutomationSession(phone).find_text("继续")
    assert calls == ["zh"]
    monkeypatch.setattr(phone, "screenshot", lambda: pytest.fail("空目标不得截图"))
    with pytest.raises(ValueError, match="目标文字不能为空"):
        AutomationSession(phone).find_text(" ")
    assert calls == ["zh"]


@pytest.mark.parametrize(("method", "finder", "target"), [
    ("wait_for_image", "find_image", b"template"),
    ("wait_for_color", "find_color", (1, 2, 3)),
    ("wait_for_text", "find_text", "继续"),
])
@pytest.mark.parametrize("elapsed", [0.5, 1.0, 1.5])
def test_direct_visual_wait_rejects_result_at_or_after_deadline(
    monkeypatch, method, finder, target, elapsed,
):
    from types import SimpleNamespace

    import mobibot.automation as automation_module

    clock = [0.0]
    monkeypatch.setattr(
        automation_module, "time", SimpleNamespace(monotonic=lambda: clock[0]),
    )
    session = AutomationSession(FakePhone(_sample()[0]))
    match = SimpleNamespace(text="继续")
    def recognize(*args, **kwargs):
        clock[0] += elapsed
        return [match]
    monkeypatch.setattr(session, finder, recognize)
    result = getattr(session, method)(target, timeout=1)
    assert result is (match if elapsed < 1 else None)


@pytest.mark.parametrize(("method", "finder", "target"), [
    ("wait_for_image", "find_image", b"template"),
    ("wait_for_color", "find_color", (1, 2, 3)),
    ("wait_for_text", "find_text", "继续"),
])
def test_direct_visual_wait_does_not_probe_again_after_sleep_deadline(
    monkeypatch, method, finder, target,
):
    from types import SimpleNamespace

    import mobibot.automation as automation_module

    clock = [0.0]
    def sleep(seconds):
        clock[0] += seconds
    monkeypatch.setattr(automation_module, "time", SimpleNamespace(
        monotonic=lambda: clock[0], sleep=sleep,
    ))
    session = AutomationSession(FakePhone(_sample()[0]))
    calls = []
    def recognize(*args, **kwargs):
        calls.append(clock[0])
        return []
    monkeypatch.setattr(session, finder, recognize)
    assert getattr(session, method)(target, timeout=1, interval=1) is None
    assert calls == [0.0]


def test_unique_ocr_tap_checks_beyond_default_display_page():
    screenshot, _ = _sample()
    phone = NativeOcrPhone(screenshot)
    fingerprint = hashlib.sha256(screenshot).hexdigest()
    lines = [TextMatch("登录", 2, 2, 8, 6, None, fingerprint)]
    lines += [
        TextMatch("other", 1, 1, 2, 2, None, fingerprint) for _ in range(99)
    ]
    lines += [TextMatch("登录", 20, 2, 8, 6, None, fingerprint)]
    calls = []

    def recognize(**kwargs):
        calls.append(kwargs["max_results"])
        return lines[:kwargs["max_results"]]

    phone.backend.recognize_text = recognize
    with pytest.raises(RuntimeError, match="存在多个匹配项"):
        AutomationSession(phone).tap_text("登录")
    assert calls == [500]
    assert phone.taps == []


def test_unique_ocr_tap_refuses_result_limit_even_with_only_one_observed_target():
    screenshot, _ = _sample()
    fingerprint = hashlib.sha256(screenshot).hexdigest()
    lines = [TextMatch("登录", 2, 2, 8, 6, None, fingerprint)]
    lines += [
        TextMatch("other", 1, 1, 2, 2, None, fingerprint) for _ in range(499)
    ]
    phone = NativeOcrPhone(screenshot, matches=lines)
    with pytest.raises(RuntimeError, match="无法确认目标唯一性"):
        AutomationSession(phone).tap_text("登录")
    assert phone.taps == []
