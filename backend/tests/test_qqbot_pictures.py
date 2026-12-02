import base64
import re
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from PIL import Image
from pypdf import PdfReader

from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.core.base import AiToolContext, collect_ai_tool_methods, collect_command_methods, reset_ai_tool_context, set_ai_tool_context
from app.modules.qqbot.core.service import QqBotService
from qq_plugins.pictures.plugin import API_URL, MAX_IMAGE_BYTES, RANDOM_TAGS, PicturesPlugin


def row(identifier=12345678, **kwargs):
    path = f"https://i.pixiv.re/img-master/img/2024/03/14/20/25/43/{identifier}_p0_master1200.jpg"
    return {"pid": identifier, "p": 0, "r18": False, "aiType": 1, "tags": ["女の子"], "urls": {"regular": path},
            "title": "测试插画", "author": "画师", "id": f"{identifier}_p0", "path": path,
            "source": f"https://www.pixiv.net/artworks/{identifier}", **kwargs}


def context(args=None):
    return SimpleNamespace(user_id=12345, message_id=10, args=args or [],
                           message=SimpleNamespace(plain_text=" ".join(args or [])),
                           reply=AsyncMock(), reply_file=AsyncMock(), reply_segments=AsyncMock(), reply_forward=AsyncMock())


def sample_image():
    with BytesIO() as output:
        Image.new("RGB", (24, 40), "#65aade").save(output, "JPEG")
        return output.getvalue()


def delivered_pdf(ctx, count):
    ctx.reply_file.assert_awaited_once()
    file, name = ctx.reply_file.await_args.args
    assert re.fullmatch(r"\d{8}_\d{6}_\d{6}（密码1）\.pdf", name)
    assert file.startswith("base64://")
    doc = PdfReader(BytesIO(base64.b64decode(file.removeprefix("base64://"))))
    assert doc.is_encrypted and doc.decrypt("123") == 0 and doc.decrypt("1") != 0
    assert len(doc.pages) == count
    return doc


@pytest.fixture
async def plugin(tmp_path):
    instance = PicturesPlugin(None, SimpleNamespace(plugin_dir=tmp_path))
    await instance.on_load()
    yield instance
    await instance.on_unload()


async def use_transport(plugin, handler):
    await plugin._client.aclose()
    await plugin._fallback_client.aclose()
    plugin._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    plugin._fallback_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_commands_keywords_tools_and_actual_image_delivery(plugin):
    assert "我要图图" in collect_command_methods(plugin)
    assert plugin.get_keywords()["我要图图"]
    assert collect_ai_tool_methods(plugin)
    requests = []

    def handle(request):
        requests.append(request)
        if str(request.url).startswith(API_URL):
            return httpx.Response(200, json={"data": [row()]})
        return httpx.Response(200, content=sample_image(), headers={"content-type": "image/jpeg"})

    await use_transport(plugin, handle)
    ctx = context(["二次元", "1", "银发"])
    assert await plugin.cmd_pictures(ctx) is None
    assert requests[0].url.params["r18"] == "2"
    assert requests[0].url.params["num"] == "1"
    assert requests[0].url.params["size"] == "regular"
    assert requests[0].url.params["excludeAI"] == "false"
    assert requests[0].url.params.get_list("tag") == ["银发"]
    doc = delivered_pdf(ctx, 1)
    assert doc.pages[0]["/Annots"][0].get_object()["/A"]["/URI"] == row()["source"]
    assert "10 秒" in await plugin.on_keyword(ctx)
    assert len(requests) == 2


async def test_upstream_classification_and_image_hosts_are_checked(plugin):
    def handle(request):
        return httpx.Response(200, json={"data": [
            row(r18=True), row(r18=None),
            row(urls={"regular": "http://127.0.0.1/private.jpg"}),
            row(urls={"regular": "https://i.pixiv.re.evil.test/a.jpg"}),
            row(pid=999999),
        ]})

    await use_transport(plugin, handle)
    ctx = context()
    assert "没有找到" in await plugin._send(ctx, "", "二次元", 3, secret=0)
    ctx.reply_file.assert_not_awaited()


async def test_direct_failure_retries_same_api_with_same_safe_parameters(plugin):
    calls = []

    def handle(request):
        calls.append(request)
        assert request.url.params["r18"] == "0"
        if len(calls) == 1:
            raise httpx.ConnectTimeout("direct connection failed")
        return httpx.Response(200, json={"data": [row()]})

    await use_transport(plugin, handle)
    assert (await plugin._search("银发", "二次元"))[0]["id"] == "12345678_p0"
    assert calls[0].url == calls[1].url


