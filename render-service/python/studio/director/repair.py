# A deterministic repair of the LLM's multi-shot plan, in code, before the plan is validated. The model's plan is a small JSON object (views by
# name, beats, moves, transitions, which shot carries the ribbon, the punch-in and the drop); it holds no text and no coordinates, and neither
# does the repair: it only changes those names and numbers. Two steps, the same input always giving the same result:
#   tidy:   the plan's own numbers brought inside what the pack and the owner's texts allow: the hook's, the shots', the price scene's and the
#           end card's beats inside their ranges, the beats added up to the length asked for, a ribbon on a shot long enough to carry it, a
#           punch-in or a drop that exists, one kind of transition at most and only where the scenes beside it are long enough.
#   engine: what the engine's own validator still refuses (it names the scenes) is repaired by trying the smallest changes there, scored by the
#           validator itself: the same camera direction twice in a row, a jump cut, a view used too often (the views of the named shots swapped
#           or replaced by another view), a punch-in or a transition that leaves too little calm (taken away).
# A change is kept only if it leaves fewer problems; when nothing does, the plan goes back to the model with what is still wrong (once), then
# the baseline plan is used, as before. The repair never touches the owner's text (the storyboard's text is made from the owner's copy alone).
import copy
import json
import math
import re

from . import multi as MU
from .multi import beat_range, end_card_of, engine_shot_range, hook_range, price_range, ribbon_beats

DEFAULTS = {"max_iterations": 8, "max_candidates": 60}


def _put(d, key, value, label, notes):
    if d.get(key) != value:
        notes.append("%s %s -> %s" % (label, d.get(key), value))
        d[key] = value


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def target_beats(info, target):
    """The beats a video of `target` seconds has (the engine's total limit leaves room for its own rounding)."""
    top = info["style"]["limits"]["total"][1]
    return min(round((target - info["g0"]) / info["beat"]), math.floor((top - info["g0"]) / info["beat"] - 0.01))


def tidy(raw, info, pool, text, cfg, target):
    """Step one, in place. Returns the list of what was changed, in words."""
    st, beat = info["style"], info["beat"]
    notes = []
    lo, hi = engine_shot_range(info)
    pmin = cfg["director"]["multi"]["punch"]["min_beats"]
    if raw["hook_style"] not in text["hook_styles"]:
        _put(raw, "hook_style", text["hook_styles"][0], "hook_style", notes)
    hr = hook_range(info, raw["hook_style"], text) or beat_range(info, "hook")
    if hr:
        _put(raw, "hook_beats", _clamp(int(raw["hook_beats"]), *hr), "hook_beats", notes)
    cards = [c for c in st["end_cards"] if c != "phone"]
    if raw["end_card"] not in cards:
        _put(raw, "end_card", end_card_of(info, cfg), "end_card", notes)
    er = beat_range(info, "end_card")
    if er:
        top = min(er[1], max(er[0], round(cfg["director"]["multi"]["end_pref_s"] / beat))) if cfg["director"]["multi"].get("shape") else er[1]      # (the playbook's pacing: the card keeps its length, it is not a filler)
        _put(raw, "end_beats", _clamp(int(raw["end_beats"]), er[0], top), "end_beats", notes)
    shots, n = raw["shots"], len(raw["shots"])
    has_price, has_offer = text["price"] is not None, text["ribbon"] is not None
    pr = price_range(info, text) if has_price else None
    if has_price:
        if pr:
            _put(raw, "price_beats", _clamp(int(raw.get("price_beats") or pr[0]), *pr), "price_beats", notes)
    else:
        _put(raw, "price_beats", None, "price_beats", notes)

    # the ribbon: on a shot after the first that lasts long enough, only when the owner typed an offer
    if not has_offer:
        _put(raw, "ribbon_shot", None, "ribbon_shot", notes)
    else:
        rs, need = raw.get("ribbon_shot"), ribbon_beats(info)
        if not (isinstance(rs, int) and 2 <= rs <= n + (1 if has_price else 0)):
            cands = list(range(2, n + 1))
            if cands:
                best = max(cands, key=lambda k: (shots[k - 1]["beats"], -abs(k - (n + 2) / 2)))
                _put(raw, "ribbon_shot", best, "ribbon_shot", notes)
            elif has_price:
                _put(raw, "ribbon_shot", n + 1, "ribbon_shot", notes)
    for k, s in enumerate(shots, 1):
        floor = lo
        if raw.get("ribbon_shot") == k:
            floor = max(floor, ribbon_beats(info))
        if raw.get("punch_shot") == k:
            floor = max(floor, pmin)
        _put(s, "beats", _clamp(int(s["beats"]), floor, max(hi, floor)), "shots[%d].beats" % (k - 1), notes)
    ps = raw.get("punch_shot")
    if ps is not None and not (isinstance(ps, int) and 1 <= ps <= n):
        _put(raw, "punch_shot", None, "punch_shot", notes)
    ds = raw.get("drop_shot")
    if ds is not None and not (isinstance(ds, int) and 1 <= ds <= n + (1 if has_price else 0)):
        _put(raw, "drop_shot", None, "drop_shot", notes)
    M = cfg["director"]["multi"]
    if M["punch"]["max"] < 1:                                       # the playbook's punch_in: no
        _put(raw, "punch_shot", None, "punch_shot", notes)
    if not any(M["transition"].values()):                           # the playbook's drop_transition: no (hard cuts only, and no fast part to drop into)
        for k, s in enumerate(shots, 1):
            if s.get("transition") not in (None, "cut"):
                _put(s, "transition", None, "shots[%d].transition" % (k - 1), notes)
        _put(raw, "drop_shot", None, "drop_shot", notes)

    _drop_surplus(raw, info, text, target, lo, hr, er, pr, pmin, cfg, notes)
    _total(raw, info, text, target, lo, hi, hr, er, pr, pmin, cfg, notes)
    _transitions(raw, info, notes)
    return notes


