"""Step 6 (spike venv): how much A2 stretches the food, for the setting in the video (depth snapped to the photo's edges, smoothing sigma 3) and for smoother depth.
   Stretch = the size of the displacement field's gradient at a screen pixel (0.1 = a texture is stretched or squeezed by 10 % there). Worst case over the glide and push."""
import numpy as np, cv2
import common, render

rows = {}
for name in ("scene", "side", "top"):
    P = render.Prep(name)
    inside = P.alpha > 0.9
    # the same photo's raw (bicubic-only) depth, if step2b has made it
    raw_p = common.OUT / "depth" / f"{name}-raw.png"
    variants = {"video: guided depth, sigma 3": (P.depth, 3)}
    if raw_p.is_file():
        raw = cv2.imread(str(raw_p), cv2.IMREAD_UNCHANGED).astype(np.float32) / 65535
        variants["raw depth, sigma 8"] = (raw, 8)
        variants["raw depth, sigma 15"] = (raw, 15)
    variants["guided depth, sigma 15"] = (P.depth, 15)
    for label, (dep, sg) in variants.items():
        dd = render.dish_depth(dep, P.alpha, sg)
        dplate, _ = render.ring_stats(dep, P.alpha)
        rF = np.clip(render.RELIEF * (dd - dplate) / render.DELTA, -0.5, 1.2).astype(np.float32)
        worst = None
        for kind in ("glide", "push"):
            for t in (0.0, 1.0):
                Z, f = render.cam(kind, t)
                M = render.o2q(Z, f)
                rq = render._warp(rF, M, cv2.BORDER_REPLICATE)
                if kind == "push":
                    k = render.PUSH_ZETA * render.PUSH_ZOOM * t
                    dx, dy = (P.ox * M[0, 0] + M[0, 2] - P.c_dish[0]) * k * rq, (P.oy * M[1, 1] + M[1, 2] - P.c_dish[1]) * k * rq
                else:
                    dx, dy = render.GLIDE_A * (1 - 2 * render.sm(t)) * (-rq), 0 * rq
                mag = np.sqrt(sum(g ** 2 for g in (np.gradient(dx, axis=1), np.gradient(dx, axis=0), np.gradient(dy, axis=1), np.gradient(dy, axis=0)))) * Z
                m = mag[inside]
                cur = {"median_pct": 100 * float(np.median(m)), "p99_pct": 100 * float(np.percentile(m, 99)), "over10pct_of_dish_px": 100 * float((m > 0.10).mean()),
                       "over25pct_of_dish_px": 100 * float((m > 0.25).mean()), "relief_shift_px_p99": float(np.percentile(np.abs((dx if kind == "glide" else np.hypot(dx, dy))[inside]), 99))}
                if worst is None or cur["over10pct_of_dish_px"] > worst["over10pct_of_dish_px"]:
                    worst = cur
        rows[f"{name} | {label}"] = {k: round(v, 2) for k, v in worst.items()}
        print(name, "|", label, rows[f"{name} | {label}"], flush=True)
common.write_json("stretch.json", rows)
