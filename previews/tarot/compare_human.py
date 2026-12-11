"""Compose the three original studies without affecting the QQ bot."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

folder = Path(__file__).resolve().parent
board = Image.new('RGB',(1450,865),'#EFECE5')
d = ImageDraw.Draw(board)


def text(x,y,s,size,c,font='msyh.ttc',anchor='lt'):
    d.text((x,y),s,fill=c,font=ImageFont.truetype('C:/Windows/Fonts/'+font,size),anchor=anchor)


text(42,27,'WHALECHAN   /   ORIGINAL ARCANA STUDIES',16,'#53635D','consola.ttf')
text(41,58,'大肥鱼塔罗 · 人形牌面提案',39,'#202826','msyhbd.ttc')
text(1408,74,'XVIII  /  月亮',22,'#515D56',anchor='rt')
d.line((42,117,1408,117),fill='#C5C1B5')
for i,(filename,code,title,desc,ink) in enumerate([
    ('human-a-nouveau.png','A','潮汐新艺术','成人比例 · 海纹弧线与装饰边框','#345D62'),
    ('human-b-storybook.png','B','月夜童话','Q 版人形 · 灯笼与夜色里的冒险','#695986'),
    ('human-c-abyss.png','C','深海信号','自由发挥 · 科幻航海档案','#9B542E'),
]):
    x=42+i*467
    with Image.open(folder/filename) as card:
        board.paste(card.convert('RGB').resize((432,624),Image.Resampling.LANCZOS),(x,139))
    d.rounded_rectangle((x,784,x+32,816),radius=7,fill=ink)
    text(x+16,800,code,18,'#FFFFFF','consolab.ttf','mm')
    text(x+44,787,title,24,'#202826','msyhbd.ttc')
    text(x+44,825,desc,16,'#505C56')
board.save(folder/'human-tarot-comparison.png',optimize=True)
