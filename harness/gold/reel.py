"""A 15 s, 9:16 promo reel for one dish from three photos. Written from scratch: skia draws every frame,
numpy and Pillow prepare the photos, ffmpeg encodes.

    python reel.py                     full render -> out/reel.mp4 (needs out/music.wav from music.py)
    python reel.py --frames 0.1,0.5    stills -> out/frames/
    python reel.py --sheet             a contact sheet of the whole timeline -> out/sheet.jpg
"""
import argparse
import math
import os
import subprocess
import sys
import time

import numpy as np
import skia
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
OUT = os.path.join(HERE, "out")

W, H, FPS = 1080, 1920, 30
DUR = 15.0
BEAT = 0.6

# the tray's outer rim in each photo (probe.py): centre, half-axes, tilt of the long axis
ELL = {
    "top": dict(cx=565.04, cy=1011.38, a=447.71, b=427.0, th=math.radians(-156.34)),
    "scene": dict(cx=580.84, cy=998.54, a=476.19, b=445.29, th=math.radians(-169.93)),
    "side": dict(cx=564.54, cy=986.2, a=471.15, b=427.13, th=math.radians(-172.26)),
}

INK = 0xFF1F1A17
PAPRIKA = 0xFFC9401B
SAFFRON = 0xFFF4A62A
CREAM = 0xFFFFF2DE
ESPRESSO = 0xFF160F0A
PAPER = 0xFFF4F0EA

# timeline (seconds); every event sits on the 100 bpm grid
T_DROP, T_LAND, T_HEAD, T_PUNCH = 0.30, 0.60, 1.80, 2.40
T_B, T_C, T_D, T_E, T_E2, T_E3, T_F = 4.80, 6.00, 7.20, 9.60, 10.20, 10.80, 12.00
T_NAME, T_CTA = 12.30, 13.20

# On this machine skia's CPU drawing is only fast for a premultiplied BGRA picture, sampled linearly, under a matrix
# that scales and moves (10 ms a full frame against 450 ms for anything else). So every picture is kept in that form,
# the photos are enlarged once (Lanczos, 2x) so linear sampling stays sharp, and edges are padded by mirroring.
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
PAD1, PAD2 = 330, 100          # mirrored border around the 1x and the 2x photo, in 1x pixels


# ---------------------------------------------------------------- small maths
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
    """1 at t0, falling away after it; 0 before."""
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


def cam(fx, fy, z, sx=W / 2, sy=H / 2, rot_deg=0.0):
    """Source point (fx, fy) lands on screen point (sx, sy) at zoom z."""
    return Tm(sx, sy) @ Rm(math.radians(rot_deg)) @ Sm(z) @ Tm(-fx, -fy)


def spin(e, deg):
    """Turn the tray in its own plane: the rim's ellipse maps onto itself."""
    return (Tm(e["cx"], e["cy"]) @ Rm(e["th"]) @ Sm(e["a"], e["b"]) @ Rm(math.radians(deg))
            @ Sm(1 / e["a"], 1 / e["b"]) @ Rm(-e["th"]) @ Tm(-e["cx"], -e["cy"]))


def about(x, y, k):
    return Tm(x, y) @ Sm(k) @ Tm(-x, -y)


# ---------------------------------------------------------------- photos
def grade(rgb):
    """A warm food grade: richer warm tones, a soft S-curve; the marble stays neutral."""
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    warm = np.clip((rgb[..., 0] - rgb[..., 2]) * 4.0, 0, 1)
    k = (1 + 0.24 * warm)[..., None]
    out = lum[..., None] + (rgb - lum[..., None]) * k
    out = np.clip(out, 0, 1)
    s = out * out * (3 - 2 * out)
    out = out * 0.78 + s * 0.22
    out[..., 0] *= 1.012
    out[..., 2] *= 0.988
    return np.clip(out, 0, 1)


def ell_r(e, xx, yy):
    dx, dy = xx - e["cx"], yy - e["cy"]
    c, s = math.cos(e["th"]), math.sin(e["th"])
    u = dx * c + dy * s
    v = -dx * s + dy * c
    return np.sqrt((u / e["a"]) ** 2 + (v / e["b"]) ** 2)


