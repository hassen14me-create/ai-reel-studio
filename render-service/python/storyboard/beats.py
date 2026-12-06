# The beat tracker, numpy only: for an audio file Hassan drops in, its tempo, first beat, bar starts and time signature,
# the drop, the sections, a loopable span, the ending and the key note. track.py turns this into a draft track.json that
# is not used until he has listened to its preview (clicks on the beats, a hit on the drop) and marked it checked.
# It assumes a steady tempo (music made to a click, as library tracks and loops are) and reports how far the onsets
# stray from one steady grid ("timing_spread_ms"), so a drifting live recording shows up before it is used.
import math
import subprocess

import numpy as np

SR = 22050                       # analysis rate
HOP = 256                        # 11.6 ms per frame
NFFT = 1024
FPS = SR / HOP
LAG = -.005                      # how long after a beat the onset envelope's grid sits (-12 ms on clicks, -5 ms on drums)
PC = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


class AudioError(Exception):
    pass


def decode(path, sr=SR, channels=1):
    """Any file ffmpeg reads -> float samples at `sr` ((n,) mono, (n, channels) otherwise)."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-f", "f32le", "-ac", str(channels), "-ar", str(sr), "pipe:1"],
                       capture_output=True)
    if p.returncode or not p.stdout:
        raise AudioError(f"could not read {path}: {p.stderr.decode(errors='replace').strip()[-300:] or 'no audio'}")
    x = np.frombuffer(p.stdout, "<f4").astype(np.float64)
    return x.reshape(-1, channels) if channels > 1 else x


# loudness and the master's limiter live with the sound library's effects (used here and by track mode)
from .sound.effects import _k_response, lufs, master, true_peak  # noqa: E402,F401


# ---------- analysis ----------
def _spectrogram(y):
    y = np.pad(y, NFFT // 2)
    n = 1 + (len(y) - NFFT) // HOP
    win = np.hanning(NFFT)
    out = np.empty((n, NFFT // 2 + 1))
    for a in range(0, n, 2048):
        b = min(n, a + 2048)
        idx = (np.arange(a, b) * HOP)[:, None] + np.arange(NFFT)[None]
        out[a:b] = np.abs(np.fft.rfft(y[idx] * win, axis=1)) ** 2
    return out


def _mel_bank(nb=40, lo=30.0, hi=8000.0):
    f = np.fft.rfftfreq(NFFT, 1 / SR)
    mel = lambda v: 2595 * np.log10(1 + v / 700)
    pts = 700 * (10 ** (np.linspace(mel(lo), mel(hi), nb + 2) / 2595) - 1)
    fb = np.zeros((nb, len(f)))
    for k in range(nb):
        a, c, b = pts[k], pts[k + 1], pts[k + 2]
        fb[k] = np.clip(np.minimum((f - a) / (c - a), (b - f) / (b - c)), 0, None)
    return fb, pts[1:-1]


def _fine_chroma(y, nfft=4096, hop=512, lo=80.0, hi=1000.0):
    """Pitch classes from a long window (5.4 Hz bins, fine enough for bass notes): (frames, 12), frames per second."""
    yp = np.pad(y, nfft // 2)
    n = 1 + (len(yp) - nfft) // hop
    win = np.hanning(nfft)
    f = np.fft.rfftfreq(nfft, 1 / SR)
    ok = np.nonzero((f >= lo) & (f <= hi))[0]
    pc = (np.round(12 * np.log2(f[ok] / 440.0)).astype(int) % 12 + 9) % 12
    M = np.zeros((len(ok), 12))
    M[np.arange(len(ok)), pc] = 1
    out = np.zeros((n, 12))
    for a in range(0, n, 512):
        b = min(n, a + 512)
        idx = (np.arange(a, b) * hop)[:, None] + np.arange(nfft)[None]
        out[a:b] = (np.abs(np.fft.rfft(yp[idx] * win, axis=1))[:, ok] ** 2) @ M
    return out, SR / hop


def _smooth(x, sigma):
    r = int(4 * sigma) + 1
    k = np.exp(-.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    return np.convolve(x, k / k.sum(), "same")


def features(y):
    """Frame features of a mono signal at SR: onset envelopes (all bands, below 200 Hz), level, mel bands, chroma."""
    P = _spectrogram(y)
    fb, centres = _mel_bank()
    M = P @ fb.T
    ref = np.percentile(M, 99.5) + 1e-20
    L = np.log10(M / ref + 1e-5)                                           # a -50 dB floor: silence makes no onsets
    flux = np.maximum(0.0, np.diff(L, axis=0, prepend=L[:1]))
    full, low = flux.mean(1), flux[:, centres < 200].mean(1)
    trend = np.convolve(full, np.ones(17) / 17, "same")                     # sustained noise is not an onset
    o = np.maximum(0.0, full - trend)
    e = P.sum(1)
    return {"onset": o, "low": low, "db": 10 * np.log10(e / (e.max() + 1e-20) + 1e-12),
            "low_db": 10 * np.log10(P[:, :10].sum(1) / (e.max() + 1e-20) + 1e-12),       # below ~200 Hz
            "high_db": 10 * np.log10(P[:, 186:].sum(1) / (e.max() + 1e-20) + 1e-12),    # above ~4 kHz
            "mel": L, "n": len(P)}


def _at(env, pos):
    return np.interp(pos, np.arange(len(env)), env, left=0, right=0)


def _comb(env, P, phis):
    """Mean of env at phi + k P (frames), for each phi."""
    K = max(1, int((len(env) - 1 - np.max(phis)) // P) + 1)
    return _at(env, np.asarray(phis)[:, None] + P * np.arange(K)[None]).mean(1)


def _tempo_guess(o):
    x = o - o.mean()
    n = len(x)
    F = np.fft.rfft(x, 2 * n)
    ac = np.fft.irfft(F * np.conj(F))[:n]
    ac /= ac[0] + 1e-20
    bpm = np.arange(40.0, 240.01, .25)
    lag = 60 * FPS / bpm
    A = _at(ac, lag) + .5 * _at(ac, 2 * lag)
    score = A * np.exp(-.5 * (np.log2(bpm / 120) / 1.0) ** 2)
    return float(bpm[np.argmax(score)])


def _fit(env, P0, span=.03, coarse=True, ph0=None):
    """The steady grid (period P, phase ph, in frames) that lands most onset strength on its beats."""
    best = (-1.0, P0, 0.0)
    if coarse:
        for P in P0 * (1 + np.arange(-span, span + 1e-9, .001)):
            phis = np.arange(0, P, .5)
            m = _comb(env, P, phis)
            j = int(m.argmax())
            if m[j] > best[0]: best = (float(m[j]), float(P), float(phis[j]))
        P0, ph0 = best[1], best[2]
    for P in P0 * (1 + np.arange(-.0015, .0015 + 1e-9, .0001)):
        phis = np.clip(ph0 + np.arange(-1.5, 1.51, .05), 0, None)
        m = _comb(env, P, phis)
        j = int(m.argmax())
        if m[j] > best[0] or not coarse and best[0] < 0: best = (float(m[j]), float(P), float(phis[j]))
    return best[1], best[2]


def _level(env, low, P, ph):
    """Pick the beat among the metrical levels: twice as fast when the half-beats are as strong as the beats, half as
    fast when every other beat is weak; in threes rather than twos (or the other way) when the low drums say so (a 6/8
    beat is three eighths, the kick or doum on each one)."""
    for _ in range(3):
        base = _comb(low, P, np.arange(0, P, .5)).max()
        for r in (1.5, 1 / 1.5):
            Q = P * r
            if 50 <= 60 * FPS / Q <= 200 and _comb(low, Q, np.arange(0, Q, .5)).max() > 1.3 * base: break
        else: Q = None
        if Q:
            P, ph = _fit(env, Q, span=.01)
            continue
        on, half = _comb(env, P, [ph])[0], _comb(env, P, [ph + P / 2])[0]
        if half >= .9 * on and 60 * FPS / (P / 2) <= 200:
            P /= 2
            continue
        even, odd = _comb(env, 2 * P, [ph])[0], _comb(env, 2 * P, [ph + P])[0]
        if min(even, odd) < .5 * max(even, odd) and 60 * FPS / (2 * P) >= 50:
            ph = ph if even >= odd else ph + P
            P *= 2
            continue
        break
    return P, ph


def _downbeat(cues, per):
    """Which beat of the bar is the first: each cue votes, bar by bar, for the beat it is strongest on, and counts as much
    as it agrees with itself from bar to bar. A cue that moves on every beat (a melody's notes) or is alike on every beat
    (a doum on both beats of 6/8) then drops out instead of outvoting the cues that do mark the bar."""
    score = np.zeros(per)
    for v in cues:
        votes = np.zeros(per)
        for b in range(len(v) // per):
            seg = v[b * per:(b + 1) * per]
            if seg.max() > 1e-9 and np.sum(seg == seg.max()) == 1: votes[int(np.argmax(seg))] += 1
        if not votes.sum(): continue
        share = votes / votes.sum()
        score += max(0.0, (share.max() - 1 / per) / (1 - 1 / per)) * share
    return int(np.argmax(score))


def _per(frames_of, values, reduce=np.mean):
    return np.array([reduce(values[a:b]) if b > a else reduce(values[max(0, a - 1):a + 1]) for a, b in frames_of])


def _cos(a, b):
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-20))


def analyze(path, meter=None):
    """Everything a track.json needs, measured; meter: "4/4", "3/4" or "6/8" to override the guess."""
    y = decode(path)
    length = len(y) / SR
    if length < 2: raise AudioError(f"{path}: {length:.1f} s of audio, too short to find a beat")
    F = features(y)
    o, n = F["onset"], F["n"]
    os_ = _smooth(o, 1.5)                                               # tolerates a few ms of human timing
    bpm0 = _tempo_guess(o)
    P, ph = _fit(os_, 60 * FPS / bpm0)
    P, ph = _level(os_, _smooth(F["low"], 1.5), P, ph)
    P, ph = _fit(os_, P, coarse=False, ph0=ph)
    # simple (beats in halves) or compound (beats in thirds) time
    on = _comb(os_, P, [ph])[0]
    halves = _comb(os_, P, [ph + P / 2])[0]
    thirds = (_comb(os_, P, [ph + P / 3])[0] + _comb(os_, P, [ph + 2 * P / 3])[0]) / 2
    guess = "6/8" if thirds > 1.25 * halves and thirds > .15 * on else "4/4"
    meter = meter or guess
    per_bar = {"4/4": 4, "3/4": 3, "6/8": 2}[meter]
    beat_s = P / FPS
    t_of = lambda fr: fr / FPS - LAG
    # the first beat: the first one where the sound has started (within 50 dB of the loudest; a fade-in counts from its start)
    start = float(np.argmax(F["db"] > -50)) / FPS
    k0 = math.ceil((start - min(.1, beat_s / 4) - t_of(ph)) / beat_s - 1e-9)
    beats = [t_of(ph) + k * beat_s for k in range(k0, int((length - t_of(ph)) / beat_s) + 1)]
    beats = [max(0.0, b) for b in beats if -.03 <= b < length - .02]
    if len(beats) < 2 * per_bar: raise AudioError(f"{path}: too few beats found ({len(beats)})")
    # the downbeat: the low drums, all onsets, the chords, the bass notes and the level, each voting bar by bar
    bf = [int(round((b + LAG) * FPS)) for b in beats] + [n]
    spans = list(zip(bf[:-1], bf[1:]))
    at_beats = np.array(bf[:-1], float)
    C, cps = _fine_chroma(y)
    Cb, cbs = _fine_chroma(y, 8192, 1024, 70, 270)                          # bass notes need the finer bins

    def span(X, r, a, b): return slice(min(len(X) - 1, int(a * r)), min(len(X), max(int(a * r) + 1, int(b * r))))

    def change(X, r):
        ch = np.array([np.median(X[span(X, r, b, b + beat_s)], axis=0) for b in beats])
        return np.array([0.0] + [1 - _cos(ch[i - 1], ch[i]) for i in range(1, len(ch))])
    lvl = _per(spans, F["db"])
    rise = np.maximum(0, np.diff(lvl, prepend=lvl[0]))
    phase = _downbeat([_at(_smooth(F["low"], 1.5), at_beats), _at(os_, at_beats), change(C, cps), change(Cb, cbs), rise], per_bar)
    bars = beats[phase::per_bar]
    bar_s = per_bar * beat_s
    # bar features: level, low end, highs, onsets, timbre (mel), harmony (chroma)
    bfr = [int(round((b + LAG) * FPS)) for b in bars] + [n]
    bspans = list(zip(bfr[:-1], bfr[1:]))
    nb = len(bars)
    B = {"db": _per(bspans, F["db"]), "low": _per(bspans, F["low_db"]), "high": _per(bspans, F["high_db"]),
         "onsets": _per(bspans, o), "mel": _per(bspans, F["mel"], lambda v: v.mean(0)),
         "chroma": np.array([C[span(C, cps, b, b + bar_s)].mean(0) for b in bars])}
    full = [i for i in range(nb) if bars[i] + bar_s <= length + .05]       # whole bars
    # the drop: the first bar where the track reaches its full level, after a rise in level or low end from the bars
    # before; both measured on two bars, as a phrase's quieter bar would otherwise keep the full level out of reach
    drop = None
    idx = full or list(range(nb))
    loud_full = np.percentile([B["db"][i:i + 2].mean() for i in idx[:-1]] or B["db"][idx], 90)
    for i in range(1, nb - 1):
        before, after = slice(max(0, i - 2), i), slice(i, min(nb, i + 2))
        dl = B["db"][after].mean() - B["db"][before].mean()
        dlow = B["low"][after].mean() - B["low"][before].mean()
        if (dl >= 2.5 or dlow >= 5) and B["db"][after].mean() >= loud_full - 1.5:
            drop = i
            break
    # the ending: after the last strong onset the track only rings out
    peaks = [i for i in range(1, n - 1) if o[i] >= o[i - 1] and o[i] > o[i + 1] and o[i] > .35 * np.percentile(o, 99)]
    ending = None
    if peaks:
        last = peaks[-1] / FPS - LAG
        tail = F["db"][int((length - .5) * FPS):]
        at_hit = F["db"][peaks[-1]:peaks[-1] + int(.2 * FPS)].max()
        if length - last >= 1.0 and tail.size and tail.mean() < at_hit - 12:
            hit = min(beats, key=lambda b: abs(b - last))
            if abs(hit - last) > .08: hit = last
            eb = max([i for i in range(nb) if bars[i] <= hit + .02], default=None)
            if eb is not None and eb > 0: ending = {"bar": eb, "hit": hit}
    # sections: the drop, the ending and the bars where the sound changes most
    z = np.column_stack([B[k] for k in ("db", "low", "high", "onsets")])
    z = (z - z.mean(0)) / (z.std(0) + 1e-9)
    cz = B["chroma"] / (np.linalg.norm(B["chroma"], axis=1, keepdims=True) + 1e-20) * 2
    feat = np.hstack([z, cz])
    nov = np.zeros(nb)
    for i in range(1, nb):
        a, b = feat[max(0, i - 2):i].mean(0), feat[i:min(nb, i + 2)].mean(0)
        nov[i] = np.linalg.norm(a - b)
    cut = {0} | ({drop} if drop is not None else set()) | ({ending["bar"]} if ending else set())
    thr = nov[1:].mean() + nov[1:].std() if nb > 2 else math.inf
    for i in sorted(range(1, nb), key=lambda i: -nov[i]):
        if nov[i] > thr and all(abs(i - c) >= 2 for c in cut): cut.add(i)
    cut = sorted(cut)
    sections = []
    loud_of = lambda a, b: float(B["db"][a:b].mean())
    drop_loud = loud_of(drop, (cut + [nb])[cut.index(drop) + 1]) if drop is not None else None
    for k, a in enumerate(cut):
        b = (cut + [nb])[k + 1]
        if ending and a == ending["bar"]: name = "ending"
        elif drop is not None and a == drop: name = "drop"
        elif drop is not None and a < drop: name = "intro" if k == 0 else "build"
        elif drop_loud is not None and loud_of(a, b) < drop_loud - 4: name = "break"
        else: name = "main" if drop is not None or k else "intro" if len(cut) > 1 and loud_of(a, b) < loud_of(cut[1], (cut + [nb])[2]) - 4 else "main"
        sections.append({"name": name, "start": bars[a], "end": bars[b] if b < nb else length, "bars": [a, b]})
    # a loopable span: n bars inside one section after which the music comes back to how the span began
    loop = None
    stop = ending["bar"] if ending else nb
    pool = [s for s in sections if s["name"] in ("drop", "main")] or sections
    for nbar in (8, 4, 2):
        for s in pool:
            a0, b0 = s["bars"][0], min(s["bars"][1], stop)
            for a in range(a0, b0 - nbar):
                if a + nbar < b0 and _cos(B["mel"][a] + 50, B["mel"][a + nbar] + 50) >= .995 and _cos(B["chroma"][a], B["chroma"][a + nbar]) >= .9:
                    loop = [bars[a], bars[a + nbar]]
                    break
            if loop: break
        if loop: break
    if not loop and not ending and bars[0] < .03:
        whole = round((length - bars[0]) / bar_s)
        if whole >= 1 and abs(bars[0] + whole * bar_s - length) < .03: loop = [bars[0], round(bars[0] + whole * bar_s, 4)]
    # the key note: the pitch class that sounds most, the bass (fine bins) counted twice
    Cm, _ = _fine_chroma(y, 4096, 1024, 270, 1000)
    k = min(len(Cb), len(Cm))
    unit = lambda X: X[:k] / (X[:k].sum(1, keepdims=True) + 1e-20)
    bass = 2 * unit(Cb).mean(0) + unit(Cm).mean(0)
    order = np.argsort(bass)[::-1]
    conf = float(1 - bass[order[1]] / (bass[order[0]] + 1e-20))
    key = None
    if conf >= .15:
        pc = int(order[0])
        key = {"tonic": PC[pc], "hz": round(440 * 2 ** ((pc - 9) / 12 - 2), 2), "confidence": round(conf, 2)}   # octave 2
    # how far the strong onsets stray from the steady grid
    offs, wts = [], []
    for b in beats:
        c = (b + LAG) * FPS
        a, z2 = int(max(0, c - P / 6)), int(min(n, c + P / 6 + 1))
        if z2 - a < 2: continue
        j = a + int(np.argmax(o[a:z2]))
        offs.append((j - c) / FPS); wts.append(o[j])
    offs, wts = np.array(offs), np.array(wts)
    strong = offs[wts > np.median(wts)] if len(wts) else offs
    spread = float(np.median(np.abs(strong - np.median(strong))) * 1000) if len(strong) else None
    r = lambda v: round(float(v), 4)
    return {"length": r(length), "tempo": round(60 / beat_s, 3), "meter": meter, "meter_guess": guess,
            "first_beat": r(beats[0]), "bar_starts": [r(b) for b in bars],
            "drop": r(bars[drop]) if drop is not None else None,
            "sections": [{"name": s["name"], "start": r(s["start"]), "end": r(s["end"])} for s in sections],
            "loop": [r(v) for v in loop] if loop else None,
            "ending": {"start": r(bars[ending["bar"]]), "hit": r(ending["hit"]), "end": r(length)} if ending else None,
            "key": key, "timing_spread_ms": round(spread, 1) if spread is not None else None,
            "tempo_first_guess": bpm0, "beat_strength": round(float(on / (np.mean(os_) + 1e-9)), 2)}
