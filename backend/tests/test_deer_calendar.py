from datetime import date, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.modules.qqbot.deer_calendar import service as game
from qq_plugins.deer_calendar import plugin as module
from qq_plugins.deer_calendar.copy import GUARD_QUESTIONS, GUARD_TAUNTS
from qq_plugins.deer_calendar.plugin import DeerCalendarPlugin
from qq_plugins.deer_calendar.render import render_calendar


@pytest.mark.parametrize("today", [date(2026, 11, 13), date(2026, 11, 1), date(2027, 1, 1)])
@pytest.mark.parametrize("day,offset", [("今天", 0), ("昨天", 1), ("前天", 2), ("大前天", 3)])
@pytest.mark.parametrize("action", ["鹿", "戒鹿"])
async def test_relative_checkin_dates_use_current_shanghai_day(deer_db, monkeypatch, today, day, offset, action):
    monkeypatch.setattr(game, "local_today", lambda: today)
    monkeypatch.setattr(module, "render_calendar", lambda *args, **kwargs: b"image")
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=1, sender_nickname="小鹿", args=[day],
                          reply_segments=AsyncMock(), reply=AsyncMock())
    if action == "鹿":
        await plugin.cmd_deer(ctx)
    else:
        monkeypatch.setattr(module, "get_ai_tool_context", lambda: ctx)
        await plugin.deer_calendar(action=action, day=day)
    target = today - timedelta(days=offset)
    result = await game.calendar_data(1, target, target.year, target.month, "鹿历")
    assert result["records"] == {target.day: game.STATUS_BY_ACTION[action]}
    assert result["backfills_used"] == int(offset > 0)
    assert "这次还不能记录" not in ctx.reply.call_args.args[0]


async def test_records_are_locked_persistent_and_private(deer_db):
    today = date(2026, 10, 28)
    assert (await game.calendar_data(1, today, 2026, 10, "鹿"))["records"] == {28: "撸"}
    # 鹿可以在同一天重复记录，次数累加；戒鹿一天只允许一次。
    repeat = await game.calendar_data(1, today, 2026, 10, "鹿")
    assert repeat["times"] == {28: 2} and "第 2 次" in repeat["note"]
    with pytest.raises(ValueError, match="小鹿章"):
        await game.calendar_data(1, today, 2026, 10, "戒鹿")
    assert (await game.calendar_data(2, today, 2026, 10, "戒鹿"))["records"] == {28: "戒撸"}
    with pytest.raises(game.RepeatGuard):
        await game.calendar_data(2, today, 2026, 10, "戒鹿")
    assert (await game.calendar_data(3, today, 2026, 10, "鹿历"))["records"] == {}
    assert (await game.calendar_data(1, today, 2026, 9, "鹿历"))["records"] == {}
    assert (await game.calendar_data(1, today, 2026, 10, "鹿历"))["records"] == {28: "撸"}
    assert (await game.calendar_data(1, date(2026, 10, 27), 2026, 10, "戒鹿"))["records"] == {27: "戒撸", 28: "撸"}


async def test_deer_is_limited_to_three_times_per_day(deer_db):
    today = date(2026, 10, 28)
    for _ in range(3):
        await game.calendar_data(1, today, 2026, 10, "鹿")
    with pytest.raises(ValueError, match="上限"):
        await game.calendar_data(1, today, 2026, 10, "鹿")
    assert (await game.calendar_data(1, today, 2026, 10, "鹿历"))["times"] == {28: 3}
    # 次数上限按天计算：前一天的次数不影响今天，但补记同样受 3 次限制。
    assert (await game.calendar_data(1, date(2026, 10, 27), 2026, 10, "鹿"))["times"] == {27: 1, 28: 3}


def test_calendar_handles_four_five_six_rows_and_leap_day():
    for year, month, day, rows in [(2021, 2, 28, 4), (2024, 2, 29, 5), (2026, 3, 31, 6)]:
        png = render_calendar(year, month, {day: "撸", 1: "戒撸"}, "测试", date(year, month, day))
        assert Image.open(BytesIO(png)).size == (1000, 548 + rows * 128)


