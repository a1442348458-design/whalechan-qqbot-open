from PIL import Image, ImageDraw, ImageFont
import math, random, re, zipfile
from pathlib import Path

OUT=Path(__file__).resolve().parent
F=Path('C:/Windows/Fonts')
S=3
W,H=360,590

def font(name,size): return ImageFont.truetype(str(F/name),round(size))
def star(x,y,r,n=8,q=.28,a=-math.pi/2):
    return [(x+math.cos(a+i*math.pi/n)*r*(q if i%2 else 1),y+math.sin(a+i*math.pi/n)*r*(q if i%2 else 1)) for i in range(n*2)]
class Card:
    def __init__(self,bg):
        self.im=Image.new('RGB',(W*S,H*S),bg); self.d=ImageDraw.Draw(self.im)
    def xy(self,pts): return [tuple(round(v*S) for v in p) for p in pts]
    def poly(self,pts,c): self.d.polygon(self.xy(pts),fill=c)
    def line(self,pts,c,w=1): self.d.line(self.xy(pts),fill=c,width=max(1,round(w*S)),joint='curve')
    def box(self,x,y,X,Y,c=None,o=None,w=1,r=0):
        b=tuple(round(v*S) for v in (x,y,X,Y));
        if r: self.d.rounded_rectangle(b,round(r*S),fill=c,outline=o,width=max(1,round(w*S)))
        else: self.d.rectangle(b,fill=c,outline=o,width=max(1,round(w*S)))
    def el(self,x,y,rx,ry,c=None,o=None,w=1):
        self.d.ellipse(tuple(round(v*S) for v in (x-rx,y-ry,x+rx,y+ry)),fill=c,outline=o,width=max(1,round(w*S)))
    def path(self,s,c=None,o=None,w=1):
        a=iter(re.findall(r'[MLCZ]|-?\d+(?:\.\d+)?',s)); pts=[]; parts=[]
        for k in a:
            if k=='M':
                if pts: parts.append(pts)
                pts=[(float(next(a)),float(next(a)))]
            elif k=='L': pts.append((float(next(a)),float(next(a))))
            elif k=='C':
                p=pts[-1]; q,r,u=[(float(next(a)),float(next(a))) for _ in range(3)]
                steps=max(8,math.ceil((math.dist(p,q)+math.dist(q,r)+math.dist(r,u))/3))
                for i in range(1,steps+1):
                    t=i/steps; b=1-t
                    pts.append(tuple(b**3*p[j]+3*b*b*t*q[j]+3*b*t*t*r[j]+t**3*u[j] for j in (0,1)))
            else: pts.append(pts[0])
        if pts: parts.append(pts)
        for pts in parts:
            if c: self.poly(pts,c)
            if o: self.line(pts,o,w)
    def text(self,x,y,text,size,c,f='georgia.ttf',track=0,anchor='mm'):
        ff=font(f,size*S); d=self.d
        if not track: d.text((x*S,y*S),text,fill=c,font=ff,anchor=anchor); return
        ww=sum(ff.getlength(t) for t in text)+(len(text)-1)*track*S
        xx=x*S-ww/2 if anchor=='mm' else x*S
        for t in text:
            d.text((round(xx),y*S),t,fill=c,font=ff,anchor='lm'); xx+=ff.getlength(t)+track*S

