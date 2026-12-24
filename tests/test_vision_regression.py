"""Deterministic screenshot regression samples with explicit precision/recall metrics.

These generated fixtures exercise matching behavior reproducibly. They are not
substitutes for the real-device screenshot corpus required for product acceptance.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageDraw

from mobibot.vision import find_color, find_image


@dataclass(frozen=True)
class ScreenshotSample:
    name: str
    screenshot: bytes
    template: bytes
    expected_boxes: tuple[tuple[int, int, int, int], ...]


def _png(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _button_template() -> Image.Image:
    image = Image.new("RGB", (8, 8), (10, 10, 10))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 3, 3), fill=(240, 40, 40))
    draw.rectangle((4, 0, 7, 3), fill=(30, 220, 80))
    draw.rectangle((0, 4, 3, 7), fill=(40, 80, 240))
    draw.rectangle((4, 4, 7, 7), fill=(230, 210, 30))
    draw.line((0, 0, 7, 7), fill=(255, 255, 255), width=1)
    return image


def _samples() -> tuple[ScreenshotSample, ...]:
    template = _button_template()
    home = Image.new("RGB", (120, 80), (18, 22, 30))
    home.paste(template, (10, 12))
    home.paste(template, (76, 48))

    no_target = Image.new("RGB", (120, 80), (18, 22, 30))
    draw = ImageDraw.Draw(no_target)
    draw.rectangle((8, 8, 35, 30), fill=(70, 80, 90))
    draw.ellipse((72, 38, 108, 72), fill=(100, 45, 90))

    return (
        ScreenshotSample(
            name="synthetic-home-two-buttons",
            screenshot=_png(home),
            template=_png(template),
            expected_boxes=((10, 12, 8, 8), (76, 48, 8, 8)),
        ),
        ScreenshotSample(
            name="synthetic-screen-no-button",
            screenshot=_png(no_target),
            template=_png(template),
            expected_boxes=(),
        ),
    )


def _iou(
    first: tuple[int, int, int, int],
    second: tuple[int, int, int, int],
) -> float:
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    left, top = max(ax, bx), max(ay, by)
    right, bottom = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    intersection = max(0, right - left) * max(0, bottom - top)
    union = aw * ah + bw * bh - intersection
    return intersection / union if union else 0.0


def test_screenshot_sample_set_reports_template_precision_and_recall() -> None:
    true_positive = false_positive = false_negative = 0
    for sample in _samples():
        predictions = find_image(
            sample.screenshot, sample.template, threshold=0.995, scales=(1.0,)
        )
        unmatched = list(sample.expected_boxes)
        for prediction in predictions:
            predicted_box = (
                prediction.x, prediction.y, prediction.width, prediction.height
            )
            best_index = max(
                range(len(unmatched)),
                key=lambda index: _iou(predicted_box, unmatched[index]),
                default=None,
            )
            if best_index is not None and _iou(
                predicted_box, unmatched[best_index]
            ) >= 0.95:
                true_positive += 1
                unmatched.pop(best_index)
            else:
                false_positive += 1
        false_negative += len(unmatched)

    precision = true_positive / (true_positive + false_positive)
    recall = true_positive / (true_positive + false_negative)
    assert precision == 1.0
    assert recall == 1.0


def test_color_sample_set_reports_pixel_precision_and_recall() -> None:
    screenshot = Image.new("RGB", (24, 16), (20, 24, 30))
    draw = ImageDraw.Draw(screenshot)
    draw.rectangle((4, 4, 6, 6), fill=(255, 0, 0))
    draw.point((7, 4), fill=(251, 4, 3))  # within per-channel tolerance
    draw.point((8, 4), fill=(249, 8, 8))  # outside tolerance

    expected = {
        (x, y)
        for y in range(4, 7)
        for x in range(4, 7)
    } | {(7, 4)}
    predictions = {
        (match.x, match.y)
        for match in find_color(_png(screenshot), (255, 0, 0), tolerance=5)
    }
    true_positive = len(predictions & expected)
    false_positive = len(predictions - expected)
    false_negative = len(expected - predictions)
    precision = true_positive / (true_positive + false_positive)
    recall = true_positive / (true_positive + false_negative)
    assert precision == 1.0
    assert recall == 1.0
