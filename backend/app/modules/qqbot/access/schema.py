"""访问名单子模块 Pydantic 模型。"""

from typing import Literal

from pydantic import BaseModel, Field

from app.core.base_schema import BaseQueryParam, BaseSchema

AccessScopeLiteral = Literal["plugin", "global"]
AccessTargetTypeLiteral = Literal["group", "private"]


class AccessRuleCreateSchema(BaseModel):
    """名单添加模型（数据层/接口层共用）

    - ``scope=plugin``：插件级名单（需提供 plugin_name），配合插件名单模式生效；
    - ``scope=global``：系统级全局黑名单（plugin_name 留空），命中的群/人所有消息都不处理。
    """

    scope: AccessScopeLiteral = Field(default="plugin", description="名单层级(plugin:插件级 global:系统级)")
    plugin_name: str = Field(default="", max_length=64, description="插件名（系统级留空）")
    target_type: AccessTargetTypeLiteral = Field(..., description="目标类型(group:群 private:用户)")
    target_id: int = Field(..., gt=0, description="目标ID（群号/QQ号）")
    remark: str = Field(default="", max_length=255, description="备注")


class AccessRuleUpdateSchema(BaseModel):
    """名单更新模型（数据层）"""

    remark: str | None = Field(default=None, max_length=255, description="备注")


class AccessRuleOutSchema(BaseSchema):
    """名单响应模型"""

    scope: str = Field(default="plugin", description="名单层级(plugin:插件级 global:系统级)")
    plugin_name: str = Field(default="", description="插件名（系统级为空）")
    target_type: str = Field(default="group", description="目标类型(group:群 private:用户)")
    target_id: int = Field(description="目标ID（群号/QQ号）")
    remark: str = Field(default="", description="备注")


class AccessRuleQueryParam(BaseQueryParam):
    """名单查询参数"""

    scope: AccessScopeLiteral = Field(default="plugin", description="名单层级(plugin:插件级 global:系统级)", json_schema_extra={"q": "eq"})
    plugin_name: str | None = Field(default=None, max_length=64, description="插件名", json_schema_extra={"q": "eq"})
    target_type: AccessTargetTypeLiteral | None = Field(default=None, description="目标类型(group:群 private:用户)", json_schema_extra={"q": "eq"})
    target_id: int | None = Field(default=None, description="目标ID（群号/QQ号，精确匹配）", json_schema_extra={"q": "eq"})
    remark: str | None = Field(default=None, max_length=255, description="备注（模糊匹配）", json_schema_extra={"q": "like"})