async def test_tag_groups_and_batch_count_follow_lolicon_protocol(plugin):
    def handle(request):
        assert request.url.params.get_list("tag") == ["白发|银发", "蓝眼"]
        assert request.url.params["num"] == "10"
        assert request.url.params["proxy"] == "i.pixiv.re"
        return httpx.Response(200, json={"error": "", "data": [row(), row(23456789)]})

    await use_transport(plugin, handle)
    rows = await plugin._search("白发|银发 蓝眼", "二次元", 10)
    assert len(rows) == 2


@pytest.mark.parametrize("failure", ["rate_limit", "server", "timeout", "api_error", "invalid_json", "invalid_rows"])
async def test_search_retries_query_errors_with_backoff(plugin, monkeypatch, failure):
    sleep = AsyncMock()
    monkeypatch.setattr("qq_plugins.pictures.plugin.asyncio.sleep", sleep)
    calls = []

    def handle(request):
        calls.append(request)
        if len(calls) == 3:
            return httpx.Response(200, json={"data": [row()]})
        if failure == "timeout":
            raise httpx.ReadTimeout("timeout")
        if failure in {"rate_limit", "server"}:
            return httpx.Response(429 if failure == "rate_limit" else 503)
        if failure == "api_error":
            return httpx.Response(200, json={"error": "等下，系统限流了，过一会儿再来。"})
        if failure == "invalid_rows":
            return httpx.Response(200, json={"data": {}})
        return httpx.Response(200, text="invalid json")

    await use_transport(plugin, handle)
    assert (await plugin._search("银发", "二次元"))[0]["id"] == row()["id"]
    assert len(calls) == 3
    assert all(request.url == calls[0].url for request in calls)
    assert [call.args[0] for call in sleep.await_args_list] == [1, 2]


async def test_search_stops_after_three_failures_and_does_not_retry_empty_results(plugin, monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr("qq_plugins.pictures.plugin.asyncio.sleep", sleep)
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, json={"error": "限流"})

    await use_transport(plugin, handle)
    with pytest.raises(ValueError, match="picture API error"):
        await plugin._search("", "二次元")
    assert len(calls) == 3
    assert sleep.await_count == 2

    calls.clear()
    sleep.reset_mock()

    def empty(request):
        calls.append(request)
        return httpx.Response(200, json={"data": []})

    await use_transport(plugin, empty)
    assert await plugin._search("", "二次元") == []
    assert len(calls) == 1
    sleep.assert_not_awaited()


async def test_real_photo_request_is_not_misrepresented_as_illustration(plugin):
    plugin._search = AsyncMock()
    assert "不支持真人写真" in await plugin.cmd_pictures(context(["真人"]))
    plugin._search.assert_not_awaited()


async def test_provider_error_is_not_treated_as_empty_success(plugin):
    await use_transport(plugin, lambda _: httpx.Response(200, json={"error": "upstream failure", "data": []}))
    assert "暂时不可用" in await plugin.cmd_pictures(context())


async def test_duplicate_images_are_not_sent_twice_in_one_request(plugin):
    def handle(request):
        if str(request.url).startswith(API_URL):
            return httpx.Response(200, json={"data": [row(), row()]})
        return httpx.Response(200, content=sample_image(), headers={"content-type": "image/jpeg"})

    await use_transport(plugin, handle)
    ctx = context(["2"])
    assert await plugin.cmd_pictures(ctx) is None
    delivered_pdf(ctx, 1)
    assert "其余图片暂时无法获取" in ctx.reply.await_args.args[0]


@pytest.mark.parametrize("args", [["0"], ["21"], ["-1"], ["二次元", "2", "x" * 81]])
async def test_bad_inputs_do_not_request_network(plugin, args):
    plugin._search = AsyncMock()
    assert "用法" in await plugin.cmd_pictures(context(args))
    plugin._search.assert_not_awaited()


async def test_empty_results_timeout_partial_success_and_send_failure(plugin):
    plugin._search = AsyncMock(return_value=[])
    assert "没有找到" in await plugin.cmd_pictures(context())
    plugin._cooldowns.clear()
    plugin._search.side_effect = httpx.ReadTimeout("timeout")
    assert "暂时不可用" in await plugin.cmd_pictures(context())
    plugin._cooldowns.clear()
    plugin._search.side_effect = None
    plugin._search.return_value = [row(), row(23456789)]
    plugin._image = AsyncMock(side_effect=[sample_image(), b"corrupted image"])
    ctx = context(["2"])
    assert await plugin.cmd_pictures(ctx) is None
    delivered_pdf(ctx, 1)
    assert "其余图片暂时无法获取" in ctx.reply.await_args.args[0]
    plugin._cooldowns.clear()
    plugin._image.side_effect = None
    plugin._image.return_value = sample_image()
    ctx = context()
    ctx.reply_file.side_effect = RuntimeError("private transport details")
    assert await plugin.cmd_pictures(ctx) == "图图 PDF 发送失败，请稍后再试。"
    ctx.reply_file.assert_awaited_once()
    ctx.reply.assert_awaited_once_with("收到，正在找图…", quote=False)


