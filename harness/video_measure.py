#!/usr/bin/env python
"""video_measure.py: rough, free measurements of a finished reel (numpy + ffmpeg only, no model call).

A vision model that looks at six still frames cannot judge motion, shot length, hard cuts or beat lock. This module
measures them so the reviewer in model_loop.py can score rubric items 1, 3, 4, 9 and 10 on numbers instead of guesses.

    python video_measure.py reel.mp4          # prints the text block the reviewer receives, then the raw numbers

Everything here is a heuristic (a grey 72x128 copy of the picture, an onset envelope of the audio); the reviewer is told so.
"""
import json
import subprocess
import sys

import numpy as np

W, H, FPS = 72, 128, 30
SR, HOP, WIN = 16000, 160, 512            # audio: 100 envelope values per second


def _ffmpeg_bytes(args):
    r = subprocess.run(["ffmpeg", "-v", "error", *args], capture_output=True)
    return r.stdout


def decode_gray(mp4):
    raw = _ffmpeg_bytes(["-i", str(mp4), "-vf", f"fps={FPS},scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"])
    n = len(raw) // (W * H)
    return np.frombuffer(raw[:n * W * H], np.uint8).reshape(n, H, W).astype(np.float32)


def decode_audio(mp4):
    raw = _ffmpeg_bytes(["-i", str(mp4), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"])
    return np.frombuffer(raw[:len(raw) // 4 * 4], np.float32)


def audio_peak_db(mp4):
    """Peak level of the audio track in dBFS, from the decoded samples (None when there is no audio)."""
    raw = _ffmpeg_bytes(["-i", str(mp4), "-vn", "-f", "f32le", "-"])
    x = np.frombuffer(raw[:len(raw) // 4 * 4], np.float32)
    if not len(x):
        return None
    peak = float(np.abs(x).max())
    return round(20.0 * float(np.log10(peak)), 2) if peak > 1e-6 else -120.0


def _rolling_median(a, k):
    from numpy.lib.stride_tricks import sliding_window_view
    pad = np.pad(a, k // 2, mode="edge")
    return np.median(sliding_window_view(pad, k), axis=1)


# ---------------------------------------------------------------------------------------------- picture
def picture_stats(fr):
    """Frame-to-frame change, hard cuts, static stretches and 'visual events' (moments where something starts to change)."""
    n = len(fr)
    d = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2))              # d[i]: change between frame i and i+1
    base = _rolling_median(d, 31)
    # hard cut: the whole picture changes inside ONE frame (a spike with calm frames on both sides). A run of several
    # big changes in a row is a fast move (whip, dive, blur), not a cut.
    big = [i for i in range(len(d)) if d[i] > 18 and d[i] > 5 * (base[i] + 0.3)]
    cuts, fast = [], []
    for i in big:
        before = d[i - 1] if i > 0 else 0.0
        after = d[i + 1] if i + 1 < len(d) else 0.0
        if before < 0.5 * d[i] and after < 0.5 * d[i]:
            cuts.append(i + 1)
        elif not fast or (i + 1) / FPS - fast[-1] > 0.4:
            fast.append(round((i + 1) / FPS, 2))
    # slow drift: change over 0.5 s, to find stretches where nothing moves
    k = FPS // 2
    drift = np.array([np.abs(fr[i + k] - fr[i]).mean() for i in range(n - k)]) if n > k else np.zeros(1)
    static_thr = 0.6
    static = drift < static_thr
    longest, cur, start, best_start = 0, 0, 0, 0
    for i, s in enumerate(static):
        if s:
            if cur == 0:
                start = i
            cur += 1
            if cur > longest:
                longest, best_start = cur, start
        else:
            cur = 0
    # every stretch of at least 1 s where nothing moves: [start, length] in seconds (a run of n still drift values spans n/FPS + 0.5 s)
    stretches, run_start = [], None
    for i, s in enumerate(list(static) + [False]):
        if s and run_start is None:
            run_start = i
        elif not s and run_start is not None:
            length = (i - run_start + k) / FPS
            if length >= 1.0:
                stretches.append([round(run_start / FPS, 2), round(length, 2)])
            run_start = None
    # visual events: rising edge of a local peak in the change signal that stands out from its own surroundings
    ex = d - base
    mad = _rolling_median(np.abs(d - base), 31)
    thr = np.maximum(1.0, 4.0 * mad)
    events = []
    i = 1
    while i < len(d) - 1:
        if ex[i] > thr[i] and ex[i] >= ex[i - 1] and ex[i] >= ex[i + 1]:
            j = i
            while j > 0 and ex[j - 1] > 0.5 * thr[j - 1]:
                j -= 1
            events.append(round((j + 1) / FPS, 3))
            i += 6                                                 # one event per 0.2 s
        else:
            i += 1
    per_sec = [round(float(d[s * FPS:(s + 1) * FPS].mean()), 2) for s in range((len(d) + FPS - 1) // FPS) if len(d[s * FPS:(s + 1) * FPS])]
    luma = [round(float(fr[min(int(t * FPS), n - 1)].mean()), 0) for t in (0, 1, 2, 3)]
    return {"frames": n, "per_sec_change": per_sec, "cuts": [round(c / FPS, 2) for c in cuts], "fast_moves": fast,
            "longest_static_s": round(longest / FPS, 2), "static_from": round(best_start / FPS, 2),
            "static_stretches": stretches, "events": events, "luma_0_3s": luma, "static_thr": static_thr}


# ---------------------------------------------------------------------------------------------- music
def audio_stats(x):
    if len(x) < WIN * 8 or float(np.abs(x).max()) < 1e-4:
        return {"bpm": None, "note": "no usable audio"}
    n = 1 + (len(x) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    mag = np.abs(np.fft.rfft(x[idx] * np.hanning(WIN), axis=1))
    mag = np.log1p(mag * 30.0)
    env = np.concatenate([[0.0], np.maximum(0.0, mag[1:] - mag[:-1]).sum(axis=1)])
    fs = SR / HOP
    e = np.maximum(env - np.convolve(env, np.ones(51) / 51, "same"), 0.0)
    thr = e.mean() + 1.0 * e.std()
    pk = [i for i in range(2, len(e) - 2) if e[i] > thr and e[i] == e[i - 2:i + 3].max()]
    if len(pk) < 6:
        return {"bpm": None, "note": "too few audio hits to find a beat", "hits": len(pk)}
    a = np.correlate(e, e, "full")[len(e) - 1:]
    a = a / max(a[0], 1e-9)
    lags = np.arange(30, 101)
    bpm_c = 6000.0 / lags
    prior = np.exp(-0.5 * (np.log2(bpm_c / 100.0) / 0.7) ** 2)
    bpm0 = float(bpm_c[int(np.argmax(a[lags] * prior))])
    t_pk, w = np.array(pk) / fs + (WIN / 2) / SR, e[pk]          # a window starts at i*HOP; its middle is the best time guess
    best = (-1.0, None, None)
    for p in np.linspace(60.0 / (bpm0 * 1.04), 60.0 / (bpm0 * 0.96), 161):
        for ph in np.arange(0.0, p, 0.005):
            dd = ((t_pk - ph + p / 2) % p) - p / 2
            s = float((w * np.exp(-0.5 * (dd / 0.02) ** 2)).sum())
            if s > best[0]:
                best = (s, float(p), float(ph))
    _, p, ph = best
    dur = len(x) / SR
    grid = np.arange(ph, dur, p)
    support = float(np.mean([np.min(np.abs(t_pk - g)) < 0.04 for g in grid])) if len(grid) else 0.0
    strong = [round(float(t), 2) for t, wt in zip(t_pk, w) if wt >= 0.5 * np.percentile(w, 95)]
    return {"bpm": round(60.0 / p, 1), "period_s": round(p, 4), "phase_s": round(ph, 3), "hits": len(pk),
            "grid_support": round(support, 2), "first_strong_hit_s": strong[0] if strong else None,
            "hit_times": [round(float(t), 3) for t in t_pk], "dur": round(dur, 2)}


def beat_lock(events, au):
    """How many visual events start within 0.05 s of a beat (and of any audio hit), against what chance would give."""
    if not events or not au.get("bpm"):
        return None
    p, ph = au["period_s"], au["phase_s"]
    off = [((t - ph + p / 2) % p) - p / 2 for t in events]
    on_beat = sum(abs(o) <= 0.05 for o in off)
    half = [((t - ph + p / 4) % (p / 2)) - p / 4 for t in events]
    on_half = sum(abs(o) <= 0.05 for o in half)
    hits = np.array(au["hit_times"])
    on_hit = sum(np.min(np.abs(hits - t)) <= 0.05 for t in events)
    return {"events": len(events), "on_beat": int(on_beat), "on_beat_or_half": int(on_half), "on_audio_hit": int(on_hit),
            "chance_beat": round(0.1 / p, 2), "chance_half": round(min(1.0, 0.2 / p), 2),
            "median_abs_offset_s": round(float(np.median(np.abs(off))), 3)}


# ---------------------------------------------------------------------------------------------- everything
def measure(mp4):
    fr = decode_gray(mp4)
    pic = picture_stats(fr) if len(fr) > 40 else {"frames": len(fr)}
    au = audio_stats(decode_audio(mp4))
    lock = beat_lock(pic.get("events") or [], au)
    au["peak_db"] = audio_peak_db(mp4)
    return {"picture": pic, "audio": au, "beat_lock": lock}


def summary_text(m):
    """The block of plain text that goes into the reviewer's prompt."""
    pic, au, lock = m["picture"], m["audio"], m["beat_lock"]
    L = ["Measurements made by a script from the video file (rough; trust them over your reading of stills):"]
    if "per_sec_change" in pic:
        L.append("- picture change per second (mean grey-level change per frame; below about 0.5 means almost nothing moves; "
                 "1 to 3 is a calm camera move; above 8 is a big jump): "
                 + ", ".join(f"{i}-{i + 1}s: {v}" for i, v in enumerate(pic["per_sec_change"])))
        L.append(f"- hard cuts (the whole picture changes inside one frame) at: {pic['cuts'] or 'none'}")
        L.append(f"- fast moves (several big changes in a row: whip, dive, blur) starting at: {pic['fast_moves'] or 'none'}")
        L.append(f"- longest stretch with practically no movement: {pic['longest_static_s']} s"
                 + (f" (starting at {pic['static_from']} s)" if pic["longest_static_s"] >= 0.5 else ""))
        L.append(f"- moments where something starts to change (camera, text, light), seconds: {pic['events']}")
        L.append(f"- average brightness (0 black to 255 white) at t = 0, 1, 2, 3 s: {pic['luma_0_3s']}")
    if au.get("bpm"):
        L.append(f"- music: about {au['bpm']} BPM (beat every {au['period_s']} s, first beat at {au['phase_s']} s); "
                 f"{au['grid_support']:.0%} of the beat positions carry an audible hit; "
                 f"first strong hit at {au['first_strong_hit_s']} s")
    else:
        L.append(f"- music: no clear beat found ({au.get('note', '')})")
    if lock:
        L.append(f"- beat lock: of {lock['events']} picture events, {lock['on_beat']} start within 0.05 s of a beat "
                 f"(chance alone would give about {lock['chance_beat']:.0%}), {lock['on_beat_or_half']} within 0.05 s of a beat or a "
                 f"half beat (chance about {lock['chance_half']:.0%}), {lock['on_audio_hit']} within 0.05 s of an audio hit; "
                 f"median distance to the nearest beat {lock['median_abs_offset_s']} s")
    return "\n".join(L)


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    res = measure(sys.argv[1])
    print(summary_text(res))
    if len(sys.argv) > 2:
        res["audio"].pop("hit_times", None)
        print(json.dumps(res, indent=1))
