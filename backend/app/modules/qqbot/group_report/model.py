"""群聊日报子模块 ORM 数据表。

- ``qqbot_group_message``：群消息记录（群日报/周报统计用，按「群 + 时间」检索）。
"""

from sqlalchemy import BigInteger, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import ModelMixin


class QqBotGroupMessageModel(ModelMixin):
    """群消息记录表（一条消息一行；超期记录由群日报插件按保留天数清理）"""

    __tablename__: str = "qqbot_group_message"
    __table_args__ = (
        # 主查询模式：按群 + 时间窗口聚合（日/周报）
        Index("ix_qqbot_group_message_group_created", "group_id", "created_time"),
        {"comment": "QQ群消息记录表(群日报统计用)"},
    )

    group_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="群号")
    group_name: Mapped[str] = mapped_column(String(128), default="", nullable=False, comment="群名称(记录时快照)")
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="发送者QQ号")
    nickname: Mapped[str] = mapped_column(String(128), default="", nullable=False, comment="发送者昵称(记录时快照)")
    text: Mapped[str] = mapped_column(String(500), default="", nullable=False, comment="消息文本(超长截断500字)")
    images: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="图片/表情段数量")
    ats: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="@他人次数")
