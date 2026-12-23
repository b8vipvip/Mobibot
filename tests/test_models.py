import struct

import pytest

from mobibot.models import ScreenFrame


def png_header(width: int, height: int) -> bytes:
    return (
        b"\${seq}PNG\${seq}\\n\${seq}\\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
    )


def test_screen_frame_accepts_consistent_png_metadata():
    frame = ScreenFrame(1, 1_700_000_000.5, 720, 1600, png_header(720, 1600))

    assert frame.sequence == 1
    assert (frame.width, frame.height) == (720, 1600)


@pytest.mark.parametrize("sequence", [True, 1.5, "1"])
def test_screen_frame_rejects_non_integer_sequence(sequence):
    with pytest.raises(TypeError, match="序号必须是整数"):
        ScreenFrame(sequence, 1.0, 10, 20, png_header(10, 20))


@pytest.mark.parametrize("captured_at", [True, float("nan"), float("inf"), -1, "now"])
def test_screen_frame_rejects_invalid_capture_timestamp(captured_at):
    with pytest.raises(ValueError, match="采集时间"):
        ScreenFrame(1, captured_at, 10, 20, png_header(10, 20))


@pytest.mark.parametrize("dimension", [True, 1.5, "10", 0, -1])
def test_screen_frame_rejects_invalid_dimensions(dimension):
    with pytest.raises((TypeError, ValueError)):
        ScreenFrame(1, 1.0, dimension, 20, png_header(10, 20))


@pytest.mark.parametrize(
    "png",
    [b"not png", b"\${seq}PNG\${seq}\\n\${seq}\\nshort", b"\${seq}" * 24],
)
def test_screen_frame_rejects_invalid_png_header(png):
    with pytest.raises(ValueError, match="PNG"):
        ScreenFrame(1, 1.0, 10, 20, png)


def test_screen_frame_rejects_png_dimensions_that_disagree_with_metadata():
    with pytest.raises(ValueError, match="尺寸"):
        ScreenFrame(1, 1.0, 10, 20, png_header(20, 10))


def test_screen_frame_rejects_non_byte_png_payload():
    with pytest.raises(TypeError, match="PNG 字节"):
        ScreenFrame(1, 1.0, 10, 20, "png")
