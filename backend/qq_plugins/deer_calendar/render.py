"""确定性绘制月历与两种印章，不依赖网络素材。"""

import calendar
import random
from datetime import date
from io import BytesIO

from PIL import Image, ImageDraw

from app.modules.qqbot.core.help_image import _load_font

from .copy import QUOTES


def stamp(canvas, x, y, kind, size=76):
    layer = Image.new("RGBA", (400, 400))
    _draw_stamp(ImageDraw.Draw(layer), 0, 0, kind, 400)
    layer = layer.resize((size, size), Image.Resampling.LANCZOS)
    canvas.paste(layer, (x, y), layer)


def _draw_stamp(draw, x, y, kind, size):
    """以 100×100 坐标绘制小鹿或戒撸月亮。"""
    def box(coords):
        return tuple((x if i % 2 == 0 else y) + v * size / 100 for i, v in enumerate(coords))

    def line(points, color, width=4):
        draw.line([(x + a * size / 100, y + b * size / 100) for a, b in points], fill=color,
                  width=max(1, round(width * size / 100)), joint="curve")

    draw.ellipse(box((2, 2, 98, 98)), fill="#FFF0DC" if kind == "撸" else "#EBE5FA")
    if kind == "撸":
        for a, direction in ((31, -1), (69, 1)):
            line([(a, 35), (a + direction * 4, 18), (a + direction * 14, 8)], "#815337", 5)
            line([(a + direction * 4, 19), (a + direction * 2, 6)], "#815337", 4)
        draw.ellipse(box((12, 30, 40, 51)), fill="#C99568")
        draw.ellipse(box((60, 30, 88, 51)), fill="#C99568")
        draw.ellipse(box((25, 29, 75, 86)), fill="#C99568")
        draw.ellipse(box((33, 57, 67, 84)), fill="#FFE8C8")
        for a in (37, 59):
            draw.ellipse(box((a, 49, a + 5, 56)), fill="#46342E")
        draw.ellipse(box((45, 63, 55, 70)), fill="#46342E")
        draw.arc(box((42, 66, 58, 77)), 0, 180, fill="#815337", width=2)
        for a in (35, 48, 61):
            draw.ellipse(box((a, 36, a + 4, 41)), fill="#FFF3DD")
    else:
        draw.ellipse(box((10, 10, 90, 90)), fill="#62548E")
        draw.ellipse(box((23, 22, 73, 76)), fill="#FFE3A3")
        draw.ellipse(box((43, 14, 83, 57)), fill="#62548E")
        draw.arc(box((30, 47, 43, 57)), 0, 180, fill="#8C6753", width=max(1, size // 45))
        draw.ellipse(box((29, 59, 38, 64)), fill="#EDAD9A")
        for a, b, r in ((71, 29, 6), (77, 62, 4), (25, 23, 3)):
            points = [(a, b-r), (a+r/3, b-r/3), (a+r, b), (a+r/3, b+r/3),
                      (a, b+r), (a-r/3, b+r/3), (a-r, b), (a-r/3, b-r/3)]
            draw.polygon([(x + px * size / 100, y + py * size / 100) for px, py in points], fill="#FFF3CE")
        draw.rounded_rectangle(box((39, 75, 71, 82)), radius=size // 30, fill="#DDD4F2")


def render_calendar(year: int, month: int, records: dict[int, str], nickname: str,
                    today: date, status: str = "", preview: bool = False, stamp_date: date | None = None,
                    length: int | None = None, game_note: str = "", backfills_used: int = 0,
                    backfill_days: int = 7, backfill_quota: int = 7) -> bytes:
    status = {"鹿": "撸", "戒鹿": "戒撸"}.get(status, status)  # 命令层用鹿/戒鹿，印章沿用旧状态值。
    weeks = calendar.Calendar(firstweekday=0).monthdayscalendar(year, month)
    height = 548 + len(weeks) * 128
    image = Image.new("RGB", (1000, height), "#F5F1E8")
    d = ImageDraw.Draw(image)
    ink, muted = "#35463D", "#758277"

    def text(x, y, value, size=22, color=ink):
        d.text((x, y), value, font=_load_font(size), fill=color)

    d.rounded_rectangle((24, 24, 976, height - 24), radius=28, fill="#FFFDF7")
    text(60, 47, "鹿历  /  LITTLE DAILY MOMENTS", 20, muted)
    text(56, 83, f"{year} 年 {month:02d} 月", 48)
    text(60, 153, f"{nickname[:18]}的月度记录" + (" · 示例数据" if preview else ""), 22, muted)
    stamp(image, 817, 57, status if status in ("撸", "戒撸") else "撸", 105)
    when = "今日" if stamp_date is None or stamp_date == today else "那天"
    label = game_note or {"撸": f"{when}已盖小鹿章", "戒撸": f"{when}已盖戒鹿月亮章"}.get(status, "每一天，都由自己记录")
    d.rounded_rectangle((60, 204, 940, 256), radius=16, fill="#EEE8F8" if status == "戒撸" else "#EAF2E8")
    text(80, 215, label, 23)
    for col, name in enumerate("一二三四五六日"):
        text(104 + col * 126, 279, name, 23, muted)
    for row, week in enumerate(weeks):
        for col, day in enumerate(week):
            if not day:
                continue
            x, y = 60 + col * 126, 322 + row * 128
            current = date(year, month, day) == today
            kind = records.get(day)
            d.rounded_rectangle((x, y, x + 116, y + 118), radius=15,
                                fill="#F6F4ED" if not kind else ("#FFF5E7" if kind == "撸" else "#F2EDFA"),
                                outline="#76957B" if current else "#E9E8DF", width=3 if current else 1)
            text(x + 12, y + 6, str(day), 20)
            if current:
                text(x + 67, y + 9, "今天", 14, "#55775F")
            if kind:
                stamp(image, x + 22, y + 33, kind, 72)
    footer = 336 + len(weeks) * 128
    text(62, footer, f"小鹿章 {list(records.values()).count('撸')} 天    ·    戒鹿章 {list(records.values()).count('戒撸')} 天", 22)
    if length is not None:
        text(640, footer, f"长度 {length / 100:.2f} cm", 21, "#62548E")
    quote, source = random.choice(QUOTES)
    d.rounded_rectangle((60, footer + 43, 940, footer + 146), radius=18, fill="#EAF2E8")
    text(82, footer + 55, "自律寄语", 16, "#55775F")
    text(82, footer + 81, f"“{quote}”", 26, "#285F4C")
    text(610, footer + 119, f"— {source}", 14, muted)
    text(62, footer + 160, f"补记限最近 {backfill_days} 天 · 本月已用 {backfills_used}/{backfill_quota} 天 · 鹿每天最多 3 次，戒鹿每天一次", 18, muted)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
