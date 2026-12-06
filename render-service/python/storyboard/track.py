# Track mode: the video is cut to a real audio file. A track is the file plus its track.json, written by the beat
# tracker (beats.py) as a draft and used only once Hassan has listened to its preview and marked it checked:
#   {"id", "title", "file": "<audio next to track.json>", "sha256", "source", "licence", "proof", "made",
#    "length": s, "tempo": bpm, "meter": "4/4" | "3/4" | "6/8", "first_beat": s, "bar_starts": [s, ...] (steady),
#    "drop": s (a bar start) | null, "sections": [{"name", "start", "end"}], "loop": [s, s] (bar starts) | null,
#    "ending": {"start": s (a bar start), "hit": s (its final hit), "end": s} | null,
#    "key": {"tonic": "D", "hz": 73.42} | null, "loudness_lufs", "checked": bool, "detected": {...}}
# How a storyboard meets the track (timeline.resolve and plan_music):
# - scenes count in the track's beats; when the track's tempo is far from the pack's, in half or double beats, so a
#   storyboard beat stays near the pack's own; scenes given in seconds snap to whole beats;
# - the track starts where its drop lands on the cut after the hook (or the storyboard's "drop" scene);
# - before the end it jumps on a bar line to its ending, whose final hit lands on the end card's button (the end card's
#   reveals move by at most a beat or two for that); a track with no ending fades out over the last bar onto the button;
#   a track shorter than the video repeats its loopable span on bar lines;
# - the sound effects keep to the picture and snap to the track's half-beats when that moves them only a little, tonal
#   ones are tuned to the track's key note (unpitched ones replace them when it has none), and the music dips under
#   the big hits. The service's last step (normalizeFinal) brings the video to -14 LUFS, -1 dBTP.
import datetime
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile

import numpy as np

from . import beats as BT
from .ease import r6
from .timeline import StoryboardError

SR = 44100
METERS = {"4/4": 4, "3/4": 3, "6/8": 2}                     # beats per bar (6/8: two dotted-quarter beats)
TRACK_KEYS = {"id", "title", "file", "sha256", "source", "licence", "proof", "made", "length", "tempo", "meter",
              "first_beat", "bar_starts", "drop", "sections", "loop", "ending", "key", "loudness_lufs", "checked",
              "checked_at", "detected", "note"}
AUDIO = (".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aif", ".aiff")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def load_track(path, need_checked=True):
    """track.json -> the track (with "_audio", the file's path), or StoryboardError with every problem."""
    try:
        with open(path, encoding="utf-8") as f: tr = json.load(f)
    except (OSError, ValueError) as e:
        raise StoryboardError([f"track: cannot read {path} ({e})"])
    if not isinstance(tr, dict): raise StoryboardError([f"track {path}: not a JSON object"])
    E = []
    for k in sorted(set(tr) - TRACK_KEYS): E.append(f"track.{k}: unknown (allowed: {', '.join(sorted(TRACK_KEYS))})")
    if not isinstance(tr.get("file"), str) or not tr["file"].lower().endswith(AUDIO): E.append(f"track.file: the audio file next to track.json ({', '.join(AUDIO)})")
    for k in ("length", "tempo", "first_beat"):
        if not _num(tr.get(k)): E.append(f"track.{k}: a number")
    if E: raise StoryboardError(E)
    if not 40 <= tr["tempo"] <= 240: E.append("track.tempo: 40-240 bpm")
    if tr.get("meter") not in METERS: E.append(f"track.meter: {', '.join(METERS)}")
    if E: raise StoryboardError(E)
    beat = 60 / tr["tempo"]
    bar = METERS[tr["meter"]] * beat
    bs = tr.get("bar_starts")
    if not isinstance(bs, list) or not bs or not all(_num(v) for v in bs): raise StoryboardError(["track.bar_starts: a list of times (s)"])
    for a, b in zip(bs, bs[1:]):
        if abs(b - a - bar) > max(.015, .015 * bar): E.append(f"track.bar_starts: {a} -> {b} s is not one bar ({bar:.3f} s at {tr['tempo']} bpm, {tr['meter']})"); break
    if not 0 <= bs[0] < tr["length"]: E.append("track.bar_starts: the first bar starts inside the track")
    if abs(((bs[0] - tr["first_beat"]) / beat) - round((bs[0] - tr["first_beat"]) / beat)) * beat > .015: E.append("track.first_beat: not on the bars' beat grid")
    on_bar = lambda t: abs((t - bs[0]) / bar - round((t - bs[0]) / bar)) * bar <= .015
    d = tr.get("drop")
    if d is not None and not (_num(d) and on_bar(d) and 0 <= d < tr["length"]): E.append("track.drop: a bar start inside the track, or null")
    lp = tr.get("loop")
    if lp is not None and not (isinstance(lp, list) and len(lp) == 2 and all(_num(v) and on_bar(v) for v in lp) and 0 <= lp[0] < lp[1] <= tr["length"] + .05):
        E.append("track.loop: [start, end], both bar starts, end after start, or null")
    en = tr.get("ending")
    if en is not None:
        if not (isinstance(en, dict) and all(_num(en.get(k)) for k in ("start", "hit", "end"))): E.append("track.ending: {start, hit, end} (s), or null")
        elif not (on_bar(en["start"]) and en["start"] <= en["hit"] < en["end"] <= tr["length"] + .05):
            E.append("track.ending: start on a bar, the hit at or after it, the end after the hit and inside the track")
    ky = tr.get("key")
    if ky is not None and not (isinstance(ky, dict) and ky.get("tonic") in BT.PC and _num(ky.get("hz")) and ky["hz"] > 0): E.append(f'track.key: {{"tonic": one of {", ".join(BT.PC)}, "hz"}}, or null')
    if not isinstance(tr.get("sections", []), list): E.append("track.sections: a list")
    if not isinstance(tr.get("checked"), bool): E.append("track.checked: true or false")
    audio = os.path.join(os.path.dirname(os.path.abspath(path)), tr["file"])
    if not os.path.isfile(audio): E.append(f"track.file: {tr['file']} is not next to {os.path.basename(path)}")
    elif tr.get("sha256") and sha256(audio) != tr["sha256"]: E.append(f"track.file: {tr['file']} is not the file this track.json was made for (its sha256 differs)")
    if E: raise StoryboardError(E)
    if need_checked and not tr["checked"]:
        raise StoryboardError([f"track {tr.get('id') or path}: not checked yet (listen to its preview, then mark it checked)"])
    return {**tr, "_audio": audio, "_path": os.path.abspath(path)}


