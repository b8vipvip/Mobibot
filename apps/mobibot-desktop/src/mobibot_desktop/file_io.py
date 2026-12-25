"""桌面端 UTF-8 文件的安全写入和已选文件身份检查。"""

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import stat
from threading import RLock

from PySide6.QtCore import QIODevice, QSaveFile


MAX_EDITOR_BYTES = 16 * 1024 * 1024
_UNCONDITIONAL = object()
_write_lock = RLock()
_WINDOWS_DESCRIPTOR_STAT = os.name == "nt"


@dataclass(frozen=True)
class FileIdentity:
    resolved_path: Path
    sha256: str


def _read_only_open(path: str, flags: int) -> int:
    # Don't block indefinitely if a regular path is swapped for a FIFO between
    # the preliminary check and open. Platforms without these flags use fstat.
    return os.open(
        path, flags | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0),
    )


def _snapshot_stat(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_size,
        info.st_mtime_ns, info.st_ctime_ns,
    )


def _read_snapshot(target: Path) -> tuple[bytes, FileIdentity] | None:
    try:
        resolved = target.resolve(strict=True)
    except FileNotFoundError:
        if target.is_symlink():
            raise OSError("文件路径是失效的符号链接。")
        return None
    path_before = resolved.stat()
    if not stat.S_ISREG(path_before.st_mode):
        raise OSError("文件路径不是普通文件。")
    with open(resolved, "rb", opener=_read_only_open) as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise OSError("文件路径不是普通文件。")
        if before.st_size > MAX_EDITOR_BYTES:
            raise OSError("脚本文件超过 16 MiB 限制。")
        data = stream.read(MAX_EDITOR_BYTES + 1)
        after = os.fstat(stream.fileno())
    if len(data) > MAX_EDITOR_BYTES:
        raise OSError("脚本文件超过 16 MiB 限制。")
    if len(data) != before.st_size or _snapshot_stat(before) != _snapshot_stat(after):
        raise OSError("文件读取期间内容或路径已变化，请重新选择。")
    if _WINDOWS_DESCRIPTOR_STAT:
        # Windows path and descriptor stat are not interchangeable on all
        # CPython/filesystem combinations. Compare like with like and verify
        # the current path through a second bounded descriptor read.
        with open(resolved, "rb", opener=_read_only_open) as confirmation:
            confirm_before = os.fstat(confirmation.fileno())
            if not stat.S_ISREG(confirm_before.st_mode) or confirm_before.st_size != len(data):
                raise OSError("文件读取期间内容或路径已变化，请重新选择。")
            confirmed = confirmation.read(len(data) + 1)
            confirm_after = os.fstat(confirmation.fileno())
        if (
            confirmed != data
            or _snapshot_stat(confirm_before) != _snapshot_stat(confirm_after)
            or _snapshot_stat(before) != _snapshot_stat(confirm_before)
        ):
            raise OSError("文件读取期间内容或路径已变化，请重新选择。")
    elif _snapshot_stat(path_before) != _snapshot_stat(before):
        raise OSError("文件读取期间内容或路径已变化，请重新选择。")
    if (
        target.resolve(strict=True) != resolved
        or _snapshot_stat(resolved.stat()) != _snapshot_stat(path_before)
    ):
        raise OSError("文件读取期间内容或路径已变化，请重新选择。")
    return data, FileIdentity(resolved, sha256(data).hexdigest())


def file_identity(target: Path) -> FileIdentity | None:
    snapshot = _read_snapshot(target)
    return None if snapshot is None else snapshot[1]


def read_bytes_snapshot(target: Path) -> tuple[bytes, FileIdentity]:
    """Read a bounded ordinary file and bind its exact bytes to path identity."""
    snapshot = _read_snapshot(target)
    if snapshot is None:
        raise FileNotFoundError(str(target))
    return snapshot


def read_utf8_snapshot(target: Path) -> tuple[str, FileIdentity]:
    data, identity = read_bytes_snapshot(target)
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n"), identity


def write_utf8_atomically(
    target: Path, content: str, *, expected_identity: FileIdentity | None | object = _UNCONDITIONAL,
) -> FileIdentity | None:
    """提交前再次检查选定内容；进程内串行，但外部非协作写入仍有最终替换窗口。"""
    payload = content.encode("utf-8")
    guarded = expected_identity is not _UNCONDITIONAL
    if guarded and len(payload) > MAX_EDITOR_BYTES:
        raise OSError("脚本文件超过 16 MiB 限制。")
    with _write_lock:
        intended_path = target.resolve(strict=False) if guarded else None

        def check_expected() -> None:
            if guarded and (target.resolve(strict=False) != intended_path or
                            file_identity(target) != expected_identity):
                raise OSError("磁盘脚本已变化，拒绝覆盖；请重新打开或另存为。")

        check_expected()
        output = QSaveFile(str(target))
        output.setDirectWriteFallback(False)
        if not output.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(output.errorString())
        if output.write(payload) != len(payload):
            error = output.errorString()
            output.cancelWriting()
            raise OSError(error)
        try:
            check_expected()
        except (OSError, RuntimeError):
            output.cancelWriting()
            raise
        if not output.commit():
            raise OSError(output.errorString())
        if not guarded:
            return None
        # A non-cooperating external writer may still replace the file at commit.
        committed = file_identity(target)
        if (committed is None or committed.resolved_path != intended_path or
                committed.sha256 != sha256(payload).hexdigest()):
            raise OSError("保存后磁盘内容已变化，无法确认保存结果。")
        return committed
