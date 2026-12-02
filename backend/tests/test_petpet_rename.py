import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from pydantic import ValidationError

from app.core.exceptions import CustomException
from app.modules.qqbot.petpet import editor
from app.modules.qqbot.petpet.schema import PetpetRenameSchema
from qq_plugins.petpet import metadata
from qq_plugins.petpet.plugin import PetpetPlugin


@pytest.fixture
def template_root(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "resolve_plugin_dir", lambda: tmp_path)
    monkeypatch.setattr(metadata, "OVERRIDES_PATH", tmp_path / "overrides.json")
    plugin_dir = tmp_path / "petpet"
    for key, alias in (("old", "旧名字"), ("other", "其他名字")):
        folder = plugin_dir / "data" / key
        folder.mkdir(parents=True)
        (folder / "data.json").write_text(json.dumps({
            "type": "IMG", "alias": [alias],
            "avatar": [{"type": "TO", "pos": [0, 0, 8, 8]}],
        }), encoding="utf-8")
        Image.new("RGBA", (10, 10), "white").save(folder / "0.png")
    (plugin_dir / "meanings.json").write_text(json.dumps({
        "old": {"meaning": "内置含义", "tags": ["标签"], "usage": "适用场景"},
    }), encoding="utf-8")
    return plugin_dir


def test_rename_preserves_frames_and_metadata_and_new_names_resolve(template_root):
    metadata.save_metadata("old", "自定义含义", ["新标签"])
    original = (template_root / "data/old/0.png").read_bytes()
    editor.rename_template(PetpetRenameSchema(template="old", key="renamed", aliases=["新名字", "新名字"]))
    assert not (template_root / "data/old").exists()
    assert (template_root / "data/renamed/0.png").read_bytes() == original
    plugin = PetpetPlugin(None, SimpleNamespace(plugin_dir=template_root))
    plugin._load_templates()
    assert plugin._key("新名字") == plugin._key("renamed") == "renamed"
    assert plugin._key("旧名字") is None and plugin._key("old") is None
    row = next(row for row in plugin.template_catalog() if row["key"] == "renamed")
    assert row["meaning"] == "自定义含义" and row["tags"] == ["新标签"]
    assert row["usage"] == "适用场景" and row["aliases"] == ["新名字"]
    assert "old" not in json.loads(metadata.OVERRIDES_PATH.read_text(encoding="utf-8"))


def test_alias_only_rename_keeps_original_identifier(template_root):
    editor.rename_template(PetpetRenameSchema(template="old", key="old", aliases=["新名字"]))
    assert (template_root / "data/old/0.png").exists()
    assert metadata.load_metadata(template_root)["old"]["meaning"] == "内置含义"


@pytest.mark.parametrize("key,aliases", [
    ("other", []), ("renamed", ["其他名字"]), ("renamed", ["other"]),
    ("fonts", []), ("con", []), ("renamed", ["含 空格"]),
])
def test_conflicts_leave_template_unchanged(template_root, key, aliases):
    source = template_root / "data/old/data.json"
    original = source.read_bytes()
    with pytest.raises(CustomException):
        editor.rename_template(PetpetRenameSchema(template="old", key=key, aliases=aliases))
    assert source.read_bytes() == original


def test_metadata_write_failure_rolls_back_directory_and_aliases(template_root, monkeypatch):
    original = (template_root / "data/old/data.json").read_bytes()

    def fail(*args):
        raise OSError("read-only metadata")

    monkeypatch.setattr(editor, "rename_metadata", fail)
    with pytest.raises(OSError):
        editor.rename_template(PetpetRenameSchema(template="old", key="renamed", aliases=["新名字"]))
    assert (template_root / "data/old/data.json").read_bytes() == original
    assert not (template_root / "data/renamed").exists()


def test_rename_rejects_paths(template_root):
    with pytest.raises(ValidationError):
        PetpetRenameSchema(template="old", key="../outside", aliases=[])
    with pytest.raises(CustomException):
        editor.rename_template(PetpetRenameSchema(template="../old", key="safe", aliases=[]))


async def test_rename_refreshes_loaded_plugin(template_root, monkeypatch):
    from app.modules.qqbot.core.service import QqBotService
    from app.modules.qqbot.petpet.controller import rename

    plugins = SimpleNamespace(get=lambda name: object(), reload_plugin=AsyncMock(return_value=True))
    monkeypatch.setattr(QqBotService, "instance", lambda: SimpleNamespace(plugins=plugins))
    response = await rename(None, PetpetRenameSchema(template="old", key="renamed", aliases=["新名字"]))
    assert response.status_code == 200
    plugins.reload_plugin.assert_awaited_once_with("petpet")
