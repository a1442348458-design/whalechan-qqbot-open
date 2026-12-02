"""定时订阅服务：订阅数据管理（增删查改 / 启停）与执行（调用插件命令并发送结果）。

说明：
- 订阅的「执行」依赖核心服务的命令体系（``execute_command`` / 虚拟消息构造）与消息发送能力；
- 管理接口（页面「定时订阅」）、QQ 端命令与 AI 工具（订阅插件）共用本服务（进程内单例）。
"""

from collections.abc import Sequence
from typing import Any, ClassVar

from app.common.enums import RET
from app.core.base_schema import AuthSchema, PageResultSchema
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.utils.common_util import search_to_dict

from ..access.service import AccessService
from ..core.constants import SYSTEM_AUTH
from ..core.service import QqBotService
from .crud import QqBotSubscriptionCRUD
from .schema import QqBotSubscriptionCreateSchema, SubscriptionOutSchema, SubscriptionQueryParam, SubscriptionReportSummary


class SubscriptionService:
    """定时订阅服务（进程内单例）。"""

    _instance: ClassVar["SubscriptionService | None"] = None

    @classmethod
    def instance(cls) -> "SubscriptionService":
        """获取进程内单例"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ================================================= #
    # ******************* 执行 ************************* #
    # ================================================= #

    async def execute_subscription(self, subscription_id: int) -> str:
        """执行一条订阅：调用目标插件命令，把结果发送给订阅者，并记录执行轨迹。

        Returns:
            本次执行结果的摘要文本。
        """
        core = QqBotService.instance()
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            subscription = await crud.get(id=subscription_id)
            if subscription is not None and subscription.target_type == "group" and AccessService.instance().is_globally_blocked(group_id=subscription.target_id):
                summary = "(目标群已加入系统黑名单，已跳过推送)"
                await crud.mark_run(subscription_id, result=summary)
                return summary
        if subscription is None:
            raise CustomException(msg=f"订阅不存在: {subscription_id}", code=RET.NOT_FOUND.code)

        command_line = f"#{subscription.command} {subscription.args}".strip()
        message = core.build_virtual_message(
            user_id=subscription.owner_user_id,
            nickname="定时订阅",
            text=command_line,
            target_type=subscription.target_type,
            target_id=subscription.target_id,
        )
        try:
            result = await core.execute_command(subscription.command, subscription.args or "", message=message)
            summary = (result or "").strip()
            if not summary:
                # 约定：命令返回空结果表示「本次无内容可推送」（如群日报/周报统计窗口内无消息），
                # 静默跳过、不发任何消息，避免每天推送「还没有可统计的消息」这类噪声。
                summary = "(无内容，已跳过推送)"
                logger.info("订阅已执行（无内容，跳过推送）: [{}] {}", subscription.id, command_line)
            else:
                text = f"⏰ 定时订阅「{subscription.schedule_text or subscription.cron} · {command_line}」\n{summary}"
                # 群日报/周报自动推送：附提示，告诉群员可 @机器人 关闭本群的自动推送
                if subscription.target_type == "group" and subscription.command in ("日报", "周报"):
                    text += f"\n\n💡 想关闭本群的自动{subscription.command}？@机器人 说「关闭{subscription.command}」即可。"
                if subscription.target_type == "group":
                    await core.send_text(text, group_id=subscription.target_id)
                else:
                    await core.send_text(text, user_id=subscription.target_id)
                logger.info("订阅已执行: [{}] {} -> {}", subscription.id, command_line, summary[:60])
        except Exception as e:
            summary = f"执行失败: {e}"
            logger.warning("订阅执行失败: [{}] {} | {}", subscription.id, command_line, e)

        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            await crud.mark_run(subscription_id, result=summary)
        return summary

    async def list_enabled_subscriptions(self) -> Sequence[Any]:
        """全部启用中的订阅（订阅插件调度器扫描用）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            return await crud.list_enabled()

    async def list_all_subscriptions(self) -> Sequence[Any]:
        """全部订阅（含停用；群报表自动配置去重用）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            return await crud.list_all()

    # ================================================= #
    # ******************* 管理接口 ********************* #
    # ================================================= #

    async def page_subscriptions(
        self,
        auth: AuthSchema,
        db: Any,
        *,
        page_no: int,
        page_size: int,
        search: SubscriptionQueryParam | None = None,
        order_by: list[dict[str, str]] | None = None,
    ) -> PageResultSchema[SubscriptionOutSchema]:
        """分页查询订阅（管理接口）"""
        crud = QqBotSubscriptionCRUD(auth, db)
        return await crud.page(
            offset=(page_no - 1) * page_size,
            limit=page_size,
            order_by=order_by or [{"id": "desc"}],
            search=self._search_filters(search),
            out_schema=SubscriptionOutSchema,
        )

    async def page_subscription_overview(
        self, auth: AuthSchema, db: Any, *, page_no: int, page_size: int, search: SubscriptionQueryParam
    ) -> PageResultSchema[SubscriptionReportSummary | SubscriptionOutSchema]:
        """分页查询管理页的订阅总览。"""
        return await QqBotSubscriptionCRUD(auth, db).page_overview(
            page_no=page_no, page_size=page_size, search=self._search_filters(search)
        )

    def _search_filters(self, search: SubscriptionQueryParam | None) -> dict[str, Any]:
        search_dict = search_to_dict(search, {}) or {}
        # 「按插件筛选」：plugin 不是订阅表列，映射为该插件的全部命令后做 command IN 过滤
        plugin_name = search_dict.pop("plugin", "").strip()
        if plugin_name:
            search_dict["command"] = ("in", self._plugin_commands(plugin_name))
        return search_dict

    @staticmethod
    def _plugin_commands(plugin_name: str) -> list[str]:
        """某插件已注册的命令名列表；插件未加载或无命令时返回空列表（→ 空结果）。"""
        plugin = QqBotService.instance().plugins.get(plugin_name)
        if plugin is None:
            return []
        return list(plugin.command_specs.keys())

    async def set_subscription_state(self, subscription_id: int, enabled: bool) -> None:
        """启用/停用订阅（管理接口）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            if not await crud.exists(id=subscription_id):
                raise CustomException(msg=f"订阅不存在: {subscription_id}", code=RET.NOT_FOUND.code)
            await crud.set(ids=[subscription_id], enabled=enabled)
        logger.info("订阅状态已更新: [{}] enabled={}", subscription_id, enabled)

    async def delete_subscriptions(self, ids: list[int]) -> None:
        """删除订阅（管理接口，软删除）"""
        if not ids:
            raise CustomException(msg="删除失败，删除对象不能为空")
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            await crud.delete(ids=ids)

    async def delete_subscription_any(self, subscription_id: int) -> bool:
        """删除任意订阅（主人管理，不校验归属）；返回是否删除成功。"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            if not await crud.exists(id=subscription_id):
                return False
            await crud.delete(ids=[subscription_id])
        return True

    async def set_subscription_state_any(self, subscription_id: int, enabled: bool) -> bool:
        """启停任意订阅（主人管理，不校验归属）；返回是否成功。"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            if not await crud.exists(id=subscription_id):
                return False
            await crud.set(ids=[subscription_id], enabled=enabled)
        return True

    async def toggle_subscription_any(self, subscription_id: int) -> bool | None:
        """切换任意订阅启用状态（主人管理）；返回新状态，未找到返回 None。"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            sub = await crud.get(id=subscription_id)
            if sub is None:
                return None
            new_state = not sub.enabled
            await crud.set(ids=[sub.id], enabled=new_state)
            return new_state

    # ================================================= #
    # ************** QQ 端 / AI 工具调用 **************** #
    # ================================================= #

    async def create_subscription(self, data: QqBotSubscriptionCreateSchema) -> Any:
        """创建订阅（QQ 端命令与 AI 工具使用）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            return await crud.create(data=data)

    async def list_user_subscriptions(self, owner_user_id: int) -> Sequence[Any]:
        """某用户创建的订阅（QQ 端 #订阅列表）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            return await crud.list_by_owner(owner_user_id)

    async def list_group_report_subscriptions(self, group_id: int) -> Sequence[Any]:
        """发往指定群的日报/周报订阅（群成员可共同管理）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            return await crud.list_group_reports(group_id)

    async def get_subscription(self, subscription_id: int) -> Any:
        """按 id 取单个订阅（不存在返回 None）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            return await crud.get(id=subscription_id)

    async def count_user_subscriptions(self, owner_user_id: int) -> int:
        """某用户的订阅数量（创建上限校验）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            return await crud.count_by_owner(owner_user_id)

    async def toggle_user_subscription(self, subscription_id: int, owner_user_id: int) -> bool | None:
        """切换订阅启用状态（仅本人可操作）；返回新状态，未找到返回 None"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            sub = await crud.get(id=subscription_id, owner_user_id=owner_user_id)
            if sub is None:
                return None
            new_state = not sub.enabled
            await crud.set(ids=[sub.id], enabled=new_state)
            return new_state

    async def set_user_subscription_state(self, subscription_id: int, owner_user_id: int, enabled: bool) -> bool:
        """把本人的订阅设为指定状态（AI 工具用，幂等）；返回是否找到该订阅"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            sub = await crud.get(id=subscription_id, owner_user_id=owner_user_id)
            if sub is None:
                return False
            if sub.enabled != enabled:
                await crud.set(ids=[sub.id], enabled=enabled)
            return True

    async def delete_user_subscription(self, subscription_id: int, owner_user_id: int) -> bool:
        """删除本人的订阅；返回是否删除成功"""
        async with async_db_session() as session, session.begin():
            crud = QqBotSubscriptionCRUD(SYSTEM_AUTH, session)
            sub = await crud.get(id=subscription_id, owner_user_id=owner_user_id)
            if sub is None:
                return False
            await crud.delete(ids=[sub.id])
            return True
