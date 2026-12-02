"""TRPG 跑团子模块 Pydantic 模型。"""

from pydantic import BaseModel, ConfigDict, Field

from app.core.base_schema import BaseQueryParam, BaseSchema
from app.core.validator import DateTimeStr

# 支持的规则系统
SYSTEM_CHOICES = ("dnd5e", "coc7e", "custom")


class ScenarioCreateSchema(BaseModel):
    """剧本创建模型"""

    name: str = Field(..., min_length=1, max_length=128, description="剧本名称")
    system: str = Field(default="dnd5e", max_length=16, description="规则系统(dnd5e/coc7e/custom)")
    tone: str = Field(default="", max_length=64, description="风格")
    summary: str = Field(default="", description="剧本简介")
    outline: str = Field(default="[]", description="主线大纲(JSON数组:开端/发展/高潮)")
    world_setting: str = Field(default="", description="世界观设定")
    system_prompt: str = Field(default="", description="自定义系统提示词(为空则用规则系统默认)")
    creator_user_id: int = Field(default=0, description="创建者QQ(0=系统/管理员)")


class ScenarioUpdateSchema(BaseModel):
    """剧本更新模型（全可选）"""

    name: str | None = Field(default=None, min_length=1, max_length=128, description="剧本名称")
    system: str | None = Field(default=None, max_length=16, description="规则系统")
    tone: str | None = Field(default=None, max_length=64, description="风格")
    summary: str | None = Field(default=None, description="剧本简介")
    outline: str | None = Field(default=None, description="主线大纲(JSON数组)")
    world_setting: str | None = Field(default=None, description="世界观设定")
    system_prompt: str | None = Field(default=None, description="自定义系统提示词")
    enabled: bool | None = Field(default=None, description="是否启用")


class ScenarioOutSchema(BaseSchema):
    """剧本响应模型"""

    model_config = ConfigDict(from_attributes=True)

    name: str = Field(default="", description="剧本名称")
    system: str = Field(default="dnd5e", description="规则系统")
    tone: str = Field(default="", description="风格")
    summary: str = Field(default="", description="剧本简介")
    outline: str = Field(default="[]", description="主线大纲(JSON数组)")
    world_setting: str = Field(default="", description="世界观设定")
    system_prompt: str = Field(default="", description="自定义系统提示词")
    creator_user_id: int | None = Field(default=None, description="创建者QQ")
    enabled: bool = Field(default=True, description="是否启用")


class ScenarioQueryParam(BaseQueryParam):
    """剧本查询参数"""

    name: str | None = Field(default=None, max_length=128, description="剧本名称", json_schema_extra={"q": "like"})
    system: str | None = Field(default=None, max_length=16, description="规则系统", json_schema_extra={"q": "eq"})
    enabled: bool | None = Field(default=None, description="是否启用", json_schema_extra={"q": "eq"})


class CharacterOutSchema(BaseSchema):
    """角色卡响应模型"""

    model_config = ConfigDict(from_attributes=True)

    session_id: int = Field(default=0, description="会话ID")
    user_id: int | None = Field(default=None, description="玩家QQ")
    name: str = Field(default="", description="角色名")
    system: str = Field(default="dnd5e", description="规则系统")
    attributes: str = Field(default="{}", description="属性(JSON)")
    hp: int = Field(default=0, description="当前HP")
    hp_max: int = Field(default=0, description="最大HP")
    mp: int = Field(default=0, description="当前MP")
    mp_max: int = Field(default=0, description="最大MP")
    san: int = Field(default=0, description="当前SAN")
    san_max: int = Field(default=0, description="最大SAN")
    skills: str = Field(default="{}", description="技能(JSON)")
    inventory: str = Field(default="[]", description="背包(JSON数组)")
    created_time: DateTimeStr | None = Field(default=None, description="创建时间")
