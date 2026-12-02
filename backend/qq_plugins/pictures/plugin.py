"""Pixiv 反代插画搜索；未配置时兼容原有 Lolicon 图源。"""

import asyncio
import random
import re
import time
from collections import OrderedDict, deque
from pathlib import Path

import httpx
from PIL import Image

from app.core.logger import logger
from app.modules.qqbot.core.base import CommandContext, MessageSourceContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.core.pdf import PDF_PASSWORD, pdf_filename

from .pdf import pdf_attachment, picture_page
from .pixiv_source import PixivSource

API_URL = "https://api.lolicon.app/setu/v2"
STYLES = {"二次元", "不限"}
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PICTURES = 20
DEFAULT_PICTURES = 3
# 判断消息里是否明确说了张数（用于避免模型保守地只传 1 张）
_EXPLICIT_COUNT = re.compile(r"\d|[一两二三四五六七八九十]+\s*张")
RANDOM_TAGS = (
    "黒タイツ", "白タイツ", "ニーソックス", "ストッキング", "網タイツ", "ガーターベルト", "ブーツ", "ハイヒール",
    "メイド", "スーツ", "チャイナドレス", "ドレス", "ワンピース", "ニット", "セーター", "パーカー",
    "和服", "着物", "浴衣", "ゴシック", "レース", "フリル", "手袋", "オフショルダー",
    "銀髪", "白髪", "黒髪", "金髪", "赤髪", "青髪", "ピンク髪", "紫髪",
    "ポニーテール", "ロングヘア", "ショートヘア", "ボブカット", "三つ編み", "ウェーブヘア", "眼鏡", "イヤリング",
)
IMAGE_URL = re.compile(r"https://i\.pixiv\.re/(?:img-master|img-original)/img/(?:[0-9]+/){6}([0-9]+)_p([0-9]+)(?:_master1200)?\.(?:jpg|jpeg|png|webp|gif)")
USAGE = (
    "用法：我要图图 [二次元/不限] [1–20] [标签]\n"
    f"默认 3 张，包含 AI 作品。统一发送一份 PDF，打开密码为 {PDF_PASSWORD}。例如：我要图图 20 银发。"
)



