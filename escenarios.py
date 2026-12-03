"""Mundos ilustrados por capas con parallax y animaciones reactivas.
Cada capa se mueve independientemente; no hay fotos ni zoom sobre una imagen fija.
"""
import math
import random
from pathlib import Path
import pygame
ROOT=Path(__file__).resolve().parent/'fondos'
_TEXTURES={}; _RAW={}; _SCALED={}; _STATES={}
NAMES=('ciudad_base','ciudad_0','ciudad_1','ciudad_2','ciudad_road','lava_base','lava_far','lava_peak','lava_near','hielo_out_base','hielo_out_0','hielo_out_1','hielo_base','hielo_0','hielo_1','bosque_base','bosque_0','bosque_1','bosque_2','mar_base','mar_0','mar_1','mar_2','dragon','hada','ember','fairy','snow','spray','neon','desierto_base','desierto_0','desierto_1','desierto_2','cosmos_base','cosmos_0','cosmos_1','cosmos_2')

def clamp(v,low=0.,high=1.): return max(low,min(high,v))
def smooth(v): v=clamp(v); return v*v*(3-2*v)
def prepare_biomes():
    for name in NAMES: _RAW[name]=pygame.image.load(str(ROOT/(name+'.png')))
    _STATES.clear()
def reset_biomes(): _STATES.clear()
def texture(name):
    if name not in _TEXTURES:
        raw=_RAW.pop(name,None)
        if raw is None: raw=pygame.image.load(str(ROOT/(name+'.png')))
        _TEXTURES[name]=raw.convert() if name.endswith('_base') else raw.convert_alpha()
    return _TEXTURES[name]
def scaled(name,size):
    key=(name,tuple(size))
    if key not in _SCALED:
        if len(_SCALED)>160: _SCALED.clear()
        _SCALED[key]=pygame.transform.smoothscale(texture(name),size)
    return _SCALED[key]
def state_for(name,t,surge,energy):
    old,amount=_STATES.get(name,(t,0.))
    if t<old: old,amount=t,0.
    dt=clamp(t-old,0.,.2); target=float(bool(surge)); amount+=(target-amount)*(1-math.exp(-dt*(3.5 if surge else 1.4)))
    _STATES[name]=(t,amount); return amount

def layer(s,name,t,speed=0.,bob=0,alpha=255):
    w,h=s.get_size(); im=scaled(name,(w,h)); x=int(t*speed*w)%w
    im.set_alpha(alpha)
    if not x: s.blit(im,(0,bob))
    else:
        s.blit(im,(-x,bob)); s.blit(im,(w-x,bob))
    im.set_alpha(255)
def particle(s,kind,x,y,size,alpha=255):
    size=max(4,round(size/4)*4); im=scaled(kind,(size,size)); im.set_alpha(int(clamp(alpha,0,255))); s.blit(im,(int(x-size/2),int(y-size/2))); im.set_alpha(255)
def atmosphere(s,name,t,pulse,e,amount,soft,p):
    w,h=s.get_size(); m=min(w,h); rng=random.Random(812+sum(map(ord,name)))
    count={'ciudad':32,'lava':56,'hielo':42,'bosque':32,'mar':35,'desierto':34,'cosmos':32}[name]//(2 if soft else 1)
    for i in range(count):
        a,b,c,d=[rng.random() for _ in range(4)]
        if name=='lava':
            z=(b+t*(.11+c*.22+amount*.30))%1; x=.49+(a-.5)*(.15+z*(.36+.7*amount)); y=.30-z*(.16+.48*amount)
            if i%3==0: x=(a-t*.025)%1; y=.92-z*.30
            kind='ember'
        elif name=='hielo': x=(a-t*(.014+c*.025)+.02*math.sin(t+i))%1; y=(b+t*(.04+c*.07))%1; kind='snow'
        elif name=='bosque': x=(a-t*(.012+c*.015)+.025*math.sin(t*.8+i))%1; y=.2+.66*((b+.06*math.sin(t*.7+i))%1); kind='fairy'
        elif name=='mar': x=(a+t*(.05+c*.03))%1; y=.60+.35*((b+t*.18)%1); kind='spray'
        elif name=='desierto': x=(a-t*(.05+c*.06))%1; y=.52+.42*((b+t*.07)%1); kind='ember'
        elif name=='cosmos': x=(a-t*(.015+c*.05))%1; y=(b+.04*math.sin(t*.4+i))%1; kind='neon'
        else: x=(a-t*(.06+c*.07))%1; y=(b+t*.21)%1; kind='neon'
        size=m*(.008+.018*c)*(1+.2*pulse+.5*amount); particle(s,kind,x*w,y*h,size,100+140*(.5+.5*math.sin(t*2+i)))

