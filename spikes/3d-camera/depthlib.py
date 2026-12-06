"""Depth Anything V2 Small (Apache-2.0, ONNX build from onnx-community) on the CPU through onnxruntime, plus the edge-aware upsampling."""
import numpy as np, cv2, onnxruntime as ort
import common

_sess = None


def session():
    global _sess
    if _sess is None:
        so = ort.SessionOptions()
        so.intra_op_num_threads = 0   # all cores
        _sess = ort.InferenceSession(str(common.MODEL), so, providers=["CPUExecutionProvider"])
    return _sess


def run(rgb, width=518):
    """rgb: uint8 HxWx3. Returns inverse depth (larger = nearer) as float32 at the model's resolution, scaled 0..1 per image."""
    h, w = rgb.shape[:2]
    nw = int(round(width / 14) * 14)
    nh = int(round(h * nw / w / 14) * 14)
    x = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    x = x.transpose(2, 0, 1)[None]
    s = session()
    d = s.run(None, {s.get_inputs()[0].name: x})[0][0]
    d = d.astype(np.float32)
    lo, hi = np.percentile(d, 1), np.percentile(d, 99.5)
    return np.clip((d - lo) / max(hi - lo, 1e-6), 0, 1)


def guided(guide_gray, src, r=12, eps=2e-4):
    """He et al. guided filter: src follows the edges of guide_gray (both float32 0..1, same size)."""
    k = (2 * r + 1, 2 * r + 1)
    mean = lambda a: cv2.boxFilter(a, -1, k, normalize=True)
    mi, mp = mean(guide_gray), mean(src)
    cov = mean(guide_gray * src) - mi * mp
    var = mean(guide_gray * guide_gray) - mi * mi
    a = cov / (var + eps)
    b = mp - a * mi
    return mean(a) * guide_gray + mean(b)


def full_res(depth_small, rgb, r=10, eps=1e-4):
    """Upsample to the photo's size and snap it to the photo's edges."""
    h, w = rgb.shape[:2]
    up = cv2.resize(depth_small, (w, h), interpolation=cv2.INTER_CUBIC)
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    return np.clip(guided(g, up.astype(np.float32), r, eps), 0, 1)