async def test_ai_tool_uses_context_and_does_not_duplicate_send(plugin):
    assert "QQ 对话" in await plugin.search_pictures()
    plugin._search = AsyncMock(return_value=[row()])
    plugin._image = AsyncMock(return_value=sample_image())
    ctx = context(["1"])
    token = set_ai_tool_context(ctx)
    try:
        assert "PDF 已发送" in await plugin.search_pictures(query="人像", style="二次元", count=1)
    finally:
        reset_ai_tool_context(token)
    delivered_pdf(ctx, 1)


@pytest.mark.parametrize("via_ai", [False, True])
async def test_no_tags_selects_one_preset_and_sends_images(plugin, monkeypatch, via_ai):
    selections = []

    def choose(population):
        selections.append(population)
        return "黒タイツ"

    monkeypatch.setattr("qq_plugins.pictures.plugin.random.choice", choose)
    plugin._search = AsyncMock(return_value=[row()])
    plugin._image = AsyncMock(return_value=sample_image())
    ctx = context(["1"])
    if via_ai:
        token = set_ai_tool_context(ctx)
        try:
            assert "PDF 已发送" in await plugin.search_pictures(query="   ", count=1)
        finally:
            reset_ai_tool_context(token)
    else:
        assert await plugin.cmd_pictures(ctx) is None
    assert selections == [RANDOM_TAGS]
    plugin._search.assert_awaited_once_with("女の子 黒タイツ", "二次元", 1, 2)
    delivered_pdf(ctx, 1)


async def test_explicit_tags_are_preserved_without_random_selection(plugin, monkeypatch):
    def unexpected_choice(*_):
        pytest.fail("Explicit tags must not select presets")

    monkeypatch.setattr("qq_plugins.pictures.plugin.random.choice", unexpected_choice)
    plugin._search = AsyncMock(return_value=[row()])
    plugin._image = AsyncMock(return_value=sample_image())
    assert await plugin.cmd_pictures(context(["1", "银发"])) is None
    plugin._search.assert_awaited_once_with("银发", "二次元", 1, 2)


@pytest.mark.parametrize("body,content_type", [(b"", "image/jpeg"), (b"html", "text/html"), (b"x" * (MAX_IMAGE_BYTES + 1), "image/png")], ids=["empty", "html", "oversized"])
async def test_invalid_downloads_are_rejected(plugin, body, content_type):
    await use_transport(plugin, lambda _: httpx.Response(200, content=body, headers={"content-type": content_type}))
    with pytest.raises(ValueError):
        await plugin._image(row()["path"])


@pytest.mark.parametrize("count", [1, 2, 3, 10, 20])
@pytest.mark.parametrize("via_ai", [False, True])
async def test_batch_delivery_always_uses_one_encrypted_pdf(plugin, count, via_ai):
    rows = [row(12345678 + i) for i in range(count)]
    plugin._search = AsyncMock(return_value=rows)
    plugin._image = AsyncMock(return_value=sample_image())
    ctx = context([str(count), "银发"])
    if via_ai:
        token = set_ai_tool_context(ctx)
        try:
            assert "PDF 已发送" in await plugin.search_pictures(query="银发", count=count)
        finally:
            reset_ai_tool_context(token)
    else:
        assert await plugin.cmd_pictures(ctx) is None
    plugin._search.assert_awaited_once_with("银发", "二次元", count, 2)
    assert plugin._image.await_count == count
    assert list(plugin._recent) == [item["id"] for item in rows]
    ctx.reply_segments.assert_not_awaited()
    ctx.reply_forward.assert_not_awaited()
    ctx.reply.assert_awaited_once_with("收到，正在找图…", quote=False)
    doc = delivered_pdf(ctx, count)
    for page, item in zip(doc.pages, rows, strict=True):
        assert page["/Annots"][0].get_object()["/A"]["/URI"] == item["source"]


