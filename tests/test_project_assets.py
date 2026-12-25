"""项目资源加载器安全边界测试。"""

import base64
import json
import os

import pytest
from mobibot import AutomationScript, ProjectAssetLoader, ScriptRunner, ScriptStep


def _payload(
    name: str = "login_button",
    extension: str = ".png",
    content: bytes = b"png-bytes",
) -> str:
    return json.dumps(
        [
            {
                "name": name,
                "extension": extension,
                "contentBase64": base64.b64encode(content).decode("ascii"),
            }
        ]
    )


def test_project_asset_loader_reads_named_resources_and_assets_prefix() -> None:
    loader = ProjectAssetLoader.from_json(_payload())

    assert len(loader) == 1
    assert loader.names == ("login_button.png",)
    assert loader("login_button.png") == b"png-bytes"
    assert loader("assets/login_button.png") == b"png-bytes"


def test_project_asset_loader_supports_chinese_names_and_jpeg_extensions() -> None:
    loader = ProjectAssetLoader.from_json(
        _payload("登录按钮", ".jpeg", b"jpeg-data")
    )

    assert loader("登录按钮.jpeg") == b"jpeg-data"


@pytest.mark.parametrize(
    "resource_name",
    ["../login_button.png", "assets/../login_button.png", "/login_button.png",
     "assets//login_button.png", "login_button.png/extra", "login_button.PNG"],
)
def test_project_asset_loader_rejects_unsafe_resource_paths(resource_name: str) -> None:
    loader = ProjectAssetLoader.from_json(_payload())
    with pytest.raises(ValueError, match="安全的资源文件名"):
        loader(resource_name)


def test_project_asset_loader_reports_missing_resource() -> None:
    loader = ProjectAssetLoader.from_json(_payload())
    with pytest.raises(FileNotFoundError, match="不存在模板资源"):
        loader("other.png")


@pytest.mark.parametrize(
    "payload",
    [
        "{bad json",
        "{}",
        json.dumps([{"name": "../escape", "extension": ".png", "contentBase64": "eA=="}]),
        json.dumps([{"name": "icon", "extension": ".svg", "contentBase64": "eA=="}]),
        json.dumps([{"name": "icon", "extension": ".png", "contentBase64": "%%%"}]),
        json.dumps([{"name": "icon", "extension": ".png", "contentBase64": ""}]),
    ],
)
def test_project_asset_loader_rejects_invalid_manifests(payload: str) -> None:
    with pytest.raises(ValueError):
        ProjectAssetLoader.from_json(payload)


