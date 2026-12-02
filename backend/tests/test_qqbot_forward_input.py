"""注入 OneBot 消息帧，经串行队列、AI 工具及 action 响应快速通道读取转发。"""

import asyncio
import json
from contextlib import suppress
from unittest.mock import AsyncMock

import pytest

from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.service import QqBotService, _BuiltinTools


@pytest.mark.parametrize("mode", ["direct", "json", "private", "followup", "followup_text", "quoted"])
async def test_forward_message_frame_reaches_real_tool_without_deadlock(monkeypatch, mode):
    bot = QqBotService()
    bot._started = True
    bot.get_ai_runtime_config = AsyncMock(return_value={"enabled": True, "context_message_count": 0})
    bot._reply = AsyncMock()
    monkeypatch.setattr(bot.plugins, "list_plugins", lambda: [])
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    transport = MessageWebSocketService()
    bot._message_service = transport
    actions, prompts, results = [], [], []
    segment = {"type": "forward", "data": {"id": "resource-abc"}}
    if mode == "json":
        segment = {"type": "json", "data": {"data": json.dumps({"app": "com.tencent.multimsg", "meta": {"detail": {"resid": "resource-abc"}}})}}

    class FakeClient:
        async def send_raw(self, payload):
            request = json.loads(payload)
            actions.append(request)
            if request["action"] == "get_msg":
                data = {"group_id": 100, "message": [segment]}
            else:
                assert request["action"] == "get_forward_msg"
                assert request["params"] == {"message_id": "resource-abc"}
                data = {"messages": [{"sender": {"nickname": "记录作者", "user_id": 222},
                                       "content": [{"type": "text", "data": {"text": "真实聊天记录内容"}}]}]}
            await transport._on_raw(json.dumps({"status": "ok", "retcode": 0, "data": data, "echo": request["echo"]}))

    transport.client = FakeClient()

    async def chat(content, **kwargs):
        prompts.append(content)
        results.append(json.loads(await _BuiltinTools(bot).get_quoted_forward()))
        return "已读到记录"

    bot.ai.chat = chat
    transport.dispatcher.register("private" if mode == "private" else "group", bot._on_message)
    frame = {"post_type": "message", "message_type": "private" if mode == "private" else "group",
             "sub_type": "friend" if mode == "private" else "normal", "message_id": 10, "time": 1000,
             "user_id": 111, "self_id": 999, "group_id": 100,
             "sender": {"user_id": 111, "nickname": "请求者"}, "raw_message": "", "message": [segment]}
    if mode == "quoted":
        frame["message"] = [{"type": "reply", "data": {"id": "42"}}, {"type": "text", "data": {"text": "读一下聊天记录"}}]
    if mode not in {"private", "followup", "followup_text"}:
        frame["message"].append({"type": "at", "data": {"qq": "999"}})
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(frame))
        await asyncio.wait_for(transport._queue.join(), timeout=5)
        if mode in {"followup", "followup_text"}:
            assert not prompts
            followup = [{"type": "at", "data": {"qq": "999"}}]
            if mode == "followup_text":
                followup.append({"type": "text", "data": {"text": "帮我总结聊天记录"}})
            await transport._on_raw(json.dumps({**frame, "message_id": 11, "message": followup}))
            await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
    assert len(prompts) == 1
    if mode != "quoted":
        assert "get_quoted_forward" in prompts[0] and "合并转发聊天记录" in prompts[0]
    if mode == "followup_text":
        assert "帮我总结聊天记录" in prompts[0]
    assert results[0]["data"]["messages"][0]["content"] == "真实聊天记录内容"
    assert len(actions) == (2 if mode == "quoted" else 1)
    bot._reply.assert_awaited_once()
