# Shot effects of storyboard version 8 (the numbers are in styles/food/fx.json). Nothing here runs unless a shot carries "fx", so versions 1-7 never reach it.
#
#   what a shot's fx says (scenes[i].fx, hook and shot scenes):
#     grade      false | "warm" | "rich" | {"look": ..., "vignette": 0-0.6}: a warm food grade (deeper shadows, richer browns and golds) and a soft vignette. Light, contrast and
#                backdrop only: with a cut-out (a "matte" on the shot's source) the backdrop gets the whole grade and the dish only its tone curve (no tint, no saturation), so
#                the food keeps its own hue; without one, the whole frame gets the same look at the "safe" strength (half the warmth, under half the saturation).
#     backdrop   what is behind the dish (needs a matte except "photo"): "photo" (as shot), "soft" / "blur" (the shot's own photo blurred, the dish sharp on top),
#                "scene:<source>" (another photo of the order, blurred), "motion:<id>" (a background drawn by code every frame: a drifting gradient, soft light rays, bokeh)
#     events     things that start inside the shot, each on a beat: sweep (a soft highlight passes over the dish once), focus (the backdrop's blur changes), grade (the grade
#                shifts), bg (the backdrop crossfades or wipes to another while the dish stays), phrase (a line of text eases in as one phrase), ingredient (an ingredient's
#                name slides or fades in beside the dish). The camera's change of move (a "flow" key, photo.py) and the shot's callouts and hook text are events too.
#   check(): the rule. Every event starts on a beat, finishes before the cut, and no two overlap or start less than gap_s apart; the ones that break it are dropped (with the
#   reason), never the whole video. The director places events so that none is dropped; the engine is the check.
import functools
import json
import math
import os

import numpy as np
import skia
from PIL import Image, ImageEnhance, ImageFilter

from .ease import clamp, eoc, eob, eob_peak, lerp, prog
from .gfx import C, H, P, PHOTO_SAMP, SAMP, W, draw_img
from .photo import draw_vignette

FX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "styles", "food", "fx.json")
TYPES_FIXED = ("move", "callout", "headline", "tagline")       # events the engine derives (a flow key, a callout, the hook's text); they come from the shot, not from "fx"
LEVELS = (0, 9, 24)


@functools.lru_cache(maxsize=1)
def config():
    with open(FX_FILE, encoding="utf-8") as f:
        return json.load(f)


# ---------- the rule ----------
def on_beat(t, beat, grid0, tol=0.02):
    x = (t - grid0) / beat
    return abs(x - round(x)) * beat <= tol


PRIORITY = {"headline": 0, "tagline": 0, "callout": 1, "move": 2, "layers": 2, "turn": 2, "ingredient": 3, "phrase": 4, "bg": 5, "grade": 6, "focus": 7, "sweep": 8}


def check(events, dur, start, beat, grid0, has_matte, cfg=None):
    """events: [{"type", "t0", "len", "fixed"?, "ref"?}] of one shot (absolute times; fixed ones are the shot's own hook text, which is never dropped). Returns (kept sorted by
    time, dropped [{"type", "t0", "why", "ref"?}]). The rule, for every other event: it starts on a beat, not in the shot's first head_s, finishes tail_s before the cut, needs
    a cut-out if its type does, and neither overlaps nor starts less than gap_s from another kept event. Events are taken in the order of PRIORITY (the hook's text, callouts,
    camera moves, ingredient texts, phrases, background changes, grade shifts, focus shifts, sweeps), earlier first within a kind, so a sweep never costs a callout its place."""
    F = cfg or config()
    R = F["events"]
    end = start + dur
    kept = [e for e in events if e.get("fixed")]
    dropped = []
    for e in sorted((e for e in events if not e.get("fixed")), key=lambda e: (PRIORITY.get(e["type"], 9), e["t0"])):
        why = None
        if not on_beat(e.get("on", e["t0"]), beat, grid0): why = "off_beat"                  # (a camera move changes around its key: the key is what sits on the beat)
        elif e["t0"] < start + R["head_s"] - 1e-6: why = "too_early"
        elif e["t0"] + e["len"] > end - R["tail_s"] + 1e-6: why = "too_late"
        elif e["type"] in R["needs_matte"] and not has_matte: why = "no_cutout"
        elif e["type"] == "focus" and e.get("image_backdrop") is False: why = "no_image_backdrop"
        else:
            for k in kept:
                if abs(e.get("on", e["t0"]) - k.get("on", k["t0"])) < R["gap_s"] - 1e-6 or (e["t0"] < k["t0"] + k["len"] - 1e-6 and k["t0"] < e["t0"] + e["len"] - 1e-6):
                    why = "overlap"                                   # (two events start less than gap_s apart, or their motions overlap)
                    break
        if why:
            dropped.append({"type": e["type"], "t0": e["t0"], "why": why, **({"ref": e["ref"]} if "ref" in e else {})})
        else:
            kept.append(e)
    return sorted(kept, key=lambda e: e["t0"]), sorted(dropped, key=lambda d: d["t0"])


