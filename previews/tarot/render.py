"""Offline tarot design mock-ups; does not import or change the QQ plugin."""
from pathlib import Path
import json
import math
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
PLUGIN = ROOT / 'backend' / 'qq_plugins' / 'tarot'
CARD = next(c for c in json.loads((PLUGIN / 'tarot_data.json').read_text(encoding='utf-8'))['cards'] if c['id'] == 18)
INFO = CARD['upright']
W, H = 640, 920
FONT = Path('C:/Windows/Fonts')
F = dict(sans='msyh.ttc', bold='msyhbd.ttc', song='simsun.ttc', serif='georgia.ttf', mono='consola.ttf')


def text(d, xy, s, size, color, kind='sans', anchor='lt'):
    d.text(xy, s, fill=color, font=ImageFont.truetype(str(FONT / F[kind]), size), anchor=anchor)


def tracked(d, x, y, s, size, color, gap=3, align='left', kind='mono'):
    font = ImageFont.truetype(str(FONT / F[kind]), size)
    w = sum(font.getlength(c) for c in s) + gap * (len(s) - 1)
    x -= w / 2 if align == 'center' else w if align == 'right' else 0
    for c in s:
        d.text((x, y), c, font=font, fill=color, anchor='lt')
        x += font.getlength(c) + gap


def lines(d, x, y, s, size, color, width, leading, kind='sans'):
    font = ImageFont.truetype(str(FONT / F[kind]), size)
    row = ''
    for c in s:
        if row and font.getlength(row + c) > width and c not in '，。：；！？、':
            text(d, (x, y), row, size, color, kind)
            row, y = '', y + leading
        row += c
    if row:
        text(d, (x, y), row, size, color, kind)


def star(d, x, y, r, fill):
    d.polygon([(x, y-r), (x+r*.22, y-r*.22), (x+r, y), (x+r*.22, y+r*.22), (x, y+r), (x-r*.22, y+r*.22), (x-r, y), (x-r*.22, y-r*.22)], fill=fill)


def rule(d, x1, y, x2, color):
    d.line((x1, y, x2, y), fill=color)


def orbit(d, x, y, r, color):
    d.ellipse((x-r, y-r, x+r, y+r), outline=color)


def chip(d, x, y, label, fill, fg, border=None):
    font = ImageFont.truetype(str(FONT / F['sans']), 20)
    w = math.ceil(font.getlength(label)) + 26
    d.rounded_rectangle((x, y, x+w, y+34), radius=17, fill=fill, outline=border)
    text(d, (x+w/2, y+16), label, 20, fg, anchor='mm')
    return x+w+9


with Image.open(PLUGIN / 'cards' / CARD['file']) as src:
    FACE = src.convert('RGB')


def art(im, x, y, w, radius=0, shadow=None, mat=None):
    h = round(w * FACE.height / FACE.width)
    if shadow:
        layer = Image.new('RGBA', im.size)
        ImageDraw.Draw(layer).rounded_rectangle((x-4, y+3, x+w+5, y+h+12), radius=radius+4, fill=shadow)
        layer = layer.filter(ImageFilter.GaussianBlur(12))
        im.paste(layer, (0, 0), layer.getchannel('A'))
    if mat:
        ImageDraw.Draw(im).rounded_rectangle((x-7, y-7, x+w+6, y+h+6), radius=radius+6, fill=mat)
    mask = Image.new('L', (w, h))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w-1, h-1), radius=radius, fill=255)
    im.paste(FACE.resize((w, h), Image.Resampling.LANCZOS), (x, y), mask)


def backdrop(base, glow, center, radius, grain, seed):
    rng = random.Random(seed)
    img = Image.new('RGB', (W, H))
    cx, cy = center
    rx, ry = radius
    pixels = []
    for y in range(H):
        for x in range(W):
            t = max(0, 1 - ((x-cx)/rx)**2 - ((y-cy)/ry)**2)**2
            n = rng.choice(grain)
            pixels.append(tuple(max(0, min(255, round(a+(b-a)*t+n))) for a, b in zip(base, glow)))
    img.putdata(pixels)
    return img


