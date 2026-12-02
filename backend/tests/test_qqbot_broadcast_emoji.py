"""群发任务与表情收集的离线回归，不连接 QQ、不发送真实消息。"""

import asyncio
import base64
import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image, UnidentifiedImageError

from app.core.exceptions import CustomException
from app.modules.message.websocket.message import GroupMessage, MessageSegment, Sender
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.broadcast.controller import BroadcastCreateSchema
from app.modules.qqbot.broadcast.service import MAX_IMAGE_BYTES, MAX_TOTAL_BYTES, prepare_message
from app.modules.qqbot.core.base import AiToolContext, MessageSourceContext, PluginContext, PluginMeta, reset_ai_tool_context, set_ai_tool_context
from app.modules.qqbot.core.loader import PluginManager
from app.modules.qqbot.core.service import QqBotService
from app.modules.qqbot.emoji.service import EmojiService
from qq_plugins.ai_emoji.plugin import AiEmojiPlugin
from qq_plugins.ai_emoji_collect.plugin import AiEmojiCollectPlugin
from qq_plugins.group_broadcast.plugin import GroupBroadcastPlugin


def make_plugin(cls, tmp_path: Path):
    host = SimpleNamespace(get_group_list=AsyncMock(return_value=[{"group_id": n, "group_name": f"群{n}"} for n in (1, 2, 3)]), send_text=AsyncMock(), send_segments=AsyncMock())
    plugin = cls(PluginMeta(name="test"), PluginContext(host=host, plugin_dir=tmp_path, plugin_name="test"))
    return plugin, host


def image_bytes() -> bytes:
    output = BytesIO()
    Image.new("RGB", (4, 4), "red").save(output, format="PNG")
    return output.getvalue()


def message(group_id=1, *, subtype=1, url="https://gchat.qpic.cn/test.png", message_id=10):
    return GroupMessage(
        message_id=message_id,
        time=0,
        user_id=7,
        self_id=9,
        raw_message="",
        sender=Sender(user_id=7),
        group_id=group_id,
        message=[MessageSegment(type="image", data={"url": url, "sub_type": subtype, "summary": "[开心]"})],
    )


@pytest.mark.asyncio
async def test_broadcast_deduplicates_and_continues_after_failure(tmp_path, monkeypatch):
    plugin, host = make_plugin(GroupBroadcastPlugin, tmp_path)
    monkeypatch.setattr(AccessService, "instance", classmethod(lambda cls: AccessService()))
    host.send_text.side_effect = [RuntimeError("发送失败"), None]
    job = await plugin.start_broadcast("  通知  ", [1, 1, 2], 0.5)
    assert job["total"] == 2
    await plugin._task
    job = plugin.status()
    assert (job["state"], job["success"], job["failed"]) == ("completed", 1, 1)
    assert job["results"][0]["error"] == "发送失败"
    assert host.send_text.call_args_list[1].kwargs["group_id"] == 2
    assert host.send_text.call_args_list[0].args == ("通知",)


@pytest.mark.asyncio
@pytest.mark.parametrize("with_images", [False, True])
async def test_broadcast_cancel_preserves_in_flight_result(tmp_path, monkeypatch, with_images):
    plugin, host = make_plugin(GroupBroadcastPlugin, tmp_path)
    access = AccessService()
    monkeypatch.setattr(AccessService, "instance", classmethod(lambda cls: access))
    started, finish = asyncio.Event(), asyncio.Event()

    async def send(*args, **kwargs):
        started.set()
        await finish.wait()

    sending = host.send_segments if with_images else host.send_text
    sending.side_effect = send
    await plugin.start_broadcast("通知", [1, 2, 3], 0.5, [image_bytes()] if with_images else None)
    await started.wait()
    with pytest.raises(CustomException, match="已有群发任务"):
        await plugin.start_broadcast("重复", [1], 0.5)
    cancellation = asyncio.create_task(plugin.cancel())
    await asyncio.sleep(0)
    finish.set()
    await cancellation
    job = plugin.status()
    assert job["state"] == "cancelled" and job["completed"] == 1
    assert [r["state"] for r in job["results"]] == ["success", "cancelled", "cancelled"]
    assert sending.call_count == 1


