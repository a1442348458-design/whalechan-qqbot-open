"""鹿历统一图片：档案、双人战报、榜单、举铁、提示和帮助。"""

import random
from io import BytesIO

from PIL import Image, ImageDraw, ImageOps

from app.modules.qqbot.core.help_image import _load_font

from .copy import FOOTNOTES
from .render import stamp

BG, PAPER, INK, MUTED = "#F5F1E8", "#FFFDF7", "#35463D", "#758277"
PURPLE, LILAC, GOLD, GOLD_BG = "#62548E", "#EEE8F8", "#A77A2D", "#FFF0D4"


def text(draw, xy, value, size=24, color=INK, anchor=None, max_width=None):
    if max_width:
        while size > 12 and draw.textlength(str(value), font=_load_font(size)) > max_width:
            size -= 2
    draw.text(xy, str(value), font=_load_font(size), fill=color, anchor=anchor)


def wrap(draw, value, xy, width, size=26, color=INK, spacing=12):
    x, y = xy
    font = _load_font(size)
    for paragraph in value.split("\n"):
        line = ""
        for char in paragraph:
            if line and draw.textlength(line + char, font=font) > width:
                text(draw, (x, y), line, size, color)
                y += size + spacing
                line = ""
            line += char
        text(draw, (x, y), line, size, color)
        y += size + spacing
    return y


def base(title, subtitle, height=700, width=1000, preview=False, footer=True):
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((24, 24, width - 24, height - 24), 28, fill=PAPER)
    text(draw, (60, 48), "鹿历  /  LITTLE DAILY MOMENTS", 18, MUTED)
    if preview:
        text(draw, (width - 65, 48), "示例数据 · 示例头像", 16, MUTED, "ra")
    text(draw, (60, 90), title, 44, PURPLE)
    if subtitle:
        text(draw, (62, 154), subtitle, 20, MUTED)
    if footer:
        text(draw, (62, height - 62), random.choice(FOOTNOTES), 18, MUTED)
    return image, draw


def png(image):
    stream = BytesIO()
    image.save(stream, "PNG")
    return stream.getvalue()


def round_avatar(canvas, avatar, xy, size=160, border=PURPLE):
    x, y = xy
    draw = ImageDraw.Draw(canvas)
    draw.ellipse((x - 7, y - 7, x + size + 7, y + size + 7), fill=border)
    avatar = ImageOps.fit(avatar.convert("RGB"), (size, size), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size))
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    canvas.paste(avatar, (x, y), mask)


def crown(draw, x, y, scale=1):
    points = [(0, 27), (-9, 0), (13, 13), (28, -10), (43, 13), (65, 0), (56, 27)]
    draw.polygon([(x + a * scale, y + b * scale) for a, b in points], fill="#D6A845")
    draw.rounded_rectangle((x, y + 30 * scale, x + 56 * scale, y + 37 * scale), 3, fill="#B7822F")


def render_notice(title, body, hint="", preview=False):
    # 按实际文字高度排版，长帮助/数据库错误不会被硬裁掉。
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    body_height = wrap(probe, body, (0, 0), 690, 28)
    height = max(520, 360 + body_height)
    image, draw = base(title, "鹿历消息", height, preview=preview)
    draw.rounded_rectangle((60, 205, 940, height - 128), 22, fill=LILAC)
    stamp(image, 82, 225, "撸", 94)
    wrap(draw, body, (200, 228), 690, 28, PURPLE)
    if hint:
        wrap(draw, hint, (66, height - 112), 860, 19, MUTED, 5)
    return png(image)