def art_nouveau():
    c=Card('#eadbbc'); ink='#373a33'; gold='#ac8145'; soft='#dec38b'; light='#f4e5c0'; deep='#233e3c'; teal='#35625a'
    c.box(10,10,350,580,None,ink,1.5,12); c.box(16,16,344,574,None,gold,.7,9)
    arch='M 36 505 L 36 208 C 36 114 96 65 180 65 C 264 65 324 114 324 208 L 324 505 Z'
    c.path(arch,deep,gold,2)
    c.path('M 46 483 L 46 209 C 46 123 104 75 180 75 C 256 75 314 123 314 209 L 314 483',None,'#b69555',.7)
    for side in (0,1):
        def X(x): return 360-x if side else x
        c.path(f'M {X(28)} 526 C {X(6)} 427 {X(26)} 350 {X(25)} 283 C {X(24)} 204 {X(7)} 163 {X(44)} 102 C {X(64)} 68 {X(108)} 56 {X(142)} 49',None,gold,1.3)
        for y,p in [(479,1),(413,-1),(353,1),(302,-1),(253,1),(208,-1),(153,1)]:
            c.path(f'M {X(24)} {y} C {X(24+p*19)} {y-17} {X(22+p*8)} {y-27} {X(23+p*2)} {y-29} C {X(18+p*5)} {y-19} {X(16-p*6)} {y-11} {X(24)} {y} Z',soft,gold,.6)
    c.el(180,44,27,18,light,gold,1); c.text(180,44,'XVII',13,ink,track=1.7)
    for r in (43,53,61): c.el(180,155,r,r,None,'#8e8256',.65)
    c.poly(star(180,155,43,8,.26),soft); c.poly(star(180,155,32,4,.34),light); c.el(180,155,5,5,deep)
    for x,y,r in [(89,165,7),(119,115,5),(264,154,7),(239,112,5),(73,219,9),(286,217,9),(254,198,5),(105,202,5)]: c.poly(star(x,y,r,4,.25),soft)
    c.path('M 37 387 C 88 358 113 374 149 393 C 199 418 250 374 323 364 L 323 505 L 37 505 Z',teal)
    for i in range(13):
        y=404+i*7; x=45+(i*41)%100; X=312-(i*23)%70
        c.path(f'M {x} {y} C {x+48} {y-10} {X-86} {y+9} {X} {y-5}',None,'#7e947a' if i%3 else '#c2b481',.75)
    c.path('M 128 270 C 112 251 128 219 153 222 C 182 221 189 248 207 251 C 222 254 237 247 251 240 C 238 268 213 280 189 269 C 167 260 159 253 147 275 Z','#9e633e',ink,1.4)
    for y in (244,251,258): c.path(f'M 132 {y} C 155 {y-30} 173 {y+3} 198 {y+6} C 213 {y+14} 229 {y+4} 241 {y+1}',None,soft,.65)
    c.path('M 147 235 C 157 236 164 243 165 250 L 171 254 L 164 257 C 163 263 159 266 154 266 L 151 280 L 136 272 L 141 258 C 134 254 137 242 147 235 Z','#eac59a',ink,1.1)
    c.path('M 154 250 L 160 249 M 158 259 L 163 259',None,ink,.8)
    c.path('M 136 268 C 154 269 167 285 173 306 C 183 332 209 334 236 321 C 255 312 272 326 275 348 C 279 376 263 390 287 409 C 268 438 227 449 191 428 C 168 414 161 395 135 390 C 112 385 102 376 108 352 C 114 327 121 318 117 302 C 115 286 123 275 136 268 Z','#75988a',ink,1.8)
    for p in ['M 130 279 C 124 321 151 342 184 349 C 213 355 250 332 256 352 C 259 374 247 392 272 414','M 126 305 C 127 349 161 360 194 365 C 222 369 252 348 250 370 C 246 393 251 411 259 423','M 121 335 C 126 366 165 369 188 388 C 206 403 219 427 247 431','M 115 353 C 115 376 144 373 167 394 C 190 415 197 427 219 431','M 146 280 C 151 313 157 334 187 341 C 208 347 227 326 243 333']:
        c.path(p,None,light,1.1)
    c.path('M 133 279 C 121 278 115 287 111 302 L 100 328 L 76 348 L 84 356 L 115 337 L 130 310 C 138 300 144 288 133 279 Z','#eac59a',ink,1.3)
    c.path('M 155 281 C 160 292 173 302 184 299 L 227 282 L 237 289 C 219 302 191 316 179 316 C 161 313 149 303 143 292 Z','#eac59a',ink,1.3)
    for p in ['M 54 339 C 66 329 81 331 92 345 C 99 355 88 368 76 369 L 62 363 L 50 365 L 45 355 L 57 351 Z','M 219 272 C 225 261 245 259 255 270 L 257 279 L 270 286 L 266 295 L 253 291 C 241 301 226 296 221 286 Z']:
        c.path(p,soft,ink,1.4)
    c.path('M 52 350 C 35 382 80 386 67 411 M 49 356 C 40 381 78 392 62 416 M 266 291 C 294 316 288 339 302 367 M 269 291 C 295 306 298 342 307 362',None,light,1.3)
    for x,y in [(65,416),(300,367)]: c.el(x,y,17,4,None,soft,.8); c.el(x,y,26,7,None,soft,.55)
    c.box(27,492,333,558,light,gold,1.25,16); c.box(33,498,327,552,None,gold,.65,11)
    c.poly(star(55,526,9,4,.28),gold); c.poly(star(305,526,9,4,.28),gold)
    c.text(180,520,'THE STAR',26,ink,'georgia.ttf',2.8); c.text(180,542,'星 星',10,ink,'msyh.ttc')
    return c

