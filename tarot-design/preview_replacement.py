from urllib.request import Request, urlopen
from urllib.parse import urljoin, urlsplit, unquote
from pathlib import Path
from io import BytesIO
from lxml import html
from PIL import Image, ImageDraw, ImageFont, ImageOps
from concurrent.futures import ThreadPoolExecutor
import re

ROOT=Path(__file__).resolve().parent.parent
BASE='https://commons.wikimedia.org'
SETS=[('Geldard 高清清理版','Rider-Waite-Smith_tarot_deck_(Geldard)', ['The Fool','The Star','The Moon','Ace of Cups']),('Pam-A 古版扫描（TaionWC）','Rider-Waite-Smith_tarot_deck_(TaionWC)', ['RWS Tarot 00 Fool','RWS Tarot 17 Star','RWS Tarot 18 Moon','Cups01']),('Immanuelle 矢量版','Vectorized_Tarot_by_Immanuelle',['RWS Tarot 00 Fool','RWS Tarot 17 Star','RWS Tarot 18 Moon','Cups01'])]

def get(url):
    return urlopen(Request(url,headers={'User-Agent':'TarotDeckPreview/1.0 (WhaleChan local asset review)'}),timeout=15).read()

def set_preview(item):
    label,cat,names=item
    doc=html.fromstring(get(BASE+'/wiki/Category:'+cat))
    gallery=doc.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " gallerybox ")]')
    print(cat,len(gallery),flush=True)
    out=[]
    for name in names:
        vals=[]
        for el in gallery:
            for a in el.xpath('.//a[starts-with(@href,"/wiki/File:")][.//img]'):
                href=a.get('href'); stem=unquote(href).split('/wiki/File:')[-1].replace('_',' ').rsplit('.',1)[0]; im=a.xpath('.//img')[0];
                if re.sub(r' \(Rider-Waite Smith tarot deck\)$','',stem)==name:
                    vals.append((href,im.get('src'),im.get('srcset','')))
        assert len(vals)==1, (cat,name,vals)
        href,src,srcset=vals[0]
        page=html.fromstring(get(BASE+href)); license_id=page.xpath('//*[starts-with(@class,"licensetpl") and (contains(@class,"short") or contains(@class,"long"))]'); print(cat,name,[(x.get('class'),x.text_content().strip()) for x in license_id],flush=True)
        src=urljoin(BASE,src); imgurl=urlsplit(src)._replace(query='').geturl(); orig=page.xpath('//*[@class="fullImageLink"]/a/@href');
        if not orig: orig=page.xpath('//*[@id="file"]/a/@href')
        options=[urljoin(BASE,orig[0])] if orig and not href.endswith('.svg') else []
        if srcset:
            options.extend(urljoin(BASE,url) for url in re.findall(r'(\S+)\s+[12](?:\.5)?x',srcset)[::-1])
        options.extend([imgurl, imgurl.replace('thumb.wikimedia.org','upload.wikimedia.org')]);
        for url in options:
            try:
                img=Image.open(BytesIO(get(url))); img.load(); out.append(img.convert('RGB')); print('image',img.size,url,flush=True); break
            except Exception as e: print(type(e).__name__,str(e),url,flush=True)
        else: raise RuntimeError((name,options))
    return (label,out)

if __name__=='__main__':
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(set_preview, x) for x in SETS]
        results=[]
        for fx in futures:
            try: results.append(fx.result())
            except Exception as e: print('set failed:',repr(e),flush=True)
    if not results: raise RuntimeError('No reference images downloaded')
    local=[Image.open(ROOT/'backend/qq_plugins/tarot/cards'/n).convert('RGB') for n in ('00_Fool.jpg','17_Star.jpg','18_Moon.jpg','Cups01.jpg')]
    results.insert(0,('插件现有牌面',local))
    im=Image.new('RGB',(1136,136+285*len(results)), '#f2eee7'); d=ImageDraw.Draw(im)
    def txt(x,y,s,z=24,color='#292824',anchor='lm',bold=False): d.text((x,y),s,fill=color,font=ImageFont.truetype('C:/Windows/Fonts/'+('msyhbd.ttc' if bold else 'msyh.ttc'),z),anchor=anchor)
    txt(34,42,'塔罗插件 · 替换素材对照',35,bold=True); txt(35,82,'同一张牌对比不同图源；首行为插件当前素材。',17,color='#655e56')
    for i,n in enumerate(['愚者','星星','月亮','圣杯王牌']): txt(360+i*205,122,n,20,anchor='mm',bold=True)
    for i,(label,imgs) in enumerate(results):
        y=139+i*285; d.line((34,y,1101,y),fill='#c7beb0',width=1)
        txt(35,y+43,f'0{i}',23,color='#877564');
        for j,t in enumerate(label.replace('（','\n（').splitlines()): txt(35,y+83+j*31,t,19,bold=True)
        for j,face in enumerate(imgs):
            face=ImageOps.contain(face,(162,254),Image.Resampling.LANCZOS); x=360+j*205-face.width//2; Y=y+15+(254-face.height)//2
            d.rectangle((x+3,Y+4,x+face.width+2,Y+face.height+3),fill='#d6ccc0'); im.paste(face,(x,Y))
    im.save(ROOT/'tarot-design'/'plugin-deck-comparison.jpg',quality=92,subsampling=0,optimize=True)
