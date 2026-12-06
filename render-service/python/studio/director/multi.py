# The multi-shot plan: a video cut from several framings of one photo (multi-crop) or from several photos (multi-photo), as a version-3
# storyboard the engine renders (docs/multishot-design.md). Same layers as plan.py: this module makes the deterministic baseline's candidate
# plans and checks a plan the LLM proposes; the caller keeps the first the engine's validator accepts, nearest the target length.
#
#   scenes:  hook | shot ... shot | price (only when the owner typed a price) | end card
#   pacing:  shot lengths in beats of the pack's music by section (config director.multi.shots): the intro (the shot after the hook), the
#            main part, and the drop (from the build bar on, the fast part); the drop is set on the first fast shot
#   frames:  frames.py: full, mid, tight and detail views of each photo as crop windows; text zones push the dish out of the text
#   text:    the owner's strings only, in the slots they belong to (text.py); nothing here writes text
# A plan holds crops and names, never text:
#   {"mode": "multi", "hook_style", "hook_beats", "hook": {"frame", "photo", "crop"}, "shots": [{"block": "shot" | "price", "frame", "photo",
#    "crop", "beats", "move", "transition", "punch", "section"}], "end_card", "end_beats", "drop_scene", "ribbon_scene", "watermark_scene"}
import math
import random

from . import camera as CA
from . import frames as FR
from .plan import beat_range, hook_range, price_range

BLOCK_OF = {"shot": "shot", "price": "price"}


def photo_score(item, cfg):
    """How much a photo deserves the hook and the close-ups: the vision step's confidence, less for listed quality issues or a warning."""
    v = (item.get("vision") or {}).get("data") or {}
    pc = item.get("photo_check") or {}
    return float(v.get("confidence", 0.5)) - 0.15 * len(v.get("quality_issues") or []) - (0.2 if pc.get("status") == "warn" else 0.0)


def wide_only(item, cfg, stage=False):
    """A photo the check calls blurry, soft or small (or the vision step is unsure of) is used in wide views only: no close-ups of a blur. For a
    cut-out stage the check's remarks about a 9:16 crop do not count: the dish is cut out, not cropped."""
    Q = cfg["director"]["multi"]["quality"]
    v = (item.get("vision") or {}).get("data") or {}
    pc = item.get("photo_check") or {}
    codes = [c for c in Q["soft_codes"] if not (stage and c in cfg["photo_check"]["crop_reason_codes"])]
    soft = any(r.get("code") in codes for r in pc.get("reasons") or [])
    return bool(Q["wide_only_when_soft"] and (soft or float(v.get("confidence", 1)) < Q["min_confidence"]))


# ---------- beats ----------
def engine_shot_range(info):
    """The engine's hard limits for a shot in beats: the pack's min and max (styles/food.json multishot) inside the shot's seconds."""
    ms, beat = info["style"]["multishot"], info["beat"]
    d0, d1 = ms["limits"]["dur"]["shot"]
    lo, hi = max(ms["pack"]["min_beats"], math.ceil(d0 / beat - 1e-9)), min(ms["pack"]["max_beats"], math.floor(d1 / beat + 1e-9))
    m = info.get("min_shot_s") or 0
    if m and lo <= hi:                                  # the playbook's shortest shot (info["min_shot_s"], set by the director), as far as the pack's longest shot allows
        lo = min(max(lo, math.ceil(m / beat - 1e-9)), hi)
    return lo, hi


def section_range(info, cfg, section):
    """The beats a shot of this section lasts (config), inside the engine's limits. With the playbook's pacing (info["min_shot_s"]) every part of the video may use
    any length from the playbook's shortest shot to the pack's longest: there is no fast part with its own shorter shots."""
    lo, hi = engine_shot_range(info)
    if info.get("min_shot_s"):
        return lo, hi
    a, b = cfg["director"]["multi"]["shots"][info["pack"]][{"fast": "drop"}.get(section, section)]
    return max(lo, a), max(max(lo, a), min(hi, b))


def ribbon_beats(info):
    """The fewest beats a shot with the ribbon on it lasts: the ribbon comes in, then stays min_readable s, then leaves (timeline.resolve)."""
    d = info["style"]["defaults"]["ribbon"]
    return math.ceil((d["at"] + info["style"]["rules"]["min_readable"] + d["before_end"]) / info["beat"] - 1e-9)


