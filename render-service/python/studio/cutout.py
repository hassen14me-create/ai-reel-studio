# The cut-out step of the cut-out look: a photo of a dish -> the dish alone (RGBA), or a plain "no" with the reasons.
#   model:   ISNet "general use" (DIS, Apache-2.0; rembg's isnet-general-use.onnx, the file the Node service already uses, sha256-checked) on the CPU
#            through onnxruntime: the photo at 1024 x 1024, divided by its brightest value, minus 0.5; the output min-max scaled to 0-1
#   cache:   the model's mask, by the sha256 of the photo's bytes and the step's version (data/cutout-cache/); the refinement and the gate run
#            again from it every time (they are cheap), so a threshold change needs no new model run
#   refine:  levels (the model's faint haze goes), specks and stray objects dropped, small holes filled, a one pixel erosion and a light feather
#            on the edge, and the edge's colour taken from inside the dish (the table's brown does not rim a plate)
#   gate:    code decides whether the cut-out is good enough to build a video on: how much of the photo it covers, how much of it is half
#            see-through haze, whether the photo's frame cuts it, how many pieces it has, how ragged and how hollow its outline is, and whether
#            it is where the vision step saw the dish. A "no" carries every reason (the director falls back to the photo and says why)
#   never raises for a bad photo or a missing model: {"ok": False, "reasons": [(code, values)]}
import hashlib
import json
import math
import os
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from . import config as cfgmod

_lock = threading.Lock()
_sessions = {}


class CutoutUnavailable(Exception):
    pass


def settings(cfg=None):
    return (cfg or cfgmod.load())["cutout"]


def _cache_dir(S):
    env = os.environ.get("STUDIO_CACHE_DIR")
    if env:
        return Path(env) / "cutout"
    d = Path(S["cache_dir"])
    return d if d.is_absolute() else cfgmod.SERVICE_DIR / d


def model_path(S):
    """The model file: STUDIO_CUTOUT_MODEL, else the one rembg and the Node service keep (~/.rembg/models/...); fetched once, by its hash."""
    env = os.environ.get("STUDIO_CUTOUT_MODEL")
    if env:
        return Path(env)
    M = S["model"]
    f = Path(os.path.expanduser(M["dir"])) / M["file"]
    if f.is_file():
        return f
    f.parent.mkdir(parents=True, exist_ok=True)
    part = f.with_suffix(".part")
    try:
        with urllib.request.urlopen(M["url"], timeout=120) as r, open(part, "wb") as out:
            h = hashlib.sha256()
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                h.update(b)
                out.write(b)
        if h.hexdigest() != M["sha256"]:
            raise CutoutUnavailable("the downloaded model's sha256 is %s, expected %s" % (h.hexdigest(), M["sha256"]))
        os.replace(part, f)
    except (OSError, ValueError) as e:
        raise CutoutUnavailable("the cut-out model is not at %s and could not be fetched: %s" % (f, e))
    finally:
        if part.exists():
            part.unlink()
    return f


def _session(S):
    key = os.environ.get("STUDIO_CUTOUT_MODEL") or "default"
    with _lock:
        if key not in _sessions:
            try:
                import onnxruntime as ort
            except ImportError as e:
                raise CutoutUnavailable("onnxruntime is not installed (%s)" % e)
            so = ort.SessionOptions()
            so.intra_op_num_threads = S["model"]["threads"]
            so.enable_cpu_mem_arena = False
            so.enable_mem_pattern = False
            so.log_severity_level = 3
            _sessions[key] = ort.InferenceSession(str(model_path(S)), so, providers=["CPUExecutionProvider"])
        return _sessions[key]


def run_model(im, S):
    """The model's mask for an RGB image: a float array 0-1 of the image's size."""
    side = S["model"]["side"]
    sess = _session(S)
    a = np.asarray(im.resize((side, side), Image.LANCZOS), np.float32)
    x = (a / max(float(a.max()), 1.0) - 0.5).transpose(2, 0, 1)[None].astype(np.float32)
    o = sess.run(None, {sess.get_inputs()[0].name: x})[0]
    p = o.reshape(o.shape[-2], o.shape[-1]).astype(np.float32)
    lo, hi = float(p.min()), float(p.max())
    p = (p - lo) / ((hi - lo) or 1.0)
    return np.asarray(Image.fromarray((p * 255).astype(np.uint8)).resize(im.size, Image.LANCZOS), np.float32) / 255.0


