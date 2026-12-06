# Vision step: one Groq vision call says what a photo shows, as strict JSON checked against a schema. It only describes the photo:
# the prompt forbids inventing prices, offers, claims or text, and nothing here adds any.
#   analyze(image_path) -> {"model", "image_sha256", "cached", "data": {...}, "notes": [...], "usage": {...}, "created_at"}
# or raises VisionError(code, message). The key is read from the environment variable GROQ_API_KEY when a call has to be made (a
# cached photo needs none); it only ever goes into the request's Authorization header, never into a message, a log or a file.
# Results are cached by the photo's SHA-256 (plus the model, the prompt version and the categories), so the same photo costs one
# call, ever. An invalid answer (not JSON, or not matching the schema) is asked again once; rate limits, timeouts and 5xx get a
# small backoff; nothing that failed is cached. The model's name and every limit are in config.json ("vision").
import base64
import hashlib
import io
import json
import math
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

from . import config as cfgmod

PROMPT_VERSION = 2      # bump when the prompt or the schema changes: cached answers of the old one are not reused (2: the photo is sent on a square canvas, see prepare_canvas)
QUALITY_ISSUES = ("blurry", "too_dark", "too_bright", "blown_highlights", "harsh_flash", "cluttered_background", "subject_cut_off",
                  "subject_too_small", "off_center", "tilted", "color_cast", "reflections", "people_or_hands", "text_or_watermark", "other")
BOX_MIN = 0.02          # the bounding box is at least this much of the photo in each direction
FOCAL_SLACK = 0.03      # the focal point may sit this far outside the box (fractions of the photo)


