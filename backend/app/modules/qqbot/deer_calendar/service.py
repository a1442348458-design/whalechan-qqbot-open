"""鹿历长度小游戏，使用整数保存百分之一 cm，随机和结算全部在代码中。"""

import random
import time
from calendar import monthrange
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, select, text, update

from app.core.database import async_db_session

from .crud import enroll, lock_players
from .model import DeerGroupPlayer, DeerPlayer, DeerRecord

INITIAL = 1000
COOLDOWN = 30 * 60
PAGE_SIZE = 10
# 一天之内最多记录 3 次鹿，第 4 次直接拒绝。
MAX_DEER_PER_DAY = 3
# 补记窗口与月度配额：最多补到 7 天前，每个自然月最多成功补记 7 天。
BACKFILL_DAYS = 7
BACKFILL_QUOTA = 7
# 命令用「鹿 / 戒鹿」，库里沿用旧状态值，避免存量数据迁移。
STATUS_BY_ACTION = {"鹿": "撸", "戒鹿": "戒撸"}


@asynccontextmanager
async def database():
    async with async_db_session() as session, session.begin():
        if session.get_bind().dialect.name == "sqlite":
            await session.execute(text("BEGIN IMMEDIATE"))
        yield session


def current(player, now):
    return player["length"] - (player["injury"] if player["recover_at"] > now else 0)


def local_today():
    return datetime.now(timezone(timedelta(hours=8))).date()


async def backfills_used(db, user_id):
    return await db.scalar(select(func.count()).select_from(DeerRecord).where(
        DeerRecord.user_id == user_id, DeerRecord.backfill_month == local_today().strftime("%Y-%m")))


class RepeatGuard(ValueError):
    """当天已经盖过戒鹿月亮章，属于重复戒鹿而非普通校验失败。"""


async def found_record(db, user_id, target):
    return (await db.execute(select(DeerRecord).where(
        DeerRecord.user_id == user_id, DeerRecord.day == target))).scalars().first()


def validate_window(target):
    days = (local_today() - target).days
    if days < 0:
        raise ValueError("不能记录未来的日期。")
    if days > BACKFILL_DAYS:
        raise ValueError(f"只能补记最近 {BACKFILL_DAYS} 天，较早的日期不能补记。")
    return days


async def write_checkin(db, user_id, target, action, nickname, group_id, player, used):
    """写入单日打卡，返回 (结算结果, 本月已用补记天数)。

    ``used`` 由调用方传入并在成功补记时加一，批量补记时多天共用一个配额计数。
    """
    days = validate_window(target)
    status = STATUS_BY_ACTION[action]
    record = await found_record(db, user_id, target)
    backfill_month = local_today().strftime("%Y-%m") if days else ""
    when = "那天" if days else "今天"
    if action == "戒鹿":
        if record is not None:
            if record.status == "戒撸":
                raise RepeatGuard(f"{when}已经盖过戒鹿月亮章。")
            raise ValueError(f"{when}已经盖了小鹿章，不能再补月亮章。" if days else "今天已经盖了小鹿章，月亮章留给明天。")
        if days and used >= BACKFILL_QUOTA:
            raise ValueError(f"本月 {BACKFILL_QUOTA} 天补记机会已用完，今天仍可正常打卡。")
        await enroll(db, user_id, nickname, group_id)
        db.add(DeerRecord(user_id=user_id, day=target, status=status, times=1, backfill_month=backfill_month))
        amount = random.randint(10, 50)
        await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == user_id).values(length=DeerPlayer.length + amount))
        await db.flush()
        return ({"day": target, "note": f"戒鹿：+{amount / 100:.2f} cm", "delta": amount, "times": 1},
                used + (1 if days else 0))
    # 鹿可以在一天内重复记：第 2 次起只累加次数，不再新建行，也不占补记额度；每天最多 3 次。
    if record is not None and record.status == "戒撸":
        raise ValueError(f"{when}已经盖了月亮章，改不了了。" if days else "今天已经盖了月亮章，改不了了；明天再来。")
    if record is None:
        if days and used >= BACKFILL_QUOTA:
            raise ValueError(f"本月 {BACKFILL_QUOTA} 天补记机会已用完，今天仍可正常打卡。")
        record = DeerRecord(user_id=user_id, day=target, status=status, times=1, backfill_month=backfill_month)
        db.add(record)
        times = 1
        used += 1 if days else 0
    else:
        if (record.times or 1) >= MAX_DEER_PER_DAY:
            raise ValueError(f"这一天已经鹿了 {MAX_DEER_PER_DAY} 次，到上限了。")
        record.times += 1
        times = record.times
    await enroll(db, user_id, nickname, group_id)
    amount = random.randint(10, 50)
    await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == user_id).values(length=DeerPlayer.length - amount))
    await db.flush()
    label = f"鹿（第 {times} 次）" if times > 1 else "鹿"
    return {"day": target, "note": f"{label}：-{amount / 100:.2f} cm", "delta": -amount, "times": times}, used


