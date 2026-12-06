# A legato line for one voice (ney, zurna, keyboard lead): the pitch and loudness curves through the phrase's notes,
# with glides between touching notes, re-articulation dips, a vibrato that grows into long notes, and the ornaments:
# "sl" a scoop up from a semitone below, "gr" a grace note from the upper neighbour, "tr" a trill with it, "vib" a
# deeper vibrato. The instrument turns the curves into its own tone.
import numpy as np

from ..core import SR, t_axis

WIND = {"attack": .06, "release": .2, "glide": .05, "artic": .35, "vib_rate": 5.0, "vib_depth": .006, "vib_delay": .25}


def curves(notes, p, rng):
    """notes: [{"t", "f", "dur", "vel", "orn", "to"}] (t from the phrase's start, s; "to": the ornament's neighbour, Hz)
    -> (frequency per sample, loudness per sample)"""
    end = max(n["t"] + n["dur"] for n in notes) + p["release"] + .05
    N = int(end * SR)
    f = np.full(N, notes[0]["f"])
    amp = np.zeros(N)
    vib = np.zeros(N)
    t = t_axis(N)
    for i, nt in enumerate(notes):
        a, b = int(nt["t"] * SR), min(N, int((nt["t"] + nt["dur"]) * SR))
        if b <= a: continue
        seg = np.full(b - a, nt["f"])
        touch = i > 0 and nt["t"] - (notes[i - 1]["t"] + notes[i - 1]["dur"]) < .04
        if touch:
            g = min(len(seg), int(p["glide"] * SR))
            seg[:g] = notes[i - 1]["f"] * (nt["f"] / notes[i - 1]["f"]) ** np.linspace(0, 1, g)
        orn, to = nt.get("orn"), nt.get("to") or nt["f"] * 2 ** (2 / 12)
        if orn == "sl":
            g = min(len(seg), int(.12 * SR))
            seg[:g] = nt["f"] * 2 ** (-(1 - np.linspace(0, 1, g)) ** 2 / 12)
        elif orn == "gr":
            g = min(len(seg), int(.06 * SR))
            seg[:g] = to
        elif orn == "tr":
            h = len(seg) // 3
            tt = np.arange(len(seg) - h) / SR
            seg[h:] = np.where(np.sin(2 * np.pi * 7.5 * tt) > 0, to, nt["f"])
        f[a:b] = seg
        f[b:] = nt["f"]
        # loudness: attack (a dip when legato), hold, release unless the next note touches
        nxt = notes[i + 1] if i + 1 < len(notes) else None
        joined = nxt is not None and nxt["t"] - (nt["t"] + nt["dur"]) < .04
        n = b - a
        att = int(p["attack"] * SR)
        e = np.ones(n)
        start = 1 - p["artic"] if touch else 0.0
        e[:min(n, att)] = start + (1 - start) * np.linspace(0, 1, min(n, att))
        amp[a:b] = np.maximum(amp[a:b], e * nt["vel"])
        if not joined:
            r = int(p["release"] * SR)
            j = min(N, b + r)
            amp[b:j] = np.maximum(amp[b:j], nt["vel"] * np.linspace(1, 0, r)[:j - b])
        depth = p["vib_depth"] * (2.2 if orn == "vib" else 1.0)
        ramp = np.clip((t[a:b] - nt["t"] - p["vib_delay"]) / .35, 0, 1)
        vib[a:b] = depth * ramp
    phase = rng.uniform(0, 6.283)
    f = f * (1 + vib * np.sin(2 * np.pi * p["vib_rate"] * t + phase))
    return f, amp
