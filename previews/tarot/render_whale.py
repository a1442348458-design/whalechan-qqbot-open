"""Offline previews of two WhaleChan mascot treatments."""
import random

from PIL import Image, ImageDraw

from render import OUT, PLUGIN, CARD, INFO, art, backdrop, chip, lines, orbit, rule, star, text, tracked

ASSETS = PLUGIN.parent / 'ai_emoji' / 'assets' / 'whale_chan_v1'


def mascot(im, expression, x, y, size):
    with Image.open(ASSETS / f'whale_v1_{expression}.png') as image:
        sprite = image.convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)
    im.paste(sprite, (x, y), sprite)


def night():
    im = backdrop((13, 20, 51), (37, 68, 132), (316, 340), (411, 519), [0,0,0,1,-1], 10)
    d = ImageDraw.Draw(im)
    gold, cream, muted = '#F4D692', '#FFF4DC', '#AECBF2'
    d.rounded_rectangle((21, 21, 618, 898), 26, outline='#637EA8')
    d.rounded_rectangle((28, 28, 611, 891), 22, outline='#304674')
    tracked(d, 52, 52, 'WHALECHAN TAROT', 13, muted, 3)
    tracked(d, 586, 52, 'ARCANA / XVIII', 13, gold, 3, 'right')
    text(d, (52, 77), '大肥鱼的潮汐占卜', 32, cream, 'song')
    rule(d, 52, 124, 588, '#5775A7')
    for r in [152, 187, 216, 242]:
        orbit(d, 320, 351, r, '#4966A1')
    rng = random.Random(18)
    for _ in range(80):
        x, y = rng.randint(53, 585), rng.randint(143, 572)
        d.point((x, y), fill=rng.choice(['#95B5ED', '#7392C9', '#546DAC']))
    for x, y, r in [(103, 219, 10), (534, 246, 12), (126, 391, 14), (510, 329, 7), (102, 505, 7), (555, 170, 5)]:
        star(d, x, y, r, gold)
    d.ellipse((89, 289, 132, 332), fill=gold)
    d.ellipse((104, 281, 140, 319), fill='#213971')
    art(im, 200, 151, 240, 6, (4, 8, 26, 226), '#D6B678')
    mascot(im, 'confused', 416, 398, 180)
    d.rounded_rectangle((470, 562, 585, 589), 13, fill='#203964', outline='#5776AC')
    text(d, (528, 575), '大肥鱼领读', 15, '#E1EDFF', anchor='mm')
    rule(d, 52, 604, 588, '#5775A7')
    text(d, (54, 628), CARD['name'], 54, cream, 'song')
    tracked(d, 182, 656, CARD['en'].upper(), 17, muted, 3, kind='serif')
    d.rounded_rectangle((481, 640, 585, 680), 20, fill='#F4D692')
    text(d, (533, 659), '正位', 22, '#202E50', 'bold', 'mm')
    x = 54
    for k in INFO['keywords']:
        x = chip(d, x, 699, k, '#203964', '#E2EEFF', '#5776AC')
    text(d, (54, 756), '牌面解读', 16, gold, 'bold')
    lines(d, 54, 787, INFO['meaning'], 26, '#E8F0FF', 484, 38)
    return im


def booth():
    im = backdrop((203, 222, 246), (237, 247, 255), (291, 273), (540, 695), [0,0,0,1,-1], 28)
    d = ImageDraw.Draw(im)
    ink, mid, line = '#183660', '#3B5E8D', '#9BBBE7'
    d.rounded_rectangle((19, 19, 620, 900), 32, outline='#F8FDFF', width=3)
    d.rounded_rectangle((42, 42, 597, 121), 25, fill='#F8FCFF', outline=line, width=2)
    d.rounded_rectangle((56, 56, 104, 105), 15, fill='#2851A2')
    star(d, 80, 80, 12, '#FFE6A7')
    text(d, (120, 58), '大肥鱼占卜摊', 33, ink, 'bold')
    tracked(d, 121, 98, 'WHALECHAN TAROT CLUB', 11, mid, 2)
    tracked(d, 580, 76, 'NO. 018', 15, mid, 2, 'right')
    for r in [112, 137, 165, 195]:
        orbit(d, 444, 372, r, '#ADC8EE')
    rng = random.Random(224)
    for _ in range(34):
        x, y, r = rng.randint(42, 601), rng.randint(135, 594), rng.randint(2, 6)
        d.ellipse((x-r, y-r, x+r, y+r), outline='#F6FCFF')
    for x, y, r in [(66, 159, 10), (326, 190, 10), (528, 166, 15), (588, 245, 10)]:
        star(d, x, y, r, '#FFFFFF')
    art(im, 54, 173, 222, 8, (37, 76, 145, 120), '#FFF2C9')
    mascot(im, 'smug', 269, 185, 319)
    # Draw a short character line independently of the canonical reading.
    d.polygon([(451, 529), (481, 496), (497, 529)], fill='#2D5093')
    d.rounded_rectangle((290, 523, 598, 602), radius=21, fill='#2D5093')
    text(d, (306, 535), '大肥鱼碎碎念', 14, '#FFE8A9', 'bold')
    text(d, (306, 563), '雾还没散，本鱼先不急。', 21, '#FFFFFF')
    d.rounded_rectangle((41, 624, 598, 874), radius=25, fill='#FCFEFF', outline=line, width=2)
    text(d, (60, 648), CARD['name'], 48, ink, 'bold')
    tracked(d, 180, 681, CARD['en'].upper(), 16, mid, 2)
    d.rounded_rectangle((485, 651, 575, 692), radius=20, fill='#2851A2')
    text(d, (530, 671), '正位', 21, '#FFFFFF', 'bold', 'mm')
    x = 61
    for k in INFO['keywords']:
        x = chip(d, x, 712, k, '#E5F0FF', ink)
    rule(d, 61, 764, 578, '#C1D5F0')
    lines(d, 61, 784, INFO['meaning'], 26, ink, 485, 36)
    return im


def main():
    board = Image.new('RGB', (1130, 912), '#EDF2FB')
    d = ImageDraw.Draw(board)
    tracked(d, 43, 29, 'WHALECHAN / TAROT STUDIES', 14, '#53698F', 3)
    text(d, (42, 58), '大肥鱼 × 塔罗', 42, '#202E50', 'bold')
    text(d, (1088, 71), '月亮 / 正位', 19, '#53698F', anchor='rt')
    rule(d, 42, 115, 1088, '#BFCDE5')
    for i, (key, name, canvas) in enumerate([
        ('d-moon-tide', 'D · 大肥鱼的潮汐占卜', night()),
        ('e-tarot-booth', 'E · 大肥鱼占卜摊', booth()),
    ]):
        canvas.save(OUT / f'{key}.png', optimize=True)
        x = 42 + i * 544
        board.paste(canvas.resize((502, 722), Image.Resampling.LANCZOS), (x, 133))
        text(d, (x, 875), name, 23, '#202E50', 'bold')
    board.save(OUT / 'whale-comparison.png', optimize=True)


if __name__ == '__main__':
    main()
