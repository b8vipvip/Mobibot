"""模板资源库的持久化、去重和安全边界测试。"""

import hashlib
import json

import pytest

from mobibot_desktop.template_library import TemplateLibrary


def test_template_library_adds_lists_reads_and_deletes_assets(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    payload = b"\x89PNG\r\n\x1a\nsample-template"

    asset = library.add("登录按钮", payload, extension=".png")

    assert asset.name == "登录按钮"
    assert asset.sha256
    assert asset.file_name == f"{asset.sha256}.png"
    assert library.read(asset.sha256) == payload
    assert library.file_path(asset.sha256).read_bytes() == payload
    assert library.list() == [asset]
    assert library.delete(asset.sha256)
    assert library.list() == []


def test_template_library_deduplicates_identical_content(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    payload = b"same image content"

    first = library.add("模板一", payload, extension=".png")
    duplicate = library.add("模板二", payload, extension=".jpg")

    assert duplicate == first
    assert len(library.list()) == 1


def test_template_library_renames_without_changing_content_hash(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("旧名称", b"image bytes")
    renamed = library.rename(asset.sha256, "新名称")

    assert renamed.sha256 == asset.sha256
    assert renamed.name == "新名称"
    assert library.read(asset.sha256) == b"image bytes"
    assert library.list() == [renamed]


@pytest.mark.parametrize("name", ["../escape", "a/b", "has space", "", "x" * 41])
def test_template_library_rejects_unsafe_names(tmp_path, name: str) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    with pytest.raises(ValueError):
        library.add(name, b"image")


@pytest.mark.parametrize("extension", [".exe", ".svg", "../png"])
def test_template_library_rejects_unsupported_extensions(tmp_path, extension: str) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    with pytest.raises(ValueError):
        library.add("模板", b"image", extension=extension)


def test_template_library_rejects_empty_and_oversized_payloads(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    with pytest.raises(ValueError, match="不能为空"):
        library.add("空模板", b"")
    with pytest.raises(ValueError, match="5 MiB"):
        library.add("超大模板", b"x" * (library.MAX_TEMPLATE_BYTES + 1))


def test_template_library_detects_modified_asset_content(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("完整性检查", b"original")
    library.file_path(asset.sha256).write_bytes(b"tampered")

    with pytest.raises(ValueError, match="校验失败"):
        library.read(asset.sha256)


def test_file_path_and_dedup_refuse_equal_length_corrupted_bytes(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("原图", b"original")
    path = library.file_path(asset.sha256)
    path.write_bytes(b"modified")

    with pytest.raises(ValueError, match="校验失败"):
        library.file_path(asset.sha256)
    with pytest.raises(ValueError, match="校验失败"):
        library.add("再次添加", b"original")


def test_bad_metadata_is_skipped_without_hiding_valid_assets(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("有效", b"good")
    broken_digest = hashlib.sha256(b"broken").hexdigest()
    bad_path = library.directory / f"{broken_digest}.json"
    bad_path.write_text(json.dumps({
        "version": 1,
        "name": 123,
        "sha256": broken_digest,
        "file_name": f"{broken_digest}.png",
        "size_bytes": 6,
        "created_at": 1,
    }), encoding="utf-8")
    huge_digest = hashlib.sha256(b"huge").hexdigest()
    (library.directory / f"{huge_digest}.json").write_bytes(
        b"x" * (library.MAX_METADATA_BYTES + 1)
    )
    assert library.list() == [asset]


def test_internal_asset_alias_cannot_replace_another_template(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    first = library.add("原图", b"original")
    original = library.file_path(first.sha256)
    digest = hashlib.sha256(b"other image").hexdigest()
    alias = library.directory / f"{digest}.png"
    try:
        alias.symlink_to(original)
    except OSError as error:
        pytest.skip(f"当前测试环境无法创建符号链接: {error}")
    with pytest.raises(ValueError, match="别名"):
        library.add("另一张图", b"other image")
    assert original.read_bytes() == b"original"
    assert alias.is_symlink()


def test_metadata_alias_is_never_read_or_renamed(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("模板", b"data")
    metadata = library.directory / f"{asset.sha256}.json"
    original = metadata.with_suffix(".bak")
    metadata.rename(original)
    before = original.read_bytes()
    try:
        metadata.symlink_to(original)
    except OSError as error:
        pytest.skip(f"当前测试环境无法创建符号链接: {error}")
    assert library.list() == []
    with pytest.raises(ValueError, match="别名"):
        library.rename(asset.sha256, "禁止替换")
    assert original.read_bytes() == before
    assert metadata.is_symlink()
