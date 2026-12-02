"""TRPG 跑团服务：剧本管理（管理接口）+ 会话/角色卡（插件调用）。"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_schema import AuthSchema, PageResultSchema
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.utils.common_util import search_to_dict

from ..core.constants import SYSTEM_AUTH
from .crud import CharacterCRUD, CharacterLibCRUD, MessageCRUD, ScenarioCRUD, SessionCRUD
from .schema import ScenarioCreateSchema, ScenarioOutSchema, ScenarioQueryParam, ScenarioUpdateSchema


class ScenarioService:
    """剧本管理服务（管理接口）。"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        self.auth = auth
        self.db = db

    async def page(
        self,
        page_no: int,
        page_size: int,
        search: ScenarioQueryParam | None = None,
        order_by: list[dict[str, str]] | None = None,
    ) -> PageResultSchema[ScenarioOutSchema]:
        crud = ScenarioCRUD(self.auth, self.db)
        return await crud.page(
            offset=(page_no - 1) * page_size,
            limit=page_size,
            order_by=order_by or [{"id": "desc"}],
            search=search_to_dict(search),
            out_schema=ScenarioOutSchema,
        )

    async def create(self, data: ScenarioCreateSchema) -> Any:
        return await ScenarioCRUD(self.auth, self.db).create(data=data)

    async def update(self, scenario_id: int, data: ScenarioUpdateSchema) -> None:
        crud = ScenarioCRUD(self.auth, self.db)
        if not await crud.exists(id=scenario_id):
            raise CustomException(msg=f"剧本不存在: {scenario_id}")
        await crud.set(ids=[scenario_id], **data.model_dump(exclude_none=True))

    async def delete(self, ids: list[int]) -> None:
        if not ids:
            raise CustomException(msg="删除失败，删除对象不能为空")
        existing = await ScenarioCRUD(self.auth, self.db).get_list(search={"id": ("in", ids)})
        existing_map = {obj.id for obj in existing}
        for nid in ids:
            if nid not in existing_map:
                raise CustomException(msg=f"删除失败，ID为{nid}的数据不存在")
        await ScenarioCRUD(self.auth, self.db).delete(ids=ids)


