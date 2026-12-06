#!/usr/bin/env python
"""model_loop.py: let an OpenRouter model write the render code for the dish reel, run it, and fix it.

    python model_loop.py --model deepseek/deepseek-v4-pro --out model-runs/deepseek-v4-pro [--send]

What it does (nothing in the repo is touched, no fal calls):
  1. Gives the model the last order's 3 photos (as images if the model takes images, otherwise as a text description
     written once by a Qwen vision model), the dish and shop name, RECIPE.md and the example render code
     (reel.py, music.py), and asks for fresh render code for this dish.
  2. Runs the code. On an error (or an invalid video) it sends the error back and asks for a fix.
  3. After a successful render it cuts a contact sheet of 6 frames, a Qwen vision model critiques it, and the critique
     goes back to the code model as the next fix round.
  4. At most 3 rounds in total (a round = one code-writing call). Hard cost cap per run (default 0.50 USD), summed from
     the `usage.cost` OpenRouter returns for every call (code model, photo description, critique); each call's
     max_tokens is also clamped so that one call cannot go past the cap.
  5. Saves final.mp4 (the last video that rendered and passed the checks), log.json and log.md.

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
RENDER_TIMEOUT = 900          # seconds, per render
MAX_OUT_TOKENS = 48000        # per code-writing call (reasoning tokens count), also clamped to the cap and the model
MIN_OUT_TOKENS = 8000         # below this much room a code file cannot be finished: stop as "cap reached"
SEND_SCRIPT = HERE / "send-video-cap.mjs"
DEFAULT_TASTE = "TASTE.md"
DIRECTOR_MAX_OUT = 8000       # the director's plan call (a 500-word plan is about 1500 tokens)
# Writing a plan needs no long chain of thought: with thinking on, kimi-k2.6 spent all 16000 tokens before it finished a plan (twice).
# "enabled": false turns the thinking off for this one call (tested: 0 reasoning tokens); the code rounds keep their default.
DIRECTOR_EXTRA = {"reasoning": {"enabled": False}}

# ---- the dish (the last order of the engine: job 20261111-174908-61eb89)
DISH_AR = "دجاج مشوي بالأرز"
DISH_EN = "grilled chicken with rice, with potatoes, peas and fried onion"
SHOP_AR = "مطعم الواحة"
PHOTOS = {"top": HERE / "assets" / "top.jpg", "scene": HERE / "assets" / "scene.jpg", "side": HERE / "assets" / "side.jpg"}
FONTS_DIR = HERE / "assets" / "fonts"
PHOTO_FACTS = """- top: the "angle top" photo, a top-down view of the dish on a round tray, on a white marble table.
  Tray rim measured by a script: centre (565, 1011) px, half-axes 448 x 427 px, long axis tilted -156 deg.
- scene: the "scene" photo, the same dish and table from a slanted hero angle.
  Tray rim: centre (581, 999) px, half-axes 476 x 445 px, tilt -170 deg.
- side: the "angle side" photo, the same dish from a lower side angle.
  Tray rim: centre (565, 986) px, half-axes 471 x 427 px, tilt -172 deg.
All three are 1088 x 1920 px JPEG (9:16), the dish is roughly centred, the rest is marble table."""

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
          "You write complete, runnable scripts. You reply with at most 8 short lines of design notes, then the whole "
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
            "out": str(rdir / "reel.mp4"), "size": [1080, 1920], "fps": 30, "duration": DUR}


def first_prompt(photo_text=None, plan=None, with_images=False):
    """The user message of round 1 as text (images are appended by the caller). With a plan (written by the director step)
    the model implements it; without one it designs the reel itself, as in the first version of this harness."""
    recipe = (HERE / "RECIPE.md").read_text(encoding="utf-8")
    reel = (HERE / "reel.py").read_text(encoding="utf-8")
    music = (HERE / "music.py").read_text(encoding="utf-8")
    example_job = json.dumps(job_dict(Path("<this run's folder>")), ensure_ascii=False, indent=1)
    photos_block = PHOTO_FACTS
    if with_images:
        photos_block += "\n\nThe three photos are attached to this message, in the order top, scene, side."
        if photo_text:
            photos_block += "\nA second pair of eyes described them too:\n" + photo_text.strip()
    elif photo_text:
        photos_block += ("\n\nThe photos themselves are not attached (you cannot take images). A vision model described them:\n"
                         + photo_text.strip())
    if plan:
        task_block = (f"Make a {DUR:.0f} s, 9:16 promo reel for one dish of an Iraqi restaurant, from the three photos described below. "
                      "An art director has already written the PLAN for it (below, under \"# The plan\"). Your job is to write the render "
                      "code that IMPLEMENTS THAT PLAN: the plan is binding for the look, the shot list and timing, the camera moves, the "
                      "on-screen text (exact Arabic strings, sizes, positions, timing), the colours and the music. Do not swap in a design "
                      "of your own. If one detail is impossible, do the nearest thing and say so in one line of your notes.\n"
                      "RECIPE.md and the example code (reel.py, music.py, below) made a reel for this same dish before the plan existed. "
                      "Use them ONLY for technique (the skia speed trick, Arabic text shaping, piping frames to ffmpeg, synthesizing music, "
                      "cutting the tray out of its photo). Where they differ from the plan in design (hard cuts, the tray falling in, a "
                      "collage, a bright marble background, the tune, the tempo, the wording), the plan wins.")
    else:
        task_block = (f"Make a {DUR:.0f} s, 9:16 promo reel for one dish of an Iraqi restaurant, from the three photos described below. "
                      "Write FRESH render code for this dish and decide the look, the motion, the pacing, the on-screen text and the music "
                      "yourself, following RECIPE.md (below).\n"
                      "The example code (reel.py, music.py, below) made a reel for this same dish earlier. Use it to learn what works on "
                      "this machine (the skia speed trick, Arabic text shaping, piping frames to ffmpeg, synthesizing music) and re-use its "
                      "helper techniques if you like, but do NOT copy its design, timeline, wording or tune: choose your own, and make the "
                      "result at least as good.")
    plan_block = f"\n# The plan (binding)\n{plan.strip()}\n" if plan else ""
    return f"""# Task
{task_block}

