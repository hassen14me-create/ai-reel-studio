# The effects of a plan (storyboard version 8, storyboard/fx.py): the director dresses an accepted plan, it never judges one. Once the plan is chosen (the AI's, or the
# baseline) and its plain storyboard passes the engine, this module adds to every shot that can carry them a grade, a backdrop behind the cut-out dish, and events placed on
# the beats of the pack's music so that something new starts about every `event_every_s` seconds (the playbook's number): the shot's own camera move changing into another
# (a flow key), its callout, an ingredient's name, a light sweep, a grade shift, a focus shift, a change of background. The hook's text counts too (its headline and line come
# in as one phrase each). The engine checks all of it again (storyboard/fx.check: on a beat, one at a time, finished before the cut) and drops what breaks the rule; the director
# then tries the dressed storyboard through the engine's own check and falls back, step by step, to less (no camera chain, no extra texts, no events, none), so an effect can
# never cost the plan. Nothing here writes text: an ingredient's name is one the AI already wrote for a callout (writer.py), checked there.
#   dress(sb, plan, ctx, level) -> (storyboard, notes)      level 3 everything, 2 no camera chain, 1 only sweeps (no extra texts, no background, grade or focus shifts), 0 grade only
import copy
import math

from storyboard import fx as FX
from storyboard.photo import Camera
from storyboard.timeline import OPENING

from . import camera as CA
from . import frames as FR

LEVELS = (3, 2, 1, 0)
ORDER = ("ingredient", "move", "bg", "sweep", "grade", "focus")


class _Stub:                      # (a camera only reads its keys for its speed, so a photo's shape is not needed here)
    pw = ph = 1
    base = 1.0


def settings(cfg, pb):
    """The playbook's numbers for the effects, over the config's defaults."""
    S = pb["settings"]
    D = cfg["director"]["multi"]["playbook"]["defaults"]
    return {k: S.get(k, D.get(k)) for k in ("effects", "event_every_s", "grade", "vignette", "backdrops", "bg_change", "ingredient_texts", "light_sweep", "camera_chain", "focus_shift", "grade_shift",
                                            "table_layers", "turntable", "turn_degrees", "max_depth_moves")}


def depth_facts(checker, ids, mattes):
    """What the engine's gate (storyboard/depth.py) says about each photo, for the 3D moves: per photo index {"layers": (ok, why), "turn": (ok, why)} or None (no cut-out, or no dish
    found). The pictures are the checker's own (it loaded them and attached the cut-outs), and the result is kept on them, so the engine's later check does not do the work again."""
    from storyboard import depth as DP
    out = []
    for i, m in enumerate(mattes):
        ph = checker.photo if i == 0 else (checker.sources.get(ids[i]) or {}).get("photo")
        try:
            d = DP.assess(ph) if (m and ph is not None) else None
        except (ValueError, OSError):
            d = None
        out.append({"layers": d["layers"], "turn": d["turn"], "aspect": round(d["aspect"], 3)} if d else None)
    return out


def enabled(cfg, pb, fx):
    """Whether this video gets effects: the caller's say (True / False), else the playbook's `effects` line."""
    if fx is not None and fx != "auto":
        return bool(fx)
    return bool(pb["settings"].get("effects"))


# ---------- time ----------
def _grid(sc, i, beat, g0):
    """The beat times inside a scene, relative to its start (the hook's beats count from the music's start g0), and its length."""
    if i == 0:
        return [g0 + k * beat for k in range(sc["beats"])], g0 + sc["beats"] * beat
    return [k * beat for k in range(sc["beats"])], sc["beats"] * beat


