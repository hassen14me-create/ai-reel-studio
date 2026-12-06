```python
import json, math, os, subprocess, sys, time, numpy as np, skia, argparse
from PIL import Image, ImageFilter

a = argparse.ArgumentParser(); a.add_argument("--job", default="job.json")
args = a.parse_args(); job = json.load(open(args.job))
paths = job["photos"]; fonts_dir = job["fonts_dir"]; OUT = job["out"]; EVENTS = job["events"]
W, H, FPS = job["size"][0], job["size"][1], job["fps"]; DUR = job["duration"]; BEAT = 60.0 / job["bpm"]

INK = 0xFF1F1A17; PAPRIKA = 0xFFC9401B; SAFFRON = 0xFFF4A62A; CREAM = 0xFFFFF2DE; ESPRESSO = 0xFF160F0A

ELL = {"top": dict(cx=565.04, cy=1011.38, a=447.71, b=427.0, th=math.radians(-156.34)),
       "scene": dict(cx=580.84, cy=998.54, a=476.19, b=445.29, th=math.radians(-169.93)),
       "side": dict(cx=564.54, cy=986.20, a=471.15, b=427.13, th=math.radians(-172.26))}

T0, T1, T2, T3 = 0.0, 4.2, 8.4, 12.6
T_HOOK, T_DROP, T_HEAD, T_SUB = 0.0, 0.6, 1.8, 3.0
T_SIDE_LABEL, T_SCENE_LABEL, T_MID_LABEL = 5.4, 9.0, 6.6
T_CTA = 13.2

def clamp01(x): return max(0.0, min(1.0, x))
def prog(t, a, b): return clamp01((t-a)/(b-a)) if b!=a else 1.0
def lerp(a,b,p): return a+(b-a)*p
def e_out3(p): return 1-(1-p)**3
def e_in2(p): return p*p
def e_io(p): return p*p*(3-2*p)
def e_expo(p): return 1.0 if p>=1 else 1-2**(-10*p)
def e_back(p, s=1.9): p-=1; return 1+(s+1)*p**3+s*p**2
def Tm(x,y): return np.array([[1,0,x],[0,1,y],[0,0,1]],float)
def Sm(x,y=None): y=x if y is None else y; return np.array([[x,0,0],[0,y,0],[0,0,1]],float)
def Rm(rad): c,s=math.cos(rad),math.sin(rad); return np.array([[c,-s,0],[s,c,0],[0,0,1]],float)
def mat(m): return skia.Matrix.MakeAll(*[float(v) for v in m.flatten()])
def zoom_of(M): return math.sqrt(abs(M[0,0]*M[1,1]-M[0,1]*M[1,0]))
def cam(fx,fy,z,sx=W/2,sy=H/2,rot_deg=0.0): return Tm(sx,sy)@Rm(math.radians(rot_deg))@Sm(z)@Tm(-fx,-fy)
def spin(e,deg): return Tm(e["cx"],e["cy"])@Rm(e["th"])@Sm(e["a"],e["b"])@Rm(math.radians(deg))@Sm(1/e["a"],1/e["b"])@Rm(-e["th"])@Tm(-e["cx"],-e["cy"])
def about(x,y,k): return Tm(x,y)@Sm(k)@Tm(-x,-y)

LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
PAD1, PAD2 = 330, 100

def grade(rgb):
    lum = rgb @ np.array([0.2126,0.7152,0.0722],np.float32)
    warm = np.clip((rgb[...,0]-rgb[...,2])*4.0,0,1)
    k=(1+0.24*warm)[...,None]
    out=lum[...,None]+(rgb-lum[...,None])*k
    out=np.clip(out,0,1)
    s=out*out*(3-2*out)
    out=out*0.78+s*0.22
    out[...,0]*=1.012; out[...,2]*=0.988
    return np.clip(out,0,1)

def ell_r(e,xx,yy):
    dx,dy=xx-e["cx"],yy-e["cy"]
    c,s=math.cos(e["th"]),math.sin(e["th"])
    u,v=dx*c+dy*s,-dx*s+dy*c
    return np.sqrt((u/e["a"])**2+(v/e["b"])**2)

def to_n32(rgb,alpha=None):
    h,w,_=rgb.shape
    out=np.empty((h,w,4),np.uint8)
    if alpha is None:
        v=np.clip(rgb*255+0.5,0,255).astype(np.uint8)
        out[...,3]=255
    else:
        v=np.clip(rgb*alpha[...,None]*255+0.5,0,255).astype(np.uint8)
        out[...,3]=np.clip(alpha*255+0.5,0,255).astype(np.uint8)
    out[...,0],out[...,1],out[...,2]=v[...,2],v[...,1],v[...,0]
    return skia.Image.fromarray(out,colorType=skia.kBGRA_8888_ColorType,alphaType=skia.kPremul_AlphaType,copy=True)

def mirror_pad(rgb,pad): return np.pad(rgb,((pad,pad),(pad,pad),(0,0)),mode="reflect")

class Photo:
    def __init__(self,name,path):
        im=Image.open(path).convert("RGB")
        self.w,self.h=im.size
        self.e=ELL[name]
        self.R=math.sqrt(self.e["a"]*self.e["b"])
        small=im.filter(ImageFilter.UnsharpMask(radius=1.5,percent=55,threshold=2))
        self.rgb=grade(np.asarray(small).astype(np.float32)/255)
        self.img1=to_n32(mirror_pad(self.rgb,PAD1))
        big=im.resize((self.w*2,self.h*2),Image.LANCZOS)
        big=big.filter(ImageFilter.UnsharpMask(radius=2.8,percent=75,threshold=2))
        self.rgb2=grade(np.asarray(big).astype(np.float32)/255)
        self.img2=to_n32(mirror_pad(self.rgb2,2*PAD2))
    def cut(self,k,inset=2.2,feather=1.6):
        e,rgb=self.e,(self.rgb if k==1 else self.rgb2)
        x0,x1=int((e["cx"]-e["a"]-6)*k),int((e["cx"]+e["a"]+7)*k)
        y0,y1=int((e["cy"]-e["a"]-6)*k),int((e["cy"]+e["a"]+7)*k)
        x0,y0,x1,y1=max(0,x0),max(0,y0),min(self.w*k,x1),min(self.h*k,y1)
        yy,xx=np.mgrid[y0:y1,x0:x1].astype(np.float32)
        d=(1-ell_r(e,(xx+0.5)/k-0.5,(yy+0.5)/k-0.5))*self.R
        alpha=np.clip((d-inset)/feather+0.5,0,1)
        return to_n32(rgb[y0:y1,x0:x1],alpha),x0,y0

_FONTS=None
def fonts():
    global _FONTS
    if _FONTS is None:
        prov=skia.textlayout.TypefaceFontProvider()
        for fam,fn in (("Lalezar","Lalezar-Regular.ttf"),("Ruqaa","ArefRuqaa-Bold.ttf"),("Tajawal","Tajawal-ExtraBold.ttf"),("Cairo","Cairo-Variable.ttf")):
            prov.registerTypeface(skia.Typeface.MakeFromFile(os.path.join(fonts_dir,fn)),fam)
        fc=skia.textlayout.FontCollection()
        fc.setDefaultFontManager(prov)
        _FONTS=fc
    return _FONTS

class Sprite:
    SS=1.25
    def __init__(self,runs,fam,size):
        tl=skia.textlayout
        ps=tl.ParagraphStyle()
        ps.setTextAlign(tl.TextAlign.kLeft)
        b=tl.ParagraphBuilder.make(ps,fonts(),skia.Unicode())
        for text,color in runs:
            ts=tl.TextStyle()
            ts.setFontFamilies([fam])
            ts.setFontSize(size*self.SS)
            ts.setColor(color)
            b.pushStyle(ts)
            b.addText(text)
            b.pop()
        p=b.Build()
        p.layout(4000)
        pad=30
        sw,sh=int(p.LongestLine+2*pad+2),int(p.Height+2*pad+2)
        surf=skia.Surface(sw,sh)
        c=surf.getCanvas()
        c.clear(0)
        p.paint(c,pad,pad)
        arr=surf.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)
        ys,xs=np.nonzero(arr[...,3]>8)
        box=skia.IRect.MakeLTRB(int(xs.min())-2,int(ys.min())-2,int(xs.max())+3,int(ys.max())+3)
        self.img=surf.makeImageSnapshot(box)
        self.w,self.h=self.img.width()/self.SS,self.img.height()/self.SS
    def draw(self,c,cx,cy,scale=1.0,alpha=1.0,rot=0.0):
        if alpha<=0.003 or scale<=0.003: return
        p=skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.Save()
        c.translate(cx,cy)
        if rot: c.rotate(rot)
        k=scale/self.SS
        c.scale(k,k)
        c.drawImage(self.img,-self.img.width()/2,-self.img.height()/2,LINEAR,p)
        c.Restore()

def make_pill(text,fam,size,txtcol,bgcol,pad_x,pad_y):
    sp=Sprite([(text,txtcol)],fam,size)
    k=sp.SS
    w,h=(sp.w+2*pad_x)*k,(sp.h+2*pad_y)*k
    m=44*k
    def paint(c):
        rr=skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(m,m,w,h),h/2,h/2)
        sh=skia.Paint(AntiAlias=True,Color=0x59000000)
        sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle,13*k))
        c.Save(); c.translate(-5*k,10*k); c.drawRRect(rr,sh); c.Restore()
        c.drawRRect(rr,skia.Paint(AntiAlias=True,Color=bgcol))
        c.drawImage(sp.img,m+w/2-sp.img.width()/2,m+h/2-sp.img.height()/2+2*k)
    surf=skia.Surface(int(w+2*m),int(h+2*m))
    c=surf.getCanvas(); c.clear(0); paint(c)
    out=Sprite.__new__(Sprite)
    out.img=surf.makeImageSnapshot()
    out.w,out.h=out.img.width()/k,out.img.height()/k
    return out

class Film:
    def __init__(self):
        self.top=Photo("top",paths["top"])
        self.scene=Photo("scene",paths["scene"])
        self.side=Photo("side",paths["side"])
        self.cut1,self.cut2=self.top.cut(1),self.top.cut(2)
        self.t_hook=Sprite([("جوعان؟",INK)],"Lalezar",260)
        self.t_head=Sprite([("دجاج مشوي",INK)],"Lalezar",170)
        self.t_sub=Sprite([("بالأرز",PAPRIKA)],"Cairo",52)
        self.t_side=Sprite([("شوف القرمشة",CREAM)],"Cairo",48)
        self.t_mid=Sprite([("بطاطا وبازلايا",CREAM)],"Cairo",48)
        self.t_scene=Sprite([("ريحة لا تُنسى",CREAM)],"Cairo",48)
        self.t_name=Sprite([("مطعم الواحة",CREAM)],"Ruqaa",170)
        self.t_cta=make_pill("اطلب هسه","Tajawal",64,ESPRESSO,SAFFRON,56,26)
        self.t_now=Sprite([("التوصيل سريع!",CREAM)],"Cairo",52)
        def end_bg(c):
            c.drawColor(ESPRESSO)
            glow=skia.Paint()
            glow.setShader(skia.GradientShader.MakeRadial(center=(W/2,1100),radius=900,colors=[skia.Color(178,94,30,120),skia.Color(60,24,8,0)],positions=[0.0,1.0]))
            c.drawPaint(glow)
        surf=skia.Surface(W,H); c=surf.getCanvas(); c.clear(0); end_bg(c)
        self.end_bg=surf.makeImageSnapshot()
        rng=np.random.default_rng(7)
        yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
        d=np.sqrt(((xx-W/2)/(W*0.82))**2+((yy-H*0.52)/(H*0.66))**2)
        vig=np.clip((d-0.55)/0.75,0,1)**1.7*0.18
        self.grain=[]
        for _ in range(3):
            n=rng.standard_normal((H,W)).astype(np.float32)
            for ax in (0,1): n=0.25*np.roll(n,1,ax)+0.5*n+0.25*np.roll(n,-1,ax)
            n*=0.04; a=1-(1-vig)*(1-np.abs(n))
            o=np.empty((H,W,4),np.uint8)
            o[...,0]=o[...,1]=o[...,2]=np.clip(np.maximum(n,0)*255+0.5,0,255).astype(np.uint8)
            o[...,3]=np.clip(a*255+0.5,0,255).astype(np.uint8)
            self.grain.append(skia.Image.fromarray(o,colorType=skia.kBGRA_8888_ColorType,alphaType=skia.kPremul_AlphaType,copy=True))
        self.ev_text=[]
        self.ev_changes=[]
    def photo(self,c,ph,M,alpha=1.0):
        p=skia.Paint(); p.setAlphaf(clamp01(alpha))
        c.Save()
        if zoom_of(M)>1.02:
            c.concat(mat(M@Sm(0.5)))
            c.drawImage(ph.img2,-2*PAD2,-2*PAD2,LINEAR,p)
        else:
            c.concat(mat(M))
            c.drawImage(ph.img1,-PAD1,-PAD1,LINEAR,p)
        c.Restore()
    def tray(self,c,M,deg=0.0,alpha=1.0):
        p=skia.Paint(); p.setAlphaf(clamp01(alpha))
        big=zoom_of(M)>1.02
        img,x0,y0=self.cut2 if big else self.cut1
        c.Save()
        c.concat(mat(M@spin(self.top.e,deg)@Sm(0.5 if big else 1.0)))
        c.drawImage(img,x0,y0,LINEAR,p)
        c.Restore()
    def finish(self,c,f):
        c.drawImage(self.grain[f%len(self.grain)],0,0)
    def add_text(self,words,cx,cy,sw,sh,start,end):
        x=int(round(cx-sw/2)); y=int(round(cy-sh/2)); w=int(round(sw)); h=int(round(sh))
        self.ev_text.append({"words":words,"x":x,"y":y,"width":w,"height":h,"start":start,"end":end})
    def scene_a(self,c,t):
        ph=self.top; e=ph.e
        p=prog(t,T0,T1)
        z=lerp(1.0,1.35,p)
        M=cam(e["cx"],e["cy"],z,W/2,H/2)
        self.photo(c,ph,M)
        if t>=T_DROP:
            k=e_back(prog(t,T_DROP,T_DROP+0.3),2.0)
            s=lerp(0.3,1.0,k)
            a=prog(t,T_DROP,T_DROP+0.08)
            Mt=M@about(e["cx"],e["cy"],s)
            self.tray(c,Mt,0,a)
        if t<T_DROP+0.3:
            k=e_back(prog(t,T0,0.3),2.2)
            a=1-prog(t,T_DROP,T_DROP+0.2)
            sc=lerp(0.6,1.0,k)
            cx,cy=W/2,340
            self.t_hook.draw(c,cx,cy,scale=sc,alpha=a)
            self.add_text("جوعان؟",cx,cy,self.t_hook.w*sc,self.t_hook.h*sc,T0,T_DROP+0.3)
        if t>=T_HEAD:
            k=e_expo(prog(t,T_HEAD,T_HEAD+0.5))
            a=1-prog(t,T1-0.3,T1)
            sc=k
            cx,cy=W/2,280+60*(1-k)
            self.t_head.draw(c,cx,cy,scale=sc,alpha=a)
            self.add_text("دجاج مشوي",cx,cy,self.t_head.w*sc,self.t_head.h*sc,T_HEAD,T1)
        if t>=T_SUB:
            k=e_expo(prog(t,T_SUB,T_SUB+0.5))
            a=1-prog(t,T1-0.3,T1)
            sc=k
            cx,cy=W/2,400+30*(1-k)
            self.t_sub.draw(c,cx,cy,scale=sc,alpha=a)
            self.add_text("بالأرز",cx,cy,self.t_sub.w*sc,self.t_sub.h*sc,T_SUB,T1)
    def scene_b(self,c,t):
        ph=self.side; e=ph.e
        p=prog(t,T1,T2)
        z=lerp(1.5,1.8,p)
        fx=lerp(e["cx"],e["cx"]-30,p)
        fy=lerp(e["cy"],e["cy"]+20,p)
        M=cam(fx,fy,z,W/2,H/2)
        self.photo(c,ph,M)
        self.tray(c,M,0,1.0)
        if t>=T_SIDE_LABEL:
            k=e_back(prog(t,T_SIDE_LABEL,T_SIDE_LABEL+0.3),1.8)
            a=1-prog(t,T2-0.3,T2)
            sc=0.85*k
            cx,cy=W/2,340
            self.t_side.draw(c,cx,cy,scale=sc,alpha=a)
            self.add_text("شوف القرمشة",cx,cy,self.t_side.w*sc,self.t_side.h*sc,T_SIDE_LABEL,T2)
        if t>=T_MID_LABEL:
            k=e_back(prog(t,T_MID_LABEL,T_MID_LABEL+0.3),1.8)
            a=1-prog(t,T2-0.3,T2)
            sc=0.85*k
            cx,cy=W/2,440
            self.t_mid.draw(c,cx,cy,scale=sc,alpha=a)
            self.add_text("بطاطا وبازلايا",cx,cy,self.t_mid.w*sc,self.t_mid.h*sc,T_MID_LABEL,T2)
    def scene_c(self,c,t):
        ph=self.scene; e=ph.e
        p=prog(t,T2,T3)
        z=lerp(1.4,1.7,p)
        fx=lerp(e["cx"],e["cx"]+40,p)
        fy=lerp(e["cy"],e["cy"]-30,p)
        M=cam(fx,fy,z,W/2,H/2)
        self.photo(c,ph,M)
        self.tray(c,M,0,1.0)
        if t>=T_SCENE_LABEL:
            k=e_back(prog(t,T_SCENE_LABEL,T_SCENE_LABEL+0.3),1.8)
            a=1-prog(t,T3-0.3,T3)
            sc=0.85*k
            cx,cy=W/2,340
            self.t_scene.draw(c,cx,cy,scale=sc,alpha=a)
            self.add_text("ريحة لا تُنسى",cx,cy,self.t_scene.w*sc,self.t_scene.h*sc,T_SCENE_LABEL,T3)
    def scene_d(self,c,t):
        c.drawImage(self.end_bg,0,0)
        ph=self.top; e=ph.e
        p=prog(t,T3,DUR)
        z=lerp(1.0,1.08,p)
        cy=lerp(1050,1100,p)
        M=cam(e["cx"],e["cy"],z,W/2,cy)
        deg=8*p
        self.tray(c,M,deg,1.0)
        if t>=T3:
            k=e_expo(prog(t,T3,T3+0.5))
            sc=k
            cx,cy=W/2,320+40*(1-k)
            self.t_name.draw(c,cx,cy,scale=sc,alpha=k)
            self.add_text("مطعم الواحة",cx,cy,self.t_name.w*sc,self.t_name.h*sc,T3,DUR)
            if k>0.5:
                ln=min(1.0,prog(t,T3+0.3,T3+0.7)*2.5)
                lp=skia.Paint(AntiAlias=True,Color=SAFFRON,StrokeWidth=4,Style=skia.Paint.kStroke_Style,StrokeCap=skia.Paint.kRound_Cap)
                y=420
                c.drawLine(W/2-200*ln,y,W/2+200*ln,y,lp)
        if t>=T_CTA:
            k=e_back(prog(t,T_CTA,T_CTA+0.4),2.4)
            pulse=1+0.06*(math.sin(t*8)>0)
            sc=k*pulse
            cx,cy=W/2,540
            self.t_cta.draw(c,cx,cy,scale=sc,alpha=1.0)
            self.add_text("اطلب هسه",cx,cy,self.t_cta.w*sc,self.t_cta.h*sc,T_CTA,DUR)
        if t>=T_CTA+0.6:
            k=e_expo(prog(t,T_CTA+0.6,T_CTA+1.0))
            sc=k
            cx,cy=W/2,640
            self.t_now.draw(c,cx,cy,scale=sc,alpha=k)
            self.add_text("التوصيل سريع!",cx,cy,self.t_now.w*sc,self.t_now.h*sc,T_CTA+0.6,DUR)
    def draw(self,c,t,f):
        fade=0.3
        if t<T1-fade:
            self.scene_a(c,t)
        elif t<T1:
            a=prog(t,T1-fade,T1)
            self.scene_a(c,t)
            c.drawRect(skia.Rect.MakeLTRB(0,0,W,H),skia.Paint(Color=0xFF000000,BlendMode=skia.BlendMode.kSrcOver))
            c.SaveLayer(skia.Paint(Alphaf=a))
            self.scene_b(c,t)
            c.Restore()
        elif t<T2-fade:
            self.scene_b(c,t)
        elif t<T2:
            a=prog(t,T2-fade,T2)
            self.scene_b(c,t)
            c.drawRect(skia.Rect.MakeLTRB(0,0,W,H),skia.Paint(Color=0xFF000000,BlendMode=skia.BlendMode.kSrcOver))
            c.SaveLayer(skia.Paint(Alphaf=a))
            self.scene_c(c,t)
            c.Restore()
        elif t<T3:
            self.scene_c(c,t)
        else:
            self.scene_d(c,t)
        self.finish(c,f)
    def build_events(self):
        seen=set(); out=[]
        for e in self.ev_text:
            k=(e["words"],round(e["start"],3))
            if k not in seen: seen.add(k); out.append(e)
        return out

SR=48000; N=int(SR*DUR)

def tt(sec): return np.arange(int(sec*SR))/SR
def band(x,lo,hi):
    X=np.fft.rfft(x); f=np.fft.rfftfreq(len(x),1/SR)
    m=1/np.sqrt(1+(lo/np.maximum(f,1e-3))**6)/np.sqrt(1+(f/hi)**6)
    return np.fft.irfft(X*m,len(x))
def noise(sec,lo,hi): y=band(np.random.randn(int(sec*SR)),lo,hi); return y/(np.abs(y).max()+1e-9)
def attack(x,ms=3.0):
    n=min(len(x),int(SR*ms/1000)); x=x.copy(); x[:n]*=np.linspace(0,1,n); return x

def dum():
    t=tt(0.4); f=56+74*np.exp(-t/0.035)
    s=np.sin(2*np.pi*np.cumsum(f)/SR)*np.exp(-t/0.14)
    click=noise(0.4,700,4500)*np.exp(-t/0.005)*0.35
    return attack(s+click,1.0)

def tek(g=1.0):
    t=tt(0.16)
    s=noise(0.16,2400,9000)*np.exp(-t/0.020)*0.8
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
    t=tt(sec)
    s=np.sin(2*np.pi*f*t)+0.42*np.sin(4*np.pi*f*t)*np.exp(-t/0.2)+0.16*np.sin(6*np.pi*f*t)*np.exp(-t/0.1)
    return attack(s*np.exp(-t/0.30),5.0)

def string(f,sec,bright=0.45,decay=1.5):
    n=int(round(SR/f)); x=np.random.uniform(-1,1,n)
    for _ in range(1+int(4*(1-bright))): x=0.5*(x+np.roll(x,1))
    x-=x.mean(); x/=np.abs(x).max(); g=10**(-3*(n/SR)/decay)
    periods=int(sec*SR/n)+2; out=np.empty(periods*n)
    for k in range(periods):
        out[k*n:(k+1)*n]=x; x=g*(0.5*x+0.5*np.roll(x,1))
    return out[:int(sec*SR)]

def oud(f,sec=1.1,bright=0.45):
    a=string(f,sec,bright); b=string(f,sec,bright*0.9)
    idx=np.arange(len(b))*1.0022; b=np.interp(idx,np.arange(len(b)),b,right=0.0)
    s=a+0.85*b; S=np.fft.rfft(s); fr=np.fft.rfftfreq(len(s),1/SR)
    body=(1+0.9*np.exp(-((fr-260)/150)**2)+0.5*np.exp(-((fr-520)/220)**2))/np.sqrt(1+(fr/4200)**4)
    s=np.fft.irfft(S*body,len(s)); t=tt(sec)[:len(s)]
    s*=np.minimum(1.0,(sec-t)/0.03); return attack(s/np.abs(s).max(),1.5)

def bell(f=1174.66):
    t=tt(1.6)
    s=np.sin(2*np.pi*f*t+1.6*np.exp(-t/0.25)*np.sin(2*np.pi*f*1.41*t))*np.exp(-t/0.45)
    s+=0.4*np.sin(2*np.pi*f*2.0*t)*np.exp(-t/0.2); return attack(s,2.0)

def whoosh(sec,up=True,lo=(300,1400),hi=(1400,7000)):
    t=tt(sec); p=t/sec; env=np.sin(np.pi*np.clip(p,0,1))**2
    a,b=noise(sec,*lo),noise(sec,*hi); mix=p if up else 1-p
    return (a*(1-mix)+b*mix*0.8)*env

def riser(sec):
    t=tt(sec); p=t/sec; f=380*(4.2**p)
    s=0.25*np.sin(2*np.pi*np.cumsum(f)/SR)*p**2
    s+=noise(sec,2500,12000)*p**2.5*0.9; return s

def build_music():
    mix=np.zeros((N,2))
    def add(sig,t0,gain=1.0,pan=0.0):
        i0=int(round(t0*SR))
        if i0>=N or i0<0: return
        seg=sig[:N-i0]; a=(pan+1)*math.pi/4
        mix[i0:i0+len(seg),0]+=seg*gain*math.cos(a)
        mix[i0:i0+len(seg),1]+=seg*gain*math.sin(a)
    D,T,K,SH,CL=dum(),tek(),kick(),shaker(),clap()
    b=lambda beats: beats*BEAT
    for bar in range(5):
        bs=b(bar*4)
        add(D,bs,0.9); add(D,bs+b(2),0.85)
        add(T,bs+b(0.5),0.45,-0.25); add(T,bs+b(1.5),0.40,-0.25); add(T,bs+b(3),0.40,-0.25)
        add(tek(0.6),bs+b(2.5),0.32,0.25); add(tek(0.6),bs+b(3.5),0.28,0.25)
        for i in range(16):
            add(SH,bs+b(i*0.25),0.12 if i%2==0 else 0.07,0.45)
        if bar>=1:
            add(CL,bs+b(1),0.24,0.1); add(CL,bs+b(3),0.22,0.1)
        add(K,bs,0.75)
        add(bass(65.41),bs,0.50); add(bass(65.41),bs+b(2),0.44)
    notes=[(0,"D4",1),(1,"F#4",0.5),(1.5,"G4",0.5),(2,"A4",1),(3,"G4",0.5),(3.5,"F#4",0.5),
           (4,"Eb4",1),(5,"F#4",0.5),(5.5,"Eb4",0.5),(6,"D4",1.5),(7.5,"A3",0.5),
           (8,"A4",0.5),(8.5,"Bb4",0.5),(9,"A4",1),(10,"G4",0.5),(10.5,"F#4",0.5),(11,"Eb4",0.5),(11.5,"F#4",0.5)]
    for beat,note,dur in notes:
        add(oud(NOTE.get(note,293.66),max(0.5,dur*BEAT+0.55)),b(beat),0.46 if beat==int(beat) else 0.40,-0.1)
    add(whoosh(0.3),b(4)-0.1,0.35)
    add(whoosh(0.25,up=False),b(8)-0.08,0.30,-0.3)
    for i,tm in enumerate([b(9),b(9.5),b(10)]):
        add(whoosh(0.2,up=i%2==0),tm,0.25,0.4 if i%2==0 else -0.4)
    add(riser(1.0),b(11),0.28)
    add(bell(),b(14),0.18,0.2)
    add(bell(1760),b(14)+0.08,0.08,-0.2)
    add(whoosh(0.4,up=False,lo=(90,500),hi=(500,3000)),b(12.6)-0.05,0.40)
    for ch in range(2):
        X=np.fft.rfft(mix[:,ch]); f=np.fft.rfftfreq(N,1/SR)
        mix[:,ch]=np.fft.irfft(X/np.sqrt(1+(28/np.maximum(f,1e-3))**8),N)
    mix=np.tanh(mix*1.15)/np.tanh(1.15)
    tfade=np.arange(N)/SR
    mix*=np.clip((DUR-tfade)/0.12,0,1)[:,None]
    peak=np.abs(mix).max()
    if peak>0: mix*=0.70/peak
    return mix

NOTE={"A1":55.0,"C2":65.41,"D2":73.42,"A2":110.0,"D3":146.83,"A3":220.0,"C4":261.63,"D4":293.66,"Eb4":311.13,"F#4":369.99,"G4":392.0,"A4":440.0,"Bb4":466.16,"C5":523.25,"D5":587.33}

INFO=skia.ImageInfo.Make(W,H,skia.kBGRA_8888_ColorType,skia.kPremul_AlphaType)

def main():
    t0=time.time()
    film=Film()
    print("music...",flush=True)
    music=build_music()
    wav="temp_music.wav"
    import wave
    with wave.open(wav,"wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(music,-1,1)*32767).astype("<i2").tobytes())
    print(f"setup {time.time()-t0:.1f}s",flush=True)
    n=int(round(DUR*FPS))
    buf=np.zeros((H,W,4),np.uint8)
    surf=skia.Surface(W,H)
    cmd=["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","bgra","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-i",wav,"-c:v","libx264","-preset","slow","-crf","19","-pix_fmt","yuv420p","-vf","scale=out_color_matrix=bt709:out_range=tv","-colorspace","bt709","-color_primaries","bt709","-color_trc","bt709","-c:a","aac","-b:a","192k","-t",f"{DUR}","-movflags","+faststart",OUT]
    ff=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    t1=time.time()
    for f in range(n):
        t=f/FPS
        c=surf.getCanvas(); c.clear(0xFF000000)
        film.draw(c,t,f)
        surf.readPixels(INFO,buf,W*4,0,0)
        ff.stdin.write(buf.tobytes())
        if f%60==0: print(f"frame {f}/{n} {time.time()-t1:.0f}s",flush=True)
    ff.stdin.close(); code=ff.wait()
    print(f"render {time.time()-t1:.1f}s total {time.time()-t0:.1f}s",flush=True)
    ev={"text":film.build_events(),"changes":[{"time":T1,"kind":"shot","what":"side view"},{"time":T_SIDE_LABEL,"kind":"text","what":"side label"},{"time":T_MID_LABEL,"kind":"text","what":"mid label"},{"time":T2,"kind":"shot","what":"scene view"},{"time":T_SCENE_LABEL,"kind":"text","what":"scene label"},{"time":T3,"kind":"shot","what":"end card"},{"time":T_CTA,"kind":"text","what":"cta"}],"cuts":[],"end_card":T3}
    with open(EVENTS,"w",encoding="utf-8") as f: json.dump(ev,f,ensure_ascii=False)
    try: os.remove(wav)
    except: pass
    sys.exit(code)

if __name__=="__main__":
    main()
```