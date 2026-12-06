"""The four renderers of the spike, all CPU (numpy + OpenCV), 1080x1920, 30 fps, 3 s clips.
   today : the engine's kind of move: a 2D crop (zoom + focus) of the flat photo
   A1    : the dish cut-out and a clean background plate are two rigid layers, each moved at its own depth
   A2    : per-pixel depth displacement (the dish layer gets a little relief, the background its ramp), dish and plate still two layers
   B     : turntable: the dish cut-out turns in the table plane (ellipse-corrected) over a plate that stays put, with a soft shadow
   The depth only sets how far each layer moves: r = (depth - plate depth) / (plate depth - table depth next to the plate), so -1 is the table at the dish's edge,
   0 the plate, > 0 the chicken."""
import numpy as np, cv2, time
import common

W, H, FPS = common.W, common.H, common.FPS
CX, CY = W / 2, H / 2
NF = 90                                    # 3 s
PUSH_ZOOM = 0.234                          # the engine's scene-0 path (lin, zoom 1 -> 1.3008 in 3.85 s) cut at 3 s: 1.234, focus y 960 -> 813.5
GLIDE_ZOOM, GLIDE_PAN = 1.18, 75           # a sideways pan that today's 2D camera does, +-75 px at zoom 1.18 (the most the frame allows without leaving the photo)
GLIDE_A = 36                               # the parallax: the table at the dish's edge slides this far (px) against the dish, each way
PUSH_ZETA = 0.35                           # the table grows this fraction slower than the dish during the push
RELIEF = 0.30                              # how much of the chicken/rice relief A2 uses
RIM_PAD = 12                               # px added to the smallest ellipse around the cut-out mask: the metal rim the mask leaves out
HOLE_EXTRA = 26                            # px of table around the plate that the background plate also fills (the plate's edge, its contact shadow)
DELTA = 0.15                              # nominal depth step: plate over table, in the model's 0..1 units
BG_MU = 0.15                               # how much of the table's depth ramp A2 uses
sm = lambda t: t * t * (3 - 2 * t)


def load(name):
    rgb = cv2.cvtColor(cv2.imread(str(common.IMAGES[name])), cv2.COLOR_BGR2RGB)
    alpha = cv2.imread(str(common.OUT / "masks" / f"{name}.png"), 0).astype(np.float32) / 255
    depth = cv2.imread(str(common.OUT / "depth" / f"{name}-w518.png"), cv2.IMREAD_UNCHANGED).astype(np.float32) / 65535
    if rgb.shape[:2] != (H, W):
        rgb = cv2.resize(rgb, (W, H), interpolation=cv2.INTER_LANCZOS4)
        alpha = cv2.resize(alpha, (W, H), interpolation=cv2.INTER_LINEAR)
        depth = cv2.resize(depth, (W, H), interpolation=cv2.INTER_LINEAR)
    return rgb, alpha, depth


