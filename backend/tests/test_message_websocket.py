"""消息 WebSocket 模块测试：协议适配、统一模型、分发器。

覆盖范围：
- adapter：外部协议 JSON ↔ 统一消息（解析 / 构造）；
- message：统一模型的辅助方法（plain_text / is_self_sent）；
- handler：分发器注册 / 分发 / 异常隔离。

不依赖网络与数据库，可在任意环境运行。
"""

import asyncio
import json
from contextlib import suppress
from unittest.mock import AsyncMock

import pytest

from app.common.enums import RET
from app.core.exceptions import CustomException
from app.modules.message.websocket.adapter import MessageAdapter
from app.modules.message.websocket.handler import MessageDispatcher
from app.modules.qqbot.access.service import AccessService
from app.modules.message.websocket.message import (
    GroupMessage,
    HeartbeatMessage,
    MessageSegment,
    MetaEventMessage,
    NoticeMessage,
    PrivateMessage,
    RequestMessage,
    Sender,
    UnknownMessage,
)
from app.modules.message.websocket.schema import ActionResponseSchema
from app.modules.message.websocket.service import MessageWebSocketService

# ================================================= #
# *************** 协议样例（实测数据） ************** #
# ================================================= #

LIFECYCLE_EVENT = {
    "time": 1791600469,
    "self_id": 1974059694,
    "post_type": "meta_event",
    "meta_event_type": "lifecycle",
    "sub_type": "connect",
}

HEARTBEAT_EVENT = {
    "time": 1791600479,
    "self_id": 1974059694,
    "post_type": "meta_event",
    "meta_event_type": "heartbeat",
    "status": {"online": True, "good": True},
    "interval": 30000,
}

GROUP_EVENT = {
    "self_id": 1974059694,
    "user_id": 1442348458,
    "time": 1791600502,
    "message_id": 2030798314,
    "message_type": "group",
    "sender": {"user_id": 1442348458, "nickname": "G", "card": "", "role": "owner"},
    "raw_message": "1",
    "font": 14,
    "sub_type": "normal",
    "message": [{"type": "text", "data": {"text": "1"}}],
    "message_format": "array",
    "post_type": "message",
    "group_id": 680896908,
    "group_name": "测试群",
}

PRIVATE_IMAGE_EVENT = {
    "self_id": 1974059694,
    "user_id": 1442348458,
    "time": 1791600571,
    "message_id": 1056345338,
    "message_type": "private",
    "sender": {"user_id": 1442348458, "nickname": "G", "card": ""},
    "raw_message": "[CQ:image,file=D670E83FA71B74A522CE3E55A9CCF465.jpg,sub_type=0]",
    "font": 14,
    "sub_type": "friend",
    "message": [
        {
            "type": "image",
            "data": {"summary": "", "file": "D670E83FA71B74A522CE3E55A9CCF465.jpg", "sub_type": 0, "url": "https://example.com/x.jpg", "file_size": "78137"},
        },
    ],
    "message_format": "array",
    "post_type": "message",
    "target_id": 1442348458,
}

MESSAGE_SENT_EVENT = {
    "self_id": 1974059694,
    "user_id": 1974059694,
    "time": 1791600936,
    "message_id": 1686989254,
    "message_type": "group",
    "sender": {"user_id": 1974059694, "nickname": "花卷", "card": "", "role": "member"},
    "raw_message": "发送测试",
    "sub_type": "normal",
    "message": [{"type": "text", "data": {"text": "发送测试"}}],
    "post_type": "message_sent",
    "group_id": 680896908,
    "group_name": "测试群",
}

ACTION_RESPONSE = {"status": "ok", "retcode": 0, "data": {"message_id": 1686989254}, "message": "", "wording": "", "echo": "t1", "stream": "normal-action"}

ACTION_RESPONSE_FAILED = {"status": "failed", "retcode": 1200, "data": None, "message": "文件消息缺少参数", "wording": "文件消息缺少参数", "echo": "t2"}

# 机器人被拉进群（NapCat 实测结构：user_id=入群者=机器人自己，operator_id=邀请人）
GROUP_INCREASE_BOT_EVENT = {
    "time": 1791600600,
    "self_id": 1974059694,
    "post_type": "notice",
    "notice_type": "group_increase",
    "sub_type": "invite",
    "group_id": 680896908,
    "operator_id": 1442348458,
    "user_id": 1974059694,
}

