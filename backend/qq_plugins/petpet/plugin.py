"""通用头像表情包引擎（基于 Dituon/petpet 声明式素材）。

素材来源：`Dituon/petpet <https://github.com/Dituon/petpet>`_（6.2 版），其表情由
``data.json`` 声明式配置驱动（头像变形 / 文字 / 帧合成参数），本插件实现一个通用
渲染引擎，直接解析 ``data.json`` 生成图片，无需为每个表情单独写代码。

素材放置：``qq_plugins/petpet/data/``（每个表情一个目录，含 ``*.png`` 帧 + ``data.json``；
另有 ``fonts/`` 字体目录）。新增表情只需把素材目录拷进来，重载插件即自动生效。

命令用法::

    #表情 <表情名> <@某人|QQ号|自己> [文字参数...]
    #表情列表 [关键词]         查看可用表情
    #随机表情 <目标>           随机一个（仅 inRandomList 的表情）
    #随机pet                  随机活跃群友头像与表情（也可不加 #）

    表情名可用目录名或中文别名（data.json 的 alias），如：#表情 咬 @某人、#表情 膜拜 自己。

关键词触发（无需 ``#`` 前缀）：消息首个词命中表情名或中文别名即自动触发，如::

    摸头
    咬 @某人
    膜拜 123456

    （目标与文字参数写法同 #表情 命令）

AI 工具（需插件「作为工具」开关开启）：
- ``generate_petpet(template, qq, text)``  生成并发送指定表情；
- ``list_petpet_templates()``              列出可用表情。
- ``random_active_petpet()``               随机本群最近活跃用户与头像表情。
"""

import asyncio
import base64
import io
import json
import math
import random
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Any

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.core.logger import logger
from app.modules.qqbot.core.base import CommandContext, MessageSourceContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.core.text_box import draw_text_box, system_bold_cjk_font

from .metadata import load_metadata

# ================================================= #
# ******************* 常量 ************************* #
# ================================================= #

# QQ 头像 URL 直取：q1~q4 是 CDN 节点，s=640 大图（公开可访问，无需登录）
_AVATAR_URLS = [f"https://q{n}.qlogo.cn/g?b=qq&nk={{qq}}&s=640" for n in ("1", "2", "3", "4")]
_avatar_cache: OrderedDict[int, tuple[Image.Image, float]] = OrderedDict()
_AVATAR_CACHE_TTL = 600.0  # 10 分钟
_AVATAR_CACHE_MAX = 32

# 字体名 -> 候选字体（先查素材 fonts/ 目录，再查系统字体）
_FONT_ALIASES = {
    "黑体": ["MiSans-Bold.ttf", "simhei.ttf", "msyh.ttc"],
    "宋体": ["simsun.ttc", "msyh.ttc"],
    "雅黑": ["msyh.ttc"],
    "微软雅黑": ["msyh.ttc"],
}
_SYSTEM_FONTS = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
]

# ================================================= #
# ******************* 图像工具 ********************* #
# ================================================= #


def _square(img: Image.Image) -> Image.Image:
    """居中裁剪为正方形"""
    w, h = img.size
    length = min(w, h)
    left = (w - length) // 2
    top = (h - length) // 2
    return img.crop((left, top, left + length, top + length))


def _circle(img: Image.Image) -> Image.Image:
    """圆形裁剪（5x 超采样抗锯齿）"""
    image = _square(img).convert("RGBA")
    w, h = image.size
    mask = Image.new("L", (w * 5, h * 5), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, w * 5, h * 5), fill=255)
    mask = mask.resize((w, h), Image.LANCZOS)
    bg = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    return Image.composite(image, bg, mask)


