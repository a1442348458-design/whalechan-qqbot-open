"""头像目标、上游 rotate/origin 语义及后台本地合成回归；不访问 QQ CDN。"""

import asyncio
import base64
import io
import json
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image, ImageDraw, ImageSequence

from app.core.exceptions import CustomException
from app.modules.message.websocket.message import MessageSegment
from app.modules.qqbot.core.base import reset_ai_tool_context, set_ai_tool_context
from app.modules.qqbot.petpet.service import MAX_AVATAR_BYTES, catalog, decode_avatar, render_preview, renderer, save_meaning
from qq_plugins.petpet import metadata
from qq_plugins.petpet.plugin import PetpetPlugin, _paste


@pytest.fixture(autouse=True)
def isolated_meanings(tmp_path, monkeypatch):
    monkeypatch.setattr(metadata, "OVERRIDES_PATH", tmp_path / "petpet" / "meanings.json")


def context(mentions):
    return SimpleNamespace(
        message=SimpleNamespace(self_id=999, message=[MessageSegment("at", {"qq": str(qq)}) for qq in mentions]),
        user_id=111,
        sender_nickname="发送者",
        group_name="测试群",
        reply=AsyncMock(),
        reply_segments=AsyncMock(),
    )


@pytest.mark.parametrize(
    ("mentions", "args", "expected"),
    [
        ([999, 222], [], 222),
        ([222, 999], [], 222),
        ([999], [], 111),
        ([999], ["333"], 333),
        ([], ["自己"], 111),
        ([], ["333"], 333),
        (["all", 222], ["333"], 222),
        ([], [], 111),
        ([999], ["999"], 999),
    ],
)
def test_target_skips_bot_callout(mentions, args, expected):
    assert PetpetPlugin._resolve_target(context(mentions), args) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("via_ai", [False, True])
async def test_command_and_ai_use_mentioned_target_without_fetching_sender(via_ai):
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (32, 32), "blue"))
    plugin._render = lambda key, from_img, to_img, texts, names: b"rendered"
    ctx = context([999, 222])
    if via_ai:
        token = set_ai_tool_context(ctx)
        try:
            assert "已发送" in await plugin.tool_generate("滚", qq=999)
        finally:
            reset_ai_tool_context(token)
    else:
        await plugin._run_with_key(ctx, "roll", [])
    plugin._fetch_avatar.assert_awaited_once_with(222)
    assert ctx.reply_segments.await_args.args[0][0]["data"]["file"].startswith("base64://")


@pytest.mark.asyncio
@pytest.mark.parametrize("mentions, expected_source, expected_target", [([], 999, 111), ([999], 999, 111), ([222], 111, 222)])
async def test_fencing_command_uses_distinct_participants(mentions, expected_source, expected_target):
    plugin = renderer()
    source = Image.new("RGBA", (32, 32), "red")
    target = Image.new("RGBA", (32, 32), "blue")
    plugin._fetch_avatar = AsyncMock(side_effect=lambda qq: source if qq == expected_source else target)
    rendered = []
    plugin._render = lambda key, from_img, to_img, texts, names: rendered.append((from_img, to_img, names)) or b"rendered"
    await plugin._run_with_key(context(mentions), "fencing", [])
    assert [call.args[0] for call in plugin._fetch_avatar.await_args_list] == [expected_target, expected_source]
    assert rendered[0][:2] == (source, target)
    assert rendered[0][2]["to"] == ("发送者" if expected_target == 111 else str(expected_target))


