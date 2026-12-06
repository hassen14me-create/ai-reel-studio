# Tabl (dohol): the big double-headed drum of dance music. "B" the boom of the beater (a deep, long body), "T" the stick
# on the other head (a hard crack), "F" a flam (a soft stick just before a loud one).
import numpy as np

from ..core import SR, Instrument, bandpass, filt, highpass, lowpass, register, t_axis


@register
class Tabl(Instrument):
    name = "tabl"
    kind = "drum"
    strokes = "BTF"
    defaults = {"boom_hz": 58, "boom_decay": .45, "stick_hz": 2300, "takes": 4, "gain": 1.0}

    def _make(self, stroke, seed):
        p = self.p
        rng = np.random.default_rng(seed)
        if stroke == "B":
            n = int(.9 * SR); t = t_axis(n)
            f0 = p["boom_hz"] * rng.uniform(.97, 1.03)
            ph = 2 * np.pi * np.cumsum(f0 * (1 + .25 * np.exp(-t / .025))) / SR
            x = sum(a * np.sin(r * ph) * np.exp(-t / (p["boom_decay"] * d)) for r, a, d in ((1, 1, 1), (1.47, .35, .5), (1.98, .15, .3)))
            x += filt(rng.standard_normal(n), lambda f: bandpass(f, 900, .8)) * np.exp(-t / .004) * .8      # the beater
            return x
        n = int(.2 * SR)

        def stick(g, dt=0.0):
            m = n - int(dt * SR)
            tt = t_axis(m)
            y = filt(rng.standard_normal(m), lambda f: highpass(f, 1500, 2)) * np.exp(-tt / .01)
            y += sum(a * np.sin(2 * np.pi * fr * tt + rng.uniform(0, 6)) * np.exp(-tt / .035) for fr, a in ((p["stick_hz"], .5), (p["stick_hz"] * 1.62, .3)))
            return np.concatenate([np.zeros(n - m), y]) * g
        return stick(1.0) if stroke == "T" else stick(.35) + stick(1.0, .022)

    def hit(self, stroke, vel, rng):
        takes = self.cached(stroke, lambda: [self._make(stroke, 7 * ord(stroke) + k) for k in range(self.p["takes"])])
        x = takes[int(rng.integers(len(takes)))]
        if vel < .7: x = filt(x, lambda f: lowpass(f, 3000 + 6000 * vel, 1))
        return x * vel * self.p["gain"]
