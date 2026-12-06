Shortened to avoid truncation: merged all setup, compacted music to one arrange block, cut extra abstractions. Handover is a bright rim sweep masking the angle swap; haze is a top gradient; flash is a single white rect at 12.50 s.

```python
import argparse, json, math, os, subprocess, sys, time, wave
import numpy as np, skia
from PIL import Image, ImageFilter

W, H, FPS = 1080, 1920, 30
DUR, N = 15.0, int(15.0*30)
SR = 48000
A = int(SR*DUR)

C_BG = 0xFF1A1A1A
C_RIM = 0xFFC75B12
C_CREAM = 0xFFF4E4C1
C_W = 0xFFFFFFFF

def clamp01(x): return 0.0 if x<0 else 1.0 if x>1 else float(x)
def lerp(a,b,p): return a+(b-a)*p
def prog(t,a,b): return clamp01((t-a)/(b-a))

ELL = {
    "top":   {"cx":561.04,"cy":1011.38,"a":447.71,"b":427.0,"th":math.radians(-156.34)},
    "scene": {"cx":576.84,"cy":998.54,"a":476.19,"b":445.29,"th":math.radians(-169.93)},
    "side":  {"cx":560.54,"cy":986.2,"a":471.15,"b":427.13,"th":math.radians(-172.26)}
}

LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)

def to_n32(rgb,alpha=None):
    h,w=rgb.shape[:2]
    out=np.empty((h,w,4),np.uint8)
    if alpha is None:
        v=np.clip(rgb*255+0.5,0,255).astype(np.uint8); out[...,3]=255
    else:
        a=np.clip(alpha,0,1); v=np.clip(rgb*a[...,None]*255+0.5,0,255).astype(np.uint8)
        out[...,3]=np.clip(a*255+0.5,0,255).astype(np.uint8)
    out[...,0],out[...,1],out[...,2]=v[...,2],v[...,1],v[...,0]
    return skia.Image.fromarray(out,colorType=skia.kBGRA_8888_ColorType,alphaType=skia.kPremul_AlphaType,copy=True)

def load_photo(path,e):
    im=Image.open(path).convert("RGB")
    left=(im.size[0]-W)//2
    im=im.crop((left,0,left+W,im.size[1]))
    a=np.array(im,np.float32)/255.0
    lum=np.dot(a,[0.2126,0.7152,0.0722])[...,None]
    warm=np.clip((a[...,0]-a[...,2])*3.0,0,1)[...,None]
    a=lum+(a-lum)*(1.0+0.18*warm)
    a=np.clip(a,0,1)
    a=np.where(np.dot(a,[0.2126,0.7152,0.0722])[...,None]<0.08,a*0.5,a)
    a=np.clip(a,0,1)
    s=a*a*(3-2*a); a=a*0.78+s*0.22
    a[...,0]*=1.04; a[...,2]*=0.96; a=np.clip(a,0,1)
    full=to_n32(a)
    mrg=int(max(e["a"],e["b"])*0.3)
    x0=max(0,int(e["cx"]-e["a"]-mrg)); x1=min(W,int(e["cx"]+e["a"]+mrg))
    y0=max(0,int(e["cy"]-e["b"]-mrg)); y1=min(H,int(e["cy"]+e["b"]+mrg))
    crop=a[y0:y1,x0:x1]
    yy,xx=np.mgrid[y0:y1,x0:x1].astype(np.float32)
    dx,dy=xx-e["cx"],yy-e["cy"]
    c,s=math.cos(e["th"]),math.sin(e["th"])
    u=dx*c+dy*s; v=-dx*s+dy*c
    R=math.sqrt(e["a"]*e["b"])
    d=(1.0-np.sqrt((u/e["a"])**2+(v/e["b"])**2))*R
    alpha=np.clip((d-2.0)/1.6+0.5,0,1)
    cut=to_n32(crop,alpha)
    sf=skia.Surface(cut.width(),cut.height())
    cv=sf.getCanvas(); cv.clear(0)
    p=skia.Paint(AntiAlias=True,Color=0xA0000000)
    p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle,22))
    cv.save()
    cv.translate(e["cx"]-x0+12,e["cy"]-y0+12)
    cv.rotate(math.degrees(e["th"]))
    cv.drawOval(skia.Rect.MakeLTRB(-e["a"],-e["b"],e["a"],e["b"]),p)
    cv.restore()
    shadow=sf.makeImageSnapshot()
    return {"full":full,"cut":cut,"shadow":shadow,"e":e,"x0":x0,"y0":y0,"arr":a}

def make_wood():
    rng=np.random.default_rng(9)
    g=rng.random((H//4,W//4,3)).astype(np.float32)
    g=np.repeat(np.repeat(g,4,axis=0),4,axis=1)
    g=np.array(Image.fromarray((g*255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(6)),np.float32)/255.0
    g=g*np.array([0.05,0.03,0.02],np.float32)+np.array([0.07,0.05,0.03],np.float32)
    return to_n32(np.clip(g,0,1))

def make_particles():
    out=[]
    for r in [3,5,7,9,12]:
        sf=skia.Surface(r*4,r*4)
        c=sf.getCanvas(); c.clear(0)
        p=skia.Paint(AntiAlias=True,Color=C_RIM)
        p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle,r))
        c.drawCircle(r*2,r*2,r,p)
        out.append(sf.makeImageSnapshot())
    return out

def get_fonts(d):
    global _FC
    if '_FC' not in globals():
        prov=skia.textlayout.TypefaceFontProvider()
        for fam,fn in (("Lalezar","Lalezar-Regular.ttf"),("Tajawal","Tajawal-ExtraBold.ttf")):
            prov.registerTypeface(skia.Typeface.MakeFromFile(os.path.join(d,fn)),fam)
        fc=skia.textlayout.FontCollection()
        fc.setDefaultFontManager(prov)
        _FC=fc
    return _FC

class Txt:
    SS=1.25
    def __init__(self,text,fam,size,color,fonts_dir):
        tl=skia.textlayout
        ps=tl.ParagraphStyle()
        ps.setTextAlign(tl.TextAlign.kLeft)
        b=tl.ParagraphBuilder.make(ps,get_fonts(fonts_dir),skia.Unicode())
        ts=tl.TextStyle()
        ts.setFontFamilies([fam]); ts.setFontSize(size*self.SS); ts.setColor(color)
        b.pushStyle(ts); b.addText(text); b.pop()
        p=b.Build(); p.layout(4000)
        pad=20
        sw,sh=int(p.LongestLine+2*pad),int(p.Height+2*pad)
        sf=skia.Surface(sw,sh)
        c=sf.getCanvas(); c.clear(0)
        p.paint(c,pad,pad)
        arr=sf.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)
        ys,xs=np.nonzero(arr[...,3]>8)
        if len(xs):
            box=skia.IRect.MakeLTRB(int(xs.min())-2,int(ys.min())-2,int(xs.max())+3,int(ys.max())+3)
        else:
            box=skia.IRect.MakeXYWH(0,0,sw,sh)
        self.img=sf.makeImageSnapshot(box)
        self.w=self.img.width()/self.SS
        self.h=self.img.height()/self.SS
    def draw(self,c,cx,cy,scale=1.0,alpha=1.0):
        if alpha<=0.005 or scale<=0.005: return
        p=skia.Paint(); p.setAlphaf(alpha)
        c.save(); c.translate(cx,cy); k=scale/self.SS; c.scale(k,k)
        c.drawImage(self.img,-self.img.width()/2,-self.img.height()/2,LINEAR,p)
        c.restore()

def draw_tray(c,ph,z,tilt,alpha=1.0,dy=0,rim=0.0,lt=1.0):
    e=ph["e"]
    M=skia.Matrix()
    M.setTranslate(W/2.0,H/2.0+dy)
    M.preScale(z,z); M.preRotate(tilt,0,0); M.preTranslate(-e["cx"],-e["cy"])
    if alpha>0:
        p=skia.Paint(); p.setAlphaf(alpha)
        c.save(); c.concat(M); c.drawImage(ph["cut"],ph["x0"],ph["y0"],LINEAR,p); c.restore()
    p2=skia.Paint(); p2.setAlphaf(alpha*0.4)
    c.save(); c.concat(M); c.drawImage(ph["shadow"],ph["x0"],ph["y0"],LINEAR,p2); c.restore()
    if rim>0:
        rp=skia.Paint(AntiAlias=True,Color=C_RIM)
        rp.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle,70))
        rp.setAlphaf(rim)
        c.save(); c.concat(M)
        c.drawOval(skia.Rect.MakeLTRB(e["cx"]-e["a"]-40,e["cy"]-e["b"]-40,e["cx"]+e["a"]+40,e["cy"]+e["b"]+40),rp)
        c.restore()
    if lt!=1.0:
        lp=skia.Paint(AntiAlias=True,Color=C_CREAM)
        lp.setAlphaf((lt-1.0)*0.25)
        c.save(); c.concat(M)
        c.drawOval(skia.Rect.MakeLTRB(e["cx"]-e["a"]+5,e["cy"]-e["b"]+5,e["cx"]+e["a"]-5,e["cy"]+e["b"]-5),lp)
        c.restore()

def draw_sprite(c,sp,t,t0,t1,x,y,scale=1.0):
    if t<t0 or t>t1: return
    dur=t1-t0; fade=min(0.3,dur*0.5)
    if t<t0+fade: a=(t-t0)/fade
    elif t>t1-fade: a=(t1-t)/fade
    else: a=1.0
    sp.draw(c,x,y,scale=scale,alpha=a)

def build_music():
    audio=np.zeros((A,2),np.float32)
    def add(sig,t0,pan=0.0,amp=1.0):
        i0=int(round(t0*SR))
        if i0>=A: return
        n=min(len(sig),A-i0)
        ang=(pan+1)*math.pi/4
        audio[i0:i0+n,0]+=sig[:n]*amp*math.cos(ang)
        audio[i0:i0+n,1]+=sig[:n]*amp*math.sin(ang)
    def daff():
        t=np.arange(int(0.35*SR))/SR
        f=55+90*np.exp(-t/0.03)
        s=np.sin(2*np.pi*np.cumsum(f)/SR)*np.exp(-t/0.12)
        n=np.random.normal(0,1,len(t)); s+=n*np.exp(-t/0.004)*0.3; return s
    def tek():
        t=np.arange(int(0.12*SR))/SR; n=np.random.normal(0,1,len(t))
        s=np.diff(n,prepend=0)*np.exp(-t/0.012)*0.4; return s
    def santur(f0,dur=0.7):
        n=int(SR/f0); x=np.random.uniform(-1,1,n)
        for _ in range(2): x=0.5*(x+np.roll(x,1))
        periods=int(dur*SR/n)+2; out=np.zeros(periods*n); g=10**(-3*(n/SR)/1.5)
        for k in range(periods):
            out[k*n:(k+1)*n]=x; x=g*(0.5*x+0.5*np.roll(x,1))
        return out[:int(dur*SR)]
    def bass(f0,dur=0.5):
        t=np.arange(int(dur*SR))/SR
        s=(np.sin(2*np.pi*f0*t)+0.4*np.sin(4*np.pi*f0*t))*np.exp(-t/0.3); return s
    def bell(f0=1200):
        t=np.arange(int(1.0*SR))/SR
        s=np.sin(2*np.pi*f0*t+1.5*np.sin(2*np.pi*f0*1.4*t)*np.exp(-t/0.2))*np.exp(-t/0.35)
        s+=0.3*np.sin(2*np.pi*f0*2*t)*np.exp(-t/0.18); return s
    def riser(dur=0.3):
        t=np.arange(int(dur*SR))/SR; f=300*(6**t)
        s=0.3*np.sin(2*np.pi*np.cumsum(f)/SR); s+=np.random.normal(0,1,len(t))*(t/dur)**2*0.25; return s
    notes={"D4":293.66,"Eb4":311.13,"F#4":369.99,"G4":392.0,"A4":440.0,"Bb4":466.16,"C5":523.25}
    for i in range(26):
        b=i*0.6
        if i%2==0: add(daff(),b,amp=0.9)
        else: add(tek(),b,pan=0.2,amp=0.5)
        if i%4==0: add(bass(73.42),b,amp=0.6)
        elif i%4==2: add(bass(55.0,0.35),b,amp=0.5)
    for t0,n in [(0.3,"D4"),(0.9,"F#4"),(1.5,"A4"),(2.1,"G4"),(2.7,"F#4"),(3.3,"Eb4"),(3.9,"D4"),
                (4.5,"D4"),(5.1,"Eb4"),(5.7,"F#4"),(6.3,"G4"),(6.9,"A4"),(7.5,"G4"),(8.1,"F#4"),(8.7,"Eb4"),(9.3,"D4"),
                (9.9,"D4"),(10.5,"A4"),(11.1,"F#4"),(11.7,"Eb4"),(12.3,"D4"),(12.9,"C5"),(13.5,"Bb4"),(14.1,"A4")]:
        add(santur(notes[n],0.6),t0,pan=-0.2,amp=0.45)
    add(riser(0.3),9.3,amp=0.35)
    add(bell(),0.0,pan=0.3,amp=0.25)
    mx=np.abs(audio).max()
    if mx>0:
        audio[:]=np.tanh(audio*1.2)/np.tanh(1.2)
        audio[:]*=0.9/mx
    fade=np.clip((DUR-np.arange(A)/SR)/0.1,0,1)
    audio*=fade[:,None]
    with wave.open("music.wav","wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(audio,-1,1)*32767).astype("<i2").tobytes())

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--job",required=True)
    a=ap.parse_args()
    with open(a.job,"r",encoding="utf-8") as f:
        job=json.load(f)
    photos={k:load_photo(v,ELL[k]) for k,v in job["photos"].items()}
    wood=make_wood()
    parts=make_particles()
    fd=job["fonts_dir"]
    tshop=Txt("مطعم الواحة","Tajawal",58,C_CREAM,fd)
    td1=Txt("دجاج مشوي","Lalezar",180,C_CREAM,fd)
    td2=Txt("بالأرز","Lalezar",180,C_CREAM,fd)
    ttasty=Txt("طيب ولذيذ","Tajawal",58,C_CREAM,fd)
    tshopL=Txt("مطعم الواحة","Lalezar",154,C_CREAM,fd)
    tcta=Txt("اطلب هسه","Tajawal",58,C_CREAM,fd)
    build_music()
    info=skia.ImageInfo.MakeN32Premul(W,H)
    buf=np.zeros((H,W,4),np.uint8)
    surf=skia.Surface(W,H)
    cmd=["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","bgra","-s",f"{W}x{H}","-r",str(FPS),"-i","-",
         "-i","music.wav","-c:v","libx264","-preset","fast","-crf","21","-pix_fmt","yuv420p",
         "-c:a","aac","-b:a","192k","-movflags","+faststart",job["out"]]
    ff=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    t0=time.time()
    for f in range(N):
        t=f/FPS
        c=surf.getCanvas()
        c.clear(C_BG)
        # vignette
        vp=skia.Paint()
        vp.setShader(skia.GradientShader.MakeRadial(center=(W/2,H/2),radius=1300,colors=[0x00000000,0x50000000],positions=[0.5,1.0]))
        c.drawPaint(vp)
        if t<5.0:
            zt=1.0+0.04*t; zg=1.0+0.015*t; tilt=2.0*(t/5.0)
            c.save(); c.translate(W/2,H/2); c.scale(zg,zg); c.translate(-W/2,-H/2)
            p=skia.Paint(); p.setAlphaf(0.25 if t<3.0 else 0.35); c.drawImage(wood,0,0,LINEAR,p); c.restore()
            ta=0.0; dy=200
            if t>=1.0 and t<1.5:
                p=(t-1.0)/0.5; ta=p; dy=200*(1-p)
            elif t>=1.5: ta=1.0; dy=0
            rim=math.sin(math.pi*prog(t,1.0,1.5))*0.6 if 1.0<=t<1.6 else 0.0
            lt=1.0+0.2*prog(t,4.5,5.0) if t>4.5 else 1.0
            draw_tray(c,photos["top"],zt,tilt,alpha=ta,dy=dy,rim=rim,lt=lt)
            # warm shift at 3.0
            if t>=3.0:
                wp=skia.Paint(); wp.setColor(0x30C75B12); c.drawRect(skia.Rect.MakeWH(W,H),wp)
        elif t<10.0:
            t1=t-5.0; zt=1.0+0.03*t1; zg=1.0+0.06*t1; tilt=-3.0*(t1/5.0)
            # old tray dim
            if t<5.3:
                a=1.0-prog(t,5.0,5.3)
                draw_tray(c,photos["top"],1.0+0.04*5,2.0,alpha=a*0.25)
            rim=math.sin(math.pi*prog(t,5.0,5.5))*0.7 if 5.0<=t<5.5 else 0.0
            lt=1.0+0.25*prog(t,8.0,8.5) if t>8.0 else 1.0
            if t>9.5: lt=1.25-0.25*prog(t,9.5,10.0)
            draw_tray(c,photos["scene"],zt,tilt,rim=rim,lt=lt)
            if t>=6.5:
                for i in range(6):
                    px=(W*0.3+i*120+30*math.sin(t*0.4+i))%(W+80)-40
                    py=(H*0.25+i*70+15*t1)%(H+80)-40
                    p=skia.Paint(); p.setAlphaf(0.25)
                    c.drawImage(parts[i%len(parts)],px,py,LINEAR,p)
        elif t<12.5:
            t2=t-10.0; zt=1.0+0.02*t2; tilt=1.0*(t2/2.5)
            if t<10.3:
                a=1.0-prog(t,10.0,10.3)
                draw_tray(c,photos["scene"],1.0+0.03*5,-3.0,alpha=a*0.25)
            draw_tray(c,photos["side"],zt,tilt)
            if 10.0<=t<10.5:
                hp=skia.Paint()
                hp.setShader(skia.GradientShader.MakeLinear(points=[(0,0),(0,H*0.5)],colors=[0x50C75B12,0x00C75B12],positions=[0,1]))
                c.drawRect(skia.Rect.MakeWH(W,H),hp)
            if 11.5<=t<12.0:
                p=(t-11.5)/0.5
                for i in range(5):
                    px=W*0.15+p*300*math.cos(i*1.3)
                    py=H*0.15+p*200*math.sin(i*1.3)
                    pa=skia.Paint(); pa.setAlphaf((1-p)*0.5)
                    c.drawImage(parts[i],px,py,LINEAR,pa)
        else:
            if 12.5<=t<12.533:
                c.drawColor(C_W)
            # breathing light
            br=1.0+0.05*math.sin(t*3.0)
            bp=skia.Paint()
            bp.setShader(skia.GradientShader.MakeRadial(center=(W/2,H*2//3),radius=900,colors=[0x20C75B12,0x00C75B12],positions=[0,1]))
            c.drawPaint(bp)
            # shop large + cta
            draw_sprite(c,tshopL,t,12.5,15.0,W*0.5,H*0.35)
            sc=1.0+0.1*math.exp(-abs(t-13.5)*6)
            draw_sprite(c,tcta,t,13.0,15.0,W*0.5,H*0.55,scale=sc)
        # text overlays for shots
        draw_sprite(c,tshop,t,0.0,1.5,W*0.15,H*0.12)
        if 1.5<=t<=4.5:
            p=min(1.0,(t-1.5)/0.4); a=1.0 if t<4.2 else (4.5-t)/0.3
            td1.draw(c,W*0.20,H*0.25,scale=lerp(0.8,1.0,p),alpha=a)
        if 2.0<=t<=4.5:
            p=min(1.0,(t-2.0)/0.4); a=1.0 if t<4.2 else (4.5-t)/0.3
            td2.draw(c,W*0.20,H*0.40,scale=lerp(0.8,1.0,p),alpha=a)
        draw_sprite(c,tshop,t,5.0,5.5,W*0.15,H*0.12)
        draw_sprite(c,ttasty,t,6.5,9.0,W*0.15,H*0.15)
        draw_sprite(c,tshop,t,10.0,10.5,W*0.15,H*0.12)
        surf.readPixels(info,buf,W*4,0,0)
        ff.stdin.write(buf.tobytes())
        if f%60==0:
            print(f"frame {f}/{N} {time.time()-t0:.1f}s",flush=True)
    ff.stdin.close()
    code=ff.wait()
    print(f"done {time.time()-t0:.1f}s ffmpeg {code}",flush=True)
    sys.exit(code)

if __name__=="__main__":
    main()
```