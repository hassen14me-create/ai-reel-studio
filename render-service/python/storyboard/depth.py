# The 3D camera moves of storyboard version 8 (numbers in styles/food/fx.json, "depth"): the dish and the table behind it as two layers. Nothing here runs unless a shot carries a
# "layers" or a "turn" event, so versions 1-7 and every shot without one never reach it. No new library: numpy, PIL and skia.
#
#   layers  (A1)  the cut-out dish is one layer, the table with the dish taken out (a cheap fill) another; the table follows the camera a little behind the dish, so it slides
#                 and grows less than the dish does. The dish is drawn exactly as a plain shot draws it (the same camera), so a callout on it needs nothing new.
#   turn    (B)   a top-down dish turns slowly in the table plane (under max_deg, ellipse-corrected) over a table that stays, with a soft shadow under the plate.
#   gate          layers only on a plain table (texture and a pale-ring check on the fill), turn only on a dish seen from above (its plate is nearly round). A shot that fails
#                 a gate keeps its plain move: the engine says why (timeline fx "dropped").
#   The dish's silhouette is the smallest ellipse around the cut-out's mask, grown by `pad` px (the mask stops inside a metal rim); the table's hole is that ellipse plus `hole_extra`.
import hashlib
import json
import math
import os

import numpy as np
import skia
from PIL import Image, ImageFilter

from .fx import config

REF_W = 1080                                   # the numbers of the config are in 1080-wide screen pixels
CACHE_ENV = "STORYBOARD_DEPTH_CACHE"           # a folder for the table's fill (the cheap part of a render: a few hundred ms a photo); unset: kept in memory only
_MEMO = {}


def cfg(c=None):
    return (c or config())["depth"]


