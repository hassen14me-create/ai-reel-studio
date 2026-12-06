# Sources of a version-3 storyboard: what a shot is cut from. Today every source is a photo; the contract below is what a video clip would
# have to offer to be added later (NOT built): a class in SOURCE_KINDS whose objects have
#   kind                       "photo" | (later) "video"
#   source_size, pw, ph, oy    the size as supplied and as fitted to 9:16; oy: rows added on top (or cut) by the fitting
#   base                       fitted pixels -> screen pixels at zoom 1
#   to_fitted(x, y)            supplied pixels -> fitted pixels
#   image_at(t)                the skia image to draw at the shot's time t (a photo has one; a clip would decode a frame)
#   blur                       a blurred, darkened copy for the end card's background
# The camera, the crop windows, the grade and the mix rules read only these, so they do not care what the source is.
# A job gives them as {"photo": path, "analysis": {...}} for the default source "main" and, for the others, job["sources"] = {id: {...}}.
from .photo import Photo
from .timeline import OPENING, SOURCE_KINDS, SOURCE_KINDS_V4, StoryboardError, base_version

MAIN = "main"


def declared(sb):
    """The ids a storyboard says it uses (default: just "main"); a malformed list is left for resolve() to report."""
    ids = sb.get("sources") if isinstance(sb, dict) else None
    return ids if isinstance(ids, list) and ids and all(isinstance(x, str) for x in ids) else [MAIN]


def grade_on(sb):
    """Whether the pack's grade is applied: "pack" (the default when the video uses two or more sources) or "off"."""
    return sb.get("grade", "pack" if len([x for x in declared(sb) if x != OPENING]) >= 2 else "off") == "pack"


def grade_of(style, sb):
    """The grade the photos are loaded with (the pack's target and how hard to pull toward it), or None."""
    ms = style.get("multishot")
    if base_version(sb) == 4:                      # a stage's dish is lit by its own background: no grade
        return None
    if not ms or not grade_on(sb) or "grade" not in ms.get("pack", {}):
        return None
    return {"target": ms["pack"]["grade"], "how": ms["grade"]}


def load(job, style, sb):
    """{id: {"kind", "photo": Photo, "analysis"}} for the sources the storyboard declares; raises StoryboardError for one that is
    missing from the job or of a kind this engine cannot read yet."""
    extra, E, out = job.get("sources") or {}, [], {}
    grade = grade_of(style, sb)
    for sid in declared(sb):
        if sid in extra:
            s = extra[sid]
        elif sid == MAIN:
            s = {"photo": job["photo"], "analysis": job["analysis"], **({"matte": job["matte"]} if job.get("matte") else {})}
        else:
            E.append('sources: "%s" is not in the job (the job has %s)' % (sid, ", ".join([MAIN] + sorted(extra)) or MAIN))
            continue
        kind = s.get("kind", "photo")
        kinds = (SOURCE_KINDS_V4 if base_version(sb) == 4 else SOURCE_KINDS) + (("video",) if sb.get("version") == 6 or (sb.get("version") in (7, 8) and sb.get("of") == 6) else ())
        if kind not in kinds:
            E.append('sources["%s"].kind: "%s" is not supported yet (%s)' % (sid, kind, ", ".join(kinds)))
            continue
        if kind == "video":                        # version 6: the opening clip (clip.py), cut into frames at the storyboard's fps on its first frame
            from .clip import Clip
            out[sid] = {"kind": kind, "photo": Clip(s["video"], sb.get("fps", style["fps"])), "analysis": {}}
            continue
        if kind == "cutout":                       # version 4: a dish on a stage drawn by code (stage.py); its look is the storyboard's "stages"
            from .stage import Stage
            st = (sb.get("stages") or {}).get(sid)
            if not isinstance(st, dict):
                E.append('stages["%s"]: missing (the source is a cut-out: give its background {"bg": ...})' % sid)
                continue
            out[sid] = {"kind": kind, "photo": Stage(s, style, st), "analysis": s.get("analysis") or {}}
            continue
        ph = Photo(s["photo"], s["analysis"], style.get("photo_finish"), grade)
        if s.get("matte") and sb.get("version") == 8:      # version 8: the dish cut out of this photo (studio/cutout.py), so a shot can put another backdrop behind it (fx.py)
            from .fx import make_matte
            try:
                make_matte(ph, s["matte"]["png"], s["matte"]["crop"], s["matte"]["size"])
            except (OSError, ValueError, KeyError):
                pass                                    # a cut-out that does not fit its photo is left out: the shot keeps the photo's own background
        out[sid] = {"kind": kind, "photo": ph, "analysis": s["analysis"]}
    if E:
        raise StoryboardError(E)
    return out
