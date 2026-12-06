# Darbuka (goblet drum): "D" doum (the deep centre stroke: membrane modes with a little pitch drop), "T" tek (the rim:
# a sharp crack and a high ring), "K" ka (the other hand's lighter tek), "S" slap. Each stroke comes in a few takes, and
# a soft stroke is darker as well as quieter.
import numpy as np

from ..core import SR, Instrument, bandpass, filt, lowpass, register, t_axis


@register
class Darbuka(Instrument):
    name = "darbuka"
    kind = "drum"
    strokes = "DTKS"
    defaults = {"doum_hz": 92, "doum_decay": .3, "rings": (1850, 2900, 4100), "tek_decay": .045, "crack_hz": 3200,
                "takes": 5, "gain": 1.0}

    def _make(self, stroke, seed):
        p = self.p
        rng = np.random.default_rng(seed)
        if stroke == "D":
            n = int(.7 * SR); t = t_axis(n)
            f0 = p["doum_hz"] * rng.uniform(.97, 1.03)
            ph = 2 * np.pi * np.cumsum(f0 * (1 + .12 * np.exp(-t / .03))) / SR
            x = sum(a * np.sin(r * ph) * np.exp(-t / (p["doum_decay"] * d)) for r, a, d in ((1, 1, 1), (1.59, .3, .5), (2.14, .18, .35), (2.3, .1, .3)))
            x += filt(rng.standard_normal(n), lambda f: lowpass(f, 400, 2)) * np.exp(-t / .012) * .5
            return x
        n = int(.25 * SR); t = t_axis(n)
        crack = filt(rng.standard_normal(n), lambda f: bandpass(f, p["crack_hz"] * (.8 if stroke == "K" else 1), .7)) * np.exp(-t / .006)
        lift = {"T": 1.0, "K": .78, "S": .4}[stroke]
        ring = sum(a * np.sin(2 * np.pi * r * lift * rng.uniform(.98, 1.02) * t + rng.uniform(0, 6))
                   * np.exp(-t / (p["tek_decay"] * (1.4 if stroke == "S" else 1))) for r, a in zip(p["rings"], (.6, .4, .25)))
        skin = np.sin(2 * np.pi * 320 * t) * np.exp(-t / .02) * (.6 if stroke == "S" else .2)
        return crack * (1.2 if stroke == "T" else .7) + ring * (.6 if stroke == "K" else 1) + skin

    def hit(self, stroke, vel, rng):
        p = self.p
        takes = self.cached(stroke, lambda: [(x, filt(x, lambda f: lowpass(f, 1800, 1)))
                                             for x in (self._make(stroke, 100 * ord(stroke) + k) for k in range(p["takes"]))])
        bright, dark = takes[int(rng.integers(len(takes)))]
        v = min(1.0, max(0.0, vel))
        return (bright * v + dark * (1 - v)) * vel * p["gain"]