def test_project_asset_loader_rejects_duplicate_names_and_resource_limits() -> None:
    duplicate = json.dumps(
        [
            {"name": "icon", "extension": ".png", "contentBase64": "eA=="},
            {"name": "icon", "extension": ".png", "contentBase64": "eQ=="},
        ]
    )
    with pytest.raises(ValueError, match="重复"):
        ProjectAssetLoader.from_json(duplicate)

    too_many = [
        {
            "name": f"asset_{index}",
            "extension": ".png",
            "contentBase64": "eA==",
        }
        for index in range(101)
    ]
    with pytest.raises(ValueError, match="最多 100 项"):
        ProjectAssetLoader.from_json(json.dumps(too_many))

    oversized = _payload(content=b"x" * (5 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="超过 5 MiB"):
        ProjectAssetLoader.from_json(oversized)


def test_project_asset_loader_rejects_same_name_with_different_extensions() -> None:
    # Android's archive and bridge reserve names independently of extension.
    duplicate = json.dumps(
        [
            {"name": "icon", "extension": ".png", "contentBase64": "eA=="},
            {"name": "icon", "extension": ".jpeg", "contentBase64": "eQ=="},
        ]
    )
    with pytest.raises(ValueError, match="名称重复"):
        ProjectAssetLoader.from_json(duplicate)


@pytest.mark.parametrize("duplicate", [
    '"name":"other"',
    '"extension":".jpg"',
    '"contentBase64":"eQ=="',
])
def test_project_asset_loader_rejects_duplicate_object_fields(duplicate: str) -> None:
    payload = '[{"name":"icon","extension":".png","contentBase64":"eA==",' + duplicate + "}]"
    with pytest.raises(ValueError, match="重复字段"):
        ProjectAssetLoader.from_json(payload)


def test_project_asset_loader_checks_encoded_size_before_allocating(monkeypatch) -> None:
    from mobibot import project_assets

    monkeypatch.setattr(project_assets, "_MAX_ASSET_BYTES", 3)
    monkeypatch.setattr(project_assets, "_MAX_TOTAL_BYTES", 3)
    original_decode = project_assets.base64.b64decode
    calls = []

    def decode(value, **kwargs):
        calls.append(value)
        return original_decode(value, **kwargs)

    monkeypatch.setattr(project_assets.base64, "b64decode", decode)
    with pytest.raises(ValueError, match="超过 5 MiB"):
        ProjectAssetLoader.from_json(_payload(content=b"1234"))
    assert calls == []
    assert ProjectAssetLoader.from_json(_payload(content=b"123"))("login_button.png") == b"123"
    calls.clear()
    with pytest.raises(ValueError, match="超过 20 MiB"):
        ProjectAssetLoader.from_json(json.dumps([
            {"name": "one", "extension": ".png", "contentBase64": "MTIz"},
            {"name": "two", "extension": ".png", "contentBase64": "MQ=="},
        ]))
    assert calls == ["MTIz"]


def test_project_asset_loader_reports_non_utf8_payload() -> None:
    with pytest.raises(ValueError, match="不是有效 UTF-8"):
        ProjectAssetLoader.from_json("[\uD800]")


def test_project_asset_loader_can_feed_script_runner_visual_steps() -> None:
    loader = ProjectAssetLoader.from_json(_payload())
    runner = ScriptRunner(object())  # type: ignore[arg-type]
    expected_match = object()
    observed: list[bytes] = []

    def find_image(template: bytes, **kwargs):
        observed.append(template)
        return [expected_match]

    runner.automation.find_image = find_image
    script = AutomationScript(
        "项目资源找图",
        [
            ScriptStep(
                "wait_image",
                {"template": "assets/login_button.png", "timeout": 1},
            )
        ],
    )

    results = runner.run(script, asset_loader=loader)

    assert observed == [b"png-bytes"]
    assert results == [expected_match]


def test_direct_asset_loader_enforces_same_name_bytes_and_budget_contract(monkeypatch) -> None:
    from mobibot import project_assets

    monkeypatch.setattr(project_assets, "_MAX_ASSET_BYTES", 3)
    monkeypatch.setattr(project_assets, "_MAX_TOTAL_BYTES", 4)
    with pytest.raises(ValueError, match="安全的资源文件名"):
        ProjectAssetLoader({"../escape.png": b"x"})
    with pytest.raises(TypeError, match="不可变 bytes"):
        ProjectAssetLoader({"icon.png": bytearray(b"x")})
    with pytest.raises(ValueError, match="名称重复"):
        ProjectAssetLoader({"icon.png": b"x", "icon.jpg": b"y"})
    with pytest.raises(ValueError, match="超过 5 MiB"):
        ProjectAssetLoader({"icon.png": b"1234"})
    with pytest.raises(ValueError, match="超过 20 MiB"):
        ProjectAssetLoader({"one.png": b"123", "two.png": b"45"})
    with pytest.raises(ValueError, match="不能超过 100"):
        monkeypatch.setattr(project_assets, "_MAX_ASSETS", 1)
        ProjectAssetLoader({"one.png": b"x", "two.png": b"y"})

    original = {"icon.png": b"old"}
    loader = ProjectAssetLoader(original)
    original["icon.png"] = b"new"
    assert loader("icon.png") == b"old"


def test_asset_json_rejects_nonfinite_and_parser_depth_errors() -> None:
    with pytest.raises(ValueError, match="非有限数值"):
        ProjectAssetLoader.from_json('[{"name":"icon","extension":".png","contentBase64":"eA==","extra":NaN}]')
    with pytest.raises(ValueError, match="JSON 格式无效"):
        ProjectAssetLoader.from_json("[" * 3000 + "]" * 3000)

    # Quotes/brackets inside a JSON string must not count toward syntax depth.
    valid = json.dumps([{"name": "icon", "extension": ".png",
                         "contentBase64": "eA==", "extra": '"[' * 100}])
    assert ProjectAssetLoader.from_json(valid)("icon.png") == b"x"


def test_relative_template_reads_nested_selected_bytes(tmp_path):
    from mobibot.project_assets import load_relative_template

    root = tmp_path / "project"
    root.mkdir()
    folder = root / "素材"
    folder.mkdir()
    (folder / "按钮.png").write_bytes(b"template")
    assert load_relative_template(root, "素材/按钮.png") == b"template"
    for name in ("../escape.png", "/outside.png", "C:drive.png", "C:/drive.png"):
        with pytest.raises(ValueError, match="相对路径"):
            load_relative_template(root, name)


def test_relative_template_rejects_oversize_before_read_and_empty(tmp_path):
    from mobibot.project_assets import MAX_TEMPLATE_ASSET_BYTES, load_relative_template

    target = tmp_path / "large.png"
    with target.open("wb") as stream:
        stream.truncate(MAX_TEMPLATE_ASSET_BYTES + 1)
    with pytest.raises(ValueError, match="5 MiB"):
        load_relative_template(tmp_path, target.name)
    target.write_bytes(b"")
    with pytest.raises(ValueError, match="5 MiB"):
        load_relative_template(tmp_path, target.name)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO not supported")
def test_relative_template_rejects_fifo_without_opening(tmp_path):
    from mobibot.project_assets import load_relative_template

    os.mkfifo(tmp_path / "fifo.png")
    with pytest.raises(ValueError, match="不是普通文件"):
        load_relative_template(tmp_path, "fifo.png")


def test_relative_template_rejects_symlink_outside_project(tmp_path):
    from mobibot.project_assets import load_relative_template

    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "private.png"
    outside.write_bytes(b"fixture")
    try:
        (root / "alias.png").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="项目目录以外"):
        load_relative_template(root, "alias.png")


def test_relative_template_rejects_path_replacement_at_open(tmp_path, monkeypatch):
    import builtins

    from mobibot import project_assets

    target = tmp_path / "asset.png"
    target.write_bytes(b"old")
    replacement = tmp_path / "replacement.png"
    replacement.write_bytes(b"new")
    actual_open = builtins.open

    def replaced(path, *args, **kwargs):
        replacement.replace(target)
        return actual_open(path, *args, **kwargs)

    monkeypatch.setattr(project_assets, "open", replaced, raising=False)
    with pytest.raises(ValueError, match="已变化"):
        project_assets.load_relative_template(tmp_path, target.name)
