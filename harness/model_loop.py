#!/usr/bin/env python
"""model_loop.py: let an OpenRouter model write the render code for a dish reel, run it, and fix it.

    python model_loop.py --model moonshotai/kimi-k2.6 --out model-runs/x --photo dish.jpg --dish-ar "..." --dish-en "..." --mood fun [--send]

What it does (nothing in any repo is touched, no fal calls; there is no taste file and no rubric reviewer):
  1. Describes the photos once with a Qwen vision model (text: for the brief, and for a code model that cannot take images).
  2. THE BRIEF: one call to moonshotai/kimi-k2.6 (reasoning off, under 8000 tokens) turns the photo descriptions, the dish and shop names and
     an optional --mood word into a brief of under 200 words: the mood, the role of each photo, the palette, what to highlight and the story
     in 3 beats. Saved as brief.md.
  3. THE CODE PROMPT shows the gold example (gold/RECIPE.md, gold/reel.py, gold/music.py: the Fable session's 15 s reel) FIRST, then says: make a
     new reel for this brief, with the same quality and a different look, and do not copy the example's text, colours or timing. After that come
     the brief, the photos, the beat grid, the events.json contract and the hard rules.
  4. Runs the code: a free static check, then the SMOKE TEST (`render.py --job job.json --smoke`: setup plus 5 frames spread over every shot and
     the end card, and events.json, no encode). A smoke failure is sent back and fixed INSIDE the same round (at most 2 fix calls per round), so
     a wrong method name such as c.Save() does not cost a round. Then the full render; on an error (or an invalid video) it sends the error
     back and asks for a fix in the next round.
  5. The harness picks the tempo and computes the beat times (BPM, BEATS) and puts the list in every prompt and in job.json. The script must
     also write events.json next to the video (text boxes, changes, hard cuts, end card).
  6. After a successful render the HARD GATE runs (checks.py, free: events.json + frames + audio): text inside the frame and the safe zones,
     off the dish, events on beats, hard cuts only into the end card, shots 4 to 6 s, a change every 2 s, audio peak under -1 dBFS. Each failure
     goes back to the code model as a plain fix line (round kind "check-fix"). The run stops as soon as every check passes.
  7. At most 3 rounds in total (a round = one code-writing call; a cut-off answer is retried once inside the round with a shorter-file
     instruction). Hard cost cap per run (default 0.50 USD), summed from the `usage.cost` OpenRouter returns for every call (photo description,
     brief, code); each call's max_tokens is clamped to the cap.
  8. final.mp4 is the best valid round: a video that passes all checks beats any that does not; among failing ones, fewer failed checks, then
     the later round. Also log.json and log.md (checks per round, cost, the brief).

The key is read from ~/.openrouter-key(.txt) inside this process and is replaced by <key> in everything printed or
written. Run it with the Python that has numpy, Pillow and skia-python (the storyboard venv); the generated scripts run
with the same interpreter.
"""
import argparse
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import checks
from video_measure import measure, summary_text

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
HOME = Path.home()
API = "https://openrouter.ai/api/v1"
VISION_MODEL = "qwen/qwen3-vl-235b-a22b-instruct"     # critic and photo describer
RENDER_PY = os.environ.get("RENDER_PY") or sys.executable
UA = "model-loop-harness/1.0"

CAP_USD = 0.50
MAX_ROUNDS = 3
DUR = 15.0
# The harness, not the model, picks the tempo and computes the beat times; they go into every prompt and into job.json.
BPM = checks.pick_bpm(DUR)                    # first tempo whose beat is a whole number of frames and that fits 3 shots of 4 to 6 s + a 2.5 s end card
BEATS = checks.beat_times(BPM, DUR)           # [0.0, 0.6, 1.2, ...] seconds
LAYOUT = checks.suggest_layout(BEATS, DUR)    # (shot start times, end-card start) on the beat grid, or None
BEAT_FRAMES = int(round(30 * 60.0 / BPM))
RENDER_TIMEOUT = 900          # seconds, per render
# The smoke test: before the full render the script runs once with --smoke and draws only a few frames (the opening, each shot, the end card and
# the last beat: every part of the drawing code), so a crash, a wrong method name (c.Save() instead of c.save()) or a bad events.json is found in
# seconds and fixed inside the same round, not after the whole render and at the price of a round.
SMOKE_TIMEOUT = 120           # seconds for the smoke run (setup + music + 5 frames)
SMOKE_FIXES = 2               # most fix calls for the smoke test inside one round
_B = 60.0 / BPM
SMOKE_TIMES = ([round(_B, 2)] + [round(s + _B, 2) for s in LAYOUT[0][1:]] + [round(LAYOUT[1] + _B, 2), round(DUR - _B, 2)]
               if LAYOUT else [0.6, 4.8, 9.0, 13.2, 14.4])
GOLD = HERE / "gold"          # the example the code prompt shows first: RECIPE.md, reel.py, music.py of the Fable session's reel
# Code calls: reasoning is limited (effort "low"; the fallback is a budget of about 4000 reasoning tokens) and the rest of the
# output is kept for a full script: 400 lines is roughly 8000 to 12000 tokens. Before, 48000 tokens let a model think for 46000 and get cut off.
MAX_OUT_TOKENS = 24000        # per code-writing call (reasoning tokens count), also clamped to the cap and the model
MIN_OUT_TOKENS = 8000         # below this much room a code file cannot be finished: stop as "cap reached"
CODE_REASONING = {"reasoning": {"effort": "low"}}
CODE_REASONING_BUDGET = {"reasoning": {"max_tokens": 4000}}     # for a model that rejects "effort"; OpenRouter refuses both at once
SHORT_RETRY_EXTRA = {"reasoning": {"enabled": False}}           # the shorter-file retry thinks not at all (tested before: 0 reasoning tokens)
MAX_SCRIPT_LINES = 400
SEND_SCRIPT = HERE / "send-video-cap.mjs"

BRIEF_MODEL = "moonshotai/kimi-k2.6"      # writes the brief
BRIEF_MAX_OUT = 7000                      # under 8000 tokens (a 200-word brief is about 400)
# A brief needs no chain of thought: "enabled": false turns the thinking off for this one call (tested before: 0 reasoning tokens).
BRIEF_EXTRA = {"reasoning": {"enabled": False}}
BRIEF_MAX_WORDS = 200

# ---- the job: the dish, the shop, the mood and the photos. The defaults are the last order of the engine (job 20261111-174908-61eb89: three photos
# of grilled chicken with rice). The flags --photo, --dish-ar, --dish-en, --shop-ar and --mood replace them; set_photos() rebuilds PHOTOS and PHOTO_FACTS.
DISH_AR = "دجاج مشوي بالأرز"
DISH_EN = "grilled chicken with rice, with potatoes, peas and fried onion"
SHOP_AR = "مطعم الواحة"
MOOD = ""
PHOTOS = {"top": HERE / "assets" / "top.jpg", "scene": HERE / "assets" / "scene.jpg", "side": HERE / "assets" / "side.jpg"}
PHOTO_NOTES = {"top": "top-down view", "scene": "slanted hero view", "side": "lower side view"}
FONTS_DIR = HERE / "assets" / "fonts"
PHOTO_FACTS = """- top: the "angle top" photo, a top-down view of the dish on a round tray, on a white marble table.
  Tray rim measured by a script: centre (565, 1011) px, half-axes 448 x 427 px, long axis tilted -156 deg.
- scene: the "scene" photo, the same dish and table from a slanted hero angle.
  Tray rim: centre (581, 999) px, half-axes 476 x 445 px, tilt -170 deg.
- side: the "angle side" photo, the same dish from a lower side angle.
  Tray rim: centre (565, 986) px, half-axes 471 x 427 px, tilt -172 deg.
All three are 1088 x 1920 px JPEG (9:16), the dish is roughly centred, the rest is marble table."""


def set_photos(paths):
    """--photo files -> PHOTOS (one photo is called "photo", several photo1, photo2, ...) and PHOTO_FACTS, with a free measurement of the food in each."""
    global PHOTOS, PHOTO_FACTS
    import numpy as np
    names = ["photo"] if len(paths) == 1 else [f"photo{i + 1}" for i in range(len(paths))]
    PHOTOS = {n: Path(p).resolve() for n, p in zip(names, paths)}
    rows = []
    for n, p in PHOTOS.items():
        if not p.is_file():
            sys.exit(f"no such photo: {p}")
        im = Image.open(p).convert("RGB")
        d = checks.dish_area(np.asarray(im))
        rows.append(f"- {n}: {im.size[0]} x {im.size[1]} px {p.suffix.lstrip('.').upper()}"
                    + (f"; a script found the food (the warm, textured pixels) centred at ({d['cx']:.0f}, {d['cy']:.0f}) px with half-axes "
                       f"{d['rx']:.0f} x {d['ry']:.0f} px, in this photo's own pixels" if d else ""))
    PHOTO_FACTS = ("\n".join(rows) + "\nNo outline of the plate was measured: place and crop by the numbers above and by the description. The frame is "
                   "1080 x 1920 px, so scale the photo up yourself, keep its aspect ratio and never stretch it.")


# ----------------------------------------------------------------------------- small helpers
KEY = ""