def cyber():
    c=Card('#0c1327'); cyan='#79f5ec'; mag='#fa76bd'; lav='#b7bded'; grid='#273754'; violet='#6a619c'; dark='#121c38'
    for y in range(54,490,6): c.line([(25,y),(335,y)],'#111b31',.55)
    for x in range(35,333,19): c.line([(x,83),(x,374)],'#202c47',.55)
    for y in range(89,375,19): c.line([(32,y),(328,y)],'#202c47',.55)
    border=[(14,54),(54,14),(318,14),(346,42),(346,550),(320,576),(40,576),(14,550),(14,54)]
    c.line(border,violet,1); c.line([(14,116),(14,54),(54,14),(126,14)],cyan,2); c.line([(346,490),(346,550),(320,576),(253,576)],mag,2)
    c.text(42,42,'ARCANA // 17',12,cyan,'consolab.ttf',anchor='lm'); c.text(321,42,'XVII',13,mag,'consolab.ttf',anchor='rm')
    c.line([(25,63),(336,63)],grid,1)
    rng=random.Random(27)
    for i in range(44):
        x,y=rng.randrange(43,318),rng.randrange(87,378)
        c.el(x,y,rng.choice([.5,.8,1.35]),.75,rng.choice([cyan,mag,violet,grid]))
    for r in (32,49,65):
        c.el(180,151,r,r,None,grid,1)
        for a in (15,105,195,285):
            rad=math.radians(a); x,y=180+r*math.cos(rad),151+r*math.sin(rad); c.el(x,y,1.7,1.7,mag if r==49 else cyan)
    c.line([(104,151),(256,151)],violet,.8); c.line([(180,76),(180,227)],violet,.8)
    c.poly(star(180,151,33,4,.26,-math.pi/4),mag); c.poly(star(180,151,52,4,.20),mag); c.poly(star(180,151,45,4,.22),cyan); c.poly(star(180,151,27,4,.30),'#e0fffa')
    for x,y in [(80,126),(274,119),(280,179),(86,205)]: c.poly(star(x,y,7,4,.22),lav)
    c.box(25,384,335,482,'#121e39'); c.line([(25,384),(335,384)],violet,.8)
    for x in range(-54,432,26):
        xx=180+(x-180)*.51; x2=max(25,min(335,x)); y2=482 if x2==x else 384+98*(x2-xx)/(x-xx if x!=xx else 1)
        if y2>384: c.line([(xx,384),(x2,y2)],grid,.75)
    for y in (397,411,429,452,482): c.line([(25,y),(335,y)],grid,.8)
    # Angular water bearer, built like a chrome machine.
    c.poly([(144,216),(170,204),(192,218),(194,242),(180,257),(160,253),(142,239)],violet)
    c.poly([(149,220),(171,209),(185,220),(186,240),(178,250),(160,246),(149,235)],'#8e9dd5')
    c.poly([(159,222),(184,220),(186,230),(178,235),(160,230)],dark); c.line([(163,226),(181,225)],cyan,1.5)
    c.poly([(161,249),(180,252),(189,265),(176,278),(156,268)],lav)
    c.poly([(140,261),(165,256),(190,271),(202,307),(197,328),(175,344),(146,336),(127,313)],'#4f5890')
    c.poly([(145,265),(162,261),(179,272),(184,299),(168,313),(139,298)],'#9ba8d9')
    c.poly([(174,312),(201,308),(212,332),(254,328),(269,343),(267,365),(230,382),(257,398),(249,415),(207,402),(187,377),(192,357),(176,353),(155,371),(130,372),(116,355),(144,328)],'#676da8')
    c.poly([(201,340),(250,334),(260,345),(249,354),(212,358),(199,380),(190,375)],lav)
    c.poly([(144,330),(172,345),(152,361),(127,365),(122,356)],'#9d9fd0')
    c.line([(134,308),(147,324),(173,337),(198,321)],cyan,1.6); c.line([(218,384),(244,399),(244,407)],mag,1.6)
    c.line([(141,276),(111,306),(80,326)],violet,17); c.line([(141,273),(110,300),(80,322)],lav,8)
    c.line([(184,278),(217,293),(257,263)],violet,17); c.line([(187,274),(215,287),(256,258)],lav,8)
    for x,y in [(113,301),(216,288),(141,275),(188,275),(198,353),(257,347)]:
        c.el(x,y,6,6,dark,cyan,1); c.el(x,y,2,2,mag)
    for p in [[(59,313),(89,319),(83,350),(57,358),(43,345)],[(252,243),(280,241),(294,264),(283,278),(256,270)]]:
        c.poly(p,dark); c.line(p+[p[0]],mag,2)
    c.line([(48,345),(75,350),(86,321)],cyan,1); c.line([(260,245),(272,263),(290,264)],cyan,1)
    for x,y,X,Y in [(51,354,86,434),(292,270,299,419)]:
        c.line([(x,y),(x-9,y+23),(X-15,Y-17),(X,Y)],'#325370',8); c.line([(x,y),(x-9,y+23),(X-15,Y-17),(X,Y)],cyan,1.6)
        c.line([(x+5,y+2),(x-3,y+20),(X-10,Y-19),(X+5,Y)],mag,1)
        c.el(X,Y,27,6,None,cyan,1); c.el(X,Y,38,10,None,violet,.8)
    c.line([(25,500),(335,500)],grid,1); c.text(180,526,'THE STAR',35,'#def8ff','bahnschrift.ttf',4.5)
    c.text(41,551,'星 星',12,cyan,'msyh.ttc',anchor='lm'); c.text(319,550,'SIGNAL / HOPE',9,lav,'consola.ttf',anchor='rm')
    return c

