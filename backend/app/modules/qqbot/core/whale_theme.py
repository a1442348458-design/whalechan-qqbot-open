"""鲸鱼娘视觉主题：帮助图 / 群日报卡片等 PIL 渲染共用的配色与素材。

配色取自鲸鱼娘立绘真实色板（深靛蓝裙装 + 宝蓝渐变长发 + 白围裙 + 金边）：
深靛蓝 → 宝蓝渐变头部 + 气泡 + 双层波浪；内容区浅蓝底 + 白色圆角卡片；
``load_whale_girl()`` 提供已去背的立绘（全身像），供各渲染方贴图使用。
所有装饰均为确定性绘制（固定坐标、无随机），同数据渲染结果稳定。
"""

import math
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw

# ── 主题配色（取自立绘：头发/尾巴=宝蓝、裙装=深靛蓝、围裙=白、裙摆=浅蓝、装饰=金） ──
# 文字对比度已按 WCAG AA 校准（正文/次要文字 vs 白底 ≥ 4.5:1）。
HEADER_TOP = "#2F3573"      # 深靛蓝（头部渐变深端，取自裙装主色）
HEADER_BOTTOM = "#4A6FC4"   # 宝蓝（头部渐变亮端，取自长发主色）
PRIMARY = "#2E5CC6"         # 主蓝（强调 / 标题，饱和宝蓝呼应发色）
SKY = "#6E92DC"             # 次蓝（取裙摆浅蓝）
CYAN = "#4FA8E8"            # 亮蓝点缀（取发梢高光）
MIST = "#E3EDFB"            # 淡蓝底（chip / 标签，微带靛蓝）
SOFT = "#F4F8FE"            # 极浅蓝
PAGE_BG = "#EDF3FB"         # 页面底色（浅蓝灰，让白卡片浮起来）
INK = "#1E2A5C"             # 深靛墨（大标题）
BODY = "#32406A"            # 正文
MUTED = "#5C6D95"           # 次要文字（白底对比度 5.15:1）
LINE = "#D9E4F4"            # 卡片描边
GOLD = "#C9973B"            # 金色点缀（裙装金边）
GOLD_BG = "#FBF2E2"         # 金色浅底
WHITE = "#FFFFFF"
# 词云配色（宝蓝系为主 + 金色点缀）
WORD_COLORS = ["#2E5CC6", "#3D6FD6", "#4FA8E8", "#6E92DC", "#1E2A5C", "#C9973B", "#5680D8", "#8FB0E8"]

# ── 鲸鱼娘立绘（去背 PNG，来源：梗鲸素材库 meme/1769.png，白底经边框泛洪抠除） ──
_ASSET_DIR = Path(__file__).parent / "assets"
_WHALE_GIRL_PATH = _ASSET_DIR / "whale_girl.png"
_whale_girl_cache: dict[int, Image.Image] = {}


def load_whale_girl(height: int) -> Image.Image | None:
    """加载鲸鱼娘立绘（已去背 RGBA），按高度等比缩放；素材缺失时返回 None（渲染方跳过）。"""
    cache_key = int(height)
    cached = _whale_girl_cache.get(cache_key)
    if cached is not None:
        return cached
    if not _WHALE_GIRL_PATH.is_file():
        return None
    try:
        source = Image.open(_WHALE_GIRL_PATH).convert("RGBA")
    except Exception:  # noqa: BLE001
        return None
    width = max(1, round(source.width * height / source.height))
    resized = source.resize((width, cache_key), Image.LANCZOS)
    _whale_girl_cache[cache_key] = resized
    return resized


def v_gradient(width: int, height: int, top: str, bottom: str) -> Image.Image:
    """生成垂直渐变图（RGB）。"""
    top_rgb = ImageColor.getrgb(top)
    bottom_rgb = ImageColor.getrgb(bottom)
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        ratio = y / max(height - 1, 1)
        color = tuple(round(t + (b - t) * ratio) for t, b in zip(top_rgb, bottom_rgb, strict=True))
        draw.line([(0, y), (width, y)], fill=color)
    return img


