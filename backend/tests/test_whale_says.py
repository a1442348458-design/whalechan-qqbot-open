"""鲸鱼说：文字边界、独立工具与 petpet 填字入口，不发送真实消息。"""

import asyncio
import base64
import io
import json
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image, ImageChops

from app.modules.qqbot.core.base import reset_ai_tool_context, set_ai_tool_context
from app.modules.qqbot.core.text_box import draw_text_box
from app.modules.qqbot.petpet.service import renderer
from qq_plugins.whale_says.plugin import WhaleSaysPlugin, _font_path

PLUGIN_DIR = Path(__file__).resolve().parents[1] / "qq_plugins" / "whale_says"


@pytest.mark.parametrize(
    "text",
    ["呵。", "你要不要听听自己在说什么", "啊" * 500, "Hello 123 " * 25, "第一句\n第二句\n第三句"],
    ids=["short", "chinese", "max-length", "mixed", "multiline"],
)
def test_text_stays_inside_safe_box(text):
    frame = Image.new("RGBA", (1080, 1080), "white")
    before = frame.copy()
    draw_text_box(frame, text, [125, 155, 420, 205], _font_path(PLUGIN_DIR / "data"), 76, "#25264f")
    bounds = ImageChops.difference(frame.convert("RGB"), before.convert("RGB")).getbbox()
    assert bounds is not None
    assert bounds[0] >= 125 and bounds[1] >= 155 and bounds[2] <= 545 and bounds[3] <= 360


def test_unfit_text_is_rejected():
    frame = Image.new("RGBA", (1080, 1080))
    for text in ["啊" * 501, "啊\n" * 200]:
        with pytest.raises(ValueError):
            draw_text_box(frame, text, [125, 155, 420, 205], _font_path(PLUGIN_DIR / "data"), 76, "#25264f")


def test_real_template_keeps_illustration_and_matches_petpet():
    text = "你要不要听听\n自己在说什么 123"
    plugin = WhaleSaysPlugin(None, SimpleNamespace(plugin_dir=PLUGIN_DIR))
    result = Image.open(io.BytesIO(plugin.render(text))).convert("RGB")
    with Image.open(PLUGIN_DIR / "data" / "blank.png") as source:
        bounds = ImageChops.difference(result, source.convert("RGB")).getbbox()
    assert bounds and bounds[0] >= 145 and bounds[1] >= 180 and bounds[2] <= 633 and bounds[3] <= 418
    petpet = renderer()
    dummy = Image.new("RGBA", (1, 1))
    other = Image.open(io.BytesIO(petpet._render("whale_says", dummy, dummy, [text], {}))).convert("RGB")
    assert ImageChops.difference(result, other).getbbox() is None


@pytest.mark.asyncio
async def test_independent_tool_sends_png_and_handles_invalid_text():
    plugin = WhaleSaysPlugin(None, SimpleNamespace(plugin_dir=PLUGIN_DIR))
    assert "只能在 QQ" in await plugin.tool_say("测试")
    ctx = SimpleNamespace(reply_segments=AsyncMock())
    token = set_ai_tool_context(ctx)
    try:
        assert "请提供" in await plugin.tool_say(" ")
        assert "过长" in await plugin.tool_say("啊" * 501)
        ctx.reply_segments.assert_not_awaited()
        assert "已发送" in await plugin.tool_say("你要不要听听自己在说什么")
    finally:
        reset_ai_tool_context(token)
    payload = ctx.reply_segments.await_args.args[0][0]["data"]["file"]
    assert Image.open(io.BytesIO(base64.b64decode(payload.removeprefix("base64://")))).format == "PNG"


@pytest.mark.asyncio
async def test_independent_keyword_without_hash():
    plugin = WhaleSaysPlugin(None, SimpleNamespace(plugin_dir=PLUGIN_DIR))
    assert "鲸鱼说" in plugin.get_keywords()
    ctx = SimpleNamespace(args_text="你要不要听听自己在说什么", reply_segments=AsyncMock())
    assert await plugin.on_keyword(ctx) is None
    ctx.reply_segments.assert_awaited_once()


@pytest.mark.asyncio
async def test_petpet_text_only_preserves_numbers_and_does_not_fetch_avatar():
    plugin = renderer()
    assert plugin._key("鲸鱼说") == "whale_says"
    assert "鲸鱼说" not in plugin.get_keywords()  # 由独立插件注册，避免加载顺序冲突。
    plugin._fetch_avatar = AsyncMock(side_effect=AssertionError("纯文字模板无需头像"))
    ctx = SimpleNamespace(reply_segments=AsyncMock(), reply=AsyncMock())
    await plugin._run_with_key(ctx, "whale_says", ["123", "自己", "Hello", "world"])
    plugin._fetch_avatar.assert_not_awaited()
    ctx.reply_segments.assert_awaited_once()
    ctx.reply.assert_not_awaited()
    token = set_ai_tool_context(ctx)
    try:
        assert "已发送" in await plugin.tool_generate("鲸鱼说", text="123 自己 Hello world")
    finally:
        reset_ai_tool_context(token)
    assert ctx.reply_segments.await_count == 2


