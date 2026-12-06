# Ney: an end-blown reed flute. A soft tone with weak harmonics, a lot of breath around the note and some air above it,
# a breathy chiff at each note's start, a slow vibrato that grows into long notes.
import numpy as np

from ..core import SR, Instrument, bandpass, filt, highpass, lowpass, register
from ._wind import WIND, curves


@register
class Ney(Instrument):
    name = "ney"
    kind = "legato"
    defaults = {**WIND, "attack": .09, "release": .25, "vib_rate": 4.8, "vib_depth": .007, "harmonics": (1, .3, .12, .05),
                "breath": .45, "air": .2, "chiff": .5, "gain": 1.0}

    def phrase(self, notes, rng):
        p = self.p
        f, amp = curves(notes, p, rng)
        ph = 2 * np.pi * np.cumsum(f) / SR
        tone = sum(h * np.sin((k + 1) * ph) for k, h in enumerate(p["harmonics"]))
        fm = float(np.median([n["f"] for n in notes]))
        nz = rng.standard_normal(len(f))
        breath = filt(nz, lambda fr: bandpass(fr, fm, 2.5) + .5 * bandpass(fr, 2 * fm, 2.5)) * p["breath"]
        breath += filt(nz, lambda fr: highpass(fr, 5000, 2)) * p["air"]
        breath /= np.std(breath) * 3 + 1e-9
        out = (tone + breath) * amp
        for n in notes:                                                   # the chiff of each new breath
            i = int(n["t"] * SR); m = int(.03 * SR)
            if i + m < len(out): out[i:i + m] += nz[i:i + m] * np.exp(-np.arange(m) / (.008 * SR)) * p["chiff"] * n["vel"] * .3
        return filt(out, lambda fr: lowpass(fr, 7000, 1)) * p["gain"]