@pytest.mark.parametrize("group_id", [98765, None])
async def test_ai_pdf_uses_file_action_for_source_conversation(plugin, group_id):
    transport = MessageWebSocketService()
    transport._send_action = AsyncMock(return_value=SimpleNamespace(ok=True))
    transport.send_text = AsyncMock()
    host = QqBotService()
    host._message_service = transport
    message = SimpleNamespace(message_id=0, user_id=12345, plain_text="来一张图图")
    message.message_type = "group" if group_id is not None else "private"
    message.group_id = group_id
    ctx = AiToolContext(host=host, message=message)
    plugin._search = AsyncMock(return_value=[row()])
    plugin._image = AsyncMock(return_value=sample_image())
    token = set_ai_tool_context(ctx)
    try:
        assert "PDF 已发送" in await plugin.search_pictures(count=1)
    finally:
        reset_ai_tool_context(token)
    assert ctx.sent_media
    transport._send_action.assert_awaited_once()
    action, params = transport._send_action.await_args.args
    if group_id is not None:
        assert action == "upload_group_file" and params["group_id"] == group_id
    else:
        assert action == "upload_private_file" and params["user_id"] == message.user_id
    assert re.fullmatch(r"\d{8}_\d{6}_\d{6}（密码1）\.pdf", params["name"])
    assert params["file"].startswith("base64://")
    transport.send_text.assert_not_awaited()


async def test_batch_skips_failed_candidates_and_can_send_all_ten(plugin):
    plugin._search = AsyncMock(return_value=[row(12345678 + i) for i in range(14)])
    plugin._image = AsyncMock(side_effect=[ValueError("bad image")] * 4 + [sample_image()] * 10)
    ctx = context(["10"])
    assert await plugin.cmd_pictures(ctx) is None
    delivered_pdf(ctx, 10)
    assert plugin._image.await_count == 14


@pytest.mark.parametrize("timeout", [False, True])
async def test_short_or_timed_out_batch_still_packages_downloaded_images(plugin, timeout):
    plugin._search = AsyncMock(return_value=[row(12345678 + i) for i in range(4 if timeout else 2)])
    images = [sample_image()] * 2
    plugin._image = AsyncMock(side_effect=images + [TimeoutError(), TimeoutError()] if timeout else images)
    ctx = context(["10"])
    assert await plugin.cmd_pictures(ctx) is None
    delivered_pdf(ctx, 2)
    ctx.reply.assert_awaited_with("已发送 2 张插画的 PDF，其余图片暂时无法获取。", quote=False)
    assert len(plugin._recent) == 2


async def test_file_failure_does_not_record_or_claim_delivery(plugin):
    plugin._search = AsyncMock(return_value=[row(12345678 + i) for i in range(4)])
    plugin._image = AsyncMock(return_value=sample_image())
    ctx = context(["4"])
    ctx.reply_file.side_effect = RuntimeError("upload failed")
    assert await plugin.cmd_pictures(ctx) == "图图 PDF 发送失败，请稍后再试。"
    assert not plugin._recent
    ctx.reply_segments.assert_not_awaited()


async def test_no_downloaded_images_does_not_send_empty_pdf(plugin):
    plugin._search = AsyncMock(return_value=[row()])
    plugin._image = AsyncMock(side_effect=ValueError("bad image"))
    ctx = context(["10"])
    assert "暂时不可用" in await plugin.cmd_pictures(ctx)
    ctx.reply_file.assert_not_awaited()


async def test_legacy_source_includes_ai_mixed_cast_and_scenery(plugin):
    await use_transport(plugin, lambda _: httpx.Response(200, json={"data": [
        row(tags=["风景"]), row(23456789, tags=["女の子", "男の子"]), row(34567890, aiType=2),
    ]}))
    assert {item["id"] for item in await plugin._search("", "二次元", 10)} == {"12345678_p0", "23456789_p0", "34567890_p0"}


async def test_twenty_images_refill_legacy_candidates_after_short_results_and_timeouts(plugin):
    first = [row(12345678 + i) for i in range(8)]
    second = first + [row(23456789 + i) for i in range(14)]
    plugin._search = AsyncMock(side_effect=[first, second])
    plugin._image = AsyncMock(side_effect=[TimeoutError()] * 2 + [sample_image()] * 20)
    ctx = context(["20", "银发"])

    assert await plugin.cmd_pictures(ctx) is None
    assert plugin._search.await_count == 2
    assert plugin._image.await_count == 22
    delivered_pdf(ctx, 20)


async def test_untagged_pixiv_request_fills_short_batch_using_more_presets(plugin):
    plugin._pixiv = AsyncMock()
    plugin._search = AsyncMock(side_effect=[
        [row(12345678 + i) for i in range(9)],
        [row(23456789 + i) for i in range(11)],
    ])
    plugin._image = AsyncMock(return_value=sample_image())
    ctx = context(["20"])

    assert await plugin.cmd_pictures(ctx) is None
    query, _, missing, _ = plugin._search.await_args.args
    assert query.startswith("女の子 ") and len(query.split("|")) == 4
    assert missing == 11
    delivered_pdf(ctx, 20)
