"""截图模板找图算法测试。"""

from io import BytesIO

import pytest
from mobibot.models import ScreenFrame
from mobibot.vision import find_image
from PIL import Image, ImageDraw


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
    return _png(source), _png(template)


def test_find_image_detects_exact_template_and_returns_box() -> None:
    source, template = _sample()
    matches = find_image(source, template, threshold=0.99)
    assert matches
    assert matches[0].x == 12
    assert matches[0].y == 9
    assert matches[0].width == 6
    assert matches[0].height == 6
    assert matches[0].score == pytest.approx(1.0)


def test_find_image_accepts_screen_frame_and_region_offset() -> None:
    source, template = _sample()
    frame = ScreenFrame(1, 1.0, 40, 30, source)
    matches = find_image(
        frame, template, threshold=0.99, region=(8, 5, 20, 18)
    )
    assert matches
    assert matches[0].x == 12
    assert matches[0].y == 9


def test_find_image_returns_no_match_when_template_is_different() -> None:
    source, template = _sample()
    from PIL import ImageOps

    different_template = BytesIO()
    ImageOps.invert(Image.open(BytesIO(template)).convert("RGB")).save(
        different_template, format="PNG"
    )
    assert find_image(source, different_template.getvalue(), threshold=0.90) == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"threshold": -0.1},
        {"threshold": 1.1},
        {"max_results": 0},
        {"region": (-1, 0, 10, 10)},
        {"region": (0, 0, 2, 2)},
    ],
)
def test_find_image_rejects_invalid_options(kwargs) -> None:
    source, template = _sample()
    with pytest.raises(ValueError):
        find_image(source, template, **kwargs)


def test_find_image_rejects_template_larger_than_screenshot() -> None:
    source, _ = _sample()
    template = _png(Image.new("RGB", (60, 60), (1, 2, 3)))
    with pytest.raises(ValueError):
        find_image(source, template)


def test_find_image_rejects_low_texture_template() -> None:
    source, _ = _sample()
    flat_template = _png(Image.new("RGB", (6, 6), (128, 128, 128)))
    with pytest.raises(ValueError, match="纹理信息不足"):
        find_image(source, flat_template)
