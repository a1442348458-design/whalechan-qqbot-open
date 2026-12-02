"""访问名单子模块 ORM 数据表。

- ``qqbot_access_rule``：访问名单（插件级黑/白名单 与 系统级全局黑名单，群与人分开记录）。
"""

from sqlalchemy import BigInteger, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import ModelMixin


class QqBotAccessRuleModel(ModelMixin):
    """QQ 机器人访问名单表

    - ``scope=plugin``：插件级名单（配合 ``qqbot_plugin.scope_mode`` 的黑/白名单判定），
      名单内的群/人「不允许」或「仅允许」使用该插件；
    - ``scope=global``：系统级全局黑名单（不分插件），命中的群/人所有消息都不处理。

    群与用户分开记录（``target_type`` 区分），同一目标可分别拉黑。
    """

    __tablename__: str = "qqbot_access_rule"
    __table_args__: dict[str, str] = {"comment": "QQ机器人访问名单表"}

    status: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="状态(0:正常 1:停用)")
    scope: Mapped[str] = mapped_column(String(16), default="plugin", nullable=False, index=True, comment="名单层级(plugin:插件级 global:系统级)")
    plugin_name: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True, comment="插件名(系统级为空)")
    target_type: Mapped[str] = mapped_column(String(16), default="group", nullable=False, comment="目标类型(group:群 private:用户)")
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="目标ID(群号/用户QQ号)")
    remark: Mapped[str] = mapped_column(String(255), default="", nullable=False, comment="备注")
