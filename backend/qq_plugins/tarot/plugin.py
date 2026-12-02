"""塔罗牌占卜插件：抽一张韦特塔罗牌（随机正/逆位），生成「牌面 + 解读」合成图发送。

素材来源
--------
- 牌面图：Rider-Waite-Smith 韦特塔罗（1909 年出版，**公有领域**），取自
  `mixvlad/TarotCards <https://github.com/mixvlad/TarotCards>`_（MIT；rider-waite 牌组注释为 Public Domain）；
  下载/压缩脚本见 ``tools/fetch_cards.py``。
- 牌义：基于韦特传统整理，存于 ``tarot_data.json``（78 张，含正/逆位关键词与解读）。

用法
----
- ``#塔罗 [问题]``          抽一张塔罗牌（问题可选，会附带在卡片前）
- 关键词「塔罗」「塔罗牌」   直接触发（无需 # 或 @）
- AI 工具 ``draw_tarot``    对话中由 AI 按用户意图调用
"""

import base64
import io
import json
import random
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from app.core.logger import logger
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command, get_ai_tool_context

# 合成图样式（画布宽取牌面宽；文字区在牌面下方）
_BG = (252, 250, 245)          # 米白背景
_COLOR_TITLE = (48, 44, 40)    # 标题
_COLOR_KW = (156, 118, 66)     # 关键词（暖棕）
_COLOR_BODY = (62, 58, 54)     # 正文
_PAD = 26
_LINE_HEIGHT = 36

# 字体候选（Windows / Linux 常见中文字体）
# 注意：不要加入 DejaVu 等「非 CJK」字体——宿主机原生部署（Ubuntu 自带 fonts-dejavu）下该路径真实存在，
# 会排在自带中文字体之前被优先命中，其无中文字形导致中文渲染成方块/乱码（Docker slim 镜像无 /usr/share/fonts 故不复现）。
_FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
)


