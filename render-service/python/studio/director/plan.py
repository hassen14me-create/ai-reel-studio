# The plan: which scenes, how long (in beats of the pack's music), which camera, which transitions, which end card; and the storyboard
# built from a plan and the placed text. The deterministic baseline makes candidate plans (richest first) for a target length and
# the director keeps the first the engine accepts; the LLM layer returns a plan in the same shape. A plan holds no text:
#   {"hook_style", "hook_beats", "scenes": [{"block", "beats", "focus", "move", "transition"}], "end_card", "end_beats", "ribbon_scene"}
# Blocks used: hook, closeup, overview, punch, price, end_card. The others (spotlight, split, list) print an item's name or lines
# of text the owner did not give, so a director that writes no text cannot use them.
import math

from storyboard.ease import drop_end
from storyboard.sound.arrange import load_pack
from storyboard.timeline import load_style

FOCUS = ("main", "detail_1", "detail_2", "plate")
MID = ("closeup", "overview", "punch", "price")
MOVES = {"closeup": ("push", "drift", "tilt", "focus"), "overview": ("pull", "tilt", "drift")}      # timeline.MOVES, minus what needs room


def pack_info(pack):
    """What the plan needs of a pack: the engine's style with its limits and rules, the beat of its music and where the beat grid starts."""
    band = load_pack(pack)
    return {"pack": pack, "style": load_style("food", {"pack": pack}), "beat": 60 / band["bpm"], "g0": band.get("start", 0.0)}


def beat_range(info, block):
    """How many beats a scene of this block may last in this pack: the engine's seconds, the pack's min and max beats (the hook's
    beats count from the grid's start); None if no number fits."""
    st, beat, g0 = info["style"], info["beat"], info["g0"]
    d0, d1 = st["limits"]["dur"][block]
    off = g0 if block == "hook" else 0.0
    R = st["rules"]
    lo = max(math.ceil((d0 - off) / beat - 1e-9), math.ceil(R["min_beats"] - off / beat - 1e-9), 1)
    hi = math.floor((d1 - off) / beat + 1e-9)
    if block not in ("hook", "end_card"):
        hi = min(hi, R["max_beats"])
    if block == "punch":
        lo = max(lo, 4)                                   # three steps on the beat need room
    return (lo, hi) if lo <= hi else None


def hook_range(info, style, text):
    """Beats of the hook for a hook style and these texts: the pack's range, but long enough that the last word and the line under it
    stay on screen the rules' min_readable seconds (the numbers timeline.resolve reads); None if this style cannot fit them."""
    r = beat_range(info, "hook")
    if r is None:
        return None
    st, beat, g0 = info["style"], info["beat"], info["g0"]
    need, n = st["rules"]["min_readable"], len(text["words"])
    if style in ("kinetic", "stamp", "calligraphy", "phrase"):
        h = st["defaults"][style]
        g = g0
        while g < h["first_at"] - 1e-9:
            g += beat
        times = [g + k * beat for k in range(n)] if style == "kinetic" else [g]
        land = times[-1] + (h["reveal"] if style in ("calligraphy", "phrase") else 0)
        last, sub_at = land, land + h["sub_beats"] * beat
    else:
        h = st["defaults"]["hook"]
        last, sub_at = h["pop_at"] + (n - 1) * h["pop_every"], h["sub_at"]
    t = max(last + need, (sub_at + need) if text["sub"] else 0) + h["exit_len"]
    lo = max(r[0], math.ceil((t - g0) / beat - 1e-9))
    m = info.get("min_shot_s") or 0                    # the playbook's shortest opening shot (the hook is also the hero shot): as long as it asks, as far as the pack's longest hook allows
    if m and lo <= r[1]:
        lo = min(max(lo, math.ceil((m - g0) / beat - 1e-9)), r[1])
    return (lo, r[1]) if lo <= r[1] else None


def price_range(info, text):
    """Beats of a price scene: the badge comes in, the digits drop (or slam) in, and the price stays min_readable seconds before the
    scene ends (the numbers timeline.resolve reads); None if the pack's longest price scene is too short."""
    r = beat_range(info, "price")
    if r is None:
        return None
    st = info["style"]
    d = st["defaults"]["price"]
    end = d["digits_at"] + d["slam_len"] if st["prices"][0] == "slam" else drop_end(text["price"] or "", d["digits_at"], d["every"])
    lo = max(r[0], math.ceil((end + st["rules"]["min_readable"] + d["out"]) / info["beat"] - 1e-9))
    return (lo, r[1]) if lo <= r[1] else None


