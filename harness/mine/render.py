"""Promo reel for the grilled-chicken dish: one tray cut out of the top photo on dark matte backgrounds, eased camera moves, no hard cuts.
python render.py --job job.json [--stills 1.5,5,...]   (writes reel.mp4 + events.json next to job["out"], or a contact sheet of stills)"""
import argparse, json, math, os, subprocess, sys, time, wave
import numpy as np, skia
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import music                                       # the harness' synthesized 100 BPM groove (numpy only)

W, H, FPS, DUR = 1080, 1920, 30, 15.0
LINEAR = skia.SamplingOptions(skia.FilterMode.kLinear)
INFO = skia.ImageInfo.Make(W, H, skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)
CREAM, SAFFRON, PAPRIKA, ESPRESSO = 0xFFFFF2DE, 0xFFF4A62A, 0xFFC9401B, 0xFF160F0A
ELL = dict(cx=565.04, cy=1011.38, a=447.71, b=427.0, th=math.radians(-156.34))   # the tray rim in top.jpg
SHOTS, END_CARD = (0.0, 4.2, 8.4), 12.6


def clamp01(x): return 0.0 if x < 0 else 1.0 if x > 1 else x
def lerp(a, b, p): return a + (b - a) * p
def sm(t, a, b): p = clamp01((t - a) / (b - a)); return p * p * (3 - 2 * p)            # smoothstep from a to b
def back(p, s=1.8): p = clamp01(p) - 1; return 1 + (s + 1) * p ** 3 + s * p ** 2      # pop with a little overshoot


def to_n32(rgb, alpha=None):
    """float rgb (+alpha) -> premultiplied BGRA picture; alpha None = opaque, alpha 0 with colour = additive light."""
    out = np.empty(rgb.shape[:2] + (4,), np.uint8)
    a = np.ones(rgb.shape[:2], np.float32) if alpha is None else alpha
    v = np.clip(rgb * (a[..., None] if alpha is not None else 1) * 255 + .5, 0, 255).astype(np.uint8)
    out[..., 0], out[..., 1], out[..., 2] = v[..., 2], v[..., 1], v[..., 0]
    out[..., 3] = 255 if alpha is None else np.clip(a * 255 + .5, 0, 255).astype(np.uint8)
    return skia.Image.fromarray(out, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kPremul_AlphaType, copy=True)


def additive(rgb, strength):
    """light that only adds: premultiplied colour with alpha 0."""
    out = np.zeros(strength.shape + (4,), np.uint8)
    v = np.clip(strength[..., None] * np.array(rgb, np.float32)[::-1] * 255, 0, 255).astype(np.uint8)
    out[..., :3] = v
    return skia.Image.fromarray(out, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kPremul_AlphaType, copy=True)


def grade(rgb):
    lum = rgb @ np.array([.2126, .7152, .0722], np.float32)
    warm = np.clip((rgb[..., 0] - rgb[..., 2]) * 4.0, 0, 1)
    out = np.clip(lum[..., None] + (rgb - lum[..., None]) * (1 + .26 * warm)[..., None], 0, 1)
    s = out * out * (3 - 2 * out)
    out = out * .74 + s * .26
    out[..., 0] *= 1.02; out[..., 2] *= .97
    return np.clip(out * 1.04, 0, 1)


