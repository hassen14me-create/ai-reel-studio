import io
import os

here = os.path.dirname(os.path.abspath(__file__))
p = os.path.join(here, "reel.py")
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


# ---- the shutter never straddles a cut: its window slides to one side of it (no sharp frame in a whip)
swap("    def frame(self, f, buf, surf, acc):", "INFO = skia.ImageInfo.Make", '''    def frame(self, f, buf, surf, acc):
        """Frame f into buf (BGRA); moves that are fast get a real shutter (several moments averaged)."""
        t = f / FPS
        c = surf.getCanvas()
        n = max([k for a, b, k in self.FAST if a <= t <= b] or [1])
        self.sub_dt = 0.0
        if n > 1:
            half = 0.31 / FPS
            lo, hi = max(0.0, t - half), t + half
            for cut in self.CUTS:           # a cut is never smeared across: the open shutter slides to this frame's side
                if lo < cut <= t:
                    lo, hi = cut, cut + 2 * half
                elif t < cut < hi:
                    lo, hi = cut - 2 * half, cut - 1e-4
            self.sub_dt = (hi - lo) / n
            acc[:] = 0
            for i in range(n):
                c.clear(0xFF000000)
                self.draw(c, lo + (i + 0.5) * self.sub_dt, f)
                surf.readPixels(INFO, buf, W * 4, 0, 0)
                np.add(acc, buf, out=acc)
            np.copyto(buf, ((acc + n // 2) // n).astype(np.uint8))
        else:
            c.clear(0xFF000000)
            self.draw(c, t, f)
            surf.readPixels(INFO, buf, W * 4, 0, 0)


''')
rep("    END_CY, END_R = 1196, 400      # where the tray rests on the end card\n",
    "    END_CY, END_R = 1196, 400      # where the tray rests on the end card\n    sub_dt = 0.0                   # the time between two moments of an open shutter (0 = a single moment)\n")

# ---- the dark spreads with a soft front: four nested circles inside each moment of the shutter
rep('''        c.save()
        if grow < 1:                     # the dark spreads out from under the tray
            path = skia.Path()
            path.addCircle(W / 2, cy, lerp(R * 0.92, 2300, grow))
            c.clipPath(path, True)
        c.concat(mat(breathe))
        c.drawImage(self.end_bg, 0, 0, LINEAR)
        c.restore()
''', '''        steps = 4 if grow < 1 else 1     # the dark spreads out from under the tray, in a few nested circles
        for j in range(steps):
            c.save()
            if grow < 1:
                tj = t + ((steps - 1 - j + 0.5) / steps - 0.5) * self.sub_dt
                path = skia.Path()
                path.addCircle(W / 2, cy, lerp(R * 0.92, 2300, e_out3(prog(tj, T_F, T_F + 0.55))))
                c.clipPath(path, True)
            c.concat(mat(breathe))
            bp = skia.Paint()
            bp.setAlphaf(1.0 / (steps - j))
            c.drawImage(self.end_bg, 0, 0, LINEAR, bp)
            c.restore()
''')

# ---- the tray turns a little faster in the hero
rep("        return -40.0 * math.exp(-(t - T_DROP) / 0.42) + 3.4 * max(0.0, t - T_LAND)",
    "        return -40.0 * math.exp(-(t - T_DROP) / 0.42) + 5.5 * max(0.0, t - T_LAND)")

# ---- a band of light crosses the dish once, on the beat the label lands
rep("        # the lens and the film: corners a little darker",
    '''        # a soft slanted band of light, as a ready picture (it only ever slides)
        yy, xx = np.mgrid[0:1500, 0:900].astype(np.float32)
        dist = (xx - 450) * math.cos(math.radians(24)) + (yy - 750) * math.sin(math.radians(24))
        band = np.exp(-(dist / 78.0) ** 2) * 0.30
        self.shine = to_n32(np.ones((1500, 900, 3), np.float32) * np.array([1.0, 0.96, 0.88], np.float32), band)

        # the lens and the film: corners a little darker''')
rep('''        # a label stuck on top, on the beat
        if t >= T_PUNCH:''', '''        sh = prog(t, T_PUNCH + 0.05, T_PUNCH + 0.75)
        if 0 < sh < 1:                   # light passing over the dish, only inside the tray
            path = skia.Path()
            path.addOval(skia.Rect.MakeLTRB(-e["a"] + 3, -e["b"] + 3, e["a"] - 3, e["b"] - 3))
            path.transform(mat(Mt @ Tm(e["cx"], e["cy"]) @ Rm(e["th"])))
            c.save()
            c.clipPath(path, True)
            c.drawImage(self.shine, lerp(-900, W, e_io(sh)), 300)
            c.restore()
        # a label stuck on top, on the beat
        if t >= T_PUNCH:''')

# ---- a lighter file
rep('"-preset", "slow", "-crf", "17"', '"-preset", "slow", "-crf", "19"')
io.open(p, "w", encoding="utf-8", newline="\n").write(s)

# ---- music: less weight at the bottom, the tune a little forward, a calmer master
p = os.path.join(here, "music.py")
m = io.open(p, encoding="utf-8").read()
a = "    mix = drums.b * 0.92 + melody.b * 0.80 + low.b * 0.9 + fx.b * 0.8 + bells.b + pad + wet * 0.30"
assert m.count(a) == 1
m = m.replace(a, '''    for name, bus in (("drums", drums), ("melody", melody), ("low", low), ("fx", fx), ("bells", bells)):
        print(f"  {name:7s} rms {20 * math.log10(float(np.sqrt((bus.b ** 2).mean())) + 1e-9):6.1f} dBFS")
    mix = drums.b * 0.88 + melody.b * 1.05 + low.b * 0.62 + fx.b * 0.8 + bells.b + pad + wet * 0.34''')
a = "    mix = np.tanh(mix * 1.5) / np.tanh(1.5)"
assert m.count(a) == 1
m = m.replace(a, "    mix = np.tanh(mix * 1.15) / np.tanh(1.15)")
a = "    mix *= 0.93 / np.abs(mix).max()"
assert m.count(a) == 1
m = m.replace(a, "    mix *= 0.80 / np.abs(mix).max()")
io.open(p, "w", encoding="utf-8", newline="\n").write(m)
print("patched 3")
