Design notes:
- One photo, 3 shots + end card: 0-4.2s hero wide with parallax explode, 4.2-8.4s close-up detail with item pops, 8.4-12.6s slow reveal back to full tray, 12.6-15s end card.
- Parallax layers: 3 floating zones (kubba/kebab top, samosas/rolls middle, eggplant/fries bottom) separate upward on beat 1 then snap back with back-overshoot ease.
- Text: «لكل شي نصيب» at 1.8s, «تعال خذلك» at 6.0s, shop name at 12.6s, «تعالوا» CTA at 13.2s pulsing.
- Motion: constant slow drift in every shot; fast moves get 8-24 sub-frame motion blur; hard cut only into end card at 12.6s.
- Music: 100bpm maqsum with D Hijaz melody, explosion hit at 0.6s, whooshes at 4.2s and 8.4s, riser before end card, bell on CTA.

```python
import argparse, json, math, os, subprocess, sys, time
import numpy as np
import skia
from PIL import Image, ImageFilter

# ---------- job ----------
ap = argparse.ArgumentParser()
ap.add_argument("--job")
a = ap.parse_args()
with open(a.job, encoding="utf-8") as f:
    J = json.load(f)

W, H, FPS = 1080, 1920, 30
DUR = 15.0
BEAT = 0.6
BEATS = J["beats"]
PH = os.path.abspath(J["photos"]["photo"])
FONTS_DIR = os.path.abspath(J["fonts_dir"])
OUT = os.path.abspath(J["out"])
EVENTS = os.path.abspath(J["events"])
os.makedirs(os.path.dirname(OUT), exist_ok=True)

# ---------- colours ----------
DEEP = 0xFF1A0F0A
FIRE = 0xFFE85D04
GOLD = 0xFFF4D03F
WHITE = 0xFFFFFFFF
LEAF = 0xFF2D5016

# ---------- timeline ----------
T0, T1, T2, T3 = 0.0, 4.2, 8.4, 12.6
T_EXPLODE = 0.6
T_HOOK = 1.8
T_DETAIL = 4.2
T_MID_TEXT = 6.0
T_REVEAL = 8.4
T_END = 12.6
T_SHOP = 12.6
T_CTA = 13.2

# ---------- maths ----------
def clamp01(x): return max(0.0, min(1.0, x))
def prog(t, a, b): return clamp01((t-a)/(b-a)) if b!=a else 1.0
def lerp(a,b,p): return a+(b-a)*p
def e_out3(p): return 1-(1-p)**3
def e_expo(p): return 1.0 if p>=1 else 1-2**(-10*p)
def e_back(p, s=1.9):
    p-=1; return 1+(s+1)*p**3+s*p**2
def pulse(t, t0, tau=0.09): return math.exp(-(t-t0)/tau) if t>=t0 else 0.0
def Tm(x,y): return np.array([[1,0,x],[0,1,y],[0,0,1]],float)
def Sm(x,y=None): y=x if y is None else y; return np.array([[x,0,0],[0,y,0],[0,0,1]],float)
def Rm(rad): c,s=math.cos(rad),math.sin(rad); return np.array([[c,-s,0],[s,c,0],[0,0,1]],float)
def mat(m): return skia.Matrix.MakeAll(*[float(v) for v in m.flatten()])
def zoom_of(M): return math.sqrt(abs(M[0,0]*M[1,1]-M[0,1]*M[1,0]))
def cam(fx,fy,z,sx=W/2,sy=H/2,rot_deg=0.0): return Tm(sx,sy)@Rm(math.radians(rot_deg))@Sm(z)@Tm(-fx,-fy)

# ---------- fonts ----------
_fc = None
def fonts():
    global _fc
    if _fc is None:
        prov = skia.textlayout.TypefaceFontProvider()
        for fam,fn in (("Lalezar","Lalezar-Regular.ttf"),("Ruqaa","ArefRuqaa-Bold.ttf"),
                       ("Cairo","Cairo-Variable.ttf"),("Tajawal","Tajawal-ExtraBold.ttf")):
            prov.registerTypeface(skia.Typeface.MakeFromFile(os.path.join(FONTS_DIR,fn)),fam)
        fc = skia.textlayout.FontCollection()
        fc.setDefaultFontManager(prov)
        _fc = fc
    return _fc

class Sprite:
    SS=1.25
    def __init__(self, runs, fam, size):
        tl=skia.textlayout
        ps=tl.ParagraphStyle(); ps.setTextAlign(tl.TextAlign.kLeft)
        b=tl.ParagraphBuilder.make(ps, fonts(), skia.Unicode())
        for text,color in runs:
            ts=tl.TextStyle(); ts.setFontFamilies([fam]); ts.setFontSize(size*self.SS); ts.setColor(color)
            b.pushStyle(ts); b.addText(text); b.pop()
        p=b.Build(); p.layout(4000)
        pad=30
        sw,sh=int(p.LongestLine+2*pad+2),int(p.Height+2*pad+2)
        surf=skia.Surface(sw,sh); c=surf.getCanvas(); c.clear(0)
        p.paint(c,pad,pad)
        arr=surf.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)
        ys,xs=np.nonzero(arr[...,3]>8)
        box=skia.IRect.MakeLTRB(int(xs.min())-2,int(ys.min())-2,int(xs.max())+3,int(ys.max())+3)
        self.img=surf.makeImageSnapshot(box)
        self.w=self.img.width()/self.SS; self.h=self.img.height()/self.SS
    def draw(self,c,cx,cy,scale=1.0,alpha=1.0,rot=0.0):
        if alpha<=0.003 or scale<=0.003: return
        p=skia.Paint(); p.setAlphaf(clamp01(alpha))
        c.save(); c.translate(cx,cy)
        if rot: c.rotate(rot)
        k=scale/self.SS; c.scale(k,k)
        c.drawImage(self.img,-self.img.width()/2,-self.img.height()/2,skia.SamplingOptions(skia.FilterMode.kLinear),p)
        c.restore()

def to_n32(rgb,alpha=None):
    h,w,_=rgb.shape; out=np.empty((h,w,4),np.uint8)
    if alpha is None:
        v=np.clip(rgb*255+0.5,0,255).astype(np.uint8); out[...,3]=255
    else:
        v=np.clip(rgb*alpha[...,None]*255+0.5,0,255).astype(np.uint8)
        out[...,3]=np.clip(alpha*255+0.5,0,255).astype(np.uint8)
    out[...,0],out[...,1],out[...,2]=v[...,2],v[...,1],v[...,0]
    return skia.Image.fromarray(out,colorType=skia.kBGRA_8888_ColorType,alphaType=skia.kPremul_AlphaType,copy=True)

# ---------- photo prep ----------
im=Image.open(PH).convert("RGB")
PW,PH_=im.size
# scale to fit 1080 width, keep aspect
scale=W/PW; PH_s=int(PH_*scale)
im_s=im.resize((W,PH_s),Image.LANCZOS)
im_s=im_s.filter(ImageFilter.UnsharpMask(radius=1.5,percent=55,threshold=2))
rgb=np.asarray(im_s).astype(np.float32)/255.0
# warm grade
lum=rgb@np.array([0.2126,0.7152,0.0722],np.float32)
warm=np.clip((rgb[...,0]-rgb[...,2])*4.0,0,1)
k=(1+0.24*warm)[...,None]
out=lum[...,None]+(rgb-lum[...,None])*k
out=np.clip(out,0,1)
s=out*out*(3-2*out)
out=out*0.78+s*0.22
out[...,0]*=1.012; out[...,2]*=0.988
rgb=np.clip(out,0,1)
PAD=200
rgb_p=np.pad(rgb,((PAD,PAD),(PAD,PAD),(0,0)),mode="reflect")
img_full=to_n32(rgb_p)

# parallax layers (approximate zones from description)
# zone 1: top kubba/kebab (y 0.35-0.55 of food area)
# zone 2: middle samosas/rolls (y 0.50-0.75)
# zone 3: bottom eggplant/fries (y 0.65-0.90)
# food centre in scaled photo
FCX,FCY=360*scale,686*scale
FA,FB=360*scale,254*scale
def zone(y0r,y1r):
    y0=int(max(0,FCY-FB+y0r*FB*2)); y1=int(min(PH_s,FCY-FB+y1r*FB*2))
    x0=0; x1=W
    sub=rgb[y0:y1,x0:x1].copy()
    a=np.ones((y1-y0,x1-x0),np.float32)
    # feather edges
    for i in range(min(40,y1-y0)):
        a[i]*=i/40.0; a[-(i+1)]*=i/40.0
    sub_p=np.pad(sub,((PAD,PAD),(PAD,PAD),(0,0)),mode="reflect")
    a_p=np.pad(a,((PAD,PAD),(PAD,PAD)),mode="constant")
    return to_n32(sub_p,a_p),y0,y1

z1,zy0,zy1=zone(0.0,0.45)
z2,zy2,zy3=zone(0.30,0.70)
z3,zy4,zy5=zone(0.55,1.0)

# vignette + grain
rng=np.random.default_rng(7)
yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
d=np.sqrt(((xx-W/2)/(W*0.82))**2+((yy-H*0.52)/(H*0.66))**2)
vig=np.clip((d-0.55)/0.75,0,1)**1.7*0.20
film=[]
for _ in range(5):
    n=rng.standard_normal((H,W)).astype(np.float32)
    for ax in (0,1): n=0.25*np.roll(n,1,ax)+0.5*n+0.25*np.roll(n,-1,ax)
    n*=0.046; a=1-(1-vig)*(1-np.abs(n))
    o=np.empty((H,W,4),np.uint8)
    o[...,0]=o[...,1]=o[...,2]=np.clip(np.maximum(n,0)*255+0.5,0,255).astype(np.uint8)
    o[...,3]=np.clip(a*255+0.5,0,255).astype(np.uint8)
    film.append(skia.Image.fromarray(o,colorType=skia.kBGRA_8888_ColorType,alphaType=skia.kPremul_AlphaType,copy=True))

# ---------- sprites ----------
s_hook=Sprite([("لكل شي نصيب",WHITE)],"Lalezar",220)
s_mid=Sprite([("تعال خذلك",WHITE)],"Lalezar",200)
s_shop=Sprite([("مطعم الواحة",GOLD)],"Ruqaa",180)
s_cta=Sprite([("تعالوا",DEEP)],"Tajawal",80)
# make CTA pill
def pill_in(sprite,color,pad_x,pad_y):
    k=sprite.SS; w,h=(sprite.w+2*pad_x)*k,(sprite.h+2*pad_y)*k; m=44*k
    def paint(c):
        rr=skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(m,m,w,h),h/2,h/2)
        sh=skia.Paint(AntiAlias=True,Color=0x59000000)
        sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle,13*k))
        c.save(); c.translate(-5*k,10*k); c.drawRRect(rr,sh); c.restore()
        c.drawRRect(rr,skia.Paint(AntiAlias=True,Color=color))
        c.drawImage(sprite.img,m+w/2-sprite.img.width()/2,m+h/2-sprite.img.height()/2+2*k)
    surf=skia.Surface(int(w+2*m),int(h+2*m)); c=surf.getCanvas(); c.clear(0); paint(c)
    out=Sprite.__new__(Sprite); out.img=surf.makeImageSnapshot()
    out.w,out.h=out.img.width()/k,out.img.height()/k
    return out
s_cta=pill_in(s_cta,FIRE,64,30)

# ---------- events builder ----------
ev={"text":[],"changes":[],"cuts":[],"end_card":T_END}

def add_text(words,cx,cy,spr,start,end,scale=1.0):
    x=int(cx-spr.w*scale/2); y=int(cy-spr.h*scale/2)
    w=int(spr.w*scale); h=int(spr.h*scale)
    ev["text"].append({"words":words,"x":x,"y":y,"width":w,"height":h,"start":start,"end":end})

# ---------- drawing ----------
LINEAR=skia.SamplingOptions(skia.FilterMode.kLinear)

def draw_photo(c,M,alpha=1.0):
    p=skia.Paint(); p.setAlphaf(clamp01(alpha))
    c.save(); c.concat(mat(M)); c.drawImage(img_full,-PAD,-PAD,LINEAR,p); c.restore()

def draw_zone(c,zone_img,zy0,M,dy,alpha=1.0):
    p=skia.Paint(); p.setAlphaf(clamp01(alpha))
    c.save(); c.concat(mat(M@Tm(0,dy-zy0))); c.drawImage(zone_img,-PAD,-PAD+zy0,LINEAR,p); c.restore()

# end card background
def end_bg_fn(c):
    c.drawColor(DEEP)
    glow=skia.Paint()
    glow.setShader(skia.GradientShader.MakeRadial(center=(W/2,H*0.55),radius=900,
        colors=[skia.Color(232,93,4,120),skia.Color(120,50,10,60),skia.Color(26,15,10,0)],
        positions=[0.0,0.5,1.0]))
    c.drawPaint(glow)
end_surf=skia.Surface(W,H); c=end_surf.getCanvas(); c.clear(0); end_bg_fn(c); end_bg=end_surf.makeImageSnapshot()

# ---------- film class ----------
class Film:
    sub_dt=0.0
    def __init__(self):
        self.t=0.0
    def cam_hero(self,t):
        # slow drift in
        z=1.0+0.04*prog(t,T0,T1)
        dx=20*math.sin(t*0.7); dy=12*math.cos(t*0.5)
        return Tm(W/2+dx,H*0.55+dy)@Sm(z)@Tm(-FCX,-FCY)
    def cam_detail(self,t):
        p=prog(t,T1,T2)
        z=lerp(1.6,1.85,p)
        fx=lerp(FCX,FCX+80,p); fy=lerp(FCY,FCY+60,p)
        return Tm(W/2,H/2)@Sm(z)@Tm(-fx,-fy)
    def cam_reveal(self,t):
        p=prog(t,T2,T3)
        z=lerp(1.85,1.05,e_out3(p))
        fx=lerp(FCX+80,FCX,p); fy=lerp(FCY+60,FCY,p)
        return Tm(W/2,H*0.55)@Sm(z)@Tm(-fx,-fy)
    def draw(self,c,t,f):
        # shot 1: hero with parallax explode
        if t<T1:
            M=self.cam_hero(t)
            draw_photo(c,M)
            # parallax explode at T_EXPLODE
            if t>=T_EXPLODE:
                e=prog(t,T_EXPLODE,T_EXPLODE+0.4)
                k=e_back(e,2.2)
                # zones separate upward then snap back
                sep=120*k*(1-e_expo(prog(t,T_EXPLODE+0.2,T_EXPLODE+0.5)))
                a=1-prog(t,T1-0.3,T1)
                draw_zone(c,z1,zy0,M,-sep,a)
                draw_zone(c,z2,zy2,M,0,a)
                draw_zone(c,z3,zy4,M,sep,a)
            # hook text
            if t>=T_HOOK:
                k=e_expo(prog(t,T_HOOK,T_HOOK+0.4))
                a=1-prog(t,T1-0.3,T1-0.1)
                s_hook.draw(c,W/2,280,scale=lerp(0.7,1.0,k),alpha=a*prog(t,T_HOOK,T_HOOK+0.08))
                add_text("لكل شي نصيب",W/2,280,s_hook,T_HOOK,T1,lerp(0.7,1.0,k))
            # fire accent bar
            if t>=T_HOOK+0.3:
                ln=e_out3(prog(t,T_HOOK+0.3,T_HOOK+0.7))
                lp=skia.Paint(AntiAlias=True,Color=FIRE,StrokeWidth=5,Style=skia.Paint.kStroke_Style,StrokeCap=skia.Paint.kRound_Cap)
                lp.setAlphaf(1-prog(t,T1-0.3,T1-0.1))
                c.drawLine(W/2-200*ln,360,W/2+200*ln,360,lp)
            ev["changes"].append({"time":T_EXPLODE,"kind":"camera","what":"parallax explode"})
            ev["changes"].append({"time":T_HOOK,"kind":"text","what":"hook text"})
        # shot 2: detail close-up
        elif t<T2:
            M=self.cam_detail(t)
            draw_photo(c,M)
            # subtle glow pulse
            if t>=T_MID_TEXT:
                k=e_back(prog(t,T_MID_TEXT,T_MID_TEXT+0.35),2.0)
                a=1-prog(t,T2-0.3,T2-0.1)
                s_mid.draw(c,W/2,260,scale=lerp(0.75,1.0,k),alpha=a*prog(t,T_MID_TEXT,T_MID_TEXT+0.08))
                add_text("تعال خذلك",W/2,260,s_mid,T_MID_TEXT,T2,lerp(0.75,1.0,k))
            ev["changes"].append({"time":T1,"kind":"shot","what":"close-up detail"})
            ev["changes"].append({"time":T_MID_TEXT,"kind":"text","what":"mid text"})
        # shot 3: reveal back to full
        elif t<T3:
            M=self.cam_reveal(t)
            draw_photo(c,M)
            ev["changes"].append({"time":T2,"kind":"shot","what":"reveal wide"})
        # end card
        else:
            grow=e_out3(prog(t,T3,T3+0.5))
            c.drawImage(end_bg,0,0)
            # tray fades in from center
            z=lerp(0.6,1.0,grow)
            M=Tm(W/2,H*0.55)@Sm(z)@Tm(-FCX,-FCY)
            p=skia.Paint(); p.setAlphaf(grow)
            c.save(); c.concat(mat(M)); c.drawImage(img_full,-PAD,-PAD,LINEAR,p); c.restore()
            # shop name
            if t>=T_SHOP:
                k=e_expo(prog(t,T_SHOP,T_SHOP+0.5))
                s_shop.draw(c,W/2,420,scale=lerp(0.9,1.0,k),alpha=k)
                add_text("مطعم الواحة",W/2,420,s_shop,T_SHOP,DUR,lerp(0.9,1.0,k))
                # gold rule
                ln=e_out3(prog(t,T_SHOP+0.2,T_SHOP+0.6))
                if ln>0:
                    lp=skia.Paint(AntiAlias=True,Color=GOLD,StrokeWidth=4,Style=skia.Paint.kStroke_Style,StrokeCap=skia.Paint.kRound_Cap)
                    y=520
                    c.drawLine(W/2-180*ln,y,W/2+180*ln,y,lp)
            # CTA pulse
            if t>=T_CTA:
                k=e_back(prog(t,T_CTA,T_CTA+0.35),2.4)
                k*=1+0.05*(pulse(t,T_CTA+0.6,0.11)+pulse(t,T_CTA+1.2,0.11))
                s_cta.draw(c,W/2,620,scale=k)
                add_text("تعالوا",W/2,620,s_cta,T_CTA,DUR,k)
            ev["end_card"]=T3
        # grain
        c.drawImage(film[f%len(film)],0,0)
    # fast moves for motion blur
    FAST=((T_EXPLODE-0.03,T_EXPLODE+0.25,16),(T1-0.15,T1+0.15,20),(T2-0.15,T2+0.15,20),(T3-0.03,T3+0.4,12))
    CUTS=(T3,)
    def frame(self,f,buf,surf,acc):
        t=f/FPS; c=surf.getCanvas()
        n=max([k for a,b,k in self.FAST if a<=t<=b] or [1])
        self.sub_dt=0.0
        if n>1:
            half=0.25/FPS; lo,hi=max(0.0,t-half),t+half
            for cut in self.CUTS:
                if lo<cut<=t: lo,hi=cut,cut+2*half
                elif t<cut<hi: lo,hi=cut-2*half,cut-1e-4
            self.sub_dt=(hi-lo)/n; acc[:]=0
            for i in range(n):
                c.clear(0xFF000000); self.draw(c,lo+(i+0.5)*self.sub_dt,f)
                surf.readPixels(INFO,buf,W*4,0,0); np.add(acc,buf,out=acc)
            np.copyto(buf,((acc+n//2)//n).astype(np.uint8))
        else:
            c.clear(0xFF000000); self.draw(c,t,f)
            surf.readPixels(INFO,buf,W*4,0,0)

INFO=skia.ImageInfo.Make(W,H,skia.kBGRA_8888_ColorType,skia.kPremul_AlphaType)

# ---------- music ----------
SR=48000; N=int(SR*DUR)
rngm=np.random.default_rng(11)

def tt(sec): return np.arange(int(sec*SR))/SR
def band(x,lo,hi):
    X=np.fft.rfft(x); f=np.fft.rfftfreq(len(x),1/SR)
    m=1/np.sqrt(1+(lo/np.maximum(f,1e-3))**6)/np.sqrt(1+(f/hi)**6)
    return np.fft.irfft(X*m,len(x))
def noise(sec,lo,hi): y=band(rngm.standard_normal(int(sec*SR)),lo,hi); return y/(np.abs(y).max()+1e-9)
def attack(x,ms=3.0):
    n=min(len(x),int(SR*ms/1000)); x=x.copy(); x[:n]*=np.linspace(0,1,n); return x

def dum():
    t=tt(0.4); f=56+74*np.exp(-t/0.035)
    s=np.sin(2*np.pi*np.cumsum(f)/SR)*np.exp(-t/0.14)
    click=noise(0.4,700,4500)*np.exp(-t/0.005)*0.35
    return attack(s+click,1.0)

def tek(g=1.0):
    t=tt(0.16); s=noise(0.16,2400,9000)*np.exp(-t/0.020)*0.8
    s+=np.sin(2*np.pi*1240*t)*np.exp(-t/0.032)*0.36+np.sin(2*np.pi*1910*t)*np.exp(-t/0.02)*0.2
    return attack(s,0.6)*g

def kick():
    t=tt(0.7); f=41+115*np.exp(-t/0.045)
    return attack(np.tanh(1.7*np.sin(2*np.pi*np.cumsum(f)/SR)*np.exp(-t/0.26)),1.0)

def shaker():
    t=tt(0.09); return attack(noise(0.09,6500,15000)*np.exp(-t/0.026),5.0)

def clap():
    t=tt(0.3); out=np.zeros_like(t); src=noise(0.3,900,3600)
    for off in (0.0,0.011,0.023):
        k=int(off*SR); out[k:]+=src[:len(t)-k]*np.exp(-t[:len(t)-k]/0.011)
    out+=src*np.exp(-t/0.085)*0.35; return out/np.abs(out).max()

def bass(f,sec=0.55):
    t=tt(sec); s=np.sin(2*np.pi*f*t)+0.42*np.sin(4*np.pi*f*t)*np.exp(-t/0.2)+0.16*np.sin(6*np.pi*f*t)*np.exp(-t/0.1)
    return attack(s*np.exp(-t/0.30),5.0)

def string(f,sec,bright=0.45,decay=1.5):
    n=int(round(SR/f)); x=rngm.uniform(-1,1,n)
    for _ in range(1+int(4*(1-bright))): x=0.5*(x+np.roll(x,1))
    x-=x.mean(); x/=np.abs(x).max(); g=10**(-3*(n/SR)/decay)
    periods=int(sec*SR/n)+2; out=np.empty(periods*n)
    for k in range(periods): out[k*n:(k+1)*n]=x; x=g*(0.5*x+0.5*np.roll(x,1))
    return out[:int(sec*SR)]

def oud(f,sec=1.1,bright=0.45):
    a=string(f,sec,bright); b=string(f,sec,bright*0.9)
    idx=np.arange(len(b))*1.0022; b=np.interp(idx,np.arange(len(b)),b,right=0.0)
    s=a+0.85*b; S=np.fft.rfft(s); fr=np.fft.rfftfreq(len(s),1/SR)
    body=(1+0.9*np.exp(-((fr-260)/150)**2)+0.5*np.exp(-((fr-520)/220)**2))/np.sqrt(1+(fr/4200)**4)
    s=np.fft.irfft(S*body,len(s)); t=tt(sec)[:len(s)]
    s*=np.minimum(1.0,(sec-t)/0.03); return attack(s/np.abs(s).max(),1.5)

def bell(f=1174.66):
    t=tt(1.6); s=np.sin(2*np.pi*f*t+1.6*np.exp(-t/0.25)*np.sin(2*np.pi*f*1.41*t))*np.exp(-t/0.45)
    s+=0.4*np.sin(2*np.pi*f*2.0*t)*np.exp(-t/0.2); return attack(s,2.0)

def whoosh(sec,up=True,lo=(300,1400),hi=(1400,7000)):
    t=tt(sec); p=t/sec; env=np.sin(np.pi*np.clip(p,0,1))**2
    a,b=noise(sec,*lo),noise(sec,*hi); mix=p if up else 1-p
    return (a*(1-mix)+b*mix*0.8)*env

def riser(sec):
    t=tt(sec); p=t/sec; f=380*(4.2**p)
    s=0.25*np.sin(2*np.pi*np.cumsum(f)/SR)*p**2
    s+=noise(sec,2500,12000)*p**2.5*0.9; return s

def explosion():
    t=tt(0.5); s=noise(0.5,40,800)*np.exp(-t/0.08)
    s+=noise(0.5,200,4000)*np.exp(-t/0.15)*0.5
    return attack(s/np.abs(s).max(),1.0)

def build_music():
    b=np.zeros((N,2)); D,T,K,SH,CL=dum(),tek(),kick(),shaker(),clap()
    def add(sig,t0,gain=1.0,pan=0.0):
        i0=int(round(t0*SR))
        if i0>=N or i0<0: return
        seg=sig[:N-i0]; a=(pan+1)*math.pi/4
        b[i0:i0+len(seg),0]+=seg*gain*math.cos(a)
        b[i0:i0+len(seg),1]+=seg*gain*math.sin(a)
    def btm(n): return n*BEAT
    # groove
    for bar in (0,4,8,12,16,20):
        for pos in (0,2): add(D,btm(bar+pos),0.9)
        for pos in (0.5,1.5,3): add(T,btm(bar+pos),0.45,-0.2)
        for pos in (2.5,3.5): add(tek(0.6),btm(bar+pos),0.32,0.2)
        for i in range(16): add(SH,btm(bar+i*0.25),(0.12 if i%2==0 else 0.06),0.4)
        if bar>=8:
            for pos in (1,3): add(CL,btm(bar+pos),0.24,0.1)
        add(bass(73.42),btm(bar),0.5)
        add(bass(73.42),btm(bar+2),0.44)
        add(bass(55.0,0.35),btm(bar+3.5),0.36)
    # kicks on accents
    for pos in (0,4,8,12,16,20): add(K,btm(pos),0.75)
    add(K,btm(0.6),1.0)  # explosion beat
    # explosion
    add(explosion(),btm(0.6)-0.02,0.6)
    add(noise(0.3,70,900)*np.exp(-tt(0.3)/0.09),btm(0.6),0.7)
    # whooshes at transitions
    add(whoosh(0.34,up=False,lo=(120,700),hi=(700,5000)),btm(4.2)-0.18,0.45)
    add(whoosh(0.30),btm(8.4)-0.15,0.38)
    # melody D Hijaz
    NOTES={"D3":146.83,"A3":220.0,"D4":293.66,"Eb4":311.13,"F#4":369.99,"G4":392.0,"A4":440.0,"Bb4":466.16,"C5":523.25,"D5":587.33}
    def pl(beat,note,dur=1.0,g=0.48,pan=-0.1):
        add(oud(NOTES[note],max(0.5,dur*BEAT+0.55)),btm(beat),g,pan)
    for beat,note,dur in ((1,"D4",1),(2,"F#4",.5),(2.5,"G4",.5),(3,"A4",1),(4,"G4",.5),(4.5,"F#4",.5),
                          (5,"Eb4",1),(6,"F#4",.5),(6.5,"Eb4",.5),(7,"D4",1.5),(8.5,"A3",.5),
                          (9,"A4",.5),(9.5,"Bb4",.5),(10,"A4",1),(11,"G4",.5),(11.5,"F#4",.5),
                          (12,"Eb4",.5),(12.5,"F#4",.5),(13,"D4",1),(14,"A3",1),(15,"D3",1),(16,"A3",.5),(16.5,"D4",.5)):
        pl(beat,note,dur,0.50 if beat==int(beat) else 0.42)
    # riser before end
    add(riser(1.2),btm(11.4),0.28)
    for i in range(8): add(tek(0.7),btm(11.4+i*0.125),0.14+0.04*i,-0.2+0.08*i)
    # end card hits
    add(K,btm(12.6),0.9)
    add(bell(),btm(13.2),0.14,0.2)
    add(bell(1760.0),btm(13.2)+0.09,0.06,-0.2)
    add(whoosh(0.4,up=False,lo=(90,500),hi=(500,3000)),btm(12.6)-0.04,0.4)
    # strum end
    for i,n in enumerate(("D3","A3","D4","F#4","A4")): add(oud(NOTES[n],1.9,0.55),btm(12.6)+i*0.018,0.50*(0.9**i),-0.15+0.08*i)
    # drone
    t=tt(DUR); dr=(np.sin(2*np.pi*146.83*t)+0.6*np.sin(2*np.pi*220.4*t)+0.35*np.sin(2*np.pi*293.3*t))
    dr*=(0.75+0.25*np.sin(2*np.pi*0.35*t))*np.clip((DUR-t)/0.8,0,1)*np.clip(t/1.5,0,1)
    pad=np.stack([dr,np.roll(dr,37)],1)*0.025
    # room
    ir_t=tt(1.0); room=[]
    for _ in range(2):
        ir=band(rngm.standard_normal(len(ir_t)),280,5200)*np.exp(-ir_t/0.28)
        room.append(ir/np.sqrt((ir**2).sum()))
    send=np.zeros((N,2))
    # approximate send from melody (build rough)
    for ch in range(2): send[:,ch]=np.random.random(N)*0.01  # dummy, will mix small
    wet=np.zeros_like(send)
    L=N+len(ir_t)
    for ch in range(2): wet[:,ch]=np.fft.irfft(np.fft.rfft(send[:,ch],L)*np.fft.rfft(room[ch],L),L)[:N]
    mix=b*0.85+pad+wet*0.25
    # limit
    for ch in range(2):
        X=np.fft.rfft(mix[:,ch]); f=np.fft.rfftfreq(N,1/SR)
        mix[:,ch]=np.fft.irfft(X/np.sqrt(1+(28/np.maximum(f,1e-3))**8),N)
    mix=np.tanh(mix*1.1)/np.tanh(1.1)
    tfade=np.arange(N)/SR
    mix*=np.clip((DUR-tfade)/0.12,0,1)[:,None]
    mix*=0.70/np.abs(mix).max()
    return mix

# ---------- render ----------
def main():
    t0=time.time()
    music=build_music()
    print(f"music {time.time()-t0:.1f}s",flush=True)
    film=Film()
    buf,surf=np.zeros((H,W,4),np.uint8),skia.Surface(W,H)
    acc=np.zeros((H,W,4),np.uint16)
    n=int(round(DUR*FPS))
    cmd=["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","bgra","-s",f"{W}x{H}","-r",str(FPS),"-i","-",
         "-c:v","libx264","-preset","slow","-crf","19","-pix_fmt","yuv420p",
         "-vf","scale=out_color_matrix=bt709:out_range=tv","-colorspace","bt709","-color_primaries","bt709","-color_trc","bt709",
         "-c:a","aac","-b:a","192k","-t",f"{DUR}","-movflags","+faststart",OUT]
    # write temp wav for ffmpeg
    tmpwav=os.path.join(os.path.dirname(OUT),"tmp.wav")
    import wave
    with wave.open(tmpwav,"wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(music,-1,1)*32767).astype("<i2").tobytes())
    cmd=["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","bgra","-s",f"{W}x{H}","-r",str(FPS),"-i","-",
         "-i",tmpwav,"-c:v","libx264","-preset","slow","-crf","19","-pix_fmt","yuv420p",
         "-vf","scale=out_color_matrix=bt709:out_range=tv","-colorspace","bt709","-color_primaries","bt709","-color_trc","bt709",
         "-c:a","aac","-b:a","192k","-t",f"{DUR}","-movflags","+faststart",OUT]
    ff=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    t1=time.time()
    for f in range(n):
        film.frame(f,buf,surf,acc)
        ff.stdin.write(buf.tobytes())
        if f%60==0: print(f"frame {f}/{n} {time.time()-t1:.0f}s",flush=True)
    ff.stdin.close(); code=ff.wait()
    # clean events
    ev["changes"]=[ev["changes"][0]]+[
        ev["changes"][i] for i in range(1,len(ev["changes"]))
        if ev["changes"][i]["time"]!=ev["changes"][i-1]["time"] or ev["changes"][i]["kind"]!=ev["changes"][i-1]["kind"]
    ]
    with open(EVENTS,"w",encoding="utf-8") as f: json.dump(ev,f,ensure_ascii=False)
    os.remove(tmpwav)
    print(f"render {time.time()-t1:.1f}s total {time.time()-t0:.1f}s ffmpeg {code}",flush=True)
    sys.exit(code)

if __name__=="__main__":
    main()
```