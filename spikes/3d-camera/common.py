"""Shared bits of the 3D-camera spike (nothing here touches the engine: the engine is only imported, read-only, by step1_masks.py)."""
import os, time, json
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
ROOT = HERE.parents[1]
JOB = ROOT / "render-service/data/service/jobs/20261105-221939-b684fc/input"
MEDIA = ROOT / "render-service/data/media/3d4b1626-5c86-4913-802f-79e640b92ebf"
IMAGES = {   # name -> photo of the last order (job 20261105-221939-b684fc) and Hassan's own shop photo
    "scene": JOB / "0/scene-6a765bb0-g2-1-w1088.jpg",
    "side": JOB / "1/angle-6a765bb0-g2-side-w1088.jpg",
    "top": JOB / "2/angle-6a765bb0-g2-top-w1088.jpg",
    "shop": MEDIA / "AQADPiBrG4QlSEt-.jpg",
}
MODEL = Path.home() / ".cache/depth-spike/model.onnx"
W, H, FPS = 1080, 1920, 30


def timed(fn, *a, **k):
    t = time.perf_counter()
    r = fn(*a, **k)
    return r, time.perf_counter() - t


def write_json(name, obj):
    (OUT / name).write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf8")


def read_json(name):
    p = OUT / name
    return json.loads(p.read_text(encoding="utf8")) if p.is_file() else {}
