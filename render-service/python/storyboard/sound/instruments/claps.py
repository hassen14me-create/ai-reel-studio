# Hand claps of a few people ("C"), each clap a short burst of noise with its quick echoes in the hands, the people a few
# milliseconds apart and spread across the stereo field; "c" half of them, softer. Comes back stereo.
import numpy as np

from ..core import SR, Instrument, bandpass, filt, pan, register, t_axis


@register
class Claps(Instrument):
    name = "claps"
    kind = "drum"
    strokes = "Cc"
    defaults = {"people": 5, "spread_ms": 9, "hz": 1300, "takes": 4, "gain": 1.0}

    def _make(self, stroke, seed):
        p = self.p
        rng = np.random.default_rng(seed)
        n = int(.25 * SR)
        out = np.zeros((n, 2))
        for _ in range(p["people"] if stroke == "C" else max(1, p["people"] // 2)):
            m = int(.12 * SR); t = t_axis(m)
            nz = filt(rng.standard_normal(m), lambda f: bandpass(f, p["hz"] * rng.uniform(.8, 1.25), .9))
            env = sum(np.exp(-np.clip(t - d, 0, None) / tau) * (t >= d) for d, tau in ((0, .004), (.009, .004), (.018, .03)))
            d = int(abs(rng.normal(0, p["spread_ms"] / 1000)) * SR)
            if d + m <= n: out[d:d + m] += pan(nz * env, rng.uniform(-.7, .7))
        return out / max(1, p["people"]) * 2

    def hit(self, stroke, vel, rng):
        takes = self.cached(stroke, lambda: [self._make(stroke, 19 * ord(stroke) + k) for k in range(self.p["takes"])])
        return takes[int(rng.integers(len(takes)))] * vel * self.p["gain"] * (1 if stroke == "C" else .6)