@pytest.mark.parametrize("kind", ["TO", "FROM"])
def test_single_slot_always_target_and_two_slots_keep_roles(tmp_path, kind):
    template_dir = tmp_path / "sample"
    template_dir.mkdir()
    Image.new("RGBA", (40, 20)).save(template_dir / "0.png")
    plugin = PetpetPlugin(None, SimpleNamespace(plugin_dir=tmp_path))
    plugin._data = tmp_path
    plugin._templates = {"sample": {"avatar": [{"type": kind, "pos": [0, 0, 20, 20]}]}}
    source, target = Image.new("RGBA", (20, 20), "red"), Image.new("RGBA", (20, 20), "blue")
    result = Image.open(io.BytesIO(plugin._render("sample", source, target, [], {})))
    assert result.getpixel((10, 10)) == (0, 0, 255, 255)
    plugin._templates["sample"]["avatar"] = [{"type": "FROM", "pos": [0, 0, 20, 20]}, {"type": "TO", "pos": [20, 0, 20, 20]}]
    result = Image.open(io.BytesIO(plugin._render("sample", source, target, [], {})))
    assert result.getpixel((10, 10)) == (255, 0, 0, 255)
    assert result.getpixel((30, 10)) == (0, 0, 255, 255)


def test_rotation_clockwise_center_pivot_and_still_images():
    avatar = Image.new("RGBA", (20, 20))
    ImageDraw.Draw(avatar).rectangle((14, 8, 18, 12), fill="red")
    cfg = {"pos": [[30, 30, 20, 20]] * 4, "rotate": True, "origin": "CENTER"}
    images = [PetpetPlugin._apply_avatar(Image.new("RGBA", (80, 80)), cfg, i, True, avatar, avatar) for i in range(4)]
    centers = []
    for frame in images:
        points = [(x, y) for y in range(80) for x in range(80) if frame.getpixel((x, y))[3] > 128]
        centers.append((sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points)))
    assert centers == [(46, 40), (39, 46), (33, 39), (40, 33)]
    still = PetpetPlugin._apply_avatar(Image.new("RGBA", (80, 80)), cfg, 1, False, avatar, avatar)
    assert still.tobytes() == images[0].tobytes()
    # 固定角度同样遵循顺时针；默认锚点为左上角。
    top_left = PetpetPlugin._apply_avatar(Image.new("RGBA", (80, 80)), {"pos": [30, 30, 20, 20], "angle": 90}, 0, False, avatar, avatar)
    assert top_left.getpixel((19, 46))[0] == 255


def test_alpha_and_mixed_layer_order(tmp_path):
    translucent = Image.new("RGBA", (10, 10), (255, 0, 0, 128))
    assert _paste(Image.new("RGBA", (10, 10)), translucent, (0, 0)).getpixel((5, 5))[3] == 128
    folder = tmp_path / "layers"
    folder.mkdir()
    Image.new("RGBA", (20, 20)).save(folder / "0.png")
    plugin = PetpetPlugin(None, SimpleNamespace(plugin_dir=tmp_path))
    plugin._data = tmp_path
    plugin._templates = {
        "layers": {
            "avatar": [
                {"type": "TO", "pos": [0, 0, 20, 20], "avatarOnTop": True},
                {"type": "FROM", "pos": [0, 0, 20, 20], "avatarOnTop": False},
            ]
        }
    }
    result = Image.open(io.BytesIO(plugin._render("layers", Image.new("RGBA", (20, 20), "red"), Image.new("RGBA", (20, 20), "blue"), [], {})))
    assert result.getpixel((10, 10)) == (0, 0, 255, 255)


def test_local_catalog_and_real_roll_animation():
    data = catalog()
    assert any(row["key"] == "roll" and row["avatar_count"] == 1 for row in data["templates"])
    assert data["avatars"]["from"] != data["avatars"]["to"]
    output = render_preview("滚", None, None, "", "发起者", "目标")
    image = Image.open(io.BytesIO(base64.b64decode(output["data_url"].split(",", 1)[1])))
    assert image.format == "GIF" and image.n_frames == 8 and image.info["loop"] == 0
    assert len({frame.convert("RGBA").tobytes() for frame in ImageSequence.Iterator(image)}) == 8


@pytest.mark.parametrize("content", [b"", b"<html>not an avatar</html>", b"x" * (MAX_AVATAR_BYTES + 1)], ids=["empty", "corrupt", "oversized"])
def test_invalid_avatars_are_rejected(content):
    with pytest.raises(CustomException):
        decode_avatar(content)


def test_unknown_template_rejected():
    with pytest.raises(CustomException):
        render_preview("../roll", None, None, "", "", "")