async def test_commands_send_images_for_success_and_every_validation_failure(deer_db, monkeypatch):
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=1, sender_nickname="小鹿", args=[], reply_segments=AsyncMock(),
                          reply=AsyncMock())
    notices = []
    original = module.render_notice

    def notice(title, body, hint=""):
        notices.append(body)
        return original(title, body, hint)

    monkeypatch.setattr(module, "render_notice", notice)
    assert await plugin.cmd_deer(ctx) is None
    assert "已有记录" not in "".join(notices)
    assert [segment["type"] for segment in ctx.reply_segments.call_args.args[0]] == ["image"]
    assert ctx.reply_segments.call_args.args[0][0]["data"]["file"].startswith("base64://iVBOR")
    assert "鹿" in ctx.reply.call_args.args[0]
    # 当天已经鹿过，不能再补一枚月亮章。
    assert await plugin.cmd_guard(ctx) is None
    assert "小鹿章" in notices[-1]
    ctx.args = ["2026-10-27"]
    before_image, before_text = ctx.reply_segments.await_count, ctx.reply.await_count
    assert await plugin.cmd_guard(ctx) is None
    assert ctx.reply_segments.await_count == before_image + 1  # 图片单独一条。
    assert ctx.reply.await_count == before_text + 1  # 文字单独一条。
    summary, reminder = ctx.reply.call_args.args[0].split("\n", 1)
    assert summary.startswith("戒鹿：+") and "当前" in summary
    assert "2026" not in summary  # 结算文字不再带日期。
    assert reminder.replace("那天", "今天") in GUARD_QUESTIONS
    assert (await game.calendar_data(1, date(2026, 10, 27), 2026, 10, "鹿历"))["records"][27] == "戒撸"
    # 同一天再戒一次：不落库、不扣长度，只回一句吐槽。
    before_image = ctx.reply_segments.await_count
    assert await plugin.cmd_guard(ctx) is None
    assert ctx.reply_segments.await_count == before_image
    assert ctx.reply.call_args.args[0] in GUARD_TAUNTS
    await plugin.cmd_deer(ctx)
    assert "月亮章" in notices[-1]
    for argument, expected in [("2024-02-30", "日期不存在"), ("9999-12-31", "未来"), ("2026-10-20", "最近 7 天")]:
        ctx.args = [argument]
        await plugin.cmd_guard(ctx)
        assert expected in notices[-1]
    ctx.args = ["2026-13"]
    await plugin.cmd_calendar(ctx)
    assert "月份不存在" in notices[-1]
    ctx.args = ["2024-02"]
    assert await plugin.cmd_calendar(ctx) is None
    for call in ctx.reply_segments.call_args_list:
        segments = call.args[0]
        assert [segment["type"] for segment in segments] == ["image"]
        for segment in segments:
            assert segment["data"]["text"] if segment["type"] == "text" else segment["data"]["file"].startswith("base64://iVBOR")
    assert all(call.args[0] for call in ctx.reply.call_args_list)


def test_quote_is_selected_on_each_render(monkeypatch):
    from qq_plugins.deer_calendar import render

    choices = []

    def choose(pool):
        choices.append(pool)
        return pool[0]

    monkeypatch.setattr(render.random, "choice", choose)
    render_calendar(2026, 10, {}, "测试", date(2026, 10, 28))
    assert choices == [render.QUOTES]


async def test_multi_day_backfill_sends_only_the_final_result(deer_db, monkeypatch):
    monkeypatch.setattr(module, "render_calendar", lambda *args, **kwargs: b"image")
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=1, sender_nickname="小鹿", args=["3天前", "2天前", "昨天"],
                          reply_segments=AsyncMock(), reply=AsyncMock())
    assert await plugin.cmd_deer(ctx) is None
    # 三天一次补完，只发一张最终月历和一条汇总。
    assert ctx.reply_segments.await_count == 1
    assert ctx.reply.await_count == 1
    caption = ctx.reply.call_args.args[0]
    assert caption.startswith("补记 3 天：10-25 鹿 -")
    assert "10-26" in caption and "10-27" in caption and "合计" in caption
    assert (await game.calendar_data(1, date(2026, 10, 27), 2026, 10, "鹿历"))["records"] == {
        25: "撸", 26: "撸", 27: "撸"}


