# The stage of the cut-out look (storyboard version 4): a dish cut out of its photo, standing on a background drawn by code, lit and
# moved in layers. Everything here is drawn from the data in styles/food/backgrounds.json (the variants per pack, the parallax, where the dish
# stands) and the pack's palette; nothing is downloaded and nothing is random between runs (a seed makes the same picture every time).
#   StageArt   the pictures: the background (a skia image, a little larger than the frame so the camera can drift and roll), the dish with its
#              contact shadow, reflection and a light wrap from the background (one RGBA image), and the particles' parameters
#   Stage      a source of the engine (storyboard/source.py): a Photo made of the stage's still (so the camera, the crop windows, the end card's
#              blur and the zoom limits work as for any photo) that draws the layers instead of the still. Layers move with the camera at
#              different speeds (the background zooms and pans less than the dish, bokeh less still, sparks and dust more: parallax), the dish
#              enters (punch in, drop, slide up, spin in) and pops on the beat, and a light sweep crosses the frame, all by the times the
#              resolved timeline gives (tl["stage"]).
# Stage coordinates are the cut-out's own pixels: the stage is the 9:16 picture whose 1080 px of width are `pw` of them, so `base` (screen px
# per stage px) is the dish's display scale and the engine's own upscale limit (max_upscale / base) is right for it.
import json
import math
import os
import random

import numpy as np
import skia
from PIL import Image, ImageDraw, ImageFilter

from .ease import clamp, eoc, eob, lerp, prog
from .gfx import C, H, P, SAMP, W, arch_path, pattern, to_skia
from .photo import Photo

BG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "styles", "food", "backgrounds.json")
ENTERS = ("punch_in", "drop", "slide_up", "spin_in")
_cfg = None


def config():
    global _cfg
    if _cfg is None:
        with open(BG_FILE, encoding="utf-8") as f:
            _cfg = json.load(f)
    return _cfg


def variants(pack):
    """The ids of a pack's background variants, in the file's order."""
    return list(config()["variants"].get(pack, {}))


