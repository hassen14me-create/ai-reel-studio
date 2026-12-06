# Drawing helpers shared by the blocks: colours, paints, Arabic text sprites (PIL + raqm), icons and emblems, the
# background patterns and the particles. Ported from the reference reel (reference-coded-video/render_dish2.py) with the
# drawing calls unchanged, so the look stays the same; only the colours and positions now come from the style, and each
# pack picks its pattern (stars, grate, floral), particles (dust, embers, sparkles) and emblem (house, flame, cup).
import math
import os
import random
import re
import unicodedata

import numpy as np
import skia
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

from .ease import clamp, drop_end, drop_times, eio, eob, eoc, lerp, prog

if not features.check("raqm"):
    raise RuntimeError("Arabic shaping is not available: Pillow has no raqm/FriBiDi "
                       "(Linux: apt install libfribidi0; Windows: libfribidi-0.dll in <venv>/fribidi or FRIBIDI_DIR)")

W, H = 1080, 1920
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "fonts")


def C(h, a=1.0):
    h = h.lstrip('#')
    return skia.ColorSetARGB(int(clamp(a) * 255), int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def rgba(h):
    """'#rrggbb' -> the (r, g, b, 255) tuple PIL draws text with."""
    h = h.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)


def P(color=None, stroke=None, blur=None, shader=None):
    p = skia.Paint(AntiAlias=True)
    if color is not None: p.setColor(color)
    if stroke:
        p.setStyle(skia.Paint.kStroke_Style); p.setStrokeWidth(stroke)
        p.setStrokeCap(skia.Paint.kRound_Cap); p.setStrokeJoin(skia.Paint.kRound_Join)
    if blur: p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, blur))
    if shader: p.setShader(shader)
    return p


SAMP = skia.SamplingOptions(skia.FilterMode.kLinear)
PHOTO_SAMP = skia.SamplingOptions(skia.CubicResampler.CatmullRom())


def to_skia(pil_rgba):
    return skia.Image.fromarray(np.ascontiguousarray(np.array(pil_rgba)), colorType=skia.kRGBA_8888_ColorType)


# ---------- what was drawn where (the safe-zone check and the label placement read this) ----------
REC = None   # a list while probing a frame: (what, (x0, y0, x1, y1), alpha)
INK = {}     # id(text sprite) -> its padding, so a drawn sprite can be turned back into its ink box


def record(what, box, a=1.0):
    if REC is not None and a >= .5:
        REC.append((what, tuple(round(v, 1) for v in box), round(a, 3)))


# ---------- text (PIL + raqm for proper Arabic shaping) ----------
_tc = {}


def _font(font, size):
    """A font file in assets/fonts; "File.ttf@Bold" picks a named weight of a variable font."""
    name, _, var = font.partition("@")
    fnt = ImageFont.truetype(os.path.join(FONT_DIR, name), size, layout_engine=ImageFont.Layout.RAQM)
    if var: fnt.set_variation_by_name(var)
    return fnt


# A font that lacks a letter (Tajawal has no چ گ ژ ک ی or Persian digits) would draw an empty box. PIL's raqm shapes one font at a time, so a text with such a
# letter is cut into runs, each drawn in a font that has its letters, on one baseline. A zero-width joiner at a cut inside a word makes each side take its
# connected form. A stretch the bidi algorithm reads left to right (a number with its % sign, Latin with the digits after it) stays whole, so raqm orders it as
# it would in one font. A text the font can draw whole never reaches any of this.
ZWJ = "\u200d"
LAST_RESORT = "Cairo-Variable.ttf@ExtraBold"                  # has every letter and digit an owner types: the font when the pack's own fonts do not
REPO_FONTS = (LAST_RESORT, "Lalezar-Regular.ttf", "Lemonada-Variable.ttf@Bold", "ArefRuqaa-Bold.ttf", "Tajawal-ExtraBold.ttf")    # all of assets/fonts: what can_draw promises, every chain can draw
RIGHT_JOINING = set("آأؤإاةدذرزوژڈڑ")                         # these connect to the letter before them, never to the one after
_NUM = r"[%٪$€£]*[0-9٠-٩۰-۹](?:[.,:/\-٫٬]*[0-9٠-٩۰-۹])*[%٪$€£]*"
_LATIN = "A-Za-z\u00c0-\u024f"
LTR_STRETCH = re.compile(r"(?:%s)?[%s](?:[\W_]*?[%s0-9۰-۹]|[٠-٩])*[%%٪$€£]*|%s" % (_NUM, _LATIN, _LATIN, _NUM))   # digits after Latin read with it (٠-٩ only when they touch it)
_cmaps = {}