def woodcut():
    paper='#e3d4ae'; ink='#292b26'; red='#9c4438'; fade='#8e8064'; c=Card(paper)
    c.box(12,12,348,578,None,ink,1.4); c.box(17,17,343,573,None,ink,.6)
    c.text(180,37,'XVII',16,red,'timesbd.ttf',2.3)
    c.box(29,54,331,486,ink)
    c.box(33,58,327,482,None,paper,.8)
    rng=random.Random(120)
    for i in range(2230):
        x,y=rng.uniform(35,324),rng.uniform(60,481); c.line([(x,y),(x+rng.uniform(.2,2.9),y-rng.uniform(0,.9))],rng.choice(['#383930','#494538','#575044']),rng.uniform(.2,.55))
    for r in (49,59,68):
        c.el(180,153,r,r,None,fade,.8)
        for j in range(44):
            a=j*math.tau/44+r*.018; R=r+rng.uniform(2,6)
            c.line([(180+(r+1)*math.cos(a),153+(r+1)*math.sin(a)),(180+R*math.cos(a),153+R*math.sin(a))],paper,.55)
    c.poly(star(180,153,47,8,.25),paper); c.poly(star(180,153,29,4,.24),red); c.el(180,153,6,6,paper)
    for (x,y,r) in [(77,109,9),(268,103,8),(293,147,9),(77,176,12),(113,211,6),(250,207,8),(287,220,6)]:
        c.poly(star(x,y,r,4,.20),paper)
    c.path('M 34 337 L 68 303 L 83 308 L 103 282 L 125 312 L 154 300 L 186 339 L 220 308 L 240 310 L 267 274 L 293 308 L 327 331 L 327 482 L 34 482 Z',paper)
    c.path('M 34 337 L 68 303 L 62 323 L 80 320 L 103 282 L 106 304 L 125 312 L 154 300 L 149 318 L 180 339 M 215 315 L 240 310 L 267 274 L 262 305 L 275 297 L 293 308 L 327 331',None,ink,1.4)
    for i in range(21):
        y=342+i*6; x=36+(i*53)%135; X=324-(i*21)%70
        c.path(f'M {x} {y} C {x+53} {y-12} {X-69} {y+13} {X} {y-3}',None,ink,1 if i%3 else 1.5)
    for i in range(125):
        x,y=rng.uniform(36,320),rng.uniform(351,477); c.line([(x,y),(x+rng.uniform(1,4),y-.8)],fade,.45)
    c.path('M 134 274 C 127 257 132 232 152 223 C 167 217 184 226 193 243 L 178 254 L 173 276 L 183 297 C 188 319 197 325 217 317 C 244 305 268 327 264 355 C 260 383 269 399 282 408 C 265 436 218 433 197 416 C 175 399 169 382 139 382 C 115 382 103 365 112 343 C 120 325 122 292 134 274 Z',ink,paper,1.4)
    c.path('M 168 234 C 177 234 182 241 182 248 L 189 254 L 181 257 L 178 267 L 168 269 L 163 278 L 153 268 C 157 262 157 249 168 234 Z',paper,ink,1.2)
    c.path('M 168 247 L 178 245 M 172 251 L 179 250 M 173 260 L 179 260',None,ink,.9)
    for j in range(8):
        c.path(f'M {140+j*3} {268-j*4} C {128+j*3} {240-j*2} {148+j*3} {226-j*.2} {159+j*3} {227+j}',None,paper,.65)
    for i in range(10):
        c.path(f'M {134+i*3} {283+i*2} C {109+i*7} {365-i*3} {133+i*8} {351+i*2} {171+i*7} {381-i*4} C {192+i*6} {410-i*4} {208+i*6} {426-i*3} {241+i*3} {422-i*2}',None,paper,.75)
    for p in ['M 147 277 C 130 277 114 305 108 317 L 78 335 L 82 345 L 119 331 L 150 295 Z','M 165 279 C 157 282 159 294 170 301 L 198 311 L 238 285 L 231 277 L 195 296 Z']:
        c.path(p,paper,ink,1.4)
    c.path('M 137 288 L 113 323 L 83 338 M 170 291 L 196 305 L 232 282',None,fade,1.05)
    for p in ['M 51 330 C 60 320 78 320 87 333 C 85 346 76 352 65 352 L 61 359 L 51 357 L 52 350 C 46 343 45 337 51 330 Z','M 225 275 C 228 259 245 254 259 265 L 264 275 L 273 279 L 269 288 L 260 284 C 252 296 228 294 225 275 Z']:
        c.path(p,red,ink,1.5)
    for i in range(6):
        c.path(f'M {52+i*4} 333 L {49+i*5} 344 M {229+i*4} 274 L {234+i*4} 286',None,paper,.68)
    for i in range(4):
        c.path(f'M {52+i*2} 357 C {32+i*2} 383 {77+i*2} 392 {55+i*3} 425 M {271+i*2} 286 C {293+i*2} 317 {271+i*2} 329 {301+i*3} 376',None,red,.85)
    c.el(65,426,25,6,None,red,.9); c.el(302,377,18,5,None,red,.9)
    c.text(180,521,'THE STAR',35,ink,'timesbd.ttf',2.5)
    c.line([(53,548),(130,548)],red,.8); c.line([(230,548),(307,548)],red,.8)
    c.text(180,548,'星 星',12,red,'msyh.ttc')
    for x in (41,319): c.poly(star(x,548,6,4,.25),red)
    return c

