"""离线价格/订阅回归，不连接 Steam、不发送真实 QQ 消息。"""

import asyncio
import base64
import json
import time
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from PIL import Image

from app.core.exceptions import CustomException
from app.modules.qqbot.core.base import PluginContext, PluginMeta
from app.modules.qqbot.core.loader import PluginManager
from app.modules.qqbot.steam.digest_image import ART_SIZE, digest_segments, game_cover
from app.modules.qqbot.steam.schema import SteamConfig, SteamSchedule, SteamWatchCreate
from app.modules.qqbot.steam.service import SteamService, cents, price_signal, quiet_hours
from qq_plugins.steam.plugin import SteamPlugin


def assert_digest(call):
    [segment] = call.args[0]
    assert_png(segment)


def assert_png(segment):
    assert segment["type"] == "image"
    prefix, encoded = segment["data"]["file"].split("://", 1)
    assert prefix == "base64"
    with Image.open(BytesIO(base64.b64decode(encoded))) as image:
        assert image.format == "PNG"
        assert image.width == 754
        image.verify()


def low_deal(appid, title, end, gameplay=""):
    return {
        "appid": appid, "title": title, "end": end, "gameplay": gameplay,
        "signal": "新史低", "price": "¥29.70", "original_price": "¥99.00", "discount": 70,
    }


def steam_app_offer(appid, *, kind="game", license_name="Limited Free Promotional Package", price=0, free=True):
    return {"success": True, "data": {
        "type": kind, "steam_appid": appid, "name": f"Game {appid}",
        # Steam can expose a paid commercial package in price_overview while the free claim package is active.
        "price_overview": {"currency": "CNY", "final": 3800},
        "short_description": "Explore a dungeon, collect resources and defeat monsters.",
        "package_groups": [{"subs": [{
            "packageid": 123, "option_text": license_name, "price_in_cents_with_discount": price, "is_free_license": free,
        }]}],
    }}



def quote(price=10000, low=8000):
    return {
        "appid": 10,
        "name": "Test",
        "price": price,
        "regular_price": 20000,
        "discount": 50,
        "currency": "CNY",
        "history_low": low,
        "history_note": "ITAD",
        "is_free": False,
        "url": "https://store.steampowered.com/app/10/",
        "checked_at": "2026-10-23",
    }


async def setup_service(tmp_path, monkeypatch):
    service = SteamService(tmp_path / "state.json")
    await service.save_config(SteamConfig(quiet_start=0, quiet_end=0))
    service.quote = AsyncMock(return_value=quote())
    service._giveaway_store_data = AsyncMock(return_value={})
    service.giveaways = AsyncMock(return_value=[{"id": "old", "title": "Old", "url": "https://www.gamerpower.com/old", "end_date": "N/A", "instructions": "Claim"}])
    monkeypatch.setattr(SteamService, "_instance", service)
    return service


