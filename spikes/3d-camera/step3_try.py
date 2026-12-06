"""Quick look: prep time, then the first/middle/last frame of every approach for one photo and move, plus per-frame seconds."""
import sys, time, numpy as np, cv2
import common, render

name, kind = sys.argv[1], sys.argv[2]
t = time.perf_counter(); P = render.Prep(name); print("prep total", round(time.perf_counter() - t, 2), {k: round(v, 2) for k, v in P.prep_s.items()})
print("d_plate %.3f d_ring %.3f delta %.3f ellipse %s c_dish %s" % (P.d_plate, P.d_ring, P.delta, [round(float(x), 1) for x in P.ell], [round(x) for x in P.c_dish]))
(common.OUT / "stills").mkdir(exist_ok=True)
for ap in sys.argv[3:]:
    fn = render.FRAMES[ap]
    ts = []
    for tt in (0.0, 0.5, 1.0):
        t0 = time.perf_counter(); fr = fn(P, kind, tt); ts.append(time.perf_counter() - t0)
        cv2.imwrite(str(common.OUT / "stills" / f"{name}-{kind}-{ap}-{int(tt*100):03d}.jpg"), cv2.cvtColor(fr, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 92])
    print(ap, "per frame s", [round(x, 3) for x in ts])
cv2.imwrite(str(common.OUT / "stills" / f"{name}-plate.jpg"), cv2.cvtColor(P.plate, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