def has_glyph(font, ch):
    """Whether a font file has its own glyph for a character (its character map; glyph 0 is the empty box)."""
    name = font.partition("@")[0]
    if name not in _cmaps: _cmaps[name] = skia.Typeface.MakeFromFile(os.path.join(FONT_DIR, name))
    return _cmaps[name].unicharToGlyph(ord(ch)) != 0


def can_draw(ch):
    """Whether any font in the repo has a character (a space needs none: the shaper makes one)."""
    return unicodedata.category(ch) == "Zs" or any(has_glyph(f, ch) for f in REPO_FONTS)


def undrawable(text):
    """The characters of a text no font here can draw (they would show as a box, or not at all): emoji, symbols, direction controls. The one check every slot goes by."""
    return sorted({ch for ch in text if not can_draw(ch)})


def _follows(ch):
    """A character that needs no glyph of its own, or stays with the letter before it: a space, a joiner, a mark on a letter."""
    return ch.isspace() or unicodedata.category(ch) in ("Cf", "Mn")


def font_runs(txt, font, chain=()):
    """[(text, font, scale)] for a text in this font: one run in the font when it can draw it all (or nothing can). chain: [(font, scale)] to try, in order."""
    def choose(piece):
        for f, k in [(font, 1.0)] + list(chain):
            if all(_follows(ch) or has_glyph(f, ch) for ch in piece): return f, k
        return font, 1.0
    runs = []
    i = 0
    while i < len(txt):
        m = LTR_STRETCH.match(txt, i)
        piece = m.group() if m else txt[i]
        i += len(piece)
        if runs and all(_follows(ch) for ch in piece):
            runs[-1][0] += piece
            continue
        f, k = choose(piece)
        if runs and runs[-1][1] == f: runs[-1][0] += piece
        else: runs.append([piece, f, k])
    return [tuple(r) for r in runs] or [(txt, font, 1.0)]


def _joins(a, b):
    """Whether the letter a connects to the letter b after it."""
    letter = lambda ch: "\u0620" <= ch <= "\u06ff" and unicodedata.category(ch) in ("Lo", "Lm") or "\u0750" <= ch <= "\u077f"
    return letter(a) and letter(b) and a not in RIGHT_JOINING and a != "ء" and b != "ء"


def _last_letter(s):
    for ch in reversed(s):
        if not _follows(ch): return ch
    return ""


def _placed(runs, size, direction):
    """Each run shaped and placed on one baseline, in reading order: ([(shaped text, font, x)], the bounding box of them all)."""
    d0 = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    out, x, bb = [], 0.0, None
    for i, (s, font, k) in enumerate(runs):
        t = s
        if i and _joins(_last_letter(runs[i - 1][0]), s[0]): t = ZWJ + t
        if i + 1 < len(runs) and _joins(_last_letter(s), runs[i + 1][0][0]): t += ZWJ
        fnt = _font(font, round(size * k))
        adv = fnt.getlength(t, direction=direction)
        if direction == 'rtl': x -= adv
        at = x
        if direction != 'rtl': x += adv
        b = d0.textbbox((at, 0), t, font=fnt, direction=direction, anchor="ls")
        bb = b if bb is None else (min(bb[0], b[0]), min(bb[1], b[1]), max(bb[2], b[2]), max(bb[3], b[3]))
        out.append((t, fnt, at))
    return out, bb


def _mixed_img(runs, size, fill, shadow, direction, shadow_rgb):
    """The sprite of a text in several fonts, made as text_img makes one in a single font."""
    placed, bb = _placed(runs, size, direction)
    pad = int(size * .35)
    w, h = math.ceil(bb[2] - bb[0]) + 2 * pad, math.ceil(bb[3] - bb[1]) + 2 * pad
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    ox, oy = pad - bb[0], pad - bb[1]
    if shadow:
        sh = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(sh)
        for t, fnt, at in placed:
            dr.text((ox + at, oy + size * .05), t, font=fnt, fill=(*shadow_rgb, int(255 * shadow)), direction=direction, anchor="ls")
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(size * .07)))
    dr = ImageDraw.Draw(img)
    for t, fnt, at in placed:
        dr.text((ox + at, oy), t, font=fnt, fill=fill, direction=direction, anchor="ls")
    return img, pad


