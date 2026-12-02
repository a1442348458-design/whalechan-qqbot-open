"""Render game promotion digests as QQ image segments."""

import asyncio
import base64
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageDraw, ImageOps

from app.modules.qqbot.core.help_image import _load_font

from .giveaway import without_urls

WIDTH = 754
ART_SIZE = (154, 88)
PAGE_HEIGHT = 1800
FG = "#f4f7ff"
MUTED = "#a8b9cf"
MINT = "#91f2cf"
AMBER = "#ffd197"


_STEAM_HOSTS = ("shared.fastly.steamstatic.com", "shared.akamai.steamstatic.com")
_COVER_HOSTS = {
    *_STEAM_HOSTS, "cdn.cloudflare.steamstatic.com", "cdn.akamai.steamstatic.com",
    "www.gamerpower.com", "heyboxbj.max-c.com", "imgheybox.max-c.com", "cdn.max-c.com",
}


def _cover_tile(content: bytes) -> Image.Image | None:
    try:
        with Image.open(BytesIO(content), formats=["JPEG", "PNG", "WEBP"]) as source:
            if source.width * source.height <= 6_000_000:
                return ImageOps.pad(source.convert("RGB"), ART_SIZE, Image.Resampling.LANCZOS, color="#21384b")
    except (OSError, ValueError, Image.DecompressionBombError):
        pass
    return None


async def _download_cover(client: httpx.AsyncClient, url: str) -> Image.Image | None:
    try:
        address = urlsplit(url)
        if (
            address.scheme != "https" or address.hostname not in _COVER_HOSTS
            or address.username is not None or address.port not in (None, 443)
        ):
            return None
        async with asyncio.timeout(4), client.stream("GET", url, follow_redirects=False) as response:
            response.raise_for_status()
            content = bytearray()
            async for chunk in response.aiter_bytes(65536):
                content.extend(chunk)
                if len(content) > 2 * 1024 * 1024:
                    return None
        return await asyncio.to_thread(_cover_tile, bytes(content))
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, ValueError):
        return None