def _drop_surplus(raw, info, text, target, lo, hr, er, pr, pmin, cfg, notes):
    """Too many shots: more than the playbook asks for (its shots_total), or more than the length allows even at their shortest. The last shot that carries nothing special
    (no ribbon, punch-in or drop) goes, one at a time, and the flags of the shots after it move up. The playbook's number of shots is also the fewest the length may cut down to."""
    want = target_beats(info, target)
    shots = raw["shots"]
    shape = cfg["director"]["multi"].get("shape")
    plain = shape["plain"] if shape and shape["plain"] else None

    def floor_total():
        f = (hr[0] if hr else raw["hook_beats"]) + (er[0] if er else raw["end_beats"]) + (pr[0] if pr else 0)
        for k in range(len(shots)):
            f += max(lo, MU.ribbon_beats(info) if raw.get("ribbon_shot") == k + 1 else 0, pmin if raw.get("punch_shot") == k + 1 else 0)
        return f

    def drop_one(why):
        special = {raw.get("ribbon_shot"), raw.get("punch_shot"), raw.get("drop_shot")}
        free = [k for k in range(len(shots), 0, -1) if k not in special]
        if not free:
            return False
        k = free[0]
        del shots[k - 1]
        for key in ("ribbon_shot", "punch_shot", "drop_shot"):
            if isinstance(raw.get(key), int) and raw[key] > k:
                raw[key] -= 1
        notes.append("shots[%d] dropped (%s)" % (k - 1, why))
        return True

    while plain and len(shots) > plain[1] and drop_one("more shots than the playbook asks for"):
        pass
    while len(shots) > (plain[0] if plain else 1) and floor_total() > want + 1:
        if not drop_one("too many shots for the length"):
            break


