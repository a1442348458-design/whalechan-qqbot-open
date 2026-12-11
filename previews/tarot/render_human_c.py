"""Original Moon tarot concept: an abyssal mission poster in vector linework."""
from pathlib import Path
import math
import random
from PIL import Image, ImageColor, ImageDraw, ImageFont
import numpy as np

S, W, H = 2, 720, 1040
im = Image.new('RGB',(W*S,H*S),'#111A2C')
d = ImageDraw.Draw(im)
OUT=Path(__file__).resolve().parent
DARK = '#17233C'
INK = '#0B182E'
ICE = '#9CE4DC'
WHITE = '#EEF0D6'
ORANGE = '#F59E66'
FONT = 'C:/Windows/Fonts/'


def pt(x,y): return (round(x*S), round(y*S))
def bb(v): return pt(*v[:2])+pt(*v[2:])
def rect(v,f=None,o=None,w=1): d.rectangle(bb(v),fill=f,outline=o,width=round(w*S))
def oval(v,f=None,o=None,w=1): d.ellipse(bb(v),fill=f,outline=o,width=round(w*S))
def line(points,c,w=1): d.line([pt(*v) for v in points],fill=c,width=round(w*S),joint='curve')
def bez(start,*args):
    out=[start]
    for a in args:
        if len(a)==2:
            out.append(a)
            continue
        xx,yy=out[-1]; x1,y1,x2,y2,x3,y3=a
        for n in range(1,29):
            t=n/28; u=1-t
            out.append((u**3*xx+3*u*u*t*x1+3*u*t*t*x2+t**3*x3,u**3*yy+3*u*u*t*y1+3*u*t*t*y2+t**3*y3))
    return out


def shape(points,fill,edge=None,w=1):
    vertices=[pt(*v) for v in points]
    if not isinstance(fill,tuple):
        d.polygon(vertices,fill=fill)
    else:
        l,r=min(v[0] for v in vertices),max(v[0] for v in vertices)
        t,b=min(v[1] for v in vertices),max(v[1] for v in vertices)
        mask=Image.new('L',(r-l+1,b-t+1))
        ImageDraw.Draw(mask).polygon([(x-l,y-t) for x,y in vertices],fill=255)
        bar=Image.new('RGB',(1,b-t+1))
        a0,a1=map(ImageColor.getrgb,fill)
        bar.putdata([tuple(round(a+(c-a)*i/max(b-t,1)) for a,c in zip(a0,a1)) for i in range(b-t+1)])
        im.paste(bar.resize(mask.size), (l,t), mask)
    if edge: line(points+[points[0]],edge,w)


def curve(a,*segs,c,w=1): line(bez(a,*segs),c,w)
def paint(a,*segs,f,c=INK,w=2): shape(bez(a,*segs),f,c,w)
def txt(x,y,v,size,c,f='msyh.ttc',anchor='lt'):
    d.text(pt(x,y),v,font=ImageFont.truetype(FONT+f,size*S),fill=c,anchor=anchor)
def star(x,y,r,c=WHITE):
    shape([(x,y-r),(x+r*.17,y-r*.17),(x+r*.72,y),(x+r*.17,y+r*.17),(x,y+r),(x-r*.17,y+r*.17),(x-r*.72,y),(x-r*.17,y-r*.17)],c)

# Oversized graphic typography and technical ornament.
rect((21,21,699,1019),'#111A2C','#364B60')
rect((35,116,685,883),None,'#456D7A')
txt(39,39,'WHALECHAN   //   ABYSSAL ARCHIVE',16,ICE,'consola.ttf')
txt(39,70,'大肥鱼 · 深海秘仪',23,WHITE,'msyhbd.ttc')
txt(679,41,'ARC / 018',22,ORANGE,'consolab.ttf','rt')
txt(678,75,'TIDAL ANOMALY',13,ICE,'consola.ttf','rt')
rect((35,105,685,107),ICE)
shape([(36,117),(684,117),(684,882),(36,882)],('#152D50','#10192D'))
for x in range(49,685,21):
    line([(x,119),(x,132 if (x-49)%63==0 else 125)],'#55858D')
for yy in range(155,879,34):
    line([(37,yy),(44,yy)],'#55858D')
    line([(675,yy),(684,yy)],'#55858D')
for yy in range(156,820,21):
    for x in range(52,680,21):
        oval((x,yy,x+.6,yy+.6),'#3E5866')
