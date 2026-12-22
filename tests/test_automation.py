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