def draw_biome(s,name,t,pulse,gain=1.,soft=False,progress=0.,energy=0.,surge=False):
    if name not in ('ciudad','lava','hielo','bosque','mar','desierto','cosmos'): return
    w,h=s.get_size(); m=min(w,h); p=clamp(progress); e=clamp(energy); pulse=clamp(pulse); amount=state_for(name,t,surge,e); tm=t*(.65 if soft else 1.)
    if name=='ciudad':
        layer(s,'ciudad_base',0)
        for k,speed in enumerate((.009,.022,.044)): layer(s,'ciudad_'+str(k),tm,speed)
        layer(s,'ciudad_road',tm,.12)
        # traffic silhouettes and neon trails travel on the road in both directions
        for i in range(7):
            direction=1 if i%2 else -1; x=int(((i*.19+tm*(.10+i*.009)*direction)%1)*w); y=int(h*(.86+.07*(i%2))); sz=max(3,int(m*.013)); col=(109,226,247) if direction==1 else (255,122,178)
            pygame.draw.line(s,col,(x-direction*sz*4,y),(x,y),max(1,sz//4)); pygame.draw.rect(s,(53,58,108),(x-sz,y-sz//2,sz*2,sz),border_radius=max(1,sz//3)); particle(s,'neon',x+direction*sz,y,sz*1.5)
    elif name=='lava':
        layer(s,'lava_base',0); layer(s,'lava_far',tm,.008); layer(s,'lava_peak',0); layer(s,'lava_near',tm,.036)
        if amount>.01:
            particle(s,'ember',w*.49,h*.28,m*(.18+.18*amount),180*amount)
            # Rising sparks accelerate from the crater, not scattered polygons.
            for i in range(16 if not soft else 8):
                z=(tm*(.65+i*.018)+i*.13)%1; x=w*(.49+(i-7.5)*.009*z); y=h*(.29-z*.37*amount); particle(s,'ember',x,y,m*(.024+.016*(1-z)),230*amount*(1-z*.6))
    elif name=='hielo':
        entry=smooth((p-.06)/.29)
        layer(s,'hielo_out_base',0); layer(s,'hielo_out_0',tm,.012); layer(s,'hielo_out_1',tm,.032)
        if entry>0:
            # Continuous passage from the snowfield into a second moving parallax scene.
            a=round(255*entry); layer(s,'hielo_base',0,alpha=a)
            layer(s,'hielo_0',tm,.024,alpha=a); layer(s,'hielo_1',tm,.055,alpha=a)
    elif name=='bosque':
        layer(s,'bosque_base',0)
        for k,speed in enumerate((.008,.022,.045)): layer(s,'bosque_'+str(k),tm,speed)
        for i in range(4 if not soft else 2):
            phase=tm*(.8+i*.17)+i*2.1; x=(.12+i*.23+.075*math.sin(phase*.63))%1; y=.29+.22*math.sin(phase)+.06*i; size=max(16,int(m*(.075+i*.008))); fw=max(8,round(size*(.5+.5*abs(math.sin(phase*8)))/4)*4); im=scaled('hada',(fw,size)); s.blit(im,(int(w*x-fw/2),int(h*y-size/2)))
    elif name=='mar':
        layer(s,'mar_base',0); layer(s,'mar_0',tm,.025,int(math.sin(tm*1.3)*h*.008))
        if amount>.005:
            # A serpent rises behind the nearer moving waves, then sinks again.
            size=(int(w*.42),int(h*.72)); im=scaled('dragon',size); x=int(w*(.52+.04*math.sin(tm*.5))); y=int(h*(.68-.57*smooth(amount)+.012*math.sin(tm*1.8))); s.blit(im,(x,y))
        layer(s,'mar_1',tm,.051,int(math.sin(tm*1.8+1)*h*.014)); layer(s,'mar_2',tm,.085,int(math.sin(tm*2.3+2)*h*.016))
    elif name=='desierto':
        layer(s,'desierto_base',0)
        for k,speed in enumerate((.009,.023,.055)): layer(s,'desierto_'+str(k),tm,speed)
    elif name=='cosmos':
        layer(s,'cosmos_base',0)
        for k,speed in enumerate((.004,.018,.044)): layer(s,'cosmos_'+str(k),tm,speed)
        if amount>.01:
            for i in range(6):
                z=(tm*.45+i*.18)%1; x=w*(1.2-z*1.5); y=h*(.08+i*.13+z*.2)
                particle(s,'neon',x,y,m*.06,160*amount)
    atmosphere(s,name,tm,pulse,e,amount,soft,p)
def heart(s,x,y,r,col):
    pts=[(x+r*.95*math.sin(a)**3,y-r*(13*math.cos(a)-5*math.cos(2*a)-2*math.cos(3*a)-math.cos(4*a))/17) for a in (i*math.tau/32 for i in range(32))]
    pygame.draw.polygon(s,col,pts,1)


def draw_undertale(s, animation, t, beat, energy, soft=False):
    """Motivos originales, inspirados por el título y sincronizados con la canción."""
    mode,seed=animation; w,h=s.get_size(); m=min(w,h); cx,cy=w/2,h/2
    phase=(beat%1); intensity=(.65+.35*max(0,min(1,energy)))*(.65 if soft else 1)
    rng=random.Random(seed); shift=rng.random()*6.28
    c=lambda rgb: tuple(int(v*intensity) for v in rgb)
    if mode=='bones':
        for i in range(16):
            x=(i*w/8+beat*9)%w; length=m*(.10+.10*(.5+.5*math.sin(beat*.8+i))); top=i%2==0; y=0 if top else h; y2=y+length*(1 if top else -1)
            pygame.draw.line(s,c((117,130,172)),(x,y),(x,y2),max(3,int(m*.014)))
            for dx in (-3,3): pygame.draw.circle(s,c((145,155,194)),(int(x+dx),int(y2)),4)
        heart(s,cx,cy,m*.09,c((176,47,70)))
    elif mode in ('stars','snow'):
        for i in range(40):
            x=(rng.random()*w+math.sin(t*.4+i)*16)%w; y=(rng.random()*h+t*(12+i%4*5)*(1 if mode=='snow' else -1))%h
            r=2+(i%3)+int((1-phase)*2)
            col=c((125,158,192) if mode=='snow' else (174,130,74))
            pygame.draw.line(s,col,(x-r,y),(x+r,y),1); pygame.draw.line(s,col,(x,y-r),(x,y+r),1)
        if mode=='stars': heart(s,cx,cy,m*(.12+.035*(1-phase)),c((190,119,100)))
    elif mode=='web':
        for i in range(9):
            a=i*math.tau/9+shift+beat*.015; pygame.draw.line(s,c((106,65,128)),(cx,cy),(cx+w*math.cos(a),cy+w*math.sin(a)),1)
        for j in range(1,9):
            r=m*j/12*(.96+.04*phase); pts=[(cx+r*math.cos(i*math.tau/9+shift+beat*.015),cy+r*math.sin(i*math.tau/9+shift+beat*.015)) for i in range(9)]; pygame.draw.polygon(s,c((110,63,125)),pts,1)
    elif mode in ('fire','water','spears','stage'):
        for i in range(18):
            x=(i*w/17+math.sin(t+i)*12)%w; y=h*(.2+.65*((i*.19+beat*.025)%1)); r=m*(.025+.018*(1-phase))
            if mode=='fire': pygame.draw.polygon(s,c((158,62,28)),[(x-r,y+r),(x,y-r*2),(x+r,y+r)],1)
            elif mode=='water': pygame.draw.circle(s,c((57,124,158)),(int(x),int((y-t*9)%h)),int(r),1)
            elif mode=='spears': pygame.draw.polygon(s,c((62,144,170)),[(x-r,y+r),(x+r,y-r),(x+r*.5,y+r*.2)],1)
            else: pygame.draw.lines(s,c((145,86,155)),False,[(x-r*2,h),(x,y),(x+r*2,h)],1)
    else:
        for i in range(7):
            a=i*math.tau/7+shift+beat*.08; r=m*(.25+.03*math.sin(beat*.4+i)); heart(s,cx+r*math.cos(a),cy+r*math.sin(a),m*.035,c((130+i*5,55+i*9,105)))