def allocate(slots, want):
    """Beats for each slot ({"lo", "hi", "pref"}) that add up to `want` as nearly as the ranges allow: from each slot's preferred length, the
    slot furthest below (or above) its preference gets (or gives) the next beat."""
    n = [min(max(s["pref"], s["lo"]), s["hi"]) for s in slots]
    total = sum(n)
    rel = lambda i: (n[i] - slots[i]["pref"]) / max(slots[i]["pref"], 1)
    while total != want:
        if total < want:
            opts = [i for i, s in enumerate(slots) if n[i] < s["hi"]]
            if not opts:
                break
            i = min(opts, key=rel)
            n[i] += 1
            total += 1
        else:
            opts = [i for i, s in enumerate(slots) if n[i] > s["lo"]]
            if not opts:
                break
            i = max(opts, key=rel)
            n[i] -= 1
            total -= 1
    return n


def structure(info, text, cfg, hook_style, n_plain):
    """The slots of a video with n_plain plain shots: [{"kind", "section", "lo", "hi", "pref", "zones", "lateral", "punch", "ribbon"}] for the
    hook, the shots, the price scene (if the owner typed a price) and the end card, plus the indices {"drop", "ribbon"}; None when this
    count cannot carry the owner's offer. hi is the preferred section range; "hi_max" the engine's limit, used when the length needs it."""
    M = cfg["director"]["multi"]
    st, beat, g0 = info["style"], info["beat"], info["g0"]
    has_price, has_offer = text["price"] is not None, text["ribbon"] is not None
    hr = hook_range(info, hook_style, text)
    er = beat_range(info, "end_card")
    pr = price_range(info, text) if has_price else None
    if hr is None or er is None or (has_price and pr is None):
        return None
    if has_offer and n_plain + (1 if has_price else 0) < 2:
        return None                                                   # the ribbon comes after a shot, on the second scene or later
    shape = M.get("shape")                                                 # the playbook's pacing (playbook.shape_of), or None: the older, quicker way
    n_fast = 0 if (n_plain < 3 or shape) else min(n_plain - 2, max(1, round(n_plain * M["fast_share"])))      # (the playbook's pacing has no fast part)
    first_fast = n_plain - n_fast
    elo, ehi = engine_shot_range(info)
    slots = [{"kind": "hook", "section": "hook", "lo": hr[0], "hi": hr[1], "hi_max": hr[1], "pref": round(M["hook_pref_s"] / beat),
              "zones": FR.zone_rects(cfg, "hook", hook_style, text["sub"] is not None), "lateral": False}]
    ribbon = None
    if has_offer:
        main = [k for k in range(1, max(first_fast, 2)) if k < n_plain]          # a shot after the first, before the fast part
        ribbon = (main[len(main) // 2] if main else None)
        if ribbon is None and not has_price:
            return None
    punch = first_fast if (n_fast >= 1 and "punch" in st["blocks"] and M["punch"]["max"] >= 1) else None
    for k in range(n_plain):
        sec = "intro" if (k == 0 and n_plain >= 2) else ("fast" if k >= first_fast and n_fast else "main")
        lo, hi = section_range(info, cfg, sec)
        s = {"kind": "shot", "section": sec, "lo": lo, "hi": hi, "hi_max": ehi, "pref": (lo + hi + (1 if sec != "fast" else 0)) // 2,
             "zones": [], "lateral": False, "punch": k == punch, "ribbon": k == ribbon}
        if k == ribbon:
            s.update(lo=max(lo, ribbon_beats(info)), zones=FR.zone_rects(cfg, "ribbon"), lateral=True)
            s["hi"] = max(s["hi"], s["lo"])
            s["hi_max"] = max(s["hi_max"], s["lo"])
            s["pref"] = max(s["pref"], s["lo"])
        if k == punch:
            s["lo"] = max(s["lo"], M["punch"]["min_beats"])
            s["hi"] = max(s["hi"], s["lo"])
            s["hi_max"] = max(s["hi_max"], s["lo"])
            s["pref"] = max(s["pref"], s["lo"])
        slots.append(s)
    floor = M.get("detail_floor")
    if floor and floor["count"]:                  # the playbook's detail shots: that many shots (after the first, not the punch-in or the ribbon's) last long enough to carry a callout
        after = 1 if (shape and shape["hero_in_hook"]) else 2             # (when the hook is also the hero shot, the first shot after it is a detail shot too)
        picks = [s for s in slots[after:] if s["kind"] == "shot" and not s.get("punch") and not s.get("ribbon") and s["section"] != "fast"][:floor["count"]]
        for s in picks:
            s["lo"] = max(s["lo"], floor["beats"])
            for key in ("hi", "hi_max", "pref"):
                s[key] = max(s[key], s["lo"])
    if has_price:
        p_hi = pr[1] if not shape else min(pr[1], pr[0] + 2)               # (with the playbook's pacing the price scene is not stretched to fill the time: the repair's ceiling)
        slots.append({"kind": "price", "section": "price", "lo": pr[0], "hi": p_hi, "hi_max": p_hi, "pref": pr[0] + 1, "zones": FR.zone_rects(cfg, "price"), "lateral": False})
    end_hi = er[1] if not shape else min(er[1], max(er[0], round(M["end_pref_s"] / beat)))        # (with the playbook's pacing the end card keeps its length: a video shorter than asked is fine, a card is not stretched to fill the time)
    slots.append({"kind": "end_card", "section": "end", "lo": er[0], "hi": end_hi, "hi_max": end_hi, "pref": round(M["end_pref_s"] / beat), "zones": []})
    return {"slots": slots, "drop": (1 + first_fast) if n_fast else None, "ribbon": (1 + ribbon) if ribbon is not None else (1 + n_plain if has_offer else None)}


def beats_for(struct, info, want):
    """The beats of every slot of a structure for `want` beats in all, widening the shots to the engine's limit when the preferred ranges
    cannot add up to it. Returns (beats, total)."""
    slots = struct["slots"]
    n = allocate(slots, want)
    if sum(n) < want:
        wide = [{**s, "hi": s["hi_max"]} for s in slots]
        n = allocate(wide, want)
    return n, sum(n)


def duration(info, plan):
    return info["g0"] + info["beat"] * (plan["hook_beats"] + sum(s["beats"] for s in plan["shots"]) + plan["end_beats"])


def shortest(info, text, cfg):
    """The shortest video, in seconds, that these texts allow in this pack: the hook, one shot (two with an offer, the second carrying the
    ribbon), the price scene, the end card, and not under the engine's total minimum."""
    best = None
    for hs in text["hook_styles"]:
        for n in (1, 2, 3):
            s = structure(info, text, cfg, hs, n)
            if s:
                beats = sum(x["lo"] for x in s["slots"])
                t = info["g0"] + beats * info["beat"]
                best = t if best is None else min(best, t)
    return None if best is None else round(max(best, info["style"]["limits"]["total"][0]), 2)


# ---------- frames ----------
class Pool:
    """The views of every photo, with the cleared windows cached."""

    def __init__(self, geos, items, cfg, camera=False, hints=None, settings=None, variety=0):
        """camera: give the plans' hook and plain shots their own camera paths (camera.py), from `hints` (one per photo, see camera.Planner) or the
        geometry's own, with the playbook's `settings` and the shop's `variety`; off, a shot is a fixed crop with a push, a pull or (the punch-in) hard steps."""
        self.geos, self.cfg = geos, cfg
        self.camera = CA.Planner(geos, cfg, hints, settings, variety) if camera else None
        self.frames, self.warnings, self.quality = [], [], [photo_score(it, cfg) for it in items]
        for i, (g, it) in enumerate(zip(geos, items)):
            fs, w = FR.frame_set(g, cfg, i, wide_only(it, cfg, g.get("kind") == "cutout"))
            self.frames.append(fs)
            self.warnings += w
        self._cache = {}
        self.by_id = {f["id"]: f for fs in self.frames for f in fs}

    def count(self):
        return sum(len(fs) for fs in self.frames)

    def place(self, f, zones, lateral=False):
        key = (f["id"], tuple(map(tuple, zones)), lateral)
        if key not in self._cache:
            self._cache[key] = FR.cleared(self.geos[f["photo"]], f["z"], f["centre"], zones, self.cfg, lateral)
        return self._cache[key]


def view_report(geos, items, cfg, style, pool=None):
    """What the photos give a multi-shot video: how many views in all, and, for the first photo, how wide it must be for 2 views and for all
    of them (frames.view_widths). A video cut from several shots needs at least 2 views; one photo too narrow for a second view cannot have it."""
    pool = pool or Pool(geos, items, cfg)
    g = geos[0]
    vw = FR.view_widths(g, style, cfg, wide_only(items[0], cfg, g.get("kind") == "cutout"))
    return {"views": pool.count(), "photo": g["name"], "width": g["size"][0], "have": len(pool.frames[0]), "need_two": vw["two"] or vw["all"] or 0,
            "need_all": vw["all"] or 0, "all_views": vw["all_views"]}


def pick(struct, beats, pool, cfg, info, seed, variant):
    """The frames of every shot slot (hook, shots, price): a depth-first search, best view first, with these rules: not the same view twice in
    a row (the engine's jump-cut rule), no view more than max_uses times, a different photo when there are several, a change of size
    from shot to shot, text zones left clear of the dish, a punch-in only where the photo allows its zoom. Returns [(frame, crop, covered)]
    or None."""
    M, F = cfg["director"]["multi"], cfg["director"]["multi"]["frames"]
    allow = M["zones"]["allow_frac_stage" if pool.geos[0].get("kind") == "cutout" else "allow_frac"]
    slots = [s for s in struct["slots"] if s["kind"] != "end_card"]
    rng = random.Random(seed)
    jitter = [[rng.random() * 0.25 * variant for _ in range(pool.count() + 4)] for _ in slots]
    nphotos = len(pool.geos)
    bias = {**M["bias"], **M["stage_bias"]} if pool.geos[0].get("kind") == "cutout" else M["bias"]   # a stage's hook shows the whole dish, edge to edge
    budget = [6000]
    framing = lambda f, crop: {"src": f["photo"], "zoom": FR.zoom_of(pool.geos[f["photo"]], crop), "centre": FR.centre_of(crop), "pw": FR.fitted(pool.geos[f["photo"]])[0]}

    def options(k, chosen, strict):
        s = slots[k]
        prev = chosen[-1] if chosen else None
        used = {c[0]["photo"] for c in chosen}
        out = []
        for fi, f in enumerate([f for fs in pool.frames for f in fs]):
            crop, cov, z = pool.place(f, s["zones"], s.get("lateral", False))
            if strict and s["zones"] and cov > allow:
                continue
            g = pool.geos[f["photo"]]
            if s.get("punch") and FR.zoom_of(g, crop) * cfg_punch_ratio(info) > g["zmax"] - F["zoom_margin"]:
                continue
            fr = framing(f, crop)
            if prev and FR.same_view(fr, prev[3], F):
                continue
            if sum(1 for c in chosen if FR.same_view(fr, c[3], F)) >= F["max_uses"]:
                continue
            kind = f["name"].split("_")[0]
            sc = f["interest"] * bias[s["section"] if s["section"] in bias else "main"][kind] + 0.5 * pool.quality[f["photo"]] + jitter[k][fi % len(jitter[k])]
            if prev and nphotos > 1 and f["photo"] != prev[0]["photo"]:
                sc += 1.0
            if nphotos > 1 and f["photo"] not in used:
                sc += 1.2
            if prev and abs(math.log(fr["zoom"] / prev[3]["zoom"])) >= 0.2:
                sc += 0.6
            if not strict:
                sc -= 3 * cov
            out.append((sc, f, crop, cov, fr))
        out.sort(key=lambda o: -o[0])
        return out[:3]

    def go(k, chosen):
        if k == len(slots):
            return chosen
        budget[0] -= 1
        if budget[0] < 0:
            return None
        for strict in (True, False):
            for sc, f, crop, cov, fr in options(k, chosen, strict):
                r = go(k + 1, chosen + [(f, crop, cov, fr)])
                if r:
                    return r
            if not slots[k]["zones"]:
                break
        return None

    r = go(0, [])
    return [(f, crop, cov) for f, crop, cov, _ in r] if r else None


def cfg_punch_ratio(info):
    return info["style"]["multishot"]["defaults"]["punch"]["ratios"][0]


def end_card_of(info, cfg):
    cards = [c for c in info["style"]["end_cards"] if c != "phone"]
    want = cfg["director"]["multi"]["end_card"]
    return want if want in cards else cards[0]


def make_plan(info, text, cfg, pool, hook_style, struct, n_beats, seed, variant):
    """One candidate plan, or None when the frames cannot be arranged for this structure."""
    slots = struct["slots"]
    chosen = pick(struct, n_beats, pool, cfg, info, seed, variant)
    if chosen is None:
        return None
    T = cfg["director"]["multi"]["transition"].get(info["pack"])
    st = info["style"]
    shots, drop = [], struct["drop"]
    for k, ((f, crop, cov), s) in enumerate(zip(chosen, slots[:-1])):
        if s["kind"] == "hook":
            hook = {"frame": f["id"], "photo": f["photo"], "crop": crop, "covered": round(cov, 3)}
            continue
        i = len(shots) + 1                                                  # this shot's scene index
        sec = s["section"]
        move = "push" if s["kind"] == "price" else ("push" if sec == "intro" else ("pull" if len(shots) % 2 else "push"))     # (never a hold: only the punch-in's shot holds)
        shot = {"block": s["kind"], "frame": f["id"], "photo": f["photo"], "crop": crop, "covered": round(cov, 3), "beats": n_beats[k],
                "move": move, "transition": None, "punch": 1 if s.get("punch") else 0, "section": sec}
        if s.get("punch"):
            shot["move"] = "hold"
        if drop is not None and i == drop and T in st["transitions"]:
            room = min(n_beats[k - 1], n_beats[k]) * info["beat"] / 2          # a transition takes up to half of each scene beside it
            if st["transition_len"].get(T, 0) <= room + 1e-9:
                shot["transition"] = T
        shots.append(shot)
    plan = {"mode": "multi", "hook_style": hook_style, "hook_beats": n_beats[0], "hook": hook, "shots": shots, "end_card": end_card_of(info, cfg),
            "end_beats": n_beats[-1], "drop_scene": drop, "ribbon_scene": struct["ribbon"], "variant": variant}
    if pool.camera:
        pool.camera.attach(plan, info, text)
    plan["watermark_scene"] = watermark_scene(plan, pool, info, cfg)
    return plan


def watermark_scene(plan, pool, info, cfg):
    """The scene the small shop-name watermark goes on: a shot long enough to hold it whole, where it covers the least of the dish."""
    zone = FR.zone_rects(cfg, "watermark")
    d = info["style"]["defaults"]["watermark"]
    best = None
    for with_callouts in (False, True):         # (the watermark and an ingredient label pop in together at a shot's start: the watermark goes on a shot without a label when it can)
        for i, sh in enumerate(plan["shots"], 1):
            if sh["beats"] * info["beat"] < d["at"] + d["len"] + 0.05 or (sh.get("callouts") and not with_callouts):
                continue
            cov = FR.covered(FR.subject_screen(pool.geos[sh["photo"]], sh["crop"]), zone)
            if best is None or cov < best[0] - 1e-9:
                best = (cov, i)
        if best:
            break
    return best[1] if best else 1


def candidates(info, pool, text, cfg, target, items=None):
    """The baseline: every plan worth trying for the target length (the shot counts that suit it, each hook style the text fits, a few orders
    of the frames), each with beats that make the video last as near the target as the limits allow. The caller keeps the nearest the
    engine accepts."""
    M = cfg["director"]["multi"]
    beat, g0 = info["beat"], info["g0"]
    top = info["style"]["limits"]["total"][1]
    want = min(round((target - g0) / beat), math.floor((top - g0) / beat - 0.01))        # the engine's total limit, with room for its rounding
    has_price = text["price"] is not None
    cap = min(info["style"]["multishot"]["limits"]["scenes"][1] - 2 - (1 if has_price else 0), M["frames"]["max_uses"] * pool.count() - 1 - (1 if has_price else 0))
    every = list(range(1, max(cap, 1) + 1))
    shape = M.get("shape")
    asked = [n for n in every if shape["plain"][0] <= n <= shape["plain"][1]] if shape and shape["plain"] else []       # the playbook's number of shots first, any other only when it fits none
    for hs in text["hook_styles"]:
        scored = []
        for group in ([asked, every] if asked and asked != every else [every]):
            for n in group:
                st = structure(info, text, cfg, hs, n)
                if st is None:
                    continue
                pref_total = sum(min(max(s["pref"], s["lo"]), s["hi"]) for s in st["slots"])
                lo_total, hi_total = sum(s["lo"] for s in st["slots"]), sum(s["hi_max"] for s in st["slots"])
                w = min(max(want, lo_total), hi_total)               # a target below what these shots can do is met as near as they can (a target above, too: a shorter video is fine)
                scored.append((abs(pref_total - w), n, st, w))
            if scored:
                break
        for _, n, st, w in sorted(scored, key=lambda x: (x[0], x[1]))[:5]:
            beats, total = beats_for(st, info, w)
            dev = sum(abs(b - s["pref"]) for b, s in zip(beats, st["slots"]))
            for variant in range(3):
                plan = make_plan(info, text, cfg, pool, hs, st, beats, 7 * n + variant, variant)
                if plan:
                    plan["pace_dev"] = dev
                    yield plan


def check_plan(plan, info, pool, text, cfg, target):
    """What is wrong with a plan (the LLM's, mostly) before the engine sees it: frames that do not exist or that the photo cannot take,
    beats outside the section's ranges, a jump cut, a missing or invented price or offer, a length off the target."""
    M = cfg["director"]["multi"]
    errs = []
    st = info["style"]
    if plan["hook_style"] not in text["hook_styles"]:
        errs.append("hook_style: %s (this headline fits %s)" % (plan["hook_style"], ", ".join(text["hook_styles"])))
    hr = hook_range(info, plan["hook_style"], text) or beat_range(info, "hook")
    if not hr[0] <= plan["hook_beats"] <= hr[1]:
        errs.append("hook_beats: %d, the %s hook with this text lasts %d-%d beats" % (plan["hook_beats"], plan["hook_style"], *hr))
    er = beat_range(info, "end_card")
    if not er[0] <= plan["end_beats"] <= er[1]:
        errs.append("end_beats: %d, the end card lasts %d-%d beats" % (plan["end_beats"], *er))
    if plan["end_card"] not in st["end_cards"] or plan["end_card"] == "phone":
        errs.append("end_card: %s (choose from %s)" % (plan["end_card"], ", ".join(c for c in st["end_cards"] if c != "phone")))
    n_plain = len([s for s in plan["shots"] if s["block"] == "shot"])
    if not 1 <= n_plain <= st["multishot"]["limits"]["scenes"][1] - 3:
        errs.append("shots: 1 to %d" % (st["multishot"]["limits"]["scenes"][1] - 3))
    shape = M.get("shape")
    if shape and shape["plain"] and n_plain > shape["plain"][1]:             # (only too many cuts are refused: fewer, longer shots are what the playbook wants, and a video may end up shorter than asked)
        errs.append("shots: the playbook asks for at most %d shots between the hook and the end card (%d shots in all: the hook is also the hero shot; a price scene comes on top)"
                    % (shape["plain"][1], shape["plain"][1] + 2))
    lo, hi = engine_shot_range(info)
    for i, s in enumerate(plan["shots"], 1):        # (the engine's own rules on repeated and identical views are applied to the real crops by its validator)
        w = "shots[%d]" % (i - 1)
        if s["frame"] not in pool.by_id:
            errs.append("%s.frame: %s is not one of the views (%s)" % (w, s["frame"], ", ".join(pool.by_id)))
            continue
        if s["block"] == "shot" and not lo <= s["beats"] <= hi:
            errs.append("%s.beats: %d, a shot lasts %d-%d beats in this pack%s" % (w, s["beats"], lo, hi, " (the playbook wants every shot at least %g s long)" % info["min_shot_s"] if info.get("min_shot_s") else ""))
        if s.get("move") not in (None, "push", "pull", "hold"):
            errs.append("%s.move: push, pull or hold" % w)
        if s.get("transition") not in (None, "cut") and s["transition"] not in st["transitions"]:
            errs.append("%s.transition: %s (this pack: %s, or cut)" % (w, s["transition"], ", ".join(st["transitions"])))
    want_price = text["price"] is not None
    if sum(1 for s in plan["shots"] if s["block"] == "price") != (1 if want_price else 0):
        errs.append("price: %s" % ("exactly one price scene, the owner typed a price" if want_price else "no price scene, the owner typed no price"))
    elif want_price:
        pr = price_range(info, text)
        ps = next(s for s in plan["shots"] if s["block"] == "price")
        if not pr[0] <= ps["beats"] <= pr[1]:
            errs.append("price beats: %d, the price scene lasts %d-%d beats with this price" % (ps["beats"], *pr))
    rs = plan.get("ribbon_scene")
    if text["ribbon"] is None and rs is not None:
        errs.append("ribbon_scene: null, the owner typed no offer")
    if text["ribbon"] is not None:
        if not isinstance(rs, int) or not 2 <= rs <= len(plan["shots"]):
            errs.append("ribbon_scene: the scene number (the hook is 0) of a shot after the first")
        elif plan["shots"][rs - 1]["beats"] < ribbon_beats(info) and plan["shots"][rs - 1]["block"] == "shot":
            errs.append("ribbon_scene: scene %d lasts %d beats, the ribbon needs %d" % (rs, plan["shots"][rs - 1]["beats"], ribbon_beats(info)))
    ds = plan.get("drop_scene")
    if ds is not None and (not isinstance(ds, int) or not 1 <= ds <= len(plan["shots"])):
        errs.append("drop_scene: the scene number of a shot")
    n = plan["hook_beats"] + sum(s["beats"] for s in plan["shots"]) + plan["end_beats"]
    want = round((target - info["g0"]) / info["beat"])
    fewest = hr[0] + er[0] + sum(((price_range(info, text) if s["block"] == "price" else (lo, hi))[0]) for s in plan["shots"])
    tol = cfg["director"]["length"]["tolerance_beats"]
    if abs(n - want) > tol and not (want < fewest and n <= fewest + tol):
        if not (shape and n < want and not can_grow(plan, info, text, cfg, hr, er, lo, hi)):          # (with the playbook's pacing a plan shorter than asked is fine once nothing can lengthen within its limits)
            errs.append("length: the beats add up to %d, they must add up to %d (give or take %g)" % (n, want, tol))
    return errs


def can_grow(plan, info, text, cfg, hr, er, lo, hi):
    """Whether any part of a plan can still be lengthened within the playbook's pacing: the hook up to the pack's longest, a shot up to the pack's longest shot, the price scene up to two
    beats over its shortest (the repair's ceiling) and the end card up to its preferred length (neither is stretched to fill the time)."""
    M = cfg["director"]["multi"]
    ceiling = lambda s: min(price_range(info, text)[1], price_range(info, text)[0] + 2) if s["block"] == "price" else hi
    if plan["hook_beats"] < hr[1] or any(s["beats"] < ceiling(s) for s in plan["shots"]):
        return True
    return plan["end_beats"] < min(er[1], max(er[0], round(M["end_pref_s"] / info["beat"])))


def assemble(plan, text, pool, info, cfg, source, ids):
    """The version-3 storyboard for a plan and the placed text: only strings the owner gave, in the slots they belong to. ids: the source id of
    each photo (index -> id)."""
    st = info["style"]
    hook = {"block": "hook", "beats": plan["hook_beats"], "style": plan["hook_style"], "words": list(text["words"]), "src": ids[plan["hook"]["photo"]]}
    if plan["hook"].get("camera"):
        hook["camera"] = [dict(k, focus=list(k["focus"])) for k in plan["hook"]["camera"]]          # its own path (camera.py), instead of a crop and a push
    else:
        hook.update(crop=list(plan["hook"]["crop"]), move="push")
    if text["sub"]:
        hook["sub"] = text["sub"]
    scenes = [hook]
    for i, s in enumerate(plan["shots"], 1):
        sc = {"block": s["block"], "beats": s["beats"], "src": ids[s["photo"]]}
        if s.get("camera"):
            sc["camera"] = [dict(k, focus=list(k["focus"])) for k in s["camera"]]
        else:
            sc["crop"] = list(s["crop"])
        if s["block"] == "price":
            sc.update(price=text["price"], style=st["prices"][0])
            if text["unit"]:
                sc["unit"] = text["unit"]
        if not s.get("camera") and s["block"] == "shot" and not s.get("punch") and s.get("move") in (None, "hold"):
            sc["move"] = "push" if i % 2 else "pull"               # no static shot: a hold belongs to the punch-in's shot only
        elif s.get("move") and not s.get("camera"):
            sc["move"] = s["move"]
        if s.get("punch"):
            sc["punch"] = s["punch"]
        if s.get("callouts"):
            sc["callouts"] = [dict(c, pt=list(c["pt"])) for c in s["callouts"]]               # ingredient labels (version 7: CA.with_callouts)
        if s.get("transition") and s["transition"] != "cut":
            sc["in"] = s["transition"]
        scenes.append(sc)
    end = {"block": "end_card", "beats": plan["end_beats"], "cta": text["cta"]}
    if text["summary"]:
        end["summary"] = text["summary"]
    scenes.append(end)
    overlays = [{"type": "watermark", "scene": plan["watermark_scene"]}]
    if text["ribbon"] is not None and plan["ribbon_scene"] is not None:
        overlays.append({"type": "ribbon", "text": text["ribbon"], "scene": plan["ribbon_scene"]})
    sb = {"version": 3, "style": "food", "note": "made by studio.director (%s pack, multi, %s)" % (info["pack"], source), "typed": text["typed"],
          "sources": list(ids), "scenes": scenes, "overlays": overlays}
    if plan.get("drop_scene"):
        sb["drop"] = plan["drop_scene"]
    return sb


# ---------- the LLM's plan ----------
def price_frame(pool, prev_framing, cfg, info):
    """The view for the price scene (not the LLM's choice, the numbers matter more than the taste): the one that leaves the price badge's area
    clearest of the dish, a wide one on a tie, and not the same view as the shot before. Returns (frame, crop, covered) or None."""
    F = cfg["director"]["multi"]["frames"]
    zones = FR.zone_rects(cfg, "price")
    best = None
    for fs in pool.frames:
        for f in fs:
            crop, cov, z = pool.place(f, zones)
            fr = {"src": f["photo"], "zoom": FR.zoom_of(pool.geos[f["photo"]], crop), "centre": FR.centre_of(crop), "pw": FR.fitted(pool.geos[f["photo"]])[0]}
            if prev_framing and FR.same_view(fr, prev_framing, F):
                continue
            key = (round(cov, 2), -cfg["director"]["multi"]["bias"]["price"][f["name"].split("_")[0]])
            if best is None or key < best[0]:
                best = (key, f, crop, cov)
    return best[1:] if best else None


def plan_from_llm(raw, info, pool, text, cfg):
    """(plan, problems): the LLM's choice of views, order, beats and moves made into a plan with real crop windows (the code places the dish
    clear of the text); the price scene is added by the code. Problems are things the LLM named that do not exist."""
    errs, by_id = [], pool.by_id
    hs = raw["hook_style"]
    if raw["hook_frame"] not in by_id:
        return None, ["hook_frame: %s is not one of the views" % raw["hook_frame"]]
    hf = by_id[raw["hook_frame"]]
    crop, cov, _ = pool.place(hf, FR.zone_rects(cfg, "hook", hs, text["sub"] is not None))
    hook = {"frame": hf["id"], "photo": hf["photo"], "crop": crop, "covered": round(cov, 3)}
    shots = []
    for k, s in enumerate(raw["shots"], 1):
        f = by_id.get(s["frame"])
        if f is None:
            errs.append("shots[%d].frame: %s is not one of the views" % (k - 1, s["frame"]))
            continue
        zones = FR.zone_rects(cfg, "ribbon") if raw.get("ribbon_shot") == k else []
        c, cv, _ = pool.place(f, zones, bool(zones))
        punch = 1 if raw.get("punch_shot") == k else 0
        shots.append({"block": "shot", "frame": f["id"], "photo": f["photo"], "crop": c, "covered": round(cv, 3), "beats": s["beats"],
                      "move": "hold" if punch else s["move"], "transition": s.get("transition"), "punch": punch, "section": "llm"})
    if errs:
        return None, errs
    if text["price"] is not None:
        last = shots[-1]
        g = pool.geos[last["photo"]]
        prev = {"src": last["photo"], "zoom": FR.zoom_of(g, last["crop"]), "centre": FR.centre_of(last["crop"]), "pw": FR.fitted(g)[0]}
        pf = price_frame(pool, prev, cfg, info)
        if pf is None:
            return None, ["price: no view is left for the price scene"]
        f, c, cv = pf
        shots.append({"block": "price", "frame": f["id"], "photo": f["photo"], "crop": c, "covered": round(cv, 3), "beats": raw.get("price_beats") or 0,
                      "move": "push", "transition": None, "punch": 0, "section": "price"})
    plan = {"mode": "multi", "hook_style": hs, "hook_beats": raw["hook_beats"], "hook": hook, "shots": shots, "end_card": raw["end_card"],
            "end_beats": raw["end_beats"], "drop_scene": raw.get("drop_shot"), "ribbon_scene": raw.get("ribbon_shot"), "variant": "llm"}
    if pool.camera:
        pool.camera.attach(plan, info, text)
    plan["watermark_scene"] = watermark_scene(plan, pool, info, cfg)
    return plan, []