def load_key():
    for name in (".openrouter-key", ".openrouter-key.txt"):
        p = HOME / name
        if p.is_file():
            k = p.read_text(encoding="utf-8-sig").strip()
            if "=" in k and not k.startswith("sk-"):
                k = k.split("=", 1)[1].strip().strip("'\"")
            if k:
                return k
    sys.exit("no OpenRouter key file (~/.openrouter-key or ~/.openrouter-key.txt)")


def scrub(s):
    s = str(s)
    return s.replace(KEY, "<key>") if KEY else s


def say(*a):
    print(scrub(" ".join(str(x) for x in a)), flush=True)


class ApiError(Exception):
    def __init__(self, msg, status=None, cost=0.0):
        super().__init__(msg)
        self.status, self.cost = status, cost


def api_headers():
    return {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json", "User-Agent": UA}


def http_json(method, path, body=None, timeout=60):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers=api_headers())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def chat_once(model, messages, max_tokens, timeout=300, extra=None):
    """One streamed chat call. Returns dict(text, usage, finish, secs, id). Raises ApiError."""
    body = {"model": model, "messages": messages, "max_tokens": int(max_tokens), "stream": True,
            "usage": {"include": True}}
    if extra:
        body.update(extra)
    req = urllib.request.Request(API + "/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 method="POST", headers=api_headers())
    t0 = time.time()
    text, usage, finish, gen_id, got = [], None, None, None, False
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                ev = json.loads(data)
                got = True
                gen_id = ev.get("id", gen_id)
                if ev.get("error"):
                    err = ApiError("stream error: " + json.dumps(ev["error"])[:600], status=ev["error"].get("code"))
                    err.gen_id, err.partial, err.got = gen_id, "".join(text), True
                    raise err
                if ev.get("usage"):
                    usage = ev["usage"]
                for ch in ev.get("choices") or []:
                    d = ch.get("delta") or {}
                    if d.get("content"):
                        text.append(d["content"])
                    if ch.get("finish_reason"):
                        finish = ch["finish_reason"]
    except urllib.error.HTTPError as e:
        raise ApiError(f"HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:600], status=e.code)
    except ApiError:
        raise
    except Exception as e:                                   # dropped stream, timeout
        err = ApiError(f"{type(e).__name__}: {e}", status=None)
        err.gen_id, err.partial, err.got = gen_id, "".join(text), got
        raise err
    return {"text": "".join(text), "usage": usage or {}, "finish": finish, "secs": time.time() - t0, "id": gen_id}


def generation_cost(gen_id):
    for _ in range(4):
        time.sleep(2.5)
        try:
            d = http_json("GET", f"/generation?id={gen_id}", timeout=30).get("data") or {}
            if d.get("total_cost") is not None:
                return float(d["total_cost"])
        except Exception:
            pass
    return None


class Budget:
    def __init__(self, cap):
        self.cap, self.spent, self.items = cap, 0.0, []

    def add(self, label, cost, est=False):
        self.spent += cost
        self.items.append({"label": label, "usd": round(cost, 6), "estimated": est})

    @property
    def left(self):
        return self.cap - self.spent


def call_model(budget, label, model, messages, rates, model_max_out, retries=3, cap_out=None, min_out=None, extra=None):
    """A chat call that keeps the run under the cap. `rates` = {"in", "out"} USD per token: the highest rate seen so far
    for this model (list prices can be a lot lower than what the routed provider charges), updated after every call.
    cap_out: most output tokens for this call (default MAX_OUT_TOKENS); min_out: less room than this = stop as "cap"."""
    top_out = cap_out or MAX_OUT_TOKENS
    lowest = MIN_OUT_TOKENS if min_out is None else min_out
    price_in, price_out = rates["in"], rates["out"]
    est_in = (len(json.dumps([m if isinstance(m["content"], str) else
                              [p for p in m["content"] if p.get("type") == "text"] for m in messages])) / 2.6
              + 1500 * sum(1 for m in messages if not isinstance(m["content"], str)
                           for p in m["content"] if p.get("type") == "image_url"))
    last = None
    for attempt in range(1, retries + 1):
        price_in, price_out = rates["in"], rates["out"]
        room = (budget.left * 0.985 - est_in * price_in) / max(price_out, 1e-12)
        max_tokens = int(min(top_out, model_max_out or top_out, room))
        if max_tokens < lowest:
            raise ApiError("cap", status="cap")
        if max_tokens < 600:
            raise ApiError("cap", status="cap")
        try:
            res = chat_once(model, messages, max_tokens, extra=extra)
            u = res["usage"]
            cost = u.get("cost")
            est = False
            if cost is None:
                cost = (u.get("prompt_tokens", est_in) * price_in + u.get("completion_tokens", 0) * price_out)
                est = True
            budget.add(label, float(cost), est)
            cd = u.get("cost_details") or {}
            if u.get("prompt_tokens") and cd.get("upstream_inference_prompt_cost") is not None:
                rates["in"] = max(rates["in"], cd["upstream_inference_prompt_cost"] / u["prompt_tokens"])
            if u.get("completion_tokens") and cd.get("upstream_inference_completions_cost") is not None:
                rates["out"] = max(rates["out"], cd["upstream_inference_completions_cost"] / u["completion_tokens"])
            res["cost"], res["max_tokens"] = float(cost), max_tokens
            return res
        except ApiError as e:
            last = e
            if e.status == "cap":
                raise
            if getattr(e, "got", False):                      # a stream broke after it started: it may have been billed
                c = generation_cost(getattr(e, "gen_id", None)) if getattr(e, "gen_id", None) else None
                if c is None:
                    c = est_in * price_in + len(getattr(e, "partial", "")) / 3.0 * price_out
                    budget.add(label + " (broken stream, estimated)", c, True)
                else:
                    budget.add(label + " (broken stream)", c)
            transient = e.status in (None, 408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524)
            say(f"  [{label}] attempt {attempt} failed: {e}")
            if not transient or attempt == retries or budget.left <= 0:
                raise
            time.sleep(6 * attempt)
    raise last


def call_code(budget, label, model, messages, rates, model_max_out, reasoning):
    """A code-writing call with the reasoning limit. `reasoning` = {"extra": the request's reasoning setting}. A model that refuses
    reasoning.effort (HTTP 400 naming reasoning) gets reasoning.max_tokens instead, and the choice is kept for the next rounds."""
    try:
        return call_model(budget, label, model, messages, rates, model_max_out, extra=reasoning["extra"])
    except ApiError as e:
        if e.status == 400 and reasoning["extra"] is CODE_REASONING and "reason" in str(e).lower():
            say("  the model refused reasoning.effort: using reasoning.max_tokens =", CODE_REASONING_BUDGET["reasoning"]["max_tokens"])
            reasoning["extra"] = CODE_REASONING_BUDGET
            return call_model(budget, label, model, messages, rates, model_max_out, extra=reasoning["extra"])
        raise


# ----------------------------------------------------------------------------- images
def img_part(path, size=(720, 1280), quality=85):
    im = Image.open(path).convert("RGB")
    im.thumbnail(size)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}}


def jpeg_part(im, quality=88):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}}


def run(cmd, timeout=120):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def probe(mp4):
    r = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(mp4)])
    return json.loads(r.stdout or "{}")


