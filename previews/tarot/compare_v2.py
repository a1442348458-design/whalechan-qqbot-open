"""Arrange the approved A/B/C directions for side-by-side review."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

folder = Path(__file__).resolve().parent
board = Image.new('RGB', (1450, 862), '#F0EDE7')
d = ImageDraw.Draw(board)


def text(x, y, value, size, color, face='msyh.ttc', anchor='lt'):
    font = ImageFont.truetype('C:/Windows/Fonts/'+face, size)
    d.text((x,y), value, fill=color, font=font, anchor=anchor)


text(43,29,'TAROT ILLUSTRATION STUDIES   /   XVIII',15,'#565D61','consola.ttf')
text(42,59,'月亮 · 三款原创牌面',41,'#15283E','msyhbd.ttc')
text(1408,77,'同一张牌 · 三种设计',20,'#586269',anchor='rt')
d.line((42,117,1408,117),fill='#C9C5BE')
for i,(file,letter,title,caption,tag) in enumerate([
    ('v2-a-moon-tide.png','A','等身大肥鱼','参考帮助菜单立绘 · 月下回望','#2F5071'),
    ('v2-b-lantern.png','B','Q 版大肥鱼','参考项目表情 · 提灯探路','#715287'),
    ('v2-c-woodcut.png','C','夜航木刻','独立原创 · 不含大肥鱼','#853C33'),
]):
    x=42+i*467
    with Image.open(folder/file) as preview:
        preview.verify()
    with Image.open(folder/file) as preview:
        assert preview.size == (720, 1040), (file, preview.size)
        board.paste(preview.convert('RGB').resize((432,624),Image.Resampling.LANCZOS),(x,138))
    d.rounded_rectangle((x,784,x+32,816),radius=7,fill=tag)
    text(x+16,800,letter,18,'#FFFFFF','consolab.ttf','mm')
    text(x+46,787,title,24,'#17263B','msyhbd.ttc')
    text(x+46,825,caption,16,'#575D66')
board.save(folder/'tarot-redesign-comparison.png',optimize=True)