def _fit(img: Image.Image, w: int, h: int, mode: str) -> Image.Image:
    """按填充模式缩放头像到 (w, h)：FILL 拉伸 / CONTAIN 包含 / COVER 裁切"""
    if mode == "FILL":
        return img.resize((w, h), Image.LANCZOS)
    iw, ih = img.size
    if iw == 0 or ih == 0:
        return Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ratio = min(w / iw, h / ih) if mode == "CONTAIN" else max(w / iw, h / ih)
    nw, nh = max(1, int(iw * ratio)), max(1, int(ih * ratio))
    resized = img.resize((nw, nh), Image.LANCZOS)
    if mode == "CONTAIN":
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        canvas.paste(resized, ((w - nw) // 2, (h - nh) // 2), resized)
        return canvas
    left, top = (nw - w) // 2, (nh - h) // 2
    return resized.crop((left, top, left + w, top + h))


def _deform(img: Image.Image, points: list[list[int]]) -> tuple[Image.Image, tuple[int, int]]:
    """将整张头像投影到四角（左上/左下/右下/右上），第五点为平移锚点。"""
    ax, ay = points[4]
    minx = min(p[0] for p in points[:4])
    miny = min(p[1] for p in points[:4])
    out_w = max(1, max(p[0] for p in points[:4]) - minx)
    out_h = max(1, max(p[1] for p in points[:4]) - miny)
    destination = [(x - minx, y - miny) for x, y in points[:4]]
    source = [(0, 0), (0, img.height), (img.width, img.height), (img.width, 0)]
    # Pillow 需要目标像素到源像素的逆透视映射，而 QUAD 参数指定的是源取样区域。
    matrix, values = [], []
    for (x, y), (u, v) in zip(destination, source, strict=True):
        matrix.extend(([x, y, 1, 0, 0, 0, -u * x, -u * y],
                       [0, 0, 0, x, y, 1, -v * x, -v * y]))
        values.extend((u, v))
    offset = (minx + ax, miny + ay)
    try:
        coefficients = np.linalg.solve(matrix, values)
    except np.linalg.LinAlgError:
        return Image.new("RGBA", (out_w, out_h)), offset
    return img.transform(
        (out_w, out_h), Image.Transform.PERSPECTIVE, coefficients,
        resample=Image.Resampling.BICUBIC,
    ), offset


def _apply_style(img: Image.Image, styles: list[str]) -> Image.Image:
    """风格化：MIRROR 镜像 / FLIP 翻转 / GRAY 灰度 / BINARIZATION 二值化"""
    for s in styles:
        if s == "MIRROR":
            img = ImageOps.mirror(img)
        elif s == "FLIP":
            img = ImageOps.flip(img)
        elif s == "GRAY":
            gray = ImageOps.grayscale(img)
            img = Image.merge("RGBA", (gray, gray, gray, img.getchannel("A")))
        elif s == "BINARIZATION":
            gray = ImageOps.grayscale(img).point(lambda p: 255 if p > 127 else 0)
            img = Image.merge("RGBA", (gray, gray, gray, img.getchannel("A")))
    return img


def _apply_opacity(img: Image.Image, opacity: float) -> Image.Image:
    """调整不透明度"""
    out = img.copy()
    out.putalpha(img.getchannel("A").point(lambda a: int(a * opacity)))
    return out


def _paste(base: Image.Image, img: Image.Image, pos: tuple[int, int], *, below: bool = False) -> Image.Image:
    """贴图；below=True 时头像在帧图下层"""
    if below:
        canvas = Image.new("RGBA", base.size, (0, 0, 0, 0))
        canvas.alpha_composite(img, dest=pos)
        canvas.alpha_composite(base)
        return canvas
    out = base.copy()
    out.alpha_composite(img, dest=pos)
    return out


def _rotate_avatar(img: Image.Image, angle: float, origin: str) -> tuple[Image.Image, tuple[int, int]]:
    """上游使用顺时针角度；扩展画布后补偿位置，保持中心或左上角锚点不动。"""
    w, h = img.size
    rotated = img.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)
    cx, cy = w / 2, h / 2
    if origin != "CENTER":
        radians = math.radians(angle)
        cx, cy = cx * math.cos(radians) - cy * math.sin(radians), cx * math.sin(radians) + cy * math.cos(radians)
    return rotated, (round(cx - rotated.width / 2), round(cy - rotated.height / 2))


def _save_gif(frames: list[Image.Image], duration_ms: int) -> bytes:
    """多帧合成 GIF（无限循环）"""
    buf = io.BytesIO()
    frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=max(10, duration_ms),
        loop=0,
        disposal=2,
        optimize=False,
    )
    return buf.getvalue()


def _encode_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _natural_key(name: str) -> int:
    """自然排序键：0.png < 1.png < 10.png"""
    m = re.match(r"(\d+)", name)
    return int(m.group(1)) if m else 0


# ================================================= #
# ******************* 文字工具 ********************* #
# ================================================= #

_TXT_VAR_RE = re.compile(r"\$txt(\d+)(?:\[([^\]]*)\])?")
_STR_VAR_RE = re.compile(r"\$(from|to|group)")


def _resolve_text(text: str, texts: list[str], names: dict[str, str]) -> str:
    """替换变量：$from / $to / $group 与 $txtN[默认值]"""

    def txt_sub(m: re.Match) -> str:
        idx = int(m.group(1)) - 1
        val = texts[idx] if 0 <= idx < len(texts) else ""
        return val if val else (m.group(2) or "")

    text = _TXT_VAR_RE.sub(txt_sub, text)
    return _STR_VAR_RE.sub(lambda m: names.get(m.group(1), ""), text)


def _wrap_lines(text: str, font: ImageFont.FreeTypeFont, max_width: int, wrap: str, draw: ImageDraw.ImageDraw) -> list[str]:
    """按 wrap 策略拆行"""
    if wrap in ("NONE", "ZOOM"):
        return [text]
    lines: list[str] = []
    cur = ""
    for ch in text:
        if cur and draw.textlength(cur + ch, font=font) > max_width:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines or [text]


def _load_font(name: str, size: int, font_paths: dict[str, str]) -> ImageFont.FreeTypeFont:
    """加载字体（按名称/文件名查找，素材 MiSans-Bold 与系统字体兜底）"""
    path = font_paths.get(name) or font_paths.get("MiSans-Bold.ttf") or font_paths.get("default")
    if not path:
        return ImageFont.load_default()
    return ImageFont.truetype(path, size)