def storyboard_beat(tr, pack_beat, options=(.5, 1, 2)):
    """One storyboard beat on this track: the track's beat, or its half or double when that is nearer the pack's beat
    (double only in a meter with an even number of beats, so bars stay on the grid). -> (seconds, multiplier)"""
    b = 60 / tr["tempo"]
    opts = [m for m in options if m != 2 or METERS[tr["meter"]] % 2 == 0]
    m = min(opts, key=lambda m: (round(abs(math.log(m * b / pack_beat)), 6), m != 1))
    return m * b, m


def plan_music(tr, sb_beat, mult, starts, length, button, shift_range, drop_scene, E):
    """Where the track plays in the video: its start, the segments (video time v, track time t, length), the jump to its
    ending (and how far the end card's reveals move so its hit lands on the button) or the fade onto the button."""
    tb = 60 / tr["tempo"]
    bar = METERS[tr["meter"]] * tb
    a0 = tr["bar_starts"][0]
    h = starts[drop_scene]
    D = tr.get("drop")
    if D is not None and D - h >= -1e-6: o = D - h
    else: o = a0
    o = max(0.0, o)
    drop_at = r6(D - o) if D is not None and D >= o else None
    vb0 = (a0 - o) % bar
    lines = [r6(vb0 + k * bar) for k in range(int((length - vb0) / bar) + 2)]
    en = tr.get("ending")
    main_end = en["start"] if en else tr["length"]
    mode, J, shift = "fade", None, 0.0
    if en:
        off = en["hit"] - en["start"]
        best = None
        for j in lines:
            if j + off < starts[-1] + .5 or j + off > length - .3: continue      # the hit inside the end card
            d = j + off - button
            if shift_range[0] - 1e-6 <= d <= shift_range[1] + 1e-6 and (best is None or abs(d) < abs(best[1]) - 1e-9): best = (j, d)
        if best: (J, shift), mode = best, "ending"
    need = J if mode == "ending" else button
    segs = []
    if o + need <= main_end + 1e-6:
        segs.append({"v": 0.0, "t": r6(o), "len": r6(need)})
    else:
        lp = tr.get("loop")
        if not lp or lp[1] <= o + 1e-6 or lp[1] > main_end + 1e-6:
            E.append(f"track {tr.get('id')}: it has {max(0, main_end - o):.1f} s of music from where this video starts it ({o:.2f} s) "
                     f"{'before its ending ' if en else ''}and the video needs {need:.1f} s; it has no loopable span after that point to repeat")
            return None
        segs.append({"v": 0.0, "t": r6(o), "len": r6(lp[1] - o)})
        v = lp[1] - o
        while v < need - 1e-6:
            n = min(lp[1] - lp[0], need - v)
            segs.append({"v": r6(v), "t": r6(lp[0]), "len": r6(n), "loop": True})
            v += n
    fade = None
    if mode == "ending":
        n = min(en["end"] - en["start"], length - J)
        segs.append({"v": r6(J), "t": r6(en["start"]), "len": r6(n), "ending": True})
        if J + en["end"] - en["start"] > length: fade = [r6(length - .3), r6(length)]
    else:
        fade = [r6(max(0.0, button - bar)), r6(button)]
    return {"track": tr.get("id"), "file": tr["file"], "tempo": tr["tempo"], "meter": tr["meter"], "beat": r6(sb_beat),
            "multiplier": mult, "start": r6(o), "drop_at": drop_at, "drop_scene": drop_scene, "hook_end": r6(h),
            "bar_lines": [x for x in lines if x <= length], "segments": segs, "end": mode, "jump": r6(J) if J is not None else None,
            "card_shift": r6(shift), "fade": fade, "grid0": r6((a0 - o) % (tb / 2))}


