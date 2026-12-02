"""群聊日报子模块数据服务：消息写入 / 窗口读取 / 超期清理。

时间口径：``created_time`` 沿用项目惯例存 **UTC 挂钟时间**（ModelMixin 默认
``datetime.now(UTC)``，MySQL DATETIME 不存时区）。本模块提供本地↔UTC 换算工具，
查询窗口按「本地自然日」计算后转 UTC 再与 ``created_time`` 比较。
"""

from datetime import UTC, datetime, time, timedelta
from typing import Any, ClassVar

from sqlalchemy import delete, select

from app.core.database import async_db_session
from app.core.logger import logger

from .model import QqBotGroupMessageModel

# 本机时区（按当前时间取固定偏移；中国大陆无夏令时，进程内保持不变）
_LOCAL_TZ = datetime.now().astimezone().tzinfo


def local_range_to_utc(start_local: datetime, end_local: datetime) -> tuple[datetime, datetime]:
    """本地时间窗口 → UTC naive（与 created_time 的存储口径一致）"""
    return (
        start_local.replace(tzinfo=_LOCAL_TZ).astimezone(UTC).replace(tzinfo=None),
        end_local.replace(tzinfo=_LOCAL_TZ).astimezone(UTC).replace(tzinfo=None),
    )


def utc_to_local(dt: datetime) -> datetime:
    """UTC naive（库中存储口径）→ 本地 naive 时间"""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC).astimezone(_LOCAL_TZ).replace(tzinfo=None)
    return dt.astimezone(_LOCAL_TZ).replace(tzinfo=None)


class GroupReportService:
    """群消息记录服务（进程内单例，供群日报插件调用）"""

    _instance: ClassVar["GroupReportService | None"] = None

    @classmethod
    def instance(cls) -> "GroupReportService":
        """获取进程内单例"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    async def record_message(
        self,
        *,
        group_id: int,
        group_name: str,
        user_id: int,
        nickname: str,
        text: str,
        images: int = 0,
        ats: int = 0,
    ) -> None:
        """写入一条群消息记录（调用方已做名单过滤；异常由调用方兜底）"""
        async with async_db_session() as session, session.begin():
            session.add(
                QqBotGroupMessageModel(
                    group_id=int(group_id),
                    group_name=(group_name or "")[:128],
                    user_id=int(user_id),
                    nickname=(nickname or "")[:128],
                    text=(text or "")[:500],
                    images=int(images),
                    ats=int(ats),
                )
            )

    async def list_messages(self, group_id: int, *, days: int) -> list[Any]:
        """读取最近 N 个自然日（含今天）的群消息，按时间升序返回 ORM 行"""
        now_local = datetime.now()
        start_local = datetime.combine((now_local - timedelta(days=days - 1)).date(), time.min)
        start_utc, end_utc = local_range_to_utc(start_local, now_local + timedelta(minutes=1))
        async with async_db_session() as session:
            stmt = (
                select(QqBotGroupMessageModel)
                .where(
                    QqBotGroupMessageModel.group_id == int(group_id),
                    QqBotGroupMessageModel.created_time >= start_utc,
                    QqBotGroupMessageModel.created_time <= end_utc,
                    QqBotGroupMessageModel.is_deleted.is_(False),
                )
                .order_by(QqBotGroupMessageModel.created_time.asc(), QqBotGroupMessageModel.id.asc())
            )
            return list((await session.scalars(stmt)).all())

    async def cleanup(self, retention_days: int) -> int:
        """删除超过保留天数的消息记录，返回删除行数（硬删除：日志类数据不做软删）"""
        cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=retention_days)
        async with async_db_session() as session, session.begin():
            result = await session.execute(delete(QqBotGroupMessageModel).where(QqBotGroupMessageModel.created_time < cutoff))
            removed = int(result.rowcount or 0)
        if removed:
            logger.info("群日报消息清理: 删除 {} 条过期记录（保留 {} 天）", removed, retention_days)
        return removed
