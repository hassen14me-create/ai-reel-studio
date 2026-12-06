# The look catalogue (styles/food/catalogue.json): what the engine can make today, by video kind. load() returns it checked; validate() is the schema
# and the check against the packs (every hook, transition, move and background a kind names exists where it says it does; every slot and block is one
# the engine has); allowed() and check_pick() are what the director goes by: an id outside the catalogue, or one this job cannot use, is a problem,
# never a guess. Reading it changes nothing in any video: only the director's --picks ai looks here.
import json
import os

from .stage import variants
from .timeline import SCENE_KEYS_V2, SCENE_KEYS_V3, STYLES_DIR, V4_MOVES, load_style

CATALOGUE = os.path.join(STYLES_DIR, "food", "catalogue.json")
LOOK_KINDS = ("hooks", "transitions", "moves", "backgrounds")
SLOTS = ("shop_name", "headline", "tagline", "price", "offer", "cta", "address", "hours", "delivery", "phone")
ENGINE_REQUIRED = {"shop_name", "headline", "cta"}
ITEM_BLOCKS = {"spotlight", "split", "list"}                  # blocks that print an item's name or typed lines: the director does not use them
LOOKS_OF_A_SHOW = ("photo", "cutout")
_loaded = {}


class CatalogueError(Exception):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("catalogue: " + "; ".join(self.problems))


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _shape(cat, E):
    """The file's own shape: the sections, their types, the vocabulary."""
    if not isinstance(cat, dict): E.append("not a JSON object"); return False
    if not isinstance(cat.get("version"), int) or isinstance(cat.get("version"), bool) or cat.get("version", 0) < 1: E.append("version: a whole number from 1")
    ok = True
    for k in ("vocabulary", "slots", "looks", "kinds"):
        if not isinstance(cat.get(k), dict) or not cat.get(k): E.append(f"{k}: an object, not empty"); ok = False
    if not ok: return False
    for k in LOOK_KINDS:
        if not isinstance(cat["looks"].get(k), dict) or not cat["looks"].get(k): E.append(f"looks.{k}: an object, not empty"); ok = False
    for k in ("dish_types", "view_angles", "moods"):
        if not isinstance(cat["vocabulary"].get(k), list) or not cat["vocabulary"].get(k): E.append(f"vocabulary.{k}: a list, not empty"); ok = False
    return ok


