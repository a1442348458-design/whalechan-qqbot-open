"""Show the exact local WhaleChan source images; this is not a tarot-card mock-up."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EMOJI = ROOT / 'backend/qq_plugins/ai_emoji/assets/whale_chan_v1'
ADULT = ROOT / 'backend/app/modules/qqbot/core/assets/whale_girl.png'
CANVAS = Image.new('RGB', (1360, 885), '#EFF3FC')
d = ImageDraw.Draw(CANVAS)


def text(x, y, value, size, color='#1B2F57', font='msyh.ttc'):
    d.text((x, y), value, fill=color, font=ImageFont.truetype(f'C:/Windows/Fonts/{font}', size), anchor='lt')


def sprite(file, area):
    x, y, w, h = area
    with Image.open(file) as source:
        art = source.convert('RGBA')
    art.thumbnail((w, h), Image.Resampling.LANCZOS)
    CANVAS.paste(art, (x+(w-art.width)//2, y+(h-art.height)//2), art)


def panel(bounds, fill):
    d.rounded_rectangle(bounds, radius=24, fill=fill, outline='#C3D3EF', width=1)


text(45, 35, 'WHALECHAN  /  CHARACTER REFERENCE', 16, '#47639B', 'consola.ttf')
text(43, 67, '大肥鱼 · 角色参考对照', 48, font='msyhbd.ttc')
text(47, 134, '下面是项目原素材，仅用于对照设定，不是新塔罗牌面。', 21, '#546889')
panel((43, 185, 500, 803), '#F9FBFF')
panel((521, 185, 1316, 803), '#F9FBFF')
text(67, 211, 'A  等身版 · 帮助菜单右上角', 25, font='msyhbd.ttc')
text(548, 211, 'B  Q 版 · 项目表情包', 25, font='msyhbd.ttc')
text(68, 250, '项目原立绘，不另换网图人设', 17, '#546889')
text(549, 250, '按项目内的脸型、比例、服装与表情作参考', 17, '#546889')
sprite(ADULT, (76, 295, 390, 433))
sprite(EMOJI/'whale_v1_confused.png', (547, 302, 371, 371))
sprite(EMOJI/'whale_v1_happy.png', (917, 302, 371, 371))
text(702, 694, '困惑', 20)
text(1071, 694, '开心', 20)
d.line((67, 739, 477, 739), fill='#CBD7ED')
d.line((548, 739, 1288, 739), fill='#CBD7ED')
text(67, 758, '保留女仆长裙、渐变长发和大鲸尾', 16, '#405A87')
text(548, 758, '保留圆脸大眼、头鳍、围裙鲸标与大鲸尾', 16, '#405A87')
text(45, 835, 'C  独立塔罗：不用大肥鱼，不使用上述角色设定。', 20, '#334C7C', 'msyhbd.ttc')
CANVAS.save(HERE / 'whale-character-reference.png', optimize=True)