def clean_plate(rgb, footprint, s=4):
    """The table without the dish: the dish's footprint (the plate's ellipse plus a margin) filled by a cheap inpaint at 1/4 size."""
    hole = (footprint > 0.02).astype(np.uint8)
    small = cv2.resize(rgb, (W // s, H // s), interpolation=cv2.INTER_AREA)
    ms = cv2.dilate(cv2.resize(hole, (W // s, H // s), interpolation=cv2.INTER_NEAREST), np.ones((3, 3), np.uint8))
    filled = cv2.inpaint(small, ms, 6, cv2.INPAINT_TELEA)
    up = cv2.resize(filled, (W, H), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    m = cv2.GaussianBlur(hole.astype(np.float32), (0, 0), 5)[..., None]
    return np.clip(rgb * (1 - m) + up * m, 0, 255).astype(np.uint8)


def ring_stats(depth, alpha):
    """The depth step at the dish's edge: thin bands just inside and just outside the cut-out edge see the same part of the table's ramp, so their difference is the dish standing on the table."""
    solid = (alpha > 0.5).astype(np.uint8)
    k = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    band_in = cv2.erode(solid, k(4)).astype(bool) & ~cv2.erode(solid, k(16)).astype(bool)
    band_out = cv2.dilate(solid, k(20)).astype(bool) & ~cv2.dilate(solid, k(8)).astype(bool)
    return float(np.median(depth[band_in])), float(np.median(depth[band_out]))


def table_plane(depth, alpha):
    """The table's depth without the dish: a quadratic surface fitted outside the dish."""
    out = cv2.dilate((alpha > 0.02).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (81, 81))) == 0
    ys, xs = np.nonzero(out[::8, ::8])
    ys, xs = ys * 8, xs * 8
    X, Y = xs / W - .5, ys / H - .5
    A = np.stack([np.ones_like(X), X, Y, X * X, X * Y, Y * Y], 1)
    coef, *_ = np.linalg.lstsq(A, depth[ys, xs], rcond=None)
    gx, gy = np.meshgrid(np.arange(W) / W - .5, np.arange(H) / H - .5)
    return (coef[0] + coef[1] * gx + coef[2] * gy + coef[3] * gx * gx + coef[4] * gx * gy + coef[5] * gy * gy).astype(np.float32)


def dish_depth(depth, alpha, sigma=3):
    """The dish's depth without the edge: only the solid core counts; the edge pixels take their depth from it (the cut-out mask cleans the depth edge)."""
    solid = (alpha > 0.5).astype(np.uint8)
    core = cv2.erode(solid, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (29, 29))).astype(np.float32)
    num = cv2.GaussianBlur(depth * core, (0, 0), 14)
    den = cv2.GaussianBlur(core, (0, 0), 14)
    ext = num / np.maximum(den, 1e-4)
    out = np.where(core > 0, depth, ext)
    return cv2.GaussianBlur(out, (0, 0), sigma).astype(np.float32)


def contact_shadow(alpha, dx=-6, dy=10, sigma=7, opacity=0.22):
    return cv2.GaussianBlur(np.roll(np.roll(alpha, dy, 0), dx, 1), (0, 0), sigma) * opacity


def plate_ellipse(alpha):
    """The plate as an ellipse: the smallest ellipse that holds the cut-out mask (Khachiyan), grown by RIM_PAD px. The mask alone cuts through the metal rim
    (a silver rim on a white table), which would leave half the rim behind in the background plate; the ellipse takes the whole plate."""
    cs, _ = cv2.findContours((alpha > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    pts = cv2.convexHull(max(cs, key=cv2.contourArea))[:, 0, :].astype(np.float64)
    N = len(pts)
    Q = np.vstack([pts.T, np.ones(N)])
    u = np.ones(N) / N
    for _ in range(500):
        X = Q @ np.diag(u) @ Q.T
        M = np.einsum("ij,ji->i", Q.T @ np.linalg.inv(X), Q)
        j = int(np.argmax(M))
        step = (M[j] - 3) / (3 * (M[j] - 1))
        nu = (1 - step) * u; nu[j] += step
        done = np.linalg.norm(nu - u) < 1e-5
        u = nu
        if done: break
    c = pts.T @ u
    A = np.linalg.inv(pts.T @ np.diag(u) @ pts - np.outer(c, c)) / 2
    U, s, _ = np.linalg.svd(A)
    ax = 1 / np.sqrt(s)
    return float(c[0]), float(c[1]), float(ax[0]) + RIM_PAD, float(ax[1]) + RIM_PAD, float(np.arctan2(U[1, 0], U[0, 0]))


def ellipse_alpha(ell, extra=0, feather=1.0):
    cx, cy, a, b, phi = ell
    m = np.zeros((H, W), np.uint8)
    cv2.ellipse(m, (int(round(cx)), int(round(cy))), (int(round(a + extra)), int(round(b + extra))), np.degrees(phi), 0, 360, 255, -1, cv2.LINE_AA)
    m = m.astype(np.float32) / 255
    return cv2.GaussianBlur(m, (0, 0), feather) if feather else m


class Prep:
    """Everything that is done once per photo (and timed): mask + depth are read, the rest is computed here."""
    def __init__(self, name):
        self.name = name
        self.rgb, self.mask, self.depth = load(name)
        T = {}
        t = time.perf_counter()
        self.ell = plate_ellipse(self.mask)
        self.alpha = np.maximum(ellipse_alpha(self.ell), self.mask)         # the dish layer's silhouette: the whole plate
        T["plate_ellipse_s"] = time.perf_counter() - t
        t = time.perf_counter(); self.plate = clean_plate(self.rgb, ellipse_alpha(self.ell, extra=HOLE_EXTRA, feather=0)); T["inpaint_plate_s"] = time.perf_counter() - t
        self.c_dish = (self.ell[0], self.ell[1])
        t = time.perf_counter()
        self.d_plate, self.d_ring = ring_stats(self.depth, self.alpha)
        self.edge_step = self.d_plate - self.d_ring                  # what the model says the dish stands above the table by: about 0 or negative, so it is not used
        self.delta = DELTA                                           # a fixed nominal step (the model's depth is relative, 0..1 per photo)
        ddish = dish_depth(self.depth, self.alpha)
        tplane = table_plane(self.depth, self.alpha)
        self.r_F = np.clip(RELIEF * (ddish - self.d_plate) / self.delta, -0.5, 1.2).astype(np.float32)            # relief inside the dish layer, 0 = the plate
        self.r_B = (-1 + BG_MU * (tplane - tplane[int(self.c_dish[1]), int(self.c_dish[0])]) / self.delta).astype(np.float32)                         # the table's ramp, -1 = the table at the dish's edge
        T["depth_fields_s"] = time.perf_counter() - t
        t = time.perf_counter()
        a = self.alpha[..., None]
        sh = contact_shadow(self.alpha)
        self.F = np.dstack([self.rgb.astype(np.float32) * a, (self.alpha + sh * (1 - self.alpha)) * 255]).clip(0, 255).astype(np.uint8)      # premultiplied RGBA with its shadow
        self.F_ns = np.dstack([self.rgb.astype(np.float32) * a, self.alpha * 255]).clip(0, 255).astype(np.uint8)                               # the dish alone (turntable)
        self.plate_sh = (self.plate.astype(np.float32) * (1 - contact_shadow(self.alpha, 0, 8, 9, 0.30)[..., None])).clip(0, 255).astype(np.uint8)   # the plate with a static soft shadow
        T["layers_s"] = time.perf_counter() - t
        self.prep_s = T
        self.oy, self.ox = np.mgrid[0:H, 0:W].astype(np.float32)


def cam(kind, t):
    if kind == "push":
        return 1 + PUSH_ZOOM * t, (CX, CY - 146.6 * t)
    s = sm(t)
    return GLIDE_ZOOM, (CX + GLIDE_PAN - 2 * GLIDE_PAN * s, CY)


def o2q(Z, f):
    return np.array([[1 / Z, 0, f[0] - CX / Z], [0, 1 / Z, f[1] - CY / Z]], np.float32)


def _warp(img, M, border=cv2.BORDER_REFLECT_101, flags=cv2.INTER_LINEAR):
    return cv2.warpAffine(img, M, (W, H), flags=flags | cv2.WARP_INVERSE_MAP, borderMode=border)


def _comp(F, B):
    a = F[..., 3:4].astype(np.float32) / 255
    return np.clip(F[..., :3] + B.astype(np.float32) * (1 - a), 0, 255).astype(np.uint8)


def frame_today(P, kind, t):
    Z, f = cam(kind, t)
    return _warp(P.rgb, o2q(Z, f))


def _layer_params(P, kind, t):
    """Rigid per-layer forward offsets of A1: (scale, shift) of the dish and of the table, both about the dish centre."""
    if kind == "push":
        return (1.0, (0, 0)), (1 - PUSH_ZETA * PUSH_ZOOM * t, (0, 0))
    x = 1 - 2 * sm(t)
    return (1.0, (0, 0)), (1.0, (GLIDE_A * x, 0))


def frame_A1(P, kind, t):
    Z, f = cam(kind, t)
    Mq = np.vstack([o2q(Z, f), [0, 0, 1]]).astype(np.float64)
    out = []
    for (s, (dx, dy)), layer, border in zip(_layer_params(P, kind, t), (P.F, P.plate), (cv2.BORDER_CONSTANT, cv2.BORDER_REFLECT_101)):
        cx, cy = P.c_dish
        # src = c + (q - c - d) / s
        Ml = np.array([[1 / s, 0, cx - (cx + dx) / s], [0, 1 / s, cy - (cy + dy) / s], [0, 0, 1]], np.float64)
        out.append(_warp(layer, (Ml @ Mq)[:2].astype(np.float32), border))
    return _comp(out[0], out[1])


def _disp(P, kind, t, r_field, Z, f):
    """src maps of one layer: q = camera(o), src = q - D(q) where D is the layer's depth displacement."""
    M = o2q(Z, f)
    qx = P.ox * M[0, 0] + M[0, 2]
    qy = P.oy * M[1, 1] + M[1, 2]
    r = _warp(r_field, M, cv2.BORDER_REPLICATE)
    if kind == "push":
        k = PUSH_ZETA * PUSH_ZOOM * t
        dx, dy = (qx - P.c_dish[0]) * k * r, (qy - P.c_dish[1]) * k * r
    else:
        dx, dy = GLIDE_A * (1 - 2 * sm(t)) * (-r), 0 * r
    return (qx - dx).astype(np.float32), (qy - dy).astype(np.float32)


def frame_A2(P, kind, t):
    Z, f = cam(kind, t)
    mx, my = _disp(P, kind, t, P.r_F, Z, f)
    F = cv2.remap(P.F, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    mx, my = _disp(P, kind, t, P.r_B, Z, f)
    B = cv2.remap(P.plate, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
    return _comp(F, B)


TURN_DEG = 36
def frame_B(P, kind, t):
    Z, f = cam(kind, t)
    cx, cy, a, b, phi = P.ell
    th = np.deg2rad(TURN_DEG) * sm(t)
    R = lambda x: np.array([[np.cos(x), -np.sin(x)], [np.sin(x), np.cos(x)]])
    S = np.diag([a, b])
    A_inv = R(phi) @ S @ R(-th) @ np.linalg.inv(S) @ R(-phi)                    # q -> src, about the plate's centre
    c = np.array([cx, cy])
    Ml = np.eye(3); Ml[:2, :2] = A_inv; Ml[:2, 2] = c - A_inv @ c
    Mq = np.vstack([o2q(Z, f), [0, 0, 1]]).astype(np.float64)
    F = _warp(P.F_ns, (Ml @ Mq)[:2].astype(np.float32), cv2.BORDER_CONSTANT)
    B = _warp(P.plate_sh, Mq[:2].astype(np.float32), cv2.BORDER_REFLECT_101)
    return _comp(F, B)


FRAMES = {"today": frame_today, "A1": frame_A1, "A2": frame_A2, "B": frame_B}
