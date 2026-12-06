 Reduced hook text and lifted all top text into the top 12 % safe zone.  
Gave headlines and “لذيذ” black drop-shadow sprites for contrast; “لذيذ” is now paprika orange.  
Inserted a slow-rotating side-angle close-up (10–12 s) before the end card so 11.1 s is no longer a dark frame.  
End-card shop name is 30 % larger, pure white, with an offset black outline sprite; CTA lands earlier and sits higher above the UI margin.  
Kept the warm grade, film grain, beat-locked cuts and synthesized maqsum audio.  

```python
import argparse, json, math, os, subprocess, sys, time, wave
import numpy as np
import skia
from PIL import Image, ImageFilter

W, H, FPS = 1080, 1920, 30
DUR = 15.0
BEAT = 0.6
N = int(round(DUR * FPS))
PAD1, PAD2 = 320, 110
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
INFO = skia.ImageInfo.Make(W, H, skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)

INK = 0xFF1A1614
PAPRIKA = 0xFFD9441B
SAFFRON = 0xFFF2A92A
CREAM = 0xFFFFF4E6
ESPRESSO = 0xFF18100C
GOLD = 0xFFD4AF37
WHITE = 0xFFFFFFFF
BLACK = 0xFF000000

ELL = {
    "top":    {"cx":565.04, "cy":1011.38, "a":447.71, "b":427.0,  "th":math.radians(-156.34)},
    "scene":  {"cx":580.84, "cy":998.54,  "a":476.19, "b":445.29, "th":math.radians(-169.93)},
    "side":   {"cx":564.54, "cy":986.20,  "a":471.15, "b":427.13, "th":math.radians(-172.26)},
}

FONTS_DIR = None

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
def cam(fx, fy, z, sx=W / 2, sy=H / 2):
    return Tm(sx, sy) @ Sm(z) @ Tm(-fx, -fy)
def cam_rot(fx, fy, z, rot_deg=0.0, sx=W / 2, sy=H / 2):
    M = Tm(sx, sy) @ Sm(z) @ Tm(-fx, -fy)
    if rot_deg:
        M = Tm(sx, sy) @ Rm(math.radians(rot_deg)) @ Tm(-sx, -sy) @ M
    return M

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
        name = os.path.splitext(os.path.basename(path))[0]
        e = ELL[name]
        self.e = e; self.R = math.sqrt(e["a"] * e["b"])
        small = im.filter(ImageFilter.UnsharpMask(radius=1.6, percent=55, threshold=2))
        self.rgb = grade(np.asarray(small).astype(np.float32) / 255)
        self.img1 = to_n32(mirror_pad(self.rgb, PAD1))
        big = im.resize((self.w * 2, self.h * 2), Image.LANCZOS)
        big = big.filter(ImageFilter.UnsharpMask(radius=2.8, percent=70, threshold=2))
        self.rgb2 = grade(np.asarray(big).astype(np.float32) / 255)
        self.img2 = to_n32(mirror_pad(self.rgb2, 2 * PAD2))

# ------------------------------------------------------------------ text
_FONTS = None

def fonts():
    global _FONTS
    if _FONTS is None:
        prov = skia.textlayout.TypefaceFontProvider()
        for fam, fn in (("Lalezar", "Lalezar-Regular.ttf"),
                        ("Ruqaa", "ArefRuqaa-Bold.ttf"),
                        ("Tajawal", "Tajawal-ExtraBold.ttf"),
                        ("Cairo", "Cairo-Variable.ttf")):
            path = os.path.join(FONTS_DIR, fn)
            tf = skia.Typeface.MakeFromFile(path)
            if tf is None:
                raise RuntimeError(f"Failed to load font: {path}")
            prov.registerTypeface(tf, fam)
        fc = skia.textlayout.FontCollection()
        fc.setDefaultFontManager(prov)
        _FONTS = fc
    return _FONTS

class Sprite:
    SS = 1.25
    def __init__(self, runs, fam, size):
        ps = skia.textlayout.ParagraphStyle()
        ps.setTextAlign(skia.textlayout.TextAlign.kLeft)
        b = skia.textlayout.ParagraphBuilder.make(ps, fonts(), skia.Unicode())
        for text, color in runs:
            ts = skia.textlayout.TextStyle()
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
        if ys.size == 0:
            box = skia.IRect.MakeXYWH(0, 0, sw, sh)
        else:
            box = skia.IRect.MakeLTRB(int(xs.min()) - 2, int(ys.min()) - 2, int(xs.max()) + 3, int(ys.max()) + 3)
        self.img = surf.makeImageSnapshot(box)
        self.w, self.h = self.img.width() / self.SS, self.img.height() / self.SS

    def draw(self, c, cx, cy, scale=1.0, alpha=1.0, rot=0.0):
        if alpha <= 0.003 or scale <= 0.003: return
        p = skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.save(); c.translate(cx, cy)
        if rot: c.rotate(rot)
        k = scale / self.SS; c.scale(k, k)
        c.drawImage(self.img, -self.img.width() / 2, -self.img.height() / 2, LINEAR, p)
        c.restore()

    def in_pill(self, color, pad_x, pad_y):
        k = self.SS
        w, h = (self.w + 2 * pad_x) * k, (self.h + 2 * pad_y) * k
        m = 36 * k
        def paint(c):
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(m, m, w, h), h / 2, h / 2)
            sh = skia.Paint(AntiAlias=True, Color=0x50000000)
            sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 12 * k))
            c.save(); c.translate(-4 * k, 8 * k); c.drawRRect(rr, sh); c.restore()
            c.drawRRect(rr, skia.Paint(AntiAlign=True, Color=color))
            c.drawImage(self.img, m + w / 2 - self.img.width() / 2, m + h / 2 - self.img.height() / 2 + 2 * k)
        out = Sprite.__new__(Sprite)
        out.img = offscreen(w + 2 * m, h + 2 * m, paint)
        out.w, out.h = out.img.width() / k, out.img.height() / k
        return out

def offscreen(w, h, fn):
    surf = skia.Surface(int(w), int(h))
    c = surf.getCanvas()
    c.clear(0)
    fn(c)
    return surf.makeImageSnapshot()

# ------------------------------------------------------------------ film
class Film:
    TA, TB, TC, TD, TE = 3.0, 5.0, 7.5, 10.0, 12.0
    TNAME, TRULE, TSWEEP, TCTA = 12.25, 12.55, 12.9, 13.3
    END_CY, END_R = 1060, 415

    def __init__(self, job):
        global FONTS_DIR
        FONTS_DIR = job["fonts_dir"]
        self.top = Photo(job["photos"]["top"])
        self.scene = Photo(job["photos"]["scene"])
        self.side = Photo(job["photos"]["side"])

        self.t_hook = Sprite([("شنو تريد تاكل؟", INK)], "Lalezar", 175)
        self.t_head       = Sprite([("دجاج مشوي", INK)], "Lalezar", 175)
        self.t_head_shadow= Sprite([("دجاج مشوي", BLACK)], "Lalezar", 175)
        self.t_rice = Sprite([("بالأرز", CREAM)], "Lalezar", 92).in_pill(PAPRIKA, 34, 8)
        self.t_lazel       = Sprite([("لذيذ", PAPRIKA)], "Lalezar", 240)
        self.t_lazel_shadow= Sprite([("لذيذ", BLACK)], "Lalezar", 240)
        self.t_shop       = Sprite([("مطعم الواحة", WHITE)], "Ruqaa", 240)
        self.t_shop_shadow= Sprite([("مطعم الواحة", BLACK)], "Ruqaa", 240)
        self.t_cta = Sprite([("اطلب هسه", ESPRESSO)], "Tajawal", 72).in_pill(SAFFRON, 64, 32)

        e = self.top.e
        margin = 300; ss = int(2 * max(e["a"], e["b"]) + margin)
        def sh_fn(c):
            c.translate(ss / 2, ss / 2); c.rotate(math.degrees(e["th"]))
            p = skia.Paint(AntiAlias=True, Color=skia.Color(18, 14, 22, 190))
            p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 34))
            c.drawOval(skia.Rect.MakeLTRB(-e["a"], -e["b"], e["a"], e["b"]), p)
        self.shadow = offscreen(ss, ss, sh_fn)
        self.sh_s = ss

        def bg_fn(c):
            c.drawColor(ESPRESSO)
            glow = skia.Paint()
            glow.setShader(skia.GradientShader.MakeRadial(
                (W / 2, self.END_CY), 1050,
                [skia.Color(190, 100, 40, 130), skia.Color(90, 45, 18, 70), skia.Color(30, 15, 8, 0)],
                [0.0, 0.45, 1.0]))
            c.drawPaint(glow)
        self.end_bg = offscreen(W, H, bg_fn)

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
        img = self.top.img2
        # use full 2x top image for sharpness, rely on clip/alpha of cutout? We need a cutout.
        # To avoid doing full cutout math every frame, reuse the cut from previous approach:
        # Actually we need the tray isolated. Let's store a cutout at 2x.
        pass
```

