"""错误日志服务：管理接口查询/删除 + 错误收集器落库入口。"""

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.setting import settings
from app.core.base_schema import AuthSchema, PageResultSchema
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.utils.common_util import search_to_dict

from .crud import ErrorLogCRUD
from .model import ErrorLogModel
from .schema import ErrorLogDetailOutSchema, ErrorLogOutSchema, ErrorLogQueryParam


class ErrorLogService:
    """错误日志管理服务（仅查询/删除）。"""

    def __init__(self, auth: AuthSchema, db: AsyncSession) -> None:
        self.auth = auth
        self.db = db

    async def page(
        self,
        page_no: int,
        page_size: int,
        search: ErrorLogQueryParam | None = None,
        order_by: list[dict[str, str]] | None = None,
    ) -> PageResultSchema[ErrorLogOutSchema]:
        crud = ErrorLogCRUD(self.auth, self.db)
        return await crud.page(
            offset=(page_no - 1) * page_size,
            limit=page_size,
            order_by=order_by or [{"id": "desc"}],
            search=search_to_dict(search),
            out_schema=ErrorLogOutSchema,
        )

    async def detail(self, id: int) -> ErrorLogDetailOutSchema:
        crud = ErrorLogCRUD(self.auth, self.db)
        obj = await crud.get_or_404(id=id)
        return ErrorLogDetailOutSchema.model_validate(obj)

    async def delete(self, ids: list[int]) -> None:
        if not ids:
            raise CustomException(msg="删除失败，删除对象不能为空")
        existing = await ErrorLogCRUD(self.auth, self.db).get_list(search={"id": ("in", ids)})
        existing_map = {obj.id for obj in existing}
        for nid in ids:
            if nid not in existing_map:
                raise CustomException(msg=f"删除失败，ID为{nid}的数据不存在")
        await ErrorLogCRUD(self.auth, self.db).delete(ids=ids)


_CLEANUP_BATCH_SIZE = 500
_CLEANUP_MAX_BATCHES = 100


async def cleanup_expired_error_logs(days: int) -> dict[str, int]:
    """按 UTC 创建时间分批物理删除，仅处理错误日志；0 表示关闭清理。"""
    if days < 0:
        raise ValueError("错误日志保留天数不能为负数")
    deleted = 0
    if days == 0:
        return {"days": days, "error_deleted": deleted}

    expired = ErrorLogModel.created_time < datetime.now(UTC) - timedelta(days=days)
    select_batch = (
        select(ErrorLogModel.id)
        .where(expired)
        .order_by(ErrorLogModel.created_time, ErrorLogModel.id)
        .limit(_CLEANUP_BATCH_SIZE)
    )
    for _ in range(_CLEANUP_MAX_BATCHES):
        async with async_db_session() as session, session.begin():
            ids = (await session.scalars(select_batch)).all()
            if not ids:
                break
            # 重验 cutoff：并发修改的记录不能因为已被选入批次而误删。
            result = cast(CursorResult, await session.execute(delete(ErrorLogModel).where(ErrorLogModel.id.in_(ids), expired)))
            deleted += max(result.rowcount or 0, 0)
        if len(ids) < _CLEANUP_BATCH_SIZE:
            break
    else:
        logger.info("错误日志清理达到本次批次上限；剩余记录由后续任务处理")
    return {"days": days, "error_deleted": deleted}


async def run_error_log_cleanup() -> dict[str, int]:
    """供调度器的 asyncio 执行器调用，复用应用的数据库事件循环。"""
    return await cleanup_expired_error_logs(settings.ERROR_LOG_RETENTION_DAYS)


async def record_error(data: dict[str, Any]) -> None:
    """把一条错误记录写入数据库（供错误收集器调用；无请求上下文，自建会话）。

    写库失败**静默吞掉**：不能再触发 ``logger.error``，否则会递归进入错误收集 sink。
    """
    try:
        async with async_db_session() as session, session.begin():
            session.add(ErrorLogModel(**data))
    except Exception:
        pass