def render_profile(player, avatar, preview=False):
    image, draw = base("鹿鹿档案", "把真实的每天，积累成自己的轨迹", 790, preview=preview)
    round_avatar(image, avatar, (76, 225), 148)
    text(draw, (266, 218), player["nickname"][:18], 30)
    text(draw, (266, 264), "当前长度", 20, MUTED)
    text(draw, (260, 295), f"{player['effective'] / 100:.2f}", 76, PURPLE, max_width=325)
    text(draw, (600, 344), "cm", 28, PURPLE)
    draw.rounded_rectangle((64, 423, 936, 525), 20, fill=LILAC)
    values = [("拼刀战绩", f"{player['wins']} 胜  /  {player['losses']} 负"),
              ("本月打卡", f"戒鹿 {player['guard_days']} 天  ·  小鹿 {player['deer_days']} 天"),
              ("本月补记", f"{player['backfills_used']} / {player.get('backfill_quota', 7)} 天")]
    for index, (label, value) in enumerate(values):
        x = (88, 364, 724)[index]
        text(draw, (x, 439), label, 19, MUTED)
        text(draw, (x, 477), value, 21, PURPLE)
    if player["remaining"]:
        title = "恢复中  ·  暂时减少 " + f"{player['injury'] / 100:.2f} cm"
        detail = f"约 {player['remaining']} 秒后恢复本次损失；恢复期间不能拼刀。"
    elif player.get("cooldown_remaining", 0):
        title, detail = "休整中  ·  拼刀冷却", f"约 {player['cooldown_remaining']} 秒后可以再次拼刀。"
    else:
        title, detail = "状态良好  ·  可以继续挑战", "拼刀 @群友    /    鹿鹿榜    /    鹿历"
    text(draw, (76, 574), title, 27, PURPLE)
    text(draw, (76, 622), detail, 22, MUTED)
    lift_state = f"举铁冷却：约 {player['lift_remaining']} 秒" if player.get("lift_remaining", 0) else "举铁：已就绪"
    text(draw, (76, 668), lift_state + " · 鹿每天最多 3 次，戒鹿每天一次", 18, MUTED)
    return png(image)


def render_duel(result, attacker_avatar, defender_avatar, preview=False):
    image, draw = base("拼刀战报", "", 680, 1200, preview, footer=False)
    text(draw, (600, 342), "VS", 66, PURPLE, "mm")
    for index, (player, avatar) in enumerate(((result["attacker"], attacker_avatar), (result["defender"], defender_avatar))):
        x = 60 if index == 0 else 670
        winner = player["user_id"] == result["winner_id"]
        accent, tint = (GOLD, GOLD_BG) if winner else (PURPLE, LILAC)
        draw.rounded_rectangle((x, 205, x + 470, 645), 24, fill=tint)
        if winner:
            crown(draw, x + 206, 224, 0.9)
        round_avatar(image, avatar, (x + 158, 286), 154, accent)
        text(draw, (x + 235, 475), player["nickname"][:14], 28, INK, "mm")
        text(draw, (x + 235, 521), "胜利 · WIN" if winner else "落败 · LOSE", 37, accent, "mm")
        delta = result["gain"] if winner else -result["loss"]
        text(draw, (x + 235, 574), f"{delta / 100:+.2f} cm", 43, accent, "mm")
    return png(image)


def render_leaderboard(board, avatars, preview=False):
    rows = board["rows"]
    height = max(470, 322 + 94 * len(rows))
    subtitle = (f"全库 {board['total']} 人 · 第 {board['start']}-{board['end']} 名" if rows
                else "全库还没有玩家")
    image, draw = base("鹿鹿榜", subtitle, height, preview=preview)
    me = board["me"]
    if board["total"]:
        text(draw, (940, 96), f"你：第 {me['rank']} 名" if me else "你：未上榜", 20,
             PURPLE if me else MUTED, "ra")
    if not rows:
        text(draw, (78, 253), "还没有玩家，发送「鹿鹿档案」加入吧。", 26, PURPLE)
    for index, row in enumerate(rows):
        y = 211 + index * 94
        mine = me is not None and row["user_id"] == me["user_id"]
        gold = row["rank"] == 1
        fill = GOLD_BG if gold else ("#E3DBF6" if mine else LILAC)
        border = {"outline": PURPLE, "width": 3} if mine else {}
        draw.rounded_rectangle((60, y, 940, y + 80), 16, fill=fill, **border)
        text(draw, (92, y + 39), f"{row['rank']:02d}", 28, GOLD if gold else PURPLE, "mm")
        round_avatar(image, avatars[index], (136, y + 13), 54, GOLD if gold else PURPLE)
        text(draw, (216, y + 25), row["nickname"][:16], 25)
        text(draw, (216, y + 57), f"拼刀 {row['wins']} 胜" + ("  ·  你" if mine else ""), 16,
             PURPLE if mine else MUTED)
        text(draw, (900, y + 39), f"{row['effective'] / 100:.2f} cm", 32, PURPLE, "rm", max_width=280)
    if board["total"]:
        text(draw, (78, 213 + 94 * len(rows)),
             f"第 {board['page']}/{board['pages']} 页 · 每页 10 人 · 发送「鹿鹿榜 页码」翻页", 18, MUTED)
    return png(image)


