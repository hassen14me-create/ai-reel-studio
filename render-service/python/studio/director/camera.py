# Camera paths: every shot of a multi-shot video moves, the way an operator moves a camera by hand over a photo (push in on the hero piece, pan across the
# texture, pull back to the whole dish, rise or fall between two parts), as the shot's own keyframes ("camera" on a version-3 shot or hook: timeline.py), not as a
# fixed crop with a 7 % push. The paths come from hints per photo: spots (the parts worth a look, in fractions of the photo) and an ordered list of moves
# (kind + spot). The hints are the camera step's (a vision model looked at the photo: studio/camera_step.py) or, with no model (or when it failed), the
# geometry's own: the vision step's focal point and box, with a fixed order of moves (config director.multi.camera.cycle). Both end in the same paths, so a plan
# is never static: the fallback moves too.
#   Planner(geos, cfg, hints).attach(plan, info, text) puts "camera" (a keyframe list in the photo's pixels) on the hook and on every plain shot of a plan; a price
#   scene and a punch-in keep their own camera (they already move), and a path the photo cannot carry (a narrow photo that cannot zoom, a path that would
#   not move) leaves that shot with the classic crop and its push or pull.
import math

from . import frames as FR

KINDS = ("push_in", "pull_back", "pan_left", "pan_right", "rise", "fall")


# ---------- hints ----------
def default_hints(geo, cfg):
    """Spots and moves from the geometry alone: the focal point and the points of the dish's box (frames' detail offsets), the moves in the config's order."""
    C, F = cfg["director"]["multi"]["camera"], cfg["director"]["multi"]["frames"]
    w, h = geo["size"]
    x0, y0, x1, y1 = geo["subject"]["box"]
    fx, fy = geo["subject"]["focal"]
    spots = [{"what": "the focal point", "x": fx / w, "y": fy / h}]
    for ox, oy in F["detail_offsets"]:
        spots.append({"what": "a part of the dish", "x": (x0 + ox * (x1 - x0)) / w, "y": (y0 + oy * (y1 - y0)) / h})
    moves = [{"kind": k, "spot": s % len(spots)} for k, s in C["cycle"]]
    return {"source": "default", "spots": spots, "moves": moves}


def hints_from_vision(data):
    """The camera step's answer as hints (its spots are already fractions of the photo)."""
    return {"source": "vision", "spots": [dict(s) for s in data["spots"]], "moves": [dict(m) for m in data["moves"]]}


AXIS = {"pan_left": "side", "pan_right": "side", "rise": "lift", "fall": "lift"}
OPPOSITE = {"pan_left": "pan_right", "pan_right": "pan_left", "rise": "fall", "fall": "rise"}


def alternate(kind, last_axis):
    """A pan or a rise that goes the way the video's last one went goes the other way: the camera does not sweep the same way all through."""
    return OPPOSITE[kind] if last_axis.get(AXIS.get(kind)) == kind else kind


# ---------- geometry of one path ----------
def _lerp(a, b, t):
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]


def _fit(lo, hi, centre, d):
    """(a, b), b - a = d (less when the room [lo, hi] is smaller), centred on `centre` as far as the room allows."""
    d = min(d, max(hi - lo, 0.0))
    a = min(max(centre - d / 2, lo), hi - d)
    return a, a + d


def _levels(geo, C, margin):
    """The zooms a path may use for this photo: (wide, close, pan), inside what the photo allows (its zoom ceiling, less the director's margin), or None when it
    allows too little to move at all."""
    zmax = geo["zmax"] - margin
    lo = max(geo.get("zmin", 1.0), 1.0)
    if zmax < lo * (1 + C["min_zoom_change"]):
        return None
    cl = lambda z: min(max(z, lo), zmax)
    return cl(C["zoom_wide"]), cl(C["zoom_close"]), cl(C["zoom_pan"])


