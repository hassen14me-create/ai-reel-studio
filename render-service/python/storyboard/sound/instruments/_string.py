# A plucked or struck string as a sum of decaying partials (modal synthesis): the string's partials (slightly stretched
# by stiffness), shaped by where it is plucked, higher ones dying faster, one to four courses a hair apart, a pluck or
# hammer click, and the body's resonances. Oud, qanun, santur and the plucked bass are this with their own parameters.
import math

import numpy as np

from ..core import SR, Instrument, bandpass, filt, lowpass, peak, t_axis


class StringModel(Instrument):
    kind = "pluck"
    defaults = {"partials": 14, "inharm": .0002, "ring": 1.5, "hf_damp": 1.0, "pluck_pos": .18, "tilt": 1.0,
                "courses": 1, "detune": .001, "click": .15, "click_hz": 3000, "click_q": .8, "thump": 0.0,
                "body": (), "mute": .08, "soft": 3000, "gain": 1.0}
    # ring: how long a partial at 1 kHz takes to fall to 1/e times (1 + hf_damp); mute: the damping time when the note's
    # length ends (0 lets it ring); body: [(Hz, dB, Q)]; soft: the low-pass a soft stroke gets (velocity changes the tone)

    def _tone(self, f0, n):
        p = self.p
        rng = np.random.default_rng(int(f0 * 100) + n)
        t = t_axis(n)
        out = np.zeros(n)
        for c in range(p["courses"]):
            fc = f0 * (1 + p["detune"] * (c - (p["courses"] - 1) / 2))
            for k in range(1, p["partials"] + 1):
                fk = k * fc * math.sqrt(1 + p["inharm"] * k * k)
                if fk > 15000: break
                a = abs(math.sin(math.pi * k * p["pluck_pos"])) / k ** p["tilt"]
                tau = p["ring"] / (1 + p["hf_damp"] * fk / 1000)
                out += a * np.exp(-t / tau) * np.sin(2 * np.pi * fk * t + rng.uniform(0, 6.283))
        out /= np.max(np.abs(out)) + 1e-12
        if p["body"]:
            out = filt(out, lambda f: np.prod([peak(f, fb, g, q) for fb, g, q in p["body"]], axis=0))
        return out

    def note(self, f, dur, vel, rng, orn=None):
        p = self.p
        ring = p["ring"] * 1.6
        n = int((min(ring, dur + 5 * p["mute"]) if p["mute"] else ring) * SR)
        tone = self.cached(("tone", round(f, 1), n), lambda: self._tone(f, n))
        soft = self.cached(("soft", round(f, 1), n), lambda: filt(tone, lambda fr: lowpass(fr, p["soft"], 1)))
        v = min(1.0, max(0.0, vel))
        x = tone * v + soft * (1 - v)                                   # a soft stroke is darker, not only quieter
        na = int(.008 * SR)
        click = rng.standard_normal(na) * np.exp(-np.arange(na) / (.0012 * SR))
        x[:na] += filt(click, lambda fr: bandpass(fr, p["click_hz"], p["click_q"])) * p["click"]
        if p["thump"]:
            nt = int(.03 * SR)
            x[:nt] += np.sin(2 * np.pi * 180 * t_axis(nt)) * np.exp(-t_axis(nt) / .008) * p["thump"]
        if p["mute"] and dur < n / SR:
            t = t_axis(n)
            x = x * np.where(t > dur, np.exp(-(t - dur) / p["mute"]), 1.0)
        return x * vel * p["gain"]
