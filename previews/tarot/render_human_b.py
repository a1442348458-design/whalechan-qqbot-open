"""Original WhaleChan 'The Moon' storybook illustration. Pillow only; no art inputs."""
from pathlib import Path
from random import Random
from math import sin, cos, pi, hypot
from PIL import Image, ImageDraw, ImageFont, ImageColor

W,H,S=720,1040,3
R=Random(91822)
I=Image.new('RGB',(W*S,H*S)); d=ImageDraw.Draw(I)
INK='#2b244d'; GOLD='#e4b3a3'

def mix(a,b,t):
    a,b=ImageColor.getrgb(a),ImageColor.getrgb(b)
    return tuple(round(x+(y-x)*t) for x,y in zip(a,b))
def xy(x,y): return (round(x*S),round(y*S))
def line(pts,c,w=1): d.line([xy(*p) for p in pts],fill=c,width=max(1,round(w*S)),joint='curve')
def ellipse(x,y,rx,ry,c,o=None,w=1):
    d.ellipse((*xy(x-rx,y-ry),*xy(x+rx,y+ry)),fill=c,outline=o,width=round(w*S))
def poly(pts,c,o=None,w=1):
    d.polygon([xy(*p) for p in pts],fill=c)
    if o: line(pts+pts[:1],o,w)
def box(x,y,x1,y1,r,c,o=None,w=1): d.rounded_rectangle((*xy(x,y),*xy(x1,y1)),round(r*S),fill=c,outline=o,width=round(w*S))
def shape(spec,c=None,o=None,w=1,tx=0,ty=0,k=1):
    data=iter(spec.split()); paths=[]; points=[]; x=y=0
    def get(): return float(next(data))
    for cmd in data:
        if cmd in ('M','L'):
            if cmd=='M' and points:
                paths.append(points); points=[]
            x,y=get(),get(); points.append((x,y))
        elif cmd=='C':
            a,b,e,f,g,h=(get() for _ in range(6)); n=max(8,int((hypot(x-a,y-b)+hypot(a-e,b-f)+hypot(e-g,f-h))/3))
            for i in range(1,n+1):
                t=i/n; u=1-t
                points.append((u**3*x+3*u*u*t*a+3*u*t*t*e+t**3*g,u**3*y+3*u*u*t*b+3*u*t*t*f+t**3*h))
            x,y=g,h
        elif cmd=='Z': points.append(points[0])
    if points: paths.append(points)
    for subpath in paths:
        points=[(tx+k*x,ty+abs(k)*y) for x,y in subpath]
        if c is not None: d.polygon([xy(*p) for p in points],fill=c)
        if o: line(points,o,w)
def spark(x,y,r,c):
    poly([(x,y-r),(x+r*.24,y-r*.2),(x+r*.66,y),(x+r*.24,y+r*.2),(x,y+r),(x-r*.24,y+r*.2),(x-r*.66,y),(x-r*.24,y-r*.2)],c)
def text(x,y,word,size,c,font='GARA.TTF',tracking=0):
    directory=Path('C:/Windows/Fonts'); candidate=directory/font
    f=ImageFont.truetype(str(candidate) if candidate.exists() else ('DejaVuSerif.ttf' if font!='simsun.ttc' else font),round(size*S))
    if not tracking: d.text(xy(x,y),word,font=f,fill=c,anchor='mm'); return
    widths=[d.textlength(ch,font=f)/S for ch in word]; x-=(sum(widths)+(len(word)-1)*tracking)/2
    for ch, wi in zip(word,widths):
        d.text(xy(x+wi/2,y),ch,font=f,fill=c,anchor='mm'); x+=wi+tracking

# Painted dusk; the illustration is later masked into the cover plate.
colors=[(0,'#352952'),(130,'#594472'),(322,'#9c729f'),(510,'#edaa9f'),(730,'#684f79'),(1040,'#272443')]
for y in range(H*S):
    fy=y/S
    for (ya,ca),(yb,cb) in zip(colors,colors[1:]):
        if ya<=fy<=yb: break
    d.line((0,y,W*S,y),fill=mix(ca,cb,(fy-ya)/(yb-ya)))
for i in range(185):
    x,y=R.uniform(47,677),R.uniform(89,515)
    if hypot(x-360,y-279)<145: continue
    ellipse(x,y,R.uniform(.35,1.4),R.uniform(.4,1.2),R.choice(['#f2c4bc','#bd94b3','#eaaeb1','#ad88a4']))
for x,y,r in [(107,167,10),(200,132,6),(547,135,10),(623,193,7),(580,254,11),(155,281,7),(86,344,6),(648,333,8),(217,97,4),(494,108,6),(120,253,3),(587,358,4),(192,351,5)]: spark(x,y,r,'#f9cbb2')

