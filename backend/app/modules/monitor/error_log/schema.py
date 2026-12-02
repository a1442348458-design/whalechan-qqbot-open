"""错误日志子模块 Pydantic 模型。"""

from pydantic import BaseModel, ConfigDict, Field

from app.core.base_schema import BaseQueryParam, BaseSchema
from app.core.validator import DateTimeStr


class ErrorLogCreateSchema(BaseModel):
    """错误日志写入模型（供错误收集器落库使用）"""

    level: str = Field(default="ERROR", max_length=16, description="日志级别(ERROR/CRITICAL)")
    message: str = Field(default="", description="错误信息")
    exception_type: str = Field(default="", max_length=128, description="异常类型名")
    module: str = Field(default="", max_length=128, description="来源模块")
    function: str = Field(default="", max_length=128, description="函数名")
    line: int = Field(default=0, description="行号")
    traceback: str = Field(default="", description="堆栈信息")


class ErrorLogQueryParam(BaseQueryParam):
    """错误日志查询参数"""

    level: str | None = Field(default=None, max_length=16, description="日志级别(ERROR/CRITICAL)", json_schema_extra={"q": "eq"})
    exception_type: str | None = Field(default=None, max_length=128, description="异常类型", json_schema_extra={"q": "like"})
    module: str | None = Field(default=None, max_length=128, description="来源模块", json_schema_extra={"q": "like"})
    message: str | None = Field(default=None, max_length=255, description="错误信息", json_schema_extra={"q": "like"})
    created_time: list[DateTimeStr] | None = Field(default=None, description="发生时间范围")


class ErrorLogOutSchema(BaseSchema):
    """错误日志列表响应"""

    model_config = ConfigDict(from_attributes=True)

    level: str = Field(default="ERROR", description="日志级别")
    message: str = Field(default="", description="错误信息")
    exception_type: str = Field(default="", description="异常类型")
    module: str = Field(default="", description="来源模块")
    function: str = Field(default="", description="函数名")
    line: int = Field(default=0, description="行号")


class ErrorLogDetailOutSchema(ErrorLogOutSchema):
    """错误日志详情响应（含完整堆栈）"""

    traceback: str = Field(default="", description="堆栈信息")
