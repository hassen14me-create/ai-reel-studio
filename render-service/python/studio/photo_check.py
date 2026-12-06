# Photo check: is this photo good enough to make a video from? Pure code, no network, no model. One image in, one report out:
#   {"file", "status": "pass" | "warn" | "fail", "summary", "reasons": [{"code", "level", "message", "value", "threshold"}],
#    "metrics": {...}, "crop": {...}}
# Checks: the file (type, size, corrupt or truncated, animated), the resolution, sharpness (Laplacian variance), brightness and
# clipping, and whether a 9:16 reel crop keeps the subject. Every threshold is in config.json ("photo_check"), every message the
# owner reads is in config.json ("messages"). The subject's position here is a pure-code estimate (colour distance from the
# photo's border, edges when that finds nothing); the vision step's bounding box is the better one (check.py compares both).
# Limits: a photo that is sharp in the wrong plane (focus on the table, not the dish) is not caught here, and sensor noise in a
# dark photo can read as sharpness; the vision step's quality issues cover those.
import os
import struct
import warnings
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from . import config as cfgmod

LEVELS = {"info": 0, "warn": 1, "fail": 2}
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs", b"mif1", b"msf1"}
IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"BM")


def _reason(cfg, rs, code, level, value=None, threshold=None, **fmt):
    rs.append({"code": code, "level": level, "message": cfgmod.message(cfg, code, **fmt),
               "value": None if value is None else round(float(value), 4), "threshold": threshold})


def _looks_like_image(head):
    return head.startswith(IMAGE_MAGIC) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")