@pytest.mark.asyncio
async def test_broadcast_sends_one_mixed_message_checks_access_and_hides_image_data(tmp_path, monkeypatch):
    plugin, host = make_plugin(GroupBroadcastPlugin, tmp_path)
    access = AccessService()
    access._global_block_groups.add(2)
    monkeypatch.setattr(AccessService, "instance", classmethod(lambda cls: access))
    host.send_segments.side_effect = [RuntimeError("发送失败"), None]
    content = image_bytes()
    job = await plugin.start_broadcast("  图文通知  ", [1, 2, 3], 0.5, [content, content])
    assert job["image_count"] == 2 and "base64://" not in json.dumps(job)
    await plugin._task
    assert plugin.status()["success"] == 1 and plugin.status()["failed"] == 2
    host.send_text.assert_not_called()
    assert host.send_segments.call_count == 2
    segments = host.send_segments.call_args_list[0].args[0]
    assert [s["type"] for s in segments] == ["text", "image", "image"]
    assert segments[0]["data"]["text"] == "图文通知"
    assert base64.b64decode(segments[1]["data"]["file"].removeprefix("base64://")) == content
    assert host.send_segments.call_args_list[1].kwargs["group_id"] == 3


def test_broadcast_image_validation_and_image_only():
    content = image_bytes()
    assert prepare_message("", [content])[0]["type"] == "image"
    for text, images in [("", []), ("x" * 4001, []), ("", [b"bad"]), ("", [content] * 10), ("", [b"x" * (MAX_IMAGE_BYTES + 1)]), ("", [b"x" * MAX_IMAGE_BYTES] * 3)]:
        with pytest.raises(CustomException):
            prepare_message(text, images)
    assert MAX_TOTAL_BYTES == 10 * 1024 * 1024


