"""原始 OneBot 帧经真实消息队列与机器人处理链，验证补发 @ 的关联判定。"""

import asyncio
import base64
import io
import json
from contextlib import suppress
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.service import QqBotService


def frame(message_id, text="", *, user=111, group=100, timestamp=1000, image=False, mention=False, target=None):
    segments = [{"type": "text", "data": {"text": text}}] if text else []
    if image:
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), "blue").save(buf, format="PNG")
        segments.append({"type": "image", "data": {"file": "base64://" + base64.b64encode(buf.getvalue()).decode()}})
    if target:
        segments.append({"type": "at", "data": {"qq": str(target)}})
    if mention:
        segments.extend([{"type": "at", "data": {"qq": "999"}}, {"type": "text", "data": {"text": "  "}}])
    return {"post_type": "message", "message_type": "group", "sub_type": "normal", "time": timestamp, "message_id": message_id,
            "user_id": user, "self_id": 999, "group_id": group, "sender": {"user_id": user, "nickname": f"用户{user}"}, "message": segments, "raw_message": text}


@pytest.fixture
def bot(monkeypatch):
    service = QqBotService()
    service._started = True
    service.get_ai_runtime_config = AsyncMock(return_value={"enabled": True, "context_message_count": 0})
    service.ai.chat = AsyncMock(return_value="收到")
    service._reply = AsyncMock()
    monkeypatch.setattr(service.plugins, "list_plugins", lambda: [])
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    return service


async def deliver(bot, *frames):
    transport = MessageWebSocketService()
    transport.dispatcher.register("group", bot._on_message)
    worker = asyncio.create_task(transport._consume_loop())
    try:
        for message in frames:
            await transport._on_raw(json.dumps(message))
            await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


async def test_text_image_then_bare_at_reaches_ai_once_with_both_and_keeps_trigger_id(bot):
    source = frame(1, "这是什么意思", target=222)
    await deliver(bot, source, frame(2, image=True), frame(3, "不要拿我的话", user=333), frame(4, mention=True))
    bot.ai.chat.assert_awaited_once()
    content = bot.ai.chat.await_args.args[0]
    assert "这是什么意思" in content[0]["text"]
    assert "不要拿我的话" not in content[0]["text"]
    assert "QQ=[222]" in content[0]["text"]
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert bot._reply.await_args.args[0].message_id == 4
    assert source["message"] == frame(1, "这是什么意思", target=222)["message"]
    await deliver(bot, frame(5, mention=True))
    assert "你在吗" in bot.ai.chat.await_args.args[0]
    assert "这是什么意思" not in bot.ai.chat.await_args.args[0]


@pytest.mark.parametrize("change", [{"user": 222}, {"group": 200}, {"timestamp": 1061}, {"timestamp": 999}])
async def test_never_associates_other_user_group_expired_or_out_of_order(bot, change):
    await deliver(bot, frame(1, "不应该被关联"), frame(2, mention=True, **change))
    bot.ai.chat.assert_awaited_once()
    assert "不应该被关联" not in bot.ai.chat.await_args.args[0]
    assert "你在吗" in bot.ai.chat.await_args.args[0]


@pytest.mark.parametrize("handled", ["command", "keyword", "fallback", "explicit_at"])
async def test_handled_message_is_not_replayed(bot, handled):
    source = frame(1, "旧内容")
    if handled == "command":
        source = frame(1, "#测试")
        bot._handle_command = AsyncMock()
    elif handled == "keyword":
        bot._handle_keyword = AsyncMock(side_effect=[True, False])
    elif handled == "fallback":
        bot._handle_plugin_fallback = AsyncMock(side_effect=[True, False])
    else:
        source = frame(1, "旧内容", mention=True)
    await deliver(bot, source, frame(2, mention=True))
    assert "旧内容" not in bot.ai.chat.await_args.args[0]
    assert "你在吗" in bot.ai.chat.await_args.args[0]
    assert bot.ai.chat.await_count == (2 if handled == "explicit_at" else 1)


async def test_bounded_recent_burst_and_monotonic_expiration(bot):
    await deliver(bot, *(frame(i, f"第{i}条") for i in range(1, 5)), frame(5, mention=True))
    content = bot.ai.chat.await_args.args[0]
    assert "第1条" not in content
    assert all(f"第{i}条" in content for i in range(2, 5))
    await deliver(bot, frame(6, "过期内容"))
    key = (999, 100, 111)
    bot._pending_mentions[key] = [(stamp - 61, message) for stamp, message in bot._pending_mentions[key]]
    await deliver(bot, frame(7, mention=True))
    assert "过期内容" not in bot.ai.chat.await_args.args[0]


async def test_blacklist_still_blocks_bare_mentions(bot, monkeypatch):
    await deliver(bot, frame(1, "不要回答"))
    monkeypatch.setattr(AccessService.instance(), "is_globally_blocked", lambda **kwargs: True)
    await deliver(bot, frame(2, mention=True))
    bot.ai.chat.assert_not_awaited()
