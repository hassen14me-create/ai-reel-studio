 8 lines of notes:

- Warm marble palette, ink & saffron text, espresso end card
- Continuous handheld drift + hard cuts on the 100 bpm grid (0.6 s)
- Hook: camera pans down from clean marble, reveals tray, headline pops
- Whip pans with real shutter blur to side & scene close-ups
- Montage: three photos strobe on beat with a big "لذّذ" pulse
- End card: rotating tray cutout on espresso, calligraphy shop name, gold sweep, CTA pill pulses twice
- Synthesized maqsum-style groove (kick, snare, oud, riser, bell) mixed in script
- Skia BGRA premul trick, mirror-padded 2× Lanczos photos, grain + vignette baked

```python
import argparse, json, math, os, subprocess, sys, time, wave
import numpy as np
import skia
from PIL import Image, ImageFilter

W, H, FPS = 1080, 1920, 30
DUR = 15.0
BEAT = 0.6
N = int(round(DUR * FPS))
PAD1, PAD2 = 320, 100
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
INFO = skia.ImageInfo.Make(W, H, skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)

INK = 0xFF1A1614
PAPRIKA = 0xFFD9441B
SAFFRON = 0xFFF2A92A
CREAM = 0xFFFFF4E6
ESPRESSO = 0xFF18100C
GOLD = 0xFFD4AF37

ELL = {
    "top":    {"cx":565.04, "cy":1011.38, "a":447.71, "b":427.0,  "th":math.radians(-156.34)},
    "scene":  {"cx":580.84, "cy":998.54,  "a":476.19, "b":445.29, "th":math.radians(-169.93)},
    "side":   {"cx":564.54, "cy":986.20,  "a":471.15, "b":427.13, "th":math.radians(-172.26)},
}

# ------------------------------------------------------------------ maths
def clamp01(x): return 0.0 if x < 0 else 1.0 if x > 1 else x
def prog(t, a, b): return clamp01((t - a) / (b - a))
def lerp(a, b, p): return a + (b - a) * p
def e_out3(p): return 1 - (1 - p) ** 3
def e_in2(p): return p * p
def e_io(p): return p * p * (3 - 2 * p)
def e_expo(p): return 1.0 if p >= 1 else 1 - 2 ** (-10 * p)
def e_back(p, s=1.9):
    p -= 1
    return 1 + (s + 1) * p ** 3 + s * p ** 2
def pulse(t, t0, tau=0.09): return math.exp(-(t - t0) / tau) if t >= t0 else 0.0
def Tm(x, y): return np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], float)
def Sm(x, y=None): y = x if y is None else y; return np.array([[x, 0, 0], [0, y, 0], [0, 0, 1]], float)
def Rm(rad):
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)
def mat(m): return skia.Matrix.MakeAll(*[float(v) for v in m.flatten()])
def zoom_of(M): return math.sqrt(abs(M[0, 0] * M[1, 1] - M[0, 1] * M[1, 0]))
def cam(fx, fy, z, sx=W / 2, sy=H / 2): return Tm(sx, sy) @ Sm(z) @ Tm(-fx, -fy)

# ------------------------------------------------------------------ photos
def grade(rgb):
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    warm = np.clip((rgb[..., 0] - rgb[..., 2]) * 3.5, 0, 1)
    k = (1 + 0.20 * warm)[..., None]
    out = lum[..., None] + (rgb - lum[..., None]) * k
    out = np.clip(out, 0, 1)
    s = out * out * (3 - 2 * out)
    out = out * 0.76 + s * 0.24
    out[..., 0] *= 1.010; out[..., 2] *= 0.990
    return np.clip(out, 0, 1)

def to_n32(rgb, alpha=None):
    h, w, _ = rgb.shape
    out = np.empty((h, w, 4), np.uint8)
    if alpha is None:
        v = np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8)
        out[..., 3] = 255
    else:
        v = np.clip(rgb * alpha[..., None] * 255 + 0.5, 0, 255).astype(np.uint8)
        out[..., 3] = np.clip(alpha * 255 + 0.5, 0, 255).astype(np.uint8)
    out[..., 0], out[..., 1], out[..., 2] = v[..., 2], v[..., 1], v[..., 0]
    return skia.Image.fromarray(out, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kPremul_AlphaType, copy=True)

def mirror_pad(rgb, pad): return np.pad(rgb, ((pad, pad), (pad, pad), (0, 0)), mode="reflect")

def ell_r(e, xx, yy):
    dx, dy = xx - e["cx"], yy - e["cy"]
    c, s = math.cos(e["th"]), math.sin(e["th"])
    u, v = dx * c + dy * s, -dx * s + dy * c
    return np.sqrt((u / e["a"]) ** 2 + (v / e["b"]) ** 2)

class Photo:
    def __init__(self, path):
        im = Image.open(path).convert("RGB")
        self.w, self.h = im.size
        e = ELL[os.path.splitext(os.path.basename(path))[0]]
        self.e = e; self.R = math.sqrt(e["a"] * e["b"])
        small = im.filter(ImageFilter.UnsharpMask(radius=1.6, percent=55, threshold=2))
        self.rgb = grade(np.asarray(small).astype(np.float32) / 255)
        self.img1 = to_n32(mirror_pad(self.rgb, PAD1))
        big = im.resize((self.w * 2, self.h * 2), Image.LANCZOS)
        big = big.filter(ImageFilter.UnsharpMask(radius=2.8, percent=70, threshold=2))
        self.rgb2 = grade(np.asarray(big).astype(np.float32) / 255)
        self.img2 = to_n32(mirror_pad(self.rgb2, 2 * PAD2))

    def cut(self, k, inset=2.2, feather=1.6):
        e, rgb = self.e, (self.rgb if k == 1 else self.rgb2)
        x0 = max(0, int((e["cx"] - e["a"] - 6) * k))
        x1 = min(self.w * k, int((e["cx"] + e["a"] + 7) * k))
        y0 = max(0, int((e["cy"] - e["a"] - 6) * k))
        y1 = min(self.h * k, int((e["cy"] + e["a"] + 7) * k))
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        d = (1 - ell_r(e, (xx + 0.5) / k - 0.5, (yy + 0.5) / k - 0.5)) * self.R
        alpha = np.clip((d - inset) / feather + 0.5, 0, 1)
        return to_n32(rgb[y0:y1, x0:x1], alpha), x0, y0

# ------------------------------------------------------------------ text
_FONTS = None
def fonts(fonts_dir):
    global _FONTS
    if _FONTS is None:
        prov = skia.textlayout.TypefaceFontProvider()
        for fam, fn in (("Lalezar", "Lalezar-Regular.ttf"), ("Ruqaa", "ArefRuqaa-Bold.ttf"),
                        ("Tajawal", "Tajawal-ExtraBold.ttf"), ("Cairo", "Cairo-Variable.ttf")):
            prov.registerTypeface(skia.Typeface.MakeFromFile(os.path.join(fonts_dir, fn)), fam)
        fc = skia.textlayout.FontCollection()
        fc.setDefaultFontManager(prov)
        _FONTS = fc
    return _FONTS

def offscreen(w, h, fn):
    surf = skia.Surface(int(w), int(h))
    c = surf.getCanvas()
    c.clear(0)
    fn(c)
    return surf.makeImageSnapshot()

class Sprite:
    SS = 1.25
    def __init__(self, runs, fam, size):
        ps = skia.textlayout.ParagraphStyle()
        ps.setTextAlign(skia.textlayout.TextAlign.kCenter)
        b = skia.textlayout.ParagraphBuilder.make(ps, fonts(FONTS_DIR), skia.Unicode())
        for text, color in runs:
            ts = skia.textlayout.TextStyle()
            ts.setFontFamilies([fam]); ts.setFontSize(size * self.SS); ts.setColor(color)
            b.pushStyle(ts); b.addText(text); b.pop()
        p = b.Build(); p.layout(4000)
        pad = 30
        sw, sh = int(p.LongestLine + 2 * pad + 2), int(p.Height + 2 * pad + 2)
        surf = skia.Surface(sw, sh); c = surf.getCanvas(); c.clear(0)
        p.paint(c, pad, pad)
        arr = surf.makeImageSnapshot().toarray(skia.kRGBA_8888_ColorType)
        ys, xs = np.nonzero(arr[..., 3] > 8)
        box = skia.IRect.MakeLTRB(int(xs.min()) - 2, int(ys.min()) - 2, int(xs.max()) + 3, int(ys.max()) + 3)
        self.img = surf.makeImageSnapshot(box)
        self.w = self.img.width() / self.SS
        self.h = self.img.height() / self.SS

    def draw(self, c, cx, cy, scale=1.0, alpha=1.0, rot=0.0):
        if alpha <= 0.003 or scale <= 0.003: return
        paint = skia.Paint(); paint.setAlphaf(clamp01(alpha))
        c.save(); c.translate(cx, cy)
        if rot: c.rotate(rot)
        k = scale / self.SS; c.scale(k, k)
        c.drawImage(self.img, -self.img.width() / 2, -self.img.height() / 2, LINEAR, paint)
        c.restore()

    def in_pill(self, color, pad_x, pad_y):
        k = self.SS
        w, h = (self.w + 2 * pad_x) * k, (self.h + 2 * pad_y) * k
        m = 40 * k
        def paint(c):
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(m, m, w, h), h / 2, h / 2)
            sh = skia.Paint(AntiAlias=True, Color=0x50000000)
            sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 12 * k))
            c.save(); c.translate(-4 * k, 8 * k); c.drawRRect(rr, sh); c.restore()
            c.drawRRect(rr, skia.Paint(AntiAlias=True, Color=color))
            c.drawImage(self.img, m + w / 2 - self.img.width() / 2, m + h / 2 - self.img.height() / 2 + 2 * k)
        out = Sprite.__new__(Sprite)
        out.img = offscreen(w + 2 * m, h + 2 * m, paint)
        out.w = out.img.width() / k
        out.h = out.img.height() / k
        return out

# ------------------------------------------------------------------ film
class Film:
    T_A, T_B, T_C, T_D = 3.6, 5.4, 7.2, 10.8
    T_NAME, T_RULE, T_SWEEP, T_CTA = 11.4, 11.7, 12.0, 13.2
    END_CY, END_R = 1060, 410

    def __init__(self, job):
        global FONTS_DIR
        FONTS_DIR = job["fonts_dir"]
        self.top = Photo(job["photos"]["top"])
        self.scene = Photo(job["photos"]["scene"])
        self.side = Photo(job["photos"]["side"])
        self.cut2, self.cx0, self.cy0 = self.top.cut(2)

        # sprites
        self.t_hook = Sprite([("شنو تريد تاكل؟", INK)], "Lalezar", 220)
        self.t_head = Sprite([("دجاج مشوي", INK)], "Lalezar", 190)
        self.t_rice = Sprite([("بالأرز", CREAM)], "Lalezar", 90).in_pill(PAPRIKA, 36, 8)
        self.t_yum  = Sprite([("لذيذ", CREAM)], "Lalezar", 260)
        self.t_shop = Sprite([("مطعم الواحة", CREAM)], "Ruqaa", 185)
        self.t_cta  = Sprite([("اطلب هسه", ESPRESSO)], "Tajawal", 68).in_pill(SAFFRON, 60, 28)

        # shadow
        e = self.top.e
        margin = 300; ss = int(2 * max(e["a"], e["b"]) + margin)
        def sh_fn(c):
            c.translate(ss / 2, ss / 2); c.rotate(math.degrees(e["th"]))
            p = skia.Paint(AntiAlias=True, Color=skia.Color(16, 14, 20, 190))
            p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 34))
            c.drawOval(skia.Rect.MakeLTRB(-e["a"], -e["b"], e["a"], e["b"]), p)
        self.shadow = offscreen(ss, ss, sh_fn)
        self.sh_s = ss

        # end bg
        def bg_fn(c):
            c.drawColor(ESPRESSO)
            glow = skia.Paint()
            glow.setShader(skia.GradientShader.MakeRadial(
                (W / 2, self.END_CY), 1050,
                [skia.Color(190, 100, 40, 130), skia.Color(90, 45, 18, 70), skia.Color(30, 15, 8, 0)],
                [0.0, 0.45, 1.0]))
            c.drawPaint(glow)
        self.end_bg = offscreen(W, H, bg_fn)

        # grain + vignette
        rng = np.random.default_rng(7)
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        d = np.sqrt(((xx - W / 2) / (W * 0.80)) ** 2 + ((yy - H * 0.50) / (H * 0.64)) ** 2)
        vig = np.clip((d - 0.52) / 0.70, 0, 1) ** 1.8 * 0.22
        self.film = []
        for _ in range(5):
            n = rng.standard_normal((H, W)).astype(np.float32)
            for ax in (0, 1): n = 0.25 * np.roll(n, 1, ax) + 0.5 * n + 0.25 * np.roll(n, -1, ax)
            n *= 0.045
            a = 1 - (1 - vig) * (1 - np.abs(n))
            o = np.empty((H, W, 4), np.uint8)
            o[..., 0] = o[..., 1] = o[..., 2] = np.clip(np.maximum(n, 0) * 255 + 0.5, 0, 255).astype(np.uint8)
            o[..., 3] = np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8)
            self.film.append(skia.Image.fromarray(o, colorType=skia.kBGRA_8888_ColorType,
                                                  alphaType=skia.kPremul_AlphaType, copy=True))

    def draw_photo(self, c, ph, M, alpha=1.0):
        p = skia.Paint(); p.setAlphaf(clamp01(alpha))
        big = zoom_of(M) > 1.02
        c.save()
        if big:
            c.concat(mat(M @ Sm(0.5)))
            c.drawImage(ph.img2, -2 * PAD2, -2 * PAD2, LINEAR, p)
        else:
            c.concat(mat(M))
            c.drawImage(ph.img1, -PAD1, -PAD1, LINEAR, p)
        c.restore()

    def draw_tray(self, c, deg, alpha=1.0):
        p = skia.Paint(); p.setAlphaf(clamp01(alpha))
        img = self.cut2
        tx = self.cx0 - 2 * self.top.e["cx"]
        ty = self.cy0 - 2 * self.top.e["cy"]
        k = self.END_R / self.top.R
        M = Tm(W / 2, self.END_CY) @ Sm(k / 2) @ Rm(math.radians(deg)) @ Tm(tx, ty)
        c.save(); c.concat(mat(M)); c.drawImage(img, 0, 0, LINEAR, p); c.restore()

    def draw_shadow(self, c, deg, alpha=1.0):
        p = skia.Paint(); p.setAlphaf(clamp01(alpha) * 0.45)
        k = self.END_R / self.top.R
        M = Tm(W / 2 + 16, self.END_CY + 20) @ Sm(k) @ Rm(math.radians(deg)) @ Tm(-self.sh_s / 2, -self.sh_s / 2)
        c.save(); c.concat(mat(M)); c.drawImage(self.shadow, 0, 0, LINEAR, p); c.restore()

    def finish(self, c, f):
        c.drawImage(self.film[f % len(self.film)], 0, 0)

    # ---------------- A: hook & hero (top)
    def cam_a(self, t):
        fx = 565 + 8 * math.sin(t * 0.6)
        if t < 0.9:
            fy = lerp(-180, 1011, e_out3(t / 0.9))
        else:
            fy = 1011 + 12 * math.sin(t * 0.4)
        z = 1.0 + 0.24 * e_io(prog(t, 0.9, self.T_A))
        return cam(fx, fy, z)

    def scene_a(self, c, t):
        self.draw_photo(c, self.top, self.cam_a(t))
        if t < 1.1:
            k = e_back(prog(t, 0.12, 0.55), 2.0)
            a = 1 - prog(t, 0.85, 1.05)
            self.t_hook.draw(c, W / 2, 320, scale=lerp(0.75, 1.0, k), alpha=a)
        else:
            k = e_expo(prog(t, 1.2, 1.6))
            a = prog(t, 1.2, 1.35) * (1 - prog(t, self.T_A - 0.15, self.T_A - 0.05))
            self.t_head.draw(c, W / 2, lerp(430, 330, k), scale=lerp(0.9, 1.0, k), alpha=a)
        if t >= 2.0:
            k = e_back(prog(t, 2.0, 2.35), 2.2)
            a = prog(t, 2.0, 2.1) * (1 - prog(t, self.T_A - 0.15, self.T_A - 0.05))
            self.t_rice.draw(c, 280, 490, scale=k, rot=-8, alpha=a)

    # ---------------- B: side
    def cam_b(self, t):
        p = prog(t, self.T_A, self.T_A + 0.35)
        wx = -520 * (1 - e_expo(p))
        fx = lerp(564, 560, prog(t, self.T_A, self.T_B))
        fy = lerp(986, 994, prog(t, self.T_A, self.T_B))
        z = lerp(1.55, 1.74, e_io(prog(t, self.T_A, self.T_B)))
        return cam(fx, fy, z, W / 2 + wx, H / 2)

    def scene_b(self, c, t):
        self.draw_photo(c, self.side, self.cam_b(t))

    # ---------------- C: scene
    def cam_c(self, t):
        p = prog(t, self.T_B, self.T_B + 0.40)
        wx = 580 * (1 - e_expo(p))
        fx = lerp(581, 578, prog(t, self.T_B, self.T_C))
        fy = lerp(999, 1008, prog(t, self.T_B, self.T_C))
        z = lerp(1.32, 1.48, e_io(prog(t, self.T_B, self.T_C)))
        return cam(fx, fy, z, W / 2 + wx, H / 2)

    def scene_c(self, c, t):
        self.draw_photo(c, self.scene, self.cam_c(t))

    # ---------------- D: montage
    def scene_d(self, c, t):
        cycle = (t - self.T_C) / 0.6
        idx = int(cycle) % 3
        ph = (self.top, self.side, self.scene)[idx]
        beat_t = (t - self.T_C) % 0.6
        punch = 1 + 0.055 * (1 - e_expo(prog(beat_t, 0, 0.12)))
        base_z = {0: 1.26, 1: 1.62, 2: 1.38}[idx]
        z = base_z * punch
        self.draw_photo(c, ph, cam(ph.e["cx"], ph.e["cy"], z))
        # big word
        a = prog(t, self.T_C + 0.2, self.T_C + 0.4) * (1 - prog(t, self.T_D - 0.3, self.T_D - 0.1))
        scl = 1 + 0.06 * (pulse(t, self.T_C + 0.6, 0.10) + pulse(t, self.T_C + 1.2, 0.10) + pulse(t, self.T_C + 1.8, 0.10) +
                          pulse(t, self.T_C + 2.4, 0.10))
        self.t_yum.draw(c, W / 2, 300, scale=scl, alpha=a)

    # ---------------- E: end card
    def scene_e(self, c, t):
        c.drawImage(self.end_bg, 0, 0, LINEAR)
        deg = 2.2 * max(0.0, t - self.T_D)
        self.draw_shadow(c, deg, alpha=0.9)
        self.draw_tray(c, deg, alpha=1.0)
        # shop name
        k = e_out3(prog(t, self.T_NAME, self.T_NAME + 0.5))
        if k:
            self.t_shop.draw(c, W / 2, 350 + 30 * (1 - k), scale=lerp(0.92, 1.0, k), alpha=k)
        # gold rule
        ln = e_out3(prog(t, self.T_RULE, self.T_RULE + 0.5))
        if ln:
            lp = skia.Paint(AntiAlias=True, Color=GOLD, StrokeWidth=4,
                            Style=skia.Paint.kStroke_Style, StrokeCap=skia.Paint.kRound_Cap)
            y = 510
            c.drawLine(W / 2 - 24 - 160 * ln, y, W / 2 - 24, y, lp)
            c.drawLine(W / 2 + 24, y, W / 2 + 24 + 160 * ln, y, lp)
            d = skia.Path()
            d.moveTo(W / 2, y - 10); d.lineTo(W / 2 + 10, y); d.lineTo(W / 2, y + 10); d.lineTo(W / 2 - 10, y); d.close()
            dp = skia.Paint(AntiAlias=True, Color=GOLD); dp.setAlphaf(ln); c.drawPath(d, dp)
        # sweep
        sw = prog(t, self.T_SWEEP, self.T_SWEEP + 0.6)
        if 0 < sw < 1 and k:
            c.saveLayer()
            self.t_shop.draw(c, W / 2, 350, alpha=1.0)
            x = lerp(W / 2 + self.t_shop.w / 2 + 140, W / 2 - self.t_shop.w / 2 - 140, sw)
            sp = skia.Paint(); sp.setBlendMode(skia.BlendMode.kSrcIn)
            sp.setShader(skia.GradientShader.MakeLinear(
                [(x - 100, 0), (x + 100, 50)],
                [0x00FFFFFF, 0xFFFFD98A, 0x00FFFFFF], [0.0, 0.5, 1.0]))
            c.drawPaint(sp); c.restore()
        # CTA
        if t >= self.T_CTA:
            k2 = e_back(prog(t, self.T_CTA, self.T_CTA + 0.36), 2.2)
            k2 *= 1 + 0.08 * (pulse(t, self.T_CTA + 0.6, 0.11) + pulse(t, self.T_CTA + 1.2, 0.11))
            self.t_cta.draw(c, W / 2, 570, scale=k2)

    # ---------------- frame dispatcher
    def draw(self, c, t, f):
        if t < self.T_A:       self.scene_a(c, t)
        elif t < self.T_B:     self.scene_b(c, t)
        elif t < self.T_C:     self.scene_c(c, t)
        elif t < self.T_D:     self.scene_d(c, t)
        else:                  self.scene_e(c, t)
        self.finish(c, f)

    FAST = ((0.0, 0.9, 6), (3.45, 3.95, 14), (5.25, 5.95, 14),
            (7.05, 7.35, 8), (7.65, 7.95, 8), (8.25, 8.55, 8),
            (9.45, 9.75, 8), (10.5, 10.95, 8))
    CUTS = (3.6, 5.4, 7.2, 7.8, 8.4, 9.0, 9.6, 10.2, 10.8)

    def frame(self, f, buf, surf, acc):
        t = f / FPS
        n = max([k for a, b, k in self.FAST if a <= t <= b] or [1])
        self.sub_dt = 0.0
        if n > 1:
            half = 0.28 / FPS
            lo, hi = max(0.0, t - half), t + half
            for cut in self.CUTS:
                if lo < cut <= t: lo, hi = cut, cut + 2 * half
                elif t < cut < hi: lo, hi = cut - 2 * half, cut - 1e-4
            self.sub_dt = (hi - lo) / n
            acc[:] = 0
            for i in range(n):
                c = surf.getCanvas(); c.clear(0xFF000000)
                self.draw(c, lo + (i + 0.5) * self.sub_dt, f)
                surf.readPixels(INFO, buf, W * 4, 0, 0)
                np.add(acc, buf, out=acc)
            np.copyto(buf, ((acc + n // 2) // n).astype(np.uint8))
        else:
            c = surf.getCanvas(); c.clear(0xFF000000)
            self.draw(c, t, f)
            surf.readPixels(INFO, buf, W * 4, 0, 0)

# ------------------------------------------------------------------ audio
SR = 48000
rng = np.random.default_rng(9)

def tt(sec): return np.arange(int(sec * SR)) / SR

def band(x, lo, hi):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    m = 1 / np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** 6) / np.sqrt(1 + (f / hi) ** 6)
    return np.fft.irfft(X * m, len(x))

def noise(sec, lo, hi):
    y = band(rng.standard_normal(int(sec * SR)), lo, hi)
    return y / (np.abs(y).max() + 1e-9)

def attack(x, ms=3.0):
    n = min(len(x), int(SR * ms / 1000))
    x = x.copy(); x[:n] *= np.linspace(0, 1, n); return x

def kick():
    t = tt(0.35)
    f = 55 + 95 * np.exp(-t / 0.028)
    s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.16)
    c = noise(0.35, 800, 7000) * np.exp(-t / 0.0035) * 0.5
    return attack(s + c, 1.0)

def snare():
    t = tt(0.22)
    n = noise(0.22, 180, 5500) * np.exp(-t / 0.055)
    tone = np.sin(2 * np.pi * 210 * t) * np.exp(-t / 0.035) * 0.45
    return attack((n + tone) / np.abs(n + tone).max(), 0.8)

def hihat():
    t = tt(0.05)
    return attack(noise(0.05, 6500, 16000) * np.exp(-t / 0.015), 3.0)

def bass_note(f0, sec=0.45):
    t = tt(sec)
    s = np.sin(2 * np.pi * f0 * t) + 0.35 * np.sin(4 * np.pi * f0 * t) * np.exp(-t / 0.14)
    return attack(s * np.exp(-t / 0.25), 4.0)

def pluck(f0, sec=0.9):
    n = int(round(SR / f0))
    x = rng.uniform(-1, 1, n)
    for _ in range(3): x = 0.5 * (x + np.roll(x, 1))
    x -= x.mean(); x /= np.abs(x).max() + 1e-9
    g = 0.996
    periods = int(sec * SR / n) + 2
    out = np.empty(periods * n)
    for k in range(periods):
        out[k * n:(k + 1) * n] = x
        x = g * (0.5 * x + 0.5 * np.roll(x, 1))
    out = out[:int(sec * SR)]
    t = tt(sec)[:len(out)]
    out *= np.exp(-t / 0.55)
    return attack(out / np.abs(out).max(), 1.2)

def bell(f0=1174.66):
    t = tt(1.4)
    s = np.sin(2 * np.pi * f0 * t + 1.4 * np.exp(-t / 0.22) * np.sin(2 * np.pi * f0 * 1.41 * t)) * np.exp(-t / 0.4)
    s += 0.35 * np.sin(2 * np.pi * f0 * 2 * t) * np.exp(-t / 0.16)
    return attack(s, 2.0)

def whoosh(sec, up=True):
    t = tt(sec); p = t / sec
    env = np.sin(np.pi * np.clip(p, 0, 1)) ** 2
    a, b = noise(sec, 150, 900), noise(sec, 900, 5000)
    m = p if up else 1 - p
    return (a * (1 - m) + b * m * 0.85) * env

def riser(sec):
    t = tt(sec); p = t / sec
    f = 360 * (5.0 ** p)
    s = 0.22 * np.sin(2 * np.pi * np.cumsum(f) / SR) * p ** 2
    s += noise(sec, 3000, 13000) * p ** 2.5 * 0.85
    return s

NOTE = {"A2":110.0,"D3":146.83,"F#3":184.99,"G3":196.00,"A3":220.0,
        "C4":261.63,"D4":293.66,"F#4":369.99,"G4":392.00,"A4":440.0,"D5":587.33}

def build_audio(out_wav):
    Ns = int(SR * DUR)
    bus = np.zeros((Ns, 2))
    def add(sig, t0, gain=1.0, pan=0.0):
        i0 = int(round(t0 * SR))
        if i0 >= Ns: return
        seg = sig[:Ns - i0]
        a = (pan + 1) * math.pi / 4
        bus[i0:i0 + len(seg), 0] += seg * gain * math.cos(a)
        bus[i0:i0 + len(seg), 1] += seg * gain * math.sin(a)

    for bar in range(0, 26):
        t = bar * BEAT
        add(kick(), t, 0.95)
        add(bass_note(NOTE["D3"]), t, 0.50)
        add(hihat(), t + BEAT / 2, 0.26, pan=0.25)
        if bar % 2 == 1:
            add(hihat(), t + BEAT / 4, 0.14, pan=-0.2)
            add(hihat(), t + 3 * BEAT / 4, 0.14, pan=-0.2)
        if bar % 4 == 2:
            add(snare(), t, 0.72, pan=0.05)

    # melody
    melody = [(1.2,"D4"),(1.8,"A4"),(2.4,"G4"),(3.0,"F#4"),(3.6,"D4"),
              (4.2,"A4"),(4.8,"G4"),(5.4,"F#4"),(6.0,"D4"),(6.6,"A4"),
              (7.2,"D4"),(7.8,"F#4"),(8.4,"G4"),(9.0,"A4"),(9.6,"D4"),(10.2,"F#4"),
              (12.0,"D4"),(12.6,"A4")]
    for t, n in melody:
        add(pluck(NOTE[n], 0.85), t, 0.44, pan=-0.15)

    # strums / hits
    add(pluck(NOTE["D3"], 1.1), 10.8, 0.38, pan=-0.2)
    add(pluck(NOTE["A3"], 1.1), 10.85, 0.36, pan=-0.1)
    add(pluck(NOTE["D4"], 1.1), 10.9, 0.36, pan=0.0)
    add(pluck(NOTE["F#4"],1.1),10.95,0.34, pan=0.1)

    # FX
    add(whoosh(0.32, up=False), 3.45, 0.40, pan=-0.3)
    add(whoosh(0.32, up=True),  5.30, 0.40, pan=0.3)
    add(whoosh(0.20, up=False), 7.10, 0.28, pan=-0.4)
    add(whoosh(0.20, up=True),  7.70, 0.28, pan=0.4)
    add(whoosh(0.20, up=False), 8.30, 0.28, pan=-0.4)
    add(whoosh(0.20, up=True),  9.50, 0.28, pan=0.4)
    add(riser(1.2), 9.6, 0.30)
    add(noise(0.4, 250, 1200) * np.exp(-tt(0.4) / 0.08), 10.8, 0.55)
    add(bell(1174.66), 13.2, 0.18, pan=0.2)
    add(bell(1760.0), 13.29, 0.08, pan=-0.2)

    # tiny room via simple delay
    wet = np.zeros_like(bus)
    for ch in range(2):
        dly = int((0.032 + ch * 0.014) * SR)
        wet[dly:, ch] += bus[:-dly, ch] * 0.18
        wet[dly * 2:, ch] += bus[:-dly * 2, ch] * 0.08
    bus += wet

    # high-pass, limit, fade
    for ch in range(2):
        X = np.fft.rfft(bus[:, ch])
        f = np.fft.rfftfreq(Ns, 1 / SR)
        bus[:, ch] = np.fft.irfft(X / np.sqrt(1 + (28 / np.maximum(f, 1e-3)) ** 8), Ns)
    bus = np.tanh(bus * 1.15) / np.tanh(1.15)
    t = np.arange(Ns) / SR
    bus *= np.clip((DUR - t) / 0.12, 0, 1)[:, None]
    peak = np.abs(bus).max()
    if peak: bus *= 0.82 / peak
    with wave.open(out_wav, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(bus, -1, 1) * 32767).astype("<i2").tobytes())

# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    args = ap.parse_args()
    job = json.load(open(args.job, encoding="utf-8"))

    t0 = time.time()
    tmp_audio = "tmp_audio.wav"
    build_audio(tmp_audio)
    print(f"audio {time.time() - t0:.1f} s", flush=True)

    film = Film(job)
    buf = np.zeros((H, W, 4), np.uint8)
    surf = skia.Surface(W, H)
    acc = np.zeros((H, W, 4), np.uint16)
    print(f"setup {time.time() - t0:.1f} s", flush=True)

    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS), "-thread_queue_size", "512", "-i", "-",
           "-i", tmp_audio,
           "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-pix_fmt", "yuv420p",
           "-vf", "scale=out_color_matrix=bt709:out_range=tv",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-c:a", "aac", "-b:a", "192k", "-t", f"{DUR}", "-movflags", "+faststart",
           job["out"]]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t1 = time.time()
    for f in range(N):
        film.frame(f, buf, surf, acc)
        ff.stdin.write(buf.tobytes())
        if f % 90 == 0:
            print(f"frame {f}/{N}  {time.time() - t1:.0f} s", flush=True)
    ff.stdin.close()
    rc = ff.wait()
    try: os.remove(tmp_audio)
    except Exception: pass
    print(f"render {time.time() - t1:.1f} s  total {time.time() - t0:.1f} s  ffmpeg {rc}", flush=True)
    sys.exit(rc)

if __name__ == "__main__":
    main()
```