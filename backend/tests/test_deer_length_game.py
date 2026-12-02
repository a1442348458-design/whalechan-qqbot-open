import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select, update

from app.modules.qqbot.core.base import collect_ai_tool_methods, collect_command_methods
from app.modules.qqbot.deer_calendar import service as game
from app.modules.qqbot.deer_calendar.model import DeerPlayer, DeerRecord
from qq_plugins.deer_calendar import plugin as module
from qq_plugins.deer_calendar.avatars import placeholder
from qq_plugins.deer_calendar.plugin import DeerCalendarPlugin


async def test_checkin_rewards_once_and_keeps_existing_records(deer_db, monkeypatch):
    monkeypatch.setattr(game.random, "randint", lambda a, b: b)
    today = date(2026, 10, 28)
    result = await game.calendar_data(1, today, 2026, 10, "戒鹿", "甲", 100)
    assert result["length"] == 1050 and "+0.50" in result["note"]
    with pytest.raises(ValueError, match="月亮章"):
        await game.calendar_data(1, today, 2026, 10, "鹿", "甲", 100)
    assert (await game.profile(1, "甲"))["effective"] == 1050
    result = await game.calendar_data(1, date(2026, 10, 27), 2026, 10, "鹿", "甲", 100)
    assert result["length"] == 1000 and "-0.50" in result["note"]
    async with game.database() as db:
        db.add(DeerRecord(user_id=2, day=date(2026, 10, 26), status="戒撸"))
    result = await game.calendar_data(2, today, 2026, 10, "鹿历")
    assert result["length"] is None


@pytest.mark.parametrize("attacker_wins", [0, 1])
async def test_duel_recovery_preserves_later_rewards(deer_db, monkeypatch, attacker_wins):
    now = [1000]
    monkeypatch.setattr(game.time, "time", lambda: now[0])
    await game.profile(1, "甲", 100)
    await game.profile(2, "乙", 100)
    rolls = iter([attacker_wins, 80, 100, 120])
    monkeypatch.setattr(game.random, "randint", lambda a, b: next(rolls))
    result = await game.duel(100, 1, 2, "甲")
    winner, loser = (1, 2) if attacker_wins else (2, 1)
    assert result["winner_id"] == winner and result["gain"] == 80 and result["loss"] == 100 and result["seconds"] == 120
    assert (await game.profile(winner, "胜者"))["effective"] == 1080
    assert (await game.profile(loser, "败者"))["effective"] == 900
    with pytest.raises(ValueError, match="冷却或恢复"):
        await game.duel(100, 1, 2, "甲")
    assert [(await game.leaderboard())["rows"][i]["effective"] for i in (0, 1)] == [1080, 900]
    monkeypatch.setattr(game.random, "randint", lambda a, b: 50)
    await game.calendar_data(loser, date(2026, 10, 28), 2026, 10, "戒鹿", "败者", 100)
    now[0] = 1061
    with pytest.raises(ValueError, match="冷却或恢复"):
        await game.duel(100, 1, 2, "甲")
    now[0] = 1120
    player = await game.profile(loser, "败者")
    assert player["effective"] == 1050 and player["remaining"] == 0
    assert player["cooldown_remaining"] == 1680
    assert [(await game.leaderboard())["rows"][i]["effective"] for i in (0, 1)] == [1080, 1050]


async def test_unbounded_lengths_and_group_boundaries(deer_db, monkeypatch):
    await game.profile(1, "甲", 100)
    await game.profile(2, "乙", 200)
    with pytest.raises(ValueError, match="尚未参与"):
        await game.duel(100, 1, 2, "甲")
    assert (await game.leaderboard())["total"] == 2  # 全库榜：不同群的玩家一起排。
    for group, target, error in [(0, 2, "群聊"), (100, 1, "自己")]:
        with pytest.raises(ValueError, match=error):
            await game.duel(group, 1, target, "甲")
    await game.profile(2, "乙", 100)
    async with game.database() as db:
        await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == 1).values(length=10000))
        await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == 2).values(length=5))
    rolls = iter([1, 80, 100, 60])
    monkeypatch.setattr(game.random, "randint", lambda a, b: next(rolls))
    result = await game.duel(100, 1, 2, "甲")
    assert result["gain"] == 80 and result["loss"] == 100
    monkeypatch.setattr(game.random, "randint", lambda a, b: b)
    result = await game.calendar_data(2, date(2026, 10, 28), 2026, 10, "鹿", "乙", 100)
    assert result["length"] == -145
    assert (await game.profile(1, "甲"))["effective"] == 10080