def text_img(txt, font, size, fill, shadow=0.55, direction='rtl', shadow_rgb=(25, 5, 3), fallback=()):
    """fallback: [(font, scale)] for letters this font lacks (font_runs); a text it can draw whole is drawn as if there were none."""
    key = (txt, font, size, fill, shadow, direction, shadow_rgb, fallback)
    if key in _tc: return _tc[key]
    if fallback:
        runs = font_runs(txt, font, fallback)
        if len(runs) > 1 or runs[0][1] != font:
            img, pad = _mixed_img(runs, size, fill, shadow, direction, shadow_rgb)
            sk = to_skia(img)
            _tc[key] = sk
            INK[id(sk)] = pad
            return sk
    fnt = _font(font, size)
    d0 = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    bb = d0.textbbox((0, 0), txt, font=fnt, direction=direction)
    pad = int(size * .35)
    w, h = bb[2] - bb[0] + 2 * pad, bb[3] - bb[1] + 2 * pad
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    org = (pad - bb[0], pad - bb[1])
    if shadow:
        sh = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((org[0], org[1] + size * .05), txt, font=fnt,
                                fill=(*shadow_rgb, int(255 * shadow)), direction=direction)
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(size * .07)))
    ImageDraw.Draw(img).text(org, txt, font=fnt, fill=fill, direction=direction)
    sk = to_skia(img)
    _tc[key] = sk
    INK[id(sk)] = pad
    return sk


def ink_width(img):
    """Width of a text sprite's letters, without the padding."""
    return img.width() - 2 * INK[id(img)]


def ink_box(img, x, y, s=1.0):
    pad = INK.get(id(img), 0)
    hw, hh = (img.width() / 2 - pad) * s, (img.height() / 2 - pad) * s
    return (x - hw, y - hh, x + hw, y + hh)


def draw_img(c, img, x, y, s=1.0, a=1.0, rot=0.0, what="text"):
    if a <= .004 or s <= .002: return
    c.save(); c.translate(x, y); c.rotate(rot); c.scale(s, s)
    p = skia.Paint(AntiAlias=True); p.setAlphaf(clamp(a))
    c.drawImage(img, -img.width() / 2, -img.height() / 2, SAMP, p)
    c.restore()
    if REC is not None and s >= .5: record(what, ink_box(img, x, y, s), a)


def draw_wipe(c, img, x, y, p, a=1.0, dy=40, rtl=True, what="text"):
    """Reveal text in reading direction with a small rise."""
    if p <= 0 or a <= 0: return
    e = eoc(p); w = img.width()
    c.save()
    if rtl:
        right = x + w / 2
        c.clipRect(skia.Rect.MakeLTRB(right - w * e - 2, 0, right + 2, H))
    else:
        left = x - w / 2
        c.clipRect(skia.Rect.MakeLTRB(left - 2, 0, left + w * e + 2, H))
    draw_img(c, img, x, y + (1 - e) * dy, 1.0, a, what=what)
    c.restore()


# ---------- the background patterns (end card, panel): one tile per pack, 180 px tall so it scrolls seamlessly ----------
_pattern = {}