# Lunar rings, a peaches-and-cream gouache disk, and memories of seas on its face.
for r,c in [(158,'#bf91ac'),(154,'#e3aeb7'),(146,'#fac5bc'),(137,'#fbe1bc')]: ellipse(360,276,r,r,None,c,1)
for j in range(76):
    a=j*pi/38
    ellipse(360+154*cos(a),276+154*sin(a),1.2,1.2,'#f5bec3')
for y in range(141*S,411*S):
    fy=y/S; t=(fy-141)/270; span=max(0,135**2-(fy-276)**2)**.5
    col=mix('#fff0cd','#f4ae9f',t*.94)
    d.line((round((360-span)*S),y,round((360+span)*S),y),fill=col)
shape('M 246 219 C 265 205 283 211 297 225 C 310 238 301 252 313 260 C 322 269 332 257 343 269 C 350 284 332 293 311 292 C 289 291 295 314 270 317 C 246 321 227 307 228 280 C 226 256 231 231 246 219 Z','#f6cbaf')
shape('M 487 235 C 471 225 456 234 451 246 C 446 258 428 254 420 270 C 408 289 422 304 438 305 C 449 305 444 323 462 329 C 476 332 487 318 491 302 C 499 274 493 253 487 235 Z','#f5c0ac')
shape('M 285 365 C 316 352 331 377 348 374 C 375 369 388 354 413 360 C 438 368 424 384 409 390 C 359 412 321 394 285 365 Z','#f9d2ac')
for x,y,r in [(318,196,11),(285,186,6),(399,177,9),(434,208,13),(367,234,6),(401,316,9),(338,329,14),(291,334,5),(374,359,11),(456,268,6),(260,267,13),(314,281,5),(405,214,4)]:
    ellipse(x,y,r,r*.73,'#f4c3ad'); shape(f'M {x-r*.85} {y} C {x-r*.5} {y-r} {x+r*.63} {y-r} {x+r*.9} {y}',None,'#eab09f',.85)
for j in range(460):
    x,y=R.uniform(228,492),R.uniform(144,408)
    if hypot(x-360,y-276)<133:
        r=R.uniform(.25,1); ellipse(x,y,r,r,R.choice(['#f8dbc0','#f4c6ad','#ffdfb9','#f6cfb1']))
# Threads of cloud crossing the orb and its rim.
shape('M 48 402 C 102 386 129 394 165 376 C 188 363 206 366 233 374 C 264 382 286 374 307 363 C 344 343 358 351 377 356 C 346 359 345 372 317 381 C 275 394 218 387 190 397 C 161 407 97 413 48 402 Z','#d698b0')
shape('M 688 362 C 643 342 614 337 571 347 C 549 352 535 342 514 340 C 486 337 464 355 445 352 C 463 360 479 356 506 352 C 528 351 548 366 573 362 C 629 352 650 364 688 362 Z','#de9eb0')
shape('M 73 401 C 124 400 150 391 183 385 C 211 379 238 384 257 384',None,'#f2b3b4',1.1)
shape('M 467 353 C 497 344 516 345 534 352 C 562 362 572 352 599 352',None,'#f5b5b4',1.1)

# Distant folded headlands and two opposing sea towers.
shape('M 22 546 L 22 487 C 81 500 120 456 152 466 C 178 472 198 489 230 484 C 263 480 284 440 321 462 C 348 479 371 474 405 465 C 433 457 445 470 481 480 C 529 498 537 452 573 459 C 615 465 650 427 702 438 L 702 583 Z','#ac7d9d')
shape('M 22 585 L 22 515 C 83 517 112 471 149 488 C 184 504 206 504 234 503 C 264 502 278 521 316 516 C 359 512 372 484 407 494 C 466 513 487 520 525 492 C 556 470 587 498 613 486 C 647 473 678 464 710 479 L 710 611 Z','#87668f')
shape('M 26 600 L 26 553 C 110 512 141 527 192 534 C 242 542 299 566 359 550 C 437 532 474 525 507 523 C 567 519 628 497 694 526 L 698 622 Z','#67527d')

def lighthouse(x,y,k,flip):
    def P(a,c=None,o=None,w=1): shape(a,c,o,w,tx=x,ty=y,k=k*flip)
    P('M -32 166 L -22 56 L 22 56 L 33 166 Z','#d6a3ae',INK,2.1)
    P('M 6 58 L 22 56 L 33 166 L 11 166 Z','#9c7294')
    P('M -27 100 L 26 100 L 28 115 L -29 115 Z','#946c93')
    P('M -31 136 L 29 135 L 31 148 L -33 148 Z','#946c93')
    P('M -30 57 L -26 45 L 26 45 L 30 57 L 27 64 L -27 64 Z','#e7aeb1',INK,1.5)
    P('M -20 45 L -20 22 L 20 22 L 20 45 Z','#fae2b8',INK,1.5)
    P('M -6 24 L -6 45 M 7 24 L 7 45',None,INK,1)
    P('M -27 24 C -19 13 -12 14 -9 7 L 0 -1 L 9 7 C 12 14 19 13 27 24 L 23 28 L -23 28 Z','#423657',INK,1.5)
    P('M 0 -2 L 0 -11',None,'#edbdaa',1.5)
    ellipse(x,y-12*k,2.3*k,2.3*k,'#ffd7ad')
    P('M -7 165 L -7 146 C -7 137 7 137 7 146 L 7 165 Z','#413551',INK,1.2)
    P('M -3 94 L -3 79 C -3 75 3 75 3 79 L 3 94 Z','#f5d1ad',INK,1.2)
    P('M -24 143 L -14 143 M -21 98 L -17 98 M 8 123 L 20 122 M -21 125 L -12 124 M 13 70 L 21 70',None,'#f3b5ae',1)