class TarotPlugin(QQPlugin):
    """塔罗牌占卜插件（韦特塔罗 78 张，正/逆位）"""

    def __init__(self, meta: Any, context: Any) -> None:
        super().__init__(meta, context)
        self._base: Path = Path(context.plugin_dir)
        self._cards_dir: Path = self._base / "cards"
        self._cards: list[dict[str, Any]] = []
        self._font_path: str = ""

    async def on_load(self) -> None:
        self._load_data()
        candidates = list(_FONT_CANDIDATES)
        # 仓库自带的中文字体（随 backend 一起部署，系统字体都命中不到时兜底），与帮助图/群日报同一字体
        candidates.append(str(self._base.parent / "petpet" / "data" / "fonts" / "MiSans-Bold.ttf"))
        self._font_path = next((p for p in candidates if Path(p).is_file()), "")
        logger.info("tarot 插件已加载: {} 张牌 | 字体={}", len(self._cards), self._font_path or "PIL 默认字体")

    def _load_data(self) -> None:
        """读取牌义数据（tarot_data.json）；加载失败时插件仍可用但抽牌会报错提示。"""
        path = self._base / "tarot_data.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._cards = [c for c in data.get("cards", []) if c.get("file") and c.get("upright") and c.get("reversed")]
        except (OSError, json.JSONDecodeError) as e:
            logger.error("tarot 牌义数据加载失败: {}", e)
            self._cards = []

    # ── 命令 / 关键词 / AI 工具 ──

    @command("塔罗", help="抽一张塔罗牌", usage="#塔罗 [想问的问题]")
    async def cmd_tarot(self, ctx: CommandContext) -> str | None:
        await self._draw_and_send(ctx, ctx.args_text.strip())
        return None  # 图片已由插件自行发送，不再自动回复文本

    def get_keywords(self) -> dict[str, str]:
        """关键词触发：直接说「塔罗」「塔罗牌」即可抽牌"""
        return {"塔罗": "抽一张塔罗牌", "塔罗牌": "抽一张塔罗牌"}

    async def on_keyword(self, ctx: CommandContext) -> str | None:
        await self._draw_and_send(ctx, ctx.args_text.strip())
        return None  # 同上：已自行发送

    @ai_tool(
        name="draw_tarot",
        description=(
            "抽一张塔罗牌并发送「牌面 + 解读」图片到当前会话（随机正位或逆位，牌义为韦特塔罗传统解读）。"
            "当用户想占卜、问运势、抽塔罗、想听某件事的启示时调用。"
            "参数 question：用户想问的问题（可留空，仅抽牌不做针对性解读）。"
        ),
    )
    async def tool_draw_tarot(self, question: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        return await self._draw_and_send(ctx, (question or "").strip())

    # ── 核心：抽牌 → 合成 → 发送 ──

    async def _draw_and_send(self, ctx: Any, question: str) -> str:
        """抽牌并发送合成图；返回结果描述（供 AI 工具作为工具结果使用）。"""
        if not self._cards:
            text = "塔罗牌数据未加载（缺少 tarot_data.json），请检查插件目录"
            await ctx.reply(text)
            return text

        card = random.choice(self._cards)
        upright = random.choice((True, False))
        try:
            image = self._compose(card, upright)
        except Exception as e:  # noqa: BLE001
            logger.exception("tarot 合成图失败: {} | {}", card.get("name"), e)
            text = "塔罗牌生成失败了，稍后再试试吧"
            await ctx.reply(text)
            return text

        b64 = base64.b64encode(image).decode()
        segments: list[dict[str, Any]] = []
        if question:
            segments.append({"type": "text", "data": {"text": f"关于「{question}」："}})
        segments.append({"type": "image", "data": {"file": f"base64://{b64}"}})
        await ctx.reply_segments(segments)

        position = "正位" if upright else "逆位"
        desc = card["upright"]["meaning"] if upright else card["reversed"]["meaning"]
        logger.debug("tarot 已发送: {}({})", card.get("name"), position)
        return f"已发送塔罗牌「{card['name']} · {position}」及解读：{desc}"

    # ── 合成图 ──

    def _compose(self, card: dict[str, Any], upright: bool) -> bytes:
        """合成「牌面（逆位旋转 180°） + 解读文字」图片。"""
        with Image.open(self._cards_dir / str(card["file"])) as raw:
            face = raw.convert("RGB")
        if not upright:
            face = face.rotate(180)

        width, face_h = face.size
        info: dict[str, Any] = card["upright"] if upright else card["reversed"]
        pos_label = "正位" if upright else "逆位"
        title = f"{card['name']} · {pos_label}"
        keywords = " ｜ ".join(str(k) for k in info.get("keywords", []))
        meaning = str(info.get("meaning", ""))

        font_title = self._font(34)
        font_kw = self._font(23)
        font_body = self._font(23)

        lines = self._wrap(meaning, font_body, width - _PAD * 2)
        text_height = 26 + 46 + 38 + len(lines) * _LINE_HEIGHT + 24

        canvas = Image.new("RGB", (width, face_h + text_height), _BG)
        canvas.paste(face, (0, 0))
        draw = ImageDraw.Draw(canvas)

        y = face_h + 26
        self._draw_centered(draw, title, font_title, _COLOR_TITLE, width, y)
        y += 46
        self._draw_centered(draw, keywords, font_kw, _COLOR_KW, width, y)
        y += 38
        for line in lines:
            draw.text((_PAD, y), line, font=font_body, fill=_COLOR_BODY)
            y += _LINE_HEIGHT

        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=88)
        return buf.getvalue()

    def _font(self, size: int) -> ImageFont.FreeTypeFont:
        if self._font_path:
            try:
                return ImageFont.truetype(self._font_path, size)
            except OSError:
                pass
        return ImageFont.load_default()

    @staticmethod
    def _draw_centered(draw: ImageDraw.ImageDraw, text: str, font: Any, fill: tuple, width: int, y: int) -> None:
        draw.text(((width - draw.textlength(text, font=font)) / 2, y), text, font=font, fill=fill)

    @staticmethod
    def _wrap(text: str, font: Any, max_width: int) -> list[str]:
        """按像素宽度折行（逐字符判断，中文友好）。"""
        lines: list[str] = []
        current = ""
        for ch in text:
            if current and font.getlength(current + ch) > max_width:
                lines.append(current)
                current = ch
            else:
                current += ch
        if current:
            lines.append(current)
        return lines or [""]
