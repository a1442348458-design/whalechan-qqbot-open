"""公开 QQ 头像，有限缓存和下载上限；失败时使用昵称占位。"""

import asyncio
import time
from collections import OrderedDict
from io import BytesIO

import httpx
from PIL import Image, ImageDraw

from app.modules.qqbot.core.help_image import _load_font

_cache = OrderedDict()
_downloads = asyncio.Semaphore(4)
MAX_BYTES = 2 * 1024 * 1024


def placeholder(nickname):
    image = Image.new("RGB", (256, 256), "#E8E1F5")
    draw = ImageDraw.Draw(image)
    draw.ellipse((18, 18, 238, 238), fill="#75639D")
    draw.text((128, 128), (nickname or "鹿")[0], font=_load_font(100), fill="#FFF9EA", anchor="mm")
    return image


def decode_avatar(content):
    with Image.open(BytesIO(content)) as image:
        if image.width * image.height > 2048 * 2048:
            raise ValueError("avatar too large")
        return image.convert("RGB")


async def avatar(user_id, nickname):
    cached = _cache.get(user_id)
    if cached and time.monotonic() - cached[0] < 600:
        return cached[1].copy()
    async with _downloads:
        try:
            async with httpx.AsyncClient(timeout=4, follow_redirects=False) as client:
                async with client.stream("GET", f"https://q1.qlogo.cn/g?b=qq&nk={int(user_id)}&s=640") as response:
                    response.raise_for_status()
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > MAX_BYTES:
                            raise ValueError("avatar too large")
            image = await asyncio.to_thread(decode_avatar, bytes(content))
        except (httpx.HTTPError, ValueError, OSError, Image.DecompressionBombError):
            return placeholder(nickname)
    _cache[user_id] = (time.monotonic(), image)
    _cache.move_to_end(user_id)
    while len(_cache) > 128:
        _cache.popitem(last=False)
    return image.copy()