Dish: «{DISH_AR}» ({DISH_EN})
Shop: «{SHOP_AR}»
Audience: Iraqi Arabic speakers on Instagram and TikTok. All on-screen text is Arabic (Iraqi dialect is fine, for example «اطلب هسه» = order now). The shop name must appear and the video must end on a clear call to action.

# The photos
{photos_block}

# How your script is run
`python render.py --job job.json`, in an empty folder, with the interpreter that has numpy, Pillow and skia-python. job.json looks like this:
{example_job}
- Read the photos and fonts from the paths in job.json; write the final video to job["out"]. Put temporary files in the current folder only.
- Output: H.264 yuv420p, 1080x1920, 30 fps, {DUR:.0f} s (+-0.5), with a stereo AAC audio track. The music and sound effects are synthesized inside the script (numpy); no downloads, no external audio files. The audio peak must stay below -0.5 dBFS (end the mix with a soft limiter): a track that touches 0 dB is rejected as clipping.
- Allowed: Python 3.12 standard library, numpy 2.4, Pillow 12.3, skia-python 144 (Windows, CPU only), and `ffmpeg` / `ffprobe` on PATH. Nothing else is installed (no scipy, cv2, moviepy, no network).
- Time: the harness kills the script after {RENDER_TIMEOUT // 60} minutes; aim for under 5. Print a progress line now and then.
- Arabic text must be shaped right to left with skia's paragraph layout (see reel.py); fonts in fonts_dir: {", ".join(sorted(os.listdir(FONTS_DIR)))}.
  Draw each string once into a skia Surface as a picture, the way the Sprite helper in reel.py does it (TextAlign.kLeft, p.layout(4000), crop to p.LongestLine x p.Height) and move that picture around. Do not centre text with TextAlign.kCenter inside a very wide layout: it paints outside the surface and the picture comes out empty (an earlier run crashed on exactly that).
- A crash costs one of your {MAX_ROUNDS} rounds. Before you answer, read your script once top to bottom: every name and colour defined before its first use, every skia call one that exists in skia-python 144, every array shape and dtype consistent.
- The video is checked automatically (size, codec, duration, audio present and not silent). Then a reviewer scores it on a 10-item rubric (hook, untouched food, shot discipline, beat lock, light, background, text, safe zones, transitions, motion) from frames and from measurements of the file: hard cuts, stretches where nothing moves, and how closely the picture changes land on the beats of the music. So what you draw must really be visible in stills: no black or empty frames, no clipped or overlapping text, dish never hidden.
{plan_block}
# RECIPE.md
{recipe}

# Example code: reel.py
```python
{reel}
```

# Example code: music.py
```python
{music}
```

# Your answer
At most 8 short lines of design notes (your look, motion, text and music), then the COMPLETE render.py in one ```python block, and nothing after it."""


def error_prompt(problem, tail, kind, carry=""):
    more = (f"\nThe reviewer's list from the last good version is still open, so do these as well once it runs:\n{carry}\n"
            if carry else "")
    return f"""Your render.py did not give a valid video.
Problem: {problem}
Last output of the run ({kind}):
```
{tail}
```{more}
Fix the root cause, and anything else you can see that would fail the same way. Reply in the same format: at most 5 lines about what you changed, then the COMPLETE corrected file in one ```python block."""


# ----------------------------------------------------------------------------- taste, rubric, director, reviewer
class Taste:
    """TASTE.md: the whole text, plus the rubric parsed from its last section ("## Scoring rubric ...")."""

    def __init__(self, path):
        p = Path(path)
        if not p.is_file() and not p.is_absolute() and (HERE / p).is_file():
            p = HERE / p
        if not p.is_file():
            sys.exit(f"taste file not found: {path}")
        self.path = p
        self.text = p.read_text(encoding="utf-8")
        m = re.search(r"^##\s*Scoring rubric[^\n]*$", self.text, re.M)
        if not m:
            sys.exit(f"{p.name} has no '## Scoring rubric' section")
        self.rubric_head = m.group(0)
        self.items = {}                      # id -> (short name, full text)
        for num, body in re.findall(r"^\s*(\d+)\.\s+(.+)$", self.text[m.end():], re.M):
            self.items[int(num)] = (body.split(":")[0].strip(), body.strip())
        if len(self.items) < 3:
            sys.exit("could not read the rubric items from " + p.name)
        pm = re.search(r"pass is (\d+) of (\d+)", self.rubric_head)
        self.max_total = int(pm.group(2)) if pm else 5 * len(self.items)
        self.pass_total = int(pm.group(1)) if pm else int(round(0.84 * self.max_total))

    def short(self, i):
        return self.items[i][0]

    def verdict(self, scores):
        """(total, lowest, passed) computed here, never trusted from the reviewer's own arithmetic."""
        total = sum(scores.values())
        return total, min(scores.values()), (total >= self.pass_total and min(scores.values()) > 1)


DIRECTOR_SYSTEM = ("You are the creative director of a studio that makes short promo reels for restaurants from still photos. "
                   "You write a short, concrete plan that a programmer can implement frame by frame, and you follow the studio's "
                   "TASTE.md to the letter. You reply with the plan only.")


def director_prompt(photo_text, taste, retry_note=""):
    return f"""# Brief
Dish: «{DISH_AR}» ({DISH_EN})
Shop: «{SHOP_AR}»
Audience: Iraqi Arabic speakers on Instagram and TikTok. All on-screen text is Arabic (Iraqi dialect is fine; «اطلب هسه» = order now). The shop name must appear and the video must end on a clear call to action (the call to action counts as one of the words on screen; keep it a short label).
Format: 9:16, 1080 x 1920 px, 30 fps, exactly {DUR:.0f}.0 s, with a music track made in code (no voice-over, no files). Everything is drawn by a Python script (skia, numpy, Pillow, ffmpeg) from the three still photos below. The script can crop, scale, tilt, blur, relight and grade the photos, cut the tray out of its photo with the measured ellipse and place it on any background (with a soft shadow), animate backgrounds, light, particles and text, and synthesize music (drums, plucked strings, bass, risers, bells). It cannot invent new views of the food or make the food itself move.
Careful: the table in all three photos is WHITE marble, but TASTE.md wants a dark matte background and never a white one. So plan how each shot gets its dark background (for example the tray cut out and set on a dark surface with a shadow and a rim light, or the photo darkened and blurred behind the cut-out) and where the light comes from.
Frame in pixels: the bottom 20% (y > 1536) and the right 15% (x > 918) are forbidden for text. Small label about 58 px tall, large title 154 to 230 px.

# The photos
{PHOTO_FACTS}

A vision model described them:
{photo_text.strip() if photo_text else "(no description available)"}

# TASTE.md (the studio's rules; the plan must satisfy every one of them)
{taste.text}

# Your answer: the plan
At most 500 words. No code, no preamble. Use exactly these sections:
## Concept
Two lines: the idea and the feeling.
## Palette and light
4 to 6 hex colours with their jobs (background, accent, text, glow); where the light comes from; how the food is graded.
## Shots
One row per shot (3 to 4 shots; the whole video is exactly {DUR:.0f}.0 s): start to end in seconds, which photo (top / scene / side) and how it is framed, the background, the camera move with numbers (scale % per second, tilt in degrees, the dish and the background at different speeds), and a list of what changes inside the shot with its time stamp (about one change every 1.5 s, never two at once). Say how shot 1 hands over to shot 2 and so on without a hard cut or a dissolve.
## Text
Every text item: the exact Arabic string (1 to 5 words), level (small label or large title) with its pixel height, font (Lalezar, Aref Ruqaa or Tajawal), start and end time, position as x, y in % of the frame, how it enters and leaves.
## Music
BPM (choose a tempo whose beat is a whole number of frames at 30 fps: 100 BPM = 18 frames, 120 = 15, 90 = 20, 72 = 25, 150 = 12), key or mode, instruments, the beat times in seconds that matter, which picture or text change lands on which beat, and where the first strong beat falls (it reveals the dish or the title).
## Keep
6 to 10 short bullets: the rules from TASTE.md that matter most for this plan, with numbers (safe-zone pixels, food never moves or changes shape, no hard cuts or dissolves, one motion style, and so on), so a programmer who never reads TASTE.md still obeys them.{retry_note}"""


def plan_problem(text):
    t = (text or "").strip()
    if len(t) < 600:
        return f"the plan is too short ({len(t)} characters)"
    for h in ("Concept", "Shots", "Text", "Music"):
        if not re.search(rf"^#+\s*{h}", t, re.M | re.I):
            return f"the plan has no '{h}' section"
    if not re.search(r"[؀-ۿ]", t):
        return "the plan has no Arabic text in it"
    return ""


def reviewer_prompt(taste, measure_text, times_a, times_b, plan=None):
    ta = ", ".join(f"{t:.1f}" for t in times_a)
    tb = ", ".join(f"{t:.1f}" for t in times_b)
    plan_part = (f"\n# The plan the maker worked from (only so you know the intended Arabic wording; score what is on screen, not the plan)\n"
                 f"{plan.strip()}\n" if plan else "")
    n = len(taste.items)
    score_line = " ".join(f"{i}=<n>" for i in sorted(taste.items))
    return f"""You are a strict art director scoring a finished {DUR:.0f} s, 9:16 promo reel for Instagram and TikTok (Arab audience): the dish «{DISH_AR}» ({DISH_EN}) of the shop «{SHOP_AR}», made by a script from three still photos.
You get two images and some measurements:
- Image 1: six frames spread over the whole video (taken at t = {ta} s).
- Image 2: the opening of the video, six frames 0.5 s apart (t = {tb} s).
- Measurements a script made from the whole file (below). You cannot hear the music or see motion in stills, so use the measurements for the motion, the shot length, the cuts and the beat lock.
Score ONLY against the studio's taste rules below. Where there is no evidence for an item, score 3, not 5.
{plan_part}
# TASTE.md
{taste.text}

{measure_text}

# How to score
Score each of the {n} rubric items from 1 to 5. 5 = fully meets the rule and you can point to the evidence in the frames or numbers; 4 = a small flaw; 3 = a visible flaw, or not enough evidence; 2 = a clear violation; 1 = severe (the food is distorted or hidden, text unreadable or clipped, a white or cluttered background, all text in the unsafe zone, hands or people). Be strict and use the whole range; do not give 4 and 5 out of politeness. The Arabic must read correctly: the dish is «{DISH_AR}», the shop is «{SHOP_AR}».

Reply in exactly this format and nothing else:
SCORES: {score_line}
VERDICT: <two lines: what the video looks like and its biggest weakness>
FIX <item number>: <time stamp and ONE concrete change a programmer can make, with a number (seconds, px, % of the frame, a hex colour)>
Write a FIX line for every item that scores 3 or lower and for the two lowest items in any case, at most 6 FIX lines, lowest score first."""


def parse_review(text, taste):
    """Returns (scores dict, verdict, fixes dict) or (None, ...) when the scores line is missing or incomplete."""
    scores = {}
    m = re.search(r"SCORES\s*:\s*([^\n]+)", text, re.I)
    if m:
        for k, v in re.findall(r"(\d+)\s*[=:]\s*([1-5])\b", m.group(1)):
            if int(k) in taste.items:
                scores[int(k)] = int(v)
    if set(scores) != set(taste.items):
        return None, "", {}
    vm = re.search(r"VERDICT\s*:\s*(.+?)(?=^\s*FIX\s*\d+\s*:|\Z)", text, re.S | re.M | re.I)
    fixes = {}
    for k, body in re.findall(r"^\s*FIX\s*(\d+)\s*:\s*(.+?)(?=^\s*FIX\s*\d+\s*:|\Z)", text, re.S | re.M | re.I):
        if int(k) in taste.items:
            fixes[int(k)] = " ".join(body.split())
    return scores, (" ".join(vm.group(1).split()) if vm else ""), fixes


def lowest_items(taste, scores, fixes, limit=4):
    """The items the next fix round must target: everything at 3 or below (worst first, at most `limit`), else the two lowest."""
    order = sorted(scores, key=lambda i: (scores[i], i))
    pick = [i for i in order if scores[i] <= 3][:limit] or order[:2]
    return [{"item": i, "name": taste.short(i), "score": scores[i], "fix": fixes.get(i, "")} for i in pick]


def fix_prompt(secs, taste, review, measure_text):
    sc = review["scores"]
    rows = "\n".join(f"{i}. {taste.short(i)}: {sc[i]}" for i in sorted(sc))
    status = "PASSES" if review["pass"] else f"does NOT pass yet (pass mark {taste.pass_total} of {taste.max_total}, no score of 1)"
    targets = "\n".join(f"- item {t['item']} ({t['name']}, score {t['score']}): " + (t["fix"] or "no concrete fix was given: improve it") for t in review["lowest"])
    return f"""render.py ran fine ({secs:.0f} s) and gave a valid video. A reviewer scored it against the studio's taste rubric (1 to 5 each):
{rows}
Total {review['total']} of {taste.max_total}: the video {status}.
Reviewer's verdict: {review.get('verdict') or '(none)'}

Fix the LOWEST scores first. These are the targets, with the reviewer's concrete fixes:
{targets}

{measure_text}

Raise those items without breaking the ones that already score 4 or 5, and keep to the plan unless a fix needs a change (then change only that). Keep the video contract (same job.json, same output spec). Reply in the same format: at most 5 lines about what you changed, then the COMPLETE file in one ```python block."""


DESCRIBE = ("Three photos of one dish for a restaurant promo video, in this order: 1) top (top-down view), 2) scene "
            "(slanted hero view), 3) side (lower side view). For each photo say: what is on the tray and how it is "
            "arranged, the camera angle, the main colours, where the light comes from and how bright and saturated the "
            "food looks, where the tray sits in the frame (centre as a fraction of "
            "width and height, diameter as a fraction of width), what the background is, and where there is empty "
            "space for text. Max 280 words in total, no fluff.")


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


def run_render(rdir):
    """Run render.py; returns dict(ok_exit, secs, waited, log_tail, timed_out)."""
    env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD", k, re.I)}
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    logf = rdir / "render.log"
    with RenderLock() as lk:
        t0 = time.time()
        timed_out = False
        with open(logf, "wb") as fh:
            p = subprocess.Popen([RENDER_PY, "-X", "utf8", "render.py", "--job", "job.json"], cwd=str(rdir), env=env,
                                 stdout=fh, stderr=subprocess.STDOUT)
            try:
                code = p.wait(timeout=RENDER_TIMEOUT)
            except subprocess.TimeoutExpired:
                timed_out = True
                kill_tree(p.pid)
                p.wait()
                code = -9
        secs = time.time() - t0
    tail = logf.read_text(encoding="utf-8", errors="replace")
    tail = scrub(tail[-5000:])
    return {"exit": code, "secs": round(secs, 1), "waited": round(lk.waited, 1), "tail": tail, "timed_out": timed_out}


# ----------------------------------------------------------------------------- director and reviewer steps
def run_director(budget, model, rates, model_max_out, photo_text, taste, out):
    """The art director: one model call that turns the photo descriptions + names + TASTE.md into plan.md.
    Returns (plan text or None, info dict). One retry when the plan is cut off or missing sections."""
    info = {"model": model, "attempts": []}
    retry_note = ""
    for attempt in (1, 2):
        msgs = [{"role": "system", "content": DIRECTOR_SYSTEM},
                {"role": "user", "content": director_prompt(photo_text, taste, retry_note)}]
        say(f"[director] attempt {attempt}: asking {model} for the plan (spent ${budget.spent:.4f})")
        try:
            res = call_model(budget, "director plan", model, msgs, rates, model_max_out,
                             cap_out=DIRECTOR_MAX_OUT, min_out=3000, extra=DIRECTOR_EXTRA)
        except ApiError as e:
            info["error"] = ("cap: not enough budget left for the director" if e.status == "cap" else str(e)[:300])
            return None, info
        u = res["usage"]
        info["attempts"].append({"usd": round(res["cost"], 5), "secs": round(res["secs"], 1), "finish": res["finish"],
                                 "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                                 "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens")})
        text = res["text"].strip()
        (out / f"plan-attempt{attempt}.md").write_text(scrub(text), encoding="utf-8")
        why = plan_problem(text)
        say(f"  plan in {res['secs']:.0f} s, {u.get('completion_tokens')} tokens, ${res['cost']:.4f}, finish={res['finish']}"
            + (f"; rejected: {why}" if why else f"; {len(text)} chars"))
        if not why:
            (out / "plan.md").write_text(scrub(text) + "\n", encoding="utf-8")
            info["usd"] = round(sum(x["usd"] for x in info["attempts"]), 5)
            info["secs"] = round(sum(x["secs"] for x in info["attempts"]), 1)
            return text, info
        retry_note = f"\n\nYour previous answer was rejected because {why}. Answer again with the complete plan in the sections above; keep your thinking short."
    info["error"] = "no usable plan after 2 attempts"
    info["usd"] = round(sum(x["usd"] for x in info["attempts"]), 5)
    return None, info


def review_video(budget, rates_crit, mp4, rdir, taste, plan, dur, sheet_a, times_a, label):
    """Contact sheets + measurements -> the vision model scores the rubric. Returns the review dict (or None when the
    reply could not be parsed). Raises ApiError (status 'cap' when the budget is gone)."""
    times_b = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]
    sheet_b, _, _ = contact_sheet(mp4, dur, rdir / "sheet-start.jpg", times=times_b)
    meas = measure(mp4)
    if meas.get("audio"):
        meas["audio"] = {k: v for k, v in meas["audio"].items() if k != "hit_times"}
    (rdir / "measure.json").write_text(json.dumps(meas, ensure_ascii=False, indent=1), encoding="utf-8")
    mtext = summary_text(meas)
    prompt = reviewer_prompt(taste, mtext, times_a, times_b, plan)
    msgs = [{"role": "user", "content": [{"type": "text", "text": prompt}, jpeg_part(sheet_a), jpeg_part(sheet_b)]}]
    usd, raw = 0.0, ""
    for attempt in (1, 2):
        res = call_model(budget, label, VISION_MODEL, msgs, RATES["crit"], 2500, cap_out=2500, min_out=600)
        usd += res["cost"]
        raw = res["text"].strip()
        scores, verdict, fixes = parse_review(raw, taste)
        if scores:
            break
        msgs = msgs + [{"role": "assistant", "content": raw[:3000]},
                       {"role": "user", "content": "That did not follow the format. Reply again with exactly the SCORES line "
                                                   "(every item once, 1 to 5), the VERDICT line and the FIX lines, nothing else."}]
    (rdir / "review.md").write_text(scrub(raw), encoding="utf-8")
    if not scores:
        return {"error": "the reviewer's reply had no usable SCORES line", "usd": round(usd, 5), "raw": raw[:1500]}
    total, lo, passed = taste.verdict(scores)
    return {"scores": scores, "total": total, "min": lo, "pass": passed, "verdict": verdict, "fixes": fixes,
            "lowest": lowest_items(taste, scores, fixes), "usd": round(usd, 5), "measure_text": mtext,
            "usage_raw": res["usage"]}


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
    k = {"describe": 0.0, "director": 0.0, "code": 0.0, "review": 0.0, "other": 0.0}
    for it in items:
        l = it["label"]
        key = ("describe" if l.startswith("describe") else "director" if l.startswith("director") else
               "review" if "review" in l else "code" if "code" in l else "other")
        k[key] += it["usd"]
    return {a: round(b, 5) for a, b in k.items()}


def show_scores(taste, review):
    if not review or "scores" not in review:
        return "(no scores)"
    return " ".join(f"{i}={review['scores'][i]}" for i in sorted(review["scores"])) + \
        f" | total {review['total']}/{taste.max_total} {'PASS' if review['pass'] else 'below pass'}"


RATES = {}


# ----------------------------------------------------------------------------- score an existing video only
def score_only(a, taste, out):
    """--score-only VIDEO: the same reviewer on a video that already exists (a baseline), no code model involved."""
    video = Path(a.score_only).resolve()
    if not video.is_file():
        sys.exit(f"no such video: {video}")
    models = http_json("GET", "/models", timeout=60)["data"]
    cinfo = next((m for m in models if m["id"] == VISION_MODEL), None)
    if not cinfo:
        sys.exit(f"critic model {VISION_MODEL} is not listed")
    RATES["crit"] = {"in": float(cinfo["pricing"]["prompt"]) * 1.5, "out": float(cinfo["pricing"]["completion"]) * 1.5}
    budget = Budget(a.cap)
    ok, problem, vinfo = check_video(video, DUR)
    dur = vinfo.get("duration") or float(probe(video).get("format", {}).get("duration") or DUR)
    plan = Path(a.plan).read_text(encoding="utf-8") if a.plan else None
    sheet_a, _, times_a = contact_sheet(video, dur, out / "sheet.jpg")
    try:
        review = review_video(budget, RATES["crit"], video, out, taste, plan, dur, sheet_a, times_a, "score-only review")
    except ApiError as e:
        sys.exit(f"review failed: {e}")
    review = review or {}
    (out / "review.json").write_text(scrub(json.dumps({"video": str(video), "contract_ok": ok, "contract_problem": problem,
                                                       "review": {k: v for k, v in review.items() if k != "usage_raw"},
                                                       "usd": round(budget.spent, 5)}, ensure_ascii=False, indent=1)), encoding="utf-8")
    say(f"{video.parent.name}/{video.name}: {show_scores(taste, review)}  (review ${budget.spent:.4f}; contract ok={ok})")


# ----------------------------------------------------------------------------- the loop
def main():
    global KEY
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", help="exact OpenRouter id of the code model")
    ap.add_argument("--out", required=True, help="folder for this run")
    ap.add_argument("--taste", default=DEFAULT_TASTE, help="taste rules + scoring rubric (default TASTE.md)")
    ap.add_argument("--director", help="OpenRouter id of the model that writes the plan (default: the code model)")
    ap.add_argument("--no-plan", action="store_true", help="skip the director step: the code model designs the reel itself")
    ap.add_argument("--cap", type=float, default=CAP_USD)
    ap.add_argument("--rounds", type=int, default=MAX_ROUNDS)
    ap.add_argument("--no-stop-on-pass", action="store_true", help="keep fixing after the rubric is passed (default: stop)")
    ap.add_argument("--send", action="store_true", help="send final.mp4 to Telegram with the one-off token script")
    ap.add_argument("--dry-prompt", action="store_true", help="write the three prompts to the out folder and stop (no paid call)")
    ap.add_argument("--fake-code", help="plumbing test: use this file as the code model's first answer (no code-model call)")
    ap.add_argument("--fake-plan", help="plumbing test: use this file as plan.md (no director call)")
    ap.add_argument("--score-only", metavar="VIDEO", help="only score this existing video with the reviewer (baseline)")
    ap.add_argument("--plan", help="with --score-only: a plan file to show the reviewer")
    a = ap.parse_args()

    KEY = load_key()
    taste = Taste(a.taste)
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if a.score_only:
        return score_only(a, taste, out)
    if not a.model:
        sys.exit("--model is required")
    budget = Budget(a.cap)
    director_model = a.director or a.model
    log = {"model": a.model, "director_model": None if a.no_plan else director_model, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
           "cap_usd": a.cap, "max_rounds": a.rounds, "critic_model": VISION_MODEL, "taste_file": str(taste.path),
           "pass_mark": f"{taste.pass_total} of {taste.max_total}, no score of 1", "plan": None,
           "rounds": [], "stop_reason": None, "final_video": None}

    def save_log():
        log["total_usd"] = round(budget.spent, 5)
        log["cost_items"] = budget.items
        log["cost_by_kind"] = cost_by_kind(budget.items)
        (out / "log.json").write_text(scrub(json.dumps(log, ensure_ascii=False, indent=1, default=str)), encoding="utf-8")
        lines = [f"# {a.model}" + ("" if a.no_plan else f" (plan by {director_model})"), "",
                 f"- started {log['started']}, cap ${a.cap:.2f}, total ${budget.spent:.4f}  ({log['cost_by_kind']})",
                 f"- taste file {taste.path.name}; pass mark {log['pass_mark']}",
                 f"- final video: {log.get('final_video')}  (stop: {log.get('stop_reason')})", ""]
        pl = log.get("plan")
        if pl:
            lines += [f"- plan: {pl.get('source') or pl.get('model')}  ${pl.get('usd', '')}  {pl.get('secs', '')} s"
                      + (f"  ERROR: {pl['error']}" if pl.get("error") else ""), ""]
        lines += ["| round | kind | in tok | out tok (reasoning) | model $ | model s | render s | result | rubric | review $ |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for r in log["rounds"]:
            u = r.get("usage", {})
            rv = r.get("review") or {}
            lines.append(f"| {r['round']} | {r['kind']} | {u.get('prompt_tokens', '')} | {u.get('completion_tokens', '')} "
                         f"({u.get('reasoning_tokens', '')}) | {r.get('model_usd', '')} | {r.get('model_secs', '')} | "
                         f"{r.get('render_secs', '')} | {r.get('result', '')} | {rv.get('total', '')} | {rv.get('usd', '')} |")
        scored = [r for r in log["rounds"] if (r.get("review") or {}).get("scores")]
        if scored:
            ids = sorted(taste.items)
            lines += ["", "Rubric scores per round (reviewer: " + VISION_MODEL + ")", "",
                      "| round | " + " | ".join(f"{i} {taste.short(i)}" for i in ids) + " | total | pass |",
                      "|---|" + "---|" * (len(ids) + 2)]
            for r in scored:
                rv = r["review"]
                lines.append(f"| {r['round']} | " + " | ".join(str(rv["scores"].get(i, rv["scores"].get(str(i), ""))) for i in ids)
                             + f" | {rv['total']} | {'yes' if rv['pass'] else 'no'} |")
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
    dinfo = listed(director_model)
    if not dinfo and not a.no_plan:
        say(f"DIRECTOR MODEL NOT LISTED: {director_model}")
        sys.exit(2)
    vision = "image" in (info.get("architecture", {}).get("input_modalities") or [])
    price_in, price_out = float(info["pricing"]["prompt"]), float(info["pricing"]["completion"])
    model_max_out = (info.get("top_provider") or {}).get("max_completion_tokens")
    log.update(vision=vision, price_in_per_mtok=price_in * 1e6, price_out_per_mtok=price_out * 1e6)
    cinfo = listed(VISION_MODEL)
    if not cinfo:
        say(f"critic model {VISION_MODEL} is not listed")
        sys.exit(2)
    c_in, c_out = float(cinfo["pricing"]["prompt"]), float(cinfo["pricing"]["completion"])
    rates_code = {"in": price_in * 1.5, "out": price_out * 1.5}
    rates_crit = {"in": c_in * 1.5, "out": c_out * 1.5}
    RATES["crit"] = rates_crit
    if dinfo and director_model != a.model:
        rates_dir = {"in": float(dinfo["pricing"]["prompt"]) * 1.5, "out": float(dinfo["pricing"]["completion"]) * 1.5}
        dir_max_out = (dinfo.get("top_provider") or {}).get("max_completion_tokens")
    else:
        rates_dir, dir_max_out = rates_code, model_max_out

    # --- the interpreter that runs the generated code must have the libraries
    r = run([RENDER_PY, "-c", "import numpy, PIL, skia"])
    if r.returncode:
        say("the render interpreter lacks numpy/Pillow/skia-python:", RENDER_PY)
        sys.exit(2)

    # --- the photos: a one-time text description (the director and text-only code models need it); images for a seeing model
    plan_wanted = not a.no_plan
    director_needed = plan_wanted and not a.fake_plan
    image_parts = [img_part(PHOTOS[k]) for k in ("top", "scene", "side")] if vision else []
    photo_text = None
    if a.dry_prompt:
        photo_text = "(the description written by the vision model goes here)"
    elif (not vision) or director_needed:
        say(f"describing the photos once with {VISION_MODEL}")
        msg = [{"role": "user", "content": [{"type": "text", "text": DESCRIBE}] +
                [img_part(PHOTOS[k]) for k in ("top", "scene", "side")]}]
        try:
            res = call_model(budget, "describe photos", VISION_MODEL, msg, rates_crit, 4000, cap_out=4000, min_out=600)
            photo_text = res["text"]
            log["describe_usd"] = round(res["cost"], 6)
            (out / "photo-description.md").write_text(photo_text, encoding="utf-8")
        except ApiError as e:
            photo_text = "(the photo description failed: " + str(e)[:200] + "; rely on the measured facts above)"
            log["describe_error"] = str(e)[:300]

    # --- the director: the plan
    plan = None
    if a.dry_prompt:
        plan = "(the director's plan goes here)" if plan_wanted else None
        (out / "director-prompt-preview.md").write_text(director_prompt(photo_text, taste), encoding="utf-8")
        (out / "reviewer-prompt-preview.md").write_text(
            reviewer_prompt(taste, "(measurements go here)", [0.6, 3, 5.7, 8.4, 11.1, 14.4], [0, .5, 1, 1.5, 2, 2.5], plan), encoding="utf-8")
    elif plan_wanted:
        if a.fake_plan:
            plan = Path(a.fake_plan).read_text(encoding="utf-8").strip()
            (out / "plan.md").write_text(plan + "\n", encoding="utf-8")
            log["plan"] = {"source": f"file {Path(a.fake_plan).name} (plumbing test)", "usd": 0.0}
        else:
            plan, pinfo = run_director(budget, director_model, rates_dir, dir_max_out, photo_text, taste, out)
            log["plan"] = pinfo
            if not plan:                       # a run without the plan is not the run that was asked for: stop before paying for code
                log["stop_reason"] = "director failed: " + str(pinfo.get("error"))
                save_log()
                say("STOP: no plan:", pinfo.get("error"))
                sys.exit(3)
        save_log()
    else:
        log["plan"] = {"source": "none (--no-plan)", "usd": 0.0}

    user_text = first_prompt(photo_text, plan, with_images=vision)
    user_msg = {"role": "user", "content": [{"type": "text", "text": user_text}] + image_parts}
    base = [{"role": "system", "content": SYSTEM}, user_msg]
    if a.dry_prompt:
        (out / "prompt-preview.md").write_text(user_text, encoding="utf-8")
        say(f"prompt: {len(user_text)} chars (about {len(user_text) // 3} tokens), vision={vision}, "
            f"price in/out per Mtok = {price_in * 1e6:.3f}/{price_out * 1e6:.3f}, max out {model_max_out}; "
            f"rubric items {len(taste.items)}, pass {taste.pass_total}/{taste.max_total}")
        return

    code, prev_assistant, feedback, kind = None, None, None, "first"
    valid = []                       # every valid render: dict(round, mp4, review, render_secs)
    carry_text = ""                  # the reviewer's open targets, repeated in an error-fix prompt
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
                res = call_model(budget, f"round {rnd} code", a.model, messages, rates_code, model_max_out)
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

        # 2. get the code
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
        bad = static_problem(code)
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
        sheet_frames, times, sheet = None, None, None
        if not problem:
            ok, problem, vinfo = check_video(mp4, DUR)
            rec["video"] = vinfo
            if ok:
                sheet, sheet_frames, times = contact_sheet(mp4, vinfo["duration"], rdir / "sheet.jpg")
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

        # a valid video: keep it, then score it
        rec["result"] = "ok"
        entry = {"round": rnd, "mp4": mp4, "review": None, "render_secs": rr["secs"]}
        valid.append(entry)
        log["final_video"] = f"round-{rnd}/reel.mp4"
        say(f"  valid video: {rec['video'].get('duration'):.1f} s, {rec['video']['bytes'] / 1e6:.1f} MB")
        if budget.spent >= a.cap:
            log["stop_reason"] = f"cost cap reached (${budget.spent:.4f} >= ${a.cap:.2f}); this video was not scored"
            save_log()
            break
        try:
            review = review_video(budget, rates_crit, mp4, rdir, taste, plan, rec["video"]["duration"], sheet, times,
                                  f"round {rnd} review")
        except ApiError as e:
            log["stop_reason"] = ("cost cap reached before this video could be scored" if e.status == "cap"
                                  else f"review failed ({e}); stopped with the last good video")
            save_log()
            break
        if not review or "scores" not in review:
            rec["review"] = {"error": (review or {}).get("error", "no review"), "usd": (review or {}).get("usd")}
            log["stop_reason"] = "the reviewer's reply could not be read; stopped with the last good video"
            save_log()
            break
        entry["review"] = review
        rec["review"] = {"scores": {str(k): v for k, v in review["scores"].items()}, "total": review["total"], "min": review["min"],
                         "pass": review["pass"], "verdict": review["verdict"], "usd": review["usd"],
                         "lowest": review["lowest"], "fixes": {str(k): v for k, v in review["fixes"].items()}}
        rec["critic_usd"] = review["usd"]
        say(f"  review ${review['usd']:.4f}: {show_scores(taste, review)}")
        carry_text = "\n".join(f"- item {t['item']} ({t['name']}, {t['score']}): {t['fix'] or 'improve it'}" for t in review["lowest"])
        if review["pass"] and not a.no_stop_on_pass:
            log["stop_reason"] = f"passed the rubric in round {rnd} ({review['total']} of {taste.max_total})"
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
        kind = "review-fix"
        prev_assistant = "```python\n" + code + "```"
        feedback = fix_prompt(rr["secs"], taste, review, review["measure_text"])
        save_log()
    else:
        log["stop_reason"] = log["stop_reason"] or "max rounds reached"
    if not log["stop_reason"]:
        log["stop_reason"] = "max rounds reached"

    # --- the result: the best-scoring valid render (a later round can be worse than an earlier one)
    best = None
    for v in valid:
        rv = v["review"]
        key = ((rv["min"] > 1) if rv else False, rv["total"] if rv else -1, v["round"])
        if best is None or key > best[0]:
            best = (key, v)
    best = best[1] if best else None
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
    rubric_by_round = [{"round": r["round"], "total": (r.get("review") or {}).get("total"),
                        "scores": (r.get("review") or {}).get("scores")} for r in log["rounds"] if (r.get("review") or {}).get("scores")]
    log["summary"] = {"rounds_used": len(log["rounds"]), "total_usd": round(budget.spent, 4),
                      "cost_by_kind": cost_by_kind(budget.items),
                      "render_secs_per_round": [r.get("render_secs") for r in log["rounds"]],
                      "final_render_secs": best["render_secs"] if best else None,
                      "valid_videos": len(valid), "has_final": bool(best),
                      "rubric_totals_by_round": {x["round"]: x["total"] for x in rubric_by_round},
                      "final_total": (best["review"]["total"] if best and best["review"] else None),
                      "plan_made": bool(plan)}
    save_log()

    if best and a.send:
        rt = best["review"]["total"] if best["review"] else "n/a"
        cap = (f"{a.model} | {'plan+' if plan else ''}taste | rounds {len(log['rounds'])} | ${budget.spent:.2f} | "
               f"rubric {rt}/{taste.max_total} | render {log['summary']['final_render_secs']} s")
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
