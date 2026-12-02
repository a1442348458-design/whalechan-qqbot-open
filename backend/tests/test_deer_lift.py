import asyncio

import pytest

from app.modules.qqbot.deer_calendar import service


@pytest.mark.parametrize("seconds", [300, 1800])
async def test_lift_random_gain_cooldown_expiration_and_profile(deer_db, monkeypatch, seconds):
    now = [1000]
    monkeypatch.setattr(service.time, "time", lambda: now[0])
    rolls = iter([100, seconds])
    monkeypatch.setattr(service.random, "randint", lambda a, b: next(rolls))
    result = await service.lift(1, "举铁选手", 100)
    assert result["gain"] == 100 and result["length"] == 1100 and result["seconds"] == seconds
    with pytest.raises(ValueError, match="举铁还在冷却"):
        await service.lift(1, "举铁选手", 200)
    assert (await service.profile(1, "举铁选手"))["lift_remaining"] == seconds
    now[0] += seconds
    rolls = iter([10, 300])
    result = await service.lift(1, "举铁选手", 100)
    assert result["length"] == 1110


async def test_concurrent_lifts_settle_once_and_keep_duel_cooldown_independent(deer_db, monkeypatch):
    now = [1000]
    monkeypatch.setattr(service.time, "time", lambda: now[0])
    monkeypatch.setattr(service.random, "randint", lambda a, b: b)
    await service.profile(1, "甲", 100)
    await service.profile(2, "乙", 100)
    await service.duel(100, 1, 2, "甲")
    results = await asyncio.gather(service.lift(2, "乙", 100), service.lift(2, "乙", 200), return_exceptions=True)
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, ValueError) for result in results) == 1
    player = await service.profile(2, "乙")
    assert player["effective"] == 1000 and player["remaining"] == 300
    assert player["cooldown_remaining"] == 1800 and player["lift_remaining"] == 1800
    now[0] = 1300
    player = await service.profile(2, "乙")
    assert player["effective"] == 1100 and player["cooldown_remaining"] == 1500
