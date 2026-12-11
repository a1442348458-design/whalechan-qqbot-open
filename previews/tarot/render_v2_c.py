"""Original Moon card, independent two-ink linocut concept. No source images."""
from pathlib import Path
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFont

S, W, H = 3, 720, 1040
PAPER = '#EAD9B3'
CREAM = '#F2E2BD'
INDIGO = '#172B44'
MID = '#324359'
DUST = '#706F68'
RED = '#A43F34'
REDLIGHT = '#C96C53'
RUST = '#713A36'
DARK = '#11243C'
DIR = Path(__file__).resolve().parent
im = Image.new('RGB', (W*S,H*S), PAPER)
d = ImageDraw.Draw(im)
rng = random.Random(1857)


def p(x,y): return round(x*S),round(y*S)
def b(v): return p(*v[:2])+p(*v[2:])
def rect(v, f=None, o=None, width=1): d.rectangle(b(v),fill=f,outline=o,width=max(1,round(width*S)))
def oval(v, f=None, o=None, width=1): d.ellipse(b(v),fill=f,outline=o,width=max(1,round(width*S)))
def line(points,c,w=1): d.line([p(*a) for a in points],fill=c,width=max(1,round(w*S)),joint='curve')
def points(start,*commands):
    out=[start]
    for cmd in commands:
        if len(cmd)==2: out.append(cmd); continue
        xx,yy=out[-1]; x1,y1,x2,y2,x3,y3=cmd
        for i in range(1,32):
            t=i/31; u=1-t
            out.append((u*u*u*xx+3*u*u*t*x1+3*u*t*t*x2+t*t*t*x3,u*u*u*yy+3*u*u*t*y1+3*u*t*t*y2+t*t*t*y3))
    return out


def draw_poly(poly,f,o=None,w=1):
    d.polygon([p(*a) for a in poly],fill=f)
    if o: line(poly+[poly[0]],o,w)


def area(start,*commands,fill,edge=None,w=1): draw_poly(points(start,*commands),fill,edge,w)
def stroke(start,*commands,c=PAPER,w=1): line(points(start,*commands),c,w)
def ray(x,y,r,c):
    draw_poly([(x,y-r),(x+r*.15,y-r*.16),(x+r*.71,y),(x+r*.15,y+r*.16),(x,y+r),(x-r*.15,y+r*.16),(x-r*.71,y),(x-r*.15,y-r*.16)],c)


def label(x,y,t,size,c,font='simsun.ttc',anchor='lt',tracking=0):
    font=ImageFont.truetype('C:/Windows/Fonts/'+font,size*S)
    if not tracking:
        d.text(p(x,y),t,fill=c,font=font,anchor=anchor)
        return
    lengths=[font.getlength(s)/S+tracking for s in t]
    if 'm' in anchor: x -= (sum(lengths)-tracking)*.5
    for length,s in zip(lengths,t):
        d.text(p(x,y),s,fill=c,font=font,anchor='lt'); x+=length


# Letterpress rails and paper margins.
rect((20,20,699,1019),None,INDIGO,2.2)
rect((29,29,690,1010),None,INDIGO,.8)
for x,y in [(33,33),(685,33),(33,1006),(685,1006)]: ray(x,y,8,RED)
label(53,43,'NO. XVIII',15,RED,'georgia.ttf',tracking=2)
label(665,42,'夜航版画',18,INDIGO,anchor='rt')
rect((48,75,672,883),INDIGO,DARK,2)
rect((57,84,663,874),None,PAPER,1)

# Printed top field, moon orbit and the lunar disk.
cx,cy,rad=362,283,137
for i in range(304):
    x,y=rng.uniform(63,658),rng.uniform(89,534)
    if (x-cx)**2+(y-cy)**2 > 164**2:
        rr=rng.choice([.25,.46,.65,.9,1.14])
        oval((x-rr,y-rr,x+rr,y+rr),rng.choice([DUST,'#8C8670','#9D8F74','#58616A']))
