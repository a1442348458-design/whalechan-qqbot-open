"""定时订阅子模块数据访问层（CRUD）。

职责边界：只做数据库增删改查，不处理业务编排（执行/调度逻辑在 service 层）。
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, get_args

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.base_crud import CRUDBase
from app.core.base_schema import AuthSchema, PageResultSchema

from .model import QqBotSubscriptionModel
from .schema import (
    QqBotSubscriptionCreateSchema,
    QqBotSubscriptionUpdateSchema,
    SubscriptionOutSchema,
    SubscriptionReportCommand,
    SubscriptionReportSummary,
)

REPORT_COMMANDS = get_args(SubscriptionReportCommand)


class QqBotSubscriptionCRUD(CRUDBase[QqBotSubscriptionModel, QqBotSubscriptionCreateSchema, QqBotSubscriptionUpdateSchema]):
    """定时订阅数据层"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        super().__init__(model=QqBotSubscriptionModel, auth=auth, db=db)

    async def list_enabled(self) -> Sequence[QqBotSubscriptionModel]:
        """全部启用的订阅（订阅插件调度器扫描用）"""
        return await self.get_list(search={"enabled": True})

    async def list_all(self) -> Sequence[QqBotSubscriptionModel]:
        """全部订阅（含停用；群报表自动配置去重用）"""
        return await self.get_list(order_by=[{"id": "asc"}])

    async def list_by_owner(self, owner_user_id: int) -> Sequence[QqBotSubscriptionModel]:
        """某用户创建的订阅（QQ 端 #订阅列表 用）"""
        return await self.get_list(search={"owner_user_id": owner_user_id}, order_by=[{"id": "asc"}])

    async def count_by_owner(self, owner_user_id: int) -> int:
        """某用户的订阅数量（创建上限校验用）"""
        return await self.count(owner_user_id=owner_user_id)

    async def list_group_reports(self, group_id: int) -> Sequence[QqBotSubscriptionModel]:
        """发往指定群的日报/周报订阅（群成员可共同管理）"""
        return await self.get_list(
            search={"target_type": "group", "target_id": group_id, "command": ("in", REPORT_COMMANDS)},
            order_by=[{"id": "asc"}],
        )

    async def _build_conditions(
        self, include_deleted: bool = False, *, report_command: SubscriptionReportCommand | None = None, **kwargs: Any
    ) -> list[ColumnElement]:
        conditions = await super()._build_conditions(include_deleted=include_deleted, **kwargs)
        if report_command is not None:
            conditions.extend((self.model.target_type == "group", self.model.command == report_command))
        return conditions

    async def page_overview(
        self, *, page_no: int, page_size: int, search: dict[str, Any]
    ) -> PageResultSchema[SubscriptionReportSummary | SubscriptionOutSchema]:
        """先筛选，再按群报表类型合并；普通订阅按原记录分页。"""
        model = self.model
        is_group_report = and_(model.target_type == "group", model.command.in_(REPORT_COMMANDS))
        matched = (
            select(model.id, model.target_id, model.enabled, case((is_group_report, model.command)).label("report_command"))
            .where(*await self._build_conditions(**search))
            .subquery()
        )
        report = matched.c.report_command
        grouped = (
            select(
                report,
                func.max(matched.c.id).label("last_id"),
                func.count(func.distinct(matched.c.target_id)).label("group_count"),
                func.count().label("subscription_count"),
                func.sum(case((matched.c.enabled, 1), else_=0)).label("enabled_count"),
            )
            .group_by(report, case((report.is_(None), matched.c.id)))
            .subquery()
        )
        total = await self.db.scalar(select(func.count()).select_from(grouped)) or 0
        offset = (page_no - 1) * page_size
        report_order = case(
            {command: index for index, command in enumerate(REPORT_COMMANDS)},
            value=grouped.c.report_command,
            else_=len(REPORT_COMMANDS),
        )
        rows = await self.db.execute(
            select(grouped, model)
            .outerjoin(model, and_(grouped.c.report_command.is_(None), grouped.c.last_id == model.id))
            .order_by(report_order, grouped.c.last_id.desc())
            .offset(offset)
            .limit(page_size)
        )
        items: list[SubscriptionReportSummary | SubscriptionOutSchema] = []
        for report_command, _, group_count, subscription_count, enabled_count, subscription in rows:
            if report_command is None:
                items.append(SubscriptionOutSchema.model_validate(subscription))
            else:
                items.append(
                    SubscriptionReportSummary(
                        id=f"report:{report_command}",
                        report_command=report_command,
                        group_count=group_count,
                        subscription_count=subscription_count,
                        enabled_count=enabled_count,
                    )
                )
        return PageResultSchema(
            page_no=page_no, page_size=page_size, total=total, has_next=offset + page_size < total, items=items
        )

    async def mark_run(self, subscription_id: int, *, result: str) -> None:
        """记录一次执行：更新最近时间/结果、累计次数（次数用表达式自增，避免并发覆盖）"""
        await self.db.execute(
            update(QqBotSubscriptionModel)
            .where(QqBotSubscriptionModel.id == subscription_id)
            .values(
                last_run_time=datetime.now(),
                last_result=result[:500],
                run_count=QqBotSubscriptionModel.run_count + 1,
            ),
        )
        await self.db.flush()