# ---------- the plate as an ellipse ----------
def _blob(alpha):
    """The biggest piece of a mask (a PIL "L" image) as a bool array of its size: the piece holding the densest spot (flood fill at an eighth of the size)."""
    w, h = alpha.size
    small = alpha.resize((max(8, w // 8), max(8, h // 8)), Image.BILINEAR)
    a = np.asarray(small) > 127
    if not a.any():
        return np.zeros((h, w), bool)
    dens = np.asarray(Image.fromarray((a * 255).astype(np.uint8)).filter(ImageFilter.BoxBlur(3)), np.float32) * a
    grown = np.zeros_like(a)
    grown[np.unravel_index(int(np.argmax(dens)), dens.shape)] = True
    while True:                                                    # grow the seed inside the mask until nothing is added: the piece that holds it
        nxt = grown.copy()
        nxt[1:, :] |= grown[:-1, :]; nxt[:-1, :] |= grown[1:, :]; nxt[:, 1:] |= grown[:, :-1]; nxt[:, :-1] |= grown[:, 1:]
        nxt &= a
        if nxt.sum() == grown.sum():
            break
        grown = nxt
    near = grown.copy()                                            # (one cell wider, so the piece's own edge is inside it)
    near[1:, :] |= grown[:-1, :]; near[:-1, :] |= grown[1:, :]; near[:, 1:] |= grown[:, :-1]; near[:, :-1] |= grown[:, 1:]
    sel = np.asarray(Image.fromarray((near * 255).astype(np.uint8)).resize((w, h), Image.NEAREST)) > 127
    return (np.asarray(alpha) > 127) & sel                           # the piece, at the mask's own resolution


def _hull(pts):
    """Convex hull of (n, 2) points (Andrew's monotone chain)."""
    P = sorted(map(tuple, np.unique(pts, axis=0)))
    if len(P) < 3:
        return np.array(P, float)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in P:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(P):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return np.array(lo[:-1] + up[:-1], float)


def _khachiyan(pts, iters=500, tol=1e-6):
    """The smallest ellipse around the points: (cx, cy, a, b, phi), a >= b the semi-axes, phi the angle of the long one (radians)."""
    N = len(pts)
    Q = np.vstack([pts.T, np.ones(N)])
    u = np.ones(N) / N
    for _ in range(iters):
        X = Q @ np.diag(u) @ Q.T
        M = np.einsum("ij,ji->i", Q.T @ np.linalg.inv(X), Q)
        j = int(np.argmax(M))
        step = (M[j] - 3) / (3 * (M[j] - 1))
        nu = (1 - step) * u
        nu[j] += step
        done = np.linalg.norm(nu - u) < tol
        u = nu
        if done:
            break
    c = pts.T @ u
    A = np.linalg.inv(pts.T @ np.diag(u) @ pts - np.outer(c, c)) / 2
    U, s, _ = np.linalg.svd(A)
    ax = 1 / np.sqrt(s)
    phi = float(np.arctan2(U[1, 0], U[0, 0]))
    if ax[0] < ax[1]:                                              # (the first axis of the decomposition is the short one): the long one first
        return float(c[0]), float(c[1]), float(ax[1]), float(ax[0]), phi + math.pi / 2
    return float(c[0]), float(c[1]), float(ax[0]), float(ax[1]), phi


def plate_ellipse(alpha, c=None):
    """The dish's silhouette as an ellipse in the pixels of `alpha` (a PIL "L" image: the cut-out's mask on the fitted photo): the smallest ellipse around the biggest piece of the
    mask, grown by `pad` (1080-wide px). None if there is no mask. a >= b."""
    D = cfg(c)["plate"]
    w, h = alpha.size
    k = min(1.0, D["analysis_w"] / w)                              # work at most analysis_w wide
    a = alpha if k == 1.0 else alpha.resize((max(8, round(w * k)), max(8, round(h * k))), Image.BILINEAR)
    blob = _blob(a)
    if blob.sum() < 50:
        return None
    inner = blob.copy()
    inner[1:-1, 1:-1] = blob[1:-1, 1:-1] & blob[:-2, 1:-1] & blob[2:, 1:-1] & blob[1:-1, :-2] & blob[1:-1, 2:]
    ys, xs = np.nonzero(blob & ~inner)
    hull = _hull(np.stack([xs, ys], 1).astype(float) + 0.5)
    if len(hull) < 3:
        return None
    cx, cy, ea, eb, phi = _khachiyan(hull)
    pad = D["pad"] * (w / REF_W) * k                              # (pad is in 1080-wide px; this mask may be bigger or smaller)
    return cx / k, cy / k, (ea + pad) / k, (eb + pad) / k, phi


def aspect(ell):
    """How round the plate looks: short axis over long axis (1 = a circle seen from straight above)."""
    return ell[3] / ell[2]


def ellipse_alpha(size, ell, extra=0.0, feather=0.0):
    """A PIL "L" image: the ellipse (grown by `extra` px) drawn with soft edges (anti-aliased, then blurred by `feather` px)."""
    cx, cy, a, b, phi = ell
    s = skia.Surface(size[0], size[1])
    c = s.getCanvas()
    c.clear(skia.ColorBLACK)
    c.translate(cx, cy)
    c.rotate(math.degrees(phi))
    p = skia.Paint(AntiAlias=True)
    p.setColor(skia.ColorWHITE)
    c.drawOval(skia.Rect.MakeLTRB(-(a + extra), -(b + extra), a + extra, b + extra), p)
    im = Image.fromarray(np.ascontiguousarray(s.makeImageSnapshot().toarray()[..., 1]), "L")
    return im.filter(ImageFilter.GaussianBlur(feather)) if feather > 0.2 else im


def _geom(size, ell, scale, sectors=12):
    """For every pixel of the picture at `scale` of its size: its distance (px of the picture) from the ellipse's edge, outside positive, (rho - 1) / |grad rho| (exact on a circle),
    and which of `sectors` equal wedges around the ellipse's centre it is in."""
    cx, cy, a, b, phi = ell
    w, h = max(2, round(size[0] * scale)), max(2, round(size[1] * scale))
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    x, y = (xs + 0.5) / scale - cx, (ys + 0.5) / scale - cy
    cp, sp = math.cos(phi), math.sin(phi)
    u, v = x * cp + y * sp, -x * sp + y * cp
    rho = np.sqrt((u / a) ** 2 + (v / b) ** 2) + 1e-6
    grad = np.sqrt((u / (a * a)) ** 2 + (v / (b * b)) ** 2) / rho
    sec = np.floor((np.arctan2(v / b, u / a) + math.pi) / (2 * math.pi) * sectors).astype(np.int32) % sectors
    return (rho - 1) / np.maximum(grad, 1e-6), sec


# ---------- the table without the dish ----------
def _up(a, shape):
    """A (h, w, 3) float image resized to shape (h2, w2) bilinearly."""
    h2, w2 = shape
    return np.stack([np.asarray(Image.fromarray(a[..., k], "F").resize((w2, h2), Image.BILINEAR)) for k in range(3)], -1)


def pushpull(rgb, valid, smooth_steps=12):
    """The colours of the valid pixels (valid: 0-1) carried smoothly into the invalid ones, however big the hole: the picture is averaged down (valid pixels only) to a few pixels, and
    each level is pulled back up bilinearly wherever it has nothing valid of its own. rgb (h, w, 3) float, valid (h, w) float; returns (h, w, 3)."""
    levels = [(rgb * valid[..., None], valid)]
    while min(levels[-1][1].shape) > 3:
        n, w = levels[-1]
        h2, w2 = n.shape[0] // 2, n.shape[1] // 2
        levels.append((n[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2, 3).mean((1, 3)), w[:h2 * 2, :w2 * 2].reshape(h2, 2, w2, 2).mean((1, 3))))
    n, w = levels[-1]
    mean = n.sum((0, 1)) / max(float(w.sum()), 1e-6)
    est = np.where(w[..., None] > 1e-6, n / np.maximum(w, 1e-6)[..., None], mean)
    for n, w in reversed(levels[:-1]):
        up = _up(est, w.shape)
        cur = n / np.maximum(w, 1e-6)[..., None]
        c = np.clip(w / 0.25, 0, 1)[..., None]
        est = c * cur + (1 - c) * up
        free = (w < 0.5)[..., None]                                # smooth what is still a guess towards its neighbours, so the fill meets the table's own edge colours
        for _ in range(smooth_steps):
            p = np.pad(est, ((1, 1), (1, 1), (0, 0)), mode="edge")
            est = np.where(free, (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) / 4, est)
    return est


def make_plate(rgb, ell, c=None):
    """The photo with the dish's hole (the ellipse plus hole_extra) filled from the table around it (the engine's push-pull fill at a quarter of the size, then back up under a
    feathered edge): a PIL RGB image of the photo's size."""
    D = cfg(c)["plate"]
    w, h = rgb.size
    u = w / REF_W
    k = D["fill_w"] / w
    sw, sh = max(8, round(w * k)), max(8, round(h * k))
    small = np.asarray(rgb.resize((sw, sh), Image.BOX), np.float32)
    hole = np.asarray(ellipse_alpha((sw, sh), (ell[0] * k, ell[1] * k, ell[2] * k, ell[3] * k, ell[4]), extra=D["hole_extra"] * u * k + 1.5), np.float32) / 255.0
    valid = 1.0 - (hole > 0.02).astype(np.float32)
    if valid.sum() < 16:
        return rgb.copy()
    est = pushpull(small, valid)
    filled = small * valid[..., None] + est * (1 - valid[..., None])
    up = Image.fromarray(np.clip(filled, 0, 255).astype(np.uint8)).resize((w, h), Image.BICUBIC)
    m = ellipse_alpha((w, h), ell, extra=D["hole_extra"] * u, feather=D["hole_feather"] * u)
    return Image.composite(up, rgb, m)


def _box(ell, size, margin):
    """The integer box (x0, y0, x1, y1) of the picture that holds the ellipse and `margin` px more, kept inside the picture."""
    cx, cy, a, b, phi = ell
    hx = math.hypot(a * math.cos(phi), b * math.sin(phi)) + margin
    hy = math.hypot(a * math.sin(phi), b * math.cos(phi)) + margin
    return (max(0, int(math.floor(cx - hx))), max(0, int(math.floor(cy - hy))), min(size[0], int(math.ceil(cx + hx))), min(size[1], int(math.ceil(cy + hy))))


def plate_shadow(size, ell, c=None):
    """A soft contact shadow under the plate: black RGBA whose alpha is the plate's ellipse moved a little down and blurred, cut to the box that holds it: (image, (x0, y0)) in the
    photo's pixels. (The layers are cut to what they cover: a full-frame draw costs most of a frame.)"""
    S = cfg(c)["plate"]["shadow"]
    u = size[0] / REF_W
    box = _box(ell, size, 3 * S["blur"] * u + abs(S["dy"]) * u + abs(S["dx"]) * u + 3)
    a = ellipse_alpha(size, (ell[0] + S["dx"] * u, ell[1] + S["dy"] * u, ell[2], ell[3], ell[4]), feather=S["blur"] * u).crop(box)
    out = Image.new("RGBA", a.size, (0, 0, 0, 0))
    out.putalpha(Image.fromarray((np.asarray(a, np.float32) * S["alpha"]).astype(np.uint8), "L"))
    return out, box[:2]


def dish_layer(rgb, ell, alpha):
    """The dish as one layer: the photo's own pixels under an alpha that is the cut-out's mask joined with the padded ellipse (the whole plate, metal rim included), cut to the
    ellipse's box: (RGBA image, (x0, y0)) in the photo's pixels."""
    box = _box(ell, rgb.size, 4)
    a = np.maximum(np.asarray(ellipse_alpha(rgb.size, ell, feather=1.0), np.uint8), np.asarray(alpha, np.uint8))
    out = rgb.convert("RGBA")
    out.putalpha(Image.fromarray(a, "L"))
    return out.crop(box), box[:2]


# ---------- the checks (the gate) ----------
def _gray(rgb, k):
    return rgb.convert("L").resize((max(8, round(rgb.width * k)), max(8, round(rgb.height * k))), Image.BOX)


def metrics(rgb, plate, ell, alpha, c=None):
    """Numbers about the table around the dish, measured at analysis_w: `texture` (the spread of the table's fine detail, 0-255, in a band outside the hole) and `ring` (how far
    the fill's colour is from the real table just outside it, on the 0-255 scale: a pale ring is a positive `pale`). The fill's own strip (the hole's margin) is where a pale
    ring would show."""
    D = cfg(c)
    P, G = D["plate"], D["gate"]
    w, h = rgb.size
    u = w / REF_W
    k = min(1.0, P["analysis_w"] / w)
    dist, sec = _geom(rgb.size, ell, k, G["sectors"])
    dist = dist / u                                                     # in 1080-wide px
    g = np.asarray(_gray(rgb, k), np.float32)
    lowpass = np.asarray(_gray(rgb, k).filter(ImageFilter.GaussianBlur(G["texture_sigma"] * k * u)), np.float32)
    amask = np.asarray(alpha.resize(dist.shape[::-1], Image.BILINEAR), np.float32) / 255.0
    band = (dist >= P["hole_extra"] + G["band"][0]) & (dist <= P["hole_extra"] + G["band"][1]) & (amask < 0.02)
    inner = (dist >= P["hole_extra"] + 6) & (dist <= P["hole_extra"] + 6 + G["near"]) & (amask < 0.02)
    strip = (dist >= 2) & (dist <= P["hole_extra"] - 2)
    out = {"texture": None, "pale": None, "dist_px": None}
    if band.sum() > 200:
        hp = g - lowpass
        out["texture"] = float(np.sqrt(np.mean(hp[band] ** 2)))
    if inner.sum() > 100 and strip.sum() > 100:
        pl = np.asarray(plate.resize(dist.shape[::-1], Image.BOX), np.float32)
        ph = np.asarray(rgb.resize(dist.shape[::-1], Image.BOX), np.float32)
        lum = lambda a: a @ np.array([0.299, 0.587, 0.114], np.float32)
        pales, gaps = [], []
        for s in range(G["sectors"]):                                                              # wedge by wedge, so a shadow on one side cannot hide in the average
            a_, b_ = strip & (sec == s), inner & (sec == s)
            if a_.sum() >= 40 and b_.sum() >= 40:
                pales.append(float(lum(pl[a_]).mean() - lum(ph[b_]).mean()))                        # the fill brighter (+) or darker (-) than the table beside it
                gaps.append(float(np.abs(pl[a_].mean(0) - ph[b_].mean(0)).max()))                   # the largest colour channel gap
        if pales:
            out["pale"] = max(pales, key=abs)
            out["dist_px"] = max(gaps)
    return out


def verdict(m, ell, c=None):
    """(layers_ok, why, turn_ok, why) from the numbers: layers need a plain table around the plate and a fill with no pale ring, a turn needs a plate seen from above."""
    G = cfg(c)["gate"]
    lay, lwhy = True, ""
    if m["texture"] is None or m["pale"] is None:
        lay, lwhy = False, "no_table_to_measure"
    elif m["texture"] > G["max_texture"]:
        lay, lwhy = False, "busy_background"
    elif abs(m["pale"]) > G["max_pale"] or m["dist_px"] > G["max_colour_gap"]:
        lay, lwhy = False, "pale_ring"
    top, twhy = (True, "") if aspect(ell) >= cfg(c)["turn"]["min_aspect"] else (False, "not_top_down")
    return lay, lwhy, top, twhy


# ---------- what a photo gets, once ----------
def _key(rgb, alpha, c):
    h = hashlib.sha1()
    h.update(np.asarray(rgb.resize((256, 256 * rgb.height // rgb.width), Image.BOX)).tobytes())
    h.update(rgb.size.__repr__().encode())
    h.update(np.asarray(alpha.resize((128, 128 * alpha.height // alpha.width), Image.BOX)).tobytes())
    h.update(json.dumps(cfg(c)["plate"], sort_keys=True).encode())
    return h.hexdigest()[:24]


def assess(photo, c=None):
    """The depth data of a Photo that has a cut-out (photo.matte_pil), made once per picture and kept (on the photo, in memory by content, and in the cache folder if one is set):
    {"ell", "aspect", "plate" (PIL RGB), "metrics", "layers": (ok, why), "turn": (ok, why)}; None if the photo has no cut-out or no dish could be found."""
    m = getattr(photo, "matte_pil", None)
    if m is None:
        return None
    got = getattr(photo, "_depth", None)
    if got is not None and got[0] is m:
        return got[1]
    rgb = photo.pil.convert("RGB")
    alpha = m.getchannel("A")
    key = _key(rgb, alpha, c)
    res = _MEMO.get(key)
    if res is None:
        folder = os.environ.get(CACHE_ENV)
        if folder:
            res = _load(folder, key, rgb)
        if res is None:
            ell = plate_ellipse(alpha, c)
            if ell is None:
                res = {"ell": None}
            else:
                plate = make_plate(rgb, ell, c)
                met = metrics(rgb, plate, ell, alpha, c)
                lo, lw, to, tw = verdict(met, ell, c)
                res = {"ell": ell, "aspect": aspect(ell), "plate": plate, "metrics": met, "layers": (lo, lw), "turn": (to, tw)}
                if folder:
                    _save(folder, key, res)
        _MEMO[key] = res
    photo._depth = (m, res if res.get("ell") else None)
    return photo._depth[1]


def _save(folder, key, res):
    try:
        os.makedirs(folder, exist_ok=True)
        res["plate"].save(os.path.join(folder, key + ".png"))
        with open(os.path.join(folder, key + ".json"), "w", encoding="utf-8") as f:
            json.dump({"ell": res["ell"], "metrics": res["metrics"], "layers": res["layers"], "turn": res["turn"]}, f)
    except OSError:
        pass


def _load(folder, key, rgb):
    try:
        with open(os.path.join(folder, key + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        plate = Image.open(os.path.join(folder, key + ".png")).convert("RGB")
        if plate.size != rgb.size:
            return None
        return {"ell": tuple(d["ell"]), "aspect": aspect(d["ell"]), "plate": plate, "metrics": d["metrics"], "layers": tuple(d["layers"]), "turn": tuple(d["turn"])}
    except (OSError, ValueError, KeyError):
        return None


# ---------- the motion ----------
def smooth(u):
    u = min(max(u, 0.0), 1.0)
    return u * u * (3 - 2 * u)


def turn_angle(t, e, c=None):
    """The turn's angle (radians) at t for an event {"t0", "t1", "deg", "dir"}: a smoothstep from 0 to deg over the event (it stays at deg after)."""
    T = cfg(c)["turn"]
    deg = min(float(e.get("deg", T["deg"])), T["max_deg"])
    return math.radians(deg) * e.get("dir", 1) * smooth((t - e["t0"]) / max(e["t1"] - e["t0"], 1e-6))


def turn_matrix(ell, th):
    """The turn of the plate by `th` in the table plane as a 2x2 matrix in photo pixels about the plate's centre: the ellipse is made a circle, turned, and made an ellipse again
    (R(phi) S R(th) S^-1 R(-phi)), so a tilted round plate turns like a plate and its rim stays on the ellipse."""
    cx, cy, a, b, phi = ell
    R = lambda x: np.array([[math.cos(x), -math.sin(x)], [math.sin(x), math.cos(x)]])
    S = np.diag([a, b])
    return R(phi) @ S @ R(th) @ np.linalg.inv(S) @ R(-phi)


def lag_at(t, e, c=None):
    """How far behind the dish the table is at t for a "layers" event: 0 until it starts, then a smoothstep up to `lag` over the event's length, and it stays."""
    L = cfg(c)["layers"]
    return float(e.get("lag", L["lag"])) * smooth((t - e["t0"]) / max(e["t1"] - e["t0"], 1e-6))


def lagged(M_dish, M_frozen, lag):
    """The table's matrix (photo -> screen, 3x3) when it follows the camera a share `lag` behind: at every screen point it shows the photo point between the one the dish's camera
    sees and the one the camera saw when the move started (so it can never show past the photo, and with lag 0 it is the dish's own)."""
    if lag <= 1e-9:
        return M_dish
    Ia, Ib = np.linalg.inv(M_dish), np.linalg.inv(M_frozen)
    return np.linalg.inv((1 - lag) * Ia + lag * Ib)
