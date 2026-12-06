import io
import os

p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reel.py")
s = io.open(p, encoding="utf-8").read()


def swap(a, b, new):
    global s
    i, j = s.index(a), s.index(b)
    assert i < j, (a, b)
    s = s[:i] + new + s[j:]


def rep(a, new):
    global s
    assert s.count(a) == 1, (s.count(a), a[:70])
    s = s.replace(a, new)


# ---- 1. the empty table: marble taken from other clean parts (no mirror image of itself, no rim left)
swap("    def make_table(self):", "# ---------------------------------------------------------------- text", '''    def marble(self):
        """The table split into its lighting (a smooth surface) and its veins, and where the tray and shadow are."""
        e = self.e
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        sh = dict(e, cx=e["cx"] - 52, cy=e["cy"] + 46)
        hole = (ell_r(e, xx, yy) < 1.17) | (ell_r(sh, xx, yy) < 1.27)
        ok = ~hole
        xs, ys = xx[ok][::37] / self.w, yy[ok][::37] / self.h
        A = np.stack([np.ones_like(xs), xs, ys, xs * xs, xs * ys, ys * ys], 1)
        Af = np.stack([np.ones_like(xx), xx / self.w, yy / self.h, (xx / self.w) ** 2,
                       (xx / self.w) * (yy / self.h), (yy / self.h) ** 2], -1)
        light = np.empty_like(self.rgb)
        for c in range(3):
            co, *_ = np.linalg.lstsq(A, self.rgb[..., c][ok][::37], rcond=None)
            light[..., c] = Af @ co
        return light, self.rgb / np.clip(light, 0.05, None), hole

    def make_table(self, other):
        """The same table with the tray and its shadow taken away (for the opening, before the tray lands):
        its own lighting, with veins from clean marble of this photo and of another one of the same table."""
        light, detail, hole = self.marble()
        _, d2, hole2 = other.marble()
        clean1 = np.nonzero(~hole.any(1))[0]
        clean2 = np.nonzero(~hole2.any(1))[0]
        top1, bot1 = clean1[clean1 < self.h // 2], clean1[clean1 > self.h // 2]
        top2, bot2 = clean2[clean2 < self.h // 2], clean2[clean2 > self.h // 2]
        slabs = [detail[top1.min() + 8:top1.max() - 8, ::-1], d2[top2.min() + 8:top2.max() - 8],
                 d2[bot2.min() + 8:bot2.max() - 8, ::-1], detail[bot1.min() + 8:bot1.max() - 8][::-1]]
        rows = np.nonzero(hole.any(1))[0]
        r0, r1 = rows.min(), rows.max() + 1
        ov = 70
        strip = np.zeros((r1 - r0 + 400, self.w, 3), np.float32)
        wsum = np.zeros((strip.shape[0], 1, 1), np.float32)
        y = 0
        for sl in slabs:
            n = min(len(sl), strip.shape[0] - y)
            if n <= ov:
                break
            w = np.minimum(1.0, np.minimum(np.arange(n) + 1, n - np.arange(n)) / ov).astype(np.float32)[:, None, None]
            strip[y:y + n] += sl[:n] * w
            wsum[y:y + n] += w
            y += n - ov
        assert y >= r1 - r0, "not enough clean marble to cover the tray"
        strip /= np.maximum(wsum, 1e-3)
        fill = self.rgb.copy()
        fill[r0:r1] = strip[: r1 - r0] * light[r0:r1]
        soft = np.asarray(Image.fromarray((hole * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(16))) / 255.0
        yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
        e = self.e
        sh = dict(e, cx=e["cx"] - 52, cy=e["cy"] + 46)
        inner = (ell_r(e, xx, yy) < 1.09) | (ell_r(sh, xx, yy) < 1.17)      # everything of the tray and its shadow
        m = np.maximum(inner, np.clip((soft - 0.5) * 2.4 + 0.5, 0, 1))
        m = np.asarray(Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(5))) / 255.0
        self.table = to_n32(mirror_pad(np.clip(self.rgb * (1 - m[..., None]) + fill * m[..., None], 0, 1), PAD1))


''')
rep("        top.make_table()\n", "        top.make_table(self.scene)\n")

# ---- 2. no ring at the landing; lighter grain and corners
swap("        rg = skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=20",
     "        # the end card's background", "")
