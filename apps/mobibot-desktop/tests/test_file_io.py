"""Read snapshots must describe one stable, regular file."""

import os
from pathlib import Path

import pytest

from mobibot_desktop import file_io


def test_snapshot_rejects_same_path_in_place_change_during_read(tmp_path, monkeypatch):
    target = tmp_path / "script.py"
    target.write_bytes(b"print('first')")
    original = file_io.os.fstat
    altered = False

    def fstat(fd):
        nonlocal altered
        info = original(fd)
        if not altered:
            altered = True
            # Make the regular file change while its original descriptor is open.
            with target.open("ab") as stream:
                stream.write(b"\n# changed")
        return info

    monkeypatch.setattr(file_io.os, "fstat", fstat)
    with pytest.raises(OSError, match="读取期间"):
        file_io.read_utf8_snapshot(target)
    monkeypatch.setattr(file_io.os, "fstat", original)
    text, identity = file_io.read_utf8_snapshot(target)
    assert text.endswith("# changed")
    assert identity == file_io.file_identity(target)


@pytest.mark.skipif(os.name == "nt", reason="Windows may prohibit replacement of open files")
def test_snapshot_rejects_same_size_same_path_replacement(tmp_path, monkeypatch):
    target = tmp_path / "script.py"
    target.write_bytes(b"first")
    replacement = tmp_path / "replacement.py"
    replacement.write_bytes(b"other")
    original = file_io.os.fstat
    replaced = False

    def fstat(fd):
        nonlocal replaced
        info = original(fd)
        if not replaced:
            replaced = True
            replacement.replace(target)
        return info

    monkeypatch.setattr(file_io.os, "fstat", fstat)
    with pytest.raises(OSError, match="读取期间"):
        file_io.read_utf8_snapshot(target)
    assert target.read_bytes() == b"other"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO is POSIX-specific")
def test_snapshot_checks_opened_descriptor_before_reading_fifo(tmp_path, monkeypatch):
    target = tmp_path / "script.py"
    target.write_bytes(b"source")
    opener = file_io._read_only_open

    def swap(path, flags):
        Path(path).unlink()
        os.mkfifo(path)
        return opener(path, flags)

    monkeypatch.setattr(file_io, "_read_only_open", swap)
    with pytest.raises(OSError, match="不是普通文件"):
        file_io.read_utf8_snapshot(target)