def tray_cut(path):
    """The tray alone at 2x (rim included, table removed) as a picture, and the tray centre in that picture."""
    x0, y0, x1, y1 = 100, 570, 1030, 1450
    im = Image.open(path).convert("RGB").crop((x0, y0, x1, y1)).resize(((x1 - x0) * 2, (y1 - y0) * 2), Image.LANCZOS)
    im = im.filter(ImageFilter.UnsharpMask(radius=2.6, percent=70, threshold=2))
    rgb = grade(np.asarray(im).astype(np.float32) / 255)
    yy, xx = np.mgrid[0:rgb.shape[0], 0:rgb.shape[1]].astype(np.float32)
    dx, dy = (xx + .5) / 2 - .5 + x0 - ELL["cx"], (yy + .5) / 2 - .5 + y0 - ELL["cy"]
    c, s = math.cos(ELL["th"]), math.sin(ELL["th"])
    r = np.sqrt(((dx * c + dy * s) / ELL["a"]) ** 2 + ((-dx * s + dy * c) / ELL["b"]) ** 2)
    alpha = np.clip(((1 - r) * math.sqrt(ELL["a"] * ELL["b"]) * 2 - 4) / 3 + .5, 0, 1).astype(np.float32)
    shadow = Image.new("L", (rgb.shape[1] + 400, rgb.shape[0] + 400), 0)
    sy_, sx_ = np.mgrid[0:shadow.height, 0:shadow.width]
    cx2, cy2 = (ELL["cx"] - x0) * 2, (ELL["cy"] - y0) * 2
    disc = (((sx_ - 200 - cx2) / (ELL["a"] * 2 * .98)) ** 2 + ((sy_ - 200 - cy2) / (ELL["b"] * 2 * .98)) ** 2 < 1)
    sh = np.asarray(Image.fromarray((disc * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(55))).astype(np.float32) / 255
    return to_n32(rgb, alpha), to_n32(np.zeros(sh.shape + (3,), np.float32), sh * .8), cx2, cy2


def backdrop(inner, outer, cx=.42, cy=.40):
    """A dark matte backdrop with a soft pool of light, 1.2x the frame so it can drift; a little noise keeps it from banding."""
    w, h = 324, 576
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.clip(np.sqrt(((xx / w - cx) * 1.0) ** 2 + ((yy / h - cy) * .62) ** 2) / .62, 0, 1)[..., None]
    col = np.array(inner, np.float32) * (1 - r) + np.array(outer, np.float32) * r
    big = np.asarray(Image.fromarray((col * 255).astype(np.uint8)).resize((int(W * 1.2), int(H * 1.2)), Image.BICUBIC)).astype(np.float32) / 255
    big += np.random.default_rng(3).normal(0, .006, big.shape).astype(np.float32)
    return to_n32(np.clip(big, 0, 1))


def hexrgb(h): return [((h >> s) & 255) / 255 for s in (16, 8, 0)]


def glow_img(size, rgb):
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    return additive(rgb, np.exp(-(((xx - size / 2) ** 2 + (yy - size / 2) ** 2) / (size * .26) ** 2)).astype(np.float32))


def vignette():
    yy, xx = np.mgrid[0:480, 0:270].astype(np.float32)
    r = np.sqrt(((xx / 270 - .5) / .75) ** 2 + ((yy / 480 - .48) / .75) ** 2)
    a = np.maximum(np.clip((r - .55) * 1.3, 0, .72), np.clip((1 - yy / 480 / .34) * .6, 0, .6))
    a = np.asarray(Image.fromarray((a * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC)).astype(np.float32) / 255
    return to_n32(np.zeros((H, W, 3), np.float32), a)


def fonts():
    prov = skia.textlayout.TypefaceFontProvider()
    for fam, fn in (("Lalezar", "Lalezar-Regular.ttf"), ("Ruqaa", "ArefRuqaa-Bold.ttf"), ("Tajawal", "Tajawal-ExtraBold.ttf")):
        prov.registerTypeface(skia.Typeface.MakeFromFile(os.path.join(JOB["fonts_dir"], fn)), fam)
    fc = skia.textlayout.FontCollection()
    fc.setDefaultFontManager(prov)
    return fc


class Sprite:
    """One line of Arabic, shaped by skia's paragraph layout and drawn once as a picture (and a soft shadow of it)."""
    SS = 1.25

    def __init__(self, text, fam, size, color):
        tl = skia.textlayout
        for _ in range(3):                                   # too wide for the safe area (838 px)? shrink the font and redo
            ps = tl.ParagraphStyle(); ps.setTextAlign(tl.TextAlign.kLeft)
            b = tl.ParagraphBuilder.make(ps, FC, skia.Unicode())
            ts = tl.TextStyle(); ts.setFontFamilies([fam]); ts.setFontSize(size * self.SS); ts.setColor(color)
            b.pushStyle(ts); b.addText(text); b.pop()
            p = b.Build(); p.layout(4000)
            if p.LongestLine / self.SS <= 740:
                break
            size *= 740 / (p.LongestLine / self.SS)
        pad = 40
        surf = skia.Surface(int(p.LongestLine + 2 * pad + 2), int(p.Height + 2 * pad + 2))
        cv = surf.getCanvas(); cv.clear(0); p.paint(cv, pad, pad)
        arr = surf.makeImageSnapshot().toarray(colorType=skia.kRGBA_8888_ColorType)
        ys, xs = np.nonzero(arr[..., 3] > 8)
        box = skia.IRect.MakeLTRB(int(xs.min()) - 2, int(ys.min()) - 2, int(xs.max()) + 3, int(ys.max()) + 3)
        self.img = surf.makeImageSnapshot(box)
        self.w, self.h = self.img.width() / self.SS, self.img.height() / self.SS
        a = np.asarray(Image.fromarray(arr[ys.min() - 2:ys.max() + 3, xs.min() - 2:xs.max() + 3, 3]).filter(ImageFilter.GaussianBlur(7)))
        self.shadow = to_n32(np.zeros(a.shape + (3,), np.float32), a.astype(np.float32) / 255 * .7)

    def pill(self, color, px, py):
        """This text on a rounded label as one picture (a pill); returns the pill's own width and height."""
        k, w, h = self.SS, (self.w + 2 * px) * self.SS, (self.h + 2 * py) * self.SS
        surf = skia.Surface(int(w) + 2, int(h) + 2)
        cv = surf.getCanvas(); cv.clear(0)
        cv.drawRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(1, 1, w, h), h / 2, h / 2), skia.Paint(AntiAlias=True, Color=color))
        cv.drawImage(self.img, 1 + (w - self.img.width()) / 2, 1 + (h - self.img.height()) / 2)
        self.img, self.shadow = surf.makeImageSnapshot(), None
        self.w, self.h = (w + 2) / k, (h + 2) / k

    def draw(self, cv, cx, cy, scale, alpha):
        if alpha <= .004 or scale <= .004:
            return
        for img, a, dy in ((self.shadow, alpha, 7), (self.img, alpha, 0)):
            if img is None:
                continue
            p = skia.Paint(); p.setAlphaf(clamp01(a))
            cv.save(); cv.translate(cx, cy + dy * scale); cv.scale(scale / self.SS, scale / self.SS)
            cv.drawImage(img, -img.width() / 2, -img.height() / 2, LINEAR, p)
            cv.restore()


