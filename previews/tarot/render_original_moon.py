"""Draw an original Moon tarot illustration from vector shapes, without image assets."""
from pathlib import Path
import math
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageColor

S, W, H = 2, 720, 1040
OUT = Path(__file__).resolve().parent
im = Image.new('RGB', (W*S, H*S), '#101936')
d = ImageDraw.Draw(im)
GOLD, GOLD2, SILVER = '#F5D694', '#9C845D', '#B1C7EA'


def p(v):
    return tuple(round(x*S) for x in v)


def box(b, fill=None, outline=None, width=1, r=0):
    d.rounded_rectangle(p(b), radius=r*S, fill=fill, outline=outline, width=round(width*S))


def ellipse(b, fill=None, outline=None, width=1):
    d.ellipse(p(b), fill=fill, outline=outline, width=round(width*S))


def trace(start, *segments):
    pts = [start]
    for seg in segments:
        if len(seg) == 2:
            pts.append(seg)
            continue
        x, y = pts[-1]
        a, b, c, e, f, g = seg
        for i in range(1, 33):
            t = i / 32
            u = 1 - t
            pts.append((u**3*x + 3*u*u*t*a + 3*u*t*t*c + t**3*f,
                        u**3*y + 3*u*u*t*b + 3*u*t*t*e + t**3*g))
    return pts


def path(pts, fill=None, edge=None, width=1):
    points = [p(point) for point in pts]
    if fill:
        d.polygon(points, fill=fill)
    if edge:
        d.line(points + ([points[0]] if fill else []), fill=edge, width=round(width*S), joint='curve')


def line(*pts, color, width=1):
    path(pts, edge=color, width=width)


def sparkle(x, y, r, color=GOLD):
    path([(x,y-r), (x+r*.20,y-r*.23), (x+r*.70,y), (x+r*.20,y+r*.23),
          (x,y+r), (x-r*.20,y+r*.23), (x-r*.70,y), (x-r*.20,y-r*.23)], color)


def label(x, y, value, size, color, face='sans', anchor='lt'):
    fname = {'sans':'msyh.ttc', 'bold':'msyhbd.ttc', 'song':'simsun.ttc', 'serif':'georgia.ttf', 'mono':'consola.ttf'}[face]
    font = ImageFont.truetype('C:/Windows/Fonts/'+fname, size*S)
    d.text(p((x,y)), value, fill=color, font=font, anchor=anchor)


def letterspaced(x, y, value, size, color, gap=3):
    font = ImageFont.truetype('C:/Windows/Fonts/consola.ttf', size*S)
    for ch in value:
        d.text(p((x,y)), ch, fill=color, font=font, anchor='lt')
        x += font.getlength(ch)/S + gap


def gradient(points, top, bottom, edge=None, width=1):
    vertices = [p(v) for v in points]
    left, right = min(x for x,y in vertices), max(x for x,y in vertices)
    upper, lower = min(y for x,y in vertices), max(y for x,y in vertices)
    w, h = right-left+1, lower-upper+1
    mask = Image.new('L', (w,h))
    ImageDraw.Draw(mask).polygon([(x-left,y-upper) for x,y in vertices], fill=255)
    ramp = Image.new('RGB',(1,h))
    a,b = ImageColor.getrgb(top),ImageColor.getrgb(bottom)
    ramp.putdata([tuple(round(x+(y-x)*i/max(1,h-1)) for x,y in zip(a,b)) for i in range(h)])
    im.paste(ramp.resize((w,h)), (left,upper), mask)
    if edge:
        path(points, edge=edge, width=width)
        line(points[-1], points[0], color=edge, width=width)


# Vessel: ink-blue card stock and an arched picture window.
box((20,20,700,1020), '#151F3F', '#A88B5E', 1.4, 29)
box((27,27,693,1013), None, '#36446C', 1, 24)
for x,y in [(37,39),(683,39),(37,1001),(683,1001)]:
    sparkle(x,y,7)
letterspaced(56,53,'WHALECHAN ARCANA',13,SILVER,3)
label(55,76,'大肥鱼塔罗',26,'#FFF1D6','bold')
label(660,60,'XVIII',33,GOLD,'serif','rt')
label(659,98,'月相航海志',12,SILVER,'sans','rt')

window = trace((48,760), (48,318), (48,207,158,130,360,130), (562,130,672,207,672,318), (672,760))
mask = Image.new('L', im.size)
ImageDraw.Draw(mask).polygon([p(v) for v in window],fill=255)
frame = im.copy()
# Indigo sky with a moonlit halo and subtle paper grain.
rng = random.Random(172)
scene = Image.new('RGB', (W, H))
pixels = []
for y in range(H):
    for x in range(W):
        t = max(0, 1-((x-360)/350)**2-((y-330)/380)**2)**2
        n = rng.choice([-2,-1,0,0,0,1,2])
        pixels.append(tuple(round(a+(b-a)*t)+n for a,b in zip((13,22,55),(57,76,140))))
