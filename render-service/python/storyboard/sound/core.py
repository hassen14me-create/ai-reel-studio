# The sound library's core: the sample rate, note names (with quarter tones), envelopes, panning, FFT filters, and the
# Instrument base class with its registry. An instrument is a small module in sound/instruments/ that subclasses
# Instrument, sets `name` and `defaults`, implements note() (plucked and struck), phrase() (legato: one voice through a
# line of notes) or hit() (drums), and is decorated with @register. Everything is numpy, vectorized, seeded.
import importlib
import math
import pkgutil
import re

import numpy as np

SR = 44100
_LETTER = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_ACC = {"": 0, "b": -1, "bb": -2, "#": 1, "q": -.5, "t": .5}           # q: a quarter tone flat (Eq = E half-flat), t: sharp
_NOTE = re.compile(r"([A-G])(bb|b|#|q|t)?(-?\d)$")


def semis(name):
    """"D4" -> 62 (MIDI numbering; quarter tones as .5)."""
    m = _NOTE.match(name)
    if not m: raise ValueError(f"note {name!r}: a letter, an accidental (b, #, q quarter-flat, t quarter-sharp), an octave")
    return _LETTER[m.group(1)] + _ACC[m.group(2) or ""] + 12 * (int(m.group(3)) + 1)


def hz(name):
    return 440.0 * 2 ** ((semis(name) - 69) / 12) if isinstance(name, str) else float(name)


def name_of(semitone):
    """The nearest note name for a semitone number (for reports)."""
    s = round(semitone * 2) / 2
    base = math.floor(s)
    names = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
    return names[int(base) % 12] + ("q" if s != base else "") + str(int(base) // 12 - 1)


def t_axis(n):
    return np.arange(n) / SR


def adsr(n, attack=.005, decay=.1, sustain=1.0, release=.05, hold=None):
    """Attack, decay to the sustain level, hold until `hold` seconds (default: until the release), release to 0."""
    t = t_axis(n)
    end = n / SR
    hold = end - release if hold is None else min(hold, end - release)
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    d = sustain + (1 - sustain) * np.exp(-np.clip(t - attack, 0, None) / max(decay, 1e-4))
    r = np.clip((end - t) / max(release, 1e-4), 0, 1) if release else 1.0
    return a * d * np.where(t > hold, r, 1.0) if release else a * d


def decay_env(n, attack=.002, tau=.3):
    t = t_axis(n)
    return np.clip(t / max(attack, 1e-4), 0, 1) * np.exp(-t / tau)


def pan(x, p):
    """Mono -> stereo at p in [-1, 1] (constant power); stereo passes through (balance by p)."""
    a = (p + 1) * math.pi / 4
    if x.ndim == 2: return x * np.array([math.cos(a), math.sin(a)]) * math.sqrt(2)
    return np.stack([x * math.cos(a), x * math.sin(a)], 1) * math.sqrt(2)


# ---------- FFT filters (zero phase, whole signals) ----------
def freqs(n):
    return np.fft.rfftfreq(n, 1 / SR)


def lowpass(f, fc, order=2):
    return 1 / np.sqrt(1 + (f / fc) ** (2 * order))


def highpass(f, fc, order=2):
    return 1 / np.sqrt(1 + (fc / np.maximum(f, 1e-3)) ** (2 * order))


def bandpass(f, fc, q=1.0):
    x = np.maximum(f, 1e-3) / fc
    return 1 / np.sqrt(1 + q * q * (x - 1 / x) ** 2)


def peak(f, fc, gain_db, q=1.0):
    return 1 + (10 ** (gain_db / 20) - 1) * bandpass(f, fc, q) ** 2


def shelf(f, fc, gain_db, high=True):
    w = (f / fc) ** 2
    s = w / (1 + w) if high else 1 / (1 + w)
    return 1 + (10 ** (gain_db / 20) - 1) * s


def filt(x, response):
    """Apply a magnitude response (a function of the frequency axis) to a mono or stereo signal."""
    n = len(x)
    if n < 2: return x
    H = response(freqs(n))
    X = np.fft.rfft(x, axis=0)
    return np.fft.irfft(X * (H[:, None] if x.ndim == 2 else H), n, axis=0)


def noise(n, rng, color=None):
    """White noise, or shaped by `color` (a response function)."""
    x = rng.standard_normal(n)
    return filt(x, color) if color else x


def saw(phase, dt):
    """A band-limited sawtooth (PolyBLEP) from a phase in cycles [0, 1) and its per-sample step."""
    p = phase % 1.0
    y = 2 * p - 1
    dt = np.maximum(dt, 1e-9)
    a = p < dt
    x = p[a] / dt[a] if np.ndim(dt) else p[a] / dt
    y[a] -= 2 * x - x * x - 1
    b = p > 1 - dt
    x = (p[b] - 1) / (dt[b] if np.ndim(dt) else dt)
    y[b] -= x * x + 2 * x + 1
    return y


# ---------- instruments ----------
REGISTRY = {}


def register(cls):
    if not cls.name: raise ValueError(f"{cls.__name__}: an instrument needs a name")
    REGISTRY[cls.name] = cls
    return cls


class Instrument:
    """One instrument with its own parameters. Subclasses set `name`, `defaults` (every parameter with its default) and
    `kind`: "pluck" (note()), "legato" (phrase()) or "drum" (hit()). Each call gets the arranger's random generator, so
    a render is the same every time for the same seed."""
    name = ""
    kind = "pluck"
    defaults = {}
    strokes = ()                                      # a drum's strokes, by letter

    def __init__(self, **params):
        unknown = set(params) - set(self.defaults)
        if unknown: raise ValueError(f"{self.name}: unknown parameters {sorted(unknown)} (known: {sorted(self.defaults)})")
        self.p = {**self.defaults, **params}
        self._cache = {}

    def note(self, f, dur, vel, rng, orn=None):
        raise NotImplementedError(f"{self.name} is not played note by note")

    def phrase(self, notes, rng):
        raise NotImplementedError(f"{self.name} does not play legato lines")

    def hit(self, stroke, vel, rng):
        raise NotImplementedError(f"{self.name} is not a drum")

    def cached(self, key, make):
        if key not in self._cache: self._cache[key] = make()
        return self._cache[key]


def load_all():
    from . import instruments
    for m in pkgutil.iter_modules(instruments.__path__):
        if not m.name.startswith("_"): importlib.import_module(f"{instruments.__name__}.{m.name}")
    return REGISTRY


def make(name, **params):
    load_all()
    if name not in REGISTRY: raise ValueError(f"no instrument {name!r} (known: {', '.join(sorted(REGISTRY))})")
    return REGISTRY[name](**params)