def duration(info, plan):
    return info["g0"] + info["beat"] * (plan["hook_beats"] + sum(s["beats"] for s in plan["scenes"]) + plan["end_beats"])


def abilities(info, geo):
    """What this photo and pack allow: a close view needs room to zoom (and push a little), a punch-in needs three steps (or two)."""
    st, zmax, drift = info["style"], geo["zmax"], geo["drift"]
    return {"closeup": "closeup" in st["blocks"] and zmax - drift >= 1.1, "overview": "overview" in st["blocks"],
            "punch": "punch" in st["blocks"] and zmax >= 1.35, "price": "price" in st["blocks"],
            "punch_steps": 3 if zmax >= 1.5 else 2}


def allocate(info, kinds, target, P, over=None):
    """Beats for each scene (kinds: hook, the middle blocks, end_card) so the video lasts as near the target as the ranges allow: every
    scene starts at its fewest beats and the one furthest below its preferred length gets the next beat, while that gets nearer."""
    beat, g0 = info["beat"], info["g0"]
    rng = [beat_range(info, k) for k in kinds]
    for i, r in (over or {}).items():                  # ranges that depend on the text: the hook's, the price's
        rng[i] = r
    if any(r is None for r in rng):
        return None
    n = [lo for lo, _ in rng]
    pref = {"hook": P["hook_pref_s"], "end_card": P["end_pref_s"]}
    soft = [min(max(round(pref.get(k, P["mid_pref_s"]) / beat), lo), hi) for k, (lo, hi) in zip(kinds, rng)]
    total = lambda: g0 + beat * sum(n)
    while True:
        open_ = [i for i in range(len(n)) if n[i] < rng[i][1]]
        if not open_:
            break
        below = [i for i in open_ if n[i] < soft[i]]
        i = min(below, key=lambda j: n[j] / soft[j]) if below else min(open_, key=lambda j: n[j] / rng[j][1])
        if abs(total() + beat - target) >= abs(total() - target):
            break
        n[i] += 1
    return n


def end_card_of(info, cfg):
    cards = [c for c in info["style"]["end_cards"] if c != "phone"]           # the phone card is the number; the director has none
    want = cfg["director"]["plan"]["end_card"]
    return want if want in cards else cards[0]


# Orders of the middle scenes and which of two close views looks at the middle of the dish: the engine's mix rules (the camera must not
# move the same way twice in a row, a punch follows the hook or an overview, ...) refuse some orders for some photos, so there are several.
ORDERS = (("C1", "O1", "P", "C2", "X", "O2"), ("O1", "P", "C1", "C2", "X", "O2"), ("C1", "X", "O1", "P", "C2", "O2"))
FOCI = ({"C1": "main", "C2": "detail_1", "P": "main"}, {"C1": "detail_1", "C2": "main", "P": "main"})


