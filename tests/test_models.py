import struct
import zlib

import pytest
from mobibot.models import ScreenFrame


def png_header(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + (13).to_bytes(4, "big")
        + b"IHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
    )


def complete_ihdr(width: int, height: int, *, depth: int = 8) -> bytes:
    header = b"IHDR" + struct.pack(">IIBBBBB", width, height, depth, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + header + struct.pack(
        ">I", zlib.crc32(header)
    )


def test_screen_frame_accepts_consistent_png_metadata():
    frame = ScreenFrame(1, 1_700_000_000.5, 720, 1600, png_header(720, 1600))

    assert frame.sequence == 1
    assert (frame.width, frame.height) == (720, 1600)


def test_screen_frame_accepts_valid_full_ihdr():
    frame = ScreenFrame(1, 1.0, 720, 1600, complete_ihdr(720, 1600))
    assert frame.width == 720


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
    [b"not png", b"\x89PNG\r\n\x1a\nshort", b"\x00" * 24],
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


def test_screen_frame_rejects_corrupted_full_ihdr_crc():
    corrupted = bytearray(complete_ihdr(10, 20))
    corrupted[25] ^= 1
    with pytest.raises(ValueError, match="校验和"):
        ScreenFrame(1, 1.0, 10, 20, bytes(corrupted))


def test_screen_frame_rejects_full_ihdr_wrong_length():
    corrupted = bytearray(complete_ihdr(10, 20))
    corrupted[11] = 12
    with pytest.raises(ValueError, match="长度"):
        ScreenFrame(1, 1.0, 10, 20, bytes(corrupted))


def test_screen_frame_rejects_full_ihdr_invalid_bit_depth():
    corrupted = bytearray(complete_ihdr(10, 20))
    corrupted[24] = 3
    corrupted[29:33] = struct.pack(">I", zlib.crc32(corrupted[12:29]))
    with pytest.raises(ValueError, match="位深度"):
        ScreenFrame(1, 1.0, 10, 20, bytes(corrupted))