# 机器人被邀请入群（尚未进群，flag 用于 set_group_add_request）
GROUP_INVITE_REQUEST_EVENT = {
    "time": 1791600610,
    "self_id": 1974059694,
    "post_type": "request",
    "request_type": "group",
    "sub_type": "invite",
    "group_id": 680896908,
    "user_id": 1442348458,
    "comment": "来玩",
    "flag": "flag-abc",
}


@pytest.fixture
def adapter() -> MessageAdapter:
    return MessageAdapter()


# ================================================= #
# ****************** 解析（外部→内部） ************** #
# ================================================= #


class TestAdapterParse:
    """外部协议解析"""

    def test_parse_lifecycle(self, adapter: MessageAdapter) -> None:
        message = adapter.parse(json.dumps(LIFECYCLE_EVENT))
        assert isinstance(message, MetaEventMessage)
        assert message.message_type == "meta"
        assert message.meta_event_type == "lifecycle"
        assert message.sub_type == "connect"
        assert message.self_id == 1974059694

    def test_parse_heartbeat(self, adapter: MessageAdapter) -> None:
        message = adapter.parse(json.dumps(HEARTBEAT_EVENT))
        assert isinstance(message, HeartbeatMessage)
        assert message.message_type == "heartbeat"
        assert message.online is True
        assert message.good is True
        assert message.interval == 30000

    def test_parse_group_message(self, adapter: MessageAdapter) -> None:
        message = adapter.parse(json.dumps(GROUP_EVENT))
        assert isinstance(message, GroupMessage)
        assert message.message_type == "group"
        assert message.group_id == 680896908
        assert message.group_name == "测试群"
        assert message.user_id == 1442348458
        assert message.message_id == 2030798314
        assert message.sender.nickname == "G"
        assert message.sender.role == "owner"
        assert message.sub_type == "normal"
        assert message.post_type == "message"
        assert message.plain_text == "1"
        assert message.is_self_sent is False
        assert len(message.message) == 1 and message.message[0].type == "text"

    def test_parse_private_image_message(self, adapter: MessageAdapter) -> None:
        message = adapter.parse(json.dumps(PRIVATE_IMAGE_EVENT))
        assert isinstance(message, PrivateMessage)
        assert message.message_type == "private"
        assert message.user_id == 1442348458
        assert message.target_id == 1442348458
        assert message.sub_type == "friend"
        assert message.plain_text == ""  # 图片消息无文本段
        assert message.message[0].type == "image"
        assert message.message[0].data["file"].endswith(".jpg")

    def test_parse_message_sent(self, adapter: MessageAdapter) -> None:
        message = adapter.parse(json.dumps(MESSAGE_SENT_EVENT))
        assert isinstance(message, GroupMessage)
        assert message.post_type == "message_sent"
        assert message.is_self_sent is True  # 机器人自己发送的消息
        assert message.sender.nickname == "花卷"

    def test_parse_group_increase_notice(self, adapter: MessageAdapter) -> None:
        """机器人被拉进群：user_id 是入群者（机器人自己），operator_id 是邀请人"""
        message = adapter.parse(json.dumps(GROUP_INCREASE_BOT_EVENT))
        assert isinstance(message, NoticeMessage)
        assert message.message_type == "notice"
        assert message.notice_type == "group_increase"
        assert message.sub_type == "invite"
        assert message.group_id == 680896908
        assert message.user_id == message.self_id == 1974059694
        assert message.operator_id == 1442348458

    def test_parse_group_invite_request(self, adapter: MessageAdapter) -> None:
        """机器人被邀请入群（尚未进群）：flag 用于同意 / 拒绝"""
        message = adapter.parse(json.dumps(GROUP_INVITE_REQUEST_EVENT))
        assert isinstance(message, RequestMessage)
        assert message.message_type == "request"
        assert message.request_type == "group"
        assert message.sub_type == "invite"
        assert message.group_id == 680896908
        assert message.user_id == 1442348458
        assert message.flag == "flag-abc"
        assert message.comment == "来玩"

    def test_parse_action_response(self, adapter: MessageAdapter) -> None:
        message = adapter.parse(json.dumps(ACTION_RESPONSE))
        assert isinstance(message, ActionResponseSchema)
        assert message.ok is True
        assert message.echo == "t1"
        assert message.sent_message_id == 1686989254

    def test_parse_action_response_failed(self, adapter: MessageAdapter) -> None:
        message = adapter.parse(json.dumps(ACTION_RESPONSE_FAILED))
        assert isinstance(message, ActionResponseSchema)
        assert message.ok is False
        assert message.error_text == "文件消息缺少参数"

    def test_parse_invalid_json(self, adapter: MessageAdapter) -> None:
        assert adapter.parse("not-a-json") is None

    def test_parse_unknown_payload(self, adapter: MessageAdapter) -> None:
        message = adapter.parse(json.dumps({"foo": "bar"}))
        assert isinstance(message, UnknownMessage)
        assert message.message_type == "unknown"


