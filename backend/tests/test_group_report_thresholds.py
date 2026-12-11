"""自动推送门槛必须早于缓存发送、AI 点评与绘图；手动命令及 AI 工具不限条数。"""

from collections import Counter
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from qq_plugins.group_report.plugin import GroupReportPlugin


@pytest.mark.parametrize(("days", "count", "automatic", "cached", "send"), [
    (1, 0, True, False, False), (1, 19, True, False, False), (1, 20, True, False, False),
    (1, 21, True, False, True), (7, 49, True, False, False), (7, 50, True, False, False),
    (7, 51, True, False, True), (1, 1, False, False, True), (7, 1, False, False, True),
    (1, 20, True, True, False), (7, 50, True, True, False),
    (1, 21, True, True, True), (7, 51, True, True, True), (1, 1, False, True, True),
])
async def test_automatic_threshold_and_manual_exception(days, count, automatic, cached, send):
    plugin = GroupReportPlugin(None, SimpleNamespace(plugin_dir=Path(".")))
    plugin._collect_window = AsyncMock(return_value=[{}] * count)
    plugin._aggregate = Mock(return_value={"texts": [], "total": count, "users": 1})
    plugin._word_freq = Mock(return_value=Counter())
    plugin._ai_comment = AsyncMock(return_value="点评")
    plugin._render = Mock(return_value=b"report")
    if cached:
        plugin._report_cache[f"100:{days}"] = (monotonic(), b"cached")
    ctx = SimpleNamespace(
        is_group=True, group_id=100, message=SimpleNamespace(message_id=0 if automatic else 123),
        reply=AsyncMock(), reply_segments=AsyncMock(),
    )
    result = await plugin._build_and_send(ctx, days=days)
    assert ctx.reply_segments.await_count == int(send)
    assert plugin._render.call_count == int(send and not cached)
    assert plugin._ai_comment.await_count == int(send and not cached)
    assert not plugin._generating
    if automatic:
        ctx.reply.assert_not_awaited()
        plugin._collect_window.assert_awaited_once()
        if not send:
            assert result == ""