def pattern(color, kind="stars"):
    if (kind, color) in _pattern: return _pattern[(kind, color)]
    surf = skia.Surface(W + 200, H + 400)
    c = surf.getCanvas(); c.clear(skia.ColorTRANSPARENT)
    step = 180
    if kind == "stars":
        pt = P(C(color, .055), stroke=3)
        for gy in range(-1, (H + 400) // step + 2):
            for gx in range(-1, (W + 200) // step + 2):
                cx = gx * step + (step / 2 if gy % 2 else 0); cy = gy * step
                for rot in (0, 45):
                    c.save(); c.translate(cx, cy); c.rotate(rot)
                    c.drawRect(skia.Rect.MakeLTRB(-34, -34, 34, 34), pt); c.restore()
                c.drawCircle(cx, cy, 10, pt)
    elif kind == "grate":
        # a grill grate: heavy diagonal bars with a thin one between, small rivets where they cross the cross-bars
        heavy, thin = P(C(color, .05), stroke=8), P(C(color, .035), stroke=2)
        for k in range(-(H + 400) // 90 - 2, (W + 200) // 90 + 2):
            x = k * 90
            c.drawLine(x, 0, x + H + 400, H + 400, heavy)
            c.drawLine(x + 45, 0, x + 45 + H + 400, H + 400, thin)
        for gy in range(0, (H + 400) // step + 1):
            c.drawLine(0, gy * step + 90, W + 200, gy * step + 90, P(C(color, .03), stroke=3))
    elif kind == "floral":
        # small six-petal flowers on a staggered grid, a dot between them
        pt = P(C(color, .07), stroke=3)
        for gy in range(-1, (H + 400) // step + 2):
            for gx in range(-1, (W + 200) // step + 2):
                cx = gx * step + (step / 2 if gy % 2 else 0); cy = gy * step
                for k in range(6):
                    a = k * math.pi / 3
                    c.drawCircle(cx + 21 * math.cos(a), cy + 21 * math.sin(a), 13, pt)
                c.drawCircle(cx, cy, 6, P(C(color, .08)))
                c.drawCircle(cx + step / 2, cy + step / 2, 4, P(C(color, .06)))
    else:
        raise ValueError(f"unknown pattern {kind}")
    _pattern[(kind, color)] = surf.makeImageSnapshot()
    return _pattern[(kind, color)]


# ---------- particles: floating dust (the reference), rising embers, twinkling sparkles ----------
_prng = random.Random(3)
PARTICLES = [(_prng.uniform(0, W), _prng.uniform(0, H), _prng.uniform(25, 70), _prng.uniform(3, 8),
              _prng.uniform(0, 6.28), _prng.uniform(.15, .45)) for _ in range(46)]
_erng = random.Random(5)
EMBERS = [(_erng.uniform(0, W), _erng.uniform(0, H), _erng.uniform(70, 160), _erng.uniform(2, 4.5),
           _erng.uniform(0, 6.28), _erng.uniform(.35, .85)) for _ in range(44)]
_srng = random.Random(7)
SPARKLES = [(_srng.uniform(0, W), _srng.uniform(0, H), _srng.uniform(8, 22), _srng.uniform(8, 17),
             _srng.uniform(0, 6.28), _srng.uniform(.4, .85)) for _ in range(34)]


def draw_particles(c, t, color, k=1.0):
    for (x0, y0, sp, r, ph, al) in PARTICLES:
        y = (y0 - t * sp) % (H + 60) - 30
        x = x0 + math.sin(t * .7 + ph) * 22
        tw = .6 + .4 * math.sin(t * 2.3 + ph * 3)
        c.drawCircle(x, y, r, P(C(color, al * tw * k), blur=r * .6))


def draw_embers(c, t, color, k=1.0):
    for (x0, y0, sp, r, ph, al) in EMBERS:
        y = (y0 - t * sp) % (H + 60) - 30
        x = x0 + math.sin(t * 1.3 + ph) * 16
        fl = .55 + .45 * math.sin(t * 9 + ph * 5)
        c.drawCircle(x, y, r * 1.8, P(C(color, al * fl * k * .5), blur=r * 1.2))
        c.drawCircle(x, y, r * .6, P(C('#FFE8C4', al * fl * k)))


def draw_sparkles(c, t, color, k=1.0):
    for (x0, y0, sp, r, ph, al) in SPARKLES:
        tw = max(0.0, math.sin(t * 2.2 + ph))
        if tw <= .02: continue
        y = (y0 + t * sp) % (H + 60) - 30
        s = r * tw
        star = skia.Path()
        star.moveTo(x0, y - s); star.lineTo(x0 + s * .22, y); star.lineTo(x0, y + s); star.lineTo(x0 - s * .22, y); star.close()
        star.moveTo(x0 - s, y); star.lineTo(x0, y - s * .22); star.lineTo(x0 + s, y); star.lineTo(x0, y + s * .22); star.close()
        c.drawPath(star, P(C(color, al * tw * k)))


def draw_particle_kind(kind, c, t, color, k=1.0):
    {"dust": draw_particles, "embers": draw_embers, "sparkles": draw_sparkles}[kind](c, t, color, k)


def draw_steam(c, x, y, t, s, strength, color='#FFFFFF'):
    if strength <= 0: return
    for k, (dx, ph, sp) in enumerate([(-55, 0, 1.0), (10, 2.1, 1.15), (70, 4.0, .9)]):
        cyc = (t * .45 * sp + k * .33) % 1.0
        a = math.sin(cyc * math.pi) * .3 * strength
        pth = skia.Path(); first = True
        for j in range(26):
            v = j / 25
            yy = y - (60 + v * 330 + cyc * 120) * s
            xx = x + (dx + math.sin(v * 5.5 + t * 2 * sp + ph) * 26 * (.3 + v)) * s
            if first: pth.moveTo(xx, yy); first = False
            else: pth.lineTo(xx, yy)
        c.drawPath(pth, P(C(color, a), stroke=17 * s, blur=7 * s))


# ---------- emblems: line drawings centred on (540, 697) at scale 1, drawn stroke by stroke ----------
def _measured(*paths):
    return [(pth, skia.PathMeasure(pth, False, 1).getLength()) for pth in paths]


def _house_paths():
    o = skia.Path()
    o.moveTo(395, 830); o.lineTo(395, 690); o.lineTo(540, 565); o.lineTo(685, 690); o.lineTo(685, 830); o.close()
    door = skia.Path(); door.moveTo(507, 830); door.lineTo(507, 768); door.cubicTo(507, 728, 573, 728, 573, 768); door.lineTo(573, 830)
    chim = skia.Path(); chim.moveTo(615, 630); chim.lineTo(615, 585); chim.lineTo(648, 585); chim.lineTo(648, 658)
    return _measured(o, door, chim)


def _flame_paths():
    o = skia.Path()
    o.moveTo(540, 830); o.cubicTo(470, 830, 420, 780, 428, 715); o.cubicTo(434, 662, 470, 640, 470, 600)
    o.cubicTo(490, 622, 505, 640, 510, 655); o.cubicTo(520, 610, 560, 600, 560, 565)
    o.cubicTo(620, 610, 660, 660, 652, 720); o.cubicTo(646, 790, 600, 830, 540, 830); o.close()
    inner = skia.Path()
    inner.moveTo(540, 800); inner.cubicTo(505, 800, 488, 772, 497, 742); inner.cubicTo(505, 716, 532, 706, 535, 676)
    inner.cubicTo(560, 698, 590, 722, 584, 754); inner.cubicTo(580, 784, 566, 800, 540, 800); inner.close()
    base = skia.Path(); base.moveTo(430, 846); base.lineTo(650, 846)
    return _measured(o, inner, base)


def _cup_paths():
    body = skia.Path()
    body.moveTo(436, 640); body.lineTo(644, 640); body.cubicTo(644, 722, 600, 758, 540, 758); body.cubicTo(480, 758, 436, 722, 436, 640); body.close()
    handle = skia.Path(); handle.moveTo(642, 662); handle.cubicTo(706, 654, 704, 732, 634, 722)
    saucer = skia.Path(); saucer.moveTo(404, 780); saucer.cubicTo(452, 800, 628, 800, 676, 780)
    return _measured(body, handle, saucer)


HOUSE = _house_paths()
HOUSE_BOX = (395 - 540, 565 - 697, 685 - 540, 830 - 697)   # around its centre (540, 697), before scaling
EMBLEMS = {"flame": (_flame_paths(), (420 - 540, 565 - 697, 660 - 540, 846 - 697)),
           "cup": (_cup_paths(), (404 - 540, 640 - 697, 706 - 540, 800 - 697))}


def draw_house(c, t, t0, cx, cy, s, gold):
    c.save(); c.translate(cx, cy); c.scale(s, s); c.translate(-540, -697)
    for i, (pth, L) in enumerate(HOUSE):
        p = eio(prog(t, t0 + i * .15, t0 + .7 + i * .15))
        if p <= 0: continue
        pt = P(C(gold), stroke=15)
        pt.setPathEffect(skia.DashPathEffect.Make([L * p + .01, L * 2], 0))
        c.drawPath(pth, pt)
    f = prog(t, t0 + .7, t0 + 1.1)
    if f > 0: c.drawPath(HOUSE[0][0], P(C(gold, .12 * f)))
    c.restore()
    if t >= t0: record("house", (cx + HOUSE_BOX[0] * s, cy + HOUSE_BOX[1] * s, cx + HOUSE_BOX[2] * s, cy + HOUSE_BOX[3] * s))


def draw_emblem(kind, c, t, t0, cx, cy, s, color):
    """The pack's line drawing, stroke by stroke from t0 (the house is the reference's own)."""
    if kind == "house": return draw_house(c, t, t0, cx, cy, s, color)
    paths, box = EMBLEMS[kind]
    c.save(); c.translate(cx, cy); c.scale(s, s); c.translate(-540, -697)
    for i, (pth, L) in enumerate(paths):
        p = eio(prog(t, t0 + i * .15, t0 + .7 + i * .15))
        if p <= 0: continue
        pt = P(C(color), stroke=15)
        pt.setPathEffect(skia.DashPathEffect.Make([L * p + .01, L * 2], 0))
        c.drawPath(pth, pt)
    f = prog(t, t0 + .7, t0 + 1.1)
    if f > 0: c.drawPath(paths[0][0], P(C(color, .14 * f)))
    c.restore()
    if t >= t0: record("emblem", (cx + box[0] * s, cy + box[1] * s, cx + box[2] * s, cy + box[3] * s))


def draw_emblem_fx(kind, c, t, cx, cy, s, k, pal):
    """What lives on the emblem once it is drawn: the house's chimney steam, the cup's steam, the flame's glow and sparks."""
    if k <= 0: return
    if kind == "house":
        draw_steam(c, cx + (631 - 540) * s, cy + (640 - 697) * s, t, .33 * (s / .72), k, pal["steam"])
    elif kind == "cup":
        draw_steam(c, cx, cy + (625 - 697) * s, t, .4 * (s / .72), k, pal["steam"])
    elif kind == "flame":
        gx, gy = cx, cy + (720 - 697) * s
        pulse = .75 + .25 * math.sin(t * 7.3)
        g = skia.GradientShader.MakeRadial((gx, gy), 190 * s, [C(pal["gold"], .32 * k * pulse), C(pal["gold"], 0)])
        c.drawCircle(gx, gy, 190 * s, P(shader=g))
        for j in range(7):
            cyc = (t * .8 + j / 7) % 1.0
            x = cx + (math.sin(j * 2.4 + t * 2) * 50 + (j - 3) * 14) * s
            y = cy + (560 - 697 - cyc * 230) * s
            c.drawCircle(x, y, 5 * s * (1 - cyc) + 1, P(C(pal["particle"], k * (1 - cyc)), blur=3))


def draw_mini_house(c, x, y, s, a, gold):
    c.save(); c.translate(x, y); c.scale(s, s)
    p = skia.Path(); p.moveTo(-14, 12); p.lineTo(-14, -2); p.lineTo(0, -14); p.lineTo(14, -2); p.lineTo(14, 12); p.close()
    c.drawPath(p, P(C(gold, a), stroke=3.5)); c.restore()


def draw_mini_emblem(kind, c, x, y, s, a, color):
    """The emblem small, next to the watermark."""
    if kind == "house": return draw_mini_house(c, x, y, s, a, color)
    c.save(); c.translate(x, y); c.scale(s, s)
    p = skia.Path()
    if kind == "flame":
        p.moveTo(0, 13); p.cubicTo(-12, 13, -14, 2, -9, -4); p.cubicTo(-7, 0, -4, 2, -3, 3)
        p.cubicTo(-3, -6, 2, -10, 3, -15); p.cubicTo(12, -6, 14, 4, 9, 9); p.cubicTo(6, 12, 3, 13, 0, 13); p.close()
    else:
        p.moveTo(-13, -6); p.lineTo(11, -6); p.cubicTo(11, 6, 6, 10, -1, 10); p.cubicTo(-8, 10, -13, 6, -13, -6); p.close()
        p.moveTo(11, -2); p.cubicTo(18, -2, 18, 6, 9, 5)
        p.moveTo(-16, 14); p.lineTo(14, 14)
    c.drawPath(p, P(C(color, a), stroke=3.5)); c.restore()


def draw_phone_icon(c, x, y, s, a, gold):
    c.save(); c.translate(x, y); c.scale(s, s); c.rotate(-10)
    pth = skia.Path(); pth.moveTo(-15, -19); pth.cubicTo(-30, 0, -10, 24, 15, 21)
    c.drawPath(pth, P(C(gold, a), stroke=11))
    for (px, py, rot) in ((-15, -19, 35), (15, 21, -55)):
        c.save(); c.translate(px, py); c.rotate(rot)
        c.drawRoundRect(skia.Rect.MakeLTRB(-11, -8, 11, 8), 5, 5, P(C(gold, a)))
        c.restore()
    c.restore()


def draw_pin_icon(c, x, y, s, a, gold, hole):
    c.save(); c.translate(x, y); c.scale(s, s)
    pin = skia.Path(); pin.moveTo(0, 28)
    pin.cubicTo(-30, -2, -22, -32, 0, -32); pin.cubicTo(22, -32, 30, -2, 0, 28); pin.close()
    c.drawPath(pin, P(C(gold, a)))
    c.drawCircle(0, -9, 9, P(C(hole, a)))
    c.restore()


# ---------- step-B text reveals and shapes ----------
def glyph_spans(txt, font, size, direction='ltr', fallback=()):
    """Where each character of a text sprite (text_img with the same font and size) sits, as (x0, x1) in the sprite's
    pixels. For numbers and phone numbers (left to right, digits never join), so each one can be shown on its own."""
    runs = font_runs(txt, font, fallback) if fallback else None
    if runs and (len(runs) > 1 or runs[0][1] != font):
        placed, bb = _placed(runs, size, direction)
        ox, out = int(size * .35) - bb[0], []
        for (s, _, _), (t, fnt, at) in zip(runs, placed):
            lead = len(t) - len(t.lstrip(ZWJ))
            edges = [fnt.getlength(t[:lead + k], direction=direction) for k in range(len(s) + 1)]
            adv = fnt.getlength(t, direction=direction)
            for k in range(len(s)):
                out.append((ox + at + edges[k], ox + at + edges[k + 1]) if direction != 'rtl' else (ox + at + adv - edges[k + 1], ox + at + adv - edges[k]))
        return out
    fnt = _font(font, size)
    d0 = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    bb = d0.textbbox((0, 0), txt, font=fnt, direction=direction)
    x = int(size * .35) - bb[0]
    edges = [x + fnt.getlength(txt[:k], direction=direction) for k in range(len(txt) + 1)]
    return [(edges[k], edges[k + 1]) for k in range(len(txt))]


def drop_schedule(txt, t, t0, every, dur=.28):
    """[(index, progress)] of the characters that have started dropping at t: one character after the other, in
    writing order, spaces skipped. Each is drawn only at its own place, so a wrong number never shows."""
    out = []
    starts = iter(drop_times(txt, t0, every))
    for k, ch in enumerate(txt):
        if ch.isspace(): continue
        ts = next(starts)
        p = prog(t, ts, ts + dur)
        if p > 0: out.append((k, p))
    return out


def draw_drop(c, img, txt, spans, x, y, t, t0, every, a=1.0, drop=80, what="text"):
    """The sprite's characters drop into place one by one (each clipped from the finished sprite at its final place)."""
    w, h = img.width(), img.height()
    for k, p in drop_schedule(txt, t, t0, every):
        x0, x1 = spans[k]
        dy = -drop * (1 - eob(p, 1.7))
        c.save()
        c.clipRect(skia.Rect.MakeLTRB(x - w / 2 + x0 - 1, y - h / 2 - drop - 40, x - w / 2 + x1 + 1, y + h / 2 + drop + 40))
        p2 = skia.Paint(AntiAlias=True); p2.setAlphaf(clamp(a * min(1.0, p * 3)))
        c.drawImage(img, x - w / 2, y - h / 2 + dy, SAMP, p2)
        c.restore()
    if t >= drop_end(txt, t0, every): record(what, ink_box(img, x, y), a)


def draw_soft_reveal(c, img, x, y, p, a=1.0, soft=160, dy=24, what="text"):
    """Reveal right to left (the reading direction) behind a soft edge, as if the ink were flowing in."""
    if p <= 0 or a <= 0: return
    e = eoc(p); w, h = img.width(), img.height()
    right = x + w / 2
    edge = right - (w + soft) * e
    yy = y + (1 - e) * dy
    box = skia.Rect.MakeLTRB(x - w / 2 - 2, yy - h / 2 - 2, right + 2, yy + h / 2 + 2)
    c.saveLayer(box, None)
    draw_img(c, img, x, yy, 1.0, a, what=what)
    g = skia.GradientShader.MakeLinear([(edge, 0), (edge + soft, 0)], [C('#000000', 0), C('#000000', 1)])
    mp = P(shader=g); mp.setBlendMode(skia.BlendMode.kDstIn)
    c.drawRect(box, mp)
    c.restore()


def draw_stamp(c, img, x, y, p, a, rot, fill, line, pad=34, what="stamp"):
    """A tilted badge that slams down (big to its size, fast) with its text: a double line round a filled plate."""
    if p <= 0 or a <= 0: return
    s = 1.9 - .9 * eoc(p)
    al = clamp(a * min(1.0, p * 4))
    hw, hh = ink_width(img) / 2 + pad, (img.height() / 2 - INK[id(img)]) + pad * .75
    c.save(); c.translate(x, y); c.rotate(rot); c.scale(s, s)
    r = skia.Rect.MakeLTRB(-hw, -hh, hw, hh)
    c.drawRoundRect(r.makeOffset(0, 10), 18, 18, P(C('#000000', .45 * al), blur=16))
    c.drawRoundRect(r, 18, 18, P(C(fill, .96 * al)))
    c.drawRoundRect(r.makeInset(10, 10), 10, 10, P(C(line, .9 * al), stroke=3))
    c.drawRoundRect(r, 18, 18, P(C(line, al), stroke=6))
    c.restore()
    draw_img(c, img, x, y + 2, s, al, rot, what=what)
    if REC is not None and s < 1.05:
        cr, sr = abs(math.cos(math.radians(rot))), abs(math.sin(math.radians(rot)))
        record(what, (x - (hw * cr + hh * sr), y - (hw * sr + hh * cr), x + hw * cr + hh * sr, y + hw * sr + hh * cr), al)


def arch_path(x0, top, x1, bottom):
    """A doorway arch: straight sides, a round top."""
    r = (x1 - x0) / 2
    p = skia.Path()
    p.moveTo(x0, bottom); p.lineTo(x0, top + r)
    p.arcTo(skia.Rect.MakeLTRB(x0, top, x1, top + 2 * r), 180, 180, False)
    p.lineTo(x1, bottom); p.close()
    return p


def draw_leak(c, p, color, k=1.0):
    """A warm light leak washing across the frame (screen blend), strongest at the middle of p."""
    a = math.sin(math.pi * clamp(p)) * .8 * k
    if a <= 0: return
    cx = lerp(-300, W + 300, eio(p)); cy = lerp(H * .25, H * .7, p)
    g = skia.GradientShader.MakeRadial((cx, cy), 900, [C(color, a), C(color, a * .45), C(color, 0)], [0, .45, 1])
    lp = P(shader=g); lp.setBlendMode(skia.BlendMode.kScreen)
    c.drawPaint(lp)


def draw_ribbon(c, img, cx, cy, ang, p, a, fill, line, what="ribbon"):
    """A band across a corner, sliding in along itself, its words on it."""
    if p <= 0 or a <= 0: return
    e = eoc(p)
    pad = INK[id(img)]
    th = img.height() - 2 * pad + 44
    off = (1 - e) * 900
    c.save(); c.translate(cx, cy); c.rotate(ang); c.translate(off, 0)
    band = skia.Rect.MakeLTRB(-900, -th / 2, 900, th / 2)
    c.drawRect(band.makeOffset(0, 8), P(C('#000000', .4 * a), blur=12))
    c.drawRect(band, P(C(fill, .97 * a)))
    c.drawLine(-900, -th / 2 + 9, 900, -th / 2 + 9, P(C(line, .8 * a), stroke=3))
    c.drawLine(-900, th / 2 - 9, 900, th / 2 - 9, P(C(line, .8 * a), stroke=3))
    pi = skia.Paint(AntiAlias=True); pi.setAlphaf(clamp(a))
    c.drawImage(img, -img.width() / 2, -img.height() / 2 + 2, SAMP, pi)
    c.restore()
    if e >= .98:
        hw, hh = img.width() / 2 - pad, img.height() / 2 - pad
        cr, sr = abs(math.cos(math.radians(ang))), abs(math.sin(math.radians(ang)))
        record(what, (cx - (hw * cr + hh * sr), cy - (hw * sr + hh * cr), cx + hw * cr + hh * sr, cy + hw * sr + hh * cr), a)
