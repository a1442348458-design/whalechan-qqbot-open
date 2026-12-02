"""入群审核：机器人被拉进群后通知主人，由主人决定留下还是退群。

覆盖范围：
- notice / request 事件的解析（NapCat / OneBot 11 字段）；
- 通知主人、待审记录、同意 / 拒绝 / 待审列表命令；
- 通过消息服务注入真实帧，走完整分发链路。
"""

import asyncio
import json
from contextlib import suppress
from unittest.mock import AsyncMock

from app.modules.message.websocket.message import GroupMessage, NoticeMessage, PrivateMessage, RequestMessage, Sender
from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.core.join_review import JoinReview
from app.modules.qqbot.core.service import QqBotService

OWNER_QQ = 10001
GROUP_ID = 680896908
BOT_QQ = 1974059694

GROUP_INCREASE_BOT_EVENT = {
    "time": 1791600600,
    "self_id": BOT_QQ,
    "post_type": "notice",
    "notice_type": "group_increase",
    "sub_type": "invite",
    "group_id": GROUP_ID,
    "operator_id": 1442348458,
    "user_id": BOT_QQ,
}

GROUP_INVITE_REQUEST_EVENT = {
    "time": 1791600610,
    "self_id": BOT_QQ,
    "post_type": "request",
    "request_type": "group",
    "sub_type": "invite",
    "group_id": GROUP_ID,
    "user_id": 1442348458,
    "comment": "来玩",
    "flag": "flag-abc",
}


class FakeHost:
    """入群审核宿主替身：记录发送内容与群操作，不连接网络。"""

    def __init__(self, *, owner_qq: int = OWNER_QQ, groups: list[dict] | None = None, send_error: bool = False) -> None:
        self.owner_qq = owner_qq
        self.groups = groups if groups is not None else [{"group_id": GROUP_ID, "group_name": "摸鱼群"}]
        self.send_error = send_error
        self.sent: list[tuple[int | None, str]] = []
        self.add_requests: list[tuple[str, str, bool]] = []
        self.left: list[int] = []
        self.notified = asyncio.Event()

    async def send_text(self, text: str, *, group_id: int | None = None, user_id: int | None = None, reply_to: int | None = None):
        if self.send_error:
            raise RuntimeError("私聊失败")
        self.sent.append((user_id, text))
        self.notified.set()

    async def get_ai_runtime_config(self):
        return {"owner_qq": self.owner_qq}

    async def get_group_info(self, group_id: int):
        for group in self.groups:
            if group["group_id"] == group_id:
                return group
        return None

    async def get_group_list(self):
        return self.groups

    async def get_group_member_nickname(self, group_id: int, user_id: int) -> str:
        return "小明"

    async def get_stranger_nickname(self, user_id: int) -> str:
        return "小红"

    async def set_group_add_request(self, flag: str, *, sub_type: str = "invite", approve: bool = True) -> None:
        self.add_requests.append((flag, sub_type, approve))

    async def leave_group(self, group_id: int) -> None:
        self.left.append(group_id)


def make_notice(*, user_id: int = BOT_QQ, operator_id: int = 1442348458, notice_type: str = "group_increase") -> NoticeMessage:
    return NoticeMessage(
        time=1791600600,
        self_id=BOT_QQ,
        notice_type=notice_type,
        sub_type="invite",
        group_id=GROUP_ID,
        user_id=user_id,
        operator_id=operator_id,
    )


def make_request(*, user_id: int = 1442348458, flag: str = "flag-abc") -> RequestMessage:
    return RequestMessage(
        time=1791600610,
        self_id=BOT_QQ,
        request_type="group",
        sub_type="invite",
        group_id=GROUP_ID,
        user_id=user_id,
        comment="来玩",
        flag=flag,
    )


def make_private(user_id: int = OWNER_QQ) -> PrivateMessage:
    return PrivateMessage(
        message_id=1,
        time=1791600700,
        user_id=user_id,
        self_id=BOT_QQ,
        raw_message="",
        message=[],
        sender=Sender(user_id=user_id, nickname="主人"),
        target_id=user_id,
    )


# ================================================= #
# ******************* 通知主人 ********************* #
# ================================================= #