def collage():
    lilac='#e8dff5'; plum='#513c68'; iris='#8b79b3'; peach='#f9ba9b'; sun='#ffe0a0'; pink='#d78aa4'; blue='#777db2'; pal='#fff1de'; base='#f8eee6'
    c=Card(base)
    c.box(12,12,348,578,None,'#af9fba',1,18)
    c.box(25,25,335,495,lilac,None,r=110)
    c.box(25,149,335,492,lilac)
    c.path('M 25 490 L 25 294 C 63 291 91 318 119 319 C 163 318 186 276 241 277 C 280 278 295 300 335 291 L 335 490 Z','#c1b2dd')
    c.path('M 25 490 L 25 365 C 86 337 108 374 159 370 C 227 357 252 308 335 330 L 335 490 Z',blue)
    c.path('M 25 490 L 25 432 C 83 447 111 407 164 413 C 209 419 248 383 335 406 L 335 490 Z',iris)
    c.path('M 25 490 L 25 462 C 80 459 109 476 169 458 C 227 442 269 452 335 438 L 335 490 Z','#a898cc')
    c.el(180,155,65,65,'#f1e6f3'); c.el(180,155,63,63,None,'#b5a1c9',.65)
    c.poly([(x+4,y+5) for x,y in star(181,155,53,8,.32)],'#d7b9cc')
    c.poly(star(181,155,53,8,.32),sun); c.poly(star(181,155,35,4,.46),'#fff1c3')
    for x,y,r,col in [(82,165,14,pink),(112,108,8,iris),(246,103,12,peach),(284,154,17,iris),(260,213,9,sun),(99,220,10,pal)]:
        c.poly(star(x,y,r,4,.22),col); c.el(x+12,y+10,1.35,1.35,plum)
    c.el(180,61,23,17,base); c.text(180,61,'XVII',13,plum,'georgiai.ttf',1)
    c.path('M 141 266 C 124 245 133 226 153 221 C 172 217 183 226 189 243 C 202 265 221 259 233 247 C 228 271 203 278 184 265 C 167 256 162 268 153 275 Z',plum)
    c.path('M 154 236 C 164 230 173 235 177 245 L 185 251 L 178 253 C 177 260 172 264 165 264 L 165 279 L 148 270 L 151 255 C 145 248 147 241 154 236 Z',peach)
    c.path('M 169 248 C 171 246 173 247 174 248 M 174 256 L 178 255',None,plum,.95)
    c.path('M 148 269 C 171 268 177 284 187 299 C 199 320 227 298 250 316 C 269 331 274 365 295 377 C 269 400 235 402 210 386 C 172 366 148 398 116 371 C 93 353 123 335 122 307 C 121 291 130 277 148 269 Z',pink)
    c.path('M 133 286 C 150 277 146 312 160 328 C 181 352 216 318 244 333 C 263 344 267 371 285 382 C 243 406 221 365 190 370 C 164 375 151 390 119 369 C 102 356 123 335 128 318 Z','#e8a3b5')
    c.path('M 137 296 C 142 322 139 346 162 350 C 187 355 217 333 239 349 C 251 356 253 376 264 388',None,pal,1.3)
    c.path('M 137 278 C 122 282 121 299 110 318 L 77 333 L 84 344 C 101 339 120 334 130 324 L 151 293 Z',peach)
    c.path('M 164 281 C 160 296 181 309 197 312 C 210 310 233 295 246 282 L 240 274 C 230 279 207 293 195 295 L 176 279 Z',peach)
    c.path('M 53 321 C 64 315 83 320 87 333 C 90 344 76 353 64 351 L 54 360 L 47 352 L 51 344 C 45 337 47 327 53 321 Z',plum)
    c.path('M 53 329 C 63 326 74 330 79 339 M 50 335 C 61 333 69 336 76 345',None,pink,1.3)
    c.path('M 231 267 C 235 255 249 249 259 258 L 268 268 L 279 270 L 279 280 L 269 282 C 262 291 248 293 239 286 Z',plum)
    c.path('M 240 266 C 245 263 254 266 262 279 M 237 272 C 245 270 254 275 258 282',None,pink,1.3)
    c.path('M 48 355 C 33 382 74 387 67 419 C 86 407 72 392 63 381 C 53 370 55 365 56 357 Z',pal)
    c.path('M 277 273 C 308 288 287 324 306 350 C 280 335 299 301 275 282 Z',pal)
    for x,y,r in [(68,421,23),(303,351,16)]:
        c.el(x,y,r,4,None,pal,1.1); c.el(x,y,r+10,7,None,pal,.7)
    for x,y,rx in [(115,438,31),(214,441,35),(268,419,25),(109,469,18),(288,463,22),(47,449,8)]:
        c.path(f'M {x-rx} {y} C {x-rx//2} {y-4} {x+rx//2} {y+3} {x+rx} {y-2}',None,'#e6d8eb',.9)
    c.text(180,524,'The Star',34,plum,'georgiai.ttf'); c.text(180,553,'星 星',11,plum,'msyh.ttc')
    for x in (77,283): c.poly(star(x,527,6,4,.22),pink)
    return c

