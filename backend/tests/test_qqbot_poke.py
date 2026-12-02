import asyncio
import json
from contextlib import suppress
from unittest.mock import AsyncMock, Mock

import pytest

from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.core.service import _POKE_REPLIES, QqBotService


@pytest.mark.asyncio
async def test_poke_frame_sends_preset_reply_and_respects_cooldown(monkeypatch):
    ws = MessageWebSocketService()
    bot = QqBotService()
    bot._started = True
    bot._message_service = ws
    access = Mock()
    access.is_globally_blocked.return_value = False
    monkeypatch.setattr("app.modules.qqbot.core.service.AccessService.instance", lambda: access)
    bot.trigger_ai_reply = AsyncMock()
    ws._send_action = AsyncMock(return_value=Mock(ok=True, sent_message_id=None))
    ws.dispatcher.register("notice", bot._on_notice)
    ws._worker_task = asyncio.create_task(ws._consume_loop())
    event = {"post_type": "notice", "notice_type": "notify", "sub_type": "poke", "time": 1,
             "self_id": 100, "user_id": 200, "target_id": 100, "group_id": 300}
    try:
        await ws._on_raw(json.dumps(event))
        await ws._queue.join()
        await ws._on_raw(json.dumps(event))
        await ws._queue.join()
        assert ws._send_action.await_count == 1
        action, params = ws._send_action.await_args.args
        assert action == "send_group_msg"
        assert params["group_id"] == 300
        assert params["message"][0]["data"]["text"] in _POKE_REPLIES
        event.update(group_id=0, user_id=201)
        await ws._on_raw(json.dumps(event))
        await ws._queue.join()
        action, params = ws._send_action.await_args.args
        assert action == "send_private_msg"
        assert params["user_id"] == 201
        assert params["message"][0]["data"]["text"] in _POKE_REPLIES
        event.update(target_id=201, user_id=202)
        await ws._on_raw(json.dumps(event))
        await ws._queue.join()
        assert ws._send_action.await_count == 2
        access.is_globally_blocked.return_value = True
        event.update(target_id=100, user_id=203)
        await ws._on_raw(json.dumps(event))
        await ws._queue.join()
        assert ws._send_action.await_count == 2
        bot.trigger_ai_reply.assert_not_awaited()
    finally:
        ws._worker_task.cancel()
        with suppress(asyncio.CancelledError):
            await ws._worker_task