def to_n32(rgb, alpha=None):
    """float rgb (and alpha) -> a premultiplied BGRA skia picture."""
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
    """Draw once into a picture (used for everything soft: shadows, glows, labels)."""
    surf = skia.Surface(int(w), int(h))
    c = surf.getCanvas()
    c.clear(0)
    fn(c)
    return surf.makeImageSnapshot()


class Photo:
    def __init__(self, name):
        im = Image.open(os.path.join(ASSETS, name + ".jpg")).convert("RGB")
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
        """The tray alone at k times the photo's size: the photo inside the rim, with a soft edge just inside it."""
        e, rgb = self.e, (self.rgb if k == 1 else self.rgb2)
        x0, x1 = int((e["cx"] - e["a"] - 6) * k), int((e["cx"] + e["a"] + 7) * k)
        y0, y1 = int((e["cy"] - e["a"] - 6) * k), int((e["cy"] + e["a"] + 7) * k)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(self.w * k, x1), min(self.h * k, y1)
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        d = (1 - ell_r(e, (xx + 0.5) / k - 0.5, (yy + 0.5) / k - 0.5)) * self.R
        alpha = np.clip((d - inset) / feather + 0.5, 0, 1)
        return to_n32(rgb[y0:y1, x0:x1], alpha), x0, y0

    def marble(self):
        """The table split into its lighting (a smooth surface) and its veins, and where the tray and shadow are."""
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
        """The same table with the tray and its shadow taken away (for the opening, before the tray lands):
        its own lighting, with veins from clean marble of this photo and of another one of the same table."""
        light, detail, hole = self.marble()
        _, d2, hole2 = other.marble()
        clean1 = np.nonzero(~hole.any(1))[0]
        clean2 = np.nonzero(~hole2.any(1))[0]
        top1, bot1 = clean1[clean1 < self.h // 2], clean1[clean1 > self.h // 2]
        top2, bot2 = clean2[clean2 < self.h // 2], clean2[clean2 > self.h // 2]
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
        assert y >= r1 - r0, "not enough clean marble to cover the tray"
        strip /= np.maximum(wsum, 1e-3)
        fill = self.rgb.copy()
        fill[r0:r1] = strip[: r1 - r0] * light[r0:r1]
        soft = np.asarray(Image.fromarray((hole * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(16))) / 255.0
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        e = self.e
        sh = dict(e, cx=e["cx"] - 52, cy=e["cy"] + 46)
        inner = (ell_r(e, xx, yy) < 1.09) | (ell_r(sh, xx, yy) < 1.17)      # everything of the tray and its shadow
        m = np.maximum(inner, np.clip((soft - 0.5) * 2.4 + 0.5, 0, 1))
        m = np.asarray(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(5))) / 255.0
        self.table = to_n32(mirror_pad(np.clip(self.rgb * (1 - m[..., None]) + fill * m[..., None], 0, 1), PAD1))


# ---------------------------------------------------------------- text
_FONTS = None


def fonts():
    global _FONTS
    if _FONTS is None:
        prov = skia.textlayout.TypefaceFontProvider()
        for fam, fn in (("Lalezar", "Lalezar-Regular.ttf"), ("Ruqaa", "ArefRuqaa-Bold.ttf"),
                        ("Tajawal", "Tajawal-ExtraBold.ttf")):
            prov.registerTypeface(skia.Typeface.MakeFromFile(os.path.join(ASSETS, "fonts", fn)), fam)
        fc = skia.textlayout.FontCollection()
        fc.setDefaultFontManager(prov)
        _FONTS = fc
    return _FONTS


class Sprite:
    """A line of text drawn once (shaped right to left by skia's paragraph layout), then moved as a picture."""
    SS = 1.25  # drawn larger than needed so a pop above 100 % stays crisp

    def __init__(self, runs, fam, size):
        tl = skia.textlayout
        ps = tl.ParagraphStyle()
        ps.setTextAlign(tl.TextAlign.kLeft)
        b = tl.ParagraphBuilder.make(ps, fonts(), skia.Unicode())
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

    def in_pill(self, color, pad_x, pad_y):
        """This text on a rounded label with a soft shadow, as one picture."""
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
            c.drawImage(self.img, m + w / 2 - self.img.width() / 2, m + h / 2 - self.img.height() / 2 + 2 * k)

        out = Sprite.__new__(Sprite)
        out.img = offscreen(w + 2 * m, h + 2 * m, paint)
        out.w, out.h = out.img.width() / k, out.img.height() / k
        return out


# ---------------------------------------------------------------- the film
class Film:
    END_CY, END_R = 1196, 400      # where the tray rests on the end card
    sub_dt = 0.0                   # the time between two moments of an open shutter (0 = a single moment)

    def __init__(self):
        self.top, self.scene, self.side = Photo("top"), Photo("scene"), Photo("side")
        top, e = self.top, self.top.e
        top.make_table(self.scene)
        self.cut1, self.cut2 = top.cut(1), top.cut(2)
        self.t_hook = Sprite([("جوعان", INK), ("؟", PAPRIKA)], "Lalezar", 330)
        self.t_head = Sprite([("دجاج مشوي", INK)], "Lalezar", 208)
        self.t_rice = Sprite([("بالأرز", CREAM)], "Lalezar", 104).in_pill(PAPRIKA, 44, 8)
        self.t_please = Sprite([("تفضّل", INK)], "Lalezar", 250)
        self.t_name = Sprite([("مطعم الواحة", CREAM)], "Ruqaa", 205)
        self.t_cta = Sprite([("اطلب هسه", ESPRESSO)], "Tajawal", 70).in_pill(SAFFRON, 64, 30)

        # the tray's shadow for the fall, drawn once around the tray's own ellipse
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
        # the end card's background for the tray's last place: dark, a warm glow, the tray's shadow
        def end_bg(c):
            c.drawColor(ESPRESSO)
            glow = skia.Paint()
            glow.setShader(skia.GradientShader.MakeRadial(
                center=(W / 2, self.END_CY), radius=1050,
                colors=[skia.Color(178, 94, 30, 150), skia.Color(122, 54, 18, 70), skia.Color(40, 16, 6, 0)],
                positions=[0.0, 0.5, 1.0]))
            c.drawPaint(glow)
            k = self.END_R / top.R * 1.02
            c.translate(W / 2 - 16, self.END_CY + 30)
            c.rotate(math.degrees(e["th"]))
            dk = skia.Paint(AntiAlias=True, Color=0xC8000000)
            dk.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 34))
            c.drawOval(skia.Rect.MakeLTRB(-e["a"] * k, -e["b"] * k, e["a"] * k, e["b"] * k), dk)

        self.end_bg = offscreen(W, H, end_bg)

        # a soft slanted band of light, as a ready picture (it only ever slides)
        yy, xx = np.mgrid[0:1500, 0:900].astype(np.float32)
        dist = (xx - 450) * math.cos(math.radians(24)) + (yy - 750) * math.sin(math.radians(24))
        band = np.exp(-(dist / 78.0) ** 2) * 0.30
        self.shine = to_n32(np.ones((1500, 900, 3), np.float32) * np.array([1.0, 0.96, 0.88], np.float32), band)

        # the lens and the film: corners a little darker, a fine grain (five patterns in turn), as ready pictures
        rng = np.random.default_rng(11)
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        d = np.sqrt(((xx - W / 2) / (W * 0.82)) ** 2 + ((yy - H * 0.52) / (H * 0.66)) ** 2)
        vig = np.clip((d - 0.55) / 0.75, 0, 1) ** 1.7 * 0.20
        self.film = []
        for _ in range(5):
            n = rng.standard_normal((H, W)).astype(np.float32)
            for ax in (0, 1):               # soften the grain a little (a 1-2-1 blur each way)
                n = 0.25 * np.roll(n, 1, ax) + 0.5 * n + 0.25 * np.roll(n, -1, ax)
            n *= 0.046
            a = 1 - (1 - vig) * (1 - np.abs(n))
            o = np.empty((H, W, 4), np.uint8)
            o[..., 0] = o[..., 1] = o[..., 2] = np.clip(np.maximum(n, 0) * 255 + 0.5, 0, 255).astype(np.uint8)
            o[..., 3] = np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8)
            self.film.append(skia.Image.fromarray(o, colorType=skia.kBGRA_8888_ColorType,
                                                  alphaType=skia.kPremul_AlphaType, copy=True))

    # ---- shared drawing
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
        """A picture made around the tray's ellipse (shadow, ring), placed on the table under camera M."""
        e = self.top.e
        p = skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.save()
        c.concat(mat(M @ Tm(e["cx"] + dx, e["cy"] + dy) @ Sm(grow)))
        c.drawImage(img, -img.width() / 2, -img.height() / 2, LINEAR, p)
        c.restore()

    def finish(self, c, f):
        c.drawImage(self.film[f % len(self.film)], 0, 0)

    # ---- A: the hook and the hero (top view)
    def spin_a(self, t):
        if t < T_DROP:
            return -40.0
        return -40.0 * math.exp(-(t - T_DROP) / 0.42) + 5.5 * max(0.0, t - T_LAND)

    def cam_a(self, t):
        e = self.top.e
        z = 1.0 + 0.02 * prog(t, T_LAND, T_PUNCH)
        k = e_expo(prog(t, T_PUNCH, T_PUNCH + 0.28))
        z += 0.085 * k + 0.055 * prog(t, T_PUNCH + 0.28, T_B)
        cy = 1052 + 34 * k + 8 * prog(t, T_PUNCH + 0.28, T_B)
        dx = dy = 0.0
        if t >= T_LAND:
            d = t - T_LAND
            amp = 17 * math.exp(-d / 0.11)
            dx, dy = amp * math.sin(2 * math.pi * 13 * d + 0.6), amp * math.cos(2 * math.pi * 11 * d)
        return Tm(W / 2 + dx, cy + dy) @ Sm(z) @ Tm(-e["cx"], -e["cy"])

    def scene_a(self, c, t):
        ph, e = self.top, self.top.e
        M = self.cam_a(t)
        out = e_in2(prog(t, T_B - 0.14, T_B))       # dive into the dish at the end
        G = about(W / 2, 1010, 1 + 0.75 * out)
        M = G @ M
        land = prog(t, T_LAND, T_LAND + 0.15)
        if land < 1:
            self.photo(c, ph, M, table=True)
        if land > 0:
            self.photo(c, ph, M, alpha=land)
        deg = self.spin_a(t)
        # the fall: the tray comes from the camera down to the table
        fall = prog(t, T_DROP, T_LAND)
        height = 1 - fall * fall
        s_drop = 1 / (1 - 0.58 * height)
        if t >= T_LAND:
            d = t - T_LAND
            s_drop = 1 - 0.028 * math.exp(-d / 0.085) * math.sin(2 * math.pi * 6.5 * d)
        Mt = M @ about(e["cx"], e["cy"], s_drop) @ Tm(70 * height, -130 * height)
        if T_DROP <= t and land < 1:
            self.around_tray(c, self.shadow, M, -42 - 230 * height, 38 + 210 * height, 1 + 0.6 * height,
                             0.30 * (1 - land) / (1 + 2.2 * height))
        # words on the table, behind the tray
        c.save()
        c.concat(mat(G))
        if t < T_HEAD:
            k = e_back(prog(t, -0.09, 0.26), 2.4)
            d = t - T_LAND
            hop = -22 * math.exp(-d / 0.12) * math.cos(2 * math.pi * 5 * d) if d >= 0 else 0
            go = e_in2(prog(t, T_HEAD - 0.2, T_HEAD))
            self.t_hook.draw(c, W / 2, 452 + hop - 150 * go, scale=lerp(0.55, 1.0, k) * (1 - 0.1 * go), alpha=1 - go)
        else:
            k = e_expo(prog(t, T_HEAD, T_HEAD + 0.42))
            c.save()
            c.clipRect(skia.Rect.MakeLTRB(0, 0, W, 478))
            vis = 1 - prog(t, T_B - 0.17, T_B - 0.08)
            self.t_head.draw(c, W / 2, 362 + 240 * (1 - k), alpha=prog(t, T_HEAD, T_HEAD + 0.08) * vis)
            c.restore()
            ln = e_out3(prog(t, T_HEAD + 0.25, T_HEAD + 0.6))
            if ln > 0:
                lp = skia.Paint(AntiAlias=True, Color=PAPRIKA, StrokeWidth=6, Style=skia.Paint.kStroke_Style,
                                StrokeCap=skia.Paint.kRound_Cap)
                lp.setAlphaf(vis)
                c.drawLine(W / 2 - 430 * ln, 490, W / 2 + 430 * ln, 490, lp)
        c.restore()
        if t >= T_DROP:
            self.tray(c, Mt, deg, alpha=prog(t, T_DROP, T_DROP + 0.06))
        sh = prog(t, T_PUNCH + 0.05, T_PUNCH + 0.75)
        if 0 < sh < 1:                   # light passing over the dish, only inside the tray
            path = skia.Path()
            path.addOval(skia.Rect.MakeLTRB(-e["a"] + 3, -e["b"] + 3, e["a"] - 3, e["b"] - 3))
            path.transform(mat(Mt @ Tm(e["cx"], e["cy"]) @ Rm(e["th"])))
            c.save()
            c.clipPath(path, True)
            c.drawImage(self.shine, lerp(-900, W, e_io(sh)), 300)
            c.restore()
        # a label stuck on top, on the beat
        if t >= T_PUNCH:
            k = e_back(prog(t, T_PUNCH, T_PUNCH + 0.34), 2.6)
            c.save()
            c.concat(mat(G))
            self.t_rice.draw(c, 300, 566, scale=k, rot=-6, alpha=1 - prog(t, T_B - 0.17, T_B - 0.08))
            c.restore()

    # ---- B, C: two close looks
    def cam_b(self, t):
        p = prog(t, T_B, T_C)
        z = lerp(1.70, 1.84, p) * lerp(0.80, 1.0, e_expo(prog(t, T_B, T_B + 0.24)))
        whip = -430 * e_in2(prog(t, T_C - 0.13, T_C))
        return cam(lerp(578, 550, p), lerp(905, 935, p), z, W / 2 + whip, H / 2)

    def cam_c(self, t):
        p = prog(t, T_C, T_D + 0.3)
        whip = 700 * (1 - e_expo(prog(t, T_C, T_C + 0.22)))
        return cam(lerp(740, 702, p), lerp(1128, 1094, p), lerp(1.76, 1.64, p), W / 2 + whip, H / 2)

    # ---- D: three cards on dark; the big one then opens up into the next shot
    CARDS = (
        dict(ph="side", box=(44, 220, 1036, 1050), t=T_D + 0.04, z=(0.90, 0.955), f0=(564.5, 986), f1=(564.5, 986)),
        dict(ph="top", box=(44, 1080, 526, 1690), t=T_D + 0.30, z=(1.30, 1.42), f0=(596, 884), f1=(620, 912)),
        dict(ph="scene", box=(554, 1080, 1036, 1690), t=T_D + 0.60, z=(1.62, 1.52), f0=(812, 1222), f1=(790, 1198)),
    )
    T_OPEN = T_E - 0.32

    def scene_d(self, c, t):
        up = e_expo(prog(t, T_D - 0.02, T_D + 0.22))
        c.drawRect(skia.Rect.MakeLTRB(0, H * (1 - up), W, H), skia.Paint(Color=ESPRESSO))
        opening = e_io(prog(t, self.T_OPEN, T_E))
        side_cam = self.cam_e(self.side, T_E)
        for i, cd in enumerate(self.CARDS):
            if t < cd["t"]:
                continue
            x0, y0, x1, y1 = cd["box"]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            p = prog(t, cd["t"], T_E)
            k = e_back(prog(t, cd["t"], cd["t"] + 0.30), 2.0)
            k *= 1 + 0.022 * (pulse(t, T_D + 1.2, 0.1) + pulse(t, T_D + 1.8, 0.1))
            ph = getattr(self, cd["ph"])
            z = lerp(cd["z"][0], cd["z"][1], p)
            M = cam(lerp(cd["f0"][0], cd["f1"][0], p), lerp(cd["f0"][1], cd["f1"][1], p), z, cx, cy)
            radius, alpha = 38.0, prog(t, cd["t"], cd["t"] + 0.07)
            c.save()
            if i == 0 and opening > 0:          # the card grows to the whole screen, its camera becomes the next shot's
                x0, y0, x1, y1 = lerp(x0, 0, opening), lerp(y0, 0, opening), lerp(x1, W, opening), lerp(y1, H, opening)
                M = M * (1 - opening) + side_cam * opening
                radius *= 1 - opening
            else:
                if opening > 0:
                    c.translate(0, 1100 * e_in2(opening))
                c.concat(mat(about(cx, cy, lerp(0.72, 1.0, k))))
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(x0, y0, x1, y1), radius, radius)
            c.save()
            c.clipRRect(rr, True)
            self.photo(c, ph, M, alpha=alpha)
            c.restore()
            edge = skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=3, Color=SAFFRON)
            edge.setAlphaf(0.55 * alpha * (1 - opening))
            c.drawRRect(rr, edge)
            c.restore()

    # ---- E: the same dish from three sides, then down to the end card
    def lay(self, t):
        """Where the tray sits on screen from the three views to the end: centre y and radius."""
        p = e_io(prog(t, T_E3 + 0.15, T_F))
        if t < T_E2:
            m = 1.00 + 0.03 * prog(t, T_E, T_E2)
        elif t < T_E3:
            m = 1.08 + 0.03 * prog(t, T_E2, T_E3)
        else:
            m = lerp(1.17, 1.0, e_out3(prog(t, T_E3, T_E3 + 0.55)))
        pop = 0.03 * (pulse(t, T_E, 0.08) + pulse(t, T_E2, 0.08) + pulse(t, T_E3, 0.08))
        return lerp(1000, self.END_CY, p), lerp(458, self.END_R, p) * (m + pop)

    def cam_e(self, ph, t):
        cy, R = self.lay(t)
        return Tm(W / 2, cy) @ Sm(R / ph.R) @ Tm(-ph.e["cx"], -ph.e["cy"])

    def spin_e(self, t):
        return 5.0 * max(0.0, t - T_E3)

    def scene_e(self, c, t):
        if t < T_E2:
            self.photo(c, self.side, self.cam_e(self.side, t))
        elif t < T_E3:
            self.photo(c, self.scene, self.cam_e(self.scene, t))
        else:
            self.photo(c, self.top, self.cam_e(self.top, t))
            self.tray(c, self.cam_e(self.top, t), self.spin_e(t))
        k = e_back(prog(t, T_E + 0.03, T_E + 0.33), 2.2)
        go = e_in2(prog(t, T_E3 + 0.2, T_E3 + 0.45))
        if k > 0 and go < 1:
            self.t_please.draw(c, W / 2, 338 - 120 * go, scale=lerp(0.6, 1.0, k), alpha=prog(t, T_E + 0.03, T_E + 0.1) * (1 - go))

    # ---- F: the end card
    def scene_f(self, c, t):
        ph = self.top
        M = self.cam_e(ph, t)
        cy, R = self.lay(t)
        grow = e_out3(prog(t, T_F, T_F + 0.55))
        breathe = about(W / 2, cy, 1 + 0.035 * prog(t, T_F, DUR))      # the whole card drifts closer, slowly
        if grow < 1:
            self.photo(c, ph, M)
        steps = 4 if grow < 1 else 1     # the dark spreads out from under the tray, in a few nested circles
        for j in range(steps):
            c.save()
            if grow < 1:
                tj = t + ((steps - 1 - j + 0.5) / steps - 0.5) * self.sub_dt
                path = skia.Path()
                path.addCircle(W / 2, cy, lerp(R * 0.92, 2300, e_out3(prog(tj, T_F, T_F + 0.55))))
                c.clipPath(path, True)
            c.concat(mat(breathe))
            bp = skia.Paint()
            bp.setAlphaf(1.0 / (steps - j))
            c.drawImage(self.end_bg, 0, 0, LINEAR, bp)
            c.restore()
        self.tray(c, breathe @ M, self.spin_e(t))
        # the name
        k = e_out3(prog(t, T_NAME, T_NAME + 0.5))
        if k > 0:
            self.t_name.draw(c, W / 2, 372 + 34 * (1 - k), scale=lerp(0.92, 1.0, k), alpha=k)
            sweep = prog(t, T_NAME + 0.45, T_NAME + 1.15)
            if 0 < sweep < 1:    # a band of light crossing the letters once
                c.saveLayer()
                self.t_name.draw(c, W / 2, 372, alpha=1.0)
                x = lerp(W / 2 + self.t_name.w / 2 + 160, W / 2 - self.t_name.w / 2 - 160, sweep)
                sp = skia.Paint()
                sp.setBlendMode(skia.BlendMode.kSrcIn)
                sp.setShader(skia.GradientShader.MakeLinear(
                    points=[(x - 110, 0), (x + 110, 60)],
                    colors=[0x00FFFFFF, 0xFFFFD98A, 0x00FFFFFF], positions=[0, 0.5, 1]))
                c.drawPaint(sp)
                c.restore()
        ln = e_out3(prog(t, T_NAME + 0.3, T_NAME + 0.8))
        if ln > 0:
            lp = skia.Paint(AntiAlias=True, Color=SAFFRON, StrokeWidth=4, Style=skia.Paint.kStroke_Style,
                            StrokeCap=skia.Paint.kRound_Cap)
            y = 532
            c.drawLine(W / 2 - 26 - 170 * ln, y, W / 2 - 26, y, lp)
            c.drawLine(W / 2 + 26, y, W / 2 + 26 + 170 * ln, y, lp)
            d = skia.Path()
            d.moveTo(W / 2, y - 11)
            d.lineTo(W / 2 + 11, y)
            d.lineTo(W / 2, y + 11)
            d.lineTo(W / 2 - 11, y)
            d.close()
            dp = skia.Paint(AntiAlias=True, Color=SAFFRON)
            dp.setAlphaf(ln)
            c.drawPath(d, dp)
        if t >= T_CTA:
            k = e_back(prog(t, T_CTA, T_CTA + 0.36), 2.4)
            k *= 1 + 0.06 * (pulse(t, T_CTA + 0.6, 0.11) + pulse(t, T_CTA + 1.2, 0.11))
            self.t_cta.draw(c, W / 2, 652, scale=k)

    # ---- one frame
    def draw(self, c, t, f=0):
        if t < T_B:
            self.scene_a(c, t)
        elif t < T_C:
            self.photo(c, self.side, self.cam_b(t))
        elif t < T_E:
            if t < T_D + 0.25:
                self.photo(c, self.scene, self.cam_c(t))
            if t >= T_D - 0.02:
                self.scene_d(c, t)
        elif t < T_F:
            self.scene_e(c, t)
        else:
            self.scene_f(c, t)
        self.finish(c, f)

    # fast moves and how many moments of the open shutter are averaged for them
    FAST = ((T_DROP - 0.03, T_LAND + 0.12, 14), (T_PUNCH - 0.02, T_PUNCH + 0.16, 8), (T_B - 0.16, T_B + 0.2, 14),
            (T_C - 0.15, T_C + 0.2, 40), (T_D - 0.03, T_D + 0.22, 24), (T_E - 0.33, T_E + 0.02, 20),
            (T_F - 0.02, T_F + 0.45, 12))
    CUTS = (T_B, T_C, T_E, T_E2, T_E3)

    def frame(self, f, buf, surf, acc):
        """Frame f into buf (BGRA); moves that are fast get a real shutter (several moments averaged)."""
        t = f / FPS
        c = surf.getCanvas()
        n = max([k for a, b, k in self.FAST if a <= t <= b] or [1])
        self.sub_dt = 0.0
        if n > 1:
            half = 0.31 / FPS
            lo, hi = max(0.0, t - half), t + half
            for cut in self.CUTS:           # a cut is never smeared across: the open shutter slides to this frame's side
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
    ap.add_argument("--frames")
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--out", default=os.path.join(OUT, "reel.mp4"))
    ap.add_argument("--music", default=os.path.join(OUT, "music.wav"))
    a = ap.parse_args()
    os.makedirs(os.path.join(OUT, "frames"), exist_ok=True)
    t0 = time.time()
    film = Film()
    buf, surf = np.zeros((H, W, 4), np.uint8), skia.Surface(W, H)
    acc = np.zeros((H, W, 4), np.uint16)
    print(f"setup {time.time() - t0:.1f} s", flush=True)
    if a.frames:
        for s in a.frames.split(","):
            t = float(s)
            film.frame(int(round(t * FPS)), buf, surf, acc)
            Image.fromarray(buf[..., 2::-1]).save(os.path.join(OUT, "frames", f"f-{t:06.3f}.jpg"), quality=92)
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
        sheet.save(os.path.join(OUT, "sheet.jpg"), quality=88)
        print(f"sheet {time.time() - t0:.1f} s", flush=True)
        return
    n = int(round(DUR * FPS))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", a.music, "-c:v", "libx264", "-preset", "slow", "-crf", "19", "-pix_fmt", "yuv420p",
           "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-c:a", "aac", "-b:a", "192k", "-t", f"{DUR}", "-movflags", "+faststart", a.out]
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


if __name__ == "__main__":
    main()