# camera phases: (t0, t1, "lin"|"ease", from, to) with (zoom, focus dx, focus dy from the tray centre in photo px, screen y of the focus, tilt deg)
CAM = [(0.0, 4.2, "lin", (.95, 0, 0, 1090, -1.0), (1.10, 0, 0, 1090, 1.0)),
       (4.2, 5.4, "ease", (1.10, 0, 0, 1090, 1.0), (1.50, 25, -115, 960, 1.5)),
       (5.4, 8.4, "lin", (1.50, 25, -115, 960, 1.5), (1.75, 25, -125, 960, 2.5)),
       (8.4, 9.6, "ease", (1.75, 25, -125, 960, 2.5), (.90, 0, 0, 1090, 2.0)),
       (9.6, 12.3, "lin", (.90, 0, 0, 1090, 2.0), (1.03, 0, 0, 1090, 3.5)),
       (12.3, 13.2, "ease", (1.03, 0, 0, 1090, 3.5), (.62, 0, 0, 1190, 0.0)),
       (13.2, 15.1, "lin", (.62, 0, 0, 1190, 0.0), (.66, 0, 0, 1190, -1.0))]


def camera(t):
    for t0, t1, kind, a, b in CAM:
        if t <= t1 or (t0, t1) == (CAM[-1][0], CAM[-1][1]):
            p = sm(t, t0, t1) if kind == "ease" else clamp01((t - t0) / (t1 - t0))
            return [lerp(x, y, p) for x, y in zip(a, b)]