scene.putdata(pixels)
im.paste(scene.resize(im.size), mask=mask)
for r in [132,154,180]:
    ellipse((360-r,318-r,360+r,318+r),outline='#50628A',width=.65)
for _ in range(155):
    x,y = rng.randint(57,663),rng.randint(139,478)
    r = rng.choice([.5,.5,.75,.9,1.3,1.6])
    ellipse((x-r,y-r,x+r,y+r),rng.choice(['#7C92BC','#B2C2D9','#DCC79F','#59709C']))
for x,y,r in [(169,226,11),(557,225,12),(226,169,5),(499,305,7),(95,411,9),(614,338,11),(187,347,6),(534,405,9),(119,288,4)]:
    sparkle(x,y,r)
# Layer a warm moon and asymmetrical moon-mare shapes inside the disk.
moon_mask = Image.new('L', im.size)
ImageDraw.Draw(moon_mask).ellipse(p((253,211,467,425)),fill=255)
moon_glow = Image.new('RGB', im.size, '#AB8D71')
im.paste(moon_glow, mask=moon_mask.filter(ImageFilter.GaussianBlur(24*S)).point(lambda a: int(a*.46)))
ellipse((253,211,467,425), '#F8DB99', '#FFF0BD', 1.7)
moon = im.copy()
ellipse((264,220,459,413), '#FCE3A9')
path(trace((271,271),(294,233,335,232,349,254),(371,281,332,288,316,305),(300,325,285,311,264,328),(254,305,261,283,271,271)), '#EAC183')
path(trace((403,316),(428,299,437,303,459,313),(464,340,451,376,420,395),(395,402,378,389,385,373),(391,361,369,348,381,338),(388,333,396,331,403,316)), '#EAC183')
ellipse((340,319,358,337),'#EACA91')
ellipse((325,368,341,381),'#EACA91')
ellipse((378,238,391,249),'#EACA91')
ellipse((279,348,292,361),'#EDCE94')
for _ in range(256):
    x,y = rng.randint(254,466),rng.randint(212,424)
    if (x-360)**2+(y-318)**2 < 98**2:
        r = rng.choice([.35,.45,.55,1.05])
        ellipse((x-r,y-r,x+r,y+r),rng.choice(['#E6BE83','#EFD197','#FFEAB9']))
im.paste(moon, mask=moon_mask.point(lambda a: 255-a))
# The reflected path widens toward the viewer; distant headlands frame it.
path(trace((43,460),(146,442,227,460,319,458),(432,456,517,450,678,460),(678,770),(42,770)), '#152B56')
path(trace((45,458),(93,443,132,397,198,432),(232,451,248,449,274,458),(45,470)), '#101C3C')
path(trace((498,457),(532,432,583,414,614,429),(638,442,659,442,678,450),(678,468)), '#111E43')
for i in range(39):
    y = 464+i*7.65
    x = 360+rng.randint(-6,6)
    w = 17 + i*2.7 + rng.random()*21
    line((x-w,y),(x+w,y),color=rng.choice(['#D8AD70','#EBCB8E','#A3886B','#6E6974','#BCA080']),width=rng.choice([1,1.25,2,2.4]))
for i in range(23):
    y = 476+i*12.4
    for x in (rng.randint(65,190),rng.randint(498,621)):
        w = rng.randint(25,65)
        path(trace((x-w,y),(x-w*.5,y-5,x+w*.3,y-5,x+w,y)),edge=rng.choice(['#293F71','#45699A','#334D80']),width=1.2)
# Original mascot: round blue whale, navy-and-cream bonnet, gold-trimmed bow.
navy, rim, pale = '#141F48', '#92C9EF', '#FFF2DB'
body = trace((131,560),(138,507,211,464,289,465),(372,463,406,514,460,515),
             (492,518,514,502,529,480),(493,469,489,435,505,414),
             (531,417,550,438,559,459),(580,444,610,451,632,470),
             (612,500,580,505,558,493),(539,559,492,605,431,621),
             (355,652,229,649,162,613),(140,601,127,582,131,560))
gradient(body,'#4F85DD','#314EA7',navy,4)
path(trace((146,574),(198,593,261,588,323,595),(371,600,415,600,454,608),
           (365,656,230,648,167,614),(149,603,139,590,146,574)), '#BBDAF6', '#6C9ADB',1.3)
