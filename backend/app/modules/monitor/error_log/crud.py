"""错误日志子模块数据访问层（仅查询/删除，写入由收集器经 service.record_error 落库）。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_crud import CRUDBase
from app.core.base_schema import AuthSchema

from .model import ErrorLogModel
from .schema import ErrorLogCreateSchema


class ErrorLogCRUD(CRUDBase[ErrorLogModel, ErrorLogCreateSchema, None]):
    """错误日志数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=ErrorLogModel, auth=auth, db=db)
