"""将视觉定位结果安全映射为手机触控动作。"""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Callable
from typing import cast

from .device import Phone
from .errors import ScriptCancelledError
from .models import ScreenSize, validate_png_payload
from .ocr import TextMatch, find_text
from .vision import ColorMatch, ImageMatch, find_color, find_image


class AutomationSession:
    """基于 Phone 的视觉自动化会话。

    找图/找色返回的坐标属于截图原始像素。执行 tap 前会校验截图尺寸
    与 Android 逻辑屏幕尺寸一致，避免分辨率/旋转变化时误触。
    """

    def __init__(self, phone: Phone) -> None:
        self.phone = phone

    def find_image(
        self,
        template: bytes,
        *,
        threshold: float = 0.90,
        region: tuple[int, int, int, int] | None = None,
        max_results: int = 20,
        scales: tuple[float, ...] = (1.0,),
    ) -> list[ImageMatch]:
        native_find = cast(
            Callable[..., list[ImageMatch]] | None,
            getattr(getattr(self.phone, "backend", None), "find_image", None),
        )
        if callable(native_find):
            return native_find(
                template, threshold=threshold, region=region,
                max_results=max_results, scales=scales,
            )
        return find_image(
            self.phone.screenshot(),
            template,
            threshold=threshold,
            region=region,
            max_results=max_results,
            scales=scales,
        )

    def find_color(
        self,
        target_rgb: tuple[int, int, int],
        *,
        tolerance: int = 0,
        region: tuple[int, int, int, int] | None = None,
        max_results: int = 100,
        mode: str = "channel",
    ) -> list[ColorMatch]:
        native_find = cast(
            Callable[..., list[ColorMatch]] | None,
            getattr(getattr(self.phone, "backend", None), "find_color", None),
        )
        if callable(native_find):
            return native_find(
                target_rgb, tolerance=tolerance, region=region,
                max_results=max_results, mode=mode,
            )
        return find_color(
            self.phone.screenshot(),
            target_rgb,
            tolerance=tolerance,
            region=region,
            max_results=max_results,
            mode=mode,
        )

    def find_text(
        self,
        target: str | None = None,
        *,
        language: str = "zh",
        region: tuple[int, int, int, int] | None = None,
        min_confidence: float = 0.0,
        max_results: int = 100,
    ) -> list[TextMatch]:
        if not isinstance(target, (str, type(None))):
            raise TypeError("OCR 目标文字必须是字符串或 None")
        if target is not None and not target.strip():
            raise ValueError("目标文字不能为空")
        native_ocr = cast(
            Callable[..., list[TextMatch]] | None,
            getattr(getattr(self.phone, "backend", None), "recognize_text", None),
        )
        if callable(native_ocr):
            matches = native_ocr(
                language=language,
                region=region,
                min_confidence=min_confidence,
                max_results=max_results,
            )
        else:
            # The portable default uses Android's zh alias; desktop
            # Tesseract requires the actual installed language-pack names.
            # Do not silently substitute a language if the pack is missing.
            desktop_language = "chi_sim+eng" if language in ("zh", "zh-CN") else language
            matches = find_text(
                self.phone.screenshot(),
                language=desktop_language,
                region=region,
                min_confidence=min_confidence,
                max_results=max_results,
            )
        if target is None:
            return matches
        needle = target.strip()
        return [item for item in matches if needle in item.text]

    def wait_for_text(
        self,
        target: str,
        *,
        timeout: float = 10.0,
        interval: float = 0.5,
        exact: bool = True,
        language: str = "zh",
        region: tuple[int, int, int, int] | None = None,
    ) -> TextMatch | None:
        if not isinstance(target, str) or not target.strip():
            raise ValueError("目标文字不能为空")
        self._validate_polling(timeout, interval)
        needle = target.strip()
        deadline = time.monotonic() + timeout
        while True:
            if time.monotonic() >= deadline:
                return None
            matches = self.find_text(
                language=language, region=region, min_confidence=0
            )
            if time.monotonic() >= deadline:
                return None
            found = [
                item for item in matches
                if (item.text.strip() == needle if exact else needle in item.text)
            ]
            if time.monotonic() >= deadline:
                return None
            if len(found) == 1:
                return found[0]
            if len(found) > 1:
                raise RuntimeError(f"OCR 目标文字存在多个匹配项：{needle}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(interval, remaining))

    def tap_text(
        self,
        target: str,
        *,
        exact: bool = True,
        language: str = "zh",
        region: tuple[int, int, int, int] | None = None,
        min_confidence: float = 0.0,
        should_cancel: Callable[[], bool] | None = None,
    ) -> TextMatch | None:
        self._check_cancel(should_cancel)
        if not isinstance(target, str) or not target.strip():
            raise ValueError("目标文字不能为空")
        # A unique click needs the broadest bounded result set, not the
        # default 100-line display page. Reaching the hard limit cannot prove
        # that another target does not occur later in the OCR output.
        uniqueness_limit = 500
        matches = self.find_text(
            language=language, region=region, min_confidence=min_confidence,
            max_results=uniqueness_limit,
        )
        self._check_cancel(should_cancel)
        if len(matches) >= uniqueness_limit:
            raise RuntimeError("OCR 结果达到识别上限，无法确认目标唯一性；请缩小搜索区域")
        needle = target.strip()
        found = [
            item for item in matches
            if (item.text.strip() == needle if exact else needle in item.text)
        ]
        if not found:
            return None
        if len(found) > 1:
            raise RuntimeError(f"OCR 目标文字存在多个匹配项，拒绝点击：{needle}")
        match = found[0]
        payload = self.phone.screenshot()
        self._check_cancel(should_cancel)
        if (
            not match.frame_sha256
            or hashlib.sha256(payload).hexdigest() != match.frame_sha256
        ):
            raise RuntimeError("OCR 识别后屏幕内容已变化，已阻止使用陈旧坐标点击")
        self._tap_screenshot_point(
            match.x + match.width // 2,
            match.y + match.height // 2,
            payload, match_bounds=(match.x, match.y, match.width, match.height),
            should_cancel=should_cancel,
        )
        return match

    def wait_for_image(
        self,
        template: bytes,
        *,
        timeout: float = 10.0,
        interval: float = 0.5,
        threshold: float = 0.90,
        region: tuple[int, int, int, int] | None = None,
        scales: tuple[float, ...] = (1.0,),
    ) -> ImageMatch | None:
        """轮询截图直到模板出现或超时；超时返回 None。"""
        self._validate_polling(timeout, interval)
        deadline = time.monotonic() + timeout
        while True:
            if time.monotonic() >= deadline:
                return None
            matches = self.find_image(
                template, threshold=threshold, region=region, max_results=1,
                scales=scales,
            )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            if matches:
                return matches[0]
            time.sleep(min(interval, remaining))

    def wait_for_color(
        self,
        target_rgb: tuple[int, int, int],
        *,
        timeout: float = 10.0,
        interval: float = 0.5,
        tolerance: int = 0,
        region: tuple[int, int, int, int] | None = None,
        mode: str = "channel",
    ) -> ColorMatch | None:
        """轮询截图直到目标颜色出现或超时；超时返回 None。"""
        self._validate_polling(timeout, interval)
        deadline = time.monotonic() + timeout
        while True:
            if time.monotonic() >= deadline:
                return None
            matches = self.find_color(
                target_rgb,
                tolerance=tolerance,
                region=region,
                max_results=1,
                mode=mode,
            )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            if matches:
                return matches[0]
            time.sleep(min(interval, remaining))

    def tap_image(
        self,
        template: bytes,
        *,
        threshold: float = 0.90,
        region: tuple[int, int, int, int] | None = None,
        scales: tuple[float, ...] = (1.0,),
        match_bounds: tuple[int, int, int, int] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> ImageMatch | None:
        """找到模板后点击；可限定已选匹配框，不回退到其他目标。"""
        if match_bounds is not None and (
            not isinstance(match_bounds, tuple) or len(match_bounds) != 4
            or any(type(value) is not int or value < 0 for value in match_bounds)
            or match_bounds[2] <= 0 or match_bounds[3] <= 0
        ):
            raise ValueError("匹配框必须为有效的 (x, y, width, height) 整数元组")
        limit = 20 if match_bounds is not None else 1
        self._check_cancel(should_cancel)
        native_find = cast(
            Callable[..., list[ImageMatch]] | None,
            getattr(getattr(self.phone, "backend", None), "find_image", None),
        )
        if callable(native_find):
            matches = self.find_image(
                template, threshold=threshold, region=region, max_results=limit,
                scales=scales,
            )
            self._check_cancel(should_cancel)
            match = next((item for item in matches if match_bounds is None or (
                item.x, item.y, item.width, item.height
            ) == match_bounds), None)
            if match is None:
                return None
            payload = self.phone.screenshot()
            self._check_cancel(should_cancel)
            if (
                not match.frame_sha256
                or hashlib.sha256(payload).hexdigest() != match.frame_sha256
            ):
                raise RuntimeError("找图后屏幕内容已变化，已阻止使用陈旧坐标点击")
        else:
            payload = self.phone.screenshot()
            matches = find_image(
                payload, template, threshold=threshold, region=region, max_results=limit,
                scales=scales,
            )
            self._check_cancel(should_cancel)
            match = next((item for item in matches if match_bounds is None or (
                item.x, item.y, item.width, item.height
            ) == match_bounds), None)
            if match is None:
                return None
            payload = self._fresh_matching_frame(payload, "找图", should_cancel)
        self._tap_screenshot_point(
            match.x + match.width // 2,
            match.y + match.height // 2,
            payload, match_bounds=(match.x, match.y, match.width, match.height),
            should_cancel=should_cancel,
        )
        return match

    def tap_color(
        self,
        target_rgb: tuple[int, int, int],
        *,
        tolerance: int = 0,
        region: tuple[int, int, int, int] | None = None,
        mode: str = "channel",
        match_xy: tuple[int, int] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> ColorMatch | None:
        """找到颜色后点击；可限定已选像素，不回退到其他目标。"""
        if match_xy is not None and (
            not isinstance(match_xy, tuple) or len(match_xy) != 2
            or any(type(value) is not int or value < 0 for value in match_xy)
        ):
            raise ValueError("匹配坐标必须为非负整数 (x, y) 元组")
        limit = 500 if match_xy is not None else 1
        self._check_cancel(should_cancel)
        native_find = cast(
            Callable[..., list[ColorMatch]] | None,
            getattr(getattr(self.phone, "backend", None), "find_color", None),
        )
        if callable(native_find):
            matches = self.find_color(
                target_rgb, tolerance=tolerance, region=region, max_results=limit,
                mode=mode,
            )
            self._check_cancel(should_cancel)
            match = next((item for item in matches if match_xy is None or (
                item.x, item.y
            ) == match_xy), None)
            if match is None:
                return None
            payload = self.phone.screenshot()
            self._check_cancel(should_cancel)
            if (
                not match.frame_sha256
                or hashlib.sha256(payload).hexdigest() != match.frame_sha256
            ):
                raise RuntimeError("找色后屏幕内容已变化，已阻止使用陈旧坐标点击")
        else:
            payload = self.phone.screenshot()
            matches = find_color(
                payload,
                target_rgb,
                tolerance=tolerance,
                region=region,
                max_results=limit,
                mode=mode,
            )
            self._check_cancel(should_cancel)
            match = next((item for item in matches if match_xy is None or (
                item.x, item.y
            ) == match_xy), None)
            if match is None:
                return None
            payload = self._fresh_matching_frame(payload, "找色", should_cancel)
        self._tap_screenshot_point(match.x, match.y, payload, should_cancel=should_cancel)
        return match

    def _fresh_matching_frame(
        self, previous: bytes, label: str, should_cancel: Callable[[], bool] | None,
    ) -> bytes:
        # PC/Pillow search uses the exact input bytes. Like native vision, it
        # must not tap coordinates after a same-size screen content change.
        self._check_cancel(should_cancel)
        current = self.phone.screenshot()
        self._check_cancel(should_cancel)
        if current != previous:
            raise RuntimeError(f"{label}后屏幕内容已变化，已阻止使用陈旧坐标点击")
        return current

    @staticmethod
    def _check_cancel(should_cancel: Callable[[], bool] | None) -> None:
        if should_cancel is not None and should_cancel():
            raise ScriptCancelledError("视觉定位后、点击发送前已取消")

    def _tap_screenshot_point(
        self, x: int, y: int, payload: bytes, *,
        match_bounds: tuple[int, int, int, int] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        self._check_cancel(should_cancel)
        # Even a native/custom backend with a matching hash cannot prove a
        # usable frame from its header alone. Use the bounded full PNG validator.
        width, height = validate_png_payload(payload)
        if match_bounds is not None:
            left, top, box_width, box_height = match_bounds
            if (
                any(type(value) is not int for value in match_bounds)
                or left < 0 or top < 0 or box_width <= 0 or box_height <= 0
                or left + box_width > width or top + box_height > height
            ):
                raise ValueError("视觉匹配框超出截图范围，已阻止点击")
        if type(x) is not int or type(y) is not int:
            raise ValueError("视觉匹配坐标必须是整数")
        screen_size: ScreenSize = self.phone.screen_size()
        self._check_cancel(should_cancel)
        if (width, height) != (screen_size.width, screen_size.height):
            raise ValueError(
                "截图尺寸与设备逻辑屏幕尺寸不一致，已阻止点击："
                f"截图 {width}×{height}，设备 {screen_size.width}×{screen_size.height}"
            )
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("视觉匹配坐标超出设备屏幕范围，已阻止点击")
        self._check_cancel(should_cancel)
        # The high-level Phone performs another display measurement immediately
        # before dispatch. Bind it to the frame's coordinate space too, instead
        # of merely checking that the old point fits inside a new rotation.
        if isinstance(self.phone, Phone):
            self.phone.tap_at_screen_size(x, y, screen_size, should_cancel=should_cancel)
        elif should_cancel is None:
            self.phone.tap(x, y)
        else:
            self.phone.tap(x, y, should_cancel=should_cancel)

    @staticmethod
    def _validate_polling(timeout: float, interval: float) -> None:
        for value, label in ((timeout, "超时时间"), (interval, "轮询间隔")):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise TypeError(f"{label}必须是有限数字")
            if value <= 0:
                raise ValueError(f"{label}必须大于 0")