def texture(card,seed,strength):
    rng=random.Random(seed); im=card.im
    noise=Image.effect_noise(im.size,strength).convert('L').point(lambda i: max(0,min(255,128+(i-128)*2)))
    shade=Image.merge('RGB',(noise,noise,noise))
    return Image.blend(im,shade,.065 if seed!=3 else .085)

names=['01-art-nouveau','02-neon-cyber','03-woodcut','04-pastel-collage']
cards=[texture(fn(),i,strength) for i,fn,strength in zip(range(1,5),[art_nouveau,cyber,woodcut,collage],[19,13,26,22])]
for name,im in zip(names,cards): im.save(OUT/(name+'.png'),dpi=(300,300),optimize=True)

PW,PH=1640,1010
p=Image.new('RGB',(PW,PH),'#f0ede7'); d=ImageDraw.Draw(p)
def txt(x,y,t,s,c='#252828',f='msyh.ttc',anchor='lm'): d.text((x,y),t,fill=c,font=font(f,s),anchor=anchor)
d.line((65,45,1575,45),fill='#9c978e',width=1)
txt(65,70,'A R C A N A   /   S T U D I E S',16,'#635e58','consola.ttf'); txt(1575,70,'MAJOR ARCANA     /     XVII',16,'#635e58','consola.ttf','rm')
txt(64,130,'星星 · 四款塔罗牌设计',50,'#232827','msyhbd.ttc'); txt(1575,139,'THE STAR  /  FOUR INTERPRETATIONS',17,'#635e58','consola.ttf','rm')
labels=[('新艺术','ART NOUVEAU','古金藤蔓 · 墨绿水面'),('霓虹赛博','NEON CYBER','发光电路 · 仿生倒水者'),('复古木刻','VINTAGE WOODCUT','刀刻排线 · 朱红陶壶'),('柔彩剪纸','PASTEL PAPER COLLAGE','叠纸轮廓 · 蜜桃与淡紫')]
for i,(im,(title,en,desc)) in enumerate(zip(cards,labels)):
    x=65+384*i; y=194; ww=358; hh=587
    d.rectangle((x+5,y+7,x+ww+5,y+hh+7),fill='#d6d0c7')
    p.paste(im.resize((ww,hh),Image.Resampling.LANCZOS),(x,y))
    txt(x,828,title,29,'#262a29','msyhbd.ttc'); txt(x+ww-1,830,f'0{i+1}',18,'#68635c','consola.ttf','rm')
    txt(x,870,en,16,'#514b47','consola.ttf'); txt(x,906,desc,18,'#514b47')
    d.line((x,941,x+ww,941),fill='#a6a095',width=1)
txt(65,968,'同一卡面主题：八芒星、双壶与流水。',16,'#5e5952'); txt(1575,968,'CARD FACE STUDIES   /   01–04',14,'#5e5952','consola.ttf','rm')
p.save(OUT/'the-star-preview.png',optimize=True)
with zipfile.ZipFile(OUT/'the-star-cards.zip','w',zipfile.ZIP_STORED) as z:
    for name in names: z.write(OUT/(name+'.png'),name+'.png')
