"""命令 / 关键词的实际回复由框架统一进入后续聊天上下文。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.modules.message.websocket.message import GroupMessage, MessageSegment, PrivateMessage, Sender
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.ai_chat import QqBotAiChat
from app.modules.qqbot.core.service import QqBotService


def message(text, *, group=100, user=111, mention=False):
    values = {"message_id": 1, "time": 1000, "user_id": user, "self_id": 999, "raw_message": text,
              "message": [MessageSegment("text", {"text": text})], "sender": Sender(user, "测试用户")}
    if mention:
        values["message"].append(MessageSegment("at", {"qq": "999"}))
    return GroupMessage(**values, group_id=group) if group is not None else PrivateMessage(**values)


@pytest.fixture
def bot(monkeypatch):
    service = QqBotService()
    service._started = True
    service._message_service = SimpleNamespace(send_text=AsyncMock(), send_segments=AsyncMock(), send_forward=AsyncMock())
    service.get_ai_runtime_config = AsyncMock(return_value={"enabled": True, "context_message_count": 0})
    service.ai.chat = AsyncMock(return_value="接着聊")
    service.join_review.try_handle_command = AsyncMock(return_value=None)
    monkeypatch.setattr(service.plugins, "list_plugins", lambda: [])
    monkeypatch.setattr(service.plugins, "find_keyword", lambda word: None)
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    return service


def register(bot, monkeypatch, handler, *, keyword=False):
    plugin = SimpleNamespace(meta=SimpleNamespace(name="example"), instance=SimpleNamespace(on_keyword=handler))
    monkeypatch.setattr(bot.plugins, "find_command", lambda name: (plugin, handler) if name == "测试" else None)
    if keyword:
        monkeypatch.setattr(bot.plugins, "find_keyword", lambda word: (plugin, "测试") if word == "测试" else None)


@pytest.mark.parametrize("group", [100, None])
async def test_command_result_is_in_next_ai_prompt_even_when_chat_background_disabled(bot, monkeypatch, group):
    handler = AsyncMock(return_value="北京今天晴，20℃")
    register(bot, monkeypatch, handler)
    await bot._on_message(message("#测试 北京", group=group))
    bot.ai.chat.assert_not_awaited()
    await bot._on_message(message("那出门需要带伞吗？", group=group, mention=True))
    prompt = bot.ai.chat.await_args.args[0]
    assert "#测试 北京" in prompt and "北京今天晴，20℃" in prompt
    assert "测试用户(111)" in prompt and "再次请求同一功能时，按本轮新请求处理" in prompt
    handler.assert_awaited_once()


def test_tool_use_guidance_applies_to_custom_persona():
    prompt = QqBotAiChat._resolve_persona({"system_prompt": "今天只想摸鱼。"})
    assert prompt.startswith("今天只想摸鱼。")
    assert "即使上一轮内容相同或已经成功，也按本轮请求实际执行" in prompt
    assert "人格中的摸鱼、犯困、吃饭只影响聊天语气" in prompt


async def test_self_sent_media_and_forward_replies_are_summarized_without_binary(bot, monkeypatch):
    async def handler(ctx):
        await ctx.reply("开始制作")
        await ctx.reply_segments([{"type": "image", "data": {"file": "base64://SECRET_BINARY"}}])
        await ctx.reply_forward([{"type": "node", "data": {
            "content": [{"type": "text", "data": {"text": "抽到太阳牌"}}],
        }}])

    register(bot, monkeypatch, handler)
    await bot._on_message(message("#测试 抽牌"))
    await bot._on_message(message("刚才是什么意思", mention=True))
    prompt = bot.ai.chat.await_args.args[0]
    assert "开始制作" in prompt and "抽到太阳牌" in prompt
    assert "已发送图片，内容未解析" in prompt and "合并转发聊天记录" in prompt
    assert "SECRET_BINARY" not in prompt and "base64://" not in prompt


async def test_keyword_uses_same_framework_capture(bot, monkeypatch):
    register(bot, monkeypatch, AsyncMock(return_value="已生成膜拜表情"), keyword=True)
    await bot._on_message(message("测试 膜拜"))
    await bot._on_message(message("再说说这个表情", mention=True))
    assert "已生成膜拜表情" in bot.ai.chat.await_args.args[0]


async def test_denied_commands_do_not_create_successful_usage_records(bot, monkeypatch):
    handler = AsyncMock(return_value="不应执行")
    register(bot, monkeypatch, handler)
    monkeypatch.setattr(AccessService.instance(), "check_plugin_allowed", lambda *args, **kwargs: False)
    await bot._on_message(message("#测试"))
    assert not bot._command_history.format_recent("group:100", limit=10)
    handler.assert_not_awaited()


async def test_command_errors_and_send_failures_are_not_reported_as_success(bot, monkeypatch):
    register(bot, monkeypatch, AsyncMock(side_effect=RuntimeError("private stack detail")))
    await bot._on_message(message("#测试"))
    prompt = bot._compose_prompt("group:100", "刚才失败了吗", {}, speaker="用户")
    assert "执行异常" in prompt and "执行出错" in prompt and "private stack detail" not in prompt
    register(bot, monkeypatch, AsyncMock(return_value="未送达的结果"))
    bot._message_service.send_text.side_effect = RuntimeError("transport unavailable")
    with pytest.raises(RuntimeError):
        await bot._handle_command(message("#测试", group=200), "#测试")
    record = bot._command_history.format_recent("group:200", limit=10)
    assert "发送失败" in record and "未送达的结果" not in record


async def test_concurrent_calls_and_private_side_messages_stay_isolated(bot, monkeypatch):
    async def handler(ctx):
        await asyncio.sleep(0)
        await ctx.host.send_text("私聊秘密", user_id=ctx.user_id)
        await ctx.reply(f"群{ctx.group_id}自己的结果")

    register(bot, monkeypatch, handler)
    await asyncio.gather(*(bot._handle_command(message("#测试", group=n), "#测试") for n in (100, 200)))
    for group, other in ((100, 200), (200, 100)):
        prompt = bot._compose_prompt(f"group:{group}", "继续", {}, speaker="用户")
        assert f"群{group}自己的结果" in prompt and f"群{other}自己的结果" not in prompt
        assert "私聊秘密" not in prompt
    assert "近期功能调用" not in bot._compose_prompt("private:111", "继续", {}, speaker="用户")
    await bot.send_text("命令之后的普通消息", group_id=100)
    assert "命令之后的普通消息" not in bot._command_history.format_recent("group:100", limit=10)


async def test_command_context_is_bounded(bot, monkeypatch):
    register(bot, monkeypatch, AsyncMock(return_value="长" * 10000))
    for index in range(25):
        await bot._handle_command(message(f"#测试 {index}"), f"#测试 {index}")
    history = bot._command_history.format_recent("group:100", limit=100)
    assert "请求：#测试 0；" not in history
    assert "请求：#测试 24；" in history
    assert len(history) < 65000


async def test_final_result_survives_long_progress_receipts(bot, monkeypatch):
    async def handler(ctx):
        await ctx.reply("进度" * 2000)
        return "最终结果：制作完成"

    register(bot, monkeypatch, handler)
    await bot._handle_command(message("#测试"), "#测试")
    assert "最终结果：制作完成" in bot._compose_prompt("group:100", "继续", {}, speaker="用户")


@pytest.mark.parametrize("command", ["#clear", "#清除"])
async def test_clear_command_via_message_handler_clears_only_current_group(bot, command):
    from langgraph.checkpoint.base import empty_checkpoint

    for key in ("group:100", "group:200", "private:111"):
        bot._history.append(key, nickname="用户", user_id=111, text="旧聊天内容")
        bot._command_history.append(key, nickname="用户", user_id=111, text="旧插件调用")
        bot.ai._touch_thread(key)
        bot.ai._checkpointer.put({"configurable": {"thread_id": key, "checkpoint_ns": ""}}, empty_checkpoint(), {}, {})
    bot._pending_mentions[(999, 100, 111)] = [(0, message("旧附件"))]
    bot._pending_mentions[(999, 200, 111)] = [(0, message("其他群附件", group=200))]
    await bot._on_message(message(command))
    assert not bot._history.format_recent("group:100", limit=10)
    assert not bot._command_history.format_recent("group:100", limit=10)
    assert "group:100" not in bot.ai._threads
    assert bot.ai._checkpointer.get({"configurable": {"thread_id": "group:100"}}) is None
    assert (999, 100, 111) not in bot._pending_mentions
    assert (999, 200, 111) in bot._pending_mentions
    for key in ("group:200", "private:111"):
        assert "旧聊天内容" in bot._history.format_recent(key, limit=10)
        assert "旧插件调用" in bot._command_history.format_recent(key, limit=10)
        assert key in bot.ai._threads
        assert bot.ai._checkpointer.get({"configurable": {"thread_id": key}}) is not None
    bot.ai.chat.assert_not_awaited()
    await bot._on_message(message("重新聊", mention=True))
    prompt = bot.ai.chat.await_args.args[0]
    assert "旧聊天内容" not in prompt and "旧插件调用" not in prompt


async def test_clear_rejects_private_chat_and_target_arguments(bot):
    bot._history.append("group:100", nickname="用户", user_id=111, text="保留内容")
    await bot._on_message(message("#clear", group=None))
    await bot._on_message(message("#clear 200"))
    assert "保留内容" in bot._history.format_recent("group:100", limit=10)
    assert "请在" in bot._message_service.send_text.await_args_list[0].args[0]
    assert "用法" in bot._message_service.send_text.await_args_list[1].args[0]
    bot.ai.chat.assert_not_awaited()