def candidate_plans(info, geo, text, cfg, target):
    """The deterministic baseline: every plan worth trying for a target length (the scene counts, in several orders, with and without a
    transition, each hook style the text fits), each with beats that make the video last as near the target as the pack's limits
    allow. The caller keeps the nearest the engine accepts, best-liked first (the scene count that suits the length, then fewer,
    then more)."""
    P = cfg["director"]["plan"]
    st, can = info["style"], abilities(info, geo)
    has_price, has_offer = text["price"] is not None, text["ribbon"] is not None
    allowed = {"C1": can["closeup"], "C2": can["closeup"], "O1": can["overview"], "O2": can["overview"], "P": can["punch"], "X": can["price"] and has_price}
    prio = [s for s in (["C1"] + (["X"] if has_price else []) + ["O1", "P", "C2", "O2"]) if allowed[s]]
    kmin = 2 if (has_price or has_offer) else 1
    kmax = min(len(prio), st["limits"]["scenes"][1] - 2)
    if kmax < kmin:
        return
    kpref = min(max(round((target - P["hook_pref_s"] - P["end_pref_s"]) / P["mid_pref_s"]), kmin), kmax)
    ks = [kpref] + list(range(kpref - 1, kmin - 1, -1)) + list(range(kpref + 1, kmax + 1))
    block = {"C1": "closeup", "C2": "closeup", "O1": "overview", "O2": "overview", "P": "punch", "X": "price"}
    trans = P["transition"].get(info["pack"])
    md = st["moves_default"]
    move_modes = ["pack"] if (md.get("closeup") == "push" and md.get("overview") == "pull") else ["pack", "push_pull"]   # sweets glides and tilts
    for hs in text["hook_styles"]:
        hr = hook_range(info, hs, text)
        if hr is None:
            continue
        for k in ks:
            chosen = set(prio[:k])
            if has_price and "X" not in chosen:
                continue
            seen = set()
            for order in ORDERS:
                seq = [s for s in order if s in chosen]
                if tuple(seq) in seen:
                    continue
                seen.add(tuple(seq))
                for fv in (FOCI if {"C1", "C2"} & set(seq) else FOCI[:1]):
                    for use_t in ((True, False) if k >= 2 and trans in st["transitions"] else (False,)):
                        kinds = ["hook"] + [block[s] for s in seq] + ["end_card"]
                        over = {0: hr}
                        if has_price:
                            over[1 + seq.index("X")] = price_range(info, text)
                        n = allocate(info, kinds, target, P, over)
                        if n is None:
                            continue
                        for mm in move_modes:
                            scenes = [{"block": block[s], "beats": b, "focus": fv.get(s, "plate"), "move": None, "transition": None}
                                      for s, b in zip(seq, n[1:-1])]
                            if use_t and not (scenes[1]["block"] == "overview" and geo["zmax"] < P["overview_zoom_start"]):
                                scenes[1]["transition"] = trans
                            yield {"hook_style": hs, "hook_beats": n[0], "scenes": scenes, "end_card": end_card_of(info, cfg),
                                   "end_beats": n[-1], "ribbon_scene": 2 if has_offer else None, "moves": mm}


def check_plan(plan, info, geo, text, cfg, target):
    """What is wrong with a plan (the LLM's, mostly) before the engine sees it: blocks and parameters the pack or the photo does not
    have, beats outside the pack's ranges, the owner's price or offer left out (or invented), a length off the target."""
    D, st, can = cfg["director"], info["style"], abilities(info, geo)
    errs = []
    if plan["hook_style"] not in text["hook_styles"]:
        errs.append("hook_style: %s (this headline fits %s)" % (plan["hook_style"], ", ".join(text["hook_styles"])))
    for what, beats, r in (("hook_beats", plan["hook_beats"], hook_range(info, plan["hook_style"], text) or beat_range(info, "hook")),
                           ("end_beats", plan["end_beats"], beat_range(info, "end_card"))):
        if not r[0] <= beats <= r[1]:
            errs.append("%s: %d, %s allows %d-%d" % (what, beats, "the %s hook with this text" % plan["hook_style"] if what == "hook_beats" else "the end card", *r))
    if plan["end_card"] not in st["end_cards"] or plan["end_card"] == "phone":
        errs.append("end_card: %s (choose from %s)" % (plan["end_card"], ", ".join(c for c in st["end_cards"] if c != "phone")))
    if not 1 <= len(plan["scenes"]) <= st["limits"]["scenes"][1] - 2:
        errs.append("scenes: 1 to %d middle scenes" % (st["limits"]["scenes"][1] - 2))
    for i, s in enumerate(plan["scenes"]):
        b, w = s["block"], "scenes[%d]" % i
        if b not in MID or not can.get(b) or b not in st["blocks"]:
            errs.append("%s.block: %s is not available for this pack and photo (available: %s)" % (w, b, ", ".join(x for x in MID if can.get(x))))
            continue
        r = (price_range(info, text) if b == "price" else beat_range(info, b)) or (1, 0)
        if not r[0] <= s["beats"] <= r[1]:
            errs.append("%s.beats: %d, a %s lasts %d-%d beats in this pack%s" % (w, s["beats"], b, *r, " (with this price)" if b == "price" else ""))
        if s.get("move") is not None and (s["move"] not in MOVES.get(b, ()) or s["move"] not in st["moves"]):
            errs.append("%s.move: %s is not a move of a %s in this pack" % (w, s["move"], b))
        if s.get("transition") is not None and s["transition"] not in st["transitions"]:
            errs.append("%s.transition: %s (this pack: %s)" % (w, s["transition"], ", ".join(st["transitions"])))
    blocks = [s["block"] for s in plan["scenes"]]
    want_price = text["price"] is not None
    if blocks.count("price") != (1 if want_price else 0):
        errs.append("price: %s" % ("exactly one price scene, the owner typed a price" if want_price else "no price scene, the owner typed no price"))
    rs = plan["ribbon_scene"]
    if text["ribbon"] is None and rs is not None:
        errs.append("ribbon_scene: null, the owner typed no offer")
    if text["ribbon"] is not None and (not isinstance(rs, int) or not 2 <= rs <= len(plan["scenes"])):
        errs.append("ribbon_scene: the number of a middle scene from 2 to %d (the hook is scene 0), the owner typed an offer" % len(plan["scenes"]))
    tol = D["length"]["tolerance_beats"]
    n = plan["hook_beats"] + sum(s["beats"] for s in plan["scenes"]) + plan["end_beats"]
    want = round((target - info["g0"]) / info["beat"])
    fewest = ((hook_range(info, plan["hook_style"], text) or beat_range(info, "hook"))[0] + beat_range(info, "end_card")[0]
              + sum(((price_range(info, text) if s["block"] == "price" else beat_range(info, s["block"])) or (0, 0))[0] for s in plan["scenes"]))
    if abs(n - want) > tol and not (want < fewest and n <= fewest + tol):      # a target below what these scenes can do is met as near as they can
        errs.append("length: the beats add up to %d, they must add up to %d (give or take %g)" % (n, want, tol))
    return errs


