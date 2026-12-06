# The director: photo reports + the owner's text + a length -> storyboards the existing engine renders (one video per photo, because
# the engine shows one photo per video; the same pack, the same look and the same text in all of them). A pure function: no chat, no channel.
#   direct(photos, copy, length, pack=None, use_llm=True) -> {"status": "ok", "pack", "videos": [{"storyboard", "analysis", "profile",
#       "photo", "plan", "source": "llm" | "baseline" | "fallback", ...}], "warnings": [...]}   or raises DirectorRefusal(code, message)
# names:  {photo index: a name for its video (default: the photo's file name)}
# photos: [{"path", "photo_check": <photo_check report>, "vision": <vision_step result or the check report's "vision">}]
# copy:   {"shop_name", "headline", "tagline", "price", "offer", "cta"} (all optional for the director; the engine needs shop_name,
#         at least one headline word and cta) - the only text that ever reaches the screen (text.py)
# Order of things: refuse what cannot work (not food, a failed photo, no pack, text that is missing or does not fit, a photo too small
# for the engine) -> the baseline plan (pure code, no API call) or the LLM's plan (checked against the plan's rules and the engine's
# validator; asked again once; the baseline plan if still not valid, said so) -> the engine's own check on the storyboard.
import hashlib
import json
import os
import time
from pathlib import Path

from storyboard import catalogue as CATALOGUE
from storyboard.timeline import OPENING, base_version, load_style

from .. import camera_step as CS
from .. import config as cfgmod
from .. import cutout as CUT
from .. import photo_check as PCK
from .. import vision_step as VS
from . import camera as CA, cutout_look as CL, engine, frames as FR, fx as FXD, geometry, llm, multi as MU, opening as OP, picks as PK, plan as P, playbook as PB, repair as REP, text as T, writer as WR
from .errors import DirectorRefusal

MAIN = "main"


def _msg(cfg, code, **kw):
    return cfgmod.message(cfg, code, **kw)


def _photo_problems(photos, cfg):
    problems = []
    for it in photos:
        name = os.path.basename(str(it.get("path", "")))
        pc, v = it.get("photo_check"), geometry.vision_data(it)
        mine = []
        if pc and pc.get("status") == "fail" and not PCK.crop_only_fail(pc, cfg):       # a fail on the 9:16 crop alone is the geometry's to judge (geometry.build)
            mine.append(("photo_failed", _msg(cfg, "director_photo_failed", photo=name, summary=pc.get("summary", ""))))
        elif not pc or not v:
            mine.append(("photo_incomplete", _msg(cfg, "director_photo_incomplete", photo=name)))
        if v and v.get("is_food") is False:
            mine.append(("not_food", _msg(cfg, "director_not_food", photo=name)))
        problems += [{"photo": name, "code": c, "message": m} for c, m in mine]
    return problems


def _choose_pack(photos, pack, known, cfg):
    if pack:
        if pack not in known:
            raise DirectorRefusal("bad_pack", _msg(cfg, "director_bad_pack", pack=pack, known=", ".join(known)), pack=pack)
        return pack, "override"
    cats = [(os.path.basename(str(it["path"])), geometry.vision_data(it)["category"]) for it in photos]
    for name, c in cats:
        if c not in known:
            raise DirectorRefusal("unknown_category", _msg(cfg, "director_unknown_category", photo=name, known=", ".join(known)), photo=name)
    kinds = sorted({c for _, c in cats})
    if len(kinds) > 1:
        raise DirectorRefusal("mixed_categories", _msg(cfg, "director_mixed_categories", categories=", ".join(kinds), known=", ".join(known)), categories=kinds)
    return kinds[0], "vision"


def _cache_dir(cfg):
    env = os.environ.get("STUDIO_CACHE_DIR")
    if env:
        return Path(env) / "director"
    d = Path(cfg["director"]["cache_dir"])
    return d if d.is_absolute() else cfgmod.SERVICE_DIR / d


