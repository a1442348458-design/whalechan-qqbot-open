"""图库替换顺序与情绪匹配回归；不连接 QQ。"""

import base64
import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from app.modules.qqbot.core.base import PluginContext, PluginMeta
from app.modules.qqbot.emoji.service import EmojiService
from qq_plugins.ai_emoji.install_pack import PACK, install, read_pack
from qq_plugins.ai_emoji.plugin import AiEmojiPlugin


@pytest.mark.asyncio
async def test_pack_is_usable_before_old_gallery_is_retired(tmp_path):
    plugin_dir = tmp_path / "qq_plugins" / "ai_emoji"
    images = plugin_dir / "images"
    images.mkdir(parents=True)
    (images / "old.png").write_bytes(b"original sticker")
    config = plugin_dir / "emojis.json"
    config.write_text(json.dumps({"emojis": [{"file": "old.png", "meaning": "old"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="先导入"):
        install(plugin_dir, clean=True)
    assert (images / "old.png").read_bytes() == b"original sticker"

    assert install(plugin_dir)["old_entries_retained"] == 1
    damaged = images / read_pack()[0]["file"]
    original = damaged.read_bytes()
    damaged.write_bytes(b"incomplete upload")
    with pytest.raises(ValueError, match="不完整"):
        install(plugin_dir, clean=True)
    assert (images / "old.png").exists()
    damaged.write_bytes(original)
    host = SimpleNamespace()
    plugin = AiEmojiPlugin(PluginMeta(name="ai_emoji"), PluginContext(host=host, plugin_dir=plugin_dir, plugin_name="ai_emoji"))
    ctx = SimpleNamespace(reply_segments=AsyncMock())
    for row in read_pack():
        assert "已发送" in await plugin._send_by_emotion(ctx, row["meaning"])
        for tag in row["tags"]:
            assert plugin._match(tag, plugin._load_emojis()), tag
    assert ctx.reply_segments.await_count == 16
    assert (images / "old.png").exists()

    result = install(plugin_dir, clean=True)
    assert result["active"] == 16 and result["removed_old_files"] == 1
    assert not (images / "old.png").exists()
    assert (Path(result["backup"]) / "images" / "old.png").read_bytes() == b"original sticker"
    assert len(plugin._load_emojis()) == 16  # 同一个插件实例按 mtime 即时刷新。
    assert len(list(images.iterdir())) == 16


def test_gallery_preview_is_small_and_preserves_original_alpha():
    path = PACK / "whale_v1_happy.png"
    original = path.read_bytes()
    preview = EmojiService._read_as_data_url(path)
    assert preview.startswith("data:image/webp;base64,")
    content = base64.b64decode(preview.split(",", 1)[1])
    assert len(content) < len(original) // 10
    with Image.open(BytesIO(content)) as image:
        assert max(image.size) <= 512
        assert image.getchannel("A").getextrema() == (0, 255)
    assert path.read_bytes() == original
