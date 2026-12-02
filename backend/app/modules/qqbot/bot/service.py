"""机器人管理服务：模块状态总览 + AI 聊天配置（展示 / 保存 / 连通测试）。

说明：AI 运行时配置的「读取」在核心服务 ``core/service.py``（AI 引擎依赖）；
本服务面向管理接口：令牌脱敏展示、加密保存、连通性测试与状态聚合（进程内单例）。
"""

from typing import Any, ClassVar

from app.common.enums import RET
from app.config.setting import settings
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.modules.message.websocket.service import MessageWebSocketService
from app.utils.api_profiles import PROFILE_FIELDS
from app.utils.crypto_util import CryptoUtil
from app.utils.model_failover import last_success_profile, profile_health

from ..core.constants import SYSTEM_AUTH
from ..core.service import QqBotService
from .crud import QqBotAiConfigCRUD, QqBotPersonaCRUD
from .schema import PersonaCreateSchema, PersonaUpdateSchema, QqBotAiConfigUpdateSchema


class BotService:
    """机器人管理服务（进程内单例）。"""

    _instance: ClassVar["BotService | None"] = None

    @classmethod
    def instance(cls) -> "BotService":
        """获取进程内单例"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ================================================= #
    # ******************* 状态总览 ********************* #
    # ================================================= #

    async def get_status(self) -> dict[str, Any]:
        """模块运行状态（供管理接口序列化）"""
        core = QqBotService.instance()
        plugins = core.plugins.list_plugins()
        ai_config = await core.get_ai_runtime_config()
        return {
            "enabled": bool(settings.QQBOT_ENABLED),
            "started": core.started,
            "self_id": int(MessageWebSocketService.instance().status.get("self_id") or 0),
            "plugin_dir": str(core.plugin_dir),
            "plugin_total": len(plugins),
            "plugin_enabled": sum(1 for p in plugins if p.enabled),
            "tool_total": len(core.plugins.collect_enabled_tools()),
            "command_total": core.plugins.command_count,
            "ai_enabled": bool(ai_config and ai_config.get("enabled")),
            "ai_configured": bool(ai_config and ai_config.get("api_key")),
        }

    # ================================================= #
    # ******************* 群列表 *********************** #
    # ================================================= #

    async def get_group_list(self) -> list[dict[str, Any]]:
        """机器人加入的全部群（供订阅页「群聊名称」筛选等场景使用）。

        对 NapCat 返回做规范化：``group_id`` 转 int、剔除无效群，字段收敛为
        ``group_id`` / ``group_name`` / ``member_count``。
        """
        groups = await QqBotService.instance().get_group_list()
        result: list[dict[str, Any]] = []
        for g in groups:
            try:
                group_id = int(g.get("group_id") or 0)
            except (TypeError, ValueError):
                continue
            if group_id <= 0:
                continue
            result.append(
                {
                    "group_id": group_id,
                    "group_name": str(g.get("group_name") or ""),
                    "member_count": int(g.get("member_count") or 0),
                }
            )
        return result

    # ================================================= #
    # ******************* AI 配置 ********************** #
    # ================================================= #

    async def get_ai_config_for_api(self) -> dict[str, Any]:
        """读取机器人配置（供管理接口展示：令牌脱敏）"""
        config = await QqBotService.instance().get_ai_runtime_config()
        if config is None:
            return {
                "bot_name": "WhaleChan",
                "bot_qq": 0,
                "owner_qq": 0,
                "auto_reply_probability": 0.05,
                "context_message_count": 20,
                "enabled": False,
                "model": "",
                "base_url": "",
                "api_key": "",
                "temperature": 0.7,
                "ai_timeout": 180.0,
                "system_prompt": "",
                "configured": False,
                "updated_time": None,
            }
        api_key = str(config.get("api_key") or "")
        return {
            "bot_name": str(config.get("bot_name") or "WhaleChan"),
            "bot_qq": int(config.get("bot_qq") or 0),
            "owner_qq": int(config.get("owner_qq") or 0),
            "auto_reply_probability": float(config.get("auto_reply_probability") if config.get("auto_reply_probability") is not None else 0.05),
            "context_message_count": int(config.get("context_message_count") if config.get("context_message_count") is not None else 20),
            "enabled": bool(config.get("enabled")),
            "api_profiles": [{**p, **profile_health(p), "api_key": self._mask_key(p.get("api_key", "")), "configured": bool(p.get("api_key"))} for p in config.get("api_profiles", [])],
            "active_profile_id": config.get("active_profile_id", ""),
            "auto_failover": config.get("auto_failover", True),
            "runtime_profile_id": last_success_profile(),
            "provider": config.get("provider", "openai"),
            "tools_enabled": config.get("tools_enabled", True),
            "use_temperature": config.get("use_temperature", True),
            "model": str(config.get("model") or ""),
            "base_url": str(config.get("base_url") or ""),
            "api_key": self._mask_key(api_key),
            "temperature": float(config.get("temperature", 0.7)),
            "ai_timeout": float(config.get("ai_timeout") or 180.0),
            "system_prompt": str(config.get("system_prompt") or ""),
            "configured": bool(api_key),
            "updated_time": config.get("updated_time"),
        }

    async def save_ai_config(self, data: QqBotAiConfigUpdateSchema) -> None:
        """保存 AI 配置（令牌加密存储；api_key 传空表示保持不变）"""
        values = data.model_dump(exclude_none=True)
        if "api_key" in values:
            plain_key = str(values.pop("api_key")).strip()
            if plain_key:
                values["api_key"] = CryptoUtil.encrypt(plain_key)
        async with async_db_session() as session, session.begin():
            crud = QqBotAiConfigCRUD(SYSTEM_AUTH, session)
            if "api_profiles" in values:
                old = await crud.get_config()
                previous = {p["id"]: p for p in (old.api_profiles or [])} if old else {}
                if old is None or old.api_profiles is None:
                    previous["legacy"] = {"api_key": (old.api_key if old else "") or settings.OPENAI_API_KEY}
                profiles = values["api_profiles"]
                ids = [p["id"] for p in profiles]
                if len(ids) != len(set(ids)):
                    raise CustomException(msg="API 配置 ID 不能重复")
                for profile in profiles:
                    old_key = previous.get(profile["id"], {}).get("api_key", "")
                    plain_key = profile.get("api_key", "").strip()
                    if not plain_key or plain_key == self._mask_key(CryptoUtil.decrypt_or_keep(old_key)):
                        profile["api_key"] = old_key
                    else:
                        profile["api_key"] = CryptoUtil.encrypt(plain_key)
                    if profile.get("enabled", True) and (not profile["model"].strip() or not profile["api_key"]):
                        raise CustomException(msg=f"请填写「{profile['name']}」的模型和 API 令牌")
                active_id = values.get("active_profile_id", old.active_profile_id if old else "")
                available = [p for p in profiles if p.get("enabled", True)]
                if not active_id and available:
                    active_id = available[0]["id"]
                active = next((p for p in available if p["id"] == active_id), None)
                if available and active is None:
                    raise CustomException(msg="首选 API 必须是已启用的配置")
                if not available and values.get("enabled", old.enabled if old else False):
                    raise CustomException(msg="启用 AI 时至少需要一套可用 API")
                values["active_profile_id"] = active_id if active else ""
                # 保持旧配置字段同步，便于旧页面与已有插件读取当前首选配置。
                if active:
                    values.update({key: active[key] for key in PROFILE_FIELDS})
            await crud.save_config(QqBotAiConfigUpdateSchema(**values))
        logger.info(
            "AI 配置已保存: enabled={} model={} base_url={} 令牌{}",
            values.get("enabled"),
            values.get("model"),
            values.get("base_url"),
            "已更新" if "api_key" in values else "未变更",
        )

    async def test_ai(self, message: str, profile_id: str | None = None) -> str:
        """AI 连通性测试（使用当前生效配置）"""
        if profile_id:
            import asyncio

            from langchain_core.messages import HumanMessage

            from app.utils.chat_models import build_chat_model

            from ..core.ai_chat import AiChatError

            config = await QqBotService.instance().get_ai_runtime_config()
            profile = next((p for p in (config or {}).get("api_profiles", []) if p["id"] == profile_id), None)
            if not profile:
                raise AiChatError("API 配置不存在，请先保存")
            try:
                reply = await asyncio.wait_for(build_chat_model({"api_candidates": [profile]}, timeout=profile.get("request_timeout", 30), max_retries=0).ainvoke([HumanMessage(content=message)]), timeout=profile.get("request_timeout", 30))
                return reply.text
            except Exception as error:
                raise AiChatError(f"该 API 测试失败：{type(error).__name__}") from error
        return await QqBotService.instance().ai.test_connection(message)

    @staticmethod
    def _mask_key(key: str) -> str:
        """令牌脱敏展示"""
        if not key:
            return ""
        if len(key) <= 8:
            return "****"
        return f"{key[:3]}****{key[-4:]}"

    # ================================================= #
    # ******************* AI 人格预设 ****************** #
    # ================================================= #

    async def list_personas(self) -> list[dict[str, Any]]:
        """人格预设列表"""
        async with async_db_session() as session, session.begin():
            crud = QqBotPersonaCRUD(SYSTEM_AUTH, session)
            rows = await crud.list_all()
        return [
            {
                "id": r.id,
                "name": r.name,
                "prompt": r.prompt,
                "is_active": r.is_active,
                "updated_time": r.updated_time,
            }
            for r in rows
        ]

    async def create_persona(self, data: PersonaCreateSchema) -> int:
        """创建人格；若为第一条，自动设为启用"""
        async with async_db_session() as session, session.begin():
            crud = QqBotPersonaCRUD(SYSTEM_AUTH, session)
            existing = await crud.list_all()
            persona = await crud.create(data=data.model_dump(exclude_none=True))
            if not existing:
                await crud.activate(persona.id)
            return persona.id

    async def update_persona(self, persona_id: int, data: PersonaUpdateSchema) -> None:
        """修改人格"""
        async with async_db_session() as session, session.begin():
            crud = QqBotPersonaCRUD(SYSTEM_AUTH, session)
            if await crud.get(id=persona_id) is None:
                raise CustomException(msg=f"人格不存在: {persona_id}", code=RET.NOT_FOUND.code)
            await crud.update(id=persona_id, data=data)

    async def delete_persona(self, persona_id: int) -> None:
        """删除人格（不允许删除最后一条 / 删除当前启用的会提示先切换）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotPersonaCRUD(SYSTEM_AUTH, session)
            persona = await crud.get(id=persona_id)
            if persona is None:
                raise CustomException(msg=f"人格不存在: {persona_id}", code=RET.NOT_FOUND.code)
            if persona.is_active:
                raise CustomException(msg="当前启用的人格不能删除，请先启用其他人格", code=RET.BAD_REQUEST.code)
            all_personas = await crud.list_all()
            if len(all_personas) <= 1:
                raise CustomException(msg="至少保留一条人格", code=RET.BAD_REQUEST.code)
            await crud.delete(ids=[persona_id])

    async def activate_persona(self, persona_id: int) -> None:
        """启用指定人格（唯一生效）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotPersonaCRUD(SYSTEM_AUTH, session)
            if await crud.get(id=persona_id) is None:
                raise CustomException(msg=f"人格不存在: {persona_id}", code=RET.NOT_FOUND.code)
            await crud.activate(persona_id)