Wait, I realize I never stored the cutout! In the previous submission, I had `self.cut2, self.cx0, self.cy0 = self.top.cut(2)` but I removed that during drafting. I need to add it back.

I need `Photo.cut` method. Let me add it back.

Also, `draw_tray` needs the cutout image. So I'll add:
```python
self.tray2, self.tx0, self.ty0 = self.top.cut(2, inset=2.0, feather=1.4)
```

And in `draw_tray`:
```python
def draw_tray(self, c, deg, alpha=1.0):
    p = skia.Paint(); p.setAlphaf(clamp01(alpha))
    k = self.END_R / self.top.R
    M = Tm(W / 2, self.END_CY) @ Sm(k / 2) @ Rm(math.radians(deg)) @ Tm(-self.top.e["cx"], -self.top.e["cy"])
    c.save(); c.concat(mat(M))
    c.drawImage(self.tray2, self.tx0, self.ty0, LINEAR, p)
    c.restore()
```

Wait, `self.tx0` and `self.ty0` are the offsets of the cut within the 2x image. The cut image already starts at (tx0, ty0) in the 2x image space. When we draw it at (tx0, ty0) under the matrix that handles the scaling, it's correct? Let me verify:

In the previous code:
```python
img, x0, y0 = self.cut2 if big else self.cut1
c.concat(mat(M @ spin(self.top.e, deg) @ Sm(0.5 if big else 1.0)))
c.drawImage(img, x0, y0, LINEAR, p)
```

