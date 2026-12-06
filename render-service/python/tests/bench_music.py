# The music's proof as a table: each pack's 12 s clip (render_storyboard.py music), the version-1 synthesized clip (--classic)
# next to the band's, measured the same way from the samples alone (no knowledge of how a clip was made):
#   spectrum    share of the power in six bands (sub, bass, low-mid, mid, presence, air) and the centroid
#   stereo      side/mid level (dB) and the left/right correlation (a mono clip: -inf and 1.0)
#   melody      the share of the K-weighted power that comes from the tune and its answering instruments (the stems of the
#               melody, not the drums, bass, pad or drone), and the tune's notes: how many, how many different pitches, how much
#               of the clip has a note written in it (the rest is rests) and the longest note
#   loudness    momentary loudness (400 ms, every 100 ms): the range between its 10th and 95th percentile over the clip, the mean
#               step between neighbouring seconds, and the curve second by second; the integrated loudness and the true peak
#   repetition  the clip's log-mel picture (100 ms frames) against itself one bar and two bars later (mean-removed cosine; 1.00
#               is an exact loop, a clip that develops scores lower), and one bar later inside the drop alone (the same seconds
#               of the old clip), where a looped arrangement shows and the change of section does not count
#   character   the three new packs side by side: tempo, meter, the room (the reverb's rt60), the width, the brightness, the leads
#   cd render-service/python && <venv python> tests/bench_music.py [--dir ../test/out/music] [--make]
# --make renders the clips first (<pack>-old.wav, <pack>-new.wav in --dir); without it the files already there are measured.
import argparse
import os
import subprocess
import sys
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.dirname(HERE)
sys.path.insert(0, PY)

from storyboard.sound import effects as FX  # noqa: E402

SR = 44100
BANDS = [("sub <80", 20, 80), ("bass 80-250", 80, 250), ("low-mid 250-800", 250, 800), ("mid .8-2.5k", 800, 2500),
         ("presence 2.5-6k", 2500, 6000), ("air >6k", 6000, 16000)]
PACKS = ("home", "grill", "sweets")


def read_wav(path):
    with wave.open(path, "rb") as w:
        assert w.getsampwidth() == 2 and w.getframerate() == SR, path
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, w.getnchannels()) / 32768.0
    return x


