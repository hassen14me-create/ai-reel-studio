Tray cutouts use measured ellipses on 1080×1920 centre-crops (4 px removed from 1088 width).  
Text sprites use skia paragraph layout, cropped to content, then centred at the plan’s (x%, y%).  
Shot 1 reveal is a bottom-to-top clip mask with burnt-orange rim flare at the mask edge—food itself never translates.  
Handovers hide photo swaps inside a bright L→R rim sweep (5.0 s), a warm descending haze (10.0 s), and a single white flash at 12.5 s.  
Background is procedural blurred noise on #1A1A1A with slower parallax scale each shot.  
Music is synthesized in numpy: 100 BPM daff/santur/bass in D Hijaz, 0.3 s riser before 9.6 s phrase, bell at 0.0 s.  
Food is graded once at load: +18 % saturation on warm pixels, lifted warm shadows, crushed blacks.  
Particles are pre-blurred circles; bokeh drifts in shot 2 and a warm burst crosses upper-left at 11.5 s.

```python
import argparse
import json
import math
import os
import subprocess
import sys
import time
import wave

import numpy as np
import skia
from PIL import Image, ImageFilter

W, H, FPS = 1080, 1920, 30
DUR = 15.0
N_FRAMES = int(DUR * FPS)

C_BG = 0xFF1A1A1A
C_RIM = 0xFFC75B12
C_CREAM = 0xFFF4E4C1
C_WHITE = 0xFFFFFFFF

ELL_1088 = {
    "top":   {"cx": 565.04, "cy": 1011.38, "a": 447.71, "b": 427.0,  "th": math.radians(-156.34)},
    "scene": {"cx": 580.84, "cy": 998.54,  "a": 476.19, "b": 445.29, "th": math.radians(-169.93)},
    "side":  {"cx": 564.54, "cy": 986.2,   "a": 471.15, "b": 427.13, "th": math.radians(-172.26)},
}

LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)


def clamp01(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else float(x)


def lerp(a, b, p):
    return a + (b - a) * p


def prog(t, a, b):
    return clamp01((t - a) / (b - a))


def to_n32(rgb, alpha=None):
    h, w = rgb.shape[:2]
    out = np.empty((h, w, 4), np.uint8)
    if alpha is None:
        v = np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8)
        out[..., 3] = 255
    else:
        a = np.clip(alpha, 0, 1)
        v = np.clip(rgb * a[..., None] * 255 + 0.5, 0, 255).astype(np.uint8)
        out[..., 3] = np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8)
    out[..., 0], out[..., 1], out[..., 2] = v[..., 2], v[..., 1], v[..., 0]
    return skia.Image.fromarray(out, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kPremul_AlphaType, copy=True)


def grade_photo(arr):
    rgb = arr.astype(np.float32) / 255.0
    warm = np.clip((rgb[..., 0] - rgb[..., 2]) * 3.0, 0, 1)
    lum = np.dot(rgb, [0.2126, 0.7152, 0.0722])[..., None]
    rgb = lum + (rgb - lum) * (1.0 + 0.18 * warm[..., None])
    rgb = np.clip(rgb, 0, 1)
    rgb = np.where(rgb < 0.08, rgb * 0.5, rgb)
    shadow = 1.0 - np.dot(rgb, [0.2126, 0.7152, 0.0722])
    rgb[..., 0] += 0.03 * shadow
    rgb[..., 1] += 0.015 * shadow
    rgb = np.clip(rgb, 0, 1)
    s = rgb * rgb * (3.0 - 2.0 * rgb)
    rgb = rgb * 0.78 + s * 0.22
    rgb[..., 0] *= 1.04
    rgb[..., 2] *= 0.96
    return np.clip(rgb, 0, 1)


class Photo:
    def __init__(self, path, e, off_x=18, off_y=24, blur=20):
        im = Image.open(path).convert("RGB")
        pw, ph = im.size
        left = (pw - W) // 2
        top = (ph - H) // 2
        im = im.crop((left, top, left + W, top + H))
        self.rgb = grade_photo(np.asarray(im))
        self.e = dict(e)
        self.e["cx"] -= left
        self.e["cy"] -= top
        mrg = int(max(self.e["a"], self.e["b"]) * 0.25)
        self.x0 = max(0, int(self.e["cx"] - self.e["a"] - mrg))
        self.x1 = min(W, int(self.e["cx"] + self.e["a"] + mrg))
        self.y0 = max(0, int(self.e["cy"] - self.e["b"] - mrg))
        self.y1 = min(H, int(self.e["cy"] + self.e["b"] + mrg))
        crop = self.rgb[self.y0:self.y1, self.x0:self.x1]
        yy, xx = np.mgrid[self.y0:self.y1, self.x0:self.x1].astype(np.float32)
        dx, dy = xx - self.e["cx"], yy - self.e["cy"]
        c, s = math.cos(self.e["th"]), math.sin(self.e["th"])
        u = dx * c + dy * s
        v = -dx * s + dy * c
        R = math.sqrt(self.e["a"] * self.e["b"])
        d = (1.0 - np.sqrt((u / self.e["a"]) ** 2 + (v / self.e["b"]) ** 2)) * R
        alpha = np.clip((d - 2.0) / 1.6 + 0.5, 0, 1)
        self.cut = to_n32(crop, alpha)
        sh = skia.Surface(self.cut.width(), self.cut.height())
        cvs = sh.getCanvas()
        cvs.clear(0)
        p = skia.Paint(AntiAlias=True, Color=0xE5000000)
        p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
        cvs.save()
        cvs.translate(self.e["cx"] - self.x0 + off_x, self.e["cy"] - self.y0 + off_y)
        cvs.rotate(math.degrees(self.e["th"]))
        cvs.drawOval(skia.Rect.MakeLTRB(-self.e["a"], -self.e["b"], self.e["a"], self.e["b"]), p)
        cvs.restore()
        self.shadow = sh.makeImageSnapshot()

    def draw(self, cvs, z, tilt, alpha=1.0, dx=0, dy=0):
        M = skia.Matrix()
        M.setTranslate(W / 2.0 + dx, H / 2.0 + dy)
        M.preScale(z, z)
        M.preRotate(math.degrees(tilt), 0, 0)
        M.preTranslate(-self.e["cx"], -self.e["cy"])
        p = skia.Paint()
        p.setAlphaf(float(alpha))
        cvs.save()
        cvs.concat(M)
        cvs.drawImage(self.cut, self.x0, self.y0, LINEAR, p)
        cvs.restore()

    def draw_shadow(self, cvs, z, tilt, alpha=1.0, dx=0, dy=0):
        M = skia.Matrix()
        M.setTranslate(W / 2.0 + dx, H / 2.0 + dy)
        M.preScale(z, z)
        M.preRotate(math.degrees(tilt), 0, 0)
        M.preTranslate(-self.e["cx"], -self.e["cy"])
        p = skia.Paint()
        p.setAlphaf(float(alpha) * 0.6)
        cvs.save()
        cvs.concat(M)
        cvs.drawImage(self.shadow, self.x0, self.y0, LINEAR, p)
        cvs.restore()


def make_grain():
    rng = np.random.default_rng(42)
    n = rng.standard_normal((H