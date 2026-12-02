"""制作页导入→框选→真实渲染→保存→插件读取，不依赖网络。"""

import base64
import io
import json

import pytest
from PIL import Image
from pydantic import ValidationError

from app.core.exceptions import CustomException
from app.modules.qqbot.petpet import editor
from app.modules.qqbot.petpet.schema import PetpetEditorSchema
from app.modules.qqbot.petpet.service import data_url


def image_bytes(color="white", format="PNG"):
    buf = io.BytesIO()
    Image.new("RGBA", (40, 30), color).save(buf, format=format)
    return buf.getvalue()


def draft(**kwargs):
    return PetpetEditorSchema(key="custom_test", frames=[{"image": data_url(image_bytes(), "image/png"), "box": [5, 6, 12, 10]}], **kwargs)


def test_static_preview_and_save_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "resolve_plugin_dir", lambda: tmp_path)
    avatar = data_url(image_bytes("blue"), "image/png")
    value = draft(avatar=avatar)
    result = editor.preview_draft(value)
    with Image.open(io.BytesIO(base64.b64decode(result["data_url"].split(",")[1]))) as image:
        assert image.getpixel((10, 10)) == (0, 0, 255, 255)
        assert image.getpixel((0, 0)) == (255, 255, 255, 255)
    editor.save_draft(value)
    config = json.loads((tmp_path / "petpet/data/custom_test/data.json").read_text())
    assert config["avatar"][0]["pos"] == [[5, 6, 12, 10]]
    assert config["type"] == "IMG"
    with pytest.raises(CustomException):
        editor.save_draft(value)
    assert (tmp_path / "petpet/data/custom_test/0.png").exists()


def test_gif_split_and_render_with_hidden_frame():
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, format="GIF", save_all=True, append_images=[Image.new("RGB", (40, 30), "red")], duration=[60, 140], loop=0)
    split = editor.split_image(buf.getvalue())
    assert split["delay"] == 100
    assert split["delays"] == [60, 140]
    split["frames"][0]["box"] = [2, 3, 10, 10]
    value = PetpetEditorSchema(key="animated", frames=split["frames"], delay=120, avatar=data_url(image_bytes("blue"), "image/png"))
    result = editor.preview_draft(value)
    with Image.open(io.BytesIO(base64.b64decode(result["data_url"].split(",")[1]))) as image:
        assert image.n_frames == 2
        assert image.info["duration"] == 120
        assert image.convert("RGB").getpixel((5, 5)) == (0, 0, 255)
        image.seek(1)
        assert image.convert("RGB").getpixel((5, 5)) == (255, 0, 0)


def test_reject_bad_inputs_and_leave_no_template(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "resolve_plugin_dir", lambda: tmp_path)
    with pytest.raises(ValidationError):
        PetpetEditorSchema(key="../escape", frames=[])
    with pytest.raises(CustomException):
        editor.split_image(b"invalid")
    value = draft()
    value.frames[0].box = (30, 0, 30, 10)
    with pytest.raises(CustomException):
        editor.save_draft(value)
    assert not (tmp_path / "petpet/data/custom_test").exists()
    value = draft()
    value.frames[0].image = "broken"
    with pytest.raises(CustomException):
        editor.preview_draft(value)


def test_alias_collision_preserves_original(tmp_path, monkeypatch):
    monkeypatch.setattr(editor, "resolve_plugin_dir", lambda: tmp_path)
    editor.save_draft(draft(aliases=["拍拍"]))
    value = draft(aliases=[" 拍拍 "])
    value.key = "another"
    with pytest.raises(CustomException):
        editor.save_draft(value)
    assert not (tmp_path / "petpet/data/another").exists()


@pytest.mark.parametrize("roles", [["FROM", "TO"], ["TO", "FROM"], ["FROM"]])
def test_explicit_roles_preview_save_and_reload(tmp_path, monkeypatch, roles):
    from types import SimpleNamespace

    from qq_plugins.petpet.plugin import PetpetPlugin

    monkeypatch.setattr(editor, "resolve_plugin_dir", lambda: tmp_path)
    value = PetpetEditorSchema(
        key="role_test", slots=[{"role": role} for role in roles],
        frames=[{"image": data_url(image_bytes(), "image/png"), "boxes": [[index * 20, 0, 20, 20] for index in range(len(roles))]}],
        avatar=data_url(image_bytes("blue"), "image/png"),
        from_avatar=data_url(image_bytes("red"), "image/png"),
    )
    result = editor.preview_draft(value)
    with Image.open(io.BytesIO(base64.b64decode(result["data_url"].split(",")[1]))) as image:
        for index, role in enumerate(roles):
            assert image.getpixel((index * 20 + 5, 5)) == ((255, 0, 0, 255) if role == "FROM" else (0, 0, 255, 255))
    editor.save_draft(value)
    plugin = PetpetPlugin(None, SimpleNamespace(plugin_dir=tmp_path / "petpet"))
    plugin._load_templates()
    assert [slot["type"] for slot in plugin._templates["role_test"]["avatar"]] == roles
    assert plugin.template_catalog()[0]["avatar_roles"] == roles


def test_reject_inconsistent_slot_count():
    value = PetpetEditorSchema(key="invalid", slots=[{"role": "FROM"}, {"role": "TO"}], frames=[{"image": data_url(image_bytes(), "image/png"), "boxes": [[0, 0, 10, 10]]}])
    with pytest.raises(CustomException):
        editor.preview_draft(value)


@pytest.mark.asyncio
@pytest.mark.parametrize("via_ai", [False, True])
async def test_explicit_single_from_fetches_initiator(tmp_path, via_ai):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.modules.qqbot.core.base import reset_ai_tool_context, set_ai_tool_context
    from qq_plugins.petpet.plugin import PetpetPlugin

    folder = tmp_path / "data" / "single_from"
    folder.mkdir(parents=True)
    value = PetpetEditorSchema(key="single_from", slots=[{"role": "FROM"}], frames=[{"image": data_url(image_bytes(), "image/png"), "boxes": [[0, 0, 20, 20]]}])
    editor.write_draft(folder, value)
    plugin = PetpetPlugin(None, SimpleNamespace(plugin_dir=tmp_path))
    plugin._load_templates()
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (40, 30), "red"))
    ctx = SimpleNamespace(user_id=111, sender_nickname="发起者", group_name="群", reply=AsyncMock(), reply_segments=AsyncMock(), message=SimpleNamespace(self_id=999, message=[], plain_text=""))
    if via_ai:
        token = set_ai_tool_context(ctx)
        try:
            await plugin.tool_generate("single_from", qq=222, from_qq=111)
        finally:
            reset_ai_tool_context(token)
    else:
        await plugin._run_with_key(ctx, "single_from", ["222"])
    assert [call.args[0] for call in plugin._fetch_avatar.await_args_list] == [222, 111]
    ctx.reply_segments.assert_awaited_once()