def shift_end(end, cardspec, d):
    """Move the end card's reveals (not its background) by d seconds."""
    from .timeline import CARD_EXTRAS
    if not d: return
    for el in cardspec["elements"]:
        v = end[el["id"]]
        end[el["id"]] = r6(v + d) if _num(v) else [r6(v[0] + d), r6(v[1] + d)]
        for k, name in CARD_EXTRAS.items():
            if k in el: end[name] = [r6(end[name][0] + d), r6(end[name][1] + d)]


def card_shift_range(end, cardspec, length, cfg):
    """How far the end card's reveals may move: earlier by at most cfg early (and not before the card), later by at most
    cfg late and not past the video's last 0.3 s."""
    from .timeline import CARD_EXTRAS
    t0s, t1s = [], []
    for el in cardspec["elements"]:
        v = end[el["id"]]
        t0s.append(v if _num(v) else v[0]); t1s.append(v if _num(v) else v[1])
        for k, name in CARD_EXTRAS.items():
            if k in el: t1s.append(end[name][1])
    return [max(-cfg["early"], end["t0"] + .05 - min(t0s)), min(cfg["late"], length - .3 - max(t1s))]


def _near(f, tonic, fifths=True):
    """The pitch nearest f among the tonic's octaves (and its fifth's): consonant in any maqam."""
    cands = [tonic * 2 ** k for k in range(-4, 8)] + ([tonic * 1.5 * 2 ** k for k in range(-4, 8)] if fifths else [])
    return min(cands, key=lambda c: abs(math.log(c / f)))


def track_sfx(events, tr, plan, cfg):
    """The picture's sound effects over a track: snapped to its half-beats when that moves them only a little, tuned to
    its key note (or swapped for unpitched sounds), the big hits marked for the music to dip under."""
    half = 60 / tr["tempo"] / 2
    g0 = plan["grid0"]
    key = tr.get("key")
    out = []
    for e in events:
        e = dict(e)
        k = round((e["t"] - g0) / half)
        ts = r6(g0 + k * half)
        d = ts - e["t"]
        if -cfg["snap"]["early"] - 1e-9 <= d <= cfg["snap"]["late"] + 1e-9 and ts >= 0 and abs(d) > 1e-6:
            e["t"], e["snapped"] = ts, r6(d)
        s = e["sound"]
        if key:
            T = key["hz"]
            if s in ("bell", "sparkle"): e["freqs"] = [round(_near(f, T), 2) for f in e["freqs"]]
            elif s in ("pop", "hit"):
                r = _near(e["f1"], T, fifths=s == "pop") / e["f1"]
                e["f0"], e["f1"] = round(e["f0"] * r, 2), round(e["f1"] * r, 2)
            if s in ("bell", "sparkle", "pop", "hit"): e["tuned"] = key["tonic"]
        elif s == "bell": e.update({"sound": "shimmer", "len": 1.2, "was": "bell"}); e.pop("freqs")
        elif s == "sparkle": e.update({"sound": "ticks", "n": len(e["freqs"]), "was": "sparkle"}); e.pop("freqs")
        if e["sound"] == "hit" and e["gain"] >= cfg["duck"]["min_gain"]: e["duck"] = True
        out.append(e)
    out.sort(key=lambda x: x["t"])
    return out


