#!/usr/bin/env python
"""checks.py: the objective checks for a finished reel. Free: numpy, Pillow, ffmpeg and the OCR engine built into Windows.

    python checks.py reel.mp4 [--events events.json] [--bpm 100] [--out checks.json] [--sheet seen.jpg] [--no-ocr]

It reads events.json (written by the render script next to the video) when there is one, and it always measures the
video file itself, so an events.json that does not match the picture is caught. A video without events.json gets the
frame measurements only: text boxes read off the frames by OCR, shots from cuts and fast moves, beats from the audio.

Checks (every failure becomes one plain fix instruction for the code model):
  contract        events.json is there and complete                          events.json
  events_true     the text boxes in events.json are what the video shows     events.json against OCR of the frames
  text_in_frame   every text box fully inside the 1080 x 1920 frame          events.json + frames
  text_safe       every text box inside the top 80% and the left 85%         events.json + frames
  text_off_dish   no text box over the dish's central area                   text boxes against the dish found in the frames
  on_beat         every event within 0.05 s of a beat                        events.json against the beat list; frames against the audio
  hard_cuts       hard cuts only into the end card                           frames (+ events.json)
  shot_length     shots last 4 to 6 s                                        events.json, or cuts and fast moves in the frames
  change_every_2s something visibly new at least every 2 s                   events.json + video_measure.py
  audio_peak      audio peak under -1 dBFS                                   the decoded audio track
"""
import argparse
import difflib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from video_measure import FPS, measure

HERE = Path(__file__).resolve().parent
W, H = 1080, 1920
SAFE_RIGHT = int(W * 0.85)          # 918: text must end at or before this x (the right 15% is phone UI)
SAFE_BOTTOM = int(H * 0.80)         # 1536: text must end at or above this y (the bottom 20% is phone UI)
MARGIN = 40                         # the margin the fix lines ask for; the rule itself is "inside the frame"
BEAT_TOL = 0.05
SHOT_MIN, SHOT_MAX = 4.0, 6.0
END_CARD_MIN, END_CARD_MAX = 2.0, 3.6   # "held about 2.5 s"
END_CARD_SEEK_MAX = 5.0                 # frames only: the last cut or fast move this close to the end is taken as the end card (a too-long card is then reported)
MAX_GAP = 2.0
PEAK_MAX_DB = -1.0
BPM_CHOICES = (100, 120, 90, 72, 150)   # every one is a whole number of frames per beat at 30 fps
GRID_STEP, GRID_PHASE = 15, 7           # frames looked at for text: every 0.5 s, starting at 0.233 s
EDGE_NEAR = 80                          # px: a text line whose box starts or ends this close to the frame edge is followed out to it
MAX_TEXT_H = 340                        # a text line read off a frame is at most this tall (titles are 154 to 230 px) ...
MAX_TEXT_AREA = int(0.16 * W * H)       # ... and covers at most 16% of the frame: bigger "text" is the tray rim or a card edge
CHECKS = [("contract", "events.json is there and complete"),
          ("events_true", "events.json matches the text seen in the video"),
          ("text_in_frame", "text fully inside the frame"),
          ("text_safe", "text inside the top 80% and left 85%"),
          ("text_off_dish", "text not over the dish's central area"),
          ("on_beat", "every event within 0.05 s of a beat"),
          ("hard_cuts", "hard cuts only into the end card"),
          ("shot_length", "shots last 4 to 6 s"),
          ("change_every_2s", "a visible change at least every 2 s"),
          ("audio_peak", "audio peak under -1 dBFS")]


# ---------------------------------------------------------------------------------------------- the beat grid
def beat_times(bpm, dur):
    """Every beat from t = 0 to the end of the video, in seconds."""
    period = 60.0 / bpm
    return [round(i * period, 3) for i in range(int(dur / period + 1e-6) + 1)]


def suggest_layout(beats, dur):
    """A shot layout on the beat grid that satisfies shot_length: (shot starts, end-card start) or None."""
    ends = [b for b in beats if END_CARD_MIN <= dur - b <= END_CARD_MAX]
    for end in sorted(ends, key=lambda b: abs((dur - b) - 2.5)):
        for n in (3, 2, 4):
            starts, ok = [0.0], True
            for i in range(1, n):
                starts.append(min(beats, key=lambda b: abs(b - end * i / n)))
            spans = [b - a for a, b in zip(starts, starts[1:] + [end])]
            ok = all(SHOT_MIN <= s <= SHOT_MAX for s in spans)
            if ok:
                return starts, end
    return None


def pick_bpm(dur, fps=30):
    """The tempo the harness uses: the first of BPM_CHOICES whose beat is a whole number of frames and that allows
    shots of 4 to 6 s plus an end card of about 2.5 s, all starting on beats."""
    for bpm in BPM_CHOICES:
        frames = fps * 60.0 / bpm
        if abs(frames - round(frames)) < 1e-9 and suggest_layout(beat_times(bpm, dur), dur):
            return bpm
    return BPM_CHOICES[0]


def _nearest(beats, t):
    b = min(beats, key=lambda x: abs(x - t))
    return b, t - b


def _f(t):
    return f"{t:.2f}".rstrip("0").rstrip(".") if abs(t - round(t, 2)) < 1e-9 else f"{t:.2f}"


def _beat_options(beats, t):
    """'1.2 or 1.8': the beats on both sides of t."""
    lo = [b for b in beats if b <= t]
    hi = [b for b in beats if b > t]
    opts = ([lo[-1]] if lo else []) + ([hi[0]] if hi else [])
    return " or ".join(_f(b) for b in opts)