def _hook_fixed(sc, info):
    """The hook's own text as it will come in (the engine's numbers, timeline.resolve): [(ref, a, b)] of the headline and of the line under it."""
    st, beat, g0 = info["style"], info["beat"], info["g0"]
    hs = sc.get("style", st["hooks"][0])
    if hs not in ("kinetic", "stamp", "calligraphy", "phrase"):
        h = st["defaults"]["hook"]
        n = len(sc["words"])
        last = h["pop_at"] + (n - 1) * h["pop_every"] + h["pop_len"]
        out = [(h["pop_at"], h["pop_at"], h["pop_at"] + max(last - h["pop_at"], 0.3))]
        if sc.get("sub"):
            out.append((h["sub_at"], h["sub_at"], h["sub_at"] + h["sub_len"]))
        return out
    h = st["defaults"][hs]
    g = g0
    while g < h["first_at"] - 1e-9:
        g += beat
    n = len(sc["words"])
    times = [g + k * beat for k in range(n)] if hs == "kinetic" else [g]
    land = times[-1] + (h["reveal"] if hs in ("calligraphy", "phrase") else 0)
    end = land if hs in ("calligraphy", "phrase") else times[-1] + h.get("pop_len", 0.3)
    out = [(times[0], times[0], times[0] + max(end - times[0], 0.3))]
    if sc.get("sub"):
        sub_at = land + h["sub_beats"] * beat
        out.append((sub_at, sub_at, sub_at + h["sub_len"]))
    return out


def _ok(ref, a, b, taken, dur, F):
    """Whether an event whose motion runs from a to b and which counts at `ref` (its beat) fits among the ones already placed ([(ref, a, b)]): the engine's rule
    (storyboard/fx.check) as the director applies it."""
    R = F["events"]
    if a < R["head_s"] - 1e-6 or b > dur - R["tail_s"] + 1e-6:
        return False
    return all(abs(ref - r) >= R["gap_s"] - 1e-6 and (b <= x + 1e-6 or y <= a + 1e-6) for r, x, y in taken)


# ---------- the camera chain ----------
def _at(keys, t):
    """(zoom, x, y) of a path of dict keys at t: the same speed rules as the engine's camera (photo.py), keys as {"at", "zoom", "focus", "ease"?}."""
    ks = [(k["at"], k["zoom"], k["focus"][0], k["focus"][1], 0, k.get("ease", "io")) for k in keys]
    z, x, y, _ = Camera(ks, _Stub())._interp(t)
    return z, x, y


def chain(geo, keys, t, kind, spot, cfg, flip):
    """The shot's path with a second move after the first: the first move carried to a point on its way (at the beat t, where the camera's change of move is centred),
    then a different one: after a push in a sideways glide (or a rise), after a pan or a rise a push in on the spot, after a pull back a pan. The change is a "flow" key
    (photo.py: no stop between the moves). None if the photo has no room for a second move that goes somewhere."""
    C, F = cfg["director"]["multi"]["camera"], cfg["director"]["multi"]["frames"]
    if len(keys) != 2:
        return None
    k0, k1 = keys
    dur = k1["at"]
    if not 0.9 <= t <= dur - 0.9:
        return None
    zm, xm, ym = _at(keys, t)
    zmax = geo["zmax"] - F["zoom_margin"]
    w, eh, oy = FR.fitted(geo)
    P = spot
    if kind in ("push_in",):
        d = 1 if flip else -1
        want_z, want_c = min(zm * 1.03, zmax), (xm + d * C["pan_span"] * w * 0.5, ym)
    elif kind in ("pull_back",):
        d = 1 if flip else -1
        want_z, want_c = zm, (xm + d * C["pan_span"] * w * 0.5, ym)
    else:
        want_z, want_c = min(zm * 1.16, zmax), (xm + (P[0] - xm) * 0.45, ym + (P[1] - ym) * 0.45)
    crop, _, zu = FR.cleared(geo, want_z, want_c, [], cfg)
    ze, ce = CA.zoom_key(geo, zu, F["zoom_margin"]), FR.centre_of(crop)
    move = math.hypot(ce[0] - xm, ce[1] - ym) / w
    if move < C["min_travel"] * 0.6 and abs(ze / zm - 1) < C["min_zoom_change"]:
        return None
    mid = {"at": round(t, 4), "focus": [round(xm, 1), round(ym, 1)], "zoom": CA.zoom_key(geo, zm, F["zoom_margin"]), "ease": "flow"}
    end = {"at": k1["at"], "focus": [round(ce[0], 1), round(ce[1], 1)], "zoom": ze, "ease": "lin"}
    first = dict(k0)
    first.pop("ease", None)
    return [first, mid, dict(end)]


