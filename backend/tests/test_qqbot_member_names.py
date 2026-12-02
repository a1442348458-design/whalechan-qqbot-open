"""名字目标解析与真实消息消费期间成员查询的回归；不连接 QQ、不发送真实消息。"""

import asyncio
import json
from contextlib import suppress
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.modules.message.websocket.message import GroupMessage, MessageSegment, Sender
from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import AiToolContext, reset_ai_tool_context, set_ai_tool_context
from app.modules.qqbot.core.service import QqBotService
from app.modules.qqbot.petpet.service import renderer

MEMBERS = [
    {"user_id": 111, "nickname": "用户A", "card": "A"},
    {"user_id": 222, "nickname": "小明", "card": "B"},
    {"user_id": 333, "nickname": "大明", "card": "管理员小明"},
]


def message(text):
    msg = GroupMessage(
        message_id=10,
        time=0,
        user_id=111,
        self_id=999,
        raw_message=text,
        message=[MessageSegment("at", {"qq": "999"}), MessageSegment("text", {"text": text})],
        sender=Sender(user_id=111, nickname="用户A"),
        group_id=100,
        group_name="测试群",
    )
    return msg


@pytest.mark.parametrize("name,expected", [("B", [222]), (" Ｂ ", [222]), ("小明", [222]), ("管理员小明", [333]), ("管理员", [333]), ("明", []), ("不存在", [])])
async def test_card_nickname_and_exact_priority(name, expected):
    core = QqBotService()
    core._message_service = SimpleNamespace(get_group_member_list=AsyncMock(return_value=MEMBERS))
    assert [row["user_id"] for row in await core.find_group_members(100, name)] == expected
    core._message_service.get_group_member_list.assert_awaited_once_with(100)


@pytest.mark.parametrize(
    ("name", "mentions", "expected", "send_image"),
    [("", ["222"], 222, True), ("B", [], 222, True), ("小明", [], 222, False),
     ("重名", [], None, True), ("不存在", [], None, True), ("", ["222", "333"], None, True),
     ("", ["all"], None, True), ("", [], None, True)],
)
async def test_avatar_tool_targets_current_message_or_group(name, mentions, expected, send_image):
    core = QqBotService()
    members = [*MEMBERS, {"user_id": 444, "card": "重名"}, {"user_id": 555, "nickname": "重名"}]
    core._message_service = SimpleNamespace(get_group_member_list=AsyncMock(return_value=members), send_segments=AsyncMock())
    msg = message("获取头像")
    msg.message.extend(MessageSegment("at", {"qq": qq}) for qq in mentions)
    tool = next(tool for tool in core.ai._build_tools() if tool.name == "get_user_avatar")
    token = set_ai_tool_context(AiToolContext(host=core, message=msg))
    try:
        result = await tool.ainvoke({"name": name, "send_image": send_image})
    finally:
        reset_ai_tool_context(token)
    if name:
        core._message_service.get_group_member_list.assert_awaited_once_with(100)
    else:
        core._message_service.get_group_member_list.assert_not_awaited()
    if expected:
        data = json.loads(result)["data"]
        assert data["user_id"] == str(expected)
        assert data["avatar_url"] == f"https://q1.qlogo.cn/g?b=qq&nk={expected}&s=640"
    if expected and send_image:
        core._message_service.send_segments.assert_awaited_once_with(
            [{"type": "reply", "data": {"id": "10"}}, {"type": "image", "data": {"file": data["avatar_url"]}}],
            group_id=100, user_id=None,
        )
    else:
        core._message_service.send_segments.assert_not_awaited()


@pytest.mark.parametrize("text", ["做一张让B滚的表情包", "给我做一张让B滚的表情包", "给B做个滚的表情包", "做一张B滚的表情包", "帮我做一张B滚的表情包"])
@pytest.mark.parametrize("model_qq", [0, 111])
async def test_explicit_name_in_message_overrides_default_or_wrong_sender(text, model_qq):
    core = QqBotService()
    core._message_service = SimpleNamespace(get_group_member_list=AsyncMock(return_value=MEMBERS))
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (20, 20), "blue"))
    plugin._render = lambda *args: b"image"
    core.send_segments = AsyncMock()
    token = set_ai_tool_context(AiToolContext(host=core, message=message(text)))
    try:
        result = await plugin.tool_generate("roll", qq=model_qq)
    finally:
        reset_ai_tool_context(token)
    assert "目标 QQ=222" in result
    plugin._fetch_avatar.assert_awaited_once_with(222)
    core.send_segments.assert_awaited_once()


