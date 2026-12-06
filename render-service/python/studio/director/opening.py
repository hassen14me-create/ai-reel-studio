# The opening clip: a version-3 or 4 storyboard whose hook is played over a video clip, as a version-6 storyboard (storyboard/clip.py).
# The director's plan is not changed: the hook keeps its words, its style and its length; only its picture is the clip, and the clip's
# source is added to the storyboard. The engine's own validator then has the last word (the hook may not be longer than the clip).
from storyboard.timeline import OPENING, base_version

LOSES = ("crop", "focus", "zoom", "enter", "pop", "sweep", "punch", "camera")          # framing that only means something on a photo or a stage


def apply(sb):
    """The storyboard with its hook over the opening clip: version 6 with the base version it had, the clip first in "sources"."""
    base = base_version(sb)
    ids = [x for x in (sb.get("sources") or ["main"]) if x != OPENING]
    scenes = [dict(s) for s in sb["scenes"]]
    for s in scenes[1:-1]:
        s.setdefault("src", ids[0])                 # (a scene without one followed the previous scene's source; the end card never names one)
    hook = {k: v for k, v in scenes[0].items() if k not in LOSES}
    hook.update(src=OPENING, move="hold")
    scenes[0] = hook
    return dict(sb, version=6, base=base, sources=[OPENING] + ids, scenes=scenes)