# ---------------------------------------------------------------------------------------------- events.json
def load_events(path, dur):
    """-> (events or None, problems). events = {"text": [...], "changes": [...], "cuts": [...], "end_card": s or None}."""
    p = Path(path)
    if not p.is_file():
        return None, [f"There is no events.json next to the video. Write it to the folder of job[\"out\"] with json.dump, "
                      "with the keys text, changes, cuts and end_card."]
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as e:
        return None, [f"events.json is not valid JSON ({str(e)[:80]}). Write it with json.dump(..., ensure_ascii=False)."]
    if not isinstance(raw, dict):
        return None, ["events.json must be one JSON object with the keys text, changes, cuts and end_card."]

    def num(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
        return float(v)

    def first(d, *names):
        for n in names:
            if isinstance(d, dict) and n in d:
                return d[n]
        return None

    probs, ev = [], {"text": [], "changes": [], "cuts": [], "end_card": None}
    for key in ("text", "changes", "cuts"):
        if not isinstance(raw.get(key), list):
            probs.append(f"events.json has no list \"{key}\" (use an empty list when there is none).")
    for i, it in enumerate(raw.get("text") if isinstance(raw.get("text"), list) else []):
        words = first(it, "words", "text", "string")
        v = {"x": num(first(it, "x")), "y": num(first(it, "y")), "width": num(first(it, "width", "w")),
             "height": num(first(it, "height", "h")), "start": num(first(it, "start", "t0")), "end": num(first(it, "end", "t1"))}
        miss = [k for k, x in v.items() if x is None]
        if not isinstance(words, str) or not words.strip():
            miss.insert(0, "words")
        if miss:
            probs.append(f"events.json text item {i + 1} lacks {', '.join(miss)} (each text item needs words, x, y, width, height, start, end as numbers in pixels and seconds).")
            continue
        if v["width"] <= 0 or v["height"] <= 0 or v["end"] <= v["start"] or v["start"] < -0.01 or v["end"] > dur + 0.05:
            probs.append(f"events.json text item {i + 1} («{words}») has impossible numbers (width {v['width']:.0f}, height {v['height']:.0f}, "
                         f"start {v['start']:.2f}, end {v['end']:.2f}); width and height must be above 0 and 0 <= start < end <= {dur:.0f}.")
            continue
        ev["text"].append({"words": words.strip(), **v})
    for i, it in enumerate(raw.get("changes") if isinstance(raw.get("changes"), list) else []):
        t = num(it) if not isinstance(it, dict) else num(first(it, "time", "t", "start"))
        if t is None or not -0.01 <= t <= dur + 0.05:
            probs.append(f"events.json change {i + 1} has no usable \"time\" (seconds, 0 to {dur:.0f}).")
            continue
        kind = str(first(it, "kind", "type") or "change").lower() if isinstance(it, dict) else "change"
        ev["changes"].append({"time": t, "kind": kind, "what": str(first(it, "what", "note") or "") if isinstance(it, dict) else ""})
    for i, it in enumerate(raw.get("cuts") if isinstance(raw.get("cuts"), list) else []):
        t = num(it) if not isinstance(it, dict) else num(first(it, "time", "t"))
        if t is None or not -0.01 <= t <= dur + 0.05:
            probs.append(f"events.json cut {i + 1} has no usable \"time\" (seconds).")
            continue
        ev["cuts"].append({"time": t})
    ec = raw.get("end_card")
    ec = num(first(ec, "time", "start", "t")) if isinstance(ec, dict) else num(ec)
    if ec is None or not 0 < ec < dur:
        probs.append(f"events.json has no \"end_card\": the second (a number below {dur:.0f}) at which the end card starts.")
    else:
        ev["end_card"] = ec
    if isinstance(raw.get("text"), list) and not ev["text"] and not any("text item" in p for p in probs):
        probs.append("events.json lists no text item, but the video must show the shop name and a call to action: list every string you draw.")
    return ev, probs


# ---------------------------------------------------------------------------------------------- frames
def grab_frames(mp4, frame_numbers):
    """{frame number: RGB array} for the given frame numbers, in one ffmpeg run."""
    nums = sorted(set(int(n) for n in frame_numbers if n >= 0))
    if not nums:
        return {}
    sel = "+".join(f"eq(n\\,{n})" for n in nums)
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", f"select={sel},scale={W}:{H}", "-fps_mode", "passthrough",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    n = len(r.stdout) // (W * H * 3)
    arr = np.frombuffer(r.stdout[:n * W * H * 3], np.uint8).reshape(n, H, W, 3)
    return {nums[i]: arr[i] for i in range(min(n, len(nums)))}


def ocr_images(images, scales=(1, 2), lang="ar-SA"):
    """{key: [(x0, y0, x1, y1, words)]} from the Windows OCR engine for {key: PIL image}; each image is read at the
    given reductions (big titles are found more often at half size). None when the engine is not available."""
    if os.name != "nt":
        return None
    ps1 = HERE / "ocr_frames.ps1"
    if not ps1.is_file():
        return None
    if not images:
        return {}
    with tempfile.TemporaryDirectory(prefix="reel-ocr-") as tmp:
        jobs = []
        for i, (key, im) in enumerate(images.items()):
            for scale in scales:
                path = os.path.join(tmp, f"f{i}_s{scale}.jpg")
                (im if scale == 1 else im.resize((im.width // scale, im.height // scale), Image.LANCZOS)).save(path, quality=93)
                jobs.append((path, key, scale))
        lst, out = os.path.join(tmp, "list.txt"), os.path.join(tmp, "boxes.json")
        Path(lst).write_text("\n".join(j[0] for j in jobs), encoding="utf-8")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1), "-List", lst,
                                "-Out", out, "-Lang", lang], capture_output=True, timeout=600)
            data = json.loads(Path(out).read_text(encoding="utf-8-sig"))
        except Exception:
            return None
        if r.returncode != 0:
            return None
        by_path = {f["path"]: f.get("lines") or [] for f in data.get("frames") or []}
    res = {key: [] for key in images}
    for path, key, scale in jobs:
        for ln in by_path.get(path, []):
            ws = ln.get("words") or []
            if isinstance(ws, dict):
                ws = [ws]
            if not ws:
                continue
            x0, y0 = min(w["x"] for w in ws) * scale, min(w["y"] for w in ws) * scale
            x1, y1 = max(w["x"] + w["w"] for w in ws) * scale, max(w["y"] + w["h"] for w in ws) * scale
            res[key].append((x0, y0, x1, y1, " ".join(w["text"] for w in reversed(ws))))   # the engine lists Arabic words left to right
    return res


def _letters(s):
    return re.sub(r"[^؀-ۿa-zA-Z]", "", s or "")


def _like_known(words, known, box_h, need=0.6):
    """Is this OCR string (at least 4 letters) a re-reading of text found elsewhere in the video, and about as tall as that text? OCR garbles
    Arabic by a letter or two (مطعم, مطمم, مطعى), so compare by similarity, not equality; a read that is 2x taller than the line it
    resembles is food texture, not that line."""
    w = _letters(words)
    return len(w) >= 4 and any(len(k) >= 3 and difflib.SequenceMatcher(None, w, k).ratio() >= need and 0.55 <= box_h / max(kh, 1) <= 1.7
                               for k, kh in known)


def _same_text(a, b, need=0.4):
    """Can two OCR strings be the same line? Short or garbled reads count as 'maybe' so one bad frame does not split an item; two clearly different
    strings (a hook word and the title that replaces it on the same spot) do not."""
    la, lb = _letters(a), _letters(b)
    return len(la) < 4 or len(lb) < 4 or difflib.SequenceMatcher(None, la, lb).ratio() >= need


def _area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _inter(a, b):
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def ink_box(rgb, box, ink=None):
    """Tighten or widen a rough text box to the pixels that really carry the text's colour, following the line out to
    the frame edge when the text runs off it. ink: the text colour when it is already known (else it is worked out from
    the box). -> ((x0, y0, x1, y1), ink colour) or None when nothing flat and contrasting is there."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    w, h = x1 - x0, y1 - y0
    if w < 24 or h < 16:
        return None
    crop = rgb[y0:y1, x0:x1].reshape(-1, 3).astype(np.float32)
    pad = max(6, int(0.15 * h))
    X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    ring = [r.reshape(-1, 3) for r in (rgb[Y0:y0, X0:X1], rgb[y1:Y1, X0:X1], rgb[y0:y1, X0:x0], rgb[y0:y1, x1:X1]) if r.size]
    bg = np.median(np.concatenate(ring).astype(np.float32) if ring else crop, axis=0)
    if ink is None:
        dist = np.linalg.norm(crop - bg, axis=1)
        far = crop[dist > max(45.0, 0.5 * float(np.percentile(dist, 95)))]
        if len(far) < 0.04 * len(crop):
            return None
        ink = np.median(far, axis=0)
        if float(np.median(np.linalg.norm(far - ink, axis=1))) > 30:    # text is one flat colour; food texture is not
            return None
    ink = np.asarray(ink, dtype=np.float32)
    contrast = float(np.linalg.norm(ink - bg))
    if contrast < 60:
        return None
    tol = min(70.0, 0.45 * contrast)
    by0, by1 = max(0, y0 - int(0.3 * h)), min(H, y1 + int(0.3 * h))
    m = np.linalg.norm(rgb[by0:by1].astype(np.float32) - ink, axis=2) < tol
    if m[y0 - by0:y1 - by0, x0:x1].mean() < 0.05:           # hardly any of that colour in the box: the text is not there
        return None
    has = m.sum(axis=0) >= max(3, int(0.03 * h))
    inside = np.nonzero(has[x0:x1])[0]
    if not len(inside):
        return None
    xa, xb = x0 + int(inside[0]), x0 + int(inside[-1])
    gap = max(12, int(0.45 * h))                            # about one word space
    while 0 < xa <= EDGE_NEAR:                              # only a line that already hugs the frame edge can run off it (a dark label on a dark background must not)
        seg = np.nonzero(has[max(0, xa - gap):xa])[0]
        if not len(seg):
            break
        xa = max(0, xa - gap) + int(seg[0])
    while W - 1 > xb >= W - 1 - EDGE_NEAR:
        seg = np.nonzero(has[xb + 1:xb + 1 + gap])[0]
        if not len(seg):
            break
        xb = xb + 1 + int(seg[-1])
    rows = np.nonzero(m[:, xa:xb + 1].sum(axis=1) >= max(2, int(0.01 * (xb - xa + 1))))[0]
    if not len(rows):
        return None
    if m[rows[0]:rows[-1] + 1, xa:xb + 1].mean() > 0.75:    # a filled block (a card, a flat background), not letters
        return None
    b = (xa, by0 + int(rows[0]), xb + 1, by0 + int(rows[-1]) + 1)
    if b[3] - b[1] < 20 or b[2] - b[0] < 30:
        return None
    if b[3] - b[1] > MAX_TEXT_H or (b[2] - b[0]) * (b[3] - b[1]) > MAX_TEXT_AREA:   # not a line of text: the cream rim of the tray, a card edge
        return None
    return b, ink


def find_text(frames):
    """The text on screen, read off the frames: [{box, words, t0, t1, frames: {n: box}}], or None without OCR.
    Pass 1: OCR on the frames. Pass 2: OCR on a black-and-white picture of the pixels that have one of the text colours
    found in pass 1 (this finds text lying on the food, which OCR misses on the photo). Then each item is followed
    through the neighbouring frames by its colour, so a frame where OCR failed does not split it."""
    lines = ocr_images({n: Image.fromarray(f) for n, f in frames.items()})
    if lines is None:
        return None
    found = {n: [] for n in frames}                        # n -> [[box, words, ink]]

    def add(n, res, words):
        if not res:
            return
        b, ink = res
        for o in found[n]:
            if _inter(o[0], b) > 0.5 * min(_area(o[0]), _area(b)):
                o[0] = (min(o[0][0], b[0]), min(o[0][1], b[1]), max(o[0][2], b[2]), max(o[0][3], b[3]))
                o[1] = o[1] if len(o[1]) >= len(words) else words
                return
        found[n].append([b, words, ink])

    for n in sorted(frames):
        for ln in sorted(lines.get(n) or [], key=lambda l: -_area(l)):
            if len(_letters(ln[4])) >= 3:                  # one or two letters is the engine reading food texture
                add(n, ink_box(frames[n], ln[:4]), ln[4])
    known = [(_letters(o[1]), o[0][3] - o[0][1]) for n in found for o in found[n]]      # what pass 1 read: pass 2 may only find the same words again
    palette = []                                           # the text colours of this video, most used first
    for ink in [o[2] for n in sorted(found) for o in found[n]]:
        for c in palette:
            if np.linalg.norm(c[0] - ink) < 40:
                c[1] += 1
                break
        else:
            palette.append([ink, 1])
    palette = [c[0] for c in sorted(palette, key=lambda c: -c[1])[:3]]
    if palette:
        masks = {}
        for n, f in frames.items():
            if n % GRID_STEP != GRID_PHASE:
                continue
            for i, ink in enumerate(palette):
                near = np.linalg.norm(f.astype(np.float32) - ink, axis=2) < 50
                if 0.002 < near.mean() < 0.5:
                    masks[(n, i)] = Image.fromarray(np.where(near, 0, 255).astype(np.uint8))
        for (n, i), lns in (ocr_images(masks, scales=(2, 3)) or {}).items():
            for ln in lns:
                if _like_known(ln[4], known, ln[3] - ln[1]):              # rice and chicken texture reads as Arabic gibberish: keep only real repeats
                    add(n, ink_box(frames[n], ln[:4], palette[i]), ln[4])
    items = []
    for n in sorted(frames):
        for b, words, ink in found[n]:
            hit = None
            for it in items:
                last_n = max(it["frames"])
                lb = it["frames"][last_n]
                if 0 < n - last_n <= 2 * GRID_STEP + 2 and _inter(lb, b) > 0.4 * min(_area(lb), _area(b)) and _same_text(words, it["words"]):
                    hit = it
                    break
            if hit is None:
                hit = {"frames": {}, "words": words, "ink": ink}
                items.append(hit)
            hit["frames"][n] = b
            if len(words) > len(hit["words"]):
                hit["words"] = words
    order = sorted(frames)
    for it in items:                                       # follow each item by its colour through frames where OCR missed it
        for step in (-1, 1):
            while True:
                edge = min(it["frames"]) if step < 0 else max(it["frames"])
                i = order.index(edge) + step
                if not 0 <= i < len(order) or abs(order[i] - edge) > GRID_STEP + 2:
                    break
                seed = it["frames"][edge]
                res = ink_box(frames[order[i]], seed, it["ink"])
                if not res or _inter(res[0], seed) < 0.4 * min(_area(res[0]), _area(seed)):
                    break
                it["frames"][order[i]] = res[0]
        for n in order:
            if min(it["frames"]) < n < max(it["frames"]) and n not in it["frames"]:
                near = it["frames"][min(it["frames"], key=lambda k: abs(k - n))]
                res = ink_box(frames[n], near, it["ink"])
                if res and _inter(res[0], near) >= 0.4 * min(_area(res[0]), _area(near)):
                    it["frames"][n] = res[0]
    merged = []
    for it in sorted(items, key=lambda it: min(it["frames"])):      # two finds of the same line that grew into each other
        for o in merged:
            common = set(o["frames"]) & set(it["frames"])
            if common and all(_inter(o["frames"][n], it["frames"][n]) > 0.5 * min(_area(o["frames"][n]), _area(it["frames"][n])) for n in common):
                o["frames"].update({n: b for n, b in it["frames"].items() if n not in o["frames"]})
                if len(it["words"]) > len(o["words"]):
                    o["words"] = it["words"]
                break
        else:
            merged.append(it)
    for it in merged:
        bs = np.array(list(it["frames"].values()), dtype=np.float32)
        it["box"] = tuple(int(v) for v in np.median(bs, axis=0))   # the resting box: entry and exit frames do not move it
        it["t0"], it["t1"] = min(it["frames"]) / FPS, max(it["frames"]) / FPS
        it.pop("ink", None)
    return merged


def dish_area(rgb, exclude=()):
    """Where the food is in a frame: the warm, saturated, lit pixels (rice, chicken, potato, onion), without the text
    boxes. -> dict(cx, cy, rx, ry) of the food's extent in pixels, or None when there is no dish to speak of."""
    a = rgb[::4, ::4].astype(np.float32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx, mn = a.max(axis=2), a.min(axis=2)
    food = ((mx - mn) / np.maximum(mx, 1.0) * (mx / 255.0) > 0.24) & (mx > 84) & (r > g) & (g > b)
    for (x0, y0, x1, y1) in exclude:
        food[max(0, int(y0) // 4 - 3):int(y1) // 4 + 4, max(0, int(x0) // 4 - 3):int(x1) // 4 + 4] = False
    lum = a.mean(axis=2)                                    # food is textured (rice, glaze); a smooth warm glow or a wood backdrop is not
    g = np.zeros_like(lum)
    g[:, 1:] += np.abs(np.diff(lum, axis=1))
    g[1:, :] += np.abs(np.diff(lum, axis=0))
    food &= (g + np.roll(g, 1, 0) + np.roll(g, -1, 0) + np.roll(g, 1, 1) + np.roll(g, -1, 1)) / 5 > 2.0
    if food.mean() < 0.03:
        return None

    def main_run(counts):                                   # the stretch around the peak where the food is dense: a small orange label or glow elsewhere does not count
        peak = int(np.argmax(counts))
        thr = 0.2 * counts[peak]
        lo = hi = peak
        while lo > 0 and counts[lo - 1] >= thr:
            lo -= 1
        while hi < len(counts) - 1 and counts[hi + 1] >= thr:
            hi += 1
        return lo, hi + 1

    xl, xh = (v * 4.0 for v in main_run(food.sum(axis=0)))
    yl, yh = (v * 4.0 for v in main_run(food.sum(axis=1)))
    return {"cx": float((xl + xh) / 2), "cy": float((yl + yh) / 2), "rx": float((xh - xl) / 2), "ry": float((yh - yl) / 2)}


def over_centre(box, dish):
    """Does the box reach into the dish's central area (the ellipse with half the dish's width and height)?"""
    if not dish:
        return False
    a, b = max(1.0, 0.5 * dish["rx"]), max(1.0, 0.5 * dish["ry"])
    px = min(max(dish["cx"], box[0]), box[2])
    py = min(max(dish["cy"], box[1]), box[3])
    return ((px - dish["cx"]) / a) ** 2 + ((py - dish["cy"]) / b) ** 2 < 1.0


# ---------------------------------------------------------------------------------------------- the checks
class Report:
    def __init__(self):
        self.status = {cid: "not_checked" for cid, _ in CHECKS}
        self.note = {cid: "" for cid, _ in CHECKS}
        self.source = {cid: "" for cid, _ in CHECKS}
        self.findings = []

    def ran(self, cid, source, note=""):
        if self.status[cid] == "not_checked":
            self.status[cid] = "pass"
        self.source[cid] = (self.source[cid] + " + " + source) if self.source[cid] and source not in self.source[cid] else (self.source[cid] or source)
        if note:
            self.note[cid] = (self.note[cid] + " " + note).strip()

    def fail(self, cid, fix, t=None, src="frames"):
        self.status[cid] = "fail"
        self.findings.append({"check": cid, "t": None if t is None else round(float(t), 2), "src": src, "fix": fix})

    def skip(self, cid, why):
        if self.status[cid] == "not_checked":
            self.note[cid] = why


def _span(it):
    return f"{_f(it['t0'])} to {_f(it['t1'])} s" if it["t1"] - it["t0"] > 0.05 else f"{_f(it['t0'])} s"


def _box_rules(rep, box, label, when, src, t):
    """The two position rules on one text box. box = (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    out = []
    if x0 < 0:
        out.append(f"{abs(x0):.0f} px past the left edge")
    if y0 < 0:
        out.append(f"{abs(y0):.0f} px past the top edge")
    if x1 > W:
        out.append(f"{x1 - W:.0f} px past the right edge")
    if y1 > H:
        out.append(f"{y1 - H:.0f} px past the bottom edge")
    room = SAFE_RIGHT - 2 * MARGIN
    if out:
        how = (f"its width {w:.0f} px does not fit: make the font smaller or break the line so the box is at most {room} px wide, then "
               if w > room else "")
        rep.fail("text_in_frame", f"{label} ({when}) is cut off by the frame: its box x {x0:.0f} to {x1:.0f}, y {y0:.0f} to {y1:.0f} lies "
                 f"{' and '.join(out)}. {how.capitalize() if how else ''}{'p' if how else 'P'}lace it with x >= {MARGIN} and x + width <= {SAFE_RIGHT}, "
                 f"y >= {MARGIN} and y + height <= {SAFE_BOTTOM} (if you position text by its centre, x = centre - width / 2).", t, src)
    zone = []
    if x1 > SAFE_RIGHT and x0 < W:
        zone.append(f"its right end x = {min(x1, W):.0f} is in the right 15% (x above {SAFE_RIGHT})")
    if y1 > SAFE_BOTTOM and y0 < H:
        zone.append(f"its bottom y = {min(y1, H):.0f} is in the bottom 20% (y above {SAFE_BOTTOM})")
    if zone:
        move = []
        if x1 > SAFE_RIGHT:
            move.append(f"shift it left by {x1 - SAFE_RIGHT:.0f} px or more" if w <= SAFE_RIGHT - MARGIN and x0 - (x1 - SAFE_RIGHT) >= 0 else
                        f"make it narrower (it is {w:.0f} px wide; at most {room} px fits between x = {MARGIN} and x = {SAFE_RIGHT})")
        if y1 > SAFE_BOTTOM:
            move.append(f"move it up by {y1 - SAFE_BOTTOM:.0f} px or more")
        rep.fail("text_safe", f"{label} ({when}) sits in a phone-UI zone: {' and '.join(zone)}. {'; '.join(move).capitalize()}.", t, src)


def _dish_fix(rep, box, dish, label, when, src, t):
    a, b = 0.5 * dish["rx"], 0.5 * dish["ry"]
    top = dish["cy"] - b
    rep.fail("text_off_dish", f"{label} ({when}) lies over the middle of the dish: its box x {box[0]:.0f} to {box[2]:.0f}, y {box[1]:.0f} to {box[3]:.0f} "
             f"reaches into the dish's central area (centre {dish['cx']:.0f}, {dish['cy']:.0f}; {2 * a:.0f} x {2 * b:.0f} px). "
             f"Move the text up so its bottom is at y <= {max(MARGIN + (box[3] - box[1]), top - 20):.0f}, or lower or shrink the dish while the text is on screen.", t, src)


def run_checks(mp4, events_path=None, beats=None, dur=None, require_events=False, use_ocr=True, meas=None, sheet=None):
    """All checks on one video. beats: the harness's beat list (None: take the beat from the audio).
    require_events: a missing events.json is a failure (the harness) instead of 'frame measurements only' (old videos)."""
    mp4 = Path(mp4)
    rep = Report()
    meas = meas or measure(mp4)
    pic, au = meas.get("picture") or {}, meas.get("audio") or {}
    n_frames = pic.get("frames") or 0
    dur = float(dur or n_frames / FPS)
    events_path = Path(events_path) if events_path else mp4.with_name("events.json")
    ev, probs = (None, [])
    if events_path.is_file() or require_events:
        ev, probs = load_events(events_path, dur)
        rep.ran("contract", "events.json")
        for p in probs:
            rep.fail("contract", p, None, "events.json")
    else:
        rep.skip("contract", "this video has no events.json")
        rep.skip("events_true", "this video has no events.json")
    grid = beats
    if grid is None and au.get("bpm"):                       # no list from the harness: the beat measured in the audio, with half beats
        half = au["period_s"] / 2
        grid = [round(au["phase_s"] % half + i * half, 3) for i in range(int(dur / half) + 2)]
    grid_name = "the beat list" if beats is not None else "the beats and half beats measured in the music"

    # ---- text: boxes from events.json, and boxes read off the frames
    grid_frames = list(range(GRID_PHASE, n_frames, GRID_STEP))
    extra = [int(round((t["start"] + t["end"]) / 2 * FPS)) for t in (ev["text"] if ev else [])]
    frames = grab_frames(mp4, grid_frames + [min(max(n, 0), max(n_frames - 1, 0)) for n in extra]) if n_frames else {}
    seen = find_text(frames) if use_ocr and frames else None
    lines = seen                                                 # None: no OCR on this machine (or switched off)
    seen = seen or []
    declared = ev["text"] if ev else []

    def dish_at(n):
        boxes = [it["frames"][n] for it in seen if n in it["frames"]]
        boxes += [(t["x"], t["y"], t["x"] + t["width"], t["y"] + t["height"]) for t in declared if t["start"] <= n / FPS <= t["end"]]
        return dish_area(frames[n], boxes)

    if declared:
        for cid in ("text_in_frame", "text_safe"):
            rep.ran(cid, "events.json")
        rep.ran("text_off_dish", "events.json boxes, dish from frames")
        for t in declared:
            box = (t["x"], t["y"], t["x"] + t["width"], t["y"] + t["height"])
            label, when = f"The text «{t['words']}»", f"{_f(t['start'])} to {_f(t['end'])} s"
            _box_rules(rep, box, label, when, "events.json", t["start"])
            hold = [n for n in frames if t["start"] + 0.2 <= n / FPS <= t["end"] - 0.2] or \
                   [min(frames, key=lambda n: abs(n / FPS - (t["start"] + t["end"]) / 2))] if frames else []
            for n in sorted(hold):
                d = dish_at(n)
                if over_centre(box, d):
                    _dish_fix(rep, box, d, label, f"at {_f(n / FPS)} s", "events.json + frames", n / FPS)
                    break
    if lines is None:
        why = "OCR was switched off" if not use_ocr else "the Windows OCR engine (Arabic) is not available on this machine"
        for cid in ("text_in_frame", "text_safe", "text_off_dish"):
            rep.skip(cid, f"no text boxes to check: {why} and there is no events.json" if not declared else "")
        if ev:
            rep.skip("events_true", why)
    else:
        for cid in ("text_in_frame", "text_safe", "text_off_dish"):
            rep.ran(cid, "frames (OCR)")
        if ev:
            rep.ran("events_true", "events.json against frames (OCR)")
        for it in seen:
            b = it["box"]
            label, when = f"The text read as «{it['words']}»", _span(it)
            covered = None
            if ev:
                for t in declared:
                    tb = (t["x"] - 24, t["y"] - 24, t["x"] + t["width"] + 24, t["y"] + t["height"] + 24)
                    if t["start"] - 0.4 <= it["t1"] and it["t0"] <= t["end"] + 0.4 and _inter(tb, b) >= 0.6 * _area(b):
                        covered = t
                        break
                if covered is None:
                    near = min(declared, key=lambda t: abs((t["start"] + t["end"]) / 2 - (it["t0"] + it["t1"]) / 2), default=None)
                    hint = (f" The nearest entry is «{near['words']}» with x {near['x']:.0f}, y {near['y']:.0f}, width {near['width']:.0f}, "
                            f"height {near['height']:.0f}, {_f(near['start'])} to {_f(near['end'])} s." if near else "")
                    rep.fail("events_true", f"The video shows text at x {b[0]} to {b[2]}, y {b[1]} to {b[3]} ({when}) that no text entry in events.json "
                             f"covers.{hint} Compute x, y, width and height from the picture you really draw (top-left corner = centre minus half the size, "
                             "at the final scale) and list every string.", it["t0"], "frames")
            fs = sorted(it["frames"])                              # clipped = on the frame edge in a sampled frame that is not just the slide-in or slide-out
            touch = [(n, [name for name, on in (("left", fb[0] <= 1), ("right", fb[2] >= W - 1), ("top", fb[1] <= 1), ("bottom", fb[3] >= H - 1)) if on])
                     for n, fb in ((n, it["frames"][n]) for n in fs)]
            touch = [(n, e) for n, e in touch if e]
            touch = [(n, e) for n, e in touch if n not in (fs[0], fs[-1]) or len(touch) >= 2]
            edges = touch[0][1] if touch else []
            if edges:
                cb = tuple(int(v) for v in it["frames"][touch[0][0]])
                cwhen = f"at {_f(touch[0][0] / FPS)} s" + (f", still there at {_f(touch[-1][0] / FPS)} s" if len(touch) > 1 else "")
                wide = cb[2] - cb[0]
                rep.fail("text_in_frame", f"{label} ({cwhen}) runs into the {' and '.join(edges)} edge of the frame (seen at x {cb[0]} to {cb[2]}, y {cb[1]} to {cb[3]}): "
                         f"it is cut off or has no margin. "
                         + (f"It is at least {wide} px wide, too wide for the safe area: make the font smaller or break the line so it is at most {SAFE_RIGHT - 2 * MARGIN} px wide, and "
                            if wide > SAFE_RIGHT - 2 * MARGIN else "Move it so that ")
                         + f"its box starts at x >= {MARGIN} and ends at x <= {SAFE_RIGHT} (if you position text by its centre, x = centre - width / 2).", touch[0][0] / FPS, "frames")
            if covered is None:                                   # a box events.json does not vouch for: the frame box gets the rules itself
                _box_rules(rep, (max(b[0], 0), max(b[1], 0), min(b[2], W), min(b[3], H)), label, when, "frames", it["t0"])
                for n in sorted(it["frames"]):
                    d = dish_at(n)
                    if over_centre(it["frames"][n], d):
                        _dish_fix(rep, it["frames"][n], d, label, f"at {_f(n / FPS)} s", "frames", n / FPS)
                        break

    if lines is not None and not seen and not declared:           # OCR ran and read nothing: that is "unverified", not a pass
        for cid in ("text_in_frame", "text_safe", "text_off_dish"):
            rep.status[cid], rep.source[cid] = "not_checked", ""
            rep.note[cid] = "OCR read no text in this video (it may lie on the food, be too dark or too low in contrast, or use a font OCR cannot read) and there is no events.json: unverified."

    # ---- beats
    cuts = list(pic.get("cuts") or [])
    end_card = ev["end_card"] if ev else None
    if ev and grid:
        rep.ran("on_beat", "events.json against " + grid_name)
        timed = [(t["start"], f"The text «{t['words']}» starts") for t in declared] + \
                [(c["time"], f"The {c['kind']} change" + (f" ({c['what'][:40]})" if c["what"] else "") + " is") for c in ev["changes"]] + \
                [(c["time"], "The hard cut is") for c in ev["cuts"]] + ([(end_card, "The end card starts")] if end_card is not None else [])
        for t, what in sorted(timed):
            _, off = _nearest(grid, t)
            if abs(off) > BEAT_TOL + 1e-6:
                rep.fail("on_beat", f"{what} at {_f(t)} s, {abs(off):.2f} s off the beat. Move it to {_beat_options(grid, t)} s "
                         f"(every start time must be one of the beats: {', '.join(_f(b) for b in grid[:6])}, ...).", t, "events.json")
    if grid and beats is not None and au.get("hit_times"):       # the music itself must sit on the harness's beat list
        hits = np.array(au["hit_times"])
        inside = [b for b in beats if 0.3 <= b <= dur - 0.6]
        support = float(np.mean([np.min(np.abs(hits - b)) <= BEAT_TOL for b in inside])) if inside else 1.0
        rep.ran("on_beat", "audio against " + grid_name, f"{support:.0%} of the listed beats carry an audible hit.")
        if support < 0.5:
            rep.fail("on_beat", f"Only {support:.0%} of the beats in the list carry an audible hit in the music. Start bar 1 at t = 0 and put a drum hit "
                     f"on every beat ({', '.join(_f(b) for b in beats[:5])}, ... s); do not delay or swing the pattern.", None, "audio")
    elif beats is not None and not au.get("bpm"):
        rep.ran("on_beat", "audio against " + grid_name)
        rep.fail("on_beat", "The music has no clear beat (too few audible hits). Put a drum hit on every beat of the list.", None, "audio")
    if grid and not ev:                                           # frames only: where the picture changes against the measured beat
        tol = BEAT_TOL + 0.5 / FPS
        evs = sorted(set(pic.get("events") or []) | set(cuts))
        off = [(t, _nearest(grid, t)[1]) for t in evs]
        bad = [(t, o) for t, o in off if abs(o) > tol]
        bad_cuts = [t for t, o in bad if t in cuts]
        rep.ran("on_beat", "frames against " + grid_name,
                f"{len(evs) - len(bad)} of {len(evs)} measured picture changes start within {BEAT_TOL} s of a beat or half beat "
                f"({au.get('bpm')} BPM measured).")
        if bad_cuts or (len(bad) >= 2 and len(bad) > 0.25 * len(evs)):
            for t, o in bad:
                rep.fail("on_beat", f"The picture change at {_f(t)} s starts {abs(o):.2f} s off the nearest beat" + ("" if beats is not None else " or half beat of the music")
                         + f" ({'a hard cut' if t in cuts else 'measured from frames'}). Move it to {_beat_options(grid, t)} s.", t, "frames")
    elif not grid:
        rep.skip("on_beat", "no beat list was given and no beat could be measured in the audio")

    # ---- hard cuts
    rep.ran("hard_cuts", "frames" + (" + events.json" if ev else ""))
    fast = list(pic.get("fast_moves") or [])
    if end_card is None:                                          # no events.json: the end card starts at the last cut or fast move in its window
        late = [t for t in cuts + fast if END_CARD_MIN - 0.5 <= dur - t <= END_CARD_SEEK_MAX]
        end_card_seen = max(late) if late else None
    else:
        end_card_seen = end_card
    how = ("Keep the tray drawn through the change and hand over around it: move the background, the light or the camera over 0.3 to 0.6 s "
           "instead of swapping the whole picture between two frames.")
    listed = set()
    for t in cuts:
        if end_card_seen is not None and abs(t - end_card_seen) <= 0.2:
            continue
        listed.add(round(t, 1))
        rep.fail("hard_cuts", f"Hard cut at {_f(t)} s (the whole picture changes inside one frame). A hard cut is allowed only into the end card"
                 + (f" ({_f(end_card_seen)} s)" if end_card_seen is not None else "") + f". {how}", t, "frames")
    for c in (ev["cuts"] if ev else []):
        if (end_card is None or abs(c["time"] - end_card) > 0.07) and round(c["time"], 1) not in listed:
            rep.fail("hard_cuts", f"events.json lists a hard cut at {_f(c['time'])} s. A hard cut is allowed only into the end card"
                     + (f" ({_f(end_card)} s)" if end_card is not None else "") + f". {how}", c["time"], "events.json")

    # ---- shot lengths
    layout = suggest_layout(beats, dur) if beats else None
    tip = (f" With this beat list a layout that fits is: shots starting at {', '.join(_f(s) for s in layout[0])} s and the end card at {_f(layout[1])} s."
           if layout else " Use 3 shots of 4 to 5 s and an end card of about 2.5 s.")
    if ev:
        rep.ran("shot_length", "events.json")
        if end_card is not None:
            starts = sorted(set([0.0] + [c["time"] for c in ev["changes"] if "shot" in c["kind"]] + [c["time"] for c in ev["cuts"]]))
            starts = [s for i, s in enumerate(starts) if s < end_card - 0.1 and (i == 0 or s - starts[i - 1] > 0.1)]
            bounds = starts + [end_card]
            for i, (a, b) in enumerate(zip(bounds, bounds[1:]), 1):
                if not SHOT_MIN - 0.05 <= b - a <= SHOT_MAX + 0.05:
                    rep.fail("shot_length", f"Shot {i} runs {_f(a)} to {_f(b)} s = {b - a:.1f} s; every shot must last {SHOT_MIN:.0f} to {SHOT_MAX:.0f} s "
                             f"(a shot starts at 0, at every change of kind \"shot\" and at every cut).{tip}", a, "events.json")
            if not END_CARD_MIN - 0.05 <= dur - end_card <= END_CARD_MAX + 0.05:
                rep.fail("shot_length", f"The end card runs {_f(end_card)} to {_f(dur)} s = {dur - end_card:.1f} s; it must be held "
                         f"{END_CARD_MIN:.0f} to {END_CARD_MAX} s (about 2.5).{tip}", end_card, "events.json")
    else:
        marks = sorted(t for t in cuts + fast if 0.6 <= t <= dur - 0.3)
        marks = [t for i, t in enumerate(marks) if i == 0 or t - marks[i - 1] > 0.35]
        stop = end_card_seen if end_card_seen is not None else dur
        bounds = [0.0] + [t for t in marks if t < stop - 0.35] + [stop]
        spans = [(a, b) for a, b in zip(bounds, bounds[1:])]
        rep.ran("shot_length", "frames (cuts and fast moves)",
                "shots measured: " + ", ".join(f"{_f(a)}-{_f(b)}" for a, b in spans)
                + (f"; end card from {_f(end_card_seen)} s" if end_card_seen is not None else "; no end-card start found")
                + ". A soft handover is invisible to this measurement.")
        for i, (a, b) in enumerate(spans, 1):
            if not SHOT_MIN - 0.1 <= b - a <= SHOT_MAX + 0.1:
                rep.fail("shot_length", f"Shot {i} runs {_f(a)} to {_f(b)} s = {b - a:.1f} s (between cuts or fast moves, measured from frames); "
                         f"every shot must last {SHOT_MIN:.0f} to {SHOT_MAX:.0f} s.{tip}", a, "frames")
        if end_card_seen is not None and not END_CARD_MIN - 0.15 <= dur - end_card_seen <= END_CARD_MAX + 0.15:
            rep.fail("shot_length", f"The end card (taken as starting at the last cut or fast move, {_f(end_card_seen)} s) is held {dur - end_card_seen:.1f} s; "
                     f"it must be held {END_CARD_MIN:.0f} to {END_CARD_MAX} s (about 2.5).{tip}", end_card_seen, "frames")

    # ---- something new at least every 2 s
    rep.ran("change_every_2s", "video_measure.py" + (" + events.json" if ev else ""))
    for start, length in pic.get("static_stretches") or []:
        if length > MAX_GAP:
            rep.fail("change_every_2s", f"The picture stands still from {_f(start)} to {_f(start + length)} s ({length:.1f} s, measured). Nothing may be "
                     f"still for more than {MAX_GAP:.0f} s: keep a slow push or drift running (3 to 8% scale per second) and add a light or background change there.",
                     start, "frames")
    if ev:
        times = sorted(set([0.0, dur] + [t["start"] for t in declared] + [c["time"] for c in ev["changes"]] + [c["time"] for c in ev["cuts"]]
                           + ([end_card] if end_card is not None else [])))
        src, what = "events.json", "Nothing new starts"
    else:
        times = sorted(set([0.0, dur] + list(pic.get("events") or []) + cuts + fast
                           + [max(0.0, it["t0"] - 0.5 * GRID_STEP / FPS) for it in seen]))      # a text item appearing counts
        src, what = "frames", "No visible change was measured"
    for a, b in zip(times, times[1:]):
        if b - a > MAX_GAP + 0.05:
            mid = (a + b) / 2
            at = f" on the beat at {_f(_nearest(beats, mid)[0])} s" if beats else f" around {_f(mid)} s"
            rep.fail("change_every_2s", f"{what} between {_f(a)} and {_f(b)} s ({b - a:.1f} s). Something new must start at least every {MAX_GAP:.0f} s: "
                     f"add one change (light, background, camera or a text item){at}"
                     + (" and list it in events.json." if ev else "."), a, src)

    # ---- audio peak
    peak = au.get("peak_db")
    if peak is None:
        rep.skip("audio_peak", "the video has no audio track")
    else:
        rep.ran("audio_peak", "decoded audio", f"peak {peak:.1f} dBFS.")
        if peak > PEAK_MAX_DB:
            gain = 10 ** ((-2.0 - peak) / 20.0)
            rep.fail("audio_peak", f"The audio peaks at {peak:.1f} dBFS; it must stay under {PEAK_MAX_DB:.0f} dBFS in the finished file (AAC encoding adds up to 1 dB). "
                     f"Multiply the final mix by {gain:.2f} or set the limiter ceiling to -2.5 dBFS (0.75 of full scale).", None, "audio")

    if sheet:
        _debug_sheet(frames, seen, declared, dish_at, sheet)
    failed = [cid for cid, _ in CHECKS if rep.status[cid] == "fail"]
    out = {"video": str(mp4), "events_json": str(events_path) if ev is not None or require_events else None,
           "mode": "events.json + frames" if ev is not None else "frames only", "duration": round(dur, 2),
           "beats": {"source": "harness list" if beats is not None else "measured from the audio", "bpm": (round(60.0 / (beats[1] - beats[0]), 1)
                     if beats and len(beats) > 1 else au.get("bpm"))},
           "checks": [{"id": cid, "title": title, "status": rep.status[cid], "source": rep.source[cid], "note": rep.note[cid],
                       "findings": [f for f in rep.findings if f["check"] == cid]} for cid, title in CHECKS],
           "failed": failed, "not_checked": [cid for cid, _ in CHECKS if rep.status[cid] == "not_checked"],
           "passed_checks": [cid for cid, _ in CHECKS if rep.status[cid] == "pass"],
           "n_findings": len(rep.findings), "ok": not failed,
           "text_seen": [{"words": it["words"], "box": list(it["box"]), "t0": round(it["t0"], 2), "t1": round(it["t1"], 2)} for it in seen],
           "ocr": lines is not None}
    return out


# ---------------------------------------------------------------------------------------------- output
def fix_lines(report, limit=14):
    """The failures as a numbered list of fix instructions for the code model (one line each, in check order)."""
    rows, n = [], 0
    for c in report["checks"]:
        fs = sorted(c["findings"], key=lambda f: (f["t"] is None, f["t"] or 0))
        for f in fs[:4]:
            n += 1
            rows.append(f"{n}. [{c['title']}] {f['fix']}")
        if len(fs) > 4:
            rows.append(f"   (and {len(fs) - 4} more of the same kind at " + ", ".join(_f(f["t"]) for f in fs[4:10] if f["t"] is not None) + " s)")
        if n >= limit:
            break
    return "\n".join(rows)


def report_text(report):
    L = [f"{Path(report['video']).parent.name}/{Path(report['video']).name}: {report['mode']}; beats: {report['beats']['source']} "
         f"({report['beats']['bpm']} BPM); {'ALL CHECKS PASS' if report['ok'] else str(len(report['failed'])) + ' checks FAIL'}"
         + (f", {len(report['not_checked'])} not checked" if report["not_checked"] else "")]
    for c in report["checks"]:
        mark = {"pass": "ok  ", "fail": "FAIL", "not_checked": " -  "}[c["status"]]
        L.append(f" {mark} {c['id']:<16} {c['title']}" + (f"  [{c['source']}]" if c["source"] else "") + (f"  {c['note']}" if c["note"] else ""))
        for f in c["findings"]:
            L.append(f"        - {f['fix']}")
    return "\n".join(L)


def _debug_sheet(frames, seen, declared, dish_at, path, cols=8):
    """What the checker saw: each sampled frame with the text boxes (red: read off the frame, blue: events.json), the
    dish's central area (yellow) and the unsafe zones (grey lines)."""
    keys = [n for n in sorted(frames) if n % GRID_STEP == GRID_PHASE]
    if not keys:
        return
    tw, th = 216, 384
    rows = (len(keys) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * th), (20, 20, 20))
    for i, n in enumerate(keys):
        im = Image.fromarray(frames[n]).convert("RGB")
        d = ImageDraw.Draw(im)
        d.line([(SAFE_RIGHT, 0), (SAFE_RIGHT, H)], fill=(150, 150, 150), width=4)
        d.line([(0, SAFE_BOTTOM), (W, SAFE_BOTTOM)], fill=(150, 150, 150), width=4)
        dish = dish_at(n)
        if dish:
            d.ellipse([dish["cx"] - dish["rx"] / 2, dish["cy"] - dish["ry"] / 2, dish["cx"] + dish["rx"] / 2, dish["cy"] + dish["ry"] / 2],
                      outline=(255, 220, 0), width=6)
        for t in declared:
            if t["start"] <= n / FPS <= t["end"]:
                d.rectangle([t["x"], t["y"], t["x"] + t["width"], t["y"] + t["height"]], outline=(60, 140, 255), width=6)
        for it in seen:
            if n in it["frames"]:
                d.rectangle(list(it["frames"][n]), outline=(255, 40, 40), width=6)
        im = im.resize((tw, th), Image.BILINEAR)
        ImageDraw.Draw(im).text((6, 4), f"{n / FPS:.2f} s", fill=(255, 255, 255))
        sheet.paste(im, ((i % cols) * tw, (i // cols) * th))
    sheet.save(path, quality=88)


def main():
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Objective checks on a finished reel (free: no model call).")
    ap.add_argument("video")
    ap.add_argument("--events", help="events.json (default: the one next to the video, if any)")
    ap.add_argument("--bpm", type=float, help="the harness's tempo: check against its beat list instead of the beat measured in the audio")
    ap.add_argument("--require-events", action="store_true", help="a missing events.json is a failure")
    ap.add_argument("--out", help="write the full report here as JSON")
    ap.add_argument("--sheet", help="write a picture of what the checker saw (text boxes, dish centre, unsafe zones)")
    ap.add_argument("--no-ocr", action="store_true")
    a = ap.parse_args()
    meas = measure(a.video)
    dur = (meas["picture"].get("frames") or 0) / FPS
    rep = run_checks(a.video, a.events, beat_times(a.bpm, dur) if a.bpm else None, dur, a.require_events, not a.no_ocr, meas, a.sheet)
    print(report_text(rep))
    if a.out:
        Path(a.out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    main()
