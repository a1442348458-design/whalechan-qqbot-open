"""机器人管理子模块 Pydantic 模型：AI 聊天配置 / 模块状态。"""

import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.core.validator import DateTimeStr
from app.utils.chat_models import normalize_model_config


class AiApiProfileSchema(BaseModel):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    provider: Literal["openai", "google_genai", "anthropic"] = "openai"
    model: str = Field(default="", max_length=128)
    base_url: str = Field(default="", max_length=255)
    api_key: str = Field(default="", max_length=512)
    tools_enabled: bool = True
    use_temperature: bool = True
    temperature: float = Field(default=0.7, ge=0, le=2)
    request_timeout: float = Field(default=30, ge=5, le=90)

    @model_validator(mode="before")
    @classmethod
    def normalize_endpoint(cls, values):
        return normalize_model_config(values) if isinstance(values, dict) else values


class AiApiProfileOutSchema(AiApiProfileSchema):
    configured: bool = False
    health: str = "untested"
    last_error: str = ""
    retry_after_seconds: int = 0


ImageEditProvider = Literal["gemini", "openai", "seedream", "cloudflare"]
CLOUDFLARE_IMAGE_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
_CLOUDFLARE_ACCOUNT_URL = r"https://api\.cloudflare\.com/client/v4/accounts/[0-9a-fA-F]{32}"


class ImageEditProfileSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    provider: ImageEditProvider
    model: str = Field(min_length=1, max_length=128)
    base_url: str = Field(default="", max_length=255)
    request_timeout: float = Field(default=90, ge=5, le=180)

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        if not value:
            return value
        try:
            url = urlsplit(value)
            if url.scheme in {"http", "https"} and url.hostname and url.username is None and "?" not in value and "#" not in value:
                _ = url.port
                return value.rstrip("/")
        except ValueError:
            pass
        raise ValueError("接口地址须为 HTTP(S) API 根地址，且不含凭据、查询参数或片段")

    @model_validator(mode="after")
    def validate_model(self):
        if self.provider == "gemini":
            model = self.model.removeprefix("models/")
            if not model or "/" in model:
                raise ValueError("请填写 Gemini 模型 ID")
        if self.provider == "cloudflare":
            if not re.fullmatch(_CLOUDFLARE_ACCOUNT_URL, self.base_url):
                raise ValueError("请填写有效的 Cloudflare Workers AI 账户 ID")
            if self.model != CLOUDFLARE_IMAGE_MODEL:
                raise ValueError("Cloudflare 图生图请选择 FLUX.2 [klein] 4B 模型")
        return self


class ImageEditProfileInputSchema(ImageEditProfileSchema):
    api_key: SecretStr = Field(default=SecretStr(""), max_length=512)


class ImageEditProfileOutSchema(ImageEditProfileSchema):
    configured: bool


class ImageEditConfigUpdateSchema(BaseModel):
    revision: int = Field(ge=0)
    profiles: list[ImageEditProfileInputSchema] = Field(max_length=20)
    active_profile_id: str = Field(default="", max_length=64)
    auto_failover: bool = True


class ImageEditConfigOutSchema(BaseModel):
    revision: int
    profiles: list[ImageEditProfileOutSchema]
    active_profile_id: str
    auto_failover: bool


class QqBotAiConfigUpdateSchema(BaseModel):
    """机器人配置保存（所有字段可选：不传或空表示保持不变）"""

    @model_validator(mode="before")
    @classmethod
    def normalize_endpoint(cls, values):
        return normalize_model_config(values) if isinstance(values, dict) else values

    bot_name: str | None = Field(default=None, max_length=64, description="机器人名字")
    bot_qq: int | None = Field(default=None, ge=0, description="机器人 QQ 号")
    owner_qq: int | None = Field(default=None, ge=0, description="主人 QQ 号")
    auto_reply_probability: float | None = Field(default=None, ge=0, le=1, description="AI 概率自动回复（0-1，0=关闭）")
    context_message_count: int | None = Field(default=None, ge=0, le=100, description="AI 上下文消息条数（触发时携带最近 N 条聊天记录，0=关闭）")
    enabled: bool | None = Field(default=None, description="是否启用 AI 聊天（@机器人触发）")
    api_profiles: list[AiApiProfileSchema] | None = Field(default=None, max_length=20)
    active_profile_id: str | None = Field(default=None, max_length=64)
    auto_failover: bool | None = None
    provider: Literal["openai", "google_genai", "anthropic"] | None = None
    tools_enabled: bool | None = None
    use_temperature: bool | None = None
    model: str | None = Field(default=None, max_length=128, description="模型名称，如 deepseek-v4-flash")
    base_url: str | None = Field(default=None, max_length=255, description="API 基础地址或完整请求 URL")
    api_key: str | None = Field(default=None, max_length=512, description="API 令牌（不传表示保持不变）")
    temperature: float | None = Field(default=None, ge=0, le=2, description="温度参数")
    ai_timeout: float | None = Field(default=None, ge=10, le=600, description="AI 对话超时秒数（默认 180=3 分钟）")
    system_prompt: str | None = Field(default=None, description="AI 人格描述（系统提示词）")