shape('M 122 424 L 42 451 L 42 422 Z','#c490a5'); shape('M 594 401 L 680 401 L 680 429 Z','#c490a5')
lighthouse(127,395,.91,1); lighthouse(590,372,.92,-1)
shape('M 22 553 C 75 536 112 525 161 539 C 221 557 258 543 300 551 C 369 565 419 552 461 544 C 516 533 547 504 602 519 C 660 535 676 510 698 513 L 698 803 L 22 803 Z','#51446b')
shape('M 24 594 C 92 567 123 571 174 579 C 255 592 292 579 339 575 C 405 568 476 578 531 557 C 573 535 634 544 698 567 L 698 825 L 24 822 Z','#51476e')
shape('M 22 646 C 89 626 155 618 194 625 C 221 631 252 648 290 648 C 354 661 421 615 474 614 C 539 613 622 652 701 618 L 701 858 L 22 858 Z','#46385d')
# Water wraps around the path, carrying tiny broken mirrors of the sky.
shape('M 22 790 C 104 778 118 806 185 796 C 256 784 267 816 326 814 C 422 808 468 769 536 781 C 582 788 644 777 699 754 L 703 904 L 20 904 Z','#514371')
shape('M 20 844 C 91 840 126 830 165 839 C 209 851 246 836 304 851 C 346 862 392 830 410 833 C 472 840 513 805 558 817 C 611 827 665 803 702 803 L 703 917 L 20 917 Z','#645381')
shape('M 20 891 C 136 871 158 864 224 881 C 271 895 343 880 399 873 C 445 867 477 859 523 875 C 576 894 667 858 703 863 L 703 929 L 20 929 Z','#453963')
for x,y,w in [(45,815,82),(127,808,29),(479,811,67),(547,797,54),(602,804,77),(477,835,38),(550,851,71),(74,863,85),(185,859,46),(139,886,76),(365,873,43),(541,885,80),(275,885,55),(49,894,73),(594,839,66),(471,903,52),(72,851,22),(173,823,45),(423,857,26)]:
    shape(f'M {x} {y} C {x+w*.4} {y-3} {x+w*.63} {y+1.2} {x+w} {y-1}',None,R.choice(['#bc8caa','#9476a0','#d99bae','#a582a4']),1.2)
# The road folds three times before reaching the far ridge.
shape('M 425 539 C 436 533 454 532 471 531 C 446 537 441 541 444 545 C 449 554 482 557 479 575 C 474 598 418 620 418 642 C 419 669 521 678 510 727 C 501 773 359 787 339 825 C 329 847 364 879 400 913 L 165 914 C 151 861 173 812 233 774 C 285 741 406 725 415 708 C 422 692 336 679 339 643 C 344 610 424 580 442 568 C 453 561 408 550 425 539 Z','#c38c9c','#624c73',2)
shape('M 425 543 C 423 550 456 554 456 564 C 459 582 375 602 370 637 C 366 675 464 683 454 711 C 441 746 324 763 277 788 C 249 803 230 822 228 841 C 225 863 246 894 261 910 L 165 914 C 152 865 172 813 233 774 C 285 741 406 725 415 708 C 422 692 336 679 339 643 C 344 610 424 580 442 568 C 453 561 408 550 425 543 Z','#a47594')
shape('M 441 542 C 440 550 482 555 479 575 C 474 598 418 620 418 642 C 419 669 521 678 510 727 C 501 773 359 787 339 825 C 329 847 364 879 400 913',None,'#efb69f',2)
shape('M 435 591 C 411 603 403 610 389 622 M 493 715 C 494 736 459 751 428 761 M 329 804 C 305 819 297 835 304 851 M 308 861 C 311 872 323 881 334 891',None,'#e4aa9c',1.2)
for x,y in [(304,773),(272,787),(229,820),(255,813),(222,869),(272,891),(326,870),(352,792),(426,745),(486,726),(472,692),(446,684),(362,650),(391,601),(462,578),(471,568),(431,549)]:
    ellipse(x,y,R.uniform(1.2,3.8),R.uniform(.55,1.35),R.choice(['#e5a99e','#8f6c8b','#eac0ac']))

