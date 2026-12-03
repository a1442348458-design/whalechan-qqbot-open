"""私聊兼容：真实消息分发、跑团隔离、收藏授权和群报表权限。"""

import asyncio
import json
from contextlib import suppress
from time import monotonic
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.modules.message.websocket.message import GroupMessage, MessageSegment, PrivateMessage, Sender
from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import (
    AiToolContext,
    CommandContext,
    PluginContext,
    PluginMeta,
    QQPlugin,
    get_ai_tool_context,
    reset_ai_tool_context,
    set_ai_tool_context,
)
from app.modules.qqbot.core.service import QqBotService
from app.modules.qqbot.trpg.service import TrpgStore
from qq_plugins.ai_emoji_collect.plugin import AiEmojiCollectPlugin, is_collection_request
from qq_plugins.group_report.plugin import GroupReportPlugin
from qq_plugins.trpg.plugin import TrpgPlugin


def message(text="", *, group=None, user=111):
    values = {"message_id": 10, "time": 1000, "user_id": user, "self_id": 999, "raw_message": text,
                  "message": [MessageSegment("text", {"text": text})], "sender": Sender(user, "测试用户")}
    return GroupMessage(**values, group_id=group) if group is not None else PrivateMessage(**values)


@pytest.fixture
def bot(monkeypatch):
    service = QqBotService()
    service._started = True
    service._message_service = SimpleNamespace(send_text=AsyncMock(), send_segments=AsyncMock(), send_forward=AsyncMock())
    service._handle_ai_chat = AsyncMock()
    service.join_review.try_handle_command = AsyncMock(return_value=None)
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    return service


def plugin(kind, bot, tmp_path):
    names = {TrpgPlugin: "trpg", AiEmojiCollectPlugin: "ai_emoji_collect", GroupReportPlugin: "group_report"}
    name = names[kind]
    return kind(PluginMeta(name=name), PluginContext(host=bot, plugin_dir=tmp_path, plugin_name=name))


async def inject(bot, *, group=None, text="我打开门", user=111):
    frame = {"post_type": "message", "message_type": "group" if group else "private", "sub_type": "normal" if group else "friend",
                 "message_id": 10, "time": 1000, "user_id": user, "self_id": 999, "raw_message": text,
                 "sender": {"user_id": user, "nickname": "测试用户"}, "message": [{"type": "text", "data": {"text": text}}]}
    if group:
        frame["group_id"] = group
    transport = MessageWebSocketService()
    transport.dispatcher.register(frame["message_type"], bot._on_message)
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(frame))
        await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


@pytest.mark.parametrize("mode", ["private", "group", "no_session", "blocked", "disabled", "error"])
async def test_trpg_frame_routing(bot, tmp_path, monkeypatch, mode):
    trpg = plugin(TrpgPlugin, bot, tmp_path)
    session = SimpleNamespace(id=1, owner_user_id=111, world_state='{"pending_msg_id": 55}')
    lookup = AsyncMock(return_value=None if mode == "no_session" else session)
    monkeypatch.setattr(TrpgStore, "get_active_session", lookup)
    trpg._auto_join = AsyncMock(return_value=None)
    contexts = []

    async def turn(ctx, *args, **kwargs):
        contexts.append(get_ai_tool_context())
        if mode == "error":
            raise RuntimeError("fake DM failure")
    trpg._dm_turn = AsyncMock(side_effect=turn)
    ordinary = QQPlugin(PluginMeta(name="ordinary"), PluginContext(host=bot, plugin_dir=tmp_path, plugin_name="ordinary"))
    ordinary.on_fallback = AsyncMock(return_value=False)
    loaded = [SimpleNamespace(enabled=mode != "disabled", meta=trpg.meta, instance=trpg),
              SimpleNamespace(enabled=True, meta=PluginMeta(name="ordinary"), instance=ordinary)]
    monkeypatch.setattr(bot.plugins, "list_plugins", lambda: loaded)
    if mode == "blocked":
        AccessService.instance()._plugin_scope["trpg"] = ("blacklist", set(), {111})
    await inject(bot, group=111 if mode == "group" else None)
    if mode in {"private", "error"}:
        lookup.assert_awaited_once_with(-111)
        assert contexts[0].conversation_key == "private:111"
    if mode == "private":
        trpg._dm_turn.assert_awaited_once()
        bot._handle_ai_chat.assert_not_awaited()
    else:
        bot._handle_ai_chat.assert_awaited_once()
    if mode not in {"group"}:
        ordinary.on_fallback.assert_not_awaited()
    if mode in {"group", "no_session", "blocked", "disabled"}:
        trpg._dm_turn.assert_not_awaited()
    assert get_ai_tool_context() is None


