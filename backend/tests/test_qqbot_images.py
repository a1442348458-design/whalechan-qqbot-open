"""图片从 OneBot 帧进入 AI 的回归测试，不连接 QQ 或真实模型服务。"""

import asyncio
import base64
import json
from contextlib import suppress
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from PIL import Image

from app.modules.message.websocket.message import MessageSegment
from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core import image_input
from app.modules.qqbot.core.base import PluginContext, PluginMeta
from app.modules.qqbot.core.service import QqBotService
from qq_plugins.ai_auto_reply.plugin import AiAutoReplyPlugin


def image_bytes():
    output = BytesIO()
    Image.new("RGB", (32, 24), "blue").save(output, format="PNG")
    return output.getvalue()


@pytest.mark.parametrize(("kind", "at_bot", "caption", "probability", "triggered"), [
    ("private", False, "", 0, True),
    ("group", True, "", 0, True),
    ("group", True, "图片里是什么？", 0, True),
    ("group", False, "", 0, False),
    ("group", False, "", 1, True),
])
async def test_image_frame_reaches_agent(tmp_path, monkeypatch, kind, at_bot, caption, probability, triggered):
    service = QqBotService()
    service._started = True
    service.get_ai_runtime_config = AsyncMock(return_value={"enabled": True, "api_key": "test", "model": "test", "tools_enabled": False, "auto_reply_probability": probability})
    service.ai._config_provider = service.get_ai_runtime_config
    agent = SimpleNamespace(ainvoke=AsyncMock(return_value={"messages": [AIMessage(content="一张蓝色图片")]}))
    monkeypatch.setattr(service.ai, "_get_agent", lambda _: agent)
    service._reply = AsyncMock()
    plugin = AiAutoReplyPlugin(PluginMeta(name="ai_auto_reply"), PluginContext(host=service, plugin_dir=tmp_path, plugin_name="ai_auto_reply"))
    monkeypatch.setattr(service.plugins, "list_plugins", lambda: [SimpleNamespace(enabled=True, meta=plugin.meta, instance=plugin)])
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    downloads = []

    def download(request):
        downloads.append(request)
        return httpx.Response(200, content=image_bytes())

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(download), **kwargs))
    segments = [{"type": "image", "data": {"url": "https://multimedia.nt.qq.com.cn/a"}}]
    if caption:
        segments.insert(0, {"type": "text", "data": {"text": caption}})
    if at_bot:
        segments.insert(0, {"type": "at", "data": {"qq": "2"}})
    frame = {"post_type": "message", "message_type": kind, "sub_type": "normal" if kind == "group" else "friend", "time": 0, "message_id": 10, "user_id": 1, "self_id": 2, "group_id": 100, "sender": {"user_id": 1, "nickname": "测试者"}, "message": segments, "raw_message": caption}
    transport = MessageWebSocketService()
    transport.dispatcher.register(kind, service._on_message)
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(frame))
        await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
    assert agent.ainvoke.await_count == int(triggered)
    assert len(downloads) == int(triggered)
    assert service._reply.await_count == int(triggered)
    if triggered:
        message = agent.ainvoke.call_args.args[0]["messages"][0]
        assert isinstance(message, HumanMessage)
        assert "测试者(1)" in message.content[0]["text"]
        assert (caption or ("[图片]" if probability else "请看看这张图片。")) in message.content[0]["text"]
        image_url = message.content[1]["image_url"]["url"]
        with Image.open(BytesIO(base64.b64decode(image_url.split(",", 1)[1]))) as decoded:
            assert decoded.size == (32, 24) and decoded.format == "JPEG"


@pytest.mark.parametrize("failure", ["untrusted", "redirect", "oversized", "corrupt", "timeout"])
async def test_unreadable_image_is_explicit_and_does_not_drop_other_images(monkeypatch, failure):
    requests = []

    def download(request):
        requests.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("timeout")
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/private"})
        return httpx.Response(200, content=b"x" * (image_input.MAX_IMAGE_BYTES + 1) if failure == "oversized" else b"not an image")

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(download), **kwargs))
    blocks = await image_input.prepare_image_content([
        MessageSegment(type="image", data={"url": "http://127.0.0.1/private" if failure == "untrusted" else "https://gchat.qpic.cn/a"}),
        MessageSegment(type="image", data={"file": "base64://" + base64.b64encode(image_bytes()).decode()}),
    ])
    assert "第 1 张图片读取失败" in blocks[0]["text"]
    assert blocks[1]["type"] == "image_url"
    assert len(requests) == int(failure != "untrusted")


async def test_limits_and_file_url_fallback(monkeypatch):
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=image_bytes())), **kwargs))
    segments = [MessageSegment(type="image", data={"file": "https://gchat.qpic.cn/a"})] * (image_input.MAX_IMAGES + 1)
    blocks = await image_input.prepare_image_content(segments)
    assert len([block for block in blocks if block["type"] == "image_url"]) == image_input.MAX_IMAGES
    assert "其余图片未读取" in blocks[-1]["text"]
    assert await image_input.prepare_image_content([MessageSegment(type="text", data={"text": "你好"})]) == []


async def test_multimodal_content_survives_tool_state_retry():
    service = QqBotService()
    content = [{"type": "text", "text": "看看图片"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,aW1hZ2U="}}]
    agent = SimpleNamespace(ainvoke=AsyncMock(side_effect=[RuntimeError("Error code: 400 insufficient tool messages following tool_calls"), {"messages": [AIMessage(content="看到了")]}]))
    result = await service.ai._chat_with_retry(agent, content, "private:1", 10)
    assert result["messages"][-1].content == "看到了"
    assert agent.ainvoke.await_count == 2
    assert all(call.args[0]["messages"][0].content == content for call in agent.ainvoke.call_args_list)