rep("        # the tray's shadow and the ring of air at the landing, drawn once around the tray's own ellipse",
    "        # the tray's shadow for the fall, drawn once around the tray's own ellipse")
swap("        if T_LAND <= t < T_LAND + 0.5:      # a ring of air", "        # words on the table, behind the tray", "")
rep("        vig = np.clip((d - 0.55) / 0.75, 0, 1) ** 1.7 * 0.36", "        vig = np.clip((d - 0.55) / 0.75, 0, 1) ** 1.7 * 0.20")
rep("            n *= 0.075", "            n *= 0.046")

# ---- 5. closer close-ups
rep("        z = lerp(1.50, 1.63, p) * lerp(0.80, 1.0, e_expo(prog(t, T_B, T_B + 0.24)))",
    "        z = lerp(1.70, 1.84, p) * lerp(0.80, 1.0, e_expo(prog(t, T_B, T_B + 0.24)))")
rep("        return cam(lerp(578, 548, p), lerp(880, 912, p), z, W / 2 + whip, H / 2, lerp(-2.6, -0.8, p))",
    "        return cam(lerp(578, 550, p), lerp(905, 935, p), z, W / 2 + whip, H / 2, lerp(-2.6, -0.8, p))")
rep("        p = prog(t, T_C, T_E)\n        whip = 700", "        p = prog(t, T_C, T_D + 0.3)\n        whip = 700")
rep("        return cam(lerp(752, 706, p), lerp(1196, 1150, p), lerp(1.72, 1.58, p), W / 2 + whip, H / 2, lerp(2.2, 0.4, p))",
    "        return cam(lerp(740, 702, p), lerp(1128, 1094, p), lerp(1.76, 1.64, p), W / 2 + whip, H / 2, lerp(2.2, 0.4, p))")

# ---- 6. D: three cards on dark; the big one opens into the next shot
swap("    # ---- D: three strips", "    # ---- E: the same dish from three sides", '''    # ---- D: three cards on dark; the big one then opens up into the next shot
    CARDS = (
        dict(ph="side", box=(44, 170, 1036, 1000), t=T_D + 0.04, z=(0.90, 0.955), f0=(564.5, 986), f1=(564.5, 986)),
        dict(ph="top", box=(44, 1030, 526, 1640), t=T_D + 0.30, z=(1.30, 1.42), f0=(596, 884), f1=(620, 912)),
        dict(ph="scene", box=(554, 1030, 1036, 1640), t=T_D + 0.60, z=(1.62, 1.52), f0=(812, 1222), f1=(790, 1198)),
    )
    T_OPEN = T_E - 0.32

    def scene_d(self, c, t):
        up = e_expo(prog(t, T_D - 0.02, T_D + 0.22))
        c.drawRect(skia.Rect.MakeLTRB(0, H * (1 - up), W, H), skia.Paint(Color=ESPRESSO))
        opening = e_io(prog(t, self.T_OPEN, T_E))
        side_cam = self.cam_e(self.side, T_E)
        for i, cd in enumerate(self.CARDS):
            if t < cd["t"]:
                continue
            x0, y0, x1, y1 = cd["box"]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            p = prog(t, cd["t"], T_E)
            k = e_back(prog(t, cd["t"], cd["t"] + 0.30), 2.0)
            k *= 1 + 0.022 * (pulse(t, T_D + 1.2, 0.1) + pulse(t, T_D + 1.8, 0.1))
            ph = getattr(self, cd["ph"])
            z = lerp(cd["z"][0], cd["z"][1], p)
            M = cam(lerp(cd["f0"][0], cd["f1"][0], p), lerp(cd["f0"][1], cd["f1"][1], p), z, cx, cy)
            radius, alpha = 38.0, prog(t, cd["t"], cd["t"] + 0.07)
            c.save()
            if i == 0 and opening > 0:          # the card grows to the whole screen, its camera becomes the next shot's
                x0, y0, x1, y1 = lerp(x0, 0, opening), lerp(y0, 0, opening), lerp(x1, W, opening), lerp(y1, H, opening)
                M = M * (1 - opening) + side_cam * opening
                radius *= 1 - opening
            else:
                if opening > 0:
                    c.translate(0, 1100 * e_in2(opening))
                c.concat(mat(about(cx, cy, lerp(0.72, 1.0, k))))
            rr = skia.RRect.MakeRectXY(skia.Rect.MakeLTRB(x0, y0, x1, y1), radius, radius)
            c.save()
            c.clipRRect(rr, True)
            self.photo(c, ph, M, alpha=alpha)
            c.restore()
            edge = skia.Paint(AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=3, Color=SAFFRON)
            edge.setAlphaf(0.55 * alpha * (1 - opening))
            c.drawRRect(rr, edge)
            c.restore()

''')

