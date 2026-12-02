"""菜单种子增量补种测试：缺失菜单补入、空图标补齐、自定义图标不被覆盖。"""

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_db_session, async_engine
from app.modules.system.menu.model import MenuModel
from app.scripts.initialize import InitializeData


async def _ensure_test_db() -> None:
    """确保测试库已建表并初始化（幂等）；支持脱离全套件独立运行"""
    await InitializeData().init_db()


async def _qqbot_child(session: AsyncSession, route_path: str) -> MenuModel | None:
    """查询 QQ机器人目录下指定 route_path 的子菜单"""
    parent = (await session.execute(select(MenuModel).where(MenuModel.route_path == "/qqbot"))).scalars().first()
    if parent is None:
        return None
    return (
        await session.execute(select(MenuModel).where(MenuModel.parent_id == parent.id, MenuModel.route_path == route_path))
    ).scalars().first()


class TestMenuSync:
    """菜单增量补种（已有库场景）"""

    async def test_missing_icon_filled_custom_kept(self) -> None:
        """空图标 → 按种子补齐；已有自定义图标 → 保持不变"""
        await async_engine.dispose()
        await _ensure_test_db()
        try:
            # 模拟老库：手动添加的「机器人管理」没有图标；「定时订阅」有自定义图标
            async with async_db_session() as session, session.begin():
                bot = await _qqbot_child(session, "bot")
                subscription = await _qqbot_child(session, "subscription")
                assert bot is not None and subscription is not None
                bot.icon = None
                subscription.icon = "ri:user-custom"

            await _ensure_test_db()  # 再次初始化 → 触发增量补种

            async with async_db_session() as session:
                bot = await _qqbot_child(session, "bot")
                subscription = await _qqbot_child(session, "subscription")
                assert bot is not None and subscription is not None
                assert bot.icon == "ri:robot-2-line"  # 空图标按种子补齐
                assert subscription.icon == "ri:user-custom"  # 自定义图标不被覆盖
        finally:
            # 还原为种子值，避免影响其他用例
            async with async_db_session() as session, session.begin():
                bot = await _qqbot_child(session, "bot")
                subscription = await _qqbot_child(session, "subscription")
                if bot is not None:
                    bot.icon = "ri:robot-2-line"
                if subscription is not None:
                    subscription.icon = "ri:time-line"

    async def test_deleted_menu_readded(self) -> None:
        """已存在的库缺失菜单 → 初始化时自动补回（含按钮子项）"""
        await async_engine.dispose()
        await _ensure_test_db()
        try:
            async with async_db_session() as session, session.begin():
                plugin_menu = await _qqbot_child(session, "plugin")
                assert plugin_menu is not None
                # 连同按钮子项一起删除（模拟被误删/老库缺失）
                await session.execute(delete(MenuModel).where(MenuModel.parent_id == plugin_menu.id))
                await session.execute(delete(MenuModel).where(MenuModel.id == plugin_menu.id))

            async with async_db_session() as session:
                assert await _qqbot_child(session, "plugin") is None

            await _ensure_test_db()  # 再次初始化 → 自动补回

            async with async_db_session() as session:
                plugin_menu = await _qqbot_child(session, "plugin")
                assert plugin_menu is not None
                assert plugin_menu.icon == "ri:apps-2-line"
                buttons = (await session.execute(select(MenuModel).where(MenuModel.parent_id == plugin_menu.id))).scalars().all()
                assert len(buttons) >= 1  # 按钮子项一并补回
        finally:
            pass  # 补回后即种子状态，无需还原
