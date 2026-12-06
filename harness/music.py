"""The reel's soundtrack, synthesized from nothing with numpy: a maqsum groove at 100 bpm (dum, tek, shaker, clap),
a plucked-string line in D Hijaz (Karplus-Strong), a bass, and the sounds of the picture (the tray landing, whooshes,
a riser, a bell on the button). Writes out/music.wav (48 kHz stereo, 15 s).
"""
import math
import os
import wave

import numpy as np

SR = 48000
BEAT = 0.6
DUR = 15.0
N = int(SR * DUR)
rng = np.random.default_rng(5)

NOTE = {"A1": 55.0, "C2": 65.41, "D2": 73.42, "A2": 110.0, "D3": 146.83, "A3": 220.0, "C4": 261.63, "D4": 293.66,
        "Eb4": 311.13, "F#4": 369.99, "G4": 392.0, "A4": 440.0, "Bb4": 466.16, "C5": 523.25, "D5": 587.33}


def tt(sec):
    return np.arange(int(sec * SR)) / SR


def band(x, lo, hi):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    m = 1 / np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** 6) / np.sqrt(1 + (f / hi) ** 6)
    return np.fft.irfft(X * m, len(x))


def noise(sec, lo, hi):
    y = band(rng.standard_normal(int(sec * SR)), lo, hi)
    return y / (np.abs(y).max() + 1e-9)


def attack(x, ms=3.0):
    n = min(len(x), int(SR * ms / 1000))
    x = x.copy()
    x[:n] *= np.linspace(0, 1, n)
    return x


class Bus:
    def __init__(self):
        self.b = np.zeros((N, 2))

    def add(self, sig, t0, gain=1.0, pan=0.0):
        i0 = int(round(t0 * SR))
        if i0 >= N or i0 < 0:
            return
        seg = sig[: N - i0]
        a = (pan + 1) * math.pi / 4
        self.b[i0:i0 + len(seg), 0] += seg * gain * math.cos(a)
        self.b[i0:i0 + len(seg), 1] += seg * gain * math.sin(a)


# ---------------------------------------------------------------- instruments
def dum():
    t = tt(0.4)
    f = 56 + 74 * np.exp(-t / 0.035)
    s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.14)
    click = noise(0.4, 700, 4500) * np.exp(-t / 0.005) * 0.35
    return attack(s + click, 1.0)


def tek(g=1.0):
    t = tt(0.16)
    s = noise(0.16, 2400, 9000) * np.exp(-t / 0.020) * 0.8
    s += np.sin(2 * np.pi * 1240 * t) * np.exp(-t / 0.032) * 0.36 + np.sin(2 * np.pi * 1910 * t) * np.exp(-t / 0.02) * 0.2
    return attack(s, 0.6) * g


def kick():
    t = tt(0.7)
    f = 41 + 115 * np.exp(-t / 0.045)
    return attack(np.tanh(1.7 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.26)), 1.0)


def shaker():
    t = tt(0.09)
    return attack(noise(0.09, 6500, 15000) * np.exp(-t / 0.026), 5.0)


def clap():
    t = tt(0.3)
    out = np.zeros_like(t)
    src = noise(0.3, 900, 3600)
    for off in (0.0, 0.011, 0.023):
        k = int(off * SR)
        out[k:] += src[: len(t) - k] * np.exp(-t[: len(t) - k] / 0.011)
    out += src * np.exp(-t / 0.085) * 0.35
    return out / np.abs(out).max()


def bass(f, sec=0.55):
    t = tt(sec)
    s = np.sin(2 * np.pi * f * t) + 0.42 * np.sin(4 * np.pi * f * t) * np.exp(-t / 0.2) + 0.16 * np.sin(6 * np.pi * f * t) * np.exp(-t / 0.1)
    return attack(s * np.exp(-t / 0.30), 5.0)


