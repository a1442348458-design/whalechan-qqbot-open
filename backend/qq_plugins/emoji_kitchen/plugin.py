"""自动检测两个 Emoji 并发送 Emoji Kitchen 组合图。"""

import base64
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

import httpx

from app.core.logger import logger
from app.modules.qqbot.core.base import MessageSourceContext, QQPlugin

from .reader import KitchenReader

_EMOJI_RANGES = ((0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0x2300, 0x23FF), (0x2B00, 0x2BFF))
_MAX_CACHE = 32
_COOLDOWN = 20.0


def _is_emoji(char: str) -> bool:
    code = ord(char)
    return any(start <= code <= end for start, end in _EMOJI_RANGES)


def _extract(text: str) -> list[str]:
    """提取两个简单 Emoji，保留肤色修饰符和变体选择符。"""
    found: list[str] = []
    current = ""
    for char in text:
        if _is_emoji(char):
            if current:
                found.append(current)
            current = char
        elif current and (ord(char) in (0xFE0E, 0xFE0F) or 0x1F3FB <= ord(char) <= 0x1F3FF):
            current += char
        elif current:
            found.append(current)
            current = ""
    if current:
        found.append(current)
    return found


class EmojiKitchenPlugin(QQPlugin):
    def __init__(self, meta: Any, context: Any) -> None:
        super().__init__(meta, context)
        self._reader = KitchenReader(Path(context.plugin_dir) / "data" / "data.ekbf")
        self._image_cache: OrderedDict[str, str] = OrderedDict()
        self._last_sent: dict[str, float] = {}

    async def on_message(self, ctx: MessageSourceContext) -> None:
        text = (getattr(ctx.message, "plain_text", "") or "").strip()
        if not text or len(text) > 24 or not ctx.is_group and not ctx.user_id:
            return
        emojis = _extract(text)
        if len(emojis) != 2 or re.sub(r"[\s\uFE0E\uFE0F]", "", text) != "".join(emojis):
            return
        combo = self._reader.lookup(*emojis)
        if combo is None:
            return
        key = f"group:{ctx.group_id}" if ctx.is_group else f"private:{ctx.user_id}"
        now = time.monotonic()
        if now - self._last_sent.get(key, 0) < _COOLDOWN:
            return
        url = self._url(*combo)
        try:
            image = await self._get_image(url)
            await ctx.reply_segments([{"type": "image", "data": {"file": f"base64://{image}"}}])
            self._last_sent[key] = now
        except Exception as exc:  # noqa: BLE001
            logger.warning("Emoji Kitchen 组合图发送失败: {}", type(exc).__name__)

    @staticmethod
    def _url(left: str, right: str, date: str) -> str:
        left_code = "-".join(f"u{part}" for part in left.split("-"))
        right_code = "-".join(f"u{part}" for part in right.split("-"))
        return f"https://www.gstatic.com/android/keyboard/emojikitchen/{date}/{left_code}/{left_code}_{right_code}.png"

    async def _get_image(self, url: str) -> str:
        if url in self._image_cache:
            self._image_cache.move_to_end(url)
            return self._image_cache[url]
        async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as client:
            response = await client.get(url)
            response.raise_for_status()
        if not response.headers.get("content-type", "").startswith("image/") or len(response.content) > 4 * 1024 * 1024:
            raise ValueError("组合图响应不是有效图片")
        encoded = base64.b64encode(response.content).decode("ascii")
        self._image_cache[url] = encoded
        self._image_cache.move_to_end(url)
        while len(self._image_cache) > _MAX_CACHE:
            self._image_cache.popitem(last=False)
        return encoded
