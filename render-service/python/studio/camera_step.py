# Camera step: one Groq vision call LOOKS at a photo and plans the camera the way an operator would by hand: the spots worth a close look (the hero piece, the texture,
# the garnish, the rim) and an ordered list of camera moves between them (push in, pull back, pan, rise, fall). The director turns each move into the keyframes of a
# shot (director/camera.py); this step only says where and in what order, in the photo's own fractions, and never writes text, prices or claims.
#   analyze(image_path) -> {"model", "image_sha256", "cached", "data": {"spots": [...], "moves": [...]}, "usage", "created_at"}  or raises vision_step.VisionError
# Same client, key, backoff and image preparation as the vision step (the photo goes on a square canvas and the answer is mapped back: see vision_step.prepare_canvas);
# cached by the photo's SHA-256, the model and the prompt version; an answer that is not valid is asked again once, telling the model what was wrong.
import hashlib
import json
import time
from pathlib import Path

from . import config as cfgmod
from . import vision_step as VS

PROMPT_VERSION = 2          # 2: the playbook is in the prompt (and its version in the cache key)
KINDS = ("push_in", "pull_back", "pan_left", "pan_right", "rise", "fall")
SPOTS = (2, 8)            # how many spots the answer may name
MOVES = (3, 10)           # how many moves
BAR_SLACK = 0.03          # a spot may sit this far into the grey bars of the canvas before it counts as outside the photo

SYSTEM = ("You are the camera operator of a tool that makes short vertical reels for restaurants from ONE food photo: you look at the photo and plan how a camera "
          "would move over it. You only describe what is visible. You never write prices, offers, names, claims or any text. You answer with one JSON object and nothing else.")


def user_prompt(playbook=None):
    brief = ("\n\nThe playbook below is the brief for the whole video. Follow its advice on the camera and on what is worth a close look (one ingredient or texture per detail shot) and never plan a move it forbids:\n"
             + playbook["text"]) if playbook and playbook.get("text") else ""
    return """Look at the photo and plan the camera. Answer with ONE JSON object with exactly these keys, and nothing else (no markdown, no comments):

{
  "spots": [ {"what": "plain words for what is there, e.g. the browned skin of the roasted chicken", "x": 0.0 to 1.0, "y": 0.0 to 1.0}, ... 3 to 6 spots ],
  "moves": [ {"kind": one of "push_in", "pull_back", "pan_left", "pan_right", "rise", "fall", "spot": the number of the spot it is about, the first spot is 0}, ... 4 to 8 moves ]
}

Rules:
- The image you see may be the photo centred on a square grey canvas: grey bars are not part of the photo. x and y are fractions of the WHOLE image you see: x left to right, y top to bottom, (0, 0) the top-left corner.
- A spot is the middle of a part of the food worth a close look: the hero piece, a texture, a garnish, the edge of the dish. Put spots on the food itself, never on the table, and spread them so that moving between them is a real movement.
- A move is one camera shot of a few seconds about one spot: push_in goes closer to it, pull_back goes away from it to show more, pan_left and pan_right slide across it, rise goes up over it, fall goes down over it.
- Plan them as a story an operator would shoot by hand: start with a push_in toward the hero piece, pan across the texture, pull_back to show the whole dish, rise or fall to travel from one part to another. Never the same kind twice in a row, and every move about a different spot than the one before when you can.
- Never write a price, an offer, a name or any claim about the food that you cannot see.
- In "what", name the spot as plainly as you can in a few English words (the ingredient, the texture or the part of the dish), because a short label for the screen is written from it.""" + brief


def _bad(msg):
    return None, [msg]