# ================================================= #
# ****************** 构造（内部→外部） ************** #
# ================================================= #


class TestAdapterBuild:
    """发送消息段构造"""

    def test_build_text_segment(self, adapter: MessageAdapter) -> None:
        segment = adapter.build_text_segment("hello\n")
        assert segment == {"type": "text", "data": {"text": "hello\n"}}

    def test_build_image_segment_raw_base64(self, adapter: MessageAdapter) -> None:
        """裸 base64 自动补 base64:// 前缀"""
        segment = adapter.build_image_segment("aGVsbG8=")
        assert segment["type"] == "image"
        # 字段名必须是标准 file（实测服务端对 fille 返回 retcode=1200）
        assert "file" in segment["data"]
        assert segment["data"]["file"] == "base64://aGVsbG8="

    def test_build_image_segment_keeps_prefixed_value(self, adapter: MessageAdapter) -> None:
        segment = adapter.build_image_segment("base64://aGVsbG8=")
        assert segment["data"]["file"] == "base64://aGVsbG8="

    def test_build_image_segment_keeps_url(self, adapter: MessageAdapter) -> None:
        segment = adapter.build_image_segment("https://example.com/a.png")
        assert segment["data"]["file"] == "https://example.com/a.png"

    def test_build_image_segment_keeps_abs_path(self, adapter: MessageAdapter) -> None:
        assert adapter.normalize_image_file("/root/a.png") == "/root/a.png"
        assert adapter.normalize_image_file(r"C:\pic\a.png") == r"C:\pic\a.png"

    def test_build_reply_segment(self, adapter: MessageAdapter) -> None:
        segment = adapter.build_reply_segment(2030798314)
        assert segment == {"type": "reply", "data": {"id": "2030798314"}}

    def test_build_action_payload(self, adapter: MessageAdapter) -> None:
        payload = json.loads(
            adapter.build_action_payload(
                "send_group_msg",
                {"group_id": 680896908, "message": [{"type": "text", "data": {"text": "hi"}}]},
                "echo-1",
            ),
        )
        assert payload["action"] == "send_group_msg"
        assert payload["params"]["group_id"] == 680896908
        assert payload["params"]["message"][0]["type"] == "text"
        assert payload["echo"] == "echo-1"

    def test_segments_to_dict(self) -> None:
        adapter = MessageAdapter()
        segments = [MessageSegment(type="text", data={"text": "1"}), MessageSegment(type="image", data={"file": "x.jpg"})]
        assert adapter.segments_to_dict(segments) == [{"type": "text", "data": {"text": "1"}}, {"type": "image", "data": {"file": "x.jpg"}}]

    def test_extract_plain_text(self, adapter: MessageAdapter) -> None:
        parsed = adapter.parse(json.dumps(GROUP_EVENT))
        assert adapter.extract_plain_text(parsed.message) == "1"


# ================================================= #
# ******************* 消息分发器 ******************* #
# ================================================= #