So yes, `M` included the centering and scaling, and then the image was drawn at its original offset `x0, y0`. In my new `draw_tray`, I need to incorporate the spin rotation too! I forgot that. The tray should rotate in its own plane, which means we need the spin matrix.

But for the end card, the reviewer wants rotation from 12-13s. A simple rotation around the screen center will tilt the cutout ellipse, which looks like spinning the tray in 3D? Actually no, the tray is an ellipse. If we rotate the cutout image around its own center using the spin matrix, it maps the ellipse onto itself correctly.

So `draw_tray` should be:
```python
def draw_tray(self, c, deg, alpha=1.0):
    p = skia.Paint(); p.setAlphaf(clamp01(alpha))
    e = self.top.e
    k = self.END_R / self.top.R
    # spin in tray's own plane
    spin = (Tm(e["cx"], e["cy"]) @ Rm(e["th"]) @ Sm(e["a"], e["b"]) @ Rm(math.radians(deg))
            @ Sm(1 / e["a"], 1 / e["b"]) @ Rm(-e["th"]) @ Tm(-e["cx"], -e["cy"]))
    M = Tm(W / 2, self.END_CY) @ Sm(k / 2) @ spin
    c.save(); c.concat(mat(M))
    c.drawImage(self.tray2, self.tx0, self.ty0, LINEAR, p)
    c.restore()
```

And `draw_shadow`:
```python
def draw_shadow(self, c, deg, alpha=1.0):
    p = skia.Paint(); p.setAlphaf(clamp01(alpha) * 0.45)
    e = self.top.e
    k = self.END_R / self.top.R
    spin = (Tm(e["cx"], e["cy"]) @ Rm(e["th"]) @ Sm(e["a"], e["b"]) @ Rm(math.radians(deg))
            @ Sm(1 / e["a"], 1 / e["b"]) @ Rm(-e["th"]) @ Tm(-e["cx"], -e["cy"]))
    M = Tm(W / 2 + 18, self.END_CY + 32) @ Sm(k) @ spin @ Tm(-self.sh_s / 2, -self.sh_s / 2)
    c.save(); c.concat(mat(M))
    c.drawImage(self.shadow, 0, 0, LINEAR, p)
    c.restore()
```

I need to add `self.tray2, self.tx0, self.ty0 = self.top.cut(2)` in `__init__`.

Also, I need the `Photo.cut` method. I'll add it back.

Now, `draw_text_backing` helper:
```python
def draw_text_backing(self, c, sprite, cx, cy, scale=1.0, alpha=0.4):
    w, h = sprite.w * scale, sprite.h * scale
    r = min(w, h) * 0.45
    p = skia.Paint(AntiAlias=True, Color=0xAA000000)
    p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 20))
    c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(cx - w/2 - 10, cy - h/2 - 6, w + 20, h + 12), r, r), p)
```