# Flanking dog and wolf: original silhouette drawings.
shape('M 82 722 C 100 720 111 718 118 716 C 95 707 88 694 93 686 C 102 700 120 698 137 702 C 145 696 161 694 168 683 C 172 674 179 676 189 671 L 197 658 C 202 663 205 674 204 680 L 218 682 C 223 683 222 689 216 692 L 203 698 C 191 704 192 717 190 730 L 195 744 L 189 748 L 181 747 L 175 731 L 175 720 C 160 727 148 724 139 719 L 127 733 L 123 744 L 113 744 L 113 732 L 118 725 C 104 729 89 727 82 722 Z','#362b51','#d79aad',1.3)
shape('M 186 684 C 185 694 182 703 176 701 C 170 699 171 691 174 686',None,'#9a7391',1.30)
ellipse(203,684,1.35,1.25,'#ffd0a9')
shape('M 624 721 C 639 715 649 701 651 690 C 659 696 658 712 651 720 C 645 728 635 733 623 734 L 616 735 L 607 746 L 598 746 L 601 736 L 595 722 C 582 728 568 724 562 722 L 554 743 L 544 743 L 545 735 L 548 708 L 539 697 L 528 693 L 521 685 L 523 681 L 538 680 L 544 672 L 549 655 L 555 671 L 566 657 L 567 680 L 573 691 L 591 694 C 610 691 622 702 624 721 Z','#322a50','#c78fac',1.3)
shape('M 551 691 L 562 701 L 553 709 L 565 713 M 584 706 C 596 701 610 707 614 716',None,'#906b91',1.1)
ellipse(545,684,1.35,1.25,'#ffd0a9')