# ---------- shapes at a small scale ----------
def _small(a, side):
    """The mask as a bool array on a grid whose long side is `side`."""
    h, w = a.shape
    k = side / max(h, w)
    im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8)).resize((max(1, round(w * k)), max(1, round(h * k))), Image.BILINEAR)
    return np.asarray(im, np.float32) / 255.0


def components(b):
    """Connected pieces (4-neighbours) of a bool array: (labels (0 = background), [areas])."""
    h, w = b.shape
    lab = np.zeros((h, w), np.int32)
    areas = []
    for y0 in range(h):
        for x0 in range(w):
            if b[y0, x0] and not lab[y0, x0]:
                k = len(areas) + 1
                lab[y0, x0] = k
                stack, n = [(y0, x0)], 0
                while stack:
                    y, x = stack.pop()
                    n += 1
                    for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                        if 0 <= yy < h and 0 <= xx < w and b[yy, xx] and not lab[yy, xx]:
                            lab[yy, xx] = k
                            stack.append((yy, xx))
                areas.append(n)
    return lab, areas


def _hull_area(pts):
    pts = sorted(set(map(tuple, pts)))
    if len(pts) < 3:
        return 0.0

    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h
    hull = half(pts)[:-1] + half(pts[::-1])[:-1]
    return abs(sum(hull[i][0] * hull[(i + 1) % len(hull)][1] - hull[(i + 1) % len(hull)][0] * hull[i][1] for i in range(len(hull)))) / 2


