"""QQ 机器人帮助图片渲染：把插件命令清单渲染成一张「鲸鱼娘」主题的 PNG 长图。

视觉与群日报卡片统一（共用 ``whale_theme``）：顶部海洋渐变头部 + 小鲸鱼 + 双层波浪，
每个插件一张白色圆角卡片；卡片内自上而下为：插件名 chip → 功能描述小字 → 命令列表
（``#命令``（蓝、加粗）+ 说明（正文色）双色排版）。
"""

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .whale_theme import (
    BODY,
    LINE,
    MIST,
    MUTED,
    PAGE_BG,
    PRIMARY,
    WHITE,
    load_whale_girl,
    ocean_header,
)

_FONT_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]
_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]
# 注意：不要加入 DejaVu 等「非 CJK」字体。宿主机原生部署（Ubuntu 自带 fonts-dejavu）下
# 该路径真实存在，会排在自带中文字体之前被优先命中，导致中文渲染成方块/乱码
# （Docker slim 镜像里没有 /usr/share/fonts 故不复现）。

# 仓库自带的中文字体（随 backend 一起打进镜像，Linux 容器内必然存在）：
#   backend/qq_plugins/petpet/data/fonts/MiSans-Bold.ttf
# Linux 精简镜像默认不含任何字体（连 /usr/share/fonts 都没有），若只探测系统字体
# 会全部落空并回退到 ImageFont.load_default()——该内置字体没有中文字形，
# 中文会被渲染成方块/乱码（Windows 因有 msyh 而正常，故只在 Linux 复现）。
_BUNDLED_FONT = (
    Path(__file__).resolve().parents[4] / "qq_plugins" / "petpet" / "data" / "fonts" / "MiSans-Bold.ttf"
)


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (_FONT_BOLD_CANDIDATES if bold else []) + _FONT_CANDIDATES + [_BUNDLED_FONT]
    for path in candidates:
        try:
            if Path(path).exists():
                return ImageFont.truetype(str(path), size)
        except Exception:  # noqa: BLE001
            continue
    return ImageFont.load_default()


# 描述小字最多折行数（超出截断加省略号）
_MAX_DESC_LINES = 2


