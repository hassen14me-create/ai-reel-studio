# The cut-out look of a multi-shot plan (storyboard version 4). The planner (multi.py) decides what the video is made of exactly as it does
# for a photo: which views, in what order, how long, where the hook, the price and the offer go. This module then dresses that plan:
#   backgrounds   a few of the pack's code-drawn backgrounds (storyboard/stage.py), chosen by a seed made of the photos and the owner's copy, so
#                 two shops' videos do not look alike and the same input gives the same video; the background changes at each section of the
#                 video (hook and intro, main, the fast part), so consecutive shots do not look the same
#   camera        drift, rise, fall, slide-in from a side, orbit, push, pull: never the same move twice in a row, slides only on shots long
#                 enough to show them, at most `kinds` kinds of move in a video (the engine's mix rule)
#   the dish      the hook's dish punches in from small and lands on the first beat, then a light sweep crosses the frame; the dish drops or
#                 slides in at a change of background; it pops on the beat in the main and fast parts
# Nothing here writes text or a coordinate: it names backgrounds and moves from the pack's lists, and the engine's validator checks the result.
import hashlib
import json

from storyboard import stage as ST

from . import multi as MU


def seed_of(items, given, pack):
    """A whole number made of the photos' bytes, the owner's copy and the pack (so it differs from shop to shop and is the same for the same input)."""
    h = hashlib.sha256()
    for it in items:
        with open(it["path"], "rb") as f:
            h.update(f.read())
    h.update(json.dumps(given, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    h.update(pack.encode())
    return int(h.hexdigest()[:8], 16)


def pick_backgrounds(pack, seed, cfg, avoid=()):
    """The backgrounds one video uses, in order of use (distinct ones, a rotation through the pack's list from a seed-chosen start). avoid: ones the owner
    did not like: left out while the pack has others (a pack with nothing else left starts again)."""
    vs = [v for v in ST.variants(pack) if v not in avoid] or ST.variants(pack)
    n = min(len(vs), cfg["director"]["cutout"]["backgrounds"])
    start = seed % len(vs)
    step = 1 + (seed // 7) % max(len(vs) - 1, 1)
    while len(vs) > 1 and _gcd(step, len(vs)) != 1:
        step += 1
    return [vs[(start + k * step) % len(vs)] for k in range(n)]


def _gcd(a, b):
    while b:
        a, b = b, a % b
    return a


def style_plan(plan, info, cfg, n_slots, seed):
    """One record per scene (the hook, then each shot): {"bg": slot, "move", "enter", "pop", "sweep"} (None where not used)."""
    C = cfg["director"]["cutout"]
    beat = info["beat"]
    shots = plan["shots"]
    n = len(shots)
    out = [{"bg": 0, "move": "push", "enter": C["enter"]["hook"], "pop": None, "sweep": True}]
    slot, prev_sec, prev_move, switches = 0, "hook", "push", 0
    used = {"push"}
    for k, s in enumerate(shots, 1):
        sec = s.get("section") or "main"
        if sec == "llm":
            sec = "intro" if k == 1 else ("fast" if k > 0.6 * n else "main")
        dur = s["beats"] * beat
        if s["block"] == "price":
            out.append({"bg": slot, "move": "push", "enter": None, "pop": None, "sweep": True})
            continue
        switched = False
        if sec != prev_sec and prev_sec != "hook" and n_slots > 1:
            slot = (slot + 1) % n_slots
            switched = True
        prev_sec = sec
        group = "fast" if sec == "fast" else ("intro" if sec == "intro" else "main")
        if s.get("punch"):
            move = "hold"
        else:
            cands = [m for m in C["moves"][group] if m != prev_move and (dur >= C["moves"]["min_slide_s"] or not m.startswith("slide"))]
            if len(used) >= C["moves"]["kinds"]:
                cands = [m for m in cands if m in used] or cands[:1]
            move = cands[(seed + k) % len(cands)] if cands else "push"
            used.add(move)
        prev_move = move if move != "hold" else prev_move
        enter = None
        if switched and dur >= C["enter"]["min_s"] and not s.get("punch"):
            enter = C["enter"]["switch"][switches % len(C["enter"]["switch"])]
            switches += 1
        pop = None
        if not s.get("punch") and move != "hold":
            pop = C["pop"].get(group)
            if pop == 2 and k % 2:
                pop = None
        out.append({"bg": slot, "move": move, "enter": enter, "pop": pop, "sweep": plan.get("drop_scene") == k or None})
    return out


def source_id(photo, slot):
    """The id of the source for photo number `photo` on background number `slot`: the same whatever the plan, so one validator serves every plan."""
    return "p%db%d" % (photo, slot)


def assemble(plan, text, pool, info, cfg, source, styled, bgs, seed):
    """The version-4 storyboard for a styled plan, and the ids of the sources it uses ({(photo, bg slot): id}, "main" first)."""
    ids_of = {}

    def sid(photo, slot):
        ids_of.setdefault((photo, slot), source_id(photo, slot))
        return ids_of[(photo, slot)]

    sb = MU.assemble(plan, text, pool, info, cfg, source, ["p%d" % i for i in range(len(pool.geos))])
    photos = [plan["hook"]["photo"]] + [s["photo"] for s in plan["shots"]]
    scenes = sb["scenes"]
    for sc, ph, st in zip(scenes[:-1], photos, styled):
        sc["src"] = sid(ph, st["bg"])
        if sc["block"] == "hook" or not sc.get("punch"):
            sc["move"] = st["move"]
        for k in ("enter", "pop"):
            if st.get(k):
                sc[k] = st[k]
        if st.get("sweep"):
            sc["sweep"] = True
    sb["version"] = 4
    sb["sources"] = [i for i in ids_of.values()]
    sb["stages"] = {i: {"bg": bgs[slot], "seed": seed % 997 + slot} for (ph, slot), i in ids_of.items()}
    sb["note"] = "made by studio.director (%s pack, cut-out look, %s)" % (info["pack"], source)
    return sb, ids_of


def job_sources(ids_of, geos):
    """The job's sources for a version-4 storyboard: every source id (the dish's cut-out and where it stands on its stage)."""
    out = {}
    for (ph, slot), i in ids_of.items():
        g = geos[ph]
        out[i] = {"kind": "cutout", "photo": g["path"], "cutout": g["cutout"]["png"], "place": g["cutout"]["place"], "analysis": g["analysis"]}
    return out