def string(f, sec, bright=0.45, decay=1.5):
    """One plucked string: a loop of noise that is averaged each time round (Karplus-Strong)."""
    n = int(round(SR / f))
    x = rng.uniform(-1, 1, n)
    for _ in range(1 + int(4 * (1 - bright))):
        x = 0.5 * (x + np.roll(x, 1))
    x -= x.mean()
    x /= np.abs(x).max()
    g = 10 ** (-3 * (n / SR) / decay)
    periods = int(sec * SR / n) + 2
    out = np.empty(periods * n)
    for k in range(periods):
        out[k * n:(k + 1) * n] = x
        x = g * (0.5 * x + 0.5 * np.roll(x, 1))
    return out[: int(sec * SR)]


def oud(f, sec=1.1, bright=0.45):
    """A double course: two strings a hair apart, through a small wooden body."""
    a = string(f, sec, bright)
    b = string(f, sec, bright * 0.9)
    idx = np.arange(len(b)) * 1.0022
    b = np.interp(idx, np.arange(len(b)), b, right=0.0)
    s = a + 0.85 * b
    S = np.fft.rfft(s)
    fr = np.fft.rfftfreq(len(s), 1 / SR)
    body = (1 + 0.9 * np.exp(-((fr - 260) / 150) ** 2) + 0.5 * np.exp(-((fr - 520) / 220) ** 2)) / np.sqrt(1 + (fr / 4200) ** 4)
    s = np.fft.irfft(S * body, len(s))
    t = tt(sec)[: len(s)]
    s *= np.minimum(1.0, (sec - t) / 0.03)
    return attack(s / np.abs(s).max(), 1.5)


def bell(f=1174.66):
    t = tt(1.6)
    s = np.sin(2 * np.pi * f * t + 1.6 * np.exp(-t / 0.25) * np.sin(2 * np.pi * f * 1.41 * t)) * np.exp(-t / 0.45)
    s += 0.4 * np.sin(2 * np.pi * f * 2.0 * t) * np.exp(-t / 0.2)
    return attack(s, 2.0)


def whoosh(sec, up=True, lo=(300, 1400), hi=(1400, 7000)):
    t = tt(sec)
    p = t / sec
    env = np.sin(np.pi * np.clip(p, 0, 1)) ** 2
    a, b = noise(sec, *lo), noise(sec, *hi)
    mix = p if up else 1 - p
    return (a * (1 - mix) + b * mix * 0.8) * env


def riser(sec):
    t = tt(sec)
    p = t / sec
    f = 380 * (4.2 ** p)
    s = 0.25 * np.sin(2 * np.pi * np.cumsum(f) / SR) * p ** 2
    s += noise(sec, 2500, 12000) * p ** 2.5 * 0.9
    return s


def clang():
    """A steel tray touching marble: a few partials that are not a chord, short."""
    t = tt(0.9)
    s = np.zeros_like(t)
    for f, g, tau in ((1387, 1.0, 0.22), (2210, 0.7, 0.30), (3170, 0.5, 0.18), (4480, 0.35, 0.14), (5830, 0.2, 0.1)):
        s += g * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) * np.exp(-t / tau)
    return attack(s / np.abs(s).max(), 0.5)