for angle in range(0,360,6):
    a=math.radians(angle-90)
    j=angle//6
    rr=157 if j%5==0 else 166
    length=13 if j%5==0 else (5 if j%2 else 8)
    v=(math.cos(a),math.sin(a)); n=(-v[1],v[0])
    draw_poly([(cx+rr*v[0]-n[0],cy+rr*v[1]-n[1]),(cx+(rr+length)*v[0],cy+(rr+length)*v[1]),(cx+rr*v[0]+n[0],cy+rr*v[1]+n[1])],PAPER if j%5==0 else REDLIGHT)
oval((cx-rad-5,cy-rad-5,cx+rad+5,cy+rad+5),None,REDLIGHT,1.7)
oval((cx-rad,cy-rad,cx+rad,cy+rad),CREAM)
# Rough dark washes carved into the pale surface of the moon, not a replica of the Waite face.
moon_mask=Image.new('L',im.size)
ImageDraw.Draw(moon_mask).ellipse(b((cx-rad+4,cy-rad+4,cx+rad-4,cy+rad-4)), fill=255)
base=im.copy()
area((311,154),(312,188,343,181,348,213),(352,239,326,240,312,256),(303,273,318,282,305,299),(289,326,244,306,227,309),(219,278,219,213,262,173),(285,159,303,153,311,154),fill='#D7B481')
area((497,253),(485,267,466,251,448,263),(433,269,429,285,443,292),(465,310,443,331,417,338),(395,346,410,379,389,393),(381,401,360,415,367,426),(454,425,510,382,505,307),(504,278,499,263,497,253),fill='#CBA576')
for i in range(315):
    x,y=rng.uniform(227,498),rng.uniform(150,421)
    if (x-cx)**2+(y-cy)**2 < 130**2:
        w,l=rng.uniform(.5,2),rng.uniform(1,7)
        line([(x,y),(x+w,y-l)],rng.choice(['#DFC698','#E3CCA0','#D9B98B','#F3E4BC']),rng.uniform(.35,.8))
for x,y,r in [(331,312,13),(281,201,9),(388,205,8),(370,379,10),(467,330,14),(397,239,19),(299,355,6)]:
    oval((x-r,y-r,x+r,y+r),None,'#C3986C',.75)
    stroke((x-r*.78,y+.3*r),(x-r*.35,y+.95*r,x+r*.35,y+.9*r,x+r*.7,y+.23*r),c='#D6B482',w=.85)
im.paste(base,mask=moon_mask.point(lambda alpha:255-alpha))

# Small night ornaments, vapor and droplets.
for x,y,r in [(93,179,9),(589,209,10),(113,336,14),(594,354,13),(156,241,6),(570,152,5),(519,162,4),(193,168,5),(627,277,8),(81,266,7)]:
    ray(x,y,r,PAPER); oval((x-2,y-2,x+2,y+2),REDLIGHT)
for x,y in [(268,398),(302,421),(351,431),(394,435),(430,423),(459,401)]:
    area((x,y-7),(x+3,y-1,x+8,y+4,x+3,y+8),(x-2,y+12,x-7,y+5,x-4,y),(x-2,y-3,x-1,y-4,x,y-7),fill=REDLIGHT)
for start,end,dy in [(67,257,339),(466,654,332),(67,251,373),(477,655,370),(77,240,408),(507,652,395)]:
    for j in range(3):
        x=start+j*13; z=end-j*10; y=dy+j*5
        stroke((x,y),(x+38,y-9,z-56,y-7,z,y-1),c=['#858378','#5D6470','#536170'][j],w=[1.25,.7,.55][j])