@pytest.mark.parametrize("failure", ["duplicate", "missing", "offline"])
async def test_unknown_ambiguous_or_failed_lookup_never_sends_sender_image(failure):
    core = QqBotService()
    members = [*MEMBERS, {"user_id": 444, "nickname": "B", "card": "另一位"}] if failure == "duplicate" else []
    core._message_service = SimpleNamespace(get_group_member_list=AsyncMock(return_value=members, side_effect=RuntimeError("offline") if failure == "offline" else None))
    core.send_segments = AsyncMock()
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock()
    token = set_ai_tool_context(AiToolContext(host=core, message=message("做一张让B滚的表情包")))
    try:
        result = await plugin.tool_generate("roll", target_name="B")
    finally:
        reset_ai_tool_context(token)
    assert ("多位群友" if failure == "duplicate" else "未找到" if failure == "missing" else "查询群成员失败") in result
    plugin._fetch_avatar.assert_not_awaited()
    core.send_segments.assert_not_awaited()


async def test_named_target_param_preserves_dual_avatar_bot_initiator():
    core = QqBotService()
    core._message_service = SimpleNamespace(get_group_member_list=AsyncMock(return_value=MEMBERS))
    core.send_segments = AsyncMock()
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (20, 20), "blue"))
    plugin._render = lambda *args: b"image"
    token = set_ai_tool_context(AiToolContext(host=core, message=message("和小明亲亲")))
    try:
        result = await plugin.tool_generate("kiss", target_name="小明")
    finally:
        reset_ai_tool_context(token)
    assert "目标 QQ=222" in result and "发起者 QQ=999" in result
    assert [call.args[0] for call in plugin._fetch_avatar.await_args_list] == [222, 999]


async def test_explicit_current_recipient_overrides_wrong_model_name():
    core = QqBotService()
    core._message_service = SimpleNamespace(get_group_member_list=AsyncMock(return_value=MEMBERS))
    core.send_segments = AsyncMock()
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (20, 20), "blue"))
    plugin._render = lambda *args: b"image"
    token = set_ai_tool_context(AiToolContext(host=core, message=message("做一张让B滚的表情包")))
    try:
        await plugin.tool_generate("roll", target_name="A")
    finally:
        reset_ai_tool_context(token)
    plugin._fetch_avatar.assert_awaited_once_with(222)


def test_picture_adjectives_are_not_interpreted_as_names():
    plugin = renderer()
    ctx = AiToolContext(host=None, message=message("做一张可爱的摸头表情包"))
    assert plugin._target_name_in_message(ctx, "petpet") == ""


async def test_name_lookup_action_response_during_real_message_dispatch(monkeypatch):
    core = QqBotService()
    core._started = True
    core.get_ai_runtime_config = AsyncMock(return_value={"enabled": True})
    core.send_segments = AsyncMock()
    monkeypatch.setattr(core.plugins, "list_plugins", lambda: [])
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    transport = MessageWebSocketService()
    core._message_service = transport
    actions = []

    async def send_raw(raw):
        request = json.loads(raw)
        actions.append(request)
        # 真正走 action echo 快速通道，不能等业务队列里的处理器先退出。
        await transport._on_raw(json.dumps({"status": "ok", "retcode": 0, "data": MEMBERS, "echo": request["echo"]}))

    transport.client = SimpleNamespace(send_raw=send_raw)
    plugin = renderer()
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (20, 20), "blue"))
    plugin._render = lambda *args: b"image"

    async def chat(content, **kwargs):
        assert "做一张让B滚的表情包" in content
        await plugin.tool_generate("roll", qq=0)
        return ""

    core.ai.chat = chat
    transport.dispatcher.register("group", core._on_message)
    frame = {
        "post_type": "message",
        "message_type": "group",
        "sub_type": "normal",
        "time": 0,
        "message_id": 10,
        "user_id": 111,
        "self_id": 999,
        "group_id": 100,
        "sender": {"user_id": 111, "nickname": "用户A"},
        "raw_message": "做一张让B滚的表情包",
        "message": [
            {"type": "at", "data": {"qq": "999"}},
            {"type": "text", "data": {"text": "做一张让B滚的表情包"}},
        ],
    }
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(frame))
        await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
    assert len(actions) == 1 and actions[0]["action"] == "get_group_member_list"
    assert actions[0]["params"] == {"group_id": 100}
    assert not transport._pending
    plugin._fetch_avatar.assert_awaited_once_with(222)
    core.send_segments.assert_awaited_once()