def _read(path, cfg, rs, m):
    """The photo as an upright RGB image, or None with the reason why not (missing, empty, too big, not an image, a type we do not
    take, corrupt or truncated, animated)."""
    c = cfg["photo_check"]
    p = Path(path)
    if not p.is_file():
        _reason(cfg, rs, "file_missing", "fail")
        return None
    size = p.stat().st_size
    m["file_mb"] = round(size / 2 ** 20, 2)
    if size == 0:
        _reason(cfg, rs, "file_empty", "fail")
        return None
    if size > c["max_file_mb"] * 2 ** 20:
        _reason(cfg, rs, "file_too_big", "fail", m["file_mb"], c["max_file_mb"], size_mb=round(m["file_mb"]), max_mb=c["max_file_mb"])
        return None
    with open(p, "rb") as f:
        head = f.read(16)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            im = Image.open(p)
    except Image.DecompressionBombError:
        _reason(cfg, rs, "too_many_pixels", "fail", None, c["max_megapixels"], megapixels="more than %d" % (Image.MAX_IMAGE_PIXELS * 2 // 10 ** 6))
        return None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, struct.error):
        if head[4:8] == b"ftyp" and head[8:12] in HEIF_BRANDS:
            _reason(cfg, rs, "unsupported_type", "fail", format="HEIC")
        elif _looks_like_image(head):
            _reason(cfg, rs, "corrupt", "fail")
        else:
            _reason(cfg, rs, "not_an_image", "fail")
        return None
    try:
        return _decode(im, cfg, rs, m)
    finally:
        im.close()                                           # the file stays open until then, on every way out


def _decode(im, cfg, rs, m):
    c = cfg["photo_check"]
    fmt = "JPEG" if im.format == "MPO" else im.format       # a phone's JPEG with a second frame (depth, burst) is an MPO
    m["format"] = fmt
    if fmt not in c["allowed_formats"]:
        _reason(cfg, rs, "unsupported_type", "fail", format=fmt)
        return None
    if im.format != "MPO" and getattr(im, "n_frames", 1) > 1:
        _reason(cfg, rs, "animated", "fail")
        return None
    megapixels = im.width * im.height / 1e6
    if megapixels > c["max_megapixels"]:
        _reason(cfg, rs, "too_many_pixels", "fail", megapixels, c["max_megapixels"], megapixels=round(megapixels))
        return None
    try:
        im.load()                                            # decodes everything: a truncated file raises here
    except (OSError, SyntaxError, ValueError, EOFError, struct.error):
        _reason(cfg, rs, "corrupt", "fail")
        return None
    try:
        im = ImageOps.exif_transpose(im)                     # a phone's sideways photo, upright, before any measuring
    except Exception:
        pass
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        white = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(white, im)
    return im.convert("RGB")


def crop_size(w, h, ratio):
    """The biggest crop of the reel's ratio inside w x h: (crop_w, crop_h, axis the crop slides along: "width" or "height")."""
    rw, rh = ratio
    if w * rh >= h * rw:
        return round(h * rw / rh), h, "width"
    return w, round(w * rh / rw), "height"


def _otsu(d, bins=64):
    hist, edges = np.histogram(d, bins=bins)
    p = hist / max(hist.sum(), 1)
    w0 = np.cumsum(p)
    mu = np.cumsum(p * (edges[:-1] + edges[1:]) / 2)
    var = (mu[-1] * w0 - mu) ** 2 / np.maximum(w0 * (1 - w0), 1e-12)
    return edges[int(np.argmax(var)) + 1]


def _subject_mass(img, c):
    """Where the subject is, as a mass map on a small copy of the photo: the pixels that differ from the border's colour (Otsu's
    threshold); the edge energy when that gives no clear subject (nothing, or nearly everything). Returns (mass, method, the small
    RGB copy it looked at)."""
    s = c["subject_side"]
    small = img.copy()
    small.thumbnail((s, s), Image.BILINEAR)
    a = np.asarray(small, np.float32)
    f = max(2, int(min(a.shape[:2]) * c["subject_frame"]))
    border = np.concatenate([a[:f].reshape(-1, 3), a[-f:].reshape(-1, 3), a[f:-f, :f].reshape(-1, 3), a[f:-f, -f:].reshape(-1, 3)])
    d = np.sqrt(((a - np.median(border, axis=0)) ** 2).sum(-1))
    mask = d > _otsu(d)
    if c["subject_min_share"] <= mask.mean() <= c["subject_max_share"]:
        return mask.astype(np.float32), "colour", a
    gy, gx = np.gradient(a.mean(-1))
    return np.hypot(gx, gy), "edges", a


def _best_window(mass, axis, win_frac):
    """The window of win_frac of the photo (along its width or its height) holding the most of the subject: (start fraction, share kept)."""
    profile = mass.sum(axis=0 if axis == "width" else 1)
    n = len(profile)
    win = max(1, min(n, round(win_frac * n)))
    cum = np.concatenate([[0.0], np.cumsum(profile)])
    inside = cum[win:] - cum[:n - win + 1]
    total = cum[-1]
    if total <= 1e-9:
        return (1 - win_frac) / 2, 1.0
    i = int(np.argmax(inside))
    return i / n, float(inside[i] / total)


def box_in_crop(w, h, box, ratio, focal=None):
    """Whether a 9:16 crop, centred on the box (x0, y0, x1, y1, fractions of the photo), keeps it: {"keeps", "focal_inside", "window"}.
    The vision step's bounding box and focal point go through here."""
    cw, ch, axis = crop_size(w, h, ratio)
    lo, hi = (box[0], box[2]) if axis == "width" else (box[1], box[3])
    frac = (cw / w) if axis == "width" else (ch / h)
    start = min(max((lo + hi) / 2 - frac / 2, 0.0), 1 - frac)
    keeps = max(0.0, min(hi, start + frac) - max(lo, start)) / max(hi - lo, 1e-9)
    out = {"axis": axis, "window": [round(start, 4), round(start + frac, 4)], "keeps": round(keeps, 4)}
    if focal is not None:
        v = focal[0] if axis == "width" else focal[1]
        out["focal_inside"] = bool(start <= v <= start + frac)
    return out


def check(path, cfg=None):
    cfg = cfg or cfgmod.load()
    c = cfg["photo_check"]
    rs, m = [], {}
    report = {"file": os.path.basename(str(path)), "status": "pass", "summary": "", "reasons": rs, "metrics": m, "crop": None}
    img = _read(path, cfg, rs, m)
    if img is not None:
        w, h = img.size
        m.update(width=w, height=h, orientation="portrait" if h > w else "landscape" if w > h else "square")

        side = min(w, h)
        if side < c["min_side_fail"]:
            _reason(cfg, rs, "too_small", "fail", side, c["min_side_fail"], width=w, height=h)
        elif side < c["min_side_warn"]:
            _reason(cfg, rs, "small", "warn", side, c["min_side_warn"], width=w, height=h)

        # sharpness: Laplacian variance per tile of a copy at a fixed size; the sharpest tiles decide, so a sharp dish on a plain
        # or blurred background is not called blurry
        work = img.copy()
        work.thumbnail((c["blur_side"], c["blur_side"]), Image.LANCZOS)
        rgb = np.asarray(work, np.float32)
        luma = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
        lap = luma[:-2, 1:-1] + luma[2:, 1:-1] + luma[1:-1, :-2] + luma[1:-1, 2:] - 4 * luma[1:-1, 1:-1]
        n = c["blur_tiles"]
        th, tw = lap.shape[0] // n, lap.shape[1] // n
        tiles = lap[:th * n, :tw * n].reshape(n, th, n, tw).var(axis=(1, 3))
        blur = float(np.percentile(tiles, c["blur_percentile"]))
        m["blur_score"] = round(blur, 2)
        m["blur_global"] = round(float(lap.var()), 2)
        if blur < c["blur_fail"]:
            _reason(cfg, rs, "blurry", "fail", blur, c["blur_fail"])
        elif blur < c["blur_warn"]:
            _reason(cfg, rs, "soft", "warn", blur, c["blur_warn"])

        # brightness: dark or washed out means the whole picture is, even its brightest (or darkest) parts
        mean = float(luma.mean())
        lo, hi = (float(v) for v in np.percentile(luma, [c["edge_percentile"], 100 - c["edge_percentile"]]))
        m.update(luma_mean=round(mean, 1), luma_lo=round(lo, 1), luma_hi=round(hi, 1))
        if hi < c["dark_hi_max"] and mean < c["dark_mean_fail"]:
            _reason(cfg, rs, "too_dark", "fail", mean, c["dark_mean_fail"])
        elif hi < c["dark_hi_max"] and mean < c["dark_mean_warn"]:
            _reason(cfg, rs, "dark", "warn", mean, c["dark_mean_warn"])
        if lo > c["bright_lo_min"] and mean > c["bright_mean_fail"]:
            _reason(cfg, rs, "too_bright", "fail", mean, c["bright_mean_fail"])
        elif lo > c["bright_lo_min"] and mean > c["bright_mean_warn"]:
            _reason(cfg, rs, "bright", "warn", mean, c["bright_mean_warn"])

        # clipping, measured on the subject (the pixels unlike the photo's border), so a plain white or black background, which is
        # how a product is best photographed, is not clipping; the middle of the photo stands in when no subject was found
        mass, method, small = _subject_mass(img, c)
        sl = small @ np.array([0.299, 0.587, 0.114], np.float32)
        if method == "colour":
            region = sl[mass > 0]
        else:
            sh, sw = sl.shape
            mh, mw = int(sh * (1 - c["centre_share"]) / 2), int(sw * (1 - c["centre_share"]) / 2)
            region = sl[mh:sh - mh, mw:sw - mw]
        shadow, highlight = float((region <= c["shadow_level"]).mean()), float((region >= c["highlight_level"]).mean())
        m.update(shadow_clip=round(shadow, 4), highlight_clip=round(highlight, 4))
        if shadow > c["shadow_clip_fail"]:
            _reason(cfg, rs, "shadow_clip_fail", "fail", shadow, c["shadow_clip_fail"])
        elif shadow > c["shadow_clip_warn"]:
            _reason(cfg, rs, "shadow_clip", "warn", shadow, c["shadow_clip_warn"])
        if highlight > c["highlight_clip_fail"]:
            _reason(cfg, rs, "highlight_clip_fail", "fail", highlight, c["highlight_clip_fail"])
        elif highlight > c["highlight_clip_warn"]:
            _reason(cfg, rs, "highlight_clip", "warn", highlight, c["highlight_clip_warn"])

        # the 9:16 reel crop: its size in the photo's own pixels, and how much of the subject the best window keeps
        cw, ch, axis = crop_size(w, h, c["crop_ratio"])
        if cw < c["crop_min_width_fail"]:
            _reason(cfg, rs, "crop_too_small", "fail", cw, c["crop_min_width_fail"], crop_width=cw, crop_height=ch)
        elif cw < c["crop_min_width_warn"]:
            _reason(cfg, rs, "crop_small", "warn", cw, c["crop_min_width_warn"], crop_width=cw, crop_height=ch)
        frac = (cw / w) if axis == "width" else (ch / h)
        start, kept = _best_window(mass, axis, frac)
        report["crop"] = {"ratio": "%d:%d" % tuple(c["crop_ratio"]), "size": [cw, ch], "axis": axis, "window": [round(start, 4), round(start + frac, 4)],
                          "subject_kept": round(kept, 3), "subject_method": method}
        if method == "edges":
            _reason(cfg, rs, "no_subject", "info")
        if kept < c["crop_keeps_fail"]:
            _reason(cfg, rs, "crop_cuts_subject", "fail", kept, c["crop_keeps_fail"])
        elif kept < c["crop_keeps_warn"]:
            _reason(cfg, rs, "crop_trims_subject", "warn", kept, c["crop_keeps_warn"])
        elif frac < 0.9:
            _reason(cfg, rs, "crop_info", "info", frac, None, kept_pct=round(frac * 100), axis=axis)

    report["status"], report["summary"] = summarize(cfg, rs)
    return report


def crop_only_fail(report, cfg):
    """True when a failed report fails only for reasons about the 9:16 crop (config photo_check.crop_reason_codes). Those reasons come from
    a pure-code crop window the engine does not use (a photo wider than 9:16 is extended with mirrored bands, a taller one is cut to its
    middle), so they are not a reason by themselves to turn a photo away: the director's geometry decides whether the dish is really cut off.
    The report itself is not changed by this; check() reports what it always did."""
    fails = [r["code"] for r in report.get("reasons") or [] if r["level"] == "fail"]
    crop = set(cfg["photo_check"]["crop_reason_codes"])
    return bool(fails) and all(code in crop for code in fails)


def summarize(cfg, reasons):
    """(status, summary) of a list of reasons: the worst level, and the messages of that level (the "looks good" text when there is
    nothing worse than info)."""
    top = max((LEVELS[r["level"]] for r in reasons), default=0)
    shown = [r["message"] for r in reasons if LEVELS[r["level"]] == top and top > 0]
    return ("fail" if top == 2 else "warn" if top == 1 else "pass"), (" ".join(shown) if shown else cfgmod.message(cfg, "ok"))
