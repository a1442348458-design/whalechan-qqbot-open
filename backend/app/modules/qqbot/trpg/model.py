"""TRPG 跑团子模块 ORM 模型：剧本 / 会话 / 角色卡。"""

from sqlalchemy import BigInteger, Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import ModelMixin


class QqBotTrpgScenarioModel(ModelMixin):
    """TRPG 剧本表"""

    __tablename__: str = "qqbot_trpg_scenario"
    __table_args__: dict[str, str] = {"comment": "QQ机器人TRPG剧本表"}

    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True, comment="剧本名称")
    system: Mapped[str] = mapped_column(String(16), default="dnd5e", nullable=False, comment="规则系统(dnd5e/coc7e/custom)")
    tone: Mapped[str] = mapped_column(String(64), default="", nullable=False, comment="风格(如史诗奇幻/克苏鲁恐怖)")
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="剧本简介")
    outline: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="主线大纲(JSON数组:开端/发展/高潮)")
    world_setting: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="世界观设定")
    system_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="自定义系统提示词(为空则用规则系统默认)")
    creator_user_id: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False, index=True, comment="创建者QQ(0=系统/管理员)")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, comment="是否启用")


class QqBotTrpgSessionModel(ModelMixin):
    """TRPG 跑团会话表（group_id 正数为群号、负数为私聊 QQ，每个会话同时一团）"""

    __tablename__: str = "qqbot_trpg_session"
    __table_args__: dict[str, str] = {"comment": "QQ机器人TRPG跑团会话表"}

    group_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="群号")
    scenario_id: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="剧本ID")
    status: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="状态(0:进行中 1:已结束)")
    current_scene: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="当前场景(地点/时间/在场NPC等)")
    world_state: Mapped[str] = mapped_column(Text, default="{}", nullable=False, comment="世界状态(JSON: NPC/地点/旗标等)")
    owner_user_id: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False, comment="发起者QQ")


class QqBotTrpgCharacterModel(ModelMixin):
    """TRPG 角色卡表（玩家在会话中的角色）"""

    __tablename__: str = "qqbot_trpg_character"
    __table_args__: dict[str, str] = {"comment": "QQ机器人TRPG角色卡表"}

    session_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True, comment="会话ID")
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="玩家QQ")
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="角色名")
    system: Mapped[str] = mapped_column(String(16), default="dnd5e", nullable=False, comment="规则系统")
    attributes: Mapped[str] = mapped_column(Text, default="{}", nullable=False, comment="属性(JSON)")
    hp: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="当前HP")
    hp_max: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="最大HP")
    mp: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="当前MP")
    mp_max: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="最大MP")
    san: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="当前SAN(COC)")
    san_max: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="最大SAN(COC)")
    skills: Mapped[str] = mapped_column(Text, default="{}", nullable=False, comment="技能(JSON)")
    inventory: Mapped[str] = mapped_column(Text, default="[]", nullable=False, comment="背包(JSON数组)")


class QqBotTrpgCharacterLibModel(ModelMixin):
    """TRPG 角色卡库（跨会话复用，按「玩家QQ + 规则系统」唯一；开团时自动带入会话）"""

    __tablename__: str = "qqbot_trpg_character_lib"
    __table_args__: dict[str, str] = {"comment": "QQ机器人TRPG角色卡库表"}

    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="玩家QQ")
    system: Mapped[str] = mapped_column(String(16), default="dnd5e", nullable=False, index=True, comment="规则系统")
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="角色名")
    attributes: Mapped[str] = mapped_column(Text, default="{}", nullable=False, comment="属性(JSON)")
    hp: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="当前HP")
    hp_max: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="最大HP")
    mp: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="当前MP")
    mp_max: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="最大MP")
    san: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="当前SAN(COC)")
    san_max: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="最大SAN(COC)")
    skills: Mapped[str] = mapped_column(Text, default="{}", nullable=False, comment="技能(JSON)")
    inventory: Mapped[str] = mapped_column(Text, default="[]", nullable=False, comment="背包(JSON数组)")


class QqBotTrpgMessageModel(ModelMixin):
    """TRPG 对话历史表（长期记忆：每轮玩家/DM 消息落库，服务重启不丢，支撑续团）"""

    __tablename__: str = "qqbot_trpg_message"
    __table_args__: dict[str, str] = {"comment": "QQ机器人TRPG对话历史表"}

    session_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True, comment="会话ID")
    role: Mapped[str] = mapped_column(String(16), nullable=False, comment="角色(user/assistant)")
    nickname: Mapped[str] = mapped_column(String(64), default="", nullable=False, comment="玩家昵称(仅user)")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="消息内容")
