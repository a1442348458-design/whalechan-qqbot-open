"""定时订阅子模块 Pydantic 模型。"""

from typing import Literal

from pydantic import BaseModel, Field

from app.core.base_schema import BaseQueryParam, BaseSchema
from app.core.validator import DateTimeStr

SubscriptionReportCommand = Literal["日报", "周报"]


class QqBotSubscriptionCreateSchema(BaseModel):
    """订阅创建模型（数据层）"""

    name: str = Field(default="", max_length=64, description="订阅名称")
    owner_user_id: int = Field(..., description="创建者账号")
    target_type: str = Field(..., max_length=8, description="目标类型（group/private）")
    target_id: int = Field(..., description="目标ID（群号/账号）")
    command: str = Field(..., max_length=64, description="命令名")
    args: str = Field(default="", max_length=255, description="命令参数")
    cron: str = Field(..., max_length=64, description="cron 表达式")
    schedule_text: str = Field(default="", max_length=64, description="时间原始表达")
    enabled: bool = Field(default=True, description="是否启用")


class QqBotSubscriptionUpdateSchema(BaseModel):
    """订阅更新模型（数据层，全可选）"""

    name: str | None = Field(default=None, max_length=64, description="订阅名称")
    args: str | None = Field(default=None, max_length=255, description="命令参数")
    cron: str | None = Field(default=None, max_length=64, description="cron 表达式")
    schedule_text: str | None = Field(default=None, max_length=64, description="时间原始表达")
    enabled: bool | None = Field(default=None, description="是否启用")


class SubscriptionOutSchema(BaseSchema):
    """订阅响应模型"""

    name: str = Field(default="", description="订阅名称")
    owner_user_id: int | None = Field(default=None, description="创建者账号")
    target_type: str = Field(default="", description="目标类型（group/private）")
    target_id: int | None = Field(default=None, description="目标ID（群号/账号）")
    command: str = Field(default="", description="命令名")
    args: str = Field(default="", description="命令参数")
    cron: str = Field(default="", description="cron 表达式")
    schedule_text: str = Field(default="", description="时间原始表达")
    enabled: bool = Field(default=True, description="是否启用")
    last_run_time: DateTimeStr | None = Field(default=None, description="最近执行时间")
    last_result: str = Field(default="", description="最近执行结果（摘要）")
    run_count: int = Field(default=0, description="累计执行次数")


class SubscriptionReportSummary(BaseModel):
    """按报表类型汇总的群订阅。"""

    id: str
    report_command: SubscriptionReportCommand
    group_count: int
    subscription_count: int
    enabled_count: int


class SubscriptionQueryParam(BaseQueryParam):
    """订阅查询参数"""

    name: str | None = Field(default=None, max_length=64, description="订阅名称", json_schema_extra={"q": "like"})
    command: str | None = Field(default=None, max_length=64, description="命令名", json_schema_extra={"q": "like"})
    report_command: SubscriptionReportCommand | None = Field(default=None, description="群报表类型（精确匹配）")
    plugin: str | None = Field(default=None, max_length=64, description="插件名（按插件筛选订阅，映射为该插件的全部命令）")
    owner_user_id: int | None = Field(default=None, description="创建者账号", json_schema_extra={"q": "eq"})
    target_type: str | None = Field(default=None, max_length=8, description="发送目标类型（group/private）", json_schema_extra={"q": "eq"})
    target_id: int | None = Field(default=None, description="发送目标ID", json_schema_extra={"q": "eq"})
    enabled: bool | None = Field(default=None, description="是否启用", json_schema_extra={"q": "eq"})
    last_run_time: list[DateTimeStr] | None = Field(default=None, description="最近执行时间范围")


class SubscriptionStateUpdateSchema(BaseModel):
    """订阅状态修改"""

    enabled: bool = Field(description="是否启用")


class SubscriptionRunOutSchema(BaseModel):
    """订阅「立即执行」结果"""

    ok: bool = Field(description="是否执行成功")
    reply: str = Field(default="", description="执行输出（摘要）")
    error: str = Field(default="", description="错误信息（失败时）")
