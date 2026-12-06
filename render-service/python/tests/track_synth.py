# Test tracks with a known answer for the beat tracker: drums, bass and pads at a set tempo, time signature and first
# beat, a quiet intro or a build, a drop with a crash, an ending (a final hit that rings out), and optionally human
# timing (random offsets, swing). make(case) -> (stereo float at 44.1 kHz, the truth).
import math
import wave

import numpy as np

SR = 44100
ROOTS = [73.42, 58.27, 65.41, 73.42]          # D2, Bb1, C2, D2: one chord per bar

CASES = [
    {"name": "steady 100", "bpm": 100, "meter": "4/4", "first": 0.0, "bars": 12, "drop": 4, "ending": True},
    {"name": "off-grid 123.5", "bpm": 123.5, "meter": "4/4", "first": .37, "bars": 16, "drop": 8, "ending": True,
     "jitter_ms": 8, "swing": .08},
    {"name": "busy 68 (not 136)", "bpm": 68, "meter": "4/4", "first": .12, "bars": 10, "drop": 3, "hats": 16, "ending": False},
    {"name": "fast 172 (not 86)", "bpm": 172, "meter": "4/4", "first": .05, "bars": 24, "drop": 8, "ending": True},
    {"name": "quiet intro 90", "bpm": 90, "meter": "4/4", "first": .5, "bars": 18, "intro": 8, "build": 2, "drop": 10, "ending": True},
    {"name": "6/8 at 100", "bpm": 100, "meter": "6/8", "first": .2, "bars": 16, "drop": 6, "ending": True},
]


def _env(n, a, d):
    t = np.arange(n) / SR
    return np.clip(t / a, 0, 1) * np.exp(-t / d)


def make(case, seed=1):
    rng = np.random.default_rng(seed)
    bpm, meter = case["bpm"], case["meter"]
    beat = 60 / bpm
    per = 2 if meter == "6/8" else 4
    sub = 3 if meter == "6/8" else 2
    bar = per * beat
    nb, first = case["bars"], case["first"]
    intro, build, drop = case.get("intro", 0), case.get("build", 0), case["drop"]
    tail = 3.0 if case.get("ending") else 0.0
    N = int((first + nb * bar + tail + .05) * SR)
    out = np.zeros(N)

    def add(sig, t, g):
        i = int(round(t * SR))
        if i < 0 or i >= N: return
        j = min(N, i + len(sig))
        out[i:j] += sig[:j - i] * g

    def kick():
        n = int(.35 * SR); t = np.arange(n) / SR
        f = 50 + 100 * np.exp(-t * 35)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, .001, .18) + rng.standard_normal(n) * _env(n, .0003, .004) * .3

    def snare():
        n = int(.25 * SR); t = np.arange(n) / SR
        return np.convolve(rng.standard_normal(n), [1, -1], "same") * _env(n, .0005, .07) * .5 + np.sin(2 * np.pi * 190 * t) * _env(n, .001, .05) * .6

    def hat(g=1.0):
        n = int(.06 * SR)
        return np.convolve(rng.standard_normal(n), [1, -2, 1], "same") * _env(n, .0003, .012) * .25 * g

    def bass(f, dur):
        n = int(dur * SR); t = np.arange(n) / SR
        return (np.sin(2 * np.pi * f * t) + .3 * np.sin(4 * np.pi * f * t)) * _env(n, .005, dur * .6)

    def pad(f, dur):
        n = int(dur * SR); t = np.arange(n) / SR
        s = sum(np.sin(2 * np.pi * f * m * t + rng.uniform(0, 6.28)) for m in (4, 6, 8)) / 3      # root, fifth, octave, two octaves up
        a = np.clip(t / .08, 0, 1) * np.clip((dur - t) / .1, 0, 1)
        return s * a

    def human(t):
        j = case.get("jitter_ms", 0) / 1000
        return t + float(np.clip(rng.normal(0, j), -2.5 * j, 2.5 * j)) if j else t

    swing = case.get("swing", 0)
    hats = case.get("hats", 8)
    for b in range(nb):
        t0 = first + b * bar
        root = ROOTS[b % 4]
        part = "intro" if b < intro else "build" if b < intro + build or b < drop and not intro else "drop"
        if b < intro: part = "intro"
        elif b < drop: part = "build"
        else: part = "drop"
        if case.get("ending") and b == nb - 1: part = "end"
        if part == "end":
            add(kick(), t0, 1.0); add(bass(root, 2.5), t0, .5); add(pad(root, 3.0), t0, .18)
            n = int(2.5 * SR); add(np.convolve(rng.standard_normal(n), [1, -1], "same") * _env(n, .001, .5) * .3, t0, 1.0)
            continue
        padg = .06 if part == "intro" else .1
        add(pad(root, bar), t0, padg)
        if part == "intro": continue
        g = .55 if part == "build" else 1.0
        for k in range(per):
            tb = t0 + k * beat
            if meter == "6/8":
                if k == 0: add(kick(), human(tb), g)
                else: add(snare(), human(tb), .8 * g)
            else:
                if k % 2 == 0: add(kick(), human(tb), g)
                elif part == "drop" or not intro: add(snare(), human(tb), .8 * g)
            steps = sub * (2 if hats == 16 else 1) if meter != "6/8" else sub
            for s in range(steps):
                ts = tb + s * beat / steps + (swing * beat if steps == 2 and s == 1 else 0)
                add(hat(1.0 if s == 0 else .7), human(ts), g)
        if part == "drop":
            add(bass(root, beat * .9), human(t0), .7)
            add(bass(root, beat * .9), human(t0 + (per // 2) * beat), .6)
        if part == "build" and intro:
            n = int(bar * SR); tt = np.arange(n) / SR
            add(np.convolve(rng.standard_normal(n), [1, -1], "same") * (tt / bar) ** 2 * .15, t0, 1.0)
        if b == drop:
            n = int(1.5 * SR); add(np.convolve(rng.standard_normal(n), [1, -1], "same") * _env(n, .001, .45) * .35, t0, 1.0)
    out *= .5 / np.max(np.abs(out))
    stereo = np.stack([out, np.roll(out, 7) * .98], 1)                       # a little width
    truth = {"tempo": bpm, "meter": meter, "first_beat": round(first, 4), "first_bar": round(first, 4),
             "drop": round(first + drop * bar, 4), "ending": round(first + (nb - 1) * bar, 4) if case.get("ending") else None,
             "length": round(N / SR, 3)}
    return stereo, truth


def write(path, x):
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())


def clicks(times, length):
    """Sharp clicks at the given times (for measuring the onset envelope's lag)."""
    out = np.zeros(int(length * SR))
    n = int(.02 * SR)
    c = np.sin(2 * np.pi * 1500 * np.arange(n) / SR) * np.exp(-np.arange(n) / (.003 * SR))
    for t in times:
        i = int(round(t * SR)); out[i:i + n] += c[:len(out) - i]
    return np.stack([out, out], 1) * .5