def test_authenticated_preview_api_and_menu(test_client, auth_headers):
    assert test_client.get("/qqbot/petpet/templates").status_code == 401
    response = test_client.get("/qqbot/petpet/templates", headers=auth_headers)
    assert response.status_code == 200 and response.json()["data"]["avatars"]["to"].startswith("data:image/webp;base64,")
    response = test_client.post("/qqbot/petpet/render", headers=auth_headers, data={"template": "roll"})
    assert response.status_code == 200 and response.json()["data"]["filename"] == "petpet-roll.gif"
    response = test_client.post("/qqbot/petpet/render", headers=auth_headers, data={"template": "roll"}, files={"to_avatar": ("bad.png", b"bad", "image/png")})
    assert response.status_code == 400
    response = test_client.post("/qqbot/petpet/render", headers=auth_headers, data={"template": "../roll"})
    assert response.status_code == 400
    seed = json.loads((Path(__file__).parents[1] / "sql" / "sys_menu.json").read_text(encoding="utf-8"))
    parent = next(row for row in seed if row["route_path"] == "/qqbot")
    assert any(row["component_path"] == "module_qqbot/petpet/index" for row in parent["children"])
    response = test_client.post("/qqbot/petpet/meaning", headers=auth_headers, json={"template": "roll", "meaning": "玩笑推滚", "tags": ["推滚"]})
    assert response.status_code == 200
    response = test_client.get("/qqbot/petpet/templates", headers=auth_headers)
    assert next(row for row in response.json()["data"]["templates"] if row["key"] == "roll")["meaning"] == "玩笑推滚"
    assert test_client.post("/qqbot/petpet/meaning", headers=auth_headers, json={"template": "roll", "meaning": "   "}).status_code == 400


async def test_meanings_search_pagination_and_live_edit():
    plugin = renderer()
    all_items = plugin.template_catalog()
    assert len(all_items) == 119 and all(item["meaning"] and item["usage"] and item["tags"] for item in all_items)
    assert next(item for item in all_items if item["key"] == "leg")["avatar_roles"] == ["TO"]
    found = json.loads(await plugin.tool_list_templates(keyword="安慰"))
    assert {"petpet", "twist"} <= {row["key"] for row in found["templates"]}
    keys = []
    for page in range(1, 7):
        keys.extend(row["key"] for row in json.loads(await plugin.tool_list_templates(page=page))["templates"])
    assert len(keys) == len(set(keys)) == len(all_items) and "worship" in keys
    save_meaning("滚", "专属语义：赶走瞌睡虫", ["醒醒", "醒醒", "  提神  "], "工作犯困时，玩笑地推一下提神")
    result = json.loads(await plugin.tool_list_templates(keyword="提神"))
    assert [row["key"] for row in result["templates"]] == ["roll"]
    assert result["templates"][0]["tags"] == ["醒醒", "提神"]
    assert "工作犯困" in result["templates"][0]["usage"]
    assert next(row for row in renderer().template_catalog() if row["key"] == "roll")["meaning"] == "专属语义：赶走瞌睡虫"
    with pytest.raises(CustomException):
        save_meaning("../roll", "不应写入", [])


@pytest.mark.parametrize("mentions,qq,expected", [([999], 999, 111), ([], 999, 111), ([999, 222], 999, 222), ([999], 333, 333)])
async def test_ai_never_uses_bot_as_target(mentions, qq, expected):
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (20, 20), "blue"))
    plugin._render = lambda *args: b"image"
    token = set_ai_tool_context(context(mentions))
    try:
        result = await plugin.tool_generate("摸头", qq=qq)
    finally:
        reset_ai_tool_context(token)
    plugin._fetch_avatar.assert_awaited_once_with(expected)
    assert f"目标 QQ={expected}" in result


