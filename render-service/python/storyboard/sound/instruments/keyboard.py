# Keyboard lead: the Arabic arranger keyboard of a wedding band ("org"). Three detuned band-limited saws and a square an
# octave down, through a low-pass with a resonant bump, a quick vibrato after the attack, glides between notes and a
# scoop into the phrase's first note; quarter tones as the keyboard's Arabic scale tuning plays them.
import numpy as np

from ..core import SR, Instrument, filt, lowpass, peak, register, saw
from ._wind import WIND, curves


@register
class Keyboard(Instrument):
    name = "keyboard"
    kind = "legato"
    defaults = {**WIND, "attack": .01, "release": .12, "glide": .045, "artic": .2, "vib_rate": 5.8, "vib_depth": .007,
                "vib_delay": .18, "detune_cents": (-9, 0, 9), "sub": .3, "cutoff": 3200, "reso": (1700, 5, 1.4), "gain": 1.0}

    def phrase(self, notes, rng):
        p = self.p
        notes = [dict(n) for n in notes]
        if notes and not notes[0].get("orn"): notes[0]["orn"] = "sl"     # the scoop into a phrase
        f, amp = curves(notes, p, rng)
        out = np.zeros(len(f))
        for c in p["detune_cents"]:
            fr = f * 2 ** (c / 1200)
            ph0 = rng.uniform(0, 1)
            out += saw(ph0 + np.cumsum(fr) / SR, fr / SR)
        out /= len(p["detune_cents"])
        fs = f / 2
        phs = np.cumsum(fs) / SR
        out += p["sub"] * (saw(phs, fs / SR) - saw(phs + .5, fs / SR)) / 2
        out = filt(out * amp, lambda fr: lowpass(fr, p["cutoff"], 2) * peak(fr, *p["reso"]))
        return out * p["gain"]
