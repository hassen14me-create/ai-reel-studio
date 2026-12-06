# The playbook: storyboard/styles/food/playbook.md, plain language, edited by Hassan without code. The director AI reads the whole file on every plan (the camera step, the
# text writer and the plan prompt each carry it), its version (a hash of the file) is part of their cache keys, and the lines under "## Numbers" (`- name: value`) and the
# list under "## Words never used ..." are read by the code, so editing a number changes the edit even where the AI would not. A missing or damaged file, or a missing
# number, falls back to config director.multi.playbook (the same defaults), so the director never fails because of the file.
#   load(cfg) -> {"text": str, "version": "ab12cd34ef", "settings": {...}, "avoid": [...], "path": str}
import hashlib
import os
import re

import storyboard

DEFAULT_PATH = os.path.join(os.path.dirname(storyboard.__file__), "styles", "food", "playbook.md")
NUMBER_LINE = re.compile(r"^\s*[-*]\s*([a-z_]+)\s*:\s*(.+?)\s*$")
BOOL = {"yes": True, "true": True, "on": True, "no": False, "false": False, "off": False}


def _value(raw, default):
    """A setting's text as the type of its default: a bool (yes / no), an int, a range "2-3" -> [2, 3], a list "a, b" -> ["a", "b"]."""
    raw = re.sub(r"\s*\(.*$", "", raw).strip()
    if isinstance(default, bool):
        return BOOL.get(raw.lower(), default)
    if isinstance(default, int):
        return int(raw) if re.fullmatch(r"-?\d+", raw) else default
    if isinstance(default, float):
        return float(raw) if re.fullmatch(r"-?\d+(\.\d+)?", raw) else default
    if isinstance(default, list) and default and isinstance(default[0], int):
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", raw)
        if m and int(m.group(1)) <= int(m.group(2)):
            return [int(m.group(1)), int(m.group(2))]
        return [int(raw), int(raw)] if re.fullmatch(r"\d+", raw) else default
    if isinstance(default, list):
        items = [x.strip() for x in raw.split(",") if x.strip()]
        return items or default
    return raw or default


def parse(text, defaults):
    """(settings, avoid) from the file's text: the `- name: value` lines under "## Numbers" for the names in `defaults` (anything else is ignored), and the bullet lines
    under the "Words never used" heading."""
    settings, avoid, section = dict(defaults), [], ""
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip().lower()
            continue
        if section.startswith("numbers"):
            m = NUMBER_LINE.match(line)
            if m and m.group(1) in defaults:
                settings[m.group(1)] = _value(m.group(2), defaults[m.group(1)])
        elif section.startswith("words never used"):
            m = re.match(r"^\s*[-*]\s+(.+?)\s*$", line)
            if m:
                avoid.append(m.group(1))
    return settings, avoid


def load(cfg):
    """The playbook as the director uses it. The file is read every time (a few KB), so an edit is picked up by the next plan."""
    P = cfg["director"]["multi"]["playbook"]
    path = P.get("path") or DEFAULT_PATH
    path = path if os.path.isabs(path) else os.path.join(os.path.dirname(DEFAULT_PATH), path)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        text = ""
    settings, avoid = parse(text, P["defaults"])
    return {"text": text, "version": hashlib.sha256(text.encode("utf-8")).hexdigest()[:10], "settings": settings,
            "avoid": avoid or list(P["avoid"]), "path": path}


def overlay(cfg, pb):
    """The config the director plans with: the playbook's punch-in and drop transition switches, the detail-shot floor (the playbook's detail_shots minimum of shots that last
    callout_min_shot_beats or more, which multi.structure gives the main part) and its pacing (`shape`, see shape_of). A copy along the path that changes: the caller's config is
    not touched."""
    S = pb["settings"]
    M = dict(cfg["director"]["multi"])
    if not S["punch_in"]:
        M["punch"] = dict(M["punch"], max=0)
    if not S["drop_transition"]:
        M["transition"] = {k: None for k in M["transition"]}
    M["detail_floor"] = {"count": S["detail_shots"][0], "beats": S["callout_min_shot_beats"]}
    M["shape"] = shape_of(S)
    return dict(cfg, director=dict(cfg["director"], multi=M))


def shape_of(S):
    """The playbook's pacing as the director reads it, or None when the playbook has none (the older, quicker way): shot_min_s (the shortest opening or detail shot, seconds),
    plain ([lo, hi] plain shots between the hook and the end card, from shots_total less those two; None: no count asked) and hero_in_hook (the hook is also the hero shot,
    so the first shot after it is a detail shot). With a shape there is no fast part: no punch-in, no transition into it, no shots shortened for speed."""
    lo, hi = S["shots_total"]
    if not (S["shot_min_s"] or hi or S["hero_in_hook"]):
        return None
    return {"shot_min_s": S["shot_min_s"], "plain": [max(lo - 2, 1), max(hi - 2, 1)] if hi else None, "hero_in_hook": bool(S["hero_in_hook"])}


def shot_type(plan_shot, index, plan, hero=True):
    """Which kind of shot a plain shot of a plan is, for the camera: "hero" (the first plain shot after the hook; none when the hook is the hero shot), "detail" (a shot that
    carries a callout) or "quick"."""
    if plan_shot.get("callouts") or plan_shot.get("detail"):
        return "detail"
    first = next((i for i, s in enumerate(plan["shots"], 1) if s["block"] == "shot"), None) if hero else None
    return "hero" if index == first else "quick"