async def month_result(db, user_id, target, year, month, note=""):
    start = target.replace(year=year, month=month, day=1)
    end = start.replace(day=monthrange(year, month)[1])
    rows = (await db.execute(select(DeerRecord.day, DeerRecord.status, DeerRecord.times).where(
        DeerRecord.user_id == user_id, DeerRecord.day.between(start, end)))).mappings().all()
    player = (await db.execute(select(DeerPlayer.__table__).where(DeerPlayer.user_id == user_id))).mappings().first()
    return {"records": {row["day"].day: row["status"] for row in rows},
            "times": {row["day"].day: row["times"] or 1 for row in rows},
            "length": current(player, int(time.time())) if player else None, "note": note,
            "backfills_used": await backfills_used(db, user_id), "target": target}


async def calendar_data(user_id, target, year, month, action, nickname="", group_id=0):
    async with database() as db:
        note = ""
        if action in STATUS_BY_ACTION:
            player = (await lock_players(db, [user_id]))[user_id]
            used = await backfills_used(db, user_id)
            item, _ = await write_checkin(db, user_id, target, action, nickname, group_id, player, used)
            note = item["note"]
        elif action != "鹿历":
            raise ValueError("请选择：鹿、戒鹿或鹿历。")
        return await month_result(db, user_id, target, year, month, note)


async def checkin_days(user_id, targets, action, nickname="", group_id=0):
    """一次写入多天打卡，只返回一份最终结果，供命令层合并成一条消息发出。

    日期窗口在写库前统一校验，超出窗口的请求整批拒绝；单日冲突（当天已有记录、
    鹿的次数上限、补记额度用完）只跳过那一天，已成功的记录保留并逐天汇总。
    """
    days = sorted(set(targets))
    if not days:
        raise ValueError("请指定要记录的日期。")
    if action not in STATUS_BY_ACTION:
        raise ValueError("请选择：鹿或戒鹿。")
    for target in days:
        validate_window(target)
    async with database() as db:
        player = (await lock_players(db, [user_id]))[user_id]
        await enroll(db, user_id, nickname, group_id)
        used = await backfills_used(db, user_id)
        done, failed = [], []
        for target in days:
            try:
                item, used = await write_checkin(db, user_id, target, action, nickname, group_id, player, used)
            except RepeatGuard as exc:
                failed.append({"day": target, "reason": str(exc), "repeat": True})
            except ValueError as exc:
                failed.append({"day": target, "reason": str(exc), "repeat": False})
            else:
                done.append(item)
        if not done:
            # 一天都没成功：单日重复戒鹿仍走吐槽，其余把原因合并成一条提示。
            if len(days) == 1 and failed[0]["repeat"]:
                raise RepeatGuard(failed[0]["reason"])
            raise ValueError("；".join(dict.fromkeys(item["reason"] for item in failed)))
        await db.flush()
        display = days[-1]
        result = await month_result(db, user_id, display, display.year, display.month)
        result.update({"results": done, "failed": failed, "target": display,
                       "year": display.year, "month": display.month,
                       "total": sum(item["delta"] for item in done), "days": len(done)})
        return result


async def profile(user_id, nickname, group_id=0):
    now = int(time.time())
    async with database() as db:
        player = (await lock_players(db, [user_id]))[user_id]
        await enroll(db, user_id, nickname, group_id)
        player["nickname"] = (nickname or str(user_id))[:40]
        used = await backfills_used(db, user_id)
        month = local_today().replace(day=1)
        counts = dict((await db.execute(select(DeerRecord.status, func.count()).where(
            DeerRecord.user_id == user_id, DeerRecord.day >= month, DeerRecord.day <= local_today()).group_by(DeerRecord.status))).all())
    return {**player, "effective": current(player, now), "remaining": max(0, player["recover_at"] - now),
            "cooldown_remaining": max(0, player["cooldown_until"] - now),
            "lift_remaining": max(0, player["lift_until"] - now),
            "backfills_used": used, "backfill_quota": BACKFILL_QUOTA, "backfill_days": BACKFILL_DAYS,
            "deer_days": counts.get("撸", 0), "guard_days": counts.get("戒撸", 0)}


async def random_opponent(db, user_id, now, group_id=0):
    """优先在本群随机挑一个空闲玩家；本群没有其他玩家时才退回全库。

    返回 ``(QQ号, 范围)``，范围为 ``group``（群内）、``group_busy``（群内有玩家但都在冷却）
    或 ``global``（全库）；找不到对手时 QQ 号为 0。
    """
    idle = (DeerPlayer.user_id != user_id,
            DeerPlayer.recover_at <= now,
            DeerPlayer.cooldown_until <= now)
    if group_id:
        member = await db.scalar(select(DeerPlayer.user_id).join(
            DeerGroupPlayer, DeerGroupPlayer.user_id == DeerPlayer.user_id).where(
            DeerGroupPlayer.group_id == group_id, *idle).order_by(func.random()).limit(1))
        if member:
            return member, "group"
        others = await db.scalar(select(func.count()).select_from(DeerGroupPlayer).where(
            DeerGroupPlayer.group_id == group_id, DeerGroupPlayer.user_id != user_id))
        if others:
            # 群里有别的玩家，只是都在冷却/恢复：等他们，不去别的群拉人。
            return 0, "group_busy"
    return await db.scalar(select(DeerPlayer.user_id).where(*idle).order_by(func.random()).limit(1)), "global"


