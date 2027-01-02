"""OCR 文字定位 SDK 测试；引擎响应使用隔离的假数据。"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from io import BytesIO
from types import SimpleNamespace

import pytest
from mobibot import ScreenFrame, TextMatch, find_text


def _png() -> bytes:
    from PIL import Image

    image = Image.new("RGB", (120, 80), "white")
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _fake_engine(monkeypatch, data):
    fake = SimpleNamespace(
        get_languages=lambda: ["chi_sim", "eng"],
        Output=SimpleNamespace(DICT="dict"),
        get_tesseract_version=lambda: "5.4.0",
        image_to_data=lambda image, **kwargs: data,
    )
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    return fake


def test_find_text_returns_original_image_coordinates(monkeypatch) -> None:
    _fake_engine(
        monkeypatch,
        {
            "text": ["", "欢迎", "低置信度", "继续"],
            "conf": ["-1", "92.5", "12", "88"],
            "left": [0, 4, 40, 15],
            "top": [0, 6, 20, 30],
            "width": [0, 25, 30, 20],
            "height": [0, 10, 12, 9],
        },
    )
    png = _png()
    matches = find_text(png, min_confidence=40)
    frame_hash = hashlib.sha256(png).hexdigest()
    assert matches == [
        TextMatch("欢迎", 4, 6, 25, 10, 92.5, frame_hash),
        TextMatch("继续", 15, 30, 20, 9, 88.0, frame_hash),
    ]


def test_find_text_applies_region_offset_and_passes_language(monkeypatch) -> None:
    _fake_engine(
        monkeypatch,
        {
            "text": ["登录"],
            "conf": ["95"],
            "left": [3],
            "top": [5],
            "width": [20],
            "height": [8],
        },
    )
    png = _png()
    matches = find_text(png, language="chi_sim+eng", region=(20, 10, 60, 40))
    assert matches == [
        TextMatch("登录", 23, 15, 20, 8, 95.0, hashlib.sha256(png).hexdigest())
    ]


def test_find_text_accepts_screen_frame_and_limits_results(monkeypatch) -> None:
    _fake_engine(
        monkeypatch,
        {
            "text": ["A", "B"],
            "conf": ["90", "91"],
            "left": [1, 5],
            "top": [2, 6],
            "width": [4, 4],
            "height": [5, 5],
        },
    )
    png = _png()
    frame = ScreenFrame(1, 1.0, 120, 80, png)
    assert find_text(frame, max_results=1) == [
        TextMatch("A", 1, 2, 4, 5, 90.0, hashlib.sha256(png).hexdigest(), 1, 1.0)
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"language": ""},
        {"language": "chi_sim; touch"},
        {"min_confidence": -1},
        {"min_confidence": 101},
        {"max_results": 0},
        {"max_results": 501},
        {"max_results": True},
        {"timeout": 0},
        {"timeout": float("inf")},
        {"region": (-1, 0, 10, 10)},
        {"region": (0, 0, 200, 10)},
    ],
)
def test_find_text_rejects_invalid_options(kwargs) -> None:
    with pytest.raises(ValueError):
        find_text(_png(), **kwargs)


def test_find_text_rejects_invalid_png() -> None:
    with pytest.raises(ValueError, match="PNG"):
        find_text(b"not an image")


def test_find_text_reports_missing_tesseract(monkeypatch) -> None:
    fake = SimpleNamespace(
        get_languages=lambda: ["chi_sim", "eng"],
        Output=SimpleNamespace(DICT="dict"),
        get_tesseract_version=lambda: (_ for _ in ()).throw(
            FileNotFoundError("tesseract not found")
        ),
        image_to_data=lambda *args, **kwargs: {},
    )
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    with pytest.raises(RuntimeError, match="Tesseract OCR 引擎"):
        find_text(_png())


def test_find_text_reports_engine_timeout(monkeypatch) -> None:
    fake = SimpleNamespace(
        get_languages=lambda: ["chi_sim", "eng"],
        Output=SimpleNamespace(DICT="dict"),
        get_tesseract_version=lambda: "5.4.0",
        image_to_data=lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired("tesseract", 1)
        ),
    )
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    with pytest.raises(TimeoutError, match="超过"):
        find_text(_png(), timeout=1)


def test_find_text_reports_missing_language_pack(monkeypatch) -> None:
    fake = SimpleNamespace(
        get_languages=lambda: ["chi_sim", "eng"],
        Output=SimpleNamespace(DICT="dict"),
        get_tesseract_version=lambda: "5.4.0",
        image_to_data=lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("Error opening data file chi_sim.traineddata. Failed loading language")
        ),
    )
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    with pytest.raises(RuntimeError, match="语言包"):
        find_text(_png(), language="chi_sim")


def test_find_text_maps_pytesseract_runtime_timeout(monkeypatch) -> None:
    fake = SimpleNamespace(
        get_languages=lambda: ["chi_sim", "eng"],
        Output=SimpleNamespace(DICT="dict"),
        get_tesseract_version=lambda: "5.4.0",
        image_to_data=lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("Tesseract process timeout")
        ),
    )
    monkeypatch.setitem(sys.modules, "pytesseract", fake)
    with pytest.raises(TimeoutError, match="超过"):
        find_text(_png(), timeout=1)


def test_screen_frame_rejects_dimensions_that_do_not_match_png_before_ocr() -> None:
    with pytest.raises(ValueError, match="元数据尺寸"):
        ScreenFrame(1, 1.0, 121, 80, _png())


def test_all_matches_include_the_same_source_frame_sha256(monkeypatch) -> None:
    png = _png()
    _fake_engine(
        monkeypatch,
        {
            "text": ["A", "B"],
            "conf": ["90", "91"],
            "left": [1, 5],
            "top": [2, 6],
            "width": [4, 4],
            "height": [5, 5],
        },
    )
    matches = find_text(png)
    expected_hash = hashlib.sha256(png).hexdigest()
    assert len(matches) == 2
    assert {match.frame_sha256 for match in matches} == {expected_hash}
    assert all(match.frame_sequence is None and match.captured_at is None for match in matches)


def test_partial_language_installation_cannot_silently_fall_back(monkeypatch):
    engine = _fake_engine(monkeypatch, {})
    engine.get_languages = lambda: ["eng"]
    engine.image_to_data = lambda *args, **kwargs: pytest.fail("语言缺失时不应开始识别")
    with pytest.raises(RuntimeError, match="语言包.*chi_sim"):
        find_text(_png(), language="chi_sim+eng")


@pytest.mark.parametrize("language", ["+eng", "eng+", "eng++chi_sim", "--psm"])
def test_rejects_invalid_language_components(language):
    with pytest.raises(ValueError, match="语言"):
        find_text(_png(), language=language)


@pytest.mark.parametrize("region", [None, (20, 10, 60, 40)])
def test_outside_bounds_and_invalid_confidence_do_not_consume_limit(monkeypatch, region):
    width, height = (120, 80) if region is None else region[2:]
    _fake_engine(monkeypatch, {
        "text": ["右越界", "下越界", "错误置信度", "贴边"],
        "conf": [95, 96, 101, 100],
        "left": [width - 9, 0, 0, width - 10],
        "top": [0, height - 9, 0, height - 10],
        "width": [10] * 4,
        "height": [10] * 4,
    })
    matches = find_text(_png(), region=region, max_results=1)
    assert [match.text for match in matches] == ["贴边"]
    assert (matches[0].x, matches[0].y) == ((110, 70) if region is None else (70, 40))


def test_find_text_rejects_oversized_png_before_loading_pixel_data() -> None:
    from PIL import Image

    oversized = BytesIO()
    Image.new("RGB", (4097, 4097), "white").save(oversized, format="PNG")

    with pytest.raises(ValueError, match="像素上限"):
        find_text(oversized.getvalue())


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("text", [None]),
        ("text", [42]),
        ("left", [1.9]),
        ("top", [True]),
        ("width", [4.5]),
        ("conf", [True]),
        ("height", [float("inf")]),
        ("left", [0, 1]),
        ("top", "0"),
    ],
)
def test_ocr_rejects_malformed_columns_without_false_coordinates(
    monkeypatch, field, replacement
):
    data = {
        "text": ["继续"], "conf": [90], "left": [1], "top": [2],
        "width": [4], "height": [5],
    }
    data[field] = replacement
    _fake_engine(monkeypatch, data)
    with pytest.raises(RuntimeError, match="无效的结果数据"):
        find_text(_png(), min_confidence=0)


def test_ocr_accepts_exact_decimal_tsv_pixels(monkeypatch):
    _fake_engine(monkeypatch, {
        "text": ["继续"], "conf": ["90.5"], "left": ["1"], "top": ["2"],
        "width": ["4"], "height": ["5"],
    })
    png = _png()
    assert find_text(png) == [
        TextMatch("继续", 1, 2, 4, 5, 90.5, hashlib.sha256(png).hexdigest())
    ]


def test_raw_ocr_png_rejects_trailing_data_before_engine(monkeypatch):
    engine = _fake_engine(monkeypatch, {})
    engine.image_to_data = lambda image, **kwargs: pytest.fail("无效 PNG 不应进入 OCR")
    with pytest.raises(ValueError, match="PNG"):
        find_text(_png() + b"trailing")