def contact_sheet(mp4, dur, out_jpg, n=6, times=None):
    """n frames spread over the video (or at the given times in seconds), 3 per row, each labelled with its time."""
    fr = [0.04, 0.20, 0.38, 0.56, 0.74, 0.96][:n]
    if times:
        fr = [min(float(t), max(dur - 0.05, 0.0)) / dur for t in times]
        n = len(fr)
    tw, th, lab = 360, 640, 26
    cols = 3
    rows = (n + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * (th + lab)), (24, 24, 24))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=20)
    except Exception:
        font = ImageFont.load_default()
    frames, times = [], []
    for i, f in enumerate(fr):
        t = round(f * dur, 2)
        tmp = Path(out_jpg).with_name(f"_f{i}.png")
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(mp4), "-frames:v", "1", str(tmp)])
        if tmp.exists():
            im = Image.open(tmp).convert("RGB")
            frames.append(im.copy())
            im.close()
            tmp.unlink()
            im = frames[-1].resize((tw, th), Image.LANCZOS)
        else:
            frames.append(Image.new("RGB", (tw, th), (0, 0, 0)))
            im = frames[-1]
        x, y = (i % cols) * tw, (i // cols) * (th + lab)
        sheet.paste(im, (x, y + lab))
        d.text((x + 6, y + 2), f"t = {t:.1f} s", fill=(255, 255, 255), font=font)
        times.append(t)
    sheet.save(out_jpg, quality=88)
    return sheet, frames, times


def check_video(mp4, dur):
    """Return (ok, problem text, info dict)."""
    info = {}
    if not Path(mp4).exists():
        return False, f"The script finished but no video exists at the output path {mp4}.", info
    size = Path(mp4).stat().st_size
    info["bytes"] = size
    if size < 100_000:
        return False, f"The output file is only {size} bytes, it is not a real video.", info
    pr = probe(mp4)
    streams = pr.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v:
        return False, "The output file has no video stream.", info
    info.update(width=v.get("width"), height=v.get("height"), codec=v.get("codec_name"), pix_fmt=v.get("pix_fmt"),
                fps=v.get("r_frame_rate"), duration=float(pr.get("format", {}).get("duration") or 0),
                has_audio=bool(a))
    probs = []
    if (v.get("width"), v.get("height")) != (1080, 1920):
        probs.append(f"size is {v.get('width')}x{v.get('height')}, it must be 1080x1920")
    if v.get("codec_name") != "h264" or v.get("pix_fmt") not in ("yuv420p", "yuvj420p"):   # yuvj = ffmpeg's alias for full-range yuv420p
        probs.append(f"video must be H.264 yuv420p, it is {v.get('codec_name')} {v.get('pix_fmt')}")
    if abs(info["duration"] - dur) > 0.6:
        probs.append(f"duration is {info['duration']:.2f} s, it must be {dur:.0f} s (+-0.5)")
    vd = float(v.get("duration") or 0) or (int(v["nb_frames"]) / 30.0 if str(v.get("nb_frames") or "").isdigit() else 0.0)
    info["video_duration"] = vd
    if vd and abs(vd - dur) > 0.6:                           # the container's duration is the longer of picture and sound: a short picture hides behind the music
        probs.append(f"the picture is only {vd:.1f} s long ({round(vd * 30)} frames) while the audio makes the file {info['duration']:.1f} s; "
                     f"draw all {dur * 30:.0f} frames (t = 0 to {dur:.0f} s) and write exactly as many frames as the music is long")
    if not a:
        probs.append("there is no audio track (a stereo AAC music track is required)")
    else:
        r = run(["ffmpeg", "-hide_banner", "-i", str(mp4), "-vn", "-af", "volumedetect", "-f", "null", "-"])
        m = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", r.stderr)
        mx = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", r.stderr)
        info["mean_volume_db"] = float(m.group(1)) if m and m.group(1) != "-inf" else -99.0
        info["max_volume_db"] = float(mx.group(1)) if mx and mx.group(1) != "-inf" else -99.0
        if info["max_volume_db"] < -30:
            probs.append(f"the audio is silent (max volume {info['max_volume_db']:.0f} dB)")
        elif info["max_volume_db"] > -0.05:
            probs.append("the audio clips (max volume 0 dB): lower it and use a soft limiter")
    return (not probs), "; ".join(probs), info


def frames_problem(frames):
    """Cheap sanity checks on the 6 sheet frames: almost black, or nothing moves."""
    import numpy as np
    arr = [np.asarray(f.resize((90, 160)).convert("L"), dtype=np.float32) for f in frames]
    means = [float(a.mean()) for a in arr]
    if max(means) < 8:
        return "every sampled frame is almost black"
    diffs = [float(abs(arr[i] - arr[0]).mean()) for i in range(1, len(arr))]
    if max(diffs) < 3:
        return "the six sampled frames are practically identical: nothing moves or changes"
    return ""


# ----------------------------------------------------------------------------- prompts
SYSTEM = ("You are a senior motion designer who writes Python code that draws promo videos frame by frame. "
          f"You write complete, runnable scripts of at most {MAX_SCRIPT_LINES} lines (short helpers, one-line comments, no docstrings). "
          "You think briefly. You reply with at most 8 short lines of design notes, then the whole "
          "script in ONE ```python fenced block, then nothing else.")

BAD_CODE = [r"\bimport\s+(requests|urllib|socket|http|httpx|ftplib|smtplib|telnetlib|webbrowser|aiohttp)\b",
            r"\bfrom\s+(urllib|http|socket|requests)\b", r"openrouter", r"telegram", r"\.ssh", r"expanduser",
            r"Path\.home", r"pip\s+install", r"os\.environ\[?.{0,20}(KEY|TOKEN|SECRET)"]


def static_problem(code):
    for pat in BAD_CODE:
        m = re.search(pat, code, re.I)
        if m:
            return (f"the script uses `{m.group(0)}`; it must not use the network, read secrets or home-folder files. "
                    "It may only read the photos and fonts named in job.json and write inside its own folder")
    return ""


def job_dict(rdir):
    return {"photos": {k: str(v) for k, v in PHOTOS.items()}, "dish_ar": DISH_AR, "dish_en": DISH_EN,
            "shop_ar": SHOP_AR, "language": "ar", "fonts_dir": str(FONTS_DIR), "fonts": sorted(os.listdir(FONTS_DIR)),
            "out": str(rdir / "reel.mp4"), "events": str(rdir / "events.json"), "size": [1080, 1920], "fps": 30, "duration": DUR,
            "bpm": BPM, "beats": BEATS, "smoke_times": SMOKE_TIMES}


def beat_block(for_director=False):
    """The tempo and the beat times, as the harness fixes them, plus a shot layout that satisfies the shot-length rule."""
    lay = (f"A layout that fits this grid: shots start at {', '.join(checks._f(s) for s in LAYOUT[0])} s and the end card starts at "
           f"{checks._f(LAYOUT[1])} s (shots of {', '.join(checks._f(b - a) for a, b in zip(LAYOUT[0], LAYOUT[0][1:] + [LAYOUT[1]]))} s, end card {DUR - LAYOUT[1]:.1f} s)."
           if LAYOUT else "Use 3 shots of 4 to 5 s and an end card of about 2.5 s, all starting on beats.")
    return (f"Tempo: {BPM} BPM, fixed by the harness (do not choose another). One beat = {60.0 / BPM:.2f} s = {BEAT_FRAMES} frames at 30 fps. "
            f"The beat times in seconds are: {', '.join(checks._f(b) for b in BEATS)}.\n"
            f"Every text start, every camera, background or light change, every cut and the end card must start on one of these times "
            f"(within 0.05 s), and the music must put a drum hit on every beat, with bar 1 starting at t = 0. {lay}")


def events_contract():
    return f"""## events.json (required)
Next to the video, in the same folder, write `events.json` (path: job["events"]) with json.dump(..., ensure_ascii=False). It is a list of what your script really draws, in the pixels of the final 1080x1920 frame and in seconds:
```
{{"text":    [{{"words": "{DISH_AR}", "x": 140, "y": 300, "width": 800, "height": 210, "start": 1.8, "end": 4.2}}],
 "changes": [{{"time": 4.2, "kind": "shot", "what": "close-up of the food"}}, {{"time": 6.0, "kind": "light", "what": "glow rises"}}],
 "cuts":    [{{"time": 12.6}}],
 "end_card": 12.6}}
```
- text: one entry per string you draw. x, y = the top-left corner of the drawn text at its resting position and final scale, width and height = the size of the drawn picture (for text you place by its centre: x = cx - width / 2, y = cy - height / 2). Compute them from the same variables you draw with; never type them in by hand.
- changes: every shot start (kind "shot"), and every background, camera, light or text change you add inside a shot (kind "background", "camera", "light", "text"). Something new must start at least every 2 s.
- cuts: every hard cut, meaning the whole picture changes inside one frame. [] when there is none.
- end_card: the second at which the dark end card with the shop name starts.
The harness reads this file and measures the video too; a box that does not match the picture is reported."""

HARD_RULES = f"""# Hard rules (a script checks each one on the finished video and on events.json; a failure costs one of your rounds)
1. Text: every text box fully inside the 1080x1920 frame, and inside the top 80% (y + height <= 1536) and the left 85% (x + width <= 918). A headline that is too wide gets a smaller font or two lines (at most 838 px wide). Never clip a line at an edge.
2. Text is never over the dish's central area (the middle half of the dish): put it above or below the dish, or move or shrink the dish while it is on screen.
3. Beats: every event in events.json (text start, change, cut, end card) within 0.05 s of a time from the beat list.
4. Hard cuts only into the end card. Everywhere else the dish stays drawn and the background, light or camera moves over 0.3 to 0.6 s.
5. Shots last 4 to 6 s (3 shots), then an end card of about 2.5 s; something visibly new at least every 2 s inside a shot (slow push or drift always running).
6. Audio peak of the finished file under -1 dBFS (end the mix with a soft limiter set to 0.7 of full scale: AAC adds up to 1 dB).
7. The script has at most {MAX_SCRIPT_LINES} lines.
RECIPE.md and the example code above were made before these rules existed. Where they use hard cuts, short 0.6 s shots, a collage, text over the dish or their own tempo, THESE RULES WIN; take only their technique and their quality."""


def example_block():
    """The gold example, as the first thing in the code prompt: gold/RECIPE.md, gold/reel.py and gold/music.py (the Fable session's reel)."""
    recipe = (GOLD / "RECIPE.md").read_text(encoding="utf-8")
    reel = (GOLD / "reel.py").read_text(encoding="utf-8")
    music = (GOLD / "music.py").read_text(encoding="utf-8")
    return f"""# The example: the studio's gold reel
RECIPE.md and the render code below (reel.py, music.py) made a {DUR:.0f} s, 9:16 dish reel whose quality is the bar for every new reel. They show the quality and the techniques that work on this machine. Read them first.

# RECIPE.md
{recipe}

# Example code: reel.py
```python
{reel}
```

# Example code: music.py
```python
{music}
```"""


def first_prompt(photo_text, brief, with_images=False):
    """The user message of round 1 (images are appended by the caller). The gold recipe and example code come FIRST, then the instruction to make a
    new reel for the brief, then the brief, the photos, how the script is run, the beat grid, the events.json contract and the hard rules."""
    ej = job_dict(Path("<this run's folder>"))
    beats_inline = json.dumps(ej.pop("beats"))
    example_job = json.dumps(ej, ensure_ascii=False, indent=1)[:-2] + f',\n "beats": {beats_inline}\n}}'
    n = len(PHOTOS)
    names = ", ".join(PHOTOS)
    photos_block = PHOTO_FACTS
    if with_images:
        photos_block += f"\n\nThe photo{'s are' if n > 1 else ' is'} attached to this message" + (f", in the order {names}." if n > 1 else ".")
        if photo_text:
            photos_block += "\nA second pair of eyes described " + ("them" if n > 1 else "it") + " too:\n" + photo_text.strip()
    elif photo_text:
        photos_block += ("\n\nThe photos themselves are not attached (you cannot take images). A vision model described them:\n"
                         + photo_text.strip())
    one_photo = ("\nThis job has ONE photo, not three views of the dish like the example. Make the shots from different framings of that one photo "
                 "(a wide framing, a close-up of one part of the food, a detail, a slow reveal), with the camera always moving; never pretend to "
                 "have another view, never stretch or distort the food. The background around it may be extended, blurred, darkened or relit.\n"
                 if n == 1 else "")
    return f"""{example_block()}

# Your task
**Make a new reel for this brief, with the same quality and a different look. Do not copy the example's text, colours or timing.**
Take the example's technique (the skia speed trick, Arabic text shaping, motion blur from sub-frames only in fast moves, the colour grade, vignette and grain, piping frames to ffmpeg, music synthesized in numpy and tied to the picture) and write FRESH render code for this dish, with your own wording, colours, camera moves, layout and tune, led by the brief. Match the example's polish: every pop eased, the camera never still, clean text, a clear hook, a payoff, an end card with the shop name and a call to action.{one_photo}
Dish: «{DISH_AR}» ({DISH_EN})
Shop: «{SHOP_AR}»
Audience: Iraqi Arabic speakers on Instagram and TikTok. All on-screen text is Arabic (Iraqi dialect is fine, for example «اطلب هسه» = order now). The shop name must appear and the video must end on a clear call to action.

# The brief (follow it for the look, the role of each photo, the palette, what to highlight and the story; its 3 story beats are the opening, the middle and the end card)
{brief.strip()}

# The photos
{photos_block}

# How your script is run
`python render.py --job job.json`, in an empty folder, with the interpreter that has numpy, Pillow and skia-python. job.json looks like this:
{example_job}
- Read the photos and fonts from the paths in job.json; write the final video to job["out"]. Put temporary files in the current folder only.
- render.py must be ONE self-contained file: it runs alone in an empty folder, so do not import reel or music (the examples are two files); write the helpers and the music you need inside it.
- SMOKE TEST. The harness first runs `python render.py --job job.json --smoke` on every version of your script. In that mode do all the setup as usual (photos, fonts, sprites, music synthesis, events.json) but draw ONLY the frames at the times in job["smoke_times"] ({", ".join(str(t) for t in SMOKE_TIMES)} s: the opening, each shot, the end card, the last beat), with the very same drawing code as the full render, save them with PIL as smoke_0.png, smoke_1.png, ... (1080x1920, in the current folder) and skip the video encode. It must exit 0 within {SMOKE_TIMEOUT} s and write events.json. Its job is to find a crash, a wrong method name or a bad events.json in seconds: if it fails, you get the error back at once and fix it without using one of your rounds (at most {SMOKE_FIXES} such fixes per round). Parse the flag with argparse (--job, --smoke).
- Output: H.264 yuv420p, 1080x1920, 30 fps, {DUR:.0f} s (+-0.5), with a stereo AAC audio track. The music and sound effects are synthesized inside the script (numpy); no downloads, no external audio files. The audio peak of the finished file must stay below -1 dBFS (end the mix with a soft limiter at 0.7 of full scale): a track above that fails the checks, and one that touches 0 dB is rejected as clipping.
- Allowed: Python 3.12 standard library, numpy 2.4, Pillow 12.3, skia-python 144 (Windows, CPU only), and `ffmpeg` / `ffprobe` on PATH. Nothing else is installed (no scipy, cv2, moviepy, no network).
- Time: the harness kills the script after {RENDER_TIMEOUT // 60} minutes; aim for under 5. Print a progress line now and then.
- Arabic text must be shaped right to left with skia's paragraph layout (see reel.py); fonts in fonts_dir: {", ".join(sorted(os.listdir(FONTS_DIR)))}.
  Draw each string once into a skia Surface as a picture, the way the Sprite helper in reel.py does it (TextAlign.kLeft, p.layout(4000), crop to p.LongestLine x p.Height) and move that picture around. Do not centre text with TextAlign.kCenter inside a very wide layout: it paints outside the surface and the picture comes out empty (an earlier run crashed on exactly that).
- A crash costs one of your {MAX_ROUNDS} rounds. Before you answer, read your script once top to bottom: every name and colour defined before its first use, every skia call one that exists in skia-python 144, every array shape and dtype consistent.
- The video is checked automatically: first size, codec, duration, audio present and not silent; then the HARD RULES below, by a script that reads events.json and measures the video (text boxes, beats, cuts, shot lengths, audio peak). Every rule that fails is sent back to you as a fix instruction, and a video that fails one cannot be the final one. So what you draw must really be visible in stills: no black or empty frames, no clipped or overlapping text, the dish never hidden.

# The beat grid
{beat_block()}

{events_contract()}

{HARD_RULES}

# Your answer
Think briefly. At most 8 short lines of design notes (your look, motion, text and music), then the COMPLETE render.py (at most {MAX_SCRIPT_LINES} lines, it must also write events.json) in one ```python block, and nothing after it."""


def error_prompt(problem, tail, kind, carry="", intro="Your render.py did not give a valid video."):
    more = (f"\nThe checking script's list from the last good version is still open, so do these as well once it runs:\n{carry}\n"
            if carry else "")
    return f"""{intro}
Problem: {problem}
Last output of the run ({kind}):
```
{tail}
```{more}
Fix the root cause, and anything else you can see that would fail the same way. Reply in the same format: at most 5 lines about what you changed, then the COMPLETE corrected file in one ```python block."""


def check_summary(report):
    return {"ok": report["ok"], "failed": report["failed"], "not_checked": report["not_checked"], "n_findings": report["n_findings"],
            "mode": report["mode"]}


def pick_best(valid):
    """The video to keep: the checks are the hard gate. A video that passes all of them beats any that does not; among failing ones, fewer failed
    checks first, then fewer findings, then the later round."""
    def key(v):
        ck = v.get("checks")
        return (bool(ck and ck["ok"]), -(len(ck["failed"]) if ck else 99), -(ck["n_findings"] if ck else 999), v["round"])
    return max(valid, key=key) if valid else None


# ----------------------------------------------------------------------------- the brief
BRIEF_SYSTEM = ("You are the creative director of a studio that makes short promo reels for restaurants from still photos. "
                "You write a very short, concrete brief for a motion designer. You reply with the brief only.")


def brief_prompt(photo_text, retry_note=""):
    n = len(PHOTOS)
    mood_line = (f"Mood word from the owner: «{MOOD}». Let it steer the whole brief." if MOOD
                 else "No mood word was given: choose the mood that fits the food and the photos.")
    return f"""Dish: «{DISH_AR}» ({DISH_EN})
Shop: «{SHOP_AR}»
{mood_line}
Audience: Iraqi Arabic speakers on Instagram and TikTok. The reel is {DUR:.0f} s, 9:16, with music made in code; every word on screen is Arabic.
{n} photo{'s' if n > 1 else ''} of the dish ({', '.join(PHOTOS)}), as a vision model described {'them' if n > 1 else 'it'}:
{(photo_text or '(no description available)').strip()}

Write the brief in UNDER {BRIEF_MAX_WORDS} words, in English (Arabic only for words that appear on screen). Exactly these five parts, each one short line or paragraph:
**Mood:** the feeling and the energy, in a few words, fitted to this dish
**Photos:** the role of each photo (name it: what it shows and what it is used for)
**Palette:** 4 or 5 colours as hex codes, each with its job (background, accent, text, glow)
**Highlight:** what the viewer must notice in the food, and 1 to 3 short Arabic words for on-screen text
**Story:** 3 beats, one line each: the opening hook, the middle, the close with the shop name and a call to action
Be specific to THIS dish and these photos. No preamble, no code.{retry_note}"""


def brief_problem(text):
    """-> (problem or '', word count). A problem is a missing part; a length over the limit is reported by the caller from the word count."""
    t = (text or "").strip()
    words = len(t.split())
    for h in ("Mood", "Photo", "Palette", "Highlight", "Story"):
        if not re.search(h, t, re.I):
            return f"the brief has no '{h}' part", words
    if words < 40:
        return f"the brief is too short ({words} words)", words
    return "", words


def run_brief(budget, model, rates, model_max_out, photo_text, out):
    """The brief: one call (reasoning off, under 8000 tokens) that turns the photo descriptions, the names and the mood word into brief.md.
    Returns (text or None, info dict). One retry when it is cut off, has a part missing or is over the word limit."""
    info = {"model": model, "attempts": []}
    retry_note, best = "", None
    for attempt in (1, 2):
        msgs = [{"role": "system", "content": BRIEF_SYSTEM}, {"role": "user", "content": brief_prompt(photo_text, retry_note)}]
        say(f"[brief] attempt {attempt}: asking {model} for the brief (spent ${budget.spent:.4f})")
        try:
            res = call_model(budget, "brief", model, msgs, rates, model_max_out, cap_out=BRIEF_MAX_OUT, min_out=1500, extra=BRIEF_EXTRA)
        except ApiError as e:
            info["error"] = ("cap: not enough budget left for the brief" if e.status == "cap" else str(e)[:300])
            return best[0] if best else None, info
        u = res["usage"]
        text = res["text"].strip()
        why, words = brief_problem(text)
        if res["finish"] == "length":
            why = why or "the answer was cut off"
        info["attempts"].append({"usd": round(res["cost"], 5), "secs": round(res["secs"], 1), "finish": res["finish"], "words": words,
                                 "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                                 "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens")})
        (out / f"brief-attempt{attempt}.md").write_text(scrub(text), encoding="utf-8")
        long = words > BRIEF_MAX_WORDS
        say(f"  brief in {res['secs']:.0f} s, {u.get('completion_tokens')} tokens, ${res['cost']:.4f}, {words} words, finish={res['finish']}"
            + (f"; rejected: {why}" if why else f"; over {BRIEF_MAX_WORDS} words" if long else ""))
        if not why:
            if best is None or words < best[1]:
                best = (text, words)
            if not long:
                break
            retry_note = (f"\n\nYour previous answer had {words} words, which is over the limit. Write it again in at most {BRIEF_MAX_WORDS - 30} words, "
                          "same five parts, nothing else.")
        else:
            retry_note = f"\n\nYour previous answer was rejected because {why}. Answer again with all five parts in under {BRIEF_MAX_WORDS} words."
    info["usd"] = round(sum(x["usd"] for x in info["attempts"]), 5)
    info["secs"] = round(sum(x["secs"] for x in info["attempts"]), 1)
    if not best:
        info["error"] = "no usable brief after 2 attempts"
        return None, info
    text, words = best
    info["words"] = words
    if words > BRIEF_MAX_WORDS:
        info["over_limit"] = True
    (out / "brief.md").write_text(scrub(text) + "\n", encoding="utf-8")
    return text, info


def fix_prompt(secs, check_text, measure_text):
    """The next round's instruction: the script's failed checks, every one mandatory (the hard gate), plus the measurements."""
    parts = [f"render.py ran fine ({secs:.0f} s) and gave a valid video.",
             "The checking script found these failures. Fix EVERY one of them: a video that fails a check cannot be the final one. Use the numbers in "
             "each line (times from the beat list, pixel limits); do not move anything else that already passes, and keep the look, the palette and "
             "the story of the brief.\n" + check_text,
             measure_text,
             "Keep the video contract (same job.json, same output spec, events.json written) and the script under "
             f"{MAX_SCRIPT_LINES} lines. Reply in the same format: at most 5 lines about what you changed, then the COMPLETE file in one ```python block."]
    return "\n\n".join(p for p in parts if p)


SHORT_RETRY = (f"Your answer was cut off before the code block was closed (output limit). Answer again with at most 2 lines of notes and NO long thinking: "
               f"write the COMPLETE render.py in under 300 lines: short helpers, one-line comments only, no docstrings, no optional effects. Drop the least "
               "important effect rather than the music, the end card or events.json. One ```python block, nothing after it.")


def describe_prompt():
    names = list(PHOTOS)
    order = ", ".join(f"{i + 1}) {n}" + (f" ({PHOTO_NOTES[n]})" if n in PHOTO_NOTES else "") for i, n in enumerate(names))
    return (f"{'Photos' if len(names) > 1 else 'A photo'} of one dish for a restaurant promo video" + (f", in this order: {order}. " if len(names) > 1 else ". ") +
            "For each photo say: what is on the plate or tray and how it is arranged (name the items), the camera angle, the main colours, where the "
            "light comes from and how bright and saturated the food looks, where the food sits in the frame (centre as a fraction of width and "
            "height, size as a fraction of width), what the background is and anything distracting in it, and where there is empty space for text. "
            "Max 280 words in total, no fluff.")


def extract_code(text):
    blocks = re.findall(r"```(?:python|py)[ \t]*\r?\n(.*?)```", text, re.S)
    blocks = [b for b in blocks if len(b.strip()) > 300]
    if blocks:
        return max(blocks, key=len).strip("\n") + "\n", ""
    if re.search(r"```(?:python|py)", text):
        return None, "truncated"
    return None, "no_block"


# ----------------------------------------------------------------------------- rendering
class RenderLock:
    """One render at a time across parallel runs, so render times are not distorted by the other runs."""
    path = HERE / "model-runs" / ".render.lock"

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        while True:
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                break
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > RENDER_TIMEOUT + 300:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
                time.sleep(2)
        self.waited = time.time() - t0
        return self

    def __exit__(self, *a):
        try:
            self.path.unlink()
        except OSError:
            pass


def kill_tree(pid):
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)


def run_render(rdir, smoke=False):
    """Run render.py (with --smoke: the quick test on a few frames); returns dict(ok_exit, secs, waited, log_tail, timed_out)."""
    env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD", k, re.I)}
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    logf = rdir / ("smoke.log" if smoke else "render.log")
    limit = SMOKE_TIMEOUT if smoke else RENDER_TIMEOUT
    if smoke:                                                # nothing left over from an earlier run can pass for this one
        for old in list(rdir.glob("smoke_*.png")) + [rdir / "events.json"]:
            old.unlink(missing_ok=True)
    with RenderLock() as lk:
        t0 = time.time()
        timed_out = False
        with open(logf, "wb") as fh:
            p = subprocess.Popen([RENDER_PY, "-X", "utf8", "render.py", "--job", "job.json"] + (["--smoke"] if smoke else []), cwd=str(rdir), env=env,
                                 stdout=fh, stderr=subprocess.STDOUT)
            try:
                code = p.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                timed_out = True
                kill_tree(p.pid)
                p.wait()
                code = -9
        secs = time.time() - t0
    tail = logf.read_text(encoding="utf-8", errors="replace")
    tail = scrub(tail[-5000:])
    return {"exit": code, "secs": round(secs, 1), "waited": round(lk.waited, 1), "tail": tail, "timed_out": timed_out}


def smoke_problem(rdir, rr):
    """The verdict on a smoke run: '' when it passed, else one plain fix line. It passes when the script exited 0 in time, wrote every
    smoke_<n>.png at 1080x1920 (none of them black) and wrote an events.json that checks.load_events accepts."""
    flag = "`python render.py --job job.json --smoke`"
    if rr["timed_out"]:
        return (f"{flag} was killed after {SMOKE_TIMEOUT} s. In smoke mode skip the per-frame loop and the encode: draw only the {len(SMOKE_TIMES)} frames "
                f"at job[\"smoke_times\"] {SMOKE_TIMES} and save them as smoke_<n>.png.")
    if rr["exit"] != 0:
        return f"{flag} exited with code {rr['exit']}."
    pngs = sorted(rdir.glob("smoke_*.png"))
    if len(pngs) < len(SMOKE_TIMES):
        return (f"{flag} wrote {len(pngs)} of the {len(SMOKE_TIMES)} required files smoke_0.png ... smoke_{len(SMOKE_TIMES) - 1}.png "
                f"(one per time in job[\"smoke_times\"] {SMOKE_TIMES}, 1080x1920, saved with PIL in the current folder).")
    import numpy as np
    for p in pngs:
        try:
            im = Image.open(p).convert("RGB")
        except Exception as e:
            return f"{p.name} is not a readable image ({type(e).__name__})."
        if im.size != (1080, 1920):
            return f"{p.name} is {im.size[0]}x{im.size[1]}, it must be 1080x1920."
        if float(np.asarray(im.resize((54, 96)), dtype=np.float32).mean()) < 6:
            return f"{p.name} is almost black: the frame at that time draws nothing."
    ev, probs = checks.load_events(rdir / "events.json", DUR)
    if probs:
        return "the events.json written by --smoke is not valid: " + " ".join(probs)
    return ""


def run_gate(mp4, rdir, dur, meas=None, use_ocr=True):
    """The hard gate: checks.py on events.json (rdir/events.json, required) and the video, against the harness's beat list.
    Saves checks.json and checks.txt. Returns (report, the measurements it used)."""
    meas = meas or measure(mp4)
    rep = checks.run_checks(mp4, rdir / "events.json", BEATS, dur, require_events=True, use_ocr=use_ocr, meas=meas, sheet=str(rdir / "seen.jpg"))
    (rdir / "checks.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    (rdir / "checks.txt").write_text(checks.report_text(rep) + "\n", encoding="utf-8")
    return rep, meas


def send_telegram(path, caption):
    msg = ""
    for attempt in (1, 2):                      # one fetch failure happened before on a 26 MB upload: retry once
        r = run(["node", str(SEND_SCRIPT), str(path), caption], timeout=300)
        msg = scrub((r.stdout + r.stderr).strip())[-300:]
        if r.returncode == 0 and "sent:" in msg:
            return msg
        say("  telegram attempt", attempt, "failed:", msg[:120])
        time.sleep(6)
    return msg


def cost_by_kind(items):
    k = {"describe": 0.0, "brief": 0.0, "code": 0.0, "other": 0.0}
    for it in items:
        l = it["label"]
        key = ("describe" if l.startswith("describe") else "brief" if l.startswith("brief") else "code" if "code" in l else "other")
        k[key] += it["usd"]
    return {a: round(b, 5) for a, b in k.items()}



# ----------------------------------------------------------------------------- the loop
def main():
    global KEY, DISH_AR, DISH_EN, SHOP_AR, MOOD
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="exact OpenRouter id of the code model")
    ap.add_argument("--out", required=True, help="folder for this run")
    ap.add_argument("--photo", action="append", help="a photo of the dish (repeat for several); default: the three chicken photos in assets/")
    ap.add_argument("--dish-ar", help="the dish name in Arabic (required with --photo)")
    ap.add_argument("--dish-en", help="the dish described in English (required with --photo)")
    ap.add_argument("--shop-ar", help="the shop name in Arabic (default: the last order's shop)")
    ap.add_argument("--mood", default="", help="one optional mood word for the brief, for example fun, calm, luxe")
    ap.add_argument("--brief-model", default=BRIEF_MODEL, help="OpenRouter id of the model that writes the brief (default %(default)s)")
    ap.add_argument("--cap", type=float, default=CAP_USD)
    ap.add_argument("--rounds", type=int, default=MAX_ROUNDS)
    ap.add_argument("--reasoning", choices=["low", "budget", "off", "default"], default="low",
                    help="the code model's thinking: low = reasoning.effort low (default), budget = reasoning.max_tokens 4000, off, default = the model's own")
    ap.add_argument("--send", action="store_true", help="send final.mp4 to Telegram with the one-off token script")
    ap.add_argument("--dry-prompt", action="store_true", help="write the prompts to the out folder and stop (no paid call)")
    ap.add_argument("--fake-code", help="plumbing test: use this file as the code model's first answer (no code-model call)")
    ap.add_argument("--fake-brief", help="plumbing test: use this file as brief.md (no brief call)")
    ap.add_argument("--fake-fix", help="plumbing test: use this file as the answer to the first smoke-test fix call (no model call)")
    ap.add_argument("--no-smoke", action="store_true", help="skip the smoke test (only for a plumbing test with a script that has no --smoke mode)")
    a = ap.parse_args()

    KEY = load_key()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if a.photo:
        if not (a.dish_ar and a.dish_en):
            sys.exit("--photo needs --dish-ar and --dish-en")
        set_photos(a.photo)
    DISH_AR, DISH_EN = a.dish_ar or DISH_AR, a.dish_en or DISH_EN
    SHOP_AR, MOOD = a.shop_ar or SHOP_AR, a.mood.strip()
    budget = Budget(a.cap)
    log = {"model": a.model, "brief_model": a.brief_model, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "cap_usd": a.cap, "max_rounds": a.rounds,
           "vision_model": VISION_MODEL, "dish_ar": DISH_AR, "dish_en": DISH_EN, "shop_ar": SHOP_AR, "mood": MOOD,
           "photos": {k: str(v) for k, v in PHOTOS.items()}, "brief": None, "rounds": [], "stop_reason": None, "final_video": None}

    def save_log():
        log["total_usd"] = round(budget.spent, 5)
        log["cost_items"] = budget.items
        log["cost_by_kind"] = cost_by_kind(budget.items)
        (out / "log.json").write_text(scrub(json.dumps(log, ensure_ascii=False, indent=1, default=str)), encoding="utf-8")
        lines = [f"# {a.model} (brief by {a.brief_model})", "",
                 f"- started {log['started']}, cap ${a.cap:.2f}, total ${budget.spent:.4f}  ({log['cost_by_kind']})",
                 f"- dish «{DISH_AR}», shop «{SHOP_AR}», mood: {MOOD or '(none)'}, photos: {', '.join(PHOTOS)}",
                 f"- final video: {log.get('final_video')}  (stop: {log.get('stop_reason')})", ""]
        b = log.get("brief")
        if b:
            lines += [f"- brief: {b.get('source') or b.get('model')}  ${b.get('usd', '')}  {b.get('secs', '')} s  {b.get('words', '')} words"
                      + (f"  ERROR: {b['error']}" if b.get("error") else ""), ""]
        lines += ["| round | kind | in tok | out tok (reasoning) | model $ | model s | render s | smoke | result | checks |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for r in log["rounds"]:
            u = r.get("usage", {})
            ck = r.get("checks") or {}
            sm = r.get("smoke") or []
            smoke_txt = ("" if not sm else ("ok" if sm[-1]["ok"] else "FAILED") + (f", {r['smoke_fixes']} fix" if r.get("smoke_fixes") else ""))
            ck_txt = ("" if not ck else "error" if "error" in ck else "all pass" if ck.get("ok") else f"{len(ck.get('failed', []))} fail: " + ", ".join(ck.get("failed", [])))
            lines.append(f"| {r['round']} | {r['kind']}{' (cut off, retried)' if r.get('cut_off_first_try') else ''} | {u.get('prompt_tokens', '')} | {u.get('completion_tokens', '')} "
                         f"({u.get('reasoning_tokens', '')}) | {r.get('model_usd', '')} | {r.get('model_secs', '')} | "
                         f"{r.get('render_secs', '')} | {smoke_txt} | {r.get('result', '')} | {ck_txt} |")
        if log.get("describe_usd") is not None:
            lines.append(f"\nPhoto description ({VISION_MODEL}): ${log['describe_usd']}")
        (out / "log.md").write_text(scrub("\n".join(lines)) + "\n", encoding="utf-8")

    # --- the models must be listed
    try:
        models = http_json("GET", "/models", timeout=60)["data"]
    except Exception as e:
        say("cannot fetch the model list:", e)
        sys.exit(2)

    def listed(mid):
        return next((m for m in models if m["id"] == mid), None)

    info = listed(a.model)
    if not info:
        near = [m["id"] for m in models if a.model.split("/")[-1].split("-")[0] in m["id"]][:8]
        log["stop_reason"] = "model id not listed on OpenRouter"
        log["similar_ids"] = near
        save_log()
        say(f"MODEL NOT LISTED: {a.model}. Similar: {near}")
        sys.exit(2)
    binfo_m = listed(a.brief_model)
    if not binfo_m:
        say(f"BRIEF MODEL NOT LISTED: {a.brief_model}")
        sys.exit(2)
    cinfo = listed(VISION_MODEL)
    if not cinfo:
        say(f"vision model {VISION_MODEL} is not listed")
        sys.exit(2)
    vision = "image" in (info.get("architecture", {}).get("input_modalities") or [])
    price_in, price_out = float(info["pricing"]["prompt"]), float(info["pricing"]["completion"])
    model_max_out = (info.get("top_provider") or {}).get("max_completion_tokens")
    log.update(vision=vision, price_in_per_mtok=price_in * 1e6, price_out_per_mtok=price_out * 1e6)
    rates_code = {"in": price_in * 1.5, "out": price_out * 1.5}
    rates_vis = {"in": float(cinfo["pricing"]["prompt"]) * 1.5, "out": float(cinfo["pricing"]["completion"]) * 1.5}
    if a.brief_model == a.model:
        rates_brief, brief_max_out = rates_code, model_max_out
    else:
        rates_brief = {"in": float(binfo_m["pricing"]["prompt"]) * 1.5, "out": float(binfo_m["pricing"]["completion"]) * 1.5}
        brief_max_out = (binfo_m.get("top_provider") or {}).get("max_completion_tokens")

    # --- the interpreter that runs the generated code must have the libraries
    r = run([RENDER_PY, "-c", "import numpy, PIL, skia"])
    if r.returncode:
        say("the render interpreter lacks numpy/Pillow/skia-python:", RENDER_PY)
        sys.exit(2)

    # --- the photos: a one-time text description (the brief needs it, and so does a code model that cannot take images)
    image_parts = [img_part(p) for p in PHOTOS.values()] if vision else []
    photo_text = None
    if a.dry_prompt:
        photo_text = "(the description written by the vision model goes here)"
    elif (not vision) or not a.fake_brief:
        say(f"describing the photos once with {VISION_MODEL}")
        msg = [{"role": "user", "content": [{"type": "text", "text": describe_prompt()}] + [img_part(p) for p in PHOTOS.values()]}]
        try:
            res = call_model(budget, "describe photos", VISION_MODEL, msg, rates_vis, 4000, cap_out=4000, min_out=600)
            photo_text = res["text"]
            log["describe_usd"] = round(res["cost"], 6)
            (out / "photo-description.md").write_text(photo_text, encoding="utf-8")
        except ApiError as e:
            photo_text = "(the photo description failed: " + str(e)[:200] + "; rely on the measured facts above)"
            log["describe_error"] = str(e)[:300]

    # --- the brief
    if a.dry_prompt:
        brief = "(the brief, under 200 words, goes here)"
        (out / "brief-prompt-preview.md").write_text(brief_prompt(photo_text), encoding="utf-8")
    elif a.fake_brief:
        brief = Path(a.fake_brief).read_text(encoding="utf-8").strip()
        (out / "brief.md").write_text(brief + "\n", encoding="utf-8")
        log["brief"] = {"source": f"file {Path(a.fake_brief).name} (plumbing test)", "usd": 0.0, "words": len(brief.split())}
        save_log()
    else:
        brief, binfo = run_brief(budget, a.brief_model, rates_brief, brief_max_out, photo_text, out)
        log["brief"] = binfo
        if not brief:                      # a run without the brief is not the run that was asked for: stop before paying for code
            log["stop_reason"] = "brief failed: " + str(binfo.get("error"))
            save_log()
            say("STOP: no brief:", binfo.get("error"))
            sys.exit(3)
        log["brief"]["text"] = brief
        save_log()

    user_text = first_prompt(photo_text, brief, with_images=vision)
    user_msg = {"role": "user", "content": [{"type": "text", "text": user_text}] + image_parts}
    base = [{"role": "system", "content": SYSTEM}, user_msg]
    say("photos used: " + ", ".join(f"{k} = {v}" for k, v in PHOTOS.items()))
    ex = example_block()
    log["example"] = {"dir": str(GOLD), "chars": len(ex), "prompt_chars": len(user_text), "first_300": ex[:300]}
    say(f"example in the code prompt: gold recipe + code from {GOLD}, {len(ex)} chars of the {len(user_text)}-char prompt. First 300 chars:\n" + ex[:300] + "\n[...]")
    if a.dry_prompt:
        (out / "prompt-preview.md").write_text(user_text, encoding="utf-8")
        say(f"prompt: {len(user_text)} chars (about {len(user_text) // 3} tokens), vision={vision}, "
            f"price in/out per Mtok = {price_in * 1e6:.3f}/{price_out * 1e6:.3f}, max out {model_max_out}")
        return

    code, prev_assistant, feedback, kind = None, None, None, "first"
    valid = []                       # every valid render: dict(round, mp4, checks, render_secs)
    carry_text = ""                  # the open failures of the last good version, repeated in an error-fix prompt
    reasoning = {"extra": {"low": CODE_REASONING, "budget": CODE_REASONING_BUDGET, "off": SHORT_RETRY_EXTRA, "default": None}[a.reasoning]}
    log["reasoning"] = a.reasoning
    log["beats"] = {"bpm": BPM, "beat_s": round(60.0 / BPM, 3), "layout": LAYOUT, "smoke_times": SMOKE_TIMES}
    fake_fix = [a.fake_fix]

    def smoke_fix(label, msgs, rec):
        """One more code call INSIDE a round: the fix for a failed smoke test. Returns (code or None, the answer text, a stop reason or None).
        Its cost is added to the round; a cut-off answer is retried once with the shorter-file instruction, as in the round itself."""
        if fake_fix[0]:
            text = "```python\n" + Path(fake_fix[0]).read_text(encoding="utf-8") + "\n```"
            fake_fix[0] = None
            return extract_code(text)[0], text, None
        try:
            res = call_code(budget, label, a.model, msgs, rates_code, model_max_out, reasoning)
        except ApiError as e:
            return None, "", (f"cost cap reached: not enough budget left (${budget.left:.4f}) for a smoke-test fix" if e.status == "cap"
                              else f"model call failed on a smoke-test fix: {e}")
        rec["model_usd"] = round(rec.get("model_usd", 0) + res["cost"], 5)
        rec["model_secs"] = round(rec.get("model_secs", 0) + res["secs"], 1)
        text = res["text"]
        code_, why_ = extract_code(text)
        if code_ is None and (why_ == "truncated" or res.get("finish") == "length"):
            say("  smoke fix cut off: retrying once with the shorter-file instruction (reasoning off)")
            try:
                res2 = call_model(budget, label + " (shorter retry)", a.model, msgs + [{"role": "assistant", "content": "(my answer was cut off at the output limit)"},
                                                                                      {"role": "user", "content": SHORT_RETRY}],
                                  rates_code, model_max_out, extra=SHORT_RETRY_EXTRA)
            except ApiError as e:
                return None, text, (f"cost cap reached: no budget left for the shorter retry of a smoke-test fix" if e.status == "cap"
                                    else f"model call failed on the shorter retry: {e}")
            rec["model_usd"] = round(rec["model_usd"] + res2["cost"], 5)
            rec["model_secs"] = round(rec["model_secs"] + res2["secs"], 1)
            text = res2["text"]
            code_, why_ = extract_code(text)
        return code_, text, None

    for rnd in range(1, a.rounds + 1):
        if budget.spent >= a.cap:
            log["stop_reason"] = f"cost cap reached (${budget.spent:.4f} >= ${a.cap:.2f})"
            break
        rec = {"round": rnd, "kind": kind}
        log["rounds"].append(rec)
        rdir = out / f"round-{rnd}"
        rdir.mkdir(exist_ok=True)

        # 1. ask the model
        if kind == "first":
            messages = list(base)
        else:
            messages = base + [{"role": "assistant", "content": prev_assistant},
                               {"role": "user", "content": feedback}]
        (rdir / "messages.json").write_text(scrub(json.dumps(
            [{"role": m["role"], "content": m["content"] if isinstance(m["content"], str) else
              [p if p["type"] == "text" else {"type": "image"} for p in m["content"]]} for m in messages],
            ensure_ascii=False, indent=1)), encoding="utf-8")
        say(f"[round {rnd}/{a.rounds}] {kind}: asking {a.model} (spent ${budget.spent:.4f})")
        if rnd == 1 and a.fake_code:
            res = {"text": "```python\n" + Path(a.fake_code).read_text(encoding="utf-8") + "\n```", "usage": {},
                   "finish": "stop", "secs": 0.0, "cost": 0.0, "max_tokens": 0}
        else:
            try:
                res = call_code(budget, f"round {rnd} code", a.model, messages, rates_code, model_max_out, reasoning)
            except ApiError as e:
                if e.status == "cap":
                    log["stop_reason"] = f"cost cap reached: not enough budget left (${budget.left:.4f}) for another code call"
                else:
                    log["stop_reason"] = f"model call failed: {e}"
                rec["result"] = "no model answer"
                break
        u = res["usage"]
        rec.update(usage={"prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                          "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens")},
                   usage_raw=u, model_usd=round(res["cost"], 5), model_secs=round(res["secs"], 1), finish=res["finish"],
                   max_tokens=res["max_tokens"])
        text = res["text"]
        (rdir / "response.md").write_text(scrub(text), encoding="utf-8")
        say(f"  answer in {res['secs']:.0f} s, {u.get('completion_tokens')} tokens, ${res['cost']:.4f}, finish={res['finish']}")
        prev_assistant = text if len(text) < 80000 else text[:80000]

        # 2. get the code. A round that was cut off is retried ONCE, inside the same round, with a shorter-file instruction and no thinking.
        code, why = extract_code(text)
        if code is None and (why == "truncated" or res.get("finish") == "length") and not (rnd == 1 and a.fake_code):
            rec["cut_off_first_try"] = True
            say("  cut off: retrying once with the shorter-file instruction (reasoning off)")
            retry_msgs = messages + [{"role": "assistant", "content": "(my answer was cut off at the output limit before the code block was closed)"},
                                     {"role": "user", "content": SHORT_RETRY}]
            try:
                res2 = call_model(budget, f"round {rnd} code (shorter retry)", a.model, retry_msgs, rates_code, model_max_out, extra=SHORT_RETRY_EXTRA)
            except ApiError as e:
                log["stop_reason"] = (f"cost cap reached: no budget left (${budget.left:.4f}) for the shorter retry" if e.status == "cap"
                                      else f"model call failed on the shorter retry: {e}")
                rec["result"] = "answer cut off (token limit); retry failed"
                save_log()
                break
            u2 = res2["usage"]
            rec.update(model_usd=round(rec["model_usd"] + res2["cost"], 5), model_secs=round(rec["model_secs"] + res2["secs"], 1),
                       retry_usage={"prompt_tokens": u2.get("prompt_tokens"), "completion_tokens": u2.get("completion_tokens"),
                                    "reasoning_tokens": (u2.get("completion_tokens_details") or {}).get("reasoning_tokens")}, finish=res2["finish"])
            text = res2["text"]
            (rdir / "response-retry.md").write_text(scrub(text), encoding="utf-8")
            say(f"  retry answer in {res2['secs']:.0f} s, {u2.get('completion_tokens')} tokens, ${res2['cost']:.4f}, finish={res2['finish']}")
            prev_assistant = text if len(text) < 80000 else text[:80000]
            code, why = extract_code(text)
        if code is None:
            rec["result"] = "no code" if why == "no_block" else "answer cut off (token limit)"
            kind = "no-code"
            problem = ("Your answer was cut off before the closing ``` of the code block (output limit). Write a shorter, "
                       "complete file: fewer comments, less reasoning before the code." if why == "truncated" else
                       "Your answer had no ```python block with a complete script.")
            feedback = error_prompt(problem, "(nothing was run)", "no script", carry_text)
            save_log()
            continue
        bad = static_problem(code)                           # the free static check
        (rdir / "render.py").write_text(code, encoding="utf-8")
        (rdir / "job.json").write_text(json.dumps(job_dict(rdir), ensure_ascii=False, indent=1), encoding="utf-8")
        rec["code_chars"] = len(code)
        if bad:
            rec["result"] = "rejected: " + bad[:80]
            kind = "error-fix"
            prev_assistant = "```python\n" + code + "```"
            feedback = error_prompt(bad, "(the script was not run)", "static check", carry_text)
            save_log()
            continue

        # 2b. the smoke test: the script runs on a few frames first. A failure is fixed inside THIS round (at most SMOKE_FIXES fix calls).
        if not a.no_smoke:
            smoke_rec, smoke_stop, sp, sr = rec.setdefault("smoke", []), None, "", None
            for attempt in range(SMOKE_FIXES + 1):
                bad = static_problem(code) if attempt else ""
                if bad:
                    sp, tail = bad, "(the script was not run)"
                else:
                    (rdir / "render.py").write_text(code, encoding="utf-8")
                    say(f"  smoke test {attempt + 1}: render.py --smoke, frames at {SMOKE_TIMES} s")
                    sr = run_render(rdir, smoke=True)
                    sp, tail = smoke_problem(rdir, sr), sr["tail"][-4000:] or "(no output)"
                    say(f"  smoke {sr['secs']:.0f} s: " + ("ok" if not sp else "FAILED: " + sp[:200]))
                smoke_rec.append({"attempt": attempt + 1, "ok": not sp, "problem": sp[:300], "secs": (sr or {}).get("secs")})
                (rdir / f"smoke-{attempt + 1}.log").write_text(scrub(f"{sp or 'ok'}\n---\n{tail}"), encoding="utf-8")
                if not sp or attempt == SMOKE_FIXES:
                    break
                fix_msgs = messages + [{"role": "assistant", "content": "```python\n" + code + "```"},
                                   {"role": "user", "content": error_prompt(sp, tail, "smoke test: python render.py --job job.json --smoke", carry_text,
                                                                           intro="The smoke test of your render.py failed before the full render was started (no round used yet).")}]
                say(f"  asking {a.model} for a smoke-test fix (spent ${budget.spent:.4f})")
                new_code, new_text, smoke_stop = smoke_fix(f"round {rnd} code (smoke fix {attempt + 1})", fix_msgs, rec)
                (rdir / f"response-smokefix{attempt + 1}.md").write_text(scrub(new_text), encoding="utf-8")
                if smoke_stop:
                    break
                if new_code is None:
                    sp = "the smoke-test fix answer had no complete ```python block"
                    break
                code = new_code
                prev_assistant = new_text if len(new_text) < 80000 else new_text[:80000]
                rec["code_chars"] = len(code)
                rec["smoke_fixes"] = rec.get("smoke_fixes", 0) + 1
            if smoke_stop:
                log["stop_reason"] = smoke_stop
                rec["result"] = "smoke test: " + smoke_stop[:80]
                save_log()
                break
            if sp:
                rec["result"] = "smoke test failed: " + sp[:90]
                say("  smoke test still failing after the fixes: this round ends here")
                kind = "error-fix"
                prev_assistant = "```python\n" + code + "```"
                feedback = error_prompt(sp, tail, "smoke test: python render.py --job job.json --smoke", carry_text,
                                        intro="The smoke test of your render.py failed (python render.py --job job.json --smoke).")
                save_log()
                continue
            (rdir / "render.py").write_text(code, encoding="utf-8")

        # 3. render it
        say(f"  rendering round {rnd}/render.py ({len(code)} chars)")
        rr = run_render(rdir)
        rec.update(render_secs=rr["secs"], render_wait_secs=rr["waited"], exit=rr["exit"])
        say(f"  render {rr['secs']:.0f} s (waited {rr['waited']:.0f} s for the render slot), exit {rr['exit']}")
        mp4 = rdir / "reel.mp4"
        problem = ""
        if rr["timed_out"]:
            problem = f"the script was killed after {RENDER_TIMEOUT} s (too slow). Make it much faster (fewer sub-frames, cache everything, draw pictures not paths)"
        elif rr["exit"] != 0:
            problem = f"the script exited with code {rr['exit']}"
        sheet_frames = None
        if not problem:
            ok, problem, vinfo = check_video(mp4, DUR)
            rec["video"] = vinfo
            if ok:
                _, sheet_frames, _ = contact_sheet(mp4, vinfo["duration"], rdir / "sheet.jpg")
                problem = frames_problem(sheet_frames)
                if problem:
                    problem = "the video is not usable: " + problem
        if problem:
            rec["result"] = "failed: " + problem[:90]
            say("  invalid:", problem[:200])
            kind = "error-fix"
            prev_assistant = "```python\n" + code + "```"
            feedback = error_prompt(problem, rr["tail"][-4000:] or "(no output)", "stdout+stderr, last lines", carry_text)
            save_log()
            continue

        # a valid video: keep it and run the HARD GATE on it (checks.py on events.json + frames: free, no model call)
        rec["result"] = "ok"
        entry = {"round": rnd, "mp4": mp4, "checks": None, "render_secs": rr["secs"]}
        valid.append(entry)
        log["final_video"] = f"round-{rnd}/reel.mp4"
        say(f"  valid video: {rec['video'].get('duration'):.1f} s, {rec['video']['bytes'] / 1e6:.1f} MB")
        report, meas = None, None
        try:
            report, meas = run_gate(mp4, rdir, rec["video"]["duration"])
        except Exception as e:                                # a crash of the checker must not end the run, and must not count as a pass
            rec["checks"] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
            say("  the checking script crashed:", rec["checks"]["error"])
        if not report:
            log["stop_reason"] = "the checking script crashed; stopped with the last good video"
            save_log()
            break
        gate_ok = bool(report["ok"])
        entry["checks"] = report
        rec["checks"] = check_summary(report)
        check_text = "" if gate_ok else checks.fix_lines(report)
        say("  checks: " + ("ALL PASS" if gate_ok else f"{len(report['failed'])} FAIL ({', '.join(report['failed'])}), {report['n_findings']} findings")
            + (f"; not checked: {', '.join(report['not_checked'])}" if report["not_checked"] else ""))
        carry_text = check_text
        if gate_ok:
            log["stop_reason"] = f"passed all checks in round {rnd}"
            save_log()
            break
        if rnd >= a.rounds:
            log["stop_reason"] = "max rounds reached"
            save_log()
            break
        if budget.spent >= a.cap:
            log["stop_reason"] = f"cost cap reached (${budget.spent:.4f} >= ${a.cap:.2f})"
            save_log()
            break
        kind = "check-fix"
        prev_assistant = "```python\n" + code + "```"
        feedback = fix_prompt(rr["secs"], check_text, summary_text(meas) if meas else "")
        save_log()
    else:
        log["stop_reason"] = log["stop_reason"] or "max rounds reached"
    if not log["stop_reason"]:
        log["stop_reason"] = "max rounds reached"

    # --- the result: the best valid render (a later round can be worse than an earlier one). The checks are the hard gate.
    best = pick_best(valid)
    if best:
        final = out / "final.mp4"
        shutil.copyfile(best["mp4"], final)
        if final.stat().st_size > 48_000_000:           # Telegram's bot limit is 50 MB
            tmp = out / "_small.mp4"
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(final), "-c:v", "libx264", "-crf", "26", "-preset", "medium",
                 "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(tmp)], timeout=600)
            if tmp.exists() and tmp.stat().st_size < final.stat().st_size:
                tmp.replace(final)
                log["reencoded_for_telegram"] = True
        log["final_round"] = best["round"]
        log["final_video"] = f"round-{best['round']}/reel.mp4 (copied to final.mp4)"
    else:
        log["final_video"] = None
    log["summary"] = {"rounds_used": len(log["rounds"]), "total_usd": round(budget.spent, 4),
                      "cost_by_kind": cost_by_kind(budget.items),
                      "render_secs_per_round": [r.get("render_secs") for r in log["rounds"]],
                      "final_render_secs": best["render_secs"] if best else None,
                      "valid_videos": len(valid), "has_final": bool(best),
                      "final_checks": (("all pass" if best["checks"]["ok"] else "fail: " + ", ".join(best["checks"]["failed"])) if best and best["checks"] else None),
                      "checks_by_round": {r["round"]: ("all pass" if r["checks"].get("ok") else ",".join(r["checks"].get("failed", [])) or "error")
                                          for r in log["rounds"] if r.get("checks")},
                      "brief_words": (log.get("brief") or {}).get("words")}
    save_log()

    if best and a.send:
        cap = (f"{a.model} | brief+recipe | mood {MOOD or '-'} | checks: {log['summary'].get('final_checks')} | "
               f"rounds {len(log['rounds'])} | ${budget.spent:.2f} | render {log['summary']['final_render_secs']} s")
        log["telegram"] = send_telegram(out / "final.mp4", cap)
        say("telegram:", log["telegram"])
        save_log()
    say("DONE", json.dumps({"model": a.model, **log["summary"], "stop": log["stop_reason"],
                            "final": log["final_video"]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
