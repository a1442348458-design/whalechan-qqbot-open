"""入群审核：机器人被拉进群时私聊通知主人，由主人决定留下还是退群。

NapCat / OneBot 11 的两种入群事件：

- ``post_type=notice`` + ``notice_type=group_increase``：机器人**已经在群里**
  （``user_id`` 等于 ``self_id``，``operator_id`` 是邀请人），此时只能「留下」或「退群」；
- ``post_type=request`` + ``request_type=group`` + ``sub_type=invite``：机器人**尚未入群**，
  ``flag`` 用于 ``set_group_add_request`` 同意 / 拒绝（NapCat 关闭自动同意时才会收到）。

主人在私聊中回复命令（群聊内静默忽略，避免群成员误触）：

- ``#同意进群 <群号>``：请求场景下同意邀请；已在群里则确认留下；
- ``#拒绝进群 <群号>``：请求场景下拒绝邀请；已在群里则主动退群；
- ``#待审群``：查看全部待确认记录。

待审记录只保存在进程内：重启后记录会丢，但「同意 / 拒绝」仍按机器人当前所在群判定，
不会影响主人让机器人退群。
"""

import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.core.logger import logger
from app.modules.message.websocket.message import GroupMessage, NoticeMessage, PrivateMessage, RequestMessage

#: 命令别名 -> 动作（内置命令，优先于插件命令）
_COMMAND_ALIASES: dict[str, str] = {
    "同意进群": "approve",
    "允许进群": "approve",
    "拒绝进群": "deny",
    "不同意进群": "deny",
    "待审群": "list",
    "入群审核": "list",
}

#: 待审记录保留时长（秒）：超过后自动清理，避免长期堆积
_PENDING_TTL = 24 * 3600
#: 「已同意邀请、等待入群」记录的保留时长（秒）：入群事件迟迟不来时兜底清理
_APPROVED_TTL = 30 * 60

_GROUP_ID_PATTERN = re.compile(r"(?<!\d)\d{5,12}(?!\d)")


class JoinReviewHost(Protocol):
    """入群审核所需宿主能力（由 QqBotService 实现）"""

    async def send_text(self, text: str, *, group_id: int | None = None, user_id: int | None = None, reply_to: int | None = None) -> Any:
        """发送文本消息"""

    async def get_ai_runtime_config(self) -> dict[str, Any] | None:
        """读取机器人配置（含 owner_qq）"""

    async def get_group_info(self, group_id: int) -> dict[str, Any] | None:
        """查询群信息"""

    async def get_group_list(self) -> list[dict[str, Any]]:
        """查询机器人加入的群列表"""

    async def get_group_member_nickname(self, group_id: int, user_id: int) -> str:
        """查询群成员昵称"""

    async def get_stranger_nickname(self, user_id: int) -> str:
        """查询陌生人昵称"""

    async def set_group_add_request(self, flag: str, *, sub_type: str = "invite", approve: bool = True) -> None:
        """同意 / 拒绝群邀请"""

    async def leave_group(self, group_id: int) -> None:
        """退出群聊"""


@dataclass
class PendingJoin:
    """一条待主人确认的入群记录"""

    group_id: int
    group_name: str = ""
    inviter_id: int = 0
    inviter_name: str = ""
    source: str = "notice"  # notice=已在群里 / request=尚未入群
    flag: str = ""  # request 事件的请求标识
    approved: bool = False
    event_time: int = 0
    created_at: float = field(default_factory=time.time)

    @property
    def inviter_label(self) -> str:
        """邀请人展示名：昵称(QQ) / QQ / 未知"""
        if self.inviter_id <= 0:
            return "未知邀请人"
        return f"{self.inviter_name}({self.inviter_id})" if self.inviter_name else str(self.inviter_id)

    @property
    def status_text(self) -> str:
        return "已同意，等待入群" if self.approved else "待确认"