def path_ends(geo, kind, P, levels, C):
    """[(zoom, centre)] of a path's start and end, before the text zones are considered (the photo's pixels)."""
    w, eh, oy = FR.fitted(geo)
    q = geo["subject"]["plate"]
    wide, close, pan = levels
    near = _lerp(q, P, C["wander"])
    if kind == "push_in":
        return [(wide, near), (close, P)]
    if kind == "pull_back":
        return [(close, P), (wide, near)]
    ww = w / pan
    wh = ww * 16 / 9
    if kind in ("pan_left", "pan_right"):
        a, b = _fit(ww / 2, w - ww / 2, P[0], C["pan_span"] * w)
        ends = [(pan, [a, P[1]]), (pan, [b, P[1]])]
    else:                                                      # rise / fall: in fitted rows, then back to the photo's
        a, b = _fit(wh / 2, eh - wh / 2, P[1] + oy, C["rise_span"] * eh)
        ends = [(pan, [P[0], b - oy]), (pan, [P[0], a - oy])]      # (the camera starts low and climbs: a rise)
    if kind in ("pan_left", "fall"):
        ends.reverse()
    return ends


def travel(geo, a, b):
    """How much a path moves: (the share of the photo's width its centre travels, its zoom change as a ratio - 1)."""
    (za, ca), (zb, cb) = a, b
    return math.hypot(cb[0] - ca[0], cb[1] - ca[1]) / geo["size"][0], abs(zb / za - 1)


def make_path(geo, kind, P, cfg, dur, zones=(), lateral=False):
    """The keyframes of one move of one photo, or None when the photo cannot carry it (too little zoom or room, so it would hardly move):
    [{"at", "focus", "zoom", "ease"?}] in the photo's pixels, both ends placed by frames.cleared (inside the photo, the dish out of the text zones)."""
    C, F = cfg["director"]["multi"]["camera"], cfg["director"]["multi"]["frames"]
    levels = _levels(geo, C, F["zoom_margin"])
    if levels is None:
        return None
    ends = []
    for z, c in path_ends(geo, kind, P, levels, C):
        crop, cov, zu = FR.cleared(geo, z, c, list(zones), cfg, lateral)          # (no zones: just the window, kept inside the photo)
        ends.append((zu, FR.centre_of(crop)))
    tr, dz = travel(geo, *ends)
    pan = kind not in ("push_in", "pull_back")
    if not (tr >= C["min_travel"] if pan else (dz >= C["min_zoom_change"] or tr >= C["min_travel"])):
        return None
    key = lambda t, zc, ease=None: {"at": round(t, 4), "focus": [round(zc[1][0], 1), round(zc[1][1], 1)], "zoom": zoom_key(geo, zc[0], F["zoom_margin"]),
                                    **({"ease": ease} if ease else {})}
    return [key(0.0, ends[0]), key(dur, ends[1], C["ease"][kind])]


def zoom_key(geo, z, margin):
    """A keyframe's zoom: inside what the photo allows (the engine's limits, less the director's margin), cut to 4 decimals downward."""
    return math.floor(min(max(z, max(geo.get("zmin", 1.0), 1.0)), geo["zmax"] - margin) * 1e4) / 1e4


def start_end(path):
    """The framing {zoom, centre} of the first and the last keyframe of a path."""
    return [{"zoom": k["zoom"], "centre": k["focus"]} for k in (path[0], path[-1])]


