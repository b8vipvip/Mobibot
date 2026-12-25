"""桌面端找图模板资源库：按内容哈希去重并原子持久化。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_VALID_NAME = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9_-]{1,40}$")
_ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}


@dataclass(frozen=True, slots=True)
class TemplateAsset:
    """资源库中的一张模板图片。"""

    name: str
    sha256: str
    file_name: str
    size_bytes: int
    created_at: int


class TemplateLibrary:
    """本地模板图片库；文件名由 SHA-256 决定，避免路径注入和内容重复。"""

    MAX_TEMPLATE_BYTES = 5 * 1024 * 1024
    MAX_METADATA_BYTES = 64 * 1024
    LOCK_TIMEOUT_SECONDS = 2.0

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        if not self.directory.is_dir():
            raise OSError("模板资源库路径不是目录")

    @staticmethod
    def _validate_name(name: str) -> str:
        if not isinstance(name, str):
            raise ValueError("模板名称必须为文本")
        normalized = name.strip()
        if not _VALID_NAME.fullmatch(normalized):
            raise ValueError("模板名称只能包含中文、英文、数字、下划线或连字符，长度 1～40 个字符")
        return normalized

    @staticmethod
    def _validate_extension(extension: str) -> str:
        if not isinstance(extension, str):
            raise ValueError("模板扩展名必须为文本")
        normalized = extension.lower()
        if normalized == ".jpeg":
            normalized = ".jpg"
        if normalized not in _ALLOWED_EXTENSIONS:
            raise ValueError("仅支持 PNG、JPG、BMP 或 WEBP 模板图片")
        return normalized

    def _asset_path(self, sha256: str, extension: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{64}", sha256):
            raise ValueError("模板资源哈希格式无效")
        return self._managed_child(f"{sha256}{extension}")

    def _metadata_path(self, sha256: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{64}", sha256):
            raise ValueError("模板资源哈希格式无效")
        return self._managed_child(f"{sha256}.json")

    def _managed_child(self, name: str) -> Path:
        expected = self.directory / name
        try:
            if expected.is_symlink() or expected.resolve() != expected:
                raise ValueError("无效的模板资源路径或别名")
        except (OSError, RuntimeError) as error:
            raise ValueError("无法解析模板资源路径") from error
        return expected

    def _atomic_write(self, target: Path, payload: bytes) -> None:
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=self.directory, prefix=".mobibot-", suffix=".tmp", delete=False
            ) as stream:
                temporary = stream.name
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)

    @contextmanager
    def _mutation_lock(self) -> Iterator[None]:
        """Serialize metadata/image mutations across workbench processes.

        Keep the same lock file for all callers; the OS releases the handle
        on process exit. A timeout never removes another owner's lock.
        """
        path = self._managed_child(".mobibot-library.lock")
        with path.open("a+b") as stream:
            deadline = time.monotonic() + self.LOCK_TIMEOUT_SECONDS
            def acquire() -> None:
                if os.name == "nt":
                    import msvcrt

                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release() -> None:
                if os.name == "nt":
                    import msvcrt

                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

            while True:
                try:
                    acquire()
                    break
                except OSError as error:
                    if time.monotonic() >= deadline:
                        raise OSError("模板资源库正被另一操作使用，请稍后重试") from error
                    time.sleep(0.025)
            try:
                yield
            finally:
                release()

    def add(
        self,
        name: str,
        payload: bytes,
        *,
        extension: str = ".png",
    ) -> TemplateAsset:
        with self._mutation_lock():
            return self._add_locked(name, payload, extension)

    def _add_locked(self, name: str, payload: bytes, extension: str) -> TemplateAsset:
        safe_name = self._validate_name(name)
        safe_extension = self._validate_extension(extension)
        if not isinstance(payload, bytes) or not payload:
            raise ValueError("模板图片不能为空")
        if len(payload) > self.MAX_TEMPLATE_BYTES:
            raise ValueError("模板图片不能超过 5 MiB")
        digest = hashlib.sha256(payload).hexdigest()
        metadata_path = self._metadata_path(digest)
        if metadata_path.is_file():
            asset = self._read_metadata(metadata_path)
            self._verified_payload(asset)
            return asset

        target = self._asset_path(digest, safe_extension)
        self._atomic_write(target, payload)
        asset = TemplateAsset(
            name=safe_name,
            sha256=digest,
            file_name=target.name,
            size_bytes=len(payload),
            created_at=int(time.time()),
        )
        try:
            self._atomic_write(
                metadata_path,
                json.dumps(
                    {
                        "version": 1,
                        "name": asset.name,
                        "sha256": asset.sha256,
                        "file_name": asset.file_name,
                        "size_bytes": asset.size_bytes,
                        "created_at": asset.created_at,
                    },
                    ensure_ascii=False,
                    indent=2,
                ).encode("utf-8") + b"\n",
            )
        except OSError:
            target.unlink(missing_ok=True)
            raise
        return asset

    def _read_metadata(self, path: Path) -> TemplateAsset:
        try:
            expected = self._managed_child(path.name)
            if expected != path:
                raise ValueError("无效的模板资源元数据路径")
            with path.open("rb") as stream:
                raw = stream.read(self.MAX_METADATA_BYTES + 1)
            if len(raw) > self.MAX_METADATA_BYTES:
                raise ValueError("模板资源元数据超过大小限制")
            payload = json.loads(raw.decode("utf-8"))
            if (
                not isinstance(payload, dict)
                or type(payload.get("version")) is not int
                or payload.get("version") != 1
            ):
                raise ValueError("不支持的模板资源元数据版本")
            digest = payload.get("sha256")
            name = self._validate_name(payload.get("name", ""))
            file_name = payload.get("file_name")
            size = payload.get("size_bytes")
            created = payload.get("created_at")
            if (
                not isinstance(digest, str)
                or not re.fullmatch(r"[a-f0-9]{64}", digest)
                or path.stem != digest
                or not isinstance(file_name, str)
                or Path(file_name).name != file_name
                or not isinstance(size, int)
                or isinstance(size, bool)
                or not 1 <= size <= self.MAX_TEMPLATE_BYTES
                or not isinstance(created, int)
                or isinstance(created, bool)
                or created < 0
            ):
                raise ValueError("模板资源元数据字段无效")
            extension = Path(file_name).suffix.lower()
            self._validate_extension(extension)
            expected_name = f"{digest}{extension}"
            if file_name != expected_name:
                raise ValueError("模板资源文件名与哈希不匹配")
            return TemplateAsset(name, digest, file_name, size, created)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"读取模板资源元数据失败：{exc}") from exc

    def list(self) -> list[TemplateAsset]:
        assets: list[TemplateAsset] = []
        for metadata_path in self.directory.glob("*.json"):
            try:
                asset = self._read_metadata(metadata_path)
                image_path = self._asset_path(asset.sha256, Path(asset.file_name).suffix)
                if image_path.is_file() and image_path.stat().st_size == asset.size_bytes:
                    assets.append(asset)
            except (OSError, ValueError):
                continue
        return sorted(assets, key=lambda asset: (asset.name.casefold(), asset.sha256))

    def file_path(self, sha256: str) -> Path:
        """返回已校验元数据对应的资源路径。"""
        asset = self._read_metadata(self._metadata_path(sha256))
        path = self._asset_path(asset.sha256, Path(asset.file_name).suffix)
        self._verified_payload(asset)
        return path

    def read(self, sha256: str) -> bytes:
        asset = self._read_metadata(self._metadata_path(sha256))
        return self._verified_payload(asset)

    def _verified_payload(self, asset: TemplateAsset) -> bytes:
        path = self._asset_path(asset.sha256, Path(asset.file_name).suffix)
        try:
            with path.open("rb") as stream:
                payload = stream.read(asset.size_bytes + 1)
        except OSError as error:
            raise ValueError("模板资源文件不存在或无法读取") from error
        if len(payload) != asset.size_bytes or hashlib.sha256(payload).hexdigest() != asset.sha256:
            raise ValueError("模板资源文件校验失败，内容可能已损坏")
        return payload

    def rename(self, sha256: str, name: str) -> TemplateAsset:
        with self._mutation_lock():
            return self._rename_locked(sha256, name)

    def _rename_locked(self, sha256: str, name: str) -> TemplateAsset:
        asset = self._read_metadata(self._metadata_path(sha256))
        safe_name = self._validate_name(name)
        updated = TemplateAsset(
            safe_name, asset.sha256, asset.file_name, asset.size_bytes, asset.created_at
        )
        self._atomic_write(
            self._metadata_path(sha256),
            json.dumps(
                {
                    "version": 1,
                    "name": updated.name,
                    "sha256": updated.sha256,
                    "file_name": updated.file_name,
                    "size_bytes": updated.size_bytes,
                    "created_at": updated.created_at,
                },
                ensure_ascii=False,
                indent=2,
            ).encode("utf-8") + b"\n",
        )
        return updated

    def delete(self, sha256: str) -> bool:
        with self._mutation_lock():
            return self._delete_locked(sha256)

    def _delete_locked(self, sha256: str) -> bool:
        asset = self._read_metadata(self._metadata_path(sha256))
        metadata = self._metadata_path(sha256)
        image = self._asset_path(asset.sha256, Path(asset.file_name).suffix)
        metadata.unlink(missing_ok=True)
        image.unlink(missing_ok=True)
        return True