def _on_screen(keys, P, t0, t1, geo, cfg):
    """Whether a spot stays inside the box an ingredient's name may sit beside (config callouts.ingredient_inside: wider than a callout's, which carries a dot and a line)
    from t0 to t1 on a path: its label then finds a place beside it."""
    C = cfg["director"]["multi"]["callouts"]
    x0, y0, x1, y1 = C["ingredient_inside"]
    wf = FR.fitted(geo)[0]
    for t in (t0, t0 + 0.45, (t0 + t1) / 2, t1):
        z, cx, cy = _at(keys, min(max(t, 0.0), keys[-1]["at"]))
        k = z * FR.W / wf
        sx, sy = FR.W / 2 + (P[0] - cx) * k, FR.H / 2 + (P[1] - cy) * k
        if not (x0 <= sx <= x1 and y0 <= sy <= y1):
            return False
    return True


# ---------- the 3D moves ----------
def _place3d(kind, grid, dur, taken, F, S, flip):
    """The 3D move (storyboard/depth.py: "layers" the table behind the dish, "turn" a top-down dish turning) at the first beat of the shot where the engine's rule lets it start, as an
    event {"type", "at", ...}, or None. A turn lasts up to depth.turn.len (a shorter shot turns it for less and by less, at the same speed)."""
    R, T = F["events"], F["depth"]["turn"]
    for t in sorted(grid):
        if t < R["head_s"] - 1e-6:
            continue
        if kind == "layers":
            ln = R["len"]["layers"]
        else:
            ln = min(T["len"], math.floor((dur - R["tail_s"] - t) * 10 + 1e-6) / 10)
            if ln < 2.0:
                return None
        if _ok(t, t, t + ln, taken, dur, F):
            if kind == "layers":
                return {"type": "layers", "at": round(t, 4)}
            deg = round(min(float(S["turn_degrees"]), T["max_deg"]) * ln / T["len"], 1)
            return {"type": "turn", "at": round(t, 4), "len": ln, "deg": deg, "dir": 1 if flip else -1}
    return None


# ---------- the dressing ----------
def _backdrop_for(S, matte, i, ctx):
    """What is behind the dish at the start of shot i: the playbook's list of backdrops in rotation (`motion` an animated one, `blur` the photo's own, blurred, `photo` as shot)."""
    kinds = list(S["backdrops"]) or ["photo"]
    if not matte:
        return "photo"
    kind = kinds[(i + ctx["variety"]) % len(kinds)]
    if kind == "motion":
        names = list(FX.config()["motion"]["presets"])
        return "motion:" + names[(i + ctx["variety"]) % len(names)]
    return kind if kind in ("photo", "blur", "soft") else "photo"


def _bg_target(cur, ctx, i):
    """Another backdrop to change to: a scene of this order if one is there, else another animated one, else the blur."""
    opts = []
    for b in ctx.get("backdrops") or []:
        opts.append("scene:" + b)
    names = list(FX.config()["motion"]["presets"])
    opts += ["motion:" + n for n in names]
    opts += ["blur"]
    opts = [o for o in opts if o != cur]
    return opts[(i + ctx["variety"]) % len(opts)] if opts else None


