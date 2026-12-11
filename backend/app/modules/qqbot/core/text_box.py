"""在固定安全区域内换行、缩放并居中绘制表情文字。"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def system_bold_cjk_font() -> str | None:
    """返回本机可用的粗体中文字体，供两条「鲸鱼说」入口共用。"""
    for path in (
        "C:/Windows/Fonts/msyhbd.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    ):
        if Path(path).is_file():
            return path
    return None


def draw_text_box(frame: Image.Image, text: str, box: list[int], font_path: str, size: int, color: str) -> Image.Image:
    """box 为 [左, 上, 宽, 高]；无法在最小字号容纳时拒绝，避免静默截字。"""
    x, y, width, height = box
    if not text.strip():
        return frame
    if len(text) > 500:
        raise ValueError("文字过长，请缩短到 500 字以内")
    layer = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(layer)
    for font_size in range(size, 11, -1):
        font = ImageFont.truetype(font_path, font_size)
        lines = []
        for paragraph in text.split("\n"):
            line = ""
            for char in paragraph:
                candidate = line + char
                bounds = draw.textbbox((0, 0), candidate, font=font)
                if bounds[2] - bounds[0] > width:
                    if not line:
                        break
                    lines.append(line)
                    line = char
                else:
                    line = candidate
            else:
                lines.append(line)
                continue
            break
        else:
            bounds = [draw.textbbox((0, 0), line or "国", font=font) for line in lines]
            gap = max(2, font_size // 6)
            heights = [b[3] - b[1] for b in bounds]
            total = sum(heights) + gap * (len(lines) - 1)
            if total > height:
                continue
            top = (height - total) // 2
            for line, b, line_height in zip(lines, bounds, heights, strict=True):
                draw.text(((width - (b[2] - b[0])) / 2 - b[0], top - b[1]), line, font=font, fill=color)
                top += line_height + gap
            frame.alpha_composite(layer, dest=(x, y))
            return frame
    raise ValueError("文字无法完整放入对话框，请缩短内容或减少换行")
