"""我要图图：默认张数为 3，用户明确指定时才按指定数量。"""

import inspect
from types import SimpleNamespace

from qq_plugins.pictures.plugin import DEFAULT_PICTURES, PicturesPlugin


def _plugin():
    plugin = object.__new__(PicturesPlugin)
    captured = {}

    async def fake_send(ctx, query, style, count, secret=0):
        captured.update(query=query, style=style, count=count, secret=secret)
        return None

    plugin._send = fake_send
    return plugin, captured


def test_default_constant_and_signature():
    assert DEFAULT_PICTURES == 3
    assert inspect.signature(PicturesPlugin.search_pictures).parameters["count"].default == DEFAULT_PICTURES


async def test_command_defaults_to_three():
    plugin, captured = _plugin()
    ctx = SimpleNamespace(args=["银发"], message=SimpleNamespace(plain_text="我要图图 银发"))
    await plugin._from_command(ctx)
    assert captured["count"] == 3
    assert captured["query"] == "银发"


async def test_command_keeps_explicit_count():
    plugin, captured = _plugin()
    ctx = SimpleNamespace(args=["2", "银发"], message=SimpleNamespace(plain_text="我要图图 2 银发"))
    await plugin._from_command(ctx)
    assert captured["count"] == 2


async def test_ai_tool_bumps_conservative_one(monkeypatch):
    plugin, captured = _plugin()
    monkeypatch.setattr(
        "qq_plugins.pictures.plugin.get_ai_tool_context",
        lambda: SimpleNamespace(message=SimpleNamespace(plain_text="来点图图")),
    )
    await plugin.search_pictures(query="", count=1)
    assert captured["count"] == 3


async def test_ai_tool_does_not_override_when_count_mentioned(monkeypatch):
    plugin, captured = _plugin()
    monkeypatch.setattr(
        "qq_plugins.pictures.plugin.get_ai_tool_context",
        lambda: SimpleNamespace(message=SimpleNamespace(plain_text="来两张图图")),
    )
    await plugin.search_pictures(query="", count=1)
    assert captured["count"] == 1