class VisionError(Exception):
    """Why the vision step could not answer. code: missing_key, image_unreadable, auth, rate_limited, timeout, network, unavailable,
    bad_request, too_large, invalid_output."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------------------------------- the schema

def schema(cfg):
    frac = {"type": "number", "minimum": 0, "maximum": 1}
    return {
        "type": "object", "additionalProperties": False,
        "required": ["is_food", "dish_name", "category", "main_colors", "focal_point", "bbox", "plating", "background",
                     "quality_issues", "confidence"],
        "properties": {
            "is_food": {"type": "boolean"},
            "dish_name": {"type": "string", "maxLength": 80},
            "category": {"type": "string", "enum": list(cfg["vision"]["categories"]) + ["unknown"]},
            "main_colors": {"type": "array", "minItems": 1, "maxItems": 5, "items": {"type": "string", "minLength": 1, "maxLength": 30}},
            "focal_point": {"type": "object", "additionalProperties": False, "required": ["x", "y"], "properties": {"x": frac, "y": frac}},
            "bbox": {"type": "object", "additionalProperties": False, "required": ["x0", "y0", "x1", "y1"],
                     "properties": {"x0": frac, "y0": frac, "x1": frac, "y1": frac}},
            "plating": {"type": "string", "maxLength": 300},
            "background": {"type": "string", "maxLength": 300},
            "quality_issues": {"type": "array", "maxItems": 8, "items": {"type": "string", "enum": list(QUALITY_ISSUES)}},
            "confidence": frac,
        },
    }


def validate(value, sch, path="$"):
    """The errors of a value against a schema (the JSON-Schema subset schema() uses: type, enum, required, properties,
    additionalProperties, items, min/max, minItems/maxItems, minLength/maxLength); an empty list means valid."""
    t = sch.get("type")
    errs = []
    if isinstance(t, list):                                # a nullable type: ["integer", "null"]
        if value is None:
            return [] if "null" in t and ("enum" not in sch or None in sch["enum"]) else ["%s: may not be null" % path]
        sch = dict(sch, type=[x for x in t if x != "null"][0])
        t = sch["type"]
    if t == "object":
        if not isinstance(value, dict):
            return ["%s: expected an object" % path]
        errs += ["%s.%s: missing" % (path, k) for k in sch.get("required", []) if k not in value]
        props = sch.get("properties", {})
        if sch.get("additionalProperties") is False:
            errs += ["%s.%s: not allowed" % (path, k) for k in value if k not in props]
        for k, s in props.items():
            if k in value:
                errs += validate(value[k], s, "%s.%s" % (path, k))
    elif t == "array":
        if not isinstance(value, list):
            return ["%s: expected a list" % path]
        if len(value) < sch.get("minItems", 0) or len(value) > sch.get("maxItems", 10 ** 9):
            errs.append("%s: needs %s to %s items, has %d" % (path, sch.get("minItems", 0), sch.get("maxItems", "any"), len(value)))
        for i, item in enumerate(value):
            errs += validate(item, sch["items"], "%s[%d]" % (path, i))
    elif t == "string":
        if not isinstance(value, str):
            return ["%s: expected a string" % path]
        if len(value) < sch.get("minLength", 0) or len(value) > sch.get("maxLength", 10 ** 9):
            errs.append("%s: length %d is outside %s..%s" % (path, len(value), sch.get("minLength", 0), sch.get("maxLength", "any")))
    elif t in ("number", "integer"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or (t == "integer" and value != int(value)):
            return ["%s: expected a %s" % (path, "whole number" if t == "integer" else "number")]
        if value < sch.get("minimum", -math.inf) or value > sch.get("maximum", math.inf):
            errs.append("%s: %s is outside %s..%s" % (path, value, sch.get("minimum"), sch.get("maximum")))
    elif t == "boolean":
        if not isinstance(value, bool):
            return ["%s: expected true or false" % path]
    if "enum" in sch and not errs and value not in sch["enum"]:
        errs.append("%s: %r is not one of %s" % (path, value, ", ".join(map(str, sch["enum"]))))
    return errs


def _geometry_errors(d):
    """What the schema cannot say: the box has an area and the focal point is on it."""
    b, f = d["bbox"], d["focal_point"]
    errs = []
    if b["x1"] - b["x0"] < BOX_MIN or b["y1"] - b["y0"] < BOX_MIN:
        errs.append("$.bbox: x1 must be bigger than x0 and y1 bigger than y0 (at least %s apart)" % BOX_MIN)
    elif not (b["x0"] - FOCAL_SLACK <= f["x"] <= b["x1"] + FOCAL_SLACK and b["y0"] - FOCAL_SLACK <= f["y"] <= b["y1"] + FOCAL_SLACK):
        errs.append("$.focal_point: must lie inside bbox")
    return errs


def _normalize(d, notes):
    """The two things that are safe to fix in code rather than ask again, each noted: a quality issue the list does not know becomes
    "other" (they are advisory, and the list is ours), and a photo that is not food has no style pack."""
    if isinstance(d.get("quality_issues"), list):
        fixed = []
        for q in d["quality_issues"]:
            if isinstance(q, str) and q not in QUALITY_ISSUES:
                notes.append("quality issue %r is not in the list, kept as 'other'" % q[:40])
                q = "other"
            if q not in fixed:
                fixed.append(q)
        d["quality_issues"] = fixed
    if d.get("is_food") is False and d.get("category") not in (None, "unknown"):
        notes.append("not food, so category %r was set to 'unknown'" % d["category"])
        d["category"] = "unknown"
    return d


# ---------------------------------------------------------------------------------------------------- the prompt

SYSTEM = ("You are the photo-analysis step of a tool that makes reels for restaurants and shops in Basra, Iraq. You only describe "
          "what is visible in the photo. You never invent or guess prices, offers, discounts, brand or restaurant names, ingredients "
          "you cannot see, health or quality claims, or any text. When something is unclear you say less and lower your confidence. "
          "You answer with one JSON object and nothing else.")


def user_prompt(cfg):
    cats = "\n".join('  - "%s": %s' % (k, v) for k, v in cfg["vision"]["categories"].items())
    return """Describe the photo. Answer with ONE JSON object with exactly these keys, and nothing else (no markdown, no comments):

