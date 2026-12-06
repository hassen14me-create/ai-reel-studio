# The one full photo: fitted to 9:16, a virtual camera that moves over it, and the blurred copy behind the end card.
# fit_916 is prep_photo.py made general (the plain bands come from the photo's analysis); the camera and draw_photo are
# render_dish2.py's, reading the keyframes from the storyboard. A keyframe may also roll the camera and glide to it at
# an even speed (the drift), and a camera may look through a panel smaller than the screen (the split screen).
import math

import numpy as np
import skia
from PIL import Image, ImageEnhance, ImageFilter

from . import grade as grading
from .ease import clamp, eio, lerp
from .gfx import C, H, P, PHOTO_SAMP, W, to_skia


class PhotoError(Exception):
    pass


def fit_916(im, extend=None, finish=None):
    """An RGB photo -> (9:16 RGB image, rows added on top). A photo that is not tall enough is extended by mirroring the
    plain bands above and below the dish (extend: {top_band: [y0, y1], bottom_start: y}), as prep_photo.py did."""
    finish = finish or {}
    W0, H0 = im.size
    EH = round(W0 * 16 / 9)
    if H0 >= EH:
        top = (H0 - EH) // 2
        ext, oy = im.crop((0, top, W0, top + EH)), -top
    else:
        if not extend:
            raise PhotoError(f"the photo is {W0}x{H0}, wider than 9:16, and its analysis gives no plain top/bottom bands to extend")
        y0, y1 = extend["top_band"]
        b0 = extend["bottom_start"]
        if not (0 <= y0 < y1 <= H0 // 3 and H0 * 2 // 3 <= b0 < H0):
            raise PhotoError(f"extend bands out of range for a {W0}x{H0} photo: top {y0}-{y1}, bottom from {b0}")
        oy = (EH - H0) // 2
        ob = EH - oy - H0
        ext = Image.new('RGB', (W0, EH))
        ext.paste(im, (0, oy))
        top = (im.crop((0, y0, W0, y1)).transpose(Image.FLIP_TOP_BOTTOM)
               .resize((W0, oy), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.2)))
        ext.paste(top, (0, 0))
        bot = (im.crop((0, b0, W0, H0)).transpose(Image.FLIP_TOP_BOTTOM)
               .resize((W0, ob), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.2)))
        ext.paste(bot, (0, oy + H0))
    ext = ImageEnhance.Contrast(ext).enhance(finish.get("contrast", 1.04))
    r, pct, th = finish.get("unsharp", [1.5, 50, 2])
    ext = ext.filter(ImageFilter.UnsharpMask(radius=r, percent=pct, threshold=th))
    return ext, oy