def render_help(preview=False):
    image, draw = base("鹿历玩法指南", "图片记事 · 随机拼刀 · 认真对待每一天", 1110, preview=preview)
    rules = [
        ("01  每日记录", "鹿：减少 0.10～0.50 cm，一天最多记 3 次；\n戒鹿：增加 0.10～0.50 cm，每天一次，附一句真诚提醒。"),
        ("02  补记与锁定", "鹿 / 戒鹿 日期：仅能补最近 7 天，多天用空格或 ~ 分隔，一次只回一份结果。\n每个自然月最多成功补记 7 天；戒鹿记录不能修改。"),
        ("03  拼刀 @群友", "双方各有 50% 胜率，赢家永久增加 0.10～0.80 cm。\n不带 @ 时先在本群随机匹配，群内没有其他玩家才查全库。"),
        ("04  冷却与举铁", "拼刀双方冷却 30 分钟；恢复中不能拼刀。\n举铁：增加 0.10～1.00 cm，独立随机冷却 5～30 分钟。"),
        ("05  查看我的记录", "鹿鹿档案：长度、胜负、恢复状态与补记次数。\n鹿历 [YYYY-MM]：月历；鹿鹿榜 [页码]：全库排名，默认你所在的名次段。"),
        ("06  参与规则", "指定 @群友 时，对方须先在本群参与；不带 @ 则群内优先、全库兜底。\n初始 10 cm，不设上下限；数值按 QQ 共用，随机均由代码计算。"),
    ]
    for index, (title, detail) in enumerate(rules):
        y = 205 + index * 137
        draw.rounded_rectangle((60, y, 940, y + 122), 18, fill=LILAC if index % 2 == 0 else "#F3F1E9")
        text(draw, (82, y + 14), title, 25, PURPLE)
        wrap(draw, detail, (82, y + 54), 820, 21, INK, 8)
    return png(image)


def render_lift(result, avatar, preview=False):
    image, draw = base("举铁成功", "练一组，积累一点成长", 740, preview=preview)
    round_avatar(image, avatar, (82, 228), 140)
    text(draw, (270, 221), result["nickname"][:18], 29)
    text(draw, (264, 275), f"+{result['gain'] / 100:.2f} cm", 65, GOLD)
    text(draw, (270, 365), f"当前长度 {result['length'] / 100:.2f} cm", 28, PURPLE, max_width=600)
    draw.line((148, 452, 852, 452), fill=PURPLE, width=15)
    for x, height in ((193, 86), (226, 130), (744, 130), (777, 86)):
        draw.rounded_rectangle((x, 452 - height // 2, x + 30, 452 + height // 2), 9, fill=PURPLE)
    minutes, seconds = divmod(result["seconds"], 60)
    duration = f"{minutes} 分 {seconds:02d} 秒" if seconds else f"{minutes} 分钟"
    draw.rounded_rectangle((64, 550, 936, 645), 20, fill=LILAC)
    text(draw, (88, 565), f"本次举铁冷却：{duration}", 28, PURPLE)
    text(draw, (88, 609), "冷却结束后发送「举铁」再练一组 · 拼刀与举铁独立计时", 19, MUTED)
    return png(image)
