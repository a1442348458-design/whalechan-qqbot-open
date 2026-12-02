from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest
from jmcomic.jm_exception import MissingAlbumPhotoException
from PIL import Image
from pypdf import PdfReader

from app.modules.qqbot.core.base import AiToolContext, PluginContext, PluginMeta
from app.modules.qqbot.core.pdf import PDF_PASSWORD
from qq_plugins.jmcomic import media, plugin


@pytest.mark.parametrize("api_has_pages", [True, False])
def test_preview_uses_web_chapter_only_when_api_pages_are_empty(monkeypatch, api_has_pages):
    chapter = SimpleNamespace(photo_id="102")

    def save_page(_image, path):
        with Image.new("RGB", (12, 24), "white") as page:
            page.save(path)

    api = Mock()
    api.get_album_detail.return_value = [chapter]
    api.get_photo_detail.return_value = ["api-page"] if api_has_pages else []
    web = Mock()
    web.get_photo_detail.return_value = ["web-page", "next-web-page"]
    image_client = api if api_has_pages else web
    image_client.download_by_image_detail.side_effect = save_page
    new_client = Mock(side_effect=[api, web])
    monkeypatch.setattr(media, "new_client", new_client)

    pdf, page_count = media.preview_pdf("101", page_limit=1)

    assert page_count == 1
    reader = PdfReader(BytesIO(pdf), password=PDF_PASSWORD)
    assert len(reader.pages) == 1
    api.get_photo_detail.assert_called_once_with("102", fetch_album=False)
    if api_has_pages:
        new_client.assert_called_once_with()
        web.get_photo_detail.assert_not_called()
    else:
        assert new_client.call_args_list == [call(), call(impl="html")]
        web.get_photo_detail.assert_called_once_with("102", fetch_album=False)
        api.download_by_image_detail.assert_not_called()
    image_client.download_by_image_detail.assert_called_once()


@pytest.fixture
async def jm_tool(monkeypatch, tmp_path):
    host = SimpleNamespace(send_text=AsyncMock(), send_segments=AsyncMock(), upload_group_file=AsyncMock())
    context = PluginContext(host=host, plugin_dir=tmp_path / "qq_plugins" / "jmcomic", plugin_name="jmcomic")
    instance = plugin.JMComicPlugin(PluginMeta(name="jmcomic"), context)
    ctx = AiToolContext(host=host, message=SimpleNamespace(message_type="group", group_id=123, user_id=456))
    monkeypatch.setattr(plugin, "get_ai_tool_context", lambda: ctx)
    monkeypatch.setattr(plugin.random, "sample", lambda albums, count: albums[:count])
    await instance.on_load()
    try:
        yield instance, ctx
    finally:
        await instance.on_unload()


async def test_random_preview_skips_missing_and_empty_albums(jm_tool, monkeypatch):
    instance, ctx = jm_tool
    ranking = Mock(return_value=[(350234, ""), (101, ""), ("101", ""), (102, ""), (103, ""), (104, "")])
    preview = Mock(side_effect=[MissingAlbumPhotoException("missing", {}), (b"", 0), (b"pdf", 6)])
    monkeypatch.setattr(plugin, "ranking", ranking)
    monkeypatch.setattr(plugin, "preview_pdf", preview)

    assert await instance.jm_random_preview() == "已上传 JM103 试读 PDF，共 6 页。"
    ranking.assert_called_once_with("month", 50)
    assert preview.call_args_list == [call("101"), call("102"), call("103")]
    ctx.host.upload_group_file.assert_awaited_once()
    assert ctx.sent_media


async def test_random_preview_stops_after_five_empty_albums(jm_tool, monkeypatch):
    instance, ctx = jm_tool
    monkeypatch.setattr(plugin, "ranking", Mock(return_value=[(album, "") for album in range(101, 107)]))
    preview = Mock(return_value=(b"", 0))
    monkeypatch.setattr(plugin, "preview_pdf", preview)

    assert await instance.jm_random_preview() == "本次抽到的作品暂时都无法生成试读，请再试一次。"
    assert preview.call_args_list == [call(str(album)) for album in range(101, 106)]
    ctx.host.upload_group_file.assert_not_awaited()


async def test_specific_preview_only_checks_requested_album(jm_tool, monkeypatch):
    instance, ctx = jm_tool
    ranking = Mock()
    preview = Mock(return_value=(b"", 0))
    monkeypatch.setattr(plugin, "ranking", ranking)
    monkeypatch.setattr(plugin, "preview_pdf", preview)

    assert await instance.jm_preview("101") == "这部作品没有可预览的页面。"
    preview.assert_called_once_with("101")
    ranking.assert_not_called()
    ctx.host.upload_group_file.assert_not_awaited()
