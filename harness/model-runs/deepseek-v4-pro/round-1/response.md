**Design notes**  
- Warm "home feast" mood: saffron, paprika, cream against espresso. Every shot drifts slowly.  
- 90 bpm (beat 0.667 s) grid; cuts, pops, and music sit on it – whooshes, tray clang, oud tune in D Hijaz.  
- Fresh wording: «هني و عافية» → «اطلب هسه». Shop name «مطعم الواحة» with a gold diamond rule.  
- Hook: tight chicken crop, “أشهى” letters pop in, pull‑back reveals “دجاج مشوي”. Collage: three stacked cards zoom into end card.  
- Text shaped RTL with skia, using Lalezar (headline), Ruqaa (shop), Tajawal (button). Grain, vignette, and sub‑frame motion blur for fast pans.  

```python
"""A 15 s, 9:16 promo reel for «دجاج مشوي بالأرز», Iraq‑style. Reads job.json, renders frames with skia, synthesises the soundtrack with numpy, writes a single mp4.  python render.py --job job.json"""
import argparse, json, math, os, subprocess, sys, time
import numpy as np, skia
from PIL import Image, ImageFilter

# –––––––––––– constants  
W, H, FPS = 1080, 1920, 30  
DUR = 15.0  
BEAT = 0.667                             # 90 bpm  
PAD1, PAD2 = 330, 100                   # mirror‑padding around 1x / 2x photos (in 1x pixels)  
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)

INK = 0xFF1F1A17  
PAPRIKA = 0xFFC9401B  
SAFFRON = 0xFFF4A62A  
CREAM = 0xFFFFF2DE  
ESPRESSO = 0xFF160F0A  

# –––––––––––– small maths  
def clamp01(x):  
    return max(0.0, min(1.0, x))

def prog(t, a, b):  
    return clamp01((t - a) / (b - a))

def lerp(a, b, p):  
    return a + (b - a) * p

def e_expo(p):  
    return 1.0 if p >= 1 else 1 - 2 ** (-10 * p))

def e_back(p, s=1.9):  
    p -= 1  
    return 1 + (s + 1) * p ** 3 + s * p ** 2

def e_io(p):  
    return p * p * (3 - 2 * p))

def pulse(t, t0, tau=0.09):  
    return math.exp(-( (t - t0) / tau) if t >= t0 else 0.0

def Tm(x, y):  
    return np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], float)

def Sm(x, y=None):  
    y = x if y is None else y  
    return np.array([[x, 0, 0], [0, y, 0], [0, 0, 1]], float)

def Rm(rad):  
    c, s = math.cos(rad), math.sin(rad)  
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)

def mat(m):  
    return skia.Matrix.MakeAll(*[float(v) for v in m.flatten()]))

def zoom_of(M):  
    return math.sqrt(abs(M[0, 0] * M[1, 1] - M[0, 1] * M[1, 0])))

def cam(fx, fy, z, sx=W/2, sy=H/2, rot_deg=0.0):  
    return Tm(sx, sy) @ Rm(math.radians(rot_deg)) @ Sm(z) @ Tm(-fx, -fy)

def spin(e, deg):  
    c, s = math.cos(e["th"]), math.sin(e["th"))  
    M = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float) @ Sm(1/e["a"], 1/e["b"])  
    M2 = Sm(e["a"], e["b"]) @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])  
    return Tm(e["cx"], e["cy"]) @ M2 @ Rm(math.radians(deg)) @ M @ Tm(-e["cx"], -e["cy"))

def about(x, y, k):  
    return Tm(x, y) @ Sm(k) @ Tm(-x, -y)

# –––––––––––– image helpers  
def grade(rgb):  
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722]], np.float32)  
    warm = np.clip((rgb[...,0] - rgb[...,2]) * 4.0, 0, 1)  
    k = (1 + 0.24 * warm)[..., None]  
    out = lum[..., None] + (rgb - lum[..., None]) * k  
    out = np.clip(out, 0, 1)  
    s = out * out * (3 - 2 * out)  
    out = out * 0.78 + s * 0.22  
    out[...,0] *= 1.012  
    out[...,2] *= 0.988  
    return np.clip(out, 0, 1)

def ell_r(e, xx, yy):  
    dx, dy = xx - e["cx"], yy - e["cy"]  
    c, s = math.cos(e["th"]), math.sin(e["th"])  
    u = dx * c + dy * s  
    v = -dx * s + dy * c  
    return np.sqrt((u / e["a"]) ** 2 + (v / e["b"]) ** 2)

def to_premul(rgb, alpha=None):  
    h, w, _ = rgb.shape  
    out = np.empty((h, w, 4), np.uint8)  
    if alpha is None:  
        v = np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8)  
        out[...,3] = 255  
    else:  
        v = np.clip(rgb * alpha[..., None] * 255 + 0.5, 0, 255).astype(np.uint8)  
        out[...,3] = np.clip(alpha * 255 + 0.5, 0, 255).astype(np.uint8)  
    out[...,0], out[...,1], out[...,2] = v[...,2], v[...,1], v[...,0]  
    return skia.Iage.fromarray(out, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kPremul_AlphaType, copy=True)

def mirror_pad(rgb, pad):  
    return np.pad(rgb, ((pad, pad), (pad, pad), (0, 0)), mode="reflect")

def offscreen(w, h, fn):  
    surf = skia.Surface(int(w), int(h))  
    c = surf.getCanvas()  
    c.clear(0)  
    fn(c)  
    return surf.makeImageSnapshot()

# –––––––––––– photo class  
class Photo:  
    def __init__(self, path, e):  
        self.e = e  
        self.R = math.sqrt(e["a"] * e["b"])  
        im = Image.open(path).convert("RGB")  
        self.w, self.h = im.size  
        im1 = im.filter(ImageFilter.UnsharpMask(radius=1.5, percent=55, threshold=2))  
        self.rgb = grade(np.asarray(im1).astype(np.float32) / 255)  
        self.img1 = to_premul(mirror_pad(self.rgb, PAD1))  
        big = im.resize((im.width*2, im.height*2), Image.LANCZOS)  
        big = big.filter(ImageFilter.UnsharpMask(radius=2.8, percent=75, threshold=2))  
        self.rgb2 = grade(np.asarray(big).astype(np.float32) / 255)  
        self.img2 = to_premul(mirror_pad(self.rgb2, 2*PAD2))  
        self.tray_cut1 = self.tray_cut2 = None  

    def cut_tray(self, k=1):  
        """Return (img, x0, y0) of the tray region with soft alpha."""  
        e, rgb = self.e, (self.rgb if k == 1 else self.rgb2)  
        x0 = int((e["cx"] - e["a"] - 6) * k)  
        x1 = int((e["cx"] + e["a"] + 7) * k)  
        y0 = int((e["cy"] - e["a"] - 6) * k)  
        y1 = int((e["cy"] + e["a"] + 7) * k)  
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(self.w *k, x1), min(self.h *k, y1)  
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)  
        d = (1 - ell_r(e, (xx + 0.5) / k - 0.5, (yy + 0.5) / k - 0.5)) * self.R  
        alpha = np.clip((d - 2.2) / 1.6 + 0.5, 0, 1)  
        img = to_premul(rgb[y0:y1, x0:x1], alpha)  
        return img, x0, y0  

    def get_tray_cut(self, k):  
        if k <= 1.02:  
            if self.tray_cut1 is None:  
                self.tray_cut1 = self.cut_tray(1)  
            return self.tray_cut1  
        else:  
            if self.tray_cut2 is None:  
                self.tray_cut2 = self.cut_tray(2)  
            return self.tray_cut2  

# –––––––––––– text sprite  
class Sprite:  
    SS = 1.25  
    def __init__(self, runs, fam, size, font_mgr):  
        tl = skia.texlayout  
        ps = tl.ParagrapStyle()  
        ps.setTextAlign(tl.TextAlign.kLeft)  
        b = tl.ParagrapBuilder.make(ps, font_mgr, skia.Unicode())  
        for text, color in runs:  
            ts = tl.TextStyle()  
            ts.setFontFamilies([fam])  
            ts.setFontSize(size * self.SS)  
            ts.setColor(color)  
            b.pushStyle(ts)  
            b.addText(text)  
            b.pop()  
        p = b.Build()  
        p.layout(4000)  
        pad = 30  
        sw, sh = int(p.LongestLine + 2 * pad + 2), int(p.Height + 2 * pad + 2)  
        surf = skia.Surface(sw, sh)  
        c = surf.getCanvas()  
        c.clear(0)  
        p.paint(c, pad, pad)  
        arr = surf.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)  
        ys, xs = np.nonzero(arr[...,3] > 8)  
        box = skia.Iect.MakeLTRB(int(xs.min()) - 2, int(ys.min()) - 2, int(xs.max()) + 3, int(ys.max()) + 3)  
        self.img = surf.makeImageSnapshot(box)  
        self.w, self.h = self.img.width() / self.SS, self.img.height() / self.SS  

    def draw(self, c, cx, cy, scale=1.0, alpha=1.0, rot=0.0):  
        if alpha <= 0.003 or scale <= 0.003: return  
        p = skia.Paint()  
        p.setAlphaf(clamp01(alpha))  
        c.save()  
        c.translate(cx, cy)  
        if rot: c.rotate(rot)  
        k = scale / self.SS  
        c.scale(k, k)  
        c.drawImage(self.img, -self.img.width() / 2, -self.img.height() / 2, LINEAR, p)  
        c.restore()  

    def in_pill(self, color, pad_x, pad_y):  
        k = self.SS  
        w, h = (self.w + 2 * pad_x) * k, (self.h + 2 * pad_y) * k  
        m = 44 * k  
        def paint(c):  
            rr = skia.Rect.MakeRectXY(m, m, w, h, h/2, h/2)  
            sh = skia.Paint(AntiAlias=True, Color=0x59000000)  
            sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 13 *k))  
            c.save()  
            c.translate(-5 * k, 10 * k)  
            c.drawRRect(rr, sh)  
            c.restore()  
            c.drawRRect(rr, skia.Paint(AntiAlias=True, Color=color))  
            c.drawImage(self.img, m + w/2 - self.img.width()/2, m + h/2 - self.img.height()/2 + 2*k)  
        out = Sprite.__new__(Sprite)  
        out.img = offscreen(w + 2*m, h + 2*m, paint)  
        out.w, out.h = out.img.width() / k, out.img.height() / k  
        return out  

# –––––––––––– main renderer  
class Reel:  
    END_CY, END_R = 1150, 380  

    def __init__(self, job):  
        # load photos  
        e_top = dict(cx=565.04, cy=1011.38, a=447.71, b=427.0, th=math.radians(-156.34))  
        e_scene = dict(cx=580.84, cy=998.54, a=476.19, b=445.29, th=math.radians(-169.93))  
        e_side = dict(cx=564.54, cy=986.2, a=471.15, b=427.13, th=math.radians(-172.26))  
        self.top = Photo(job["photos"]["top"], e_top)  
        self.scene = Photo(job["photos"]["scene"], e_scene)  
        self.side = Photo(job["photos"]["side"], e_side)  

        # fonts  
        prov = skia.texlayout.TypefaceFontProvider()  
        fonts_d = job["fonts_dir"]  
        for fam, fn in (("Lalezar", "Lalezar-Regular.ttf"),  
                        ("Ruqaa", "ArefRuqaa-Bold.ttf"),  
                        ("Tajawal", "Tajawal-ExtraBold.ttf")):  
            prov.regesterTypeface(skia.Typeface.MakeFromFile(os.path.join(fonts_d, fn)), fam)  
        fc = skia.texlayout.FontCollection()  
        fc.setDefaultFontManager(prov)  
        self.fc = fc  

        # sprites  
        self.t_ashaa = Sprite([("أشهى", INK], "Lalezar", 320, fc)  
        self.t_djaj = Sprite([("دجاج مشوي", INK], "Lalezar", 210, fc)  
        self.t_rice = Sprite([("بالأرز و البَطاطا", INK], "Lalezar", 90, fc)  
        self.t_peas = Sprite([("والبَزَلاء و البَصَل المَقلي", INK], "Lalezar", 82, fc)  
        self.t_han = Sprite([("هني و عافية", PAPRIKA], "Lalezar", 160, fc)  
        self.t_name = Sprite([("مطعم الواحة", CREAM], "Ruqaa", 200, fc)  
        self.t_ca = Sprite([("اطلب هسه", ESPRESSO], "Tajawal", 70, fc).in_pill(SAFFRON, 64, 30)  

        # backgrounds  
        self.end_bg = offscreen(W, H, lambda c: (  
            c.drawColor(ESPRESSO),  
            glow = skia.Paint()  
            glow.setShader(skia.GradientShader.MakeRadial(  
                center=(W/2, self.END_CY), radius=1000,  
                colors=[skia.Color(178,94,30,150), skia.Color(122,54,18,70), skia.Color(40,16,6,0]],  
                positions=[0.0, 0.5, 1.0]]))  
            c.drawPaint(glow)  
        ))  

        # card for collage  
        self.cads = self._make_cads()  

        # grain patterns  
        rng = np.random.default_rng(11)  
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)  
        d = np.sqrt(((xx - W/2) / (W * 0.82)) **2 + ((yy - H*0.52) / (H*0.66)) **2)  
        vig = np.clip((d - 0.55) / 0.75, 0, 1) ** 1.7 * 0.20  
        self.film = []  
        for _ in range(5):  
            n = rng.stadard_normal((H, W)).astype(np.float32)  
            for ax in (0,1):  
                n = 0.25 * np.roll(n, 1, ax) + 0.5 * n + 0.25 * np.roll(n, -1, ax)  
            n *= 0.046  
            a = 1 - (1 - vig) * (1 - np.abs(n)))  
            o = np.empty((H, W, 4), np.uint8)  
            o[...,0] = o[...,1] = o[...,2] = np.clip(np.maximum(n,0) * 255 + 0.5, 0,255).astype(np.uint8)  
            o[...,3] = np.clip(a * 255 + 0.5, 0,255).astype(np.uint8)  
            self.film.append(skia.Iage.fromarray(o, colorType=skia.kBGRA_8888_ColorType,  
                                                  alphaType=skia.kPremul_AlphaType, copy=True))  

    def _make_cads(self):  
        """Three cards for D: top, scene, side. Each card is a rounded rect with the photo inside."""  
        cards = []  
        # positions: centered column, one card over the other  
        card_w, card_h = 860, 340  
        gap = 30  
        total_h = 3*card_h + 2*gap  
        start_y = (H - total_h) / 2  
        for i, (ph, photo) in enumerate([(self.top, "top"), (self.scene, "scene"), (self.side, "side")]):  
            cx, cy = W/2, start_y + card_h/2 + i*(card_h + gap)  
            # compute zoom to fit the tray inside the card with a little margin  
            e = ph.e  
            # desired tray diameter to fit ~0.8 of card dimensions  
            zm = min(card_w / (2*e["a"]*1.15), card_h / (2*e["b"]*1.15))  
            M = cam(e["cx"], e["cy"], zm, cx, cy, 0)  
            cards.append(dict(ph=ph, box=(cx - card_w/2, cy - card_h/2, card_w, card_h), M=M, cx=cx, cy=cy))  
        return cards  

    # ––– drawing primitives  
    def _photo(self, c, ph, M, alpha=1.0):  
        p = skia.Paint()  
        p.setAlphaf(clamp01(alpha))  
        z = zoom_of(M)  
        if z > 1.02:  
            c.save()  
            c.concat(mat(M @ Sm(0.5)))  
            c.drawImage(ph.img2, -2*PAD2, -2*PAD2, LINEAR, p)  
            c.restore()  
        else:  
            c.save()  
            c.concat(mat(M))  
            c.drawImage(ph.img1, -PAD1, -PAD1, LINEAR, p)  
            c.restore()  

    def _tray(self, c, M, deg=0.0, alpha=1.0):  
        ph = self.top  
        e = ph.e  
        z = zoom_of(M)  
        img, x0, y0 = ph.get_tray_cut(z)  
        p = skia.Paint()  
        p.setAlphaf(clamp01(alpha))  
        c.save()  
        if z > 1.02:  
            c.concat(mat(M @ spin(e, deg) @ Sm(0.5)))  
        else:  
            c.concat(mat(M @ spin(e, deg)))  
        c.drawImage(img, x0, y0, LINEAR, p)  
        c.restore()  

    def _finish(self, c, f):  
        c.drawImage(self.film[f % len(self.film)], 0, 0)  

    # ––– camera transforms for scenes  
    def cam_a(self, t):  
        e = self.top.e  
        z = 2.5 - 1.5 * e_expo(prog(t, 1.5, 2.5))  
        drift_x = 6 * math.sin(2*math.pi*0.2*t + 1)  
        drift_y = 4 * math.cos(2*math.pi*0.3*t)  
        return Tm(W/2 + drift_x, H/2 - 120 + drift_y) @ Sm(z) @ Tm(-e["cx"], -e["cy"])  

    def cam_b(self, t):  
        e = self.scene.e  
        # pan from right to left over 0.25s  
        p = e_expo(prog(t, 3.0, 3.25)) if t < 3.25 else 0.0)  
        offset_x = (1 - p) * (-W * 1.1)  
        z = 1.0 + 0.08 * prog(t, 3.5, 6.0)  
        drift_y = 2 * math.sin(2*math.pi*0.15*t)  
        return Tm(W/2 + offset_x, H/2 - 60 + drift_y) @ Sm(z) @ Tm(-e["cx"], -e["cy"])  

    def cam_c(self, t):  
        e = self.side.e  
        p = e_expo(prog(t, 6.0, 6.25)) if t < 6.25 else 0.0)  
        offset_x = (1 - p) * (W * 1.1)  
        z = 1.0 + 0.06 * prog(t, 6.5, 9.0)  
        drift_x = 4 * math.sin(2*math.pi*0.12*t + 0.5)  
        drift_y = 3 * math.cos(2*math.pi*0.18*t)  
        return Tm(W/2 + offset_x + drift_x, H/2 - 40 + drift_y) @ Sm(z) @ Tm(-e["cx"], -e["cy"])  

    def cam_end(self, t):  
        e = self.top.e  
        z = self.END_R / self.top.R  
        cy = self.END_CY  
        breathe = about(W/2, cy, 1 + 0.04 * prog(t, 12.0, 15.0))  
        return breathe @ Tm(W/2, cy) @ Sm(z) @ Tm(-e["cx"], -e["cy"])  

    # ––– scene drawing  
    def scene_a(self, c, t, f):  
        ph = self.top  
        M = self.cam_a(t)  
        self._photo(c, ph, M)  
        # text "أشهى" + "دجاج مشوي"  
        ash_vis = 1 - prog(t, 2.2, 3.0)  
        if t < 2.5:  
            k = e_expo(prog(t, 0.3, 1.2)) * (1 - prog(t, 1.5, 2.0))  
            self.t_ashaa.draw(c, W/2, 340, scale=k, alpha=k)  
        if t >= 2.0:  
            k2 = e_back(prog(t, 2.0, 2.5), 2.0) * ash_vis  
            self.t_djaj.draw(c, W/2, 480 + 40*(1-k2), scale=k2, alpha=k2)  
        self._finish(c, f)  

    def scene_b(self, c, t, f):  
        ph = self.scene  
        M = self.cam_b(t)  
        self._photo(c, ph, M)  
        vis = prog(t, 4.0, 4.5) * (1 - prog(t, 5.6, 6.0))  
        if vis > 0:  
            self.t_rice.draw(c, 140, 280, scale=1.0, alpha=vis)  
        self._finish(c, f)  

    def scene_c(self, c, t, f):  
        ph = self.side  
        M = self.cam_c(t)  
        self._photo(c, ph, M)  
        vis = prog(t, 7.0, 7.5) * (1 - prog(t, 8.6, 9.0))  
        if vis > 0:  
            self.t_peas.draw(c, 180, 370, scale=1.0, alpha=vis)  
        self._finish(c, f)  

    def scene_d(self, c, t, f):  
        # dark background  
        c.drawColor(ESPRESSO)  
        opening = e_io(prog(t, 11.0, 12.0))   # zoom of middle card  
        for i, cd in enumerate(self.cads):  
            if t < 9.0 + i*0.4: continue  
            pop = e_back(prog(t, 9.0 + i*0.4, 9.3 + i*0.4), 2.0)  
            scale = lerp(0.3, 1.0, pop)  
            alpha = clamp01(prog(t, 9.0+i*0.4, 9.3+i*0.4))  
            x, y, w, h = cd["box"]  
            cx, cy = cd["cx"], cd["cy"]  
            M = cd["M"]  
            if i == 1 and opening > 0:  # middle card zooms to full  
                x, y, w, h = lerp(x, 0, opening), lerp(y, 0, opening), lerp(w, W, opening), lerp(h, H, opening)  
                M = M * (1 - opening) + self.cam_end(12.0) * opening  
                scale = scale * (1 + 0.8 * opening)  
            if opening > 0 and i != 1: alpha *= 1 - opening  
            c.save()  
            c.concat(mat(about(cx, cy, scale)))  
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(x-w/2, y-h/2, x+w/2, y+h/2), 30, 30)  
            c.save()  
            c.clipRRect(rr, True)  
            self._photo(c, cd["ph"], M, alpha)  
            c.restore()  
            c.restore()  
        # text "هني و عافية" after zoom  
        if t >= 11.2:  
            k = e_back(prog(t, 11.2, 11.6), 2.0) * (1 - prog(t, 11.9, 12.0))  
            self.t_han.draw(c, W/2, H*0.42, scale=k, alpha=k)  
        self._finish(c, f)  

    def scene_e(self, c, t, f):  
        # end card  
        M = self.cam_end(t)  
        c.save()  
        c.drawImage(self.end_bg, 0, 0, LINEAR)  
        c.restore()  
        self._tray(c, M, deg=12 * math.sin(2*math.pi*0.15*t) * max(0, prog(t, 12.0, 13.0)), alpha=1.0)  
        # name  
        k_name = e_expo(prog(t, 12.5, 13.0))  
        if k_name > 0:  
            self.t_name.draw(c, W/2, 400 + 30*(1-k_name), scale=k_name, alpha=k_name)  
            # shine sweep  
            sweep = prog(t, 13.0, 13.5)  
            if 0 < sweep < 1:  
                c.saveLayer()  
                self.t_name.draw(c, W/2, 400, alpha=1.0)  
                x = lerp(W/2 + self.t_name.w/2 + 150, W/2 - self.t_name.w/2 - 150, sweep)  
                sp = skia.Paint()  
                sp.setBlendMode(skia.BlendMode.kSrcIn)  
                sp.setShader(skia.GradientShader.MakeLinear(  
                    points=[(x-110,0), (x+110,60)],  
                    colors=[0x00FFFFFF, 0xFFFFD98A, 0x00FFFFFF], positions=[0,0.5,1]]))  
                c.drawPaint(sp)  
                c.restore()  
        # gold diamond rule  
        ln = e_out3(prog(t, 13.0, 13.5))  
        if ln > 0:  
            lp = skia.Paint(AntiAlias=True, Color=SAFFRON, StrokeWidth=4, Style=skia.Paint.kStroke_Style,  
                            StrokeCap=skia.Paint.kRound_Cap)  
            y = 500  
            c.drawLine(W/2 - 26 -180*ln, y, W/2 - 26, y, lp)  
            c.drawLine(W/2 + 26, y, W/2 + 26 + 180*ln, y, lp)  
            d = skia.Path()  
            d.moveTo(W/2, y-11); d.lineTo(W/2+11, y); d.lineTo(W/2, y+11); d.lineTo(W/2-11, y); d.close()  
            dp = skia.Paint(AntiAlias=True, Color=SAFFRON); dp.setAlphaf(ln)  
            c.drawPath(d, dp)  
        # CTA  
        if t >= 13.5:  
            k_ca = e_back(prog(t, 13.5, 14.0), 2.0) * (1 + 0.06*(pulse(t,14.0,0.12) + pulse(t,14.5,0.12))  
            self.t_ca.draw(c, W/2, 620, scale=k_ca, alpha=clamp01(k_ca))  
        self._finish(c, f)  

    # ––– fast motion blur handling  
    CUTS = (3.0, 6.0, 9.0, 12.0)  
    FAST = ((1.48,2.52, 4), (2.98,3.27, 14), (5.98,6.27, 14), (8.95,9.55, 24), (10.9,11.6, 16), (11.9,12.25, 12))  

    def frame(self, f, buf, surf, acc):  
        t = f / FPS  
        c = surf.getCanvas()  
        n = max([k for a,b,k in self.FAST if a <= t <= b] or [1])  
        self.sub_t = 0.0  
        if n > 1:  
            half = 0.31 / FPS  
            lo, hi = max(0.0, t - half), t + half  
            for cut in self.CUTS:  
                if lo < cut <= t:  
                    lo, hi = cut, cut + 2*half  
                elif t < cut < hi:  
                    lo, hi = cut - 2*half, cut - 1e-4  
            self.sub_t = (hi - lo) / n  
            acc[:] = 0  
            for i in range(n):  
                c.clear(0xFF000000)  
                if t < 3.0: self.scene_a(c, lo + (i+0.5)*self.sub_t, f)  
                elif t < 6.0: self.scene_b(c, lo + (i+0.5)*self.sub_t, f)  
                elif t < 9.0: self.scene_c(c, lo + (i+0.5)*self.sub_t, f)  
                elif t < 12.0: self.scene_d(c, lo + (i+0.5)*self.sub_t, f)  
                else: self.scene_e(c, lo + (i+0.5)*self.sub_t, f)  
                surf.readPixels(INOF, buf, W*4, 0, 0)  
                np.add(acc, buf, out=acc)  
            np.copyto(buf, ((acc + n // 2) // n).astype(np.uint8))  
        else:  
            c.clear(0xFF000000)  
            if t < 3.0: self.scene_a(c, t, f)  
            elif t < 6.0: self.scene_b(c, t, f)  
            elif t < 9.0: self.scene_c(c, t, f)  
            elif t < 12.0: self.scene_d(c, t, f)  
            else: self.scene_e(c, t, f)  
            surf.readPixels(INOF, buf, W*4, 0, 0)  

# –––––––––––– audio synthesis (numpy only)  
def generate_audio(out_path):  
    SR = 48000  
    N = int(SR * DUR)  
    rng = np.random.default_rng(5)  

    NOTE = {"A1":55.0, "C2":65.41, "D2":73.42, "A2":110.0, "D3":146.83, "A3":220.0, "C4":261.63, "D4":293.66,  
            "Eb4":311.13, "F#4":369.99, "G4":392.0, "A4":440.0, "Bb4":466.16, "C5":523.25, "D5":587.33}  

    def tt(sec): return np.arange(int(sec*SR)) / SR  
    def band(x, lo, hi):  
        X = np.fft.rfft(x)  
        fr = np.fft.rfftfreq(len(x), 1/SR)  
        m = 1/np.sqrt(1 + (lo/np.maximum(fr,1e-3))**6) / np.sqrt(1 + (fr/hi)**6)  
        return np.fft.irfft(X*m, len(x))  
    def noise(sec, lo, hi):  
        y = band(rng.standard_normal(int(sec*SR)), lo, hi)  
        return y / (np.abs(y).max() + 1e-9)  
    def attack(x, ms=3.0):  
        n = min(len(x), int(SR*ms/1000))  
        x = x.copy()  
        x[:n] *= np.linspace(0,1,n)  
        return x  

    class Bus:  
        def __init__(self): self.b = np.zeros((N,2))  
        def add(self, sig, t0, gain=1.0, pan=0.0):  
            i0 = int(round(t0*SR))  
            if i0 >= N or i0 < 0: return  
            seg = sig[:N-i0]  
            a = (pan+1)*math.pi/4  
            self.b[i0:i0+len(seg),0] += seg * gain * math.cos(a)  
            self.b[i0:i0+len(seg),1] += seg * gain * math.sin(a)  

    def dum(): t=tt(0.4); f=56+74*np.exp(-t/0.035); s=n.sin(2*math.pi*np.cumsum(f)/SR)*np.exp(-t/0.14); click=noise(0.4,700,4500)*np.exp(-t/0.005)*0.35; return attack(s+click,1.0)  
    def tek(g=1.0): t=tt(0.16); s=noise(0.16,2400,9000)*np.exp(-t/0.02)*0.8; s+=np.sin(2*math.pi*1240*t)*np.exp(-t/0.032)*0.36+np.sin(2*math.pi*1910*t)*np.exp(-t/0.02)*0.2; return attack(s,0.6)*g  
    def kick(): t=tt(0.7); f=41+115*np.exp(-t/0.045); return attack(np.tanh(1.7*np.sin(2*math.pi*np.cumsum(f)/SR)*np.exp(-t/0.26)),1.0)  
    def shaker(): t=tt(0.09); return attack(noise(0.09,6500,15000)*np.exp(-t/0.026),5.0)  
    def clap():  
        t=tt(0.3); out=np.zeros_like(t); src=noise(0.3,900,3600)  
        for off in (0,0.011,0.023): k=int(off*SR); out[k:]+=src[:len(t)-k]*np.exp(-t[:len(t)-k]/0.011)  
        out+=src*np.exp(-t/0.085)*0.35; return out/np.abs(out).max()  
    def bass(f, sec=0.55):  
        t=tt(sec); s=np.sin(2*math.pi*f*t)+0.42*np.sin(4*math.pi*f*t)*np.exp(-t/0.2)+0.16*np.sin(6*math.pi*f*t)*np.exp(-t/0.1)  
        return attack(s*np.exp(-t/0.30),5.0)  
    def string(f, sec, bright=0.45, decay=1.5):  
        n=int(round(SR/f)); x=rng.uniform(-1,1,n)  
        for _ in range(1+int(4*(1-bright)): x=0.5*(x+np.roll(x,1))  
        x-=x.mean(); x/=abs(x).max()  
        g=10**(-3*(n/SR)/decay); periods=int(sec*SR/n)+2; out=np.empty(periods*n)  
        for k in range(periods): out[k*n:(k+1)*n]=x; x=g*(0.5*x+0.5*np.roll(x,1))  
        return out[:int(sec*SR)]  
    def oud(f, sec=1.1, bright=0.45):  
        a=string(f,sec,bright); b=string(f,sec,bright*0.9); idx=np.arange(len(b))*1.0022; b=np.interp(idx, np.arange(len(b)),b,right=0.0)  
        s=a+0.85*b; S=np.fft.rfft(s); fr=np.fft.rfftfreq(len(s),1/SR)  
        body=(1+0.9*np.exp(-((fr-260)/150)**2)+0.5*np.exp(-((fr-520)/220)**2)/np.sqrt(1+(fr/4200)**4)  
        s=np.fft.irfft(S*body, len(s)); t=tt(sec)[:len(s)]; s*=np.minimum(1.0,(sec-t)/0.03)  
        return attack(s/np.abs(s).max(),1.5)  
    def whoosh(sec, up=True, lo=(300,1400), hi=(1400,7000)):  
        t=tt(sec); p=t/sec; env=np.sin(math.pi*np.clip(p,0,1))**2  
        a,b=noise(sec,*lo),noise(sec,*hi); mix = p if up else 1-p; return (a*(1-mix)+b*mix*0.8)*env  
    def riser(sec):  
        t=tt(sec); p=t/sec; f=380*(4.2**p); s=0.25*np.sin(2*math.pi*np.cumsum(f)/SR)*p**2  
        s+=noise(sec,2500,12000)*p**2.5*0.9; return s  
    def bell(f=1174.66):  
        t=tt(1.6); s=np.sin(2*math.pi*f*t+1.6*np.exp(-t/0.25)*np.sin(2*math.pi*f*1.41*t)*np.exp(-t/0.45)  
        s+=0.4*np.sin(2*math.pi*f*2.0*t)*np.exp(-t/0.2); return attack(s,2.0)  
    def clang():  
        t=tt(0.9); s=np.zeros_like(t)  
        for f,g,tau in ((1387,1.0,0.22),(2210,0.7,0.30),(3170,0.5,0.18),(4480,0.35,0.14),(5830,0.2,0.1)):  
            s+=g*np.sin(2*math.pi*f*t+rng.uniform(0,6.28))*np.exp(-t/tau)  
        return attack(s/np.abs(s).max(),0.5)  

    drums, melody, low, fx, bells = Bus(), Bus(), Bus(), Bus(), Bus()  
    D, T, K, SH, CL = dum(), tek(), kick(), shaker(), clap()  
    def groove(bar_start, claps=False, level=1.0):  
        for pos in (0,2): drums.add(D, bar_start+pos*BEAT, 0.95*level)  
        for pos in (0.5,1.5,3): drums.add(T, bar_start+pos*BEAT, 0.45*level, -0.25)  
        for pos in (2.5,3.5): drums.add(tek(0.6), bar_start+pos*BEAT, 0.36*level, 0.25)  
        for i in range(16): drums.add(SH, bar_start + i*0.25*BEAT, (0.13 if i%2==0 else 0.07)*level, 0.45)  
        if claps:  
            for pos in (1,3): drums.add(CL, bar_start+pos*BEAT, 0.26*level, 0.1)  
        low.add(bass(NOTE["D2"]), bar_start, 0.52*level)  
        low.add(bass(NOTE["D2"]), bar_start+2*BEAT, 0.46*level)  
        low.add(bass(NOTE["A1"], 0.35), bar_start+3.5*BEAT, 0.38*level)  

    def pluck(beat, note, dur=1.0, g=0.5, pan=-0.1):  
        melody.add(oud(NOTE[note], max(0.5, dur*BEAT+0.55)), beat*BEAT, g, pan)  
    def strum(beat, notes, g=0.5, gap=0.018):  
        for i,nm in enumerate(notes):  
            melody.add(oud(NOTE[nm],1.9,0.55), beat*BEAT + i*gap, g*(0.9**i), -0.15+0.08*i)  

    # arrangement  
    strum(0, ("D3","A3","D4"), 0.50)  
    low.add(bass(NOTE["D2"],0.8), 0.0,0.5)  
    drums.add(T, 0.0,0.5)  
    fx.add(whoosh(0.34, up=False, lo=(120,700), hi=(700,5000)), 0.27,0.55)  
    drums.add(K, 0.6,1.0)  
    fx.add(noise(0.4,70,900)*np.exp(-tt(0.4)/0.09), 0.6,0.75)  
    fx.add(clang(),0.6,0.085,0.1)  
    low.add(bass(NOTE["D2"],0.9), 0.6,0.5)  

    # bars 2-5 groove + melody  
    for bar in (2,6,10): groove(bar*BEAT, claps=(bar>=6))  
    drums.add(K, 2*BEAT,0.8); drums.add(K, 6*BEAT,0.7); drums.add(K, 10*BEAT,0.7)  
    # melody: D Hijaz style  
    for beat,nm,dur in ((2,"D4",1),(3,"Eb4",.5),(3.5,"F#4",.5),(4,"G4",1),(5,"A4",.5),(5.5,"Gb4",.5),(6,"A4",1),(7,"Bb4",.5),(7.5,"C5",.5)):  
        pluck(beat,nm,dur)  
    for beat,nm,dur in ((8,"A4",1),(9,"G4",.5),(9.5,"F#4",.5),(10,"Eb4",1),(11,"D4",1)): pluck(beat,nm,dur)  
    fx.add(whoosh(0.2),2.4-0.12,0.22); fx.add(whoosh(0.3),3.0-0.2,0.42); fx.add(whoosh(0.26,up=False),6.0-0.14,0.36,-0.3)  
    for i,tm in enumerate((7.2,7.5,7.8)): fx.add(whoosh(0.24,up=i%2==0), tm-0.04,0.30,0.5 if i%2==0 else -0.5)  

    # bar 6 (12.0) end card  
    drums.add(K, 12.0,1.0)  
    bars = [12.0,13.333,14.667]  
    for bar in bars: groove(bar, claps=True, level=0.9)  
    strum(12.0, ("D3","A3","D4","F#4","A4"),0.55)  
    fx.add(riser(1.2), 11.0-0.1,0.24)  
    fx.add(whoosh(0.5, up=False, lo=(90,500), hi=(500,3000)), 12.0-0.05,0.45)  
    # CTA bell  
    bells.add(bell(), 13.5,0.16,0.2); bells.add(bell(1760.0), 13.59,0.07,-0.2)  

    # mixdown  
    def ler(a,c,p): return a + (c-a)*p  
    t = tt(DUR)  
    dr = np.sin(2*math.pi*146.83*t) + 0.6*np.sin(2*math.pi*220.4*t) + 0.35*np.sin(2*math.pi*293.3*t)  
    dr *= (0.75+0.25*np.sin(2*math.pi*0.35*t))*np.clip((t-1.2)/1.5,0,1)*np.clip((DUR-t)/0.8,0,1)  
    pad = np.stack([dr, np.roll(dr,37)],1)*0.028  

    ir_t = tt(1.1)  
    room = []  
    for _ in range(2):  
        ir = band(rng.standard_normal(len(ir_t)),280,5200)*np.exp(-ir_t/0.30)  
        room.append(ir / np.sqrt((ir**2).sum()))  
    send = melody.b*0.9 + bells.b*1.2 + drums.b*0.22 + fx.b*0.45  
    wet = np.zeros_like(send)  
    L = N + len(ir_t)  
    for ch in range(2):  
        wet[:,ch] = np.fft.irfft(np.fft.rfft(send[:,ch],L)*np.fft.rfft(room[ch],L),L)[:N]  

    mix = drums.b*0.80 + melody.b*1.70 + low.b*0.62 + fx.b*0.8 + bells.b + pad + wet*0.34  
    for ch in range(2):  
        X = np.fft.rfft(mix[:,ch]); fr = np.fft.rfftfreq(N,1/SR)  
        mix[:,ch] = np.fft.irfft(X / np.sqrt(1 + (28/np.maximum(fr,1e-3))**8), N)  
    mix = np.tanh(mix*1.15) / np.tanh(1.15)  
    tfade = np.arange(N)/SR  
    mix *= np.clip((DUR - tfade) / 0.12,0,1)[:,None]  
    mix *= 0.80 / np.abs(mix).max()  
    with wave.open(out_path, "wb") as w:  
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)  
        w.writeframes((np.clip(mix,-1,1)*32767).astype("<i2").tobytes())  

# –––––––––––– main  
def main():  
    ap = argparse.ArgumentParser()  
    ap.add_argument("--job", required=True)  
    a = ap.parse_args()  
    with open(a.job) as f: job = json.load(f)  
    out = job["out"]  

    # audio first  
    start = time.time()  
    wav = os.path.join(os.path.dirname(out), "_temp.wav")  
    print("synthesising audio…", flush=True)  
    generate_audio(wav)  
    print(f"audio done {time.time()-start:.1f}s", flush=True)  

    # render frames  
    reel = Reel(job)  
    buf = np.zeros((H,W,4), np.uint8)  
    surf = skia.Surface(W,H)  
    acc = np.zeros((H,W,4), np.uint16)  
    INFO = skia.IageInfo.Make(W,H, skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)  

    n = int(round(DUR*FPS))  
    cmd = ["ffmpeg","-y","-loglevel","error","-","f","rawvideo","-","pix_fmt","bgra","-","s",f"{W}x{H}","-","r",str(FPS),  
           "-","i","-","-","i","wav","-","c:v","libx264","-","preset","slow","-","crf","19","-","pix_fmt","yuv420p",  
           "-","vf","scale=out_color_matrix=bt709:out_range=tv","-","colorspace","bt709","-","color_primaries","bt709",  
           "-","color_trc","bt709","-","c:a","aac","-","b:a","192k","-","t",f"{DUR}","-","movflags","+faststart","out"]  
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)  
    t1 = time.time()  
    for f in range(n):  
        reel.frame(f, buf, surf, acc)  
        ff.stdin.write(buf.tobytes())  
        if f % 30 == 0: print(f"frame {f}/{n}  {time.time()-t1:.0f}s", flush=True)  
    ff.stdin.close()  
    code = ff.wait()  
    os.remove(wav)  
    print(f"render {time.time()-t1:.1f}s, total {time.time()-start:.1f}s, ffmpeg exit {code}", flush=True)  
    sys.exit(code)  

if __name__ == "__main__": main()  
```