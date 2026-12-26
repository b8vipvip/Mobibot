import struct
import zlib

import pytest
from mobibot.models import DeviceInfo, DeviceState, ScreenFrame, ScreenSize, validate_png_payload


def png_header(width: int, height: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    scanline = b"\x00" + b"\x00" * (width * 3)
    raw = scanline * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def complete_ihdr(width: int, height: int, *, depth: int = 8, color_type: int = 2) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, depth, color_type, 0, 0, 0)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    row_bytes = (width * channels * depth + 7) // 8
    scanlines = b"".join(b"\x00" + b"\x00" * row_bytes for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(scanlines))
        + chunk(b"IEND", b"")
    )


def test_screen_frame_accepts_consistent_png_metadata():
    frame = ScreenFrame(1, 1_700_000_000.5, 720, 1600, png_header(720, 1600))
    assert frame.sequence == 1
    assert (frame.width, frame.height) == (720, 1600)


def test_screen_frame_rejects_header_only_png_fixture():
    with pytest.raises(ValueError, match="完整 PNG"):
        ScreenFrame(1, 1.0, 10, 20, b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)


def test_screen_frame_accepts_valid_full_ihdr():
    frame = ScreenFrame(1, 1.0, 10, 20, complete_ihdr(10, 20))
    assert frame.width == 10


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


@pytest.mark.parametrize("png", [b"not png", b"\x89PNG\r\n\x1a\nshort", b"\x00" * 24])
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
    with pytest.raises(ValueError, match="颜色类型与位深度"):
        ScreenFrame(1, 1.0, 10, 20, bytes(corrupted))


def test_screen_frame_rejects_corrupted_idat_crc():
    corrupted = bytearray(complete_ihdr(10, 20))
    idat = corrupted.index(b"IDAT")
    corrupted[idat + 5] ^= 1
    with pytest.raises(ValueError, match="IDAT chunk 校验和"):
        ScreenFrame(1, 1.0, 10, 20, bytes(corrupted))


def test_screen_frame_rejects_missing_iend():
    png = complete_ihdr(10, 20)[:-12]
    with pytest.raises(ValueError, match="IEND"):
        ScreenFrame(1, 1.0, 10, 20, png)


def test_screen_frame_rejects_trailing_bytes_after_iend():
    with pytest.raises(ValueError, match="IEND 后"):
        ScreenFrame(1, 1.0, 10, 20, complete_ihdr(10, 20) + b"junk")


def test_screen_frame_rejects_non_contiguous_idat_chunks():
    png = complete_ihdr(10, 20)
    ihdr_end = 33
    idat_length = struct.unpack(">I", png[ihdr_end:ihdr_end + 4])[0]
    idat_end = ihdr_end + idat_length + 12
    idat = png[ihdr_end:idat_end]
    iend = png[idat_end:]
    ancillary = chunk(b"tEXt", b"note\x00test")
    with pytest.raises(ValueError, match="必须连续"):
        ScreenFrame(1, 1.0, 10, 20, png[:ihdr_end] + idat + ancillary + idat + iend)


def test_validate_png_payload_returns_dimensions_for_complete_png():
    png = png_header(720, 1600)

    assert validate_png_payload(png) == (720, 1600)


def test_validate_png_payload_rejects_header_only_png():
    with pytest.raises(ValueError, match="完整"):
        validate_png_payload(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)


def _png_with_idat(parts, *, width=2, height=2, interlace=0):
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, interlace)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
        + b"".join(chunk(b"IDAT", part) for part in parts) + chunk(b"IEND", b"")
    )


@pytest.mark.parametrize("compressed", [
    b"not-zlib", zlib.compress(b"\x00" * 14)[:-2],
    zlib.compress(b"\x00" * 7), zlib.compress(b"\x00" * 15),
    zlib.compress(b"\x05" + b"\x00" * 13),
    zlib.compress(b"\x00" * 14) + b"extra",
    zlib.compress(b"\x00" * 14) + zlib.compress(b""),
])
def test_rejects_crc_valid_but_invalid_png_compressed_scanlines(compressed):
    with pytest.raises(ValueError, match="PNG"):
        validate_png_payload(_png_with_idat([compressed]))


