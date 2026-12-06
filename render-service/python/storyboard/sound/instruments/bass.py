# Bass: "pluck" a round plucked bass (a few partials, finger damped), "sub" a sine sub-bass with drive (felt more than
# heard; `overtones` are the 2nd, 3rd... harmonics added under the drive, so a phone's speaker still plays the line),
# "round" a soft upright-like bass with a slow attack.
import numpy as np

from ..core import SR, register, t_axis
from ._string import StringModel


@register
class Bass(StringModel):
    name = "bass"
    defaults = {**StringModel.defaults, "tone": "pluck", "partials": 6, "inharm": .00005, "ring": 1.2, "hf_damp": 2.5,
                "pluck_pos": .25, "tilt": 1.4, "courses": 1, "click": .05, "click_hz": 900, "body": (), "mute": .06,
                "soft": 900, "drive": 1.6, "overtones": (.12,)}

    def note(self, f, dur, vel, rng, orn=None):
        p = self.p
        if p["tone"] == "pluck": return super().note(f, dur, vel, rng, orn)
        n = int((dur + .25) * SR)
        t = t_axis(n)
        if p["tone"] == "sub":
            y = np.sin(2 * np.pi * f * t) + sum(a * np.sin(2 * np.pi * (k + 2) * f * t) for k, a in enumerate(p["overtones"]))
            y = np.tanh(y * p["drive"]) / np.tanh(p["drive"])
            a, dec, sus, rel = .004, .25, .75, .06
        else:
            y = np.sin(2 * np.pi * f * t) + .25 * np.sin(4 * np.pi * f * t) + .08 * np.sin(6 * np.pi * f * t)
            a, dec, sus, rel = .02, .4, .6, .15
        env = np.clip(t / a, 0, 1) * (sus + (1 - sus) * np.exp(-t / dec)) * np.where(t > dur, np.exp(-(t - dur) / rel), 1.0)
        return y * env * vel * p["gain"]