async def game_cover(client: httpx.AsyncClient, appid: int | None, urls: tuple[str, ...]) -> Image.Image | None:
    candidates = list(urls)
    if appid:
        candidates.extend(f"https://{host}/store_item_assets/steam/apps/{appid}/header.jpg" for host in _STEAM_HOSTS)
        candidates.append(f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg")
    for url in dict.fromkeys(candidates):
        tile = await _download_cover(client, url)
        if tile is not None:
            return tile
    return None


@lru_cache(maxsize=24)
def _font(size: int, bold: bool = False):
    return _load_font(size, bold=bold)


def _wrap(text: str, size: int, width: int, *, bold: bool = False) -> list[str]:
    font = _font(size, bold)
    lines = []
    for paragraph in without_urls(text).splitlines():
        remaining = " ".join(paragraph.split())
        while remaining:
            end = 1
            while end < len(remaining) and font.getlength(remaining[:end + 1]) <= width:
                end += 1
            if end < len(remaining):
                space = remaining.rfind(" ", 0, end + 1)
                if space >= end * 0.75:
                    end = space
                while end > 1 and remaining[end] in "，。！？；：、）】》」』":
                    end -= 1
            lines.append(remaining[:end].rstrip())
            remaining = remaining[end:].lstrip()
    return lines


def _placeholder(color: str) -> Image.Image:
    tile = Image.new("RGB", ART_SIZE, "#21384b")
    draw = ImageDraw.Draw(tile)
    for radius in (25, 35):
        draw.ellipse((71 - radius, 44 - radius, 71 + radius, 44 + radius), outline="#36516a")
    draw.line([(47, 51), (66, 58), (89, 35)], fill=color, width=2)
    draw.ellipse((59, 51, 73, 65), fill="#21384b", outline=color, width=2)
    draw.ellipse((79, 25, 99, 45), fill="#21384b", outline=color, width=2)
    return tile


def _render_page(cards, height: int, *, free: bool, platform: str, page: int, pages: int, total: int) -> dict:
    color = MINT if free else AMBER
    image = Image.new("RGB", (WIDTH, height), "#101827")
    draw = ImageDraw.Draw(image)

    def text(x, y, value, size, fill=FG, *, bold=False, anchor="lt"):
        draw.text((x, y), value, fill=fill, font=_font(size, bold), anchor=anchor)

    draw.rectangle((0, 0, WIDTH, 194), fill="#152439")
    for index in range(9):
        draw.line((WIDTH - 1, 12 + index * 12, 660 - index * 13, 136), fill="#233750")
    for radius in (36, 46):
        draw.ellipse((672 - radius, 86 - radius, 672 + radius, 86 + radius), outline="#314c69")
    draw.line([(650, 86), (671, 94), (692, 66)], fill="#69c8ee", width=2)
    draw.ellipse((664, 87, 678, 101), fill="#152439", outline="#69c8ee", width=2)
    draw.ellipse((682, 56, 702, 76), fill="#152439", outline="#69c8ee", width=2)
    text(30, 30, f"WHALECHAN  /  {platform.upper()} DEALS", 15, "#88b7d9", bold=True)
    text(29, 61, f"{platform} 优惠速报", 49, bold=True)
    subtitle = "限时免费活动" if free else "国区历史低价"
    if free and platform == "Steam":
        subtitle = "国区限时免费入库"
    text(32, 132, subtitle, 21, MUTED)
    draw.line((0, 194, WIDTH, 194), fill="#29415a")

    draw.rounded_rectangle((31, 220, 34, 242), 2, fill=color)
    text(45, 217, "喜加一" if free else "Steam 国区史低", 24, bold=True)
    count = f"{total} 款" if pages == 1 else f"{total} 款    {page}/{pages}"
    text(725, 222, count, 15, MUTED, anchor="rt")

    mask = Image.new("L", ART_SIZE)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, ART_SIZE[0] - 1, ART_SIZE[1] - 1), 8, fill=255)
    y = 256
    if not cards:
        draw.rounded_rectangle((29, y, 724, y + 86), 13, fill="#182638", outline="#304256")
        text(46, y + 32, f"当前暂无可用的 {platform} 免费领取活动。", 19, MUTED)
        y += 96
    for item, cover, title, description, body_start, card_height in cards:
        draw.rounded_rectangle((29, y, 724, y + card_height - 1), 13, fill="#182638", outline="#304256")
        image.paste(cover if cover is not None else _placeholder(color), (43, y + 16), mask)
        row_y = y + 18
        for title_line in title:
            text(214, row_y, title_line, 25, bold=True)
            row_y += 32
        tag = "限时免费" if free else item["signal"]
        tag_width = 20 + round(_font(14, True).getlength(tag))
        chip_fill = "#17473f" if free else "#44372b"
        draw.rounded_rectangle((214, row_y + 2, 214 + tag_width, row_y + 26), 5, fill=chip_fill)
        text(224, row_y + 6, tag, 14, color, bold=True)
        text(703, y + 17, "¥0" if free else item["price"], 31, color, bold=True, anchor="rt")
        if not free:
            original = item["original_price"]
            text(702, y + 57, original, 15, MUTED, anchor="rt")
            draw.line((702 - _font(15).getlength(original), y + 65, 702, y + 65), fill=MUTED)
            draw.rounded_rectangle((631, y + 79, 704, y + 106), 6, fill=chip_fill)
            text(667, y + 85, f"−{item['discount']}%", 15, color, bold=True, anchor="mt")
        row_y = y + body_start
        for line in description:
            text(44, row_y, line, 18, "#c8d5e5")
            row_y += 26
        y += card_height + 10

    if not free:
        y += 10
        draw.line((30, y, 724, y), fill="#304256")
        text(31, y + 13, "数据来源  小黑盒    ·    价格以 Steam 商店为准", 15, MUTED)
        text(31, y + 35, "群主或管理员可发送「@机器人 关闭史低推送」", 15, MUTED)

    buffer = BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return {"type": "image", "data": {"file": f"base64://{encoded}"}}


def digest_segments(items: list[dict], covers: list[Image.Image | None], *, free: bool, platform: str = "Steam") -> list[dict]:
    base_height = 276 if free else 329
    pages = []
    cards = []
    height = base_height
    for item, cover in zip(items, covers, strict=True):
        title = _wrap(item["title"][:200], 25, 334, bold=True) or [f"{platform} 游戏"]
        description = _wrap(item.get("description") or "暂无游戏介绍。", 18, 660)
        body_start = max(120, 57 + 32 * len(title))
        available = PAGE_HEIGHT - base_height - body_start - 24
        while True:
            # A single game's text can itself span more than one image.
            description_lines = description[:max(1, available // 26)]
            description = description[len(description_lines):]
            card_height = body_start + 14 + 26 * len(description_lines)
            if cards and height + card_height + 10 > PAGE_HEIGHT:
                pages.append((cards, height))
                cards, height = [], base_height
            cards.append((item, cover, title, description_lines, body_start, card_height))
            height += card_height + 10
            if not description:
                break
    pages.append((cards, height if cards else height + 96))

    return [
        _render_page(cards, height, free=free, platform=platform, page=page, pages=len(pages), total=len(items))
        for page, (cards, height) in enumerate(pages, start=1)
    ]
