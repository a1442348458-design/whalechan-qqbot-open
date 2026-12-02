"""消息模块数据访问层（CRUD）。

职责边界：
- 只做数据库增删改查，不处理网络消息、不实现业务编排。
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_crud import CRUDBase
from app.core.base_schema import AuthSchema

from .model import MessageRecordModel
from .schema import MessageRecordCreateSchema, MessageRecordUpdateSchema


class MessageRecordCRUD(CRUDBase[MessageRecordModel, MessageRecordCreateSchema, MessageRecordUpdateSchema]):
    """消息记录数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        """初始化 CRUD 数据层

        参数:
        - auth (AuthSchema): 认证信息模型
        - db (AsyncSession): 数据库会话
        """
        super().__init__(model=MessageRecordModel, auth=auth, db=db)