# Low orange moon: strange sonar rather than borrowed celestial illustration.
for r in [127,145,167]: oval((246-r,317-r,246+r,317+r),None,'#466F82')
moon=Image.new('L',im.size)
ImageDraw.Draw(moon).ellipse(bb((125,196,367,438)),fill=255)
disk=Image.new('RGB',im.size,'#EFA477')
md=ImageDraw.Draw(disk)
rng=random.Random(887)
for y in range(196,439):
    ratio=(y-196)/243
    color=tuple(round(a+(b-a)*ratio) for a,b in zip((255,218,144),(227,112,111)))
    md.line([(0,y*S),(W*S,y*S)],fill=color,width=S)
for y in range(220,439,8): md.line([(0,y*S),(W*S,y*S)],fill='#F6BB8A',width=1)
for _ in range(165):
    x,y=rng.randint(126,365),rng.randint(198,438)
    r=rng.choice([.35,.5,1,1,2]); md.ellipse(bb((x-r,y-r,x+r,y+r)),fill=rng.choice(['#EC9672','#F6BF8C','#DF786F']))
im.paste(disk,(0,0),moon)
oval((125,196,367,438),None,'#F6DB9C',1.8)
line([(203,317),(288,317)],'#FFE1A8',1.2)
line([(246,274),(246,361)],'#FFE1A8',1.2)
oval((238,309,254,325),None,'#FFE1A8',1)
for x,y,r in [(104,211,7),(382,219,9),(409,183,5),(632,239,8),(312,150,5),(79,369,5),(277,460,9)]: star(x,y,r)
curve((66,392),(145,386,175,363,233,370),(292,377,333,391,392,370),c='#C8B694',w=1)
curve((52,403),(135,399,181,381,232,388),(270,395,306,402,341,395),c='#788A8B',w=1)
# Readable data labels are applied after orienting the illustrated window.
# Two lighthouses, a tidal road and two animal witnesses.
paint((37,580),(98,551,122,540,159,548),(198,557,219,533,271,514),(312,511,330,562,377,574),(405,580,480,570,550,534),(684,531),(684,882),(36,882),f=('#274657','#152640'),c='#365D68',w=1)
paint((195,627),(176,611,163,588,191,572),(212,558,225,565,246,550),(262,539,267,524,276,514),(278,532,272,548,248,566),(224,585,196,586,213,602),(234,629,207,643,179,654),(99,708),(37,732),(37,702),(115,667),(195,627),f=('#84A8A5','#397986'),c=None)
for x,y,k in [(99,429,.96),(292,433,.78)]:
    def q(a,b):return (x+a*k,y+b*k)
    shape([q(-19,114),q(-12,24),q(12,24),q(20,114)],('#4B7380','#263F56'),'#112039',2)
    shape([q(-18,24),q(-18,9),q(18,9),q(18,24)],'#182941','#9BCAC9',1)
    shape([q(-22,9),q(0,-5),q(22,9)],'#263D5C','#88B6B4',1)
    line([q(-21,28),q(21,28)],'#99BBB9')
    shape([q(-14,12),q(13,12),q(13,20),q(-14,20)],'#F9CA88')
    line([q(0,12),q(0,20)],DARK)
    line([q(-9,40),q(-13,92)],'#84A9A7')
# Soft outline for the golden dog; pointed ear and long muzzle for the blue wolf.
paint((83,596),(78,593,77,588,79,586),(84,593,89,593,96,590),
      (108,586,112,581,115,574),(113,569,114,566,119,567),
      (124,568,125,573,124,575),(130,573,133,570,136,572),
      (141,575,135,581,129,584),(126,590,124,598,124,608),
      (123,614,121,616,116,615),(113,615,116,610,115,604),(113,600,107,601,103,604),
      (101,613,98,618,94,617),(91,614,94,608,92,602),(87,603,84,601,83,596),f='#D9AF80',c='#15243A',w=1.2)
shape([(301,581),(316,572),(314,582),(304,588),(303,604),(297,604),(296,589),
       (285,590),(283,602),(277,602),(275,587),(267,577),(256,566),(256,561),
       (269,566),(271,556),(276,569),(283,573),(294,577)],'#7799AE','#15243A',1.2)
line([(269,575),(274,579)],'#A8C1C7',.8)
# Specks and reflections in flooded foreground.
for i in range(87):
    x,y=rng.randint(59,655),rng.randint(614,829)
    line([(x,y),(x+rng.randint(2,29),y)],rng.choice(['#356779','#23445A','#537B85','#2F576B']))
