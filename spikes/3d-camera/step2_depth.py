"""Step 2 (spike venv): depth of each photo, seconds per image, and a side-by-side preview to look at."""
import time, numpy as np, cv2
import common, depthlib

res = {}
(common.OUT / "depth").mkdir(parents=True, exist_ok=True)
t = time.perf_counter(); depthlib.session(); load_s = time.perf_counter() - t
res["_model_load_s"] = round(load_s, 2)
# warm-up (first run allocates), not counted
im0 = cv2.cvtColor(cv2.imread(str(common.IMAGES["scene"])), cv2.COLOR_BGR2RGB)
depthlib.run(im0)
for name, p in common.IMAGES.items():
    rgb = cv2.cvtColor(cv2.imread(str(p)), cv2.COLOR_BGR2RGB)
    r = {}
    for width in (518, 770):
        ts = []
        for _ in range(3):
            t = time.perf_counter(); d = depthlib.run(rgb, width); ts.append(time.perf_counter() - t)
        t = time.perf_counter(); full = depthlib.full_res(d, rgb); t_up = time.perf_counter() - t
        r[f"w{width}"] = {"model_s": round(float(np.median(ts)), 2), "upsample_s": round(t_up, 2), "model_shape": list(d.shape)}
        cv2.imwrite(str(common.OUT / "depth" / f"{name}-w{width}.png"), (full * 65535).astype(np.uint16))
        if width == 518:
            vis = cv2.applyColorMap((full * 255).astype(np.uint8), cv2.COLORMAP_TURBO)
            both = np.hstack([cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), vis])
            cv2.imwrite(str(common.OUT / "depth" / f"{name}-preview.jpg"), cv2.resize(both, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 85])
    res[name] = r
    print(name, r, flush=True)
common.write_json("depth.json", res)