@pytest.mark.parametrize("source", [0, 111])
async def test_dual_avatar_separates_initiator_and_target(source):
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock(side_effect=lambda qq: Image.new("RGBA", (20, 20), "blue" if qq == 222 else "red"))
    calls = []
    plugin._render = lambda key, initiator, target, *args: calls.append((initiator.getpixel((0, 0)), target.getpixel((0, 0)))) or b"image"
    token = set_ai_tool_context(context([999, 222]))
    try:
        await plugin.tool_generate("亲", qq=999, from_qq=source)
    finally:
        reset_ai_tool_context(token)
    assert [call.args[0] for call in plugin._fetch_avatar.await_args_list] == [222, source or 999]
    assert calls == [((255, 0, 0, 255), (0, 0, 255, 255))]


async def test_message_frame_passes_real_mentions_to_prompt_and_tool(monkeypatch):
    from app.modules.message.websocket.service import MessageWebSocketService
    from app.modules.qqbot.access.service import AccessService
    from app.modules.qqbot.core.service import QqBotService

    service = QqBotService()
    service._started = True
    service.get_ai_runtime_config = AsyncMock(return_value={"enabled": True, "context_message_count": 0})
    service.send_segments = AsyncMock()
    monkeypatch.setattr(service.plugins, "list_plugins", lambda: [])
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (20, 20), "blue"))
    plugin._render = lambda *args: b"image"
    prompts = []

    async def chat(content, **kwargs):
        prompts.append(content)
        await plugin.tool_generate("摸头", qq=999)
        return ""

    service.ai.chat = chat
    transport = MessageWebSocketService()
    transport.dispatcher.register("group", service._on_message)
    frame = {
        "post_type": "message",
        "message_type": "group",
        "sub_type": "normal",
        "time": 0,
        "message_id": 10,
        "user_id": 111,
        "self_id": 999,
        "group_id": 100,
        "sender": {"user_id": 111, "nickname": "测试者"},
        "message": [
            {"type": "at", "data": {"qq": "999"}},
            {"type": "at", "data": {"qq": "222"}},
            {"type": "text", "data": {"text": "给他摸摸头"}},
        ],
        "raw_message": "给他摸摸头",
    }
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(frame))
        await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
    assert len(prompts) == 1
    assert "发言者 QQ=111" in prompts[0] and "机器人 QQ=999" in prompts[0] and "QQ=[222]" in prompts[0]
    plugin._fetch_avatar.assert_awaited_once_with(222)
    service.send_segments.assert_awaited_once()


def test_agent_rebuilds_for_tool_description_schema_and_hot_reload(monkeypatch):
    from app.modules.qqbot.core import ai_chat

    class Plugin:
        async def greet(self, name: str = "") -> str:
            return name

    instance = Plugin()
    spec = SimpleNamespace(description="旧描述")
    plugin = SimpleNamespace(meta=SimpleNamespace(name="petpet"), display_title="Petpet")

    def provider():
        return [(plugin, "greet", instance.greet, spec)]

    chat = ai_chat.QqBotAiChat(tool_provider=provider, config_provider=AsyncMock())
    monkeypatch.setattr(chat, "_build_llm", lambda config: object())
    builds = []
    monkeypatch.setattr(ai_chat, "create_agent", lambda *args, **kwargs: builds.append(object()) or builds[-1])
    first = chat._get_agent({})
    assert chat._get_agent({}) is first
    spec.description = "新描述，明确头像参数"
    second = chat._get_agent({})
    assert second is not first
    instance = Plugin()
    assert chat._get_agent({}) is not second
    assert len(builds) == 3


async def test_real_hot_loaded_tool_schema_and_help_name():
    from app.modules.qqbot.core.service import QqBotService

    core = QqBotService()
    try:
        assert await core.plugins.load_plugin_by_name("petpet")
        assert core.plugins.get("petpet").display_title == "头像表情包"
        tools = {tool.name: tool for tool in core.ai._build_tools()}
        generate = tools["generate_petpet"]
        assert generate.args["qq"]["default"] == 0
        assert "目标" in generate.args["qq"]["description"]
        assert generate.args["from_qq"]["default"] == 0
        assert "机器人" in generate.args["from_qq"]["description"]
        assert {"keyword", "page"} <= set(tools["list_petpet_templates"].args)
    finally:
        await core.plugins.unload_plugin("petpet")