TEXTS = [("جوعان؟", "Tajawal", 84, CREAM, 360, .6, 1.8), ("دجاج مشوي", "Lalezar", 200, CREAM, 390, 1.8, 4.2),
         ("بالأرز", "Tajawal", 76, SAFFRON, 560, 3.0, 4.2), ("طيب ولذيذ", "Tajawal", 88, CREAM, 330, 4.8, 8.4),
         ("تفضّل", "Lalezar", 210, CREAM, 390, 9.6, 12.0), ("مطعم الواحة", "Ruqaa", 170, CREAM, 360, 12.6, 15.0)]
CTA = ("اطلب هسه", "Tajawal", 80, ESPRESSO, 620, 13.2, 15.0)


class Film:
    def __init__(self):
        self.tray, self.shadow, self.cx2, self.cy2 = tray_cut(JOB["photos"]["top"])
        self.bgs = [backdrop(hexrgb(0x3A3836), hexrgb(0x1A1A1A)), backdrop(hexrgb(0x6B4228), hexrgb(0x2A1A10)), backdrop(hexrgb(0x2C1B10), hexrgb(0x120C08), .5, .55)]
        self.glow, self.glow2 = glow_img(1500, hexrgb(0xFFB060)), glow_img(900, hexrgb(0xFFE0B0))
        self.sheen = additive(hexrgb(0xFFE8C8), np.tile(np.exp(-(((np.arange(300) - 150) / 55.0) ** 2)).astype(np.float32)[None, :], (2600, 1)))
        self.vig = vignette()
        self.items = []
        for words, fam, size, color, cy, t0, t1 in TEXTS:
            sp = Sprite(words, fam, size, color)
            self.items.append(dict(sp=sp, words=words, cy=cy, t0=t0, t1=t1, w=sp.w, h=sp.h, pill=False))
        sp = Sprite(CTA[0], CTA[1], CTA[2], CTA[3])
        sp.pill(SAFFRON, 62, 30)
        self.items.append(dict(sp=sp, words=CTA[0], cy=CTA[4], t0=CTA[5], t1=CTA[6], w=sp.w, h=sp.h, pill=True))

    def events(self):
        text = [dict(words=i["words"], x=round(540 - i["w"] / 2, 1), y=round(i["cy"] - i["h"] / 2, 1), width=round(i["w"], 1), height=round(i["h"], 1),
                     start=i["t0"], end=i["t1"]) for i in self.items]
        ch = [dict(time=4.2, kind="shot", what="camera glides to a close-up of the chicken"), dict(time=6.0, kind="light", what="warm sheen sweeps the food"),
              dict(time=7.2, kind="light", what="the key light warms up"), dict(time=8.4, kind="shot", what="camera pulls back to the whole tray"),
              dict(time=8.4, kind="background", what="charcoal fades to warm dark wood"), dict(time=10.2, kind="light", what="the key light eases back"),
              dict(time=11.4, kind="light", what="second sheen"), dict(time=12.6, kind="background", what="espresso end card, tray shrinks")]
        return dict(text=text, changes=ch, cuts=[], end_card=END_CARD)

    def frame(self, cv, t):
        cv.clear(0xFF000000)
        z, fx, fy, sy, rot = camera(t)
        mix = [1.0, sm(t, 8.4, 9.0), sm(t, 12.3, 13.2)]
        for img, a in zip(self.bgs, mix):                    # the backdrop drifts slowly against the tray
            p = skia.Paint(); p.setAlphaf(a)
            cv.drawImage(img, -.1 * W - 6 * t, -.1 * H - 4 * t, LINEAR, p)
        cv.save(); cv.translate(W / 2, sy); cv.rotate(rot); cv.scale(z / 2, z / 2)
        cv.translate(-(self.cx2 + 2 * fx), -(self.cy2 + 2 * fy))
        cv.drawImage(self.shadow, -200 + 70, -200 + 130, LINEAR)                      # light from the upper left: shadow to the lower right
        cv.drawImage(self.tray, 0, 0, LINEAR)
        cv.restore()
        key = .50 + .30 * sm(t, 7.2, 8.0) - .22 * sm(t, 10.2, 11.0) - .1 * sm(t, 12.3, 13.2)   # the key light: upper left, warmer at 7.2, softer at 10.2
        p = skia.Paint(); p.setAlphaf(key); p.setBlendMode(skia.BlendMode.kPlus)
        cv.drawImage(self.glow, 60 - 750 + 12 * t, 330 - 750 + 6 * t, LINEAR, p)
        p = skia.Paint(); p.setAlphaf(.30 * sm(t, 12.3, 13.4)); p.setBlendMode(skia.BlendMode.kPlus)
        cv.drawImage(self.glow2, 540 - 450, 1190 - 450, LINEAR, p)                    # a warm pool under the tray on the end card
        for s0 in (6.0, 11.4):                                                         # a sheen sweeps across the glaze
            if s0 <= t <= s0 + .9:
                p = skia.Paint(); p.setAlphaf(.55 * math.sin(math.pi * (t - s0) / .9)); p.setBlendMode(skia.BlendMode.kPlus)
                cv.save(); cv.translate(lerp(-250, 1250, sm(t, s0, s0 + .9)), 100); cv.rotate(-18)
                cv.drawImage(self.sheen, -150, -200, LINEAR, p); cv.restore()
        cv.drawImage(self.vig, 0, 0)
        for it in self.items:
            q = (t - it["t0"]) / .36
            if q < 0 or t > it["t1"]:
                continue
            fade = 1 - sm(t, it["t1"] - .25, it["t1"]) if it["t1"] < DUR else 1.0
            sc = .78 + .22 * back(q) if q < 1 else 1.0
            if it["pill"] and t > 13.8:                                                # the CTA pulses on two beats
                sc *= 1 + .05 * (math.exp(-(t - 13.8) / .09) + (math.exp(-(t - 14.4) / .09) if t >= 14.4 else 0))
            it["sp"].draw(cv, 540, it["cy"], sc, clamp01(q * 3) * fade)


