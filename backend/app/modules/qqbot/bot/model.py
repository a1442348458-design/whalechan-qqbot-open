"""机器人管理子模块 ORM 数据表。

- ``qqbot_ai_config``：机器人配置（名字 / QQ / 主人 / 人格 / AI 聊天 / 自动回复，单条配置）；
- ``qqbot_persona``：AI 人格预设（多条，其中一条为当前启用）。
"""

from sqlalchemy import JSON, BigInteger, Boolean, Float, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import MappedBase, ModelMixin


class QqBotAiConfigModel(ModelMixin):
    """QQ 机器人配置表（单条配置，取最新一条生效）"""

    __tablename__: str = "qqbot_ai_config"
    __table_args__: dict[str, str] = {"comment": "QQ机器人配置表"}

    status: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="状态(0:正常 1:停用)")

    # ── 机器人基础信息 ──
    bot_name: Mapped[str] = mapped_column(String(64), default="WhaleChan", nullable=False, comment="机器人名字")
    bot_qq: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False, comment="机器人QQ号")
    owner_qq: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False, comment="主人QQ号(用于AI身份识别)")

    # ── 自动回复 ──
    auto_reply_probability: Mapped[float] = mapped_column(Float, default=0.05, nullable=False, comment="AI概率自动回复(0-1，0=关闭)")
    # 注：新增配置字段请带 server_default——否则 alembic 加列时旧行会被填类型默认值(0)而非本意默认值
    context_message_count: Mapped[int] = mapped_column(Integer, default=20, server_default="20", nullable=False, comment="AI上下文消息条数(触发时携带最近N条聊天记录，0=关闭)")

    # ── AI 聊天配置 ──
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, comment="是否启用AI聊天(@机器人触发)")
    api_profiles: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True, comment="多套AI API配置(令牌加密)")
    active_profile_id: Mapped[str] = mapped_column(String(64), default="", server_default=text("''"), nullable=False, comment="首选AI API配置ID")
    auto_failover: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False, comment="失败自动切换备用API")
    provider: Mapped[str] = mapped_column(String(32), default="openai", server_default="openai", nullable=False, comment="模型API协议")
    tools_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False, comment="是否启用AI工具调用")
    use_temperature: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"), nullable=False, comment="是否发送温度参数")
    model: Mapped[str] = mapped_column(String(128), default="", nullable=False, comment="模型名称")
    base_url: Mapped[str] = mapped_column(String(255), default="", nullable=False, comment="API接口地址(兼容OpenAI协议)")
    api_key: Mapped[str] = mapped_column(String(512), default="", nullable=False, comment="API令牌(加密存储)")
    temperature: Mapped[float] = mapped_column(Float, default=0.7, nullable=False, comment="温度参数(0-2)")
    # ⚠️ float 列的 server_default 必须写成 text("'180'")（带引号的 SQL 文本）：MySQL 反射回来的是 "'180'"（含引号），
    #    alembic 对非整型列不做去引号处理，写成普通字符串 "180"/"180.0" 会永远误判有差异
    #    （每次启动生成一个迁移文件 → watchfiles 重载 → 死循环重启）
    ai_timeout: Mapped[float] = mapped_column(Float, default=180.0, server_default=text("'180'"), nullable=False, comment="AI对话超时秒数(默认180=3分钟)")
    system_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="AI人格描述(系统提示词，兼容旧数据；新逻辑优先用 qqbot_persona 表)")


class QqBotPersonaModel(ModelMixin):
    """QQ 机器人 AI 人格预设表（多条，其中一条 is_active=True 为当前生效）"""

    __tablename__: str = "qqbot_persona"
    __table_args__: dict[str, str] = {"comment": "QQ机器人AI人格预设表"}

    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="人格名称")
    prompt: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="人格文案(系统提示词)")
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, comment="是否为当前启用的人格")


class QqBotImageEditConfigModel(MappedBase):
    """图生图配置单例，配置内容和版本号一起保存。"""

    __tablename__ = "qqbot_image_edit_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