@pytest.mark.asyncio
async def test_target_baseline_reentry_restart_failure_and_logs(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    send = AsyncMock()
    data = SteamWatchCreate(appid=10, owner_id=12345, target_price=80, notify_new_low=False)
    row = await service.create_watch(data)
    await service.scan(send, lambda _: True, send_segments=send)
    assert not send.called
    service.quote.return_value = quote(7500)
    send.side_effect = RuntimeError("private transport details")
    assert (await service.scan(send, lambda _: True, send_segments=send))["failed"] == 1
    assert (await service.watches())[0]["snapshot"]["price"] == 10000
    send.side_effect = None
    assert (await service.scan(send, lambda _: True, send_segments=send))["sent"] == 1
    assert (await service.scan(send, lambda _: True, send_segments=send))["sent"] == 0
    restored = SteamService(service.path)
    restored.quote = service.quote
    assert (await restored.scan(send, lambda _: True, send_segments=send))["sent"] == 0
    restored.quote.return_value = quote(10000)
    await restored.scan(send, lambda _: True, send_segments=send)
    restored.quote.return_value = quote(7500)
    assert (await restored.scan(send, lambda _: True, send_segments=send))["sent"] == 1
    logs = await service.page("", "", 1, 20, logs=True)
    assert logs["total"] == 3  # failure, first success, reentry success
    assert "private transport details" not in json.dumps(logs)
    with pytest.raises(CustomException):
        await restored.change_watch(row["id"], owner_id=99999)
    await restored.change_watch(row["id"], owner_id=12345)
    assert await restored.watches() == []


@pytest.mark.asyncio
async def test_low_price_modes_dedup_and_unknown_history(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    send = AsyncMock()
    await service.create_watch(SteamWatchCreate(appid=10, owner_id=12345, group_id=10000, notify_new_low=True, notify_equal_low=True))
    await service.create_watch(SteamWatchCreate(appid=10, owner_id=23456, group_id=10000, notify_new_low=True, notify_equal_low=True))
    service.quote.return_value = quote(7000, 7000)
    assert (await service.scan(send, lambda _: True, send_segments=send))["sent"] == 1
    assert "新史低" in send.call_args.args[0]
    assert (await service.scan(send, lambda _: True, send_segments=send))["sent"] == 0  # new → equal must not notify twice
    service.quote.return_value = quote(7000, None)
    await service.scan(send, lambda _: True, send_segments=send)
    service.quote.return_value = quote(7000, 7000)
    assert (await service.scan(send, lambda _: True, send_segments=send))["sent"] == 0  # history outage must not rearm
    assert all(r["snapshot"]["history_low"] == 7000 for r in await service.watches())
    row = {"notify_new_low": True, "notify_equal_low": True, "target_price": None, "snapshot": quote()}
    assert not price_signal(row, quote(6000, None))
    assert price_signal(row, quote(8000)) == "平史低"
    assert not price_signal(row, {**quote(6000), "currency": "USD"})


@pytest.mark.asyncio
async def test_missing_current_price_preserves_baseline(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    await service.create_watch(SteamWatchCreate(appid=10, owner_id=12345))
    service.quote.return_value = quote(None, None)
    send = AsyncMock()
    await service.scan(send, lambda _: True, send_segments=send)
    assert (await service.watches())[0]["snapshot"]["price"] == 10000
    send.assert_not_called()


@pytest.mark.asyncio
async def test_first_available_quote_is_only_a_baseline_and_quiet_pause(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    service.quote.return_value = quote(None)
    await service.create_watch(SteamWatchCreate(appid=10, owner_id=12345, target_price=80))
    service.quote.return_value = quote(7000)
    send = AsyncMock()
    assert (await service.scan(send, lambda _: True, send_segments=send))["sent"] == 0
    service.quote.return_value = quote(6000)
    await service.save_config(SteamConfig(enabled=False, quiet_start=0, quiet_end=0))
    assert "skipped" in await service.scan(send, lambda _: True, send_segments=send)
    assert (await service.watches())[0]["snapshot"]["price"] == 7000
    await service.save_config(SteamConfig(quiet_start=0, quiet_end=0))
    assert (await service.scan(send, lambda _: True, send_segments=send))["sent"] == 1


@pytest.mark.asyncio
async def test_giveaway_baseline_retry_filters_and_pause(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    row = await service.create_watch(SteamWatchCreate(kind="giveaway", owner_id=12345))
    service.giveaways.return_value += [{"id": "new", "title": "New", "url": "https://www.gamerpower.com/new", "end_date": "N/A", "instructions": "Claim a key"}]
    text = AsyncMock()
    send = AsyncMock(side_effect=RuntimeError("offline"))
    await service.scan(text, lambda _: True, send_segments=send)
    assert (await service.watches())[0]["seen"] == ["old"]
    send.side_effect = None
    assert (await service.scan(text, lambda _: False, send_segments=send))["sent"] == 0
    await service.change_watch(row["id"], enabled=False)
    assert (await service.scan(text, lambda _: True, send_segments=send))["sent"] == 0
    await service.change_watch(row["id"], enabled=True)
    assert (await service.scan(text, lambda _: True, send_segments=send))["sent"] == 1
    assert (await service.scan(text, lambda _: True, send_segments=send))["sent"] == 0
    assert_digest(send.await_args)
    assert send.await_args.kwargs == {"group_id": None, "user_id": 12345}


@pytest.mark.asyncio
async def test_giveaway_localizes_once_for_concurrent_queries_and_after_restart(tmp_path, monkeypatch):
    from app.modules.qqbot.core.service import QqBotService

    service = SteamService(tmp_path / "state.json")
    row = {
        "id": "1",
        "title": "Example",
        "url": "https://www.gamerpower.com/example",
        "end_date": "未公布",
        "description": "Fight monsters in a dungeon.",
        "instructions": "Log in and spend 10 points to claim a key.",
    }
    service._giveaway_store_data = AsyncMock(return_value={"name": "地城探险", "about_the_game": "<p>深入地城探索，收集装备并挑战怪物。</p>"})
    complete_text = AsyncMock(return_value=json.dumps({"instructions": "登录账户，花费十点积分领取兑换码。"}))
    monkeypatch.setattr(QqBotService, "instance", lambda: SimpleNamespace(ai=SimpleNamespace(complete_text=complete_text)))
    first, second = await asyncio.gather(service.localized_giveaways([row]), service.localized_giveaways([row]))
    assert first == second
    assert first[0]["title"] == "地城探险"
    assert first[0]["description"] == "深入地城探索，收集装备并挑战怪物。"
    assert first[0]["instructions"] == "登录账户，花费十点积分领取兑换码。"
    assert await SteamService(service.path).localized_giveaways([row]) == first
    complete_text.assert_awaited_once()

    service._giveaway_store_data.return_value = {"name": "另一款游戏", "about_the_game": "收集资源并建立你的村庄。"}
    native = {**row, "id": "2", "instructions": "登录商店账户，点击添加到库。"}
    assert (await service.localized_giveaways([native]))[0]["title"] == "另一款游戏"
    complete_text.assert_awaited_once()


@pytest.mark.asyncio
async def test_group_lows_retries_failed_group_and_persists_opt_out(tmp_path, monkeypatch):
    from app.modules.qqbot.core.service import QqBotService

    service = SteamService(tmp_path / "state.json")
    await service.save_config(SteamConfig(quiet_start=0, quiet_end=0))
    end = int(time.time() + 3600)
    deals = {
        "1": low_deal(1, "R.E.P.O.", end, "Online co-op horror, physics-based extraction, monsters and proximity voice chat. https://example.com/a"),
        "2": low_deal(2, "乙游戏", end, "管理资源并扩展基地。"),
    }
    summary = "多人合作恐怖游戏。你和队友用物理抓取工具搬运贵重物品，通过近距离语音协调行动，避开怪物并带着货物撤离。"
    complete_text = AsyncMock(return_value=json.dumps({
        "1": summary,
        "2": "策略经营游戏，玩家需要统筹手头资源，安排建设顺序并逐步扩大基地，在有限物资下维持基地日常运转。",
    }))
    monkeypatch.setattr(QqBotService, "instance", lambda: SimpleNamespace(ai=SimpleNamespace(complete_text=complete_text)))
    service.heybox_lows = AsyncMock(return_value=deals)
    monkeypatch.setattr("app.modules.qqbot.steam.service.game_cover", AsyncMock(return_value=None))
    render = Mock(wraps=digest_segments)
    monkeypatch.setattr("app.modules.qqbot.steam.service.digest_segments", render)
    groups = AsyncMock(return_value=[{"group_id": "10"}, {"group_id": 20}, {"group_id": 30}])
    await service.set_group_lows(30, False)
    text = AsyncMock()
    send = AsyncMock(side_effect=[None, RuntimeError("send failed")])
    result = await service.scan(text, lambda _: True, send_segments=send, get_groups=groups)
    assert (result["sent"], result["failed"]) == (1, 1)
    assert [call.kwargs["group_id"] for call in send.await_args_list] == [10, 20]
    assert_digest(send.await_args)
    assert render.call_args.args[0][0]["description"] == summary

    restored = SteamService(service.path)
    restored.heybox_lows = service.heybox_lows
    send = AsyncMock()
    assert (await restored.scan(text, lambda _: True, send_segments=send, get_groups=groups))["sent"] == 1
    assert send.await_args.kwargs["group_id"] == 20
    assert (await restored.scan(text, lambda _: True, send_segments=send, get_groups=groups))["sent"] == 0
    complete_text.assert_awaited_once()
    assert "https://" not in complete_text.await_args.args[0]


@pytest.mark.asyncio
async def test_low_gameplay_rejects_english_and_copied_source(tmp_path, monkeypatch):
    from app.modules.qqbot.core.service import QqBotService

    service = SteamService(tmp_path / "state.json")
    official = "这是一款多人合作恐怖游戏，玩家需要使用物理抓取工具收集贵重物品，在队友帮助下躲开怪物并安全离开。"
    complete_text = AsyncMock(return_value=json.dumps({"1": "This is an online co-op horror game.", "2": official}))
    monkeypatch.setattr(QqBotService, "instance", lambda: SimpleNamespace(ai=SimpleNamespace(complete_text=complete_text)))
    deals = {
        "1": {"appid": 1, "title": "R.E.P.O.", "gameplay": "Online co-op horror, physics-based extraction and monsters."},
        "2": {"appid": 2, "title": "乙游戏", "gameplay": official},
    }
    expected = {"1": "暂未生成中文玩法介绍。", "2": "暂未生成中文玩法介绍。"}
    assert await service._low_gameplay_summaries(deals) == expected
    assert await service._low_gameplay_summaries(deals) == expected
    complete_text.assert_awaited_once()


@pytest.mark.asyncio
async def test_manual_push_is_scoped_and_shares_delivery_history(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    for group_id in (10, 20, None):
        await service.create_watch(SteamWatchCreate(kind="giveaway", owner_id=12345, group_id=group_id))
    await service.create_watch(SteamWatchCreate(appid=10, owner_id=54321))
    service.quote.reset_mock()
    service.giveaways.return_value += [
        {"id": "new", "title": "新活动", "url": "https://www.gamerpower.com/new", "end_date": "未公布", "instructions": "领取兑换码"}
    ]
    service.heybox_lows = AsyncMock(return_value={
        "1": low_deal(1, "甲游戏", int(time.time() + 3600)),
    })
    service._low_gameplay_summaries = AsyncMock(return_value={"1": "探索地牢与收集装备。"})
    monkeypatch.setattr("app.modules.qqbot.steam.service.game_cover", AsyncMock(return_value=None))
    render = Mock(wraps=digest_segments)
    monkeypatch.setattr("app.modules.qqbot.steam.service.digest_segments", render)
    groups = AsyncMock(return_value=[{"group_id": 10}, {"group_id": 20}])
    text = AsyncMock()
    send = AsyncMock()
    monkeypatch.setattr("app.modules.qqbot.steam.service.quiet_hours", lambda *_: True)

    assert "免打扰" in (await service.scan(text, lambda _: True, send_segments=send, get_groups=groups))["skipped"]
    assert "请选择" in (await service.scan(text, lambda _: True, send_segments=send, get_groups=groups, push_kinds={"giveaway"}))["skipped"]
    await service.scan(text, lambda _: True, send_segments=send, get_groups=groups, push_kinds={"giveaway"}, group_ids={10, 99})
    assert send.await_args.kwargs == {"group_id": 10, "user_id": None}
    assert_digest(send.await_args)
    assert render.call_args.args[0][0]["title"] == "Old"  # 手动包含已经建立基线的活动
    assert render.call_args.kwargs["free"] is True
    service.heybox_lows.assert_not_awaited()
    service.giveaways.reset_mock()

    await service.scan(text, lambda _: True, send_segments=send, get_groups=groups, push_kinds={"group_lows"}, group_ids={10})
    assert send.await_args.kwargs == {"group_id": 10, "user_id": None}
    assert send.await_count == 2
    service.giveaways.assert_not_awaited()
    service.quote.assert_not_awaited()
    send.reset_mock()
    result = await service.scan(text, lambda _: True, send_segments=send, get_groups=groups, push_kinds={"giveaway", "group_lows"}, group_ids={10})
    assert result["sent"] == 2
    assert [call.kwargs for call in send.await_args_list] == [{"group_id": 10, "user_id": None}] * 2
    assert_digest(send.await_args_list[0])
    assert_digest(send.await_args_list[1])
    assert [gift["id"] for gift in render.call_args_list[-2].args[0]] == ["old", "new"]
    assert render.call_args.args[0][0]["title"] == "甲游戏"
    monkeypatch.setattr("app.modules.qqbot.steam.service.quiet_hours", lambda *_: False)
    send.reset_mock()
    assert (await service.scan(text, lambda _: True, send_segments=send, get_groups=groups))["sent"] == 3
    assert [call.kwargs["group_id"] for call in send.await_args_list] == [20, None, 20]


@pytest.mark.asyncio
async def test_manual_steam_giveaway_to_unsubscribed_group_skips_empty_results(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    groups = AsyncMock(return_value=[{"group_id": 10}, {"group_id": 20}])
    text = AsyncMock()
    send = AsyncMock()
    kwargs = {"send_segments": send, "get_groups": groups, "push_kinds": {"giveaway"}, "group_ids": {10}}
    render = Mock(wraps=digest_segments)
    monkeypatch.setattr("app.modules.qqbot.steam.service.digest_segments", render)

    assert (await service.scan(text, lambda _: False, **kwargs))["sent"] == 0
    send.assert_not_awaited()
    assert (await service.scan(text, lambda _: True, **kwargs))["sent"] == 1
    assert_digest(send.await_args)
    assert send.await_args.kwargs == {"group_id": 10, "user_id": None}
    assert render.call_args.args[0][0]["id"] == "old"
    assert await service.watches() == []

    service.giveaways.return_value = []
    text.reset_mock()
    send.reset_mock()
    render.reset_mock()
    assert (await service.scan(text, lambda _: True, **kwargs))["sent"] == 0
    text.assert_not_awaited()
    send.assert_not_awaited()
    render.assert_not_called()
    service.giveaways.side_effect = CustomException(msg="上游不可用")
    result = await service.scan(text, lambda _: True, **kwargs)
    assert (result["sent"], result["failed"]) == (0, 1)
    send.assert_not_awaited()

    service.giveaways.side_effect = None
    service.epic_giveaways = AsyncMock(return_value=[])
    kwargs["push_kinds"] = {"giveaway", "epic_giveaway"}
    assert (await service.scan(text, lambda _: True, **kwargs))["sent"] == 1
    assert text.await_args.args[0] == "【Epic 优惠速报】喜加一"
    assert render.call_args.args[0] == []
    assert render.call_args.kwargs["platform"] == "Epic"


@pytest.mark.asyncio
async def test_split_digests_retry_independently_and_recheck_group_mute(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    for owner in (12345, 23456):
        await service.create_watch(SteamWatchCreate(kind="giveaway", owner_id=owner, group_id=10))
    service.giveaways.return_value.append({"id": "new", "title": "星港信号", "instructions": "登录 Steam 领取"})
    service.heybox_lows = AsyncMock(return_value={"deal": low_deal(1, "风雪边境", int(time.time() + 3600))})
    service._low_gameplay_summaries = AsyncMock(return_value={"1": "带领小队穿越封锁区。"})
    groups = AsyncMock(return_value=[{"group_id": 10}])
    text = AsyncMock()
    send = AsyncMock(side_effect=[RuntimeError("offline"), None])
    monkeypatch.setattr("app.modules.qqbot.steam.service.game_cover", AsyncMock(return_value=None))

    result = await service.scan(text, lambda _: True, send_segments=send, get_groups=groups)
    assert (result["sent"], result["failed"]) == (1, 1)
    assert send.await_count == 2
    assert_digest(send.await_args)
    assert all(row["seen"] == ["old"] for row in await service.watches())
    assert "deal" in service._read()["group_low_seen"]["10"]

    async def mute_while_loading_cover(client, appid, urls):
        if appid == 1:
            await service.set_group_lows(10, False)

    service.heybox_lows.return_value["new_deal"] = service.heybox_lows.return_value["deal"]
    monkeypatch.setattr("app.modules.qqbot.steam.service.game_cover", mute_while_loading_cover)
    send.side_effect = None
    send.reset_mock()
    assert (await service.scan(text, lambda _: True, send_segments=send, get_groups=groups))["sent"] == 1
    assert_digest(send.await_args)
    assert all(row["seen"] == ["old", "new"] for row in await service.watches())
    assert "new_deal" not in service._read()["group_low_seen"]["10"]

    await service.set_group_lows(10, True)
    monkeypatch.setattr("app.modules.qqbot.steam.service.game_cover", AsyncMock(return_value=None))
    assert (await service.scan(text, lambda _: True, send_segments=send, get_groups=groups))["sent"] == 1
    assert_digest(send.await_args)
    assert "new_deal" in service._read()["group_low_seen"]["10"]
    assert [call.args[0].splitlines()[0] for call in text.await_args_list] == [
        "【Steam 优惠速报】喜加一", "【Steam 优惠速报】国区史低", "【Steam 优惠速报】国区史低",
    ]


@pytest.mark.asyncio
async def test_steam_and_epic_use_agent_summaries_and_send_separate_messages(tmp_path, monkeypatch):
    from app.modules.qqbot.core.service import QqBotService

    service = SteamService(tmp_path / "state.json")
    await service.save_config(SteamConfig(quiet_start=0, quiet_end=0))
    calls = []

    async def offers(url, *, params, headers=None):
        if url.endswith("/search/results/"):
            calls.append("steam")
            return {"items": [{"logo": "https://shared.fastly.steamstatic.com/steam/apps/10/capsule.jpg"}]}
        if url.endswith("/api/appdetails"):
            assert headers == {"Cache-Control": "no-cache"}
            return {"10": steam_app_offer(10)}
        calls.append(params["platform"])
        return [{
            "id": "1", "title": "Example (Epic Games) Giveaway",
            "gamerpower_url": "https://www.gamerpower.com/offer",
            "description": "Explore a dungeon, collect resources and defeat monsters on Epic.",
            "instructions": "Complete a test instruction.",
        }]

    service._json = offers
    service._giveaway_store_data = AsyncMock(return_value={"name": "地城探索", "short_description": "探索地牢，寻找装备。"})
    summaries = [
        "地牢探索游戏。玩家在危险的地下城中搜寻资源和装备，利用拾取的武器击败怪物，逐步挑战更深的区域。",
        "策略探索游戏。玩家在地下迷宫中搜索可用物资，安排装备与战斗路线，再击败挡路的怪物并深入地牢。",
    ]
    complete = AsyncMock(side_effect=[
        json.dumps({"steam:10:123": summaries[0]}),
        json.dumps({"1": summaries[1]}),
    ])
    monkeypatch.setattr("app.modules.qqbot.steam.service.game_cover", AsyncMock(return_value=None))
    monkeypatch.setattr(QqBotService, "instance", lambda: SimpleNamespace(ai=SimpleNamespace(complete_text=complete)))
    render = Mock(wraps=digest_segments)
    monkeypatch.setattr("app.modules.qqbot.steam.service.digest_segments", render)
    events = Mock()
    events.attach_mock(AsyncMock(), "text")
    events.attach_mock(AsyncMock(), "images")

    result = await service.scan(
        events.text, lambda _: True, send_segments=events.images,
        get_groups=AsyncMock(return_value=[{"group_id": 10}]),
        push_kinds={"giveaway", "epic_giveaway"}, group_ids={10},
    )
    assert result["sent"] == 2
    assert calls == ["steam", "epic-games-store"]
    assert [event[0] for event in events.mock_calls] == ["text", "images", "text", "images"]
    assert [call.args[0] for call in events.text.await_args_list] == ["【Steam 优惠速报】喜加一", "【Epic 优惠速报】喜加一"]
    assert [call.kwargs["platform"] for call in render.call_args_list] == ["Steam", "Epic"]
    assert [call.args[0][0]["title"] for call in render.call_args_list] == ["地城探索", "Example"]
    service._giveaway_store_data.assert_awaited_once()
    assert [call.args[0][0]["description"] for call in render.call_args_list] == summaries
    assert complete.await_count == 2
    for call in events.images.await_args_list:
        assert_digest(call)

    await service.create_watch(SteamWatchCreate(kind="epic_giveaway", owner_id=12345, group_id=10))
    assert (await service.watches())[0]["seen"] == ["1"]
    service.epic_giveaways = AsyncMock(return_value=[{"id": "2", "title": "New Epic"}])
    assert (await service.scan(events.text, lambda _: True, send_segments=events.images))["sent"] == 1
    assert (await service.watches())[0]["seen"] == ["1", "2"]
    assert events.text.await_args.args[0] == "【Epic 优惠速报】喜加一"


@pytest.mark.asyncio
async def test_steam_giveaways_require_a_current_official_free_to_keep_package(tmp_path):
    service = SteamService(tmp_path / "state.json")
    entries = {
        1: steam_app_offer(1),
        2: steam_app_offer(2, license_name="Free Weekend"),
        3: steam_app_offer(3, license_name="Free to Play"),
        4: steam_app_offer(4, license_name="Commercial License", price=2999, free=False),
        5: steam_app_offer(5, kind="dlc"),
        6: steam_app_offer(6, price=1999),
        7: {"success": False},
        8: steam_app_offer(8, free=False),
    }

    async def store(url, *, params, headers=None):
        assert url.startswith("https://store.steampowered.com/")
        assert params["cc"] == "cn"
        if url.endswith("/search/results/"):
            return {"items": [
                {"logo": f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{appid}/header.jpg"}
                for appid in entries
            ]}
        assert url.endswith("/api/appdetails")
        assert headers == {"Cache-Control": "no-cache"}
        return {str(params["appids"]): entries[params["appids"]]}

    service._json = store
    [offer] = await service.giveaways()
    assert offer["id"] == "steam:1:123"
    assert offer["url"] == "https://store.steampowered.com/app/1/"
    assert "gamerpower" not in service.giveaway_text([offer]).lower()
    entries[1] = steam_app_offer(1, license_name="Commercial License", price=3800, free=False)
    assert await service.giveaways() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("manual", [False, True])
async def test_expired_steam_giveaway_is_removed_before_push(tmp_path, monkeypatch, manual):
    service = await setup_service(tmp_path, monkeypatch)
    await service.create_watch(SteamWatchCreate(kind="giveaway", owner_id=12345))
    service.giveaways.return_value = [{
        "id": "steam:10:123", "appid": 10, "title": "Expired", "claim_checked_at": time.monotonic() - 61,
    }]
    service._steam_free_to_keep = AsyncMock(return_value=None)
    service._gameplay_summaries = AsyncMock(return_value={"steam:10:123": "游戏介绍"})
    monkeypatch.setattr("app.modules.qqbot.steam.service.game_cover", AsyncMock(return_value=None))
    text, images = AsyncMock(), AsyncMock()
    kwargs = {"get_groups": AsyncMock(return_value=[{"group_id": 10}]), "push_kinds": {"giveaway"}, "group_ids": {10}} if manual else {}
    assert (await service.scan(text, lambda _: True, send_segments=images, **kwargs))["sent"] == 0
    service._steam_free_to_keep.assert_awaited_once_with(10)
    text.assert_not_awaited()
    images.assert_not_awaited()
    assert (await service.watches())[0]["seen"] == ["old"]


@pytest.mark.asyncio
async def test_giveaway_accepts_chinese_prose_and_retries_missing_batch_entries(tmp_path, monkeypatch):
    from app.modules.qqbot.core.ai_chat import AiChatError
    from app.modules.qqbot.core.service import QqBotService

    service = SteamService(tmp_path / "state.json")
    games = {
        "1": {"title": "探索", "description": "Explore space and repair a ship."},
        "2": {"title": "建造", "description": "Build a factory with conveyors."},
    }
    first = "探索类 RPG，收集零件并修复受损飞船，寻找返航路线。"
    second = "自动化经营游戏：铺设传送带，组织资源流动，让工厂持续运转。"
    complete = AsyncMock(side_effect=[
        f"<think>内部推理</think>结果如下\n```json\n{json.dumps({'1': first})}\n```\n完毕",
        f"```text\n玩法介绍：{second}\n```",
    ])
    monkeypatch.setattr(QqBotService, "instance", lambda: SimpleNamespace(ai=SimpleNamespace(complete_text=complete)))
    assert await service._gameplay_summaries(games, cache_name="epic_giveaway_gameplay_summaries", free=True) == {"1": first, "2": second}
    assert complete.await_count == 2
    assert json.loads(complete.await_args.args[0])["游戏名"] == "建造"
    assert await service._gameplay_summaries(games, cache_name="epic_giveaway_gameplay_summaries", free=True) == {"1": first, "2": second}
    assert complete.await_count == 2

    complete.side_effect = AiChatError("模型暂不可用")
    official = "玩家在空间站收集零件并修理飞船。修好飞船后可以探索更远的区域。"
    assert await service._gameplay_summaries(
        {"1": {**games["1"], "gameplay": official}}, cache_name="giveaway_gameplay_summaries", free=True,
    ) == {"1": official}
    assert "giveaway_gameplay_summaries" not in service._read()


@pytest.mark.asyncio
async def test_cover_skips_untrusted_or_invalid_images_and_uses_fallback():
    buffer = BytesIO()
    Image.new("RGB", (80, 45), "#fa6739").save(buffer, format="PNG")
    requested = []

    def respond(request):
        requested.append(request.url.host)
        content = b"invalid" if request.url.host == "www.gamerpower.com" else buffer.getvalue()
        return httpx.Response(200, content=content)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        cover = await game_cover(client, 10, ("https://example.org/untrusted", "https://www.gamerpower.com/offers/broken.png"))
    assert requested == ["www.gamerpower.com", "shared.fastly.steamstatic.com"]
    assert cover.size == ART_SIZE
    assert cover.getpixel((ART_SIZE[0] // 2, ART_SIZE[1] // 2)) == (250, 103, 57)


def test_long_descriptions_keep_tail_and_paginate(monkeypatch):
    from app.modules.qqbot.steam import digest_image

    render = Mock(wraps=digest_image._render_page)
    monkeypatch.setattr(digest_image, "_render_page", render)
    description = "探索空间站，解密信号并寻找返航路线。" * 45 + "介绍结尾"
    conditions = "在活动页面阅读规则并完成领取步骤。" * 32 + "条件结尾"
    item = {"title": "星港信号", "description": description, "instructions": conditions}
    cover = Image.new("RGB", ART_SIZE, "#fa6739")
    images = digest_segments([item] * 3, [cover] * 3, free=True)
    assert len(images) == 2
    for segment, call in zip(images, render.call_args_list, strict=True):
        assert_png(segment)
        for card in call.args[0]:
            assert "".join(card[3]) == description
        _, encoded = segment["data"]["file"].split("://", 1)
        with Image.open(BytesIO(base64.b64decode(encoded))) as image:
            assert image.getpixel((60, 300)) == (250, 103, 57)
            assert image.height <= digest_image.PAGE_HEIGHT

    render.reset_mock()
    paragraphs = [f"玩法段落 {index}" for index in range(120)]
    images = digest_segments([{**item, "description": "\n".join(paragraphs)}], [cover], free=True)
    assert len(images) > 1
    assert all(call.args[1] <= digest_image.PAGE_HEIGHT for call in render.call_args_list)
    assert [line for call in render.call_args_list for card in call.args[0] for line in card[3]] == paragraphs


def test_free_image_omits_conditions_and_attribution(monkeypatch):
    from PIL import ImageDraw

    drawn = []
    original = ImageDraw.ImageDraw.text

    def record(draw, position, text, *args, **kwargs):
        drawn.append(text)
        return original(draw, position, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record)
    item = {"title": "地城探索", "description": "在迷宫中收集资源。", "instructions": "此处是领取条件"}
    [segment] = digest_segments([item], [None], free=True, platform="Epic")
    assert_png(segment)
    assert "Epic 优惠速报" in drawn
    assert item["description"] in drawn
    assert not any(word in line for word in ("领取条件", "数据来源", "GamerPower") for line in drawn)


@pytest.mark.asyncio
async def test_group_subscription_switches_inherit_and_override_legacy_watches(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    await service.create_watch(SteamWatchCreate(kind="giveaway", owner_id=12345, group_id=10))
    await service.create_watch(SteamWatchCreate(kind="giveaway", owner_id=12345))
    service.epic_giveaways = AsyncMock(return_value=[{"id": "old", "title": "Old Epic"}])
    groups = [{"group_id": "10", "group_name": "甲群"}]
    get_groups = AsyncMock(return_value=groups)
    text, images = AsyncMock(), AsyncMock()

    [group] = await service.group_subscriptions(groups)
    assert group == {"group_id": 10, "group_name": "甲群", "subscriptions": {
        "giveaway": True, "epic_giveaway": False, "group_lows": True,
    }}
    await service.set_group_subscription(10, "giveaway", False)
    await service.set_group_subscription(10, "epic_giveaway", True)
    await service.set_group_subscription(10, "group_lows", False)
    assert (await service.group_subscriptions(groups))[0]["subscriptions"] == {
        "giveaway": False, "epic_giveaway": True, "group_lows": False,
    }
    assert (await service.scan(text, lambda _: True, send_segments=images, get_groups=get_groups))["sent"] == 0

    service.giveaways.return_value.append({"id": "new", "title": "Steam New"})
    service.epic_giveaways.return_value.append({"id": "new", "title": "Epic New"})
    assert (await service.scan(text, lambda _: True, send_segments=images, get_groups=get_groups))["sent"] == 2
    assert [call.kwargs for call in images.await_args_list] == [{"group_id": None, "user_id": 12345}, {"group_id": 10, "user_id": None}]
    assert (await service.scan(text, lambda _: True, send_segments=images, get_groups=get_groups))["sent"] == 0
    assert (await service.scan(
        text, lambda _: True, send_segments=images, get_groups=get_groups, push_kinds={"giveaway"}, group_ids={10},
    ))["sent"] == 1
    assert images.await_args.kwargs == {"group_id": 10, "user_id": None}
    assert len(await service.watches()) == 2
    restored = SteamService(service.path)
    assert (await restored.group_subscriptions(groups))[0]["subscriptions"] == {
        "giveaway": False, "epic_giveaway": True, "group_lows": False,
    }


@pytest.mark.asyncio
async def test_bulk_group_switches_share_baselines_and_keep_existing_history(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    service.epic_giveaways = AsyncMock(return_value=[{"id": "epic-old"}])
    await service.set_group_subscription(10, "giveaway", True)
    original = service._read()["group_giveaway_watches"]["giveaway"]["10"]
    service.giveaways.reset_mock()
    kinds = ("giveaway", "epic_giveaway", "group_lows")
    groups = [{"group_id": group_id} for group_id in (10, 20, 30)]
    await service.set_group_lows(20, False)
    service.epic_giveaways.side_effect = CustomException(msg="活动数据暂不可用")
    before = await service.group_subscriptions(groups)
    with pytest.raises(CustomException, match="活动数据暂不可用"):
        await service.set_group_subscriptions({10, 20, 30}, kinds, True)
    assert await service.group_subscriptions(groups) == before

    service.epic_giveaways.side_effect = None
    service.epic_giveaways.reset_mock()
    service.giveaways.reset_mock()
    await service.set_group_subscriptions({10, 20, 30}, kinds, True)
    service.giveaways.assert_awaited_once()
    service.epic_giveaways.assert_awaited_once()
    assert all(all(group["subscriptions"].values()) for group in await service.group_subscriptions(groups))
    assert service._read()["group_giveaway_watches"]["giveaway"]["10"] == original
    await service.set_group_subscriptions({10, 20}, kinds, False)
    first, second, other = await service.group_subscriptions(groups)
    assert not any(first["subscriptions"].values()) and not any(second["subscriptions"].values())
    assert all(other["subscriptions"].values())


@pytest.mark.asyncio
async def test_saving_schedule_preserves_the_master_switch_and_api_key(tmp_path):
    service = SteamService(tmp_path / "state.json")
    assert SteamSchedule().model_dump() == {"interval_minutes": 30, "quiet_start": 23, "quiet_end": 8}
    await service.save_config(SteamConfig(enabled=False, api_key="test-key"))
    await service.save_schedule(SteamSchedule(interval_minutes=45, quiet_start=21, quiet_end=6))
    assert await SteamService(service.path).config(secret=True) == {
        "enabled": False, "interval_minutes": 45, "quiet_start": 21, "quiet_end": 6,
        "has_api_key": True, "api_key": "test-key",
    }


@pytest.mark.asyncio
async def test_plugin_waits_configured_interval_before_first_scan(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    await service.save_config(SteamConfig(interval_minutes=42))
    plugin = SteamPlugin(PluginMeta(name="steam"), PluginContext(host=SimpleNamespace(), plugin_dir=tmp_path, plugin_name="steam"))
    plugin.check = AsyncMock()
    waits = []

    async def sleep(seconds):
        if waits:
            raise asyncio.CancelledError
        plugin.check.assert_not_awaited()
        waits.append(seconds)

    monkeypatch.setattr("qq_plugins.steam.plugin.asyncio", SimpleNamespace(sleep=sleep, CancelledError=asyncio.CancelledError))
    with pytest.raises(asyncio.CancelledError):
        await plugin._loop()
    assert waits == [42 * 60]
    plugin.check.assert_awaited_once()


@pytest.mark.asyncio
async def test_config_encryption_validation_and_corrupt_file(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    await service.save_config(SteamConfig(api_key="secret-for-test"))
    assert "secret-for-test" not in service.path.read_text(encoding="utf-8")
    assert "api_key" not in await service.config()
    assert (await service.config(secret=True))["api_key"] == "secret-for-test"
    await service.save_config(SteamConfig(api_key=None))
    assert (await service.config())["has_api_key"]
    await service.save_config(SteamConfig(api_key=""))
    assert not (await service.config())["has_api_key"]
    for value in (float("nan"), float("inf"), -1):
        with pytest.raises(ValueError):
            SteamWatchCreate(appid=10, owner_id=12345, target_price=value)
    service.path.write_text("broken", encoding="utf-8")
    with pytest.raises(CustomException, match="未覆盖原文件"):
        await service.save_config(SteamConfig())
    assert service.path.read_text(encoding="utf-8") == "broken"


@pytest.mark.asyncio
async def test_cancel_during_fetch_and_scan_overlap(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    row = await service.create_watch(SteamWatchCreate(appid=10, owner_id=12345, target_price=80))
    entered, finish = asyncio.Event(), asyncio.Event()

    async def slow_quote(appid):
        entered.set()
        await finish.wait()
        return quote(7000)

    service.quote = slow_quote
    send = AsyncMock()
    task = asyncio.create_task(service.scan(send, lambda _: True, send_segments=send))
    await entered.wait()
    assert "skipped" in await service.scan(send, lambda _: True, send_segments=send)
    await service.change_watch(row["id"])
    finish.set()
    await task
    send.assert_not_called()
    assert not await service.watches()


@pytest.mark.asyncio
async def test_real_provider_shapes_cache_currency_and_key_redaction(tmp_path):
    service = SteamService(tmp_path / "state.json")
    requests = []

    def response(request):
        requests.append(request)
        path = request.url.path
        if path == "/api/storesearch/":
            return httpx.Response(200, json={"items": [{"type": "app", "id": 10, "name": "Test"}, {"type": "bundle", "id": 9, "name": "Bundle"}]})
        if path == "/api/appdetails":
            return httpx.Response(200, json={"10": {"success": True, "data": {"name": "Test", "price_overview": {"final": 10000, "initial": 20000, "currency": "CNY", "discount_percent": 50}}}})
        if path == "/games/lookup/v1":
            return httpx.Response(200, json={"found": True, "game": {"id": "gid"}})
        if path == "/games/storelow/v2":
            assert request.url.params["country"] == "CN" and request.url.params["shops"] == "61"
            assert request.headers["ITAD-API-Key"] == "test-key"
            assert json.loads(request.content) == ["gid"]
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "gid",
                        "lows": [
                            {"shop": {"id": 13}, "price": {"amount": 1, "currency": "CNY"}},
                            {"shop": {"id": 61}, "price": {"amount": 2, "currency": "USD"}},
                            {"shop": {"id": 61}, "price": {"amount": 79.99, "currency": "CNY"}},
                        ],
                    }
                ],
            )
        if path == "/search/results/":
            return httpx.Response(200, json={"items": []})
        if path == "/api/giveaways":
            return httpx.Response(201, json={"status": 0, "message": "No giveaways"})
        return httpx.Response(429, text="secret upstream text")

    original = httpx.AsyncClient
    transport = httpx.MockTransport(response)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=transport, **kwargs))
        await service.save_config(SteamConfig(api_key="test-key"))
        assert await service.search("Test") == [{"appid": 10, "name": "Test"}]
        result = await service.quote(10)
        assert result["history_low"] == 7999 and result["price"] == 10000
        assert (await service.quote(10)) == result
        assert len([r for r in requests if r.url.path == "/api/appdetails"]) == 1
        assert await service.giveaways() == []
        assert await service.epic_giveaways() == []
        with pytest.raises(CustomException) as exc:
            await service._json("https://api.isthereanydeal.com/fail", headers={"ITAD-API-Key": "test-key"})
        assert "test-key" not in str(exc.value) and "secret upstream" not in str(exc.value)


@pytest.mark.asyncio
async def test_plugin_candidates_prices_and_shutdown(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    rows = [{"appid": 10, "name": "Game Base"}, {"appid": 20, "name": "Game Deluxe"}, {"appid": 30, "name": "Game DLC"}, {"appid": 40, "name": "Game Soundtrack"}]
    service.search = AsyncMock(return_value=rows)
    service.quote.side_effect = lambda appid: {**quote(), **next(row for row in rows if row["appid"] == appid)}
    plugin = SteamPlugin(PluginMeta(name="steam"), PluginContext(host=SimpleNamespace(), plugin_dir=tmp_path, plugin_name="steam"))
    result = await plugin.steam_price("Game")
    assert "Game Base" in result and "Game Deluxe" in result and "Game DLC" in result
    assert "Game Soundtrack" not in result and result.count("现价：¥100.00") == 3
    assert "AppID 重新操作" not in result
    assert service.quote.await_count == 3
    # 创建关注仍须明确是哪一款游戏，查价不创建任何关注。
    assert await service.watches() == []
    with pytest.raises(CustomException, match="完整游戏名"):
        await plugin._resolve("Game")
    service.quote.reset_mock()
    result = await plugin.steam_price(" game BASE ")
    assert "Game Base" in result and "Game Deluxe" not in result
    service.quote.assert_awaited_once_with(10)
    assert await plugin._resolve("Game Base") == 10
    await plugin.on_load()
    await plugin.on_unload()
    assert plugin._task.done()


@pytest.mark.asyncio
async def test_plugin_price_partial_failure_single_and_missing(tmp_path, monkeypatch):
    service = await setup_service(tmp_path, monkeypatch)
    plugin = SteamPlugin(PluginMeta(name="steam"), PluginContext(host=SimpleNamespace(), plugin_dir=tmp_path, plugin_name="steam"))
    service.search = AsyncMock(return_value=[{"appid": 10, "name": "Test"}, {"appid": 20, "name": "Test DLC"}])
    service.quote.side_effect = [quote(), CustomException(msg="国区暂不可查询")]
    result = await plugin.steam_price("Test series")
    assert "现价：¥100.00" in result and "Test DLC（20）：国区暂不可查询" in result
    service.quote.side_effect = None
    service.search.return_value = [{"appid": 10, "name": "Test"}]
    for query in ("Test", "10", "https://store.steampowered.com/app/10/"):
        assert "现价：¥100.00" in await plugin.steam_price(query)
    service.search.return_value = []
    assert "没有找到游戏" in await plugin.steam_price("missing")


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "reason"), [(401, "鉴权失败"), (403, "鉴权失败"), (429, "额度已用尽"), (503, "数据请求失败")])
async def test_history_failure_reason_preserves_current_price_and_redacts_key(tmp_path, status, reason):
    service = SteamService(tmp_path / "state.json")

    def response(request):
        if request.url.path == "/api/appdetails":
            return httpx.Response(200, json={"10": {"success": True, "data": {"name": "Test", "price_overview": {"final": 10000, "initial": 20000, "currency": "CNY"}}}})
        assert request.headers["ITAD-API-Key"] == "test-key"
        return httpx.Response(status, text="secret upstream text: test-key")

    original = httpx.AsyncClient
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(response), **kwargs))
        await service.save_config(SteamConfig(api_key="test-key"))
        result = await service.quote(10)
        assert result["price"] == 10000 and result["history_low"] is None
        text = service.quote_text(result)
        assert reason in text and f"HTTP {status}" in text
        assert "test-key" not in text and "secret upstream" not in text


@pytest.mark.asyncio
async def test_plugin_loads_through_real_manager(tmp_path):
    from pathlib import Path
    from shutil import copyfile

    from app.config.path_conf import BASE_DIR

    folder = tmp_path / "steam"
    folder.mkdir()
    for filename in ("plugin.py", "plugin.toml"):
        copyfile(BASE_DIR / "qq_plugins" / "steam" / filename, folder / filename)
    manager = PluginManager(Path(tmp_path), host=SimpleNamespace())
    try:
        assert await manager.load_all() == ["steam"]
        loaded = manager.get("steam")
        assert loaded.enabled
        assert {"查价", "关注游戏", "降价提醒", "我的愿望单", "取消关注", "喜加一", "订阅喜加一", "Epic喜加一", "订阅Epic喜加一", "关闭史低推送", "开启史低推送"} <= set(loaded.commands)
        assert manager.find_keyword("关闭史低推送") is not None
    finally:
        await manager.unload_plugin("steam")


def test_money_and_quiet_hours():
    assert cents("79.99") == 7999
    assert cents(None) is None and cents("NaN") is None and cents(-1) is None
    assert quiet_hours({"quiet_start": 23, "quiet_end": 8}, 0)
    assert not quiet_hours({"quiet_start": 23, "quiet_end": 8}, 8)
    assert quiet_hours({"quiet_start": 10, "quiet_end": 12}, 11)
    assert not quiet_hours({"quiet_start": 0, "quiet_end": 0}, 0)


def test_steam_api_authenticated_roundtrip(test_client, auth_headers, tmp_path, monkeypatch):
    service = SteamService(tmp_path / "api-state.json")
    service.quote = AsyncMock(return_value=quote())
    monkeypatch.setattr(SteamService, "_instance", service)
    assert test_client.get("/qqbot/steam/list").status_code in (401, 403)
    saved = test_client.put("/qqbot/steam/config", headers=auth_headers, json={"api_key": "api-secret-for-test", "quiet_start": 0, "quiet_end": 0})
    assert saved.status_code == 200
    config = test_client.get("/qqbot/steam/config", headers=auth_headers).json()["data"]
    assert config["has_api_key"] and "api_key" not in config
    response = test_client.post("/qqbot/steam/watch", headers=auth_headers, json={"appid": 10, "owner_id": 12345})
    assert response.status_code == 200
    watch_id = response.json()["data"]["id"]
    rows = test_client.get("/qqbot/steam/list", headers=auth_headers, params={"keyword": "Test", "page_size": 1}).json()["data"]
    assert rows["total"] == 1 and rows["items"][0]["id"] == watch_id
    assert test_client.put(f"/qqbot/steam/watch/{watch_id}", headers=auth_headers, json={"enabled": False}).status_code == 200
    assert test_client.get("/qqbot/steam/logs", headers=auth_headers).json()["data"]["total"] == 0
    assert test_client.delete(f"/qqbot/steam/watch/{watch_id}", headers=auth_headers).status_code == 200
    assert test_client.get("/qqbot/steam/list", headers=auth_headers).json()["data"]["total"] == 0
    monkeypatch.setattr("app.modules.qqbot.steam.controller._current_groups", AsyncMock(return_value=[{"group_id": "10", "group_name": "测试群"}]))
    path = "/qqbot/steam/group-subscriptions"
    assert test_client.get(path).status_code in (401, 403)
    assert test_client.put(f"{path}/10/group_lows", json={"enabled": False}).status_code in (401, 403)
    assert test_client.put(f"{path}/10/group_lows", headers=auth_headers, json={"enabled": False}).status_code == 200
    assert test_client.put(f"{path}/20/group_lows", headers=auth_headers, json={"enabled": False}).status_code != 200
    [group] = test_client.get(path, headers=auth_headers).json()["data"]
    assert group["subscriptions"] == {"giveaway": False, "epic_giveaway": False, "group_lows": False}
    assert test_client.put(path, json={"enabled": False}).status_code in (401, 403)
    assert test_client.put(path, headers=auth_headers, json={"enabled": False}).status_code == 200
    scoped = test_client.put(f"{path}/group_lows", headers=auth_headers, json={"enabled": True})
    assert scoped.status_code == 200
    [group] = scoped.json()["data"]
    assert group["subscriptions"] == {"giveaway": False, "epic_giveaway": False, "group_lows": True}
    path = "/qqbot/steam/schedule"
    settings = test_client.get(path, headers=auth_headers).json()["data"]
    assert settings["defaults"] == {"interval_minutes": 30, "quiet_start": 23, "quiet_end": 8}
    assert settings["current"] == {"interval_minutes": 30, "quiet_start": 0, "quiet_end": 0}
    assert test_client.put(path, headers=auth_headers, json={"interval_minutes": 2}).status_code == 422
    assert test_client.put(path, headers=auth_headers, json={"interval_minutes": 55, "quiet_start": 23, "quiet_end": 8}).status_code == 200
    assert test_client.get(path, headers=auth_headers).json()["data"]["current"]["interval_minutes"] == 55
    assert test_client.get("/qqbot/steam/config", headers=auth_headers).json()["data"]["has_api_key"]