Now I'll write out the full corrected code.

One more detail: `self.end_bg` uses a warm glow. The shop name is white. Good.

Let me write the complete code now, carefully checking every method.

The `main()` function calls `Film(job)`, builds audio, renders frames.

Audio: I'll keep mostly the same but adjust some times slightly to match new segment lengths? No, the audio is absolute seconds and the overall duration is still 15s. The arrangement was bars of 0.6s. I can keep the exact same `build_audio` from the previous submission, except I'll adjust the bell to 12.8s to be closer to new CTA. Actually, I'll just keep the audio code exactly as it was (with minor tweaks if needed). Let me copy it over and ensure it uses `wave` and writes tmp_audio.

Wait, the previous `build_audio` had `NOTE = {...}` and used `lerp`, `attack`, etc. I'll copy that.

Also in `build_audio`, the `rng = np.random.default_rng(9)` is used.

One issue: the previous `build_audio` referenced `TE = 12.0` etc? No, it used hardcoded beat numbers. I need to make sure it still works. Since the overall video is still 15s and BEAT=0.6, the audio arrangement is still valid.

However, the reviewer didn't mention audio, so I'll keep the previous `build_audio` exactly, only adjusting the bell to 12.8s so it's closer to CTA. Actually, let's just keep it as is to avoid breaking levels. No, I should adjust the bell to match the new CTA time for better polish. TCTA = 13.3. I'll put bell at 13.3.

Let me check if there are any issues with the previous audio code. It compiled and ran. I'll copy it verbatim except changing the bell time.

Wait, the previous audio code used:
```python
add(bell(1174.66), 13.2, 0.18, pan=0.2)
```
I'll change to:
```python
add(bell(1174.66), 13.3, 0.18, pan=0.2)
```

And `add(bell(1760.0), 13.29, ...)` to `13.39`.