# Character: softly stepped color shapes, dark cut-paper lines and reflected lantern light.
ellipse(365,782,124,16,'#775878')
# Feet and ribbons behind dress.
shape('M 311 733 C 322 732 340 738 343 747 L 337 773 C 334 783 304 789 294 782 C 282 774 301 766 304 758 Z','#f8d1c1',INK,2.3)
shape('M 336 760 C 328 766 323 771 305 768 C 297 768 281 775 287 782 C 296 791 326 786 335 780 L 339 767 Z','#354474',INK,2.1)
shape('M 383 740 L 409 734 C 418 747 418 757 428 764 C 441 776 427 786 412 784 C 395 781 384 770 381 752 Z','#f8d1c1',INK,2.3)
shape('M 419 761 C 428 763 442 771 435 780 C 428 789 402 787 393 774 L 392 766 C 403 770 412 771 419 761 Z','#354474',INK,2.2)
shape('M 297 776 C 306 774 313 775 321 773 M 406 776 C 414 779 421 779 428 776',None,'#869fc6',1.35)
# Dress skirt and its contrasting pleats.
shape('M 320 636 C 343 626 375 627 404 639 C 410 670 441 693 448 732 C 451 749 432 763 415 759 C 400 770 378 770 362 766 C 342 774 324 768 315 760 C 294 766 277 750 278 735 C 283 703 309 671 320 636 Z','#e9dbea',INK,3)
shape('M 321 633 C 343 624 381 627 404 638 C 413 674 440 698 448 733 C 446 745 433 750 416 747 C 405 757 382 761 363 754 C 344 763 328 758 318 749 C 301 754 284 746 278 735 C 281 708 309 670 321 633 Z','#3d639c',INK,2.7)
shape('M 335 650 C 335 687 326 717 318 749 C 304 754 288 747 278 735 C 296 729 311 693 319 671 Z','#4f79aa')
shape('M 385 653 C 394 704 417 732 416 747 C 405 757 382 761 363 754 L 369 679 Z','#33517f')
shape('M 285 732 C 292 740 301 742 312 740 M 321 742 C 332 749 344 750 358 745 M 370 745 C 387 749 403 746 412 738 M 421 739 C 432 741 441 735 443 730',None,'#b5c4e2',2.3)
shape('M 343 651 C 354 645 373 647 386 652 C 387 675 401 706 407 730 C 397 747 348 749 326 729 C 333 709 337 680 343 651 Z','#f9ebde','#2c355c',2)
shape('M 349 663 C 349 697 341 721 338 731 C 355 741 381 740 400 730 C 390 740 345 748 328 729 C 338 694 342 671 342 660 Z','#ddc9df')
shape('M 353 699 C 354 716 352 725 349 732 M 374 700 C 375 714 382 723 386 732',None,'#d4bfd7',1.4)
# Left serving hand and right lantern hand.
shape('M 318 585 C 298 583 286 598 277 614 L 264 635 C 257 639 244 637 242 645 C 233 652 238 660 251 660 C 263 661 269 652 283 646 C 305 635 319 614 324 602 Z','#f7c4b2',INK,2.3)
shape('M 313 579 C 299 575 280 588 276 605 C 273 617 281 626 293 627 C 305 624 320 607 327 591 Z','#cdd4ed',INK,2.4)
shape('M 279 608 C 282 616 292 622 300 617 L 294 627 C 286 630 274 623 273 615 Z','#fff0df',INK,1.6)
shape('M 403 580 C 422 575 433 587 441 603 C 450 610 459 600 469 594 C 469 587 479 579 483 584 C 490 581 495 589 490 597 C 485 606 471 618 455 625 C 441 634 420 624 410 612 Z','#f7c2ad',INK,2.3)
shape('M 403 578 C 416 572 434 581 441 594 L 444 606 C 440 620 431 625 420 619 C 413 615 404 603 399 591 Z','#d1d7ee',INK,2.4)
shape('M 435 594 C 437 600 434 609 426 613 L 423 620 C 431 625 441 620 446 609 L 443 600 Z','#fff0df',INK,1.7)
# Bodice and sailor collar.
shape('M 310 585 C 322 570 343 567 360 567 C 381 563 403 573 414 587 C 410 610 398 624 406 647 C 387 658 330 657 315 645 C 321 632 313 609 310 585 Z','#4f74a7',INK,2.7)
shape('M 315 586 C 325 574 336 572 346 572 L 362 588 L 382 569 C 393 574 405 579 413 587 L 395 615 L 362 604 L 333 617 Z','#354d81',INK,1.8)
shape('M 320 584 L 336 611 L 362 599 L 392 609 L 407 586 M 324 580 L 338 605 L 362 594 L 390 603 L 402 582',None,'#e8e9f5',1.6)
shape('M 359 605 C 350 597 338 597 334 607 C 331 617 349 619 358 613 C 355 620 352 628 349 633 L 356 632 L 360 635 L 365 616 L 375 633 L 378 627 L 383 627 L 372 614 C 385 620 396 608 389 602 C 380 595 369 602 367 606 Z','#e9a1a8',INK,1.55)
ellipse(364,609,5,5,'#f7b4b1',INK,1.3)
shape('M 320 640 C 342 646 385 647 404 640 L 406 648 C 384 657 339 656 316 649 Z','#fff0e4',INK,1.7)
# Hair silhouette, ears, face, and layered fringe.
shape('M 254 464 C 256 408 304 375 356 376 C 425 374 470 420 476 477 C 480 506 461 524 473 551 C 477 563 486 566 486 571 C 464 573 454 568 447 562 C 449 580 430 592 416 596 C 395 585 386 583 357 582 C 325 583 306 597 289 591 C 276 585 271 572 273 561 C 262 569 248 575 236 566 C 253 560 252 543 249 527 C 240 510 244 486 254 464 Z','#315284',INK,3.1)
shape('M 257 467 C 257 422 306 386 353 389 L 349 437 C 292 455 279 485 280 529 C 278 553 263 567 246 568 C 259 558 254 539 251 526 C 247 506 250 488 257 467 Z','#436b9e')
shape('M 429 435 C 470 466 445 522 472 553 C 457 550 453 544 449 539 C 449 566 439 582 417 589 C 428 576 428 553 428 534 Z','#5077ad')
shape('M 280 491 C 257 480 252 499 258 515 C 262 526 274 531 284 529 M 438 493 C 460 482 467 499 459 516 C 454 527 443 529 434 525', '#f7c6b5',INK,2.2)
shape('M 264 503 C 272 499 277 508 278 514 M 453 503 C 447 500 441 508 440 514',None,'#d38d9c',1.7)
shape('M 346 429 C 398 421 435 444 442 488 C 447 515 437 545 416 563 C 402 574 379 581 358 581 C 327 580 307 570 293 557 C 280 544 274 522 275 498 C 275 459 301 432 346 429 Z','#f9d3bf',INK,2.8)
shape('M 281 521 C 293 549 321 569 357 570 C 396 572 425 553 441 524 C 430 562 401 581 358 581 C 321 580 290 564 281 537 Z','#efafaa')
shape('M 258 491 C 249 456 264 421 289 405 C 313 388 350 387 375 396 C 408 389 446 409 458 438 C 467 457 470 479 459 500 C 454 510 448 520 435 525 C 441 506 439 494 432 481 C 415 487 398 478 389 468 C 369 455 364 446 359 435 C 348 457 323 481 295 487 C 301 480 304 474 306 467 C 292 481 276 489 278 520 C 264 514 260 504 258 491 Z','#4b7cb8',INK,2.8)
shape('M 267 477 C 273 443 306 410 341 408 C 328 418 316 428 306 444 C 328 425 352 421 376 419 C 350 429 344 449 325 463 C 338 446 338 442 340 438 C 309 466 313 450 293 470 C 297 462 299 454 299 449 C 285 472 276 476 267 477 Z','#6399cb')
shape('M 365 431 C 382 419 409 423 428 435 C 446 448 451 467 452 483 C 445 465 428 456 409 450 C 416 457 420 466 427 469 C 405 469 380 451 365 431 Z','#6395ca')
shape('M 280 459 C 286 445 298 435 311 430 M 309 449 C 325 439 334 436 345 428 M 390 433 C 412 432 425 439 434 450 M 278 532 C 281 553 273 563 266 566 M 447 548 C 445 563 438 570 433 573',None,'#96b9e0',1.65)
# Expressive eye masks prevent the gradient and fine iris fibers spilling outside the whites.
def eye(x,y,sign):
    def P(s,c=None,o=None,w=1): shape(s,c,o,w,tx=x,ty=y,k=sign)
    P('M -25 2 C -24 -9 -17 -17 -6 -19 C 7 -21 18 -14 22 -4 C 24 2 24 9 20 15 C 10 24 -10 24 -20 14 C -23 10 -25 5 -25 2 Z','#fff1e7','#4e3d67',1.85)
    ix=x+3*sign
    for i in range(43):
        off=(i-21)/21; span=14.6*max(0,1-off*off)**.52
        line([(ix-span,y+1.4+off*18.2),(ix+span,y+1.4+off*18.2)],mix('#32335e','#74afc8',(i/42)**1.3),.95)
    ellipse(ix,y+.1,8.5,12.4,'#32335c')
    for j in range(9):
        a=pi*(.09+j*.102)
        line([(ix+10.2*cos(a),y+2.5+12*sin(a)),(ix+12.4*cos(a),y+2.5+15.3*sin(a))],'#a9d8d8',.6)
    ellipse(ix-4.8,y-6.7,5.7,5.4,'#fff5e5'); ellipse(ix+6.7,y+8,2.5,2.6,'#e5f6e5'); ellipse(ix-6.5,y+8,1.05,1,'#cfe5ea')
    P('M -29 -6 C -25 -3 -25 -2 -23 -3 C -19 -14 -12 -19 -5 -20 C 7 -22 19 -15 22 -5',None,'#382c51',3.25)
    P('M -26 -7 C -28 -9 -29 -12 -29 -13 M -20 -12 C -23 -13 -24 -15 -24 -16',None,'#382c51',1.55)
    P('M -17 -28 C -12 -31 -5 -30 1 -28',None,'#425782',2)
