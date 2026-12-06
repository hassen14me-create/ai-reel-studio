 Design notes:
- Dark bg (#1A1A1A) replaces marble for drama; tray snaps in with back-overshoot on beat 0
- 3 shots: 0-4.2s top reveal with zoom, 4.2-8.4s scene glide with dish floating up, 8.4-12.6s side crunch freeze
- Text: "دجاج مشوي" slams at 1.8s, "بالأرز" stamps at 2.4s, "والخير كله" drops at 9.6s, end card 12.6s
- Music: 100bpm dum/tek/shaker groove, D Hijaz melody, riser at 4.2s and 8.4s, bell at 13.2s CTA
- Motion blur only on zoom snaps; camera always drifting; warm grade + vignette + grain every frame

```python
import argparse, json, math, os, subprocess, sys, time
import numpy as np
import skia
from PIL import Image, ImageFilter

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--smoke", action="store_true")
    a = ap.parse_args()
    
    with open(a.job, encoding="utf-8") as f:
        job = json.load(f)
    
    W, H = job["size"]
    FPS = job["fps"]
    DUR = job["duration"]
    BEAT = 60.0 / job["bpm"]
    N = int(round(DUR * FPS))
    PH = job["photos"]
    FD = job["fonts_dir"]
    OUT = job["out"]
    EVT = job["events"]
    SMOKE = job["smoke_times"] if a.smoke else []
    
    # palette
    BG = 0xFF1A1A1A
    ACCENT = 0xFFC75B12
    TEXT = 0xFFF4E4BC
    GLOW = 0xFF4A7C2A
    WHITE = 0xFFFFFFFF
    
    # measured ellipses
    ELL = {
        "top": dict(cx=565.04, cy=1011.38, a=447.71, b=427.0, th=math.radians(-156.34)),
        "scene": dict(cx=580.84, cy=998.54, a=476.19, b=445.29, th=math.radians(-169.93)),
        "side": dict(cx=564.54, cy=986.20, a=471.15, b=427.13, th=math.radians(-172.26)),
    }
    
    # beat grid events (must match job["beats"])
    T0, T1, T2, T3 = 0.0, 4.2, 8.4, 12.6
    T_HOOK = 1.8
    T_RICE = 2.4
    T_GOOD = 9.6
    T_NAME = 12.9
    T_CTA = 13.5
    
    PAD1, PAD2 = 330, 100
    
    def clamp01(x): return max(0.0, min(1.0, x))
    def prog(t, a, b): return clamp01((t-a)/(b-a) if b!=a else 1.0)
    def lerp(a,b,p): return a+(b-a)*p
    def e_expo(p): return 1.0 if p>=1 else 1-2**(-10*p)
    def e_back(p, s=1.9):
        p -= 1
        return 1+(s+1)*p**3+s*p**2
    def e_out3(p): return 1-(1-p)**3
    def e_io(p): return p*p*(3-2*p)
    
    def Tm(x,y): return np.array([[1,0,x],[0,1,y],[0,0,1]],float)
    def Sm(x,y=None):
        y=x if y is None else y
        return np.array([[x,0,0],[0,y,0],[0,0,1]],float)
    def Rm(rad):
        c,s=math.cos(rad),math.sin(rad)
        return np.array([[c,-s,0],[s,c,0],[0,0,1]],float)
    def mat(m): return skia.Matrix.MakeAll(*[float(v) for v in m.flatten()])
    def zoom_of(M): return math.sqrt(abs(M[0,0]*M[1,1]-M[0,1]*M[1,0]))
    
    def cam(fx,fy,z,sx=W/2,sy=H/2,rot_deg=0.0):
        return Tm(sx,sy)@Rm(math.radians(rot_deg))@Sm(z)@Tm(-fx,-fy)
    
    def spin(e,deg):
        return (Tm(e["cx"],e["cy"])@Rm(e["th"])@Sm(e["a"],e["b"])@Rm(math.radians(deg))
                @Sm(1/e["a"],1/e["b"])@Rm(-e["th"])@Tm(-e["cx"],-e["cy"]))
    
    LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
    INFO = skia.ImageInfo.Make(W,H,skia.kBGRA_8888_ColorType,skia.kPremul_AlphaType)
    
    def grade(rgb):
        lum = rgb @ np.array([0.2126,0.7152,0.0722],np.float32)
        warm = np.clip((rgb[...,0]-rgb[...,2])*3.0,0,1)
        k = (1+0.28*warm)[...,None]
        out = lum[...,None]+(rgb-lum[...,None])*k
        out = np.clip(out,0,1)
        s = out*out*(3-2*out)
        out = out*0.75+s*0.25
        out[...,0]*=1.02
        return np.clip(out,0,1)
    
    def ell_r(e,xx,yy):
        dx,dy=xx-e["cx"],yy-e["cy"]
        c,s=math.cos(e["th"]),math.sin(e["th"])
        u=dx*c+dy*s
        v=-dx*s+dy*c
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
        return skia.Image.fromarray(out,colorType=skia.kBGRA_8888_ColorType,
                                    alphaType=skia.kPremul_AlphaType,copy=True)
    
    def mirror_pad(rgb,pad):
        return np.pad(rgb,((pad,pad),(pad,pad),(0,0)),mode="reflect")
    
    def offscreen(w,h,fn):
        surf=skia.Surface(int(w),int(h))
        c=surf.getCanvas()
        c.clear(0)
        fn(c)
        return surf.makeImageSnapshot()
    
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
    
    # fonts
    prov=skia.textlayout.TypefaceFontProvider()
    for fam,fn in [("Lalezar","Lalezar-Regular.ttf"),("Ruqaa","ArefRuqaa-Bold.ttf"),
                   ("Tajawal","Tajawal-ExtraBold.ttf"),("Cairo","Cairo-Variable.ttf")]:
        prov.registerTypeface(skia.Typeface.MakeFromFile(os.path.join(FD,fn)),fam)
    fc=skia.textlayout.FontCollection()
    fc.setDefaultFontManager(prov)
    
    class Sprite:
        SS=1.25
        def __init__(self,runs,fam,size,color=None):
            ps=skia.textlayout.ParagraphStyle()
            ps.setTextAlign(skia.textlayout.TextAlign.kLeft)
            b=skia.textlayout.ParagraphBuilder.make(ps,fc,skia.Unicode())
            for text in runs:
                ts=skia.textlayout.TextStyle()
                ts.setFontFamilies([fam])
                ts.setFontSize(size*self.SS)
                ts.setColor(color if color else (TEXT if fam!="Tajawal" else BG))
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
            if len(xs)==0:
                box=skia.IRect.MakeWH(sw,sh)
            else:
                box=skia.IRect.MakeLTRB(int(xs.min())-2,int(ys.min())-2,int(xs.max())+3,int(ys.max())+3)
            self.img=surf.makeImageSnapshot(box)
            self.w=self.img.width()/self.SS
            self.h=self.img.height()/self.SS
        
        def draw(self,c,cx,cy,scale=1.0,alpha=1.0,rot=0.0):
            if alpha<=0.003 or scale<=0.003: return
            p=skia.Paint()
            p.setAlphaf(clamp01(alpha))
            c.save()
            c.translate(cx,cy)
            if rot: c.rotate(rot)
            k=scale/self.SS
            c.scale(k,k)
            c.drawImage(self.img,-self.img.width()/2,-self.img.height()/2,LINEAR,p)
            c.restore()
        
        def in_pill(self,color,pad_x,pad_y):
            k=self.SS
            w,h=(self.w+2*pad_x)*k,(self.h+2*pad_y)*k
            m=44*k
            def paint(c):
                rr=skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(m,m,w,h),h/2,h/2)
                sh=skia.Paint(AntiAlias=True,Color=0x59000000)
                sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle,13*k))
                c.save()
                c.translate(-5*k,10*k)
                c.drawRRect(rr,sh)
                c.restore()
                c.drawRRect(rr,skia.Paint(AntiAlias=True,Color=color))
                c.drawImage(self.img,m+w/2-self.img.width()/2,m+h/2-self.img.height()/2+2*k)
            out=Sprite.__new__(Sprite)
            out.img=offscreen(w+2*m,h+2*m,paint)
            out.w,out.h=out.img.width()/k,out.img.height()/k
            return out
    
    top=Photo("top",PH["top"])
    scene=Photo("scene",PH["scene"])
    side=Photo("side",PH["side"])
    
    cut1,cut2=top.cut(1),top.cut(2)
    scut1,scut2=scene.cut(1),scene.cut(2)
    
    # sprites
    s_dish=Sprite(["دجاج مشوي"],"Lalezar",240)
    s_rice=Sprite(["بالأرز"],"Lalezar",120).in_pill(ACCENT,40,10)
    s_good=Sprite(["والخير كله"],"Lalezar",200)
    s_name=Sprite(["مطعم الواحة"],"Ruqaa",190)
    s_cta=Sprite(["تابعونا"],"Tajawal",80).in_pill(ACCENT,60,34)
    
    # shadow
    e=top.e
    margin=260
    sd=2*(e["a"]+margin)
    def oval(c,paint,grow=1.0):
        c.save()
        c.translate(sd/2,sd/2)
        c.rotate(math.degrees(e["th"]))
        c.drawOval(skia.Rect.MakeLTRB(-e["a"]*grow,-e["b"]*grow,e["a"]*grow,e["b"]*grow),paint)
        c.restore()
    sh=skia.Paint(AntiAlias=True,Color=skia.Color(18,22,34,255))
    sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle,24))
    shadow_img=offscreen(sd,sd,lambda c: oval(c,sh))
    
    # vignette + grain
    rng=np.random.default_rng(7)
    yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
    d=np.sqrt(((xx-W/2)/(W*0.82))**2+((yy-H*0.52)/(H*0.66))**2)
    vig=np.clip((d-0.55)/0.75,0,1)**1.7*0.25
    film=[]
    for _ in range(5):
        n=rng.standard_normal((H,W)).astype(np.float32)
        for ax in (0,1):
            n=0.25*np.roll(n,1,ax)+0.5*n+0.25*np.roll(n,-1,ax)
        n*=0.048
        a=1-(1-vig)*(1-np.abs(n))
        o=np.empty((H,W,4),np.uint8)
        o[...,0]=o[...,1]=o[...,2]=np.clip(np.maximum(n,0)*255+0.5,0,255).astype(np.uint8)
        o[...,3]=np.clip(a*255+0.5,0,255).astype(np.uint8)
        film.append(skia.Image.fromarray(o,colorType=skia.kBGRA_8888_ColorType,
                                          alphaType=skia.kPremul_AlphaType,copy=True))
    
    # end bg
    def end_bg(c):
        c.drawColor(BG)
        glow=skia.Paint()
        glow.setShader(skia.GradientShader.MakeRadial(
            center=(W/2,1050),radius=1100,
            colors=[skia.Color(199,91,18,140),skia.Color(74,124,42,80),skia.Color(26,26,26,0)],
            positions=[0.0,0.5,1.0]))
        c.drawPaint(glow)
        k=380/top.R
        c.translate(W/2,1050)
        c.rotate(math.degrees(e["th"]))
        dk=skia.Paint(AntiAlias=True,Color=0xD0000000)
        dk.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle,36))
        c.drawOval(skia.Rect.MakeLTRB(-e["a"]*k,-e["b"]*k,e["a"]*k,e["b"]*k),dk)
    end_bg_img=offscreen(W,H,end_bg)
    
    events={"text":[],"changes":[],"cuts":[],"end_card":T3}
    
    def add_text(words,cx,cy,wid,hei,st,en):
        events["text"].append({"words":words,"x":int(cx-wid/2),"y":int(cy-hei/2),
                               "width":int(wid),"height":int(hei),"start":st,"end":en})
    
    def add_change(t,k,what):
        events["changes"].append({"time":round(t,2),"kind":k,"what":what})
    
    # photo draw
    def photo(c,ph,M,alpha=1.0):
        p=skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.save()
        if zoom_of(M)>1.02:
            c.concat(mat(M@Sm(0.5)))
            c.drawImage(ph.img2,-2*PAD2,-2*PAD2,LINEAR,p)
        else:
            c.concat(mat(M))
            c.drawImage(ph.img1,-PAD1,-PAD1,LINEAR,p)
        c.restore()
    
    def tray(c,ph,M,deg=0.0,alpha=1.0):
        p=skia.Paint()
        p.setAlphaf(clamp01(alpha))
        big=zoom_of(M)>1.02
        if ph is top:
            img,x0,y0=(cut2 if big else cut1)
        elif ph is scene:
            img,x0,y0=(scut2 if big else scut1)
        else:
            img,x0,y0=(cut2 if big else cut1)
        c.save()
        if ph is top:
            c.concat(mat(M@spin(top.e,deg)@Sm(0.5 if big else 1.0)))
        else:
            c.concat(mat(M@Sm(0.5 if big else 1.0)))
        c.drawImage(img,x0,y0,LINEAR,p)
        c.restore()
    
    def draw_shadow(c,M,dx,dy,grow,alpha):
        p=skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.save()
        c.concat(mat(M@Tm(e["cx"]+dx,e["cy"]+dy)@Sm(grow)))
        c.drawImage(shadow_img,-shadow_img.width()/2,-shadow_img.height()/2,LINEAR,p)
        c.restore()
    
    # camera functions
    def cam_top(t):
        z=1.0+0.035*e_expo(prog(t,T0,T0+0.4))
        z+=0.12*e_expo(prog(t,T0+0.6,T1-0.3))
        return cam(e["cx"],e["cy"],z,W/2,H/2+20)
    
    def cam_scene(t):
        ev=e["cx"]-20+15*math.sin(t*0.4)
        ey=e["cy"]+10+12*math.cos(t*0.35)
        z=lerp(1.15,1.35,e_io(prog(t,T1,T1+0.6)))
        z*=lerp(1.0,0.92,e_io(prog(t,T2-0.6,T2)))
        return cam(ev,ey,z,W/2,H/2+30)
    
    def cam_side(t):
        p=prog(t,T2,T3)
        z=lerp(1.55,1.85,e_expo(prog(t,T2,T2+0.5)))
        z*=lerp(1.0,0.88,e_io(prog(t,T3-0.5,T3)))
        # freeze zoom at end
        freeze=e_back(prog(t,T_GOOD-0.2,T_GOOD+0.4),2.0)
        z*=1+0.08*freeze
        return cam(lerp(560,540,p),lerp(980,960,p),z,W/2,H/2)
    
    def spin_top(t):
        return -35*math.exp(-t/0.38)+4*t if t<1.0 else 4*t
    
    # scene drawing
    def scene_a(c,t):
        M=cam_top(t)
        # dark bg with subtle glow
        c.drawColor(BG)
        glow=skia.Paint()
        glow.setShader(skia.GradientShader.MakeRadial(
            center=(W/2,H/2),radius=900,
            colors=[skia.Color(199,91,18,30),skia.Color(26,26,26,0)],
            positions=[0.0,1.0]))
        c.drawPaint(glow)
        
        # tray snap in
        snap=prog(t,0.0,0.5)
        s=lerp(2.5,1.0,e_expo(snap))
        alpha=snap
        Mt=M@Tm(e["cx"],e["cy"])@Sm(s)@Tm(-e["cx"],-e["cy"])
        
        if snap<0.9:
            draw_shadow(c,Mt,-30,30,s,0.35*(1-snap))
        tray(c,top,Mt,spin_top(t),alpha)
        
        # text
        if t>=T_HOOK:
            k=e_back(prog(t,T_HOOK,T_HOOK+0.4),2.4)
            go=e_in2(prog(t,T1-0.3,T1-0.1))
            s_dish.draw(c,W/2,310,scale=lerp(0.5,1.0,k)*(1-go),alpha=k*(1-go))
            if k>0.8:
                add_text("دجاج مشوي",W/2,310,s_dish.w,s_dish.h,T_HOOK,T1)
        
        if t>=T_RICE:
            k=e_back(prog(t,T_RICE,T_RICE+0.35),2.6)
            go=e_in2(prog(t,T1-0.2,T1-0.05))
            s_rice.draw(c,260,550,scale=k,rot=-8,alpha=k*(1-go))
            if k>0.8:
                add_text("بالأرز",260,550,s_rice.w,s_rice.h,T_RICE,T1)
    
    def scene_b(c,t):
        M=cam_scene(t)
        c.drawColor(BG)
        # green glow rising
        rise=prog(t,T1,T1+1.0)
        glow=skia.Paint()
        glow.setShader(skia.GradientShader.MakeRadial(
            center=(W/2,H/2+100*rise),radius=800+200*rise,
            colors=[skia.Color(74,124,42,int(50*rise)),skia.Color(26,26,26,0)],
            positions=[0.0,1.0]))
        c.drawPaint(glow)
        
        photo(c,scene,M)
        # floating tray effect: draw scene tray offset
        float_y=-30*e_io(prog(t,T1+0.3,T1+2.0))
        tray(c,scene,Tm(0,float_y)@M)
        
        # "دجاج مشوي" already visible from transition, fade out
        go=e_io(prog(t,T1,T1+0.3))
        if go<1:
            s_dish.draw(c,W/2,280,scale=1.0-go*0.5,alpha=1-go)
    
    def scene_c(c,t):
        M=cam_side(t)
        c.drawColor(BG)
        glow=skia.Paint()
        glow.setShader(skia.GradientShader.MakeRadial(
            center=(W/2,H/2),radius=700,
            colors=[skia.Color(199,91,18,40),skia.Color(26,26,26,0)],
            positions=[0.0,1.0]))
        c.drawPaint(glow)
        
        photo(c,side,M)
        
        if t>=T_GOOD:
            k=e_back(prog(t,T_GOOD,T_GOOD+0.45),2.2)
            s_good.draw(c,W/2,340,scale=lerp(0.4,1.0,k),alpha=k)
            if k>0.8:
                add_text("والخير كله",W/2,340,s_good.w,s_good.h,T_GOOD,T3)
    
    def scene_d(c,t):
        c.drawImage(end_bg_img,0,0)
        M=cam(top.e["cx"],top.e["cy"],380/top.R,W/2,1050)
        rot=4*max(0,t-T3)
        tray(c,top,M,rot)
        
        # name
        k=e_out3(prog(t,T_NAME,T_NAME+0.5))
        if k>0:
            s_name.draw(c,W/2,360,scale=lerp(0.9,1.0,k),alpha=k)
            add_text("مطعم الواحة",W/2,360,s_name.w,s_name.h,T_NAME,DUR)
            # gold sweep
            sweep=prog(t,T_NAME+0.5,T_NAME+1.2)
            if 0<sweep<1:
                c.saveLayer()
                s_name.draw(c,W/2,360,alpha=1.0)
                x=lerp(W/2+s_name.w/2+180,W/2-s_name.w/2-180,sweep)
                sp=skia.Paint()
                sp.setBlendMode(skia.BlendMode.kSrcIn)
                sp.setShader(skia.GradientShader.MakeLinear(
                    points=[(x-120,0),(x+120,60)],
                    colors=[0x00FFFFFF,0xFFFFD98A,0x00FFFFFF],positions=[0,0.5,1]))
                c.drawPaint(sp)
                c.restore()
        
        # rule
        ln=e_out3(prog(t,T_NAME+0.35,T_NAME+0.85))
        if ln>0:
            lp=skia.Paint(AntiAlias=True,Color=ACCENT,StrokeWidth=5,
                          Style=skia.Paint.kStroke_Style,StrokeCap=skia.Paint.kRound_Cap)
            y=510
            c.drawLine(W/2-30-160*ln,y,W/2-30,y,lp)
            c.drawLine(W/2+30,y,W/2+30+160*ln,y,lp)
            d=skia.Path()
            d.moveTo(W/2,y-12);d.lineTo(W/2+12,y);d.lineTo(W/2,y+12);d.lineTo(W/2-12,y);d.close()
            dp=skia.Paint(AntiAlias=True,Color=ACCENT)
            dp.setAlphaf(ln)
            c.drawPath(d,dp)
        
        # cta
        if t>=T_CTA:
            k=e_back(prog(t,T_CTA,T_CTA+0.4),2.4)
            k*=1+0.05*(math.exp(-(t-T_CTA-0.5)/0.1)+math.exp(-(t-T_CTA-1.1)/0.1))
            s_cta.draw(c,W/2,640,scale=k)
            if k>0.8:
                add_text("تابعونا",W/2,640,s_cta.w,s_cta.h,T_CTA,DUR)
    
    def draw_frame(c,t,f):
        if t<T1:
            scene_a(c,t)
        elif t<T2:
            scene_b(c,t)
        elif t<T3:
            scene_c(c,t)
        else:
            scene_d(c,t)
        c.drawImage(film[f%len(film)],0,0)
    
    # fast moves for motion blur
    FAST=((0.0,0.5,16),(T1-0.1,T1+0.3,20),(T2-0.1,T2+0.3,20),(T_GOOD-0.2,T_GOOD+0.5,12))
    
    buf=np.zeros((H,W,4),np.uint8)
    surf=skia.Surface(W,H)
    acc=np.zeros((H,W,4),np.uint16)
    
    # build events
    add_change(0.0,"shot","top reveal")
    add_change(T_HOOK,"text","دجاج مشوي")
    add_change(T_RICE,"text","بالأرز")
    add_change(T1,"shot","scene glide")
    add_change(T1+0.6,"light","green glow rises")
    add_change(T2,"shot","side crunch")
    add_change(T_GOOD,"text","والخير كله")
    add_change(T3,"shot","end card")
    add_change(T_NAME,"text","مطعم الواحة")
    add_change(T_CTA,"text","تابعونا")
    events["cuts"]=[]
    
    # smoke mode
    if a.smoke:
        for i,t in enumerate(SMOKE):
            c=surf.getCanvas()
            c.clear(BG)
            draw_frame(c,t,int(t*FPS))
            surf.readPixels(INFO,buf,W*4,0,0)
            Image.fromarray(buf[...,2::-1]).save(f"smoke_{i}.png")
        with open(EVT,"w",encoding="utf-8") as f:
            json.dump(events,f,ensure_ascii=False)
        print("smoke done")
        return
    
    # music synthesis
    SR=48000
    AN=int(SR*DUR)
    
    def tt(sec): return np.arange(int(sec*SR))/SR
    def band(x,lo,hi):
        X=np.fft.rfft(x)
        f=np.fft.rfftfreq(len(x),1/SR)
        m=1/np.sqrt(1+(lo/np.maximum(f,1e-3))**6)/np.sqrt(1+(f/hi)**6)
        return np.fft.irfft(X*m,len(x))
    def noise(sec,lo,hi):
        y=band(rng.standard_normal(int(sec*SR)),lo,hi)
        return y/(np.abs(y).max()+1e-9)
    def attack(x,ms=3.0):
        n=min(len(x),int(SR*ms/1000))
        x=x.copy(); x[:n]*=np.linspace(0,1,n); return x
    
    def dum():
        t=tt(0.35)
        f=56+80*np.exp(-t/0.035)
        s=np.sin(2*np.pi*np.cumsum(f)/SR)*np.exp(-t/0.13)
        return attack(s+noise(0.35,700,4500)*np.exp(-t/0.005)*0.35,1.0)
    def tek(g=1.0):
        t=tt(0.15)
        s=noise(0.15,2400,9000)*np.exp(-t/0.018)*0.8
        s+=np.sin(2*np.pi*1240*t)*np.exp(-t/0.03)*0.4
        return attack(s,0.6)*g
    def shaker():
        t=tt(0.08)
        return attack(noise(0.08,6000,15000)*np.exp(-t/0.024),5.0)
    def clap():
        t=tt(0.25)
        out=np.zeros_like(t)
        src=noise(0.25,900,3600)
        for off in (0.0,0.011,0.023):
            k=int(off*SR); out[k:]+=src[:len(t)-k]*np.exp(-t[:len(t)-k]/0.011)
        return attack(out/np.abs(out).max(),0.5)
    def bass(f,sec=0.5):
        t=tt(sec)
        s=np.sin(2*np.pi*f*t)+0.4*np.sin(4*np.pi*f*t)*np.exp(-t/0.15)
        return attack(s*np.exp(-t/0.25),5.0)
    def string(f,sec,bright=0.45,decay=1.4):
        n=int(round(SR/f))
        x=rng.uniform(-1,1,n)
        for _ in range(1+int(4*(1-bright))): x=0.5*(x+np.roll(x,1))
        x-=x.mean(); x/=np.abs(x).max()
        g=10**(-3*(n/SR)/decay)
        periods=int(sec*SR/n)+2
        out=np.empty(periods*n)
        for k in range(periods):
            out[k*n:(k+1)*n]=x; x=g*(0.5*x+0.5*np.roll(x,1))
        return out[:int(sec*SR)]
    def oud(f,sec=1.0,bright=0.45):
        a=string(f,sec,bright); b=string(f,sec,bright*0.9)
        idx=np.arange(len(b))*1.0022; b=np.interp(idx,np.arange(len(b)),b,right=0.0)
        s=a+0.85*b
        S=np.fft.rfft(s); fr=np.fft.rfftfreq(len(s),1/SR)
        body=(1+0.9*np.exp(-((fr-260)/150)**2)+0.5*np.exp(-((fr-520)/220)**2))/np.sqrt(1+(fr/4200)**4)
        s=np.fft.irfft(S*body,len(s))
        t=tt(sec)[:len(s)]; s*=np.minimum(1.0,(sec-t)/0.03)
        return attack(s/np.abs(s).max(),1.5)
    def whoosh(sec,up=True):
        t=tt(sec); p=t/sec; env=np.sin(np.pi*np.clip(p,0,1))**2
        a,b=noise(sec,200,1200),noise(sec,1200,7000)
        mix=p if up else 1-p
        return (a*(1-mix)+b*mix*0.8)*env
    def bell(f=1174.66):
        t=tt(1.4)
        s=np.sin(2*np.pi*f*t+1.5*np.exp(-t/0.22)*np.sin(2*np.pi*f*1.41*t))*np.exp(-t/0.4)
        s+=0.35*np.sin(2*np.pi*f*2*t)*np.exp(-t/0.18)
        return attack(s,2.0)
    def clang():
        t=tt(0.8); s=np.zeros_like(t)
        for f,g,tau in ((1400,1.0,0.2),(2250,0.7,0.28),(3200,0.5,0.16),(4500,0.35,0.12),(5900,0.2,0.09)):
            s+=g*np.sin(2*np.pi*f*t+rng.uniform(0,6.28))*np.exp(-t/tau)
        return attack(s/np.abs(s).max(),0.5)
    
    NOTE={"A1":55.0,"D2":73.42,"A2":110.0,"D3":146.83,"A3":220.0,"D4":293.66,
          "Eb4":311.13,"F#4":369.99,"G4":392.0,"A4":440.0,"Bb4":466.16,"C5":523.25,"D5":587.33}
    
    class Bus:
        def __init__(self): self.b=np.zeros((AN,2))
        def add(self,sig,t0,gain=1.0,pan=0.0):
            i0=int(round(t0*SR))
            if i0>=AN or i0<0: return
            seg=sig[:AN-i0]
            a=(pan+1)*math.pi/4
            self.b[i0:i0+len(seg),0]+=seg*gain*math.cos(a)
            self.b[i0:i0+len(seg),1]+=seg*gain*math.sin(a)
    
    drums,melody,low,fx,bells=Bus(),Bus(),Bus(),Bus(),Bus()
    D,T,E,SH,CL=dum(),tek(),shaker(),shaker(),clap()
    
    def groove(bar,level=1.0,claps=False):
        b=lambda beats: beats*BEAT
        for pos in (0,2): drums.add(D,b(bar+pos),0.92*level)
        for pos in (0.5,1.5,3): drums.add(T,b(bar+pos),0.48*level,pan=-0.2)
        for pos in (2.5,3.5): drums.add(tek(0.6),b(bar+pos),0.34*level,pan=0.2)
        for i in range(16): drums.add(SH,b(bar+i*0.25),(0.12 if i%2==0 else 0.06)*level,pan=0.4)
        if claps:
            for pos in (1,3): drums.add(CL,b(bar+pos),0.24*level,pan=0.1)
        low.add(bass(NOTE["D2"]),b(bar),0.5*level)
        low.add(bass(NOTE["D2"]),b(bar+2),0.44*level)
        low.add(bass(NOTE["A1"],0.35),b(bar+3.5),0.36*level)
    
    def pluck(beat,note,beats=1.0,g=0.5,pan=-0.1):
        melody.add(oud(NOTE[note],max(0.5,beats*BEAT+0.5)),beat*BEAT,g,pan)
    
    # arrangement
    # bar 0: snap in
    fx.add(whoosh(0.3,up=False),0.15,0.5)
    drums.add(D,0.0,0.9)
    low.add(bass(NOTE["D2"],0.8),0.0,0.45)
    drums.add(tek(),0.0,0.4)
    fx.add(clang(),0.0,0.09)
    drums.add(D,BEAT*2,0.8)
    for i,g in enumerate((0.24,0.32,0.42)):
        drums.add(T,BEAT*(2.5+i*0.25),g)
    pluck(3,"A3",0.5,0.42)
    pluck(3.5,"C4",0.5,0.4)
    
    # bars 1-2
    groove(4); groove(8,claps=True)
    drums.add(tek(),4*BEAT,0.85)
    drums.add(tek(),8*BEAT,0.75)
    for beat,note,dur in ((4,"D4",1),(5,"F#4",0.5),(5.5,"G4",0.5),(6,"A4",1),(7,"G4",0.5),(7.5,"F#4",0.5),
                          (8,"Eb4",1),(9,"F#4",0.5),(9.5,"Eb4",0.5),(10,"D4",1.5),(11.5,"A3",0.5),
                          (12,"A4",0.5),(12.5,"Bb4",0.5),(13,"A4",1),(14,"G4",0.5),(14.5,"F#4",0.5),
                          (15,"Eb4",0.5),(15.5,"F#4",0.5)):
        pluck(beat,note,dur,0.48 if beat==int(beat) else 0.4)
    
    # risers
    fx.add(whoosh(0.35,up=True),4.2-0.18,0.38)
    fx.add(whoosh(0.28,up=False),8.4-0.14,0.34)
    for i,tm in enumerate((7.2,7.5,8.1)):
        fx.add(whoosh(0.22,up=i%2==0),tm,0.28,pan=0.4 if i%2==0 else -0.4)
    
    # bar 3-4: crunch and end
    for beat in (14,16,18):
        drums.add(D,beat*BEAT,0.88)
        drums.add(T,beat*BEAT+BEAT*0.5,0.38,pan=-0.2)
        low.add(bass(NOTE["D2"]),beat*BEAT,0.45)
    drums.add(tek(),14*BEAT,0.7)
    for i in range(8): drums.add(tek(0.7),(14+i*0.25)*BEAT,0.14+0.04*i)
    pluck(14,"D4",1,0.46)
    pluck(16,"D5",1,0.44)
    for i in range(16): drums.add(SH,(14+i*0.25)*BEAT,0.09 if i%2==0 else 0.05,pan=0.4)
    
    # end
    drums.add(tek(),20*BEAT,0.9)
    fx.add(whoosh(0.4,up=False),20*BEAT-0.05,0.42)
    fx.add(noise(1.2,2500,13000)*np.exp(-tt(1.2)/0.3),20*BEAT,0.18)
    groove(20,level=0.9,claps=True)
    pluck(20,"D3",1,0.38,pan=-0.2)
    pluck(20.5,"A3",0.5,0.36)
    pluck(21,"D4",1,0.4)
    low.add(bass(NOTE["D2"],0.9),20*BEAT,0.5)
    bells.add(bell(),22.5*BEAT,0.14,pan=0.2)
    bells.add(bell(1760),22.5*BEAT+0.08,0.06,pan=-0.2)
    
    # drone
    t=tt(DUR)
    dr=(np.sin(2*np.pi*146.83*t)+0.55*np.sin(2*np.pi*220*t)+0.3*np.sin(2*np.pi*293.3*t))
    dr*=(0.7+0.3*np.sin(2*np.pi*0.3*t))*np.clip(t/1.5,0,1)*np.clip((DUR-t)/0.8,0,1)
    pad=np.stack([dr,np.roll(dr,41)],1)*0.025
    
    # reverb
    ir_t=tt(1.0)
    room=[]
    for _ in range(2):
        ir=band(rng.standard_normal(len(ir_t)),300,5000)*np.exp(-ir_t/0.28)
        room.append(ir/np.sqrt((ir**2).sum()))
    send=melody.b*0.85+bells.b*1.1+drums.b*0.2+fx.b*0.4
    wet=np.zeros_like(send)
    L=AN+len(ir_t)
    for ch in range(2):
        wet[:,ch]=np.fft.irfft(np.fft.rfft(send[:,ch],L)*np.fft.rfft(room[ch],L),L)[:AN]
    
    mix=drums.b*0.78+melody.b*1.6+low.b*0.58+fx.b*0.75+bells.b+pad+wet*0.32
    for ch in range(2):
        X=np.fft.rfft(mix[:,ch])
        f=np.fft.rfftfreq(AN,1/SR)
        mix[:,ch]=np.fft.irfft(X/np.sqrt(1+(32/np.maximum(f,1e-3))**8),AN)
    mix=np.tanh(mix*0.95)/np.tanh(0.95)
    tfade=np.arange(AN)/SR
    mix*=np.clip((DUR-tfade)/0.12,0,1)[:,None]
    mix*=0.65/np.abs(mix).max()
    
    # write audio temp
    wav_path="temp_audio.wav"
    with open(wav_path,"wb") as wf:
        import wave
        w=wave.open(wf)
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(mix,-1,1)*32767).astype("<i2").tobytes())
        w.close()
    
    # render
    cmd=["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","bgra","-s",f"{W}x{H}",
         "-r",str(FPS),"-i","-","-i",wav_path,"-c:v","libx264","-preset","slow","-crf","19",
         "-pix_fmt","yuv420p","-colorspace","bt709","-color_primaries","bt709","-color_trc","bt709",
         "-c:a","aac","-b:a","192k","-t",str(DUR),"-movflags","+faststart",OUT]
    ff=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    
    t0=time.time()
    for f in range(N):
        t=f/FPS
        c=surf.getCanvas()
        c.clear(BG)
        n=max([k for a,b,k in FAST if a<=t<=b] or [1])
        if n>1:
            half=0.28/FPS
            lo,hi=max(0.0,t-half),t+half
            for cut in (T1,T2,T3):
                if lo<cut<=t: lo,hi=cut,cut+2*half
                elif t<cut<hi: lo,hi=cut-2*half,cut-1e-4
            dt=(hi-lo)/n
            acc[:]=0
            for i in range(n):
                c.clear(BG)
                draw_frame(c,lo+(i+0.5)*dt,f)
                surf.readPixels(INFO,buf,W*4,0,0)
                np.add(acc,buf,out=acc)
            np.copyto(buf,((acc+n//2)//n).astype(np.uint8))
        else:
            c.clear(BG)
            draw_frame(c,t,f)
            surf.readPixels(INFO,buf,W*4,0,0)
        ff.stdin.write(buf.tobytes())
        if f%60==0:
            print(f"frame {f}/{N} {time.time()-t0:.1f}s",flush=True)
    ff.stdin.close()
    code=ff.wait()
    os.remove(wav_path)
    print(f"done ffmpeg {code}",flush=True)
    
    with open(EVT,"w",encoding="utf-8") as f:
        json.dump(events,f,ensure_ascii=False)
    print("wrote events.json")

if __name__=="__main__":
    main()
```