"""QQ 开放平台凭证管理及私聊、群聊回复。"""

import asyncio
from base64 import b64decode
from dataclasses import dataclass
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

import httpx
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.enums import RET
from app.core.exceptions import CustomException

from ..websocket.message import GroupMessage
from ..websocket.schema import ActionResponseSchema
from .adapter import OfficialQQAdapter, OfficialQQEvent

_TOKEN_URL = "https://api.bot.qq.com/app/getAppAccessToken"
_API_URL = "https://api.bot.qq.com"
_SANDBOX_URL = "https://sandbox.api.sgroup.qq.com"
_TOKEN_ERROR_CODES = {11241, 11242, 11243}
_MAX_INLINE_IMAGE_BYTES = 5 * 1024 * 1024


@dataclass
class OfficialQQDelivery:
    event: OfficialQQEvent
    redis: Redis
    active: bool = True

    async def next_reply_sequence(self) -> int:
        key = f"qq_official:reply_seq:{self.event.message_key}"
        async with self.redis.pipeline() as pipe:
            sequence, _ = await pipe.incr(key).expire(key, 3600).execute()
        return sequence


class OfficialQQClient:
    def __init__(self, app_id: str, app_secret: str, *, sandbox: bool) -> None:
        self.adapter = OfficialQQAdapter(app_id, app_secret)
        self._app_secret = app_secret
        self._base_url = _SANDBOX_URL if sandbox else _API_URL
        self._http = httpx.AsyncClient(timeout=15.0)
        self._token = ""
        self._refresh_at = 0.0
        self._token_lock = asyncio.Lock()

    async def close(self) -> None:
        await self._http.aclose()

    async def send_action(
        self, action: str, params: dict[str, Any], delivery: OfficialQQDelivery | None,
    ) -> ActionResponseSchema:
        if action not in {"send_group_msg", "send_private_msg"}:
            return ActionResponseSchema(status="failed", retcode=-1, message=f"QQ 官方接入暂不支持 {action}")

        if delivery is None or not delivery.active:
            raise CustomException(msg="QQ 官方接入需要在当前会话收到消息后回复", code=RET.SERVICE_UNAVAILABLE.code)
        event = delivery.event
        origin = event.message
        is_group = isinstance(origin, GroupMessage)
        if is_group:
            target_matches = action == "send_group_msg" and params.get("group_id") == origin.group_id
        else:
            target_matches = action == "send_private_msg" and params.get("user_id") == origin.user_id
        if not target_matches:
            raise CustomException(msg="QQ 官方接入仅支持回复消息来源会话", code=RET.PARAMERR.code)

        parts, quote = self._message_parts(params["message"], origin.message_id)
        path = f"/v2/{'groups' if is_group else 'users'}/{event.recipient_openid}"
        sent_ids = []
        try:
            for content, image in parts:
                payload: dict[str, Any] = {"msg_type": 0, "content": content, "msg_id": event.qq_message_id}
                if image:
                    upload = await self._post(f"{path}/files", {"file_type": 1, "srv_send_msg": False, **image})
                    file_info = upload.get("file_info")
                    if not isinstance(file_info, str) or not file_info:
                        raise CustomException(msg="QQ 官方接口未返回图片 file_info", code=RET.IOERR.code)
                    payload.update(msg_type=7, content=content or " ", media={"file_info": file_info})
                if quote and event.reference_id and not sent_ids:
                    payload["message_reference"] = {"message_id": event.reference_id}
                payload["msg_seq"] = await delivery.next_reply_sequence()
                result = await self._post(f"{path}/messages", payload)
                qq_message_id = result.get("id")
                if not isinstance(qq_message_id, str) or not qq_message_id:
                    raise CustomException(msg="QQ 官方接口未返回已发送消息 ID", code=RET.IOERR.code)
                sent_ids.append(self.adapter.internal_id("sent", qq_message_id))
        except RedisError as exc:
            raise CustomException(msg="QQ 官方回复序号分配失败", code=RET.SERVICE_UNAVAILABLE.code) from exc
        return ActionResponseSchema(status="ok", data={"message_id": sent_ids[-1], "message_ids": sent_ids})

    @staticmethod
    def _message_parts(
        segments: list[dict[str, Any]], origin_id: int,
    ) -> tuple[list[tuple[str, dict[str, str] | None]], bool]:
        parts: list[tuple[str, dict[str, str] | None]] = []
        text: list[str] = []
        quote = False
        for segment in segments:
            kind = segment.get("type")
            data = segment.get("data")
            if not isinstance(data, dict):
                raise CustomException(msg="消息段缺少 data", code=RET.PARAMERR.code)
            if kind == "text":
                text.append(str(data.get("text") or ""))
            elif kind == "reply":
                if str(data.get("id")) != str(origin_id):
                    raise CustomException(msg="QQ 官方接入仅支持引用当前收到的消息", code=RET.PARAMERR.code)
                quote = True
            elif kind == "image":
                image = OfficialQQClient._image_source(str(data.get("file") or data.get("url") or ""))
                parts.append(("".join(text), image))
                text.clear()
            else:
                raise CustomException(msg=f"QQ 官方接入暂不支持 {kind} 消息段", code=RET.PARAMERR.code)
        if content := "".join(text).strip():
            parts.append((content, None))
        if not parts:
            raise CustomException(msg="发送内容不能为空", code=RET.PARAMERR.code)
        return parts, quote

    @staticmethod
    def _image_source(value: str) -> dict[str, str]:
        value = value.strip()
        if value.startswith(("http://", "https://")):
            try:
                url = urlsplit(value)
                if url.hostname and not (url.username or url.password):
                    return {"url": value}
            except ValueError:
                pass
        else:
            encoded = value.removeprefix("base64://")
            if len(encoded) > 4 * ((_MAX_INLINE_IMAGE_BYTES + 2) // 3):
                raise CustomException(msg="QQ 官方图片直传上限为 5 MB，请改用公网图片 URL", code=RET.PARAMERR.code)
            try:
                raw = b64decode(encoded, validate=True)
            except ValueError:
                raw = b""
            if len(raw) > _MAX_INLINE_IMAGE_BYTES:
                raise CustomException(msg="QQ 官方图片直传上限为 5 MB，请改用公网图片 URL", code=RET.PARAMERR.code)
            if raw:
                extension = "png"
                if raw.startswith(b"\xff\xd8"):
                    extension = "jpg"
                elif raw.startswith((b"GIF87a", b"GIF89a")):
                    extension = "gif"
                return {"file_data": encoded, "file_name": f"image.{extension}"}
        raise CustomException(msg="QQ 官方图片发送需要公网 HTTP(S) URL 或 Base64 数据", code=RET.PARAMERR.code)

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        token = await self._access_token()
        response, data = await self._authorized_post(path, payload, token)
        if response.status_code == 401 or self._error_code(data) in _TOKEN_ERROR_CODES:
            token = await self._access_token(rejected=token)
            response, data = await self._authorized_post(path, payload, token)
        if not response.is_success or self._error_code(data) or data is None:
            raise self._api_error("调用", response, data)
        return data

    async def _authorized_post(
        self, path: str, payload: dict[str, Any], token: str,
    ) -> tuple[httpx.Response, dict[str, Any] | None]:
        return await self._request(
            f"{self._base_url}{path}", payload,
            headers={"Authorization": f"QQBot {token}", "X-Union-Appid": self.adapter.app_id},
        )

    async def _access_token(self, rejected: str = "") -> str:
        async with self._token_lock:
            if self._token and self._token != rejected and monotonic() < self._refresh_at:
                return self._token
            requested_at = monotonic()
            response, data = await self._request(
                _TOKEN_URL, {"appId": self.adapter.app_id, "clientSecret": self._app_secret},
            )
            if not response.is_success or self._error_code(data) or data is None:
                raise self._api_error("获取凭证", response, data)
            token = data.get("access_token")
            try:
                expires_in = int(data.get("expires_in", 0))
            except (TypeError, ValueError, OverflowError):
                expires_in = 0
            if not isinstance(token, str) or not token or expires_in <= 0:
                raise self._api_error("获取凭证", response, data)
            self._token = token
            self._refresh_at = requested_at + expires_in - min(60, expires_in / 2)
            return token

    async def _request(
        self, url: str, payload: dict[str, Any], *, headers: dict[str, str] | None = None,
    ) -> tuple[httpx.Response, dict[str, Any] | None]:
        try:
            response = await self._http.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise CustomException(msg="QQ 官方接口请求超时", code=RET.TIMEOUT.code) from exc
        except httpx.RequestError as exc:
            raise CustomException(msg="QQ 官方接口连接失败", code=RET.IOERR.code) from exc
        try:
            data = response.json()
        except ValueError:
            data = None
        return response, data if isinstance(data, dict) else None

    @staticmethod
    def _error_code(data: dict[str, Any] | None) -> int:
        if not data:
            return 0
        try:
            return int(data.get("err_code") or data.get("code") or 0)
        except (TypeError, ValueError, OverflowError):
            return -1

    @classmethod
    def _api_error(cls, operation: str, response: httpx.Response, data: dict[str, Any] | None) -> CustomException:
        return CustomException(
            msg=f"QQ 官方接口{operation}失败（HTTP {response.status_code}，错误码 {cls._error_code(data)}）",
            code=RET.IOERR.code,
        )