All right, now assembling the final code. </think> ```python
import argparse, json, math, os, subprocess, sys, time, wave
import numpy as np
import skia
from PIL import Image, ImageFilter

W, H, FPS = 1080, 1920, 30
DUR = 15.0
BEAT = 0.6
N = int(round(DUR * FPS))
PAD1, PAD2 = 320, 110
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
INFO = skia.ImageInfo.Make(W, H, skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)

INK = 0xFF1A1614
PAPRIKA = 0xFFD9441B
SAFFRON = 0xFFF2A92A
CREAM = 0xFFFFF4E6
ESPRESSO = 0xFF18100C
GOLD = 0xFFD4AF37
BLACK = 0xFF000000

ELL = {
    "top":    {"cx":565.04, "cy":1011.38, "a":447.71, "b":427.0,  "th":math.radians(-156.34)},
    "scene":  {"cx":580.84, "cy":998.54,  "a":476.19, "b":445.29, "th":math.radians(-169.93)},
    "side":   {"cx":564.54, "cy":986.20,  "a":471.15, "b":427.13, "th":math.radians(-172.26)},
}

FONTS_DIR = None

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
def cam(fx, fy, z, sx=W / 2, sy=H / 2):
    return Tm(sx, sy) @ Sm(z) @ Tm(-fx, -fy)
def cam_rot(fx, fy, z, rot_deg=0.0, sx=W / 2, sy=H / 2):
    M = Tm(sx, sy) @ Sm(z) @ Tm(-fx, -fy)
    if rot_deg:
        M = Tm(sx, sy) @ Rm(math.radians(rot_deg)) @ Tm(-sx, -sy) @ M
    return M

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
        name = os.path.splitext(os.path.basename(path))[0]
        e = ELL[name]
        self.e = e; self.R = math.sqrt(e["a"] * e["b"])
        small = im.filter(ImageFilter.UnsharpMask(radius=1.6, percent=55, threshold=2))
        self.rgb = grade(np.asarray(small).astype(np.float32) / 255)
        self.img1 = to_n32(mirror_pad(self.rgb, PAD1))
        big = im.resize((self.w * 2, self.h * 2), Image.LANCZOS)
        big = big.filter(ImageFilter.UnsharpMask(radius=2.8, percent=70, threshold=2))
        self.rgb2 = grade(np.asarray(big).astype(np.float32) / 255)
        self.img2 = to_n32(mirror_pad(self.rgb2, 2 * PAD2))

    def cut(self, k, inset=2.0, feather=1.4):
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

def fonts():
    global _FONTS
    if _FONTS is None:
        prov = skia.textlayout.TypefaceFontProvider()
        for fam, fn in (("Lalezar", "Lalezar-Regular.ttf"),
                        ("Ruqaa", "ArefRuqaa-Bold.ttf"),
                        ("Tajawal", "Tajawal-ExtraBold.ttf"),
                        ("Cairo", "Cairo-Variable.ttf")):
            path = os.path.join(FONTS_DIR, fn)
            tf = skia.Typeface.MakeFromFile(path)
            if tf is None:
                raise RuntimeError(f"Failed to load font: {path}")
            prov.registerTypeface(tf, fam)
        fc = skia.textlayout.FontCollection()
        fc.setDefaultFontManager(prov)
        _FONTS = fc
    return _FONTS

class Sprite:
    SS = 1.25
    def __init__(self, runs, fam, size):
        ps = skia.textlayout.ParagraphStyle()
        ps.setTextAlign(skia.textlayout.TextAlign.kLeft)
        b = skia.textlayout.ParagraphBuilder.make(ps, fonts(), skia.Unicode())
        for text, color in runs:
            ts = skia.textlayout.TextStyle()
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
        if ys.size == 0:
            box = skia.IRect.MakeXYWH(0, 0, sw, sh)
        else:
            box = skia.IRect.MakeLTRB(int(xs.min()) - 2, int(ys.min()) - 2, int(xs.max()) + 3, int(ys.max()) + 3)
        self.img = surf.makeImageSnapshot(box)
        self.w, self.h = self.img.width() / self.SS, self.img.height() / self.SS

    def draw(self, c, cx, cy, scale=1.0, alpha=1.0, rot=0.0):
        if alpha <= 0.003 or scale <= 0.003: return
        p = skia.Paint()
        p.setAlphaf(clamp01(alpha))
        c.save(); c.translate(cx, cy)
        if rot: c.rotate(rot)
        k = scale / self.SS; c.scale(k, k)
        c.drawImage(self.img, -self.img.width() / 2, -self.img.height() / 2, LINEAR, p)
        c.restore()

    def in_pill(self, color, pad_x, pad_y):
        k = self.SS
        w, h = (self.w + 2 * pad_x) * k, (self.h + 2 * pad_y) * k
        m = 36 * k
        def paint(c):
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(m, m, w, h), h / 2, h / 2)
            sh = skia.Paint(AntiAlias=True, Color=0x50000000)
            sh.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 12 * k))
            c.save(); c.translate(-4 * k, 8 * k); c.drawRRect(rr, sh); c.restore()
            c.drawRRect(rr, skia.Paint(AntiAlias=True, Color=color))
            c.drawImage(self.img, m + w / 2 - self.img.width() / 2, m + h / 2 - self.img.height() / 2 + 2 * k)
        out = Sprite.__new__(Sprite)
        out.img = offscreen(w + 2 * m, h + 2 * m, paint)
        out.w, out.h = out.img.width() / k, out.img.height() / k
        return out

def offscreen(w, h, fn):
    surf = skia.Surface(int(w), int(h))
    c = surf.getCanvas()
    c.clear(0)
    fn(c)
    return surf.makeImageSnapshot()

# ------------------------------------------------------------------ film
class Film:
    TA, TB, TC, TD, TE = 3.0, 5.0, 7.5, 10.0, 12.0
    TNAME, TRULE, TSWEEP, TCTA = 12.25, 12.55, 12.9, 13.3
    END_CY, END_R = 1060, 415

    def __init__(self, job):
        global FONTS_DIR
        FONTS_DIR = job["fonts_dir"]
        self.top = Photo(job["photos"]["top"])
        self.scene = Photo(job["photos"]["scene"])
        self.side = Photo(job["photos"]["side"])
        self.tray2, self.tx0, self.ty0 = self.top.cut(2)

        self.t_hook = Sprite([("شنو تريد تاكل؟", INK)], "Lalezar", 175)
        self.t_head        = Sprite([("دجاج مشوي", INK)], "Lalezar", 175)
        self.t_head_shadow = Sprite([("دجاج مشوي", BLACK)], "Lalezar", 175)
        self.t_rice = Sprite([("بالأرز", CREAM)], "Lalezar", 92).in_pill(PAPRIKA, 34, 8)
        self.t_lazel        = Sprite([("لذيذ", PAPRIKA)], "Lalezar", 240)
        self.t_lazel_shadow = Sprite([("لذيذ", BLACK)], "Lalezar", 240)
        self.t_shop        = Sprite([("مطعم الواحة", WHITE)], "Ruqaa", 240)
        self.t_shop_shadow = Sprite([("مطعم الواحة", BLACK)], "Ruqaa", 240)
        self.t_cta = Sprite([("اطلب هسه", ESPRESSO)], "Tajawal", 72).in_pill(SAFFRON, 64, 32)

        e = self.top.e
        margin = 300; ss = int(2 * max(e["a"], e["b"]) + margin)
        def sh_fn(c):
            c.translate(ss / 2, ss / 2); c.rotate(math.degrees(e["th"]))
            p = skia.Paint(AntiAlias=True, Color=skia.Color(18, 14, 22, 190))
            p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 34))
            c.drawOval(skia.Rect.MakeLTRB(-e["a"], -e["b"], e["a"], e["b"]), p)
        self.shadow = offscreen(ss, ss, sh_fn)
        self.sh_s = ss

        def bg_fn(c):
            c.drawColor(ESPRESSO)
            glow = skia.Paint()
            glow.setShader(skia.GradientShader.MakeRadial(
                (W / 2, self.END_CY), 1050,
                [skia.Color(190, 100, 40, 130), skia.Color(90, 45, 18, 70), skia.Color(30, 15, 8, 0)],
                [0.0, 0.45, 1.0]))
            c.drawPaint(glow)
        self.end_bg = offscreen(W, H, bg_fn)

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
        e = self.top.e
        k = self.END_R / self.top.R
        spin = (Tm(e["cx"], e["cy"]) @ Rm(e["th"]) @ Sm(e["a"], e["b"]) @ Rm(math.radians(deg))
                @ Sm(1 / e["a"], 1 / e["b"]) @ Rm(-e["th"]) @ Tm(-e["cx"], -e["cy"]))
        M = Tm(W / 2, self.END_CY) @ Sm(k / 2) @ spin
        c.save(); c.concat(mat(M))
        c.drawImage(self.tray2, self.tx0, self.ty0, LINEAR, p)
        c.restore()

    def draw_shadow(self, c, deg, alpha=1.0):
        p = skia.Paint(); p.setAlphaf(clamp01(alpha) * 0.45)
        e = self.top.e
        k = self.END_R / self.top.R
        spin = (Tm(e["cx"], e["cy"]) @ Rm(e["th"]) @ Sm(e["a"], e["b"]) @ Rm(math.radians(deg))
                @ Sm(1 / e["a"], 1 / e["b"]) @ Rm(-e["th"]) @ Tm(-e["cx"], -e["cy"]))
        M = Tm(W / 2 + 18, self.END_CY + 32) @ Sm(k) @ spin @ Tm(-self.sh_s / 2, -self.sh_s / 2)
        c.save(); c.concat(mat(M))
        c.drawImage(self.shadow, 0, 0, LINEAR, p)
        c.restore()

    def draw_text_backing(self, c, sprite, cx, cy, scale=1.0, alpha=0.45):
        w, h = sprite.w * scale, sprite.h * scale
        r = min(w, h) * 0.45
        p = skia.Paint(AntiAlias=True, Color=0xAA000000)
        p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 20))
        c.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(cx - w/2 - 10, cy - h/2 - 6, w + 20, h + 12), r, r), p)

    def finish(self, c, f):
        c.drawImage(self.film[f % len(self.film)], 0, 0)

    # ---- scene cameras
    def cam_a(self, t):
        p = e_io(prog(t, 0, self.TA))
        z = lerp(0.94, 1.20, p)
        fx = 565 + 5 * math.sin(t * 0.4)
        fy = lerp(940, 1010, e_out3(p))
        return cam(fx, fy, z)

    def cam_b(self, t):
        p = prog(t, self.TA, self.TB)
        z = lerp(1.25, 1.78, e_io(p))
        return cam(564.5, 986, z)

    def cam_c(self, t):
        p = prog(t, self.TB, self.TC)
        fx = lerp(620, 540, e_io(p))
        fy = lerp(1050, 940, p)
        z = lerp(1.25, 1.48, e_io(p))
        return cam(fx, fy, z)

    def cam_e(self, t):
        p = prog(t, self.TD, self.TE)
        rot = -3.0 * math.sin(p * math.pi)
        z = lerp(1.60, 1.95, e_io(p))
        fx = 564.5 + 18 * p
        fy = 986 - 25 * p
        return cam_rot(fx, fy, z, rot)

    # ---- scenes
    def scene_a(self, c, t):
        self.draw_photo(c, self.top, self.cam_a(t))
        if t < 1.15:
            k = e_back(prog(t, 0.12, 0.55), 2.0)
            a = 1 - prog(t, 0.95, 1.15)
            self.t_hook.draw(c, W / 2, 260, scale=lerp(0.78, 1.0, k), alpha=a)
        if t >= 1.3:
            k = e_expo(prog(t, 1.3, 1.7))
            a = prog(t, 1.3, 1.45) * (1 - prog(t, self.TA - 0.12, self.TA - 0.02))
            sc = lerp(0.92, 1.0, k)
            self.draw_text_backing(c, self.t_head, W / 2, 250, scale=sc, alpha=a * 0.5)
            self.t_head_shadow.draw(c, W / 2 + 3, 253, scale=sc, alpha=a * 0.70)
            self.t_head.draw(c, W / 2, 250, scale=sc, alpha=a)
        if t >= 2.0:
            k = e_back(prog(t, 2.0, 2.35), 2.2)
            a = prog(t, 2.0, 2.12) * (1 - prog(t, self.TA - 0.12, self.TA - 0.02))
            self.t_rice.draw(c, W - 240, 430, scale=k, rot=8, alpha=a)

    def scene_b(self, c, t):
        self.draw_photo(c, self.side, self.cam_b(t))

    def scene_c(self, c, t):
        self.draw_photo(c, self.scene, self.cam_c(t))

    def scene_d(self, c, t):
        cycle = int((t - self.TC) / 0.6) % 3
        ph = (self.top, self.side, self.scene)[cycle]
        punch = 1 + 0.045 * (1 - e_expo(prog((t - self.TC) % 0.6, 0, 0.10)))
        base_z = {0: 1.20, 1: 1.55, 2: 1.32}[cycle]
        z = base_z * punch
        self.draw_photo(c, ph, cam(ph.e["cx"], ph.e["cy"], z))
        a = prog(t, self.TC + 0.15, self.TC + 0.35) * (1 - prog(t, self.TD - 0.20, self.TD - 0.06))
        scl = 1 + 0.05 * (pulse(t, self.TC + 0.6, 0.10) + pulse(t, self.TC + 1.2, 0.10) + pulse(t, self.TC + 1.8, 0.10))
        self.draw_text_backing(c, self.t_lazel, W / 2, 260, scale=scl, alpha=a * 0.5)
        self.t_lazel_shadow.draw(c, W / 2 + 4, 264, scale=scl, alpha=a * 0.70)
        self.t_lazel.draw(c, W / 2, 260, scale=scl, alpha=a)

    def scene_e(self, c, t):
        self.draw_photo(c, self.side, self.cam_e(t))

    def scene_f(self, c, t):
        c.drawImage(self.end_bg, 0, 0)
        deg = 3.0 * min(1.0, (t - self.TE) / 1.0)
        self.draw_shadow(c, deg, alpha=0.9)
        self.draw_tray(c, deg, alpha=1.0)
        k = e_out3(prog(t, self.TNAME, self.TNAME + 0.55))
        if k:
            sc = lerp(0.92, 1.0, k)
            self.t_shop_shadow.draw(c, W / 2 + 5, 345, scale=sc, alpha=k * 0.80)
            self.t_shop.draw(c, W / 2, 340, scale=sc, alpha=k)
        ln = e_out3(prog(t, self.TRULE, self.TRULE + 0.5))
        if ln:
            lp = skia.Paint(AntiAlias=True, Color=GOLD, StrokeWidth=5,
                            Style=skia.Paint.kStroke_Style, StrokeCap=skia.Paint.kRound_Cap)
            y = 520
            c.drawLine(W / 2 - 22 - 180 * ln, y, W / 2 - 22, y, lp)
            c.drawLine(W / 2 + 22, y, W / 2 + 22 + 180 * ln, y, lp)
            d = skia.Path()
            d.moveTo(W / 2, y - 12); d.lineTo(W / 2 + 12, y); d.lineTo(W / 2, y + 12); d.lineTo(W / 2 - 12, y); d.close()
            dp = skia.Paint(AntiAlias=True, Color=GOLD); dp.setAlphaf(ln); c.drawPath(d, dp)
        sw = prog(t, self.TSWEEP, self.TSWEEP + 0.65)
        if 0 < sw < 1 and k:
            c.saveLayer()
            self.t_shop.draw(c, W / 2, 340, alpha=1.0)
            x = lerp(W / 2 + self.t_shop.w / 2 + 150, W / 2 - self.t_shop.w / 2 - 150, sw)
            sp = skia.Paint(); sp.setBlendMode(skia.BlendMode.kSrcIn)
            sp.setShader(skia.GradientShader.MakeLinear(
                [(x - 100, 0), (x + 100, 50)],
                [0x00FFFFFF, 0xFFFFD98A, 0x00FFFFFF], [0.0, 0.5, 1.0]))
            c.drawPaint(sp); c.restore()
        if t >= self.TCTA:
            k2 = e_back(prog(t, self.TCTA, self.TCTA + 0.38), 2.2)
            k2 *= 1 + 0.07 * (pulse(t, self.TCTA + 0.6, 0.11) + pulse(t, self.TCTA + 1.2, 0.11))
            self.t_cta.draw(c, W / 2, 1380, scale=k2)

    def draw(self, c, t, f):
        if t < self.TA:       self.scene_a(c, t)
        elif t < self.TB:     self.scene_b(c, t)
        elif t < self.TC:     self.scene_c(c, t)
        elif t < self.TD:     self.scene_d(c, t)
        elif t < self.TE:     self.scene_e(c, t)
        else:                 self.scene_f(c, t)
        self.finish(c, f)

    FAST = ((0.0, 0.9, 6), (4.85, 5.35, 14), (7.35, 7.85, 14),
            (9.85, 10.15, 8), (10.6, 11.0, 8), (11.85, 12.35, 8))
    CUTS = (3.0, 5.0, 7.5, 10.0, 12.0)

    def frame(self, f, buf, surf, acc):
        t = f / FPS
        n = max([k for a, b, k in self.FAST if a <= t <= b] or [1])
        if n > 1:
            half = 0.28 / FPS
            lo, hi = max(0.0, t - half), t + half
            for cut in self.CUTS:
                if lo < cut <= t: lo, hi = cut, cut + 2 * half
                elif t < cut < hi: lo, hi = cut - 2 * half, cut - 1e-4
            dt = (hi - lo) / n
            acc[:] = 0
            for i in range(n):
                c = surf.getCanvas(); c.clear(0xFF000000)
                self.draw(c, lo + (i + 0.5) * dt, f)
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

    melody = [(1.2,"D4"),(1.8,"A4"),(2.4,"G4"),(3.0,"F#4"),(3.6,"D4"),
              (4.2,"A4"),(4.8,"G4"),(5.4,"F#4"),(6.0,"D4"),(6.6,"A4"),
              (7.2,"D4"),(7.8,"F#4"),(8.4,"G4"),(9.0,"A4"),(9.6,"D4"),(10.2,"F#4")]
    for t, n in melody:
        add(pluck(NOTE[n], 0.85), t, 0.44, pan=-0.15)

    add(pluck(NOTE["D3"], 1.1), 10.8, 0.38, pan=-0.2)
    add(pluck(NOTE["A3"], 1.1), 10.85, 0.36, pan=-0.1)
    add(pluck(NOTE["D4"], 1.1), 10.9, 0.36, pan=0.0)
    add(pluck(NOTE["F#4"],1.1),10.95,0.34, pan=0.1)

    add(whoosh(0.32, up=False), 4.85, 0.40, pan=-0.3)
    add(whoosh(0.32, up=True),  5.30, 0.40, pan=0.3)
    add(whoosh(0.20, up=False), 7.35, 0.28, pan=-0.4)
    add(whoosh(0.20, up=True),  7.70, 0.28, pan=0.4)
    add(whoosh(0.20, up=False), 8.30, 0.28, pan=-0.4)
    add(whoosh(0.20, up=True),  9.50, 0.28, pan=0.4)
    add(riser(1.2), 9.6, 0.30)
    add(noise(0.4, 250, 1200) * np.exp(-tt(0.4) / 0.08), 10.8, 0.55)
    add(bell(1174.66), 13.3, 0.18, pan=0.2)
    add(bell(1760.0), 13.39, 0.08, pan=-0.2)

    wet = np.zeros_like(bus)
    for ch in range(2):
        dly = int((0.032 + ch * 0.014) * SR)
        wet[dly:, ch] += bus[:-dly, ch] * 0.18
        wet[dly * 2:, ch] += bus[:-dly * 2, ch] * 0.08
    bus += wet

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
    a = ap.parse_args()
    job = json.load(open(a.job, encoding="utf-8"))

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