async def test_private_trpg_commands_and_tools_use_separate_session(bot, tmp_path, monkeypatch):
    trpg = plugin(TrpgPlugin, bot, tmp_path)
    assert trpg._session_key(CommandContext(plugin_name="test", host=bot, message=message(group=111), command="", args=[], args_text="")) == 111
    lookup = AsyncMock(return_value=SimpleNamespace(id=7, scenario_id=1, world_state="{}", current_scene="森林"))
    monkeypatch.setattr(TrpgStore, "get_active_session", lookup)
    monkeypatch.setattr(TrpgStore, "get_scenario", AsyncMock(return_value=SimpleNamespace(name="冒险", system="custom")))
    monkeypatch.setattr(TrpgStore, "get_character", AsyncMock(return_value=SimpleNamespace(id=8, name="勇者")))
    monkeypatch.setattr(TrpgStore, "get_latest_library_character", AsyncMock(return_value=None))
    monkeypatch.setattr(TrpgStore, "update_session", AsyncMock())
    monkeypatch.setattr(TrpgStore, "upsert_library_character", AsyncMock())
    monkeypatch.setattr(TrpgStore, "update_character", AsyncMock())
    trpg._format_char_card = lambda char: char.name
    trpg._add_player = AsyncMock()
    ctx = CommandContext(plugin_name="test", host=bot, message=message(), command="建卡", args=["勇者", "custom"], args_text="勇者 custom")
    await trpg.cmd_create_char(ctx)
    assert "勇者" in await trpg.cmd_char(ctx)
    await trpg.cmd_resume(ctx)
    await trpg.cmd_join(ctx)
    for call in lookup.await_args_list:
        assert call.args == (-111,)
    token = set_ai_tool_context(AiToolContext(host=bot, message=message(), conversation_key="private:111"))
    try:
        assert "已更新" in await trpg.tool_update_scene("城堡")
        assert "已记住" in await trpg.tool_add_memory("发现密门")
        assert "已更新" in await trpg.tool_update_npc("卫兵", "友善")
        assert "已记录" in await trpg.tool_add_clue("脚印")
        assert "已设置" in await trpg.tool_set_flag("门", "打开")
    finally:
        reset_ai_tool_context(token)
    lookup.assert_awaited_with(-111)
    trpg._end_session = AsyncMock()
    await trpg.cmd_end(ctx)
    trpg._end_session.assert_awaited_once_with(ctx, -111)


async def test_private_trpg_start_does_not_collide_with_group(bot, tmp_path, monkeypatch):
    trpg = plugin(TrpgPlugin, bot, tmp_path)
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(TrpgStore, "get_active_session", lookup)
    monkeypatch.setattr(TrpgStore, "get_scenario_by_name", AsyncMock(return_value=SimpleNamespace(id=2, name="冒险", system="custom")))
    start = AsyncMock(return_value=SimpleNamespace(id=7))
    monkeypatch.setattr(TrpgStore, "start_session", start)
    trpg._add_player = AsyncMock()
    trpg._ensure_character = AsyncMock(return_value="勇者")
    trpg._format_char = str
    trpg._generate_opening = AsyncMock(return_value="开场")
    trpg._with_suggestions = AsyncMock(return_value="开场")
    trpg._set_pending = AsyncMock()
    ctx = CommandContext(plugin_name="test", host=bot, message=message(), command="跑团", args=["冒险"], args_text="冒险")
    await trpg.cmd_run(ctx)
    start.assert_awaited_once_with(-111, 2, 111)
    bot._message_service.send_text.assert_awaited_once()
    assert bot._message_service.send_text.await_args.kwargs["user_id"] == 111
    assert bot._message_service.send_text.await_args.kwargs["group_id"] is None