path(trace((161,530),(193,500,230,489,269,489),(310,488,342,507,356,519)),edge='#78AFE9',width=2.7)
path(trace((413,534),(462,559,500,530,520,509)),edge='#80B7EE',width=2)
path(trace((506,426),(511,448,529,466,548,475)),edge='#8EC1F0',width=2.2)
path(trace((574,480),(589,478,603,471,613,470)),edge='#8EC1F0',width=2)
# Fin in front of the body.
fin = trace((383,562),(397,571,407,595,444,604),(429,627,389,631,369,609),(356,592,366,572,383,562))
gradient(fin,'#699FE6','#3554AE',navy,3)
path(trace((378,583),(380,598,401,609,416,610)),edge=rim,width=1.8)
# Ruffled bonnet and raised blue band.
cap = trace((177,501),(177,482,195,473,207,475),(200,460,212,447,232,448),
            (234,428,254,426,268,439),(282,423,308,429,310,445),
            (332,433,354,443,348,462),(372,457,387,472,377,490),
            (394,489,400,509,385,521),(356,529,330,508,299,501),
            (261,490,220,491,177,501))
gradient(cap,'#FFF7E9','#CFDBF6',navy,3)
path(trace((210,484),(247,459,291,453,332,471),(348,479,370,498,384,511),
           (376,517,374,518,370,517),(329,490,303,480,269,478),(245,477,221,489,198,494),(200,490,205,487,210,484)), '#294B9F',navy,1.4)
for a,b in [((224,452),(230,470)),((257,438),(261,459)),((294,441),(289,459)),((330,449),(320,467)),((355,471),(343,485)),((378,496),(362,504))]:
    line(a,b,color='#9BACD9',width=1.7)
# Two asymmetric eyes, pink cheeks, and a tiny smile.
for x,y,rx,ry in [(179,544,9,11),(255,549,12,15)]:
    ellipse((x-rx,y-ry,x+rx,y+ry),'#182444')
    ellipse((x+1,y+1,x+rx-1,y+ry-1),'#356AAF')
    ellipse((x-4,y-6,x+1,y-1),'#F6FAFF')
    ellipse((x+2,y+3,x+5,y+6),'#8FE1FF')
for x,y in [(162,561),(272,568)]:
    ellipse((x-11,y-4,x+11,y+4),'#D286AB')
path(trace((198,561),(202,567,207,567,211,562),(216,569,224,567,226,560)),edge=navy,width=2.7)
# Bow and amber gem, a visual echo of the moon.
for idx, shape in enumerate([
    trace((318,570),(299,552,283,553,288,568),(289,584,304,588,319,578),(318,570)),
    trace((322,569),(333,550,355,551,354,563),(356,581,341,588,324,578),(322,569)),
    trace((320,578),(318,595,307,601,302,610),(314,609),(319,615),(327,588),(336,609),(343,601),(335,584),(320,578)),
]):
    path(shape, '#243B83', '#E9BB74', 1.8)
ellipse((313,565,329,582),'#F8D58C',navy,1.3)
ellipse((317,568,325,577),'#79C6EF')
# Foreground foam and bubbles around the swimming silhouette.
for pts in [((94,633),(166,651,229,666,311,658)),((146,673),(265,700,357,691,470,666)),((382,652),(466,640,516,616,560,582)),((502,641),(540,618,567,599,582,578)),((78,698),(128,701,177,707,207,716))]:
    path(trace(*pts),edge='#669BC4',width=1.8)
for x,y,r in [(105,576,7),(112,551,3),(552,545,5),(584,524,7),(602,557,4),(119,619,3),(520,604,3),(635,523,4)]:
    ellipse((x-r,y-r,x+r,y+r),outline='#9BD2ED',width=1.15)
    if r > 4:
        ellipse((x-r*.55,y-r*.60,x-r*.25,y-r*.29),'#D4ECF9')
sparkle(581,565,11,'#F5D58F')
sparkle(117,595,8,'#F5D58F')
# Restore the card stock outside the arched illustration, then ink its border.
im.paste(frame, mask=mask.point(lambda a: 255-a))
path(window,edge=GOLD2,width=1.2)
line((48,760),(672,760),color=GOLD2,width=1.2)
letterspaced(72,730,'MOONLIT CROSSING',12,'#BFCBE9',2)
sparkle(648,737,8)
# Reading remains distinct from the original illustration.
label(54,786,'月 亮',56,'#FFF2D7','song')
letterspaced(217,819,'THE MOON',18,GOLD,3)
box((557,801,667,847),'#EED29A',r=22)
label(612,824,'正位',22,'#182745','bold','mm')
label(57,866,'迷雾  /  不安  /  潜意识  /  幻象',21,'#B9CEF1')
line((54,908),(666,908),color='#475D88')
label(56,929,'雾里看不清方向时，别急着下判断。',25,'#F2F1F8')
label(56,968,'先听听自己的不安，再决定往哪边游。',25,'#F2F1F8')
im.resize((W,H),Image.Resampling.LANCZOS).save(OUT / 'original-moon.png',optimize=True)