async def test_backfill_range_and_short_dates_expand_into_one_message(deer_db, monkeypatch):
    monkeypatch.setattr(module, "render_calendar", lambda *args, **kwargs: b"image")
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=1, sender_nickname="小鹿", args=["10-24~10-26"], reply_segments=AsyncMock(),
                          reply=AsyncMock())
    assert await plugin.cmd_deer(ctx) is None
    assert ctx.reply_segments.await_count == 1 and ctx.reply.await_count == 1
    assert ctx.reply.call_args.args[0].startswith("补记 3 天：10-24 鹿 -")
    assert (await game.calendar_data(1, date(2026, 10, 26), 2026, 10, "鹿历"))["backfills_used"] == 3


async def test_multi_day_backfill_reports_skipped_days_in_the_same_message(deer_db, monkeypatch):
    monkeypatch.setattr(module, "render_calendar", lambda *args, **kwargs: b"image")
    await game.calendar_data(1, date(2026, 10, 28), 2026, 10, "鹿")
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=1, sender_nickname="小鹿", args=["10-26", "10-27", "今天"],
                          reply_segments=AsyncMock(), reply=AsyncMock())
    assert await plugin.cmd_guard(ctx) is None
    assert ctx.reply_segments.await_count == 1 and ctx.reply.await_count == 1
    caption = ctx.reply.call_args.args[0]
    assert caption.startswith("补记 2 天：10-26 戒鹿 +")
    assert "未补：10-28（今天已经盖了小鹿章" in caption
    assert (await game.calendar_data(1, date(2026, 10, 28), 2026, 10, "鹿历"))["records"][28] == "撸"


async def test_over_long_backfill_range_is_rejected(deer_db, monkeypatch):
    plugin = DeerCalendarPlugin(None, None)
    ctx = SimpleNamespace(user_id=1, sender_nickname="小鹿", args=["10-20~10-28"], reply_segments=AsyncMock(),
                          reply=AsyncMock())
    notices = []
    original = module.render_notice

    def notice(title, body, hint=""):
        notices.append(body)
        return original(title, body, hint)

    monkeypatch.setattr(module, "render_notice", notice)
    assert await plugin.cmd_deer(ctx) is None
    assert "一次最多补记 7 天" in notices[-1]
    assert (await game.calendar_data(1, date(2026, 10, 27), 2026, 10, "鹿历"))["records"] == {}


@pytest.mark.parametrize("today, token, expected", [
    (date(2026, 10, 28), "昨天", date(2026, 10, 27)),
    (date(2026, 10, 28), "3天前", date(2026, 10, 25)),
    (date(2026, 10, 28), "10-26", date(2026, 10, 26)),
    (date(2026, 10, 28), "2026-10-24", date(2026, 10, 24)),
    (date(2027, 1, 1), "12-31", date(2026, 12, 31)),
])
def test_single_day_tokens_follow_the_shanghai_calendar(today, token, expected):
    assert DeerCalendarPlugin._day(token, today) == expected


def test_short_dates_never_roll_forward_into_the_future():
    with pytest.raises(ValueError, match="未来"):
        DeerCalendarPlugin._day("12-31", date(2026, 10, 28))
    with pytest.raises(ValueError, match="日期不存在"):
        DeerCalendarPlugin._day("2-30", date(2026, 10, 28))
    with pytest.raises(ValueError, match="鹿 / 戒鹿"):
        DeerCalendarPlugin._day("明天", date(2026, 10, 28))


def test_multiple_day_tokens_are_deduped_and_sorted():
    assert DeerCalendarPlugin._days("昨天，前天 3天前 10-26", date(2026, 10, 28)) == [
        date(2026, 10, 25), date(2026, 10, 26), date(2026, 10, 27)]