{
  "is_food": true or false,
  "dish_name": "a short plain name of what the photo shows, in English, e.g. grilled chicken skewers; \\"\\" if it is not food or you cannot tell",
  "category": one of the strings below,
  "main_colors": ["1 to 5 plain colour names, the most dominant first"],
  "focal_point": {"x": 0.0 to 1.0, "y": 0.0 to 1.0},
  "bbox": {"x0": 0.0 to 1.0, "y0": 0.0 to 1.0, "x1": 0.0 to 1.0, "y1": 0.0 to 1.0},
  "plating": "how the subject is presented: plate, bowl, tray, arrangement, garnish you can see (max 300 characters)",
  "background": "what is behind and under the subject: surface, cloth, other objects (max 300 characters)",
  "quality_issues": [zero or more of: %s],
  "confidence": 0.0 to 1.0
}

category, for food:
%s
  - "unknown": food that fits none of these, or a photo that is not food

Rules:
- The image you see may be the photo centred on a square grey canvas: grey bars beside or above and below it are not part of the photo. Coordinates are fractions of the WHOLE image you see: x goes left to right, y goes top to bottom, (0, 0) is the top-left corner of the whole image and (1, 1) the bottom-right.
- bbox is the box around the whole main subject (x0, y0 the top-left corner, x1, y1 the bottom-right corner). focal_point is the one point where the eye should land, usually the middle of the main dish, and it lies inside bbox.
- If the photo is not food: is_food false, dish_name "", category "unknown"; still fill the rest for the main subject.
- quality_issues lists only real problems you can see in the photo; an empty list is fine.
- confidence is how sure you are about what the photo shows.
- Never write a price, an offer, a discount, a phone number, a name or any claim about the food that you cannot see.""" % (
        ", ".join(QUALITY_ISSUES), cats)


def build_messages(cfg, jpeg_b64):
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": [{"type": "text", "text": user_prompt(cfg)},
                                         {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + jpeg_b64}}]}]


# ---------------------------------------------------------------------------------------------------- the model's answer

def extract_json(text):
    """The JSON object in a model's reply (also inside a code fence, or after a thinking block or some words), or None."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1] if "{" in text else ""):
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        return data if isinstance(data, dict) else None
    return None


def parse_answer(text, cfg):
    """(data, notes, errors) from the model's reply text: the JSON object, normalized, and what is wrong with it (empty if nothing)."""
    data = extract_json(text)
    if data is None:
        return None, [], ["the answer is not a JSON object"]
    notes = []
    data = _normalize(data, notes)
    errs = validate(data, schema(cfg))
    if not errs:
        errs = _geometry_errors(data)
    return (None if errs else data), notes, errs


# ---------------------------------------------------------------------------------------------------- talking to Groq

