from urllib.request import urlopen
from pathlib import Path
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
import json, re
from PIL import Image, ImageDraw, ImageFont, ImageOps

OUT=Path(__file__).resolve().parent
base='https://raw.githubusercontent.com/mixvlad/TarotCards/master/tarot/soimoi/720px/'
required={c['file'] for c in json.loads((OUT.parent/'backend/qq_plugins/tarot/tarot_data.json').read_text(encoding='utf-8'))['cards']}
with urlopen('https://github.com/mixvlad/TarotCards/tree/master/tarot/soimoi/720px',timeout=15) as r:
    listed=set(re.findall(r'[A-Za-z0-9_]+\.jpg',r.read().decode()))
missing=required-listed
assert len(required)==78 and not missing,missing
print('Matched all 78 plugin filenames',flush=True)
examples=[('00_Fool.jpg','愚者'),('02_High_Priestess.jpg','女祭司'),('17_Star.jpg','星星'),('18_Moon.jpg','月亮'),('19_Sun.jpg','太阳'),('Cups01.jpg','圣杯王牌')]
def grab(entry):
    with urlopen(base+entry[0],timeout=15) as r:
        face=Image.open(BytesIO(r.read())).convert('RGB')
    print(entry[0],face.size,flush=True)
    return face
with ThreadPoolExecutor(max_workers=6) as pool:
    faces=list(pool.map(grab,examples))
im=Image.new('RGB',(1400,621),'#141b27'); d=ImageDraw.Draw(im)
def txt(x,y,t,s,fg='#f2efe6',bold=False,anchor='lm'):
    d.text((x,y),t,fill=fg,font=ImageFont.truetype('C:/Windows/Fonts/'+('msyhbd.ttc' if bold else 'msyh.ttc'),s),anchor=anchor)
d.line((44,30,1356,30),fill='#718092')
txt(44,71,'SOIMOI TAROT',43,bold=True); txt(1356,75,'78 张原始牌面 · 6 张实图预览',22,'#b9c8d7',anchor='rm')
for i,(face,(_,name)) in enumerate(zip(faces,examples)):
    x=44+i*221; y=125
    thumb=ImageOps.contain(face,(205,383),Image.Resampling.LANCZOS)
    dx=x+(205-thumb.width)//2; dy=y+(383-thumb.height)//2
    d.rectangle((dx-1,dy-1,dx+thumb.width,dy+thumb.height),outline='#586879')
    im.paste(thumb,(dx,dy)); txt(x+102,532,name,23,bold=True,anchor='mm')
d.line((44,563,1356,563),fill='#718092')
txt(44,588,'Soimoi Tarot by Mike Koz (koz.tv)  ·  CC BY 4.0  ·  仅缩放排版',17,'#b9c8d7')
im.save(OUT/'soimoi-plugin-preview.jpg',quality=94,subsampling=0,optimize=True)
