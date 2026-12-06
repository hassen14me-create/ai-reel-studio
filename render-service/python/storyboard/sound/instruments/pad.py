# Pads under the band: "strings" (detuned saws, soft, slow to swell), "organ" (drawbar sines, slightly chorused) and
# "drone" (the root and fifth, breathing slowly). A chord comes back stereo, each side a little detuned.
import numpy as np

from ..core import SR, Instrument, filt, lowpass, register, saw, t_axis


@register
class Pad(Instrument):
    name = "pad"
    kind = "chord"
    defaults = {"mode": "strings", "attack": .5, "release": .8, "cutoff": 1800, "detune_cents": 8, "drawbars": (1, .5, .3, .2),
                "gain": 1.0}

    def chord(self, freqs, dur, vel, rng):
        p = self.p
        n = int((dur + p["release"]) * SR)
        t = t_axis(n)
        out = np.zeros((n, 2))
        for f in freqs:
            for side, c in ((0, -p["detune_cents"]), (1, p["detune_cents"])):
                fr = f * 2 ** (c / 1200)
                if p["mode"] == "strings":
                    out[:, side] += saw(rng.uniform(0, 1) + fr * t, np.full(n, fr / SR))
                elif p["mode"] == "organ":
                    out[:, side] += sum(g * np.sin(2 * np.pi * fr * (k + 1) * t + rng.uniform(0, 6.283)) for k, g in enumerate(p["drawbars"]))
                else:
                    out[:, side] += np.sin(2 * np.pi * fr * t) + .4 * np.sin(2 * np.pi * fr * 1.5 * t)
        if p["mode"] == "drone": out *= (1 + .15 * np.sin(2 * np.pi * .23 * t + rng.uniform(0, 6)))[:, None]
        out = filt(out, lambda fr: lowpass(fr, p["cutoff"], 2)) / max(1, len(freqs))
        env = np.clip(t / p["attack"], 0, 1) * np.clip((dur + p["release"] - t) / p["release"], 0, 1)
        return out * env[:, None] * vel * p["gain"]
