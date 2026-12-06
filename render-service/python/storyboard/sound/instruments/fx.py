# Effects for the structure: "riser" (noise rising in pitch and loudness into the drop, with a rising tone), "impact"
# (a deep boom and a crash on the drop), "crash" (a cymbal), "downer" (a falling tone after the last hit).
import numpy as np

from ..core import SR, Instrument, filt, highpass, register, t_axis
from .. import effects as FX


@register
class Fx(Instrument):
    name = "fx"
    kind = "fx"
    defaults = {"gain": 1.0}

    def fx(self, kind, dur, vel, rng):
        n = int(dur * SR); t = t_axis(n)
        if kind == "riser":
            x = rng.standard_normal(n)
            x = FX.sweep(x, 0, dur, 400, 7000, "lowpass") - FX.sweep(x, 0, dur, 150, 2500, "lowpass") * .7
            tone = np.sin(2 * np.pi * np.cumsum(200 * 4 ** (t / dur)) / SR) * .15
            return (x * .5 + tone) * (t / dur) ** 2 * vel * self.p["gain"]
        if kind == "impact":
            boom = np.sin(2 * np.pi * np.cumsum(45 * (1 + 1.5 * np.exp(-t / .05))) / SR) * np.exp(-t / .45)
            return (boom + self.fx("crash", dur, 1, rng) * .6) * vel * self.p["gain"]
        if kind == "crash":
            x = filt(rng.standard_normal(n), lambda f: highpass(f, 3500, 2)) * np.exp(-t / .9)
            x += sum(np.sin(2 * np.pi * rng.uniform(4500, 9500) * t + rng.uniform(0, 6)) for _ in range(12)) / 12 * np.exp(-t / 1.4) * .4
            return x * np.clip(t / .002, 0, 1) * vel * self.p["gain"]
        if kind == "downer":
            return np.sin(2 * np.pi * np.cumsum(320 * .2 ** (t / dur)) / SR) * np.sin(np.pi * t / dur) * vel * .5 * self.p["gain"]
        raise ValueError(f"fx: unknown effect {kind!r}")