def _fade(n, kind):
    x = np.linspace(0, 1, n) if n > 1 else np.ones(n)
    return np.sin(x * np.pi / 2) if kind == "in" else np.cos(x * np.pi / 2)


def music_from_plan(audio, plan, length, cfg):
    """The track's segments laid out on the video's time line, each joint an equal-power crossfade (stereo, SR)."""
    N = int(round(SR * length))
    out = np.zeros((N, 2))
    segs = plan["segments"]
    xf = cfg["crossfade"]
    for k, s in enumerate(segs):
        pre = min(xf / 2, s["t"]) if k else 0.0
        post = xf / 2 if k + 1 < len(segs) else 0.0
        i0 = int(round((s["t"] - pre) * SR))
        n = int(round((s["len"] + pre + post) * SR))
        seg = audio[max(0, i0):max(0, i0) + n]
        if len(seg) < n: seg = np.vstack([seg, np.zeros((n - len(seg), 2))])
        seg = seg.copy()
        if k: seg[:int(2 * pre * SR)] *= _fade(int(2 * pre * SR), "in")[:, None]
        elif s["t"] > 0: seg[:int(cfg["fade_in"] * SR)] *= _fade(int(cfg["fade_in"] * SR), "in")[:, None]   # starts mid-track
        if post: seg[n - int(2 * post * SR):] *= _fade(int(2 * post * SR), "out")[:, None]
        v0 = int(round((s["v"] - pre) * SR))
        j = min(N, v0 + n)
        if j > v0: out[v0:j] += seg[:j - v0]
    if plan["fade"]:
        a, b = int(plan["fade"][0] * SR), int(plan["fade"][1] * SR)
        out[a:b] *= _fade(b - a, "out")[:, None]
        out[b:] = 0
    return out


def duck_envelope(N, events, cfg):
    d = cfg["duck"]
    env = np.ones(N)
    low = 10 ** (-d["db"] / 20)
    a, h, r = (int(d[k] * SR) for k in ("attack", "hold", "release"))
    shape = np.concatenate([np.linspace(1, low, a), np.full(h, low), np.linspace(low, 1, r)])
    for e in events:
        if not e.get("duck"): continue
        i = int(e["t"] * SR)
        j = min(N, i + len(shape))
        if j > i: env[i:j] = np.minimum(env[i:j], shape[:j - i])
    return env


def track_soundtrack(tl, style, tr):
    """The video's soundtrack over a track: the track's segments at the style's music level, dipping under the big hits,
    and the picture's effects, mastered to the delivery loudness with true-peak headroom for the AAC encode (the
    service's normalizeFinal then only checks it). Stereo float."""
    from .audio import Mix
    cfg = style["track"]
    plan = tl["music"]
    audio = BT.decode(tr["_audio"], SR, 2)
    music = music_from_plan(audio, plan, tl["length"], cfg)
    lv = BT.lufs(music, SR)
    if math.isfinite(lv): music *= 10 ** ((cfg["level_lufs"] - lv) / 20)
    N = len(music)
    music *= duck_envelope(N, tl["sfx"], cfg)[:, None]
    m = Mix(tl["length"], tl["seed"])
    for e in tl["sfx"]: m.add(m.sfx(e), e["t"], e["gain"])
    mix = music + m.mix[:N, None]
    mix, tl["master"] = BT.master(mix, SR, cfg["master"]["lufs"], cfg["master"]["true_peak"])
    return mix


# ---------- making a track from a new file ----------
def _click(f, n, gain):
    t = np.arange(n) / SR
    return np.sin(2 * np.pi * f * t) * np.exp(-t / .012) * gain


