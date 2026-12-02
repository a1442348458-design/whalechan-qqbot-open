"""协议适配层：外部 JSON 协议（OneBot 11 / NapCat 系实现）与内部统一消息的转换。

职责边界：
- 本模块只做「解析 / 构造」纯转换，不执行任何业务规则、不操作数据库、不管理连接：
  - 解析：原始 JSON 字符串 → 统一消息（``message.py``）或 action 响应（``schema.py``）；
  - 构造：内部操作参数 → 发往服务端的 action 载荷（JSON 字符串）。
"""

import json
from typing import Any

from app.core.logger import logger

from . import schema as sc
from .message import (
    GroupMessage,
    HeartbeatMessage,
    MessageSegment,
    MetaEventMessage,
    NoticeMessage,
    PrivateMessage,
    RequestMessage,
    Sender,
    UnifiedMessage,
    UnknownMessage,
)

# 解析产物：统一消息（事件）或 action 调用响应
ParsedPayload = UnifiedMessage | sc.ActionResponseSchema


class MessageAdapter:
    """外部协议适配器（无状态，可按需实例化或在服务层共享）"""

    # ── 解析：外部 → 内部 ──────────────────────────────────────────────

    def parse(self, raw: str) -> ParsedPayload | None:
        """解析服务端推送的原始数据。

        Args:
            raw: WebSocket 原始文本帧。

        Returns:
            统一消息（事件）或 ``ActionResponseSchema``（action 响应）；
            无法识别的载荷返回 ``UnknownMessage``，JSON 非法返回 None。
        """
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            logger.warning("消息解析失败（非JSON）: {}", raw[:200])
            return None

        if not isinstance(payload, dict):
            # 服务端不应推送非对象载荷；保留原始数据便于排查
            return UnknownMessage(raw=payload)

        post_type = str(payload.get("post_type") or "")
        if post_type == "meta_event":
            return self._parse_meta_event(payload)
        if post_type == "notice":
            return self._parse_notice_event(payload)
        if post_type == "request":
            return self._parse_request_event(payload)
        if post_type in (sc.POST_TYPE_MESSAGE, sc.POST_TYPE_MESSAGE_SENT):
            return self._parse_message_event(payload)
        if "echo" in payload or "retcode" in payload or "status" in payload:
            # action 调用响应（无 post_type，带 echo/retcode/status 标识）
            return sc.ActionResponseSchema.model_validate(payload)

        return UnknownMessage(raw=payload)

    def _parse_meta_event(self, payload: dict[str, Any]) -> UnifiedMessage:
        """解析元事件：心跳独立建模，其余（lifecycle 等）归入 MetaEventMessage"""
        event = sc.MetaEventSchema.model_validate(payload)
        if event.meta_event_type == "heartbeat":
            status = event.status
            return HeartbeatMessage(
                time=event.time,
                self_id=event.self_id,
                online=bool(status and status.online),
                good=bool(status and status.good),
                interval=event.interval,
            )
        return MetaEventMessage(
            time=event.time,
            self_id=event.self_id,
            meta_event_type=event.meta_event_type,
            sub_type=event.sub_type,
        )

    def _parse_notice_event(self, payload: dict[str, Any]) -> NoticeMessage:
        """解析通知事件（group_increase / group_decrease 等）"""
        event = sc.NoticeEventSchema.model_validate(payload)
        return NoticeMessage(
            time=event.time,
            self_id=event.self_id,
            notice_type=event.notice_type,
            sub_type=event.sub_type,
            group_id=event.group_id,
            user_id=event.user_id,
            operator_id=event.operator_id,
            target_id=event.target_id,
            message_id=event.message_id,
            duration=event.duration,
            raw=payload,
        )

    def _parse_request_event(self, payload: dict[str, Any]) -> RequestMessage:
        """解析请求事件（好友申请 / 群邀请）"""
        event = sc.RequestEventSchema.model_validate(payload)
        return RequestMessage(
            time=event.time,
            self_id=event.self_id,
            request_type=event.request_type,
            sub_type=event.sub_type,
            group_id=event.group_id,
            user_id=event.user_id,
            comment=event.comment,
            flag=event.flag,
            raw=payload,
        )

    def _parse_message_event(self, payload: dict[str, Any]) -> UnifiedMessage:
        """解析消息事件（群聊 / 私聊 / message_sent）"""
        event = sc.MessageEventSchema.model_validate(payload)
        sender = Sender(
            user_id=event.sender.user_id,
            nickname=event.sender.nickname,
            card=event.sender.card,
            role=event.sender.role,
        )
        segments = [MessageSegment(type=seg.type, data=seg.data) for seg in event.message]

        common: dict[str, Any] = {
            "message_id": event.message_id,
            "time": event.time,
            "user_id": event.user_id,
            "self_id": event.self_id,
            "raw_message": event.raw_message,
            "message": segments,
            "sender": sender,
            "sub_type": event.sub_type,
            "post_type": event.post_type,
        }

        if event.message_type == "group":
            return GroupMessage(
                **common,
                group_id=event.group_id or 0,
                group_name=event.group_name,
            )
        return PrivateMessage(**common, target_id=event.target_id or event.user_id)

    # ── 构造：内部 → 外部 ──────────────────────────────────────────────

    @staticmethod
    def build_text_segment(text: str) -> dict[str, Any]:
        """构造文本消息段"""
        return {"type": "text", "data": sc.OutTextDataSchema(text=text).model_dump()}

    @staticmethod
    def normalize_image_file(value: str) -> str:
        """归一化图片 file 值。

        - 裸 base64（不含协议头/路径分隔符）→ 补 ``base64://`` 前缀；
        - ``base64://`` / ``http(s)://`` / 本地绝对路径 → 原样透传。
        """
        value = value.strip()
        if not value:
            return value
        if value.startswith("base64://") or "://" in value or value.startswith("/") or "\\" in value:
            return value
        return f"base64://{value}"

    def build_image_segment(self, file_value: str) -> dict[str, Any]:
        """构造图片消息段（字段名为 OneBot 标准的 ``file``，值自动归一化）"""
        normalized = self.normalize_image_file(file_value)
        return {"type": "image", "data": sc.OutImageDataSchema(file=normalized).model_dump()}

    def normalize_segments(self, segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """规整发往服务端的消息段数组（图文混排等场景的入参便利性处理）。

        对 image 段的 file 值执行与 ``build_image_segment`` 一致的归一化
        （裸 base64 自动补 ``base64://`` 前缀），其余段原样透传。
        """
        normalized: list[dict[str, Any]] = []
        for segment in segments:
            item = dict(segment)
            if item.get("type") == "image" and isinstance(item.get("data"), dict):
                file_value = item["data"].get("file")
                if isinstance(file_value, str) and file_value:
                    item["data"] = {**item["data"], "file": self.normalize_image_file(file_value)}
            normalized.append(item)
        return normalized

    @staticmethod
    def build_reply_segment(message_id: int | str) -> dict[str, Any]:
        """构造回复（引用）消息段"""
        return {"type": "reply", "data": sc.OutReplyDataSchema(id=str(message_id)).model_dump()}

    @staticmethod
    def segments_to_dict(segments: list[MessageSegment]) -> list[dict[str, Any]]:
        """统一消息段 → 外部协议字典列表（转发、落库使用）"""
        return [{"type": seg.type, "data": dict(seg.data)} for seg in segments]

    @staticmethod
    def extract_plain_text(segments: list[MessageSegment]) -> str:
        """拼接全部 text 段的纯文本"""
        return "".join(str(seg.data.get("text", "")) for seg in segments if seg.type == "text")

    @staticmethod
    def build_action_payload(action: str, params: dict[str, Any], echo: str) -> str:
        """构造 action 调用载荷（JSON 字符串）。

        Args:
            action: OneBot API 名称，如 ``send_group_msg``。
            params: API 参数。
            echo: 回显标识，用于请求-响应匹配。
        """
        return json.dumps({"action": action, "params": params, "echo": echo}, ensure_ascii=False)
