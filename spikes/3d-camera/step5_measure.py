"""Step 5 (spike venv): numbers for the table: mask quality at the rim, depth step, A2 stretch, reveal widths, per-frame times of every approach on every photo,
and the stills of the combinations that are not in the video (scene glide, side push, the shop photo)."""
import time, numpy as np, cv2
import common, render
from render import W, H

res = {}
for name in ("scene", "side", "top", "shop"):
    P = render.Prep(name)
    r = {"prep_s": {k: round(v, 2) for k, v in P.prep_s.items()}}
    # 1. how far inside the plate's outer edge (the padded ellipse) the raw cut-out mask stops: distance from that edge to the nearest mask pixel, px
    edge = ellipse_edge = render.ellipse_alpha(P.ell, extra=0, feather=0)
    cs, _ = cv2.findContours((edge > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    pts = max(cs, key=cv2.contourArea)[:, 0, :]
    dist = cv2.distanceTransform((P.mask < 0.5).astype(np.uint8), cv2.DIST_L2, 5)
    d = dist[pts[:, 1], pts[:, 0]]
    r["rim_gap_px_median_max"] = [round(float(np.median(d)), 1), round(float(d.max()), 1)]
    r["plate_ellipse_semi_axes_px"] = [round(P.ell[2], 1), round(P.ell[3], 1)]
    # 2. what the depth model says the plate stands above the table by (nominal step used: render.DELTA)
    r["edge_step_depth_units"] = round(P.edge_step, 3)
    # 3. A2: how much the dish layer's own pixels get stretched (the displacement field's gradient inside the dish), worst case over the clip
    inside = P.alpha > 0.9
    for kind in ("glide", "push"):
        worst = 0.0
        for t in (0.0, 0.5, 1.0):
            Z, f = render.cam(kind, t)
            M = render.o2q(Z, f)
            rq = render._warp(P.r_F, M, cv2.BORDER_REPLICATE)
            if kind == "push":
                k = render.PUSH_ZETA * render.PUSH_ZOOM * t
                dx, dy = (P.ox * M[0, 0] + M[0, 2] - P.c_dish[0]) * k * rq, (P.oy * M[1, 1] + M[1, 2] - P.c_dish[1]) * k * rq
            else:
                dx, dy = render.GLIDE_A * (1 - 2 * render.sm(t)) * (-rq), 0 * rq
            gxx = np.gradient(dx, axis=1) * Z; gxy = np.gradient(dx, axis=0) * Z; gyx = np.gradient(dy, axis=1) * Z; gyy = np.gradient(dy, axis=0) * Z   # per screen pixel
            mag = np.sqrt(gxx ** 2 + gxy ** 2 + gyx ** 2 + gyy ** 2)
            worst = max(worst, float(np.percentile(mag[inside], 99.5)))
        r[f"A2_{kind}_stretch_pct_p99.5"] = round(100 * worst, 2)
    # 4. how far the table slides against the dish (px on screen) over the clip: the width of the smooth inpainted strip that gets shown
    rim_r = 0.5 * (P.ell[2] + P.ell[3])
    r["A1_reveal_px_glide_total"] = round(2 * render.GLIDE_A * render.GLIDE_ZOOM)
    r["A1_reveal_px_push_total"] = round(render.PUSH_ZETA * render.PUSH_ZOOM * rim_r * (1 + render.PUSH_ZOOM))
    # 5. per-frame seconds of every approach on this photo (30 frames spread over the clip), the move that suits it
    for ap, kind in (("today", "push"), ("A1", "push"), ("A2", "push"), ("B", "push"), ("A1", "glide"), ("A2", "glide")):
        fn = render.FRAMES[ap]
        ts = []
        for i in range(30):
            t0 = time.perf_counter(); fn(P, kind, i / 29); ts.append(time.perf_counter() - t0)
        r[f"ms_{ap}_{kind}"] = round(1000 * float(np.mean(ts)), 1)
    # 6. stills of the combinations not in the video: first and last frame
    for ap, kind in (("A1", "push"), ("A2", "push"), ("A1", "glide"), ("A2", "glide")) if name != "top" else (("B", "push"),):
        for tt in (0.0, 1.0):
            fr = render.FRAMES[ap](P, kind, tt)
            cv2.imwrite(str(common.OUT / "stills" / f"x-{name}-{kind}-{ap}-{int(tt*100):03d}.jpg"), cv2.cvtColor(fr, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
    res[name] = r
    print(name, r, flush=True)
common.write_json("measure.json", res)