def stft(m, n=4096, hop=1024):
    win = np.hanning(n)
    k = 1 + (len(m) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(k)[:, None]
    return np.abs(np.fft.rfft(m[idx] * win, axis=1)) ** 2, hop


def spectrum(m):
    P, _ = stft(m)
    f = np.fft.rfftfreq(4096, 1 / SR)
    tot = P[:, (f >= 20) & (f <= 16000)].sum()
    sh = [P[:, (f >= a) & (f < b)].sum() / tot for _, a, b in BANDS]
    cen = float((P * f).sum() / P.sum())
    return sh, cen


def stereo(x):
    if x.shape[1] < 2: return float("-inf"), 1.0
    mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    sm = 10 * np.log10((side ** 2).mean() / max((mid ** 2).mean(), 1e-20) + 1e-20)
    c = float(np.corrcoef(x[:, 0], x[:, 1])[0, 1]) if np.std(x[:, 0]) > 0 and np.std(x[:, 1]) > 0 else 1.0
    return float(sm), c


class Tagged(np.ndarray):
    """A signal that knows which part of the band made it (set by the recording mixer below)."""
    tag = "other"
    note = None


def classic_stems(pack, seconds=12.0):
    """The version-1 clip again, with its signals sorted into stems as the mixer adds them (the same sound as render_storyboard.py
    music --classic: the stems sum to it, before the master's tanh): {"drums", "melody", "drone"} samples and the melody's notes."""
    from storyboard import audio as AU
    from storyboard.timeline import load_style, music_plan
    st = load_style("food", {"pack": pack})
    M = st["music"]
    bar = len(M["pattern"]) * 60 / M["bpm"] / M.get("steps_per_beat", 2)
    tl = {"length": seconds, "seed": 4, "sfx": [], "hook": {"exit": [bar, bar]},
          "end": {"t0": round(seconds - 2.6, 6), "name": [round(seconds - 2.4, 6)], "button": [round(seconds - 1.5, 6)]}}
    tl["music"] = music_plan(tl, st)
    drone, stems, notes = M["drone"], {}, []

    def tag(name, f):
        def g(self, *a, **k):
            x = f(self, *a, **k).view(Tagged)
            x.tag = name
            return x
        return g

    Base = AU.Mix

    class Rec(Base):
        doum, tek, drum = tag("drums", Base.doum), tag("drums", Base.tek), tag("drums", Base.drum)

        def note(self, instrument, freq, dur, bright):
            x = Base.note(self, instrument, freq, dur, bright).view(Tagged)
            x.tag = "drone" if (abs(freq - M["notes"][drone["note"]]) < 1e-6 and dur == drone["len"]) else "melody"
            x.note = (freq, dur)
            return x

        def add(self, sig, t, gain=1.0):
            tg = getattr(sig, "tag", "other")
            buf = stems.setdefault(tg, np.zeros(self.N))
            i = int(t * SR)
            if i < self.N:
                j = min(self.N, i + len(sig))
                buf[i:j] += np.asarray(sig)[:j - i] * gain
            if tg == "melody": notes.append((t, sig.note[0]))
            Base.add(self, sig, t, gain)

    AU.Mix = Rec
    try:
        mix = AU.soundtrack(tl, st)
    finally:
        AU.Mix = Base
    step = 60 / M["bpm"] / M.get("steps_per_beat", 2)
    return mix, stems, [(t, f, step) for t, f in notes], bar


def melody_figures(notes, seconds):
    """Notes (time, Hz, written length): how many, how many different pitches, how much of the clip has a note written in it,
    the longest, and the ornaments the arranger added (not counted here)."""
    iv = sorted((t, min(seconds, t + ln)) for t, f, ln in notes)
    covered, end = 0.0, 0.0
    for a, b in iv:
        a = max(a, end)
        if b > a: covered += b - a
        end = max(end, b)
    pitches = {round(12 * np.log2(f / 440) + 69) for t, f, ln in notes}
    return {"notes": len(notes), "pitches": len(pitches), "covered": covered / seconds, "longest": max((ln for t, f, ln in notes), default=0.0)}


def loudness(x):
    n, step = int(.4 * SR), int(.1 * SR)
    y = x if x.ndim == 2 else x[:, None]
    from storyboard.sound.effects import _k_response
    H = _k_response(len(y), SR)
    k = np.fft.irfft(np.fft.rfft(y, axis=0) * H[:, None], len(y), axis=0)
    c = np.vstack([np.zeros((1, y.shape[1])), np.cumsum(k * k, axis=0)])
    st = np.arange(0, len(y) - n + 1, step)
    z = ((c[st + n] - c[st]) / n).sum(1)
    mom = -.691 + 10 * np.log10(z + 1e-20)
    per_s = np.array([mom[i:i + 10].mean() for i in range(0, len(mom) - 9, 10)])
    return {"lufs": FX.lufs(y, SR), "tp": FX.true_peak(y, SR), "range": float(np.percentile(mom, 95) - np.percentile(mom, 10)),
            "step": float(np.abs(np.diff(per_s)).mean()), "curve": [float(max(v, -60)) for v in per_s]}


def log_mel(m, bands=40, n=4096, hop=4410):
    f = np.fft.rfftfreq(n, 1 / SR)
    edges = np.geomspace(40, 12000, bands + 1)
    k = 1 + (len(m) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(k)[:, None]
    P = np.abs(np.fft.rfft(m[idx] * np.hanning(n), axis=1)) ** 2
    S = np.log10(np.stack([P[:, (f >= lo) & (f < hi)].sum(1) for lo, hi in zip(edges[:-1], edges[1:])], 1) + 1e-9)
    return S - S.mean(0, keepdims=True)


def _sim(S, L):
    if len(S) - L < 5: return float("nan")
    a, b = S[:-L], S[L:]
    return float(np.mean(np.sum(a * b, 1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1) + 1e-12)))


def repetition(m, bar, drop):
    """The clip against itself one bar and two bars later: the mean cosine of the 100 ms frames (mean removed, so the spectral
    tilt shared by all frames does not count), from the start to the end card (the last 2.6 s); and one bar later inside
    drop = (t0, t1) alone, where a looped arrangement shows and the change of section does not count."""
    S = log_mel(m[:int((len(m) / SR - 2.6) * SR)])
    W = log_mel(m[int(drop[0] * SR):int(drop[1] * SR)])
    return {1: _sim(S, int(round(bar / .1))), 2: _sim(S, int(round(2 * bar / .1))), "drop": _sim(W, int(round(bar / .1)))}


def drop_window(pack):
    from storyboard.sound import arrange as A
    pl = A.clip_plan(A.load_pack(pack), 12.0)
    return pl["drop"], pl["end"]


def measure_old(pack):
    mix, stems, notes, bar = classic_stems(pack)
    x = np.stack([mix, mix], 1)
    P = {k: FX.k_power(v, SR) for k, v in stems.items()}
    tot = sum(P.values())
    return {"spec": spectrum(mix)[0], "centroid": spectrum(mix)[1], "sm": stereo(x)[0], "corr": stereo(x)[1],
            "share": P.get("melody", 0.0) / tot, "mel": melody_figures(notes, 12.0), "loud": loudness(mix), "rep": repetition(mix, bar, drop_window(pack))}


def measure_new(pack):
    from storyboard.sound import arrange as A
    band = A.load_pack(pack)
    pl = A.clip_plan(band, 12.0)
    _, info = A.render(band, pl, 4)
    x = read_wav(os.path.join(DIR, f"{pack}-new.wav"))
    m = x.mean(1)
    lines = [(t, f, d) for _, t, f, d in info["lines"]]
    return {"spec": spectrum(m)[0], "centroid": spectrum(m)[1], "sm": stereo(x)[0], "corr": stereo(x)[1],
            "share": info["melody_share"], "mel": melody_figures(lines, 12.0), "loud": loudness(x), "rep": repetition(m, pl["bar"], (pl["drop"], pl["end"]))}


def fmt(v, d=1):
    return "-inf" if v == float("-inf") else f"{v:.{d}f}"


def tables(res):
    rows = [(p, v) for p in PACKS for v in ("old", "new")]
    out = ["**Spectrum** (share of the power, %; centroid in Hz)\n",
           "| pack | clip | " + " | ".join(n for n, _, _ in BANDS) + " | centroid |", "|---|---|" + "---|" * (len(BANDS) + 1)]
    for p, v in rows:
        r = res[(p, v)]
        out.append(f"| {p} | {v} | " + " | ".join(f"{100 * x:.1f}" for x in r["spec"]) + f" | {r['centroid']:.0f} |")
    out += ["\n**Stereo**\n", "| pack | clip | side/mid (dB) | L/R correlation |", "|---|---|---|---|"]
    for p, v in rows:
        r = res[(p, v)]
        out.append(f"| {p} | {v} | {fmt(r['sm'])} | {r['corr']:.2f} |")
    out += ["\n**Melody** (share of the loudness from the tune and its answering instruments; the tune's notes)\n",
            "| pack | clip | melody share (%) | notes | different pitches | clip with a note written in it (%) | longest note (s) |",
            "|---|---|---|---|---|---|---|"]
    for p, v in rows:
        r = res[(p, v)]
        m = r["mel"]
        out.append(f"| {p} | {v} | {100 * r['share']:.0f} | {m['notes']} | {m['pitches']} | {100 * m['covered']:.0f} | {m['longest']:.1f} |")
    out += ["\n**Loudness over time** (momentary, 400 ms; the curve is the mean of each second)\n",
            "| pack | clip | integrated LUFS | true peak dBTP | range p10-p95 (LU) | mean step between seconds (LU) | each second (LUFS) |",
            "|---|---|---|---|---|---|---|"]
    for p, v in rows:
        r = res[(p, v)]["loud"]
        out.append(f"| {p} | {v} | {r['lufs']:.1f} | {r['tp']:.1f} | {r['range']:.1f} | {r['step']:.2f} | {' '.join(f'{c:.0f}' for c in r['curve'])} |")
    out += ["\n**Repetition** (the clip against itself one and two bars later, and inside the drop alone; 1.00 is an exact loop)\n",
            "| pack | clip | after 1 bar | after 2 bars | inside the drop, after 1 bar |", "|---|---|---|---|---|"]
    for p, v in rows:
        r = res[(p, v)]["rep"]
        out.append(f"| {p} | {v} | {r[1]:.2f} | {r[2]:.2f} | {r['drop']:.2f} |")
    return "\n".join(out)


def packs_apart(res):
    """How different the three packs sound: the distance between their band-level vectors (dB) and their centroids."""
    out = ["\n**The packs against each other** (mean absolute difference of the six band levels in dB; centroid difference in Hz)\n",
           "| pair | clips | band distance (dB) | centroid difference (Hz) |", "|---|---|---|---|"]
    for i, a in enumerate(PACKS):
        for b in PACKS[i + 1:]:
            for v in ("old", "new"):
                sa, sb = np.array(res[(a, v)]["spec"]), np.array(res[(b, v)]["spec"])
                d = float(np.mean(np.abs(10 * np.log10(sa + 1e-9) - 10 * np.log10(sb + 1e-9))))
                out.append(f"| {a} / {b} | {v} | {d:.1f} | {abs(res[(a, v)]['centroid'] - res[(b, v)]['centroid']):.0f} |")
    return "\n".join(out)


def character(res):
    from storyboard.sound.arrange import load_pack
    out = ["\n**Character of the three new packs**\n",
           "| pack | tempo | meter | room (rt60 s) | side/mid (dB) | centroid (Hz) | melody share (%) | leads |", "|---|---|---|---|---|---|---|---|"]
    for p in PACKS:
        P, r = load_pack(p), res[(p, "new")]
        leads = ", ".join(sorted(set(P["lines"]) | set(P.get("arps", {}))))
        out.append(f"| {p} | {P['bpm']} | {P['meter']} | {P['space']['reverb']['rt60']} | {r['sm']:.1f} | {r['centroid']:.0f} | {100 * r['share']:.0f} | {leads} |")
    return "\n".join(out)


DIR = os.path.join(HERE, "..", "..", "test", "out", "music")


def main():
    global DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DIR)
    ap.add_argument("--make", action="store_true")
    a = ap.parse_args()
    DIR = a.dir
    os.makedirs(DIR, exist_ok=True)
    if a.make:
        for p in PACKS:
            for v, extra in (("old", ["--classic"]), ("new", [])):
                subprocess.run([sys.executable, os.path.join(PY, "render_storyboard.py"), "music", "--pack", p, "--out",
                                os.path.join(DIR, f"{p}-{v}.wav"), *extra], check=True, stdout=subprocess.DEVNULL)
    res = {}
    for p in PACKS:
        res[(p, "old")] = measure_old(p)
        res[(p, "new")] = measure_new(p)
    print(tables(res))
    print(packs_apart(res))
    print(character(res))


if __name__ == "__main__":
    main()
