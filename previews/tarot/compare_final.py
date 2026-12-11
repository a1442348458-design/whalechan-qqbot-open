"""Compare three Moon scenes that deliberately avoid the original deck's composition."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
out = Image.new('RGB',(1390,842),'#121824')
d=ImageDraw.Draw(out)


def txt(x,y,s,size,color='#ECEEFF',font='msyh.ttc',anchor='lt'):
    d.text((x,y),s,fill=color,font=ImageFont.truetype('C:/Windows/Fonts/'+font,size),anchor=anchor)


txt(43,29,'XVIII   /   VISUAL CONCEPTS',15,'#AEBDDB','consola.ttf')
txt(42,55,'月亮 · 新构图',40,font='msyhbd.ttc')
d.line((43,108,1347,108),fill='#374259')
for i,(file,key,caption,sub) in enumerate([
    ('final-a-mirror.png','A','等身大肥鱼','角色参考：项目帮助图立绘'),
    ('final-b-reflection.png','B','Q 版大肥鱼','角色参考：项目 Q 版表情'),
    ('final-c-refraction.png','C','失焦影像','独立抽象设计，不含角色'),
]):
    x=42+i*446
    with Image.open(ROOT/file) as card:
        card.verify()
    with Image.open(ROOT/file) as card:
        assert card.size == (720,1040), card.size
        out.paste(card.convert('RGB').resize((414,598),Image.Resampling.LANCZOS),(x,127))
    d.line((x,738,x+414,738),fill='#374259')
    txt(x,753,key,19,'#C4CEF1','consolab.ttf')
    txt(x+34,751,caption,25,font='msyhbd.ttc')
    txt(x+35,788,sub,17,'#B5C2DB')
out.save(ROOT/'moon-recomposed.png',optimize=True)