class PicturesPlugin(QQPlugin):
    async def on_load(self) -> None:
        config_path = Path(self.context.plugin_dir).resolve().parents[1] / "env" / "pixiv.local"
        self._pixiv = PixivSource(config_path) if config_path.is_file() else None
        self._client = httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False)
        self._fallback_client = httpx.AsyncClient(timeout=20, follow_redirects=False)
        self._cooldowns: OrderedDict[int, float] = OrderedDict()
        self._recent: deque[str] = deque(maxlen=200)
        self._downloads = asyncio.Semaphore(2)

    async def on_unload(self) -> None:
        if self._pixiv:
            await self._pixiv.close()
        await self._client.aclose()
        await self._fallback_client.aclose()

    def get_keywords(self) -> dict[str, str]:
        return {"我要图图": "搜索插画，可指定数量和标签"}

    @command("我要图图", help=f"搜索插画，默认3张，最多20张，发送 PDF（密码 {PDF_PASSWORD}）", usage="#我要图图 [二次元/不限] [1–20] [标签]")
    async def cmd_pictures(self, ctx: CommandContext) -> str | None:
        return await self._from_command(ctx)

    async def on_keyword(self, ctx: CommandContext) -> str | None:
        return await self._from_command(ctx)

    async def _from_command(self, ctx: CommandContext) -> str | None:
        parts = list(ctx.args)
        style = parts.pop(0) if parts and parts[0] in STYLES | {"真人"} else "二次元"
        count = DEFAULT_PICTURES
        if parts and re.fullmatch(r"[+-]?\d+", parts[0]):
            try:
                count = int(parts.pop(0))
            except ValueError:
                return USAGE
        return await self._send(ctx, " ".join(parts), style, count, secret=2)

    @ai_tool(name="search_pictures", description=(
        "当用户表达想看或索要美女、美图、色图、涩图、图图、二次元插画或壁纸时，优先调用本工具直接找图发送，"
        "例如「想看美女」「来张色图」「发点美图」「我要图图」。在找图话题里，用户每次说「再来一张」都重新调用本工具。"
        "用户未指定标签（如「来点图图」）时直接调用本工具，query 留空；工具会自动从黑丝、白丝、女仆、银发等女性角色标签随机抽取一个，并附加女性角色条件搜索发送图片，无需询问用户想搜什么。"
        "不要把「美女」「色图」「美图」等泛称直接作为标签，避免找不到结果；"
        "有明确发色、角色、服装等特征时再填写对应标签；要求真人时应说明当前图库只支持插画，不要冒充真人图片。"
        "query 填标签，空格分隔最多3组表示 AND，同组用|分隔表示 OR；支持中文标签。"
        f"style 为二次元或不限；count 为1–20，默认3张，用户没明确说数量时不要传1；所有插画合为一份 PDF，打开密码为 {PDF_PASSWORD}。"
        "默认允许 AI 图片；无标签时随机搜索女性角色插画。用户明确指定标签时按其条件搜索。"
        "Pixiv 默认收藏数大于100，包含 AI 作品，排除漫画、标注为草稿的作品，筛选高清图片并优先高收藏随机选图；无符合条件时不要声称已找到。"
        "secret 为 0（仅普通）、1（仅秘密内容）或 2（混合，默认）。用户明确要求仅普通或仅秘密时，分别传 0 或 1。"
    ))
    async def search_pictures(self, query: str = "", style: str = "二次元", count: int = DEFAULT_PICTURES, secret: int = 2) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中使用"
        # 模型有时会保守地传 1；用户没明确说张数时按默认张数补齐
        if count < DEFAULT_PICTURES and not _EXPLICIT_COUNT.search(ctx.message.plain_text or ""):
            count = DEFAULT_PICTURES
        return await self._send(ctx, query, style, count, secret) or "图图 PDF 已发送。"

    async def _search(self, query: str, style: str, count: int = 1, secret: int = 0) -> list[dict]:
        if self._pixiv:
            return await self._pixiv.search(query, count, secret, self._recent)
        params = [("r18", str(secret)), ("num", str(count)), ("size", "regular"),
                  ("excludeAI", "false"), ("proxy", "i.pixiv.re")]
        params.extend(("tag", tag) for tag in query.split())
        for attempt, client in enumerate((self._client, self._fallback_client, self._fallback_client)):
            try:
                response = await client.get(API_URL, params=params)
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or payload.get("error"):
                    raise ValueError("picture API error")
                rows = payload.get("data", [])
                if not isinstance(rows, list):
                    raise ValueError("invalid picture list")
                break
            except (httpx.HTTPError, ValueError) as exc:
                if attempt == 2:
                    raise
                logger.warning("我要图图查询失败，准备第 {} 次重试: {}", attempt + 1, type(exc).__name__)
                await asyncio.sleep(attempt + 1)
        safe = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            # 按请求的秘密参数过滤：0=仅普通，1=仅秘密，2=混合
            classification = row.get("r18")
            if type(classification) not in (bool, int) or classification not in (0, 1):
                continue
            is_secret = bool(classification)
            if secret == 0 and is_secret:
                continue
            if secret == 1 and not is_secret:
                continue
            # secret == 2 时两者都保留
            pid, page = row.get("pid"), row.get("p")
            urls = row.get("urls")
            path = urls.get("regular", "") if isinstance(urls, dict) else ""
            match = IMAGE_URL.fullmatch(path) if isinstance(path, str) else None
            if type(pid) is not int or pid <= 0 or type(page) is not int or page < 0 or not match:
                continue
            if (int(match.group(1)), int(match.group(2))) != (pid, page):
                continue
            identifier = f"{pid}_p{page}"
            if any(item["id"] == identifier for item in safe):
                continue
            safe.append({"id": identifier, "path": path, "source": f"https://www.pixiv.net/artworks/{pid}",
                         "title": str(row.get("title") or "插画")[:120], "author": str(row.get("author") or "未知作者")[:80]})
        random.shuffle(safe)
        return sorted(safe, key=lambda row: row["id"] in self._recent)

    async def _image(self, url: str) -> bytes:
        if self._pixiv:
            return await self._pixiv.image(url, MAX_IMAGE_BYTES)
        if not IMAGE_URL.fullmatch(url):
            raise ValueError("invalid image URL")
        for index, client in enumerate((self._client, self._fallback_client)):
            try:
                async with client.stream("GET", url) as response:
                    response.raise_for_status()
                    if response.headers.get("content-type", "").split(";", 1)[0] not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
                        raise ValueError("invalid image type")
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(content) + len(chunk) > MAX_IMAGE_BYTES:
                            raise ValueError("image too large")
                        content.extend(chunk)
                    if not content:
                        raise ValueError("empty image")
                    return bytes(content)
            except httpx.HTTPError:
                if index:
                    raise
        raise ValueError("image download failed")

    async def _try_page(self, row: dict) -> bytes | None:
        try:
            async with asyncio.timeout(12):
                image = await self._image(row["path"])
                return await asyncio.to_thread(picture_page, image, row)
        except (httpx.HTTPError, OSError, ValueError, Image.DecompressionBombError):
            return None

    async def _send(self, ctx: MessageSourceContext, query: str, style: str, count: int, secret: int = 0) -> str | None:
        query = query.strip()
        if style == "真人":
            return "当前图片源是 Pixiv 插画图库，不支持真人写真；可用「我要图图 二次元」找插画。"
        if secret not in (0, 1, 2):
            return "秘密 参数只能是 0（普通）、1（仅秘密）或 2（混合）。"
        tags = query.split()
        if (style not in STYLES or not 1 <= count <= MAX_PICTURES or len(query) > 80 or len(tags) > 3
                or any(len(tag.split("|")) > 20 or any(not value for value in tag.split("|")) for tag in tags)):
            return USAGE + "\n标签最多 80 字、3 组；同组最多 20 个 OR 标签。"
        random_query = not query
        if random_query:
            query = "女の子 " + random.choice(RANDOM_TAGS)
        now = time.monotonic()
        if now - self._cooldowns.get(ctx.user_id, -100) < 10:
            return "找图太快啦，请过 10 秒再试。"
        self._cooldowns[ctx.user_id] = now
        self._cooldowns.move_to_end(ctx.user_id)
        while len(self._cooldowns) > 200:
            self._cooldowns.popitem(last=False)
        if ctx.message_id:
            await ctx.reply("收到，正在找图…", quote=False)
        large_request = count > 2
        pages = []
        async with self._downloads:
            try:
                async with asyncio.timeout(120 if large_request else 60):
                    rows = await self._search(query, style, count, secret)
                    seen = set()
                    refill = large_request and (random_query or (bool(rows) and not self._pixiv))
                    refill_query = query
                    if large_request and random_query:
                        selected_tag = query.split()[-1]
                        extra_tags = random.sample([tag for tag in RANDOM_TAGS if tag != selected_tag], 4)
                        refill_query = "女の子 " + "|".join(extra_tags)
                    for attempt in range(3 if refill else 1):
                        if attempt:
                            try:
                                rows = await self._search(refill_query, style, count - len(pages), secret)
                            except (httpx.HTTPError, ValueError):
                                break
                        candidates = []
                        for row in rows:
                            if row["id"] not in seen:
                                seen.add(row["id"])
                                candidates.append(row)
                        while candidates and len(pages) < count:
                            batch_size = min(4, count - len(pages))
                            batch, candidates = candidates[:batch_size], candidates[batch_size:]
                            rendered = await asyncio.gather(*(self._try_page(row) for row in batch))
                            pages.extend((row, page) for row, page in zip(batch, rendered, strict=True) if page is not None)
                        if len(pages) == count:
                            break
                    if not seen:
                        return ("没有找到符合默认筛选的插画（收藏数大于100、高清、非漫画/草稿，包含 AI 作品），试试更简单的标签。"
                                if self._pixiv else "没有找到匹配的插画，试试更简单的标签或减少标签组数。")
            except Exception as exc:
                logger.warning("我要图图获取失败: {}", type(exc).__name__)
            if not pages:
                return "图片接口暂时不可用或图片下载失败，请稍后再试。"
            try:
                file = await asyncio.to_thread(pdf_attachment, pages)
                await ctx.reply_file(file, pdf_filename())
            except Exception as exc:
                logger.warning("我要图图 PDF 发送失败: {}", type(exc).__name__)
                return "图图 PDF 发送失败，请稍后再试。"
        self._recent.extend(row["id"] for row, _ in pages)
        if len(pages) < count:
            confirmation = f"已发送 {len(pages)} 张插画的 PDF，其余图片暂时无法获取。"
            try:
                await ctx.reply(confirmation, quote=False)
            except Exception:
                logger.exception("我要图图发送结果提示失败")
                return confirmation
        return None