class TestDispatcher:
    """分发器：注册 / 分发 / 异常隔离"""

    async def test_dispatch_by_message_type(self) -> None:
        dispatcher = MessageDispatcher()
        received: list[str] = []

        async def on_group(message) -> None:
            received.append(f"group:{message.group_id}")

        dispatcher.register("group", on_group)
        message = GroupMessage(
            message_id=1,
            time=0,
            user_id=2,
            self_id=3,
            raw_message="hi",
            message=[],
            sender=Sender(user_id=2),
            group_id=100,
        )
        executed = await dispatcher.dispatch(message)
        assert executed == 1
        assert received == ["group:100"]

    async def test_dispatch_wildcard(self) -> None:
        dispatcher = MessageDispatcher()
        received: list[str] = []

        def on_any(message) -> None:  # 同步处理器同样支持
            received.append(message.message_type)

        dispatcher.register("*", on_any)
        message = HeartbeatMessage(time=0, self_id=1, online=True, good=True, interval=30000)
        await dispatcher.dispatch(message)
        assert received == ["heartbeat"]

    async def test_handler_exception_isolated(self) -> None:
        """单个处理器异常不阻断其他处理器"""
        dispatcher = MessageDispatcher()
        received: list[str] = []

        async def broken(message) -> None:
            raise RuntimeError("boom")

        async def healthy(message) -> None:
            received.append("ok")

        dispatcher.register("meta", broken)
        dispatcher.register("meta", healthy)
        message = MetaEventMessage(time=0, self_id=1, meta_event_type="lifecycle", sub_type="connect")
        executed = await dispatcher.dispatch(message)
        assert executed == 2
        assert received == ["ok"]

    def test_register_unregister_count(self) -> None:
        dispatcher = MessageDispatcher()

        async def handler(message) -> None: ...

        dispatcher.register("group", handler)
        dispatcher.register("private", handler)
        assert dispatcher.handler_count == 2
        assert dispatcher.unregister("group", handler) is True
        assert dispatcher.unregister("group", handler) is False
        assert dispatcher.handler_count == 1
        dispatcher.clear()
        assert dispatcher.handler_count == 0


# ================================================= #
# ********* action 响应快速通道（死锁回归）********** #
# ================================================= #


class TestActionResponseFastPath:
    """action 响应必须绕过串行业务队列，直接唤醒等待者。

    回归背景（2026-10-12）：响应曾与业务消息共用同一条串行消费队列，而处理器
    （命令 / AI 对话）执行期间会等待 action 响应——响应排在队列里等于被处理器
    自己堵死，形成「处理器等响应、响应等处理器结束」的死锁：所有动作超时
    （但消息实际已发出），且队列被卡住导致后续消息延迟处理。
    """

    async def test_handler_action_await_does_not_deadlock(self) -> None:
        service = MessageWebSocketService()

        class FakeClient:
            """模拟 OneBot 服务端：收到请求后立即回写响应"""

            async def send_raw(self, payload: str) -> None:
                echo = json.loads(payload).get("echo")

                async def reply() -> None:
                    await asyncio.sleep(0.02)
                    await service._on_raw(json.dumps({"status": "ok", "retcode": 0, "data": {}, "echo": echo}))

                asyncio.get_running_loop().create_task(reply())

        service.client = FakeClient()

        finished = asyncio.Event()
        results: list[bool] = []

        async def slow_handler(message) -> None:
            # 处理器内等待 action 响应：修复前该响应被本处理器阻塞在队列里，必然超时
            try:
                response = await service._send_action("get_login_info", {}, timeout=2)
                results.append(bool(response.ok))
            finally:
                finished.set()

        service.dispatcher.register("group", slow_handler)
        service._worker_task = asyncio.create_task(service._consume_loop())
        try:
            await service._on_raw(json.dumps(GROUP_EVENT))
            await asyncio.wait_for(finished.wait(), timeout=4)
        finally:
            service._worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await service._worker_task
        assert results == [True], "处理器内等待 action 响应应快速完成（快速通道），而不是被串行队列阻塞"

    @pytest.mark.parametrize("action", ["send_group_msg", "send_group_forward_msg", "upload_group_file"])
    async def test_blocked_group_never_reaches_onebot(self, monkeypatch, action) -> None:
        service = MessageWebSocketService()
        client = AsyncMock()
        service.client = client
        monkeypatch.setattr(AccessService.instance(), "_global_block_groups", {123})
        with pytest.raises(CustomException) as error:
            await service._send_action(action, {"group_id": "123"})
        assert error.value.code == RET.FORBIDDEN.code
        client.send_raw.assert_not_awaited()


# ================================================= #
# ************* HTTP 管理接口（TestClient） ********* #
# ================================================= #