def _total(raw, info, text, target, lo, hi, hr, er, pr, pmin, cfg, notes):
    """The beats added up to the length asked for, as nearly as the pack's pacing allows: beats are added to the slot furthest below its
    ceiling (or taken from the one furthest above its floor), shots before the end card, the hook and the price scene on a tie. The
    ceilings for adding are the pacing's, not the engine's: a shot gets at most the longest shot of the pack's sections, the hook and the end
    card a little over their preferred lengths. A plan that cannot reach the length within them (one shot for 20 s) is left too short, so
    that it goes back to the model with what is wrong, and is not stretched into a poor video."""
    want = target_beats(info, target)
    shots, beat, M = raw["shots"], info["beat"], cfg["director"]["multi"]
    shape = M.get("shape")
    pace = hi if shape else max(MU.section_range(info, cfg, k)[1] for k in ("intro", "main", "fast"))          # (the playbook's pacing: a shot may grow to the pack's longest)
    ref_key = {"end": "end_beats", "hook": "hook_beats", "price": "price_beats"}
    slots = []                                   # (group, ref, floor, ceiling for adding)
    for k, sh in enumerate(shots):
        f = lo
        if raw.get("ribbon_shot") == k + 1:
            f = max(f, ribbon_beats(info))
        if raw.get("punch_shot") == k + 1:
            f = max(f, pmin)
        slots.append((0, ("shot", k), f, max(pace, f, sh["beats"])))
    if er:
        slots.append((1, ("end",), er[0], min(er[1], max(raw["end_beats"], round(M["end_pref_s"] / beat) + (0 if shape else 4)))))          # (the playbook's pacing keeps the card near its preferred length: a shorter video is fine)
    if hr:
        slots.append((2, ("hook",), hr[0], min(hr[1], max(raw["hook_beats"], hr[1] if shape else round(M["hook_pref_s"] / beat) + 2))))
    if pr:
        slots.append((3, ("price",), pr[0], min(pr[1], max(raw["price_beats"], pr[0] + 2))))

    def get(ref):
        return shots[ref[1]]["beats"] if ref[0] == "shot" else raw[ref_key[ref[0]]]

    def put(ref, v):
        if ref[0] == "shot":
            shots[ref[1]]["beats"] = v
        else:
            raw[ref_key[ref[0]]] = v

    total = lambda: raw["hook_beats"] + raw["end_beats"] + (raw.get("price_beats") or 0) + sum(s["beats"] for s in shots)
    before = total()
    while total() < want:
        opts = [(g, i, ref, a, b) for i, (g, ref, a, b) in enumerate(slots) if get(ref) < b]
        if not opts:
            break
        g, i, ref, a, b = min(opts, key=lambda o: ((get(o[2]) - o[3]) / max(o[4] - o[3], 1), o[0], o[1]))      # the emptiest slot first
        put(ref, get(ref) + 1)
    while total() > want:
        opts = [(g, i, ref, a, b) for i, (g, ref, a, b) in enumerate(slots) if get(ref) > a]
        if not opts:
            break
        g, i, ref, a, b = min(opts, key=lambda o: (-(get(o[2]) - o[3]) / max(o[4], get(o[2]), 1), o[0], o[1]))     # the fullest slot first
        put(ref, get(ref) - 1)
    if total() != before:
        notes.append("beats %d -> %d (the length asked for is %d)" % (before, total(), want))


def _transitions(raw, info, notes):
    """At most one kind of transition other than a cut, and only where both scenes beside it are at least twice as long as it takes."""
    st, beat = info["style"], info["beat"]
    ok = {x for x in st["transitions"] if x not in ("move", "cut")}
    kept = None
    for k, s in enumerate(raw["shots"], 1):
        t = s.get("transition")
        if t in (None, "cut"):
            continue
        prev = raw["hook_beats"] if k == 1 else raw["shots"][k - 2]["beats"]
        room = min(prev, s["beats"]) * beat / 2
        if t not in ok or (kept and t != kept) or st["transition_len"].get(t, 0) > room + 1e-9:
            notes.append("shots[%d].transition %s -> none" % (k - 1, t))
            s["transition"] = None
        else:
            kept = t


def _swap(raw, a, b):
    """Swap the views of two places (0: the hook, k: shot k); beats, moves, transitions and the ribbon / punch / drop stay where they are."""
    r = copy.deepcopy(raw)
    va = r["hook_frame"] if a == 0 else r["shots"][a - 1]["frame"]
    vb = r["hook_frame"] if b == 0 else r["shots"][b - 1]["frame"]
    for pos, v in ((a, vb), (b, va)):
        if pos == 0:
            r["hook_frame"] = v
        else:
            r["shots"][pos - 1]["frame"] = v
    return r


def _set_frame(raw, pos, fid):
    r = copy.deepcopy(raw)
    if pos == 0:
        r["hook_frame"] = fid
    else:
        r["shots"][pos - 1]["frame"] = fid
    return r


def _frame_at(raw, pos):
    return raw["hook_frame"] if pos == 0 else raw["shots"][pos - 1]["frame"]


PLAN_ERR = re.compile(r"^(hook_|end_|shots|price|ribbon_scene|drop_scene|length)")
MIX_ERR = re.compile(r"twice in a row|framing|calm between|same way|jump cut|kinds of move|transitions:|flashes|groups of text|showpiece|per video")


