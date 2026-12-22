# ruff: noqa: I001
import json
import runpy
from pathlib import Path

import pytest


ENTRYPOINT = (
    Path(__file__).resolve().parents[1]
    / "apps"
    / "mobibot-android"
    / "app"
    / "src"
    / "main"
    / "python"
    / "mobibot_android_entry.py"
)
ANDROID_ENTRY = runpy.run_path(str(ENTRYPOINT))


class FakeBridge:
    def __init__(self, result=None):
        self.result = result or json.dumps(
            {
                "status": "recognized",
                "language": "zh",
                "width": 1080,
                "height": 2400,
                "count": 1,
                "items": [{"text": "登录", "x": 30, "y": 60, "width": 90, "height": 36}],
            },
            ensure_ascii=False,
        )
        self.serial = None

    def ensure_ready(self, serial):
        self.serial = serial

    def recognize_text(self, serial, language, max_results):
        assert serial == "android-local"
        assert language == "zh"
        assert max_results == 100
        return self.result


def test_android_ocr_bridge_returns_text_and_original_screen_coordinates():
    bridge = FakeBridge()
    payload = json.loads(ANDROID_ENTRY["recognize_screen_text"](bridge))
    assert payload["status"] == "recognized"
    assert payload["items"][0] == {
        "text": "登录",
        "x": 30,
        "y": 60,
        "width": 90,
        "height": 36,
    }
    assert bridge.serial == "android-local"


@pytest.mark.parametrize("language", ["", "ja", "zh; injection"])
def test_android_ocr_bridge_rejects_unsupported_language(language):
    with pytest.raises(ValueError, match="支持中文和拉丁文字"):
        ANDROID_ENTRY["recognize_screen_text"](FakeBridge(), language=language)


@pytest.mark.parametrize("max_results", [0, 501, True, 1.5])
def test_android_ocr_bridge_rejects_invalid_result_limit(max_results):
    with pytest.raises((TypeError, ValueError)):
        ANDROID_ENTRY["recognize_screen_text"](
            FakeBridge(),
            max_results=max_results,
        )


def test_android_ocr_bridge_rejects_malformed_native_response():
    with pytest.raises(ValueError, match="无效识别结果"):
        ANDROID_ENTRY["recognize_screen_text"](
            FakeBridge(result='{"status":"error","items":null}')
        )
