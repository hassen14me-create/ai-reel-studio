# The photo as the engine will see it, and the analysis the engine wants for it (what a hand-written photo.analysis.json is for the
# reference dish): where the subject is, the plain bands used to stretch a photo that is wider than 9:16, the focus points the
# blocks aim the camera at, and the zoom the engine allows for this photo. Everything comes from the vision step's focal point and
# box and the photo check's crop window; no item has a name, because the director writes no text (so no block that prints an item's
# name is used).
#   upright:  the engine does not read EXIF, so a photo a phone saved sideways is turned upright first (a copy in out_dir)
#   zoom:     the engine's rule, zoom <= max_upscale / base with base = 1080 / the photo's width: a photo under about 745 px wide
#             allows no zoom at all, and a narrow one only a little; a smaller photo is refused (or, opt-in, enlarged, and it looks soft)
#   fitting:  a photo at least as tall as 9:16 is cut to its middle (the engine's); a wider one is stretched up and down by mirroring
#             the plain bands above and below the dish (measured here from the rows' detail)
#   focus:    "main" is the camera's centre for close views, a little above the focal point so the dish sits below the hook's text;
#             "plate" is the dish's own centre (overview, end card); "detail_1/2" are two other spots on the dish
import hashlib
import math
import os

import numpy as np
from PIL import Image, ImageOps
from storyboard.timeline import SCREEN_H, SCREEN_W

from .. import config as cfgmod
from .errors import DirectorRefusal
from .plan import zoom_set


def vision_data(item):
    v = (item or {}).get("vision") or {}
    return v.get("data")


def zoom_limits(style, width):
    """The camera's zoom range the engine allows for a photo this wide (timeline.resolve: zmin, min(zmax, max_upscale / base))."""
    lim = style["limits"]
    base = SCREEN_W / width
    return lim["zoom"][0], min(lim["zoom"][1], lim["max_upscale"] / base), base


def min_width(style):
    """The narrowest photo with room for the camera's lowest zoom."""
    lim = style["limits"]
    return math.ceil(SCREEN_W * lim["zoom"][0] / lim["max_upscale"] - 1e-9)


def prepare(path, out_dir, style, cfg, allow_upscale, name):
    """The photo the engine will read: the original when it is upright and wide enough, else a copy in out_dir (turned upright;
    enlarged only when allowed). Returns {"path", "size", "rotated", "upscaled_from"}."""
    D = cfg["director"]
    with Image.open(path) as im0:
        orient = im0.getexif().get(0x0112, 1)
        im = ImageOps.exif_transpose(im0).convert("RGB")
    w, h = im.size
    out = {"path": os.path.abspath(path), "size": (w, h), "rotated": orient not in (None, 1), "upscaled_from": None}
    need = min_width(style)
    if w < need:
        if not (allow_upscale if allow_upscale is not None else D["upscale"]["allow"]):
            raise DirectorRefusal("photo_too_small", cfgmod.message(cfg, "director_photo_too_small", photo=name, width=w, min_width=need),
                                  photo=name, width=w, min_width=need)
        nw = D["upscale"]["width"]
        im = im.resize((nw, round(h * nw / w)), Image.LANCZOS)
        out["upscaled_from"], out["size"] = w, im.size
    if out["rotated"] or out["upscaled_from"]:
        os.makedirs(out_dir, exist_ok=True)
        with open(path, "rb") as fh:
            key = hashlib.sha256(fh.read()).hexdigest()[:10]
        f = os.path.join(out_dir, "%s-%s.jpg" % (os.path.splitext(name)[0], key))
        im.save(f, quality=95)
        out["path"] = f
    return out