# ---------------------------------------------------------------- the arrangement
def build():
    drums, melody, low, fx, bells = Bus(), Bus(), Bus(), Bus(), Bus()
    D, T, K, SH, CL = dum(), tek(), kick(), shaker(), clap()
    b = lambda beats: beats * BEAT

    def groove(bar_start, claps=False, level=1.0):
        for pos in (0, 2):
            drums.add(D, b(bar_start + pos), 0.95 * level)
        for pos in (0.5, 1.5, 3):
            drums.add(T, b(bar_start + pos), 0.50 * level, pan=-0.25)
        for pos in (2.5, 3.5):
            drums.add(tek(0.6), b(bar_start + pos), 0.36 * level, pan=0.25)
        for i in range(16):
            drums.add(SH, b(bar_start + i * 0.25), (0.13 if i % 2 == 0 else 0.07) * level, pan=0.45)
        if claps:
            for pos in (1, 3):
                drums.add(CL, b(bar_start + pos), 0.26 * level, pan=0.1)
        low.add(bass(NOTE["D2"]), b(bar_start), 0.52 * level)
        low.add(bass(NOTE["D2"]), b(bar_start + 2), 0.46 * level)
        low.add(bass(NOTE["A1"], 0.35), b(bar_start + 3.5), 0.38 * level)

    def pluck(beat, note, beats=1.0, g=0.5, pan=-0.1):
        melody.add(oud(NOTE[note], max(0.5, beats * BEAT + 0.55)), b(beat), g, pan)

    def strum(beat, notes, g=0.5, gap=0.018):
        for i, nme in enumerate(notes):
            melody.add(oud(NOTE[nme], 1.9, 0.55), b(beat) + i * gap, g * (0.9 ** i), pan=-0.15 + 0.08 * i)

    def tremolo(beat, note, beats, g0, g1):
        n = int(beats * BEAT / 0.075)
        for i in range(n):
            melody.add(oud(NOTE[note], 0.3, 0.6), b(beat) + i * 0.075, lerp(g0, g1, i / max(1, n - 1)) * (1.0 if i % 2 == 0 else 0.8))

    def lerp(a, c, p):
        return a + (c - a) * p

    # bar 1: the word, the tray lands, a roll into the groove
    strum(0, ("D3", "A3", "D4"), 0.50)
    low.add(bass(NOTE["D2"], 0.8), 0.0, 0.5)
    drums.add(T, 0.0, 0.5)
    fx.add(whoosh(0.34, up=False, lo=(120, 700), hi=(700, 5000)), 0.27, 0.55)
    drums.add(K, 0.6, 1.0)
    fx.add(noise(0.4, 70, 900) * np.exp(-tt(0.4) / 0.09), 0.6, 0.75)
    fx.add(clang(), 0.6, 0.085, pan=0.1)
    low.add(bass(NOTE["D2"], 0.9), 0.6, 0.5)
    drums.add(T, b(2), 0.34, pan=-0.25)
    drums.add(tek(0.6), b(2.5), 0.28, pan=0.25)
    drums.add(D, b(3), 0.8)                       # the headline
    for i, g in enumerate((0.26, 0.34, 0.44)):
        drums.add(T, b(3.25 + 0.25 * i), g, pan=-0.2 + 0.2 * i)
    pluck(3, "A3", 0.5, 0.40)
    pluck(3.5, "C4", 0.5, 0.42)

    # bars 2 to 4: the groove and the tune
    groove(4)
    groove(8, claps=True)
    groove(12, claps=True)
    drums.add(K, b(4), 0.8)
    drums.add(K, b(8), 0.7)
    drums.add(K, b(12), 0.7)
    for beat, note, dur in ((4, "D4", 1), (5, "F#4", .5), (5.5, "G4", .5), (6, "A4", 1), (7, "G4", .5), (7.5, "F#4", .5),
                            (8, "Eb4", 1), (9, "F#4", .5), (9.5, "Eb4", .5), (10, "D4", 1.5), (11.5, "A3", .5),
                            (12, "A4", .5), (12.5, "Bb4", .5), (13, "A4", 1), (14, "G4", .5), (14.5, "F#4", .5),
                            (15, "Eb4", .5), (15.5, "F#4", .5)):
        pluck(beat, note, dur, 0.50 if beat == int(beat) else 0.42)
    fx.add(whoosh(0.22), 2.4 - 0.12, 0.22)
    fx.add(whoosh(0.30), 4.8 - 0.20, 0.42)
    fx.add(whoosh(0.26, up=False), 6.0 - 0.14, 0.36, pan=-0.3)
    for i, tm in enumerate((7.2, 7.5, 7.8)):
        fx.add(whoosh(0.24, up=i % 2 == 0), tm - 0.04, 0.30, pan=0.5 if i % 2 == 0 else -0.5)
    fx.add(whoosh(0.34, up=False), 9.6 - 0.06, 0.34)

    # bar 5: three views on three beats, then a rise
    for beat in (16, 17, 18):
        drums.add(D, b(beat), 0.9)
        drums.add(T, b(beat + 0.5), 0.40, pan=-0.25)
        low.add(bass(NOTE["D2"]), b(beat), 0.48)
    drums.add(K, b(16), 0.7)
    strum(16, ("D4", "A4", "D5"), 0.44)
    pluck(17, "D5", 1, 0.46)
    tremolo(18, "A4", 1, 0.22, 0.34)
    tremolo(19, "D5", 1, 0.32, 0.50)
    for i in range(8):
        drums.add(tek(0.7), b(19 + i * 0.125), 0.16 + 0.045 * i, pan=-0.3 + 0.08 * i)
    for i in range(16):
        drums.add(SH, b(16 + i * 0.25), 0.10 if i % 2 == 0 else 0.06, pan=0.45)
    fx.add(riser(1.2), b(18), 0.26)

    # bar 6 and the last hit: the end card
    drums.add(K, b(20), 1.0)
    fx.add(noise(1.4, 3000, 13000) * np.exp(-tt(1.4) / 0.35), b(20), 0.20)      # a splash of cymbal
    fx.add(whoosh(0.5, up=False, lo=(90, 500), hi=(500, 3000)), b(20) - 0.05, 0.45)
    strum(20, ("D3", "A3", "D4", "F#4", "A4"), 0.52)
    groove(20, claps=True, level=0.92)
    for beat, note, dur in ((21, "A4", .5), (21.5, "G4", .5), (22, "F#4", 1), (23, "Eb4", 1)):
        pluck(beat, note, dur, 0.46)
    bells.add(bell(), b(22), 0.16, pan=0.2)
    bells.add(bell(1760.0), b(22) + 0.09, 0.07, pan=-0.2)
    drums.add(K, b(24), 0.95)
    drums.add(D, b(24), 0.8)
    strum(24, ("D3", "A3", "D4"), 0.56)
    low.add(bass(NOTE["D2"], 0.9), b(24), 0.55)

    # a quiet drone under it all
    t = tt(DUR)
    dr = (np.sin(2 * np.pi * 146.83 * t) + 0.6 * np.sin(2 * np.pi * 220.4 * t) + 0.35 * np.sin(2 * np.pi * 293.3 * t))
    dr *= (0.75 + 0.25 * np.sin(2 * np.pi * 0.35 * t)) * np.clip((t - 1.2) / 1.5, 0, 1) * np.clip((DUR - t) / 0.8, 0, 1)
    pad = np.stack([dr, np.roll(dr, 37)], 1) * 0.028

    # a small room around the strings, the bells and a little of the drums
    ir_t = tt(1.1)
    room = []
    for _ in range(2):
        ir = band(rng.standard_normal(len(ir_t)), 280, 5200) * np.exp(-ir_t / 0.30)
        room.append(ir / np.sqrt((ir ** 2).sum()))
    send = melody.b * 0.9 + bells.b * 1.2 + drums.b * 0.22 + fx.b * 0.45
    wet = np.zeros_like(send)
    L = N + len(ir_t)
    for ch in range(2):
        wet[:, ch] = np.fft.irfft(np.fft.rfft(send[:, ch], L) * np.fft.rfft(room[ch], L), L)[:N]
    for name, bus in (("drums", drums), ("melody", melody), ("low", low), ("fx", fx), ("bells", bells)):
        print(f"  {name:7s} rms {20 * math.log10(float(np.sqrt((bus.b ** 2).mean())) + 1e-9):6.1f} dBFS")
    mix = drums.b * 0.80 + melody.b * 1.70 + low.b * 0.62 + fx.b * 0.8 + bells.b + pad + wet * 0.34
    # clean the bottom, hold the peaks softly, end without a click
    for ch in range(2):
        X = np.fft.rfft(mix[:, ch])
        f = np.fft.rfftfreq(N, 1 / SR)
        mix[:, ch] = np.fft.irfft(X / np.sqrt(1 + (28 / np.maximum(f, 1e-3)) ** 8), N)
    mix = np.tanh(mix * 1.15) / np.tanh(1.15)
    tfade = np.arange(N) / SR
    mix *= np.clip((DUR - tfade) / 0.12, 0, 1)[:, None]
    mix *= 0.80 / np.abs(mix).max()
    return mix


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
    os.makedirs(out, exist_ok=True)
    m = build()
    rms = 20 * math.log10(float(np.sqrt((m ** 2).mean())) + 1e-9)
    print(f"peak {np.abs(m).max():.3f}, rms {rms:.1f} dBFS")
    with wave.open(os.path.join(out, "music.wav"), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(m, -1, 1) * 32767).astype("<i2").tobytes())