class TestNotifyOwner:
    async def test_bot_joining_group_notifies_owner(self) -> None:
        host = FakeHost()
        review = JoinReview(host)
        await review.handle_notice(make_notice())

        assert len(host.sent) == 1
        target, text = host.sent[0]
        assert target == OWNER_QQ
        assert str(GROUP_ID) in text
        assert "摸鱼群" in text
        assert "小明(1442348458)" in text
        assert f"#同意进群 {GROUP_ID}" in text
        assert f"#拒绝进群 {GROUP_ID}" in text
        assert "目前没有待确认的入群邀请" not in review.render_pending()

    async def test_other_member_joining_is_ignored(self) -> None:
        host = FakeHost()
        await JoinReview(host).handle_notice(make_notice(user_id=1442348458))
        assert host.sent == []
        assert "目前没有待确认" in JoinReview(host).render_pending()

    async def test_owner_invite_skips_review(self) -> None:
        host = FakeHost()
        review = JoinReview(host)
        await review.handle_notice(make_notice(operator_id=OWNER_QQ))
        assert host.sent == []
        assert "目前没有待确认" in review.render_pending()

    async def test_missing_owner_does_not_break(self) -> None:
        host = FakeHost(owner_qq=0)
        review = JoinReview(host)
        await review.handle_notice(make_notice())
        assert host.sent == []
        # 仍记录待审，主人后续可通过命令处理
        assert str(GROUP_ID) in review.render_pending()

    async def test_owner_send_failure_is_swallowed(self) -> None:
        host = FakeHost(send_error=True)
        await JoinReview(host).handle_notice(make_notice())  # 不抛异常


# ================================================= #
# *************** 同意 / 拒绝 / 待审 *************** #
# ================================================= #


class TestOwnerCommands:
    async def test_approve_keeps_bot_in_group(self) -> None:
        host = FakeHost()
        review = JoinReview(host)
        await review.handle_notice(make_notice())

        reply = await review.try_handle_command(make_private(), "同意进群", str(GROUP_ID))
        assert reply is not None and "继续留在群" in reply
        assert host.left == []
        assert "目前没有待确认" in review.render_pending()

    async def test_deny_leaves_group(self) -> None:
        host = FakeHost()
        review = JoinReview(host)
        await review.handle_notice(make_notice())

        reply = await review.try_handle_command(make_private(), "拒绝进群", str(GROUP_ID))
        assert reply is not None and "已退出群" in reply
        assert host.left == [GROUP_ID]

    async def test_non_owner_cannot_operate(self) -> None:
        host = FakeHost()
        review = JoinReview(host)
        await review.handle_notice(make_notice())

        reply = await review.try_handle_command(make_private(user_id=99999), "同意进群", str(GROUP_ID))
        assert reply == "只有机器人主人可以操作入群审核。"
        assert host.left == []
        assert str(GROUP_ID) in review.render_pending()

    async def test_group_command_is_silently_ignored(self) -> None:
        host = FakeHost()
        message = GroupMessage(
            message_id=2,
            time=1791600700,
            user_id=OWNER_QQ,
            self_id=BOT_QQ,
            raw_message="",
            message=[],
            sender=Sender(user_id=OWNER_QQ),
            group_id=GROUP_ID,
        )
        reply = await JoinReview(host).try_handle_command(message, "同意进群", str(GROUP_ID))
        assert reply == ""

    async def test_pending_list_and_usage(self) -> None:
        host = FakeHost()
        review = JoinReview(host)
        await review.handle_notice(make_notice())

        reply = await review.try_handle_command(make_private(), "待审群", "")
        assert reply is not None and str(GROUP_ID) in reply and "待确认" in reply

        usage = await review.try_handle_command(make_private(), "同意进群", "")
        assert usage is not None and "用法" in usage

    async def test_unknown_command_is_not_handled(self) -> None:
        review = JoinReview(FakeHost())
        assert await review.try_handle_command(make_private(), "天气", "北京") is None


# ================================================= #
# ******************* 群邀请请求 ******************* #
# ================================================= #