def render_help_image(
    sections: list[tuple[str, str, list[tuple[str, str]]]],
    *,
    title: str = "帮助菜单",
    subtitle: str = "",
    width: int = 760,
    footer: str | None = None,
) -> bytes:
    """渲染帮助图片（PNG）。

    Args:
        sections: ``[(插件名, 功能描述, [(命令名, 帮助说明), ...]), ...]``。
            描述为空时该行不占空间。
        title: 顶部大标题。
        subtitle: 标题下的小字（如使用提示）。
        width: 图片宽度（像素）。

    Returns:
        PNG 图片字节。
    """
    font_title = _load_font(36, bold=True)
    font_subtitle = _load_font(17)
    font_plugin = _load_font(21, bold=True)
    font_cmd = _load_font(20, bold=True)
    font_cmd_help = _load_font(19)
    font_desc = _load_font(15)

    margin = 30          # 页面左右留白
    card_pad = 24        # 卡片内边距
    header_h = 196       # 头部高度
    card_gap = 16        # 卡片间距
    title_row_h = 34     # 卡片标题行（chip）高度
    cmd_line_h = 36      # 命令行高
    desc_line_h = 22     # 描述行高
    gap_chip_desc = 10   # chip 与描述间距
    gap_desc_cmd = 12    # 描述与命令间距
    gap_chip_cmd = 14    # 无描述时 chip 与命令间距

    measure = ImageDraw.Draw(Image.new("RGBA", (8, 8), WHITE))
    inner_w = width - 2 * (margin + card_pad)

    def truncate(text: str, font_obj: ImageFont.FreeTypeFont | ImageFont.ImageFont, max_w: float) -> str:
        if measure.textlength(text, font=font_obj) <= max_w:
            return text
        while text and measure.textlength(text + "…", font=font_obj) > max_w:
            text = text[:-1]
        return text + "…"

    def wrap_desc(text: str) -> list[str]:
        """把描述折成最多 ``_MAX_DESC_LINES`` 行（逐字符折行，超出截断加省略号）。"""
        if not text:
            return []
        all_lines: list[str] = []
        cur = ""
        for ch in text:
            if measure.textlength(cur + ch, font=font_desc) <= inner_w:
                cur += ch
            else:
                all_lines.append(cur)
                cur = ch
        if cur:
            all_lines.append(cur)
        if len(all_lines) <= _MAX_DESC_LINES:
            return all_lines
        out = all_lines[:_MAX_DESC_LINES]
        last = out[-1]
        while last and measure.textlength(last + "…", font=font_desc) > inner_w:
            last = last[:-1]
        out[-1] = last + "…"
        return out

    def card_height(description: str, cmds: list[tuple[str, str]]) -> int:
        dlines = wrap_desc(description)
        desc_h = len(dlines) * desc_line_h
        gap_top = gap_chip_desc if dlines else 0
        gap_cmd = gap_desc_cmd if dlines else gap_chip_cmd
        return card_pad + title_row_h + gap_top + desc_h + gap_cmd + len(cmds) * cmd_line_h + card_pad

    # ── 预排版：计算卡片与总高度 ──
    card_heights = [card_height(desc, cmds) for _t, desc, cmds in sections]
    total_cmds = sum(len(cmds) for _t, _d, cmds in sections)
    body_h = sum(card_heights) + card_gap * max(len(sections) - 1, 0)
    total_h = header_h + 16 + body_h + 52  # 头部下方间距 + 内容 + 页脚留白

    canvas = Image.new("RGB", (width, total_h), PAGE_BG)
    header = ocean_header(width, header_h, subject=load_whale_girl(180), subject_right=margin - 16)
    canvas.paste(header, (0, 0), header)
    draw = ImageDraw.Draw(canvas)

    # ── 头部：标题 + 副标题（左），鲸鱼娘立绘（右，立于浪花中）──
    draw.text((margin + 6, 46), title, font=font_title, fill=WHITE)
    if subtitle:
        draw.text((margin + 8, 104), subtitle, font=font_subtitle, fill="#CBDCF7")

    # ── 插件卡片 ──
    y = header_h + 16
    for (plugin_title, description, cmds), card_h in zip(sections, card_heights, strict=True):
        draw.rounded_rectangle(
            [margin, y, width - margin, y + card_h],
            radius=18,
            fill=WHITE,
            outline=LINE,
            width=1,
        )
        # 标题 chip（淡蓝胶囊 + 蓝点 + 插件名）
        chip_w = measure.textlength(plugin_title, font=font_plugin) + 46
        chip_cy = y + card_pad + title_row_h / 2
        draw.rounded_rectangle(
            [margin + card_pad, y + card_pad, margin + card_pad + chip_w, y + card_pad + title_row_h],
            radius=title_row_h // 2,
            fill=MIST,
        )
        draw.ellipse([margin + card_pad + 16, chip_cy - 4, margin + card_pad + 24, chip_cy + 4], fill=PRIMARY)
        draw.text((margin + card_pad + 34, chip_cy), plugin_title, font=font_plugin, fill=PRIMARY, anchor="lm")

        # 功能描述小字（可选，最多 2 行）
        cy = y + card_pad + title_row_h
        dlines = wrap_desc(description)
        if dlines:
            cy += gap_chip_desc
            for dl in dlines:
                draw.text((margin + card_pad, cy), dl, font=font_desc, fill=MUTED)
                cy += desc_line_h
            cy += gap_desc_cmd
        else:
            cy += gap_chip_cmd

        # 命令行：#命令（蓝加粗） + 说明（正文色）
        for cmd, help_text in cmds:
            cmd_part = f"#{cmd}"
            draw.text((margin + card_pad, cy), cmd_part, font=font_cmd, fill=PRIMARY)
            cmd_w = measure.textlength(cmd_part, font=font_cmd)
            if help_text:
                help_part = truncate(help_text, font_cmd_help, inner_w - cmd_w - 14)
                draw.text((margin + card_pad + cmd_w + 14, cy + 1), help_part, font=font_cmd_help, fill=BODY)
            cy += cmd_line_h
        y += card_h + card_gap

    # ── 页脚 ──
    draw.text(
        (width / 2, total_h - 32),
        footer if footer is not None else f"WhaleChan · {len(sections)} 个插件 / {total_cmds} 条命令 · 输入 #帮助 随时呼出",
        font=_load_font(15),
        fill=MUTED,
        anchor="mm",
    )

    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    return buf.getvalue()