# Layered banks forming an inland route down to the dark water.
area((58,552),(108,519,144,499,212,492),(266,488,319,464,380,468),(468,469,551,500,664,514),(664,874),(58,874),fill='#2A394B')
area((58,586),(150,562,177,539,212,531),(277,513,335,488,373,482),(447,470,512,543,664,544),(664,874),(58,874),fill=MID)
for i in range(65):
    x=rng.uniform(65,651); y=rng.uniform(505,671)
    if y< 497+.14*abs(x-380): continue
    stroke((x,y),(x+4,y-2,x+7,y-2,x+11,y-4),c=rng.choice(['#64706F','#858476','#40536A']),w=.6)
# A winding ribbon of worn ochre between two gate towers.
area((420,476),(401,492,387,502,398,508),(415,517,462,530,458,543),
     (454,559,407,571,383,592),(363,609,420,609,429,631),(429,643,420,656,395,678),
     (314,709),(341,681,388,658,392,640),(399,624,338,624,344,606),
     (353,582,404,568,433,547),(443,539,404,525,386,514),(369,502,396,489,420,476),fill='#CBAB78')
for start,commands in [((414,482),((388,500,376,506,400,517),(493,548,425,556,369,591))),((362,598),((343,629,438,617,403,655),(385,675,350,680,329,704)))]:
    stroke(start,*commands,c='#E7C99A',w=.85)


def tower(x,y,k,mirror=False):
    def q(a,c): return x+a*k,y+c*k
    def shape(coords,f,o=None,w=1): draw_poly([q(*v) for v in coords],f,o,w)
    def seg(coords,c,w=1): line([q(*v) for v in coords],c,w)
    wall, side = ('#D2B288','#8C7162') if not mirror else ('#BA9D7A','#766665')
    shape([(-39,146),(-34,11),(-44,1),(-44,-17),(-34,-23),(-24,-23),(-24,-13),(-11,-13),(-11,-23),(1,-23),(1,-14),(13,-15),(13,-24),(26,-24),(26,-14),(34,-14),(34,-26),(42,-26),(50,-16),(50,4),(42,13),(48,155)],wall,DARK,2.6)
    shape([(27,11),(42,13),(48,155),(29,150)],side)
    seg([(-39,8),(27,11),(41,10)],DARK,1.4)
    seg([(-34,18),(27,21),(41,20)],CREAM,1.4)
    seg([(27,11),(29,150)],DARK,1)
    for j in range(8):
        yy=28+j*15; off=(-8 if j%2 else 0)
        for xx,length in [(-33,14),(-7+off,15),(15,11),(31,12)]: seg([(xx,yy),(xx+length,yy+1)],RUST if j%2 else '#97785F',.55)
    for xx,yy in [(-21,34),(9,44),(-16,74),(12,87)]:
        shape([(xx,yy+18),(xx,yy+4),(xx+4,yy),(xx+8,yy+4),(xx+8,yy+18)],INDIGO)
        seg([(xx-2,yy+18),(xx-2,yy+2),(xx+4,yy-3)],CREAM,.8)
    shape([(-5,148),(-5,122),(7,110),(19,125),(19,152)],INDIGO)
    seg([(-9,146),(-9,120),(7,105),(23,122)],CREAM,1)


tower(155,425,.95)
tower(529,414,.83,True)
for x,y,k in [(155,574,1),(529,566,.9)]:
    stroke((x-48*k,y),(x-15*k,y-5,x+25*k,y+8,x+57*k,y),c='#7A7167',w=1.35)

# Dog on the left and wolf on the right: separate silhouettes, both lift their muzzles.
area((172,623),(158,619,152,610,152,605),(146,618,152,629,163,633),
     (160,641,163,646,173,651),(172,666,163,670,165,677),(172,680,182,675,187,667),
     (194,673,199,674,208,672),(212,671,210,665,203,661),(203,655,211,655,224,651),
     (238,644,244,635,246,627),(247,613,245,596,259,582),(267,587,280,573,279,568),
     (278,560,269,561,263,565),(253,563,246,568,240,571),(230,570,227,575,226,580),
     (227,594,217,608,203,615),(196,619,184,619,172,623),fill='#B45140',edge=CREAM,w=1.6)
