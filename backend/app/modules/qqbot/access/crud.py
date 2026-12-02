"""访问名单子模块数据访问层（CRUD）。

职责边界：只做数据库增删改查（缓存刷新与判定在 service 层）。
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_crud import CRUDBase
from app.core.base_schema import AuthSchema

from .model import QqBotAccessRuleModel
from .schema import AccessRuleCreateSchema, AccessRuleUpdateSchema


class QqBotAccessRuleCRUD(CRUDBase[QqBotAccessRuleModel, AccessRuleCreateSchema, AccessRuleUpdateSchema]):
    """访问名单数据层（插件级黑/白名单 + 系统级全局黑名单）"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotAccessRuleModel, auth=auth, db=db)

    async def find_duplicate(self, *, scope: str, plugin_name: str, target_type: str, target_id: int) -> QqBotAccessRuleModel | None:
        """查重：同一层级+插件+目标是否已收录"""
        rows = await self.get_list(
            search={
                "scope": ("eq", scope),
                "plugin_name": ("eq", plugin_name),
                "target_type": ("eq", target_type),
                "target_id": ("eq", target_id),
            },
        )
        return rows[0] if rows else None