def validate(cat):
    """Every problem of a catalogue, as a list of lines; [] when it is good. The packs are the engine's own files."""
    E = []
    if not _shape(cat, E): return E
    base = load_style("food")
    known = base["packs"]["known"]
    packs = {p: load_style("food", {"pack": p}) for p in known}
    chars = base["limits"]["chars"]
    voc = cat["vocabulary"]

    for s, v in cat["slots"].items():
        w = f"slots.{s}"
        if s not in SLOTS: E.append(f"{w}: not a slot the engine has ({', '.join(SLOTS)})"); continue
        if not isinstance(v, dict) or not isinstance(v.get("max_chars"), int) or not v.get("shows_in"): E.append(f"{w}: needs max_chars and shows_in"); continue
        key = v.get("chars_key")
        if key is not None and chars.get(key) != v["max_chars"]: E.append(f"{w}.max_chars: {v['max_chars']}, the engine's {key} limit is {chars.get(key)}")
    for s in SLOTS:
        if s not in cat["slots"]: E.append(f"slots: {s} is missing")

    def conditions(w, v):
        for c, words in (("dish_types", voc["dish_types"]), ("view_angles", voc["view_angles"]), ("moods", voc["moods"])):
            got = v.get(c)
            if not isinstance(got, list) or not got: E.append(f"{w}.{c}: a list, not empty"); continue
            bad = [x for x in got if x not in words]
            if bad: E.append(f"{w}.{c}: {', '.join(map(str, bad))} not in the vocabulary")
        ps = v.get("packs")
        if not isinstance(ps, list) or not ps: E.append(f"{w}.packs: a list, not empty"); return []
        bad = [p for p in ps if p not in known]
        if bad: E.append(f"{w}.packs: {', '.join(map(str, bad))} not a pack ({', '.join(known)})")
        return [p for p in ps if p in known]

    L = cat["looks"]
    for h, v in L["hooks"].items():
        for p in conditions(f"looks.hooks.{h}", v):
            if h not in packs[p]["hooks"]: E.append(f"looks.hooks.{h}: the {p} pack has no such hook ({', '.join(packs[p]['hooks'])})")
    for t, v in L["transitions"].items():
        for p in conditions(f"looks.transitions.{t}", v):
            if t != "cut" and t not in packs[p]["transitions"]: E.append(f"looks.transitions.{t}: the {p} pack has no such transition ({', '.join(packs[p]['transitions'])})")
    for m, v in L["moves"].items():
        w = f"looks.moves.{m}"
        conditions(w, v)
        if not isinstance(v.get("cutout"), bool): E.append(f"{w}.cutout: true or false"); continue
        if v["cutout"] and m not in V4_MOVES: E.append(f"{w}: not a move of the cut-out look ({', '.join(V4_MOVES)})")
        for p in v.get("photo_packs", []):
            if p not in known: E.append(f"{w}.photo_packs: {p} is not a pack")
            elif m not in packs[p]["moves"] and m != "hold": E.append(f"{w}: the {p} pack's photo look has no such move ({', '.join(packs[p]['moves'])})")
    for b, v in L["backgrounds"].items():
        for p in conditions(f"looks.backgrounds.{b}", v):
            if b not in variants(p): E.append(f"looks.backgrounds.{b}: the {p} pack has no such background ({', '.join(variants(p))})")
    for p in known:                                             # and nothing the packs have is forgotten
        for h in packs[p]["hooks"]:
            if p not in L["hooks"].get(h, {}).get("packs", []): E.append(f"looks.hooks: the {p} pack's hook {h} is not listed")
        for t in packs[p]["transitions"]:
            if t != "move" and p not in L["transitions"].get(t, {}).get("packs", []): E.append(f"looks.transitions: the {p} pack's transition {t} is not listed")
        for b in variants(p):
            if p not in L["backgrounds"].get(b, {}).get("packs", []): E.append(f"looks.backgrounds: the {p} pack's background {b} is not listed")

    for k, v in cat["kinds"].items():
        w = f"kinds.{k}"
        if not isinstance(v, dict): E.append(f"{w}: an object"); continue
        if v.get("style") not in ("single", "multi"): E.append(f"{w}.style: single or multi")
        engine_blocks = {"photo": set(SCENE_KEYS_V2 if v.get("style") == "single" else SCENE_KEYS_V3), "cutout": set(SCENE_KEYS_V3)}   # a hero on a photo is version 2's menu
        if v.get("videos") not in ("one", "one_per_photo"): E.append(f"{w}.videos: one or one_per_photo")
        for show in LOOKS_OF_A_SHOW:
            blocks = (v.get("blocks") or {}).get(show)
            if not isinstance(blocks, list) or blocks[:1] != ["hook"] or blocks[-1:] != ["end_card"]: E.append(f"{w}.blocks.{show}: a list from hook to end_card"); continue
            for b in blocks:
                if b not in engine_blocks[show]: E.append(f"{w}.blocks.{show}: {b} is not a block of the engine (no new blocks in the catalogue)")
                if b in ITEM_BLOCKS: E.append(f"{w}.blocks.{show}: {b} prints item names, the director does not use it")
        S = v.get("slots") or {}
        req, opt, need = S.get("required"), S.get("optional"), S.get("needs_one_of")
        if not (isinstance(req, list) and isinstance(opt, list) and isinstance(need, list)): E.append(f"{w}.slots: required, optional and needs_one_of lists"); continue
        for s in req + opt:
            if s not in SLOTS: E.append(f"{w}.slots: {s} is not a slot")
        if set(req) != ENGINE_REQUIRED: E.append(f"{w}.slots.required: exactly {', '.join(sorted(ENGINE_REQUIRED))}, the engine draws nothing without them")
        if set(req) & set(opt): E.append(f"{w}.slots: {', '.join(set(req) & set(opt))} both required and optional")
        for s in need:
            if s not in opt: E.append(f"{w}.slots.needs_one_of: {s} is not one of the optional slots")
        looks = v.get("looks") or {}
        for lk in LOOK_KINDS:
            ids = looks.get(lk)
            if not isinstance(ids, list) or not ids: E.append(f"{w}.looks.{lk}: a list, not empty"); continue
            for x in ids:
                if x not in L[lk]: E.append(f"{w}.looks.{lk}: {x} is not in the catalogue's looks")
        P = v.get("pacing") or {}
        ph = P.get("photos")
        if not (isinstance(ph, list) and len(ph) == 2 and all(isinstance(x, int) for x in ph) and 1 <= ph[0] <= ph[1]): E.append(f"{w}.pacing.photos: [min, max]")
        for p in known:
            r = (P.get("shot_beats") or {}).get(p)
            if not (isinstance(r, list) and len(r) == 2 and all(isinstance(x, int) for x in r) and 1 <= r[0] <= r[1]): E.append(f"{w}.pacing.shot_beats.{p}: [min, max]"); continue
            ms = packs[p]["multishot"]["pack"]
            lo, hi = ms["min_beats"], ms["max_beats"]
            if v.get("style") == "single": hi = max(hi, packs[p]["rules"]["max_beats"])     # (a hero on a photo is cut by the pack's own rules)
            if r[0] < lo or r[1] > hi: E.append(f"{w}.pacing.shot_beats.{p}: {r}, the engine allows {lo}-{hi}")
            over = (P.get("shots") or {}).get(p)
            if over:
                for sec, (a, b) in over.items():
                    if a < r[0] or b > r[1]: E.append(f"{w}.pacing.shots.{p}.{sec}: [{a}, {b}] outside its shot_beats {r}")
    return E


