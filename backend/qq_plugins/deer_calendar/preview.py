"""生成全套静态示例：python -m qq_plugins.deer_calendar.preview 输出目录。"""

import argparse
import html
import math
import zipfile
from datetime import date
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from .cards import png, render_duel, render_help, render_leaderboard, render_lift, render_notice, render_profile, text
from .copy import DEER_REPEATS, GUARD_QUESTIONS, GUARD_TAUNTS, QUOTE_SOURCES, QUOTES
from .render import render_calendar, stamp


def sample_avatar(kind):
    image = Image.new("RGB", (300, 300), "#F7E8CE" if kind == "撸" else "#DCD5ED")
    stamp(image, 25, 25, kind, 250)
    return image


def generate(output):
    output.mkdir(parents=True, exist_ok=True)
    today = date(2026, 10, 28)
    deer, moon = sample_avatar("撸"), sample_avatar("戒撸")
    player = {"user_id": 1, "nickname": "小鹿同学", "length": 1237, "effective": 1237, "wins": 8, "losses": 3,
              "injury": 0, "remaining": 0, "backfills_used": 2, "guard_days": 8, "deer_days": 3}
    opponent = {"user_id": 2, "nickname": "月亮同学", "length": 1184}
    result = {"attacker": player, "defender": opponent, "winner_id": 1, "gain": 63, "loss": 48, "seconds": 128}
    records = {2: "戒撸", 3: "戒撸", 5: "撸", 8: "戒撸", 12: "撸", 15: "戒撸", 19: "戒撸", 22: "撸",
               25: "戒撸", 27: "戒撸"}
    rows = [{"rank": rank, "user_id": rank, "nickname": name, "effective": 1782 - rank * 57, "wins": 16 - rank}
            for rank, name in enumerate(
                ["小鹿同学", "月亮同学", "奶茶不加糖", "早睡选手", "鲸鱼同学", "山间来信", "今天也很认真", "星星同学", "慢慢来", "橘子汽水"], 1)]
    board = {"rows": rows, "total": 37, "page": 1, "pages": 4, "start": 1, "end": 10, "me": rows[2]}
    samples = [
        ("举铁成功", "01-lift.png", render_lift({"nickname":"小鹿同学", "gain":68, "length":1305, "seconds":845}, deer, True)),
        ("鹿打卡月历", "02-deer-calendar.png", render_calendar(2026, 10, {**records, 28: "撸"}, "小鹿同学", today,
            "撸", True, length=1200, game_note="鹿：-0.37 cm", backfills_used=2)),
        ("戒鹿打卡月历", "03-guard-calendar.png", render_calendar(2026, 10, {**records, 28: "戒撸"}, "小鹿同学", today,
            "戒撸", True, length=1237, game_note="戒鹿：+0.37 cm", backfills_used=2)),
        ("鹿鹿档案 · 正常状态", "04-profile.png", render_profile(player, deer, True)),
        ("鹿鹿档案 · 恢复状态", "05-recovering.png", render_profile(
            {**player, "effective": 1189, "injury": 48, "remaining": 128}, deer, True)),
        ("双人战报 · 左方获胜", "06-duel-left-wins.png", render_duel(result, deer, moon, True)),
        ("双人战报 · 右方获胜", "07-duel-right-wins.png", render_duel({**result, "winner_id": 2}, deer, moon, True)),
        ("全库排行榜 · 我的名次段", "08-ranking.png", render_leaderboard(board, [deer, moon] * 5, True)),
        ("全库排行榜 · 空榜", "09-empty-ranking.png", render_leaderboard(
            {"rows": [], "total": 0, "page": 1, "pages": 1, "start": 1, "end": 0, "me": None}, [], True)),
        ("完整玩法指南", "10-help.png", render_help(True)),
    ]
    notices = [
        ("今天已盖小鹿章", "今天已经盖了小鹿章，月亮章留给明天。"),
        ("无效日期", "日期不存在，请使用 YYYY-MM-DD 格式。"),
        ("未来日期", "不能记录未来的日期。"),
        ("超出最近七天", "只能补记最近 7 天，较早的日期不能补记。"),
        ("本月补记额度用完", "本月 7 天补记机会已用完，今天仍可正常打卡。"),
        ("多天补记部分跳过", "补记 2 天：10-25 鹿 -0.31 cm · 10-26 鹿 -0.24 cm\n合计 -0.55 cm。未补：10-24（那天已经盖了小鹿章）"),
        ("当天鹿次数到上限", "这一天已经鹿了 3 次，到上限了。"),
        ("拼刀冷却或恢复中", "月亮同学正在冷却或恢复，请约 128 秒后再试。"),
        ("对方尚未参与", "对方尚未参与本群小游戏，请对方先发送「鹿鹿档案」或打卡。"),
        ("未指定拼刀对手", "请指定一位群友：拼刀 @群友（或拼刀 QQ号）。"),
        ("私聊不支持拼刀", "拼刀只能在群聊中进行。"),
        ("不能和自己拼刀", "不能和自己拼刀。"),
        ("举铁冷却", "举铁还在冷却，约 845 秒后再来。"),
        ("异常兜底", "请稍后重试；记录以「鹿历」和「鹿鹿档案」为准。"),
    ]
    for index, (title, body) in enumerate(notices, 11):
        samples.append((title, f"{index:02d}-notice.png", render_notice(title, body, "发送「拼刀帮助」查看完整规则", preview=True)))
    # 历史查看和补记成功也使用同一真实月历渲染器。
    samples += [
        ("历史月份 · 闰年二月", "23-history.png", render_calendar(2024, 2, {29: "戒撸"}, "小鹿同学", today, preview=True, length=1237)),
        ("多天补记 · 一份最终结果", "24-backfill.png", render_calendar(2026, 10, {**records, 24: "戒撸", 26: "戒撸"}, "小鹿同学", today,
            "戒撸", True, date(2026, 10, 26), 1237, "补记 2 天（10-24～10-26）", 3)),
        ("鹿鹿档案 · 拼刀冷却", "25-profile-cooldown.png", render_profile({**player, "cooldown_remaining": 1745}, deer, True)),
        ("鹿鹿档案 · 举铁冷却", "26-profile-lift-cooldown.png", render_profile({**player, "lift_remaining":845}, deer, True)),
    ]
    for _, filename, content in samples:
        (output / filename).write_bytes(content)
    width, tile_w, tile_h = 1860, 600, 660
    overview = Image.new("RGB", (width, 130 + math.ceil(len(samples) / 3) * tile_h), "#F5F1E8")
    draw = ImageDraw.Draw(overview)
    text(draw, (34, 24), "鹿历 · 全套图片示例", 46, "#62548E")
    text(draw, (36, 88), "奶油纸底 × 戒鹿月亮 × 金色胜利标记  /  示例数据与头像", 24)
    for index, (title, _, content) in enumerate(samples):
        x, y = 20 + index % 3 * 615, 140 + index // 3 * tile_h
        image = Image.open(BytesIO(content)).convert("RGB")
        image = ImageOps.contain(image, (tile_w, tile_h - 65), Image.Resampling.LANCZOS)
        overview.paste(image, (x + (tile_w - image.width) // 2, y))
        text(draw, (x + 10, y + tile_h - 50), f"{index + 1:02d}  {title}", 23, "#62548E")
    (output / "overview.png").write_bytes(png(overview))
    sections = "".join(f'<section><h2>{html.escape(title)}</h2><a href="{name}"><img loading="lazy" src="{name}"></a></section>'
                       for title, name, _ in samples)
    quotes = "".join(f"<li>{html.escape(quote)} —— {html.escape(source)}</li>" for quote, source in QUOTES)
    questions = "".join(f"<li>{html.escape(value)}</li>" for value in GUARD_QUESTIONS)
    taunts = "".join(f"<li>{html.escape(value)}</li>" for value in GUARD_TAUNTS)
    repeats = "".join(f"<li>{html.escape(value)}</li>" for value in DEER_REPEATS)
    sources = " · ".join(f'<a href="{url}">参考来源 {i + 1}</a>' for i, url in enumerate(QUOTE_SOURCES))
    (output / "gallery.html").write_text(f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>鹿历全套图片示例</title>
<style>body{{margin:36px;background:#f5f1e8;color:#35463d;font:17px/1.8 system-ui}}h1,h2{{color:#62548e}}h2{{font-size:21px}}
main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:24px}}section{{background:#fffdf7;border-radius:22px;padding:20px}}
img{{width:100%;height:auto}}a{{color:#62548e}}li{{margin:8px 0}}</style><h1>鹿历 · 全套图片示例</h1>
<p>共 {len(samples)} 张，均使用正式渲染代码；示例数据与示例头像。实际使用会获取双方 QQ 头像。点击图片查看原图。</p>
<h2>戒鹿文字提醒（代码随机选一句，无需回复）</h2><ul>{questions}</ul>
<h2>重复戒鹿的吐槽（当天已盖月亮章，不落库）</h2><ul>{taunts}</ul>
<h2>同一天再次鹿的劝解（{{n}} 为当天第几次）</h2><ul>{repeats}</ul>
<h2>贴吧摘句与坚持名言</h2><ul>{quotes}</ul><p>{sources}</p><main>{sections}</main></html>''', encoding="utf-8")
    with zipfile.ZipFile(output / "deer-image-examples.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(output.iterdir()):
            if path.suffix in (".png", ".html"):
                archive.write(path, path.name)
    return len(samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    print(f"Generated {generate(parser.parse_args().output)} examples")