async def duel(group_id, attacker_id, defender_id=0, nickname=""):
    if not group_id:
        raise ValueError("拼刀只能在群聊中进行。")
    if defender_id and attacker_id == defender_id:
        raise ValueError("不能和自己拼刀。")
    random_match = not defender_id
    scope = ""
    now = int(time.time())
    async with database() as db:
        if random_match:
            defender_id, scope = await random_opponent(db, attacker_id, now, group_id)
            if not defender_id:
                if scope == "group_busy":
                    raise ValueError("群里的对手都在冷却或恢复中，稍后再试，或 @群友 指定。")
                raise ValueError("群里和全库都没有空闲对手，稍后再试，或 @群友 指定。")
        else:
            member = await db.scalar(select(DeerGroupPlayer.id).where(
                DeerGroupPlayer.group_id == group_id, DeerGroupPlayer.user_id == defender_id))
            if member is None:
                raise ValueError("对方尚未参与本群小游戏，请对方先发送「鹿鹿档案」或打卡。")
        players = await lock_players(db, [attacker_id, defender_id])
        attacker, opponent = players[attacker_id], players[defender_id]
        await enroll(db, attacker_id, nickname, group_id)
        attacker["nickname"] = (nickname or str(attacker_id))[:40]
        for player in (attacker, opponent):
            until = max(player["recover_at"], player["cooldown_until"])
            if until > now:
                raise ValueError(f"{player['nickname']}正在冷却或恢复，请约 {max(1, int(until - now))} 秒后再试。")
        winner, loser = (attacker, opponent) if random.randint(0, 1) else (opponent, attacker)
        gain = random.randint(10, 80)
        loss = random.randint(20, 100)
        seconds = random.randint(60, 300)
        await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == winner["user_id"]).values(
            length=DeerPlayer.length + gain, wins=DeerPlayer.wins + 1, cooldown_until=now + COOLDOWN))
        await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == loser["user_id"]).values(
            injury=loss, recover_at=now + seconds, losses=DeerPlayer.losses + 1, cooldown_until=now + COOLDOWN))
    return {"attacker": attacker, "defender": opponent, "winner_id": winner["user_id"], "random": random_match,
            "scope": scope, "gain": gain, "loss": loss, "seconds": seconds}


async def lift(user_id, nickname, group_id=0):
    now = int(time.time())
    async with database() as db:
        player = (await lock_players(db, [user_id]))[user_id]
        if player["lift_until"] > now:
            raise ValueError(f"举铁还在冷却，约 {player['lift_until'] - now} 秒后再来。")
        await enroll(db, user_id, nickname, group_id)
        gain, seconds = random.randint(10, 100), random.randint(300, 1800)
        await db.execute(update(DeerPlayer).where(DeerPlayer.user_id == user_id).values(
            length=DeerPlayer.length + gain, lift_until=now + seconds))
        return {"user_id": user_id, "nickname": (nickname or str(user_id))[:40], "gain": gain,
                "length": current(player, now) + gain, "seconds": seconds}


async def leaderboard(user_id=0, page=0):
    """全库排行榜：所有玩家一起排，默认返回自己所在的那一页，page 从 1 开始，每页 10 人。"""
    async with database() as db:
        effective = (DeerPlayer.length - case((DeerPlayer.recover_at > int(time.time()),
                                               DeerPlayer.injury), else_=0)).label("effective")
        rows = (await db.execute(select(DeerPlayer.user_id, DeerPlayer.nickname, DeerPlayer.wins, effective).order_by(
            effective.desc(), DeerPlayer.wins.desc(), DeerPlayer.user_id))).mappings().all()
    entries = [{**dict(row), "rank": index} for index, row in enumerate(rows, 1)]
    total, me = len(entries), next((entry for entry in entries if entry["user_id"] == user_id), None)
    pages = max(1, -(-total // PAGE_SIZE))
    page = int(page or (-(-me["rank"] // PAGE_SIZE) if me else 1))
    page = min(max(page, 1), pages)
    start = (page - 1) * PAGE_SIZE
    return {"rows": entries[start:start + PAGE_SIZE], "total": total, "page": page, "pages": pages,
            "start": start + 1, "end": min(start + PAGE_SIZE, total), "me": me, "page_size": PAGE_SIZE}
