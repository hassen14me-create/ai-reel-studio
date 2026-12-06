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


def chat_once(model, messages, max_tokens, timeout=300):
    """One streamed chat call. Returns dict(text, usage, finish, secs, id). Raises ApiError."""
    body = {"model": model, "messages": messages, "max_tokens": int(max_tokens), "stream": True,
            "usage": {"include": True}}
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


def call_model(budget, label, model, messages, rates, model_max_out, retries=3):
    """A chat call that keeps the run under the cap. `rates` = {"in", "out"} USD per token: the highest rate seen so far
    for this model (list prices can be a lot lower than what the routed provider charges), updated after every call."""
    price_in, price_out = rates["in"], rates["out"]
    est_in = (len(json.dumps([m if isinstance(m["content"], str) else
                              [p for p in m["content"] if p.get("type") == "text"] for m in messages])) / 2.6
              + 1500 * sum(1 for m in messages if not isinstance(m["content"], str)
                           for p in m["content"] if p.get("type") == "image_url"))
    last = None
    for attempt in range(1, retries + 1):
        price_in, price_out = rates["in"], rates["out"]
        room = (budget.left * 0.985 - est_in * price_in) / max(price_out, 1e-12)
        max_tokens = int(min(MAX_OUT_TOKENS, model_max_out or MAX_OUT_TOKENS, room))
        if max_tokens < MIN_OUT_TOKENS and "critique" not in label and "describe" not in label:
            raise ApiError("cap", status="cap")
        if max_tokens < 600:
            raise ApiError("cap", status="cap")
        try:
            res = chat_once(model, messages, max_tokens)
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


def contact_sheet(mp4, dur, out_jpg, n=6):
    """n frames spread over the video, 3 per row, each labelled with its time."""
    fr = [0.04, 0.20, 0.38, 0.56, 0.74, 0.96][:n]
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


def first_prompt(photo_text=None):
    """The user message of round 1 as a list of text parts (images are appended by the caller)."""
    recipe = (HERE / "RECIPE.md").read_text(encoding="utf-8")
    reel = (HERE / "reel.py").read_text(encoding="utf-8")
    music = (HERE / "music.py").read_text(encoding="utf-8")
    example_job = json.dumps(job_dict(Path("<this run's folder>")), ensure_ascii=False, indent=1)
    photos_block = PHOTO_FACTS
    if photo_text:
        photos_block += ("\n\nThe photos themselves are not attached (you cannot take images). A vision model described them:\n"
                         + photo_text.strip())
    else:
        photos_block += "\n\nThe three photos are attached to this message, in the order top, scene, side."
    return f"""# Task
Make a {DUR:.0f} s, 9:16 promo reel for one dish of an Iraqi restaurant, from the three photos described below. Write FRESH render code for this dish and decide the look, the motion, the pacing, the on-screen text and the music yourself, following RECIPE.md (below).
The example code (reel.py, music.py, below) made a reel for this same dish earlier. Use it to learn what works on this machine (the skia speed trick, Arabic text shaping, piping frames to ffmpeg, synthesizing music) and re-use its helper techniques if you like, but do NOT copy its design, timeline, wording or tune: choose your own, and make the result at least as good.

Dish: «{DISH_AR}» ({DISH_EN})
Shop: «{SHOP_AR}»
Audience: Iraqi Arabic speakers on Instagram and TikTok. All on-screen text is Arabic (Iraqi dialect is fine, for example «اطلب هسه» = order now). The shop name must appear and the video must end on a clear call to action.

# The photos
{photos_block}

# How your script is run
`python render.py --job job.json`, in an empty folder, with the interpreter that has numpy, Pillow and skia-python. job.json looks like this:
{example_job}
- Read the photos and fonts from the paths in job.json; write the final video to job["out"]. Put temporary files in the current folder only.
- Output: H.264 yuv420p, 1080x1920, 30 fps, {DUR:.0f} s (+-0.5), with a stereo AAC audio track. The music and sound effects are synthesized inside the script (numpy); no downloads, no external audio files.
- Allowed: Python 3.12 standard library, numpy 2.4, Pillow 12.3, skia-python 144 (Windows, CPU only), and `ffmpeg` / `ffprobe` on PATH. Nothing else is installed (no scipy, cv2, moviepy, no network).
- Time: the harness kills the script after {RENDER_TIMEOUT // 60} minutes; aim for under 5. Print a progress line now and then.
- Arabic text must be shaped right to left with skia's paragraph layout (see reel.py); fonts in fonts_dir: {", ".join(sorted(os.listdir(FONTS_DIR)))}.
- The video is checked automatically (size, codec, duration, audio present and not silent) and then six frames of it are reviewed by a vision model, so what you draw must really be visible in stills: no black or empty frames, no clipped or overlapping text, dish never hidden.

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


def error_prompt(problem, tail, kind):
    return f"""Your render.py did not give a valid video.
