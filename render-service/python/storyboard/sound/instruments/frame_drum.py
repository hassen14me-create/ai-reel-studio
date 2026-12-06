# Frame drum (bendir / daf): "D" a soft, deep dum that rings (with the bendir's snare buzz when buzz > 0), "T" a tap on
# the rim, "R" a rub (a soft hiss across the skin).
import numpy as np

from ..core import SR, Instrument, bandpass, filt, lowpass, register, t_axis


@register
class FrameDrum(Instrument):
    name = "frame_drum"
    kind = "drum"
    strokes = "DTR"
    defaults = {"dum_hz": 72, "decay": .55, "buzz": .25, "tap_hz": 420, "takes": 4, "gain": 1.0}

    def _make(self, stroke, seed):
        p = self.p
        rng = np.random.default_rng(seed)
        if stroke == "D":
            n = int(1.0 * SR); t = t_axis(n)
            ph = 2 * np.pi * np.cumsum(p["dum_hz"] * rng.uniform(.97, 1.03) * (1 + .06 * np.exp(-t / .04))) / SR
            body = (np.sin(ph) + .25 * np.sin(1.6 * ph)) * np.clip(t / .003, 0, 1) * np.exp(-t / p["decay"])
            buzz = filt(rng.standard_normal(n), lambda f: bandpass(f, 2500, .6)) * np.abs(body) * p["buzz"]
            return body + buzz
        n = int(.25 * SR); t = t_axis(n)
        if stroke == "T":
            return (np.sin(2 * np.pi * p["tap_hz"] * t) * np.exp(-t / .04)
                    + filt(rng.standard_normal(n), lambda f: bandpass(f, 3000, 1)) * np.exp(-t / .006) * .5)
        return filt(rng.standard_normal(n), lambda f: lowpass(f, 5000, 1)) * np.sin(np.pi * t / t[-1]) * .3

    def hit(self, stroke, vel, rng):
        takes = self.cached(stroke, lambda: [self._make(stroke, 17 * ord(stroke) + k) for k in range(self.p["takes"])])
        return takes[int(rng.integers(len(takes)))] * vel * self.p["gain"]
