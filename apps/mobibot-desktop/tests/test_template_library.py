"""模板资源库的持久化、去重和安全边界测试。"""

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