async def test_concurrent_duels_and_checkins_settle_once(deer_db, monkeypatch):
    await game.profile(1, "甲", 100)
    await game.profile(2, "乙", 100)
    monkeypatch.setattr(game.random, "randint", lambda a, b: b)
    results = await asyncio.gather(game.duel(100, 1, 2, "甲"), game.duel(100, 1, 2, "甲"), return_exceptions=True)
    assert sum(isinstance(value, dict) for value in results) == 1
    assert sum(isinstance(value, ValueError) for value in results) == 1
    async with game.database() as db:
        assert (await db.execute(select(func.sum(DeerPlayer.wins), func.sum(DeerPlayer.losses)))).one() == (1, 1)
    results = await asyncio.gather(*[game.calendar_data(1, date(2026, 10, 28), 2026, 10, "戒鹿") for _ in range(2)], return_exceptions=True)
    assert sum(isinstance(value, dict) for value in results) == 1
    assert sum(isinstance(value, ValueError) for value in results) == 1


async def test_command_mentions_and_all_game_routes_send_images(deer_db, monkeypatch):
    monkeypatch.setattr(module, "avatar", AsyncMock(side_effect=lambda user_id, nickname: placeholder(nickname)))
    plugin = DeerCalendarPlugin(None, None)
    assert {"鹿", "戒鹿", "鹿历", "鹿鹿档案", "拼刀", "鹿鹿榜", "拼刀帮助", "举铁"} <= set(collect_command_methods(plugin))
    assert len(collect_ai_tool_methods(plugin)) == 2
    ctx = SimpleNamespace(user_id=1, sender_nickname="甲", group_id=100, args=[], reply_segments=AsyncMock(), reply=AsyncMock(),
                          message=SimpleNamespace(self_id=999, message=[
                              SimpleNamespace(type="at", data={"qq": "999"}),
                              SimpleNamespace(type="at", data={"qq": "2"})]))
    for method in (plugin.cmd_profile, plugin.cmd_duel, plugin.cmd_leaderboard, plugin.cmd_game_help, plugin.cmd_lift):
        assert await method(ctx) is None
    await game.profile(2, "乙", 100)
    assert await plugin.cmd_duel(ctx) is None
    ctx.message.message.append(SimpleNamespace(type="at", data={"qq": "3"}))
    await plugin.cmd_duel(ctx)
    ctx.group_id = None
    await plugin.cmd_duel(ctx)
    await plugin.cmd_leaderboard(ctx)
    for call in ctx.reply_segments.call_args_list:
        assert [segment["type"] for segment in call.args[0]] == ["image"]
        assert call.args[0][0]["data"]["file"].startswith("base64://iVBOR")
    assert ctx.reply.await_count == ctx.reply_segments.await_count
    assert all(call.kwargs == {"quote": False} for call in ctx.reply.call_args_list)


async def test_text_summaries_report_actual_lift_and_duel_results(deer_db, monkeypatch):
    monkeypatch.setattr(module, "avatar", AsyncMock(side_effect=lambda user_id, nickname: placeholder(nickname)))
    monkeypatch.setattr(game.random, "randint", lambda a, b: b)
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=1, sender_nickname="甲", group_id=100, args=[], reply_segments=AsyncMock(), reply=AsyncMock(),
                          message=SimpleNamespace(self_id=999, message=[SimpleNamespace(type="at", data={"qq": "2"})]))
    await plugin.cmd_lift(ctx)
    assert ctx.reply.call_args.args[0] == "举铁成功：+1.00 cm，当前 11.00 cm；冷却 30分00秒。"
    await game.profile(2, "乙", 100)
    await plugin.cmd_duel(ctx)
    summary = ctx.reply.call_args.args[0]
    assert summary == "拼刀：甲胜 +0.80 cm；乙负 -1.00 cm。"
    await plugin.cmd_duel(ctx)
    assert "冷却或恢复" in ctx.reply.call_args.args[0]


async def test_leaderboard_defaults_to_my_page_and_pages_by_ten(deer_db):
    for user_id in range(1, 13):
        await game.profile(user_id, f"玩家{user_id}", 100)
    async with game.database() as db:
        for user_id in range(1, 13):
            await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == user_id).values(
                length=1000 + (13 - user_id) * 10))
    board = await game.leaderboard(user_id=12)  # 自己最后一名，应落在第 2 页。
    assert board["total"] == 12 and board["pages"] == 2 and board["page"] == 2
    assert [row["rank"] for row in board["rows"]] == [11, 12]
    assert board["me"]["rank"] == 12
    first = await game.leaderboard(user_id=12, page=1)
    assert [row["rank"] for row in first["rows"]] == list(range(1, 11))
    assert first["rows"][0]["user_id"] == 1
    assert (await game.leaderboard(user_id=12, page=99))["page"] == 2  # 越界回落到最后一页。
    assert (await game.leaderboard(user_id=999))["page"] == 1  # 未上榜看第一页。
    assert (await game.leaderboard(user_id=999))["me"] is None


