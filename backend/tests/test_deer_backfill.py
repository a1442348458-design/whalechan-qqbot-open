import asyncio
from datetime import date

import pytest

from app.modules.qqbot.deer_calendar import service


async def test_seven_day_window_monthly_limit_and_new_month_reset(deer_db, monkeypatch):
    for day in range(21, 28):
        result = await service.calendar_data(1, date(2026, 10, day), 2026, 10, "戒鹿")
    assert result["backfills_used"] == 7
    with pytest.raises(ValueError, match="月亮章"):
        await service.calendar_data(1, date(2026, 10, 26), 2026, 10, "鹿")
    with pytest.raises(ValueError, match="最近 7 天"):
        await service.calendar_data(1, date(2026, 10, 20), 2026, 10, "鹿")
    with pytest.raises(ValueError, match="未来"):
        await service.calendar_data(1, date(2026, 10, 29), 2026, 10, "鹿")
    monkeypatch.setattr(service, "local_today", lambda: date(2026, 10, 29))
    with pytest.raises(ValueError, match="补记机会已用完"):
        await service.calendar_data(1, date(2026, 10, 28), 2026, 10, "鹿")
    result = await service.calendar_data(1, date(2026, 10, 29), 2026, 10, "鹿")
    assert result["backfills_used"] == 7  # 当天打卡不消耗补记次数。
    monkeypatch.setattr(service, "local_today", lambda: date(2026, 11, 1))
    result = await service.calendar_data(1, date(2026, 10, 30), 2026, 10, "戒鹿")
    assert result["backfills_used"] == 1  # 跨月补记计入提交时所在月份。
    assert (await service.profile(1, "测试"))["backfills_used"] == 1


async def test_concurrent_backfills_cannot_exceed_monthly_quota(deer_db, monkeypatch):
    monkeypatch.setattr(service, "local_today", lambda: date(2026, 10, 26))
    for day in range(20, 26):
        await service.calendar_data(1, date(2026, 10, day), 2026, 10, "鹿")
    monkeypatch.setattr(service, "local_today", lambda: date(2026, 10, 28))
    results = await asyncio.gather(*[
        service.calendar_data(1, date(2026, 10, day), 2026, 10, "戒鹿") for day in (26, 27)
    ], return_exceptions=True)
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, ValueError) for result in results) == 1
    assert (await service.profile(1, "测试"))["backfills_used"] == 7


async def test_multi_day_backfill_writes_every_day_and_returns_one_result(deer_db):
    result = await service.checkin_days(
        1, [date(2026, 10, 25), date(2026, 10, 23), date(2026, 10, 24)], "戒鹿", "小鹿")
    assert result["days"] == 3
    assert result["backfills_used"] == 3
    assert [item["day"] for item in result["results"]] == [date(2026, 10, 23), date(2026, 10, 24), date(2026, 10, 25)]
    assert set(result["records"]) == {23, 24, 25}
    assert result["target"] == date(2026, 10, 25)
    assert result["total"] == sum(item["delta"] for item in result["results"])
    assert not result["failed"]


async def test_multi_day_backfill_skips_conflicting_days_and_keeps_the_rest(deer_db):
    await service.calendar_data(1, date(2026, 10, 28), 2026, 10, "鹿")
    result = await service.checkin_days(
        1, [date(2026, 10, 26), date(2026, 10, 27), date(2026, 10, 28)], "戒鹿")
    assert [item["day"] for item in result["results"]] == [date(2026, 10, 26), date(2026, 10, 27)]
    assert [item["day"] for item in result["failed"]] == [date(2026, 10, 28)]
    assert "小鹿章" in result["failed"][0]["reason"]
    assert result["backfills_used"] == 2  # 冲突那天不占补记额度。


async def test_multi_day_backfill_rejects_the_whole_batch_outside_window(deer_db):
    with pytest.raises(ValueError, match="最近 7 天"):
        await service.checkin_days(1, [date(2026, 10, 20), date(2026, 10, 27)], "鹿")
    assert (await service.calendar_data(1, date(2026, 10, 27), 2026, 10, "鹿历"))["records"] == {}


async def test_monthly_backfill_quota_blocks_a_later_window(deer_db, monkeypatch):
    monkeypatch.setattr(service, "local_today", lambda: date(2026, 10, 10))
    result = await service.checkin_days(1, [date(2026, 10, day) for day in range(3, 10)], "戒鹿")
    assert result["backfills_used"] == 7
    monkeypatch.setattr(service, "local_today", lambda: date(2026, 10, 20))
    with pytest.raises(ValueError, match="补记机会已用完"):
        await service.checkin_days(1, [date(2026, 10, 13), date(2026, 10, 14)], "戒鹿")


async def test_multi_day_backfill_keeps_month_quota_shared(deer_db, monkeypatch):
    await service.checkin_days(1, [date(2026, 10, day) for day in (21, 22, 23, 24, 25, 26)], "鹿")
    result = await service.checkin_days(1, [date(2026, 10, 26), date(2026, 10, 27)], "戒鹿")
    assert [item["day"] for item in result["results"]] == [date(2026, 10, 27)]
    assert [item["day"] for item in result["failed"]] == [date(2026, 10, 26)]
    assert result["backfills_used"] == 7
