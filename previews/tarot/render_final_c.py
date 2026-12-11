"""Independent Moon concept: abstract refracted-light photograph, rendered without reference assets."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import numpy as np

W, H = 720, 1040
root = Path(__file__).resolve().parent
Y, X = np.mgrid[:H, :W].astype(np.float32)
x, y = (X-360)/720, (Y-448)/720
rng = np.random.default_rng(18)


def g(z, s): return np.exp(-.5*(z/s)**2)
def rgb(value): return np.array(value, dtype=np.float32)
def ss(z):
    z = np.clip(z, 0, 1)
    return z*z*(3-2*z)


def add(dst, mask, color, strength=1):
    dst += mask[..., None] * rgb(color) * strength


# Optical image: a red light source below water rather than a moon drawn in the sky.
field = np.broadcast_to(rgb((8, 9, 15)), (H, W, 3)).copy()
back = g(x+.05,.44)*g(y+.11,.40)
add(field, back,(42, 11, 25))
add(field, g(x-.12,.71)*g(y-.3,.43),(12, 22, 31),.72)
add(field, g(x+.24,.22)*g(y+.42,.31),(20, 13, 15),.65)
# Spatial turbulence displaces the refractive boundary; no photographic input.
wave_length = 24*y + 6*x + 4*np.sin(7*x+.9) + 1.8*np.cos(11*x-8*y)
warp = .034*np.sin(wave_length) + .016*np.cos(54*y + 10*np.sin(6*x-1.9*y))
warp += .009*np.sin(86*y + 12*x + .4*np.sin(19*x))
xx = (x + warp -.038*np.sin(3*y))/.91
ww = y + .018*np.sin(21*x + y*12) + .021*np.sin(10*x+3*y)
rad = np.sqrt((xx+.012)**2 + ((ww+.028)*1.21)**2)
edge = .332 + .019*np.sin(19*y+4*x) + .009*np.sin(56*y-8*x)
sdf = rad-edge
edge_band = g(sdf, .007)
inner = ss(1 - (sdf+.007)/.018)
slit = np.sin(59*y + 8*np.sin(x*7.4) + 1.35*np.sin(25*y-9*x))
screen = .31 + .69*ss((slit + .42) /1.39)
speckle = .74 + .26*np.sin(14*x - 44*y + 3.2*np.sin(4*x+19*y))**2
illum = .63 + .37*np.sin(4.3*x - 3.1*y + 1.4)
add(field, inner*screen*speckle*illum,(174,34,34),.91)
add(field, edge_band*screen,(255,135,86),.66)
add(field, g(sdf+.011, .023)*screen,(123,46,43),.47)
add(field, g(sdf-.012,.036),(96,34,34),.32)
add(field, g(sdf,.076)*(1-inner*.27),(67,18,27),.36)
# Inner patch of obscured light and pearlescent fragments extending from the ring.
inner_void = 1 - .83*g(x+.079,.143)*g(y+.061,.133)
field *= (.62 + .38*inner_void[..., None])
for cy,cx,length,thick,tilt,strength in [
    (-.46,-.20,.34,.004,-.07,.6),(-.36,.15,.27,.003,.10,.47),(-.30,-.10,.48,.003,.02,.43),
    (-.23,-.06,.38,.004,-.05,.66),(-.13,.12,.33,.006,-.06,.53),(-.035,-.10,.47,.008,.035,.75),
    (.051,.09,.48,.003,-.055,.80),(.125,-.20,.39,.004,.06,.42),(.19,-.12,.33,.005,-.005,.50),
    (.29,.11,.49,.004,.05,.68),(.355,.13,.36,.003,-.07,.53),(.397,-.005,.38,.004,-.02,.66),
    (.488,.17,.29,.003,-.07,.47),(.585,-.09,.41,.002,.03,.41)
]:
    yr = y-cy-tilt*x-.025*np.sin(8*x+cy*7)-.008*np.sin(22*x+cy*8)
    m = np.maximum(0,((np.sin(27*x + 6*np.sin(11*x+cy*6))+.11)/1.1))**.9
    streak = g(yr, thick)*g(x-cx,length)*m
    tint = (218,106,78) if cy < .255 else (126,124,146)
    add(field,streak,tint,strength)
    add(field,g(yr,thick*4.5)*g(x-cx,length)*m,tint,strength*.15)
# Small chromatic separation reinforces the feeling of an unfixed optical image.
field[...,0]=.87*field[...,0]+.13*np.roll(field[...,0],3,axis=1)
field[...,2]=.89*field[...,2]+.11*np.roll(field[...,2],-6,axis=1)
vol = ss((Y-790)/249)
field *= (1-.38*vol)[...,None]
field += rng.normal(0, 1.75, (H, W, 1))
im = Image.fromarray(np.clip(field,0,255).astype('uint8')).convert('RGBA')

# Dust and a few tiny lens ghosts, then field notes with no tarot frame.
layer = Image.new('RGBA',(W,H))
fx = ImageDraw.Draw(layer)
for i in range(205):
    px,py=int(rng.integers(0,W)),int(rng.integers(116,916))
    r=float(rng.choice([.35,.55,.7,1.1,1.6]))
    fx.ellipse((px-r,py-r,px+r,py+r),fill=(222,184,177,int(rng.integers(12,67))))
im=Image.alpha_composite(im,layer).convert('RGB')
d=ImageDraw.Draw(im)
WHITE='#F0DEC9'; MUTED='#C3AC9C'; HOT='#F29E80'


def txt(x,y,s,size,c=WHITE,f='msyh.ttc',anchor='lt'):
    d.text((x,y),s,fill=c,font=ImageFont.truetype('C:/Windows/Fonts/'+f,size),anchor=anchor)


txt(39,41,'ARCANA  /  018',14,HOT,'consolab.ttf')
txt(681,41,'OPTICAL STUDY',14,MUTED,'consola.ttf','rt')
d.line((39,67,681,67),fill='#625050')
for px in [117,239,360,481,603]: d.line((px,67,px,72),fill='#A0897D')
for px in [39,681]: d.line((px,612,px,647),fill='#5C4F55')
d.line((39,629,54,629),fill='#795E60'); d.line((666,629,681,629),fill='#795E60')
txt(38,880,'月亮',82,WHITE,'msyhbd.ttc')
txt(676,902,'THE MOON',28,WHITE,'georgia.ttf','rt')
txt(677,941,'REFRACTION  /  XVIII',13,HOT,'consola.ttf','rt')
d.line((39,983,681,983),fill='#625050')
txt(39,998,'失焦影像',13,MUTED)
txt(680,998,'A LIGHT YOU CAN’T FIX IN PLACE',13,MUTED,'consola.ttf','rt')
im.save(root/'final-c-refraction.png',optimize=True)