# New human WhaleChan: dark blue long hair, white frilled technical headpiece, naval maid suit.
# Tail of the cape sweeps downward behind her silhouette.
paint((533,404),(583,397,626,410,647,462),(674,516,626,537,651,578),(675,614,679,675,630,711),(590,743,546,788,516,840),(482,809,414,832,393,849),(356,800,338,748,356,708),(361,685,344,671,334,682),(336,633,358,612,399,583),(429,557,386,509,425,444),(453,406,491,395,533,404),f=('#244A86','#17294F'),w=3)
paint((543,451),(632,487,606,538,629,587),(664,645,606,671,573,696),(598,657,597,628,574,608),(549,588,574,540,543,516),(516,486,507,458,543,451),f=('#3F9DB7','#243F7A'),c='#365688',w=1.8)
paint((440,470),(428,567,439,605,394,640),(370,664,385,681,399,702),(378,693,367,695,350,701),(338,640,421,614,411,560),(406,522,412,491,440,470),f=('#56ADAF','#263C77'),c='#36648D')
for a,segs in [((612,474),[(647,523,586,549,615,606),(642,652,597,680,577,702)]),((624,603),[(642,643,609,666,594,678)]),((409,547),[(432,598,373,642,369,673)])]:
    curve(a,*segs,c='#64B6C6',w=1.3)
# Tunic and armour silhouette.
paint((467,609),(518,590,577,622,606,667),(638,715,614,751,638,783),(609,809,549,835,497,843),(454,824,403,829,358,788),(369,747,362,704,391,663),(417,633,441,615,467,609),f=('#37547E','#192744'),c='#111C31',w=3.5)
paint((474,656),(492,677,534,680,551,661),(566,685,561,718,557,742),(553,774,570,795,589,807),(568,826,534,837,497,843),(473,832,447,824,422,819),(453,780,454,723,474,656),f=('#EFF0D7','#7DADBA'),c=INK,w=2.7)
paint((487,663),(526,698,550,706,553,719),(532,726,517,726,501,718),(478,735,470,735,454,735),(459,697,472,678,487,663),f=('#236E8C','#233951'),c='#9ECECC',w=2)
line([(501,710),(513,751),(502,763),(484,769),(489,733)],ORANGE,2)
paint((428,651),(408,688,403,719,400,748),(398,769,398,793,390,807),(367,799,355,773,360,749),(357,717,368,679,395,659),(407,648,418,646,428,651),f=('#7599B5','#273959'),c=INK,w=2.5)
for y in [748,756,764]: line([(367,y),(391,y-7)],'#85B0BD',1.4)
# Neck, jawline, profile nose, and ear. She faces the sonar moon.
paint((459,490),(471,450,508,436,550,449),(594,462,599,503,588,539),(585,580,561,597,544,606),(542,623,550,643,564,658),(545,679,506,685,471,660),(480,642,484,623,475,611),(454,613,435,601,432,583),(428,575,425,570,417,566),(410,562,417,552,431,540),(438,524,447,505,459,490),f=('#FFE6C3','#D9989D'),c=INK,w=3)
paint((477,611),(509,609,541,586,560,562),(557,583,549,599,544,606),(542,623,550,643,558,651),(528,661,496,635,477,611),f='#C48696',c=None)
paint((549,548),(562,530,575,542,569,555),(567,567,553,578,547,568),(543,560,545,552,549,548),f=('#F4C5B3','#D68D94'),c='#AA737F',w=1.5)
curve((557,552),(563,549,567,554,558,562),c='#905D74',w=1.5)
# Thick angular fringe and long front lock; individual reflected hair strands.
paint((425,540),(411,511,425,445,474,420),(529,393,589,410,610,453),(640,518,597,554,568,558),(574,538,568,530,553,539),(536,554,523,562,510,561),(525,545,524,533,524,513),(502,537,481,550,455,553),(469,531,470,519,470,508),(454,525,439,534,425,540),f=('#4EADC4','#274E94'),c=INK,w=3)
paint((597,477),(629,496,617,539,601,570),(587,598,601,621,623,635),(592,645,568,619,571,595),(572,569,601,535,597,477),f=('#4CA8BC','#2C5D96'),c=INK,w=2)
for a,segs in [((433,510),[(450,461,481,445,526,435)]),((442,522),[(472,506,499,477,508,462)]),((471,536),[(497,520,517,493,530,469)]),((513,543),[(546,510,544,482,561,465)]),((535,545),[(558,521,561,499,572,488)]),((603,510),[(607,552,574,580,582,602)])]:
    curve(a,*segs,c='#80D1D2',w=1.5)
