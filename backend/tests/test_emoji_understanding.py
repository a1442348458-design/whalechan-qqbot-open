"""明确请求授权、视觉语义入库、待确认隔离以及精确选图的完整回归。"""

import asyncio
import io
import json
from contextlib import suppress
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from PIL import Image

from app.modules.message.websocket.message import GroupMessage, MessageSegment, Sender
from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import AiToolContext, PluginContext, PluginMeta, reset_ai_tool_context, set_ai_tool_context
from app.modules.qqbot.core.service import QqBotService
from app.modules.qqbot.emoji import recognition
from app.modules.qqbot.emoji.service import EmojiService
from qq_plugins.ai_emoji.plugin import AiEmojiPlugin
from qq_plugins.ai_emoji_collect.plugin import AiEmojiCollectPlugin, is_collection_request

DETAILS = {"meaning": "阴阳怪气地夸奖", "description": "角色冷笑着竖起拇指", "ocr": "你真棒", "tone": "反讽",
           "usage": "熟人互怼、吐槽离谱操作", "avoid": "真诚夸奖、安慰受伤的人", "tags": ["反讽", "吐槽"], "confidence": 0.95, "is_emoji": True}


def image_bytes():
    output = io.BytesIO()
    Image.new("RGB", (20, 20), "blue").save(output, format="PNG")
    return output.getvalue()


def message(text="", at=True, *, image=True, group=100, user=111, message_id=1, reply=None):
    segments = [MessageSegment("text", {"text": text})]
    if at:
        segments.append(MessageSegment("at", {"qq": "999"}))
    if image:
        segments.append(MessageSegment("image", {"url": "https://gchat.qpic.cn/test.png", "sub_type": 1, "summary": "真诚夸奖"}))
    if reply:
        segments.append(MessageSegment("reply", {"id": str(reply)}))
    return GroupMessage(message_id=message_id, time=1000, user_id=user, self_id=999, raw_message=text, message=segments, sender=Sender(user_id=user), group_id=group)


@pytest.fixture
def setup_gallery(tmp_path, monkeypatch):
    service = EmojiService()
    monkeypatch.setattr(EmojiService, "_plugin_dir", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(EmojiService, "_instance", service)
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    host = SimpleNamespace(get_ai_runtime_config=AsyncMock(return_value={"enabled": True, "model": "test", "api_key": "test"}), send_text=AsyncMock())
    plugin = AiEmojiCollectPlugin(PluginMeta(name="ai_emoji_collect"), PluginContext(host=host, plugin_dir=tmp_path, plugin_name="ai_emoji_collect"))
    model = SimpleNamespace(ainvoke=AsyncMock(return_value=SimpleNamespace(content=json.dumps(DETAILS))))
    monkeypatch.setattr(recognition, "build_chat_model", lambda *args, **kwargs: model)
    requests = []
    client = httpx.AsyncClient
    def download(request):
        requests.append(str(request.url))
        return httpx.Response(200, content=image_bytes())
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(download), **kwargs))
    return plugin, host, service, model, requests


@pytest.mark.parametrize(("text", "at", "allowed"), [
    ("", True, False), ("看看这个表情", True, False), ("收藏这个表情包", False, False),
    ("别收藏这个表情包", True, False), ("不要加入这个表情包", True, False),
    ("你觉得收藏表情包这个功能怎么样", True, False), ("他说收藏这个表情包", True, False),
    ("收藏这个表情包是什么意思", True, False), ("收藏这个表情包的功能怎么实现", True, False),
    ("加入黑名单", True, False), ("保存聊天记录", True, False), ("加入这个群", True, False),
    ("收藏这个表情包", True, True), ("帮我加入这个表情包", True, True),
    ("把这个表情包存起来", True, True), ("这个表情收藏一下", True, True),
    ("你把这张图片保存一下", True, True), ("收藏一下", True, True),
])
def test_explicit_human_request_gate(text, at, allowed):
    assert is_collection_request(message(text, at)) is allowed