def midnight():
    im = backdrop((18, 15, 29), (58, 38, 75), (320, 355), (390, 520), [0,0,0,1,-1,2,-2], 18)
    d = ImageDraw.Draw(im)
    gold, faint, cream = '#E6BF7A', '#695472', '#FFF1D7'
    d.rectangle((19, 19, 620, 900), outline='#886D60')
    d.rectangle((26, 26, 613, 893), outline='#41344B')
    for x, y in [(27,27), (612,27), (27,892), (612,892)]:
        star(d, x, y, 10, gold)
    tracked(d, 56, 52, 'WHALECHAN / TAROT', 14, '#D5BDD8', 2)
    tracked(d, 584, 52, 'ARCANA XVIII', 14, gold, 2, 'right')
    for r in [170, 204, 232, 250]:
        orbit(d, 320, 378, r, '#574165')
    rng = random.Random(42)
    for _ in range(112):
        x, y = rng.randint(48, 592), rng.randint(145, 627)
        if y > 169 or x < 200 or x > 440:
            r = rng.choice([0,0,1,1,1,2])
            d.ellipse((x-r, y-r, x+r, y+r), fill=rng.choice([faint, '#A790AB', '#7D667D']))
    for x, y, r in [(110,260,11),(516,266,8),(96,442,14),(544,422,13),(143,529,7),(502,536,9),(139,178,8)]:
        star(d,x,y,r,gold)
    text(d, (320,91), '月  亮', 54, cream, 'song', 'mt')
    art(im, 194, 174, 252, radius=4, shadow=(5,1,12,225), mat='#AB835D')
    rule(d, 54, 636, 586, faint)
    star(d, 320, 636, 8, gold)
    tracked(d, 55, 662, 'THE MOON', 26, cream, 3, kind='serif')
    d.rounded_rectangle((482, 654, 584, 688), 17, fill='#493353', outline='#886486')
    text(d, (533, 671), '正位', 20, cream, anchor='mm')
    x = 55
    for k in INFO['keywords']:
        x = chip(d,x,710,k,'#32263D','#F4D9A6','#57435F')
    text(d, (55, 770), '牌面解读', 16, gold, 'bold')
    lines(d, 55, 801, INFO['meaning'], 26, '#F2E7F1', 485, 39)
    return im


