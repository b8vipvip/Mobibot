"""安全加载项目包及本地项目中的视觉模板资源。"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import stat
from collections.abc import Mapping
from pathlib import Path, PureWindowsPath

_VALID_NAME = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9_-]{1,40}$")
_VALID_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
_VALID_FILENAME = re.compile(r"[\u4e00-\u9fffA-Za-z0-9_-]{1,40}\.(png|jpg|jpeg|bmp|webp)")
MAX_TEMPLATE_ASSET_BYTES = 5 * 1024 * 1024
_MAX_ASSET_BYTES = MAX_TEMPLATE_ASSET_BYTES
_MAX_ASSETS = 100
_MAX_TOTAL_BYTES = 20 * 1024 * 1024
_MAX_JSON_BYTES = 28 * 1024 * 1024
_JSON_STRUCTURE = re.compile(r'["{}\[\]]')
_MAX_JSON_DEPTH = 8


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("项目资源清单包含重复字段")
        result[key] = value
    return result


def _check_json_depth(payload: str) -> None:
    # Skip long Base64/other JSON strings with C-level search. Quoted brackets
    # and escaped quotes are data, not parser nesting.
    pos = 0
    depth = 0
    while (match := _JSON_STRUCTURE.search(payload, pos)) is not None:
        marker = match.group()
        pos = match.end()
        if marker == '"':
            while True:
                end = payload.find('"', pos)
                if end < 0:
                    return  # the JSON parser will diagnose the unfinished string
                back = end - 1
                while back >= pos and payload[back] == "\\":
                    back -= 1
                pos = end + 1
                if (end - 1 - back) % 2 == 0:
                    break
        elif marker in "[{":
            depth += 1
            if depth > _MAX_JSON_DEPTH:
                raise ValueError("项目资源清单 JSON 格式无效：嵌套超过限制")
        else:
            depth -= 1


def _reject_nonfinite(value: str) -> None:
    raise ValueError(f"项目资源清单包含非有限数值：{value}")


def _encoded_limit(byte_limit: int) -> int:
    return 4 * ((byte_limit + 2) // 3)


def _file_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_size,
        info.st_mtime_ns, info.st_ctime_ns,
    )


def load_relative_template(directory: Path, name: str) -> bytes:
    """Read one bounded ordinary template inside the selected project directory."""
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError("模板资源必须使用非空相对路径")
    relative = Path(name)
    windows = PureWindowsPath(name)
    if relative.is_absolute() or windows.drive or windows.root or ".." in relative.parts:
        raise ValueError("模板资源必须使用项目内相对路径")
    root = directory.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("模板项目目录无效")
    selected = root / relative
    resolved = selected.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("模板资源不能访问项目目录以外的文件") from exc
    path_before = resolved.lstat()
    if not stat.S_ISREG(path_before.st_mode):
        raise ValueError("模板资源不是普通文件")
    if not 0 < path_before.st_size <= MAX_TEMPLATE_ASSET_BYTES:
        raise ValueError("模板资源为空或超过 5 MiB")

    def safe_open(path: str, flags: int) -> int:
        return os.open(
            path, flags | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        )

    with open(resolved, "rb", opener=safe_open) as stream:
        before = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(before.st_mode) or before.st_size != path_before.st_size
            or os.name != "nt" and _file_identity(before) != _file_identity(path_before)
        ):
            raise ValueError("模板资源在打开时已变化")
        payload = stream.read(MAX_TEMPLATE_ASSET_BYTES + 1)
        after = os.fstat(stream.fileno())
        if (
            len(payload) != before.st_size or _file_identity(before) != _file_identity(after)
            or _file_identity(resolved.lstat()) != _file_identity(path_before)
            or selected.resolve(strict=True) != resolved or directory.resolve(strict=True) != root
        ):
            raise ValueError("模板资源在读取时已变化")
    return payload


class ProjectAssetLoader:
    """按资源文件名读取项目图片字节，供 ScriptRunner 的 asset_loader 使用。"""

    def __init__(self, assets: Mapping[str, bytes]) -> None:
        if not isinstance(assets, Mapping):
            raise TypeError("项目资源必须是文件名到 bytes 的映射")
        validated: dict[str, bytes] = {}
        seen_names: set[str] = set()
        total = 0
        for filename, content in assets.items():
            if len(validated) >= _MAX_ASSETS:
                raise ValueError("项目资源不能超过 100 项")
            if type(filename) is not str or not _VALID_FILENAME.fullmatch(filename):
                raise ValueError("项目资源必须使用安全的资源文件名")
            base = filename.rsplit(".", 1)[0]
            if base in seen_names:
                raise ValueError(f"项目资源名称重复：{base}")
            if type(content) is not bytes:
                raise TypeError(f"项目资源内容必须是不可变 bytes：{filename}")
            if not content or len(content) > _MAX_ASSET_BYTES:
                raise ValueError(f"项目资源为空或超过 5 MiB：{filename}")
            total += len(content)
            if total > _MAX_TOTAL_BYTES:
                raise ValueError("项目资源总大小不能超过 20 MiB")
            seen_names.add(base)
            validated[filename] = content
        self._assets = validated

    @classmethod
    def from_json(cls, payload: str) -> ProjectAssetLoader:
        """从 Kotlin 宿主传入的 JSON/Base64 清单构建受限资源加载器。"""
        if not isinstance(payload, str):
            raise TypeError("项目资源清单必须是 JSON 字符串")
        # Every UTF-8 code point takes at least one byte. Bound large inputs before encoding.
        if len(payload) > _MAX_JSON_BYTES:
            raise ValueError("项目资源清单超过大小限制")
        try:
            payload_bytes = len(payload.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise ValueError("项目资源清单不是有效 UTF-8 文本") from exc
        if payload_bytes > _MAX_JSON_BYTES:
            raise ValueError("项目资源清单超过大小限制")
        _check_json_depth(payload)
        try:
            items = json.loads(
                payload, object_pairs_hook=_unique_object, parse_constant=_reject_nonfinite
            )
        except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
            raise ValueError("项目资源清单 JSON 格式无效") from exc
        if not isinstance(items, list) or len(items) > _MAX_ASSETS:
            raise ValueError("项目资源清单必须是最多 100 项的数组")

        assets: dict[str, bytes] = {}
        seen_names: set[str] = set()
        total_bytes = 0
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise ValueError(f"第 {index + 1} 项项目资源格式无效")
            name = item.get("name")
            extension = item.get("extension")
            encoded = item.get("contentBase64")
            if not isinstance(name, str) or not _VALID_NAME.fullmatch(name):
                raise ValueError(f"第 {index + 1} 项项目资源名称无效")
            if not isinstance(extension, str) or extension.lower() not in _VALID_EXTENSIONS:
                raise ValueError(f"项目资源扩展名无效：{name}")
            if not isinstance(encoded, str) or not encoded:
                raise ValueError(f"项目资源 Base64 内容为空：{name}")
            filename = f"{name}{extension.lower()}"
            # The Kotlin archive and payload encoder require unique base names,
            # even when the file extensions differ.
            if name in seen_names:
                raise ValueError(f"项目资源名称重复：{name}")
            seen_names.add(name)
            # Bound allocation before decoding; padding makes the estimate
            # conservative, so still verify the exact decoded length below.
            if len(encoded) > _encoded_limit(_MAX_ASSET_BYTES):
                raise ValueError(f"项目资源为空或超过 5 MiB：{filename}")
            if len(encoded) > _encoded_limit(_MAX_TOTAL_BYTES - total_bytes):
                raise ValueError("项目资源解码后总大小不能超过 20 MiB")
            try:
                content = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValueError(f"项目资源 Base64 内容无效：{filename}") from exc
            if not content or len(content) > _MAX_ASSET_BYTES:
                raise ValueError(f"项目资源为空或超过 5 MiB：{filename}")
            total_bytes += len(content)
            if total_bytes > _MAX_TOTAL_BYTES:
                raise ValueError("项目资源解码后总大小不能超过 20 MiB")
            assets[filename] = content
        return cls(assets)

    def __len__(self) -> int:
        return len(self._assets)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._assets))

    def __call__(self, resource_name: str) -> bytes:
        """读取模板资源；仅允许文件名或 assets/<文件名>，拒绝任意路径。"""
        if not isinstance(resource_name, str) or not resource_name:
            raise ValueError("项目资源名称不能为空")
        if resource_name.startswith("assets/"):
            resource_name = resource_name[len("assets/"):]
        if (
            resource_name in {".", ".."}
            or "/" in resource_name
            or "\\" in resource_name
            or not _VALID_FILENAME.fullmatch(resource_name)
        ):
            raise ValueError("项目资源引用必须是安全的资源文件名")
        try:
            return self._assets[resource_name]
        except KeyError as exc:
            raise FileNotFoundError(f"项目中不存在模板资源：{resource_name}") from exc