class Photo:
    kind = "photo"                       # the source contract: see source.py

    def __init__(self, path, analysis, finish=None, grade=None):
        im = Image.open(path).convert('RGB')
        self.source_size = im.size
        ext, self.oy = fit_916(im, analysis.get("extend"), finish)
        if grade: ext = grading.apply(ext, grading.measure(im), grade)       # version 3 with several photos: one look (grade.py)
        self.pil = ext.convert('RGBA')
        self.pw, self.ph = self.pil.size
        self.base = W / self.pw          # photo pixels -> screen pixels at zoom 1 (fills the screen exactly)
        self.img = to_skia(self.pil).withDefaultMipmaps()
        self._blur = None

    def image_at(self, t):
        """The image to draw at time t: a photo has one."""
        return self.img

    @property
    def blur(self):
        """Blurred, darkened copy for the end-card background."""
        if self._blur is None:
            bl = self.pil.convert('RGB').resize((W // 2, H // 2), Image.LANCZOS).filter(ImageFilter.GaussianBlur(14))
            bl = Image.eval(bl, lambda v: int(v * .55)).resize((W, H), Image.LANCZOS)
            self._blur = to_skia(bl.convert('RGBA'))
        return self._blur

    def to_fitted(self, x, y):
        """Analysis coordinates (pixels of the photo as sent) -> pixels of the fitted 9:16 photo."""
        return x, y + self.oy


class Camera:
    """keys: [(t, zoom, fx, fy)] in fitted-photo pixels, eased in and out between keys, never past the photo edge. A key
    may add (roll in degrees, "io" | "lin"): the camera rolls, and "lin" glides into that key at an even speed. ext: the
    half size of what the camera looks through (the screen, or a split-screen panel)."""

    def __init__(self, keys, photo, ext=(W / 2, H / 2), flow_len=0.9):
        self.keys, self.photo, self.ext = keys, photo, ext
        self.events = None                            # a stage's entrances, pops and sweeps for this shot (scene.py)
        # Version 8: a key whose ease is "flow" joins two moves that each run at an even speed; the camera changes from the first to the second inside a window
        # (flow_len s, less when a move is shorter) centred on the key, so its speed never jumps and it never stops in between. No such key, no change (the old paths below).
        self.flows = [(j, self._window(j, flow_len)) for j in range(1, len(keys) - 1) if len(keys[j]) > 5 and keys[j][5] == "flow"]

    def _window(self, j, flow_len):
        K = self.keys
        return min(flow_len, K[j][0] - K[j - 1][0], K[j + 1][0] - K[j][0])

    def _flow(self, t):
        """(zoom, fx, fy, roll) inside a flow window: the first move carried on past the key, blended into the second move carried back before it, by a smoothstep
        (both are the same point at the key, and the blend has no speed of its own at either end of the window, so the speed is continuous)."""
        K = self.keys
        for j, w in self.flows:
            tj = K[j][0]
            if tj - w / 2 < t < tj + w / 2:
                u = (t - (tj - w / 2)) / w
                s = u * u * (3 - 2 * u)
                a, b, c = K[j - 1], K[j], K[j + 1]
                out = []
                for n in (1, 2, 3, 4):
                    g = lambda k: (k[n] if len(k) > n else 0)
                    va, vb = (g(b) - g(a)) / (b[0] - a[0]), (g(c) - g(b)) / (c[0] - b[0])
                    out.append(g(b) + (1 - s) * va * (t - tj) + s * vb * (t - tj))
                return tuple(out)
        return None

    def _interp(self, t):
        K = self.keys
        if t <= K[0][0]: k0 = K[0]; z, fx, fy = k0[1:4]; r = k0[4] if len(k0) > 4 else 0
        elif t >= K[-1][0]: k1 = K[-1]; z, fx, fy = k1[1:4]; r = k1[4] if len(k1) > 4 else 0
        else:
            fl = self._flow(t) if self.flows else None
            if fl is not None: return fl
            for a, b in zip(K, K[1:]):
                t0, z0, x0, y0 = a[:4]
                t1, z1, x1, y1 = b[:4]
                if t0 <= t <= t1:
                    u = (t - t0) / (t1 - t0)
                    k = u if len(b) > 5 and b[5] in ("lin", "flow") else eio(u)
                    z, fx, fy = lerp(z0, z1, k), lerp(x0, x1, k), lerp(y0, y1, k)
                    r = lerp(a[4] if len(a) > 4 else 0, b[4] if len(b) > 4 else 0, k)
                    break
        return z, fx, fy, r

    def at(self, t):
        z, fx, fy, r = self._interp(t)
        p = self.photo
        ex, ey = self.ext
        if r:                                         # a rolled view needs more photo around it
            cr, sr = math.cos(math.radians(abs(r))), math.sin(math.radians(abs(r)))
            ex, ey = ex * cr + ey * sr, ex * sr + ey * cr
        hw, hh = ex / (p.base * z), ey / (p.base * z)
        bl = getattr(p, "bleed", None)
        if bl:                                        # a stage (version 4): its background reaches past the frame, so the camera may drift and roll there
            fx = clamp(fx, hw - bl[0], p.pw - hw + bl[0]); fy = clamp(fy, hh - bl[1], p.ph - hh + bl[1])
        else:
            fx = clamp(fx, hw, p.pw - hw); fy = clamp(fy, hh, p.ph - hh)
        return z, fx, fy

    def roll(self, t):
        return self._interp(t)[3]

    def to_screen(self, t, px, py, centre=(W / 2, H / 2)):
        z, fx, fy = self.at(t)
        k = self.photo.base * z
        dx, dy = (px - fx) * k, (py - fy) * k
        r = self.roll(t)
        if r:
            a = math.radians(r)
            dx, dy = dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)
        return centre[0] + dx, centre[1] + dy


def draw_gradients(c, shade, grad):
    """Dark gradients top + bottom so the text always reads."""
    ty = grad["top"]
    top = skia.GradientShader.MakeLinear([(0, 0), (0, ty)], [C(shade, .82), C(shade, .45), C(shade, 0)], [0, .45, 1])
    c.drawRect(skia.Rect.MakeLTRB(0, 0, W, ty), P(shader=top))
    by = grad["bottom"]
    bot = skia.GradientShader.MakeLinear([(0, by), (0, H)], [C(shade, 0), C(shade, .78)])
    c.drawRect(skia.Rect.MakeLTRB(0, by, W, H), P(shader=bot))


def draw_vignette(c, v):
    """The pack's vignette over a shot (version 3 with several photos): clear in the middle, v of black at the corners."""
    sh = skia.GradientShader.MakeRadial((W / 2, H / 2), math.hypot(W / 2, H / 2), [C('#000000', 0), C('#000000', 0), C('#000000', v)], [0, .5, 1])
    c.drawRect(skia.Rect.MakeLTRB(0, 0, W, H), P(shader=sh))


def draw_photo(c, t, cam, shade, grad):
    """The photo under the camera, then the gradients (grad None: without them)."""
    if cam.photo.kind == "cutout":                   # a stage draws its own layers (stage.py)
        cam.photo.draw(c, t, cam)
        if grad: draw_gradients(c, shade, grad)
        return
    z, fx, fy = cam.at(t)
    k = cam.photo.base * z
    c.save(); c.translate(W / 2, H / 2)
    r = cam.roll(t)
    if r: c.rotate(r)
    c.scale(k, k); c.translate(-fx, -fy)
    c.drawImage(cam.photo.image_at(t), 0, 0, PHOTO_SAMP, skia.Paint())
    c.restore()
    if grad: draw_gradients(c, shade, grad)


def draw_photo_in(c, t, cam, rect):
    """The photo under a panel's camera, inside the panel (x0, y0, x1, y1)."""
    z, fx, fy = cam.at(t)
    k = cam.photo.base * z
    c.save(); c.clipRect(skia.Rect.MakeLTRB(*rect))
    c.translate((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2); c.scale(k, k); c.translate(-fx, -fy)
    c.drawImage(cam.photo.image_at(t), 0, 0, PHOTO_SAMP, skia.Paint())
    c.restore()
