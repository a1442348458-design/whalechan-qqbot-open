"""插件列表子模块数据访问层（CRUD）。

职责边界：只做数据库增删改查，不处理业务编排（加载/重载等逻辑在 service 层）。
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_crud import CRUDBase
from app.core.base_schema import AuthSchema

from .model import QqBotPluginStateModel
from .schema import QqBotPluginStateCreateSchema, QqBotPluginStateUpdateSchema


class QqBotPluginStateCRUD(CRUDBase[QqBotPluginStateModel, QqBotPluginStateCreateSchema, QqBotPluginStateUpdateSchema]):
    """插件状态数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotPluginStateModel, auth=auth, db=db)

    async def get_by_name(self, plugin_name: str) -> QqBotPluginStateModel | None:
        """按插件名查询状态记录"""
        return await self.get(plugin_name=plugin_name)

    async def upsert_state(
        self,
        plugin_name: str,
        *,
        enabled: bool | None = None,
        as_tool: bool | None = None,
        scope_mode: str | None = None,
    ) -> None:
        """写入/更新插件状态（缺省字段保持原值；不存在则创建）"""
        obj = await self.get_by_name(plugin_name)
        if obj is None:
            await self.create(
                data=QqBotPluginStateCreateSchema(
                    plugin_name=plugin_name,
                    enabled=True if enabled is None else enabled,
                    as_tool=True if as_tool is None else as_tool,
                    scope_mode=scope_mode or "blacklist",
                ),
            )
            return
        values: dict = {}
        if enabled is not None:
            values["enabled"] = enabled
        if as_tool is not None:
            values["as_tool"] = as_tool
        if scope_mode is not None:
            values["scope_mode"] = scope_mode
        if values:
            await self.set(ids=[obj.id], **values)