def zoom_set(zmin, zmax, drift, P):
    """The zooms this photo allows (each within the engine's range; a push also drifts a little further in)."""
    return {"close": max(zmin, min(P["closeup_zoom"], zmax - drift)), "detail": max(zmin, min(P["detail_zoom"], zmax - drift)),
            "hook": max(zmin, min(P["hook_zoom"], zmax)), "ov_end": max(zmin, min(P["overview_zoom_end"], zmax))}


def assemble(plan, text, geo, info, cfg, source):
    """The storyboard (version 2) for a plan and the placed text: only strings the owner gave, in the slots they belong to."""
    P = cfg["director"]["plan"]
    st, z = info["style"], zoom_set(geo["zmin"], geo["zmax"], geo["drift"], P)
    mids = plan["scenes"]
    first = mids[0]
    if first["block"] == "punch":
        hook_cam = {"at": 0, "focus": "plate", "zoom": 1.0}                    # a punch-in punches in from a wide shot
    else:
        hook_cam = {"at": 0, "focus": geo["hook_focus"], "zoom": z["hook"]}      # the dish low in the frame, under the hook's text
    hook = {"block": "hook", "beats": plan["hook_beats"], "style": plan["hook_style"], "words": list(text["words"]), "camera": [hook_cam]}
    if text["sub"]:
        hook["sub"] = text["sub"]
    scenes = [hook]
    for s in mids:
        b = s["block"]
        sc = {"block": b, "beats": s["beats"]}
        if b == "closeup":
            sc.update(focus=s["focus"], zoom=round(z["detail"] if s["focus"].startswith("detail") else z["close"], 4))
        elif b == "overview":
            sc["zoom_end"] = round(z["ov_end"], 4)
        elif b == "punch":
            sc.update(focus="main" if s["focus"] == "plate" else s["focus"], steps=abilities(info, geo)["punch_steps"])
        elif b == "price":
            sc.update(price=text["price"], style=st["prices"][0])
            if text["unit"]:
                sc["unit"] = text["unit"]
        if s.get("move"):
            sc["move"] = s["move"]
        elif plan.get("moves") == "push_pull" and b in ("closeup", "overview"):
            sc["move"] = "push" if b == "closeup" else "pull"                    # not the pack's own glide and tilt
        if s.get("transition") and s["transition"] != "move":
            sc["in"] = s["transition"]
        scenes.append(sc)
    end = {"block": "end_card", "beats": plan["end_beats"], "cta": text["cta"]}
    if text["summary"]:
        end["summary"] = text["summary"]
    scenes.append(end)
    overlays = [{"type": "watermark"}]
    if text["ribbon"] is not None and plan["ribbon_scene"] is not None:
        overlays.append({"type": "ribbon", "text": text["ribbon"], "scene": plan["ribbon_scene"]})
    return {"version": 2, "style": "food", "note": "made by studio.director (%s pack, %s)" % (info["pack"], source), "typed": text["typed"],
            "scenes": scenes, "overlays": overlays}