def test_accepts_split_idat_and_zero_length_idat_chunks():
    compressed = zlib.compress(b"\x00" * 14)
    png = _png_with_idat([compressed[:1], b"", compressed[1:5], compressed[5:], b""])
    assert validate_png_payload(png) == (2, 2)


def test_accepts_adam7_passes_with_exact_scanline_lengths():
    # 2x2, passes 1, 6 and 7: one pixel, one pixel, then two pixels.
    raw = b"\x00" * (4 + 4 + 7)
    assert validate_png_payload(_png_with_idat([zlib.compress(raw)], interlace=1)) == (2, 2)
    with pytest.raises(ValueError, match="扫描行"):
        validate_png_payload(_png_with_idat([zlib.compress(b"\x00" * 14)], interlace=1))


def test_rejects_scanline_budget_before_expanding_compressed_data():
    huge = _png_with_idat([zlib.compress(b"")], width=32768, height=32768)
    with pytest.raises(ValueError, match="256 MiB"):
        validate_png_payload(huge)


def test_static_png_validator_rejects_real_animated_png():
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (4, 3), "red").save(
        buffer, "PNG", save_all=True,
        append_images=[Image.new("RGB", (4, 3), "blue")], duration=100, loop=0,
    )
    payload = buffer.getvalue()
    assert Image.open(BytesIO(payload)).is_animated
    with pytest.raises(ValueError, match="静态单帧"):
        validate_png_payload(payload)
    with pytest.raises(ValueError, match="静态单帧"):
        ScreenFrame(1, 0, 4, 3, payload)



@pytest.mark.parametrize("dimension", [0x80000000, 10**100])
def test_screen_size_rejects_android_integer_overflow(dimension):
    with pytest.raises(ValueError, match="Android 有符号整数范围"):
        ScreenSize(dimension, 100)


@pytest.mark.parametrize("serial", ["", "phone 1", "phone\\n1", "phone\\x00", "phone\\ufffd"])
def test_device_info_rejects_ambiguous_serial(serial):
    with pytest.raises(ValueError, match="序列号"):
        DeviceInfo(serial, DeviceState.DEVICE)


@pytest.mark.parametrize("state", ["device", None, 1])
def test_device_info_requires_canonical_state_enum(state):
    with pytest.raises(TypeError, match="DeviceState"):
        DeviceInfo("phone-1", state)


@pytest.mark.parametrize("transport_id", ["0", "-1", "01", "18446744073709551616", 7])
def test_device_info_rejects_invalid_transport_identity(transport_id):
    with pytest.raises(ValueError, match="传输标识"):
        DeviceInfo("phone-1", DeviceState.DEVICE, transport_id=transport_id)


@pytest.mark.parametrize("api_level", [True, 0, -1, 1.5, "35", 0x80000000])
def test_device_info_rejects_invalid_android_api_level(api_level):
    with pytest.raises(ValueError, match="API 级别"):
        DeviceInfo("phone-1", DeviceState.DEVICE, android_api_level=api_level)


def test_device_info_accepts_valid_discovery_identity():
    info = DeviceInfo(
        "192.0.2.10:5555", DeviceState.DEVICE,
        model="Pixel_8", product="demo", device="shiba",
        android_version="15", android_api_level=35,
        screen_size=ScreenSize(1080, 2400), transport_id="18446744073709551615",
    )
    assert info.is_ready
    assert info.discovery_identity == (
        "192.0.2.10:5555", "Pixel_8", "demo", "shiba", "18446744073709551615",
    )


def test_screen_frame_rejects_unrepresentably_large_integer_timestamp():
    with pytest.raises(ValueError, match="有限的非负时间戳"):
        ScreenFrame(1, 10**500, 10, 20, png_header(10, 20))
