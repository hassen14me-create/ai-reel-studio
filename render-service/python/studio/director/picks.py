# --picks ai: before planning, a Groq text model chooses a video kind and its looks from the catalogue (storyboard/styles/food/catalogue.json). It is
# told the catalogue's ids with their conditions, what the vision step saw in the photos, and the SHAPE of the owner's text (how many headline words,
# which slots were typed), never the strings. Code checks every id against the catalogue; anything outside it, an unusable answer or a failed call
# falls back to the code's own choices, and says so. The reason and the fallback are for the operator only. The pick holds ids, no text: nothing it
# returns reaches the screen, and with --picks code (the default) none of this runs and no video changes.
import copy
import hashlib
import json
import logging
import os
import time

from storyboard import catalogue as CAT
from storyboard.stage import variants
from storyboard.timeline import INFO_SLOTS, base_version

from .. import vision_step as VS
from . import geometry, llm

log = logging.getLogger("studio.director")
REASON_CHARS = 200
SYSTEM = ("You choose which kind of short vertical food video to make for a restaurant, and its looks, from the catalogue you are given. Each id comes with the "
          "dish types, view angles and moods it fits: go by what the photos show. You never write, translate or suggest any text that appears on screen; you are "
          "not told the owner's words, only their shape. Return one JSON object that follows the schema. `reason` is one short line in Arabic for the studio's "
          "operator, saying why; nobody else sees it and it never appears in the video.")


def has_slots(text):
    """Which optional slots the owner typed, from the placed text (names only)."""
    out = {k for k, v in (("price", text["price"]), ("offer", text["ribbon"]), ("tagline", text["sub"] or text["summary"])) if v}
    return out | {x["slot"] for x in text["info"]}


def context(cfg, pack, look, n_photos, text, locked_style, avoid=()):
    return {"pack": pack, "look": look, "n_photos": n_photos, "has": sorted(has_slots(text)), "locked_style": locked_style, "hook_styles": list(text["hook_styles"]),
            "max_backgrounds": min(cfg["director"]["cutout"]["backgrounds"], len(variants(pack))), "avoid_backgrounds": sorted(avoid)}


def request(cat, ctx, items, text, length):
    """(facts, schema): what the model is told, and the schema it answers in. No owner string is in either."""
    kinds = CAT.kinds_for(cat, ctx["n_photos"], ctx["has"], ctx["locked_style"])
    menu = {}
    for k in kinds:
        K = cat["kinds"][k]
        menu[k] = {"about": K["about"], "videos": K["videos"], "shot_beats": K["pacing"]["shot_beats"][ctx["pack"]], "looks": CAT.allowed(cat, k, ctx["pack"], ctx["look"], ctx["avoid_backgrounds"])}
    photos = []
    for it in items:
        v = geometry.vision_data(it)
        photos.append({"shows": v.get("dish_name"), "colours": v.get("main_colors"), "plating": v.get("plating"), "background": v.get("background"),
                       "quality_issues": v.get("quality_issues")})
    all_ = {lk: sorted({x for k in kinds for x in menu[k]["looks"][lk]}) for lk in CAT.LOOK_KINDS}
    shape = {"headline_words": len(text["words"]), "hook_styles_that_fit": list(text["hook_styles"]), "typed_slots": ctx["has"], "info_lines": sum(1 for s in ctx["has"] if s in INFO_SLOTS)}
    facts = {"catalogue_version": cat["version"], "pack": ctx["pack"], "look": ctx["look"], "seconds": length, "photos": photos, "text_shape": shape, "kinds": menu,
             "rules": ["choose a kind from `kinds`, and looks from that kind's own `looks`; an id from another kind is refused",
                       "hook must also be one of text_shape.hook_styles_that_fit",
                       ("moves: at least 2 of the kind's moves; backgrounds: 1 to %d of the kind's backgrounds" % ctx["max_backgrounds"]) if ctx["look"] == "cutout"
                       else "this is a photo look: moves and backgrounds are empty lists"]}
    nothing = {"type": "array", "maxItems": 0, "items": {"type": "string"}}
    listed = lambda ids: {"type": "array", "items": {"type": "string", "enum": ids}} if ids else nothing
    schema = {"type": "object", "additionalProperties": False, "required": ["kind", "hook", "transition", "moves", "backgrounds", "reason"],
              "properties": {"kind": {"type": "string", "enum": kinds}, "hook": {"type": "string", "enum": all_["hooks"]}, "transition": {"type": "string", "enum": all_["transitions"]},
                             "moves": listed(all_["moves"]), "backgrounds": listed(all_["backgrounds"]), "reason": {"type": "string"}}}
    return facts, schema