eye(316,513,1); eye(401,511,-1)
for x,y in [(297,545),(419,542)]:
    ellipse(x,y,13,5.7,'#efa0a4')
    for j in range(4): line([(x-6+j*4,y-2),(x-8+j*4,y+2)],'#f8bdb0',.85)
shape('M 355 529 C 357 527 362 527 365 529',None,'#d89894',1.4)
shape('M 348 544 C 355 548 365 547 372 541 C 369 550 365 554 359 554 C 354 555 351 552 348 544 Z','#a65373','#6e3e60',1.2)
shape('M 352 548 C 358 549 363 549 367 547 C 364 554 359 556 354 551 Z','#ed9ca7')
# Maid bonnet, built as ruffled fabric with embroidered piping.
shape('M 254 449 C 244 448 244 437 250 430 C 243 421 250 413 257 410 C 253 400 263 391 274 391 C 273 378 287 372 297 376 C 301 362 314 361 324 368 C 330 357 343 355 353 363 C 365 353 379 355 386 367 C 397 360 410 366 414 376 C 426 373 437 380 437 392 C 451 394 457 400 453 412 C 466 415 469 425 463 434 C 473 442 470 454 459 457 C 445 448 441 430 426 421 C 407 408 382 402 356 402 C 327 401 298 412 280 426 C 268 435 265 446 254 449 Z','#f9eddf',INK,2.8)
shape('M 252 444 C 263 417 292 389 331 381 C 378 371 421 384 452 416 C 460 426 462 438 460 450 C 453 439 445 429 428 419 C 409 407 382 400 356 402 C 327 401 299 411 280 426 C 269 434 262 445 254 449 Z','#d6d2e8')
shape('M 259 445 C 267 420 294 397 323 389 C 369 375 413 390 440 414 C 451 423 457 437 459 448 L 451 446 C 445 435 436 428 425 421 C 401 407 381 403 352 403 C 324 403 298 413 281 426 C 270 435 265 446 259 445 Z','#ebedf3','#68789e',1.4)
shape('M 265 432 C 279 413 300 401 324 394 C 361 383 411 394 436 416',None,'#fef6e7',2.2)
for spec in ['M 255 432 L 260 435','M 263 412 L 269 418','M 279 393 L 285 400','M 299 378 L 303 390','M 325 370 L 328 381','M 353 365 L 353 378','M 385 369 L 383 379','M 413 378 L 410 387','M 436 394 L 429 400','M 453 414 L 446 418','M 463 434 L 457 436']:
    shape(spec,None,'#adabc9',1.4)
# Tiny star-shell brooch and two pearl clasps on the fringe.
spark(421,471,10,'#ffd6a4'); ellipse(421,471,2.5,2.5,'#fff2d5'); ellipse(432,477,2.4,2.3,'#f5cfb1'); ellipse(413,472,1.75,1.65,'#fde4c1')