def parse_backdrop(spec):
    """("photo"|"soft"|"blur"|"scene"|"motion", argument) of a backdrop spec, or None when it is not one."""
    if spec in ("photo", "soft", "blur"):
        return spec, None
    if isinstance(spec, str) and ":" in spec:
        kind, arg = spec.split(":", 1)
        if kind in ("scene", "motion") and arg:
            return kind, arg
    return None


def default_sigma(spec, cfg=None):
    S = (cfg or config())["backdrop"]["sigma"]
    kind = parse_backdrop(spec)[0]
    return S["scene"] if kind == "scene" else S.get(kind, 0)


# ---------- grade ----------
def preset(look, cfg=None):
    return dict((cfg or config())["grade"]["presets"][look])


def tone_lut(p):
    """The 256-entry curve of a grade: black point, gamma (deeper shadows), an S curve (contrast)."""
    x = np.arange(256, dtype=np.float32) / 255.0
    x = np.clip((x - p["lift"]) / (1 - p["lift"]), 0, 1)
    x = x ** p["gamma"]
    x = x + p["contrast"] * x * (1 - x) * (2 * x - 1)
    return np.clip(x, 0, 1)


def grade_pil(im, p, tone_only=False, safe=False, cfg=None):
    """An RGB (or RGBA, alpha kept) PIL image graded. tone_only: the curve only (the dish: no tint, no saturation). safe: warmth and saturation at the food-safe share."""
    F = cfg or config()
    alpha = im.getchannel("A") if im.mode == "RGBA" else None
    rgb = im.convert("RGB")
    tone = tone_lut(p)
    warm, sat = p["warm"], p["sat"]
    if tone_only:
        warm, sat = 0.0, 1.0
    elif safe:
        warm, sat = warm * F["grade"]["safe_scale"]["warm"], 1 + (sat - 1) * F["grade"]["safe_scale"]["sat"]
    luts = [np.round(255 * tone ** (1 - warm)).astype(np.uint8), np.round(255 * tone).astype(np.uint8), np.round(255 * tone ** (1 + warm)).astype(np.uint8)]
    r, g, b = rgb.split()
    out = Image.merge("RGB", [r.point(luts[0].tolist()), g.point(luts[1].tolist()), b.point(luts[2].tolist())])
    if abs(sat - 1) > 1e-4:
        out = ImageEnhance.Color(out).enhance(sat)
    if alpha is not None:
        out.putalpha(alpha)
    return out


def premul(im):
    """A skia image from a PIL one, premultiplied once here (drawing an unpremultiplied image converts it on every draw)."""
    a = np.ascontiguousarray(np.asarray(im.convert("RGBA")))
    al = a[..., 3:4].astype(np.uint16)
    q = a.copy()
    q[..., :3] = (a[..., :3].astype(np.uint16) * al + 127) // 255
    return skia.Image.fromarray(q, colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType).withDefaultMipmaps()


