"""插件列表子模块 Pydantic 模型：插件信息 / 开关 / 重载。"""

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class CommandInfoSchema(BaseModel):
    """插件命令信息"""

    name: str = Field(description="命令名（#命令 触发）")
    help: str = Field(default="", description="命令说明")
    usage: str = Field(default="", description="用法示例")


class ToolInfoSchema(BaseModel):
    """插件 AI 工具信息"""

    name: str = Field(description="工具名（AI 调用标识）")
    description: str = Field(default="", description="工具描述")


class PluginOutSchema(BaseModel):
    """插件列表项"""

    name: str = Field(description="插件名（唯一标识）")
    title: str = Field(default="", description="显示名")
    version: str = Field(default="", description="版本")
    description: str = Field(default="", description="描述")
    author: str = Field(default="", description="作者")
    enabled: bool = Field(description="是否启用（停用后不响应命令、不作为 AI 工具）")
    as_tool: bool = Field(description="是否可作为 AI 工具（LangChain tools）")
    scope_mode: str = Field(default="blacklist", description="名单模式(blacklist:黑名单 whitelist:白名单)")
    loaded: bool = Field(default=True, description="是否已加载到运行时（False=已卸载，可点击「加载」恢复）")
    source_dir: str = Field(default="", description="插件所在目录")
    commands: list[CommandInfoSchema] = Field(default_factory=list, description="命令列表")
    tools: list[ToolInfoSchema] = Field(default_factory=list, description="AI 工具列表")


class QqBotPluginStateCreateSchema(BaseModel):
    """插件状态创建模型（数据层）"""

    plugin_name: str = Field(..., max_length=64, description="插件名")
    enabled: bool = Field(default=True, description="是否启用")
    as_tool: bool = Field(default=True, description="是否可作为 AI 工具")
    scope_mode: Literal["blacklist", "whitelist"] = Field(default="blacklist", description="名单模式(blacklist:黑名单 whitelist:白名单)")


class QqBotPluginStateUpdateSchema(BaseModel):
    """插件状态更新模型（数据层）"""

    enabled: bool | None = Field(default=None, description="是否启用")
    as_tool: bool | None = Field(default=None, description="是否可作为 AI 工具")
    scope_mode: Literal["blacklist", "whitelist"] | None = Field(default=None, description="名单模式")


class PluginStateUpdateSchema(BaseModel):
    """插件状态修改（enabled / as_tool / scope_mode 至少提供一项）"""

    enabled: bool | None = Field(default=None, description="是否启用")
    as_tool: bool | None = Field(default=None, description="是否可作为 AI 工具")
    scope_mode: Literal["blacklist", "whitelist"] | None = Field(default=None, description="名单模式(blacklist:黑名单 whitelist:白名单)")

    @model_validator(mode="after")
    def validate_state(self):
        if self.enabled is None and self.as_tool is None and self.scope_mode is None:
            raise ValueError("enabled、as_tool 与 scope_mode 至少提供一项")
        return self


class PluginReloadOutSchema(BaseModel):
    """插件重载结果"""

    unloaded: list[str] = Field(default_factory=list, description="被卸载的插件")
    loaded: list[str] = Field(default_factory=list, description="被加载的插件")
    total: int = Field(default=0, description="当前加载总数")