@pytest.mark.parametrize("text,allowed", [("收藏这个表情包", True), ("保存一下", True), ("不要收藏这个表情包", False), ("怎么实现收藏表情包", False), ("这图很好看", False)])
async def test_private_emoji_authorization(bot, tmp_path, text, allowed):
    msg = message(text)
    assert is_collection_request(msg) is allowed
    assert not is_collection_request(message(text, group=100))
    collector = plugin(AiEmojiCollectPlugin, bot, tmp_path)
    msg.message.append(MessageSegment("image", {"url": "https://gchat.qpic.cn/test.png"}))
    ctx = AiToolContext(host=bot, message=msg, conversation_key="private:111")
    await collector.on_message(ctx)
    assert bool(await collector._authorized_candidates(ctx)) is allowed
    other = AiToolContext(host=bot, message=message("收藏这个表情包", user=222), conversation_key="private:222")
    assert await collector._authorized_candidates(other) == []


@pytest.mark.parametrize("mode", ["allowed", "nonmember", "not_joined", "blocked", "error", "missing"])
async def test_private_group_report_checks_access_before_cache(bot, tmp_path, monkeypatch, mode):
    report = plugin(GroupReportPlugin, bot, tmp_path)
    report._report_cache["100:1"] = (monotonic(), b"cached-image")
    bot.get_group_list = AsyncMock(return_value=[] if mode == "not_joined" else [{"group_id": 100}])
    bot.get_group_member_nickname = AsyncMock(return_value="" if mode == "nonmember" else "用户")
    if mode == "error":
        bot.get_group_member_nickname.side_effect = RuntimeError("lookup failed")
    if mode == "blocked":
        AccessService.instance()._global_block_groups.add(100)
    ctx = CommandContext(plugin_name="test", host=bot, message=message(), command="日报", args=["100"], args_text="" if mode == "missing" else "100")
    result = await report.cmd_daily(ctx)
    if mode == "allowed":
        assert result is None
        bot._message_service.send_segments.assert_awaited_once()
        assert bot._message_service.send_segments.await_args.kwargs["user_id"] == 111
    else:
        assert result
        bot._message_service.send_segments.assert_not_awaited()