def load(path=None):
    """The catalogue, checked once per file; raises CatalogueError with every problem."""
    path = path or CATALOGUE
    if path not in _loaded:
        cat = _read(path)
        problems = validate(cat)
        if problems: raise CatalogueError(problems)
        _loaded[path] = cat
    return _loaded[path]


def max_photos(cat=None):
    """The most photos any kind of video takes (a build never uses more)."""
    cat = cat or load()
    return max(k["pacing"]["photos"][1] for k in cat["kinds"].values())


def allowed(cat, kind, pack, look, avoid=()):
    """What this kind may use in this pack and look (look: photo or cutout), as {look kind: {id: its conditions}}. The moves and the backgrounds of a
    photo-look video are not the model's to pick: the planner's own, so none are offered. avoid: backgrounds left out (the owner did not like them)."""
    K, L = cat["kinds"][kind], cat["looks"]
    out = {lk: {x: {c: L[lk][x][c] for c in ("dish_types", "view_angles", "moods")} for x in K["looks"][lk] if pack in L[lk][x]["packs"]} for lk in ("hooks", "transitions")}
    out["moves"] = {x: {c: L["moves"][x][c] for c in ("dish_types", "view_angles", "moods")} for x in K["looks"]["moves"]
                    if look == "cutout" and pack in L["moves"][x]["packs"] and L["moves"][x]["cutout"]}
    out["backgrounds"] = {x: {c: L["backgrounds"][x][c] for c in ("dish_types", "view_angles", "moods")} for x in K["looks"]["backgrounds"]
                          if look == "cutout" and pack in L["backgrounds"][x]["packs"] and x not in avoid}
    return out


def kinds_for(cat, n_photos, has, locked_style=None):
    """The kinds this job can be: the number of photos in the kind's range, the slots it needs typed, the owner's own choice of style (locked_style)."""
    out = []
    for k, v in cat["kinds"].items():
        lo, hi = v["pacing"]["photos"]
        if not lo <= n_photos <= hi: continue
        need = v["slots"]["needs_one_of"]
        if need and not set(need) & set(has): continue
        if locked_style and v["style"] != locked_style: continue
        out.append(k)
    return out


def check_pick(cat, pick, ctx):
    """What is wrong with a pick {"kind", "looks": {"hook", "transition", "moves", "backgrounds"}} for a job ctx {"pack", "look", "n_photos", "has": typed
    slots, "locked_style", "hook_styles": what the headline fits, "max_backgrounds"}. [] when it can be used as it is. No id is ever repaired."""
    E = []
    if not isinstance(pick, dict) or not isinstance(pick.get("looks"), dict): return ["not a pick"]
    kind, looks = pick.get("kind"), pick["looks"]
    if kind not in cat["kinds"]: return [f"kind: {kind} is not in the catalogue"]
    if kind not in kinds_for(cat, ctx["n_photos"], ctx["has"], ctx.get("locked_style")):
        E.append(f"kind: {kind} does not fit this job ({ctx['n_photos']} photos, typed: {', '.join(sorted(ctx['has'])) or 'nothing optional'}, style: {ctx.get('locked_style') or 'free'})")
    can = allowed(cat, kind, ctx["pack"], ctx["look"], ctx.get("avoid_backgrounds", ()))
    hook, tr, mv, bg = looks.get("hook"), looks.get("transition"), looks.get("moves"), looks.get("backgrounds")
    if hook not in can["hooks"]: E.append(f"hook: {hook} is not one of {', '.join(can['hooks'])}")
    elif hook not in ctx["hook_styles"]: E.append(f"hook: {hook} does not fit this headline ({', '.join(ctx['hook_styles'])})")
    if tr not in can["transitions"]: E.append(f"transition: {tr} is not one of {', '.join(can['transitions'])}")
    if not isinstance(mv, list) or not isinstance(bg, list): E.append("moves and backgrounds: lists"); return E
    for m in mv:
        if m not in can["moves"]: E.append(f"moves: {m} is not one of {', '.join(can['moves']) or '(none in this look)'}")
    for b in bg:
        if b not in can["backgrounds"]: E.append(f"backgrounds: {b} is not one of {', '.join(can['backgrounds']) or '(none in this look)'}")
    if len(set(mv)) != len(mv) or len(set(bg)) != len(bg): E.append("moves and backgrounds: each id once")
    if ctx["look"] == "cutout":
        if len(mv) < 2: E.append("moves: at least 2 (a move never repeats in a row)")
        if not 1 <= len(bg) <= ctx["max_backgrounds"]: E.append(f"backgrounds: 1-{ctx['max_backgrounds']}")
    return E