# ---------- colours and positions ----------
def _hex(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def colour(spec, pal):
    """'gold', '#rrggbb', 'a+b:0.4' (a mixed toward b by 0.4), each with an optional '@alpha' -> ([r, g, b], alpha)."""
    alpha = 1.0
    if "@" in spec:
        spec, a = spec.rsplit("@", 1)
        alpha = float(a)
    base = lambda tok: _hex(tok if tok.startswith("#") else pal[tok])
    if "+" in spec:
        a, rest = spec.split("+")
        b, m = rest.split(":")
        ca, cb, m = base(a), base(b), float(m)
        rgb = [ca[i] + (cb[i] - ca[i]) * m for i in range(3)]
    else:
        rgb = base(spec)
    return [int(round(v)) for v in rgb], alpha


def sk(spec, pal, mult=1.0):
    rgb, a = colour(spec, pal)
    return skia.ColorSetARGB(int(clamp(a * mult) * 255), *rgb)


# ---------- where the dish stands ----------
def layout(size, cfg=None):
    """The stage for a cut-out of `size` (w, h) px: {"scale", "pw", "ph", "x", "y", "bleed"}. The dish is fitted into the layout box and stands
    on its bottom edge; pw, ph is the 9:16 stage whose 1080 px of width are the frame; x, y is the dish's top-left in stage px."""
    L = (cfg or config())["layout"]
    w, h = size
    x0, y0, x1, y1 = L["box"]
    s = min((x1 - x0) / w, (y1 - y0) / h, L["max_scale"])
    s = max(s, L["min_scale"])
    pw = int(round(W / s / 2) * 2)
    ph = int(round(pw * 16 / 9))
    s = W / pw
    x = (pw - w) / 2.0
    y = y1 / s - h
    return {"scale": s, "pw": pw, "ph": ph, "x": int(round(x)), "y": int(round(y)), "bleed": list(L["bleed"])}


# ---------- the background ----------
def _pt(p, geo, w, h):
    if isinstance(p, str):
        p = geo[p]
    return p[0] * w, p[1] * h


def _stops(stops, pal, mult=1.0):
    return [sk(c, pal, mult) for _, c in stops], [float(p) for p, _ in stops]


def draw_layer(c, L, pal, geo, w, h, bleed, seed, pat_kind, base):
    """One background layer onto a canvas whose origin is the stage's top-left (the canvas reaches `bleed` px past it on every side)."""
    t = L["t"]
    bx, by = bleed
    if t == "fill":
        c.drawPaint(P(sk(L["c"], pal)))
    elif t == "linear":
        (x0, y0), (x1, y1) = _pt(L["from"], geo, w, h), _pt(L["to"], geo, w, h)
        cols, pos = _stops(L["stops"], pal)
        c.drawPaint(P(shader=skia.GradientShader.MakeLinear([(x0, y0), (x1, y1)], cols, pos)))
    elif t == "radial":
        cx, cy = _pt(L["at"], geo, w, h)
        cols, pos = _stops(L["stops"], pal)
        c.save(); c.translate(cx, cy); c.scale(1, L.get("sy", 1.0))
        c.drawPaint(P(shader=skia.GradientShader.MakeRadial((0, 0), L["r"] * w, cols, pos)))
        c.restore()
    elif t == "vignette":
        r = math.hypot(w / 2 + bx, h / 2 + by)
        c.drawPaint(P(shader=skia.GradientShader.MakeRadial((w / 2, h / 2), r, [C("#000000", 0), C("#000000", 0), C("#000000", L["v"])], [0, L.get("from", 0.45), 1])))
    elif t == "pattern":
        p = skia.Paint(); p.setAlphaf(L.get("a", 1.0))
        c.save(); c.scale(1.08 / base, 1.08 / base); c.drawImage(pattern(pal["pattern"], pat_kind), -140, -240, SAMP, p); c.restore()
    elif t == "stripes":
        c.save(); c.translate(w / 2, h / 2); c.rotate(L["angle"])
        pw_, gap, big = L["w"] * w, L["gap"] * w, math.hypot(w + 2 * bx, h + 2 * by)
        paint = P(sk(L["c"], pal))
        x = -big
        while x < big:
            c.drawRect(skia.Rect.MakeLTRB(x, -big, x + pw_, big), paint)
            x += pw_ + gap
        c.restore()
    elif t == "rays":
        cx, cy = _pt(L["at"], geo, w, h)
        n, spread = L["n"], L.get("spread", 1.0)
        step = 360.0 * spread / n
        ln = L.get("len", 2.0) * h
        for k in range(n):
            a0 = math.radians(L.get("rot", 0) + k * step - 90)
            a1 = a0 + math.radians(step * 0.5)
            path = skia.Path(); path.moveTo(cx, cy)
            path.lineTo(cx + ln * math.cos(a0), cy + ln * math.sin(a0)); path.lineTo(cx + ln * math.cos(a1), cy + ln * math.sin(a1)); path.close()
            col, a = colour(L["c"], pal)
            sh = skia.GradientShader.MakeLinear([(cx, cy), (cx + ln * math.cos(a0), cy + ln * math.sin(a0))], [skia.ColorSetARGB(int(a * 255), *col), skia.ColorSetARGB(0, *col)])
            c.drawPath(path, P(shader=sh))
    elif t in ("ring", "disc"):
        cx, cy = _pt(L["at"], geo, w, h)
        paint = P(sk(L["c"], pal), stroke=L["w"] if t == "ring" else None, blur=L.get("blur") or None)
        c.drawCircle(cx, cy, L["r"] * w, paint)
    elif t == "arch":
        x0, y0, x1, y1 = L["box"][0] * w, L["box"][1] * h, L["box"][2] * w, L["box"][3] * h
        path = arch_path(x0, y0, x1, y1 + by + 10)
        if L.get("fill"):
            c.drawPath(path, P(sk(L["fill"], pal)))
        c.drawPath(path, P(sk(L["c"], pal), stroke=L["w"]))
    elif t == "table":
        y0 = L["y"] * h
        cols, pos = _stops(L["stops"], pal)
        c.drawRect(skia.Rect.MakeLTRB(-bx, y0, w + bx, h + by), P(shader=skia.GradientShader.MakeLinear([(0, y0), (0, h)], cols, pos)))
        n = L.get("lines", 0)
        if n:
            paint = P(sk(L["c"], pal), stroke=2)
            for k in range(n):
                xb = -bx + (w + 2 * bx) * k / max(n - 1, 1)
                c.drawLine(w / 2 + (xb - w / 2) * 0.12, y0, xb, h + by, paint)
    elif t == "bricks":
        y0, y1 = L["y0"] * h, L["y1"] * h
        rows = L["rows"]
        rh = (y1 - y0) / rows
        bw = rh * 2.6
        paint = P(sk(L["c"], pal), stroke=2)
        for r in range(rows + 1):
            y = y0 + r * rh
            c.drawLine(-bx, y, w + bx, y, paint)
            x = -bx + (bw / 2 if r % 2 else 0)
            while x < w + bx and r < rows:
                c.drawLine(x, y, x, y + rh, paint)
                x += bw
    elif t == "dots":
        rng = random.Random(L.get("seed", seed))
        for _ in range(L["n"]):
            paint = P(sk(rng.choice(L["c"]), pal))
            c.drawCircle(rng.uniform(-bx, w + bx), rng.uniform(-by, h + by), rng.uniform(*L["r"]), paint)
    elif t == "grain":
        rng = np.random.default_rng(seed)
        n = rng.random((int(h + 2 * by), int(w + 2 * bx)), dtype=np.float32)
        a = L["a"]
        rgba = np.zeros(n.shape + (4,), np.uint8)
        rgba[..., :3] = np.where(n[..., None] > 0.5, 255, 0)
        rgba[..., 3] = (np.abs(n - 0.5) * 2 * a * 255).astype(np.uint8)
        c.drawImage(to_skia(Image.fromarray(rgba, "RGBA")), -bx, -by)
    else:
        raise ValueError("background layer %r is not known" % t)


def _skia(img, opaque=False):
    """A skia image from a PIL one, premultiplied once here (an unpremultiplied image is converted again on every draw: three times slower)."""
    a = np.ascontiguousarray(np.asarray(img.convert("RGBA")))
    if opaque:
        return skia.Image.fromarray(a, colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kOpaque_AlphaType)
    al = a[..., 3:4].astype(np.uint16)
    q = a.copy()
    q[..., :3] = (a[..., :3].astype(np.uint16) * al + 127) // 255
    return skia.Image.fromarray(q, colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType)


def _warmth(a):
    r, g, b = (float(a[..., k].mean()) for k in range(3))
    return math.log((r + 1.0) / (b + 1.0))


class StageArt:
    """The pictures of one stage: the background, the dish on it, and the particles' parameters."""

    def __init__(self, cut, place, pal, pat_kind, pack, variant, seed=1):
        """cut: the dish's RGBA (PIL, its own pixels); place: layout(); pal: the pack's palette; variant: an id in this pack's list."""
        cfg = config()
        V = cfg["variants"][pack][variant]
        self.cfg, self.V, self.pal, self.seed = cfg, V, pal, seed
        self.pw, self.ph = place["pw"], place["ph"]
        self.base = W / self.pw
        self.bx, self.by = (int(round(place["bleed"][0] * self.pw)), int(round(place["bleed"][1] * self.ph)))
        cw, ch = cut.size
        self.box = [place["x"], place["y"], place["x"] + cw, place["y"] + ch]
        geo = {"dish": ((self.box[0] + cw / 2) / self.pw, (self.box[1] + ch / 2) / self.ph), "base": ((self.box[0] + cw / 2) / self.pw, self.box[3] / self.ph)}
        # the background
        bw, bh = self.pw + 2 * self.bx, self.ph + 2 * self.by
        arr = np.zeros((bh, bw, 4), np.uint8)
        surf = skia.Surface(arr, colorType=skia.kRGBA_8888_ColorType)
        c = surf.getCanvas(); c.clear(skia.ColorBLACK); c.translate(self.bx, self.by)
        for L in V["layers"]:
            draw_layer(c, L, pal, geo, self.pw, self.ph, (self.bx, self.by), seed, pat_kind, self.base)
        bg = arr[..., :3].astype(np.float32)
        a = np.asarray(cut.getchannel("A"), np.float32) / 255.0
        rgb = np.asarray(cut.convert("RGB"), np.float32)
        solid = a > 0.9
        # the background's colour temperature moves toward the dish's (a warm dish on a cool background looks pasted on)
        wb = _warmth(bg[int(bh * .3):int(bh * .8), int(bw * .15):int(bw * .85)])
        wd = _warmth(rgb[solid]) if solid.any() else wb
        k = float(np.clip((wd - wb) * V.get("match", 0.3), -0.16, 0.16))
        bg = np.clip(bg * np.array([math.exp(k / 2), 1.0, math.exp(-k / 2)], np.float32), 0, 255)
        self.bg_np = bg
        self.bg = _skia(Image.fromarray(bg.astype(np.uint8), "RGB"), opaque=True)
        # the dish: light wrap (the background's colour on its rim), contact shadow, reflection
        D = cfg["dish"]
        x0, y0 = self.box[0], self.box[1]
        under = bg[self.by + y0:self.by + y0 + ch, self.bx + x0:self.bx + x0 + cw]
        under = np.asarray(Image.fromarray(under.astype(np.uint8)).filter(ImageFilter.GaussianBlur(max(6, cw // 40))), np.float32)
        al = Image.fromarray((a * 255).astype(np.uint8))
        inner = np.asarray(al.filter(ImageFilter.MinFilter(2 * D["wrap_px"] + 1)).filter(ImageFilter.GaussianBlur(D["wrap_px"] / 2)), np.float32) / 255.0
        rim = np.clip(a - inner, 0, 1)[..., None] * D["wrap"]
        wrapped = rgb * (1 - rim) + under * rim
        subj = Image.fromarray(np.dstack([wrapped, a * 255]).clip(0, 255).astype(np.uint8), "RGBA")
        fg = Image.new("RGBA", (self.pw, self.ph), (0, 0, 0, 0))
        sh_col = tuple(colour("shade", pal)[0])
        k_shadow = V.get("shadow", 0.5)
        if k_shadow:
            m = Image.new("L", (self.pw, self.ph), 0)
            m.paste(al.point(lambda v: int(v * 0.9)), (x0, y0 + int(D["shadow_dy"] * ch)))
            m = m.filter(ImageFilter.GaussianBlur(max(3, D["shadow_blur"] * ch)))
            ao = Image.new("L", (self.pw, self.ph), 0)
            d = ImageDraw.Draw(ao)
            cx, bot = x0 + cw / 2, y0 + ch
            d.ellipse([cx - cw * 0.47, bot - ch * D["contact"], cx + cw * 0.47, bot + ch * D["contact"] * 0.5], fill=230)
            ao = ao.filter(ImageFilter.GaussianBlur(max(2, cw * 0.012)))
            sm = np.clip(np.asarray(m, np.float32) * k_shadow + np.asarray(ao, np.float32) * k_shadow * 0.7, 0, 255).astype(np.uint8)
            sl = Image.new("RGBA", (self.pw, self.ph), sh_col + (0,))
            sl.putalpha(Image.fromarray(sm))
            fg.alpha_composite(sl)
        if V.get("reflect"):
            rh = int(ch * D["reflect_squash"])
            refl = subj.transpose(Image.FLIP_TOP_BOTTOM).resize((cw, rh), Image.BILINEAR)
            fade = np.clip(1 - np.arange(rh, dtype=np.float32) / max(ch * D["reflect_fade"], 1), 0, 1)[:, None] ** 1.5
            ra = (np.asarray(refl.getchannel("A"), np.float32) * fade * V["reflect"]).astype(np.uint8)
            refl.putalpha(Image.fromarray(ra))
            top = y0 + ch + int(ch * 0.004)
            if top < self.ph:
                fg.alpha_composite(refl.crop((0, 0, cw, min(rh, self.ph - top))), (x0, top))
        fg.alpha_composite(subj, (x0, y0))
        self.fg_pil = fg
        bb = fg.getbbox() or (0, 0, 1, 1)                  # only the dish and its shadow are drawn, not the whole stage
        self.fg_off = (bb[0], bb[1])
        self.fg = _skia(fg.crop(bb))
        self.parts = self._particles(V.get("particles", []), geo)

    def still(self):
        """The stage as one RGB picture (stage size): the background's middle with the dish on it. For the geometry, the end card's blur and the
        photo-shaped parts of the engine; the camera never draws this."""
        bg = Image.fromarray(self.bg_np[self.by:self.by + self.ph, self.bx:self.bx + self.pw].astype(np.uint8), "RGB").convert("RGBA")
        bg.alpha_composite(self.fg_pil)
        return bg.convert("RGB")

    def subject_box(self):
        return list(self.box)

    def _particles(self, specs, geo):
        rng = random.Random(self.seed * 7919)
        out = []
        for sp in specs:
            for _ in range(sp["n"]):
                a0, a1 = sp["a"]
                s0, s1 = sp["size"]
                out.append({"kind": sp["kind"], "layer": sp["layer"], "x": rng.random(), "y": rng.random(), "size": rng.uniform(s0, s1), "col": rng.choice(sp["c"]),
                            "a": rng.uniform(a0, a1), "ph": rng.random() * 6.283, "rate": rng.uniform(0.15, 0.55), "vx": rng.uniform(-0.012, 0.012),
                            "vy": rng.uniform(0.006, 0.02), "rot": rng.uniform(-90, 90)})
        return out


# ---------- the source the engine draws ----------
class Stage(Photo):
    kind = "cutout"                      # the source contract: see source.py

    def __init__(self, spec, style, stage):
        """spec: the job's source {"photo": the stage's still (9:16; written here if it is missing), "cutout": the dish's RGBA png, "place":
        layout()}; style: the loaded style (palette, pattern); stage: the storyboard's {"bg": variant id, "seed": n} for this source. The
        artwork (the background and the dish on it, ~2 s of drawing) is made on the first frame, so the validator loads stages for nothing."""
        self.spec, self.style, self.stage, self._art = spec, style, stage, None
        if not os.path.isfile(spec["photo"]):
            self.art.still().save(spec["photo"])
        super().__init__(spec["photo"], {}, {"contrast": 1.0, "unsharp": [1, 0, 255]})
        pl = spec["place"]
        self.bleed = (int(round(pl["bleed"][0] * pl["pw"])), int(round(pl["bleed"][1] * pl["ph"])))
        self.sweep = stage_sweep(style, config()["variants"][style["look"]["pack"]][stage["bg"]])
        self.samp_fg = skia.SamplingOptions(skia.FilterMode.kLinear)

    @property
    def art(self):
        if self._art is None:
            cut = Image.open(self.spec["cutout"]).convert("RGBA")
            self._art = StageArt(cut, self.spec["place"], self.style["palette"], self.style.get("pattern"), self.style["look"]["pack"], self.stage["bg"], self.stage.get("seed", 1))
        return self._art

    def draw(self, c, t, cam):
        art, ev = self.art, getattr(cam, "events", None) or {}
        cfg = art.cfg
        PX = cfg["parallax"]
        z, fx, fy = cam.at(t)
        r = cam.roll(t)
        base, pw, ph = self.base, self.pw, self.ph
        ctr = (pw / 2, ph / 2)

        def layer(fz, fp):
            zl = 1 + (z - 1) * fz
            return zl, ctr[0] + (fx - ctr[0]) * fp, ctr[1] + (fy - ctr[1]) * fp

        def enter(zl, fxl, fyl):
            c.save(); c.translate(W / 2, H / 2)
            if r: c.rotate(r)
            k = base * zl
            c.scale(k, k); c.translate(-fxl, -fyl)

        zb, xb, yb = layer(PX["bg_zoom"], PX["bg_pan"])
        enter(zb, xb, yb)
        c.drawImage(art.bg, -art.bx, -art.by, SAMP, skia.Paint())
        c.restore()
        self._particles(c, t, art, "far", layer, enter, PX)
        self._particles(c, t, art, "mid", layer, enter, PX)
        # the dish: enters, pops on the beat
        enter(z, fx, fy)
        acx, acy = art.box[0] + (art.box[2] - art.box[0]) / 2, art.box[1] + (art.box[3] - art.box[1]) * 0.6
        s, dy, roll, alpha = 1.0, 0.0, 0.0, 1.0
        E = cfg["enter"]
        for en in ev.get("enters", []):
            u = prog(t, en["t0"], en["t1"])
            k = en["kind"]
            if t < en["t0"]:
                alpha = 0.0
            elif k == "punch_in":
                P_ = E["punch_in"]
                s *= lerp(P_["from"], 1.0, eob(u, P_["overshoot"])); alpha *= clamp(u * 4)
            elif k == "drop":
                dy -= (1 - eob(u, 1.5)) * E["drop"]["rise"] * ph; alpha *= clamp(u * 5)
            elif k == "slide_up":
                dy += (1 - eoc(u)) * E["slide_up"]["rise"] * ph; alpha *= clamp(u * 3)
            elif k == "spin_in":
                s *= lerp(E["spin_in"]["from"], 1.0, eoc(u)); roll -= (1 - eoc(u)) * E["spin_in"]["roll"]; alpha *= clamp(u * 2.5)
        for pp in ev.get("pops", []):
            dt = t - pp["t"]
            if 0 <= dt < pp["len"]:
                s *= 1 + pp["amp"] * (1 - dt / pp["len"]) ** 2
        if alpha > 0:
            c.translate(acx, acy)
            if roll: c.rotate(roll)
            if s != 1.0: c.scale(s, s)
            c.translate(-acx, -acy + dy)
            p = skia.Paint(); p.setAlphaf(alpha)
            c.drawImage(art.fg, art.fg_off[0], art.fg_off[1], self.samp_fg, p)
        c.restore()
        self._particles(c, t, art, "near", layer, enter, PX)
        for sw in ev.get("sweeps", []):
            u = prog(t, sw["t0"], sw["t1"])
            if 0 < u < 1:
                self._sweep(c, u)

    def _particles(self, c, t, art, layer_name, layer, enter, PX):
        ps = [p for p in art.parts if p["layer"] == layer_name]
        if not ps:
            return
        f = PX[layer_name]
        zl, xl, yl = layer(f, f)
        enter(zl, xl, yl)
        mx, my = art.bx, art.by
        span_x, span_y = self.pw + 2 * mx, self.ph + 2 * my
        for p in ps:
            kind = p["kind"]
            vy = -p["vy"] * 2.2 if kind == "embers" else (p["vy"] * 1.3 if kind == "petals" else p["vy"] * 0.3 - 0.004)
            x = -mx + ((p["x"] + p["vx"] * t) % 1.0) * span_x
            y = -my + ((p["y"] + vy * t) % 1.0) * span_y
            tw = 0.6 + 0.4 * math.sin(6.283 * p["rate"] * t * (2.5 if kind in ("sparkles", "embers") else 1) + p["ph"])
            a = p["a"] * tw
            rgb, a0 = colour(p["col"], art.pal)
            sz = p["size"]
            col = skia.ColorSetARGB(int(clamp(a * a0) * 255), *rgb)
            if kind == "bokeh":
                sh = skia.GradientShader.MakeRadial((x, y), sz, [skia.ColorSetARGB(int(clamp(a * a0) * 255), *rgb), skia.ColorSetARGB(int(clamp(a * a0 * 0.7) * 255), *rgb), skia.ColorSetARGB(0, *rgb)], [0, 0.7, 1])
                c.drawCircle(x, y, sz, P(shader=sh))
            elif kind in ("dust", "embers"):
                if kind == "embers":
                    c.drawCircle(x, y, sz * 2.4, P(skia.ColorSetARGB(int(clamp(a * a0 * 0.25) * 255), *rgb)))
                c.drawCircle(x, y, sz * 0.5, P(col))
            elif kind == "sparkles":
                path = skia.Path()
                n = 4
                for k in range(n * 2):
                    rad = sz * (1.0 if k % 2 == 0 else 0.18)
                    px, py = x + rad * math.cos(math.pi * k / n), y + rad * math.sin(math.pi * k / n)
                    path.moveTo(px, py) if k == 0 else path.lineTo(px, py)
                path.close()
                c.drawPath(path, P(col))
            elif kind == "petals":
                c.save(); c.translate(x, y); c.rotate(p["rot"] + t * 40 * p["rate"])
                c.drawOval(skia.Rect.MakeLTRB(-sz * 0.5, -sz * 0.25, sz * 0.5, sz * 0.25), P(col))
                c.restore()
        c.restore()

    def _sweep(self, c, u):
        """A band of light crosses the frame, tilted, once."""
        col, a = colour(self.sweep, self.art.pal)
        cx = lerp(-0.35 * W, 1.35 * W, eoc(u))
        wid = 0.32 * W
        c.save(); c.translate(W / 2, H / 2); c.rotate(-16); c.translate(-W / 2, -H / 2)
        sh = skia.GradientShader.MakeLinear([(cx - wid, 0), (cx + wid, 0)], [skia.ColorSetARGB(0, *col), skia.ColorSetARGB(int(0.55 * a * 255), *col), skia.ColorSetARGB(0, *col)], [0, 0.5, 1])
        p = skia.Paint(); p.setShader(sh); p.setBlendMode(skia.BlendMode.kScreen)
        c.drawRect(skia.Rect.MakeLTRB(-W, -H, 2 * W, 2 * H), p)
        c.restore()


def stage_sweep(style, V):
    """The colour of the light sweep: a palette key or hex the variant names ('sheen', 'cream', 'gold', 'flash', 'white')."""
    k = V.get("sweep", "sheen")
    pal = style["palette"]
    return {"white": "#ffffff", "flash": pal.get("flash", "#ffffff")}.get(k, k if k in pal else "#ffffff")