def plain_bands(path, size, g):
    """Where the photo is plain at its top and bottom (a table, a wall): rows with little detail, measured from the edge inwards
    against the detail of the photo's middle. Returns {"top": px, "bottom_start": px} in the photo's pixels."""
    with Image.open(path) as im:
        a = ImageOps.exif_transpose(im).convert("L")
    a.thumbnail((g["band_side"], g["band_side"]))
    p = np.asarray(a, np.float32)
    e = (np.abs(np.diff(p, axis=0))[:, :-1] + np.abs(np.diff(p, axis=1))[:-1, :]).mean(axis=1)
    n = len(e)
    thr = g["band_rel"] * float(np.median(e[n // 4:3 * n // 4]))
    top = next((i for i in range(n) if e[i] >= thr), n)
    bot = next((i for i in range(n) if e[n - 1 - i] >= thr), n)
    k = size[1] / (n + 1)
    return {"top": int(top * k * 0.95), "bottom_start": size[1] - int(bot * k * 0.95)}


def build(item, style, cfg, out_dir, allow_upscale=None):
    """The geometry of one photo: {"path", "size", "zmin", "zmax", "base", "needs_extension", "plain", "analysis", "warnings"}.
    item: {"path", "photo_check", "vision"}."""
    g = cfg["director"]["geometry"]
    name = os.path.basename(str(item["path"]))
    v = vision_data(item)
    prep = prepare(item["path"], out_dir, style, cfg, allow_upscale, name)
    w, h = prep["size"]
    warnings = []
    if prep["rotated"]:
        warnings.append(("director_warn_rotated", {"photo": name}))
    if prep["upscaled_from"]:
        warnings.append(("director_warn_upscaled", {"photo": name, "width": prep["upscaled_from"], "new_width": w}))
    zmin, zmax, base = zoom_limits(style, w)
    EH = round(w * 16 / 9)
    needs_ext = h < EH

    # the subject: the model's focal point and box, in the photo's pixels (the box grown to a sensible minimum, and holding the point)
    fx, fy = v["focal_point"]["x"] * w, v["focal_point"]["y"] * h
    b = v["bbox"]
    x0, y0, x1, y1 = b["x0"] * w, b["y0"] * h, b["x1"] * w, b["y1"] * h
    bw, bh = max(x1 - x0, g["min_box_frac"] * w), max(y1 - y0, g["min_box_frac"] * h)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    x0, x1 = max(0.0, cx - bw / 2), min(float(w), cx + bw / 2)
    y0, y1 = max(0.0, cy - bh / 2), min(float(h), cy + bh / 2)
    x0, x1, y0, y1 = min(x0, fx), max(x1, fx), min(y0, fy), max(y1, fy)

    # the photo check's 9:16 window: the camera's view of a wide photo must hold the subject the pure-code estimate found
    crop = (item.get("photo_check") or {}).get("crop") or {}
    lo, hi = 0.0, float(w)
    if crop.get("axis") == "width" and crop.get("window") and crop["window"][1] - crop["window"][0] < 0.995:
        lo, hi = crop["window"][0] * w, crop["window"][1] * w
        if not lo <= fx <= hi:
            fx = min(max(fx, lo), hi)
            warnings.append(("director_warn_crop_window", {"photo": name}))
    # the dish's own centre (overview, end card): between the eye's point and the middle of the box, inside the window
    pcx = min(max((fx + (x0 + x1) / 2) / 2, lo), hi)
    pcy = (fy + (y0 + y1) / 2) / 2
    if not needs_ext and h > EH:                                  # the engine keeps the middle of a tall photo
        top = (h - EH) // 2
        if not top <= fy <= top + EH:
            by0, by1 = b["y0"] * h, b["y1"] * h                   # the vision box itself, not grown: how much of the dish the middle keeps
            kept = max(0.0, min(by1, top + EH) - max(by0, top)) / max(by1 - by0, 1.0)
            if kept < cfg["photo_check"]["crop_keeps_fail"]:      # the focal point and most of the box are cut off: there is nothing to show
                raise DirectorRefusal("dish_cut", cfgmod.message(cfg, "director_dish_cut", photo=name), photo=name, keeps=round(kept, 3))
            warnings.append(("director_warn_cropped", {"photo": name}))   # (a photo wider than 9:16 is never cut like this: it is extended)

    plan = cfg["director"]["plan"]
    drift = style["defaults"]["closeup"]["drift"]

    def lifted(x, y, zoom, screen_y=None):
        """The camera's centre that puts (x, y) at screen_y (default text_clear_y: lower than the middle) on the screen, so the dish
        sits below the hook's and the title's text; the engine clamps the camera at the photo's edge."""
        dy = ((screen_y or g["text_clear_y"]) - SCREEN_H / 2) / (base * max(zoom, 1.0))
        return [round(x, 1), round(min(max(y - dy, 0.0), float(h)), 1)]

    zs = zoom_set(zmin, zmax, drift, plan)
    zc, zd = zs["close"], zs["detail"]
    items = [{"id": "main", "point": [round(fx, 1), round(fy, 1)], "focus": lifted(fx, fy, zc)}]
    for k, (ox, oy) in enumerate(g["detail_offsets"], 1):
        px, py = x0 + ox * (x1 - x0), y0 + oy * (y1 - y0)
        items.append({"id": "detail_%d" % k, "point": [round(px, 1), round(py, 1)], "focus": lifted(px, py, zd)})
    hook_focus = lifted(pcx, pcy, zs["hook"], g["hook_clear_y"])                  # the whole dish, low in the frame, under the hook's text
    analysis = {"about": "made by studio.director from the vision step's focal point and box; no item has a name", "size": [w, h],
                "plate": {"focus": [round(pcx, 1), round(pcy, 1)]}, "items": items}

    plain = None
    if needs_ext:
        pb = plain_bands(prep["path"], (w, h), g)
        small = max(8, round(h * g["band_min_frac"]))
        top_ok = pb["top"] >= h * g["band_min_frac"]
        bot_ok = h - pb["bottom_start"] >= h * g["band_min_frac"]
        analysis["extend"] = {"top_band": [0, min(h // 3, pb["top"] if top_ok else small)],
                              "bottom_start": max(2 * h // 3, pb["bottom_start"] if bot_ok else h - small)}
        plain = {"top": top_ok, "bottom": bot_ok}
        if not (top_ok and bot_ok):
            warnings.append(("director_warn_busy", {"photo": name}))
    return {"path": prep["path"], "name": name, "size": (w, h), "zmin": zmin, "zmax": zmax, "base": base, "needs_extension": needs_ext,
            "plain": plain, "analysis": analysis, "warnings": warnings, "drift": drift, "hook_focus": hook_focus, "rotated": prep["rotated"],
            "upscaled_from": prep["upscaled_from"],
            "subject": {"focal": [round(fx, 1), round(fy, 1)], "box": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                        "plate": [round(pcx, 1), round(pcy, 1)]}}


def build_stage(item, cut, style, cfg, out_dir):
    """The geometry of one photo's cut-out stage (the cut-out look): the same dict as build(), for the 9:16 stage the dish stands on
    (storyboard/stage.py: the dish fitted into the layout box, standing on its bottom edge), in stage pixels. The photo's focal point is
    carried over to the dish, so a tight view still looks at what the vision step saw. "path" is the stage's still (written here once: the
    engine's photo-shaped parts, the end card's blur and the zoom limits read it; the camera draws the layers, never the still)."""
    from storyboard import stage as ST
    name = os.path.basename(str(item["path"]))
    v = vision_data(item)
    c0, c1 = cut["crop"][:2], cut["crop"][2:]
    cw, ch = c1[0] - c0[0], c1[1] - c0[1]
    place = ST.layout((cw, ch))
    pw, ph = place["pw"], place["ph"]
    zmin, zmax, base = zoom_limits(style, pw)
    box = [place["x"], place["y"], place["x"] + cw, place["y"] + ch]
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    w0, h0 = cut["size"]
    fx = min(max(place["x"] + v["focal_point"]["x"] * w0 - c0[0], box[0] + cw * 0.1), box[2] - cw * 0.1)
    fy = min(max(place["y"] + v["focal_point"]["y"] * h0 - c0[1], box[1] + ch * 0.1), box[3] - ch * 0.1)
    analysis = {"about": "the cut-out stage of %s, made by studio.director; no item has a name" % name, "size": [pw, ph],
                "plate": {"focus": [round(cx, 1), round(cy, 1)]}, "items": []}
    still = os.path.join(out_dir, "stage-%s-%dx%d.png" % (cut["key"], pw, ph))
    os.makedirs(out_dir, exist_ok=True)
    if not os.path.isfile(still):
        from PIL import Image
        pack = style["look"]["pack"]
        art = ST.StageArt(Image.open(cut["png"]).convert("RGBA"), place, style["palette"], style.get("pattern"), pack, ST.variants(pack)[0], 1)
        tmp = still + ".tmp.png"
        art.still().save(tmp)
        os.replace(tmp, still)
    return {"kind": "cutout", "path": still, "name": name, "size": (pw, ph), "zmin": zmin, "zmax": zmax, "base": base, "needs_extension": False,
            "plain": None, "analysis": analysis, "warnings": [], "drift": 0, "hook_focus": [round(cx, 1), round(cy, 1)], "rotated": False,
            "upscaled_from": None, "cutout": {"png": str(cut["png"]), "place": place, "key": cut["key"]},
            "subject": {"focal": [round(fx, 1), round(fy, 1)], "box": [round(v_, 1) for v_ in box], "plate": [round(cx, 1), round(cy, 1)]}}