def _ask(cfg, facts, schema, transport, sleep):
    """One ask (the client retries a limit or a server error; a bad answer is not asked again: the code's picks are there). (raw answer, usage)."""
    D = cfg["director"]
    kw = {"transport": transport}
    if sleep is not None:
        kw["sleep"] = sleep
    client = VS.Groq(cfg, section="director", **kw)
    fmt = {"type": "json_schema", "json_schema": {"name": "video_picks", "strict": True, "schema": schema}} if D["strict_schema"] else {"type": "json_object"}
    payload = {"model": D["model"], "messages": llm.build_messages(facts, SYSTEM), "temperature": D["temperature"], "max_tokens": D["max_tokens"], "response_format": fmt,
               **D.get("request_extra", {})}
    try:
        resp = client.chat(payload)
    except VS.VisionError as e:
        raise llm.LLMFailure(e.code, e.message)
    try:
        reply = resp["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        reply = ""
    raw = VS.extract_json(reply)
    if raw is None:
        raise llm.LLMFailure("invalid_output", "the answer is not a JSON object")
    return raw, {"calls": 1, "prompt_tokens": int((resp.get("usage") or {}).get("prompt_tokens") or 0), "completion_tokens": int((resp.get("usage") or {}).get("completion_tokens") or 0)}


def _pick_of(raw):
    return {"kind": raw.get("kind"), "looks": {"hook": raw.get("hook"), "transition": raw.get("transition"), "moves": raw.get("moves"), "backgrounds": raw.get("backgrounds")}}


def _reason(raw):
    r = raw.get("reason")
    return " ".join(r.split())[:REASON_CHARS] if isinstance(r, str) else ""


def choose(cfg, cat, ctx, items, text, length, cache_dir, use_cache, transport, sleep):
    """{"pick": a checked pick or None, "source": "ai" | "fallback", "reason": the model's line, "problems": why not, "cached", "usage"}. Never raises for a
    failed call: the code's picks take over. Cached by what the model was asked, so new words of the same shape ask nothing."""
    facts, schema = request(cat, ctx, items, text, length)
    D = cfg["director"]
    key = hashlib.sha256(json.dumps({"what": "picks", "system": SYSTEM, "model": D["model"], "extra": D["request_extra"], "strict": D["strict_schema"], "catalogue": cat["version"],
                                     "facts": facts, "schema": schema}, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    path = os.path.join(str(cache_dir), key + ".json")
    raw, usage, cached = None, None, False
    if use_cache and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)["picks"]
            cached = True
        except (OSError, ValueError, KeyError, TypeError):
            raw = None
    if raw is None:
        try:
            raw, usage = _ask(cfg, facts, schema, transport, sleep)
        except llm.LLMFailure as e:
            return _fallback(["%s: %s" % (e.code, e.message)])
    pick = _pick_of(raw)
    problems = VS.validate(raw, schema) + CAT.check_pick(cat, pick, ctx)
    if problems:
        return _fallback(problems, _reason(raw))
    if not cached:
        try:
            os.makedirs(str(cache_dir), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"picks": raw, "usage": usage, "model": D["model"], "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except OSError:
            pass
    return {"pick": pick, "source": "ai", "reason": _reason(raw), "problems": [], "cached": cached, "usage": usage}


def _fallback(problems, reason=""):
    log.warning("picks: the code's picks are used: %s", "; ".join(str(p) for p in problems)[:400])
    return {"pick": None, "source": "fallback", "reason": reason, "problems": [str(p)[:200] for p in problems][:4], "cached": False, "usage": None}


def overlay(cfg, cat, pack, pick):
    """The config a checked pick plans with: its transition, the kind's pacing, its camera moves. Only these keys change; the planners read them as usual."""
    out = dict(cfg)
    D = out["director"] = dict(cfg["director"])
    tr = pick["looks"]["transition"]
    D["plan"] = dict(D["plan"], transition=dict(D["plan"]["transition"], **{pack: tr}))
    D["multi"] = dict(D["multi"], transition=dict(D["multi"]["transition"], **{pack: tr}))
    shots = cat["kinds"][pick["kind"]]["pacing"].get("shots", {}).get(pack)
    if shots:
        D["multi"]["shots"] = dict(D["multi"]["shots"], **{pack: copy.deepcopy(shots)})
    mv = pick["looks"]["moves"]
    if mv:
        M = D["cutout"]["moves"]
        D["cutout"] = dict(D["cutout"], moves=dict(M, **{g: [m for m in M[g] if m in mv] or list(mv) for g in ("intro", "main", "fast")}))
    return out


def code_kind(mode_style, n_photos):
    """The kind the code's own choice comes to (it never makes an offer push: that is a choice of pacing only --picks ai can make)."""
    return "dish_hero" if mode_style == "single" else ("menu_reel" if n_photos >= 2 else "multi_shot")


def used_looks(sb):
    """What a storyboard really uses, as catalogue ids: for the log and the operator."""
    scenes = sb["scenes"]
    trans = sorted({s["in"] for s in scenes[1:-1] if s.get("in")}) or ["cut" if base_version(sb) in (3, 4) else "move"]
    moves = sorted({s["move"] for s in scenes[:-1] if s.get("move")})
    bgs = []
    for st in (sb.get("stages") or {}).values():
        if st["bg"] not in bgs:
            bgs.append(st["bg"])
    return {"hook": scenes[0].get("style"), "transitions": trans, "moves": moves, "backgrounds": bgs}


def line(p):
    """One line about a video's picks, for the operator (Arabic labels; the ids as they are)."""
    u = p["used"]
    bits = ["النوع %s" % p["kind"], "البداية %s" % u["hook"], "الانتقال %s" % "+".join(u["transitions"])]
    if u["moves"]:
        bits.append("الحركة %s" % "+".join(u["moves"]))
    if u["backgrounds"]:
        bits.append("الخلفية %s" % "+".join(u["backgrounds"]))
    head = {"ai": "اختيار الذكاء", "caller": "اختيار الطلب", "fallback": "اختيار الكود (بعد رفض اختيار الذكاء)", "code": "اختيار الكود"}[p["source"]]
    out = "%s: %s" % (head, "، ".join(bits))
    if p["reason"]:
        out += ". السبب: %s" % p["reason"]
    if p["problems"]:
        out += ". المشكلة: %s" % "؛ ".join(p["problems"])
    return out
