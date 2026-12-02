"""错误日志子模块 ORM 模型：后端运行期间 ERROR 级日志落库（供后台查询）。"""

from sqlalchemy import Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.config.setting import settings
from app.core.base_model import ModelMixin


def _log_text_column_type():
    """根据数据库类型选择适合存储大文本（堆栈）的列类型。"""
    db_type = settings.DATABASE_TYPE
    if db_type == "mysql":
        from sqlalchemy.dialects.mysql import LONGTEXT

        return LONGTEXT
    if db_type == "postgres":
        from sqlalchemy.dialects.postgresql import TEXT

        return TEXT
    return Text


class ErrorLogModel(ModelMixin):
    """错误日志表（由 loguru ERROR sink 异步写入；仅查询/删除，不提供增改接口）"""

    __tablename__: str = "sys_error_log"
    __table_args__: dict[str, str] = {"comment": "错误日志表"}

    level: Mapped[str] = mapped_column(String(16), default="ERROR", nullable=False, index=True, comment="日志级别(ERROR/CRITICAL)")
    message: Mapped[str] = mapped_column(Text, default="", nullable=False, comment="错误信息(含请求上下文)")
    exception_type: Mapped[str] = mapped_column(String(128), default="", nullable=False, index=True, comment="异常类型名")
    module: Mapped[str] = mapped_column(String(128), default="", nullable=False, comment="来源模块")
    function: Mapped[str] = mapped_column(String(128), default="", nullable=False, comment="函数名")
    line: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="行号")
    traceback: Mapped[str] = mapped_column(_log_text_column_type(), default="", nullable=False, comment="堆栈信息")
