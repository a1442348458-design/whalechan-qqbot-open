import asyncio
import json
from base64 import b64decode
from contextlib import suppress
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.modules.message.websocket.message import MessageSegment, PrivateMessage, Sender
from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import AiToolContext, reset_ai_tool_context, set_ai_tool_context
from app.modules.qqbot.core.service import QqBotService
from app.modules.qqbot.meme_archive import service as archive


@pytest.fixture
async def chat(monkeypatch, tmp_path):
    monkeypatch.setattr(archive, "ARCHIVE_DIR", tmp_path / "archive")
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    bot = QqBotService()
    bot._started = True
    bot._handle_ai_chat = AsyncMock()
    bot.join_review.try_handle_command = AsyncMock(return_value=None)
    transport = MessageWebSocketService()
    transport.send_segments = AsyncMock()
    transport.send_text = AsyncMock()
    transport.dispatcher.register("group", bot._on_message)
    transport.dispatcher.register("private", bot._on_message)
    bot._message_service = transport
    assert await bot.plugins.load_plugin_by_name("meme_archive")
    try:
        yield bot, transport
    finally:
        await bot.plugins.unload_plugin("meme_archive")


def _archive_image(color):
    output = BytesIO()
    Image.new("RGB", (4, 4), color).save(output, "GIF")
    content = output.getvalue()
    return archive.save_image(f"{color}.gif", content), content


async def _inject(transport, text, *, group=None, at=False):
    segments = [{"type": "at", "data": {"qq": "999"}}] if at else []
    segments.append({"type": "text", "data": {"text": text}})
    frame = {
        "post_type": "message",
        "message_type": "group" if group else "private",
        "sub_type": "normal" if group else "friend",
        "message_id": 10,
        "time": 1000,
        "user_id": 111,
        "self_id": 999,
        "raw_message": text,
        "sender": {"user_id": 111, "nickname": "测试用户"},
        "message": segments,
    }
    if group:
        frame["group_id"] = group
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(frame))
        await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


@pytest.mark.parametrize(
    ("text", "group", "at"),
    [("#吊图", 222, False), ("#吊图", None, False), ("给我来一张吊图吧！", 222, True), ("发张吊图", None, False)],
)
async def test_command_and_direct_request_send_one_original(chat, text, group, at, monkeypatch):
    bot, transport = chat
    first, _ = _archive_image("red")
    second, expected = _archive_image("blue")
    archive.delete_image(first.id)
    # 模拟抽中原图已被并发删除的目录，再继续抽下一张。
    (archive.ARCHIVE_DIR / first.id.hex).mkdir()
    monkeypatch.setattr(archive.random, "shuffle", lambda folders: folders.sort(key=lambda folder: folder.name == second.id.hex))

    await _inject(transport, text, group=group, at=at)

    transport.send_segments.assert_awaited_once()
    call = transport.send_segments.await_args
    (segment,) = call.args[0]
    assert segment["type"] == "image"
    assert b64decode(segment["data"]["file"].removeprefix("base64://")) == expected
    assert call.kwargs == {"group_id": group, "user_id": None if group else 111}
    transport.send_text.assert_not_awaited()
    bot._handle_ai_chat.assert_not_awaited()


async def test_empty_and_unrelated_chat(chat):
    bot, transport = chat
    await _inject(transport, "发张吊图", group=222, at=True)
    transport.send_segments.assert_not_awaited()
    assert "吊图库现在是空的" in transport.send_text.await_args.args[0]
    bot._handle_ai_chat.assert_not_awaited()

    transport.send_text.reset_mock()
    await _inject(transport, "不要发吊图", group=222, at=True)
    transport.send_text.assert_not_awaited()
    bot._handle_ai_chat.assert_awaited_once()


async def test_ai_tool_uses_archive_in_source_chat(chat):
    bot, transport = chat
    _, expected = _archive_image("green")
    _, name, handler, _ = bot.plugins.collect_enabled_tools()[0]
    assert name == "send_random_meme"
    text = "可以找张吊图给我看看吗"
    message = PrivateMessage(
        message_id=10,
        time=1000,
        user_id=111,
        self_id=999,
        raw_message=text,
        message=[MessageSegment("text", {"text": text})],
        sender=Sender(111, "测试用户"),
    )
    token = set_ai_tool_context(AiToolContext(host=bot, message=message, conversation_key="private:111"))
    try:
        assert await handler() == "已发送一张随机吊图。"
    finally:
        reset_ai_tool_context(token)
    call = transport.send_segments.await_args
    (segment,) = call.args[0]
    assert b64decode(segment["data"]["file"].removeprefix("base64://")) == expected
    assert call.kwargs == {"group_id": None, "user_id": 111}