async def test_leaderboard_command_reports_my_rank_and_accepts_page(deer_db, monkeypatch):
    monkeypatch.setattr(module, "avatar", AsyncMock(side_effect=lambda user_id, nickname: placeholder(nickname)))
    for user_id in range(1, 13):
        await game.profile(user_id, f"玩家{user_id}", 100)
    async with game.database() as db:
        for user_id in range(1, 13):
            await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == user_id).values(
                length=1000 + (13 - user_id) * 10))
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=12, sender_nickname="十二", group_id=100, args=[],
                          reply_segments=AsyncMock(), reply=AsyncMock())
    await plugin.cmd_leaderboard(ctx)
    summary = ctx.reply.call_args.args[0]
    assert "第 11-12 名" in summary and "共 12 人" in summary and "你第 12 名" in summary
    ctx.args = ["1"]
    await plugin.cmd_leaderboard(ctx)
    assert "第 1-10 名" in ctx.reply.call_args.args[0]
    ctx.args = ["abc"]
    await plugin.cmd_leaderboard(ctx)
    assert "页码" in ctx.reply.call_args.args[0]
    ctx.args, ctx.group_id = [], None  # 私聊也能看全库榜。
    await plugin.cmd_leaderboard(ctx)
    assert "你第 12 名" in ctx.reply.call_args.args[0]


async def test_leaderboard_covers_every_group_in_database(deer_db):
    for user_id, group_id in ((1, 100), (2, 100), (3, 200)):
        await game.profile(user_id, f"玩家{user_id}", group_id)
    async with game.database() as db:
        for user_id, length in ((1, 1000), (2, 1200), (3, 5000)):
            await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == user_id).values(length=length))
    board = await game.leaderboard(user_id=1)
    assert board["total"] == 3  # 全库榜：不同群的玩家一起排名。
    assert [row["user_id"] for row in board["rows"]] == [3, 2, 1]
    assert board["me"]["rank"] == 3


async def test_duel_without_target_picks_random_player_from_database(deer_db, monkeypatch):
    await game.profile(1, "甲", 100)  # 本群只有自己，只能退回全库。
    await game.profile(2, "乙", 200)
    await game.profile(3, "丙", 300)
    async with game.database() as db:
        await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == 2).values(
            cooldown_until=int(game.time.time()) + 600))
    monkeypatch.setattr(game.random, "randint", lambda a, b: b)
    result = await game.duel(100, 1, 0, "甲")
    assert result["random"] is True and result["scope"] == "global"
    assert result["defender"]["user_id"] == 3  # 2 在冷却，随机只会落在空闲的 3。
    with pytest.raises(ValueError, match="没有空闲对手"):
        await game.duel(100, 1, 0, "甲")
    with pytest.raises(ValueError, match="自己"):
        await game.duel(100, 1, 1, "甲")


async def test_duel_random_match_prefers_players_in_the_same_group(deer_db, monkeypatch):
    await game.profile(1, "甲", 100)
    await game.profile(2, "乙", 100)  # 同群，优先匹配。
    await game.profile(3, "丙", 200)
    monkeypatch.setattr(game.random, "randint", lambda a, b: b)
    result = await game.duel(100, 1, 0, "甲")
    assert result["random"] is True and result["scope"] == "group"
    assert result["defender"]["user_id"] == 2


async def test_duel_random_match_falls_back_when_group_has_no_other_player(deer_db, monkeypatch):
    await game.profile(1, "甲", 100)  # 本群只有自己。
    await game.profile(2, "乙", 200)
    await game.profile(3, "丙", 300)
    monkeypatch.setattr(game.random, "randint", lambda a, b: b)
    result = await game.duel(100, 1, 0, "甲")
    assert result["scope"] == "global"
    assert result["defender"]["user_id"] in (2, 3)


async def test_duel_random_match_waits_when_group_mates_are_cooling(deer_db):
    await game.profile(1, "甲", 100)
    await game.profile(2, "乙", 100)  # 同群但正在冷却，不去别的群拉人。
    await game.profile(3, "丙", 200)
    async with game.database() as db:
        await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == 2).values(
            cooldown_until=int(game.time.time()) + 600))
    with pytest.raises(ValueError, match="群里的对手都在冷却"):
        await game.duel(100, 1, 0, "甲")


async def test_duel_command_without_target_reports_random_match(deer_db, monkeypatch):
    monkeypatch.setattr(module, "avatar", AsyncMock(side_effect=lambda user_id, nickname: placeholder(nickname)))
    monkeypatch.setattr(game.random, "randint", lambda a, b: b)
    await game.profile(1, "甲", 100)
    await game.profile(2, "乙", 100)
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=1, sender_nickname="甲", group_id=100, args=[], reply_segments=AsyncMock(), reply=AsyncMock(),
                          message=SimpleNamespace(self_id=999, message=[]))
    await plugin.cmd_duel(ctx)
    summary = ctx.reply.call_args.args[0]
    assert summary == "拼刀：甲胜 +0.80 cm；乙负 -1.00 cm。"
