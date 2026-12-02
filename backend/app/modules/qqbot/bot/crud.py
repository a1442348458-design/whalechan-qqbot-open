"""机器人管理子模块数据访问层（CRUD）。

职责边界：只做数据库增删改查（AI 聊天配置为单条配置：取最新一条生效）。
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_crud import CRUDBase
from app.core.base_schema import AuthSchema

from .model import QqBotAiConfigModel, QqBotPersonaModel
from .schema import PersonaCreateSchema, PersonaUpdateSchema, QqBotAiConfigUpdateSchema


class QqBotAiConfigCRUD(CRUDBase[QqBotAiConfigModel, QqBotAiConfigUpdateSchema, QqBotAiConfigUpdateSchema]):
    """AI 聊天配置数据层（单条配置：取最新一条生效）"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotAiConfigModel, auth=auth, db=db)

    async def get_config(self) -> QqBotAiConfigModel | None:
        """读取当前生效的 AI 配置（最新一条）"""
        rows = await self.get_list(order_by=[{"id": "desc"}])
        return rows[0] if rows else None

    async def save_config(self, data: QqBotAiConfigUpdateSchema) -> QqBotAiConfigModel:
        """保存 AI 配置：不存在则创建，存在则更新（仅更新传入字段）"""
        config = await self.get_config()
        if config is None:
            return await self.create(data=data.model_dump(exclude_none=True))
        return await self.update(id=config.id, data=data)


class QqBotPersonaCRUD(CRUDBase[QqBotPersonaModel, PersonaCreateSchema, PersonaUpdateSchema]):
    """AI 人格预设数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotPersonaModel, auth=auth, db=db)

    async def list_all(self) -> list[QqBotPersonaModel]:
        """全部人格（按 id 升序）"""
        return await self.get_list(order_by=[{"id": "asc"}])

    async def get_active(self) -> QqBotPersonaModel | None:
        """当前启用的人格"""
        rows = await self.get_list(search={"is_active": True})
        return rows[0] if rows else None

    async def activate(self, persona_id: int) -> None:
        """启用指定人格（先取消其它，保证仅一条生效）"""
        rows = await self.get_list()
        active_ids = [r.id for r in rows if r.is_active]
        if active_ids:
            await self.set(ids=active_ids, is_active=False)
        await self.set(ids=[persona_id], is_active=True)