class TestGroupInviteRequest:
    async def test_request_notifies_owner_with_flag(self) -> None:
        host = FakeHost(groups=[])
        review = JoinReview(host)
        await review.handle_request(make_request())

        assert len(host.sent) == 1
        text = host.sent[0][1]
        assert "入群邀请" in text and str(GROUP_ID) in text
        assert "小红(1442348458)" in text and "附言：来玩" in text

        reply = await review.try_handle_command(make_private(), "同意进群", str(GROUP_ID))
        assert reply is not None and "已同意邀请" in reply
        assert host.add_requests == [("flag-abc", "invite", True)]

    async def test_deny_request_sends_reject(self) -> None:
        host = FakeHost(groups=[])
        review = JoinReview(host)
        await review.handle_request(make_request())

        reply = await review.try_handle_command(make_private(), "拒绝进群", str(GROUP_ID))
        assert reply is not None and "已拒绝加入群" in reply
        assert host.add_requests == [("flag-abc", "invite", False)]

    async def test_approved_request_join_notice_is_not_duplicated(self) -> None:
        host = FakeHost(groups=[])
        review = JoinReview(host)
        await review.handle_request(make_request())
        await review.try_handle_command(make_private(), "同意进群", str(GROUP_ID))

        await review.handle_notice(make_notice())
        assert len(host.sent) == 1  # 只有最初那条邀请通知

    async def test_approve_twice_does_not_repeat_api(self) -> None:
        host = FakeHost(groups=[])
        review = JoinReview(host)
        await review.handle_request(make_request())
        await review.try_handle_command(make_private(), "同意进群", str(GROUP_ID))

        reply = await review.try_handle_command(make_private(), "同意进群", str(GROUP_ID))
        assert reply is not None and "已经同意过" in reply
        assert len(host.add_requests) == 1

    async def test_deny_after_approval_waits_for_join(self) -> None:
        host = FakeHost(groups=[])
        review = JoinReview(host)
        await review.handle_request(make_request())
        await review.try_handle_command(make_private(), "同意进群", str(GROUP_ID))

        reply = await review.try_handle_command(make_private(), "拒绝进群", str(GROUP_ID))
        assert reply is not None and "正在等待加入群" in reply
        assert len(host.add_requests) == 1

    async def test_owner_invite_is_auto_approved(self) -> None:
        host = FakeHost()
        review = JoinReview(host)
        await review.handle_request(make_request(user_id=OWNER_QQ, flag="flag-owner"))
        assert host.add_requests == [("flag-owner", "invite", True)]
        assert host.sent == []


# ================================================= #
# ************** 消息帧 → 分发链路 ***************** #
# ================================================= #


class TestFrameDispatch:
    async def _run_frame(self, frame: dict) -> FakeHost:
        ws = MessageWebSocketService()
        bot = QqBotService()
        host = FakeHost()
        bot._started = True
        bot._message_service = ws
        bot.join_review = JoinReview(host)
        ws.dispatcher.register("notice", bot._on_notice)
        ws.dispatcher.register("request", bot._on_request)
        ws._worker_task = asyncio.create_task(ws._consume_loop())
        try:
            await ws._on_raw(json.dumps(frame))
            await asyncio.wait_for(host.notified.wait(), timeout=3)
        finally:
            ws._worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await ws._worker_task
        return host

    async def test_notice_frame_notifies_owner(self) -> None:
        host = await self._run_frame(GROUP_INCREASE_BOT_EVENT)
        assert len(host.sent) == 1
        assert str(GROUP_ID) in host.sent[0][1]

    async def test_request_frame_notifies_owner(self) -> None:
        host = await self._run_frame(GROUP_INVITE_REQUEST_EVENT)
        assert len(host.sent) == 1
        assert "入群邀请" in host.sent[0][1]


# ================================================= #
# ******* QqBotService 命令路由（真实入口） ******** #
# ================================================= #


class TestServiceCommandRouting:
    async def test_owner_command_reaches_join_review(self) -> None:
        bot = QqBotService()
        host = FakeHost()
        bot.join_review = JoinReview(host)
        bot._reply = AsyncMock()
        await bot.join_review.handle_notice(make_notice())

        await bot._handle_command(make_private(), f"#同意进群 {GROUP_ID}")
        bot._reply.assert_awaited_once()
        assert "继续留在群" in bot._reply.call_args.args[1]

    async def test_plugin_command_still_routes_when_not_review(self) -> None:
        bot = QqBotService()
        bot.join_review = JoinReview(FakeHost())
        bot._reply = AsyncMock()

        await bot._handle_command(make_private(), "#不存在的命令")
        bot._reply.assert_awaited_once()
        assert "未找到命令" in bot._reply.call_args.args[1]