Problem: {problem}
Last output of the run ({kind}):
```
{tail}
```
Fix the root cause, and anything else you can see that would fail the same way. Reply in the same format: at most 5 lines about what you changed, then the COMPLETE corrected file in one ```python block."""


def critique_prompt(secs, times, critique):
    ts = ", ".join(f"{t:.1f}" for t in times)
    return f"""render.py ran fine ({secs:.0f} s) and gave a valid video. A reviewer looked at a contact sheet of six frames of it (taken at t = {ts} s) and wrote:
<critique>
{critique.strip()}
</critique>
Fix what is wrong in the critique and improve the reel. Keep what works and keep the video contract (same job.json, same output spec). Reply in the same format: at most 5 lines about what you changed, then the COMPLETE file in one ```python block."""


CRITIC = f"""You are a strict art director for food reels on Instagram and TikTok in the Arab world. The image is a contact sheet of 6 frames (times labelled) from a {DUR:.0f} s, 9:16 promo reel for the dish «{DISH_AR}» ({DISH_EN}) of the shop «{SHOP_AR}», made by a script. Judge only what you can see. Check: is the Arabic text correct (letters joined, right to left, spelled right), fully inside the frame, legible, not covering the dish; is the dish visible, appetizing and not cut off or distorted; any black, empty, broken or glitchy frame; composition and safe areas; does the sequence show variety and progression, or the same shot again and again; colour and finish; does it end on the shop name and a call to action. Answer in under 350 words: (1) a two-line verdict and a score out of 10; (2) up to 6 numbered problems, each with the time stamp and a concrete fix a programmer can apply (sizes, positions, colours, timing)."""

DESCRIBE = ("Three photos of one dish for a restaurant promo video, in this order: 1) top (top-down view), 2) scene "
            "(slanted hero view), 3) side (lower side view). For each photo say: what is on the tray and how it is "
            "arranged, the camera angle, the main colours, where the tray sits in the frame (centre as a fraction of "
            "width and height, diameter as a fraction of width), what the background is, and where there is empty "
            "space for text. Max 250 words in total, no fluff.")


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


# ----------------------------------------------------------------------------- the loop
def main():
    global KEY
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="exact OpenRouter model id")
    ap.add_argument("--out", required=True, help="folder for this run")
    ap.add_argument("--cap", type=float, default=CAP_USD)
    ap.add_argument("--rounds", type=int, default=MAX_ROUNDS)
    ap.add_argument("--send", action="store_true", help="send final.mp4 to Telegram with the one-off token script")
    ap.add_argument("--dry-prompt", action="store_true", help="write the first prompt to the out folder and stop (no API call)")
    ap.add_argument("--fake-code", help="plumbing test: use this file as the model's first answer (no code-model call)")
    a = ap.parse_args()

    KEY = load_key()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    budget = Budget(a.cap)
    log = {"model": a.model, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "cap_usd": a.cap, "max_rounds": a.rounds,
           "critic_model": VISION_MODEL, "rounds": [], "stop_reason": None, "final_video": None}

    def save_log():
        log["total_usd"] = round(budget.spent, 5)
        log["cost_items"] = budget.items
        (out / "log.json").write_text(scrub(json.dumps(log, ensure_ascii=False, indent=1)), encoding="utf-8")
        lines = [f"# {a.model}", "", f"- started {log['started']}, cap ${a.cap:.2f}, total ${budget.spent:.4f}",
                 f"- final video: {log.get('final_video')}  (stop: {log.get('stop_reason')})", "",
                 "| round | kind | in tok | out tok (reasoning) | model $ | model s | render s | result | critic $ |",
                 "|---|---|---|---|---|---|---|---|---|"]
        for r in log["rounds"]:
            u = r.get("usage", {})
            lines.append(f"| {r['round']} | {r['kind']} | {u.get('prompt_tokens', '')} | {u.get('completion_tokens', '')} "
                         f"({u.get('reasoning_tokens', '')}) | {r.get('model_usd', '')} | {r.get('model_secs', '')} | "
                         f"{r.get('render_secs', '')} | {r.get('result', '')} | {r.get('critic_usd', '')} |")
        if log.get("describe_usd") is not None:
            lines.append(f"\nPhoto description (text-only model): ${log['describe_usd']}")
        (out / "log.md").write_text(scrub("\n".join(lines)) + "\n", encoding="utf-8")

    # --- the model must be listed
    try:
        models = http_json("GET", "/models", timeout=60)["data"]
    except Exception as e:
        say("cannot fetch the model list:", e)
        sys.exit(2)
    info = next((m for m in models if m["id"] == a.model), None)
    if not info:
        near = [m["id"] for m in models if a.model.split("/")[-1].split("-")[0] in m["id"]][:8]
        log["stop_reason"] = "model id not listed on OpenRouter"
        log["similar_ids"] = near
        save_log()
        say(f"MODEL NOT LISTED: {a.model}. Similar: {near}")
        sys.exit(2)
    vision = "image" in (info.get("architecture", {}).get("input_modalities") or [])
    price_in, price_out = float(info["pricing"]["prompt"]), float(info["pricing"]["completion"])
    model_max_out = (info.get("top_provider") or {}).get("max_completion_tokens")
    log.update(vision=vision, price_in_per_mtok=price_in * 1e6, price_out_per_mtok=price_out * 1e6)
    cinfo = next((m for m in models if m["id"] == VISION_MODEL), None)
    if not cinfo:
        say(f"critic model {VISION_MODEL} is not listed")
        sys.exit(2)
    c_in, c_out = float(cinfo["pricing"]["prompt"]), float(cinfo["pricing"]["completion"])
    rates_code = {"in": price_in * 1.5, "out": price_out * 1.5}
    rates_crit = {"in": c_in * 1.5, "out": c_out * 1.5}

    # --- the interpreter that runs the generated code must have the libraries
    r = run([RENDER_PY, "-c", "import numpy, PIL, skia"])
    if r.returncode:
        say("the render interpreter lacks numpy/Pillow/skia-python:", RENDER_PY)
        sys.exit(2)

    # --- the photos for the model: images if it can see, else a one-time text description
    photo_text, image_parts = None, []
    if vision:
        image_parts = [img_part(PHOTOS[k]) for k in ("top", "scene", "side")]
    elif not a.dry_prompt:
        say(f"{a.model} takes no images: describing the photos once with {VISION_MODEL}")
        msg = [{"role": "user", "content": [{"type": "text", "text": DESCRIBE}] +
                [img_part(PHOTOS[k]) for k in ("top", "scene", "side")]}]
        try:
            res = call_model(budget, "describe photos", VISION_MODEL, msg, rates_crit, 4000)
            photo_text = res["text"]
            log["describe_usd"] = round(res["cost"], 6)
            (out / "photo-description.md").write_text(photo_text, encoding="utf-8")
        except ApiError as e:
            photo_text = "(the photo description failed: " + str(e)[:200] + "; rely on the measured facts above)"
            log["describe_error"] = str(e)[:300]
    elif a.dry_prompt:
        photo_text = "(description would be written by the vision model here)"

    user_text = first_prompt(photo_text)
    user_msg = {"role": "user", "content": [{"type": "text", "text": user_text}] + image_parts}
    base = [{"role": "system", "content": SYSTEM}, user_msg]
    if a.dry_prompt:
        (out / "prompt-preview.md").write_text(user_text, encoding="utf-8")
        say(f"prompt: {len(user_text)} chars (about {len(user_text) // 3} tokens), vision={vision}, "
            f"price in/out per Mtok = {price_in * 1e6:.3f}/{price_out * 1e6:.3f}, max out {model_max_out}")
        return

    code, prev_assistant, feedback, kind = None, None, None, "first"
    last_ok = None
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
            feedback = error_prompt(problem, "(nothing was run)", "no script")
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
            feedback = error_prompt(bad, "(the script was not run)", "static check")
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
        sheet_frames, times = None, None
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
            feedback = error_prompt(problem, rr["tail"][-4000:] or "(no output)", "stdout+stderr, last lines")
            save_log()
            continue

        # a valid video: keep it
        rec["result"] = "ok"
        last_ok = (rnd, mp4)
        log["final_video"] = f"round-{rnd}/reel.mp4"
        say(f"  valid video: {rec['video'].get('duration'):.1f} s, {rec['video']['bytes'] / 1e6:.1f} MB")
        if rnd >= a.rounds:
            log["stop_reason"] = "max rounds reached"
            save_log()
            break
        if budget.spent >= a.cap:
            log["stop_reason"] = f"cost cap reached (${budget.spent:.4f} >= ${a.cap:.2f})"
            save_log()
            break

        # 4. critique of the contact sheet by the vision model, back to the code model
        try:
            cres = call_model(budget, f"round {rnd} critique", VISION_MODEL,
                              [{"role": "user", "content": [{"type": "text", "text": CRITIC}, jpeg_part(sheet)]}],
                              rates_crit, 2500)
        except ApiError as e:
            log["stop_reason"] = f"critique failed ({e}); stopped with the last good video"
            save_log()
            break
        rec["critic_usd"] = round(cres["cost"], 5)
        rec["critic_usage_raw"] = cres["usage"]
        critique = cres["text"].strip()
        (rdir / "critique.md").write_text(scrub(critique), encoding="utf-8")
        say(f"  critique ${cres['cost']:.4f}: {critique[:120].replace(chr(10), ' ')}...")
        kind = "critique-fix"
        prev_assistant = "```python\n" + code + "```"
        feedback = critique_prompt(rr["secs"], times, critique)
        save_log()
    else:
        log["stop_reason"] = log["stop_reason"] or "max rounds reached"
    if not log["stop_reason"]:
        log["stop_reason"] = "max rounds reached"

    # --- the result
    if last_ok:
        final = out / "final.mp4"
        shutil.copyfile(last_ok[1], final)
        if final.stat().st_size > 48_000_000:           # Telegram's bot limit is 50 MB
            tmp = out / "_small.mp4"
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(final), "-c:v", "libx264", "-crf", "26", "-preset", "medium",
                 "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(tmp)], timeout=600)
            if tmp.exists() and tmp.stat().st_size < final.stat().st_size:
                tmp.replace(final)
                log["reencoded_for_telegram"] = True
        log["final_round"] = last_ok[0]
    else:
        log["final_video"] = None
    ok_rounds = [r for r in log["rounds"] if r.get("result") == "ok"]
    log["summary"] = {"rounds_used": len(log["rounds"]), "total_usd": round(budget.spent, 4),
                      "render_secs_per_round": [r.get("render_secs") for r in log["rounds"]],
                      "final_render_secs": (next((r.get("render_secs") for r in log["rounds"]
                                                  if last_ok and r["round"] == last_ok[0]), None)),
                      "valid_videos": len(ok_rounds), "has_final": bool(last_ok)}
    save_log()

    if last_ok and a.send:
        cap = (f"{a.model} | rounds {len(log['rounds'])} | ${budget.spent:.2f} | "
               f"render {log['summary']['final_render_secs']} s")
        r = run(["node", str(SEND_SCRIPT), str(out / "final.mp4"), cap], timeout=300)
        log["telegram"] = scrub((r.stdout + r.stderr).strip())[-300:]
        say("telegram:", log["telegram"])
        save_log()
    say("DONE", json.dumps({"model": a.model, **log["summary"], "stop": log["stop_reason"],
                            "final": log["final_video"]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