def _urllib_transport(url, headers, body, timeout):
    """POST; returns (status, headers (lower-case names), body bytes). An HTTP error status is a return, not an exception."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
        except Exception:
            raw = b""
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, raw


class Groq:
    """Chat completions with a small backoff: 429, 5xx, timeouts and dropped connections are tried again (up to max_attempts, the
    waits from backoff_s, or the server's Retry-After when it is short enough); everything else fails at once."""

    def __init__(self, cfg, transport=None, sleep=time.sleep, section="vision"):
        self.v = cfg[section]                              # the vision step's limits, or another step's (the director's)
        self.transport = transport or _urllib_transport
        self.sleep = sleep

    def _key(self):
        key = os.environ.get("GROQ_API_KEY", "").strip()
        if not key:
            raise VisionError("missing_key", "GROQ_API_KEY is not set. Set it as an environment variable (it is only ever read from "
                                             "the environment) and run again.")
        return key

    @staticmethod
    def _api_message(raw, key):
        try:
            text = json.loads(raw)["error"]["message"]
        except Exception:
            text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        return text.replace(key, "[key]").strip()[:300]

    def chat(self, payload):
        key = self._key()
        body = json.dumps(payload).encode("utf-8")
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "reel-studio-v2/0.1"}
        v = self.v
        error = None
        for n in range(1, v["max_attempts"] + 1):
            wait = v["backoff_s"][min(n - 1, len(v["backoff_s"]) - 1)]
            try:
                status, rh, raw = self.transport(v["endpoint"], headers, body, v["timeout_s"])
            except (socket.timeout, TimeoutError):
                error = VisionError("timeout", "Groq did not answer within %s s." % v["timeout_s"])
            except urllib.error.URLError as e:
                if isinstance(e.reason, (socket.timeout, TimeoutError)):
                    error = VisionError("timeout", "Groq did not answer within %s s." % v["timeout_s"])
                else:
                    error = VisionError("network", "Could not reach Groq (%s)." % str(e.reason).replace(key, "[key]")[:120])
            except OSError as e:
                error = VisionError("network", "Could not reach Groq (%s)." % str(e).replace(key, "[key]")[:120])
            else:
                if status == 200:
                    try:
                        return json.loads(raw)
                    except ValueError:
                        error = VisionError("unavailable", "Groq sent a reply that is not JSON.")
                elif status == 429:
                    try:
                        after = float(rh.get("retry-after", ""))
                    except ValueError:
                        after = None
                    if after is not None and after > v["retry_after_cap_s"]:
                        raise VisionError("rate_limited", "Groq's rate limit is reached; it asks to wait %d s. Try again later." % after)
                    if after is not None:
                        wait = max(wait, after)
                    error = VisionError("rate_limited", "Groq's rate limit is reached (HTTP 429).")
                elif status >= 500:
                    error = VisionError("unavailable", "Groq had a server problem (HTTP %d)." % status)
                elif status in (401, 403):
                    raise VisionError("auth", "Groq did not accept the API key (HTTP %d). Check GROQ_API_KEY." % status)
                elif status == 413:
                    raise VisionError("too_large", "Groq says the request is too large (HTTP 413).")
                else:
                    raise VisionError("bad_request", "Groq refused the request (HTTP %d): %s" % (status, self._api_message(raw, key)))
            if n < v["max_attempts"]:
                self.sleep(wait)
        raise error


# ---------------------------------------------------------------------------------------------------- the photo and the cache

def prepare_image(raw, v):
    """The photo as the model gets it: upright, at most max_image_side on its long side, a JPEG, base64, on a square canvas (prepare_canvas)."""
    return prepare_canvas(raw, v)[0]