def preview(tr, out, seconds=15.0):
    """A clip to check a track by ear: 15 s of it (ending a few seconds after the drop) with a click on every beat (a
    higher one on each bar start) and a big hit on the drop. .m4a (or .wav)."""
    from .audio import Mix
    x = BT.decode(tr["_audio"], SR, 2)
    length = len(x) / SR
    D = tr.get("drop")
    w0 = 0.0 if D is None else min(max(0.0, D - 10), max(0.0, length - seconds))
    w1 = min(length, w0 + seconds)
    seg = x[int(w0 * SR):int(w1 * SR)].copy()
    lv = BT.lufs(seg, SR)
    if math.isfinite(lv): seg *= 10 ** ((-20 - lv) / 20)
    n = len(seg)
    beat, a0 = 60 / tr["tempo"], tr["bar_starts"][0]
    per = METERS[tr["meter"]]
    k = math.ceil((w0 - a0) / beat - 1e-9)
    clicks = 0
    while a0 + k * beat < w1:
        t = a0 + k * beat
        if t >= 0:
            bar_start = k % per == 0
            c = _click(2000 if bar_start else 1000, int(.05 * SR), .5 if bar_start else .3)
            i = int((t - w0) * SR)
            j = min(n, i + len(c))
            if j > i >= 0: seg[i:j] += c[:j - i, None]; clicks += 1
        k += 1
    if D is not None and w0 <= D < w1:
        m = Mix(1.6, 7)
        hit = m.hit(110, 40, .6, .6)
        crash = np.convolve(m.rng.standard_normal(int(1.2 * SR)), [1, -1], "same") * np.exp(-np.arange(int(1.2 * SR)) / (.35 * SR)) * .35
        h = np.zeros(int(1.2 * SR)); h[:len(hit)] += hit; h += crash
        i = int((D - w0) * SR)
        j = min(n, i + len(h))
        seg[i:j] += h[:j - i, None] * .9
    f = int(.02 * SR)
    seg[:f] *= _fade(f, "in")[:, None]; seg[-f:] *= _fade(f, "out")[:, None]
    seg *= .89 / max(1e-9, np.max(np.abs(seg)))
    from .audio import write_wav
    if out.lower().endswith(".wav"): write_wav(seg, out)
    else:
        with tempfile.TemporaryDirectory() as d:
            w = os.path.join(d, "preview.wav")
            write_wav(seg, w)
            p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", w, "-c:a", "aac", "-b:a", "160k", out], capture_output=True, text=True)
            if p.returncode: raise BT.AudioError(f"preview encode failed: {p.stderr[-300:]}")
    return {"preview": os.path.abspath(out), "window": [round(w0, 3), round(w1, 3)], "clicks": clicks,
            "drop_at": round(D - w0, 3) if D is not None and w0 <= D < w1 else None}


def detect(audio, out_json, meter=None):
    """Run the beat tracker on a new file and write its draft track.json (checked: false) next to it."""
    a = BT.analyze(audio, meter)
    base = os.path.dirname(os.path.abspath(out_json))
    rel = os.path.relpath(os.path.abspath(audio), base).replace(os.sep, "/")
    if rel.startswith(".."): raise StoryboardError([f"track: put the audio file next to {os.path.basename(out_json)} (in {base})"])
    warn = []
    if a["timing_spread_ms"] is not None and a["timing_spread_ms"] > 25: warn.append(f"the onsets stray {a['timing_spread_ms']} ms from one steady beat: the tempo may drift")
    if a["drop"] is None: warn.append("no drop found: the video starts the track on its first bar")
    if a["key"] is None: warn.append("no clear key note: tonal effects are swapped for unpitched ones")
    if a["meter"] != a["meter_guess"]: warn.append(f"meter given as {a['meter']}, the tracker guessed {a['meter_guess']}")
    stem = os.path.splitext(os.path.basename(audio))[0]
    tr = {"id": re.sub(r"[^\w-]+", "-", stem).strip("-").lower() or "track", "title": stem, "file": rel, "sha256": sha256(audio),
          "source": None, "licence": None, "proof": None,
          **{k: a[k] for k in ("length", "tempo", "meter", "first_beat", "bar_starts", "drop", "sections", "loop", "ending")},
          "key": {k: v for k, v in a["key"].items() if k != "confidence"} if a["key"] else None,
          "loudness_lufs": round(BT.lufs(BT.decode(audio, SR, 2), SR), 2), "checked": False,
          "detected": {"by": "storyboard/beats.py", "on": datetime.date.today().isoformat(), "meter_guess": a["meter_guess"],
                       "tempo_first_guess": a["tempo_first_guess"], "beat_strength": a["beat_strength"],
                       "timing_spread_ms": a["timing_spread_ms"], "key_confidence": a["key"]["confidence"] if a["key"] else None,
                       "warnings": warn}}
    with open(out_json, "w", encoding="utf-8") as f: json.dump(tr, f, ensure_ascii=False, indent=1)
    return tr


def mark_checked(path):
    """Hassan listened to the preview and the beats, bars and drop are right: the track may be used."""
    load_track(path, need_checked=False)
    with open(path, encoding="utf-8") as f: tr = json.load(f)
    tr["checked"], tr["checked_at"] = True, datetime.date.today().isoformat()
    with open(path, "w", encoding="utf-8") as f: json.dump(tr, f, ensure_ascii=False, indent=1)
    return tr
