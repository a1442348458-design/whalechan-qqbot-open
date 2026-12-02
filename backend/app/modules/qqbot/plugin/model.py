"""插件列表子模块 ORM 数据表。

- ``qqbot_plugin``：插件开关状态持久化（是否启用 / 是否可作为 AI 工具 / 名单模式）。
"""

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import ModelMixin


class QqBotPluginStateModel(ModelMixin):
    """QQ 机器人插件状态表"""

    __tablename__: str = "qqbot_plugin"
    __table_args__: dict[str, str] = {"comment": "QQ机器人插件状态表"}

    status: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="状态(0:正常 1:异常)")
    plugin_name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True, comment="插件名")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="是否启用(停用后不响应命令、不作为AI工具)")
    as_tool: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="是否可作为AI工具(LangChain tools)")
    scope_mode: Mapped[str] = mapped_column(String(16), default="blacklist", nullable=False, comment="名单模式(blacklist:黑名单 whitelist:白名单)")