# ---------- the cut-out of a photo (a "matte") ----------
def make_matte(photo, png, crop, cut_size, cfg=None):
    """Give a Photo its cut-out: `photo.matte_pil` is an RGBA image the size of the fitted photo whose alpha is the dish (studio/cutout.py's mask, placed where the dish
    is in the photo) and whose colour is the photo's own (the cut-out's cleaned colour on the soft edge). `crop` is the cut-out's box in the upright photo of `cut_size`;
    the Photo may be a rescaled copy of that photo (the sizes tell). Raises ValueError if the cut-out does not fit the photo."""
    cut = Image.open(png).convert("RGBA")
    sx, sy = photo.source_size[0] / cut_size[0], photo.source_size[1] / cut_size[1]
    if abs(sx - sy) > 0.01 * max(sx, sy):
        raise ValueError("the cut-out is not of this photo (the sizes differ in shape)")
    x0, y0 = round(crop[0] * sx), round(crop[1] * sy)
    tw, th = max(1, round((crop[2] - crop[0]) * sx)), max(1, round((crop[3] - crop[1]) * sy))
    if cut.size != (tw, th):
        cut = cut.resize((tw, th), Image.LANCZOS)
    if not (0 <= x0 and x0 + tw <= photo.source_size[0] + 1 and 0 <= y0 and y0 + th <= photo.source_size[1] + 1):
        raise ValueError("the cut-out box is outside the photo")
    A = Image.new("L", photo.pil.size, 0)
    A.paste(cut.getchannel("A"), (x0, y0 + photo.oy))
    edge = Image.new("RGB", photo.pil.size, (0, 0, 0))
    edge.paste(cut.convert("RGB"), (x0, y0 + photo.oy))
    a = np.asarray(A, np.float32) / 255.0
    base = np.asarray(photo.pil.convert("RGB"), np.float32)
    ed = np.asarray(edge, np.float32)
    solid = (a >= 0.98)[..., None]
    rgb = np.where(solid, base, ed)
    photo.matte_pil = Image.fromarray(np.dstack([rgb, a * 255]).clip(0, 255).astype(np.uint8), "RGBA")
    photo.matte_cache = {}
    return photo.matte_pil


def shadow_pil(matte, cfg=None):
    """A soft contact shadow of the dish (black, from its alpha), for backdrops that do not already hold one."""
    S = (cfg or config())["backdrop"]["shadow"]
    a = matte.getchannel("A")
    w, h = matte.size
    sh = Image.new("L", (w, h), 0)
    sh.paste(a.point(lambda v: int(v * S["alpha"])), (0, int(S["dy"] * h)))
    sh = sh.filter(ImageFilter.GaussianBlur(max(2, S["blur"] * w)))
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.putalpha(sh)
    return out


# ---------- backdrops ----------
def _levels(sigma):
    """The two baked blur levels around sigma and the share of the upper one."""
    if sigma <= LEVELS[0]:
        return LEVELS[0], LEVELS[0], 0.0
    for lo, hi in zip(LEVELS, LEVELS[1:]):
        if sigma <= hi:
            return lo, hi, (sigma - lo) / (hi - lo)
    return LEVELS[-1], LEVELS[-1], 0.0


def _fill(rgb, valid):
    """rgb (h, w, 3) float, valid (h, w) float 0-1: the colours of the valid pixels carried into the invalid ones (push-pull: averaged down level by level, then the coarse
    colour is pulled back up wherever a finer level has nothing valid), so the dish's own colours do not bleed into a blur of its background."""
    levels = [(rgb * valid[..., None], valid)]
    while min(levels[-1][1].shape) > 6:
        n, w = levels[-1]
        h2, w2 = n.shape[0] // 2, n.shape[1] // 2
        levels.append((n[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2, 3).mean((1, 3)), w[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2).mean((1, 3))))
    est = None
    for n, w in reversed(levels):
        cur = n / np.maximum(w, 1e-6)[..., None]
        if est is not None:
            up = np.repeat(np.repeat(est, 2, 0), 2, 1)
            up = np.pad(up, ((0, n.shape[0] - up.shape[0]), (0, n.shape[1] - up.shape[1]), (0, 0)), mode="edge")
            c = np.clip(w / 0.25, 0, 1)[..., None]
            cur = c * cur + (1 - c) * up
        est = cur
    return est