def parse(text, mapping):
    """(data, errors) from the model's reply: spots mapped from the square canvas to fractions of the photo, moves checked against them."""
    d = VS.extract_json(text)
    if d is None:
        return _bad("the answer is not a JSON object")
    spots, moves = d.get("spots"), d.get("moves")
    if not isinstance(spots, list) or not SPOTS[0] <= len(spots) <= SPOTS[1]:
        return _bad("spots: a list of %d to %d spots" % SPOTS)
    if not isinstance(moves, list) or not MOVES[0] <= len(moves) <= MOVES[1]:
        return _bad("moves: a list of %d to %d moves" % MOVES)
    out_spots, errs = [], []
    s, w, h, ox, oy = mapping["side"], mapping["w"], mapping["h"], mapping["ox"], mapping["oy"]
    for i, sp in enumerate(spots):
        ok = (isinstance(sp, dict) and isinstance(sp.get("what"), str) and sp["what"].strip() and len(sp["what"]) <= 120
              and all(isinstance(sp.get(k), (int, float)) and not isinstance(sp.get(k), bool) and 0 <= sp[k] <= 1 for k in ("x", "y")))
        if not ok:
            errs.append("spots[%d]: {\"what\": words, \"x\": 0 to 1, \"y\": 0 to 1}" % i)
            continue
        px, py = sp["x"] * s - ox, sp["y"] * s - oy                  # in the photo's pixels as sent
        if px < -BAR_SLACK * s or px > w + BAR_SLACK * s or py < -BAR_SLACK * s or py > h + BAR_SLACK * s:
            errs.append("spots[%d]: (%.2f, %.2f) is in the grey bar, not on the photo" % (i, sp["x"], sp["y"]))
            continue
        x, y = VS.unsquare_point(sp["x"], sp["y"], mapping)
        out_spots.append({"what": sp["what"].strip()[:120], "x": round(x, 4), "y": round(y, 4)})
    out_moves = []
    for i, m in enumerate(moves):
        if not (isinstance(m, dict) and m.get("kind") in KINDS and isinstance(m.get("spot"), int) and not isinstance(m.get("spot"), bool) and 0 <= m["spot"] < len(spots)):
            errs.append("moves[%d]: {\"kind\": %s, \"spot\": a spot number from 0 to %d}" % (i, " | ".join(KINDS), len(spots) - 1))
            continue
        out_moves.append({"kind": m["kind"], "spot": m["spot"]})
    if errs:
        return None, errs
    return {"spots": out_spots, "moves": out_moves}, []


def _variant(cfg, playbook=None):
    return hashlib.sha256(json.dumps([cfg["vision"]["model"], PROMPT_VERSION, VS.PROMPT_VERSION, (playbook or {}).get("version")], sort_keys=True).encode()).hexdigest()[:10]


def analyze(image_path, cfg=None, *, transport=None, sleep=time.sleep, use_cache=True, playbook=None):
    cfg = cfg or cfgmod.load()
    v = cfg["vision"]
    try:
        raw = Path(image_path).read_bytes()
    except OSError:
        raise VS.VisionError("image_unreadable", "The photo file could not be read, so it was not sent.")
    image_hash = hashlib.sha256(raw).hexdigest()
    cpath = VS.cache_dir(cfg) / ("camera-%s-%s.json" % (image_hash, _variant(cfg, playbook)))
    if use_cache:
        try:
            entry = json.loads(cpath.read_text(encoding="utf-8"))
            if entry.get("image_sha256") == image_hash and entry.get("data", {}).get("spots") and entry.get("data", {}).get("moves"):
                return dict(entry, cached=True)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    b64, mapping = VS.prepare_canvas(raw, v)
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": [{"type": "text", "text": user_prompt(playbook)}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}}]}]
    client = VS.Groq(cfg, transport=transport, sleep=sleep)
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}
    data, errs = None, []
    for attempt in (1, 2):
        resp = client.chat({"model": v["model"], "messages": messages, "temperature": v["temperature"], "max_tokens": v["max_tokens"],
                            "response_format": {"type": "json_object"}, **v.get("request_extra", {})})
        usage["calls"] += 1
        for k in ("prompt_tokens", "completion_tokens"):
            usage[k] += int((resp.get("usage") or {}).get(k) or 0)
        try:
            text = resp["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            text = ""
        data, errs = parse(text, mapping)
        if not errs:
            break
        if attempt == 1:
            messages = messages + [{"role": "assistant", "content": text[:3000] or "(empty)"},
                                   {"role": "user", "content": "That answer is not valid: %s. Answer again with only the corrected JSON object." % "; ".join(errs[:6])}]
    if errs:
        raise VS.VisionError("invalid_output", "The camera plan was not valid twice in a row (%s)." % "; ".join(errs[:3]))
    entry = {"model": v["model"], "image_sha256": image_hash, "cached": False, "data": data, "usage": usage, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        cpath.parent.mkdir(parents=True, exist_ok=True)
        tmp = cpath.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(cpath)
    except OSError:
        pass
    return entry