def main():
    global JOB, FC
    ap = argparse.ArgumentParser(); ap.add_argument("--job", default="job.json"); ap.add_argument("--stills")
    a = ap.parse_args()
    JOB = json.load(open(a.job, encoding="utf-8")); FC = fonts()
    out = JOB["out"]; t0 = time.time()
    film = Film()
    surf, buf = skia.Surface(W, H), np.zeros((H, W, 4), np.uint8)
    print(f"setup {time.time() - t0:.1f} s", flush=True)
    if a.stills:
        ts = [float(s) for s in a.stills.split(",")]
        sheet = Image.new("RGB", (3 * 360, 2 * 640))
        for i, t in enumerate(ts):
            film.frame(surf.getCanvas(), t); surf.readPixels(INFO, buf, W * 4, 0, 0)
            sheet.paste(Image.fromarray(buf[..., 2::-1]).resize((360, 640), Image.LANCZOS), ((i % 3) * 360, (i // 3) * 640))
        sheet.save(os.path.join(os.path.dirname(out), "stills.jpg"), quality=90)
        return
    json.dump(film.events(), open(os.path.join(os.path.dirname(out), "events.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    mix = music.build()
    wav = os.path.join(os.path.dirname(out), "music.wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(music.SR)
        w.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wav,
           "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-vf", "scale=out_color_matrix=bt709:out_range=tv",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-c:a", "aac", "-b:a", "192k", "-t", f"{DUR}",
           "-movflags", "+faststart", out]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in range(int(DUR * FPS)):
        film.frame(surf.getCanvas(), f / FPS); surf.readPixels(INFO, buf, W * 4, 0, 0)
        ff.stdin.write(buf.tobytes())
        if f % 90 == 0:
            print(f"frame {f}  {time.time() - t0:.0f} s", flush=True)
    ff.stdin.close()
    sys.exit(ff.wait())


if __name__ == "__main__":
    main()