def _draw_text(
    frame: Image.Image,
    cfg: dict[str, Any],
    texts: list[str],
    names: dict[str, str],
    font_paths: dict[str, str],
) -> Image.Image:
    """渲染一段文字（变量 / 对齐 / 描边 / 换行 / 缩放）"""
    text = _resolve_text(cfg.get("text", ""), [" ".join(texts)] if cfg.get("box") and cfg.get("greedy") else texts, names)
    if not text:
        return frame

    pos = cfg.get("pos", [0, 0])
    x, y = int(pos[0]), int(pos[1])
    max_width = int(pos[2]) if len(pos) >= 3 else int(cfg.get("maxWidth", 200))
    size = int(cfg.get("size", 12))
    color = cfg.get("color", "#191919")
    stroke_color = cfg.get("strokeColor")
    stroke_size = int(cfg.get("strokeSize", 0))
    align = cfg.get("align", "LEFT")
    wrap = cfg.get("wrap", "NONE")
    font_name = cfg.get("font", "")

    if "box" in cfg:
        font_path = font_paths.get(font_name) or font_paths.get("MiSans-Bold.ttf") or font_paths.get("default")
        if not font_path:
            raise ValueError("缺少可用的中文字体")
        return draw_text_box(frame, text, cfg["box"], font_path, size, color)

    font = _load_font(font_name, size, font_paths)
    draw = ImageDraw.Draw(frame)

    # wrap ZOOM：缩放字号填充最大宽度
    if wrap == "ZOOM":
        while size > 1 and draw.textlength(text, font=font) > max_width:
            size -= 1
            font = _load_font(font_name, size, font_paths)

    lines = _wrap_lines(text, font, max_width, wrap, draw)
    line_h = font.getbbox("Ag")[3]
    anchor_h = {"LEFT": "l", "CENTER": "m", "RIGHT": "r"}.get(align, "l")

    y_cursor = y
    for line in lines:
        lx = x
        if anchor_h == "m":
            lx = x - draw.textlength(line, font=font) / 2
        elif anchor_h == "r":
            lx = x - draw.textlength(line, font=font)
        draw.text(
            (lx, y_cursor),
            line,
            font=font,
            fill=color,
            anchor="la",
            stroke_width=stroke_size,
            stroke_fill=stroke_color,
        )
        y_cursor += line_h

    return frame


# ================================================= #
# ******************* 坐标取帧 ********************* #
# ================================================= #


def _frame_box(pos: Any, idx: int) -> list[int] | None:
    """取 ZOOM 坐标 [x,y,w,h]：一维（单帧）或二维（每帧）"""
    if not pos:
        return None
    if isinstance(pos[0], (list, tuple)):
        p = pos[idx] if idx < len(pos) else pos[-1]
        return [int(v) for v in p]
    return [int(v) for v in pos]


def _frame_points(pos: Any, idx: int) -> list[list[int]] | None:
    """取 DEFORM 五点坐标：单帧五点 或 每帧五点"""
    if not pos:
        return None
    if isinstance(pos[0], (list, tuple)) and isinstance(pos[0][0], (list, tuple)):
        # 每帧五点（三维）
        pts = pos[idx] if idx < len(pos) else pos[-1]
        return [[int(c) for c in p] for p in pts]
    if isinstance(pos[0], (list, tuple)):
        return [[int(c) for c in p] for p in pos]
    return None


# ================================================= #
# ******************* 插件 ************************* #
# ================================================= #


