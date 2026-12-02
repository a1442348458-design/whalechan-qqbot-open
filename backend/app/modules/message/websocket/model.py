"""消息模块 ORM 数据表。

职责边界：
- 只定义数据表结构，不承载网络协议、不处理消息。
"""

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import ModelMixin


class MessageRecordModel(ModelMixin):
    """消息收发记录表"""

    __tablename__: str = "message_record"
    __table_args__: dict[str, str] = {"comment": "消息收发记录表"}

    status: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="状态(0:正常 1:异常)")
    direction: Mapped[str] = mapped_column(String(8), nullable=False, index=True, comment="方向(recv:接收 send:发送)")
    message_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True, comment="消息类型(group/private/meta/heartbeat/unknown)")
    sub_type: Mapped[str] = mapped_column(String(16), default="", nullable=False, comment="子类型(normal/friend/connect/heartbeat/message_sent等)")
    message_id: Mapped[int | None] = mapped_column(BigInteger, default=None, nullable=True, comment="外部消息ID")
    self_id: Mapped[int | None] = mapped_column(BigInteger, default=None, nullable=True, comment="机器人账号")
    user_id: Mapped[int | None] = mapped_column(BigInteger, default=None, nullable=True, index=True, comment="发送者/目标用户ID")
    group_id: Mapped[int | None] = mapped_column(BigInteger, default=None, nullable=True, index=True, comment="群ID")
    group_name: Mapped[str] = mapped_column(String(128), default="", nullable=False, comment="群名称")
    nickname: Mapped[str] = mapped_column(String(64), default="", nullable=False, comment="发送者昵称")
    card: Mapped[str] = mapped_column(String(64), default="", nullable=False, comment="群名片")
    role: Mapped[str] = mapped_column(String(16), default="", nullable=False, comment="群内角色")
    raw_message: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="纯文本内容")
    message: Mapped[list | None] = mapped_column(JSON, default=None, nullable=True, comment="消息段数组")
    event_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None, nullable=True, comment="事件发生时间")
