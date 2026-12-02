"""随机群友表情：真实渲染，历史与头像使用离线数据。"""

import io
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.modules.qqbot.core.base import reset_ai_tool_context, set_ai_tool_context
from app.modules.qqbot.petpet.service import renderer
from qq_plugins.petpet import plugin as module


def context(history):
    return SimpleNamespace(
        is_group=True, group_id=123, group_name="测试群", user_id=111,
        sender_nickname="发起者", command="随机pet", args=[],
        message=SimpleNamespace(self_id=999, message=[]),
        host=SimpleNamespace(fetch_group_msg_history=AsyncMock(return_value=history)),
        reply=AsyncMock(), reply_segments=AsyncMock(),
    )


@pytest.mark.parametrize("entry", ["command", "keyword", "ai"])
async def test_random_active_deduplicates_filters_and_renders(entry, monkeypatch):
    plugin = renderer()
    now = 1800000000
    monkeypatch.setattr(module.time, "time", lambda: now)
    ctx = context([
        {"user_id": 222, "time": now - 100, "sender": {"card": "群友"}},
        {"user_id": "222", "time": now - 10, "sender": {"card": "群友"}},
        {"user_id": 333, "time": now - 20},
        {"user_id": 999, "time": now - 1},
        {"user_id": 444, "time": now - 86401},
        {"user_id": 555, "time": now + 60},
        {"user_id": 666, "time": now, "group_id": 456},
        {"user_id": "invalid", "time": now},
    ])
    choices = []

    def choose(pool):
        choices.append(pool)
        return 222 if isinstance(pool[0], int) else "petpet"

    monkeypatch.setattr(module.random, "choice", choose)
    plugin._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (100, 100), "blue"))
    images = []
    plugin._reply_image = AsyncMock(side_effect=lambda ctx, data: images.append(data))
    if entry == "ai":
        token = set_ai_tool_context(ctx)
        try:
            assert "已发送" in await plugin.tool_random_active()
        finally:
            reset_ai_tool_context(token)
        result = None
    elif entry == "keyword":
        assert "随机pet" in plugin.get_keywords()
        result = await plugin.on_keyword(ctx)
    else:
        result = await plugin.cmd_random_active(ctx)
    assert set(choices[0]) == {222, 333} and len(choices[0]) == 2
    assert "petpet" in choices[1]
    assert all(plugin._templates[key].get("avatar") and not plugin._templates[key].get("textOnly")
               and plugin._templates[key].get("inRandomList", True) for key in choices[1])
    assert result is None
    ctx.reply.assert_not_awaited()
    ctx.host.fetch_group_msg_history.assert_awaited_once_with(123, count=100)
    plugin._fetch_avatar.assert_awaited_once_with(222)
    image = Image.open(io.BytesIO(images[0]))
    assert image.format == "GIF" and image.n_frames > 1
    assert not plugin._random_groups


@pytest.mark.parametrize("failure", ["private", "empty", "history", "avatar", "busy", "templates"])
async def test_random_active_failure_never_uses_arbitrary_target(failure):
    plugin = renderer()
    ctx = context([{"user_id": 222, "time": module.time.time()}])
    plugin._fetch_avatar = AsyncMock(side_effect=RuntimeError("offline"))
    if failure == "private":
        ctx.is_group = False
    elif failure == "empty":
        ctx.host.fetch_group_msg_history.return_value = []
    elif failure == "history":
        ctx.host.fetch_group_msg_history.side_effect = RuntimeError("offline")
    elif failure == "busy":
        plugin._random_groups.add(ctx.group_id)
    elif failure == "templates":
        plugin._templates = {"text": {"textOnly": True}}
    result = await plugin.cmd_random_active(ctx)
    assert any(word in result for word in ["只能", "没有", "失败", "正在制作"])
    ctx.reply_segments.assert_not_awaited()
    assert bool(plugin._random_groups) == (failure == "busy")
    if failure != "avatar":
        plugin._fetch_avatar.assert_not_awaited()
