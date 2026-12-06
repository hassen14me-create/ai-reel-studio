# Effects for the sound library: reverb (a generated room or hall, convolved), delay (echoes on the beat), EQ and a
# filter sweep, saturation, stereo width, ducking, and the loudness meter and true-peak limiter of the master.
# Every effect takes and returns float samples, (n,) or (n, 2), at core.SR; all of them are seeded or deterministic.
import math

import numpy as np

from .core import SR, filt, highpass, lowpass, peak, shelf


# ---------- loudness (ITU-R BS.1770: K-weighting, 400 ms blocks, gated) ----------
def _k_response(n, sr):
    """The K-weighting filter's complex response on an rfft grid of length n (the standard's two biquads)."""
    w = 2 * np.pi * np.fft.rfftfreq(n, 1 / sr) / sr
    z = np.exp(-1j * w)

    def biquad(b, a): return (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)
    K = math.tan(math.pi * 1681.974450955533 / sr)
    Vh, Q = 10 ** (3.999843853973347 / 20), .7071752369554196
    Vb = Vh ** .4996667741545416
    a0 = 1 + K / Q + K * K
    shelf = biquad([(Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0],
                   [1, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0])
    K, Q = math.tan(math.pi * 38.13547087602444 / sr), .5003270373238773
    a0 = 1 + K / Q + K * K
    hp = biquad([1, -2, 1], [1, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0])
    return shelf * hp


def lufs(x, sr):
    """Integrated loudness of (n,) or (n, ch) samples, in LUFS (-inf for silence)."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1: x = x[:, None]
    n = len(x)
    if n < int(.4 * sr): return float("-inf")
    H = _k_response(n, sr)
    y = np.fft.irfft(np.fft.rfft(x, axis=0) * H[:, None], n, axis=0)
    blk, step = int(.4 * sr), int(.1 * sr)
    c = np.vstack([np.zeros((1, x.shape[1])), np.cumsum(y * y, axis=0)])
    starts = np.arange(0, n - blk + 1, step)
    z = ((c[starts + blk] - c[starts]) / blk).sum(1)
    l = -.691 + 10 * np.log10(z + 1e-20)
    z = z[l > -70]
    if not len(z): return float("-inf")
    rel = -.691 + 10 * np.log10(z.mean()) - 10
    z = z[-.691 + 10 * np.log10(z) > rel]
    return float(-.691 + 10 * np.log10(z.mean()))


def k_power(x, sr):
    """K-weighted mean power, ungated (how loud a part is to the ear, relative to the others)."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1: x = x[:, None]
    n = len(x)
    y = np.fft.irfft(np.fft.rfft(x, axis=0) * _k_response(n, sr)[:, None], n, axis=0)
    return float(np.mean(np.sum(y * y, axis=1)))


def true_peak(x, sr, over=4):
    """The highest sample of (n, ch) samples upsampled `over` times (band-limited, by FFT), in dBTP."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1: x = x[:, None]
    n = len(x)
    X = np.fft.rfft(x, axis=0)
    y = np.fft.irfft(X, n * over, axis=0) * over
    return float(20 * np.log10(np.max(np.abs(y)) + 1e-20))


def _run_min(v, w):
    """The minimum of v over [i - w, i + w] for every i (van Herk / Gil-Werman, in blocks of 2w + 1)."""
    k = 2 * w + 1
    n = len(v)
    p = np.concatenate([np.full(w, np.inf), v, np.full(w + (-(n + 2 * w) % k) + k, np.inf)])
    blocks = p.reshape(-1, k)
    g = np.minimum.accumulate(blocks, axis=1).ravel()
    h = np.minimum.accumulate(blocks[:, ::-1], axis=1)[:, ::-1].ravel()
    i = np.arange(n)
    return np.minimum(h[i], g[i + k - 1])


def master(x, sr, target=-14.0, ceiling=-2.0, over=4, tries=6):
    """(n, ch) samples to `target` LUFS with no sample above `ceiling` dBTP: a gain, then a look-ahead peak limiter on the
    upsampled peaks (6 ms either side); measured again, the limit lowered if a peak between samples still pokes over,
    the gain made up if limiting ate loudness."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1: x = x[:, None]
    w = int(.006 * sr)
    gain_db, lim_db = target - lufs(x, sr), ceiling
    for _ in range(tries):
        y = x * 10 ** (gain_db / 20)
        up = np.fft.irfft(np.fft.rfft(y, axis=0), len(y) * over, axis=0) * over
        pk = np.abs(up).max(1).reshape(len(y), over).max(1)
        need = np.minimum(1.0, 10 ** (lim_db / 20) / np.maximum(pk, 1e-20))
        g = _run_min(need, w)
        g = np.convolve(np.pad(g, (w // 2 + w % 2, w // 2), mode="edge"), np.ones(w + 1) / (w + 1), "valid")   # smooth (no sag at the ends), still at or under the need at a peak
        g = np.minimum(g, _run_min(need, w // 2))
        y = y * g[:, None]
        tp, lv = true_peak(y, sr, over), lufs(y, sr)
        if tp > ceiling + 1e-3: lim_db -= tp - ceiling + .02
        elif abs(target - lv) >= .1: gain_db += target - lv
        else: break
    return y, {"lufs": round(lv, 2), "true_peak": round(tp, 2), "gain_db": round(gain_db, 2), "limit_db": round(lim_db, 2),
               "limited_ms": round(float((g < .999).sum()) / sr * 1000, 1)}




# ---------- space ----------
def room_ir(rt60=1.2, predelay=.015, damp=.5, early=6, width=1.0, seed=11):
    """A stereo impulse response: a few early reflections, then a decaying noise tail that darkens as it decays."""
    rng = np.random.default_rng(seed)
    n = int((predelay + rt60 * 1.1) * SR)
    t = np.arange(n) / SR
    ir = np.zeros((n, 2))
    for k in range(early):
        d = predelay * .4 + rng.uniform(.004, .045) * (1 + k / early)
        i = int(d * SR)
        if i < n: ir[i] += rng.uniform(.25, .6) * (1 - k / (early + 1)) * np.array([rng.uniform(.4, 1), rng.uniform(.4, 1)])
    tail = rng.standard_normal((n, 2))
    tail = tail.mean(1, keepdims=True) * (1 - width) + tail * width        # width 0: the same tail on both sides
    env = np.exp(-6.9 * np.clip(t - predelay, 0, None) / rt60) * (t >= predelay)
    dark = filt(tail, lambda f: lowpass(f, 2500 + 6000 * (1 - damp), 1))
    w = 1 - np.exp(-t / max(.05, rt60 * (1 - damp) * .5))
    tail = (tail * (1 - w)[:, None] + dark * w[:, None]) * env[:, None]
    ir += tail * .12
    return ir / np.sqrt(np.sum(ir ** 2) / 2)


def convolve(x, ir):
    """Stereo convolution by FFT: the input's mid through each channel of the IR."""
    m = x.mean(1) if x.ndim == 2 else x
    n = len(m) + len(ir) - 1
    N = 1 << (n - 1).bit_length()
    M = np.fft.rfft(m, N)
    out = np.stack([np.fft.irfft(M * np.fft.rfft(ir[:, c], N), N)[:len(m)] for c in range(2)], 1)
    return out


def reverb(x, rt60=1.2, predelay=.015, damp=.5, width=1.0, low_cut=180, seed=11):
    """The wet signal of a room (rt60 s to fall 60 dB), its low end cut so the bass stays dry."""
    ir = room_ir(rt60, predelay, damp, width=width, seed=seed)
    return filt(convolve(x, ir), lambda f: highpass(f, low_cut, 1))


def delay(x, seconds, feedback=.35, repeats=5, tone=3500, pingpong=True):
    """Echoes every `seconds`, each quieter and darker; alternating sides when pingpong."""
    x = x if x.ndim == 2 else np.stack([x, x], 1)
    out = np.zeros_like(x)
    d = int(seconds * SR)
    cur = x.mean(1)
    for k in range(1, repeats + 1):
        cur = filt(cur, lambda f: lowpass(f, tone, 1)) * feedback
        if k * d >= len(x): break
        side = (k % 2) if pingpong else None
        seg = cur[:len(x) - k * d]
        if side is None: out[k * d:, :] += seg[:, None]
        else: out[k * d:, side] += seg * 1.2; out[k * d:, 1 - side] += seg * .3
    return out


# ---------- tone ----------
def eq(x, low_cut=None, high_cut=None, peaks=(), low_shelf=None, high_shelf=None):
    """A static EQ: low/high cut (Hz), peaks [(Hz, dB, Q)], shelves (Hz, dB)."""
    def H(f):
        h = np.ones_like(f)
        if low_cut: h = h * highpass(f, low_cut, 2)
        if high_cut: h = h * lowpass(f, high_cut, 2)
        for fc, g, q in peaks: h = h * peak(f, fc, g, q)
        if low_shelf: h = h * shelf(f, low_shelf[0], low_shelf[1], high=False)
        if high_shelf: h = h * shelf(f, high_shelf[0], high_shelf[1], high=True)
        return h
    return filt(x, H)


def sweep(x, t0, t1, f_from, f_to, kind="lowpass", frame=2048):
    """A filter whose cutoff glides from f_from to f_to between t0 and t1 (s), held before and after (STFT, overlap-add)."""
    mono = x.ndim == 1
    y = x[:, None] if mono else x
    hop = frame // 4
    win = np.hanning(frame)
    pad = np.vstack([np.zeros((frame, y.shape[1])), y, np.zeros((frame, y.shape[1]))])
    out = np.zeros_like(pad)
    norm = np.zeros(len(pad))
    f = np.fft.rfftfreq(frame, 1 / SR)
    resp = lowpass if kind == "lowpass" else highpass
    for a in range(0, len(pad) - frame, hop):
        tc = (a + frame / 2 - frame) / SR
        u = min(1.0, max(0.0, (tc - t0) / max(1e-6, t1 - t0)))
        fc = f_from * (f_to / f_from) ** u
        X = np.fft.rfft(pad[a:a + frame] * win[:, None], axis=0)
        out[a:a + frame] += np.fft.irfft(X * resp(f, fc, 2)[:, None], frame, axis=0) * win[:, None]
        norm[a:a + frame] += win ** 2
    out = out / np.maximum(norm, 1e-9)[:, None]
    out = out[frame:frame + len(y)]
    return out[:, 0] if mono else out


def saturate(x, drive=1.5):
    """Soft clipping (tanh), the level kept for quiet signals."""
    if drive <= 1e-6: return x
    return np.tanh(x * drive) / drive


def width(x, amount=1.0):
    """Stereo width: 0 mono, 1 as is, above 1 wider (mid/side)."""
    m, s = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    return np.stack([m + s * amount, m - s * amount], 1)


def duck(n, times, depth_db=4.0, attack=.005, hold=.06, release=.18):
    """A gain curve that dips by depth_db at each time (sidechain pumping, or the music under a big hit)."""
    env = np.ones(n)
    low = 10 ** (-depth_db / 20)
    a, h, r = (max(1, int(v * SR)) for v in (attack, hold, release))
    shape = np.concatenate([np.linspace(1, low, a), np.full(h, low), 1 - (1 - low) * np.exp(-np.arange(r) / (r / 4))])
    for t in times:
        i = int(t * SR)
        j = min(n, i + len(shape))
        if 0 <= i < j: env[i:j] = np.minimum(env[i:j], shape[:j - i])
    return env
