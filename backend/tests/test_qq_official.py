"""验证官方 Webhook 经共享队列处理后可在原会话内发送被动回复。"""

import asyncio
import json
from time import time

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fakeredis.aioredis import FakeRedis
from fastapi import FastAPI
from pydantic import SecretStr

from app.api.v1.routers import api_v1
from app.config.setting import settings
from app.core.exceptions import CustomException
from app.modules.message.websocket.message import GroupMessage
from app.modules.message.websocket.service import MessageWebSocketService

_APP_ID = "11111111"
_APP_SECRET = "DG5g3B4j9X2KOErG"  # 腾讯 Webhook 文档公开的测试向量
_PATH = "/api/v1/qqbot/official/webhook"


@pytest.mark.asyncio
async def test_webhook_dispatch_and_passive_replies(monkeypatch):
    monkeypatch.setattr(settings, "MESSAGE_TRANSPORT", "qq_official")
    monkeypatch.setattr(settings, "QQBOT_OFFICIAL_APP_ID", _APP_ID)
    monkeypatch.setattr(settings, "QQBOT_OFFICIAL_APP_SECRET", SecretStr(_APP_SECRET))
    monkeypatch.setattr(settings, "QQBOT_OFFICIAL_SANDBOX", False)
    monkeypatch.setattr(settings, "MESSAGE_WS_ENABLED", False)
    monkeypatch.setattr(settings, "MESSAGE_WS_RECORD_ENABLED", False)
    monkeypatch.setattr(settings, "MESSAGE_WS_ECHO_ENABLED", False)
    service = MessageWebSocketService()
    monkeypatch.setattr(MessageWebSocketService, "_instance", service)
    assert await service.start()
    assert service.client is None

    app = FastAPI(root_path="/api/v1")
    app.include_router(api_v1)
    app.state.redis = FakeRedis()
    outbound = []
    sessions = []
    handled = []

    def qq_api(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if request.url.path == "/app/getAppAccessToken":
            assert payload == {"appId": _APP_ID, "clientSecret": _APP_SECRET}
            sessions.append(f"token-{len(sessions) + 1}")
            return httpx.Response(200, json={"access_token": sessions[-1], "expires_in": "7200"})
        outbound.append((request.url.path, payload, request.headers["Authorization"]))
        if request.headers["Authorization"] == "QQBot token-1":
            return httpx.Response(401, json={"err_code": 11243})
        if request.url.path.endswith("/files"):
            return httpx.Response(200, json={"file_info": "upload-id"})
        return httpx.Response(200, json={"id": f"sent-{len(outbound)}"})

    async def handle(message):
        handled.append(message)
        if isinstance(message, GroupMessage):
            await service.send_text("群回复", group_id=message.group_id, reply_to=message.message_id)
            await service.send_image(base64_data="iVBORw0KGgo=", group_id=message.group_id)
        else:
            await service.send_text("私聊回复", user_id=message.user_id)

    service.register_handler("group", handle)
    service.register_handler("private", handle)
    provider = service._official
    assert provider is not None
    await provider._http.aclose()
    provider._http = httpx.AsyncClient(transport=httpx.MockTransport(qq_api))

    signing_key = Ed25519PrivateKey.from_private_bytes((_APP_SECRET.encode() * 3)[:32])

    def signed_event(event_type, data):
        body = json.dumps({"op": 0, "t": event_type, "d": data}).encode()
        timestamp = str(int(time()))
        return body, {
            "X-Bot-Appid": _APP_ID,
            "X-Signature-Timestamp": timestamp,
            "X-Signature-Ed25519": signing_key.sign(timestamp.encode() + body).hex(),
        }

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://bot.example") as client:
            challenge = {"plain_token": "Arq0D5A61EgUu4OxUvOp", "event_ts": "1725442341"}
            response = await client.post(_PATH, json={"op": 13, "d": challenge}, headers={"X-Bot-Appid": _APP_ID})
            assert response.json() == {
                "plain_token": challenge["plain_token"],
                "signature": "87befc99c42c651b3aac0278e71ada338433ae26fcb24307bdc5ad38c1adc2d01bcfcadc0842edac85e85205028a1132afe09280305f13aa6909ffc2d652c706",
            }
            group_content = {
                "id": "group-incoming",
                "author": {"member_openid": "MEMBER"},
                "group_openid": "GROUP",
                "content": " #帮助 ",
                "attachments": [{"content_type": "image/png", "url": "//multimedia.nt.qq.com.cn/image.png"}],
                "message_scene": {"ext": ["msg_idx=REFIDX_group"]},
            }
            group_body, group_headers = signed_event("GROUP_AT_MESSAGE_CREATE", group_content)
            response = await client.post(_PATH, content=group_body + b" ", headers=group_headers)
            assert response.status_code == 403
            for _ in range(2):
                response = await client.post(_PATH, content=group_body, headers=group_headers)
                assert response.status_code == 200
                assert response.json() == {"op": 12}
            private_body, private_headers = signed_event(
                "C2C_MESSAGE_CREATE", {"id": "private-incoming", "author": {"user_openid": "USER"}, "content": "你好"},
            )
            response = await client.post(_PATH, content=private_body, headers=private_headers)
            assert response.status_code == 200

        await asyncio.wait_for(service._queue.join(), timeout=3)
        assert service.status["recv_count"] == 2
        assert service.status["send_count"] == 3
        group, private = handled
        assert group.plain_text == "#帮助"
        assert group.message[0].data["qq"] == str(group.self_id)
        assert group.message[-1].data["url"] == "https://multimedia.nt.qq.com.cn/image.png"
        assert group.group_id < 2**53 and group.user_id != private.user_id
        assert len(sessions) == 2

        assert outbound[0][1] == outbound[1][1]
        assert outbound[1] == ("/v2/groups/GROUP/messages", {
            "msg_type": 0, "content": "群回复", "msg_id": "group-incoming", "msg_seq": 1,
            "message_reference": {"message_id": "REFIDX_group"},
        }, "QQBot token-2")
        assert outbound[2][:2] == ("/v2/groups/GROUP/files", {
            "file_type": 1, "srv_send_msg": False, "file_data": "iVBORw0KGgo=", "file_name": "image.png",
        })
        assert outbound[3][1] == {
            "msg_type": 7, "content": " ", "msg_id": "group-incoming", "msg_seq": 2,
            "media": {"file_info": "upload-id"},
        }
        assert outbound[4][:2] == ("/v2/users/USER/messages", {
            "msg_type": 0, "content": "私聊回复", "msg_id": "private-incoming", "msg_seq": 1,
        })
        with pytest.raises(CustomException, match="收到消息后回复"):
            await service.send_text("脱离会话的消息", group_id=group.group_id)
    finally:
        await service.stop()
        await app.state.redis.aclose()
