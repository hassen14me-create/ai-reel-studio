"""Step 1 (engine venv, read-only use of studio.cutout): the dish cut-out mask of each photo, full frame, and the seconds it took."""
import sys, time, os
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "render-service/python"))
sys.path.insert(0, str(HERE))
import storyboard  # noqa: F401  (before PIL: keeps raqm / FriBiDi)
os.environ.setdefault("STUDIO_CACHE_DIR", str(HERE / "out/cutout-cache"))
from PIL import Image, ImageOps
import numpy as np
from studio import cutout
import common

S = cutout.settings()
(common.OUT / "masks").mkdir(parents=True, exist_ok=True)
res = {}
for name, p in common.IMAGES.items():
    with Image.open(p) as im0:
        im = ImageOps.exif_transpose(im0).convert("RGB")
    t = time.perf_counter()
    mask = cutout.run_model(im, S)
    t_model = time.perf_counter() - t
    t = time.perf_counter()
    rgba, alpha = cutout.refine(im, mask, S["refine"])
    t_refine = time.perf_counter() - t
    Image.fromarray((alpha * 255 + 0.5).astype(np.uint8)).save(common.OUT / "masks" / (name + ".png"))
    cover = float((alpha > 0.5).mean())
    res[name] = {"size": list(im.size), "model_s": round(t_model, 2), "refine_s": round(t_refine, 2), "dish_area_frac": round(cover, 3)}
    print(name, res[name], flush=True)
common.write_json("masks.json", res)
