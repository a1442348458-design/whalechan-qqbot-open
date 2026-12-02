"""QQ 开放平台 Webhook 验签及事件转换。"""

import re
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from time import time
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ..websocket.message import GroupMessage, MessageSegment, PrivateMessage, Sender

_TIMESTAMP = re.compile(r"[0-9]{1,12}")
_CHALLENGE_TOKEN = re.compile(r"[A-Za-z0-9_+/-]{1,256}={0,2}")
_OPEN_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_INTERNAL_ID_BASE = 1 << 52
_SIGNATURE_MAX_AGE = 600


@dataclass(frozen=True)
class OfficialQQEvent:
    message: GroupMessage | PrivateMessage
    recipient_openid: str
    qq_message_id: str
    reference_id: str
    message_key: str
    delivery_key: str


class OfficialQQAdapter:
    def __init__(self, app_id: str, app_secret: str) -> None:
        if not re.fullmatch(r"[1-9][0-9]{0,14}", app_id) or not app_secret.strip():
            raise ValueError("请配置有效的 QQBOT_OFFICIAL_APP_ID 和 QQBOT_OFFICIAL_APP_SECRET")
        self.app_id = app_id
        secret = app_secret.encode()
        seed = (secret * ((32 + len(secret) - 1) // len(secret)))[:32]
        self._signing_key = Ed25519PrivateKey.from_private_bytes(seed)
        self._verification_key = self._signing_key.public_key()

    def sign_challenge(self, data: object) -> dict[str, str]:
        if not isinstance(data, dict):
            raise ValueError("无效的 QQ 回调验证数据")
        token, timestamp = data.get("plain_token"), data.get("event_ts")
        # 挑战和事件使用同一把密钥。限制挑战的字符集，使其无法签出包含 JSON 正文的事件。
        if not isinstance(token, str) or not _CHALLENGE_TOKEN.fullmatch(token):
            raise ValueError("无效的 QQ 回调验证 token")
        if not isinstance(timestamp, str) or not _TIMESTAMP.fullmatch(timestamp):
            raise ValueError("无效的 QQ 回调验证时间戳")
        signature = self._signing_key.sign((timestamp + token).encode("ascii"))
        return {"plain_token": token, "signature": signature.hex()}

    def verify_event(self, body: bytes, timestamp: str, signature: str) -> bool:
        if not _TIMESTAMP.fullmatch(timestamp) or abs(time() - int(timestamp)) > _SIGNATURE_MAX_AGE:
            return False
        if not re.fullmatch(r"[0-9a-fA-F]{128}", signature):
            return False
        try:
            self._verification_key.verify(bytes.fromhex(signature), timestamp.encode("ascii") + body)
        except InvalidSignature:
            return False
        return True

    def internal_id(self, scope: str, value: str) -> int:
        # 保留 JavaScript 安全整数范围的高半区，避免和原有 QQ 号或群号混用。
        digest = sha256(f"{self.app_id}:{scope}:{value}".encode()).digest()
        return _INTERNAL_ID_BASE | (int.from_bytes(digest[:8], "big") & (_INTERNAL_ID_BASE - 1))

    def parse_event(self, event_type: object, data: object) -> OfficialQQEvent | None:
        if event_type not in ("GROUP_AT_MESSAGE_CREATE", "C2C_MESSAGE_CREATE"):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("author"), dict):
            raise ValueError("无效的 QQ 消息数据")

        author = data["author"]
        if author.get("bot") is True:
            return None
        is_group = event_type == "GROUP_AT_MESSAGE_CREATE"
        sender_openid = author.get("member_openid" if is_group else "user_openid") or author.get("id")
        recipient = data.get("group_openid") if is_group else sender_openid
        if not isinstance(sender_openid, str) or not _OPEN_ID.fullmatch(sender_openid):
            raise ValueError("无效的 QQ 消息发送者 OpenID")
        if not isinstance(recipient, str) or not _OPEN_ID.fullmatch(recipient):
            raise ValueError("无效的 QQ 消息目标 OpenID")
        qq_message_id = data.get("id")
        if not isinstance(qq_message_id, str) or not qq_message_id:
            raise ValueError("缺少 QQ 消息 ID")

        scope = "group" if is_group else "private"
        message_key = sha256(f"{self.app_id}:{scope}:{recipient}:{qq_message_id}".encode()).hexdigest()
        scene = data.get("message_scene")
        extensions = scene.get("ext") if isinstance(scene, dict) else None
        reference_id = next(
            (item.removeprefix("msg_idx=") for item in extensions if isinstance(item, str) and item.startswith("msg_idx=")),
            "",
        ) if isinstance(extensions, list) else ""
        delivery_key = sha256(f"{message_key}:{reference_id or data.get('msg_seq', '')}".encode()).hexdigest()

        text = str(data.get("content") or "").strip()
        self_id = int(self.app_id)
        segments = [MessageSegment("at", {"qq": str(self_id)})] if is_group else []
        if text:
            segments.append(MessageSegment("text", {"text": text}))
        segments.extend(self._image_segments(data.get("attachments")))

        timestamp = data.get("timestamp")
        try:
            event_time = int(datetime.fromisoformat(timestamp).timestamp()) if isinstance(timestamp, str) else int(time())
        except (ValueError, OverflowError, OSError):
            event_time = int(time())
        # 群成员 OpenID 的识别范围限于该群。
        user_id = self.internal_id(f"member:{recipient}" if is_group else "private", sender_openid)
        common: dict[str, Any] = {
            "message_id": self.internal_id("message", delivery_key),
            "time": event_time,
            "user_id": user_id,
            "self_id": self_id,
            "raw_message": text,
            "message": segments,
            "sender": Sender(
                user_id=user_id,
                nickname=str(author.get("username") or ""),
                card=str(author.get("member_nickname") or ""),
                role=str(author.get("member_role") or ""),
            ),
        }
        if is_group:
            message = GroupMessage(**common, group_id=self.internal_id("group", recipient))
        else:
            message = PrivateMessage(**common, target_id=user_id)
        return OfficialQQEvent(message, recipient, qq_message_id, reference_id, message_key, delivery_key)

    @staticmethod
    def _image_segments(attachments: object) -> list[MessageSegment]:
        if not isinstance(attachments, list):
            return []
        segments = []
        for attachment in attachments:
            if not isinstance(attachment, dict) or not str(attachment.get("content_type") or "").startswith("image/"):
                continue
            url = attachment.get("url")
            if isinstance(url, str) and url:
                if not url.startswith(("http://", "https://")):
                    url = "https://" + url.removeprefix("//")
                segments.append(MessageSegment("image", {"url": url, "file": url}))
        return segments