def editorial():
    im = backdrop((221, 210, 185), (250, 243, 225), (290, 357), (650, 900), [0,0,1,-1,2,-2,-3], 8)
    d = ImageDraw.Draw(im)
    forest, ink, moss, line = '#304943', '#26332C', '#4E6254', '#A8A28B'
    d.rectangle((42, 42, 598, 878), outline=line)
    d.rectangle((53, 53, 587, 131), fill=forest)
    tracked(d, 68, 70, 'WHALECHAN / THE TAROT JOURNAL', 13, '#E5DEBE', 2)
    text(d, (69, 96), '塔罗档案', 23, '#FFF2D7', 'song')
    tracked(d, 570, 101, 'VOL. 01', 14, '#E5DEBE', 2, 'right')
    tracked(d, 66, 164, 'MAJOR ARCANA', 13, moss, 2)
    tracked(d, 574, 164, 'PLATE / XVIII', 13, moss, 2, 'right')
    rule(d, 66, 190, 574, line)
    art(im, 318, 222, 243, radius=0, shadow=(60,44,25,110), mat='#FCF4DF')
    d.rectangle((310, 214, 568, 634), outline='#8C8268')
    tracked(d, 439, 652, 'FIG. 18  /  RWS TAROT', 12, moss, 2, 'center')
    d.ellipse((68, 219, 120, 271), outline='#7E8166')
    d.arc((84, 229, 104, 260), 42, 321, fill=forest, width=2)
    star(d, 103, 240, 5, forest)
    text(d, (67, 299), CARD['name'], 75, ink, 'song')
    text(d, (69, 390), CARD['en'], 37, forest, 'serif')
    d.rectangle((69, 450, 148, 482), fill=forest)
    text(d, (108, 466), '正位', 19, '#FFF2D7', 'bold', 'mm')
    rule(d, 69, 507, 260, line)
    for i, k in enumerate(INFO['keywords']):
        x, y = 69 + (i % 2) * 105, 527 + (i // 2) * 39
        star(d, x+4, y+10, 4, moss)
        text(d, (x+17, y), k, 21, ink)
    rule(d, 66, 690, 574, line)
    text(d, (69, 719), '牌面解读', 22, forest, 'bold')
    tracked(d, 573, 726, 'READING NOTES', 12, moss, 2, 'right')
    lines(d, 69, 770, INFO['meaning'], 26, ink, 475, 39)
    return im


def tide():
    im = backdrop((8, 32, 52), (23, 111, 119), (314, 321), (500, 535), [0,0,0,1,-1], 4)
    d = ImageDraw.Draw(im)
    mint, outline = '#B1F4DF', '#337788'
    d.rounded_rectangle((22, 22, 617, 897), 30, outline='#4D8792', width=1)
    d.rounded_rectangle((48, 47, 83, 82), 10, fill=mint)
    d.arc((54, 59, 77, 75), 193, 345, fill='#135065', width=2)
    d.arc((57, 53, 75, 68), 16, 157, fill='#135065', width=2)
    tracked(d, 96, 50, 'WHALECHAN', 15, '#ECFFFA', 2)
    text(d, (96, 70), '潮汐占卜室', 15, '#B8E6DE')
    tracked(d, 590, 58, 'ARCANA / 18', 15, mint, 2, 'right')
    rule(d, 47, 105, 592, outline)
    for i in range(9):
        # Slightly offset ellipses evoke ripples around the card.
        x, y = 320, 358
        rx, ry = 125+i*20, 91+i*13
        d.ellipse((x-rx, y-ry, x+rx, y+ry), outline=('#397C8B' if i % 2 else '#458F97'))
    for y in range(144, 558, 23):
        for x in [63, 576]:
            d.line((x-4, y, x+4, y), fill=outline)
    for x, y in [(100, 242), (112, 476), (541, 233), (519, 488)]:
        star(d, x, y, 7, mint)
    art(im, 194, 131, 252, radius=11, shadow=(1,20,33,230), mat='#6BB6B4')
    d.rounded_rectangle((40, 585, 600, 878), 24, fill='#E9FAF5', outline='#97C9C7', width=2)
    text(d, (63, 611), '本次抽牌', 17, '#3C6567', 'bold')
    text(d, (63, 643), CARD['name'], 49, '#123E4B', 'bold')
    tracked(d, 186, 672, CARD['en'].upper(), 16, '#3E696C', 2)
    d.rounded_rectangle((483, 638, 576, 681), 22, fill='#14596A')
    text(d, (529, 660), '正位', 22, '#EFFFFA', 'bold', 'mm')
    x = 63
    for k in INFO['keywords']:
        x = chip(d, x, 714, k, '#D0EDE6', '#164F54')
    rule(d, 64, 766, 576, '#B2D7D2')
    lines(d, 64, 790, INFO['meaning'], 26, '#173E49', 485, 37)
    return im


def main():
    items = [
        ('a-midnight', midnight(), 'A', '夜幕鎏金', '深紫星图 · 神秘仪式感', '#7B4E49'),
        ('b-editorial', editorial(), 'B', '复古图鉴', '暖调纸张 · 编辑式图文', '#425A4C'),
        ('c-tide', tide(), 'C', '潮汐玻璃', '海蓝波纹 · 清透信息卡', '#276776'),
    ]
    board = Image.new('RGB', (1512, 936), '#F4F0E9')
    d = ImageDraw.Draw(board)
    tracked(d, 47, 33, 'WHALECHAN / VISUAL STUDIES', 15, '#645D55', 3)
    text(d, (45, 64), '塔罗卡片 · 三款视觉提案', 43, '#282722', 'bold')
    text(d, (1465, 83), '同一示例：月亮 / 正位', 21, '#565348', anchor='rt')
    rule(d, 46, 127, 1466, '#CFC5B7')
    for i, (file, card, letter, title, summary, color) in enumerate(items):
        card.save(OUT / f'{file}.png', optimize=True)
        x = 48 + i * 485
        d.rectangle((x-1, 152, x+446, 795), outline='#D5CEC1')
        board.paste(card.resize((445, 640), Image.Resampling.LANCZOS), (x, 154))
        d.rounded_rectangle((x, 822, x+38, 858), 8, fill=color)
        text(d, (x+19, 840), letter, 21, '#FFFFFF', 'mono', 'mm')
        text(d, (x+53, 826), title, 28, '#272720', 'bold')
        text(d, (x+53, 870), summary, 19, '#5F5B51')
    board.save(OUT / 'comparison.png', optimize=True)


if __name__ == '__main__':
    main()