stroke((234,579),(240,577,244,578,244,582),(244,588,237,591,233,586),c=RUST,w=2)
stroke((235,608),(241,610,244,612,248,614),c=PAPER,w=1.6)
line([(249,575),(254,572)],CREAM,1.25)
area((552,627),(568,622,578,615,589,615),(607,612,617,618,632,629),
     (614,629,613,637,596,639),(585,641,574,637,563,635),(563,651,564,666,557,679),
     (550,682,544,680,544,676),(546,670,552,663,549,651),(548,646,541,642,532,641),
     (515,643,505,641,495,637),(487,649,484,662,479,677),(476,685,464,686,460,682),
     (459,678,469,672,470,664),(472,651,476,642,475,633),(468,630,464,624,460,617),
     (452,609,449,597,449,590),(443,586,432,582,429,578),(424,571,426,567,434,568),
     (441,571,450,569,455,567),(456,562,455,554,459,553),(467,558,469,562,472,566),
     (477,564,482,561,485,565),(486,573,481,579,482,586),(489,597,496,604,510,610),
     (524,616,542,621,552,627),fill=DARK,edge='#D2B480',w=1.6)
stroke((464,571),(468,569,471,574,470,579),c='#D2B480',w=1.2)
line([(445,574),(449,575)],CREAM,1.2)
for coords in [((467,591),(478,595),(477,601)),((480,602),(488,610),(487,617)),((496,614),(509,621),(507,624)),((543,625),(555,629),(549,633))]: line(coords,'#8D816F',.95)

# Visible gouge cuts catch the lit side of the hills and the animals.
for y in range(519,694,8):
    for x in range(64,657,10):
        px,py=p(x,y)
        c=im.getpixel((px,py))
        if c == (50,67,89) and (x < 344 or x > 490) and rng.random() < .56:
            yy=y+rng.uniform(-1.5,1.5)
            stroke((x,yy),(x+2,yy-1,x+5,yy-4,x+rng.uniform(5,9),yy-3),c='#4C5260',w=.78)
        if c == (180,81,64) and rng.random() < .8:
            line([(x-2,y+2),(x+3,y-2)],'#CB7760',.75)
        if c == (17,36,60) and 465 < x < 570 and 606 < y < 658:
            line([(x-3,y-1),(x+3,y+1)],'#606778',.8)

# Near shore and flowing water, engraved with broken parallel strokes.
area((58,686),(133,679,189,711,236,705),(271,700,305,702,340,715),(400,740,506,680,664,697),(664,873),(58,873),fill=DARK)
for i in range(15):
    y=705+i*9.9
    if i%3!=2:
        stroke((64+i%4*3,y),(119,y-11,151,y+7,206,y+5),(240,y+2,267,y-8,297,y-8),c=['#798077','#A29B7F','#596F73'][i%3],w=1.12 if i%4 else 1.58)
    stroke((425-i%4*5,y+4),(476,y+5,525,y-12,570,y-5),(605,y+3,628,y+6,655,y+1),c=['#596F73','#A29B7F','#798077'][i%3],w=.9 if i%4 else 1.45)
for j in range(50):
    x,y=rng.uniform(60,656),rng.uniform(714,867)
    z=min(658,x+rng.uniform(3,27)); line([(x,y),(z,y-.7)],rng.choice([MID,'#6D7775','#9C927A']),.65)
for i,(cx0,cy0,rx,ry) in enumerate([(363,804,133,28),(361,810,151,37),(363,807,113,20)]):
    d.arc(b((cx0-rx,cy0-ry,cx0+rx,cy0+ry)), 16, 164, fill=['#C0A882','#7D887C','#A48E71'][i], width=round(1.4*S))

