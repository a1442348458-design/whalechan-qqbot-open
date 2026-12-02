"""默认排序应在数据库分页前生效，并允许业务和用户覆盖。"""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import Integer
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.base_crud import CRUDBase
from app.core.base_schema import PaginationQueryParam


def test_unspecified_order_is_left_to_service():
    assert PaginationQueryParam().order_by is None
    assert PaginationQueryParam(order_by=None).order_by is None
    assert PaginationQueryParam(order_by="[]").order_by == []
    assert PaginationQueryParam(order_by='[{"id":"asc"}]').order_by == [{"id": "asc"}]


@pytest.mark.asyncio
async def test_default_order_applies_before_pagination():
    class Base(DeclarativeBase):
        pass

    class Record(Base):
        __tablename__ = "ordering_record"
        id: Mapped[int] = mapped_column(Integer, primary_key=True)

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine) as db:
            db.add_all([Record(id=n) for n in range(1, 6)])
            await db.flush()
            crud = CRUDBase(Record, None, db)
            # 数据权限与排序无关；这里仅隔离权限查询。
            crud._build_conditions = AsyncMock(return_value=[])
            first = await crud.page(offset=0, limit=2, order_by=None)
            second = await crud.page(offset=2, limit=2, order_by=[])
            ascending = await crud.page(offset=0, limit=2, order_by=[{"id": "asc"}])
            assert [r.id for r in first.items] == [5, 4]
            assert [r.id for r in second.items] == [3, 2]
            assert [r.id for r in ascending.items] == [1, 2]
            assert first.total == second.total == 5
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_chat_order_maps_to_agno_columns():
    from app.modules.ai.chat.crud import ChatSessionCRUD

    crud = object.__new__(ChatSessionCRUD)
    crud.db = AsyncMock()
    crud.db.get_sessions.return_value = ([], 0)
    crud.user_id = "test-user"
    for order, column, direction in (
        (None, "updated_at", "desc"),
        ([{"created_time": "asc"}], "created_at", "asc"),
    ):
        await crud.list_page(page_no=1, page_size=10, order_by=order)
        assert crud.db.get_sessions.call_args.kwargs["sort_by"] == column
        assert crud.db.get_sessions.call_args.kwargs["sort_order"] == direction