class TestWsApi:
    """HTTP 管理接口：权限保护与基础行为（测试环境禁用外部连接，不依赖外部服务）"""

    def test_status_requires_auth(self, test_client) -> None:
        """未认证访问应被拒绝"""
        response = test_client.get("/message/ws/status")
        assert response.status_code in (401, 403)

    def test_status_ok(self, test_client, auth_headers) -> None:
        response = test_client.get("/message/ws/status", headers=auth_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        data = body["data"]
        assert data["enabled"] is False  # 测试环境 MESSAGE_WS_ENABLED=false
        assert data["started"] is False
        assert data["connected"] is False
        assert data["state"] == "disconnected"

    def test_start_skipped_when_disabled(self, test_client, auth_headers) -> None:
        """未启用配置时启动被跳过（返回提示而非报错）"""
        response = test_client.post("/message/ws/start", headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["data"]["started"] is False

    def test_send_text_requires_connection(self, test_client, auth_headers) -> None:
        """服务未启动时发送应返回服务不可用"""
        response = test_client.post("/message/ws/send/text", headers=auth_headers, json={"text": "hi", "group_id": 1})
        assert response.status_code == 503

    def test_send_text_validates_target(self, test_client, auth_headers) -> None:
        """不指定发送目标应返回参数错误"""
        response = test_client.post("/message/ws/send/text", headers=auth_headers, json={"text": "hi"})
        assert response.status_code in (400, 422)

    def test_record_list_empty(self, test_client, auth_headers) -> None:
        response = test_client.get("/message/ws/record/list", headers=auth_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert body["data"]["total"] == 0


# ================================================= #
# *************** 接收信息日志打印 ****************** #
# ================================================= #


class TestEventLogging:
    """处理后的统一消息打印（service._log_event，输出结构与 message.py 类一致）"""

    @staticmethod
    def _capture(level: str = "INFO"):
        """临时挂一个 loguru sink 捕获输出，返回 (捕获列表, 清理函数)"""
        from loguru import logger as loguru_logger

        captured: list[str] = []
        sink_id = loguru_logger.add(lambda m: captured.append(str(m)), level=level, format="{message}")
        return captured, lambda: loguru_logger.remove(sink_id)

    def test_group_message_logged_as_full_structure(self) -> None:
        """群消息打印为完整结构（含 message_type/group_id/sender 等全部字段）"""
        service = MessageWebSocketService()
        captured, cleanup = self._capture()
        try:
            message = GroupMessage(
                message_id=1,
                time=0,
                user_id=1442348458,
                self_id=1974059694,
                raw_message="你好",
                message=[MessageSegment(type="text", data={"text": "你好\n世界"})],
                sender=Sender(user_id=1442348458, nickname="G", role="owner"),
                group_id=680896908,
                group_name="测试群",
            )
            service._log_event(message)
        finally:
            cleanup()
        assert len(captured) == 1
        line = captured[0]
        assert '"message_type": "group"' in line
        assert '"group_id": 680896908' in line
        assert '"group_name": "测试群"' in line
        assert '"nickname": "G"' in line
        assert '"type": "text"' in line

    def test_message_sent_logged(self) -> None:
        """机器人自己发送的消息回报同样打印完整结构（post_type 区分）"""
        service = MessageWebSocketService()
        captured, cleanup = self._capture()
        try:
            message = GroupMessage(
                message_id=2,
                time=0,
                user_id=1974059694,
                self_id=1974059694,
                raw_message="回复内容",
                message=[MessageSegment(type="text", data={"text": "回复内容"})],
                sender=Sender(user_id=1974059694, nickname="花卷"),
                group_id=680896908,
                group_name="测试群",
                post_type="message_sent",
            )
            service._log_event(message)
        finally:
            cleanup()
        assert any('"post_type": "message_sent"' in c for c in captured)

    def test_heartbeat_is_debug_level(self) -> None:
        """心跳为 DEBUG 级（INFO 捕获不到，避免刷屏）"""
        service = MessageWebSocketService()
        captured_info, cleanup_info = self._capture("INFO")
        captured_debug, cleanup_debug = self._capture("DEBUG")
        try:
            heartbeat = HeartbeatMessage(time=0, self_id=1974059694, online=True, good=True, interval=30000)
            service._log_event(heartbeat)
        finally:
            cleanup_info()
            cleanup_debug()
        assert captured_info == []
        assert any('"message_type": "heartbeat"' in c and '"interval": 30000' in c for c in captured_debug)

    def test_log_disabled_by_config(self, monkeypatch) -> None:
        """MESSAGE_WS_LOG_MESSAGES=False 时不输出"""
        from app.config.setting import settings

        monkeypatch.setattr(settings, "MESSAGE_WS_LOG_MESSAGES", False)
        service = MessageWebSocketService()
        captured, cleanup = self._capture()
        try:
            message = GroupMessage(
                message_id=1,
                time=0,
                user_id=1,
                self_id=2,
                raw_message="hi",
                message=[],
                sender=Sender(user_id=1, nickname="x"),
                group_id=100,
            )
            service._log_event(message)
        finally:
            cleanup()
        assert captured == []