class PetpetPlugin(QQPlugin):
    """通用头像表情包引擎（解析 Dituon 素材 data.json）"""

    def __init__(self, meta: Any, context: Any) -> None:
        super().__init__(meta, context)
        self._data: Path = Path(context.plugin_dir) / "data"
        self._templates: dict[str, dict[str, Any]] = {}
        self._alias_index: dict[str, str] = {}
        self._font_paths: dict[str, str] = {}
        self._random_groups: set[int] = set()

    async def on_load(self) -> None:
        self._load_fonts()
        self._load_templates()
        logger.info(
            "petpet 表情引擎已加载: {} 个表情 | {} 个别名 | {} 个字体",
            len(self._templates),
            len(self._alias_index),
            len(self._font_paths),
        )

    # ── 素材 / 字体加载 ──

    def _load_templates(self) -> None:
        self._templates = {}
        self._alias_index = {}
        if not self._data.is_dir():
            return
        for d in sorted(self._data.iterdir()):
            if not d.is_dir() or d.name == "fonts":
                continue
            data_json = d / "data.json"
            if not data_json.exists():
                continue
            try:
                cfg = json.loads(data_json.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as e:
                logger.warning("petpet 素材解析失败（跳过）: {} | {}", d.name, e)
                continue
            if cfg.get("hidden"):
                continue
            # 无帧图片的素材是「动态生成」类（background 动态画布 / 坐标变量 / 滤镜特效），
            # 当前引擎尚未支持，跳过（后续可扩展 background 与滤镜后启用）
            if not any(d.glob("*.png")):
                logger.info("petpet 跳过无帧素材（动态生成类暂不支持）: {}", d.name)
                continue
            self._templates[d.name] = cfg
            for alias in cfg.get("alias", []):
                if alias:
                    self._alias_index.setdefault(alias, d.name)
            self._alias_index.setdefault(d.name, d.name)

    def _load_fonts(self) -> None:
        self._font_paths = {}
        fonts_dir = self._data / "fonts"
        if fonts_dir.is_dir():
            for f in fonts_dir.glob("*.ttf"):
                self._font_paths[f.name] = str(f)
                self._font_paths[f.stem] = str(f)
        # 模板仍可使用原字体名；公开包回退到与独立「鲸鱼说」相同的粗体。
        if bold_font := system_bold_cjk_font():
            self._font_paths.setdefault("MiSans-Bold.ttf", bold_font)
        for path in _SYSTEM_FONTS:
            if Path(path).exists():
                self._font_paths.setdefault("default", path)
                break
        for alias, candidates in _FONT_ALIASES.items():
            for c in candidates:
                if c in self._font_paths:
                    self._font_paths.setdefault(alias, self._font_paths[c])
                    break

    # ── 命令 ──

    @command("表情", help="生成头像表情包", usage="#表情 <表情名> <@某人|QQ号|自己> [文字参数]")
    async def cmd_meme(self, ctx: CommandContext) -> str | None:
        if not ctx.args:
            await ctx.reply("用法：#表情 <表情名> <目标> [文字参数]\n用 #表情列表 查看可用表情")
            return None
        return await self._run(ctx, ctx.args)

    @command("表情列表", help="查看可用表情", usage="#表情列表 [关键词]")
    async def cmd_list(self, ctx: CommandContext) -> str:
        keyword = (ctx.args[0] if ctx.args else "").strip()
        items = []
        for key, cfg in sorted(self._templates.items()):
            aliases = "/".join(cfg.get("alias", []))
            label = f"{key}" + (f"（{aliases}）" if aliases else "")
            if not keyword or keyword in label:
                items.append(label)
        if not items:
            return f"没有匹配「{keyword}」的表情"
        return "可用表情（" + str(len(items)) + " 个）：\n" + "\n".join(items)

    @command("随机表情", help="随机生成一个表情", usage="#随机表情 <@某人|QQ号|自己>")
    async def cmd_random(self, ctx: CommandContext) -> str | None:
        pool = [key for key, cfg in self._templates.items() if cfg.get("inRandomList")]
        if not pool:
            await ctx.reply("没有可随机的表情")
            return None
        return await self._run(ctx, [random.choice(pool), *ctx.args])

    @command("pet", help="查看表情帮助", usage="#pet 查看全部可用表情与用法")
    async def cmd_pet_help(self, ctx: CommandContext) -> str | None:
        await self._send_help_forward(ctx)
        return None

    @command("随机pet", help="随机用最近活跃群友的头像制作随机表情", usage="#随机pet")
    async def cmd_random_active(self, ctx: CommandContext) -> str | None:
        return await self._random_active(ctx)

    async def _random_active(self, ctx: MessageSourceContext) -> str | None:
        if not ctx.is_group or not ctx.group_id:
            return "随机pet只能在群聊中使用。"
        pool = [key for key, cfg in self._templates.items()
                if cfg.get("inRandomList", True) and cfg.get("avatar") and not cfg.get("textOnly")]
        if not pool:
            return "没有可随机的头像表情。"
        if ctx.group_id in self._random_groups:
            return "本群的随机pet正在制作，请稍等。"
        self._random_groups.add(ctx.group_id)
        try:
            try:
                history = await ctx.host.fetch_group_msg_history(ctx.group_id, count=100)
            except Exception:
                logger.exception("随机pet读取群历史失败: {}", ctx.group_id)
                return "读取本群最近消息失败，请稍后再试。"
            now = time.time()
            bot_qq = int(getattr(ctx.message, "self_id", 0) or 0)
            members = {}
            for item in history:
                try:
                    qq = int(item.get("user_id") or 0)
                    timestamp = float(item.get("time") or 0)
                    group_id = int(item.get("group_id") or ctx.group_id)
                except (TypeError, ValueError, OverflowError):
                    continue
                if group_id != ctx.group_id or qq <= 0 or qq == bot_qq or not 0 <= now - timestamp <= 86400:
                    continue
                sender = item.get("sender") or {}
                members[qq] = str(sender.get("card") or sender.get("nickname") or qq)
            if not members:
                return "本群最近100条消息中，没有近24小时活跃的群友可供选择。"
            target = random.choice(list(members))
            key = random.choice(pool)
            try:
                target_image = await self._fetch_avatar(target)
                cfg = self._templates[key]
                avatars = cfg.get("avatar", [])
                needs_from = (len(avatars) > 1 or cfg.get("respectAvatarRoles")) and any(
                    av.get("type") == "FROM" for av in avatars)
                source = bot_qq or ctx.user_id
                source_image = await self._fetch_avatar(source) if needs_from and source != target else target_image
                names = {"from": str(source), "to": members[target], "group": ctx.group_name}
                data = await asyncio.to_thread(self._render, key, source_image, target_image, [], names)
            except Exception:
                logger.exception("随机pet制作失败: {} | {}", key, target)
                return "随机pet制作失败，请稍后再试。"
            await self._reply_image(ctx, data)
            return None
        finally:
            self._random_groups.discard(ctx.group_id)

    @ai_tool(name="random_active_petpet", description=(
        "用户要求随机pet时调用：从本群最近100条消息中近24小时发言的用户去重后随机选一人（排除机器人），"
        "再随机选一个支持随机的头像表情制作发送。仅群聊可用，模板和目标均由代码随机选择，无需传入QQ或模板。"))
    async def tool_random_active(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        result = await self._random_active(ctx)
        if result:
            await ctx.reply(result, quote=False)
        return "结果已发送，无需重复回复。"

    # ── 关键词触发（无需 # 前缀） ──

    def get_keywords(self) -> dict[str, str]:
        """返回表情名 + 中文别名 -> 表情 key，实现「命中表情名即触发」。"""
        result: dict[str, str] = {}
        for key, cfg in self._templates.items():
            if cfg.get("registerKeyword") is False:
                continue  # 独立插件拥有触发词；模板仍可通过 #表情 和 AI 工具使用。
            result.setdefault(key, key)
            for alias in cfg.get("alias", []):
                if alias:
                    result.setdefault(alias, key)
        # 单独帮助触发词：发送「pet」查看全部表情触发词（合并转发形式）
        result["pet"] = "petpet 表情帮助"
        result["随机pet"] = "随机群友头像与表情"
        return result

    async def on_keyword(self, ctx: CommandContext) -> str | None:
        """消息首个词命中表情名/别名时触发（如「摸头」「咬 @某人」）。"""
        if ctx.command == "pet":
            await self._send_help_forward(ctx)
            return None
        if ctx.command == "随机pet":
            return await self.cmd_random_active(ctx)
        key = self._key(ctx.command)
        if key is None:
            return None
        return await self._run_with_key(ctx, key, ctx.args)

    async def _send_help_forward(self, ctx: MessageSourceContext) -> None:
        """petpet 帮助：用合并转发（聊天记录）列出全部表情的触发词（命令与 AI 工具共用）。"""
        self_id = str(getattr(ctx.message, "self_id", 0) or 0)
        nodes: list[dict] = [
            {
                "user_id": self_id,
                "nickname": "表情帮助",
                "content": [
                    {
                        "type": "text",
                        "data": {"text": f"共 {len(self._templates)} 个表情，直接发送「表情名/别名」即可出图\n随机pet：随机挑选近24小时活跃群友和头像表情（查看本群最近100条消息）"},
                    },
                ],
            },
        ]
        lines: list[str] = []
        for key, cfg in sorted(self._templates.items()):
            aliases = " ".join(a for a in cfg.get("alias", []) if a)
            lines.append(key + (f"（{aliases}）" if aliases else ""))
        group_size = 15
        for i in range(0, len(lines), group_size):
            chunk = lines[i : i + group_size]
            nodes.append(
                {
                    "user_id": self_id,
                    "nickname": f"表情 {i // group_size + 1}",
                    "content": [{"type": "text", "data": {"text": "\n".join(chunk)}}],
                },
            )
        await ctx.reply_forward(nodes)

    # ── 核心执行 ──

    async def _run(self, ctx: CommandContext, args: list[str]) -> str | None:
        key = self._key(args[0]) if args else None
        if key is None:
            await ctx.reply(f"未知表情「{args[0] if args else ''}」，用 #表情列表 查看可用表情")
            return None
        return await self._run_with_key(ctx, key, args[1:])

    async def _run_with_key(self, ctx: CommandContext, key: str, rest: list[str]) -> str | None:
        if self._templates[key].get("textOnly"):
            result = await self._send_text_template(ctx, key, rest)
            if not result.startswith("已发送"):
                await ctx.reply(result)
            return None
        to_qq = self._resolve_target(ctx, rest)
        texts = [a for a in rest if not (a.isdigit() or a == "自己")]

        from_qq = ctx.user_id
        # 未指定其他群友时，由机器人与发送者互动，避免双人模板变成两个自己。
        avatars = self._templates[key].get("avatar", [])
        if to_qq == from_qq and (len(avatars) > 1 or self._templates[key].get("respectAvatarRoles")) and any(av.get("type") == "FROM" for av in avatars):
            from_qq = int(getattr(ctx.message, "self_id", 0) or 0) or from_qq
        try:
            to_img = await self._fetch_avatar(to_qq)
            from_img = to_img if to_qq == from_qq or (len(self._templates[key].get("avatar", [])) == 1 and not self._templates[key].get("respectAvatarRoles")) else await self._fetch_avatar(from_qq)
        except Exception as e:  # noqa: BLE001
            logger.warning("petpet 获取头像失败 | {}", e)
            await ctx.reply("获取头像失败，请稍后再试")
            return None

        names = {
            "from": ctx.sender_nickname if from_qq == ctx.user_id else str(from_qq),
            "to": ctx.sender_nickname if to_qq == ctx.user_id else str(to_qq),
            "group": ctx.group_name,
        }
        try:
            data = self._render(key, from_img, to_img, texts, names)
        except Exception as e:  # noqa: BLE001
            logger.exception("petpet 渲染失败: {} | {}", key, e)
            await ctx.reply(f"表情「{key}」生成失败，请稍后再试")
            return None

        await self._reply_image(ctx, data)
        return None

    def _key(self, word: str) -> str | None:
        return self._alias_index.get((word or "").strip())

    def template_catalog(self) -> list[dict[str, Any]]:
        """后台与 AI 共用的模板目录；含义覆盖值每次读取，编辑后无需重载插件。"""
        metadata = load_metadata(self._data.parent)
        result = []
        for key, cfg in sorted(self._templates.items()):
            item = metadata.get(key, {})
            avatars = cfg.get("avatar", [])
            roles = ["TO"] if len(avatars) == 1 and not cfg.get("respectAvatarRoles") else [av.get("type", "TO") for av in avatars]
            rule = "无需头像" if not roles else "所有头像位均使用目标 qq" if "FROM" not in roles else "FROM 使用发起者 from_qq；TO 使用目标 qq"
            aliases = cfg.get("alias", [])
            result.append({
                "key": key, "aliases": aliases, "type": cfg.get("type", "IMG"), "avatar_count": len(avatars),
                "meaning": str(item.get("meaning") or " / ".join(aliases) or key),
                "usage": str(item.get("usage") or "按表情含义与当前聊天语境使用"),
                "tags": item.get("tags", []), "avatar_roles": roles, "avatar_rule": rule,
                "default_texts": [_resolve_text(tc.get("text", ""), [], {"from": "发起者", "to": "目标", "group": "群名"}) for tc in cfg.get("text", [])],
            })
        return result

    @staticmethod
    def _resolve_target(ctx: MessageSourceContext, args: list[str]) -> int:
        """目标成员的 @ > QQ号/「自己」 > 发送者；呼叫机器人的 @ 不作为目标。"""
        bot_qq = int(getattr(ctx.message, "self_id", 0) or 0)
        for seg in getattr(ctx.message, "message", None) or []:
            if getattr(seg, "type", "") == "at":
                qq = str((getattr(seg, "data", None) or {}).get("qq", ""))
                if qq.isdigit() and int(qq) > 0 and int(qq) != bot_qq:
                    return int(qq)
        for a in args:
            if a.isdigit() and int(a) > 0:
                return int(a)
            if a == "自己":
                return ctx.user_id
        return ctx.user_id

    def _target_name_in_message(self, ctx: MessageSourceContext, key: str) -> str:
        """兜底识别明确的「让B滚」「给B做…」指令，不把整句话当成昵称。"""
        message = ctx.message
        text = getattr(message, "plain_text", "") or "".join(str(seg.data.get("text", "")) for seg in getattr(message, "message", []) if seg.type == "text")
        actions = "|".join(re.escape(word) for word in sorted([key, *self._templates[key].get("alias", [])], key=len, reverse=True))
        patterns = [
            rf"(?:让|叫)\s*([^，。！？\n]{{1,64}}?)\s*(?:{actions})",
            # 无「让/给」时只兜底明确的英文名或引号姓名，避免把「可爱的摸头」当作人名。
            rf"(?:制作|生成|做)(?:一[张个幅]|[张个幅])?\s*([A-Za-z0-9_.-]{{1,64}}|「[^」\n]{{1,64}}」|“[^”\n]{{1,64}}”)\s*(?:{actions})",
            r"(?:给|帮|把)\s*([^，。！？\n]{1,64}?)\s*(?:制作|生成|做|画|弄|整)(?:一|个|张|幅|表情)",
        ]
        for pattern in patterns:
            for match in re.finditer(pattern, text):
                name = re.sub(r"(?:的)?头像$", "", match.group(1).strip()).strip('「」『』“”\"\' ')
                if name and name.casefold() not in {"他", "她", "它", "ta", "对方"}:
                    return name
        return ""

    @staticmethod
    async def _resolve_named_target(ctx: MessageSourceContext, name: str) -> tuple[int, str]:
        if name in {"我", "自己", "本人"}:
            return ctx.user_id, ctx.sender_nickname
        if not ctx.is_group or not ctx.group_id:
            raise ValueError(f"私聊中无法按群昵称查找「{name}」，请提供目标 QQ")
        try:
            matches = await ctx.host.find_group_members(ctx.group_id, name)
        except Exception:
            raise ValueError("查询群成员失败，请稍后重试或直接 @ 目标；没有生成表情") from None
        bot_qq = int(getattr(ctx.message, "self_id", 0) or 0)
        matches = [row for row in matches if row["user_id"] != bot_qq]
        if not matches:
            raise ValueError(f"本群未找到名为「{name}」的群友，请提供 QQ 或直接 @；没有改用发言者头像")
        if len(matches) > 1:
            choices = "、".join(f"{row['card'] or row['nickname']}（{row['user_id']}）" for row in matches[:5])
            raise ValueError(f"「{name}」匹配到多位群友：{choices}，请确认 QQ 或直接 @；没有生成表情")
        row = matches[0]
        return row["user_id"], row["card"] or row["nickname"] or str(row["user_id"])

    async def _fetch_avatar(self, qq: int) -> Image.Image:
        now = time.time()
        for key, (_, timestamp) in list(_avatar_cache.items()):
            if now - timestamp >= _AVATAR_CACHE_TTL:
                _avatar_cache.pop(key, None)
        cached = _avatar_cache.get(qq)
        if cached and now - cached[1] < _AVATAR_CACHE_TTL:
            _avatar_cache.move_to_end(qq)
            return cached[0].copy()
        img = await self._download_avatar(qq)
        _avatar_cache[qq] = (img, now)
        _avatar_cache.move_to_end(qq)
        while len(_avatar_cache) > _AVATAR_CACHE_MAX:
            _avatar_cache.popitem(last=False)
        return img.copy()

    @staticmethod
    async def _download_avatar(qq: int) -> Image.Image:
        last_err = ""
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            for url in [u.format(qq=qq) for u in _AVATAR_URLS]:
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200 and len(resp.content) > 100:
                        return Image.open(io.BytesIO(resp.content)).convert("RGBA")
                    last_err = f"status={resp.status_code}"
                except Exception as e:  # noqa: BLE001
                    last_err = f"{type(e).__name__}"
        raise RuntimeError(f"获取头像失败（QQ {qq}）：{last_err}")

    # ── 渲染 ──

    def _render(self, key: str, from_img: Image.Image, to_img: Image.Image, texts: list[str], names: dict[str, str]) -> bytes:
        cfg = self._templates[key]
        pngs = sorted((self._data / key).glob("*.png"), key=lambda p: _natural_key(p.name))
        if not pngs:
            raise RuntimeError("素材缺少帧图片")

        is_gif = cfg.get("type") == "GIF"
        avatars = cfg.get("avatar", [])
        text_cfg = cfg.get("text", [])
        # 传统单头像素材兼容旧行为；制作页模板按显式指定的头像来源渲染。
        if len(avatars) == 1 and not cfg.get("respectAvatarRoles"):
            from_img = to_img

        def build_frame(png: Path, idx: int) -> Image.Image:
            with Image.open(png) as source:
                sticker = source.convert("RGBA")
            frame = Image.new("RGBA", sticker.size)
            for av in avatars:
                if not av.get("avatarOnTop", True):
                    frame = self._apply_avatar(frame, {**av, "avatarOnTop": True}, idx, is_gif, from_img, to_img)
            frame.alpha_composite(sticker)
            for av in avatars:
                if av.get("avatarOnTop", True):
                    frame = self._apply_avatar(frame, av, idx, is_gif, from_img, to_img)
            for tc in text_cfg:
                frame = _draw_text(frame, tc, texts, names, self._font_paths)
            return frame

        if is_gif:
            frames = [build_frame(p, i) for i, p in enumerate(pngs)]
            if cfg.get("reverse"):
                frames = frames + frames[-2::-1]
            return _save_gif(frames, int(cfg.get("delay", 65)))
        return _encode_png(build_frame(random.choice(pngs), 0))

    @staticmethod
    def _apply_avatar(
        frame: Image.Image,
        av: dict[str, Any],
        idx: int,
        is_gif: bool,
        from_img: Image.Image,
        to_img: Image.Image,
    ) -> Image.Image:
        img = to_img if av.get("type", "TO") == "TO" else from_img
        img = img.convert("RGBA")
        below = not av.get("avatarOnTop", True)

        pos = av.get("pos")
        pos_type = av.get("posType", "ZOOM")

        if pos_type == "DEFORM":
            pts = _frame_points(pos, idx)
            if not pts:
                return frame
            # 退化四边形（四角重叠，即该帧不贴头像）跳过
            if all(p[0] == pts[0][0] and p[1] == pts[0][1] for p in pts[:4]):
                return frame
            if av.get("round"):
                img = _circle(img)
            img = _apply_style(img, av.get("style", []))
            img, offset = _deform(img, pts)
            return _paste(frame, img, offset, below=below)

        box = _frame_box(pos, idx)
        if not box:
            return frame
        x, y, w, h = box
        if w <= 0 or h <= 0:
            return frame  # 该帧不贴头像（如 [0,0,0,0]）
        if av.get("round"):
            img = _circle(img)
        img = _fit(img, w, h, av.get("fit", "FILL"))
        img = _apply_style(img, av.get("style", []))
        angle = float(av.get("angle", 0))
        if is_gif and av.get("rotate"):
            # Dituon/petpet 6.2 AvatarModel.getAngle：按头像坐标帧数转满一周。
            count = len(pos) if isinstance(pos[0], (list, tuple)) else 1
            angle += 360 / count * idx
        if angle:
            img, (dx, dy) = _rotate_avatar(img, angle, av.get("origin", "DEFAULT"))
            x, y = x + dx, y + dy
        opacity = float(av.get("opacity", 1.0))
        if opacity < 1.0:
            img = _apply_opacity(img, opacity)
        return _paste(frame, img, (x, y), below=below)

    @staticmethod
    async def _reply_image(ctx: Any, data: bytes) -> None:
        b64 = base64.b64encode(data).decode()
        await ctx.reply_segments([{"type": "image", "data": {"file": f"base64://{b64}"}}])

    # ── AI 工具 ──

    async def _send_text_template(self, ctx: MessageSourceContext, key: str, texts: list[str]) -> str:
        """纯填字模板不解析目标、不下载头像，数字与空格均作为台词保留。"""
        placeholder = Image.new("RGBA", (1, 1))
        try:
            data = self._render(key, placeholder, placeholder, texts, {})
        except ValueError as exc:
            return str(exc)
        await self._reply_image(ctx, data)
        return f"已发送「{key}」表情"

    @ai_tool(
        name="generate_petpet",
        description=(
            "与群友互动时生成并发送头像梗图，可主动用于安慰、夸奖、撒娇、贴贴和熟人互怼，无需等用户说生成表情。"
            "先按语境选含义：petpet=摸头安慰，twist=抱抱，worship=膜拜夸奖，roll=玩笑地推滚，kiss=亲吻。"
            "不确定时用 list_petpet_templates(keyword=情绪或动作) 查询含义、标签和头像规则，不要凭英文名猜。"
            "template 填查询到的 key 或中文别名；qq 只表示被摸、被亲、被推的目标人，不是发起者。"
            "用户用名字指定别人时，必须填 target_name=那个人的群名片或昵称，程序会查询本群真实 QQ；不能仍填 qq=0 当作发言者。"
            "例如 A 说做一张让B滚的表情包：template=roll,target_name=B；即使未@B，也必须用 B 的头像。"
            "没有文字指定姓名时才用 qq=0：优先本条消息 @ 的群友，忽略呼叫机器人的 @，否则取当前发言者。"
            "重名、查不到或查询失败时工具会返回说明，先让用户确认目标，不得改成发言者。"
            "不要把机器人自己的 QQ 填进 qq。传统单头像模板使用目标；制作页模板按查询返回的头像规则使用 FROM=发起者、TO=目标。"
            "from_qq 可选，仅控制 FROM；0 表示机器人发起互动，用户指定别人发起时才填那个人的 QQ。"
            "例如安慰当前用户：template=petpet,qq=0；本鱼亲当前用户：template=kiss,qq=0,from_qq=0。"
            "text 仅用于文字模板，留空使用默认文字；工具已发图成功后不要再次发送相同图片。"
        ),
    )
    async def tool_generate(
        self,
        template: Annotated[str, "模板 key 或中文别名；先按含义查询模板"],
        qq: Annotated[int, "被互动的目标 QQ；0 自动选择被@的群友或当前发言者，不能填机器人 QQ"] = 0,
        text: Annotated[str, "文字参数，多个参数用空格分隔；留空使用模板默认文字"] = "",
        from_qq: Annotated[int, "发起者 QQ，仅用于 FROM 头像位；0 使用机器人头像，不影响目标 TO"] = 0,
        target_name: Annotated[str, "目标群名片或昵称；用户说让B滚时填B，优先按名字查询，未找到或重名不会改用发言者"] = "",
    ) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        key = self._key(template)
        if key is None:
            return f"未知表情「{template}」，可用 list_petpet_templates 查询"

        if self._templates[key].get("textOnly"):
            return await self._send_text_template(ctx, key, [text] if text else [])

        bot_qq = int(getattr(ctx.message, "self_id", 0) or 0)
        # LLM 常把“我”的 QQ 误填成目标；机器人头像只放在发起者槽位。
        target_name = self._target_name_in_message(ctx, key) or target_name.strip()
        target_label = ""
        if target_name:
            try:
                to_qq, target_label = await self._resolve_named_target(ctx, target_name)
            except ValueError as exc:
                return str(exc)
        else:
            to_qq = self._resolve_target(ctx, [str(qq)] if qq and qq > 0 and qq != bot_qq else [])
        source_qq = from_qq if from_qq > 0 else bot_qq or ctx.user_id
        needs_from = (len(self._templates[key].get("avatar", [])) > 1 or self._templates[key].get("respectAvatarRoles")) and any(av.get("type") == "FROM" for av in self._templates[key]["avatar"])
        texts = (text or "").split()
        try:
            to_img = await self._fetch_avatar(to_qq)
            from_img = to_img if not needs_from or source_qq == to_qq else await self._fetch_avatar(source_qq)
        except Exception as e:  # noqa: BLE001
            return f"获取头像失败：{e}"

        names = {"from": ctx.sender_nickname if source_qq == ctx.user_id else str(source_qq), "to": target_label or (ctx.sender_nickname if to_qq == ctx.user_id else str(to_qq)), "group": ctx.group_name}
        try:
            data = self._render(key, from_img, to_img, texts, names)
        except Exception as e:  # noqa: BLE001
            logger.exception("petpet AI 渲染失败: {} | {}", key, e)
            return f"表情「{key}」生成失败"

        await self._reply_image(ctx, data)
        return f"已发送「{key}」表情，目标 QQ={to_qq}" + (f"，发起者 QQ={source_qq}" if needs_from else "")

    @ai_tool(name="list_petpet_templates", description=(
        "按含义寻找适合当前语境的 Petpet 头像梗图，返回 key、别名、含义、适用场景、情绪标签、头像分工与默认文字。"
        "keyword 可填安慰、夸奖、喜欢、嫌弃、摸头等情绪/动作，也支持模板名；留空浏览目录。"
        "每页 20 条，has_more=true 时可增加 page 查看后续模板。找到后用 generate_petpet(template=key) 发送，"
        "用户点名他人时务必填 target_name=该群友名字，由程序查询 QQ；未点名才使用 qq=0。"
        "qq=0 会选被@群友或当前发言者；from_qq 只控制发起者，不能把发起者 QQ 填到目标 qq。"
    ))
    async def tool_list_templates(self, keyword: Annotated[str, "情绪、场景、动作、别名或模板 key"] = "", page: Annotated[int, "页码，从 1 开始"] = 1) -> str:
        terms = keyword.casefold().split()
        items = [item for item in self.template_catalog() if not terms or any(term in " ".join([item["key"], *item["aliases"], item["meaning"], item["usage"], *item["tags"]]).casefold() for term in terms)]
        page = max(1, page)
        offset = (page - 1) * 20
        return json.dumps({"templates": items[offset:offset + 20], "total": len(items), "page": page, "has_more": offset + 20 < len(items)}, ensure_ascii=False)

    @ai_tool(
        name="petpet_help",
        description=(
            "发送 petpet 表情包帮助（以「聊天记录」合并转发形式列出全部可用表情名与中文别名，如「摸头」「咬」「膜拜」）。"
            "当用户询问「有哪些表情」「表情怎么用」「表情帮助」时调用本工具。"
        ),
    )
    async def tool_help(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        await self._send_help_forward(ctx)
        return f"已发送 petpet 表情帮助（共 {len(self._templates)} 个表情）"
