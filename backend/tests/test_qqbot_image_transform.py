import asyncio
import json
import sys
from base64 import b64decode, b64encode
from contextlib import suppress
from email import policy
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from PIL import Image
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config.setting import settings
from app.core.exceptions import CustomException, handle_exception
from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.bot import image_edit
from app.modules.qqbot.bot.controller import BotRouter
from app.modules.qqbot.bot.model import QqBotImageEditConfigModel
from app.modules.qqbot.bot.schema import CLOUDFLARE_IMAGE_MODEL, ImageEditConfigUpdateSchema
from app.modules.qqbot.core.service import QqBotService
from app.utils.crypto_util import CryptoUtil

_PRESETS = json.loads((Path(__file__).resolve().parents[1] / "qq_plugins/image_transform/prompts/presets.json").read_text(encoding="utf-8"))


def _png(color):
    output = BytesIO()
    Image.new("RGB", (8, 8), color).save(output, "PNG")
    return output.getvalue()


def _multipart_fields(request):
    content_type = request.headers["content-type"].encode("ascii")
    parts = BytesParser(policy=policy.default).parsebytes(b"Content-Type: " + content_type + b"\r\n\r\n" + request.content)
    return {part.get_param("name", header="content-disposition"): part.get_payload(decode=True) for part in parts.iter_parts()}