async def deliver_frame(service, text, *, at_bot=False, kind="group"):
    from app.modules.message.websocket.service import MessageWebSocketService

    segments = [{"type": "text", "data": {"text": text}}]
    if at_bot:
        segments.insert(0, {"type": "at", "data": {"qq": "999"}})
    frame = {"post_type": "message", "message_type": kind, "sub_type": "normal" if kind == "group" else "friend",
             "time": 0, "message_id": 10, "user_id": 111, "self_id": 999, "group_id": 100,
             "sender": {"user_id": 111, "nickname": "测试者"}, "message": segments, "raw_message": text}
    transport = MessageWebSocketService()
    transport.dispatcher.register(kind, service._on_message)
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(frame))
        await asyncio.wait_for(transport._queue.join(), timeout=10)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


async def configured_service(monkeypatch):
    from app.modules.qqbot.access.service import AccessService
    from app.modules.qqbot.core.service import QqBotService

    service = QqBotService()
    service._started = True
    service._message_service = SimpleNamespace(send_segments=AsyncMock(), send_text=AsyncMock())
    service.get_ai_runtime_config = AsyncMock(return_value={"enabled": True, "context_message_count": 0})
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    assert await service.plugins.load_plugin_by_name("whale_says")
    return service


@pytest.mark.asyncio
@pytest.mark.parametrize("text,at_bot,kind", [("鲸鱼说你可真行123", False, "group"), ("鲸鱼说 你可真行123", True, "group"),
                                              ("鲸鱼说你可真行123", True, "group"), ("鲸鱼说你可真行123", False, "private")])
async def test_keyword_frame_routes_without_ai(monkeypatch, text, at_bot, kind):
    service = await configured_service(monkeypatch)
    service.ai.chat = AsyncMock()
    plugin = service.plugins.get("whale_says").instance
    render = plugin.render
    seen = []
    plugin.render = lambda value: seen.append(value) or render(value)
    await deliver_frame(service, text, at_bot=at_bot, kind=kind)
    assert seen == ["你可真行123"]
    service._message_service.send_segments.assert_awaited_once()
    service._message_service.send_text.assert_not_awaited()
    service.ai.chat.assert_not_awaited()


@pytest.mark.asyncio
async def test_prefix_is_opt_in_and_respects_disabled_plugin(monkeypatch):
    service = await configured_service(monkeypatch)
    assert await service.plugins.load_plugin_by_name("petpet")
    assert service.plugins.find_keyword("摸头") is not None
    assert service.plugins.find_keyword("摸头你好") is None
    assert service.plugins.find_keyword("鲸鱼说你好")[1] == "鲸鱼说"
    service.plugins.set_enabled("whale_says", False)
    assert service.plugins.find_keyword("鲸鱼说你好") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome,shows_error", [("sent", False), ("none", True), ("other_group", True), ("send_failed", True), ("progress", True)])
async def test_ai_failure_after_tool_delivery(monkeypatch, outcome, shows_error):
    from app.modules.qqbot.core.ai_chat import AiChatError
    from app.modules.qqbot.core.base import get_ai_tool_context

    service = await configured_service(monkeypatch)
    plugin = service.plugins.get("whale_says").instance

    async def chat(*args, **kwargs):
        if outcome == "sent":
            assert "已发送" in await plugin.tool_say("你可真行")
        elif outcome == "other_group":
            await service.send_segments([{"type": "image", "data": {"file": "unused"}}], group_id=200)
        elif outcome == "send_failed":
            service._message_service.send_segments.side_effect = RuntimeError("发送失败")
            with pytest.raises(RuntimeError):
                await plugin.tool_say("你可真行")
        elif outcome == "progress":
            await get_ai_tool_context().reply("开始生成")
        raise AiChatError("收尾模型 API 调用失败")

    service.ai.chat = chat
    await deliver_frame(service, "帮我做一张鲸鱼说表情，写你可真行", at_bot=True)
    replies = [call.args[0] for call in service._message_service.send_text.await_args_list]
    assert any("AI 服务暂不可用" in text for text in replies) is shows_error
    assert get_ai_tool_context() is None


@pytest.mark.asyncio
async def test_delivered_image_is_not_replayed_after_tool_state_failure(monkeypatch):
    from app.modules.qqbot.core.ai_chat import AiChatError
    from app.modules.qqbot.core.base import AiToolContext

    service = await configured_service(monkeypatch)
    ctx = AiToolContext(host=service, message=SimpleNamespace(message_type="group", group_id=100, user_id=111))
    ctx.sent_media = True
    agent = SimpleNamespace(ainvoke=AsyncMock(side_effect=RuntimeError("Error code: 400 insufficient tool messages following tool_calls")))
    token = set_ai_tool_context(ctx)
    try:
        with pytest.raises(AiChatError):
            await service.ai._chat_with_retry(agent, "生成表情", "group:100", 10)
    finally:
        reset_ai_tool_context(token)
    agent.ainvoke.assert_awaited_once()
