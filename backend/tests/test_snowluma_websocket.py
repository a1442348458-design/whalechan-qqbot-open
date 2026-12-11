"""本地模拟 SnowLuma 的 OneBot Universal WS，不使用真实账号或外部服务。"""

import asyncio
import json
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit

import pytest
from websockets.asyncio.server import ServerConnection, serve

from app.config.setting import settings
from app.modules.message.websocket.message import GroupMessage, PrivateMessage
from app.modules.message.websocket.service import MessageWebSocketService


@pytest.mark.parametrize("message_type", ["private", "group"])
async def test_snowluma_forward_websocket_round_trip(monkeypatch, message_type: str) -> None:
    token = "local-test+/="
    target_key = "group_id" if message_type == "group" else "user_id"
    group_id, user_id, bot_id = 20001, 10002, 10001
    target_id = group_id if message_type == "group" else user_id
    event = {
        "time": 1700000000,
        "self_id": bot_id,
        "post_type": "message",
        "message_type": message_type,
        "message_id": 42,
        "user_id": user_id,
        "sender": {"user_id": user_id, "nickname": "Tester"},
        "message": [{"type": "text", "data": {"text": "ping"}}],
    }
    if message_type == "group":
        event["group_id"] = group_id
        event["message"].insert(0, {"type": "at", "data": {"qq": str(bot_id)}})

    def check_handshake(connection, request):
        url = urlsplit(request.path)
        if url.path != "/":
            return connection.respond(HTTPStatus.NOT_FOUND, "Wrong WebSocket path")
        if parse_qs(url.query).get("access_token") != [token]:
            return connection.respond(HTTPStatus.UNAUTHORIZED, "Wrong access token")
        return None

    actions: asyncio.Queue[dict] = asyncio.Queue()

    async def onebot_server(connection: ServerConnection) -> None:
        await connection.send(json.dumps(event))
        action = json.loads(await connection.recv())
        await connection.send(json.dumps({"status": "ok", "retcode": 0, "data": {"message_id": 43}, "echo": action["echo"]}))
        actions.put_nowait(action)
        await connection.wait_closed()

    service = MessageWebSocketService()
    handled: asyncio.Queue[tuple[GroupMessage | PrivateMessage, int | None]] = asyncio.Queue()

    async def reply(message: GroupMessage | PrivateMessage) -> None:
        target = {"group_id": message.group_id} if isinstance(message, GroupMessage) else {"user_id": message.user_id}
        result = await service.send_text("pong", **target)
        handled.put_nowait((message, result.sent_message_id))

    service.register_handler(message_type, reply)
    monkeypatch.setattr(settings, "MESSAGE_TRANSPORT", "onebot")
    monkeypatch.setattr(settings, "MESSAGE_WS_ENABLED", True)
    monkeypatch.setattr(settings, "MESSAGE_WS_ACCESS_TOKEN", token)
    monkeypatch.setattr(settings, "MESSAGE_WS_RECORD_ENABLED", False)
    monkeypatch.setattr(settings, "MESSAGE_WS_ECHO_ENABLED", False)

    async with serve(onebot_server, "127.0.0.1", 0, process_request=check_handshake) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(settings, "MESSAGE_WS_URL", f"ws://127.0.0.1:{port}/")
        try:
            assert await service.start()
            message, sent_id = await asyncio.wait_for(handled.get(), timeout=5)
            action = await asyncio.wait_for(actions.get(), timeout=5)
            assert message.plain_text == "ping"
            assert service.status["connected"] is True
            assert service.status["self_id"] == bot_id
            assert service.status["url"] == f"ws://127.0.0.1:{port}/?access_token=***"
            assert action["action"] == f"send_{message_type}_msg"
            assert action["params"] == {target_key: target_id, "message": [{"type": "text", "data": {"text": "pong"}}]}
            assert sent_id == 43
        finally:
            await service.stop()