@pytest.fixture
async def image_edit_db(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(QqBotImageEditConfigModel.__table__.create)
    monkeypatch.setattr(image_edit, "async_db_session", sessions)
    try:
        yield sessions
    finally:
        await engine.dispose()


@pytest.fixture
async def bot_transport(monkeypatch, image_edit_db):
    monkeypatch.setattr(AccessService, "_instance", AccessService())
    monkeypatch.setattr(settings, "MESSAGE_TRANSPORT", "onebot")
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_MODEL", "test-image-model")
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_API_KEY", SecretStr("mock-token"))
    bot = QqBotService()
    bot._started = True
    bot.join_review.try_handle_command = AsyncMock(return_value=None)
    transport = MessageWebSocketService()
    transport.send_segments = AsyncMock()
    transport.send_text = AsyncMock()
    transport.read_qq_data = AsyncMock()
    transport.dispatcher.register("group", bot._on_message)
    transport.dispatcher.register("private", bot._on_message)
    bot._message_service = transport
    assert await bot.plugins.load_plugin_by_name("image_transform")
    try:
        yield bot, transport, bot.plugins.get("image_transform")
    finally:
        await bot.plugins.unload_plugin("image_transform")


async def _inject(transport, command, segments, *, group):
    frame = {
        "post_type": "message",
        "message_type": "group" if group else "private",
        "sub_type": "normal" if group else "friend",
        "message_id": 10,
        "time": 1000,
        "user_id": 111,
        "self_id": 999,
        "raw_message": command,
        "sender": {"user_id": 111, "nickname": "测试用户"},
        "message": [*segments, {"type": "text", "data": {"text": command}}],
    }
    if group:
        frame["group_id"] = group
    worker = asyncio.create_task(transport._consume_loop())
    try:
        await transport._on_raw(json.dumps(frame))
        await asyncio.wait_for(transport._queue.join(), timeout=5)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


def _mock_requests(monkeypatch, plugin, handler):
    module = sys.modules[plugin.module_name]
    original_client = httpx.AsyncClient

    def client(**kwargs):
        return original_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(module, "httpx", SimpleNamespace(AsyncClient=client, HTTPError=httpx.HTTPError, TimeoutException=httpx.TimeoutException))


@pytest.mark.parametrize(
    ("provider", "command", "group", "quoted"),
    [
        ("gemini", "#手办化", 222, False),
        ("openai", "#cos化", None, True),
        ("gemini", "#手办化", 222, True),
        ("seedream", "#手办化", 222, False),
        ("seedream", "#cos化", None, True),
        ("seedream", "#玩偶化", 222, False),
        ("seedream", "#玩偶化", None, True),
        ("seedream", "#角色卡", 222, False),
        ("seedream", "#角色卡", None, True),
        ("seedream", "#像素化", 222, False),
        ("seedream", "#像素化", None, True),
    ],
)
async def test_image_transform_command_routes_and_replies(bot_transport, monkeypatch, provider, command, group, quoted):
    _, transport, plugin = bot_transport
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_PROVIDER", provider)
    base = f"https://editor.example/{'v1beta' if provider == 'gemini' else 'v1'}"
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_BASE_URL", "" if provider == "seedream" else base)
    reference, result = _png("red"), _png("blue")
    encoded = b64encode(result).decode("ascii")
    style = command.removeprefix("#")
    expected_prompt = _PRESETS.get(style)
    started, release = asyncio.Event(), asyncio.Event()

    async def handler(request):
        if request.method == "GET":
            assert request.url.host == "gchat.qpic.cn"
            return httpx.Response(200, content=reference)
        started.set()
        assert transport.send_text.await_args.args[0].startswith("开始生成")
        assert request.extensions["timeout"]["read"] == settings.QQBOT_IMAGE_EDIT_TIMEOUT
        await release.wait()
        if provider == "gemini":
            assert str(request.url) == base + "/models/test-image-model:generateContent"
            assert request.headers["x-goog-api-key"] == "mock-token"
            parts = json.loads(request.content)["contents"][0]["parts"]
            assert parts[1]["text"] == expected_prompt
            assert b64decode(parts[0]["inlineData"]["data"]).startswith(b"\xff\xd8")
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": encoded}}]}}]})
        assert request.headers["authorization"] == "Bearer mock-token"
        if provider == "openai":
            assert str(request.url) == base + "/images/edits"
            assert b'name="image"; filename="reference.jpg"' in request.content
            assert _multipart_fields(request)["prompt"].decode("utf-8") == expected_prompt
        else:
            assert str(request.url) == "https://ark.cn-beijing.volces.com/api/v3/images/generations"
            body = json.loads(request.content)
            assert body["model"] == "test-image-model"
            if style == "像素化":
                assert "Redraw" in body["prompt"] and "pixel grid" in body["prompt"]
            elif style == "角色卡":
                assert body["prompt"].startswith(expected_prompt)
                assert "所有可见文字都使用简体中文" in body["prompt"]
            else:
                assert body["prompt"] == expected_prompt
            assert body["size"] == "1K"
            assert body["response_format"] == "b64_json"
            assert "sequential_image_generation" not in body
            mime, normalized = body["image"].split(",", 1)
            assert mime == "data:image/jpeg;base64"
            with Image.open(BytesIO(b64decode(normalized))) as uploaded:
                assert uploaded.format == "JPEG"
                red, green, blue = uploaded.getpixel((0, 0))
                assert red > 240 and green < 10 and blue < 10
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    _mock_requests(monkeypatch, plugin, handler)
    if quoted:
        transport.read_qq_data.return_value = {
            "group_id": group,
            "message_type": "group" if group else "private",
            "user_id": 111,
            "target_id": 999,
            "message": [{"type": "image", "data": {"url": "https://gchat.qpic.cn/test-image"}}],
        }
        segments = [{"type": "reply", "data": {"id": "42"}}]
    else:
        segments = [{"type": "image", "data": {"file": "base64://" + b64encode(reference).decode("ascii")}}]

    await _inject(transport, command, segments, group=group)
    await asyncio.wait_for(started.wait(), timeout=5)
    transport.send_segments.assert_not_awaited()
    if quoted:
        transport.read_qq_data.assert_awaited_once_with("get_msg", {"message_id": 42})
    else:
        transport.read_qq_data.assert_not_awaited()

    (job,) = plugin.instance._jobs.values()
    release.set()
    await asyncio.wait_for(job, timeout=5)
    transport.send_text.assert_awaited_once()
    transport.send_segments.assert_awaited_once()
    call = transport.send_segments.await_args
    assert call.kwargs == {"group_id": group, "user_id": None if group else 111}
    assert call.args[0] == [{"type": "reply", "data": {"id": "10"}}, {"type": "image", "data": {"file": f"base64://{encoded}"}}]


async def test_rejects_reply_from_other_group(bot_transport, monkeypatch):
    _, transport, plugin = bot_transport
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_PROVIDER", "gemini")
    transport.read_qq_data.return_value = {"group_id": 333, "message": [{"type": "image", "data": {"url": "https://gchat.qpic.cn/private"}}]}

    def handler(request):
        pytest.fail("引用不属于当前群时不应读取或传送原图")

    _mock_requests(monkeypatch, plugin, handler)
    await _inject(transport, "#cos化", [{"type": "reply", "data": {"id": "42"}}], group=222)
    jobs = tuple(plugin.instance._jobs.values())
    await asyncio.gather(*jobs)
    transport.send_segments.assert_not_awaited()
    assert [call.args[0] for call in transport.send_text.await_args_list] == ["开始生成cos化图片，请稍候。", "读取引用图片失败，请重新发送原图。"]


async def test_unconfigured_api_has_a_clear_reply(bot_transport, monkeypatch):
    _, transport, plugin = bot_transport
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_API_KEY", SecretStr(""))
    await _inject(transport, "#手办化", [{"type": "image", "data": {"file": "base64://test"}}], group=222)
    await asyncio.gather(*tuple(plugin.instance._jobs.values()))
    await asyncio.sleep(0)
    assert "尚未配置图生图" in transport.send_text.await_args.args[0]
    transport.send_segments.assert_not_awaited()
    assert not plugin.instance._jobs


def _profile(identifier, provider="seedream", *, enabled=True, key="test-secret"):
    return {
        "id": identifier,
        "name": identifier,
        "provider": provider,
        "model": identifier,
        "enabled": enabled,
        "api_key": key,
    }


async def test_image_edit_config_migrates_key_and_preserves_versions(image_edit_db, monkeypatch):
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_PROVIDER", "seedream")
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_MODEL", "existing-model")
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_API_KEY", SecretStr("production-key"))
    initial = await image_edit.get_image_edit_config()
    assert initial.revision == 0
    assert initial.profiles[0].configured
    assert "api_key" not in initial.profiles[0].model_dump()

    saved = await image_edit.save_image_edit_config(ImageEditConfigUpdateSchema(revision=0, profiles=[initial.profiles[0].model_dump(), _profile("backup")]))
    assert saved.revision == 1
    assert saved.active_profile_id == initial.active_profile_id
    assert "production-key" not in saved.model_dump_json()
    async with image_edit_db() as session:
        record = await session.get(QqBotImageEditConfigModel, 1)
        encrypted = record.config["profiles"][0]["api_key"]
        assert encrypted != "production-key"
        assert CryptoUtil.decrypt(encrypted) == "production-key"

    fields = [profile.model_dump() for profile in saved.profiles]
    updated = await image_edit.save_image_edit_config(ImageEditConfigUpdateSchema(revision=1, profiles=fields, active_profile_id="backup"))
    assert [p.api_key.get_secret_value() for p in await image_edit.get_image_edit_candidates()] == ["test-secret", "production-key"]
    with pytest.raises(CustomException, match="重新加载"):
        await image_edit.save_image_edit_config(ImageEditConfigUpdateSchema(revision=1, profiles=[]))

    await image_edit.save_image_edit_config(ImageEditConfigUpdateSchema(revision=updated.revision, profiles=[]))
    assert not await image_edit.get_image_edit_candidates()


async def test_image_edit_http_config_never_echoes_key(image_edit_db, monkeypatch):
    app = FastAPI()
    handle_exception(app)
    app.include_router(BotRouter)
    endpoint = "/image-edit/config"
    for route in BotRouter.routes:
        if isinstance(route, APIRoute) and route.path == endpoint:
            app.dependency_overrides[route.dependant.dependencies[0].call] = lambda: None
    monkeypatch.setattr("app.core.router_class._write_operation_log_async", AsyncMock())

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://server") as client:
        entry = _profile("example", key="private-image-key")
        invalid = await client.put(endpoint, json={"revision": 0, "profiles": [{**entry, "provider": "invalid"}]})
        assert invalid.status_code == 422
        assert "private-image-key" not in invalid.text
        response = await client.put(endpoint, json={"revision": 0, "profiles": [entry]})
        assert response.status_code == 200
        assert response.json()["data"]["profiles"][0]["configured"] is True
        saved = await client.get(endpoint)
        assert saved.json()["data"] == response.json()["data"]
        assert "api_key" not in response.text and "private-image-key" not in saved.text


@pytest.mark.parametrize("limited", [False, True])
async def test_cloudflare_resizes_reference_and_can_switch_to_seedream(bot_transport, monkeypatch, limited):
    _, transport, plugin = bot_transport
    account_url = "https://api.cloudflare.com/client/v4/accounts/" + "a" * 32
    cloudflare = {**_profile("free", "cloudflare"), "model": CLOUDFLARE_IMAGE_MODEL, "base_url": account_url}
    await image_edit.save_image_edit_config(ImageEditConfigUpdateSchema(revision=0, profiles=[cloudflare, _profile("seedream")]))
    providers = []
    result = b64encode(_png("blue")).decode("ascii")

    async def handler(request):
        providers.append(request.url.host)
        if request.url.host == "api.cloudflare.com":
            assert str(request.url) == f"{account_url}/ai/run/{CLOUDFLARE_IMAGE_MODEL}"
            assert request.headers["authorization"] == "Bearer test-secret"
            files = _multipart_fields(request)
            with Image.open(BytesIO(files["input_image_0"])) as uploaded:
                assert uploaded.size == (341, 511)
            assert files["prompt"].decode("utf-8") == _PRESETS["cos化"]
            if limited:
                return httpx.Response(429)
            return httpx.Response(200, json={"success": True, "result": {"image": result}})
        return httpx.Response(200, json={"data": [{"b64_json": result}]})

    _mock_requests(monkeypatch, plugin, handler)
    original = BytesIO()
    Image.new("RGB", (800, 1200), "red").save(original, "PNG")
    source = {"type": "image", "data": {"file": "base64://" + b64encode(original.getvalue()).decode("ascii")}}
    await _inject(transport, "#cos化", [source], group=222)
    await asyncio.gather(*tuple(plugin.instance._jobs.values()))
    assert providers == (["api.cloudflare.com", "ark.cn-beijing.volces.com"] if limited else ["api.cloudflare.com"])
    transport.send_text.assert_awaited_once()
    transport.send_segments.assert_awaited_once()


@pytest.mark.parametrize(("failure", "enabled"), [("http", True), ("timeout", True), ("invalid", True), ("http", False)])
async def test_image_edit_uses_preferred_and_fails_over_with_same_image(bot_transport, monkeypatch, failure, enabled):
    _, transport, plugin = bot_transport
    profiles = [_profile("backup", "gemini"), _profile("disabled", enabled=False), _profile("primary"), _profile("last")]
    await image_edit.save_image_edit_config(ImageEditConfigUpdateSchema(revision=0, profiles=profiles, active_profile_id="primary", auto_failover=enabled))
    sent = []
    result = b64encode(_png("blue")).decode("ascii")

    async def handler(request):
        assert transport.send_text.await_args.args[0].startswith("开始生成")
        body = json.loads(request.content)
        if request.url.host == "ark.cn-beijing.volces.com":
            sent.append((body["model"], body["image"].split(",", 1)[1], body["prompt"]))
            if failure == "timeout":
                raise httpx.ReadTimeout("internal detail", request=request)
            if failure == "invalid":
                return httpx.Response(200, json={"data": [{"b64_json": "invalid"}]})
            return httpx.Response(401, text="internal detail")
        parts = body["contents"][0]["parts"]
        sent.append((request.url.path.split("/")[-1].split(":")[0], parts[0]["inlineData"]["data"], parts[1]["text"]))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": result}}]}}]})

    _mock_requests(monkeypatch, plugin, handler)
    source = {"type": "image", "data": {"file": "base64://" + b64encode(_png("red")).decode("ascii")}}
    await _inject(transport, "#手办化", [source], group=222)
    await asyncio.gather(*tuple(plugin.instance._jobs.values()))
    assert [model for model, _, _ in sent] == (["primary", "backup"] if enabled else ["primary"])
    if enabled:
        assert sent[0][1:] == sent[1][1:]
        transport.send_text.assert_awaited_once()
        transport.send_segments.assert_awaited_once()
        assert transport.send_segments.await_args.kwargs == {"group_id": 222, "user_id": None}
    else:
        transport.send_segments.assert_not_awaited()
        assert "鉴权失败" in transport.send_text.await_args.args[0]


@pytest.mark.parametrize(
    ("tool_name", "style", "request_text", "group"),
    [
        ("generate_figurine", "手办化", "把这张图做成手办", 222),
        ("generate_cosplay", "cos化", "让真人 Cos 一下这个角色", None),
        ("generate_plush", "玩偶化", "做成毛绒玩偶", 222),
        ("generate_character_sheet", "角色卡", "画一张角色设定图", None),
        ("generate_pixel_art", "像素化", "重绘成像素画", 222),
        ("edit_image", "改图", "把背景换成雪山", 222),
        ("edit_image", "改图", "把背景换成雪山", None),
        ("generate_image", "文生图", "画一只蓝色鲸鱼", None),
    ],
)
async def test_agent_image_tools_reply_in_background(bot_transport, monkeypatch, tool_name, style, request_text, group):
    bot, transport, plugin = bot_transport
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_PROVIDER", "seedream")
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_BASE_URL", "")
    monkeypatch.setattr(bot, "get_ai_runtime_config", AsyncMock(return_value={"enabled": True}))
    tools = {tool.name: tool for tool in bot.ai._build_tools()}
    tool = tools[tool_name]
    tool_input = {"instructions": request_text} if tool_name == "edit_image" else {}
    if tool_name == "generate_image":
        monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_PROVIDER", "openai")
        tool_input = {"prompt": request_text}
    assert set(tool.args) == ({"use_avatar", "name"} if tool_name == "generate_character_sheet" else set(tool_input))
    accepted = []

    async def call_tool(*args, **kwargs):
        accepted.append(await tool.ainvoke(tool_input))
        assert await tool.ainvoke(tool_input) == "你的同类任务正在生成，请稍候。"
        return ""

    monkeypatch.setattr(bot.ai, "chat", call_tool)
    started, release = asyncio.Event(), asyncio.Event()
    result = b64encode(_png("blue")).decode("ascii")

    async def handler(request):
        payload = json.loads(request.content)
        prompt = payload["prompt"]
        if style == "像素化":
            assert "Redraw" in prompt and "pixel grid" in prompt
        elif style == "角色卡":
            assert prompt.startswith(_PRESETS[style])
            assert "所有可见文字都使用简体中文" in prompt
        elif style == "文生图":
            assert request.url.path.endswith("/images/generations")
            assert "image" not in payload
            assert prompt == request_text
        elif style == "改图":
            assert prompt == request_text
        else:
            assert prompt == _PRESETS[style]
        started.set()
        await release.wait()
        return httpx.Response(200, json={"data": [{"b64_json": result}]})

    _mock_requests(monkeypatch, plugin, handler)
    source = {"type": "image", "data": {"file": "base64://" + b64encode(_png("red")).decode("ascii")}}
    if style == "文生图":
        segments = []
    elif group:
        segments = [{"type": "at", "data": {"qq": "999"}}, source]
    else:
        transport.read_qq_data.return_value = {"message_type": "private", "user_id": 111, "target_id": 999, "message": [source]}
        segments = [{"type": "reply", "data": {"id": "42"}}]

    await _inject(transport, request_text, segments, group=group)
    assert len(accepted) == 1 and accepted[0].startswith(f"已受理{style}任务")
    await asyncio.wait_for(started.wait(), timeout=5)
    transport.send_text.assert_awaited_once()
    expected_receipt = "开始生成图片" if style == "文生图" else f"开始生成{style}"
    assert transport.send_text.await_args.args[0].startswith(expected_receipt)
    transport.send_segments.assert_not_awaited()
    if group or style == "文生图":
        transport.read_qq_data.assert_not_awaited()
    else:
        transport.read_qq_data.assert_awaited_once_with("get_msg", {"message_id": 42})

    (job,) = plugin.instance._jobs.values()
    release.set()
    await asyncio.wait_for(job, timeout=5)
    transport.send_segments.assert_awaited_once()
    call = transport.send_segments.await_args
    assert call.kwargs == {"group_id": group, "user_id": None if group else 111}
    assert call.args[0] == [{"type": "reply", "data": {"id": "10"}}, {"type": "image", "data": {"file": f"base64://{result}"}}]


@pytest.mark.parametrize(("name", "mentions", "expected"), [
    ("", ["222"], "222"), ("小明", [], "222"), ("小明的群名片", [], "222"),
    ("重名", [], "多位群友"), ("小明", ["222", "333"], "@ 了多位"), ("未知", [], "未找到"),
])
@pytest.mark.parametrize("character_sheet", [False, True])
async def test_redraw_avatar_routes_from_qq_and_replies_in_original_group(bot_transport, monkeypatch, name, mentions, expected, character_sheet):
    bot, transport, plugin = bot_transport
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_PROVIDER", "seedream")
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_BASE_URL", "")
    monkeypatch.setattr(bot, "get_ai_runtime_config", AsyncMock(return_value={"enabled": True}))
    monkeypatch.setattr(transport, "get_group_member_list", AsyncMock(return_value=[
        {"user_id": 222, "nickname": "小明", "card": "小明的群名片"},
        {"user_id": 333, "nickname": "重名"}, {"user_id": 444, "card": "重名"},
    ]))
    tool_name = "generate_character_sheet" if character_sheet else "redraw_user_avatar"
    tool = next(tool for tool in bot.ai._build_tools() if tool.name == tool_name)
    replies = []
    prompt = "重绘成水彩风格"
    output = b64encode(_png("blue")).decode("ascii")
    requests = []

    async def call_tool(*args, **kwargs):
        args = {"use_avatar": True} if character_sheet else {"instructions": prompt}
        replies.append(await tool.ainvoke({"name": name, **args}))
        return ""

    async def handler(request):
        requests.append(request.method)
        if request.method == "GET":
            assert str(request.url) == f"https://q1.qlogo.cn/g?b=qq&nk={expected}&s=640"
            return httpx.Response(200, content=_png("red"))
        payload = json.loads(request.content)
        if character_sheet:
            assert payload["prompt"].startswith(_PRESETS["角色卡"])
            assert "所有可见文字都使用简体中文" in payload["prompt"]
        else:
            assert payload["prompt"] == prompt
        assert payload["image"].startswith("data:image/jpeg;base64,")
        return httpx.Response(200, json={"data": [{"b64_json": output}]})

    monkeypatch.setattr(bot.ai, "chat", call_tool)
    _mock_requests(monkeypatch, plugin, handler)
    segments = [{"type": "at", "data": {"qq": qq}} for qq in ["999", *mentions]]
    request = f"用{name}的头像做角色卡" if character_sheet else f"把{name}的头像画成水彩风格"
    await _inject(transport, request, segments, group=100)
    if expected == "222":
        assert replies[0].startswith("已受理头像角色卡任务" if character_sheet else "已受理头像重绘任务")
        await asyncio.wait_for(asyncio.gather(*plugin.instance._jobs.values()), timeout=5)
        assert requests == ["GET", "POST"]
        transport.send_text.assert_awaited_once()
        transport.send_segments.assert_awaited_once_with(
            [{"type": "reply", "data": {"id": "10"}}, {"type": "image", "data": {"file": f"base64://{output}"}}],
            group_id=100, user_id=None,
        )
    else:
        assert expected in replies[0]
        assert not plugin.instance._jobs and not requests
        transport.send_segments.assert_not_awaited()


@pytest.mark.parametrize("allow", [True, False])
async def test_agent_image_tool_requires_image_and_respects_plugin_list(bot_transport, monkeypatch, allow):
    bot, transport, plugin = bot_transport
    monkeypatch.setattr(bot, "get_ai_runtime_config", AsyncMock(return_value={"enabled": True}))
    monkeypatch.setattr(AccessService.instance(), "check_plugin_allowed", lambda name, **kwargs: name != "image_transform" or allow)
    tool = next(tool for tool in bot.ai._build_tools() if tool.name == "generate_figurine")
    outcomes = []

    async def call_tool(*args, **kwargs):
        outcomes.append(await tool.ainvoke({}))
        return ""

    monkeypatch.setattr(bot.ai, "chat", call_tool)
    segments = [{"type": "image", "data": {"file": "base64://test"}}] if not allow else []
    await _inject(transport, "把这张图做成手办", segments, group=None)
    assert outcomes == ["请带一张图，或回复原图后发送 #手办化。" if allow else "该功能未对当前会话开放"]
    assert not plugin.instance._jobs
    transport.send_segments.assert_not_awaited()


@pytest.mark.parametrize(
    ("failure", "message"),
    [("rate_limit", "限流或额度不足"), ("invalid_result", "没有返回可发送的图片"), ("timeout", "生成超时")],
)
async def test_api_failure_notifies_source_and_cleans_up(bot_transport, monkeypatch, failure, message):
    _, transport, plugin = bot_transport
    monkeypatch.setattr(settings, "QQBOT_IMAGE_EDIT_PROVIDER", "openai")

    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("mock provider timeout", request=request)
        if failure == "rate_limit":
            return httpx.Response(429, text="internal provider detail")
        return httpx.Response(200, json={"data": [{"b64_json": "invalid"}]})

    _mock_requests(monkeypatch, plugin, handler)
    image = {"type": "image", "data": {"file": "base64://" + b64encode(_png("red")).decode("ascii")}}
    await _inject(transport, "#cos化", [image], group=222)
    await asyncio.gather(*tuple(plugin.instance._jobs.values()))
    await asyncio.sleep(0)  # 已完成任务的清理回调可能还在事件循环的队列中。
    assert len(transport.send_text.await_args_list) == 2
    reply = transport.send_text.await_args
    assert message in reply.args[0] and "internal provider detail" not in reply.args[0]
    assert reply.kwargs["group_id"] == 222
    transport.send_segments.assert_not_awaited()
    assert not plugin.instance._jobs
