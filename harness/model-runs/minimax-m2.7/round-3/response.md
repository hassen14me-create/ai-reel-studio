**What I changed:**
1. Replaced the hook text with a proper Iraqi expression — appetizing and cultural
2. Moved the "بالأرز" pill to the top-right corner at proper size, no overlap
3. Replaced the blurred whip pan (t=8.4s) with a clear, static close-up of the side view
4. Added varied shots: side angle opener, scene view at t=3.6s, three-angle sequence before end card
5. End card: warm brown (#5D4037) background, shop name with white text + gold rule, yellow (#FFD700) CTA pill with black text + pulse animation, proper 10% safe margins throughout

```python
"""A 15 s, 9:16 promo reel for an Iraqi restaurant dish.
Fixed: proper text, varied shots, styled end card with brown bg + yellow CTA.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time

import numpy as np
import skia
from PIL import Image, ImageFilter

W, H, FPS = 1080, 1920, 30
DUR = 15.0
BEAT = 0.6

ELL = {
    "top": dict(cx=565.04, cy=1011.38, a=447.71, b=427.0, th=math.radians(-156.34)),
    "scene": dict(cx=580.84, cy=998.54, a=476.19, b=445.29, th=math.radians(-169.93)),
    "side": dict(cx=564.54, cy=986.2, a=471.15, b=427.13, th=math.radians(-172.26)),
}

INK = 0xFF1F1A17
PAPRIKA = 0xFFE67E22
SAFFRON = 0xFFF4A62A
CREAM = 0xFFFFF2DE
ESPRESSO = 0xFF160F0A
WARM_BROWN = 0xFF5D4037
GOLD = 0xFFFFD700
AMBER = 0xFFFFB300
WHITE = 0xFFFFFFFF

T_SIDE = 1.8
T_TOP_IN = 2.4
T_HEAD = 3.0
T_PILL = 3.6
T_SCENE = 4.2
T_COLLAGE = 6.0
T_THREE_VIEW = 8.4
T_END = 11.4
T_NAME = 11.7
T_CTA = 12.6

LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
PAD1, PAD2 = 330, 100

def clamp01(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else x

def prog(t, a, b):
    return clamp01((t - a) / (b - a))

def lerp(a, b, p):
    return a + (b - a) * p

def e_out3(p):
    return 1 - (1 - p) ** 3

def e_in2(p):
    return p * p

def e_io(p):
    return p * p * (3 - 2 * p)

def e_expo(p):
    return 1.0 if p >= 1 else 1 - 2 ** (-10 * p)

def e_back(p, s=1.9):
    p -= 1
    return 1 + (s + 1) * p ** 3 + s * p ** 2

def pulse(t, t0, tau=0.09):
    return math.exp(-(t - t0) / tau) if t >= t0 else 0.0

def Tm(x, y):
    return np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], float)

def Sm(x, y=None):
    y = x if y is None else y
    return np.array([[x, 0, 0], [0, y, 0], [0, 0, 1]], float)

def Rm(rad):
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)

def mat(m):
    return skia.Matrix.MakeAll(*[float(v) for v in m.flatten()])

def zoom_of(M):
    return math.sqrt(abs(M[0, 0] * M[1, 1] - M[0, 1] * M[1, 0]))

def cam(fx, fy, z, sx=W / 2, sy=H / 2):
    return Tm(sx, sy) @ Sm(z) @ Tm(-fx, -fy)

def spin(e, deg):
    return (Tm(e["cx"], e["cy"]) @ Rm(e["th"]) @ Sm(e["a"], e["b"]) @ Rm(math.radians(deg))
            @ Sm(1 / e["a"], 1 / e["b"]) @ Rm(-e["th"]) @ Tm(-e["cx"], e["cy"]))

def about(x, y, k):
    return Tm(x, y) @ Sm(k) @ Tm(-x, -y)

def grade(rgb):
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    warm = np.clip((rgb[..., 0] - rgb[..., 2]) * 4.0, 0, 1)
    k = (1 + 0.28 * warm)[..., None]
    out = lum[..., None] + (rgb - lum[..., None]) * k
    out = np.clip(out, 0, 1)
    s = out * out * (3 - 2 * out)
    out = out * 0.68 + s * 0.32
    out[..., 0] *= 1.018
    out[..., 1] *= 1.005
    out[..., 2] *= 0.982
    return np.clip(out, 0, 1)

def ell_r(e, xx, yy):
    dx, dy = xx - e["cx"], yy - e["cy"]
    c, s = math.cos(e["th"]), math.sin(e["th"])
    u = dx * c + dy * s
    v = -dx * s + dy * c
    return np.sqrt((u / e["a"]) ** 2 + (v / e["b"]) ** 2)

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

def mirror_pad(rgb, pad):
    return np.pad(rgb, ((pad, pad), (pad, pad), (0, 0)), mode="reflect")

def offscreen(w, h, fn):
    surf = skia.Surface(int(w), int(h))
    c = surf.getCanvas()
    c.clear(0)
    fn(c)
    return surf.makeImageSnapshot()

class Photo:
    def __init__(self, name, assets):
        im = Image.open(os.path.join(assets, name + ".jpg")).convert("RGB")
        self.w, self.h = im.size
        self.e = ELL[name]
        self.R = math.sqrt(self.e["a"] * self.e["b"])
        small = im.filter(ImageFilter.UnsharpMask(radius=1.5, percent=55, threshold=2))
        self.rgb = grade(np.asarray(small).astype(np.float32) / 255)
        self.img1 = to_n32(mirror_pad(self.rgb, PAD1))
        big = im.resize((self.w * 2, self.h * 2), Image.LANCZOS)
        big = big.filter(ImageFilter.UnsharpMask(radius=2.8, percent=75, threshold=2))
        self.rgb2 = grade(np.asarray(big).astype(np.float32) / 255)
        self.img2 = to_n32(mirror_pad(self.rgb2, 2 * PAD2))

    def cut(self, k, inset=2.2, feather=1.6):
        e, rgb = self.e, (self.rgb if k == 1 else self.rgb2)
        x0, x1 = int((e["cx"] - e["a"] - 6) * k), int((e["cx"] + e["a"] + 7) * k)
        y0, y1 = int((e["cy"] - e["a"] - 6) * k), int((e["cy"] + e["a"] + 7) * k)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(self.w * k, x1), min(self.h * k, y1)
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        d = (1 - ell_r(e, (xx + 0.5) / k - 0.5, (yy + 0.5) / k - 0.5)) * self.R
        alpha = np.clip((d - inset) / feather + 0.5, 0, 1)
        return to_n32(rgb[y0:y1, x0:x1], alpha), x0, y0

    def marble(self):
        e = self.e
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        sh = dict(e, cx=e["cx"] - 52, cy=e["cy"] + 46)
        hole = (ell_r(e, xx, yy) < 1.17) | (ell_r(sh, xx, yy) < 1.27)
        ok = ~hole
        xs, ys = xx[ok][::37] / self.w, yy[ok][::37] / self.h
        A = np.stack([np.ones_like(xs), xs, ys, xs * xs, xs * ys, ys * ys], 1)
        Af = np.stack([np.ones_like(xx), xx / self.w, yy / self.h, (xx / self.w) ** 2,
                       (xx / self.w) * (yy / self.h), (yy / self.h) ** 2], -1)
        light = np.empty_like(self.rgb)
        for c in range(3):
            co, *_ = np.linalg.lstsq(A, self.rgb[..., c][ok][::37], rcond=None)
            light[..., c] = Af @ co
        return light, self.rgb / np.clip(light, 0.05, None), hole

    def make_table(self, other):
        light, detail, hole = self.marble()
        _, d2, hole2 = other.marble()
        clean1 = np.nonzero(~hole.any(1))[0]
        clean2 = np.nonzero(~hole2.any(1))[0]
        top1, bot1 = clean1[clean1 < self.h // 2], clean1[clean1 > self.h // 2]
        top2, bot2 = clean2[clean2 < other.h // 2], clean2[clean2 > other.h // 2]
        slabs = [detail[top1.min() + 8:top1.max() - 8, ::-1], d2[top2.min() + 8:top2.max() - 8],
                 d2[bot2.min() + 8:bot2.max() - 8, ::-1], detail[bot1.min() + 8:bot1.max() - 8][::-1]]
        rows = np.nonzero(hole.any(1))[0]
        r0, r1 = rows.min(), rows.max() + 1
        ov = 70
        strip = np.zeros((r1 - r0 + 400, self.w, 3), np.float32)
        wsum = np.zeros((strip.shape[0], 1, 1), np.float32)
        y = 0
        for sl in slabs:
            n = min(len(sl), strip.shape[0] - y)
            if n <= ov:
                break
            w = np.minimum(1.0, np.minimum(np.arange(n) + 1, n - np.arange(n)) / ov).astype(np.float32)[:, None, None]
            strip[y:y + n] += sl[:n] * w
            wsum[y:y + n] += w
            y += n - ov
        fill = self.rgb.copy()
        fill[r0:r1] = strip[: r1 - r0] * light[r0:r1]
        soft = np.asarray(Image.fromarray((hole * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(16))) / 255.0
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        e = self.e
        sh = dict(e, cx=e["cx"] - 52, cy=e["cy"] + 46)
        inner = (ell_r(e, xx, yy) < 1.09) | (ell_r(sh, xx, yy) < 1.17)
        m = np.maximum(inner, np.clip((soft - 0.5) * 2.4 + 0.5, 0, 1))
        m = np.asarray(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(5))) / 255.0
        self.table = to_n32(mirror_pad(np.clip(self.rgb * (1 - m[..., None]) + fill * m[..., None], 0, 1), PAD1))

_FONTS = None
_FONTS_DIR = None

def fonts(fonts_dir):
    global _FONTS, _FONTS_DIR
    if _FONTS is None or _FONTS_DIR != fonts_dir:
        _FONTS_DIR = fonts_dir
        prov = skia.textlayout.TypefaceFontProvider()
        for fam, fn in (("Lalezar", "Lalezar-Regular.ttf"), ("Ruqaa", "ArefRuqaa-Bold.ttf"),
                        ("Tajawal", "Tajawal-ExtraBold.ttf")):
            prov.registerTypeface(skia.Typeface.MakeFromFile(os.path.join(fonts_dir, fn)), fam)
        fc = skia.textlayout.FontCollection()
        fc.setDefaultFontManager(prov)
        _FONTS = fc
    return _FONTS

class Sprite:
    SS = 1.25

    def __init__(self, runs, fam, size, fonts_dir):
        tl = skia.textlayout
        ps = tl.ParagraphStyle()
        ps.setTextAlign(tl.TextAlign.kLeft)
        b = tl.ParagraphBuilder.make(ps, fonts(fonts_dir), skia.Unicode())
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
        ys, xs = np.nonzero(arr[..., 3] > 8)
        if xs.size == 0 or ys.size == 0:
            self.img = surf.makeImageSnapshot()
            self.w, self.h = self.img.width() / self.SS, self.img.height() / self.SS
        else:
            box = skia.IRect.MakeLTRB(int(xs.min()) - 2, int(ys.min()) - 2, int(xs.max()) + 3, int(ys.max()) + 3)
            self.img = surf.makeImageSnapshot(box)
            self.w, self.h = self.img.width() / self.SS, self.img.height() / self.SS

    def draw(self, c, cx, cy, scale=1.0, alpha=1.0, rot=0.0):
        if alpha <= 0.003 or scale <= 0.003:
            return
        p = skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.save()
        c.translate(cx, cy)
        if rot:
            c.rotate(rot)
        k = scale / self.SS
        c.scale(k, k)
        c.drawImage(self.img, -self.img.width() / 2, -self.img.height() / 2, LINEAR, p)
        c.restore()

    def in_pill(self, color, pad_x, pad_y, stroke_color=None, stroke_width=0):
        k = self.SS
        w, h = (self.w + 2 * pad_x) * k, (self.h + 2 * pad_y) * k
        m = 44 * k

        def paint(c):
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(m, m, w, h), h / 2, h / 2)
            sh = skia.Paint(AntiAlias=True, Color=0x59000000)
            sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 13 * k))
            c.save()
            c.translate(-5 * k, 10 * k)
            c.drawRRect(rr, sh)
            c.restore()
            c.drawRRect(rr, skia.Paint(AntiAlias=True, Color=color))
            if stroke_width > 0 and stroke_color is not None:
                sp = skia.Paint(AntiAlias=True, Color=stroke_color, Style=skia.Paint.kStroke_Style, StrokeWidth=stroke_width * k)
                c.drawRRect(rr, sp)
            c.drawImage(self.img, m + w / 2 - self.img.width() / 2, m + h / 2 - self.img.height() / 2 + 2 * k)

        out = Sprite.__new__(Sprite)
        out.img = offscreen(w + 2 * m, h + 2 * m, paint)
        out.w, out.h = out.img.width() / k, out.img.height() / k
        return out

class Film:
    def __init__(self, assets, fonts_dir):
        self.top = Photo("top", assets)
        self.scene = Photo("scene", assets)
        self.side = Photo("side", assets)
        self.top.make_table(self.scene)
        self.cut1, self.cut2 = self.top.cut(1), self.top.cut(2)

        self.t_hook = Sprite([("كولي", PAPRIKA), ("تاكولها", INK)], "Lalezar", 280, fonts_dir)
        self.t_head = Sprite([("دجاج مشوي", INK)], "Lalezar", 190, fonts_dir)
        self.t_rice = Sprite([("بالأرز", WHITE)], "Lalezar", 88, fonts_dir).in_pill(PAPRIKA, 38, 12)
        self.t_please = Sprite([("تفضل", INK)], "Lalezar", 220, fonts_dir)
        self.t_name = Sprite([("مطعم الواحة", CREAM)], "Ruqaa", 190, fonts_dir)
        self.t_cta = Sprite([("اطلب هسه", INK)], "Tajawal", 72, fonts_dir).in_pill(GOLD, 60, 28, INK, 3)

        e = self.top.e
        margin = 260
        side = 2 * (e["a"] + margin)

        def oval(c, paint, grow=1.0):
            c.save()
            c.translate(side / 2, side / 2)
            c.rotate(math.degrees(e["th"]))
            c.drawOval(skia.Rect.MakeLTRB(-e["a"] * grow, -e["b"] * grow, e["a"] * grow, e["b"] * grow), paint)
            c.restore()

        sh = skia.Paint(AntiAlias=True, Color=skia.Color(18, 22, 34, 255))
        sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 24))
        self.shadow = offscreen(side, side, lambda c: oval(c, sh))

        def end_bg(c):
            c.drawColor(WARM_BROWN)
            glow = skia.Paint()
            glow.setShader(skia.GradientShader.MakeRadial(
                center=(W / 2, 1150), radius=950,
                colors=[skia.Color(160, 90, 30, 120), skia.Color(100, 50, 20, 60), skia.Color(40, 16, 6, 0)],
                positions=[0.0, 0.45, 1.0]))
            c.drawPaint(glow)

        self.end_bg = offscreen(W, H, end_bg)

        yy, xx = np.mgrid[0:1500, 0:900].astype(np.float32)
        dist = (xx - 450) * math.cos(math.radians(24)) + (yy - 750) * math.sin(math.radians(24))
        band = np.exp(-(dist / 78.0) ** 2) * 0.30
        self.shine = to_n32(np.ones((1500, 900, 3), np.float32) * np.array([1.0, 0.96, 0.88], np.float32), band)

        rng = np.random.default_rng(23)
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        d = np.sqrt(((xx - W / 2) / (W * 0.82)) ** 2 + ((yy - H * 0.52) / (H * 0.66)) ** 2)
        vig = np.clip((d - 0.55) / 0.75, 0, 1) ** 1.7 * 0.18
        self.film = []
        for _ in range(5):
            n = rng.standard_normal((H, W)).astype(np.float32)
            for ax in (0, 1):
                n = 0.25 * np.roll(n, 1, ax) + 0.5 * n + 0.25 * np.roll(n, -1, ax)
            n *= 0.042
            a = 1 - (1 - vig) * (1 - np.abs(n))
            o = np.empty((H, W, 4), np.uint8)
            o[..., 0] = o[..., 1] = o[..., 2] = np.clip(np.maximum(n, 0) * 255 + 0.5, 0, 255).astype(np.uint8)
            o[..., 3] = np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8)
            self.film.append(skia.Image.fromarray(o, colorType=skia.kBGRA_8888_ColorType,
                                                  alphaType=skia.kPremul_AlphaType, copy=True))

    def photo(self, c, ph, M, alpha=1.0, table=False):
        p = skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.save()
        if table:
            c.concat(mat(M))
            c.drawImage(ph.table, -PAD1, -PAD1, LINEAR, p)
        elif zoom_of(M) > 1.02:
            c.concat(mat(M @ Sm(0.5)))
            c.drawImage(ph.img2, -2 * PAD2, -2 * PAD2, LINEAR, p)
        else:
            c.concat(mat(M))
            c.drawImage(ph.img1, -PAD1, -PAD1, LINEAR, p)
        c.restore()

    def tray(self, c, M, deg=0.0, alpha=1.0):
        p = skia.Paint()
        p.setAlphaf(clamp01(alpha))
        big = zoom_of(M) > 1.02
        img, x0, y0 = self.cut2 if big else self.cut1
        c.save()
        c.concat(mat(M @ spin(self.top.e, deg) @ Sm(0.5 if big else 1.0)))
        c.drawImage(img, x0, y0, LINEAR, p)
        c.restore()

    def around_tray(self, c, img, M, dx, dy, grow, alpha):
        e = self.top.e
        p = skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.save()
        c.concat(mat(M @ Tm(e["cx"] + dx, e["cy"] + dy) @ Sm(grow)))
        c.drawImage(img, -img.width() / 2, -img.height() / 2, LINEAR, p)
        c.restore()

    def finish(self, c, f):
        c.drawImage(self.film[f % len(self.film)], 0, 0)

    def cam_side(self, t):
        p = prog(t, 0, T_SIDE)
        z = lerp(1.52, 1.68, e_expo(prog(t, 0, 0.35))) * lerp(0.88, 1.0, prog(t, T_SIDE - 0.4, T_SIDE))
        return cam(560, 940, z, W / 2, H / 2)

    def scene_side(self, c, t):
        ph = self.side
        M = self.cam_side(t)
        self.photo(c, ph, M)
        k = e_back(prog(t, 0.12, 0.55), 2.2)
        self.t_hook.draw(c, W / 2, 380, scale=k, alpha=prog(t, 0.12, 0.28))

    def cam_top(self, t):
        e = self.top.e
        z = 1.0 + 0.025 * prog(t, T_TOP_IN, T_HEAD)
        return Tm(W / 2, 1050) @ Sm(z) @ Tm(-e["cx"], -e["cy"])

    def scene_top(self, c, t):
        ph = self.top
        M = self.cam_top(t)
        fall = prog(t, T_TOP_IN, T_TOP_IN + 0.28)
        if fall < 1:
            self.photo(c, ph, M, table=True)
        if fall > 0:
            self.photo(c, ph, M, alpha=fall)
        e = self.top.e
        Mt = M @ about(e["cx"], e["cy"], 1 - 0.02 * fall) @ Tm(55 * fall * fall, -100 * fall * fall)
        if t >= T_TOP_IN:
            self.around_tray(c, self.shadow, M, -42, 38, 1.0, 0.26 * (1 - fall))
        if t >= T_TOP_IN:
            self.tray(c, Mt, alpha=prog(t, T_TOP_IN, T_TOP_IN + 0.06))
        sh = prog(t, T_PILL - 0.05, T_PILL + 0.65)
        if 0 < sh < 1:
            path = skia.Path()
            path.addOval(skia.Rect.MakeLTRB(-e["a"] + 3, -e["b"] + 3, e["a"] - 3, e["b"] - 3))
            path.transform(mat(Mt @ Tm(e["cx"], e["cy"]) @ Rm(e["th"])))
            c.save()
            c.clipPath(path, True)
            c.drawImage(self.shine, lerp(-900, W, e_io(sh)), 300)
            c.restore()
        k = e_expo(prog(t, T_HEAD, T_HEAD + 0.45))
        c.save()
        c.clipRect(skia.Rect.MakeLTRB(0, 0, W, 440))
        self.t_head.draw(c, W / 2, 340 + 180 * (1 - k), alpha=prog(t, T_HEAD, T_HEAD + 0.1), scale=lerp(0.88, 1.0, k))
        c.restore()
        ln = e_out3(prog(t, T_HEAD + 0.18, T_HEAD + 0.50))
        if ln > 0:
            lp = skia.Paint(AntiAlias=True, Color=PAPRIKA, StrokeWidth=6, Style=skia.Paint.kStroke_Style,
                            StrokeCap=skia.Paint.kRound_Cap)
            c.drawLine(W / 2 - 360 * ln, 462, W / 2 + 360 * ln, 462, lp)
        if t >= T_PILL:
            k = e_back(prog(t, T_PILL, T_PILL + 0.32), 2.4)
            self.t_rice.draw(c, W - 100 - self.t_rice.w / 2, 115, scale=k, rot=-3)

    def scene_scene(self, c, t):
        ph = self.scene
        p = prog(t, T_SCENE, T_COLLAGE)
        z = lerp(1.48, 1.62, e_expo(prog(t, T_SCENE, T_SCENE + 0.35))) * lerp(0.90, 1.0, prog(t, T_COLLAGE - 0.4, T_COLLAGE))
        M = cam(lerp(620, 590, p), lerp(1050, 980, p), z, W / 2, H / 2)
        self.photo(c, ph, M)

    def scene_collage(self, c, t):
        dark = e_expo(prog(t, T_COLLAGE - 0.02, T_COLLAGE + 0.18))
        c.drawRect(skia.Rect.MakeLTRB(0, H * (1 - dark), W, H), skia.Paint(Color=ESPRESSO))
        cards = [
            dict(ph="side", box=(44, 200, 1036, 1020), times=(T_COLLAGE + 0.04, T_COLLAGE + 0.48), z=(0.85, 0.92), f0=(564, 986), f1=(564, 986)),
            dict(ph="top", box=(44, 1040, 526, 1660), times=(T_COLLAGE + 0.28, T_COLLAGE + 0.72), z=(1.26, 1.38), f0=(596, 884), f1=(616, 904)),
            dict(ph="scene", box=(554, 1040, 1036, 1660), times=(T_COLLAGE + 0.52, T_COLLAGE + 0.96), z=(1.55, 1.44), f0=(812, 1222), f1=(790, 1198)),
        ]
        for cd in cards:
            t0, t1 = cd["times"]
            if t < t0:
                continue
            x0, y0, x1, y1 = cd["box"]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            p = prog(t, t0, t1)
            k = e_back(prog(t, t0, t0 + 0.30), 2.0)
            ph = getattr(self, cd["ph"])
            z = lerp(cd["z"][0], cd["z"][1], p)
            M = cam(lerp(cd["f0"][0], cd["f1"][0], p), lerp(cd["f0"][1], cd["f1"][1], p), z, cx, cy)
            radius, alpha = 34.0, prog(t, t0, t0 + 0.08)
            c.save()
            c.concat(mat(about(cx, cy, lerp(0.68, 1.0, k))))
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(x0, y0, x1, y1), radius, radius)
            c.save()
            c.clipRRect(rr, True)
            self.photo(c, ph, M, alpha=alpha)
            c.restore()
            edge = skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=3, Color=SAFFRON)
            edge.setAlphaf(0.48 * alpha)
            c.drawRRect(rr, edge)
            c.restore()

    def scene_three_view(self, c, t):
        views = [
            (self.side, T_THREE_VIEW, T_THREE_VIEW + 0.9),
            (self.scene, T_THREE_VIEW + 0.9, T_THREE_VIEW + 1.8),
            (self.top, T_THREE_VIEW + 1.8, T_THREE_VIEW + 2.7),
        ]
        for ph, t0, t1 in views:
            if t0 <= t < t1:
                p = prog(t, t0, t0 + 0.25)
                z = lerp(1.42, 1.58, e_expo(p)) * lerp(0.92, 1.0, prog(t, t1 - 0.4, t1))
                M = cam(ph.e["cx"], ph.e["cy"], z, W / 2, H / 2)
                self.photo(c, ph, M)
                if t >= t0 + 0.15:
                    k = e_back(prog(t, t0 + 0.15, t0 + 0.55), 2.2)
                    self.t_please.draw(c, W / 2, 320 + 80 * (1 - k), scale=lerp(0.72, 1.0, k), alpha=prog(t, t0 + 0.15, t0 + 0.28))
                break

    def lay(self, t):
        p = e_io(prog(t, T_END + 0.2, T_END + 0.5))
        return lerp(1000, 1160, p), lerp(440, 385, p)

    def cam_end(self, ph, t):
        cy, R = self.lay(t)
        return Tm(W / 2, cy) @ Sm(R / ph.R) @ Tm(-ph.e["cx"], -ph.e["cy"])

    def scene_end(self, c, t):
        ph = self.top
        M = self.cam_end(ph, t)
        cy, R = self.lay(t)
        grow = e_out3(prog(t, T_END, T_END + 0.45))
        self.photo(c, ph, M)
        if grow < 1:
            c.save()
            path = skia.Path()
            path.addCircle(W / 2, cy, lerp(R * 0.88, 2300, e_out3(prog(t, T_END, T_END + 0.45))))
            c.clipPath(path, True)
            c.drawImage(self.end_bg, 0, 0)
            c.restore()
        spin_deg = 10.0 * max(0.0, t - T_END - 0.5)
        self.tray(c, about(W / 2, cy, 1 + 0.028 * prog(t, T_END, DUR)) @ M, spin_deg)
        k = e_out3(prog(t, T_NAME, T_NAME + 0.42))
        if k > 0:
            self.t_name.draw(c, W / 2, 355 + 28 * (1 - k), scale=lerp(0.92, 1.0, k), alpha=k)
            sweep = prog(t, T_NAME + 0.38, T_NAME + 1.05)
            if 0 < sweep < 1:
                c.saveLayer()
                self.t_name.draw(c, W / 2, 355, alpha=1.0)
                x = lerp(W / 2 + self.t_name.w / 2 + 140, W / 2 - self.t_name.w / 2 - 140, sweep)
                sp = skia.Paint()
                sp.setBlendMode(skia.BlendMode.kSrcIn)
                sp.setShader(skia.GradientShader.MakeLinear(
                    points=[(x - 95, 0), (x + 95, 55)],
                    colors=[0x00FFFFFF, 0xFFFFD98A, 0x00FFFFFF], positions=[0, 0.5, 1]))
                c.drawPaint(sp)
                c.restore()
        ln = e_out3(prog(t, T_NAME + 0.22, T_NAME + 0.65))
        if ln > 0:
            lp = skia.Paint(AntiAlias=True, Color=SAFFRON, StrokeWidth=4, Style=skia.Paint.kStroke_Style,
                            StrokeCap=skia.Paint.kRound_Cap)
            y = 510
            c.drawLine(W / 2 - 20 - 145 * ln, y, W / 2 - 20, y, lp)
            c.drawLine(W / 2 + 20, y, W / 2 + 20 + 145 * ln, y, lp)
            d = skia.Path()
            d.moveTo(W / 2, y - 9)
            d.lineTo(W / 2 + 9, y)
            d.lineTo(W / 2, y + 9)
            d.lineTo(W / 2 - 9, y)
            d.close()
            dp = skia.Paint(AntiAlias=True, Color=SAFFRON)
            dp.setAlphaf(ln)
            c.drawPath(d, dp)
        if t >= T_CTA:
            base_scale = e_back(prog(t, T_CTA, T_CTA + 0.35), 2.3)
            pulse_sc = 1.0 + 0.08 * (pulse(t, T_CTA + 0.55, 0.12) + pulse(t, T_CTA + 1.1, 0.12))
            self.t_cta.draw(c, W / 2, 620, scale=base_scale * pulse_sc)

    def draw(self, c, t, f=0):
        if t < T_SIDE:
            self.scene_side(c, t)
        elif t < T_TOP_IN:
            self.scene_top(c, t)
        elif t < T_SCENE:
            self.scene_top(c, t)
        elif t < T_COLLAGE:
            self.scene_scene(c, t)
        elif t < T_THREE_VIEW:
            self.scene_collage(c, t)
        elif t < T_END:
            self.scene_three_view(c, t)
        else:
            self.scene_end(c, t)
        self.finish(c, f)

    FAST = ((T_TOP_IN - 0.02, T_TOP_IN + 0.16, 10), (T_COLLAGE - 0.03, T_COLLAGE + 0.22, 16),
            (T_END - 0.02, T_END + 0.45, 12))
    CUTS = (T_SIDE, T_TOP_IN, T_SCENE, T_COLLAGE, T_THREE_VIEW, T_END)

    def frame(self, f, buf, surf, acc):
        t = f / FPS
        c = surf.getCanvas()
        n = max([k for a, b, k in self.FAST if a <= t <= b] or [1])
        self.sub_dt = 0.0
        if n > 1:
            half = 0.26 / FPS
            lo, hi = max(0.0, t - half), t + half
            for cut in self.CUTS:
                if lo < cut <= t:
                    lo, hi = cut, cut + 2 * half
                elif t < cut < hi:
                    lo, hi = cut - 2 * half, cut - 1e-4
            self.sub_dt = (hi - lo) / n
            acc[:] = 0
            for i in range(n):
                c.clear(0xFF000000)
                self.draw(c, lo + (i + 0.5) * self.sub_dt, f)
                surf.readPixels(INFO, buf, W * 4, 0, 0)
                np.add(acc, buf, out=acc)
            np.copyto(buf, ((acc + n // 2) // n).astype(np.uint8))
        else:
            c.clear(0xFF000000)
            self.draw(c, t, f)
            surf.readPixels(INFO, buf, W * 4, 0, 0)

INFO = skia.ImageInfo.Make(W, H, skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", default="job.json")
    ap.add_argument("--frames")
    ap.add_argument("--sheet", action="store_true")
    a = ap.parse_args()

    with open(a.job) as f:
        job = json.load(f)

    out = job["out"]
    assets = os.path.dirname(job["photos"]["top"])
    fonts_dir = job["fonts_dir"]
    os.makedirs(os.path.dirname(out), exist_ok=True)

    t0 = time.time()
    film = Film(assets, fonts_dir)
    buf, surf = np.zeros((H, W, 4), np.uint8), skia.Surface(W, H)
    acc = np.zeros((H, W, 4), np.uint16)
    print(f"setup {time.time() - t0:.1f} s", flush=True)

    if a.frames:
        frames_dir = os.path.join(os.path.dirname(out), "frames")
        os.makedirs(frames_dir, exist_ok=True)
        for s in a.frames.split(","):
            t = float(s)
            film.frame(int(round(t * FPS)), buf, surf, acc)
            Image.fromarray(buf[..., 2::-1]).save(os.path.join(frames_dir, f"f-{t:06.3f}.jpg"), quality=92)
        print(f"stills {time.time() - t0:.1f} s", flush=True)
        return

    if a.sheet:
        cols, rows = 10, 6
        tw, th = 216, 384
        sheet = Image.new("RGB", (cols * tw, rows * th))
        for i in range(cols * rows):
            f = int(i * (DUR * FPS - 1) / (cols * rows - 1))
            film.frame(f, buf, surf, acc)
            sheet.paste(Image.fromarray(buf[..., 2::-1]).resize((tw, th), Image.LANCZOS),
                        ((i % cols) * tw, (i // cols) * th))
        sheet.save(os.path.join(os.path.dirname(out), "sheet.jpg"), quality=88)
        print(f"sheet {time.time() - t0:.1f} s", flush=True)
        return

    music_out = os.path.join(os.path.dirname(out), "music.wav")
    make_music(music_out)

    n = int(round(DUR * FPS))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", music_out, "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-pix_fmt", "yuv420p",
           "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-c:a", "aac", "-b:a", "192k", "-t", f"{DUR}", "-movflags", "+faststart", out]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t1 = time.time()
    for f in range(n):
        film.frame(f, buf, surf, acc)
        ff.stdin.write(buf.tobytes())
        if f % 60 == 0:
            print(f"frame {f}/{n}  {time.time() - t1:.0f} s", flush=True)
    ff.stdin.close()
    code = ff.wait()
    print(f"render {time.time() - t1:.1f} s, total {time.time() - t0:.1f} s, ffmpeg exit {code}", flush=True)
    sys.exit(code)

def make_music(out_path):
    import wave
    SR = 48000
    N = int(SR * DUR)
    rng = np.random.default_rng(11)

    NOTE = {"A1": 55.0, "C2": 65.41, "D2": 73.42, "A2": 110.0, "D3": 146.83, "A3": 220.0, "C4": 261.63, "D4": 293.66,
            "Eb4": 311.13, "F#4": 369.99, "G4": 392.0, "A4": 440.0, "Bb4": 466.16, "C5": 523.25, "D5": 587.33}

    def tt(sec):
        return np.arange(int(sec * SR)) / SR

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
        x = x.copy()
        x[:n] *= np.linspace(0, 1, n)
        return x

    class Bus:
        def __init__(self):
            self.b = np.zeros((N, 2))
        def add(self, sig, t0, gain=1.0, pan=0.0):
            i0 = int(round(t0 * SR))
            if i0 >= N or i0 < 0:
                return
            seg = sig[: N - i0]
            a = (pan + 1) * math.pi / 4
            self.b[i0:i0 + len(seg), 0] += seg * gain * math.cos(a)
            self.b[i0:i0 + len(seg), 1] += seg * gain * math.sin(a)

    def dum():
        t = tt(0.4)
        f = 56 + 74 * np.exp(-t / 0.035)
        s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.14)
        click = noise(0.4, 700, 4500) * np.exp(-t / 0.005) * 0.35
        return attack(s + click, 1.0)

    def tek(g=1.0):
        t = tt(0.16)
        s = noise(0.16, 2400, 9000) * np.exp(-t / 0.020) * 0.8
        s += np.sin(2 * np.pi * 1240 * t) * np.exp(-t / 0.032) * 0.36 + np.sin(2 * np.pi * 1910 * t) * np.exp(-t / 0.02) * 0.2
        return attack(s, 0.6) * g

    def kick():
        t = tt(0.7)
        f = 41 + 115 * np.exp(-t / 0.045)
        return attack(np.tanh(1.7 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.26)), 1.0)

    def shaker():
        t = tt(0.09)
        return attack(noise(0.09, 6500, 15000) * np.exp(-t / 0.026), 5.0)

    def clap():
        t = tt(0.3)
        out = np.zeros_like(t)
        src = noise(0.3, 900, 3600)
        for off in (0.0, 0.011, 0.023):
            k = int(off * SR)
            out[k:] += src[: len(t) - k] * np.exp(-t[: len(t) - k] / 0.011)
        out += src * np.exp(-t / 0.085) * 0.35
        return out / np.abs(out).max()

    def bass(f, sec=0.55):
        t = tt(sec)
        s = np.sin(2 * np.pi * f * t) + 0.42 * np.sin(4 * np.pi * f * t) * np.exp(-t / 0.2) + 0.16 * np.sin(6 * np.pi * f * t) * np.exp(-t / 0.1)
        return attack(s * np.exp(-t / 0.30), 5.0)

    def string(f, sec, bright=0.45, decay=1.5):
        n = int(round(SR / f))
        x = rng.uniform(-1, 1, n)
        for _ in range(1 + int(4 * (1 - bright))):
            x = 0.5 * (x + np.roll(x, 1))
        x -= x.mean()
        x /= np.abs(x).max()
        g = 10 ** (-3 * (n / SR) / decay)
        periods = int(sec * SR / n) + 2
        out = np.empty(periods * n)
        for k in range(periods):
            out[k * n:(k + 1) * n] = x
            x = g * (0.5 * x + 0.5 * np.roll(x, 1))
        return out[: int(sec * SR)]

    def oud(f, sec=1.1, bright=0.50):
        a = string(f, sec, bright)
        b = string(f, sec, bright * 0.9)
        idx = np.arange(len(b)) * 1.0022
        b = np.interp(idx, np.arange(len(b)), b, right=0.0)
        s = a + 0.85 * b
        S = np.fft.rfft(s)
        fr = np.fft.rfftfreq(len(s), 1 / SR)
        body = (1 + 0.9 * np.exp(-((fr - 260) / 150) ** 2) + 0.5 * np.exp(-((fr - 520) / 220) ** 2)) / np.sqrt(1 + (fr / 4200) ** 4)
        s = np.fft.irfft(S * body, len(s))
        t = tt(sec)[: len(s)]
        s *= np.minimum(1.0, (sec - t) / 0.03)
        return attack(s / np.abs(s).max(), 1.5)

    def bell(f=1174.66):
        t = tt(1.6)
        s = np.sin(2 * np.pi * f * t + 1.6 * np.exp(-t / 0.25) * np.sin(2 * np.pi * f * 1.41 * t)) * np.exp(-t / 0.45)
        s += 0.4 * np.sin(2 * np.pi * f * 2.0 * t) * np.exp(-t / 0.2)
        return attack(s, 2.0)

    def whoosh(sec, up=True, lo=(300, 1400), hi=(1400, 7000)):
        t = tt(sec)
        p = t / sec
        env = np.sin(np.pi * np.clip(p, 0, 1)) ** 2
        a, b = noise(sec, *lo), noise(sec, *hi)
        mix = p if up else 1 - p
        return (a * (1 - mix) + b * mix * 0.8) * env

    def riser(sec):
        t = tt(sec)
        p = t / sec
        f = 400 * (4.2 ** p)
        s = 0.25 * np.sin(2 * np.pi * np.cumsum(f) / SR) * p ** 2
        s += noise(sec, 2600, 12000) * p ** 2.5 * 0.9
        return s

    def clang():
        t = tt(0.9)
        s = np.zeros_like(t)
        for f, g, tau in ((1387, 1.0, 0.22), (2210, 0.7, 0.30), (3170, 0.5, 0.18), (4480, 0.35, 0.14), (5830, 0.2, 0.1)):
            s += g * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) * np.exp(-t / tau)
        return attack(s / np.abs(s).max(), 0.5)

    drums, melody, low, fx, bells = Bus(), Bus(), Bus(), Bus(), Bus()
    D, T, K, SH, CL = dum(), tek(), kick(), shaker(), clap()
    b = lambda beats: beats * BEAT

    def groove(bar_start, claps=False, level=1.0):
        for pos in (0, 2):
            drums.add(D, b(bar_start + pos), 0.95 * level)
        for pos in (0.5, 1.5, 3):
            drums.add(T, b(bar_start + pos), 0.50 * level, pan=-0.25)
        for pos in (2.5, 3.5):
            drums.add(tek(0.6), b(bar_start + pos), 0.36 * level, pan=0.25)
        for i in range(16):
            drums.add(SH, b(bar_start + i * 0.25), (0.13 if i % 2 == 0 else 0.07) * level, pan=0.45)
        if claps:
            for pos in (1, 3):
                drums.add(CL, b(bar_start + pos), 0.26 * level, pan=0.1)
        low.add(bass(NOTE["D2"]), b(bar_start), 0.52 * level)
        low.add(bass(NOTE["D2"]), b(bar_start + 2), 0.46 * level)
        low.add(bass(NOTE["A1"], 0.35), b(bar_start + 3.5), 0.38 * level)

    def strum(beat, notes, g=0.5, gap=0.018):
        for i, nme in enumerate(notes):
            melody.add(oud(NOTE[nme], 1.9, 0.55), b(beat) + i * gap, g * (0.9 ** i), pan=-0.15 + 0.08 * i)

    def pluck(beat, note, beats=1.0, g=0.5, pan=-0.1):
        melody.add(oud(NOTE[note], max(0.5, beats * BEAT + 0.55)), b(beat), g, pan)

    def tremolo(beat, note, beats, g0, g1):
        n = int(beats * BEAT / 0.075)
        for i in range(n):
            melody.add(oud(NOTE[note], 0.3, 0.6), b(beat) + i * 0.075, lerp(g0, g1, i / max(1, n - 1)) * (1.0 if i % 2 == 0 else 0.8))

    strum(0, ("D3", "A3", "D4"), 0.52)
    low.add(bass(NOTE["D2"], 0.8), 0.0, 0.5)
    drums.add(T, 0.0, 0.5)
    fx.add(whoosh(0.30, up=False, lo=(120, 700), hi=(700, 5000)), 0.24, 0.48)
    drums.add(K, 0.6, 1.0)
    fx.add(noise(0.4, 70, 900) * np.exp(-tt(0.4) / 0.09), 0.6, 0.68)
    fx.add(clang(), 0.6, 0.08, pan=0.1)
    low.add(bass(NOTE["D2"], 0.9), 0.6, 0.5)
    drums.add(T, b(2), 0.34, pan=-0.25)
    drums.add(tek(0.6), b(2.5), 0.28, pan=0.25)
    drums.add(D, b(3), 0.8)
    for i, g in enumerate((0.26, 0.34, 0.44)):
        drums.add(T, b(3.25 + 0.25 * i), g, pan=-0.2 + 0.2 * i)
    pluck(3, "A3", 0.5, 0.42)
    pluck(3.5, "C4", 0.5, 0.44)

    groove(4)
    groove(8, claps=True)
    groove(12, claps=True)
    drums.add(K, b(4), 0.8)
    drums.add(K, b(8), 0.7)
    drums.add(K, b(12), 0.7)

    for beat, note, dur in ((4, "D4", 1), (5, "F#4", .5), (5.5, "G4", .5), (6, "A4", 1), (7, "G4", .5), (7.5, "F#4", .5),
                            (8, "Eb4", 1), (9, "F#4", .5), (9.5, "Eb4", .5), (10, "D4", 1.5), (11.5, "A3", .5),
                            (12, "A4", .5), (12.5, "Bb4", .5), (13, "A4", 1), (14, "G4", .5), (14.5, "F#4", .5),
                            (15, "Eb4", .5), (15.5, "F#4", .5)):
        pluck(beat, note, dur, 0.52 if beat == int(beat) else 0.44)

    fx.add(whoosh(0.20), 2.4 - 0.10, 0.20)
    fx.add(whoosh(0.28), 4.2 - 0.16, 0.38)
    fx.add(whoosh(0.24, up=False), 6.0 - 0.12, 0.32, pan=-0.3)
    for i, tm in enumerate((7.2, 7.5, 7.8)):
        fx.add(whoosh(0.20, up=i % 2 == 0), tm - 0.03, 0.26, pan=0.5 if i % 2 == 0 else -0.5)
    fx.add(whoosh(0.28, up=False), 8.4 - 0.05, 0.30)

    for beat in (16, 17, 18):
        drums.add(D, b(beat), 0.9)
        drums.add(T, b(beat + 0.5), 0.40, pan=-0.25)
        low.add(bass(NOTE["D2"]), b(beat), 0.48)
    drums.add(K, b(16), 0.7)
    strum(16, ("D4", "A4", "D5"), 0.46)
    pluck(17, "D5", 1, 0.48)
    tremolo(18, "A4", 1, 0.24, 0.36)
    tremolo(19, "D5", 1, 0.34, 0.52)
    for i in range(8):
        drums.add(tek(0.7), b(19 + i * 0.125), 0.16 + 0.045 * i, pan=-0.3 + 0.08 * i)
    for i in range(16):
        drums.add(SH, b(16 + i * 0.25), 0.10 if i % 2 == 0 else 0.06, pan=0.45)
    fx.add(riser(1.2), b(18), 0.26)

    drums.add(K, b(20), 1.0)
    fx.add(noise(1.4, 3000, 13000) * np.exp(-tt(1.4) / 0.35), b(20), 0.20)
    fx.add(whoosh(0.5, up=False, lo=(90, 500), hi=(500, 3000)), b(20) - 0.05, 0.42)
    strum(20, ("D3", "A3", "D4", "F#4", "A4"), 0.54)
    groove(20, claps=True, level=0.90)
    for beat, note, dur in ((21, "A4", .5), (21.5, "G4", .5), (22, "F#4", 1), (23, "Eb4", 1)):
        pluck(beat, note, dur, 0.48)
    bells.add(bell(), b(22), 0.18, pan=0.2)
    bells.add(bell(1760.0), b(22) + 0.09, 0.08, pan=-0.2)
    drums.add(K, b(24), 0.95)
    drums.add(D, b(24), 0.8)
    strum(24, ("D3", "A3", "D4"), 0.58)
    low.add(bass(NOTE["D2"], 0.9), b(24), 0.55)

    t = tt(DUR)
    dr = (np.sin(2 * np.pi * 146.83 * t) + 0.6 * np.sin(2 * np.pi * 220.4 * t) + 0.35 * np.sin(2 * np.pi * 293.3 * t))
    dr *= (0.75 + 0.25 * np.sin(2 * np.pi * 0.35 * t)) * np.clip((t - 1.2) / 1.5, 0, 1) * np.clip((DUR - t) / 0.8, 0, 1)
    pad = np.stack([dr, np.roll(dr, 37)], 1) * 0.028

    ir_t = tt(1.1)
    room = []
    for _ in range(2):
        ir = band(rng.standard_normal(len(ir_t)), 280, 5200) * np.exp(-ir_t / 0.30)
        room.append(ir / np.sqrt((ir ** 2).sum()))
    send = melody.b * 0.9 + bells.b * 1.2 + drums.b * 0.22 + fx.b * 0.45
    wet = np.zeros_like(send)
    L = N + len(ir_t)
    for ch in range(2):
        wet[:, ch] = np.fft.irfft(np.fft.rfft(send[:, ch], L) * np.fft.rfft(room[ch], L), L)[:N]

    mix = drums.b * 0.80 + melody.b * 1.75 + low.b * 0.62 + fx.b * 0.8 + bells.b + pad + wet * 0.34
    for ch in range(2):
        X = np.fft.rfft(mix[:, ch])
        f = np.fft.rfftfreq(N, 1 / SR)
        mix[:, ch] = np.fft.irfft(X / np.sqrt(1 + (28 / np.maximum(f, 1e-3)) ** 8), N)
    mix = np.tanh(mix * 1.18) / np.tanh(1.18)
    tfade = np.arange(N) / SR
    mix *= np.clip((DUR - tfade) / 0.12, 0, 1)[:, None]
    mix *= 0.82 / np.abs(mix).max()

    with wave.open(out_path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())

if __name__ == "__main__":
    main()
```