@pytest.mark.parametrize("name", ["weather", "tarot", "fake_message", "ai_emoji", "petpet", "pictures", "steam", "subscription"])
async def test_existing_plugins_reply_to_private_user(bot, tmp_path, monkeypatch, name):
    """调用真实插件命令/关键词；仅替换外部取数和图片生成，不连外网。"""
    from collections import OrderedDict, deque
    from importlib import import_module

    from PIL import Image

    from app.modules.qqbot.core.base import QQPlugin, collect_command_methods

    module = import_module(f"qq_plugins.{name}.plugin")
    kind = next(value for value in vars(module).values() if isinstance(value, type) and issubclass(value, QQPlugin) and value is not QQPlugin)
    instance = kind(PluginMeta(name=name), PluginContext(host=bot, plugin_dir=tmp_path, plugin_name=name))
    if name == "weather":
        instance._query = AsyncMock(return_value="晴，20°C")
        text = "#天气 北京"
    elif name == "tarot":
        instance._cards = [{"name": "愚者", "upright": {"meaning": "开始"}, "reversed": {"meaning": "谨慎"}}]
        instance._compose = lambda *args: b"tarot-image"
        text = "#塔罗 今天运势"
    elif name == "fake_message":
        instance._query_qq_name = AsyncMock(return_value="小明")
        text = "#伪造 123456 你好 | 654321 晚安"
    elif name == "ai_emoji":
        (tmp_path / "images").mkdir()
        (tmp_path / "images" / "smile.png").write_bytes(b"emoji-image")
        instance._load_emojis = lambda: [{"file": "smile.png", "meaning": "笑"}]
        text = "#表情包 笑"
    elif name == "petpet":
        instance._templates = {"petpet": {"avatar": [{"type": "TO"}]}}
        instance._alias_index = {"摸头": "petpet"}
        instance._fetch_avatar = AsyncMock(return_value=Image.new("RGBA", (16, 16)))
        instance._render = lambda *args: b"petpet-image"
        text = "摸头 222"
    elif name == "pictures":
        instance._cooldowns, instance._recent, instance._downloads = OrderedDict(), deque(maxlen=30), asyncio.Semaphore(2)
        instance._search = AsyncMock(return_value=[{"id": "1", "path": "unused", "title": "插画", "author": "画师", "source": "https://example.com"}])
        instance._image = AsyncMock(return_value=b"picture-image")
        text = "#我要图图"
    elif name == "steam":
        service = SimpleNamespace(search=AsyncMock(return_value=[{"appid": 1, "name": "游戏"}]), quote=AsyncMock(return_value={}), quote_text=lambda value: "价格：10元")
        monkeypatch.setattr(module.SteamService, "instance", lambda: service)
        text = "#查价 游戏"
    else:
        service = SimpleNamespace(count_user_subscriptions=AsyncMock(return_value=0), create_subscription=AsyncMock(return_value=SimpleNamespace(id=1)))
        monkeypatch.setattr(module.SubscriptionService, "instance", lambda: service)
        monkeypatch.setattr(QqBotService, "_instance", bot)
        text = "#订阅 每天08:00 天气 北京"
    loaded = SimpleNamespace(meta=instance.meta, instance=instance)
    commands = collect_command_methods(instance)
    monkeypatch.setattr(bot.plugins, "list_plugins", lambda: [])
    monkeypatch.setattr(bot.plugins, "find_command", lambda word: (loaded, commands[word]) if word in commands else ((loaded, AsyncMock()) if word == "天气" and name == "subscription" else None))
    if name == "petpet":
        monkeypatch.setattr(bot.plugins, "find_keyword", lambda word: (loaded, word) if word == "摸头" else None)
    await inject(bot, text=text)
    transport = bot._message_service
    sent = transport.send_text.await_args_list + transport.send_segments.await_args_list + transport.send_forward.await_args_list
    assert sent, name
    for call in sent:
        assert call.kwargs["user_id"] == 111
        assert call.kwargs["group_id"] is None
    bot._handle_ai_chat.assert_not_awaited()
    if name == "subscription":
        data = service.create_subscription.await_args.args[0]
        assert data.target_type == "private" and data.target_id == 111

async def test_private_collection_tool_saves_only_explicit_requested_image(bot, tmp_path):
    collector = plugin(AiEmojiCollectPlugin, bot, tmp_path)
    msg = message("收藏这个表情包")
    msg.message.append(MessageSegment("image", {"url": "https://gchat.qpic.cn/test.png"}))
    ctx = AiToolContext(host=bot, message=msg, conversation_key="private:111")
    await collector.on_message(ctx)
    bot.get_ai_runtime_config = AsyncMock(return_value={})
    collector._save = AsyncMock(return_value=({"status": "ready", "meaning": "开心", "image_md5": "a" * 32}, False))
    token = set_ai_tool_context(ctx)
    try:
        result = await collector.collect_emoji()
    finally:
        reset_ai_tool_context(token)
    assert "已收藏" in result
    saved = collector._save.await_args.args[0]
    assert saved["group_id"] is None and saved["user_id"] == 111
    assert bot._message_service.send_text.await_args.kwargs["user_id"] == 111