def prepare_canvas(raw, v):
    """(base64 JPEG, mapping): the photo upright, at most max_image_side on its long side, centred on a square grey canvas when it is not square.
    Asked for fractions of a tall photo, the model answered with its x divided by the photo's HEIGHT (a plate that fills 9 to 97 percent of the
    width came back as 5 to 55; measured on four pictures, the same with the picture's size and the rule written into the prompt), so every crop
    the director made was anchored to the left. On a square canvas a fraction of the image means the same on both axes, and `unsquare` maps the
    answer back to fractions of the photo. mapping: {"w", "h", "side", "ox", "oy"} of the photo as sent."""
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
        im.load()
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, im)
        im = im.convert("RGB")
    except Exception:
        raise VisionError("image_unreadable", "The photo could not be opened, so it was not sent.")
    side = v["max_image_side"]
    im.thumbnail((side, side), Image.LANCZOS)
    w, h = im.size
    s = max(w, h)
    mapping = {"w": w, "h": h, "side": s, "ox": (s - w) // 2, "oy": (s - h) // 2}
    if w != h:
        canvas = Image.new("RGB", (s, s), (128, 128, 128))
        canvas.paste(im, (mapping["ox"], mapping["oy"]))
        im = canvas
    out = io.BytesIO()
    im.save(out, "JPEG", quality=v["jpeg_quality"])
    return base64.b64encode(out.getvalue()).decode("ascii"), mapping


def unsquare_point(x, y, m):
    """A point as fractions of the square canvas -> fractions of the photo on it, kept inside the photo."""
    return (min(1.0, max(0.0, (x * m["side"] - m["ox"]) / m["w"])), min(1.0, max(0.0, (y * m["side"] - m["oy"]) / m["h"])))


def unsquare(data, m):
    """The model's answer with its box and focal point mapped from the square canvas back to fractions of the photo (identity for a square photo)."""
    if m["w"] == m["h"]:
        return data
    b, f = data["bbox"], data["focal_point"]
    x0, y0 = unsquare_point(b["x0"], b["y0"], m)
    x1, y1 = unsquare_point(b["x1"], b["y1"], m)
    if x1 - x0 < BOX_MIN:
        x0, x1 = (max(0.0, x1 - BOX_MIN), x1) if x1 - BOX_MIN >= 0 else (x0, min(1.0, x0 + BOX_MIN))
    if y1 - y0 < BOX_MIN:
        y0, y1 = (max(0.0, y1 - BOX_MIN), y1) if y1 - BOX_MIN >= 0 else (y0, min(1.0, y0 + BOX_MIN))
    fx, fy = unsquare_point(f["x"], f["y"], m)
    return dict(data, bbox={"x0": round(x0, 4), "y0": round(y0, 4), "x1": round(x1, 4), "y1": round(y1, 4)},
                focal_point={"x": round(min(max(fx, x0), x1), 4), "y": round(min(max(fy, y0), y1), 4)})


def _variant(cfg):
    v = cfg["vision"]
    blob = json.dumps([v["model"], PROMPT_VERSION, v["categories"], v.get("request_extra", {})], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:10]


def cache_dir(cfg):
    d = Path(os.environ.get("STUDIO_CACHE_DIR") or cfg["vision"]["cache_dir"])
    return d if d.is_absolute() else cfgmod.SERVICE_DIR / d


def _cache_get(path, image_hash, cfg):
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        if entry.get("image_sha256") == image_hash and not validate(entry["data"], schema(cfg)):
            return entry
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _cache_put(path, entry):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------------------------------- the step

def analyze(image_path, cfg=None, *, transport=None, sleep=time.sleep, use_cache=True):
    cfg = cfg or cfgmod.load()
    v = cfg["vision"]
    try:
        raw = Path(image_path).read_bytes()
    except OSError:
        raise VisionError("image_unreadable", "The photo file could not be read, so it was not sent.")
    image_hash = hashlib.sha256(raw).hexdigest()
    cpath = cache_dir(cfg) / ("%s-%s.json" % (image_hash, _variant(cfg)))
    if use_cache:
        hit = _cache_get(cpath, image_hash, cfg)
        if hit:
            return dict(hit, cached=True)

    jpeg_b64, mapping = prepare_canvas(raw, v)
    messages = build_messages(cfg, jpeg_b64)
    client = Groq(cfg, transport=transport, sleep=sleep)
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}
    data = notes = None
    errs = []
    for attempt in (1, 2):
        payload = {"model": v["model"], "messages": messages, "temperature": v["temperature"], "max_tokens": v["max_tokens"],
                   "response_format": {"type": "json_object"}, **v.get("request_extra", {})}
        resp = client.chat(payload)
        usage["calls"] += 1
        for k in ("prompt_tokens", "completion_tokens"):
            usage[k] += int((resp.get("usage") or {}).get(k) or 0)
        try:
            text = resp["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            text = ""
        data, notes, errs = parse_answer(text, cfg)
        if not errs:
            break
        if attempt == 1:       # ask once more, telling the model what was wrong
            messages = messages + [{"role": "assistant", "content": text[:3000] or "(empty)"},
                                   {"role": "user", "content": "That answer is not valid: %s. Answer again with only the corrected JSON object." % "; ".join(errs[:6])}]
    if errs:
        raise VisionError("invalid_output", "The vision model did not return valid JSON twice in a row (%s)." % "; ".join(errs[:3]))
    data = unsquare(data, mapping)

    entry = {"model": v["model"], "image_sha256": image_hash, "cached": False, "data": data, "notes": notes, "usage": usage,
             "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        _cache_put(cpath, entry)
    except OSError:
        pass                   # an unwritable cache costs a repeated call, not the answer
    return entry