# Woodcut crayfish: red shell with scratched paper lines, large claws and fine antennae.
area((342,822),(322,815,325,799,333,789),(321,790,316,785,318,780),
     (304,777,294,772,289,764),(277,762,270,747,273,736),(271,731,268,721,275,717),
     (283,715,288,728,292,733),(294,727,293,713,300,711),(308,713,314,732,308,746),
     (307,756,312,764,327,765),(331,766,332,775,340,775),(345,765,352,759,363,759),
     (375,758,384,765,391,777),(403,774,412,763,416,757),(412,748,415,742,421,735),
     (418,725,420,714,426,717),(433,720,433,730,436,733),(440,727,445,716,450,716),
     (459,722,453,733,448,741),(453,748,447,760,434,766),(427,779,411,790,396,792),
     (400,805,397,815,385,823),(392,827,406,839,403,843),(393,848,382,844,378,839),
     (376,850,369,857,361,853),(353,852,354,843,350,838),(340,845,329,848,324,843),
     (317,835,334,830,342,822),fill=RED,edge='#E2A784',w=1.7)
for pts in [((332,782),(335,751),(315,727)),((342,779),(338,749),(328,724)),((383,784),(394,750),(407,728)),((378,782),(385,750),(390,723))]:
    (x,y),u,v=pts
    stroke((x,y),(u[0],u[1],u[0],u[1],v[0],v[1]),c='#B87D61',w=1.3)
for a in range(4):
    y=794+a*6
    stroke((337+a,y),(352,y+8,373,y+8,391-a,y),c='#F2B08A',w=1.1)
for x in [350,376]: oval((x-2.5,770,x+2.5,775),DARK,CREAM,.65)
for x,y in [(278,738),(300,724),(427,728),(447,724)]:
    stroke((x,y),(x+3,y+7,x+1,y+13,x-2,y+16),c='#F2B08A',w=.9)
for x,y,a in [(326,795,-1),(328,804,-1),(333,812,-1),(401,794,1),(398,803,1),(394,812,1)]:
    line([(x,y),(x+9*a,y+3),(x+13*a,y+10)],'#DF9473',1.3)

# Sparse shore grasses as cut lines in the lower corners.
for x,y,sign in [(75,860,1),(87,864,1),(99,864,1),(126,870,-1),(632,869,-1),(649,864,-1),(620,873,-1)]:
    tip = rng.randint(817,840)
    reach = rng.randint(10,24)*sign
    stroke((x,y),(x+reach*.1,y-15,x+reach*.65,tip+14,x+reach,tip),c='#847F6E',w=1.05)
    line([(x+reach*.48,y-19),(x+reach*.75+9*sign,y-35)],'#9D8A70',.62)
    line([(x+reach*.52,y-25),(x+reach*.38-7*sign,y-38)],'#9D8A70',.62)

# Re-ink the frame and set the letterpress title.
rect((57,84,663,874),None,PAPER,1)
for x,y in [(58,86),(661,86),(58,873),(661,873)]: ray(x,y,6,CREAM)
label(360,914,'月亮',42,INDIGO,anchor='mt',tracking=19)
label(360,974,'THE MOON',17,INDIGO,'georgia.ttf','mt',tracking=4)
for x in (68,651):
    ray(x,948,9,RED)
    end=x+137 if x<360 else x-137
    line([(x+14 if x<360 else x-14,948),(end,948)],INDIGO,.85)
    oval((end-2,946,end+2,950),RED)

# A discrete, reproducible two-tone ink texture on the paper, not a photographic layer.
arr=np.asarray(im.resize((W,H),Image.Resampling.LANCZOS),dtype=np.int16).copy()
noise_rng=np.random.default_rng(18)
noise=noise_rng.normal(0,2.2,(H,W,1))
arr=np.clip(arr+noise,0,255).astype('uint8')
final=Image.fromarray(arr)
final.save(DIR/'v2-c-woodcut.png',optimize=True)
