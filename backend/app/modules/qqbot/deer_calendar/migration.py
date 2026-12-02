"""创建本模块数据表，并无损导入旧版 SQLite；保留源文件供备份。"""

import asyncio
import math
import sqlite3
from datetime import date
from pathlib import Path

from sqlalchemy import inspect, text

from app.core.database import async_engine

from .crud import insert_missing
from .model import DeerGroupPlayer, DeerPlayer, DeerRecord
from .service import database

LEGACY_PATH = Path(__file__).resolve().parents[4] / "data" / "deer_calendar" / "records.sqlite3"
MODELS = (DeerPlayer, DeerRecord, DeerGroupPlayer)


def read_legacy(path):
    if not path.is_file():
        return {}
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {name: [dict(row) for row in db.execute(f"SELECT * FROM {name}")]
                for name in ("players", "records", "group_players") if name in tables}


async def import_legacy(path=LEGACY_PATH):
    data = await asyncio.to_thread(read_legacy, path)
    if not data:
        return
    async with database() as session:
        for row in sorted(data.get("players", []), key=lambda item: item["user_id"]):
            for field in ("recover_at", "cooldown_until"):
                row[field] = math.ceil(row.get(field, 0))
            await insert_missing(session, DeerPlayer, row, ["user_id"])
        for row in data.get("records", []):
            row["day"] = date.fromisoformat(row["day"])
            await insert_missing(session, DeerRecord, row, ["user_id", "day"])
        for row in data.get("group_players", []):
            await insert_missing(session, DeerGroupPlayer, row, ["group_id", "user_id"])


async def initialize():
    # 新模型也由项目的模型扫描和自动迁移识别；单独热加载时仅创建本模块缺失表。
    async with async_engine.begin() as connection:
        for model in MODELS:
            await connection.run_sync(lambda conn, table=model.__table__: table.create(conn, checkfirst=True))
        columns = await connection.run_sync(lambda conn: {col["name"] for col in inspect(conn).get_columns(DeerRecord.__tablename__)})
        if "backfill_month" not in columns:
            await connection.execute(text("ALTER TABLE qqbot_deer_record ADD COLUMN backfill_month VARCHAR(7) NOT NULL DEFAULT ''"))
        if "times" not in columns:
            await connection.execute(text("ALTER TABLE qqbot_deer_record ADD COLUMN times INT NOT NULL DEFAULT 1"))
        player_columns = await connection.run_sync(lambda conn: {col["name"] for col in inspect(conn).get_columns(DeerPlayer.__tablename__)})
        if "lift_until" not in player_columns:
            await connection.execute(text("ALTER TABLE qqbot_deer_player ADD COLUMN lift_until BIGINT NOT NULL DEFAULT 0"))
        for index in DeerRecord.__table__.indexes:
            await connection.run_sync(lambda conn, idx=index: idx.create(conn, checkfirst=True))
    await import_legacy()