def _cache_key(cfg, it, asked, length, pack, geo):
    """asked: the facts and the schema the model is given. They hold what the plan needs of the text (how many headline words, which hook styles fit,
    whether there is a price) and never the strings, so a new text of the same shape finds the same plan; a hit is checked in full against the new text."""
    D = cfg["director"]
    with open(it["path"], "rb") as f:
        img = hashlib.sha256(f.read()).hexdigest()
    blob = json.dumps({"prompt": llm.PROMPT_VERSION, "model": D["model"], "extra": D["request_extra"], "strict": D["strict_schema"],
                       "plan": D["plan"], "length_rules": D["length"], "photo": img, "photo_check": it.get("photo_check"),
                       "vision": geometry.vision_data(it), "asked": asked, "length": length, "pack": pack, "catalogue": CATALOGUE.load()["version"],
                       "size": geo["size"], "zmax": round(geo["zmax"], 4)}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _profile(text, pack, card):
    return {"name": text["shop_name"], "contact": {}, "logo": None, "videoLook": {"pack": pack, "endCard": card}}


def _with_info(sb, text):
    """The storyboard with the owner's lines on its end card (a version-5 storyboard, read as its base), or as it is when there are none."""
    if not text["info"]:
        return sb
    return dict(sb, version=5, base=sb["version"], scenes=sb["scenes"][:-1] + [dict(sb["scenes"][-1], info=[dict(x) for x in text["info"]])])


def _scene_lines(info, sb):
    beat, g0 = info["beat"], info["g0"]
    out = []
    for i, s in enumerate(sb["scenes"]):
        d = (g0 if i == 0 else 0) + s["beats"] * beat
        out.append("%s %.2fs%s" % (s["block"], d, " (in: %s)" % s["in"] if s.get("in") else ""))
    return out


def _make_video(it, geo, info, text, given, cfg, length, pack, use_llm, use_cache, transport, sleep, prefix=None):
    D = cfg["director"]
    checkers = {}
    shared = [None]
    asm = lambda plan, source: _with_info(P.assemble(plan, text, geo, info, cfg, source), text)

    def checker(card):
        if card not in checkers:
            c = engine.Checker(geo["path"], geo["analysis"], _profile(text, pack, card), photo=shared[0])
            shared[0] = shared[0] or c.photo
            checkers[card] = c
        return checkers[card]

    def verify(plan, full=True):
        """The LLM plan's problems: the plan's rules, then the engine's, with the pack's own camera moves and, if those are refused
        (a tilt needs room), with push and pull; the plan keeps the moves that worked."""
        errs = P.check_plan(plan, info, geo, text, cfg, length)
        if errs:
            return errs
        c = checker(plan["end_card"])
        for mode in ("pack", "push_pull"):
            plan["moves"] = mode
            sb = asm(plan, "llm")
            errs = c.resolve(sb) or (c.full(sb, D['probe_step']) if full else [])
            if not errs:
                return []
        return errs

    source, plan, usage, cached, fallback = "baseline", None, None, False, None
    if use_llm:
        v = geometry.vision_data(it)
        facts_, schema_ = llm.facts(info, geo, text, cfg, length, v), llm.schema(info, geo, text, cfg)
        key = _cache_key(cfg, it, [facts_, schema_], length, pack, geo)
        entry_path = _cache_dir(cfg) / (key + ".json")
        if use_cache and entry_path.is_file():
            try:
                entry = json.loads(entry_path.read_text(encoding="utf-8"))
                if not verify(entry["plan"]):                 # (in full: the plan may have been made for other words)
                    plan, usage, cached, source = entry["plan"], entry.get("usage"), True, "llm"
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if plan is None:
            try:
                plan, usage = llm.ask(cfg, facts_, schema_, verify, transport, sleep)
                source = "llm"
                try:
                    entry_path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = entry_path.with_suffix(".tmp")
                    tmp.write_text(json.dumps({"plan": plan, "usage": usage, "model": D["model"], "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
                    os.replace(tmp, entry_path)
                except OSError:
                    pass
            except llm.LLMFailure as e:
                source, fallback = "fallback", "%s: %s" % (e.code, e.message)
    if plan is None:
        # nearest the target first (in half-beat steps, the order of preference within a step); the engine's fast validator on each, the
        # full check (every text placed, the safe zone probed) on the ones it accepts, until one passes
        cands = sorted(enumerate(P.candidate_plans(info, geo, text, cfg, length)),
                       key=lambda ic: (round(abs(P.duration(info, ic[1]) - length) / (info["beat"] / 2)), ic[0]))
        last = []
        for _, cand in cands:
            sb = asm(cand, source)
            probs = checker(cand["end_card"]).resolve(sb)
            if not probs:
                probs = checker(cand["end_card"]).full(sb, D["probe_step"])
            if not probs:
                plan = cand
                break
            last = probs
        if plan is None:
            raise DirectorRefusal("no_valid_storyboard", _msg(cfg, "director_no_valid_storyboard", photo=geo["name"], problems="; ".join(last[:4]) or "no plan fits"),
                                  photo=geo["name"], problems=last)
    sb = asm(plan, source)
    bad = T.text_violations(sb, given)
    if bad:                                                   # cannot happen: the storyboard's text is only ever the owner's
        raise RuntimeError("the text rule was broken, a bug: %r" % (bad,))
    actual = round(P.duration(info, plan), 3)
    warnings = [_msg(cfg, c, **kw) for c, kw in geo["warnings"]]
    if abs(actual - length) > (D["length"]["tolerance_beats"] + 0.5) * info["beat"] + 1e-6:
        warnings.append(_msg(cfg, "director_warn_length", actual=actual, requested=length))
    pc, v = it["photo_check"], geometry.vision_data(it)
    if pc.get("status") == "warn":
        warnings.append(_msg(cfg, "director_warn_photo_check", photo=geo["name"], summary=pc.get("summary", "")))
    if v["confidence"] < D["plan"]["min_confidence_warn"]:
        warnings.append(_msg(cfg, "director_warn_confidence", photo=geo["name"], confidence=v["confidence"]))
    if fallback:
        warnings.append(_msg(cfg, "director_warn_fallback", reason=fallback))
    stem = prefix or os.path.splitext(geo["name"])[0]
    return {"name": "%s-%s-%s" % (stem, pack, source), "photo": geo["path"], "source_photo": os.path.abspath(str(it["path"])), "storyboard": sb,
            "analysis": geo["analysis"], "profile": _profile(text, pack, plan["end_card"]), "plan": plan, "source": source, "cached": cached,
            "fallback_reason": fallback, "length": {"requested": length, "actual": actual}, "scenes": _scene_lines(info, sb),
            "warnings": warnings, "usage": usage}


def _cache_key_multi(cfg, items, asked, length, pack, geos, look="photo"):
    """As _cache_key: asked is what the model is given, with no owner string in it."""
    D = cfg["director"]
    imgs = []
    for it in items:
        with open(it["path"], "rb") as f:
            imgs.append({"img": hashlib.sha256(f.read()).hexdigest(), "photo_check": it.get("photo_check"), "vision": geometry.vision_data(it)})
    blob = json.dumps({"mode": "multi", "prompt": llm.MULTI_PROMPT_VERSION, "model": D["model"], "extra": D["request_extra"], "strict": D["strict_schema"],
                       "multi": D["multi"], "look": look, "length_rules": D["length"], "photos": imgs, "asked": asked, "length": length, "pack": pack, "catalogue": CATALOGUE.load()["version"],
                       "sizes": [g["size"] for g in geos], "zmax": [round(g["zmax"], 4) for g in geos]}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _scene_lines_multi(info, sb, plan):
    beat, g0 = info["beat"], info["g0"]
    frames = [plan["hook"]["frame"]] + [s["frame"] for s in plan["shots"]] + [""]
    out = []
    for i, s in enumerate(sb["scenes"]):
        d = (g0 if i == 0 else 0) + s["beats"] * beat
        extra = ""
        if s.get("src") == OPENING:
            extra = " [opening clip]"
        elif base_version(sb) == 4 and i < len(sb["scenes"]) - 1:
            extra = " [%s%s%s%s]" % (sb["stages"][s["src"]]["bg"], ", " + s["move"] if s.get("move") else "", ", enter " + s["enter"] if s.get("enter") else "",
                                     ", pop" if s.get("pop") else "")
        if s.get("camera"):
            cam = plan["hook"] if i == 0 else plan["shots"][i - 1]
            extra = " [camera: %s%s]" % (cam.get("camera_kind", "path").replace("_", " "), " on " + cam["camera_what"] if cam.get("camera_what") else "")
        out.append("%s%s %.2fs%s%s%s" % (s["block"], " " + frames[i] if frames[i] else "", d, " (in: %s)" % s["in"] if s.get("in") else "",
                                          " +punch-in" if s.get("punch") else "", extra))
    return out


def strip_bad_labels(plan, problems):
    """Drop the callouts the engine's check complained about (it names the label: `callout «X» ...: no place for its label` or `label X leaves the safe zone at ...`), in place.
    A label that does not fit costs that label, never the plan. Returns whether any was dropped."""
    dropped = False
    for s in plan["shots"]:
        keep = [c for c in (s.get("callouts") or []) if not any(("«%s»" % c["label"]) in p or ("label %s " % c["label"]) in p for p in problems)]
        if len(keep) != len(s.get("callouts") or []):
            dropped = True
            if keep:
                s["callouts"] = keep
            else:
                s.pop("callouts", None)
                s.pop("detail", None)
    return dropped


def items_chars(geos, info):
    """The pack's character limits (the writer's checks use the same ones as text.place)."""
    return info["style"]["limits"]["chars"]


def camera_hints(geos, cfg, use_vision, use_cache=True, transport=None, sleep=time.sleep, playbook=None):
    """(hints, warnings): the camera hints of every photo (camera.py): what a vision model saw (camera_step.py: spots worth a look and the moves between them, planned
    from the playbook) when use_vision, else, or when the model failed for a photo, the geometry's own. Warnings are (code, values) for the photos that fell back."""
    hints, warns = [], []
    for g in geos:
        h = None
        if use_vision:
            try:
                h = CA.hints_from_vision(CS.analyze(g["path"], cfg, transport=transport, sleep=sleep, use_cache=use_cache, playbook=playbook)["data"])
            except VS.VisionError as e:
                warns.append(("director_warn_camera_default", {"photo": g["name"], "reason": getattr(e, "code", "error")}))
        hints.append(h or CA.default_hints(g, cfg))
    return hints, warns


def _dress(sb, plan, ctx, checker, step):
    """The accepted plan's storyboard with its effects (director/fx.py), the fullest the engine accepts: every level is checked by the engine's own check (the plan is never
    judged by it), and a refusal makes the next level, down to none. (storyboard, {"used", "level", "planned", "engine": what the engine kept and dropped, "reasons"})."""
    c, last = checker(plan["end_card"]), []
    S = FXD.settings(ctx["cfg"], ctx["pb"])
    if S["table_layers"] or S["turntable"]:                           # the 3D moves need what the engine's gate says of each photo (storyboard/depth.py)
        ctx = dict(ctx, depth=FXD.depth_facts(c, ctx["ids"], ctx["mattes"]))
    for level in FXD.LEVELS:
        sb2, notes = FXD.dress(sb, plan, ctx, level)
        probs = c.resolve(sb2) or c.full(sb2, step)
        if not probs:
            return sb2, {"used": True, "level": level, "planned": notes, "engine": (c.last_tl or {}).get("fx"), "reasons": last}
        last = probs[:3]
    return sb, {"used": False, "level": None, "planned": {}, "engine": None, "reasons": last}


def _backdrop_sources(paths):
    """The scenes of this order kept for the dish's background to change to: {"id", "path", "analysis"} for each photo tall enough to fill the frame without being extended."""
    from PIL import Image
    out = []
    for k, p in enumerate(paths or []):
        try:
            with Image.open(p) as im:
                w, h = im.size
        except (OSError, ValueError):
            continue
        if h >= w * 16 / 9 - 1:
            out.append({"id": "s%d" % (k + 1), "path": str(p), "analysis": {}})
    return out


def _make_multi(items, geos, info, text, given, cfg, length, pack, use_llm, use_cache, transport, sleep, prefix=None, cutout=None, clip=None, fxc=None):
    """One video cut from several framings of one photo, or from several photos (a version-3 storyboard). cutout: {"bgs": [variant ids],
    "seed": n} when the geos are cut-out stages: the same plan, dressed by cutout_look.py, a version-4 storyboard. clip: the path of an
    opening video the hook is played over (a version-6 storyboard, opening.py); the plan is chosen among those the clip allows."""
    pb = PB.load(cfg)                                            # the playbook, read on every plan: its numbers, and its text for the AI's calls
    cfg = PB.overlay(cfg, pb)
    shape = cfg["director"]["multi"].get("shape")                # the playbook's pacing (few, long shots), or None
    if shape:                                                    # (its shortest shot: multi.engine_shot_range and plan.hook_range read it from info)
        info = dict(info, min_shot_s=shape["shot_min_s"])
    D = cfg["director"]
    ai = text.get("ai") or {}
    variety = int(ai.get("variety") or 0) if pb["settings"]["variety"] else 0
    styles = [s for s in text["hook_styles"] if s in pb["settings"]["hook_styles"]] or list(text["hook_styles"])
    text = dict(text, hook_styles=styles[variety % len(styles):] + styles[:variety % len(styles)] if styles else styles)       # (the shop's variety number rotates the hook style)
    allow = D["multi"]["zones"]["allow_frac_stage" if cutout else "allow_frac"]
    ids = [MAIN] + [chr(ord("b") + i) for i in range(len(geos) - 1)]
    if cutout or not D["multi"]["camera"]["enabled"]:            # (the cut-out look has its own cameras: cutout_look.py)
        pool = MU.Pool(geos, items, cfg)
    else:                                                        # the camera looks at each photo (use_llm; a caller with its own transport gets no extra call) or follows the geometry
        hints, camera_warns = camera_hints(geos, cfg, bool(use_llm and transport is None and D["multi"]["camera"]["vision"]), use_cache, transport, sleep, pb)
        if ai.get("on"):                                         # the AI's labels for the spots (the playbook's callouts); a spot without one gets no callout
            lab = WR.write_labels(cfg, pb, given, items, [h["spots"] for h in hints], ai.get("dish"), items_chars(geos, info), ai["language"], transport, sleep, use_cache)
            for (pi, si), label in lab["labels"].items():
                hints[pi]["spots"][si]["label"] = label
            ai["labels"] = {"source": lab["source"], "count": len(lab["labels"]), "problems": lab["problems"]}
        pool = MU.Pool(geos, items, cfg, camera=True, hints=hints, settings=pb["settings"], variety=variety)
        pool.warnings += camera_warns
    last_ids = {}

    def asm(plan, source):
        """The storyboard of a plan: version 3 on photos, version 4 (dressed) on cut-out stages; version 6 (the hook over the clip) with an opening."""
        if not cutout:
            sb = _with_info(MU.assemble(plan, text, pool, info, cfg, source, ids), text)
        else:
            styled = CL.style_plan(plan, info, cfg, len(cutout["bgs"]), cutout["seed"])
            sb, last_ids["map"] = CL.assemble(plan, text, pool, info, cfg, source, styled, cutout["bgs"], cutout["seed"])
            sb = _with_info(sb, text)
        return CA.with_callouts(OP.apply(sb) if clip else sb)         # (a storyboard with ingredient labels on its shots is a version 7)
    rep = MU.view_report(geos, items, cfg, info["style"], pool)
    if rep["views"] < 2:                                         # one view cannot be cut between: say how wide a photo needs to be
        raise DirectorRefusal("too_few_views", _msg(cfg, "director_too_few_views", photo=rep["photo"], width=rep["width"], have=rep["have"],
                                                    need_two=rep["need_two"], need_all=rep["need_all"], all_views=rep["all_views"]), **rep)
    sources = {ids[i]: {"path": g["path"], "analysis": g["analysis"]} for i, g in enumerate(geos) if i}
    if cutout:                                                   # every (photo, background) a plan may use: ids that do not depend on the plan
        sources = {CL.source_id(i, k): {"kind": "cutout", "path": g["path"], "analysis": g["analysis"], "cutout": g["cutout"]["png"], "place": g["cutout"]["place"],
                                        "bg": cutout["bgs"][k], "seed": cutout["seed"] % 997 + k}
                   for i, g in enumerate(geos) for k in range(len(cutout["bgs"]))}
    main_matte = None
    if fxc and not cutout:                                       # version 8: the dish cut out of each photo whose cut-out passed (the engine's matte), and the scenes kept for backdrops
        mat = lambda c: {"png": str(c["png"]), "crop": c["crop"], "size": c["size"]} if c else None
        main_matte = mat(fxc["cuts"][0])
        for i in range(1, len(geos)):
            if fxc["cuts"][i]:
                sources[ids[i]]["matte"] = mat(fxc["cuts"][i])
        for b in fxc["backdrops"]:
            sources[b["id"]] = {"path": b["path"], "analysis": b["analysis"]}
    if clip:                                                     # (last: the checker reads the look from the first source)
        sources = {**sources, OPENING: {"kind": "video", "video": os.path.abspath(clip)}}
    checkers, photo0 = {}, [None]

    def checker(card):
        if card not in checkers:
            c = engine.Checker(geos[0]["path"], geos[0]["analysis"], _profile(text, pack, card), photo=photo0[0], sources=sources, matte=main_matte)
            photo0[0] = photo0[0] or c.photo
            checkers[card] = c
        return checkers[card]

    def evaluate(r):
        """What is wrong with a plan: its views, the plan's own rules, then the engine's validator (all of it, so a repair can be scored)."""
        plan, errs = MU.plan_from_llm(r, info, pool, text, cfg)
        if errs:
            return errs
        c = checker(plan["end_card"])
        return MU.check_plan(plan, info, pool, text, cfg, length) + c.resolve(asm(plan, "llm"))

    repaired = {}

    def build(raw):
        """The LLM's plan after the deterministic repair (repair.py): {"raw", "plan", "notes", "errs"}; the same raw plan is repaired once."""
        key = json.dumps(raw, sort_keys=True)
        if key not in repaired:
            r, notes = REP.repair(raw, info, pool, text, cfg, length, evaluate)
            plan, errs = MU.plan_from_llm(r, info, pool, text, cfg)
            repaired[key] = {"raw": r, "plan": plan, "notes": notes, "errs": errs or evaluate(r)}
        return repaired[key]

    def verify_raw(raw, full=True):
        b = build(raw)
        if b["errs"] or not full:
            return b["errs"]
        sb = asm(b["plan"], "llm")
        errs = checker(b["plan"]["end_card"]).full(sb, D["probe_step"])
        while errs and strip_bad_labels(b["plan"], errs):         # a label the engine cannot place is dropped, not the AI's plan
            errs = checker(b["plan"]["end_card"]).full(asm(b["plan"], "llm"), D["probe_step"])
        return errs

    source, plan, usage, cached, fallback = "baseline", None, None, False, None
    notes = []
    if use_llm and len(text["hook_styles"]) > 1:
        # a hook style the engine's own check refuses for these words (its text leaves the safe zone) is not offered to the model: the AI's plan used to be refused for
        # choosing one (pop for three words), and fell back to the baseline every time. One probe per style with the first plan that uses it.
        good, tried, saved_camera = [], {}, pool.camera
        pool.camera = saved_camera.without_callouts() if saved_camera else None            # (a style is judged on its hook, not on the labels)
        for cand in MU.candidates(info, pool, text, cfg, length):
            hs = cand["hook_style"]
            if hs in good or tried.get(hs, 0) >= 2:
                continue
            tried[hs] = tried.get(hs, 0) + 1
            sbp = asm(cand, "probe")
            cp = checker(cand["end_card"])
            if not (cp.resolve(sbp) or cp.full(sbp, D["probe_step"])):
                good.append(hs)
            if len(good) == len(text["hook_styles"]) or all(tried.get(s, 0) >= 2 or s in good for s in text["hook_styles"]):
                break
        pool.camera = saved_camera
        if good:
            text = dict(text, hook_styles=[s for s in text["hook_styles"] if s in good])
    if use_llm:
        facts_, schema_ = llm.multi_facts(info, pool, items, text, cfg, length, pb, variety), llm.multi_schema(info, pool, text, cfg)
        key = _cache_key_multi(cfg, items, [facts_, schema_], length, pack, geos, "cutout" if cutout else "photo")
        entry_path = _cache_dir(cfg) / (key + ".json")
        if use_cache and entry_path.is_file():
            try:
                entry = json.loads(entry_path.read_text(encoding="utf-8"))
                if not verify_raw(entry["plan"]):             # (in full: the plan may have been made for other words)
                    plan = build(entry["plan"])["plan"]
                    usage, cached, source = entry.get("usage"), True, "llm"
            except (OSError, ValueError, KeyError, TypeError):
                pass
        if plan is None:
            try:
                raw, usage = llm.ask(cfg, facts_, schema_, verify_raw, transport, sleep, system=llm.MULTI_SYSTEM)
                plan = build(raw)["plan"]
                source = "llm"
                try:
                    entry_path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = entry_path.with_suffix(".tmp")
                    tmp.write_text(json.dumps({"plan": raw, "usage": usage, "model": D["model"], "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
                    os.replace(tmp, entry_path)
                except OSError:
                    pass
            except llm.LLMFailure as e:
                source, fallback = "fallback", "%s: %s" % (e.code, e.message)
    if plan is None:
        bucket = D["multi"]["pace_bucket_beats"]
        last, had_camera = [], pool.camera is not None
        for planner in ((pool.camera, pool.camera.without_callouts(), None) if had_camera else (None,)):      # paths with labels, paths alone, then the classic push and pull: each only if the engine refuses every plan of the one before
            pool.camera = planner
            cands = sorted(enumerate(MU.candidates(info, pool, text, cfg, length)),                 # nearest the length, then the pack's own pace
                           key=lambda ic: (round(abs(MU.duration(info, ic[1]) - length) / (info["beat"] / 2)),   # (within a few beats of it, the most cuts; the fewest with the playbook's pacing)
                                           int(ic[1].get("pace_dev", 0) // bucket), len(ic[1]["shots"]) * (1 if shape else -1), ic[1].get("pace_dev", 0), ic[0]))
            for _, cand in cands:
                sb = asm(cand, source)
                c = checker(cand["end_card"])
                probs = c.resolve(sb) or c.full(sb, D["probe_step"])
                while probs and strip_bad_labels(cand, probs):    # a label the engine cannot place is dropped, not the plan
                    sb = asm(cand, source)
                    probs = c.resolve(sb) or c.full(sb, D["probe_step"])
                if not probs:
                    plan = cand
                    break
                last = probs
            if plan is not None:
                if planner is None and had_camera:
                    pool.warnings.append(("director_warn_camera_classic", {"reasons": "; ".join(last[:2])}))
                elif had_camera and planner is not pool.camera and ai.get("on"):
                    pool.warnings.append(("director_warn_callouts_dropped", {"reasons": "; ".join(last[:2])}))
                break
        if plan is None:
            name = geos[0]["name"]
            raise DirectorRefusal("no_valid_storyboard", _msg(cfg, "director_no_valid_storyboard", photo=name, problems="; ".join(last[:4]) or "no plan fits"),
                                  photo=name, problems=last)
    sb = asm(plan, source)
    fx_report = None
    if fxc and not cutout:                                       # effects go on last, to the plan that was accepted without them
        sb, fx_report = _dress(sb, plan, {"cfg": cfg, "info": info, "pb": pb, "pool": pool, "geos": geos, "mattes": fxc["cuts"], "ids": ids, "variety": variety,
                                          "backdrops": [b["id"] for b in fxc["backdrops"]]}, checker, D["probe_step"])
    written = {"callout_%d" % i: lab for i, lab in enumerate(CA.callout_labels(plan))}         # (the AI's ingredient labels: checked by the writer, allowed here only if it wrote them)
    written.update({"ingredient_%d_%d" % (i, j): e["label"] for i, s in enumerate(sb["scenes"]) for j, e in enumerate((s.get("fx") or {}).get("events", [])) if e.get("label")})
    bad = T.text_violations(sb, dict(given, **written))
    if bad:                                                   # cannot happen: the storyboard's text is only ever the owner's or the writer's checked text
        raise RuntimeError("the text rule was broken, a bug: %r" % (bad,))
    if source == "llm":
        notes = next((b["notes"] for b in repaired.values() if b["plan"] is plan), [])
    actual = round(MU.duration(info, plan), 3)
    warnings = [_msg(cfg, c, **kw) for g in geos for c, kw in g["warnings"]] + [_msg(cfg, c, **kw) for c, kw in pool.warnings]
    for what, cov, where in (([] if clip else [("headline", plan["hook"]["covered"], "hook")])      # (over a clip, the hook's text does not sit on the dish)
                             + [("price", s["covered"], "scene %d" % i) for i, s in enumerate(plan["shots"], 1) if s["block"] == "price"]
                             + [("offer", s["covered"], "scene %d" % i) for i, s in enumerate(plan["shots"], 1) if i == plan.get("ribbon_scene") and s["block"] == "shot"]):
        if cov > allow:
            warnings.append(_msg(cfg, "director_warn_text_over_subject", shot=where, what=what, percent=round(100 * cov)))
    wm = plan["watermark_scene"]
    if 1 <= wm <= len(plan["shots"]):
        w = plan["shots"][wm - 1]
        cov = FR.covered(FR.subject_screen(geos[w["photo"]], w["crop"]), FR.zone_rects(cfg, "watermark"))
        if cov > allow:
            warnings.append(_msg(cfg, "director_warn_text_over_subject", shot="scene %d" % wm, what="shop-name watermark", percent=round(100 * cov)))
    if abs(actual - length) > (D["length"]["tolerance_beats"] + 0.5) * info["beat"] + 1e-6 and not (shape and actual < length):         # (with the playbook's pacing a video shorter than asked is expected: no warning)
        shortest = MU.shortest(info, text, cfg)
        if shortest is not None and length < shortest:
            warnings.append(_msg(cfg, "director_warn_min_length", shortest=shortest, requested=length))
        elif actual < length and pool.count() * D["multi"]["frames"]["max_uses"] <= len(plan["shots"]) + 2:
            warnings.append(_msg(cfg, "director_warn_few_frames", have=pool.count(), actual=actual, requested=length))
        else:
            warnings.append(_msg(cfg, "director_warn_length", actual=actual, requested=length))
    for it, g in zip(items, geos):
        pc, v = it["photo_check"], geometry.vision_data(it)
        if pc.get("status") == "warn":
            warnings.append(_msg(cfg, "director_warn_photo_check", photo=g["name"], summary=pc.get("summary", "")))
        if v["confidence"] < D["plan"]["min_confidence_warn"]:
            warnings.append(_msg(cfg, "director_warn_confidence", photo=g["name"], confidence=v["confidence"]))
    if fallback:
        warnings.append(_msg(cfg, "director_warn_fallback", reason=fallback))
    if fx_report is not None:
        for i, c in enumerate(fxc["cuts"]):
            if c is None:
                warnings.append(_msg(cfg, "director_warn_fx_no_cutout", photo=geos[i]["name"], reasons=fxc["why"][i]))
        if fx_report["used"] and fx_report["level"] < 3:
            warnings.append(_msg(cfg, "director_warn_fx_reduced", level=fx_report["level"], reasons="; ".join(fx_report["reasons"]) or "-"))
        elif not fx_report["used"]:
            warnings.append(_msg(cfg, "director_warn_fx_none", reasons="; ".join(fx_report["reasons"]) or "-"))
        for d in ((fx_report.get("engine") or {}).get("dropped") or []):          # a 3D move the engine would not take (storyboard/depth.py gate): the shot keeps its plain move
            if d.get("type") in ("layers", "turn"):
                warnings.append(_msg(cfg, "director_warn_fx_depth_dropped", shot=d["scene"] + 1, move={"layers": "table-behind-the-dish move", "turn": "turntable"}[d["type"]], why=d["why"]))
    stem = prefix or (os.path.splitext(geos[0]["name"])[0] + ("" if len(geos) == 1 else "+%d" % (len(geos) - 1)))
    job_sources = {k: {"photo": v["path"], "analysis": v["analysis"], **({"matte": v["matte"]} if v.get("matte") else {})} for k, v in sources.items() if k != OPENING}
    if main_matte:
        job_sources["main"] = {"photo": geos[0]["path"], "analysis": geos[0]["analysis"], "matte": main_matte}
    if cutout:                                                 # only the sources the storyboard uses, with the dish's cut-out and where it stands
        job_sources = CL.job_sources(last_ids["map"], geos)
    if clip:
        job_sources[OPENING] = {"kind": "video", "video": os.path.abspath(clip)}
    return {"name": "%s-%s-%s-%s" % (stem, pack, "cutout" if cutout else "multi", source), "mode": "multi", "look": "cutout" if cutout else "photo",
            "photo": geos[0]["path"], "source_photo": os.path.abspath(str(items[0]["path"])),
            "sources": job_sources, "storyboard": sb, "analysis": geos[0]["analysis"],
            "profile": _profile(text, pack, plan["end_card"]), "plan": plan, "source": source, "cached": cached, "fallback_reason": fallback,
            "length": {"requested": length, "actual": actual}, "scenes": _scene_lines_multi(info, sb, plan), "warnings": warnings, "usage": usage,
            "repairs": notes, "playbook": pb["version"], "fx": fx_report,
            "ai": {k: ai.get(k) for k in ("on", "language", "dish", "copy", "labels", "variety")} | {"callouts": CA.callout_labels(plan), "headline_words": list(text["words"]),
                                                                                                       "tagline": text["sub"] or text["summary"], "cta": text["cta"]}}


CUTOUT_WHY = {"cutout_too_small": "director_cutout_too_small", "cutout_too_big": "director_cutout_too_big", "cutout_haze": "director_cutout_haze",
              "cutout_touches_frame": "director_cutout_touches_frame", "cutout_pieces": "director_cutout_pieces", "cutout_ragged": "director_cutout_ragged",
              "cutout_hollow": "director_cutout_hollow", "cutout_off_focus": "director_cutout_off_focus",
              "cutout_unavailable": "director_cutout_unavailable", "cutout_unreadable": "director_cutout_unreadable"}


def _why(cfg, reasons):
    """The gate's reasons for refusing a cut-out (studio/cutout.py's codes), in one line of the config's language."""
    return "; ".join(_msg(cfg, CUTOUT_WHY[code], **{k: v for k, v in vals.items() if k != "error"}) for code, vals in reasons)


def _with_opening(make, clip, cfg):
    """make(clip) -> a video, tried with the opening clip first. A clip the plan cannot take (a hook longer than the clip, a clip the engine cannot
    read) is not used: the video is made without it, and the warning says why. The video says what happened under "opening"."""
    if not clip:
        return make(None)
    try:
        v = make(clip)
        v["opening"] = {"used": True, "clip": os.path.abspath(clip)}
        return v
    except DirectorRefusal as e:
        if e.code != "no_valid_storyboard":
            raise
        why = "; ".join(e.details.get("problems") or [e.message])[:300]
    v = make(None)
    v["opening"] = {"used": False, "clip": os.path.abspath(clip), "reason": why}
    v["warnings"].insert(0, _msg(cfg, "director_warn_opening_not_used", reason=why))
    return v


def _build(photos, given, text, info, cfg, length, pack, style, cuts, use_llm, use_cache, transport, sleep, names, out_dir, allow_upscale, bgs=None, avoid=(), clip=None, fxc=None):
    """The videos for a style and a look: (mode, [video]). bgs: the backgrounds a pick named (else the seed's). clip: an opening video (multi style only)."""
    videos = []
    mode = _style_of(style, photos)
    if cuts:
        geos = [geometry.build_stage(it, c, info["style"], cfg, str(out_dir)) for it, c in zip(photos, cuts)]
        seed = CL.seed_of(photos, given, pack)
        co = {"bgs": bgs or CL.pick_backgrounds(pack, seed, cfg, avoid), "seed": seed}
        mode = "multi"
        groups = [(photos, geos)] if style == "multi" or (style == "auto" and len(photos) >= 2) else [([it], [g]) for it, g in zip(photos, geos)]
        for k, (its, gs) in enumerate(groups):
            videos.append(_with_opening(lambda c, its=its, gs=gs, k=k: _make_multi(its, gs, info, text, given, cfg, length, pack, use_llm, use_cache, transport, sleep,
                                                                                    (names or {}).get(k), cutout=co, clip=c), clip, cfg))
    elif mode == "multi":
        geos = [geometry.build(it, info["style"], cfg, str(out_dir), allow_upscale) for it in photos]
        videos.append(_with_opening(lambda c: _make_multi(photos, geos, info, text, given, cfg, length, pack, use_llm, use_cache, transport, sleep, (names or {}).get(0), clip=c, fxc=fxc),
                                    clip, cfg))
    else:
        for i, it in enumerate(photos):
            geo = geometry.build(it, info["style"], cfg, str(out_dir), allow_upscale)
            videos.append(_make_video(it, geo, info, text, given, cfg, length, pack, use_llm, use_cache, transport, sleep, (names or {}).get(i)))
    return mode, videos


def _complete(want, cat, ctx, cfg, pack, photos, given, style, avoid):
    """The caller's choices as a whole pick: what they left out is the code's own (the kind's usual one, the first hook the headline fits, the pack's transition,
    every move the look has, the seed's backgrounds)."""
    kind = want.get("kind") or PK.code_kind(_style_of(style, photos), len(photos))
    can = CATALOGUE.allowed(cat, kind, pack, ctx["look"], avoid) if kind in cat["kinds"] else {"hooks": {}, "transitions": {}, "moves": {}, "backgrounds": {}}
    hook = want.get("hook") or next((h for h in ctx["hook_styles"] if h in can["hooks"]), None)
    tr = cfg["director"]["multi"]["transition"].get(pack)
    transition = want.get("transition") or (tr if tr in can["transitions"] else next(iter(can["transitions"]), None))
    moves = want["moves"] if "moves" in want else list(can["moves"])
    bgs = want["backgrounds"] if "backgrounds" in want else (CL.pick_backgrounds(pack, CL.seed_of(photos, given, pack), cfg, avoid) if ctx["look"] == "cutout" else [])
    return {"kind": kind, "looks": {"hook": hook, "transition": transition, "moves": moves, "backgrounds": bgs}}


def _style_of(style, photos):
    return style if style != "auto" else ("multi" if len(photos) >= 2 else "single")


def direct(photos, copy, length, *, pack=None, use_llm=True, cfg=None, out_dir=None, allow_upscale=None, use_cache=True,
           transport=None, sleep=time.sleep, names=None, style="auto", look="photo", picks="code", style_free=None, avoid_backgrounds=(), clip=None, want=None,
           variety=0, language=None, fx=None, backdrops=None):
    """style: "single" (the classic version-2 video, one per photo), "multi" (one video cut from several framings of the photo, or from all
    the photos if there are several) or "auto" (two or more photos: multi; one photo: single).
    look: "photo" (the dish in its photo, as always), "cutout" (the dish cut out and placed on a background drawn by code, a version-4
    storyboard; refused with the reasons if a cut-out is not good enough) or "auto" (cutout when every photo's cut-out passes the gate, else the
    photo, said in the warnings). With the cut-out look both styles use the multi-shot planner: single makes one video per photo (cut from
    several framings of it), multi one video from all the photos.
    picks: "code" (the default: the choices the code has always made) or "ai" (a Groq text model chooses a kind and looks from the catalogue, code checks every
    id, and anything outside it falls back to the code's choices; picks.py). style_free: whether a pick may change the style (default: only when style is "auto").
    avoid_backgrounds: backgrounds of the cut-out look the owner did not like: left out of the next build (by the model's menu and by the code's own choice).
    clip: the path of an opening video (mp4, ideally 9:16): the hook is played over it, a version-6 storyboard. It makes the video a multi-style one (one
    video from all the photos). A clip the plan cannot take is left out, and the warnings say why (video["opening"] tells which).
    fx: the effects of storyboard version 8 (director/fx.py: grade, backdrops behind the cut-out dish, events on the beats): True / False, or None for what the playbook's `effects`
    line says. Only for the photo look and several photos or a clip. backdrops: paths of photos of this order kept for the dish's background to change to (scenes already made).
    want: the caller's own choices, {"kind", "hook", "transition", "moves": [...], "backgrounds": [...]} (each optional; what is left out is the code's choice). They go
    through the catalogue's check like a model's pick; any that does not fit is not used, the code's own are, and a warning says why (picks["source"] is "fallback")."""
    cfg = cfg or cfgmod.load()
    D = cfg["director"]
    if clip is not None:
        if not os.path.isfile(str(clip)):
            raise DirectorRefusal("bad_clip", _msg(cfg, "director_clip_unreadable", reason="there is no file at that path"), clip=str(clip))
        style, style_free = "multi", False
    if style not in ("single", "multi", "auto"):
        raise DirectorRefusal("bad_style", _msg(cfg, "director_bad_style"))
    if look not in ("photo", "cutout", "auto"):
        raise DirectorRefusal("bad_look", _msg(cfg, "director_bad_look"))
    if picks not in ("code", "ai"):
        raise DirectorRefusal("bad_picks", _msg(cfg, "director_bad_picks"))
    if not photos:
        raise DirectorRefusal("no_photos", _msg(cfg, "director_no_photos"))
    most = CATALOGUE.max_photos()
    if len(photos) > most:
        raise DirectorRefusal("too_many_photos", _msg(cfg, "director_too_many_photos", count=len(photos), max=most), count=len(photos), max=most)
    lo, hi = D["length"]["min_s"], D["length"]["max_s"]
    if isinstance(length, bool) or not isinstance(length, (int, float)) or not lo <= length <= hi:
        raise DirectorRefusal("bad_length", _msg(cfg, "director_bad_length", min=lo, max=hi))
    problems = _photo_problems(photos, cfg)
    if problems:
        raise DirectorRefusal(problems[0]["code"], " ".join(p["message"] for p in problems), problems=problems)
    known = load_style("food")["packs"]["known"]
    pack, pack_source = _choose_pack(photos, pack, known, cfg)
    info = P.pack_info(pack)
    given = T.read_copy(copy, cfg)
    W = D["multi"]["writer"]
    ai = {"on": False, "language": language or W["language"], "variety": int(variety or 0), "dish": None, "copy": None}
    if use_llm and transport is None and W["enabled"] and "shop_name" in given:
        # the AI writes what the shop did not (the headline, one tagline, the button text; the labels come later, from the camera's spots): checked by code, never a fact, never a claim
        pb0 = PB.load(cfg)
        wc = WR.write_copy(cfg, pb0, given, photos, info["style"]["limits"]["chars"], ai["language"], None, sleep, use_cache)
        filled = WR.defaults(cfg, given, wc["fields"])
        ai.update(on=True, dish=wc["dish"], copy={"source": wc["source"], "written": wc["fields"], "problems": wc["problems"], "usage": wc["usage"]})
        try:
            text = T.place({**given, **{k: v for k, v in filled.items() if k not in given}}, info["style"], cfg)
            given = {**given, **{k: v for k, v in filled.items() if k not in given}}
        except DirectorRefusal:                                # the AI's text did not fit the pack after all: the defaults (the shop's name, the config's button) instead
            safe = WR.defaults(cfg, given, {})
            given = {**given, **{k: v for k, v in safe.items() if k not in given}}
            ai["copy"]["source"] = "default"
            text = T.place(given, info["style"], cfg)
    else:
        text = T.place(given, info["style"], cfg)
    text["ai"] = ai
    out_dir = out_dir or (cfgmod.SERVICE_DIR / D["out_dir"] / "prepared")
    cuts, fallback_notes = None, []
    if look != "photo":
        cuts = [CUT.cut(it["path"], cfg, vision=geometry.vision_data(it), out_dir=Path(out_dir) / "cutout") for it in photos]
        bad = [(it, c) for it, c in zip(photos, cuts) if not c["ok"]]
        if bad:
            names_bad = "; ".join("%s: %s" % (os.path.basename(str(it["path"])), _why(cfg, c["reasons"])) for it, c in bad)
            if look == "cutout":
                raise DirectorRefusal("cutout_failed", _msg(cfg, "director_cutout_failed", photo=os.path.basename(str(bad[0][0]["path"])), reasons=_why(cfg, bad[0][1]["reasons"])),
                                      photos=[os.path.basename(str(it["path"])) for it, _ in bad], reasons=[c["reasons"] for _, c in bad])
            fallback_notes = [_msg(cfg, "director_warn_cutout_fallback", photo=os.path.basename(str(it["path"])), reasons=_why(cfg, c["reasons"])) for it, c in bad]
            cuts = None
    fx_ctx = None
    if look == "photo" and cuts is None and (clip or _style_of(style, photos) == "multi") and FXD.enabled(cfg, PB.load(cfg), fx):
        # effects: the dish is cut out of every photo (cached by the photo's bytes); a photo whose cut-out fails the gate keeps its own background, said in the warnings
        co = [CUT.cut(it["path"], cfg, vision=geometry.vision_data(it), out_dir=Path(out_dir) / "cutout") for it in photos]
        fx_ctx = {"cuts": [c if c["ok"] else None for c in co], "why": [_why(cfg, c["reasons"]) if not c["ok"] else "" for c in co],
                  "backdrops": _backdrop_sources(backdrops)}
    choice = {"pick": None, "source": "code", "reason": "", "problems": [], "cached": False, "usage": None}
    if picks == "ai":
        cat = CATALOGUE.load()
        free = style == "auto" if style_free is None else style_free
        ctx = PK.context(cfg, pack, "cutout" if cuts else "photo", len(photos), text, None if free else _style_of(style, photos), avoid_backgrounds)
        choice = PK.choose(cfg, cat, ctx, photos, text, length, _cache_dir(cfg), use_cache, transport, sleep)
    if want:
        cat = CATALOGUE.load()
        ctx = PK.context(cfg, pack, "cutout" if cuts else "photo", len(photos), text, _style_of(style, photos) if clip else None, avoid_backgrounds)
        pick = _complete(want, cat, ctx, cfg, pack, photos, given, style, avoid_backgrounds)
        problems = CATALOGUE.check_pick(cat, pick, ctx)
        choice = PK._fallback(problems) if problems else {"pick": pick, "source": "caller", "reason": "", "problems": [], "cached": False, "usage": None}
    used_style, built = style, None
    if choice["pick"]:                                       # a checked pick: its style, its hook, the config it plans with
        pick = choice["pick"]
        used_style = cat["kinds"][pick["kind"]]["style"]
        try:
            built = _build(photos, given, dict(text, hook_styles=[pick["looks"]["hook"]]), info, PK.overlay(cfg, cat, pack, pick), length, pack, used_style, cuts, use_llm, use_cache,
                           transport, sleep, names, out_dir, allow_upscale, bgs=pick["looks"]["backgrounds"] or None, avoid=avoid_backgrounds, clip=clip, fxc=fx_ctx)
        except DirectorRefusal as e:                         # the engine has the last word: the code's own choices, and said so
            choice = PK._fallback(["%s: %s" % (e.code, e.message)], choice["reason"])
            used_style = style
    if built is None:
        built = _build(photos, given, text, info, cfg, length, pack, style, cuts, use_llm, use_cache, transport, sleep, names, out_dir, allow_upscale, avoid=avoid_backgrounds, clip=clip, fxc=fx_ctx)
    mode, videos = built
    for v in videos:
        v["picks"] = {"kind": choice["pick"]["kind"] if choice["pick"] else PK.code_kind(_style_of(style, photos), len(photos)), "source": choice["source"], "reason": choice["reason"],
                      "problems": choice["problems"], "asked": choice["pick"]["looks"] if choice["pick"] else None, "used": PK.used_looks(v["storyboard"])}
        PK.log.info("picks: %s %s hook=%s transitions=%s moves=%s backgrounds=%s", v["picks"]["kind"], v["picks"]["source"], v["picks"]["used"]["hook"], v["picks"]["used"]["transitions"],
                    v["picks"]["used"]["moves"], v["picks"]["used"]["backgrounds"])
    for v in videos:
        v["warnings"] = fallback_notes + v["warnings"]
        if want and choice["source"] == "fallback":
            v["warnings"].insert(0, _msg(cfg, "director_warn_choices_not_used", reason="; ".join(choice["problems"])))
    sources = sorted({v["source"] for v in videos})
    return {"status": "ok", "mode": mode, "style": _style_of(used_style, photos), "picks": videos[0]["picks"], "look": "cutout" if cuts else "photo", "pack": pack, "pack_source": pack_source, "length": length, "model": D["model"] if use_llm else None,
            "source": sources[0] if len(sources) == 1 else "mixed", "videos": videos,
            "warnings": [w for v in videos for w in v["warnings"]]}


def write_outputs(result, out_root):
    """Write each video's storyboard.json, analysis.json, profile.json and director.json to <out_root>/<name>/ (the existing render
    tool deletes its own output folder, so a render goes elsewhere). Returns {name: folder}."""
    folders = {}
    for v in result["videos"]:
        d = os.path.join(out_root, v["name"])
        os.makedirs(d, exist_ok=True)
        for fname, obj in (("storyboard.json", v["storyboard"]), ("analysis.json", v["analysis"]), ("profile.json", v["profile"]),
                           ("director.json", {k: x for k, x in v.items() if k not in ("storyboard", "analysis", "profile", "sources")})):
            with open(os.path.join(d, fname), "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, indent=1)
        if v.get("sources"):                      # a multi-photo video: the other photos and their analyses, for `render_storyboard.py --sources`
            listing = {}
            for sid, s in v["sources"].items():
                if s.get("kind") == "video":      # the opening clip: its path only
                    listing[sid] = {"kind": "video", "video": os.path.abspath(s["video"])}
                    continue
                with open(os.path.join(d, sid + ".analysis.json"), "w", encoding="utf-8") as f:
                    json.dump(s["analysis"], f, ensure_ascii=False, indent=1)
                listing[sid] = {"photo": os.path.abspath(s["photo"]), "analysis": sid + ".analysis.json"}
                if s.get("kind") == "cutout":     # the cut-out look: where the dish's cut-out is and where it stands on its stage
                    listing[sid].update(kind="cutout", cutout=os.path.abspath(s["cutout"]), place=s["place"])
                if s.get("matte"):                # version 8: the dish cut out of this photo (a backdrop can go behind it)
                    listing[sid]["matte"] = s["matte"]
            with open(os.path.join(d, "sources.json"), "w", encoding="utf-8") as f:
                json.dump(listing, f, ensure_ascii=False, indent=1)
        folders[v["name"]] = d
    return folders


def summary(result):
    """A few lines for a person: the pack, where each plan came from, the scenes, the warnings."""
    out = ["pack: %s (%s), style: %s, look: %s" % (result["pack"], "asked for" if result["pack_source"] == "override" else "from the photo", result.get("mode", "single"),
                                                      result.get("look", "photo"))]
    for v in result["videos"]:
        src = {"llm": "Groq plan%s (%s)" % (" from the cache" if v["cached"] else "", result["model"]), "baseline": "deterministic baseline",
               "fallback": "FELL BACK to the baseline"}[v["source"]]
        out.append("%s: %s%s, %.2f s of %g s asked" % (v["name"], src, " (repaired in code: %d changes)" % len(v["repairs"]) if v.get("repairs") else "",
                                                       v["length"]["actual"], v["length"]["requested"]))
        out.append("  scenes: " + " | ".join(v["scenes"]))
        if v["fallback_reason"]:
            out.append("  why: " + v["fallback_reason"])
        u = v["picks"]["used"]
        out.append("  picks: %s (%s), hook %s, transitions %s, moves %s, backgrounds %s" % (v["picks"]["kind"], v["picks"]["source"], u["hook"], "+".join(u["transitions"]),
                                                                                         "+".join(u["moves"]) or "-", "+".join(u["backgrounds"]) or "-"))
        if v["picks"]["reason"]:
            out.append("  reason: " + v["picks"]["reason"])
        for p in v["picks"]["problems"]:
            out.append("  picks problem: " + p)
    out += ["warning: " + w for w in result["warnings"]]
    return "\n".join(out)