# Lantern put in front of the hand. The halo is additive and local.
HX,HY=482,643
halo=Image.new('RGBA',I.size); hd=ImageDraw.Draw(halo)
for r in range(77,8,-1):
    hd.ellipse((*xy(HX-r,HY-r),*xy(HX+r,HY+r)),fill=(255,193,128,round(55*(1-r/78)**2)))
I=Image.alpha_composite(I.convert('RGBA'),halo).convert('RGB'); d=ImageDraw.Draw(I)
shape('M 473 614 C 461 587 493 585 492 608 L 489 615',None,'#382b50',2.5)
shape('M 465 623 L 469 613 L 493 612 L 501 623 L 498 628 L 466 628 Z','#9e6d75',INK,2)
shape('M 469 628 L 466 657 L 473 669 L 494 669 L 501 657 L 496 628 Z','#ffd298',INK,2.25)
shape('M 477 630 L 475 658 L 480 665 L 489 665 L 493 659 L 489 630 Z','#ffedb4','#e9a078',1.1)
shape('M 483 658 C 476 653 481 648 483 646 C 483 641 488 644 487 649 C 493 653 489 658 483 658 Z','#fff9d4')
shape('M 465 658 L 474 669 L 493 669 L 502 657 M 474 629 L 472 655 M 492 629 L 496 656',None,'#a2676e',2)
shape('M 473 670 L 494 670 L 491 674 L 476 674 Z','#7d596c',INK,1.6)
line([(473,617),(489,617)],'#efb690',1.1)
for x,y,r in [(455,647,3),(511,646,4),(504,613,2),(519,632,2),(467,680,2.8),(451,665,1.5),(510,663,1.5),(466,610,1.6)]: spark(x,y,r,'#ffd8a6')

# Paper-cut marsh plants and seed heads bind both vertical edges.
for j in range(99):
    x=R.choice([R.uniform(35,187),R.uniform(535,685)]); y=R.uniform(546,886)
    if (90<x<220 or 530<x<658) and 662<y<751: continue
    col=R.choice(['#85698b','#a27a96','#bf8fa4','#61547b','#765a85']); l=R.uniform(3,11)
    shape(f'M {x-l} {y+1} C {x-l*.5} {y-1} {x} {y-2} {x+l} {y}',None,col,R.uniform(.4,.95))
for x,y,h,direction in [(54,846,98,1),(71,864,71,-1),(104,863,47,1),(44,870,67,-1),(143,870,38,-1),(670,867,108,-1),(650,865,73,1),(681,847,92,1),(613,868,56,-1),(577,871,39,1),(105,816,37,1),(621,798,49,-1),(46,636,58,1),(674,627,62,-1),(62,630,45,-1),(661,628,37,1)]:
    c=R.choice(['#d19aaa','#b183a0','#a77b99']); top=x+direction*h*.28
    shape(f'M {x} {y} C {x+direction*h*.02} {y-h*.23} {top-direction*9} {y-h*.67} {top} {y-h}',None,c,1.6)
    for j in range(2,7):
        t=j/8; bx=x+(top-x)*t*t; by=y-t*h; side=(-1)**j; length=h*(.18+.025*j)
        shape(f'M {bx} {by} C {bx+side*length*.2} {by-9} {bx+side*length*.68} {by-10} {bx+side*length} {by-11} C {bx+side*length*.77} {by-5} {bx+side*length*.35} {by-3} {bx} {by} Z',c)
    ellipse(top,y-h,2.2,4.2,'#e1a6ab')
# A small copper crayfish, emerging from the ripples.
x,y=487,864
def cr(spec,c=None,o=None,w=1): shape(spec,c,o,w,tx=x,ty=y)
ellipse(487,887,46,5,'#795e82')
for spec in ['M -12 -5 C -21 -4 -26 0 -30 6','M -10 0 C -20 1 -23 6 -25 10','M -6 5 C -16 5 -20 12 -20 15','M 12 -5 C 21 -4 26 0 30 6','M 10 0 C 20 1 23 6 25 10','M 6 5 C 16 5 20 12 20 15']:
    cr(spec,None,'#e39194',1.9)
