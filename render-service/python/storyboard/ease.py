# Easing and timing helpers, exactly as the reference reel (render_dish2.py) defines them.


def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def prog(t, a, b): return clamp((t - a) / (b - a))
def lerp(a, b, k): return a + (b - a) * k
def eoc(x): return 1 - (1 - x) ** 3
def eic(x): return x ** 3
def eio(x): return 4 * x ** 3 if x < .5 else 1 - (-2 * x + 2) ** 3 / 2


def eob(x, s=1.9):
    c3 = s + 1
    return 1 + c3 * (x - 1) ** 3 + s * (x - 1) ** 2


def eob_peak(s=1.9):
    """The largest scale eob(x, s) reaches (its overshoot), to size a text that pops in."""
    u = -2 * s / (3 * (s + 1))
    return 1 + (s + 1) * u ** 3 + s * u ** 2


def r6(x):
    """A time computed from a scene start plus an offset, rounded so it is the same float as the literal it stands for."""
    return round(x + 0.0, 6)


def drop_times(txt, t0, every):
    """When each character of a number starts dropping in: one after the other in writing order, spaces skipped."""
    return [t0 + j * every for j in range(sum(1 for ch in txt if not ch.isspace()))]


def drop_end(txt, t0, every, dur=.28):
    """When the last character of a dropping number has landed."""
    ts = drop_times(txt, t0, every)
    return (ts[-1] if ts else t0) + dur