@pytest.mark.parametrize("allowed", [False, True])
async def test_raw_frames_reach_real_tool_with_hard_authorization(setup_gallery, allowed):
    collector, host, service, model, requests = setup_gallery
    bot = QqBotService()
    bot._started = True
    bot.get_ai_runtime_config = host.get_ai_runtime_config
    bot._reply = AsyncMock()
    bot.send_text = AsyncMock()
    bot.plugins.list_plugins = lambda: [SimpleNamespace(enabled=True, instance=collector, meta=collector.meta)]
    results = []
    async def chat(*args, **kwargs):
        results.append(await collector.collect_emoji())
        return "处理完成"
    bot.ai.chat = chat
    incoming = message("收藏这个表情包" if allowed else "看看这张图")
    transport = MessageWebSocketService()
    transport.dispatcher.register("group", bot._on_message)
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(incoming.to_dict()))
        await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
    assert len(requests) == 1 + int(allowed)  # 普通看图一次；明确收藏时工具再下载原图入库。
    assert model.ainvoke.await_count == int(allowed)
    rows = (await service.list_emojis())["emojis"]
    assert len(rows) == int(allowed)
    if allowed:
        assert rows[0]["tone"] == "反讽" and rows[0]["status"] == "ready"
        assert rows[0]["meaning"] != "真诚夸奖"
        assert "已收藏" in results[0]


async def test_recent_request_reply_scope_dedup_and_pending_isolation(setup_gallery):
    collector, host, service, model, requests = setup_gallery
    source = message(at=False, user=222, message_id=10)
    await collector.on_message(SimpleNamespace(message=source, message_id=10, user_id=222, group_id=100, is_group=True))
    requester = message("收藏这个表情包", image=False, message_id=11)
    token = set_ai_tool_context(AiToolContext(host=host, message=requester))
    try:
        assert json.loads(await collector.list_recent_images()) == []
        requester.message.append(MessageSegment("reply", {"id": "10"}))
        assert len(json.loads(await collector.list_recent_images())) == 1
        model.ainvoke.return_value = SimpleNamespace(content=json.dumps({**DETAILS, "confidence": 0.4}))
        assert "待确认" in await collector.collect_emoji("10:1")
        assert "待确认" in await collector.collect_emoji("10:1")
        model.ainvoke.assert_awaited_once()
        sender = AiEmojiPlugin(PluginMeta(name="ai_emoji"), PluginContext(host=host, plugin_dir=service._plugin_dir(), plugin_name="ai_emoji"))
        assert sender._load_emojis() == []
        row = (await service.list_emojis(status="pending"))["emojis"][0]
        await service.save_config(row["file"], row["meaning"], row["tags"], {"status": "ready"})
        found = json.loads(await sender.tool_search_emoji("熟人互怼吐槽"))["candidates"]
        assert found[0]["image_id"] == row["file"] and found[0]["avoid"] == DETAILS["avoid"]
        assert "不在可用图库" in await sender.tool_send_emoji(image_id="../escape")
        host.send_segments = AsyncMock()
        assert "已发送" in await sender.tool_send_emoji(image_id=row["file"])
        host.send_segments.assert_awaited_once()
    finally:
        reset_ai_tool_context(token)


async def test_visual_schema_gif_sampling_failure_and_reanalysis(setup_gallery):
    collector, host, service, model, _ = setup_gallery
    gif = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(gif, format="GIF", save_all=True, append_images=[Image.new("RGB", (20, 20), "blue"), Image.new("RGB", (20, 20), "green")])
    assert len(recognition.vision_frames(gif.getvalue())) == 3
    with pytest.raises(OSError):
        recognition.vision_frames(b"broken")
    name = await service.collect_image(image_bytes(), "群友表情", [], group_id=100, user_id=111)
    details = await service.reanalyze(name, await host.get_ai_runtime_config())
    assert details["status"] == "ready" and details["usage"] == DETAILS["usage"]
    model.ainvoke.return_value = SimpleNamespace(content="not json")
    with pytest.raises(ValueError):
        await service.reanalyze(name, await host.get_ai_runtime_config())
    assert (await service.list_emojis())["emojis"][0]["status"] == "ready"


async def test_collection_candidates_are_bound_to_request_and_do_not_guess(setup_gallery):
    collector, host, service, model, requests = setup_gallery
    source = message(at=False, message_id=10)
    ctx = AiToolContext(host=host, message=source)
    await collector.on_message(ctx)
    requester = message("收藏这个表情包", image=False, message_id=11)
    token = set_ai_tool_context(AiToolContext(host=host, message=requester))
    try:
        assert len(json.loads(await collector.list_recent_images())) == 1
        assert "已收藏" in await collector.collect_emoji()
        assert "已收藏" in await collector.collect_emoji()
        model.ainvoke.assert_awaited_once()
        assert len((await service.list_emojis())["emojis"]) == 1
        requester.group_id = 200
        assert json.loads(await collector.list_recent_images()) == []
        requester.group_id = 100
        for item in collector._recent.values():
            item["seen_at"] -= 61
        assert json.loads(await collector.list_recent_images()) == []
        assert len(requests) == 2
    finally:
        reset_ai_tool_context(token)