def dress(sb, plan, ctx, level=3):
    """The version-8 storyboard of a plan's plain storyboard `sb` (version 3 or 6, or 7 when its shots carry callouts), and the notes (what was placed, per scene).
    ctx: {"cfg", "info", "pb", "pool", "geos", "mattes" (per photo: the cut-out or None), "ids" (source id per photo), "variety", "backdrops" (ids of scenes kept for backdrops)}."""
    cfg, info, pb = ctx["cfg"], ctx["info"], ctx["pb"]
    S = settings(cfg, pb)
    F = FX.config()
    beat, g0 = info["beat"], info["g0"]
    sb = copy.deepcopy(sb)
    of = sb.get("of") if sb.get("version") == 7 else sb["version"]
    scenes = sb["scenes"]
    used = {k: 0 for k in ORDER}
    taken_labels = {c["label"] for sc in scenes for c in sc.get("callouts") or []}
    notes = {}
    depth = ctx.get("depth") or []
    prev3d, n3d = None, 0
    grade_on = S["grade"] in ("warm", "rich")
    for i, sc in enumerate(scenes):
        if sc["block"] not in ("hook", "shot") or sc.get("punch") or sc.get("src") == OPENING:
            continue
        pi = plan["hook"]["photo"] if i == 0 else plan["shots"][i - 1]["photo"]
        geo, matte = ctx["geos"][pi], ctx["mattes"][pi] is not None
        grid, dur = _grid(sc, i, beat, g0)
        fx = {}
        if grade_on:
            fx["grade"] = {"look": S["grade"], "vignette": F["grade"]["presets"][S["grade"]]["vignette"] if S["vignette"] else 0.0}
        elif S["vignette"]:
            fx["grade"] = {"look": "plain", "vignette": F["vignette"]["soft"]}
        d3 = depth[pi] if (level >= 2 and matte and pi < len(depth) and n3d < S["max_depth_moves"]) else None          # what the engine's gate says of this photo (None: no 3D move here)
        wants = []                                                                                              # the 3D moves this shot may take, the most wanted first; never the one the shot before had
        if d3:
            if S["turntable"] and sc["block"] == "shot" and d3["turn"][0] and prev3d != "turn":
                wants.append("turn")
            if S["table_layers"] and d3["layers"][0] and prev3d != "layers":
                wants.append("layers")
        events, taken = [], []
        fixed = _hook_fixed(sc, info) if i == 0 else []
        taken += fixed
        ev3 = None
        for w3 in wants:                                                                                        # the move goes early in the shot, so the table has time to lag
            ev3 = _place3d(w3, grid, dur, taken, F, S, (i + ctx["variety"]) % 2 == 0)
            if ev3:
                break
        back = "photo" if ev3 else (_backdrop_for(S, matte, i, ctx) if level >= 1 else "photo")                 # (a 3D move needs the table behind the dish: the photo's own backdrop)
        if back != "photo":
            fx["backdrop"] = back
        if ev3:
            events.append(ev3)
            taken.append((ev3["at"], ev3["at"], ev3["at"] + ev3.get("len", F["events"]["len"][ev3["type"]])))
            n3d += 1
        prev3d = ev3["type"] if ev3 else None
        keys = sc.get("camera")
        callouts = sc.get("callouts") or []
        if ev3 and ev3["type"] == "turn":                                                                       # a turning dish carries no callout: its labels would have to turn with it
            sc.pop("callouts", None)
            callouts = []
        every = float(S["event_every_s"])
        spare = [(s, si) for si, s in enumerate(ctx["pool"].camera.hints[pi]["spots"])] if ctx["pool"].camera else []
        spare = [(s, si) for s, si in spare if s.get("label") and s["label"] not in taken_labels]
        did_chain, callout_done, cur_back = False, not callouts, back
        k, tgt = 1, every
        while level >= 1 and tgt < dur:
            near = [g for g in sorted(grid, key=lambda g: (abs(g - tgt), g if (k + ctx["variety"] + i) % 2 else -g))[:3] if abs(g - tgt) <= every * 0.55]
            kinds = ["callout"] if not callout_done else sorted(ORDER, key=lambda x: (used[x], ORDER.index(x)))
            if i == 0:                                                     # the hook: its own text is two events already; a sweep, a shift or a change of background
                kinds = [x for x in kinds if x in ("sweep", "grade", "bg", "focus")]
            if ev3:                                                        # a 3D move keeps the photo's own backdrop and, for a turn, has no labels
                kinds = [x for x in kinds if x not in ("bg", "focus") and not (ev3["type"] == "turn" and x == "ingredient")]
            placed = None
            for kind in kinds:
                for t in near:
                    wd = min(F["flow"]["len"], t, dur - t)
                    win = ((t - wd / 2, t + wd / 2) if kind == "move" else (t, t + (1.0 if kind == "bg" else F["events"]["len"][kind])))
                    if not _ok(t, win[0], win[1], taken, dur, F):
                        continue
                    if kind == "callout":
                        if callouts[0]["until"] - t < 1.3:
                            continue
                        sc["callouts"] = [dict(c, at=round(t, 4)) for c in callouts]
                        callout_done, placed = True, "callout"
                    elif kind == "move" and level >= 3 and S["camera_chain"] and not did_chain and keys and sc["block"] == "shot":
                        new = chain(geo, sc["camera"], round(t, 4), plan["shots"][i - 1].get("camera_kind", "push_in"), geo["subject"]["focal"], cfg, (i + ctx["variety"]) % 2 == 0)
                        if new:
                            sc["camera"], keys, did_chain, placed = new, new, True, "move"
                    elif kind == "ingredient" and level >= 2 and S["ingredient_texts"] and keys and spare and i > 0:
                        for s, si in spare:
                            w_, h_ = geo["size"]
                            P = [round(s["x"] * w_, 1), round(s["y"] * h_, 1)]
                            if _on_screen(keys, P, t, t + F["ingredient"]["hold_s"], geo, cfg):
                                events.append({"type": "ingredient", "at": round(t, 4), "label": s["label"], "pt": P, "until": round(min(t + F["ingredient"]["hold_s"], dur - 0.5), 4)})
                                taken_labels.add(s["label"])
                                spare = [(a_, b_) for a_, b_ in spare if b_ != si]
                                placed = "ingredient"
                                break
                    elif kind == "bg" and level >= 2 and S["bg_change"] and matte:
                        to = _bg_target(cur_back, ctx, i)
                        if to:
                            events.append({"type": "bg", "at": round(t, 4), "to": to, "how": "fade" if (i + used["bg"]) % 2 == 0 else "wipe", "dir": 1 if (i + used["bg"]) % 4 < 2 else -1})
                            cur_back, placed = to, "bg"
                    elif kind == "sweep" and S["light_sweep"]:
                        events.append({"type": "sweep", "at": round(t, 4)})
                        placed = "sweep"
                    elif kind == "grade" and S["grade_shift"] and grade_on and level >= 2:
                        events.append({"type": "grade", "at": round(t, 4), "to": "rich" if S["grade"] == "warm" else "warm"})
                        placed = "grade"
                    elif kind == "focus" and S["focus_shift"] and matte and level >= 2 and cur_back in ("photo", "soft", "blur"):
                        events.append({"type": "focus", "at": round(t, 4), "to": "blur" if cur_back == "photo" else "sharp"})
                        cur_back, placed = ("blur" if cur_back == "photo" else "photo"), "focus"
                    if placed:
                        if placed != "callout":
                            used[placed] += 1
                        taken.append((t, win[0], win[1]))
                        break
                if placed:
                    break
            k += 1
            tgt = every * k
        if events:
            fx["events"] = events
        if fx:
            sc["fx"] = fx
            notes[i] = {"grade": fx.get("grade"), "backdrop": back, "events": [(e["type"], e["at"]) for e in events] + ([("move", keys[1]["at"])] if did_chain else [])
                        + ([("callout", sc["callouts"][0]["at"])] if sc.get("callouts") else [])}
    sb["version"], sb["of"] = 8, of
    sb["sources"] = list(sb["sources"]) + [b for b in ctx.get("backdrops") or [] if b not in sb["sources"] and any(
        isinstance(e.get("to"), str) and e["to"] == "scene:" + b for sc in scenes for e in (sc.get("fx") or {}).get("events", []))]
    return sb, notes
