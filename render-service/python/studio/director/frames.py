# Frames: the crop windows a multi-shot video is cut from. A frame is one view of one photo (the whole photo, the dish filling the frame,
# a tight view on the focal point, a few details on the dish), each a 9:16 window in the photo's pixels, like the engine's "crop" field
# (storyboard.timeline frame_of: the camera frames the tightest 9:16 view that holds the window). A view that would need more zoom than the
# photo allows (max_upscale) is not used, and the director says so. Text zones are screen rectangles the engine's layout puts text in; a
# shot that has text on it gets the window that leaves the dish out of them (moved up or down, or zoomed out a little), or none.
from storyboard.timeline import SCREEN_H, SCREEN_W

W, H = SCREEN_W, SCREEN_H
INTEREST = {"full": 0.4, "mid": 0.6, "tight": 0.9, "detail": 0.8}


def fitted(geo):
    """(width, height, oy) of the 9:16 photo the engine makes of this one: oy rows are added on top (negative: cut off the top)."""
    w, h = geo["size"]
    eh = round(w * 16 / 9)
    return w, eh, ((eh - h) // 2 if h < eh else -((h - eh) // 2))


def window(geo, z, cx, cy):
    """The integer 9:16 window at zoom z centred on (cx, cy) in the photo's pixels, pushed back inside what the camera can see."""
    w, eh, oy = fitted(geo)
    ww = min(w, max(1, int(w / z)))
    wh = min(eh, round(ww * 16 / 9))
    x0 = int(min(max(cx - ww / 2, 0), w - ww))
    yf = int(min(max(cy + oy - wh / 2, 0), eh - wh))
    return [x0, yf - oy, x0 + ww, yf - oy + wh]


def zoom_of(geo, crop):
    """The zoom the engine gives this crop: timeline.frame_of's rule."""
    return fitted(geo)[0] / max(crop[2] - crop[0], (crop[3] - crop[1]) * 9 / 16)


def centre_of(crop):
    return [(crop[0] + crop[2]) / 2, (crop[1] + crop[3]) / 2]


def subject_screen(geo, crop):
    """The subject's box on the screen when the camera looks through this window: [x0, y0, x1, y1] in screen pixels."""
    k = zoom_of(geo, crop) * W / fitted(geo)[0]
    cx, cy = centre_of(crop)
    x0, y0, x1, y1 = geo["subject"]["box"]
    return [W / 2 + (x0 - cx) * k, H / 2 + (y0 - cy) * k, W / 2 + (x1 - cx) * k, H / 2 + (y1 - cy) * k]


def covered(box, zones, n=10):
    """The share of the part of a screen box that is on the screen which the zones cover (sampled)."""
    x0, y0, x1, y1 = max(box[0], 0), max(box[1], 0), min(box[2], W), min(box[3], H)
    if x1 <= x0 or y1 <= y0 or not zones:
        return 0.0
    hit = 0
    for i in range(n):
        y = y0 + (i + .5) * (y1 - y0) / n
        for j in range(n):
            x = x0 + (j + .5) * (x1 - x0) / n
            if any(z[0] <= x <= z[2] and z[1] <= y <= z[3] for z in zones):
                hit += 1
    return hit / (n * n)


def zone_rects(cfg, kind, hook_style=None, has_line=True):
    """The screen rectangle(s) a text occupies: kind hook (by the hook's style, with or without the line under it), watermark, price, ribbon."""
    Z = cfg["director"]["multi"]["zones"]
    if kind == "hook":
        return [Z["hook" if has_line else "hook_no_line"][hook_style]]
    return [Z[kind]]


def cleared(geo, z, centre, zones, cfg, lateral=False):
    """(crop, share of the subject the zones cover, zoom used) for the window nearest `centre` at zoom z where the zones cover the least of
    the subject: moved up or down (and sideways for a narrow zone), and, when moving is not enough, zoomed out up to 30 %. With no zones
    it is just the window."""
    F = cfg["director"]["multi"]["frames"]
    allow = cfg["director"]["multi"]["zones"]["allow_frac_stage" if geo.get("kind") == "cutout" else "allow_frac"]       # (a stage's empty top has room to move the dish down)
    if not zones:
        c = window(geo, z, *centre)
        return c, 0.0, zoom_of(geo, c)
    w, eh, oy = fitted(geo)
    best = None
    zz = z
    while True:
        base = window(geo, zz, *centre)
        ww, wh = base[2] - base[0], base[3] - base[1]
        steps, lat = F["shift_steps"], (6 if lateral else 0)
        for iy in range(-steps, steps + 1):
            for ix in range(-lat, lat + 1):
                cy = centre[1] + iy * (eh - wh) / (2 * steps) if eh > wh else centre[1]
                cx = centre[0] + ix * (w - ww) / (2 * lat) if lat and w > ww else centre[0]
                c = window(geo, zz, cx, cy)
                cov = covered(subject_screen(geo, c), zones)
                shift = abs(iy) / max(steps, 1) + abs(ix) / max(lat, 1)
                key = (cov > allow, cov if cov > allow else 0.0, shift)       # clear enough first, then the smallest move
                if best is None or key < best[0]:
                    best = (key, c, cov)
        if best[2] <= allow or zz <= max(1.0, 0.7 * z) + 1e-9:
            break
        zz = max(max(1.0, 0.7 * z), zz * 0.92)
    c = best[1]
    return c, best[2], zoom_of(geo, c)


def same_view(a, b, F):
    """Two framings {src, zoom, centre, pw} are the same view for the engine's jump-cut rule (timeline._mix_rules)."""
    return (a["src"] == b["src"] and a["zoom"] <= b["zoom"] * (1 + F["same_zoom"]) and b["zoom"] <= a["zoom"] * (1 + F["same_zoom"])
            and ((a["centre"][0] - b["centre"][0]) ** 2 + (a["centre"][1] - b["centre"][1]) ** 2) ** .5 < F["same_centre"] * a["pw"] / a["zoom"])


def frame_set(geo, cfg, idx, wide_only=False):
    """The views of one prepared photo (geometry.build): [{"id", "name", "photo", "z", "centre", "interest"}], warnings [(code, values)].
    Priority order: full, mid, tight, details; a view the same as an earlier one is left out; one that needs more zoom than the photo
    allows is clipped when that is a small step and dropped, with a warning, when it is not."""
    F = cfg["director"]["multi"]["frames"]
    name = geo["name"]
    w, eh, oy = fitted(geo)
    s = geo["subject"]
    x0, y0, x1, y1 = s["box"]
    bw, bh = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    zlim = geo["zmax"] - F["zoom_margin"]
    fill = F["stage_mid_fill"] if geo.get("kind") == "cutout" else F["mid_fill"]       # a stage's middle view holds the whole dish, edge to edge
    mid_z = min(fill * w / bw, fill * eh / bh)
    wants = [("full", "full", 1.0, [w / 2, eh / 2 - oy]),
             ("mid", "mid", mid_z, [(x0 + x1) / 2, (y0 + y1) / 2]),
             ("tight", "tight", F["tight_zoom"], list(s["focal"]))]
    for k, (ox, oyf) in enumerate(F["detail_offsets"], 1):
        wants.append(("detail_%d" % k, "detail", F["detail_zoom"], [x0 + ox * bw, y0 + oyf * bh]))
    out, warnings = [], []
    if wide_only:
        warnings.append(("director_warn_wide_only", {"photo": name}))
    for fname, kind, z, centre in wants:
        if wide_only and kind in ("tight", "detail"):
            continue
        if kind == "mid" and z < 1.06:
            continue                                                  # the dish already fills the frame: the same as the whole photo
        if z > zlim:
            if zlim >= z * F["soft_clip_ratio"]:
                if z > zlim * F["clip_warn_ratio"]:                  # a few per cent is not worth the owner's attention
                    warnings.append(("director_warn_crop_clipped", {"photo": name, "frame": fname, "need": round(z, 2), "limit": round(zlim, 2)}))
                z = zlim
            else:
                warnings.append(("director_warn_crop_soft", {"photo": name, "frame": fname, "need": round(z, 2), "limit": round(geo["zmax"], 2)}))
                continue
        z = max(z, 1.0)
        crop = window(geo, z, *centre)
        cand = {"src": None, "zoom": zoom_of(geo, crop), "centre": centre_of(crop), "pw": w}
        if any(same_view(cand, {"src": None, "zoom": e["zoom"], "centre": e["centre_c"], "pw": w}, F) for e in out):
            continue
        interest = (F["stage_interest"] if geo.get("kind") == "cutout" else INTEREST)[kind]    # a stage's whole-frame view leaves its top half empty
        out.append({"id": "%d:%s" % (idx, fname), "name": fname, "photo": idx, "z": z, "centre": [round(centre[0], 1), round(centre[1], 1)],
                    "zoom": cand["zoom"], "centre_c": cand["centre"], "interest": interest})
    return out, warnings


def view_widths(geo, style, cfg, wide_only=False, lo=400, hi=6000, step=10):
    """How wide the photo must be to give several views, from frame_set itself: the same picture scaled to other widths (the dish keeps its place
    in it, what changes is the zoom the engine allows, max_upscale / (1080 / width)). {"have": the views it gives now, "two": the narrowest
    width that gives 2 views (None if no width does), "all": the narrowest that gives every view the photo can have, "all_views": how many that is}."""
    from . import geometry
    w0, h0 = geo["size"]
    s = geo["subject"]

    def count(w):
        k = w / w0
        g = dict(geo, size=(w, round(h0 * k)), zmax=geometry.zoom_limits(style, w)[1],
                 subject={"focal": [v * k for v in s["focal"]], "box": [v * k for v in s["box"]], "plate": [v * k for v in s["plate"]]})
        return len(frame_set(g, cfg, 0, wide_only)[0])

    widths = list(range(lo, hi + 1, step))
    counts = [count(w) for w in widths]
    top = max(counts)
    two = next((w for w, n in zip(widths, counts) if n >= 2), None)
    every = next((w for w, n in zip(widths, counts) if n == top), None)
    return {"have": count(w0), "two": two, "all": every, "all_views": top}