class JoinReview:
    """入群审核状态机（进程内单例，挂在 QqBotService 上）。"""

    def __init__(self, host: JoinReviewHost) -> None:
        self._host = host
        self._pending: dict[int, PendingJoin] = {}

    # ================================================= #
    # ******************* 事件接入 ********************* #
    # ================================================= #

    async def handle_notice(self, message: NoticeMessage) -> None:
        """处理通知事件：只关心「机器人自己被拉进群 / 被移出群」。"""
        self._prune()
        if message.notice_type == "group_decrease":
            if message.group_id and message.user_id == message.self_id:
                self._pending.pop(message.group_id, None)
            return
        if message.notice_type != "group_increase":
            return

        self_id = int(message.self_id or 0)
        group_id = int(message.group_id or 0)
        if self_id <= 0 or group_id <= 0 or int(message.user_id or 0) != self_id:
            return  # 普通群成员入群，不涉及机器人

        pending = self._pending.get(group_id)
        if pending is not None and pending.approved:
            # 主人刚刚同意过邀请，入群事件属于同一次流程：不再重复询问
            self._pending.pop(group_id, None)
            logger.info("入群审核：主人已同意，机器人已进入群 {}", group_id)
            return

        owner_qq = await self._owner_qq()
        inviter_id = int(message.operator_id or 0)
        if inviter_id in (0, self_id):
            inviter_id = 0
        if owner_qq > 0 and inviter_id == owner_qq:
            self._pending.pop(group_id, None)
            logger.info("入群审核：主人邀请机器人进入群 {}，直接放行", group_id)
            return

        group_name = await self._group_name(group_id)
        inviter_name = await self._member_name(group_id, inviter_id) if inviter_id else ""
        record = PendingJoin(
            group_id=group_id,
            group_name=group_name,
            inviter_id=inviter_id,
            inviter_name=inviter_name,
            source="notice",
            event_time=int(message.time or time.time()),
        )
        self._pending[group_id] = record
        logger.info(
            "入群审核：机器人被 {} 拉进群 {}「{}」，等待主人确认",
            record.inviter_label,
            group_id,
            group_name,
        )
        await self._notify_owner(owner_qq, self._render_joined(record))

    async def handle_request(self, message: RequestMessage) -> None:
        """处理请求事件：群邀请（机器人尚未入群）交给主人决定。"""
        self._prune()
        if message.request_type != "group" or message.sub_type != "invite":
            return
        group_id = int(message.group_id or 0)
        inviter_id = int(message.user_id or 0)
        flag = str(message.flag or "")
        if group_id <= 0 or not flag:
            return

        owner_qq = await self._owner_qq()
        if owner_qq > 0 and inviter_id == owner_qq:
            # 主人亲自邀请：意图明确，直接同意（入群事件到达后清理标记）
            try:
                await self._host.set_group_add_request(flag, sub_type="invite", approve=True)
            except Exception as e:
                logger.warning("入群审核：自动同意主人邀请失败 | group={} | {}", group_id, e)
                return
            self._pending[group_id] = PendingJoin(
                group_id=group_id,
                inviter_id=inviter_id,
                source="request",
                flag=flag,
                approved=True,
                event_time=int(message.time or time.time()),
            )
            logger.info("入群审核：主人邀请机器人加入群 {}，已自动同意", group_id)
            return

        record = PendingJoin(
            group_id=group_id,
            group_name=await self._group_name(group_id),
            inviter_id=inviter_id,
            inviter_name=await self._stranger_name(inviter_id),
            source="request",
            flag=flag,
            event_time=int(message.time or time.time()),
        )
        self._pending[group_id] = record
        logger.info("入群审核：{} 邀请机器人加入群 {}，等待主人确认", record.inviter_label, group_id)
        await self._notify_owner(owner_qq, self._render_invited(record, message.comment))

    # ================================================= #
    # ******************* 主人命令 ********************* #
    # ================================================= #

    async def try_handle_command(self, message: GroupMessage | PrivateMessage, command: str, args_text: str) -> str | None:
        """尝试处理入群审核命令。

        Returns:
            ``None`` 表示不是审核命令（继续走插件命令路由）；
            字符串表示已处理——空串表示静默（不回复），非空为回复文案。
        """
        action = _COMMAND_ALIASES.get(command)
        if action is None:
            return None
        # 只在私聊响应：群聊里的审核命令静默忽略，避免群成员误触与刷屏
        if not isinstance(message, PrivateMessage):
            return ""

        self._prune()
        owner_qq = await self._owner_qq()
        if owner_qq <= 0:
            return "后台「机器人配置」还没有填写主人 QQ，入群审核暂时无法使用。"
        if int(message.user_id or 0) != owner_qq:
            return "只有机器人主人可以操作入群审核。"

        if action == "list":
            return self.render_pending()

        group_id = self._parse_group_id(args_text)
        if group_id is None:
            return f"用法：#{command} 群号，例如 #{command} 123456"
        if action == "approve":
            return await self._approve(group_id)
        return await self._deny(group_id)

    def render_pending(self) -> str:
        """待审列表文案（无记录时给出明确提示）。"""
        self._prune()
        if not self._pending:
            return "目前没有待确认的入群邀请。"
        rows = sorted(self._pending.values(), key=lambda item: item.created_at)
        lines = [f"待确认的入群（{len(rows)}）："]
        for index, record in enumerate(rows, start=1):
            name = f"「{record.group_name}」" if record.group_name else ""
            lines.append(
                f"{index}. {record.group_id}{name} — {record.inviter_label} · {self._format_time(record.event_time)} · {record.status_text}",
            )
        lines.append("回复 #同意进群 群号 或 #拒绝进群 群号")
        return "\n".join(lines)

    async def _approve(self, group_id: int) -> str:
        pending = self._pending.get(group_id)
        if pending is not None and pending.approved:
            return f"已经同意过这个邀请，正在等待加入群 {group_id}。"
        if pending is not None and pending.source == "request" and pending.flag:
            try:
                await self._host.set_group_add_request(pending.flag, sub_type="invite", approve=True)
            except Exception as e:
                logger.warning("入群审核：同意邀请失败 | group={} | {}", group_id, e)
                return f"同意加入群 {group_id} 失败：{e}"
            pending.approved = True
            return f"已同意邀请，正在加入群 {group_id}。"

        if await self._is_member(group_id):
            name = await self._group_name(group_id)
            self._pending.pop(group_id, None)
            suffix = f"「{name}」" if name else ""
            return f"已确认：我继续留在群 {group_id}{suffix}。"

        self._pending.pop(group_id, None)
        return f"我目前不在群 {group_id}，也没有找到它的入群邀请。"

    async def _deny(self, group_id: int) -> str:
        pending = self._pending.get(group_id)
        if pending is not None and pending.approved and not await self._is_member(group_id):
            return f"已经同意过这个邀请，正在等待加入群 {group_id}；入群后可再回复 #拒绝进群 {group_id} 让我退出。"
        if pending is not None and pending.source == "request" and pending.flag and not pending.approved:
            try:
                await self._host.set_group_add_request(pending.flag, sub_type="invite", approve=False)
            except Exception as e:
                logger.warning("入群审核：拒绝邀请失败 | group={} | {}", group_id, e)
                return f"拒绝加入群 {group_id} 失败：{e}"
            self._pending.pop(group_id, None)
            return f"已拒绝加入群 {group_id}。"

        if await self._is_member(group_id):
            try:
                await self._host.leave_group(group_id)
            except Exception as e:
                logger.warning("入群审核：退出群失败 | group={} | {}", group_id, e)
                return f"退出群 {group_id} 失败：{e}"
            self._pending.pop(group_id, None)
            return f"已退出群 {group_id}。"

        self._pending.pop(group_id, None)
        return f"我目前不在群 {group_id}。"

    # ================================================= #
    # ******************* 内部工具 ********************* #
    # ================================================= #

    async def _owner_qq(self) -> int:
        try:
            config = await self._host.get_ai_runtime_config()
        except Exception as e:
            logger.warning("入群审核：读取机器人配置失败 | {}", e)
            return 0
        return int((config or {}).get("owner_qq") or 0)

    async def _notify_owner(self, owner_qq: int, text: str) -> bool:
        """私聊通知主人；未配置主人或发送失败只记日志（不影响群内状态）。"""
        if owner_qq <= 0:
            logger.warning("入群审核：未配置主人 QQ，无法发送审核通知")
            return False
        try:
            await self._host.send_text(text, user_id=owner_qq)
        except Exception as e:
            logger.warning("入群审核：通知主人失败 | owner={} | {}", owner_qq, e)
            return False
        logger.info("入群审核：已私聊通知主人 {}", owner_qq)
        return True

    async def _group_name(self, group_id: int) -> str:
        try:
            info = await self._host.get_group_info(group_id)
        except Exception as e:
            logger.debug("入群审核：查询群信息失败 | group={} | {}", group_id, e)
            info = None
        if info:
            return str(info.get("group_name") or "")
        try:
            for item in await self._host.get_group_list():
                if int(item.get("group_id") or 0) == group_id:
                    return str(item.get("group_name") or "")
        except Exception as e:
            logger.debug("入群审核：查询群列表失败 | {}", e)
        return ""

    async def _member_name(self, group_id: int, user_id: int) -> str:
        try:
            return await self._host.get_group_member_nickname(group_id, user_id)
        except Exception as e:
            logger.debug("入群审核：查询群成员昵称失败 | group={} user={} | {}", group_id, user_id, e)
            return ""

    async def _stranger_name(self, user_id: int) -> str:
        try:
            return await self._host.get_stranger_nickname(user_id)
        except Exception as e:
            logger.debug("入群审核：查询用户昵称失败 | user={} | {}", user_id, e)
            return ""

    async def _is_member(self, group_id: int) -> bool:
        try:
            groups = await self._host.get_group_list()
        except Exception as e:
            logger.warning("入群审核：查询群列表失败 | group={} | {}", group_id, e)
            return False
        return any(int(item.get("group_id") or 0) == group_id for item in groups)

    def _prune(self) -> None:
        now = time.time()
        for group_id, record in list(self._pending.items()):
            ttl = _APPROVED_TTL if record.approved else _PENDING_TTL
            if now - record.created_at > ttl:
                self._pending.pop(group_id, None)

    @staticmethod
    def _parse_group_id(args_text: str) -> int | None:
        match = _GROUP_ID_PATTERN.search(args_text or "")
        return int(match.group()) if match else None

    @staticmethod
    def _format_time(timestamp: int) -> str:
        try:
            return datetime.fromtimestamp(int(timestamp)).strftime("%Y-%m-%d %H:%M")
        except (OverflowError, OSError, ValueError):
            return "未知时间"

    def _review_hint(self, group_id: int) -> str:
        return f"回复 #同意进群 {group_id} 留下\n回复 #拒绝进群 {group_id} 退群\n回复 #待审群 查看全部待确认"

    def _render_joined(self, record: PendingJoin) -> str:
        lines = [
            "【入群审核】有人把我拉进了新群，需要你确认是否留下：",
            f"群号：{record.group_id}",
        ]
        if record.group_name:
            lines.append(f"群名：{record.group_name}")
        lines.extend(
            [
                f"邀请人：{record.inviter_label}",
                f"时间：{self._format_time(record.event_time)}",
                "",
                self._review_hint(record.group_id),
            ],
        )
        return "\n".join(lines)

    def _render_invited(self, record: PendingJoin, comment: str) -> str:
        lines = [
            "【入群邀请】有人邀请我加入新群，需要你确认：",
            f"群号：{record.group_id}",
        ]
        if record.group_name:
            lines.append(f"群名：{record.group_name}")
        lines.append(f"邀请人：{record.inviter_label}")
        if comment:
            lines.append(f"附言：{comment}")
        lines.extend(["", self._review_hint(record.group_id)])
        return "\n".join(lines)