# Ivory bonnet on top of the hairstyle and ear-piece with whale-tail enamel pin.
paint((427,485),(419,470,425,454,443,448),(437,433,452,419,470,422),(469,400,490,392,508,403),(519,383,544,385,553,400),(573,390,594,403,596,418),(620,418,633,440,615,455),(587,438,551,429,523,432),(483,434,451,460,427,485),f=('#FFF4D8','#92BCCF'),c=INK,w=2.5)
curve((429,480),(474,435,525,414,573,428),(591,432,604,441,615,452),c='#274D73',w=6)
for a,b in [((447,446),(453,451)),((474,423),(485,433)),((509,404),(514,424)),((553,400),(550,421)),((592,418),(582,427))]: line([a,b],'#779FB5',1.5)
oval((554,541,581,568),'#223957','#F0C38B',1.8)
shape([(565,561),(565,554),(560,553),(559,547),(566,550),(568,553),(573,548),(577,548),(576,553),(569,557),(569,561)],ICE)
# Visible eye, brow, nose and mouth: a calm, observing expression.
curve((433,544),(443,537,452,536,464,538),c='#44304A',w=1.8)
paint((436,552),(447,546,454,549,462,552),(454,559,445,561,438,556),(436,552),f='#FFF1DD',c='#17263D',w=1.5)
oval((440,548,450,558),'#32618A')
oval((442,550,448,557),'#152844')
oval((441,549,444,552),WHITE)
curve((435,551),(445,547,453,547,462,552),c='#17263D',w=2.6)
curve((421,564),(424,566,426,565,429,564),c='#735267',w=1)
curve((432,579),(437,578,441,579,445,578),c='#824861',w=1.6)
curve((439,581),(441,582,443,582,445,581),c='#EAB2A8',w=1)
# Apron pin and small reflective suit markers.
for x,y in [(448,685),(442,704),(570,727),(574,747)]: oval((x-3,y-3,x+3,y+3),ORANGE,'#172842',1)
line([(405,783),(411,765),(430,758)],'#84BFBC',1.4)
line([(581,774),(595,791),(612,784)],'#84BFBC',1.4)
curve((447,805),(494,817,528,817,566,806),c='#D9DFCD',w=1.3)
# Crayfish: little coral-orange echo at the prow of the flooded path.
x,y=102,777
for rx,ry in [(30,13),(37,19)]: oval((x-rx,y-ry,x+rx,y+ry),None,'#537C87')
paint((97,782),(88,777,90,768,97,768),(102,760,110,763,114,770),(119,778,107,786,100,788),(97,782),f=ORANGE,c='#152941',w=1.3)
for v in [[(98,769),(92,761),(84,759),(83,750),(89,755),(92,750),(95,759)],[(108,766),(113,757),(123,754),(124,745),(120,750),(116,746),(114,756)],[(94,784),(87,790)],[(108,783),(115,787)],[(101,787),(95,792),(103,793),(108,788)]]: line(v,ORANGE,1.8)
# Turn the scene toward the right, then add the overprinted data labels.
window = bb((36,117,685,846))
im.paste(im.crop(window).transpose(Image.Transpose.FLIP_LEFT_RIGHT), window[:2])
txt(55,163,'DEPTH  018',12,ICE,'consola.ttf')
txt(55,179,'SIGNAL: REFRACTED',10,'#88ACB4','consola.ttf')
# The editorial markers belong to the poster, not to the source image.
rect((48,846,672,872),'#182740','#4D7683')
txt(57,852,'TIDE INDEX ▸     MOON / 18',13,ICE,'consola.ttf')
txt(662,852,'●  ANOMALY',13,ORANGE,'consola.ttf','rt')
txt(43,904,'月亮',55,WHITE,'msyhbd.ttc')
txt(175,922,'THE MOON',34,WHITE,'consolab.ttf')
txt(680,919,'XVIII',23,ORANGE,'consolab.ttf','rt')
line([(43,969),(677,969)],'#527583')
txt(43,985,'FREE CONCEPT  /  BATHYAL SIGNAL',14,ICE,'consola.ttf')
txt(677,983,'深海信号',15,ICE,'msyh.ttc','rt')
base = np.asarray(im.resize((W,H),Image.Resampling.LANCZOS),dtype=np.int16).copy()
# A restrained monochrome grain softens the vector fills like a printed field manual.
area = base[117:883,36:685]
grain = np.random.default_rng(18).integers(-3,4,area.shape[:2],dtype=np.int16)
area[:] = np.clip(area+grain[...,None],0,255)
Image.fromarray(base.astype('uint8')).save(OUT/'human-c-abyss.png',optimize=True)
