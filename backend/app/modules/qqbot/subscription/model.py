"""定时订阅子模块 ORM 数据表。

- ``qqbot_subscription``：定时订阅（针对 QQ 用户的"到点调用插件"能力，由订阅插件驱动）。
"""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import ModelMixin


class QqBotSubscriptionModel(ModelMixin):
    """QQ 机器人定时订阅表

    由订阅插件驱动：按 ``cron`` 定时执行 ``#command args``（调用其他插件），
    并把结果发送到订阅目标（群 / 私聊）。
    """

    __tablename__: str = "qqbot_subscription"
    __table_args__: dict[str, str] = {"comment": "QQ机器人定时订阅表"}

    status: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="状态(0:正常 1:异常)")
    name: Mapped[str] = mapped_column(String(64), default="", nullable=False, comment="订阅名称(展示用)")
    owner_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="创建者账号")
    target_type: Mapped[str] = mapped_column(String(8), nullable=False, comment="发送目标类型(group:群聊 private:私聊)")
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="发送目标ID(群号/账号)")
    command: Mapped[str] = mapped_column(String(64), nullable=False, comment="执行的命令名(不含#)")
    args: Mapped[str] = mapped_column(String(255), default="", nullable=False, comment="命令参数")
    cron: Mapped[str] = mapped_column(String(64), nullable=False, comment="cron表达式(分 时 日 月 周)")
    schedule_text: Mapped[str] = mapped_column(String(64), default="", nullable=False, comment="时间原始表达(如:每天08:00)")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True, comment="是否启用")
    last_run_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None, nullable=True, comment="最近执行时间")
    last_result: Mapped[str] = mapped_column(String(500), default="", nullable=False, comment="最近执行结果(摘要)")
    run_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="累计执行次数")