class TrpgStore:
    """TRPG 数据访问（插件 / AI 工具调用，无请求上下文，自建会话）。"""

    # ── 剧本 ──

    @staticmethod
    async def list_enabled_scenarios() -> Sequence[Any]:
        async with async_db_session() as session:
            return await ScenarioCRUD(SYSTEM_AUTH, session).get_list(search={"enabled": True}, order_by=[{"id": "desc"}])

    @staticmethod
    async def list_all_scenarios() -> Sequence[Any]:
        """列出全部剧本（含已停用的），供内置剧本按名补齐判断。"""
        async with async_db_session() as session:
            return await ScenarioCRUD(SYSTEM_AUTH, session).get_list(order_by=[{"id": "desc"}])

    @staticmethod
    async def get_scenario(scenario_id: int) -> Any:
        async with async_db_session() as session:
            return await ScenarioCRUD(SYSTEM_AUTH, session).get(id=scenario_id)

    @staticmethod
    async def get_scenario_by_name(name: str) -> Any:
        async with async_db_session() as session:
            items = await ScenarioCRUD(SYSTEM_AUTH, session).get_list(search={"name": ("eq", name), "enabled": True})
            return items[0] if items else None

    @staticmethod
    async def create_scenario(data: dict[str, Any]) -> Any:
        """用户（QQ 命令）创建剧本。"""
        async with async_db_session() as session, session.begin():
            return await ScenarioCRUD(SYSTEM_AUTH, session).create(data=ScenarioCreateSchema(**data))

    # ── 会话 ──
    # group_id 存储会话键：正数=群号，负数=私聊 QQ（兼容原群会话，无需迁移）。

    @staticmethod
    async def get_active_session(group_id: int) -> Any:
        async with async_db_session() as session:
            items = await SessionCRUD(SYSTEM_AUTH, session).get_list(search={"group_id": ("eq", group_id), "status": ("eq", 0)})
            return items[0] if items else None

    @staticmethod
    async def get_session(session_id: int) -> Any:
        async with async_db_session() as session:
            return await SessionCRUD(SYSTEM_AUTH, session).get(id=session_id)

    @staticmethod
    async def start_session(group_id: int, scenario_id: int, owner_user_id: int) -> Any:
        async with async_db_session() as session, session.begin():
            return await SessionCRUD(SYSTEM_AUTH, session).create(
                data={"group_id": group_id, "scenario_id": scenario_id, "status": 0, "owner_user_id": owner_user_id}
            )

    @staticmethod
    async def end_session(session_id: int) -> None:
        async with async_db_session() as session, session.begin():
            await SessionCRUD(SYSTEM_AUTH, session).set(ids=[session_id], status=1)

    @staticmethod
    async def end_active_sessions(group_id: int) -> list[int]:
        """结束该群所有进行中的会话（防御历史脏数据/并发残留），返回被结束的会话 ID 列表。"""
        async with async_db_session() as session, session.begin():
            items = await SessionCRUD(SYSTEM_AUTH, session).get_list(
                search={"group_id": ("eq", group_id), "status": ("eq", 0)}
            )
            ids = [obj.id for obj in items]
            if ids:
                await SessionCRUD(SYSTEM_AUTH, session).set(ids=ids, status=1)
            return ids

    @staticmethod
    async def update_session(session_id: int, **fields: Any) -> None:
        async with async_db_session() as session, session.begin():
            await SessionCRUD(SYSTEM_AUTH, session).set(ids=[session_id], **fields)

    # ── 角色卡 ──

    @staticmethod
    async def get_character(session_id: int, user_id: int) -> Any:
        async with async_db_session() as session:
            items = await CharacterCRUD(SYSTEM_AUTH, session).get_list(
                search={"session_id": ("eq", session_id), "user_id": ("eq", user_id)}
            )
            return items[0] if items else None

    @staticmethod
    async def list_characters(session_id: int) -> Sequence[Any]:
        async with async_db_session() as session:
            return await CharacterCRUD(SYSTEM_AUTH, session).get_list(search={"session_id": ("eq", session_id)}, order_by=[{"id": "asc"}])

    @staticmethod
    async def create_character(data: dict[str, Any]) -> Any:
        async with async_db_session() as session, session.begin():
            return await CharacterCRUD(SYSTEM_AUTH, session).create(data=data)

    @staticmethod
    async def update_character(character_id: int, **fields: Any) -> None:
        async with async_db_session() as session, session.begin():
            await CharacterCRUD(SYSTEM_AUTH, session).set(ids=[character_id], **fields)

    @staticmethod
    async def get_character_by_name(session_id: int, name: str) -> Any:
        async with async_db_session() as session:
            items = await CharacterCRUD(SYSTEM_AUTH, session).get_list(
                search={"session_id": ("eq", session_id), "name": ("eq", name)}
            )
            return items[0] if items else None

    # ── 角色卡库（跨会话复用） ──

    @staticmethod
    async def get_library_character(user_id: int, system: str) -> Any:
        async with async_db_session() as session:
            items = await CharacterLibCRUD(SYSTEM_AUTH, session).get_list(
                search={"user_id": ("eq", user_id), "system": ("eq", system)}, order_by=[{"id": "desc"}]
            )
            return items[0] if items else None

    @staticmethod
    async def get_latest_library_character(user_id: int) -> Any:
        """返回该玩家最近建的一张卡（不限规则系统）。"""
        async with async_db_session() as session:
            items = await CharacterLibCRUD(SYSTEM_AUTH, session).get_list(
                search={"user_id": ("eq", user_id)}, order_by=[{"id": "desc"}]
            )
            return items[0] if items else None

    @staticmethod
    async def upsert_library_character(user_id: int, system: str, data: dict[str, Any]) -> Any:
        """写入/更新角色卡库（同一玩家同一规则系统只保留一张，取最新）。"""
        async with async_db_session() as session, session.begin():
            crud = CharacterLibCRUD(SYSTEM_AUTH, session)
            items = await crud.get_list(search={"user_id": ("eq", user_id), "system": ("eq", system)})
            payload = {k: v for k, v in data.items() if k in ("name", "attributes", "hp", "hp_max", "mp", "mp_max", "san", "san_max", "skills", "inventory")}
            if items:
                await crud.set(ids=[items[0].id], **payload)
                return items[0]
            return await crud.create(data={"user_id": user_id, "system": system, **payload})

    # ── 对话历史（长期记忆，持久化） ──

    @staticmethod
    async def append_message(session_id: int, role: str, content: str, nickname: str = "", keep: int = 200) -> None:
        """追加一条对话消息，并裁剪旧消息（每会话最多保留 keep 条）。"""
        async with async_db_session() as session, session.begin():
            crud = MessageCRUD(SYSTEM_AUTH, session)
            await crud.create(data={"session_id": session_id, "role": role, "content": content[:4000], "nickname": nickname[:64]})
            rows = await crud.get_list(search={"session_id": ("eq", session_id)}, order_by=[{"id": "desc"}])
            stale = [r.id for r in rows[keep:]]
            if stale:
                await crud.delete(ids=stale)

    @staticmethod
    async def list_recent_messages(session_id: int, limit: int) -> Sequence[Any]:
        """按时间升序返回最近 limit 条消息。"""
        async with async_db_session() as session:
            rows = await MessageCRUD(SYSTEM_AUTH, session).get_list(
                search={"session_id": ("eq", session_id)}, order_by=[{"id": "desc"}]
            )
            return list(reversed(rows[:limit]))

    @staticmethod
    async def clear_messages(session_id: int) -> None:
        async with async_db_session() as session, session.begin():
            crud = MessageCRUD(SYSTEM_AUTH, session)
            rows = await crud.get_list(search={"session_id": ("eq", session_id)})
            if rows:
                await crud.delete(ids=[r.id for r in rows])
