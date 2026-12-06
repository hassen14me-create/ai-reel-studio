# Riq: the frame drum with five pairs of brass jingles. "R" a jingle hit (many high, inharmonic partials from jingles
# that do not strike at the same instant), "S" a shake (a roll of tiny hits that swells and fades), "D" the skin's dum with
# jingles, "T" the skin's tek with jingles.
import numpy as np

from ..core import SR, Instrument, bandpass, filt, register, t_axis


@register
class Riq(Instrument):
    name = "riq"
    kind = "drum"
    strokes = "RSDT"
    defaults = {"jingles": 10, "lo": 3500, "hi": 11000, "decay": .07, "takes": 5, "gain": 1.0}

    def _jingle(self, rng, n):
        p = self.p
        t = t_axis(n)
        out = np.zeros(n)
        for _ in range(p["jingles"]):
            d = int(rng.uniform(0, .006) * SR)
            tt = t[:n - d]
            y = sum(np.sin(2 * np.pi * rng.uniform(p["lo"], p["hi"]) * tt + rng.uniform(0, 6)) for _ in range(3))
            out[d:] += y * np.exp(-tt / (p["decay"] * rng.uniform(.6, 1.4)))
        return out / p["jingles"]

    def _make(self, stroke, seed):
        rng = np.random.default_rng(seed)
        n = int(.3 * SR); t = t_axis(n)
        if stroke == "S":
            out = np.zeros(n)
            for k in range(9):
                i = int((k * .009 + rng.uniform(0, .004)) * SR)
                out[i:] += self._jingle(rng, n - i) * np.sin(np.pi * (k + .5) / 9) ** 1.5 * .6
            return out
        x = self._jingle(rng, n)
        if stroke == "D": x = x * .5 + np.sin(2 * np.pi * 210 * t) * np.exp(-t / .05)
        if stroke == "T": x = x * .6 + filt(rng.standard_normal(n), lambda f: bandpass(f, 1600, 1)) * np.exp(-t / .008)
        return x

    def hit(self, stroke, vel, rng):
        takes = self.cached(stroke, lambda: [self._make(stroke, 13 * ord(stroke) + k) for k in range(self.p["takes"])])
        return takes[int(rng.integers(len(takes)))] * vel * self.p["gain"]
