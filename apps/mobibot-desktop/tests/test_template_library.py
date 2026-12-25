"""模板资源库的持久化、去重和安全边界测试。"""

import hashlib
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from pathlib import Path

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


def test_delete_and_readd_do_not_remove_new_asset(tmp_path, monkeypatch) -> None:
    first = TemplateLibrary(tmp_path / "templates")
    second = TemplateLibrary(first.directory)
    asset = first.add("旧图", b"image")
    image = first.file_path(asset.sha256)
    deletion_at_image = threading.Event()
    let_delete_finish = threading.Event()
    readd_started = threading.Event()
    original_unlink = Path.unlink

    def delayed_unlink(path, *args, **kwargs):
        if path == image and threading.current_thread().name.startswith("deleting"):
            deletion_at_image.set()
            assert let_delete_finish.wait(5)
        return original_unlink(path, *args, **kwargs)

    def readd():
        readd_started.set()
        return second.add("新图", b"image")

    monkeypatch.setattr(Path, "unlink", delayed_unlink)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="deleting") as deleting:
        with ThreadPoolExecutor(max_workers=1) as adding:
            deletion = deleting.submit(first.delete, asset.sha256)
            try:
                assert deletion_at_image.wait(5)
                addition = adding.submit(readd)
                assert readd_started.wait(5)
                # A second writer must not complete while the old delete owns
                # the metadata/image transaction.
                with pytest.raises(FutureTimeoutError):
                    addition.result(timeout=0.1)
            finally:
                let_delete_finish.set()
            assert deletion.result(timeout=5)
            restored = addition.result(timeout=5)
    assert second.read(restored.sha256) == b"image"
    assert second.list() == [restored]
    assert restored.name == "新图"


def test_concurrent_import_deduplicates_without_orphaning_other_extension(
    tmp_path, monkeypatch,
) -> None:
    first = TemplateLibrary(tmp_path / "templates")
    second = TemplateLibrary(first.directory)
    image_written = threading.Event()
    allow_manifest = threading.Event()
    second_started = threading.Event()
    original_write = first._atomic_write

    def pause_after_image(target, payload):
        original_write(target, payload)
        if target.suffix == ".png":
            image_written.set()
            assert allow_manifest.wait(5)

    def import_second():
        second_started.set()
        return second.add("second", b"same", extension=".jpg")

    monkeypatch.setattr(first, "_atomic_write", pause_after_image)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(first.add, "first", b"same")
        try:
            assert image_written.wait(5)
            b = pool.submit(import_second)
            assert second_started.wait(5)
            with pytest.raises(FutureTimeoutError):
                b.result(timeout=0.1)
        finally:
            allow_manifest.set()
        first_asset = a.result(timeout=5)
        second_asset = b.result(timeout=5)
    assert first_asset == second_asset
    assert list(first.directory.glob("*.jpg")) == []
    assert first.read(first_asset.sha256) == b"same"


def test_busy_library_times_out_without_removing_lock_or_valid_asset(tmp_path) -> None:
    first = TemplateLibrary(tmp_path / "templates")
    second = TemplateLibrary(first.directory)
    asset = first.add("旧图", b"data")
    second.LOCK_TIMEOUT_SECONDS = 0.05
    with first._mutation_lock():
        with pytest.raises(OSError, match="另一操作"):
            second.delete(asset.sha256)
        assert (first.directory / ".mobibot-library.lock").exists()
        assert first.read(asset.sha256) == b"data"
    assert second.delete(asset.sha256)
    assert (first.directory / ".mobibot-library.lock").exists()


def test_os_releases_library_lock_after_owner_process_exits(tmp_path) -> None:
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("图", b"data")
    ready = tmp_path / "ready"
    child_script = """
import sys
from pathlib import Path
from mobibot_desktop.template_library import TemplateLibrary
with TemplateLibrary(sys.argv[1])._mutation_lock():
    Path(sys.argv[2]).write_text("ready")
    sys.stdin.read(1)
"""
    child = subprocess.Popen(
        [sys.executable, "-c", child_script, str(library.directory), str(ready)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 5
        while not ready.exists():
            if child.poll() is not None:
                _, error = child.communicate(timeout=5)
                pytest.fail(f"lock owner process failed: {error!r}")
            if time.monotonic() >= deadline:
                pytest.fail("lock owner process did not acquire lock")
            time.sleep(0.025)
        library.LOCK_TIMEOUT_SECONDS = 0.05
        with pytest.raises(OSError, match="另一操作"):
            library.delete(asset.sha256)
        assert library.read(asset.sha256) == b"data"
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=5)
    # Forced owner exit must release the kernel lock, not leave a permanent
    # stale lock or require deleting a file while another owner might hold it.
    assert library.delete(asset.sha256)
    assert (library.directory / ".mobibot-library.lock").exists()
