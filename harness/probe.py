"""Find the tray's outer rim in each photo (radial edge scan + robust ellipse fit) and write overlays to look at."""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
A = os.path.join(HERE, "assets")
P = os.path.join(HERE, "probe")


def fit_ellipse(pts):
    """Least-squares conic through points -> (cx, cy, a, b, theta)."""
    x, y = pts[:, 0], pts[:, 1]
    mx, my = x.mean(), y.mean()
    x0, y0 = x - mx, y - my
    s = max(x0.std(), y0.std())
    x0, y0 = x0 / s, y0 / s
    D = np.stack([x0 * x0, x0 * y0, y0 * y0, x0, y0], 1)
    co, *_ = np.linalg.lstsq(D, np.ones(len(x0)), rcond=None)
    Aq, Bq, Cq, Dq, Eq = co
    M = np.array([[Aq, Bq / 2], [Bq / 2, Cq]])
    c = np.linalg.solve(2 * M, -np.array([Dq, Eq]))
    k = 1 + c @ M @ c  # (p-c)^T M (p-c) = k
    w, v = np.linalg.eigh(M / k)
    axes = 1 / np.sqrt(w)
    a, b = axes[0], axes[1]
    th = np.arctan2(v[1, 0], v[0, 0])
    return c[0] * s + mx, c[1] * s + my, a * s, b * s, th


def ell_r(cx, cy, a, b, th, pts):
    d = pts - np.array([cx, cy])
    c, s_ = np.cos(th), np.sin(th)
    u = d[:, 0] * c + d[:, 1] * s_
    v = -d[:, 0] * s_ + d[:, 1] * c
    return np.sqrt((u / a) ** 2 + (v / b) ** 2)


def run(name):
    im = Image.open(os.path.join(A, name + ".jpg")).convert("RGB")
    W, H = im.size
    rgb = np.asarray(im).astype(np.float32) / 255
    mx, mn = rgb.max(2), rgb.min(2)
    sat = (mx - mn) / (mx + 1e-6)
    food = (sat > 0.30) & (rgb[..., 0] > rgb[..., 2] + 0.08)
    ys, xs = np.nonzero(food)
    cx0, cy0 = np.median(xs), np.median(ys)
    lum = np.asarray(im.convert("L").filter(ImageFilter.GaussianBlur(1.6))).astype(np.float32)
    pts = []
    rs = np.arange(250, 640, 0.5)
    for ang in np.linspace(0, 2 * np.pi, 720, endpoint=False):
        px = cx0 + rs * np.cos(ang)
        py = cy0 + rs * np.sin(ang)
        ok = (px >= 1) & (px < W - 2) & (py >= 1) & (py < H - 2)
        if ok.sum() < 50:
            continue
        pxo, pyo, ro = px[ok], py[ok], rs[ok]
        xi, yi = pxo.astype(int), pyo.astype(int)
        fx, fy = pxo - xi, pyo - yi
        v = (lum[yi, xi] * (1 - fx) * (1 - fy) + lum[yi, xi + 1] * fx * (1 - fy)
             + lum[yi + 1, xi] * (1 - fx) * fy + lum[yi + 1, xi + 1] * fx * fy)
        s_here = sat[yi, xi]
        # last radius that still holds food (saturated); the rim edge is beyond it
        idx_food = np.nonzero(s_here > 0.30)[0]
        start = idx_food.max() + 6 if len(idx_food) else 0
        g = np.abs(np.gradient(v))
        g[:start] = 0
        thr = 5.0
        cand = np.nonzero(g > thr)[0]
        if len(cand) == 0:
            continue
        # outermost sharp edge
        j = cand.max()
        # refine to local max
        lo, hi = max(0, j - 6), min(len(g), j + 7)
        j = lo + int(np.argmax(g[lo:hi]))
        pts.append((pxo[j], pyo[j]))
    pts = np.array(pts)
    keep = np.ones(len(pts), bool)
    for _ in range(6):
        e = fit_ellipse(pts[keep])
        r = ell_r(*e, pts)
        res = np.abs(r - 1) * (e[2] + e[3]) / 2
        keep = res < max(2.5, np.percentile(res[keep], 80))
    e = fit_ellipse(pts[keep])
    r = ell_r(*e, pts)
    res = (r - 1) * (e[2] + e[3]) / 2
    print(name, "size", (W, H), "ellipse cx,cy,a,b,theta_deg",
          [round(float(v), 2) for v in e[:4]], round(float(np.degrees(e[4])), 2),
          "kept", int(keep.sum()), "of", len(pts), "rms_in", round(float(np.sqrt((res[keep] ** 2).mean())), 2),
          "max_in", round(float(np.abs(res[keep]).max()), 2))
    ov = im.copy()
    d = ImageDraw.Draw(ov)
    for (x, y), k in zip(pts, keep):
        d.point((x, y), fill=(0, 255, 0) if k else (255, 0, 255))
    cx, cy, a, b, th = e
    t = np.linspace(0, 2 * np.pi, 2000)
    ex = cx + a * np.cos(t) * np.cos(th) - b * np.sin(t) * np.sin(th)
    ey = cy + a * np.cos(t) * np.sin(th) + b * np.sin(t) * np.cos(th)
    d.line(list(zip(ex, ey)) + [(ex[0], ey[0])], fill=(255, 0, 0), width=1)
    ov.save(os.path.join(P, f"ell-{name}.png"))
    # zooms on four rim spots, 3x
    for tag, ang in (("r", 0), ("b", 90), ("l", 180), ("t", 270), ("bl", 135)):
        an = np.radians(ang)
        qx = cx + a * np.cos(an) * np.cos(th) - b * np.sin(an) * np.sin(th)
        qy = cy + a * np.cos(an) * np.sin(th) + b * np.sin(an) * np.cos(th)
        box = (int(qx - 60), int(qy - 60), int(qx + 60), int(qy + 60))
        ov.crop(box).resize((360, 360), Image.NEAREST).save(os.path.join(P, f"rim-{name}-{tag}.png"))
    return dict(cx=float(cx), cy=float(cy), a=float(a), b=float(b), theta=float(th))


if __name__ == "__main__":
    out = {n: run(n) for n in ("top", "scene", "side")}
    json.dump(out, open(os.path.join(P, "ellipses.json"), "w"), indent=1)