def test_broadcast_multipart_endpoint(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.config.setting import settings
    from app.modules.qqbot.broadcast import controller

    app = FastAPI()
    app.include_router(controller.BroadcastRouter)
    for route in controller.BroadcastRouter.routes:
        for dependency in getattr(getattr(route, "dependant", None), "dependencies", []):
            app.dependency_overrides[dependency.call] = lambda: None
    plugin = SimpleNamespace(start_broadcast=AsyncMock(return_value={"image_count": 2}))
    monkeypatch.setattr(controller, "_plugin", lambda **kwargs: plugin)
    monkeypatch.setattr(settings, "OPERATION_RECORD_METHOD", [])
    content = image_bytes()
    with TestClient(app) as client:
        response = client.post(
            "/broadcast/start-with-images",
            data={"text": "混合发送", "group_ids": [1, 2], "interval": 0.5},
            files=[("images", ("a.png", content, "image/png")), ("images", ("b.png", content, "image/png"))],
        )
    assert response.status_code == 200 and response.json()["data"]["image_count"] == 2
    plugin.start_broadcast.assert_awaited_once_with("混合发送", [1, 2], 0.5, [content, content])


@pytest.mark.asyncio
async def test_broadcast_checks_targets_and_access(tmp_path, monkeypatch):
    plugin, host = make_plugin(GroupBroadcastPlugin, tmp_path)
    access = AccessService()
    access._global_block_groups.add(1)
    monkeypatch.setattr(AccessService, "instance", classmethod(lambda cls: access))
    for text, ids in [("  ", [1]), ("通知", []), ("通知", [999])]:
        with pytest.raises(CustomException):
            await plugin.start_broadcast(text, ids, 0.5)
    await plugin.start_broadcast("通知", [1, 2], 0.5)
    await plugin._task
    assert plugin.status()["failed"] == 1
    host.send_text.assert_awaited_once_with("通知", group_id=2, user_id=None, reply_to=None)
    with pytest.raises(ValueError):
        BroadcastCreateSchema(text="通知", group_ids=[-1])


@pytest.mark.asyncio
async def test_collection_dedup_metadata_filters_pagination_and_send(tmp_path, monkeypatch):
    monkeypatch.setattr(EmojiService, "_plugin_dir", staticmethod(lambda: tmp_path))
    service = EmojiService()
    content = image_bytes()
    name = await service.collect_image(content, "开心", ["哈哈"], group_id=1, user_id=7)
    assert await service.collect_image(content, "群友表情", [], group_id=2, user_id=8, overwrite=False) == name
    config = service._read_config()["emojis"]
    assert len(config) == 1 and config[0]["meaning"] == "开心" and config[0]["source_group_id"] == 1
    (tmp_path / "images" / "manual.png").write_bytes(content)
    result = await service.list_emojis(keyword="哈哈", source="collected", configured=True)
    assert result["total"] == 1 and result["emojis"][0]["file"] == name
    assert result["emojis"][0]["source_user_id"] == 7
    assert (await service.list_emojis(source="upload", configured=False))["total"] == 1
    preview = service._read_as_data_url
    reads = []
    monkeypatch.setattr(service, "_read_as_data_url", lambda path: reads.append(path.name) or preview(path))
    assert (await service.list_emojis(page_size=1))["total"] == 2
    assert len(reads) == 1
    await service.save_config(name, "大笑", ["笑"])
    assert service._read_config()["emojis"][0]["source"] == "collected"
    sending, _ = make_plugin(AiEmojiPlugin, tmp_path)
    ctx = SimpleNamespace(reply_segments=AsyncMock())
    assert "已发送" in await sending._send_by_emotion(ctx, "大笑")
    assert ctx.reply_segments.call_args.args[0][0]["data"]["file"].startswith("base64://")
    with pytest.raises(UnidentifiedImageError):
        await service.collect_image(b"<html>bad</html>", "假图片", [], group_id=1, user_id=7)
    await service.delete_emoji(name)
    assert not (tmp_path / "images" / name).exists()


@pytest.mark.asyncio
async def test_emoji_default_page_has_ten_items(tmp_path, monkeypatch):
    monkeypatch.setattr(EmojiService, "_plugin_dir", staticmethod(lambda: tmp_path))
    images = tmp_path / "images"
    images.mkdir()
    for index in range(11):
        (images / f"image-{index}.png").write_bytes(image_bytes())
    service = EmojiService()
    first = await service.list_emojis(keyword="image")
    assert first["total"] == 11 and len(first["emojis"]) == 10
    assert len((await service.list_emojis(keyword="image", page_no=2))["emojis"]) == 1


@pytest.mark.asyncio
async def test_observer_only_keeps_candidates_and_isolates_conversations(tmp_path):
    plugin, host = make_plugin(AiEmojiCollectPlugin, tmp_path)
    await plugin.on_message(MessageSourceContext(host=host, message=message()))
    await plugin.on_message(MessageSourceContext(host=host, message=message(subtype=0, message_id=11)))
    await plugin.on_message(MessageSourceContext(host=host, message=message(group_id=2, message_id=12)))
    assert len(plugin._recent) == 3
    request = message(message_id=13)
    request.message = [MessageSegment("at", {"qq": "9"}), MessageSegment("text", {"text": "收藏这个表情包"})]
    token = set_ai_tool_context(AiToolContext(host=host, message=request))
    try:
        candidates = json.loads(await plugin.list_recent_images())
        assert [row["image_id"] for row in candidates] == ["11:0"]
        assert "不在当前会话" in await plugin.collect_emoji("12:0", "开心")
    finally:
        reset_ai_tool_context(token)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://127.0.0.1/image", "https://qq.com.evil.test/a", "https://evil.test/a", "https://qq.com:bad/a", "https://user:password@qq.com/a"])
def test_collection_rejects_untrusted_urls(url):
    assert AiEmojiCollectPlugin._image_url({"url": url}) == ""


@pytest.mark.asyncio
async def test_observation_never_downloads_or_saves(tmp_path, monkeypatch):
    plugin, host = make_plugin(AiEmojiCollectPlugin, tmp_path)
    service = EmojiService()
    monkeypatch.setattr(EmojiService, "_plugin_dir", staticmethod(lambda: tmp_path))
    network = AsyncMock(side_effect=AssertionError("观察图片不能联网或保存"))
    monkeypatch.setattr(plugin, "_save", network)
    await plugin.on_load()
    await plugin.on_message(MessageSourceContext(host=host, message=message()))
    await plugin.on_unload()
    assert (await service.list_emojis(source="collected"))["total"] == 0
    network.assert_not_awaited()


@pytest.mark.asyncio
async def test_new_plugins_load_and_unload_through_real_manager(tmp_path):
    _, host = make_plugin(GroupBroadcastPlugin, tmp_path)
    manager = PluginManager(Path(__file__).parents[1] / "qq_plugins", host)
    try:
        assert await manager.load_plugin_by_name("group_broadcast")
        assert await manager.load_plugin_by_name("ai_emoji_collect")
        assert manager.get("group_broadcast").as_tool is False
        assert set(manager.get("ai_emoji_collect").tools) == {"list_recent_emoji_images", "collect_emoji"}
        assert manager.get("ai_emoji_collect").enabled is False
        assert manager.get("ai_emoji_collect").as_tool is False
        assert not any(item[0].meta.name == "ai_emoji_collect" for item in manager.collect_enabled_tools())
        await QqBotService._notify_plugins_message(SimpleNamespace(plugins=manager), message())
        collector = manager.get("ai_emoji_collect").instance
        assert not collector._recent and not collector._collecting
    finally:
        await manager.unload_plugin("group_broadcast")
        await manager.unload_plugin("ai_emoji_collect")