# ---------- the planner ----------
class Planner:
    """The camera paths of a plan's shots. hints: one {"source", "spots", "moves"} per photo (None for a photo: the geometry's own)."""

    def __init__(self, geos, cfg, hints=None, settings=None, variety=0, callouts=True):
        """settings: the playbook's numbers (playbook.load()["settings"]; default: the config's); variety: how many videos the shop has had, which rotates the moves
        (the playbook's "variety"); callouts: put ingredient labels on the detail shots (when the spots carry a "label")."""
        self.geos, self.cfg = geos, cfg
        self.settings = settings or cfg["director"]["multi"]["playbook"]["defaults"]
        self.variety, self.callouts = variety if self.settings.get("variety", True) else 0, callouts
        self.hints = [(hints[i] if hints and i < len(hints) and hints[i] else None) or default_hints(g, cfg) for i, g in enumerate(geos)]

    def without_callouts(self):
        """The same planner without the labels (the director's second try when the engine finds no place for them)."""
        return Planner(self.geos, self.cfg, self.hints, self.settings, self.variety, callouts=False)

    def _hero(self, plan):
        """The hero shot (1-based): the first plain shot, unless the playbook's hero_in_hook says the hook is also the hero shot (then there is none: every plain shot is a detail
        shot or a quick one)."""
        if self.settings.get("hero_in_hook"):
            return None
        return next((k for k, s in enumerate(plan["shots"], 1) if s["block"] == "shot"), None)

    def _labelled(self, photo):
        return any(s.get("label") for s in self.hints[photo]["spots"])

    def details(self, plan, info):
        """The shots (1-based) that carry a callout: the playbook's detail_shots (and callouts_per_video) of the plain shots that last callout_min_shot_beats or more,
        not the hero shot (the first), the punch-in or the shot with the ribbon, longest first, on photos that have a label to show."""
        S = self.settings
        if not self.callouts:
            return set()
        first = self._hero(plan)
        cand = [k for k, s in enumerate(plan["shots"], 1) if s["block"] == "shot" and not s.get("punch") and k != first and s["beats"] >= S["callout_min_shot_beats"]
                and plan.get("ribbon_scene") != k and self._labelled(s["photo"])]
        return set(sorted(sorted(cand, key=lambda k: (-plan["shots"][k - 1]["beats"], k))[:min(S["detail_shots"][1], S["callouts_per_video"])]))

    def _moves_for(self, photo, allowed, labelled, used=()):
        """The moves this photo can make for a kind of shot: the model's own, in its order, that the playbook allows for it, then every allowed kind on every spot (labelled
        spots only for a detail shot, and not a label this video already shows when another is left)."""
        h = self.hints[photo]
        spots = h["spots"]
        ok = lambda m: not labelled or (spots[m["spot"] % len(spots)].get("label") and spots[m["spot"] % len(spots)]["label"] not in used)
        out = [m for m in h["moves"] if m["kind"] in allowed and ok(m)]
        for kind in allowed:
            for si in range(len(spots)):
                m = {"kind": kind, "spot": si}
                if m not in out and ok(m):
                    out.append(m)
        return out

    def _feasible(self, photo, path, P, dur, info):
        """Whether a callout on this spot has room: through the path's camera (interpolated evenly between its keyframes) the spot stays inside the screen box `keep_inside`
        at the times the engine looks at it (a little after the pop-in, the middle, the end), so the label can sit beside it inside the safe zone."""
        C = self.cfg["director"]["multi"]["callouts"]
        g = self.geos[photo]
        at = max(0, math.ceil(C["arrive"] / info["beat"] - 1e-9)) * info["beat"]
        until = dur - C["leave"]
        a, b = path[0], path[-1]
        x0, y0, x1, y1 = C["keep_inside"]
        seen = []
        for t in (at, min(until, at + 0.45), (at + until) / 2, until):
            f = min(max(t / dur, 0.0), 1.0)
            z, cx, cy = a["zoom"] + (b["zoom"] - a["zoom"]) * f, a["focus"][0] + (b["focus"][0] - a["focus"][0]) * f, a["focus"][1] + (b["focus"][1] - a["focus"][1]) * f
            k = z * FR.W / FR.fitted(g)[0]
            sx, sy = FR.W / 2 + (P[0] - cx) * k, FR.H / 2 + (P[1] - cy) * k
            if not (x0 <= sx <= x1 and y0 <= sy <= y1):
                return False
            seen.append((sx, sy))
        return math.dist(seen[0], seen[-1]) <= C["max_drift"]          # (a label rides with its dot: a dot that sweeps across the screen takes its pill out of the safe zone)

    def _callout(self, info, dur, P, label):
        """The callout of a detail shot: its dot on the spot, popping in on the shot's first beat, leaving a moment before the cut; None when the shot is too short to read it."""
        C = self.cfg["director"]["multi"]["callouts"]
        at = max(0, math.ceil(C["arrive"] / info["beat"] - 1e-9)) * info["beat"]
        until = round(dur - C["leave"], 3)
        if until - at < info["style"]["rules"]["min_readable"] + 0.05:
            return None
        return [{"pt": [round(P[0], 1), round(P[1], 1)], "label": label, "at": round(at, 3), "until": until}]

    def _spot(self, i, spot):
        g, h = self.geos[i], self.hints[i]
        s = h["spots"][spot % len(h["spots"])]
        return [s["x"] * g["size"][0], s["y"] * g["size"][1]], s.get("what", "")

    def _same_direction(self, prev2, prev1, now):
        """The engine's rule on three scenes in a row on one photo: the starts' two moves must not point the same way (timeline._mix_rules)."""
        R = self.cfg["director"]["multi"]["camera"]
        a = (prev1[0] - prev2[0], prev1[1] - prev2[1])
        b = (now[0] - prev1[0], now[1] - prev1[1])
        la, lb = math.hypot(*a), math.hypot(*b)
        if la < R["min_move_px"] or lb < R["min_move_px"]:
            return False
        ang = math.degrees(math.acos(max(-1, min(1, (a[0] * b[0] + a[1] * b[1]) / (la * lb)))))
        return ang < R["same_direction_deg"]

    def attach(self, plan, info, text):
        """Put a camera path on the hook and on every plain shot of the plan (in place); returns the plan. Each shot takes the next move of its photo's list
        (starting at the plan's variant, so the candidates differ), never the same kind as the shot before when another is left, and never a path that starts
        where the shot before it on the same photo ended or that goes the same way twice."""
        F = self.cfg["director"]["multi"]["frames"]
        beat, g0 = info["beat"], info["g0"]
        cursor = [(plan.get("variant") if isinstance(plan.get("variant"), int) else 0) + self.variety] * len(self.geos)
        details = self.details(plan, info)
        first = self._hero(plan)
        hook = plan["hook"]
        hook.pop("camera", None)
        hp = self._hook_path(hook, plan, info, text, g0 + plan["hook_beats"] * beat)
        if hp:
            hook["camera"], hook["camera_kind"] = hp, ("push_in" if hp[1]["zoom"] >= hp[0]["zoom"] else "pull_back")
        prev, prev_kind, hist, last_axis, shown = [], None, [], {}, set()
        if hp:
            prev = [(hook["photo"], start_end(hp))]
            hist = [(hook["photo"], hp[0]["focus"])]
        for k, s in enumerate(plan["shots"], 1):
            s.pop("camera", None)
            s.pop("callouts", None)
            s.pop("detail", None)
            if s["block"] != "shot" or s.get("punch"):
                prev = []
                hist.append((s["photo"], FR.centre_of(s["crop"])))          # (the engine's direction rule counts every scene's first framing)
                continue
            i, dur = s["photo"], s["beats"] * beat
            typ = "hero" if k == first else ("detail" if k in details else "quick")
            moves = (self._moves_for(i, self.settings["moves_" + typ], typ == "detail", shown) or self._moves_for(i, self.settings["moves_" + typ], typ == "detail")
                     or self.hints[i]["moves"])
            zones = FR.zone_rects(self.cfg, "ribbon") if plan.get("ribbon_scene") == k else []
            best = None
            for n in range(len(moves)):
                m = moves[(cursor[i] + n) % len(moves)]
                kind = alternate(m["kind"], last_axis)
                if kind == prev_kind and n < len(moves) - 1:
                    continue
                m = dict(m, kind=kind)
                P, what = self._spot(i, m["spot"])
                path = make_path(self.geos[i], kind, P, self.cfg, dur, zones, bool(zones))
                if path is None:
                    continue
                se = start_end(path)
                same_photo = bool(prev) and prev[-1][0] == i
                clash = same_photo and FR.same_view({"src": i, "zoom": se[0]["zoom"], "centre": se[0]["centre"], "pw": self.geos[i]["size"][0]},
                                                    {"src": i, "zoom": prev[-1][1][1]["zoom"], "centre": prev[-1][1][1]["centre"], "pw": self.geos[i]["size"][0]}, F)
                turn = (len(hist) >= 2 and hist[-1][0] == i == hist[-2][0] and self._same_direction(hist[-2][1], hist[-1][1], path[0]["focus"]))
                room = typ != "detail" or self._feasible(i, path, P, dur, info)
                score = (clash, turn, not room, n)
                if best is None or score < best[0]:
                    best = (score, m, path, what, n)
                if not clash and not turn and room:
                    break
            if best is None:
                prev = []
                hist.append((i, FR.centre_of(s["crop"])))
                continue
            _, m, path, what, n = best
            s["camera"], s["camera_kind"], s["camera_what"], s["camera_type"] = path, m["kind"], what, typ
            if typ == "detail":
                P, _ = self._spot(i, m["spot"])
                label = self.hints[i]["spots"][m["spot"] % len(self.hints[i]["spots"])].get("label")
                co = self._callout(info, dur, P, label) if label and self._feasible(i, path, P, dur, info) else None
                if co:
                    s["callouts"], s["detail"] = co, True
                    shown.add(label)
            cursor[i] = (cursor[i] + n + 1) % len(moves)
            prev_kind = m["kind"]
            if m["kind"] in AXIS:
                last_axis[AXIS[m["kind"]]] = m["kind"]
            prev = [(i, start_end(path))]
            hist.append((i, path[0]["focus"]))
        return plan

    def _hook_path(self, hook, plan, info, text, dur):
        """The hook's path: from its cleared window slowly in toward the photo's first spot, both ends clear of the headline; None when the photo cannot zoom."""
        C, F = self.cfg["director"]["multi"]["camera"], self.cfg["director"]["multi"]["frames"]
        i = hook["photo"]
        g = self.geos[i]
        if g["zmax"] - F["zoom_margin"] < 1.0 * (1 + C["min_zoom_change"]):
            return None
        zones = FR.zone_rects(self.cfg, "hook", plan["hook_style"], text["sub"] is not None)
        allow = self.cfg["director"]["multi"]["zones"]["allow_frac"]
        a = hook["crop"]
        za, ca = FR.zoom_of(g, a), FR.centre_of(a)
        P, _ = self._spot(i, 0)
        cov_a = FR.covered(FR.subject_screen(g, a), zones)
        zlo, zhi = max(g.get("zmin", 1.0), 1.0), g["zmax"] - F["zoom_margin"]
        ins = [min(za * (1 + grow), zhi) for grow in C["hook_push"]]
        outs = [max(za / (1 + grow), zlo) for grow in C["hook_push"]]
        order = self.settings["moves_hook"]
        tries = outs + ins if order and order[0] == "pull_back" else ins + outs               # the playbook's first choice first; the other when the view is already as close (or as wide) as the photo goes
        for zb in tries:
            if abs(zb / za - 1) < C["min_zoom_change"] * 0.6:
                continue
            b, cov_b, zu = FR.cleared(g, zb, _lerp(ca, P, C["wander"]), zones, self.cfg)
            if cov_b > max(allow, cov_a) + 1e-9 or abs(zu / za - 1) < C["min_zoom_change"] * 0.6:
                continue
            return [{"at": 0.0, "focus": [round(ca[0], 1), round(ca[1], 1)], "zoom": zoom_key(g, za, F["zoom_margin"])},
                    {"at": round(dur, 4), "focus": [round(FR.centre_of(b)[0], 1), round(FR.centre_of(b)[1], 1)], "zoom": zoom_key(g, zu, F["zoom_margin"]), "ease": "lin"}]
        return None


def with_callouts(sb):
    """A storyboard whose shots carry callouts is a version 7, "of" the version it was (3, 5 or 6): storyboard/timeline.py reads it as that version."""
    if any(s.get("callouts") for s in sb["scenes"]):
        return dict(sb, version=7, of=sb["version"])
    return sb


def callout_labels(plan):
    """The ingredient labels a plan puts on screen (they are text the director's text check must know)."""
    return [c["label"] for s in plan["shots"] for c in (s.get("callouts") or [])]


def describe(plan):
    """One line per camera shot of a plan, for the reports: the kind and what it looks at."""
    out = []
    if plan["hook"].get("camera"):
        out.append("hook: %s" % plan["hook"]["camera_kind"].replace("_", " "))
    for i, s in enumerate(plan["shots"], 1):
        if s.get("camera"):
            out.append("shot %d: %s%s" % (i, s["camera_kind"].replace("_", " "), (" on " + s["camera_what"]) if s.get("camera_what") else ""))
    return out
