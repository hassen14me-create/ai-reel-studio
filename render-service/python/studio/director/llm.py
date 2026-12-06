# The LLM layer: a Groq text model chooses among the engine's existing blocks and parameters and returns a plan as JSON. It is given
# facts about the pack, the photo and the length (and only whether the owner gave a price or an offer, and how many words the headline
# has: never the owner's strings), and a schema it cannot step outside of (strict structured output, checked again here). It never
# outputs text for the screen: a plan has none, and the storyboard's text comes from the owner's copy alone. A plan that does not
# pass the checks is sent back once with what was wrong; after that the director falls back to the baseline plan.
# The key is read from GROQ_API_KEY by vision_step.Groq, as for the vision step: never printed, logged or saved.
import json

from .. import vision_step as VS
from .plan import FOCUS, MID, abilities, beat_range, hook_range, price_range

PROMPT_VERSION = 1

SYSTEM = ("You plan the order and the timing of the scenes of a short vertical food video for a restaurant, choosing only from the menu "
          "you are given. You never write, translate or suggest any text that appears on screen; you only return the plan as one JSON "
          "object that follows the schema. Prefer variety: different views of the dish, a calm overview between close views, a "
          "transition where the pack's style invites it.")


class LLMFailure(Exception):
    """Why the LLM plan was not used: a code (the vision step's error codes, or invalid_output) and a message."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def schema(info, geo, text, cfg):
    st, can = info["style"], abilities(info, geo)
    blocks = [b for b in MID if can.get(b)]
    nullable = lambda vals: {"type": ["string", "null"], "enum": list(vals) + [None]}
    # structure and choices only: Groq's "strict" mode refuses (HTTP 400) an answer whose number is outside a minimum or maximum, and
    # the model then rarely corrects it; the numeric ranges are checked in plan.check_plan, whose messages name the range
    return {
        "type": "object", "additionalProperties": False,
        "required": ["hook_style", "hook_beats", "scenes", "end_card", "end_beats", "ribbon_scene"],
        "properties": {
            "hook_style": {"type": "string", "enum": list(text["hook_styles"])},
            "hook_beats": {"type": "integer"},
            "scenes": {"type": "array", "minItems": 1, "maxItems": st["limits"]["scenes"][1] - 2, "items": {
                "type": "object", "additionalProperties": False, "required": ["block", "beats", "focus", "transition"],
                "properties": {"block": {"type": "string", "enum": blocks}, "beats": {"type": "integer"},
                               "focus": {"type": "string", "enum": list(FOCUS)},
                               "transition": nullable(t for t in st["transitions"] if t != "move")}}},
            "end_card": {"type": "string", "enum": [c for c in st["end_cards"] if c != "phone"]},
            "end_beats": {"type": "integer"},
            "ribbon_scene": {"type": ["integer", "null"]},
        },
    }


def facts(info, geo, text, cfg, target, vision):
    """What the model is told: the pack, its menu and ranges, the photo, the length. No owner text."""
    st, can = info["style"], abilities(info, geo)
    blocks = {b: {"beats": list((price_range(info, text) if b == "price" else beat_range(info, b)) or (1, 0))} for b in MID if can.get(b)}
    R = st["rules"]
    return {
        "pack": info["pack"], "pack_is_for": cfg["vision"]["categories"].get(info["pack"]),
        "target_seconds": target, "seconds_per_beat": round(info["beat"], 4),
        "total_beats": round((target - info["g0"]) / info["beat"]),
        "hook": {"styles_and_beats": {s: list(hook_range(info, s, text)) for s in text["hook_styles"] if hook_range(info, s, text)},
                 "headline_words": len(text["words"]), "has_line_under_it": bool(text["sub"])},
        "middle_scenes": {"blocks": blocks, "count": [1, st["limits"]["scenes"][1] - 2],
                          "focus": {"main": "the middle of the dish", "detail_1": "one spot on the dish", "detail_2": "another spot", "plate": "the whole dish"}},
        "transitions": [t for t in st["transitions"] if t != "move"], "end_cards": [c for c in st["end_cards"] if c != "phone"],
        "end": {"beats": list(beat_range(info, "end_card"))},
        "owner_gave": {"price": text["price"] is not None, "offer": text["ribbon"] is not None},
        "rules": ["a close view of the same focus never directly follows another close view of it",
                  "a punch comes only after the hook or an overview, and at most once", "at most %d scenes of the same block" % R["max_same_block"],
                  "a price scene exactly when the owner gave a price, after a scene that shows the dish",
                  "ribbon_scene is the number of a middle scene (the hook is scene 0, the first middle scene is 1; 2 or later) exactly when the owner gave an offer, else null",
                  "length: hook_beats + the beats of every middle scene + end_beats must add up to total_beats (give or take %g)" % cfg["director"]["length"]["tolerance_beats"],
                  "use at most ONE distinct non-null transition value in the whole video (null is the camera gliding on, which counts as the other kind); most scenes keep null",
                  "hook_beats must be inside the range given for the hook style you choose"],
        "photo": {"shows": vision.get("dish_name"), "plating": vision.get("plating"), "background": vision.get("background"),
                  "quality_issues": vision.get("quality_issues"), "orientation": "portrait" if geo["size"][1] > geo["size"][0] else "landscape",
                  "needs_extension_to_9x16": geo["needs_extension"], "max_zoom": round(geo["zmax"], 2)},
    }


def build_messages(f, system=None):
    return [{"role": "system", "content": system or SYSTEM},
            {"role": "user", "content": "Plan the video from these facts and return only the plan as JSON.\n" + json.dumps(f, ensure_ascii=False)}]


def ask(cfg, facts_, schema_, verify, transport=None, sleep=None, system=None):
    """The plan from the model, checked by verify(plan) -> [problems] (the plan's rules and the engine's). One more try with the
    problems when it is not valid. Returns (plan, usage); raises LLMFailure with why the plan could not be used."""
    D = cfg["director"]
    kw = {"transport": transport}
    if sleep is not None:
        kw["sleep"] = sleep
    client = VS.Groq(cfg, section="director", **kw)
    messages = build_messages(facts_, system)
    fmt = ({"type": "json_schema", "json_schema": {"name": "video_plan", "strict": True, "schema": schema_}} if D["strict_schema"]
           else {"type": "json_object"})
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}
    errs, reply = [], ""
    for attempt in (1, 2):
        payload = {"model": D["model"], "messages": messages, "temperature": D["temperature"], "max_tokens": D["max_tokens"],
                   "response_format": fmt, **D.get("request_extra", {})}
        try:
            resp = client.chat(payload)
        except VS.VisionError as e:
            if e.code != "bad_request":                       # no key, a limit, a timeout, ...: not something to ask again
                raise LLMFailure(e.code, e.message)
            resp, reply, errs = None, "", ["the answer did not fit the schema (%s)" % e.message]
        if resp is not None:
            usage["calls"] += 1
            for k in ("prompt_tokens", "completion_tokens"):
                usage[k] += int((resp.get("usage") or {}).get(k) or 0)
            try:
                reply = resp["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError):
                reply = ""
            plan = VS.extract_json(reply)
            errs = ["the answer is not a JSON object"] if plan is None else VS.validate(plan, schema_)
            if not errs:
                errs = verify(plan)
                if not errs:
                    return plan, usage
        if attempt == 1:
            messages = messages + [{"role": "assistant", "content": reply[:3000] or "(empty)"},
                                   {"role": "user", "content": "That plan is not valid: %s. Return the corrected plan as one JSON object." % "; ".join(errs[:8])}]
    raise LLMFailure("invalid_output", "the model's plan was not valid twice in a row (%s)" % "; ".join(errs[:3]))


# ---------- multi-shot ----------
MULTI_PROMPT_VERSION = 5      # 3: the playbook is in the facts (the brief the plan follows); 4: `move` stays push, pull or hold (a plan with a pan in it was refused by the schema); 5: the playbook's pacing (few long shots) is in the facts and the system text defers to it

MULTI_SYSTEM = ("You plan the cuts of a short vertical food video for a restaurant, like a film editor: which view comes next, how long it stays "
                "on screen in beats of the music, and how it moves. You choose only from the menu of views you are given, in the order you "
                "like. You never write, translate or suggest any text that appears on screen, and you never give coordinates or zoom "
                "numbers: you name views. Return the plan as one JSON object that follows the schema. Prefer variety: wide views early, "
                "close-ups and details later, a change of size or of photo at every cut, and the pace the playbook asks for (when it asks for few, long shots, never add cuts or shorten shots for speed). The plan is checked "
                "against the combined rules in `rules` (the camera path, the jump cuts, the calm around a punch-in, the room a transition "
                "needs): read them all before you choose the order of the views. The `playbook` in the facts is your brief: follow its story, pacing and variety (the hook style listed first suits this shop's variety_number). The `move` of a shot is only push, pull or hold: the camera's own paths (pans, rises, falls, push-ins on an ingredient) and the labels are planned by the system from the playbook, so never write them in the plan, whatever the playbook says about the camera.")


def multi_schema(info, pool, text, cfg):
    st = info["style"]
    nullable = lambda vals: {"type": ["string", "null"], "enum": list(vals) + [None]}
    ids = list(pool.by_id)
    return {
        "type": "object", "additionalProperties": False,
        "required": ["hook_style", "hook_beats", "hook_frame", "shots", "price_beats", "end_card", "end_beats", "ribbon_shot", "drop_shot", "punch_shot"],
        "properties": {
            "hook_style": {"type": "string", "enum": list(text["hook_styles"])},
            "hook_beats": {"type": "integer"},
            "hook_frame": {"type": "string", "enum": ids},
            "shots": {"type": "array", "minItems": 1, "maxItems": st["multishot"]["limits"]["scenes"][1] - 3, "items": {
                "type": "object", "additionalProperties": False, "required": ["frame", "beats", "move", "transition"],
                "properties": {"frame": {"type": "string", "enum": ids}, "beats": {"type": "integer"},
                               "move": {"type": "string", "enum": ["push", "pull", "hold"]},
                               "transition": nullable(["cut"] + [x for x in st["transitions"] if x not in ("move", "cut")])}}},
            "price_beats": {"type": ["integer", "null"]},
            "end_card": {"type": "string", "enum": [c for c in st["end_cards"] if c != "phone"]},
            "end_beats": {"type": "integer"},
            "ribbon_shot": {"type": ["integer", "null"]},
            "drop_shot": {"type": ["integer", "null"]},
            "punch_shot": {"type": ["integer", "null"]},
        },
    }


def multi_facts(info, pool, items, text, cfg, target, playbook=None, variety=0):
    """What the model is told for a multi-shot plan: the pack's pacing, the menu of views, the photos. No owner text."""
    from . import multi as MU
    st, M = info["style"], cfg["director"]["multi"]
    lo, hi = MU.engine_shot_range(info)
    views = {f["id"]: {"photo": f["photo"], "kind": f["name"].split("_")[0], "zoom": round(f["zoom"], 2), "where": _where(f, pool.geos[f["photo"]])}
             for fs in pool.frames for f in fs}
    photos = []
    for i, it in enumerate(items):
        v = (it.get("vision") or {}).get("data") or {}
        photos.append({"photo": i, "shows": v.get("dish_name"), "plating": v.get("plating"), "background": v.get("background"),
                       "quality_issues": v.get("quality_issues"), "quality_score": round(pool.quality[i], 2)})
    pr = MU.price_range(info, text) if text["price"] is not None else None
    sec = {k: list(MU.section_range(info, cfg, k)) for k in ("intro", "main", "fast")}
    R = st["rules"]
    trans = [t for t in st["transitions"] if t not in ("move", "cut")]
    shape = M.get("shape")
    pacing = ({"shots_between_the_hook_and_the_end_card": shape["plain"], "every_shot_at_least_beats": lo, "the_hook_is_also_the_hero_shot": shape["hero_in_hook"],
               "no_fast_part_no_punch_in_no_transition": True, "a_video_shorter_than_total_beats_is_fine": True} if shape else None)
    return {
        **({"playbook": playbook["text"], "variety_number": variety} if playbook else {}),
        **({"pacing": pacing} if pacing else {}),
        "pack": info["pack"], "pack_is_for": cfg["vision"]["categories"].get(info["pack"]),
        "target_seconds": target, "seconds_per_beat": round(info["beat"], 4),
        "total_beats": round((target - info["g0"]) / info["beat"]),
        "hook": {"styles_and_beats": {s: list(MU.hook_range(info, s, text)) for s in text["hook_styles"] if MU.hook_range(info, s, text)},
                 "headline_words": len(text["words"]), "has_line_under_it": bool(text["sub"])},
        "views": views, "photos": photos,
        "shot_beats": {"intro_the_shot_after_the_hook": sec["intro"], "main": sec["main"], "fast_from_the_drop_on": sec["fast"], "never_outside": [lo, hi]},
        "transitions": ["cut"] + trans, "transition_seconds": {t: st["transition_len"][t] for t in trans}, "calm_seconds": R["calm_after_fast"],
        "end_cards": [c for c in st["end_cards"] if c != "phone"],
        "end": {"beats": list(MU.beat_range(info, "end_card"))},
        "owner_gave": {"price": text["price"] is not None, "offer": text["ribbon"] is not None},
        "price_beats": list(pr) if pr else None,
        "ribbon_needs_beats": MU.ribbon_beats(info) if text["ribbon"] is not None else None,
        "rules": ["shots lists only the shots between the hook and the price scene; the code adds the price scene (price_beats) after them when the owner gave a price, else price_beats is null",
                  "never the same view twice in a row, and no view more than %d times; two views of one photo that are alike in size and place also count as the same (a jump cut)" % M["frames"]["max_uses"],
                  "the camera path: the camera goes from the hook's view to the first shot's view, then to the next, and so on (`where` says where each view is on its photo). When two long moves "
                  "in a row go the same way (within %d degrees, for example top, then centre, then bottom of one photo, or left to centre to right) the plan is refused: change the direction "
                  "at every cut (down then up, left then right), change the size and place, or change the photo (a cut to another photo has no direction)" % R["same_direction_deg"],
                  "a punch-in (punch_shot) and a `zoom` transition are fast moments: at least %g seconds of calm must lie between two of them, so never put a zoom transition on the shot "
                  "before or after the punch shot" % R["calm_after_fast"],
                  "a transition other than cut takes the seconds in transition_seconds and must fit inside half of each of the two scenes beside it (the hook counts as the scene before "
                  "the first shot): give both scenes at least twice that",
                  "with several photos, change photo at most cuts",
                  "length: hook_beats + the beats of every shot + price_beats + end_beats must add up to total_beats (give or take %g)" % cfg["director"]["length"]["tolerance_beats"],
                  "ribbon_shot is the scene number of a shot (the hook is scene 0, the first shot is 1; 2 or later) that lasts at least ribbon_needs_beats, exactly when the owner gave an offer, else null",
                  "drop_shot: the scene number where the fast cutting starts (shots from there on are the shortest), or null",
                  "punch_shot: the scene number of one shot that gets a hard zoom-in on the beat (not a close-up), or null; punch-ins are available in this pack: %s" % ("punch" in st["blocks"]),
                  "use at most ONE non-null transition other than cut in the whole video; most cuts are plain (null or cut)",
                  "hook_beats must be inside the range given for the hook style you choose",
                  *(["pacing: use few, long shots: the number of shots between the hook and the end card is inside `pacing`, every shot (the hook too) lasts at least every_shot_at_least_beats "
                     "beats, and the plan is refused for more shots than that. Never add a shot to fill the time: when the beats cannot reach total_beats within the longest shots, "
                     "stop short; a shorter video is fine. punch_shot and drop_shot are null and every transition is null or cut"] if pacing else [])],
    }


def _where(f, geo):
    """Where a view is on its photo, in words (top / centre / bottom, left / centre / right), so the model can vary the camera's direction."""
    from . import frames as FR
    w, eh, oy = FR.fitted(geo)
    x, y = f["centre"][0] / w, (f["centre"][1] + oy) / eh
    v = "top" if y < .4 else ("bottom" if y > .6 else "centre")
    h = "left" if x < .4 else ("right" if x > .6 else "centre")
    return "centre" if v == h == "centre" else " ".join(p for p in (v, h) if p != "centre")