def _wave_layer(
    size: tuple[int, int],
    *,
    y_base: float,
    amplitude: float,
    waves: float,
    phase: float,
    color: tuple[int, int, int, int],
) -> Image.Image:
    """生成一层波浪（从 y_base 向下填充到画布底部）。"""
    width, height = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    step = max(3, width // 260)
    points = [
        (x, y_base + amplitude * math.sin(2 * math.pi * waves * (x / width) + phase))
        for x in range(0, width + 1, step)
    ]
    points += [(width, height), (0, height)]
    draw.polygon(points, fill=color)
    return layer


def ocean_header(
    width: int,
    height: int,
    *,
    body_bg: str = PAGE_BG,
    subject: Image.Image | None = None,
    subject_right: int = 40,
) -> Image.Image:
    """海洋风头部：渐变 + 气泡 + 双层波浪下缘（以 ``body_bg`` 收口）。

    ``subject``：可选前景立绘（RGBA，如鲸鱼娘全身像），会被**上层波浪遮住脚部**，
    呈现「站在海中」的效果；``subject_right`` 为其距右边缘的距离。

    返回 RGBA 图，可直接 ``canvas.paste(header, (0, 0), header)`` 贴到同底色画布，
    波浪会自然过渡到内容区底色。
    """
    base = v_gradient(width, height, HEADER_TOP, HEADER_BOTTOM).convert("RGBA")

    # 气泡装饰（确定性位置；集中在左侧水域，右侧留给立绘）
    bubbles = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bubble_draw = ImageDraw.Draw(bubbles)
    for fx, fy, fr in (
        (0.34, 0.32, 0.055),
        (0.47, 0.64, 0.042),
        (0.56, 0.24, 0.030),
        (0.27, 0.68, 0.026),
        (0.63, 0.52, 0.020),
        (0.41, 0.14, 0.018),
    ):
        cx, cy, r = fx * width, fy * height, fr * width * 1.35
        bubble_draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r],
            fill=(255, 255, 255, 12),
            outline=(255, 255, 255, 56),
            width=2,
        )
    base = Image.alpha_composite(base, bubbles)

    # 前景立绘（放在波浪之前：脚部会被浪花遮住）
    if subject is not None and subject.height < height:
        px = width - subject_right - subject.width
        py = height - subject.height - 2
        base.alpha_composite(subject.convert("RGBA"), (max(px, 0), max(py, 0)))

    # 双层波浪：先装饰波（半透明白），再由底色波收口
    base = Image.alpha_composite(
        base,
        _wave_layer(
            (width, height), y_base=height - 26, amplitude=7, waves=1.6, phase=0.8, color=(255, 255, 255, 34)
        ),
    )
    body_rgba = (*ImageColor.getrgb(body_bg), 255)
    base = Image.alpha_composite(
        base,
        _wave_layer((width, height), y_base=height - 15, amplitude=8, waves=2.1, phase=0.0, color=body_rgba),
    )
    return base


def draw_whale(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    size: float,
    *,
    color: str = WHITE,
    eye_color: str = HEADER_TOP,
    spout: bool = True,
) -> None:
    """画一只简笔小鲸鱼（朝左）：尾鳍 + 身体 + 眼睛 + 微笑 + 气孔泡泡。

    ``(x, y)`` 为整体（含尾鳍与泡泡）左上角；整体约 ``size`` 宽、``0.9 × size`` 高。
    """
    s = float(size)
    # 尾鳍（右侧双叶）
    draw.polygon(
        [
            (x + 0.72 * s, y + 0.36 * s),
            (x + 0.98 * s, y + 0.14 * s),
            (x + 0.88 * s, y + 0.50 * s),
            (x + 0.99 * s, y + 0.78 * s),
            (x + 0.72 * s, y + 0.62 * s),
        ],
        fill=color,
    )
    # 身体
    draw.ellipse([x + 0.02 * s, y + 0.30 * s, x + 0.84 * s, y + 0.90 * s], fill=color)
    # 眼睛（含高光）
    eye_r = 0.052 * s
    ex, ey = x + 0.21 * s, y + 0.54 * s
    draw.ellipse([ex - eye_r, ey - eye_r, ex + eye_r, ey + eye_r], fill=eye_color)
    glint_r = eye_r * 0.42
    draw.ellipse(
        [ex - glint_r - eye_r * 0.30, ey - glint_r - eye_r * 0.30, ex + glint_r - eye_r * 0.30, ey + glint_r - eye_r * 0.30],
        fill=color,
    )
    # 微笑
    draw.arc(
        [x + 0.10 * s, y + 0.50 * s, x + 0.34 * s, y + 0.74 * s],
        start=25,
        end=155,
        fill=eye_color,
        width=max(2, int(0.022 * s)),
    )
    # 气孔泡泡
    if spout:
        for cx_f, cy_f, r_f in ((0.13, 0.04, 0.036), (0.27, -0.05, 0.022)):
            cx, cy, r = x + cx_f * s, y + cy_f * s, r_f * s
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