# ---- 7. E: three hard cuts, each a step closer, then back out and down
swap("    def lay(self, t):", "    def cam_e(self, ph, t):", '''    def lay(self, t):
        """Where the tray sits on screen from the three views to the end: centre y and radius."""
        p = e_io(prog(t, T_E3 + 0.15, T_F))
        if t < T_E2:
            m = 1.00 + 0.03 * prog(t, T_E, T_E2)
        elif t < T_E3:
            m = 1.08 + 0.03 * prog(t, T_E2, T_E3)
        else:
            m = lerp(1.17, 1.0, e_out3(prog(t, T_E3, T_E3 + 0.55)))
        pop = 0.03 * (pulse(t, T_E, 0.08) + pulse(t, T_E2, 0.08) + pulse(t, T_E3, 0.08))
        return lerp(1000, self.END_CY, p), lerp(458, self.END_R, p) * (m + pop)

''')
swap("    def scene_e(self, c, t):", "    # ---- F: the end card", '''    def scene_e(self, c, t):
        if t < T_E2:
            self.photo(c, self.side, self.cam_e(self.side, t))
        elif t < T_E3:
            self.photo(c, self.scene, self.cam_e(self.scene, t))
        else:
            self.photo(c, self.top, self.cam_e(self.top, t))
            self.tray(c, self.cam_e(self.top, t), self.spin_e(t))

''')

# ---- 8. one frame: order of the scenes, and a finer shutter
swap("    def draw(self, c, t, f=0):", "INFO = skia.ImageInfo.Make", '''    def draw(self, c, t, f=0):
        if t < T_B:
            self.scene_a(c, t)
        elif t < T_C:
            self.photo(c, self.side, self.cam_b(t))
        elif t < T_E:
            if t < T_D + 0.25:
                self.photo(c, self.scene, self.cam_c(t))
            if t >= T_D - 0.02:
                self.scene_d(c, t)
        elif t < T_F:
            self.scene_e(c, t)
        else:
            self.scene_f(c, t)
        self.finish(c, f)

    # fast moves and how many moments of the open shutter are averaged for them
    FAST = ((T_DROP - 0.03, T_LAND + 0.12, 14), (T_PUNCH - 0.02, T_PUNCH + 0.16, 8), (T_B - 0.16, T_B + 0.2, 14),
            (T_C - 0.15, T_C + 0.2, 16), (T_D - 0.03, T_D + 0.22, 12), (T_E - 0.33, T_E + 0.02, 10),
            (T_F - 0.02, T_F + 0.45, 12))
    CUTS = (T_B, T_C, T_E, T_E2, T_E3)

    def frame(self, f, buf, surf, acc):
        """Frame f into buf (BGRA); moves that are fast get a real shutter (several moments averaged)."""
        t = f / FPS
        c = surf.getCanvas()
        n = max([k for a, b, k in self.FAST if a <= t <= b] or [1])
        if n > 1:
            acc[:] = 0
            for i in range(n):
                ti = t + ((i + 0.5) / n - 0.5) * 0.62 / FPS
                for cut in self.CUTS:       # a cut is never smeared across: every moment stays on this frame's side
                    if t < cut <= ti:
                        ti = cut - 1e-4
                    if ti < cut <= t:
                        ti = cut
                c.clear(0xFF000000)
                self.draw(c, max(0.0, ti), f)
                surf.readPixels(INFO, buf, W * 4, 0, 0)
                np.add(acc, buf, out=acc)
            np.copyto(buf, ((acc + n // 2) // n).astype(np.uint8))
        else:
            c.clear(0xFF000000)
            self.draw(c, t, f)
            surf.readPixels(INFO, buf, W * 4, 0, 0)


''')
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("patched")