class QqBotAiConfigOutSchema(BaseModel):
    """机器人配置响应（令牌脱敏展示）"""

    model_config = ConfigDict(from_attributes=True)

    bot_name: str = Field(default="WhaleChan", description="机器人名字")
    bot_qq: int = Field(default=0, description="机器人 QQ 号")
    owner_qq: int = Field(default=0, description="主人 QQ 号")
    auto_reply_probability: float = Field(default=0.05, description="AI 概率自动回复")
    context_message_count: int = Field(default=20, description="AI 上下文消息条数")
    enabled: bool = Field(default=False, description="是否启用 AI 聊天")
    api_profiles: list[AiApiProfileOutSchema] = Field(default_factory=list)
    active_profile_id: str = ""
    auto_failover: bool = True
    runtime_profile_id: str = ""
    provider: Literal["openai", "google_genai", "anthropic"] = "openai"
    tools_enabled: bool = True
    use_temperature: bool = True
    model: str = Field(default="", description="模型名称")
    base_url: str = Field(default="", description="API 接口地址")
    api_key: str = Field(default="", description="API 令牌（脱敏，如 sk-****abcd）")
    temperature: float = Field(default=0.7, description="温度参数")
    ai_timeout: float = Field(default=180.0, description="AI 对话超时（秒）")
    system_prompt: str = Field(default="", description="AI 人格描述")
    configured: bool = Field(default=False, description="是否已完成配置（令牌已设置）")
    updated_time: DateTimeStr | None = Field(default=None, description="最近更新时间")


class AiTestSchema(BaseModel):
    """AI 连通性测试"""

    profile_id: str | None = Field(default=None, max_length=64)
    message: str = Field(default="你好，请简单介绍一下你自己", min_length=1, max_length=2000, description="测试输入")


class AiTestOutSchema(BaseModel):
    """AI 连通性测试结果"""

    ok: bool = Field(description="是否成功")
    reply: str = Field(default="", description="模型回复")
    error: str = Field(default="", description="错误信息")


class QqBotStatusOutSchema(BaseModel):
    """QQ 机器人模块状态"""

    enabled: bool = Field(default=False, description="模块配置开关")
    started: bool = Field(default=False, description="服务是否已启动")
    self_id: int = Field(default=0, description="机器人 QQ 号（系统识别）")
    plugin_dir: str = Field(default="", description="插件目录")
    plugin_total: int = Field(default=0, description="已加载插件数")
    plugin_enabled: int = Field(default=0, description="启用插件数")
    tool_total: int = Field(default=0, description="可用 AI 工具数")
    command_total: int = Field(default=0, description="已注册命令数")
    ai_enabled: bool = Field(default=False, description="AI 聊天是否启用")
    ai_configured: bool = Field(default=False, description="AI 是否已配置令牌")


class PersonaCreateSchema(BaseModel):
    """创建人格预设"""

    name: str = Field(..., min_length=1, max_length=64, description="人格名称")
    prompt: str = Field(..., min_length=1, max_length=20000, description="人格文案（系统提示词，最多 20000 字）")


class PersonaUpdateSchema(BaseModel):
    """修改人格预设"""

    name: str | None = Field(default=None, min_length=1, max_length=64, description="人格名称")
    prompt: str | None = Field(default=None, min_length=1, max_length=20000, description="人格文案（最多 20000 字）")


class PersonaOutSchema(BaseModel):
    """人格预设响应"""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description="人格 ID")
    name: str = Field(description="人格名称")
    prompt: str = Field(default="", description="人格文案")
    is_active: bool = Field(default=False, description="是否为当前启用")
    updated_time: DateTimeStr | None = Field(default=None, description="更新时间")


class QqBotGroupOutSchema(BaseModel):
    """机器人加入的群（订阅页「群聊名称」筛选等场景使用）"""

    group_id: int = Field(description="群号")
    group_name: str = Field(default="", description="群名称")
    member_count: int = Field(default=0, description="成员数")