def _blurred(pil, sigma, dim=1.0, hole=None):
    """The image blurred at sigma (1080-wide screen px): done on a quarter-size copy (a blur this wide does not need the pixels), back at half size. hole: an "L" image, the
    dish's alpha: that area is filled from the background around it before the blur, so the backdrop is the empty table, not a smear of the dish."""
    w, h = pil.size
    k = W / w
    small = pil.convert("RGB").resize((max(8, w // 4), max(8, h // 4)), Image.BILINEAR)
    if hole is not None:
        m = hole.resize(small.size, Image.BILINEAR).filter(ImageFilter.MaxFilter(7))
        valid = 1.0 - np.clip(np.asarray(m, np.float32) / 255.0 * 4, 0, 1)
        small = Image.fromarray(np.clip(_fill(np.asarray(small, np.float32), valid) * (1 - valid[..., None]) + np.asarray(small, np.float32) * valid[..., None], 0, 255).astype(np.uint8))
    small = small.filter(ImageFilter.GaussianBlur(max(0.3, sigma / k / 4)))
    if dim != 1.0:
        small = small.point(lambda v: int(v * dim))
    return small.resize((max(8, w // 2), max(8, h // 2)), Image.BILINEAR)


class Look:
    """The images of one shot's source in one grade: the plain photo, its blurs, the other scenes' blurs, the dish and its shadow, each baked once."""

    def __init__(self, photo, scenes, cfg):
        self.photo, self.scenes, self.cfg = photo, scenes, cfg
        self.cache = {}

    def _grade(self, im, look, mode):
        p = preset(look, self.cfg)
        return grade_pil(im, p, tone_only=(mode == "tone"), safe=(mode == "safe"), cfg=self.cfg)

    def image(self, kind, arg, sigma, look, has_matte):
        """(skia image, scale to photo pixels, parallax, scale-up) of a backdrop at a baked blur level in a grade look ("plain" is no grade)."""
        key = (kind, arg, sigma, look, has_matte)
        if key in self.cache:
            return self.cache[key]
        B = self.cfg["backdrop"]
        mode = "full" if has_matte else "safe"
        if kind == "scene":
            src = self.scenes[arg]
            pil = _blurred(src.pil.resize(self.photo.pil.size, Image.BILINEAR) if src.pil.size != self.photo.pil.size else src.pil, sigma, B["dim"]["scene"])
            par, up = B["scene_parallax"], B["scene_scale"]
        else:                                                         # the shot's own photo: as it is, or blurred and a little dimmer the more it is blurred
            dim = 1 - (1 - B["dim"]["blur"]) * min(1.0, sigma / B["sigma"]["blur"])
            pil = self.photo.pil.convert("RGB") if sigma == 0 else _blurred(self.photo.pil, sigma, dim, self.photo.matte_pil.getchannel("A") if has_matte else None)
            par, up = 1.0, 1.0
        if look != "plain":
            pil = self._grade(pil, look, mode)
        sc = self.photo.pil.size[0] / pil.size[0]
        out = (premul(pil.convert("RGBA")), sc, par, up)
        self.cache[key] = out
        return out

    def dish(self, look):
        key = ("dish", look)
        if key not in self.cache:
            pil = self.photo.matte_pil
            if look != "plain":
                pil = self._grade(pil, look, "tone")
            self.cache[key] = premul(pil)
        return self.cache[key]

    def shadow(self):
        if "shadow" not in self.cache:
            self.cache["shadow"] = premul(shadow_pil(self.photo.matte_pil, self.cfg))
        return self.cache["shadow"]

    # -- the 3D moves (depth.py): the table without the dish, the dish with its whole plate, the plate's soft shadow
    def plate(self, look):
        key = ("plate", look)
        if key not in self.cache:
            from . import depth as DP
            pil = DP.assess(self.photo, self.cfg)["plate"]
            self.cache[key] = premul((pil if look == "plain" else self._grade(pil, look, "full")).convert("RGBA"))
        return self.cache[key]

    def plate_dish(self, look):
        """(skia image, (x0, y0)) of the dish layer, cut to its plate's box."""
        key = ("platedish", look)
        if key not in self.cache:
            from . import depth as DP
            pil, off = DP.dish_layer(self.photo.pil.convert("RGB"), DP.assess(self.photo, self.cfg)["ell"], self.photo.matte_pil.getchannel("A"))
            self.cache[key] = (premul(pil if look == "plain" else self._grade(pil, look, "tone")), off)
        return self.cache[key]

    def plate_shadow(self):
        if "plateshadow" not in self.cache:
            from . import depth as DP
            pil, off = DP.plate_shadow(self.photo.pil.size, DP.assess(self.photo, self.cfg)["ell"], self.cfg)
            self.cache["plateshadow"] = (premul(pil), off)
        return self.cache["plateshadow"]


# ---------- the animated backdrops (drawn by code every frame) ----------
def _spec(spec, pal):
    from .stage import colour
    rgb, a = colour(spec, pal)
    return rgb, a


def _col(spec, pal, mult=1.0):
    rgb, a = _spec(spec, pal)
    return skia.ColorSetARGB(int(clamp(a * mult) * 255), *rgb)


def draw_motion(c, t, name, pal, cfg=None):
    """A background drawn by code at time t, filling the frame: a gradient that drifts, glows that orbit, soft rays that sweep, bokeh that floats and twinkles."""
    F = cfg or config()
    M = F["motion"]["presets"][name]
    two_pi = 2 * math.pi
    sh = math.sin(two_pi * t / M["period"]) * M["drift"] * H
    top, bot = _col(M["top"], pal), _col(M["bottom"], pal)
    c.drawRect(skia.Rect.MakeLTRB(0, 0, W, H), P(shader=skia.GradientShader.MakeLinear([(0, -0.1 * H + sh), (0, 1.1 * H + sh)], [top, bot])))
    for g in M.get("glows") or []:
        ang = two_pi * t / g["period"] + g["phase"]
        cx = (g["at"][0] + g["orbit"][0] * math.cos(ang)) * W
        cy = (g["at"][1] + g["orbit"][1] * math.sin(ang)) * H
        r = g["r"] * W
        col = _col(g["c"], pal)
        clear = skia.ColorSetARGB(0, (col >> 16) & 255, (col >> 8) & 255, col & 255)
        c.drawCircle(cx, cy, r, P(shader=skia.GradientShader.MakeRadial((cx, cy), r, [col, clear])))
    R = M.get("rays")
    if R:
        ax, ay = R["at"][0] * W, R["at"][1] * H
        rot = math.sin(two_pi * t / R["period"]) * R["sweep_deg"]
        ln = R["len"] * H
        p = skia.Paint(); p.setBlendMode(skia.BlendMode.kScreen); p.setAntiAlias(True)
        col = _col(R["c"], pal)
        argb = ((col >> 16) & 255, (col >> 8) & 255, col & 255)
        for k in range(R["n"]):
            a0 = math.radians(rot + (k - (R["n"] - 1) / 2) * (110.0 / R["n"]) + 90)
            for widen, fade in ((1.0, 0.45), (0.6, 0.6)):           # (two wedges, wide and faint under narrow and brighter: a soft edge without a blur)
                hw = math.radians(R["width"] * 100 * widen / 2)
                path = skia.Path(); path.moveTo(ax, ay)
                path.lineTo(ax + ln * math.cos(a0 - hw), ay + ln * math.sin(a0 - hw)); path.lineTo(ax + ln * math.cos(a0 + hw), ay + ln * math.sin(a0 + hw)); path.close()
                alpha = int(((col >> 24) & 255) * fade)
                p.setShader(skia.GradientShader.MakeLinear([(ax, ay), (ax + ln * math.cos(a0), ay + ln * math.sin(a0))],
                                                           [skia.ColorSetARGB(alpha, *argb), skia.ColorSetARGB(0, *argb)]))
                c.drawPath(path, p)
    B = M.get("bokeh")
    if B:
        rng = np.random.default_rng(sum(map(ord, name)))
        for i in range(B["n"]):
            x0, y0, sz, ph = rng.random(), rng.random(), rng.uniform(*B["size"]), rng.random() * two_pi
            spd, vx = rng.uniform(0.6, 1.4), rng.uniform(-0.006, 0.006)
            x = ((x0 + vx * t) % 1.0) * W
            y = H - ((1 - y0 + B["rise"] * spd * t) % 1.0) * H
            tw = 1 - B["twinkle"] + B["twinkle"] * (0.5 + 0.5 * math.sin(two_pi * 0.12 * t * spd + ph))
            col = _col(B["c"][i % len(B["c"])], pal, tw)
            argb = ((col >> 16) & 255, (col >> 8) & 255, col & 255)
            al = (col >> 24) & 255
            c.drawCircle(x, y, sz, P(shader=skia.GradientShader.MakeRadial((x, y), sz, [skia.ColorSetARGB(al, *argb), skia.ColorSetARGB(int(al * 0.7), *argb), skia.ColorSetARGB(0, *argb)], [0, 0.7, 1])))


# ---------- one shot's effects, drawn ----------
class ShotFx:
    """What a shot with fx draws instead of its plain photo. spec: the timeline's fx record of the scene ({"grade", "vignette", "backdrop", "events"}); photo: the shot's source
    (a Photo, with a matte or not); scenes: {source id: Photo} for scene backdrops; pal: the pack's palette."""

    def __init__(self, spec, photo, scenes, pal, cfg=None):
        self.spec, self.photo, self.pal = spec, photo, pal
        self.cfg = cfg or config()
        self.matte = getattr(photo, "matte_pil", None) is not None
        self.look = _looks(photo, scenes, self.cfg)
        self.events = sorted(spec["events"], key=lambda e: e["t0"])
        self.sweeps = [e for e in self.events if e["type"] == "sweep"]
        self.depth_ev = next((e for e in self.events if e["type"] in ("layers", "turn")), None)       # a 3D move (depth.py): the dish and the table as two layers
        self.depth = None
        if self.depth_ev is not None and self.matte:
            from . import depth as DP
            self.depth = DP.assess(photo, self.cfg)                                                # (None, and the plain draw, if no dish was found)

    # -- the state at t
    def grade_at(self, t):
        """[(look, weight)] and the vignette strength at t: the shot's grade, shifted by its grade events."""
        g = self.spec["grade"]
        if not g:
            return [("plain", 1.0)], 0.0
        cur, vcur = g["look"], g["vignette"]
        for e in (x for x in self.events if x["type"] == "grade"):
            if t < e["t0"]:
                break
            tv = preset(e["to"], self.cfg)["vignette"] if g.get("vignette_follows", True) else vcur
            if t < e["t1"]:
                k = eoc(prog(t, e["t0"], e["t1"]))
                return [(cur, 1.0), (e["to"], k)], lerp(vcur, tv, k)
            cur, vcur = e["to"], tv
        return [(cur, 1.0)], vcur

    def layers_at(self, t):
        """The backdrop layers at t: [(kind, arg, sigma, alpha, wipe)] bottom first."""
        spec0 = self.spec["backdrop"]
        cur, sig = spec0, default_sigma(spec0, self.cfg) if parse_backdrop(spec0)[0] in ("photo", "soft", "blur") else None
        sigma_of = lambda s: default_sigma(s, self.cfg)
        for e in self.events:
            if e["type"] not in ("focus", "bg"):
                continue
            if t < e["t0"]:
                break
            if e["type"] == "focus":
                target = default_sigma(e["to"], self.cfg)
                if t < e["t1"]:
                    sig = lerp(sig if sig is not None else target, target, eoc(prog(t, e["t0"], e["t1"])))
                    break
                sig = target
            else:
                nxt = e["to"]
                if t < e["t1"]:
                    k = prog(t, e["t0"], e["t1"])
                    kA, aA = parse_backdrop(cur)
                    kB, aB = parse_backdrop(nxt)
                    a = (eoc(k) if e["how"] == "fade" else 1.0)
                    wipe = (k, e.get("dir", 1)) if e["how"] == "wipe" else None
                    return [(kA, aA, sig if sig is not None else sigma_of(cur), 1.0, None), (kB, aB, sigma_of(nxt), a, wipe)]
                cur, sig = nxt, (sigma_of(nxt) if parse_backdrop(nxt)[0] in ("photo", "soft", "blur") else None)
        kk, aa = parse_backdrop(cur)
        return [(kk, aa, sig if sig is not None else sigma_of(cur), 1.0, None)]

    # -- drawing
    def _under_camera(self, c, t, cam, img, sc, par, up):
        z, fx, fy = cam.at(t)
        p = self.photo
        cx, cy = p.pw / 2, p.ph / 2
        zl, fxl, fyl = 1 + (z - 1) * par, cx + (fx - cx) * par, cy + (fy - cy) * par
        k = p.base * zl
        c.save(); c.translate(W / 2, H / 2)
        r = cam.roll(t)
        if r: c.rotate(r)
        c.scale(k, k); c.translate(-fxl, -fyl)
        if up != 1.0:
            c.translate(cx, cy); c.scale(up, up); c.translate(-cx, -cy)
        c.scale(sc, sc)
        c.drawImage(img, 0, 0, PHOTO_SAMP, skia.Paint())
        c.restore()

    def _backdrop(self, c, t, cam, layer, look, alpha_mult=1.0):
        kind, arg, sigma, alpha, wipe = layer
        a = alpha * alpha_mult
        if a <= 0.003:
            return
        c.save()
        masked = wipe is not None
        pa = skia.Paint(); pa.setAlphaf(clamp(a))
        if masked or a < 0.999:
            c.saveLayer(None, pa)
        if masked:
            c.saveLayer(None, None)
        if kind == "motion":
            draw_motion(c, t, arg, self.pal, self.cfg)
        else:
            lo, hi, share = _levels(sigma) if kind in ("photo", "soft", "blur") else (self.cfg["backdrop"]["sigma"]["scene"],) * 2 + (0.0,)
            for lev, al in ((lo, 1.0), (hi, share)):
                if al <= 0.003: continue
                img, sc, par, up = self.look.image("scene" if kind == "scene" else "own", arg, lev, look, self.matte)
                if al < 0.999:
                    q = skia.Paint(); q.setAlphaf(al); c.saveLayer(None, q)
                self._under_camera(c, t, cam, img, sc, par, up)
                if al < 0.999: c.restore()
        if masked:
            k, d = wipe
            soft = self.cfg["backdrop"]["wipe_soft"] * W
            edge = lerp(-soft, W + soft, eoc(k)) if d > 0 else lerp(W + soft, -soft, eoc(k))
            stops = [(edge - soft, 0), (edge + soft, 0)] if d > 0 else [(edge + soft, 0), (edge - soft, 0)]
            g = skia.GradientShader.MakeLinear(stops, [C("#000000", 1), C("#000000", 0)])
            mp = P(shader=g); mp.setBlendMode(skia.BlendMode.kDstIn)
            c.drawRect(skia.Rect.MakeLTRB(0, 0, W, H), mp)
            c.restore()
        if masked or a < 0.999:
            c.restore()
        c.restore()

    def _matrix(self, cam, t):
        """The camera at t as a 3x3 matrix, photo pixels to screen pixels (what _under_camera does with save / translate / rotate / scale)."""
        z, fx, fy = cam.at(t)
        a = math.radians(cam.roll(t))
        A = self.photo.base * z * np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        M = np.eye(3)
        M[:2, :2] = A
        M[:2, 2] = np.array([W / 2, H / 2]) - A @ np.array([fx, fy])
        return M

    @staticmethod
    def _draw_at(c, M, img, off=(0, 0), samp=PHOTO_SAMP):
        """An image of the photo's pixels (or a piece of it whose corner is at `off`) drawn under the 3x3 matrix M (photo pixels to screen)."""
        c.save()
        c.concat(skia.Matrix.MakeAll(M[0, 0], M[0, 1], M[0, 2], M[1, 0], M[1, 1], M[1, 2], 0, 0, 1))
        c.drawImage(img, off[0], off[1], samp, skia.Paint())
        c.restore()

    def _compose_depth(self, c, t, cam, look):
        """A shot with a 3D move: the table without the dish, the plate's soft shadow, the dish (all at the photo's size). layers: the dish moves with the camera as it does in a plain
        shot (so a callout on it is where it always is) and the table follows the camera a share behind it. turn: the table and its shadow stay with the camera, the dish turns in the
        table plane about its plate's centre."""
        from . import depth as DP
        e, ell = self.depth_ev, self.depth["ell"]
        Md = self._matrix(cam, t)
        if e["type"] == "layers":
            Mt, Mdish = DP.lagged(Md, self._matrix(cam, e["t0"]), DP.lag_at(t, e, self.cfg)), Md
        else:
            A = DP.turn_matrix(ell, DP.turn_angle(t, e, self.cfg))
            ctr = np.array(ell[:2])
            T = np.eye(3)
            T[:2, :2] = A
            T[:2, 2] = ctr - A @ ctr
            Mt, Mdish = Md, Md @ T
        # (a turn keeps the dish inside its own silhouette, so nothing under it is ever shown: its table is the photo itself, whatever is on it, with its own light and shadow)
        self._draw_at(c, Mt, self.look.plate(look) if e["type"] == "layers" else self.look.image("own", None, 0, look, True)[0])
        sh, soff = self.look.plate_shadow()
        self._draw_at(c, Mdish if e["type"] == "layers" else Md, sh, soff, SAMP)                 # (a blur needs no better sampling)
        dish, doff = self.look.plate_dish(look)
        self._draw_at(c, Mdish, dish, doff)

    def _compose(self, c, t, cam, look, mult=1.0):
        if self.depth is not None:
            self._compose_depth(c, t, cam, look)
            return
        layers = self.layers_at(t)
        if self.matte:
            for lay in layers:
                self._backdrop(c, t, cam, lay, look, mult if lay is layers[0] else 1.0)
            if any(l[0] not in ("photo", "soft", "blur") for l in layers):
                img, sc, par, up = self.look.shadow(), 1.0, 1.0, 1.0
                self._under_camera(c, t, cam, img, sc, par, up)
            self._under_camera(c, t, cam, self.look.dish(look), 1.0, 1.0, 1.0)
        else:
            self._backdrop(c, t, cam, layers[0], look, mult)

    def draw_photo(self, c, t, cam):
        looks, _ = self.grade_at(t)
        if len(looks) == 1:
            self._compose(c, t, cam, looks[0][0])
        else:
            (la, _), (lb, kb) = looks
            self._compose(c, t, cam, la)
            if kb > 0.003:
                p = skia.Paint(); p.setAlphaf(clamp(kb)); c.saveLayer(None, p)
                self._compose(c, t, cam, lb)
                c.restore()

    def draw_over(self, c, t, cam):
        """The soft vignette, then the highlight of a sweep."""
        _, v = self.grade_at(t)
        if v > 0.003:
            draw_vignette(c, v)
        S = self.cfg["sweep"]
        for e in self.sweeps:
            u = prog(t, e["t0"], e["t1"])
            if 0 < u < 1:
                self._sweep(c, t, cam, u, S)

    def _sweep(self, c, t, cam, u, S):
        from .stage import colour
        rgb, a0 = colour(S["color"], self.pal)
        cx = lerp(S["from"] * W, S["to"] * W, eoc(u))
        wid = S["width"] * W
        fade = math.sin(math.pi * u) ** 0.5

        def band(alpha):
            c.save(); c.translate(W / 2, H / 2); c.rotate(S["tilt_deg"]); c.translate(-W / 2, -H / 2)
            col = lambda al: skia.ColorSetARGB(int(clamp(al) * 255), *rgb)
            sh = skia.GradientShader.MakeLinear([(cx - wid, 0), (cx + wid, 0)], [col(0), col(alpha * a0), col(0)], [0, 0.5, 1])
            p = skia.Paint(); p.setShader(sh); p.setBlendMode(skia.BlendMode.kScreen)
            c.drawRect(skia.Rect.MakeLTRB(-W, -H, 2 * W, 2 * H), p)
            c.restore()

        if self.matte:
            band(S["frame_alpha"] * fade)
            c.saveLayer(None, None)                                      # the strong highlight lives on the dish only: the band, kept where the dish is
            band(S["alpha"] * fade)
            m = skia.Paint(); m.setBlendMode(skia.BlendMode.kDstIn)
            self._under_camera_paint(c, t, cam, self.look.dish("plain"), m)
            c.restore()
        else:
            band(S["alpha"] * fade * 0.8)

    def _under_camera_paint(self, c, t, cam, img, paint):
        z, fx, fy = cam.at(t)
        p = self.photo
        k = p.base * z
        c.save(); c.translate(W / 2, H / 2)
        r = cam.roll(t)
        if r: c.rotate(r)
        c.scale(k, k); c.translate(-fx, -fy)
        c.drawImage(img, 0, 0, PHOTO_SAMP, paint)
        c.restore()


_LOOKS = {}


def _looks(photo, scenes, cfg):
    key = id(photo)
    if key not in _LOOKS or _LOOKS[key][0] is not photo:
        _LOOKS[key] = (photo, Look(photo, scenes, cfg))
    return _LOOKS[key][1]


# ---------- text: a phrase that eases in, an ingredient that slides in ----------
def phrase_peak(cfg=None):
    """How large a phrase gets at the top of its bounce (a share of its resting size), to fit it with room."""
    Ph = (cfg or config())["phrase"]
    return Ph["scale_from"] + (1 - Ph["scale_from"]) * eob_peak(Ph["overshoot"])


def draw_phrase(c, img, x, y, u, a=1.0, what="phrase", cfg=None):
    """One phrase easing in: it grows from a little smaller with a small bounce, fades in and clears out of a blur, rising a few pixels into place. u: 0 to 1."""
    if u <= 0 or a <= 0:
        return
    Ph = (cfg or config())["phrase"]
    e = eoc(prog(u, 0.0, Ph["reveal_frac"]))
    s = lerp(Ph["scale_from"], 1.0, eob(u, Ph["overshoot"]))
    sigma = Ph["blur"] * (1 - e)
    yy = y + Ph["rise"] * (1 - e)
    al = a * e
    if sigma > 0.6:
        pad = 3 * sigma + 20
        box = skia.Rect.MakeLTRB(x - img.width() * s / 2 - pad, yy - img.height() * s / 2 - pad, x + img.width() * s / 2 + pad, yy + img.height() * s / 2 + pad)
        bp = skia.Paint(); bp.setImageFilter(skia.ImageFilters.Blur(sigma, sigma))
        c.saveLayer(box, bp)
        draw_img(c, img, x, yy, s, al, what=what)
        c.restore()
    else:
        draw_img(c, img, x, yy, s, al, what=what)