# ---------- refine ----------
def refine(im, mask, R):
    """(RGBA image the size of `im`, alpha as a float array): the model's mask cleaned and the photo with it as its alpha."""
    a = np.clip((mask - R["lo"]) / (R["hi"] - R["lo"]), 0.0, 1.0)
    h, w = a.shape
    sc = max(h, w) / 1024.0
    # pieces: keep the big ones (the dish, its plate, a side dish), drop specks and stray objects; fill small holes
    sm = _small(a, R["grid"]) > 0.5
    lab, areas = components(sm)
    total = max(sum(areas), 1)
    keep = np.zeros(sm.shape, bool)
    for k, n in enumerate(areas, 1):
        if n >= R["min_component_frac"] * total:
            keep |= lab == k
    holes, hareas = components(~keep)
    border = set(np.unique(np.concatenate([holes[0], holes[-1], holes[:, 0], holes[:, -1]])).tolist())
    for k, n in enumerate(hareas, 1):
        if k not in border and n <= R["hole_frac"] * total:
            keep |= holes == k
    k_img = Image.fromarray((keep * 255).astype(np.uint8)).resize((w, h), Image.BILINEAR)
    grown = np.asarray(k_img.filter(ImageFilter.MaxFilter(2 * max(1, round(R["keep_grow_px"] * sc)) + 1)), np.float32) / 255.0
    inside = np.asarray(k_img.filter(ImageFilter.MinFilter(2 * max(1, round(R["keep_grow_px"] * sc)) + 1)), np.float32) / 255.0
    a = a * grown                                               # specks and stray objects are gone
    a = np.where(inside > 0.99, np.maximum(a, 1.0), a)          # what is inside a kept piece (a filled hole too) is solid
    al = Image.fromarray((a * 255 + 0.5).astype(np.uint8))
    if R["erode_px"]:
        al = al.filter(ImageFilter.MinFilter(2 * max(1, round(R["erode_px"] * sc)) + 1))
    if R["feather"]:
        al = al.filter(ImageFilter.GaussianBlur(R["feather"] * sc))
    alpha = np.asarray(al, np.float32) / 255.0
    rgb = np.asarray(im.convert("RGB"), np.float32)
    if R["decontaminate"]:
        inner = np.asarray(al.filter(ImageFilter.MinFilter(2 * max(1, round(3 * sc)) + 1)), np.float32) / 255.0
        inner = (inner > 0.97).astype(np.float32)
        rad = R["decontaminate"] * sc
        num = np.stack([np.asarray(Image.fromarray((rgb[..., c] * inner).astype(np.uint8)).filter(ImageFilter.GaussianBlur(rad)), np.float32) for c in range(3)], -1)
        den = np.asarray(Image.fromarray((inner * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(rad)), np.float32)[..., None] / 255.0
        fill = np.where(den > 0.02, num / np.maximum(den, 0.02), rgb)
        wgt = np.clip(alpha / 0.96, 0.0, 1.0)[..., None] ** 2
        rgb = rgb * wgt + fill * (1 - wgt)
    out = np.dstack([np.clip(rgb, 0, 255), alpha * 255]).astype(np.uint8)
    return Image.fromarray(out, "RGBA"), alpha


# ---------- the gate ----------
def metrics(alpha, vision, G):
    """The numbers the gate judges (all on a grid whose long side is G["grid"]); vision: the vision step's data or None."""
    s = _small(alpha, G["grid"])
    h, w = s.shape
    solid = s > 0.5
    area = int(solid.sum())
    seen = s > 0.06
    m = {"coverage": area / (h * w)}
    m["haze"] = float(((s > 0.12) & (s < 0.88)).sum() / max(int(seen.sum()), 1))
    border = int(solid[0].sum() + solid[-1].sum() + solid[:, 0].sum() + solid[:, -1].sum())
    m["frame_touch"] = border / (2 * (h + w))
    lab, areas = components(solid)
    big = sorted(areas, reverse=True)
    m["pieces"] = sum(1 for n in areas if n >= G["piece_frac"] * max(area, 1))
    m["largest"] = (big[0] / max(area, 1)) if big else 0.0
    if area:
        inner = solid[1:-1, 1:-1]
        edge = solid[1:-1, 1:-1] & ~(solid[:-2, 1:-1] & solid[2:, 1:-1] & solid[1:-1, :-2] & solid[1:-1, 2:])
        ys, xs = np.nonzero(edge)
        per = max(len(ys), 1)
        m["roughness"] = per * per / (4 * math.pi * area) if area > 25 else 99.0
        hull = _hull_area(list(zip(xs.tolist(), ys.tolist())))
        m["solidity"] = area / hull if hull > 0 else 0.0
        yy, xx = np.nonzero(solid)
        m["box"] = [int(xx.min()), int(yy.min()), int(xx.max()) + 1, int(yy.max()) + 1]
        m["box"] = [m["box"][0] / w, m["box"][1] / h, m["box"][2] / w, m["box"][3] / h]
    else:
        m.update(roughness=99.0, solidity=0.0, box=[0, 0, 0, 0])
    m["focus_covered"] = m["focus_inside"] = None
    b = (vision or {}).get("bbox")
    if b and area:
        x0, y0, x1, y1 = (int(b[k] * (w if k[0] == "x" else h)) for k in ("x0", "y0", "x1", "y1"))
        bx = np.zeros_like(solid)
        bx[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
        gx, gy = (x1 - x0) * G["focus"]["grow"], (y1 - y0) * G["focus"]["grow"]
        bg = np.zeros_like(solid)
        bg[max(0, int(y0 - gy)):max(0, int(y1 + gy)), max(0, int(x0 - gx)):max(0, int(x1 + gx))] = True
        m["focus_covered"] = float((solid & bx).sum() / max(int(bx.sum()), 1))
        m["focus_inside"] = float((solid & bg).sum() / area)
    return m


def judge(m, G):
    """[(code, values)]: why the cut-out is not good enough; [] when it is."""
    r = []
    lo, hi = G["coverage"]
    if m["coverage"] < lo:
        r.append(("cutout_too_small", {"percent": round(100 * m["coverage"])}))
    if m["coverage"] > hi:
        r.append(("cutout_too_big", {"percent": round(100 * m["coverage"])}))
    if m["haze"] > G["haze_max"]:
        r.append(("cutout_haze", {"percent": round(100 * m["haze"])}))
    if m["frame_touch"] > G["frame_touch_max"]:
        r.append(("cutout_touches_frame", {"percent": round(100 * m["frame_touch"])}))
    if m["pieces"] > G["pieces_max"] or m["largest"] < G["largest_min"]:
        r.append(("cutout_pieces", {"pieces": m["pieces"]}))
    if m["roughness"] > G["roughness_max"]:
        r.append(("cutout_ragged", {"value": round(m["roughness"], 1)}))
    if m["solidity"] < G["solidity_min"]:
        r.append(("cutout_hollow", {"percent": round(100 * m["solidity"])}))
    F = G["focus"]
    if m["focus_covered"] is not None and (m["focus_covered"] < F["covered_min"] or m["focus_inside"] < F["inside_min"]):
        r.append(("cutout_off_focus", {"covered": round(100 * m["focus_covered"]), "inside": round(100 * m["focus_inside"])}))
    return r


# ---------- the whole step ----------
def _key(path, S):
    with open(path, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    mk = hashlib.sha256(json.dumps(S["model"], sort_keys=True).encode()).hexdigest()[:6]
    return "%s-v%s-%s" % (sha[:24], S["version"], mk)


def cut(path, cfg=None, vision=None, cache=True, out_dir=None):
    """The cut-out of one photo: {"ok", "reasons": [(code, values)], "metrics", "png": Path of the RGBA crop (when ok), "crop": [x0, y0, x1, y1]
    in the upright photo's pixels, "size": [w, h] of the upright photo, "cached", "seconds", "key"}."""
    cfg = cfg or cfgmod.load()
    S = settings(cfg)
    t0 = time.perf_counter()
    base = {"ok": False, "reasons": [], "metrics": None, "png": None, "crop": None, "size": None, "cached": False, "seconds": 0.0, "key": None}
    try:
        with Image.open(path) as im0:
            im = ImageOps.exif_transpose(im0).convert("RGB")
    except (OSError, ValueError) as e:
        return dict(base, reasons=[("cutout_unreadable", {"error": str(e)})])
    base["size"] = list(im.size)
    d = _cache_dir(S)
    key = _key(path, S)
    mf = d / (key + "-mask.png")
    base["key"] = key
    try:
        if cache and mf.is_file():
            mask = np.asarray(Image.open(mf).convert("L"), np.float32) / 255.0
            if mask.shape != (im.height, im.width):
                mask = None
            else:
                base["cached"] = True
        else:
            mask = None
        if mask is None:
            mask = run_model(im, S)
            if cache:
                d.mkdir(parents=True, exist_ok=True)
                tmp = mf.with_suffix(".tmp.png")
                Image.fromarray((mask * 255 + 0.5).astype(np.uint8)).save(tmp)
                os.replace(tmp, mf)
    except CutoutUnavailable as e:
        return dict(base, reasons=[("cutout_unavailable", {"error": str(e)})], seconds=round(time.perf_counter() - t0, 2))
    rgba, alpha = refine(im, mask, S["refine"])
    m = metrics(alpha, vision, S["gate"])
    reasons = judge(m, S["gate"])
    out = dict(base, metrics=m, reasons=reasons, ok=not reasons)
    if out["ok"]:
        ys, xs = np.nonzero(alpha > S["crop"]["alpha_min"])
        pad = round(S["crop"]["margin"] * max(im.size))
        x0, y0 = max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad)
        x1, y1 = min(im.width, int(xs.max()) + 1 + pad), min(im.height, int(ys.max()) + 1 + pad)
        od = Path(out_dir) if out_dir else d
        od.mkdir(parents=True, exist_ok=True)
        png = od / (key + ".png")
        rgba.crop((x0, y0, x1, y1)).save(png)
        out.update(png=png, crop=[x0, y0, x1, y1])
    out["seconds"] = round(time.perf_counter() - t0, 2)
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m studio.cutout", description="cut a photo out and judge the cut-out")
    ap.add_argument("photos", nargs="+")
    ap.add_argument("--out", help="folder for the RGBA crops")
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args(argv)
    for p in a.photos:
        r = cut(p, cache=not a.no_cache, out_dir=a.out)
        m = r["metrics"] or {}
        print("%-28s %s  %.1fs%s" % (os.path.basename(p), "OK  " if r["ok"] else "FAIL", r["seconds"], " (cached mask)" if r["cached"] else ""))
        print("   " + "  ".join("%s=%s" % (k, ("%.3f" % v) if isinstance(v, float) else v) for k, v in m.items() if k != "box"))
        for code, vals in r["reasons"]:
            print("   -", code, vals)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