async def test_quoted_old_image_is_read_back_and_collected(setup_gallery):
    """引用很早以前发的图（超出近期候选窗口）也能收藏：按消息 ID 取回原图。"""
    collector, host, service, model, requests = setup_gallery
    host.read_conversation_data = AsyncMock(return_value={
        "message_id": 88, "group_id": 100, "user_id": 222, "message_type": "group",
        "message": [{"type": "image", "data": {"url": "https://gchat.qpic.cn/old.png", "summary": "", "sub_type": 0}}],
    })
    requester = message("把这个加入表情包", image=False, message_id=99, reply=88)
    token = set_ai_tool_context(AiToolContext(host=host, message=requester))
    try:
        assert json.loads(await collector.list_recent_images()) == [{"image_id": "88:0", "sender": 222, "summary": ""}]
        assert "已收藏" in await collector.collect_emoji("88:0")
    finally:
        reset_ai_tool_context(token)
    host.read_conversation_data.assert_any_await("get_msg", {"message_id": 88})
    assert model.ainvoke.await_count == 1
    assert len((await service.list_emojis())["emojis"]) == 1


async def test_quoted_image_from_other_group_is_rejected(setup_gallery):
    collector, host, _, model, _ = setup_gallery
    host.read_conversation_data = AsyncMock(return_value={
        "message_id": 88, "group_id": 200, "user_id": 222,
        "message": [{"type": "image", "data": {"url": "https://gchat.qpic.cn/other-group.png"}}],
    })
    requester = message("把这个加入表情包", image=False, message_id=99, reply=88)
    token = set_ai_tool_context(AiToolContext(host=host, message=requester))
    try:
        assert json.loads(await collector.list_recent_images()) == []
        assert "不在当前会话" in await collector.collect_emoji("88:0")
    finally:
        reset_ai_tool_context(token)
    model.ainvoke.assert_not_awaited()


async def test_multiple_pictures_require_explicit_plural_request(setup_gallery):
    collector, host, _, model, requests = setup_gallery
    source = message("收藏这个表情包")
    source.message.append(MessageSegment("image", {"url": "https://gchat.qpic.cn/other.png"}))
    ctx = AiToolContext(host=host, message=source)
    await collector.on_message(ctx)
    token = set_ai_tool_context(ctx)
    try:
        assert "多张候选" in await collector.collect_emoji("1:2")
        model.ainvoke.assert_not_awaited()
        assert not requests
    finally:
        reset_ai_tool_context(token)


async def test_near_duplicate_is_pending_and_reanalysis_preserves_disabled(setup_gallery):
    _, host, service, _, _ = setup_gallery
    name = await service.collect_image(image_bytes(), "旧图", [], group_id=100, user_id=111)
    await service.reanalyze(name, await host.get_ai_runtime_config())
    content = io.BytesIO()
    Image.new("RGB", (20, 20), (0, 0, 254)).save(content, format="PNG")
    details = await service.analyze_content(content.getvalue(), await host.get_ai_runtime_config())
    assert details["status"] == "pending" and details["duplicate_of"] == name
    await service.save_config(name, "不可用", [], {"enabled": False, "status": "ready"})
    result = await service.reanalyze(name, await host.get_ai_runtime_config())
    assert result["enabled"] is False


@pytest.mark.parametrize("recognition_fails", [False, True])
async def test_uploaded_image_is_recognized_or_remains_pending(setup_gallery, monkeypatch, recognition_fails):
    from fastapi import UploadFile

    from app.modules.qqbot.emoji.controller import upload_emoji_controller

    _, host, service, model, _ = setup_gallery
    if recognition_fails:
        model.ainvoke.side_effect = ValueError("vision unavailable")
    monkeypatch.setattr(QqBotService, "instance", classmethod(lambda cls: host))
    response = await upload_emoji_controller(None, UploadFile(file=io.BytesIO(image_bytes()), filename="uploaded.png"))
    result = json.loads(response.body)
    assert result["data"]["file"] == "uploaded.png"
    row = (await service.list_emojis())["emojis"][0]
    assert row["status"] == ("pending" if recognition_fails else "ready")
    if recognition_fails:
        assert "失败" in result["msg"]
    else:
        assert row["usage"] == DETAILS["usage"] and row["tone"] == DETAILS["tone"]
