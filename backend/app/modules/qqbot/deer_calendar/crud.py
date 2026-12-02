"""鹿历数据访问与跨方言冲突处理。"""

from sqlalchemy import select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .model import DeerGroupPlayer, DeerPlayer


async def insert_missing(session, model, values, keys):
    table = model.__table__
    if session.get_bind().dialect.name == "mysql":
        stmt = mysql_insert(table).values(**values)
        # 只忽略唯一键冲突，不使用会吞掉其他数据错误的 INSERT IGNORE。
        stmt = stmt.on_duplicate_key_update(**{keys[0]: table.c[keys[0]]})
    else:
        stmt = sqlite_insert(table).values(**values).on_conflict_do_nothing(index_elements=keys)
    await session.execute(stmt)


async def lock_players(session, user_ids):
    result = {}
    # 所有写入按 QQ 号排序加行锁，反向同时拼刀不会互锁。
    for user_id in sorted(set(user_ids)):
        await insert_missing(session, DeerPlayer, {"user_id": user_id, "nickname": str(user_id)}, ["user_id"])
        row = (await session.execute(select(DeerPlayer.__table__).where(
            DeerPlayer.user_id == user_id).with_for_update())).mappings().one()
        result[user_id] = dict(row)
    return result


async def enroll(session, user_id, nickname, group_id):
    await session.execute(update(DeerPlayer).where(DeerPlayer.user_id == user_id).values(
        nickname=(nickname or str(user_id))[:40]))
    if group_id:
        await insert_missing(session, DeerGroupPlayer, {"group_id": group_id, "user_id": user_id},
                             ["group_id", "user_id"])
