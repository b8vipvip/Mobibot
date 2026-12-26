"""模板资源库的持久化、去重和安全边界测试。"""

import hashlib
import json
import os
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


def test_duplicate_template_metadata_never_selects_or_mutates_ambiguous_asset(tmp_path):
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("original", b"image")
    metadata = library.directory / f"{asset.sha256}.json"
    original = metadata.read_text(encoding="utf-8")
    changed = original.rstrip()[:-1] + ', "name": "replacement"}'
    metadata.write_text(changed, encoding="utf-8")
    assert library.list() == []
    for action in (
        lambda: library.read(asset.sha256),
        lambda: library.rename(asset.sha256, "new"),
        lambda: library.delete(asset.sha256),
    ):
        with pytest.raises(ValueError, match="重复字段"):
            action()
    assert metadata.read_text(encoding="utf-8") == changed
    assert (library.directory / asset.file_name).read_bytes() == b"image"


def test_failed_metadata_commit_preserves_exact_orphan_for_retry(tmp_path, monkeypatch):
    library = TemplateLibrary(tmp_path / "templates")
    payload = b"retained image"
    digest = hashlib.sha256(payload).hexdigest()
    image = library.directory / f"{digest}.png"
    original = library._atomic_write

    def fail_metadata(target, data):
        if target.suffix == ".json":
            raise OSError("simulated metadata write failure")
        original(target, data)

    monkeypatch.setattr(library, "_atomic_write", fail_metadata)
    with pytest.raises(OSError, match="simulated"):
        library.add("first", payload)
    assert image.read_bytes() == payload
    assert not (library.directory / f"{digest}.json").exists()
    monkeypatch.setattr(library, "_atomic_write", original)
    recovered = library.add("retry", payload, extension=".webp")
    assert recovered.file_name == image.name
    assert library.read(digest) == payload
    assert not (library.directory / f"{digest}.webp").exists()


def test_corrupt_orphan_is_not_replaced_by_import(tmp_path):
    library = TemplateLibrary(tmp_path / "templates")
    payload = b"expected"
    digest = hashlib.sha256(payload).hexdigest()
    path = library.directory / f"{digest}.png"
    path.write_bytes(b"corrupt!")
    with pytest.raises(ValueError, match="校验失败"):
        library.add("retry", payload)
    assert path.read_bytes() == b"corrupt!"
    assert not (library.directory / f"{digest}.json").exists()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO is POSIX-specific")
def test_template_non_regular_metadata_and_payload_fail_without_blocking(tmp_path):
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("existing", b"image")
    image = library.directory / asset.file_name
    image.unlink()
    os.mkfifo(image)
    with pytest.raises(ValueError, match="无法读取"):
        library.read(asset.sha256)
    metadata = library.directory / f"{asset.sha256}.json"
    metadata.unlink()
    os.mkfifo(metadata)
    assert library.list() == []
    with pytest.raises(ValueError, match="不是普通文件"):
        library.delete(asset.sha256)


@pytest.mark.parametrize("action", ["rename", "delete"])
def test_mutation_refuses_same_size_corrupted_image_and_preserves_evidence(tmp_path, action):
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("原图", b"original")
    image = library.directory / asset.file_name
    metadata = library.directory / f"{asset.sha256}.json"
    original_metadata = metadata.read_bytes()
    image.write_bytes(b"modified")

    with pytest.raises(ValueError, match="校验失败"):
        if action == "rename":
            library.rename(asset.sha256, "新名称")
        else:
            library.delete(asset.sha256)
    assert image.read_bytes() == b"modified"
    assert metadata.read_bytes() == original_metadata


@pytest.mark.parametrize("action", ["rename", "delete"])
def test_mutation_refuses_missing_image_and_preserves_metadata(tmp_path, action):
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("原图", b"image")
    metadata = library.directory / f"{asset.sha256}.json"
    original = metadata.read_bytes()
    (library.directory / asset.file_name).unlink()
    with pytest.raises(ValueError, match="无法安全核验"):
        if action == "rename":
            library.rename(asset.sha256, "改名")
        else:
            library.delete(asset.sha256)
    assert metadata.read_bytes() == original


@pytest.mark.parametrize("action", ["rename", "delete"])
def test_mutation_refuses_observable_replacement_after_verification(tmp_path, monkeypatch, action):
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("原图", b"image")
    image = library.directory / asset.file_name
    metadata = library.directory / f"{asset.sha256}.json"
    original = metadata.read_bytes()
    verify = library._verified_payload

    def verify_then_replace(selected):
        payload = verify(selected)
        image.write_bytes(b"other")
        os.utime(image, (100, 100))
        return payload

    monkeypatch.setattr(library, "_verified_payload", verify_then_replace)
    with pytest.raises(ValueError, match="确认期间发生变化"):
        if action == "rename":
            library.rename(asset.sha256, "改名")
        else:
            library.delete(asset.sha256)
    assert image.read_bytes() == b"other"
    assert metadata.read_bytes() == original


@pytest.mark.parametrize("action", ["rename", "delete"])
def test_explicit_damaged_snapshot_allows_confirmed_mutation(tmp_path, action):
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("原图", b"original")
    image = library.directory / asset.file_name
    image.write_bytes(b"modified")
    snapshot = library.prepare_mutation(asset.sha256)
    assert snapshot.damaged
    assert snapshot.actual_sha256 == hashlib.sha256(b"modified").hexdigest()
    if action == "rename":
        assert library.rename(asset.sha256, "新名", expected=snapshot).name == "新名"
        assert image.read_bytes() == b"modified"
    else:
        assert library.delete(asset.sha256, expected=snapshot)
        assert not image.exists()
        assert library.list() == []


@pytest.mark.parametrize("action", ["rename", "delete"])
def test_explicit_snapshot_cannot_mutate_new_replacement_after_dialog(tmp_path, action):
    library = TemplateLibrary(tmp_path / "templates")
    asset = library.add("原图", b"original")
    image = library.directory / asset.file_name
    image.write_bytes(b"modified")
    snapshot = library.prepare_mutation(asset.sha256)
    image.write_bytes(b"replaced")
    os.utime(image, (100, 100))
    with pytest.raises(ValueError, match="确认期间发生变化"):
        if action == "rename":
            library.rename(asset.sha256, "新名", expected=snapshot)
        else:
            library.delete(asset.sha256, expected=snapshot)
    assert image.read_bytes() == b"replaced"
    assert library.list()[0].name == "原图"


def test_damaged_size_mismatch_remains_available_only_for_explicit_cleanup(tmp_path):
    library = TemplateLibrary(tmp_path)
    asset = library.add("原图", b"original")
    path = library.file_path(asset.sha256)
    path.write_bytes(b"x")
    assert library.list() == []
    assert library.list(include_damaged=True) == [asset]
    with pytest.raises(ValueError):
        library.read(asset.sha256)
    snapshot = library.prepare_mutation(asset.sha256)
    assert snapshot.damaged
    assert library.delete(asset.sha256, expected=snapshot)
    assert library.list(include_damaged=True) == []
