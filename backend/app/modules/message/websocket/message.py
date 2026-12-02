"""消息统一模型（内部领域模型）。

职责边界：
- 本模块只定义「转换完成后」的统一数据结构，以及基于数据本身的只读辅助方法；
- 外部协议（JSON）的解析与转换在 ``adapter.py``；
- 按类型的处理器分发在 ``handler.py``。

每个消息都带 ``message_type`` 属性，分发器据此路由：
``group`` / ``private`` / ``heartbeat`` / ``meta`` / ``notice`` / ``request`` / ``unknown``。
"""

import json
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Sender:
    """消息发送者"""

    user_id: int
    nickname: str = ""
    card: str = ""          # 群名片
    role: str = ""          # 群内角色（owner/admin/member，仅群聊）

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MessageSegment:
    """消息片段（文本、图片、表情、回复、@ 等）"""

    type: str               # text / image / face / reply / at ...
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PrivateMessage:
    """私聊消息"""

    message_id: int
    time: int
    user_id: int           # 发送者 QQ
    self_id: int           # 机器人 QQ
    raw_message: str       # 纯文本消息
    message: list[MessageSegment]  # 结构化消息段
    sender: Sender
    target_id: int = 0     # 私聊目标（同 user_id）
    sub_type: str = "friend"      # friend/group/other（协议子类型）
    post_type: str = "message"  # message(他人发送) / message_sent(机器人自己发送)

    @property
    def message_type(self) -> str:
        return "private"

    @property
    def plain_text(self) -> str:
        """拼接全部 text 段后的纯文本（其他类型片段忽略）"""
        return "".join(str(seg.data.get("text", "")) for seg in self.message if seg.type == "text")

    @property
    def is_self_sent(self) -> bool:
        """是否为机器人自己发送的消息（避免自问自答死循环的第一道防线）"""
        return self.post_type == "message_sent" or self.user_id == self.self_id

    def to_dict(self) -> dict:
        d = asdict(self)
        d["message_type"] = self.message_type
        return d

    def __repr__(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


@dataclass
class GroupMessage:
    """群聊消息"""

    message_id: int
    time: int
    user_id: int           # 发送者 QQ
    self_id: int           # 机器人 QQ
    raw_message: str       # 纯文本消息
    message: list[MessageSegment]  # 结构化消息段
    sender: Sender
    group_id: int
    group_name: str = ""
    sub_type: str = "normal"      # normal/anonymous/notice（协议子类型）
    post_type: str = "message"  # message(他人发送) / message_sent(机器人自己发送)

    @property
    def message_type(self) -> str:
        return "group"

    @property
    def plain_text(self) -> str:
        """拼接全部 text 段后的纯文本（其他类型片段忽略）"""
        return "".join(str(seg.data.get("text", "")) for seg in self.message if seg.type == "text")

    @property
    def is_self_sent(self) -> bool:
        """是否为机器人自己发送的消息（避免自问自答死循环的第一道防线）"""
        return self.post_type == "message_sent" or self.user_id == self.self_id

    def to_dict(self) -> dict:
        d = asdict(self)
        d["message_type"] = self.message_type
        return d

    def __repr__(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


@dataclass
class HeartbeatMessage:
    """心跳事件（meta_event / heartbeat）"""

    time: int
    self_id: int
    online: bool = False   # 是否在线
    good: bool = False     # 状态是否正常
    interval: int = 0      # 心跳间隔（毫秒）

    @property
    def message_type(self) -> str:
        return "heartbeat"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["message_type"] = self.message_type
        return d

    def __repr__(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


@dataclass
class MetaEventMessage:
    """元事件（meta_event，如生命周期 lifecycle/connect）"""

    time: int
    self_id: int
    meta_event_type: str    # lifecycle / ...
    sub_type: str = ""      # connect / enable / disable ...

    @property
    def message_type(self) -> str:
        return "meta"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["message_type"] = self.message_type
        return d

    def __repr__(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


@dataclass
class NoticeMessage:
    """通知事件（post_type=notice）。

    常见取值（NapCat / OneBot 11）：
    - ``notice_type=group_increase``：`sub_type` 为 ``invite``（被邀请入群）或 ``approve``（管理员审批通过），
      ``user_id`` 是入群者（机器人自己被拉进群时等于 ``self_id``），``operator_id`` 是邀请人/审批管理员；
    - ``group_decrease``：`sub_type` 为 ``leave`` / ``kick`` / ``kick_me``；
    - ``group_ban`` / ``group_recall`` / ``group_card`` / ``friend_add`` 等。

    本模型只建模通用字段，未建模字段保留在 ``raw`` 中供扩展排查。
    """

    time: int
    self_id: int
    notice_type: str
    sub_type: str = ""
    group_id: int = 0
    user_id: int = 0        # 事件主体（入群者/退群者/被禁言者/好友）
    operator_id: int = 0    # 操作者（邀请人/审批管理员/撤回者）
    message_id: int = 0
    duration: int = 0       # 禁言时长（秒）
    raw: dict = field(default_factory=dict)
    target_id: int = 0      # 戳一戳等通知的目标账号

    @property
    def message_type(self) -> str:
        return "notice"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["message_type"] = self.message_type
        return d

    def __repr__(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


@dataclass
class RequestMessage:
    """请求事件（post_type=request）。

    群相关请求：``request_type=group``，``sub_type`` 为 ``add``（他人申请加群）
    或 ``invite``（机器人被邀请入群）；``flag`` 用于调用 ``set_group_add_request`` 同意/拒绝。
    """

    time: int
    self_id: int
    request_type: str
    sub_type: str = ""
    group_id: int = 0
    user_id: int = 0        # 申请者 / 邀请人
    comment: str = ""
    flag: str = ""
    raw: dict = field(default_factory=dict)

    @property
    def message_type(self) -> str:
        return "request"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["message_type"] = self.message_type
        return d

    def __repr__(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


@dataclass
class UnknownMessage:
    """未识别的载荷兜底：保留原始数据供排查"""

    raw: Any = None

    @property
    def message_type(self) -> str:
        return "unknown"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["message_type"] = self.message_type
        return d

    def __repr__(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, default=str)


#: 统一消息联合类型（adapter 解析产物 / handler 分发对象）
UnifiedMessage = PrivateMessage | GroupMessage | HeartbeatMessage | MetaEventMessage | NoticeMessage | RequestMessage | UnknownMessage
