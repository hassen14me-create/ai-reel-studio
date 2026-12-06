# Zurna (mizmar): a loud conical double reed. Every harmonic, nasal formants around 1.1 and 2.7 kHz, a hard edge
# (saturation), a quick vibrato.
import numpy as np

from ..core import SR, Instrument, filt, lowpass, peak, register
from ._wind import WIND, curves


@register
class Zurna(Instrument):
    name = "zurna"
    kind = "legato"
    defaults = {**WIND, "attack": .03, "release": .08, "glide": .03, "vib_rate": 6.3, "vib_depth": .005, "harmonics": 24,
                "formants": ((1100, 9, 2.0), (2700, 6, 2.5)), "drive": 1.8, "gain": 1.0}

    def phrase(self, notes, rng):
        p = self.p
        f, amp = curves(notes, p, rng)
        ph = 2 * np.pi * np.cumsum(f) / SR
        fm = float(np.median([n["f"] for n in notes]))
        out = np.zeros(len(f))
        for k in range(1, p["harmonics"] + 1):
            if k * fm > 16000: break
            w = np.prod([peak(np.array([k * fm]), fc, g, q)[0] for fc, g, q in p["formants"]]) / k ** .5
            out += w * np.sin(k * ph)
        out /= np.max(np.abs(out)) + 1e-9
        out = np.tanh(out * p["drive"]) * amp
        return filt(out, lambda fr: lowpass(fr, 7500, 2)) * p["gain"]
