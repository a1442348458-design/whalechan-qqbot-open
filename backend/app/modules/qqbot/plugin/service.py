"""插件管理服务：插件列表（运行时 + 磁盘）、开关、热重载与卸载。

说明：插件的「加载 / 卸载」底座在核心的 ``PluginManager``（core/loader.py）；
本服务按管理接口需要组装数据并编排状态持久化（进程内单例）。
"""

from typing import Any, ClassVar

from app.common.enums import RET
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.core.logger import logger

from ..access.service import AccessService
from ..core.constants import SYSTEM_AUTH
from ..core.service import QqBotService
from .crud import QqBotPluginStateCRUD


class PluginService:
    """插件管理服务（进程内单例）。"""

    _instance: ClassVar["PluginService | None"] = None

    @classmethod
    def instance(cls) -> "PluginService":
        """获取进程内单例"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def list_plugins(self) -> list[dict[str, Any]]:
        """插件列表（供管理接口序列化）。

        包含两类：运行时已加载的插件（loaded=True），以及磁盘上存在但处于
        「已卸载」状态的插件（loaded=False，仍会列出，供单个「加载」恢复）。
        """
        core = QqBotService.instance()
        access = AccessService.instance()
        result: list[dict[str, Any]] = []
        loaded_names: set[str] = set()
        for plugin in core.plugins.list_plugins():
            loaded_names.add(plugin.meta.name)
            result.append(
                {
                    "name": plugin.meta.name,
                    "title": plugin.display_title,
                    "version": plugin.meta.version,
                    "description": plugin.meta.description,
                    "author": plugin.meta.author,
                    "enabled": plugin.enabled,
                    "as_tool": plugin.as_tool,
                    "scope_mode": access.get_scope_mode(plugin.meta.name),
                    "loaded": True,
                    "source_dir": str(plugin.source_dir),
                    "commands": [{"name": name, "help": spec.help, "usage": spec.usage} for name, spec in plugin.command_specs.items()],
                    "tools": [{"name": name, "description": spec.description} for name, (spec, _) in plugin.tools.items()],
                },
            )
        # 磁盘存在但运行时未加载（已卸载）的插件：列出但不含命令/工具（未加载不可用）
        for meta, source_dir in core.plugins.list_disk_plugins():
            if meta.name in loaded_names:
                continue
            result.append(
                {
                    "name": meta.name,
                    "title": meta.title or meta.name,
                    "version": meta.version,
                    "description": meta.description,
                    "author": meta.author,
                    "enabled": False,
                    "as_tool": False,
                    "scope_mode": access.get_scope_mode(meta.name),
                    "loaded": False,
                    "source_dir": str(source_dir),
                    "commands": [],
                    "tools": [],
                },
            )
        return sorted(result, key=lambda item: item["name"])

    async def update_plugin_state(
        self,
        name: str,
        *,
        enabled: bool | None = None,
        as_tool: bool | None = None,
        scope_mode: str | None = None,
    ) -> None:
        """更新插件状态（内存即时生效 + 数据库持久化；scope_mode 为名单模式）。

        启停/工具开关要求插件已加载；名单模式是纯配置项，已卸载（目录仍在）的插件也可修改。
        """
        core = QqBotService.instance()
        plugin_loaded = core.plugins.get(name) is not None
        if (enabled is not None or as_tool is not None) and not plugin_loaded:
            raise CustomException(msg=f"插件不存在: {name}", code=RET.NOT_FOUND.code)
        if scope_mode is not None and not plugin_loaded:
            known = any(meta.name == name for meta, _ in core.plugins.list_disk_plugins())
            if not known:
                raise CustomException(msg=f"插件不存在: {name}", code=RET.NOT_FOUND.code)
        async with async_db_session() as session, session.begin():
            crud = QqBotPluginStateCRUD(SYSTEM_AUTH, session)
            await crud.upsert_state(name, enabled=enabled, as_tool=as_tool, scope_mode=scope_mode)
        if enabled is not None:
            core.plugins.set_enabled(name, enabled)
        if as_tool is not None:
            core.plugins.set_as_tool(name, as_tool)
        if scope_mode is not None:
            await AccessService.instance().refresh_cache()
        logger.info("插件状态已更新: {} | enabled={} as_tool={} scope_mode={}", name, enabled, as_tool, scope_mode)

    async def reload_all_plugins(self) -> dict[str, Any]:
        """热重载全部插件（新增/删除/修改目录均自动生效）"""
        core = QqBotService.instance()
        states = await core.fetch_plugin_states()
        return await core.plugins.reload_all(state_provider=lambda name: states.get(name))

    async def reload_plugin(self, name: str) -> None:
        """热重载单个插件；若插件处于「已卸载」状态，则从磁盘重新加载恢复。"""
        core = QqBotService.instance()
        states = await core.fetch_plugin_states()

        def state_provider(n: str) -> tuple[bool, bool] | None:
            return states.get(n)

        if core.plugins.get(name) is None:
            ok = await core.plugins.load_plugin_by_name(name, state_provider=state_provider)
            if not ok:
                raise CustomException(msg=f"插件不存在或加载失败: {name}（详见日志）", code=RET.NOT_FOUND.code)
            logger.info("已卸载插件已重新加载: {}", name)
            return
        ok = await core.plugins.reload_plugin(name, state_provider=state_provider)
        if not ok:
            raise CustomException(msg=f"插件重载失败: {name}", code=RET.SERVERERR.code)

    async def unload_plugin(self, name: str) -> None:
        """热卸载插件（从内存移除；下次重载或重启服务时若目录仍在会重新加载）"""
        ok = await QqBotService.instance().plugins.unload_plugin(name)
        if not ok:
            raise CustomException(msg=f"插件不存在: {name}", code=RET.NOT_FOUND.code)