def score(errs):
    """How far a plan is from valid, by stage: (the plan's own rules, the engine's first checks, the mix rules). The engine runs its mix rules
    only when its first checks pass, so fixing an early problem may show later ones: the tuple is compared from the left."""
    plan = sum(1 for e in errs if PLAN_ERR.match(e))
    mix = sum(1 for e in errs if MIX_ERR.search(e) and not PLAN_ERR.match(e))
    return plan, len(errs) - plan - mix, mix


def forced(raw, errs):
    """What the validator's own words leave no choice about, all at once: a punch-in the photo cannot take or that leaves too little calm is
    taken away, a transition that does not fit beside its scenes is taken away, and so are the transitions of a kind beyond the first.
    Returns (plan, [what]) or None when nothing applies."""
    r, done = copy.deepcopy(raw), []
    text = " ".join(errs)
    if raw.get("punch_shot") is not None and re.search(r"\.punch:|punch-in|punch:|flashes", text):
        r["punch_shot"] = None
        done.append("punch_shot %s -> none" % raw["punch_shot"])
    for e in errs:
        m = re.match(r"scenes\[(\d+)\]\.in:", e)
        if m and 1 <= int(m.group(1)) <= len(r["shots"]) and r["shots"][int(m.group(1)) - 1].get("transition") not in (None, "cut"):
            k = int(m.group(1))
            done.append("shots[%d].transition %s -> none" % (k - 1, r["shots"][k - 1]["transition"]))
            r["shots"][k - 1]["transition"] = None
    if not done and re.search(r"calm between|transitions:|zoom-through", text):
        for k, sh in enumerate(r["shots"]):
            if sh.get("transition") not in (None, "cut"):
                done.append("shots[%d].transition %s -> none" % (k, sh["transition"]))
                sh["transition"] = None
    return (r, done) if done else None


def mutations(raw, errs, pool):
    """The small changes worth trying for what the validator says, cheapest first: [(cost, what, plan)]."""
    text = " ".join(errs)
    n = len(raw["shots"])
    named = {int(x) for x in re.findall(r"scenes\[(\d+)\]", text)}
    out, seen = [], set()

    def add(cost, what, r):
        key = json.dumps(r, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append((cost, what, r))

    frame_errs = re.search(r"same way|same framing|framing is used|jump cut", text)
    if frame_errs:
        pos = sorted({i for i in named if 1 <= i <= n} | ({0} if (1 in named or 0 in named) and "same way" in text else set()))
        pos = pos or list(range(0, n + 1))
        for a in pos:
            for b in range(0, n + 1):
                if b != a:
                    add(0, "swap the views of %s and %s" % ("the hook" if a == 0 else "shots[%d]" % (a - 1), "the hook" if b == 0 else "shots[%d]" % (b - 1)), _swap(raw, a, b))
        for a in pos:
            for fid in pool.by_id:
                if fid != _frame_at(raw, a):
                    add(1 if a else 2, "%s: view %s -> %s" % ("the hook" if a == 0 else "shots[%d]" % (a - 1), _frame_at(raw, a), fid), _set_frame(raw, a, fid))
    out.sort(key=lambda o: o[0])                      # stable: the order they were made in within a cost
    return out


def repair(raw, info, pool, text, cfg, target, evaluate=None):
    """(the repaired plan, [what was changed]). raw is not touched. evaluate(raw) -> [problems] (the plan's rules, then the engine's); without
    it only the first step runs."""
    r = copy.deepcopy(raw)
    notes = tidy(r, info, pool, text, cfg, target)
    if evaluate is None:
        return r, notes
    R = dict(DEFAULTS, **cfg["director"]["multi"].get("repair", {}))
    errs = evaluate(r)
    for _ in range(R["max_iterations"]):
        if not errs:
            break
        f = forced(r, errs)
        if f:
            r, errs = f[0], evaluate(f[0])
            notes += f[1]
            continue
        best = None
        for cost, what, r2 in mutations(r, errs, pool)[:R["max_candidates"]]:
            e2 = evaluate(r2)
            key = (score(e2), cost)
            if best is None or key < best[0]:
                best = (key, what, r2, e2)
            if not e2:
                break
        if best is None or best[0][0] >= score(errs):
            break
        r, errs = best[2], best[3]
        notes.append(best[1])
    return r, notes
