"""鹿历与拼刀的持久化模型，复用项目数据库。"""

from datetime import date

from sqlalchemy import BigInteger, CheckConstraint, Date, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import ModelMixin


class DeerRecord(ModelMixin):
    __tablename__ = "qqbot_deer_record"
    __table_args__ = (UniqueConstraint("user_id", "day", name="uq_deer_record_user_day"),
                      Index("ix_deer_record_backfill_month", "user_id", "backfill_month"),
                      CheckConstraint("status IN ('撸','戒撸')", name="record_status"),
                      {"comment": "鹿历每日打卡"})

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    # 同一天只保留一行；鹿可以重复，用 times 记当天第几次，戒鹿恒为 1。
    times: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    backfill_month: Mapped[str] = mapped_column(String(7), default="", server_default=text("''"), nullable=False)


class DeerPlayer(ModelMixin):
    __tablename__ = "qqbot_deer_player"
    __table_args__ = ({"comment": "鹿历玩家档案"},)

    user_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    nickname: Mapped[str] = mapped_column(String(40), default="", server_default=text("''"), nullable=False)
    length: Mapped[int] = mapped_column(Integer, default=1000, server_default="1000", nullable=False)
    injury: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    recover_at: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0", nullable=False)
    cooldown_until: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0", nullable=False)
    lift_until: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0", nullable=False)
    wins: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    losses: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)


class DeerGroupPlayer(ModelMixin):
    __tablename__ = "qqbot_deer_group_player"
    __table_args__ = (UniqueConstraint("group_id", "user_id", name="uq_deer_group_player"),
                      {"comment": "鹿历群参与玩家"})

    group_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