cr('M -9 -6 C -18 -4 -20 -9 -25 -12 C -31 -8 -37 -11 -42 -19 C -45 -26 -39 -35 -35 -33 C -34 -28 -33 -24 -31 -23 C -30 -26 -32 -30 -28 -30 C -21 -26 -20 -21 -22 -17 C -17 -15 -15 -11 -9 -12 Z','#db8395',INK,1.4)
cr('M 9 -7 C 16 -9 21 -14 25 -19 C 21 -23 22 -29 29 -36 C 33 -39 34 -33 32 -28 C 38 -29 37 -36 41 -35 C 47 -29 41 -19 34 -17 C 30 -11 23 -4 13 -3 Z','#e59199',INK,1.4)
cr('M -12 -13 C -10 -22 9 -24 12 -13 C 16 -6 11 3 8 9 L 9 15 C 13 17 19 23 17 27 C 13 29 8 26 4 24 C 4 30 -4 32 -6 25 C -13 27 -19 27 -16 22 C -15 18 -9 15 -8 14 C -10 8 -16 -5 -12 -13 Z','#dd8c98',INK,1.45)
for spec in ['M -10 2 C -6 6 5 6 10 2','M -8 9 C -4 12 4 12 8 8','M -8 15 C -4 18 4 18 8 15','M -3 -14 C 0 -16 3 -16 6 -13','M -37 -24 C -37 -21 -34 -17 -31 -16','M 36 -24 L 40 -29','M -6 -18 C -14 -25 -17 -29 -23 -32','M 5 -19 C 10 -29 14 -33 21 -37']:
    cr(spec,None,'#f8b6a8',1.1)
for i in [-7,7]: ellipse(x+i,y-14,1.7,1.7,INK)
for x,y,r in [(430,861,3.5),(535,864,4),(533,875,2),(447,886,2.5),(519,884,2.4)]: ellipse(x,y,r,r*.45,None,'#d99aab',1.15)

# Cover stock, filigree, hierarchy. Only the shaped illustration is composited.
art=I
I=Image.new('RGB',(W*S,H*S)); d=ImageDraw.Draw(I)
for yy in range(H*S):
    d.line((0,yy,W*S,yy),fill=mix('#3c3158','#292443',yy/(H*S)))
mask=Image.new('L',I.size); md=ImageDraw.Draw(mask); md.rounded_rectangle((*xy(33,37),*xy(687,920)),radius=35*S,fill=255)
I.paste(art,(0,0),mask)
box(13,13,707,1027,33,None,'#e4ae9f',1.9)
box(20,20,700,1020,28,None,'#a67997',.9)
box(33,37,687,920,35,None,'#f4c2a7',2)
box(39,43,681,914,29,None,'#f1c2aa',.72)
# Corner motifs, custom engraved-style leafy hairlines.
def corner(x,y,sx,sy):
    def tr(p): return (x+sx*p[0],y+sy*p[1])
    for r in [1,2,3,4]:
        pts=[]
        for j in range(37):
            a=j*pi/72
            pts.append(tr((7+(9+r*4)*sin(a),7+(9+r*4)*cos(a))))
        line(pts,'#d8a5a2',.65)
    for j in range(4):
        X,Y=tr((14+j*6,7+j*3)); ellipse(X,Y,1.3,1.3,'#edbbaa')
    spark(*tr((12,12)),5,'#f0c0a8')
for p in [(27,30,1,1),(693,30,-1,1),(27,925,1,-1),(693,925,-1,-1),(26,1016,1,-1),(694,1016,-1,-1)]: corner(*p)
shape('M 194 70 C 240 70 265 72 295 63 C 310 58 325 48 341 47 L 379 47 C 396 48 412 58 426 63 C 455 72 483 70 526 70',None,'#e4afa9',1)
shape('M 360 45 C 375 45 389 51 400 62 C 387 73 381 78 360 82 C 341 79 328 74 320 62 C 331 51 344 45 360 45 Z','#483757','#efbea7',1.65)
text(360,62,'XVIII',20,'#ffe2bb',tracking=2)
for x in [195,209,511,525]: spark(x,70,4 if x in [195,525] else 2.1,'#f8c9b0')
text(360,950,'月亮',31,'#ffe1c0',font='simsun.ttc',tracking=8)
text(360,986,'THE MOON',24,'#efbaa9',tracking=5.4)
for mid,flip in [(245,-1),(475,1)]:
    shape('M 0 0 C 24 -2 37 2 54 -4 C 74 -11 107 -10 122 -1 C 102 -8 80 3 55 3 C 31 3 22 -2 0 0',None,'#b990a2',1,tx=mid,ty=951,k=flip)
    for off,r in [(0,5),(15,3),(74,2),(99,2)]: spark(mid+flip*off,951,r,'#f3c0ac')
    shape('M 3 35 C 30 34 47 41 64 35 C 44 38 31 30 20 31',None,'#805f82',.9,tx=mid,ty=951,k=flip)
spark(360,1009,5,'#edb7a3'); line([(327,1009),(349,1009)],'#b4849c',.75); line([(371,1009),(393,1009)],'#b4849c',.75)
# Light, seeded print grain at final pixel scale.
I=I.resize((W,H),Image.Resampling.LANCZOS)
px=I.load()
for yy in range(H):
    for xx in range(W):
        n=R.choices([-4,-3,-2,-1,0,1,2,3,4],[1,2,4,7,12,7,4,2,1])[0]
        if n: px[xx,yy]=tuple(max(0,min(255,ch+n)) for ch in px[xx,yy])
I.save(Path(__file__).with_name('human-b-storybook.png'),optimize=True)
