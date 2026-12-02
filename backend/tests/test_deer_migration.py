import sqlite3
from datetime import date

from sqlalchemy import select

from app.modules.qqbot.deer_calendar import service
from app.modules.qqbot.deer_calendar.migration import import_legacy, initialize
from app.modules.qqbot.deer_calendar.model import DeerPlayer


async def test_legacy_import_preserves_data_and_never_overwrites_live_values(deer_db, tmp_path):
    path = tmp_path / "records.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE players (user_id INTEGER PRIMARY KEY, nickname TEXT, length INTEGER,
                injury INTEGER, recover_at REAL, cooldown_until REAL, wins INTEGER, losses INTEGER);
            INSERT INTO players VALUES (1, '旧玩家', 1234, 50, 4000000000.5, 4000000000.1, 3, 2);
            CREATE TABLE records (user_id INTEGER, day TEXT, status TEXT, PRIMARY KEY(user_id,day));
            INSERT INTO records VALUES (1, '2024-02-29', '戒撸');
            CREATE TABLE group_players (group_id INTEGER, user_id INTEGER, PRIMARY KEY(group_id,user_id));
            INSERT INTO group_players VALUES (100, 1);
        """)
    await import_legacy(path)
    result = await service.calendar_data(1, date(2024, 2, 29), 2024, 2, "鹿历")
    assert result["records"] == {29: "戒撸"} and result["length"] == 1184
    assert (await service.leaderboard())["rows"][0]["effective"] == 1184
    async with service.database() as session:
        player = await session.scalar(select(DeerPlayer).where(DeerPlayer.user_id == 1))
        assert player.recover_at == 4000000001 and player.cooldown_until == 4000000001
        assert player.wins == 3 and player.losses == 2
    await service.profile(1, "新昵称", 100)
    await import_legacy(path)
    assert (await service.leaderboard())["rows"][0]["nickname"] == "新昵称"
    assert path.exists()
    await initialize()  # 已有表可重复初始化。
