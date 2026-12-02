"""访问名单服务：插件级黑/白名单 + 系统级全局黑名单（内存缓存 + 判定 + 管理）。

判定走内存缓存（消息处理高频调用，避免每条消息查库）；名单/模式变更后调用
``refresh_cache()`` 刷新：

- 插件级（scope=plugin）：配合 ``qqbot_plugin.scope_mode`` 的黑/白名单，约束单个插件；
- 系统级（scope=global）：命中的群/人所有消息都不处理（不分插件）。

本服务是进程内单例，由核心服务（消息拦截 / 命令执行 / AI 工具守卫）与
插件管理子模块（开关名单模式）共同使用。
"""

from typing import Any, ClassVar

from app.common.enums import RET
from app.core.base_schema import AuthSchema, PageResultSchema
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.utils.common_util import search_to_dict

from ..core.constants import SYSTEM_AUTH
from ..core.loader import resolve_plugin_dir, scan_disk_plugins
from ..plugin.crud import QqBotPluginStateCRUD
from .crud import QqBotAccessRuleCRUD
from .schema import AccessRuleCreateSchema, AccessRuleOutSchema, AccessRuleQueryParam


class AccessService:
    """访问名单服务（进程内单例）。"""

    _instance: ClassVar["AccessService | None"] = None

    def __init__(self) -> None:
        # 名单内存缓存（启动与变更时刷新；消息判定走内存，避免每条消息查库）
        self._plugin_scope: dict[str, tuple[str, set[int], set[int]]] = {}  # 插件 -> (模式, 群集合, 人集合)
        self._global_block_groups: set[int] = set()  # 系统级黑名单：群
        self._global_block_users: set[int] = set()  # 系统级黑名单：人

    @classmethod
    def instance(cls) -> "AccessService":
        """获取进程内单例"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ================================================= #
    # ******************* 缓存与判定 ******************* #
    # ================================================= #

    async def refresh_cache(self) -> None:
        """刷新名单内存缓存：插件名单模式 + 插件级名单 + 系统级黑名单。

        消息判定全部走内存（避免每条消息查库）；名单/模式变更后调用本方法刷新。
        """
        async with async_db_session() as session, session.begin():
            state_crud = QqBotPluginStateCRUD(SYSTEM_AUTH, session)
            states = await state_crud.get_list(order_by=[{"id": "asc"}])
            rule_crud = QqBotAccessRuleCRUD(SYSTEM_AUTH, session)
            rules = await rule_crud.get_list(order_by=[{"id": "asc"}])

        scope_map: dict[str, list[Any]] = {}
        for row in states:
            scope_map[row.plugin_name] = [row.scope_mode or "blacklist", set(), set()]
        global_groups: set[int] = set()
        global_users: set[int] = set()
        for rule in rules:
            if rule.scope == "global":
                (global_groups if rule.target_type == "group" else global_users).add(int(rule.target_id))
                continue
            entry = scope_map.setdefault(rule.plugin_name, ["blacklist", set(), set()])
            (entry[1] if rule.target_type == "group" else entry[2]).add(int(rule.target_id))

        self._plugin_scope = {name: (value[0], value[1], value[2]) for name, value in scope_map.items()}
        self._global_block_groups = global_groups
        self._global_block_users = global_users
        logger.info(
            "访问名单缓存已刷新: 插件规则 {} 个 | 系统黑名单 群 {} 个 / 人 {} 个",
            len(self._plugin_scope),
            len(global_groups),
            len(global_users),
        )

    def get_scope_mode(self, plugin_name: str) -> str:
        """插件名单模式（blacklist:黑名单 / whitelist:白名单）；未配置时默认黑名单"""
        entry = self._plugin_scope.get(plugin_name)
        return entry[0] if entry else "blacklist"

    def is_globally_blocked(self, *, group_id: int | None = None, user_id: int | None = None) -> bool:
        """系统级黑名单判定：命中的群（group_id）或人（user_id）所有消息都不处理"""
        if group_id is not None and int(group_id) in self._global_block_groups:
            return True
        return user_id is not None and int(user_id) in self._global_block_users

    def check_plugin_allowed(self, plugin_name: str, *, group_id: int | None = None, user_id: int | None = None) -> bool:
        """插件级名单判定。

        - 无名单配置 → 默认允许（默认黑名单模式且名单为空 = 全放行）；
        - 黑名单模式：命中群/人 → 拒绝；
        - 白名单模式：**仅**命中群/人 → 允许（名单为空即所有人不可用）。
        """
        entry = self._plugin_scope.get(plugin_name)
        if entry is None:
            return True
        mode, groups, users = entry
        hit = (group_id is not None and int(group_id) in groups) or (user_id is not None and int(user_id) in users)
        return hit if mode == "whitelist" else not hit

    # ================================================= #
    # ******************* 管理接口 ********************* #
    # ================================================= #

    async def page_access_rules(
        self,
        auth: AuthSchema,
        db: Any,
        *,
        page_no: int,
        page_size: int,
        search: AccessRuleQueryParam | None = None,
        order_by: list[dict[str, str]] | None = None,
    ) -> PageResultSchema[AccessRuleOutSchema]:
        """分页查询名单（管理接口；默认 scope=plugin）"""
        crud = QqBotAccessRuleCRUD(auth, db)
        return await crud.page(
            offset=(page_no - 1) * page_size,
            limit=page_size,
            order_by=order_by or [{"id": "desc"}],
            search=search_to_dict(search, {}),
            out_schema=AccessRuleOutSchema,
        )

    async def create_access_rule(self, data: AccessRuleCreateSchema) -> Any:
        """添加名单条目（查重；插件级需校验插件存在）"""
        if data.scope == "plugin":
            known = any(meta.name == data.plugin_name for meta, _ in scan_disk_plugins(resolve_plugin_dir()))
            if not known:
                raise CustomException(msg=f"插件不存在: {data.plugin_name}", code=RET.NOT_FOUND.code)
        async with async_db_session() as session, session.begin():
            crud = QqBotAccessRuleCRUD(SYSTEM_AUTH, session)
            duplicate = await crud.find_duplicate(
                scope=data.scope,
                plugin_name=data.plugin_name,
                target_type=data.target_type,
                target_id=data.target_id,
            )
            if duplicate is not None:
                label = "群" if data.target_type == "group" else "用户"
                raise CustomException(msg=f"该{label}（{data.target_id}）已在名单中，无需重复添加")
            rule = await crud.create(data=data)
        await self.refresh_cache()
        return rule

    async def list_blacklist_rules(self, *, scope: str, plugin_name: str) -> list[dict[str, Any]]:
        """供主人查询指定范围的名单。"""
        async with async_db_session() as session, session.begin():
            crud = QqBotAccessRuleCRUD(SYSTEM_AUTH, session)
            rows = await crud.get_list(search={"scope": ("eq", scope), "plugin_name": ("eq", plugin_name)}, order_by=[{"id": "desc"}])
            return [{"target_type": r.target_type, "target_id": r.target_id, "remark": r.remark} for r in rows]

    async def remove_blacklist_rule(self, *, scope: str, plugin_name: str, target_type: str, target_id: int) -> bool:
        """按准确范围和目标删除单条名单，并刷新缓存。"""
        async with async_db_session() as session, session.begin():
            crud = QqBotAccessRuleCRUD(SYSTEM_AUTH, session)
            row = await crud.find_duplicate(scope=scope, plugin_name=plugin_name, target_type=target_type, target_id=target_id)
            if row is None:
                return False
            await crud.delete(ids=[row.id])
        await self.refresh_cache()
        return True

    async def delete_access_rules(self, ids: list[int]) -> None:
        """删除名单条目（软删除），并刷新内存缓存"""
        if not ids:
            raise CustomException(msg="删除失败，删除对象不能为空")
        async with async_db_session() as session, session.begin():
            crud = QqBotAccessRuleCRUD(SYSTEM_AUTH, session)
            await crud.delete(ids=ids)
        await self.refresh_cache()
