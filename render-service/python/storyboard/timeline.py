# Storyboard -> resolved timeline. Checks every field against the style's limits, fills in each block's defaults, turns
# scene-relative times into absolute ones and derives the sound events from what happens on screen, so the director only
# says what to show and for how long. Pure (no drawing); the label placement and the safe-zone check are in scene.py.
#
# A storyboard, version 1 (the first blocks; the reference reproduction):
#   { "style": "food", "fps": 30, "safe_zone": true, "seed": 4,
#     "scenes": [ {"block": "hook", "dur": 3.0, "words": [...], "sub": "..."},
#                 {"block": "closeup", "dur": 2.0, "focus": "<item>", "zoom": 1.75, "callout": true},
#                 {"block": "overview", "dur": 5.0, "callouts": ["<item>", ...]},
#                 {"block": "end_card", "dur": 6.0, "summary": "...", "cta": "..."} ],
#     "overlays": [ {"type": "title", "text": "..."}, {"type": "watermark"}, {"type": "steam"} ] }
# Version 2 (the bigger menu) adds, each from the shop's pack menu:
#   "labels": "pill" | "bar"; the hook's "style": "pop" | "kinetic" | "stamp" | "calligraphy" (the title follows it);
#   on a middle scene "in": the transition into it (move, cut, flash, dip, leak, arch, push, zoom) and "move": the camera
#   (push, pull, drift, tilt, focus); the blocks spotlight, punch, split (2-3 items side by side), list (lines that build
#   one by one), price (a typed price on a badge: "style": "drop" | "slam"); the overlay ribbon (typed words on a band);
#   scenes in "beats" of the pack's music; "typed": Hassan's words, the only source of numbers and offers on screen;
#   "drop": the scene the music drops on (default: the first split, list, price, punch-in or spotlight, else the cut after
#   the hook; a track's drop lands there, default the cut after the hook). Version 2's music is the pack's band
#   (sound/arrange.py and sound/packs/), its beat the band's; version 1 keeps the reference's synthesized music.
# Track mode (a track.json from track.py): the beats are the track's (or its half or double beats), scenes given in
# seconds snap to whole beats, and the music is the track cut to the video (see track.py).
# and is checked against the mix rules (the style's rules, with the pack's own pacing): order, rhythm on the beat, limits
# per video, each refused with its reason.
# Times inside a scene ("at", "until") are seconds from the scene's start. Items are the ids of the photo's analysis
# (later: the vision step), so a storyboard never holds pixel positions unless it gives a [x, y] focus on purpose.
# The look (pack, accent colour, end-card layout) is not the storyboard's: it comes from the shop's profile (videoLook).
# A run of scenes joined by camera moves is one shot with one camera; any other transition starts a new shot with its
# own camera, and the two shots are drawn together while the transition runs.
import json
import math
import os
import re
import unicodedata
from collections import Counter

from .ease import drop_end, drop_times, r6

STYLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "styles")
SCREEN_W, SCREEN_H = 1080, 1920
TOP_KEYS = {"version", "style", "fps", "safe_zone", "seed", "scenes", "overlays", "note"}
TOP_KEYS_V2 = TOP_KEYS | {"labels", "typed", "drop"}
SCENE_KEYS = {
    "hook": {"block", "dur", "words", "sub", "camera"},
    "closeup": {"block", "dur", "focus", "zoom", "camera", "callout", "callouts"},
    "overview": {"block", "dur", "camera", "callouts", "zoom_end"},
    "end_card": {"block", "dur", "summary", "cta"},
}
_MID = {"in"}
SCENE_KEYS_V2 = {b: k | {"beats"} for b, k in {
    **SCENE_KEYS,
    "hook": SCENE_KEYS["hook"] | {"style"},
    "closeup": SCENE_KEYS["closeup"] | _MID | {"move"},
    "overview": SCENE_KEYS["overview"] | _MID | {"move"},
    "spotlight": {"block", "dur", "focus", "zoom", "label", "camera", "move"} | _MID,
    "punch": {"block", "dur", "focus", "steps", "every"} | _MID,
    "split": {"block", "dur", "items", "labels"} | _MID,
    "list": {"block", "dur", "title", "lines"} | _MID,
    "price": {"block", "dur", "price", "unit", "label", "style", "focus"} | _MID}.items()}
# Version 3 (the cut-based menu, see docs/multishot-design.md): hook, shot, price, end_card; a scene may name its source and its framing.
FRAME_KEYS = {"src", "crop", "focus", "zoom", "move"}
SCENE_KEYS_V3 = {
    "hook": SCENE_KEYS["hook"] | {"beats", "style"} | FRAME_KEYS,
    "shot": {"block", "dur", "beats", "in", "punch", "camera"} | FRAME_KEYS,         # camera: the shot's own path, a list of keyframes (below), instead of a framing and a move
    "price": SCENE_KEYS_V2["price"] | FRAME_KEYS,
    "end_card": SCENE_KEYS["end_card"] | {"beats"}}
TOP_KEYS_V3 = TOP_KEYS_V2 | {"sources", "grade"}
V3_MOVES = ("hold", "push", "pull")
# Version 4 (the cut-out look, storyboard/stage.py): version 3's scenes on sources that are cut-outs, each with a background ("stages"), and
# more of the camera (drift, rise, fall, slide_l, slide_r, orbit) and of the dish (enter, pop, sweep). Versions 1-3 never read any of it.
V4_FRAME_KEYS = FRAME_KEYS | {"enter", "pop", "sweep"}
SCENE_KEYS_V4 = {
    "hook": SCENE_KEYS_V3["hook"] | V4_FRAME_KEYS,
    "shot": SCENE_KEYS_V3["shot"] | V4_FRAME_KEYS,
    "price": SCENE_KEYS_V3["price"] | V4_FRAME_KEYS,
    "end_card": SCENE_KEYS_V3["end_card"]}
TOP_KEYS_V4 = (TOP_KEYS_V3 - {"grade"}) | {"stages"}
V4_MOVES = V3_MOVES + ("drift", "rise", "fall", "slide_l", "slide_r", "orbit")
SOURCE_KINDS = ("photo",)                                  # source.py: what a shot can be cut from (a video clip would be added here)
SOURCE_KINDS_V4 = ("cutout",)
# Version 5: a storyboard of version 2, 3 or 4 ("base") with the owner's own lines on the end card: "info": [{"slot": "address" | "hours" | "delivery",
# "text": ...}], each only when typed, letter by letter. Everything else reads the base version, so versions 1-4 never reach any of this.
# Version 6: a version-3 or 4 storyboard ("base") whose hook is played over a video clip, the opening (storyboard/clip.py): the source "clip" (kind
# "video"), used by the first scene only, which keeps its text and loses its framing (the clip fills the frame, 9:16). It may carry the end card's
# "info" as version 5 does. Everything after the hook is the base version's. Versions 1-5 never reach any of this.
OPENING = "clip"
OPENING_HOOK_KEYS = {"block", "dur", "beats", "words", "sub", "camera", "style", "src", "move"}
INFO_SLOTS = ("address", "hours", "delivery", "phone")
INFO_PLAIN = "0123456789٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹ .,:/()%+&#!٪٫٬،؛؟–—-"       # besides Arabic letters and marks: digits, and the marks that keep a line right to left
OVERLAY_KEYS = {"title": {"type", "text", "scene", "at"}, "watermark": {"type", "scene", "at"}, "steam": {"type", "scene", "at", "len"},
                "ribbon": {"type", "text", "scene", "at"}}
CALLOUT_KEYS = {"item", "label", "at", "until", "offset"}
CALLOUT_KEYS_V7 = {"pt", "label", "at", "until", "offset"}
KEY_KEYS = {"at", "focus", "zoom"}
KEY_KEYS_V3 = KEY_KEYS | {"ease"}                         # a version-3 shot's keyframe may also say how the camera arrives at it: "io" (eases in and out, the default) or "lin" (an even speed)
KEY_EASES = ("io", "lin")
KEY_EASES_V8 = KEY_EASES + ("flow",)                      # version 8: "flow" joins two moves at an even speed each into one path (photo.py Camera): the change of move between them is eased
FX_KEYS = {"grade", "backdrop", "events"}                  # version 8: a hook's or a shot's own effects (fx.py)
FX_EVENTS = {"sweep": {"type", "at", "len"}, "focus": {"type", "at", "len", "to"}, "grade": {"type", "at", "len", "to"}, "bg": {"type", "at", "len", "to", "how", "dir"},
             "phrase": {"type", "at", "len", "text"}, "ingredient": {"type", "at", "len", "label", "pt", "until"},
             "layers": {"type", "at", "len", "lag"}, "turn": {"type", "at", "len", "deg", "dir"}}      # the 3D moves (depth.py)
LOOK_KEYS = {"pack", "accent", "endCard"}
PACK_KEYS = ("fonts", "palette", "pattern", "particles", "emblem", "music", "sfx", "blocks", "hooks", "labels")
CARD_EXTRAS = {"fx": "house_steam", "sheen": "sheen", "pulse": "pulse"}   # an element's second timing -> its name in "end"
MOVES = {"closeup": ("push", "drift", "tilt", "focus"), "spotlight": ("push", "drift", "focus"), "overview": ("pull", "tilt", "drift")}
SHOWS_DISH = ("closeup", "overview", "spotlight", "punch", "split", "shot")
# the service's digit guard (src/slots.js checkDigitsTyped): a digit run with its separators, one number at a time
DIGIT_RUN = re.compile(r"[0-9٠-٩۰-۹](?:[0-9٠-٩۰-۹.,٫٬/:-]*[0-9٠-٩۰-۹])?")


class StoryboardError(Exception):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("storyboard: " + "; ".join(self.problems))


def _json(f):
    with open(f, encoding="utf-8") as fh:
        return json.load(fh)


def load_style(name, look=None):
    """The style for a business type with the shop's pack merged in. look: the profile's videoLook {pack, accent,
    endCard}; any part left out takes the pack's first (the default pack: the style's "packs.default")."""
    f = os.path.join(STYLES_DIR, f"{name}.json")
    if not os.path.isfile(f):
        known = sorted(x[:-5] for x in os.listdir(STYLES_DIR) if x.endswith(".json"))
        raise StoryboardError([f'style "{name}" not found (known: {", ".join(known)})'])
    st = _json(f)
    look = look or {}
    if not isinstance(look, dict): raise StoryboardError(["the profile's videoLook: an object {pack, accent, endCard}"])
    E = []
    _unknown(look, LOOK_KEYS, "the profile's videoLook", E)
    packs = st["packs"]
    pname = look.get("pack") or packs["default"]
    if pname not in packs["known"]: raise StoryboardError(E + [f'videoLook.pack: "{pname}" is not a {name} pack (known: {", ".join(packs["known"])})'])
    pack = _json(os.path.join(STYLES_DIR, name, f"{pname}.json"))
    accents = {a["id"]: a for a in pack["accents"]}
    aid = look.get("accent") or pack["accents"][0]["id"]
    if aid not in accents: E.append(f'videoLook.accent: "{aid}" is not a {pname} colour (known: {", ".join(accents)})')
    card = look.get("endCard") or pack["end_cards"][0]
    if card not in pack["end_cards"]: E.append(f'videoLook.endCard: "{card}" is not a {pname} end card (known: {", ".join(pack["end_cards"])})')
    if E: raise StoryboardError(E)
    for k in PACK_KEYS: st[k] = pack[k]
    st["font_scale"] = pack.get("font_scale", {})          # a wide font's sizes scaled to the layout's (Lalezar's)
    st["palette"] = {**pack["palette"], **accents[aid]["palette"]}
    # the pack's middle: its camera moves, transitions (and their lengths: the cut rhythm), price styles and pacing
    for k in ("moves", "transitions", "prices"): st[k] = pack.get(k, st["menus"][k])
    st["moves_default"] = {**st["menus"]["moves_default"], **pack.get("moves_default", {})}
    st["transition_len"] = {**st["transition_len"], **pack.get("transition_len", {})}
    st["rules"] = {**st["rules"], **pack.get("rules", {})}
    st["limits"] = {**st["limits"], "dur": {**st["limits"]["dur"], **pack.get("limits", {}).get("dur", {})}}   # a slow pack's longer hook
    st["defaults"] = {k: {**v, **pack.get("defaults", {}).get(k, {})} for k, v in st["defaults"].items()}
    st["look"] = {"pack": pname, "accent": aid, "end_card": card}
    if st.get("multishot"): st["multishot"] = {**st["multishot"], "pack": st["multishot"]["packs"].get(pname, {})}
    return st


def split_address(a):
    """The profile's one address field -> one or two lines: split at the last " - " (area, then the landmark)."""
    a = (a or "").strip()
    if not a: return []
    i = a.rfind(" - ")
    return [a[:i].strip(), a[i + 3:].strip()] if i > 0 else [a]


def shop_from_profile(profile, profile_dir=None):
    """A shop profile (render-service profile.json format) -> what the end card shows (text exactly as saved) and the
    shop's video look (profile.videoLook: {pack, accent, endCard}, all optional)."""
    c = profile.get("contact") or {}
    logo = None
    if profile_dir and profile.get("logo"):
        f = os.path.join(profile_dir, "logo.png")
        logo = f if os.path.isfile(f) else None
    return {"name": profile.get("name") or "", "phone": c.get("phone") or c.get("whatsapp") or None,
            "address": split_address(c.get("address")), "logo": logo, "look": profile.get("videoLook")}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _unknown(obj, allowed, where, E):
    for k in obj:
        if k not in allowed: E.append(f"{where}: unknown field \"{k}\" (allowed: {', '.join(sorted(allowed))})")


def _text(v, n, where, E, need=True):
    if v is None:
        if need: E.append(f"{where}: missing")
        return None
    if not isinstance(v, str) or not v.strip(): E.append(f"{where}: a non-empty text"); return None
    if "\n" in v: E.append(f"{where}: one line only"); return None
    if len(v) > n: E.append(f"{where}: {len(v)} characters, at most {n}"); return None
    return v


def base_version(sb):
    """The version a storyboard is read as: a version-5 storyboard is its base (2, 3 or 4) with lines on the end card, a version-6 one its base
    (3 or 4) with an opening clip (and perhaps those lines)."""
    ver = sb.get("version", 1)
    if ver in (7, 8):                                       # a version-7 storyboard is the version in "of" with callouts on its shots; a version-8 one also has effects (fx.py)
        ver = sb.get("of", 3)
    return sb.get("base") if ver in (5, 6) else ver


def phone_unsafe(text):
    """Why a phone number would not draw safely, or None: digits (any kind) with spaces, dashes, a leading + or brackets, 7 to 15 digits, nothing else."""
    digits = [ch for ch in text if ch.isdigit()]
    if not 7 <= len(digits) <= 15: return "a phone number has 7 to 15 digits"
    bad = sorted({ch for ch in text if not (ch.isdigit() or ch in " +-()")})
    return "only digits, spaces, + and - (%s)" % " ".join(bad) if bad else None


def info_unsafe(text, slot=None):
    """Why a line for the end card's info would not draw safely right to left, or None: it must hold an Arabic letter, and nothing but Arabic, digits and plain
    marks (no direction controls, no Latin run, no emoji) that some font in the repo has (a letter the pack's font lacks comes from another: gfx.font_runs)."""
    from .gfx import undrawable
    if slot == "phone": return phone_unsafe(text) or ("a character no font here can draw (%s)" % " ".join(undrawable(text)) if undrawable(text) else None)
    arabic = lambda ch: unicodedata.category(ch)[0] in "LM" and unicodedata.name(ch, "").startswith("ARABIC")
    if not any(arabic(ch) and unicodedata.category(ch)[0] == "L" for ch in text): return "no Arabic letter"
    bad = sorted(set(undrawable(text)) | {ch for ch in text if not (ch in INFO_PLAIN or arabic(ch))})
    return "a character no font here can draw right to left (%s)" % " ".join(bad) if bad else None


def digits_typed(value, typed, allowed, what, E):
    """The service's digit guard: every number in a text on screen appears, character for character, in what Hassan typed
    (or in the allowed texts, e.g. the shop's phone). 7000 is not 7,000, nor ٧٠٠٠."""
    if not value: return
    src = unicodedata.normalize("NFC", "\n".join([typed or ""] + [a for a in allowed if a]))
    found = list(dict.fromkeys(DIGIT_RUN.findall(unicodedata.normalize("NFC", value))))
    missing = [d for d in found if d not in src]
    if missing:
        E.append(f"{what}: {', '.join(f'«{d}»' for d in missing)} is not a number Hassan typed (the storyboard's \"typed\"), or not in the same digits")


def resolve(sb, analysis, style, photo, shop, track=None, sources=None):
    """sb: the storyboard; analysis: {items, plate, steam?, extend?}; photo: the fitted Photo (for oy, base, size);
    shop: shop_from_profile(); track: a checked track (track.load_track) to cut the video to, or None for the pack's own
    music; sources: a version-3 storyboard's other sources, {id: {"photo": Photo, "analysis": {...}, "kind": "photo"}} ("main"
    is photo + analysis). Returns the timeline (a JSON-able dict) or raises StoryboardError with every problem."""
    E = []
    lim, dfl = style["limits"], style["defaults"]
    if not isinstance(sb, dict): raise StoryboardError(["the storyboard is not a JSON object"])
    ver = sb.get("version", 1)
    v7 = ver in (7, 8)
    v8 = ver == 8
    if v7:          # version 7: a version-3, 5 or 6 storyboard ("of") whose shots also carry "callouts" (labels on the food, below); it is read as that version
        # version 8 is a version 7 whose hook and shots may also carry "fx" (storyboard/fx.py: grade, backdrop behind a cut-out dish, events on the beat), whose camera
        # keys may be "flow" keys, and whose hook may be the "phrase" style; nothing of it is read for any other version
        of = sb.get("of")
        if of not in (3, 5, 6): E.append("of: a version-%d storyboard is a version 3, 5 or 6 storyboard whose shots carry callouts" % ver); of = 3
        sb = {k: v for k, v in sb.items() if k != "of"}
        sb["version"] = ver = of
    v6 = ver == 6
    v5 = ver in (5, 6)
    if v6:
        ver = sb.get("base")
        if ver not in (3, 4): E.append("base: a version-6 storyboard is a version 3 or 4 storyboard whose hook plays an opening clip"); ver = 3
    elif v5:
        ver = sb.get("base")
        if ver not in (2, 3, 4): E.append("base: a version-5 storyboard is a version 2, 3 or 4 storyboard with lines on the end card"); ver = 2
    elif ver not in (1, 2, 3, 4): E.append("version: 1 (the first blocks), 2 (the bigger menu), 3 (the cut-based menu), 4 (the cut-out look), 5 (2-4 with the end card's lines) or 6 (3-4 with an opening clip)"); ver = 1
    v4 = ver == 4
    v3 = ver in (3, 4)
    v2 = ver in (2, 3, 4)
    ms = style.get("multishot") if v3 else None
    if v3 and not ms: raise StoryboardError(E + ["version %d: this style has no multishot section" % ver])
    _unknown(sb, (TOP_KEYS_V4 if v4 else TOP_KEYS_V3 if v3 else TOP_KEYS_V2 if v2 else TOP_KEYS) | ({"base"} if v5 else set()), "storyboard", E)
    if sb.get("style", style["name"]) != style["name"]: E.append(f'style: this run uses "{style["name"]}"')
    fps = sb.get("fps", style["fps"])
    if fps not in (24, 25, 30): E.append("fps: 24, 25 or 30")
    safe = sb.get("safe_zone", True)
    if not isinstance(safe, bool): E.append("safe_zone: true or false")
    if v2 and safe is False: E.append("safe_zone: false is only for the reference reproduction (a version-1 storyboard)")
    seed = sb.get("seed", 4)
    if not isinstance(seed, int) or isinstance(seed, bool): E.append("seed: a whole number")
    typed = sb.get("typed") if v2 else None
    if typed is not None and (not isinstance(typed, str) or not typed.strip()): E.append("typed: Hassan's words, as he typed them"); typed = None
    look = style.get("look") or {"pack": None, "accent": None, "end_card": "stack"}
    pack = look["pack"]
    KEYS = SCENE_KEYS_V4 if v4 else SCENE_KEYS_V3 if v3 else SCENE_KEYS_V2 if v2 else SCENE_KEYS
    if v5: KEYS = {**KEYS, "end_card": KEYS["end_card"] | {"info"}}
    M = style["music"]
    beat, grid0 = 60 / M["bpm"], M["start"]
    band = None
    if v2:                                                 # version 2: the beat of the pack's band (sound/packs/<pack>.py)
        from .sound.arrange import load_pack
        band = load_pack(look["pack"] or style["packs"]["default"])
        beat, grid0 = 60 / band["bpm"], band.get("start", 0.0)
    mult = None
    if track is not None:
        from .track import storyboard_beat
        if not v2: raise StoryboardError(E + ["a track is for version-2 storyboards (version 1 is the reference reproduction)"])
        beat, mult = storyboard_beat(track, beat)          # the track's beat (or its half or double), from the first bar
        grid0 = 0.0
    scenes = sb.get("scenes")
    if not isinstance(scenes, list) or not scenes: raise StoryboardError(E + ["scenes: a non-empty list"])
    scenes = [dict(s) if isinstance(s, dict) else s for s in scenes]
    n0, n1 = ms["limits"]["scenes"] if v3 else lim["scenes"]
    durs = {**lim["dur"], **ms["limits"]["dur"]} if v3 else lim["dur"]
    cut_ok = style["transitions"] + (["cut"] if v3 and "cut" not in style["transitions"] else [])
    if not n0 <= len(scenes) <= n1: E.append(f"scenes: {len(scenes)}, allowed {n0}-{n1}")
    for i, s in enumerate(scenes):
        w = f"scenes[{i}]"
        if not isinstance(s, dict) or s.get("block") not in KEYS:
            E.append(f"{w}.block: one of {', '.join(KEYS)}"); continue
        _unknown(s, KEYS[s["block"]] | ({"callouts"} if v7 and s["block"] == "shot" else set()) | ({"fx"} if v8 and s["block"] in ("hook", "shot") else set()), w, E)
        if "beats" in s:
            # in beats of the pack's music, so one storyboard fits every pack's tempo; the hook's beats count from the
            # music's start, so every cut lands on a beat
            if "dur" in s: E.append(f"{w}: dur or beats, not both"); continue
            if not isinstance(s["beats"], int) or isinstance(s["beats"], bool) or s["beats"] < 1: E.append(f"{w}.beats: a whole number of beats"); continue
            s["dur"] = r6((grid0 if i == 0 else 0) + s["beats"] * beat)
        elif track is not None and _num(s.get("dur")):
            s["dur"] = r6(max(1, round(s["dur"] / beat)) * beat)                  # on the track, every cut on a beat
        d0, d1 = durs[s["block"]]
        if not _num(s.get("dur")) or not d0 <= s["dur"] <= d1:
            why = f" ({s['beats']} beats of the {pack} pack's {60 / beat:g} bpm = {s['dur']:g} s)" if "beats" in s and pack and track is None else ""
            E.append(f"{w}.dur: {s['block']} lasts {d0}-{d1} s{why}")
        if v2 and s["block"] not in ("hook", "end_card") and s["block"] not in style["blocks"] and not (v3 and s["block"] == "shot"):
            E.append(f"{w}.block: the {pack} pack has no {s['block']} (it uses {', '.join(style['blocks'])})")
        if s["block"] in ("spotlight", "punch") and not (isinstance(s.get("focus"), str) and s.get("focus") != "plate"):
            E.append(f"{w}.focus: an item id (a {s['block']} shows one item)")
        if v2 and "in" in s and s["in"] not in cut_ok:
            E.append(f'{w}.in: the {pack} pack\'s transitions are {", ".join(cut_ok)}')
        if v2 and "move" in s:
            ok = [m for m in (V4_MOVES if v4 else V3_MOVES if v3 else MOVES.get(s["block"], ())) if v4 or m in style["moves"] or m == "hold"]
            if s["move"] not in ok: E.append(f'{w}.move: a {s["block"]} in the {pack} pack moves {" or ".join(ok) or "only its own way"}')
        if v3 and s["block"] == "shot" and "camera" in s:
            for k in ("crop", "focus", "zoom", "move", "punch"):
                if k in s: E.append(f"{w}.camera: the shot's own camera path replaces its framing, so no {k} with it")
        if v3 and "punch" in s:
            if isinstance(s["punch"], bool) or s["punch"] not in (1, 2): E.append(f"{w}.punch: 1 or 2 hard zoom steps on the beat")
            elif "punch" not in style["blocks"]: E.append(f"{w}.punch: the {pack} pack has no punch-in")
        if v4:
            from .stage import ENTERS
            if "enter" in s and s["enter"] not in ENTERS: E.append(f"{w}.enter: how the dish comes in: {', '.join(ENTERS)}")
            if "pop" in s and (isinstance(s["pop"], bool) or s["pop"] not in (1, 2)): E.append(f"{w}.pop: the dish pops on every beat (1) or every second beat (2)")
            if "sweep" in s and not isinstance(s["sweep"], bool): E.append(f"{w}.sweep: true or false (a light sweep across the frame)")
    if E: raise StoryboardError(E)
    if v3:
        for i in range(1, len(scenes) - 1): scenes[i].setdefault("in", "cut")        # version 3 cuts unless it says how else
    blocks = [s["block"] for s in scenes]
    if blocks[0] != "hook" or blocks.count("hook") != 1: E.append("scenes: the first scene, and only the first, is the hook")
    if blocks[-1] != "end_card" or blocks.count("end_card") != 1: E.append("scenes: the last scene, and only the last, is the end card")
    if len(blocks) < 3: E.append("scenes: at least one closeup or overview between the hook and the end card")
    starts, t = [], 0.0
    for s in scenes:
        starts.append(r6(t)); t += s["dur"]
    length = r6(t)
    if not lim["total"][0] <= length <= lim["total"][1]: E.append(f"total length {length} s, allowed {lim['total'][0]}-{lim['total'][1]} s")
    card = look["end_card"]
    cardspec = style["end_cards"][card]
    geom = "safe" if safe else "reference"
    if cardspec["positions"] not in style["layouts"][geom]: E.append(f'the shop\'s end card "{card}" needs the safe layout')
    labels = sb.get("labels", style["labels"][0]) if v2 else "pill"
    if v2 and labels not in style["labels"]: E.append(f'labels: the {pack} pack uses {" or ".join(style["labels"])}')
    hook_style = scenes[0].get("style", style["hooks"][0]) if v2 else "pop"
    if v2 and hook_style not in style["hooks"]: E.append(f'scenes[0].style: the {pack} pack\'s hooks are {" or ".join(style["hooks"])}')
    srcs, sid, ctx_of, framing = {}, [], {}, {}
    if v3:
        ids = sb.get("sources", ["main"])
        if not (isinstance(ids, list) and ids and all(isinstance(x, str) and x for x in ids) and len(set(ids)) == len(ids)):
            E.append('sources: a list of different source ids, e.g. ["main", "b"]'); ids = ["main"]
        have = {"main": {"photo": photo, "analysis": analysis, "kind": "photo"}, **(sources or {})}
        kinds = (SOURCE_KINDS_V4 if v4 else SOURCE_KINDS) + (("video",) if v6 else ())
        for x in ids:
            if x not in have: E.append(f'sources: "{x}" is not in the job (it has {", ".join(have)})')
            elif have[x].get("kind", "photo") not in kinds: E.append(f'sources["{x}"].kind: "{have[x].get("kind", "photo")}" is not supported yet ({", ".join(kinds)})')
            else: srcs[x] = have[x]
        if not v4 and sb.get("grade", "pack") not in ("pack", "off"): E.append('grade: "pack" or "off"')
        clips = [x for x in ids if srcs.get(x, {}).get("kind") == "video"]
        if v6:
            if clips != [OPENING]: E.append(f'sources: a version-6 storyboard has one video source, "{OPENING}" (it has {", ".join(clips) or "none"})')
            if "main" in clips: E.append('sources: "main" is a photo')
        if v4:
            from .stage import variants as bg_variants
            stages = sb.get("stages")
            if not isinstance(stages, dict) or set(stages) != set(ids) - set(clips): E.append(f'stages: {{"id": {{"bg": ...}}}} for every source ({", ".join(x for x in ids if x not in clips)})')
            else:
                known = bg_variants(pack or style["packs"]["default"])
                for k, st in stages.items():
                    if not isinstance(st, dict) or set(st) - {"bg", "seed"}: E.append(f'stages["{k}"]: {{"bg": a background, "seed": a whole number}}')
                    elif st.get("bg") not in known: E.append(f'stages["{k}"].bg: the {pack} pack\'s backgrounds are {", ".join(known)}')
                    elif "seed" in st and (not isinstance(st["seed"], int) or isinstance(st["seed"], bool)): E.append(f'stages["{k}"].seed: a whole number')
        cur = ids[0]
        for i, s in enumerate(scenes):
            a = s.get("src")
            if a is not None and a not in ids: E.append(f'scenes[{i}].src: "{a}" is not one of the storyboard\'s sources ({", ".join(ids)})')
            else: cur = a or cur
            sid.append(cur)
        if v6 and not E:                           # the opening clip: the hook's picture, nothing else's
            h0, vid = scenes[0], srcs.get(OPENING)
            if sid[0] != OPENING: E.append(f'scenes[0].src: "{OPENING}" (the opening clip is the picture of the hook)')
            if any(x == OPENING for x in sid[1:]): E.append(f'scenes: only the hook shows the clip ("{OPENING}")')
            for k in h0:
                if k not in OPENING_HOOK_KEYS: E.append(f"scenes[0].{k}: not on a hook over a clip (the clip fills the frame; its text is the hook's, nothing else)")
            if h0.get("move", "hold") not in V3_MOVES: E.append(f'scenes[0].move: {" or ".join(V3_MOVES)}')
            if vid is not None and _num(h0.get("dur")) and h0["dur"] > vid["photo"].duration + 0.5 / fps:
                E.append(f"scenes[0].dur: the hook lasts {h0['dur']:g} s, the opening clip only {vid['photo'].duration:.2f} s")
    if E: raise StoryboardError(E)

    items = {it["id"]: it for it in analysis.get("items", [])}
    zmin, zmax = lim["zoom"][0], min(lim["zoom"][1], lim["max_upscale"] / photo.base)
    if v3:      # each shot looks at its own source: the names below are rebound to the scene's source before its camera is made
        for k, c in srcs.items():
            ctx_of[k] = (c["photo"], c["analysis"], {it["id"]: it for it in c["analysis"].get("items", [])}, min(lim["zoom"][1], lim["max_upscale"] / c["photo"].base))
        photo, analysis, items, zmax = ctx_of[sid[0]]
    last = len(scenes) - 1
    trans = [None] + [scenes[i].get("in", "move") if v2 and i < last else "move" for i in range(1, len(scenes))]
    moves = [None] * len(scenes)
    for i, s in enumerate(scenes):
        if v3:
            mv = s.get("move", "hold" if s.get("punch") else "push")
            if s["block"] != "end_card": moves[i] = "punch" if s.get("punch") else (mv if mv in ("push", "pull") or (v4 and mv != "hold") else None)
        elif s["block"] in MOVES: moves[i] = s.get("move", style["moves_default"][s["block"]]) if v2 else style["menus"]["moves_default"][s["block"]]

    def fitted(p): return list(photo.to_fitted(*p))

    def focus_of(f, where):
        if f == "plate":
            if "plate" not in analysis: E.append(f"{where}: the photo's analysis has no plate"); return None
            return fitted(analysis["plate"]["focus"])
        if isinstance(f, str):
            if f not in items: E.append(f'{where}: no item "{f}" in the photo (items: {", ".join(items)})'); return None
            it = items[f]
            return fitted(it.get("focus", it["point"]))
        if isinstance(f, list) and len(f) == 2 and all(_num(v) for v in f):
            x, y = f
            if not (0 <= x <= photo.source_size[0] and 0 <= y <= photo.source_size[1]): E.append(f"{where}: {f} is outside the photo"); return None
            return fitted(f)
        E.append(f"{where}: an item id, \"plate\" or [x, y]"); return None

    # ---------- cameras: one per shot ----------
    def scene_focus(s):
        if s["block"] in ("closeup", "spotlight", "punch"): return s.get("focus")
        if s["block"] == "overview": return "plate"
        return None

    def frame_of(i, s):
        """(zoom, [x, y] in fitted pixels) of a version-3 scene's framing: the tightest 9:16 view that holds its crop window, or its
        focus at its zoom; no framing at all is the whole photo. A zoom the photo cannot take (max_upscale) is refused with its numbers."""
        w = f"scenes[{i}]"
        if "crop" in s and ("focus" in s or "zoom" in s): E.append(f"{w}: a crop, or a focus with its zoom, not both"); return None
        if "crop" in s:
            c = s["crop"]
            if not (isinstance(c, list) and len(c) == 4 and all(_num(v) for v in c) and c[0] < c[2] and c[1] < c[3]):
                E.append(f"{w}.crop: [x0, y0, x1, y1] in the photo's pixels, x0 < x1 and y0 < y1"); return None
            y0, y1 = photo.to_fitted(0, c[1])[1], photo.to_fitted(0, c[3])[1]
            if c[0] < 0 or c[2] > photo.pw or y0 < 0 or y1 > photo.ph:
                E.append(f"{w}.crop: {c} is outside what the camera sees of this photo (x 0-{photo.pw}, y {-photo.oy}-{photo.ph - photo.oy})"); return None
            z = max(zmin, photo.pw / max(c[2] - c[0], (y1 - y0) * 9 / 16))
            if z > zmax + 1e-6:
                E.append(f"{w}.crop: needs zoom {z:.2f}, this photo allows {zmax:.2f} (max_upscale {lim['max_upscale']}): the crop would be too soft"); return None
            return z, [(c[0] + c[2]) / 2, (y0 + y1) / 2]
        if "focus" in s:
            if not _num(s.get("zoom")): E.append(f"{w}.zoom: a focus needs its zoom"); return None
            f = focus_of(s["focus"], f"{w}.focus")
            if f is None: return None
            if not zmin <= s["zoom"] <= zmax + 1e-6: E.append(f"{w}.zoom: {zmin}-{zmax:.2f} for this photo"); return None
            return s["zoom"], f
        if "zoom" in s: E.append(f"{w}.zoom: a zoom needs a focus"); return None
        return zmin, [photo.pw / 2, photo.ph / 2]

    def shot_keys(i, s, new):
        """A version-3 scene's camera (hook, shot, price) as keyframes: its framing, held or slowly pushed in or pulled out, or with
        1-2 hard zoom steps on the beat; a scene that follows by a glide moves to its framing first."""
        fr = frame_of(i, s)
        if fr is None: return []
        z, f = fr
        pt, dur, d = [f[0], f[1]], s["dur"], ms["defaults"]
        framing[i] = {"src": sid[i], "zoom": round(z, 4), "centre": [round(f[0], 1), round(f[1], 1)], "pw": photo.pw}
        if s.get("crop"): framing[i]["crop"] = s["crop"]
        g = min(d["glide"], round(dur * .8, 3))
        mv = s.get("move", "hold" if s.get("punch") else "push")
        arrive = lambda zz: [{"at": 0, "pt": pt, "zoom": zz}] if new else [{"at": 0}, {"at": g, "pt": pt, "zoom": zz}]
        if s.get("punch"):
            P = d["punch"]
            if not new: E.append(f"scenes[{i}].punch: a punch-in starts on a cut or a transition, not a glide"); return []
            if mv != "hold": E.append(f"scenes[{i}]: a punch-in is its own move: no push or pull with it"); return []
            n = s["punch"]
            zs = [min(round(z * r, 4), zmax) for r in P["ratios"][:n]]
            if any(b < a * 1.04 for a, b in zip([z] + zs, zs)):
                E.append(f"scenes[{i}].punch: {n} step(s) from zoom {z:.2f} need a photo that allows {z * P['ratios'][n - 1]:.2f} (this one allows {zmax:.2f})"); return []
            times = [r6(starts[i] + (k + 1) * beat) for k in range(n)]
            end = r6(starts[i] + dur)
            if times[-1] + P["snap"] > end - 2 * P["snap"]: E.append(f"scenes[{i}].punch: {n} step(s) on the beat need more than {dur} s"); return []
            punches.append({"scene": i, "item": "shot", "steps": times, "zooms": zs, "focus": pt, "end": end})
            kfs, prev = arrive(z), z
            for k, tk in enumerate(times):
                kfs += [{"at": r6(tk - starts[i]), "pt": pt, "zoom": round(min(prev + P["drift"], zmax), 4)}, {"at": r6(tk - starts[i] + P["snap"]), "pt": pt, "zoom": zs[k]}]
                prev = zs[k]
            return kfs + [{"at": dur, "pt": pt, "zoom": round(min(prev + P["drift"], zmax), 4)}]
        if v4 and mv in V4_MOVES[3:]:                 # the cut-out look's camera: drift, rise, fall, slide in from a side, orbit (a slight roll)
            if not new: E.append(f"scenes[{i}].move: {mv} starts a camera of its own: after a cut or a transition, not a glide"); return []
            V = ms["v4"]["moves"]
            A = V["amp"] * photo.pw / z               # how far it reaches, in stage pixels (less when the camera is close)
            u = 1 if i % 2 else -1                    # the direction alternates from scene to scene
            zz = math.floor(min(z + V["zoom"], zmax) * 1e4) / 1e4          # (rounded down: never past the zoom this photo allows)
            if mv == "drift":
                return [{"at": 0, "pt": [pt[0] - u * A, pt[1]], "zoom": z, "roll": -u * V["roll"]},
                        {"at": dur, "pt": [pt[0] + u * A, pt[1]], "zoom": zz, "roll": u * V["roll"], "ease": "lin"}]
            if mv in ("rise", "fall"):
                v = 1 if mv == "rise" else -1
                return [{"at": 0, "pt": [pt[0], pt[1] + v * A], "zoom": z}, {"at": dur, "pt": [pt[0], pt[1] - v * A], "zoom": zz, "ease": "lin"}]
            if mv in ("slide_l", "slide_r"):
                v = 1 if mv == "slide_l" else -1
                sl = round(min(V["slide"], dur * .6), 3)
                return [{"at": 0, "pt": [pt[0] + v * 1.6 * A, pt[1]], "zoom": z}, {"at": sl, "pt": pt, "zoom": z}, {"at": dur, "pt": pt, "zoom": zz, "ease": "lin"}]
            return [{"at": 0, "pt": pt, "zoom": z, "roll": -u * V["orbit_roll"]}, {"at": dur, "pt": pt, "zoom": zz, "roll": u * V["orbit_roll"], "ease": "lin"}]
        z2 = round(min(z + d["push"], zmax), 4)
        if mv == "hold" or z2 <= z + 1e-9: return arrive(z)
        if mv == "push": return arrive(z) + [{"at": dur, "pt": pt, "zoom": z2, "ease": "lin"}]
        return arrive(z2) + [{"at": dur, "pt": pt, "zoom": z, "ease": "lin"}]           # pull: ends on the framing

    def default_camera(i, s, new):
        b, mv = s["block"], moves[i]
        if v3 and b in ("hook", "shot", "price"): return shot_keys(i, s, new)
        if b == "hook":
            nxt = scene_focus(scenes[1]) if len(scenes) > 1 else None
            if len(scenes) > 1 and scenes[1]["block"] == "punch" and "plate" in analysis:
                return [{"at": 0, "focus": "plate", "zoom": 1.0}]             # wide, so the punch-in has room to punch in
            return [{"at": 0, "focus": nxt or "plate", "zoom": dfl["hook"]["zoom_from"]}]
        if mv is None: return []
        hold = [] if new else [{"at": 0}]
        after_hook = i > 0 and scenes[i - 1]["block"] == "hook"
        if b in ("closeup", "spotlight") and mv == "push":
            d = dfl[b]
            z = s.get("zoom", d["zoom"])
            arrive = d["arrive_after_hook"] if after_hook else d["arrive"]
            first = [{"at": 0, "focus": s.get("focus"), "zoom": round(max(zmin, z - .3), 4)}] if new else ([] if after_hook else [{"at": 0}])
            return first + [{"at": arrive, "focus": s.get("focus"), "zoom": z}, {"at": s["dur"], "zoom": round(z + d["drift"], 4)}]
        if b == "overview" and mv == "pull":
            d = dfl["overview"]
            spill = lim["camera_spill"] if i + 1 < len(scenes) and scenes[i + 1]["block"] == "end_card" else 0
            first = [{"at": 0, "focus": "plate", "zoom": 1.3}] if new else [{"at": 0}]
            return first + [{"at": d["pull"], "focus": "plate", "zoom": d["zoom"]},
                            {"at": s["dur"] + spill, "focus": "plate", "zoom": s.get("zoom_end", d["zoom_end"])}]
        f = focus_of(scene_focus(s), f"scenes[{i}].focus")
        if f is None: return []
        if mv == "drift":
            d = dfl["drift"]
            z = max(s.get("zoom", d["zoom"]), d["min_zoom"])
            prev = focus_pts.get(i - 1) or (keys[-1][2:4] if keys else None)
            u = (d["dir"][0], d["dir"][1])
            if prev and math.hypot(f[0] - prev[0], f[1] - prev[1]) > 1:
                mx, my = f[0] - prev[0], f[1] - prev[1]; n = math.hypot(mx, my); u = (-my / n, mx / n)    # across the last move
            a0 = [f[0] - d["amp"] * u[0], f[1] - d["amp"] * u[1]]; a1 = [f[0] + d["amp"] * u[0], f[1] + d["amp"] * u[1]]
            arrive = 0 if new else d["arrive"]
            return hold + [{"at": arrive, "pt": a0, "zoom": z, "roll": -d["roll"]},
                           {"at": s["dur"], "pt": a1, "zoom": round(min(z + .05, zmax), 4), "roll": d["roll"], "ease": "lin"}]
        if mv == "tilt":
            d = dfl["tilt"]
            z = s.get("zoom", d["zoom_overview"] if b == "overview" else d["zoom"])
            hh = SCREEN_H / 2 / (photo.base * z)
            if min(f[1], photo.ph - hh) - hh < d["min_travel"]:
                E.append(f"scenes[{i}].move: no room to tilt down onto it at zoom {z} (the photo is not tall enough)"); return []
            top = [f[0], 0.0]
            arrive = max(1.2, round(s["dur"] * d["arrive_frac"], 2))
            lead = [{"at": 0, "pt": top, "zoom": z}, {"at": d["hold"], "pt": top, "zoom": z}] if new else [{"at": 0}, {"at": d["up"], "pt": top, "zoom": z}]
            return lead + [{"at": arrive, "pt": f, "zoom": z}, {"at": s["dur"], "pt": f, "zoom": round(min(z + .03, zmax), 4)}]
        if mv == "focus":
            d = dfl["focus"]
            z = s.get("zoom", dfl[b]["zoom"] if b in ("closeup", "spotlight") else 1.0)
            blurs.append({"scene": i, "t0": starts[i], "sharp": r6(starts[i] + beat), "len": d["snap"]})
            first = [{"at": 0, "pt": f, "zoom": z}] if new else [{"at": 0}, {"at": d["arrive"], "pt": f, "zoom": z}]
            return first + [{"at": s["dur"], "pt": f, "zoom": round(min(z + .04, zmax), 4)}]
        return []

    shots, punches, focus_pts, blurs, keys = [], [], {}, [], []
    for i, s in enumerate(scenes):
        new = i == 0 or trans[i] != "move"
        if v3:
            photo, analysis, items, zmax = ctx_of[sid[i]]
            if not new and sid[i] != sid[i - 1]: E.append(f"scenes[{i}].in: move: a glide stays in one source (scenes[{i - 1}] is {sid[i - 1]}, this one {sid[i]}): cut or use a transition")
        if new:
            shots.append({"t0": starts[i], "scenes": [], "keys": [], **({"src": sid[i]} if v3 else {})})
            keys = shots[-1]["keys"]
        shots[-1]["scenes"].append(i)
        if s["block"] in ("closeup", "spotlight") and "focus" not in s and "camera" not in s: E.append(f"scenes[{i}].focus: missing (an item id, \"plate\" or [x, y])")
        if s["block"] in ("closeup", "spotlight") and "zoom" in s and (not _num(s["zoom"]) or not zmin <= s["zoom"] <= zmax): E.append(f"scenes[{i}].zoom: {zmin}-{zmax:.2f} for this photo")
        if s["block"] == "punch":
            p = _punch_keys(i, s, starts[i], beat, dfl["punch"], zmax, keys, focus_of, E)
            if p: punches.append(p); focus_pts[i] = p["focus"]
            continue
        if s["block"] in ("split", "list", "price") and not v3:
            # drawn on their own (panels, the blurred photo, a badge); a new shot still needs a camera for what follows,
            # and a price on an item pushes in on it slowly behind the badge
            f = focus_of(s["focus"], f"scenes[{i}].focus") if s["block"] == "price" and s.get("focus") else None
            base = f or (fitted(analysis["plate"]["focus"]) if "plate" in analysis else [photo.pw / 2, photo.ph / 2])
            if new: keys.append([starts[i], 1.1 if f else 1.0, base[0], base[1]])
            elif f and keys[-1][0] < starts[i]: keys.append([starts[i]] + keys[-1][1:4])        # hold until the cut
            if f: keys.append([r6(starts[i] + s["dur"]), round(min(1.18, zmax), 4), f[0], f[1]])
            continue
        user = s.get("camera")
        kfs = default_camera(i, s, new) if user is None else user
        if user is not None and (not isinstance(user, list) or not user): E.append(f"scenes[{i}].camera: a list of keyframes"); continue
        spill = lim["camera_spill"] if i + 1 < len(scenes) else 0
        for j, k in enumerate(kfs):
            w = f"scenes[{i}].camera[{j}]"
            if not isinstance(k, dict): E.append(f"{w}: an object"); continue
            if user is not None: _unknown(k, KEY_KEYS_V3 if v3 else KEY_KEYS, w, E)
            if v3 and "ease" in k and k["ease"] not in (KEY_EASES_V8 if v8 else KEY_EASES): E.append(f"{w}.ease: {' or '.join(KEY_EASES_V8 if v8 else KEY_EASES)}"); continue
            if v8 and k.get("ease") == "flow" and not (user is not None and 0 < j < len(kfs) - 1 and isinstance(kfs[j + 1], dict) and kfs[j + 1].get("ease") == "lin"):
                E.append(f"{w}.ease: a flow key sits between two moves and the next key arrives at an even speed (ease lin)"); continue
            at = k.get("at")
            if not _num(at) or not 0 <= at <= s["dur"] + spill + 1e-9: E.append(f"{w}.at: 0-{s['dur'] + spill} s into the scene"); continue
            tt = r6(starts[i] + at)
            if "pt" in k: f = k["pt"]; focus_pts.setdefault(i, focus_of(scene_focus(s), f"scenes[{i}].focus") if scene_focus(s) else f)
            elif "focus" in k:
                f = focus_of(k["focus"], f"{w}.focus")
                if f is None: continue
                focus_pts.setdefault(i, f)
            elif keys: f = keys[-1][2:4]
            else: E.append(f"{w}: the first keyframe needs a focus"); continue
            z = k.get("zoom", keys[-1][1] if keys else None)
            if not _num(z) or not zmin <= z <= zmax + (1e-4 if v4 else 0): E.append(f"{w}.zoom: {zmin}-{zmax:.2f} for this photo"); continue      # (v4: a key rounded to 4 decimals may sit a hair over)
            key = [tt, z, f[0], f[1]]
            if "roll" in k or "ease" in k: key += [k.get("roll", 0), k.get("ease", "io")]
            if keys and tt <= keys[-1][0]:
                if tt == keys[-1][0] and key[:4] == keys[-1][:4]: continue    # a hold at a scene start that repeats the last key
                E.append(f"{w}: at {tt} s, not after the previous keyframe ({keys[-1][0]} s)"); continue
            keys.append(key)
    if not shots[0]["keys"]: E.append("camera: no keyframes")
    X0 = starts[-1]
    keys = shots[-1]["keys"]
    if keys and cardspec.get("camera"):
        # the dish stays in view behind the end card: settle on it, higher in the frame, within 2 s, then a slow push
        cz = min(cardspec["camera"]["zoom"], zmax)
        px, py = fitted(analysis["plate"]["focus"]) if "plate" in analysis else keys[-1][2:4]
        fy = py + (SCREEN_H / 2 - cardspec["camera"]["plate_y"]) / (photo.base * cz)
        if keys[-1][0] < r6(X0 + 2.0): keys.append([r6(X0 + 2.0), cz, px, fy])
        keys.append([length, round(min(cz + .03, zmax), 4), px, fy])
    for k, sh in enumerate(shots):
        nxt = shots[k + 1]["t0"] if k + 1 < len(shots) else length
        sh["t1"] = nxt

    # ---------- texts ----------
    ch = lim["chars"]
    s0 = scenes[0]
    words = s0.get("words")
    nw = ch["kinetic_words"] if hook_style == "kinetic" else ch["hook_words"]
    if not isinstance(words, list) or not 1 <= len(words) <= nw: E.append(f"scenes[0].words: 1-{nw} words"); words = []
    words = [_text(v, ch["hook_word"], f"scenes[0].words[{k}]", E) for k, v in enumerate(words)]
    sub = _text(s0.get("sub"), ch["sub"], "scenes[0].sub", E, need=False)
    endc = scenes[-1]
    summary = _text(endc.get("summary"), ch["summary"], "end_card.summary", E, need=False)
    cta = _text(endc.get("cta"), ch["cta"], "end_card.cta", E)
    if not shop.get("name"): E.append("the shop has no name")
    info = _end_info(endc, ch, typed, shop, style["layouts"][geom][cardspec["positions"]], card, E) if v5 and (not v6 or "info" in endc) else None      # (a version-6 end card may have no lines)

    # ---------- callouts, spotlights and the step-B scenes ----------
    callouts, spots, splits, lists, prices = [], [], [], [], []
    for i, s in enumerate(scenes):
        b = s["block"]
        end_t = r6(starts[i] + s["dur"])
        if b == "spotlight":
            d = dfl["spotlight"]
            it = items.get(s["focus"])
            if not it: continue                                            # reported by the camera
            arrive = d["arrive_after_hook"] if scenes[i - 1]["block"] == "hook" else d["arrive"]
            label = _text(s.get("label", it.get("name")), ch["label"], f"scenes[{i}].label", E)
            dk0 = r6(starts[i] + max(0, arrive - d["dark_before"]))
            spots.append({"item": it["id"], "label": label, "point": fitted(it.get("focus", it["point"])), "scene": i,
                          "dark": [dk0, r6(dk0 + d["dark_len"])], "out": [r6(end_t - d["out_len"]), end_t],
                          "t0": r6(starts[i] + arrive + d["label_after"]), "t1": r6(end_t - d["out_len"])})
            continue
        if b == "split":
            d = dfl["split"]
            ids = s.get("items")
            if not isinstance(ids, list) or not 2 <= len(ids) <= 3 or len(set(map(str, ids))) != len(ids):
                E.append(f"scenes[{i}].items: 2 or 3 different item ids"); continue
            if any(x not in items for x in ids): E.append(f'scenes[{i}].items: no item {[x for x in ids if x not in items]} in the photo'); continue
            n = len(ids)
            panels = []
            SL = style["layouts"][geom]["split"]
            bands, label_ys = SL["bands"][str(n)], SL["labels"][str(n)]     # bands sized so every label sits in the safe zone
            for k, x in enumerate(ids):
                it = items[x]
                y0, y1 = bands[k], bands[k + 1]
                z = d["zoom"][str(n)]
                f = fitted(it.get("focus", it["point"]))
                drift = d["drift"] * (1 if k % 2 else -1)
                panels.append({"item": x, "label": _text(it.get("name"), ch["label"], f"scenes[{i}].items[{k}]", E) if s.get("labels", True) else None,
                               "rect": [0, y0, SCREEN_W, y1], "label_y": label_ys[k], "focus": f, "in": r6(starts[i] + k * d["stagger"]),
                               "label_t": r6(starts[i] + d["label_at"] + k * d["stagger"]),
                               "keys": [[starts[i], z, f[0] - drift, f[1]], [end_t, round(min(z + .06, zmax), 4), f[0] + drift, f[1]]]})
            splits.append({"scene": i, "t0": starts[i], "t1": end_t, "panels": panels, "slide": d["slide"], "out": r6(end_t - d["label_out"])})
            continue
        if b == "list":
            d = dfl["list"]
            lines = s.get("lines")
            if not isinstance(lines, list) or not d["min_lines"] <= len(lines) <= d["max_lines"]:
                E.append(f"scenes[{i}].lines: {d['min_lines']}-{d['max_lines']} lines"); continue
            lines = [_text(v, ch["list_line"], f"scenes[{i}].lines[{k}]", E) for k, v in enumerate(lines)]
            title = _text(s.get("title"), ch["list_title"], f"scenes[{i}].title", E, need=False)
            t0 = r6(starts[i] + d["first"])
            lists.append({"scene": i, "title": title, "lines": lines, "t_title": r6(starts[i] + d["title_at"]),
                          "t_lines": [r6(t0 + k * beat) for k in range(len(lines))], "wipe": d["wipe"],
                          "out": [r6(end_t - d["out"]), end_t], "t0": starts[i], "t1": end_t})
            continue
        if b == "price":
            d = dfl["price"]
            price = _text(s.get("price"), ch["price"], f"scenes[{i}].price", E)
            unit = _text(s.get("unit"), ch["price_unit"], f"scenes[{i}].unit", E, need=False)
            label = _text(s.get("label"), ch["price_label"], f"scenes[{i}].label", E, need=False)
            pstyle = s.get("style", style["prices"][0])
            if pstyle not in style["prices"]: E.append(f'scenes[{i}].style: the {pack} pack shows a price with {" or ".join(style["prices"])}'); continue
            if price and not DIGIT_RUN.search(price): E.append(f"scenes[{i}].price: a number, as Hassan typed it")
            if not typed: E.append(f'scenes[{i}]: a price needs "typed" (Hassan\'s words with the price)')
            for what, v in (("price", price), ("unit", unit), ("label", label)):
                if v and typed and v not in typed: E.append(f'scenes[{i}].{what}: «{v}» is not in what Hassan typed (copy it letter by letter)')
            tb, td = r6(starts[i] + d["badge_at"]), r6(starts[i] + d["digits_at"])
            dig_end = r6(td + d["slam_len"]) if pstyle == "slam" else r6(drop_end(price or "", td, d["every"]))
            prices.append({"scene": i, "price": price, "unit": unit, "label": label, "style": pstyle, "t_badge": tb, "t_digits": td,
                           "every": d["every"], "digits_end": dig_end, "t_unit": r6(dig_end + .05), "out": [r6(end_t - d["out"]), end_t],
                           "t0": starts[i], "t1": end_t, "focus": s.get("focus")})
            continue
        if v7 and b == "shot" and "callouts" in s:
            # version 7: a label on the food in this shot's own photo: its dot at the photo point `pt` ([x, y] in the photo's pixels, as a camera focus), projected through the
            # shot's camera every frame, popping in at `at` (a beat boundary, chosen by the director) and leaving at `until`; the engine places the pill clear of the other texts
            photo, analysis, items, zmax = ctx_of[sid[i]]
            specs = s["callouts"]
            if not isinstance(specs, list): E.append(f"scenes[{i}].callouts: a list"); continue
            if len(specs) > lim["callouts_per_scene"]: E.append(f"scenes[{i}].callouts: {len(specs)}, at most {lim['callouts_per_scene']}")
            for j, c in enumerate(specs):
                w = f"scenes[{i}].callouts[{j}]"
                if not isinstance(c, dict): E.append(f"{w}: an object"); continue
                _unknown(c, CALLOUT_KEYS_V7, w, E)
                f = focus_of(c.get("pt"), f"{w}.pt")
                label = _text(c.get("label"), ch["label"], f"{w}.label", E)
                at, until = c.get("at"), c.get("until", s["dur"])
                if not (_num(at) and _num(until) and 0 <= at < until <= s["dur"] + 1.0): E.append(f"{w}: 0 <= at < until <= dur + 1 s"); continue
                off = c.get("offset")
                if off is not None and not (isinstance(off, list) and len(off) == 2 and all(_num(v) and abs(v) <= 400 for v in off)):
                    E.append(f"{w}.offset: [dx, dy] in screen pixels, each within 400"); continue
                if f is not None and label:
                    callouts.append({"item": f"spot{j}", "label": label, "point": f, "t0": r6(starts[i] + at), "t1": r6(starts[i] + until), "offset": off, "group": None, "scene": i})
            continue
        if b not in ("closeup", "overview"): continue
        specs = s.get("callouts", [])
        if b == "closeup" and s.get("callout"):
            c = s["callout"]
            item = s.get("focus") if isinstance(s.get("focus"), str) and s.get("focus") != "plate" else None
            if c is True: specs = [{"item": item}] + list(specs)
            elif isinstance(c, str): specs = [{"item": item, "label": c}] + list(specs)
            else: E.append(f"scenes[{i}].callout: true or a label")
        if not isinstance(specs, list): E.append(f"scenes[{i}].callouts: a list"); continue
        if len(specs) > lim["callouts_per_scene"]: E.append(f"scenes[{i}].callouts: {len(specs)}, at most {lim['callouts_per_scene']}")
        for j, c in enumerate(specs):
            w = f"scenes[{i}].callouts[{j}]"
            c = {"item": c} if isinstance(c, str) else c
            if not isinstance(c, dict): E.append(f"{w}: an item id or an object"); continue
            _unknown(c, CALLOUT_KEYS, w, E)
            it = items.get(c.get("item"))
            if not it: E.append(f'{w}.item: no item "{c.get("item")}" in the photo'); continue
            label = _text(c.get("label", it.get("name")), ch["label"], f"{w}.label", E)
            if b == "closeup":
                d = dfl["closeup"]
                after_hook = scenes[i - 1]["block"] == "hook"
                arrive = d["arrive_after_hook"] if after_hook else d["arrive"]
                if moves[i] == "drift" and v2: arrive = dfl["drift"]["arrive"]
                if moves[i] == "tilt" and v2: arrive = max(1.2, round(s["dur"] * dfl["tilt"]["arrive_frac"], 2))
                at = c.get("at", arrive + d["callout_after"])
                until = c.get("until", s["dur"] + d["callout_until"])
                group = None
            else:
                d = dfl["overview"]
                arrive = d["pull"]
                if moves[i] == "tilt" and v2: arrive = max(1.2, round(s["dur"] * dfl["tilt"]["arrive_frac"], 2))
                at = c.get("at", arrive + d["first_after_pull"] + j * d["stagger"])
                until = c.get("until", s["dur"] - d["until_before_end"])
                group = j
            if not (_num(at) and _num(until) and 0 <= at < until <= s["dur"] + 1.0): E.append(f"{w}: 0 <= at < until <= dur + 1 s"); continue
            off = c.get("offset")
            if off is not None and not (isinstance(off, list) and len(off) == 2 and all(_num(v) and abs(v) <= 400 for v in off)):
                E.append(f"{w}.offset: [dx, dy] in screen pixels, each within 400"); continue
            callouts.append({"item": it["id"], "label": label, "point": fitted(it["point"]), "t0": r6(starts[i] + at),
                             "t1": r6(starts[i] + until), "offset": off, "group": group, "scene": i})
    for c in callouts:
        at_once = sum(1 for o in callouts if o["t0"] <= c["t0"] <= o["t1"] + .3)
        if at_once > lim["callouts_at_once"]:
            E.append(f"callouts: {at_once} on screen at {c['t0']} s, at most {lim['callouts_at_once']}"); break

    # ---------- overlays ----------
    out = dfl["overlay_out"]
    o_out = [r6(X0 - out["before_end"]), r6(X0 - out["before_end"] + out["len"])]
    title = watermark = steam = None
    ribbons = []
    overlays = sb.get("overlays", [])
    if not isinstance(overlays, list): E.append("overlays: a list"); overlays = []
    for j, o in enumerate(overlays):
        w = f"overlays[{j}]"
        if not isinstance(o, dict) or o.get("type") not in OVERLAY_KEYS or (o.get("type") == "ribbon" and not v2):
            E.append(f"{w}.type: title, watermark{', ribbon' if v2 else ''} or steam"); continue
        _unknown(o, OVERLAY_KEYS[o["type"]], w, E)
        typ = o["type"]
        si = o.get("scene", 0 if typ == "steam" else 1)
        if not isinstance(si, int) or not 0 <= si < len(scenes) - 1: E.append(f"{w}.scene: 0-{len(scenes) - 2}"); continue
        d = dfl[typ]
        at = o.get("at", d["at"])
        if not _num(at) or not 0 <= at < scenes[si]["dur"]: E.append(f"{w}.at: inside the scene"); continue
        t0 = r6(starts[si] + at)
        if typ == "title":
            text = _text(o.get("text"), ch["title"], f"{w}.text", E)
            title = {"text": text, "t0": t0, "t1": r6(t0 + d["len"]), "out": o_out, "gate": [starts[si], r6(X0 + .2)]}
            if v2: title["style"] = {"stamp": "stamp", "calligraphy": "script"}.get(hook_style, "wipe")
        elif typ == "watermark":
            watermark = {"t0": t0, "t1": r6(t0 + d["len"]), "out": o_out}
        elif typ == "ribbon":
            text = _text(o.get("text"), ch["ribbon"], f"{w}.text", E)
            if text and (not typed or text not in typed): E.append(f'{w}.text: «{text}» only when Hassan typed it (the storyboard\'s "typed")')
            ribbons.append({"text": text, "scene": si, "t0": t0, "t1": r6(starts[si] + scenes[si]["dur"] - d["before_end"])})
        else:
            if v3: E.append(f"{w}: no steam in a version-3 storyboard"); continue
            if not style.get("steam"): E.append(f"{w}: the {style['name']} style has no steam"); continue
            if not analysis.get("steam"): E.append(f"{w}: the photo's analysis has no steam point (not a hot dish?)"); continue
            n = o.get("len", d["len"])
            steam = {"point": fitted(analysis["steam"]), "t0": t0, "t1": r6(t0 + n)}

    # ---------- hook and end card times ----------
    if hook_style in ("kinetic", "stamp", "calligraphy", "phrase"):
        h = dfl[hook_style]
        g = grid0
        while g < h["first_at"] - 1e-9: g += beat
        if hook_style == "kinetic": times = [r6(g + k * beat) for k in range(len(words))]
        else: times = [r6(g)] if words else []
        land = (times[-1] if times else 0) + (h["reveal"] if hook_style in ("calligraphy", "phrase") else 0)
        sub_at = r6(land + h["sub_beats"] * beat)
        hook = {"style": hook_style, "words": words, "sub": sub, "pops": times, "pop_len": h.get("pop_len", .3), "out_len": h.get("out_len", .15),
                "tilt": h.get("tilt", 0), "sub_t": [sub_at, r6(sub_at + h["sub_len"])],
                "exit": [r6(s0["dur"] - h["exit_len"]), r6(s0["dur"])], "gate": r6(s0["dur"] + .2)}
        if hook_style in ("calligraphy", "phrase"): hook["reveal"] = [times[0], r6(times[0] + h["reveal"])] if times else [0, 0]
        if hook_style == "stamp": hook["rot"] = h["rot"]
    else:
        h = dfl["hook"]
        hook = {"words": words, "sub": sub, "pops": [r6(h["pop_at"] + k * h["pop_every"]) for k in range(len(words))],
                "pop_len": h["pop_len"], "sub_t": [r6(h["sub_at"]), r6(h["sub_at"] + h["sub_len"])],
                "exit": [r6(s0["dur"] - h["exit_len"]), r6(s0["dur"])], "gate": r6(s0["dur"] + .2)}
        if v2: hook["style"] = "pop"
    end = {"t0": X0, "card": card, "background": cardspec["background"], "fade": cardspec["fade"], "show": r6(X0 + cardspec["show"])}
    for el in cardspec["elements"]:
        a = el["at"]
        end[el["id"]] = r6(X0 + a) if _num(a) else [r6(X0 + a[0]), r6(X0 + a[1])]
        for k, name in CARD_EXTRAS.items():
            if k in el: end[name] = [r6(X0 + el[k][0]), r6(X0 + el[k][1])]
    end["elements"] = [{"id": el["id"], "enter": el["enter"]} for el in cardspec["elements"]]
    end["summary_text"], end["cta"] = summary, cta
    fxres = None
    if v8 and not E:
        # ---------- version 8: effects of the hook and the shots (storyboard/fx.py) ----------
        from . import fx as FX
        F = FX.config()
        saved = (photo, analysis, items, zmax)
        fxres = {"scenes": {}, "events": {}, "dropped": [], "flow_len": F["flow"]["len"]}
        shot_k = {i: k for k, sh in enumerate(shots) for i in sh["scenes"]}
        for i, s in enumerate(scenes):
            if "fx" not in s and not any(len(kk) > 5 and kk[5] == "flow" and starts[i] <= kk[0] < starts[i] + s["dur"] for kk in shots[shot_k[i]]["keys"]): continue
            w = f"scenes[{i}].fx"
            spec = s.get("fx", {})
            if not isinstance(spec, dict): E.append(f"{w}: an object"); continue
            _unknown(spec, FX_KEYS, w, E)
            photo, analysis, items, zmax = ctx_of[sid[i]]
            matte = getattr(srcs[sid[i]]["photo"], "matte_pil", None) is not None
            dur, t_start = s["dur"], starts[i]
            notes = []

            def backdrop_ok(b, where):
                pb = FX.parse_backdrop(b)
                if pb is None: E.append(f"{where}: photo, soft, blur, scene:<source> or motion:<look> ({', '.join(F['motion']['presets'])})"); return None
                if pb[0] == "scene" and (pb[1] == sid[i] or pb[1] not in srcs or srcs[pb[1]].get("kind", "photo") != "photo"): E.append(f"{where}: scene:<source> names another photo of the storyboard"); return None
                if pb[0] == "motion" and pb[1] not in F["motion"]["presets"]: E.append(f"{where}: no animated background «{pb[1]}» ({', '.join(F['motion']['presets'])})"); return None
                return b

            grade, g = None, spec.get("grade", False)
            if g not in (False, None):
                look_, vig = (g, None) if isinstance(g, str) else ((g.get("look"), g.get("vignette")) if isinstance(g, dict) and set(g) <= {"look", "vignette"} else (None, None))
                if look_ not in F["grade"]["presets"] or (vig is not None and not (_num(vig) and 0 <= vig <= 0.6)):
                    E.append(f'{w}.grade: false, a look ({", ".join(F["grade"]["presets"])}) or {{"look": ..., "vignette": 0-0.6}}')
                else:
                    grade = {"look": look_, "vignette": F["grade"]["presets"][look_]["vignette"] if vig is None else float(vig), "vignette_follows": vig is None}
            back = backdrop_ok(spec.get("backdrop", "photo"), f"{w}.backdrop") or "photo"
            if back != "photo" and not matte:
                notes.append({"scene": i, "type": "backdrop", "t0": t_start, "why": "no_cutout"})
                back = "photo"
            evs, evspec = [], spec.get("events", [])
            if not isinstance(evspec, list): E.append(f"{w}.events: a list"); evspec = []
            for j, e in enumerate(evspec):
                ew, ty = f"{w}.events[{j}]", (e.get("type") if isinstance(e, dict) else None)
                if ty not in FX_EVENTS: E.append(f"{ew}.type: {', '.join(FX_EVENTS)}"); continue
                _unknown(e, FX_EVENTS[ty], ew, E)
                at, ln = e.get("at"), e.get("len", F["bg_change"].get(e.get("how", "fade"), 0) if ty == "bg" else F["events"]["len"][ty])
                if not (_num(at) and 0 <= at < dur): E.append(f"{ew}.at: inside the shot (0 to {dur} s)"); continue
                top = 4.0 if ty == "turn" else 2.5
                if not (_num(ln) and 0.2 <= ln <= top): E.append(f"{ew}.len: 0.2 to {top} s"); continue
                rec = {"type": ty, "t0": r6(t_start + at), "len": ln, "t1": r6(t_start + at + ln), "ref": ("fx", j)}
                if ty == "layers":
                    lag = e.get("lag", F["depth"]["layers"]["lag"])
                    if not (_num(lag) and 0 < lag <= 0.6): E.append(f"{ew}.lag: more than 0 and at most 0.6 (how far behind the dish the table follows the camera)"); continue
                    rec["lag"] = float(lag)
                elif ty == "turn":
                    deg, dr = e.get("deg", F["depth"]["turn"]["deg"]), e.get("dir", 1)
                    if not (_num(deg) and 0 < deg <= F["depth"]["turn"]["max_deg"]): E.append(f"{ew}.deg: more than 0 and at most {F['depth']['turn']['max_deg']} degrees"); continue
                    if dr not in (1, -1): E.append(f"{ew}.dir: 1 or -1"); continue
                    rec.update(deg=float(deg), dir=dr)
                if ty == "focus":
                    if e.get("to") not in ("sharp", "soft", "blur"): E.append(f"{ew}.to: sharp, soft or blur"); continue
                    rec["to"] = "photo" if e["to"] == "sharp" else e["to"]
                elif ty == "grade":
                    if e.get("to") not in F["grade"]["presets"]: E.append(f"{ew}.to: {', '.join(F['grade']['presets'])}"); continue
                    if grade is None: E.append(f"{ew}: a grade shift needs the shot's grade"); continue
                    rec["to"] = e["to"]
                elif ty == "bg":
                    to = backdrop_ok(e.get("to"), f"{ew}.to")
                    how = e.get("how", "fade")
                    if how not in ("fade", "wipe"): E.append(f"{ew}.how: fade or wipe"); continue
                    if to is None: continue
                    rec.update(to=to, how=how, dir=1 if e.get("dir", 1 if j % 2 == 0 else -1) > 0 else -1)
                elif ty == "phrase":
                    text = _text(e.get("text"), ch["title"], f"{ew}.text", E)
                    if not text: continue
                    rec["text"] = text
                elif ty == "ingredient":
                    pt, label = focus_of(e.get("pt"), f"{ew}.pt"), _text(e.get("label"), ch["label"], f"{ew}.label", E)
                    until = e.get("until", at + F["ingredient"]["hold_s"])
                    if pt is None or not label: continue
                    if not (_num(until) and at + F["events"]["len"]["ingredient"] <= until <= dur + 1.0): E.append(f"{ew}.until: after the text is in, within the shot"); continue
                    rec.update(label=label, point=pt, until=r6(t_start + until))
                evs.append(rec)
            if any(e["type"] in ("layers", "turn") for e in evs):         # the 3D moves (depth.py): each is checked against the picture, and one that fails is dropped, the shot keeps its plain move
                from . import depth as DP
                dp = DP.assess(srcs[sid[i]]["photo"]) if matte else None
                other_back = back != "photo" or any(e["type"] in ("bg", "focus") for e in evs)
                has_labels = any(c["scene"] == i for c in callouts) or any(e["type"] == "ingredient" for e in evs)
                keep, took = [], False
                for e in evs:
                    if e["type"] not in ("layers", "turn"):
                        keep.append(e)
                        continue
                    why = None
                    if not matte: why = "no_cutout"
                    elif dp is None: why = "no_dish_found"
                    elif other_back: why = "backdrop_not_photo"
                    elif took: why = "one_3d_move"
                    elif e["type"] == "layers": why = None if dp["layers"][0] else dp["layers"][1]
                    elif not dp["turn"][0]: why = dp["turn"][1]
                    elif has_labels: why = "turn_with_labels"
                    if why:
                        notes.append({"scene": i, "type": e["type"], "t0": e["t0"], "why": why})
                    else:
                        keep.append(e)
                        took = True
                evs[:] = keep
            walk = back                                                   # a focus shift needs an image backdrop (the shot's photo, blurred or not) in force when it starts
            for e in sorted(evs, key=lambda x: x["t0"]):
                if e["type"] == "focus": e["image_backdrop"] = FX.parse_backdrop(walk)[0] in ("photo", "soft", "blur")
                elif e["type"] == "bg": walk = e["to"]
            allev = list(evs)
            for c in callouts:
                if c["scene"] == i: allev.append({"type": "callout", "t0": c["t0"], "len": F["events"]["len"]["callout"], "ref": ("callout", id(c))})
            ks = shots[shot_k[i]]["keys"]
            for j, kk in enumerate(ks):
                if len(kk) > 5 and kk[5] == "flow" and t_start <= kk[0] < t_start + dur:
                    wd = min(F["flow"]["len"], kk[0] - ks[j - 1][0], ks[j + 1][0] - kk[0])
                    allev.append({"type": "move", "t0": r6(kk[0] - wd / 2), "len": r6(wd), "on": kk[0], "ref": ("key", id(kk))})
            if i == 0:                                                    # the hook's own text: never dropped, but other events keep clear of it
                if hook["pops"]:
                    h_end = hook.get("reveal", [0, 0])[1] if hook.get("style") in ("calligraphy", "phrase") else hook["pops"][-1] + hook["pop_len"]
                    allev.append({"type": "headline", "t0": hook["pops"][0], "len": r6(max(h_end - hook["pops"][0], 0.3)), "fixed": True})
                if hook["sub"]: allev.append({"type": "tagline", "t0": hook["sub_t"][0], "len": r6(hook["sub_t"][1] - hook["sub_t"][0]), "fixed": True})
            kept, dropped = FX.check(allev, dur, t_start, beat, grid0, matte, F)
            dropped = notes + dropped
            for d in dropped:
                ref = d.get("ref")
                if ref and ref[0] == "callout": callouts[:] = [c for c in callouts if id(c) != ref[1]]
                if ref and ref[0] == "key": ks[:] = [x for x in ks if id(x) != ref[1]]
            for e in kept:
                if e["type"] == "ingredient":                             # an ingredient's name is a label without a dot: it slides or fades in beside the dish (scene.py places it)
                    callouts.append({"item": "ing%d" % e["ref"][1], "label": e["label"], "point": e["point"], "t0": e["t0"], "t1": e["until"], "offset": None, "group": None,
                                     "scene": i, "how": "fade" if e["ref"][1] % 2 else "slide", "soft": True})
            fxres["scenes"][str(i)] = {"grade": grade, "backdrop": back, "events": [{k: v for k, v in e.items() if k not in ("ref", "fixed", "image_backdrop")}
                                                                                   for e in kept if e["type"] in ("sweep", "focus", "grade", "bg", "phrase", "layers", "turn")]}
            fxres["events"][str(i)] = [{"type": e["type"], "at": r6(e.get("on", e["t0"]) - t_start), **({"text": e["text"]} if e["type"] == "phrase" else {}),
                                   **({"label": e["label"]} if e["type"] == "ingredient" else {})} for e in kept]
            fxres["dropped"] += [{"scene": i, **{k: v for k, v in d.items() if k != "ref"}} for d in dropped]
        photo, analysis, items, zmax = saved
    tplan = None
    ds = sb.get("drop") if v2 else None
    if ds is not None and (not isinstance(ds, int) or isinstance(ds, bool) or not 1 <= ds <= last - 1):
        E.append(f"drop: the index of a middle scene, 1-{last - 1}"); ds = None
    if v3 and ds is None and not E:                           # the drop: the price, else the first punch-in, else a bit before the middle
        mid = range(1, last)
        ds = next((i for i in mid if scenes[i]["block"] == "price"), None) or next((i for i in mid if scenes[i].get("punch")), None) or max(1, min(last - 1, round(last * .4)))
    if track is not None and not E:
        from .track import card_shift_range, plan_music, shift_end
        tplan = plan_music(track, beat, mult, starts, length, end["button"][0], card_shift_range(end, cardspec, length, style["track"]["shift"]), ds or 1, E)
        if tplan: shift_end(end, cardspec, tplan["card_shift"])             # the ending's hit on the button
    if E: raise StoryboardError(E)
    if info:                                                  # each line comes in when the phone or the address would (they are empty here)
        rows = len(style["layouts"][geom][cardspec["positions"]]["info"]["y"])
        times = [end["phone"], end["loc1"], end["loc2"]]
        times.append([r6(times[-1][0] + .2), r6(times[-1][1] + .2)])                  # the fourth line comes in just after the third
        end["info"] = [{**x, "t": times[k], "row": rows - len(info) + k} for k, x in enumerate(info)]

    tl = {"version": 1, "storyboard": ver, "style": style["name"], "look": look, "fps": fps, "length": length,
          "frames": round(length * fps), "safe_zone": safe, "seed": seed,
          "scenes": [{"block": s["block"], "start": starts[i], "dur": s["dur"]} for i, s in enumerate(scenes)],
          "camera": shots[0]["keys"] if len(shots) == 1 else [k for sh in shots for k in sh["keys"]],
          "hook": hook, "title": title, "watermark": watermark, "steam": steam, "callouts": callouts,
          "callout_gate": r6(X0 + .3), "end": end, "shop": shop, "layout": geom}
    if fxres is not None: tl["fx"] = fxres
    if v2:
        tlen = style["transition_len"]
        transitions = []
        shot_of = {i: k for k, sh in enumerate(shots) for i in sh["scenes"]}
        for i in range(1, last):
            ty = trans[i]
            if ty == "move": continue
            ln = tlen[ty]
            w = [starts[i], r6(starts[i] + ln)] if ty == "flash" else [r6(starts[i] - ln / 2), r6(starts[i] + ln / 2)]
            transitions.append({"scene": i, "t": starts[i], "type": ty, "len": ln, "w": w, "from": shot_of[i - 1], "to": shot_of[i]})
        f = dfl["punch"]["flash"]
        flashes = [{"t": t, "len": f} for p in punches for t in p["steps"]]
        flashes += [{"t": tr["t"], "len": tr["len"], "cut": True} for tr in transitions
                    if tr["type"] == "flash" and scenes[tr["scene"]]["block"] != "punch"]     # a punch-in's first step flashes already
        flashes.sort(key=lambda x: x["t"])
        shakes = []
        if hook_style == "stamp" and hook["pops"]: shakes.append(r6(hook["pops"][0] + dfl["stamp"]["land"]))
        if title and title.get("style") == "stamp": shakes.append(r6(title["t0"] + dfl["stamp"]["land"]))
        for p in prices:
            if p["style"] == "slam": shakes.append(r6(p["t_digits"] + dfl["stamp"]["land"]))
        tl.update({"labels": labels, "spotlights": spots, "punches": punches, "flashes": flashes, "beat": r6(beat), "beat_start": grid0,
                   "shots": shots, "transitions": transitions, "moves": moves, "blurs": blurs, "splits": splits, "lists": lists,
                   "prices": prices, "ribbons": ribbons, "shakes": sorted(shakes), "typed": typed})
        for what, v in _screen_texts(tl, scenes):
            digits_typed(v, typed, [shop.get("phone") or ""], what, E)
        if v3:
            tl.update({"sources": {k: {"kind": c.get("kind", "photo")} for k, c in srcs.items()}, "framing": {str(i): framing[i] for i in sorted(framing)},
                       "grade": ms["pack"]["grade"] if "grade" in ms["pack"] and not v4 and sb.get("grade", "pack" if len(srcs) - (OPENING in srcs) >= 2 else "off") == "pack" else None,
                       "drop": ds, **({"opening": OPENING} if v6 else {})})
            if v4:
                tl["stages"] = {k: dict(v) for k, v in sb["stages"].items()}
                tl["stage"] = _stage_events(scenes, starts, beat, grid0, ms["v4"])
        _mix_rules(tl, scenes, starts, focus_pts, style, E, ms, sid if v3 else None, framing if v3 else None)
        if E: raise StoryboardError(E)
    tl["sfx"] = sound_events(tl, style)
    if tplan:
        from .track import track_sfx
        tl["sfx"] = track_sfx(tl["sfx"], track, tplan, style["track"])
        tl["music"] = tplan
        tl["track"] = {"id": track.get("id"), "file": track["file"], "tempo": track["tempo"], "meter": track["meter"], "key": track.get("key")}
    elif band:
        from .sound.arrange import plan as band_plan                     # the band's sections over this video
        tl["music"] = band_plan(band, length, beat, grid0, starts, blocks, X0, end["button"][0], ds)
    else:
        tl["music"] = music_plan(tl, style)
    return tl


def _end_info(endc, ch, typed, shop, layout, card, E):
    """Version 5: the end card's lines, each checked: a known slot once, in the slots' order, one line within the limit, safe to draw right to left, and
    exactly what the owner typed. The card needs room for them: not next to a profile's phone or address (they use the same places)."""
    items = endc.get("info")
    if not isinstance(items, list) or not 1 <= len(items) <= len(INFO_SLOTS):
        E.append(f"end_card.info: 1-{len(INFO_SLOTS)} lines (a version-5 storyboard exists to carry them)"); return None
    if "info" not in layout: E.append(f'end_card.info: the "{card}" end card has no room for these lines')
    if shop.get("phone") or shop.get("address"): E.append("end_card.info: the profile's phone and address use the same places on the card, give one or the other")
    out = []
    for k, x in enumerate(items):
        w = f"end_card.info[{k}]"
        if not isinstance(x, dict) or set(x) != {"slot", "text"} or x["slot"] not in INFO_SLOTS:
            E.append(f"{w}: {{\"slot\": {' | '.join(INFO_SLOTS)}, \"text\": ...}}"); continue
        text = _text(x["text"], ch["info_line"], f"{w}.text", E)
        if not text: continue
        why = info_unsafe(text, x["slot"])
        if why: E.append(f"{w}.text: «{text}»: {why}")
        if not typed or text not in typed: E.append(f'{w}.text: «{text}» only when Hassan typed it (the storyboard\'s "typed")')
        out.append({"slot": x["slot"], "text": text})
    order = [x["slot"] for x in out]
    if order != [s for s in INFO_SLOTS if s in order]: E.append(f"end_card.info: each slot once, in this order: {', '.join(INFO_SLOTS)}")
    return out


def _stage_events(scenes, starts, beat, g0, V):
    """Version 4: when the dish enters, pops and gets a light sweep, from the scenes' "enter", "pop" and "sweep" (all on the pack's beat). The
    hook's dish lands on the first beat at or after `land_min` s, coming in from the first frame."""
    enters, pops, sweeps = [], [], []
    for i, s in enumerate(scenes):
        if s["block"] == "end_card": continue
        end = r6(starts[i] + s["dur"])
        land = None
        if s.get("enter"):
            if i == 0:
                g = g0
                while g < V["land_min"] - 1e-9: g += beat
                land = r6(g)
                enters.append({"scene": i, "kind": s["enter"], "t0": max(0.0, r6(land - V["enter_max"])), "t1": land})
            else:
                land = r6(starts[i] + V["enter_len"])
                enters.append({"scene": i, "kind": s["enter"], "t0": starts[i], "t1": land})
        if s.get("pop"):
            k, first = 1, (g0 if i == 0 else 0.0)
            while True:
                t = r6(starts[i] + first + k * s["pop"] * beat)
                if t > end - V["pop_len"] - 0.05: break
                if land is None or t >= land + 0.1: pops.append({"scene": i, "t": t, "amp": V["pop_amp"], "len": V["pop_len"]})
                k += 1
        if s.get("sweep"):
            at = land if land is not None else r6(starts[i] + 0.05)
            sweeps.append({"scene": i, "t0": at, "t1": r6(at + V["sweep_len"])})
    return {"enters": enters, "pops": pops, "sweeps": sweeps}


def _screen_texts(tl, scenes):
    """Every text of the storyboard that shows on screen (the end card's profile texts are the profile's)."""
    hk = tl["hook"]
    out = [(f"scenes[0].words[{k}]", w) for k, w in enumerate(hk["words"])] + [("scenes[0].sub", hk["sub"])]
    if tl["title"]: out.append(("the title", tl["title"]["text"]))
    out += [(f"label «{c['label']}»", c["label"]) for c in tl["callouts"]]
    for sc in (tl.get("fx") or {}).get("scenes", {}).values():
        out += [("a phrase", e["text"]) for e in sc["events"] if e["type"] == "phrase"]
    out += [(f"spotlight label of scenes[{s['scene']}]", s["label"]) for s in tl["spotlights"]]
    for l in tl["lists"]: out += [(f"scenes[{l['scene']}].title", l["title"])] + [(f"scenes[{l['scene']}].lines[{k}]", x) for k, x in enumerate(l["lines"])]
    for p in tl["prices"]: out += [(f"scenes[{p['scene']}].{k}", p[k]) for k in ("price", "unit", "label")]
    out += [("the ribbon", r["text"]) for r in tl["ribbons"]]
    out += [("end_card.summary", tl["end"]["summary_text"]), ("end_card.cta", tl["end"]["cta"])]
    out += [(f"end_card.info {x['slot']}", x["text"]) for x in tl["end"].get("info", [])]
    return [(w, v) for w, v in out if v]


def _punch_keys(i, s, start, beat, d, zmax, keys, focus_of, E):
    """A punch-in's camera: hard zoom steps (`snap` s each) on the beat at the item, a slight drift between them."""
    w = f"scenes[{i}]"
    n, every = s.get("steps", d["steps"]), s.get("every", d["every"])
    if n not in (2, 3): E.append(f"{w}.steps: 2 or 3"); return None
    if every not in (1, 2): E.append(f"{w}.every: 1 or 2 beats between the steps"); return None
    f = focus_of(s["focus"], f"{w}.focus")
    if f is None: return None
    zs = [min(z, zmax) for z in d["zooms"][str(n)]]
    if any(b <= a for a, b in zip(zs, zs[1:])): E.append(f"{w}: the photo is too small for a {n}-step punch-in (zoom at most {zmax:.2f})"); return None
    times = [r6(start + k * every * beat) for k in range(n)]
    end = r6(start + s["dur"])
    if times[-1] + d["snap"] > end - 2 * d["snap"]: E.append(f"{w}: {n} steps every {every} beat(s) need more than {s['dur']} s"); return None
    if keys and keys[-1][0] < times[0]: keys.append([times[0]] + keys[-1][1:4])      # hold until the cut
    for k, tk in enumerate(times):
        if k: keys.append([tk, round(zs[k - 1] + d["drift"], 4), f[0], f[1]])
        keys.append([r6(tk + d["snap"]), zs[k], f[0], f[1]])
    keys.append([end, round(min(zs[-1] + d["drift"], zmax), 4), f[0], f[1]])
    return {"scene": i, "item": s["focus"], "steps": times, "zooms": zs, "focus": f, "end": end}


def _mix_rules(tl, scenes, starts, focus_pts, style, E, ms=None, sid=None, framing=None):
    """Version 2: the order, rhythm and per-video rules that keep a mix of blocks looking good (the pack's pacing). Version 3 (ms: the
    style's multishot section, sid: each scene's source, framing: each scene's framing) loosens the shot length and the repeats of a
    block, and adds the jump-cut rule."""
    R = style["rules"]
    if ms and tl.get("storyboard") == 4: R = {**R, **ms["v4"]["rules"]}             # the cut-out look's own limits (a wider camera menu)
    tol = .5 / tl["fps"]
    beat, g0 = tl["beat"], tl["beat_start"]
    blocks = [s["block"] for s in scenes]
    mid = range(1, len(scenes) - 1)
    pack = tl["look"]["pack"]

    # order
    for i in mid:
        a, b = scenes[i - 1], scenes[i]
        if (a["block"] in R["close_views"] and b["block"] in R["close_views"] and isinstance(a.get("focus"), str)
                and a.get("focus") == b.get("focus") and a["focus"] != "plate"):
            E.append(f"scenes[{i}]: a second close view of \"{b['focus']}\" right after scenes[{i - 1}]: show something else in between")
        if b["block"] == "punch" and a["block"] not in R["punch_after"]:
            E.append(f"scenes[{i}]: a punch-in comes after the hook or an overview (it punches in from a wide shot), not after a {a['block']}")
        if b["block"] == "price" and a["block"] not in SHOWS_DISH:
            E.append(f"scenes[{i}]: a price comes after the dish has been shown, not right after the {a['block']}")
    for r in tl["ribbons"]:
        if r["scene"] < 2 or not any(blocks[k] in SHOWS_DISH for k in range(1, r["scene"] + 1)):
            E.append(f"the ribbon «{r['text']}» on scenes[{r['scene']}]: only after the dish has been shown (scenes[2] or later)")
    if blocks.count("price") > 1: E.append(f"price: {blocks.count('price')} times, once per video")
    if len(tl["ribbons"]) > 1: E.append(f"ribbon: {len(tl['ribbons'])} times, once per video")
    for sp in tl["splits"]:
        pts = [p["focus"] for p in sp["panels"]]
        for a in range(len(pts)):
            for b in range(a + 1, len(pts)):
                dd = math.hypot(pts[a][0] - pts[b][0], pts[a][1] - pts[b][1])
                if dd < R["split_apart"]:
                    E.append(f"scenes[{sp['scene']}]: {sp['panels'][a]['item']} and {sp['panels'][b]['item']} are {dd:.0f} px apart in the photo, a split needs {R['split_apart']}: use a closeup")

    # rhythm: cuts on the pack's beat, the pack's scene lengths, calm between fast moments, no repeated direction
    for i in range(1, len(scenes)):
        k = (starts[i] - g0) / beat
        if abs(k - round(k)) * beat > tol:
            lo, hi = r6(g0 + math.floor(k) * beat), r6(g0 + math.ceil(k) * beat)
            E.append(f"scenes[{i}] starts at {starts[i]} s, off the {pack} pack's beat ({60 / beat:g} bpm): the nearest beats are {lo} and {hi} s (or give the scenes in beats)")
    for i, s in enumerate(scenes):
        lo, hi = (ms["pack"]["min_beats"], ms["pack"]["max_beats"]) if ms and s["block"] == "shot" else (R["min_beats"], R["max_beats"])
        if s["dur"] < lo * beat - tol: E.append(f"scenes[{i}]: {s['dur']} s, at least {lo} beats ({r6(lo * beat)} s)")
        if i in mid and s["dur"] > hi * beat + tol:
            E.append(f"scenes[{i}]: {s['dur']} s, at most {hi} beats in the {pack} pack ({r6(hi * beat)} s)")
    fast = [i for i in mid if blocks[i] in R["fast"] or (ms and scenes[i].get("punch"))]
    for a, b in zip(fast, fast[1:]):
        calm = r6(starts[b] - starts[a] - scenes[a]["dur"])
        if calm < R["calm_after_fast"] - 1e-9:
            E.append(f"scenes[{a}] and scenes[{b}]: {calm} s of calm between two fast blocks, at least {R['calm_after_fast']} s")
    moments = [(p["steps"][0], p["steps"][-1] + .12, f"the punch-in of scenes[{p['scene']}]", True) for p in tl["punches"]]
    moments += [(tr["w"][0], tr["w"][1], f"the zoom-through into scenes[{tr['scene']}]", False) for tr in tl["transitions"] if tr["type"] == "zoom"]
    moments += [(t, r6(t + .3), f"the stamp at {t} s", False) for t in tl["shakes"]]
    moments.sort()
    for (a0, a1, an, ap), (b0, b1, bn, bp) in zip(moments, moments[1:]):
        if ap and bp: continue                                          # two punch-ins: the scene rule above
        gap = r6(b0 - a1)
        if gap < R["calm_after_fast"] - 1e-9:
            E.append(f"{an} and {bn}: {max(gap, 0)} s of calm between two fast moments, at least {R['calm_after_fast']} s")
    pts = [tl["camera"][0][2:4]] + [focus_pts.get(i) for i in mid]
    moves = [(i, (b[0] - a[0], b[1] - a[1])) for i, (a, b) in enumerate(zip(pts, pts[1:]), 1) if a and b]
    for (i, m), (j, n) in zip(moves, moves[1:]):
        la, lb = math.hypot(*m), math.hypot(*n)
        if j != i + 1 or la < R["min_move"] or lb < R["min_move"]: continue
        if sid and not sid[i - 1] == sid[i] == sid[j]: continue                       # a cut to another photo has no direction
        ang = math.degrees(math.acos(max(-1, min(1, (m[0] * n[0] + m[1] * n[1]) / (la * lb)))))
        if ang < R["same_direction_deg"]:
            E.append(f"scenes[{i}] and scenes[{j}]: the camera moves the same way twice in a row ({ang:.0f}° apart, at least {R['same_direction_deg']}°): reorder the items")
    for tr in tl["transitions"]:
        room = min(scenes[tr["scene"] - 1]["dur"], scenes[tr["scene"]]["dur"]) / 2
        if tr["len"] > room + 1e-9: E.append(f"scenes[{tr['scene']}].in: a {tr['type']} takes {tr['len']} s, more than half a scene next to it ({r6(room)} s)")

    # per video
    for b, n in sorted(Counter(blocks[1:-1]).items()):
        if ms and b == "shot": continue
        if n > R["max_same_block"]: E.append(f"{b}: {n} times, at most {R['max_same_block']} per video")
    kinds = sorted({tl["moves"][i] or R["camera_kind"].get(blocks[i]) for i in mid} - {None})
    if len(kinds) > R["max_camera_kinds"]: E.append(f"camera: {len(kinds)} kinds of move ({', '.join(kinds)}), at most {R['max_camera_kinds']}")
    trans = sorted({scenes[i].get("in", "move") for i in mid} - {"flash"})
    if len(trans) > R["max_transition_kinds"]: E.append(f"transitions: {len(trans)} kinds ({', '.join(trans)}; flash cuts are an accent), at most {R['max_transition_kinds']}")
    nf, nc = len(tl["flashes"]), sum(1 for f in tl["flashes"] if f.get("cut"))
    if nf > R["max_flashes"]:
        why = "one per punch-in step" if not nc else f"{nf - nc} punch-in steps, {nc} flash cut{'s' if nc > 1 else ''}"
        E.append(f"flashes: {nf} ({why}), at most {R['max_flashes']} per video")
    shows = [b for b in blocks if b in R["showpiece"]] + ["ribbon"] * len(tl["ribbons"])
    if len(shows) > R["max_showpiece"]: E.append(f"showpiece blocks: {', '.join(shows)}, at most {R['max_showpiece']} per video")

    if ms:     # jump cuts: two near-identical framings back to back look like a glitch, and one framing is not shown over and over
        M = ms["rules"]
        idx = [i for i in range(len(scenes)) if i in framing]
        fr = [framing[i] for i in idx]

        def same(a, b):
            return (a["src"] == b["src"] and a["zoom"] <= b["zoom"] * (1 + M["same_zoom"]) and b["zoom"] <= a["zoom"] * (1 + M["same_zoom"])
                    and math.hypot(a["centre"][0] - b["centre"][0], a["centre"][1] - b["centre"][1]) < M["same_centre"] * a["pw"] / a["zoom"])

        for (i, a), (j, b) in zip(zip(idx, fr), list(zip(idx, fr))[1:]):
            if j == i + 1 and same(a, b):
                E.append(f"scenes[{i}] and scenes[{j}]: the same framing twice in a row (a jump cut): change the crop, or the photo")
        for i, a in zip(idx, fr):
            n = sum(1 for b in fr if same(a, b))
            if n > M["max_same_framing"]:
                E.append(f"scenes[{i}]: this framing is used {n} times, at most {M['max_same_framing']} per video"); break
        if sum(1 for s in scenes if s.get("punch")) > M["max_punch_shots"]:
            E.append(f"punch: {sum(1 for s in scenes if s.get('punch'))} shots with a punch-in, at most {M['max_punch_shots']} per video")

    # text: at most `max_text_groups` groups on screen at once, each readable for `min_readable` s
    hk = tl["hook"]
    groups = [("the hook", 0.0, hk["exit"][1])]
    if tl["title"]: groups.append(("the title", tl["title"]["t0"], tl["title"]["out"][1]))
    for i in sorted({c["scene"] for c in tl["callouts"]}):
        cs = [c for c in tl["callouts"] if c["scene"] == i]
        groups.append((f"the labels of scenes[{i}]", min(c["t0"] for c in cs), max(c["t1"] for c in cs) + .25))
    for sp in tl["spotlights"]: groups.append((f"the spotlight label of scenes[{sp['scene']}]", sp["t0"], sp["t1"] + .25))
    for sp in tl["splits"]:
        if any(p["label"] for p in sp["panels"]): groups.append((f"the split labels of scenes[{sp['scene']}]", sp["panels"][0]["label_t"], sp["t1"]))
    for l in tl["lists"]: groups.append((f"the list of scenes[{l['scene']}]", min([l["t_title"]] if l["title"] else l["t_lines"][:1]), l["t1"]))
    for p in tl["prices"]: groups.append((f"the price of scenes[{p['scene']}]", p["t_badge"], p["t1"]))
    for r in tl["ribbons"]: groups.append(("the ribbon", r["t0"], r["t1"] + .3))
    for name, t0, _ in groups:
        on = [n for n, a, b in groups if a <= t0 < b]
        if len(on) > R["max_text_groups"]:
            E.append(f"{len(on)} groups of text on screen at {t0} s ({', '.join(on)}), at most {R['max_text_groups']}"); break
    need = R["min_readable"]
    reads = [(f"label «{c['label']}» at {c['t0']} s", c["t1"] - c["t0"]) for c in tl["callouts"]]
    reads += [(f"spotlight label «{sp['label']}»", sp["t1"] - sp["t0"]) for sp in tl["spotlights"]]
    if hk["pops"]: reads.append(("the hook's last word", hk["exit"][0] - (hk["reveal"][1] if hk.get("style") in ("calligraphy", "phrase") else hk["pops"][-1])))
    if hk["sub"]: reads.append(("the hook's line", hk["exit"][0] - hk["sub_t"][0]))
    if tl["title"]: reads.append(("the title", tl["title"]["out"][0] - tl["title"]["t0"]))
    for l in tl["lists"]: reads += [(f"list line «{x}»", l["out"][0] - t) for x, t in zip(l["lines"], l["t_lines"])]
    for p in tl["prices"]: reads.append((f"the price «{p['price']}»", p["out"][0] - p["digits_end"]))
    for r in tl["ribbons"]: reads.append((f"the ribbon «{r['text']}»", r["t1"] - r["t0"]))
    for sp in tl["splits"]: reads += [(f"split label «{p['label']}»", sp["out"] - p["label_t"]) for p in sp["panels"] if p["label"]]
    for what, d in reads:
        if d < need - 1e-9: E.append(f"{what}: on screen {r6(d)} s, at least {need} s to read it (a longer scene, or fewer words)")


def _sfx_key(S, key):
    """A pack without its own sound for a step-B event borrows the nearest one it has."""
    FALL = {"stamp": "punch", "script": "hook_sub", "list_line": "callout", "price_badge": "callout", "price_digit": "hook_word",
            "ribbon": "hook_exit", "split": "camera_pan", "focus": "title", "punch": "button"}
    while key not in S and key in FALL: key = FALL[key]
    if key not in S and key.startswith("t_"): key = "camera_pan"
    return key


def sound_events(tl, style):
    """Every sound effect, at the moment its picture event happens (sorted by time, ties in the order they are made)."""
    S = style["sfx"]
    ev = []

    def add(t, key, why, **over):
        key = _sfx_key(S, key)
        e = {"t": r6(t), **{k: v for k, v in S[key].items() if k not in ("offset", "min_move", "min_zoom_out", "f0_step")}, **over, "why": why}
        ev.append(e)

    hk = tl["hook"]
    if hk.get("style") in ("stamp", "calligraphy", "phrase"):
        for t in hk["pops"][:1]: add(t, "stamp" if hk["style"] == "stamp" else "script", f"hook {hk['style']} comes in")
    else:
        for k, t in enumerate(hk["pops"]): add(t, "hook_word", f"hook word {k + 1} pops in")
    if hk["sub"]: add(hk["sub_t"][0] + S["hook_sub"]["offset"], "hook_sub", "hook line wipes in")
    add(hk["exit"][0] + S["hook_exit"]["offset"], "hook_exit", "hook text leaves")
    if tl["title"]: add(tl["title"]["t0"], {"stamp": "stamp", "script": "script"}.get(tl["title"].get("style"), "title"), "title wipes in")
    for c in tl["callouts"]:
        if c["group"] is None: add(c["t0"], "callout", f"callout {c['item']}")
        else: add(c["t0"], "callout_group", f"callout {c['item']} (overview {c['group'] + 1})", f0=S["callout_group"]["f0"] + c["group"] * S["callout_group"]["f0_step"])
    for sp in tl.get("spotlights", []):
        add(sp["dark"][0], "spotlight", f"spotlight on {sp['item']}")
        add(sp["t0"], "callout", f"spotlight label {sp['item']}")
    for en in (tl.get("stage") or {}).get("enters", []):          # version 4: the dish lands with a hit
        if en["kind"] in ("punch_in", "drop"): add(en["t1"], "punch", f"the dish lands in scenes[{en['scene']}]")
    quiet = [(p["steps"][0], p["end"]) for p in tl.get("punches", [])]
    for p in tl.get("punches", []):
        for k, t in enumerate(p["steps"]): add(t, "punch", f"punch-in step {k + 1} on {p['item']}")
    for tr in tl.get("transitions", []):
        add(tr["t"] if tr["type"] in ("cut", "flash") else tr["w"][0], f"t_{tr['type']}", f"{tr['type']} into scenes[{tr['scene']}]")
    for b in tl.get("blurs", []): add(b["sharp"], "focus", f"focus snaps sharp in scenes[{b['scene']}]")
    for sp in tl.get("splits", []):
        for k, p in enumerate(sp["panels"]): add(p["in"], "split", f"split panel {k + 1} slides in")
    for l in tl.get("lists", []):
        if l["title"]: add(l["t_title"], "title", f"list heading of scenes[{l['scene']}]")
        for k, t in enumerate(l["t_lines"]): add(t, "list_line", f"list line {k + 1}")
    for p in tl.get("prices", []):
        add(p["t_badge"], "price_badge", f"price badge of scenes[{p['scene']}]")
        if p["style"] == "slam": add(p["t_digits"], "stamp", "price slams down")
        else:
            for t in drop_times(p["price"], p["t_digits"], p["every"]): add(t, "price_digit", "a digit of the price drops in")
        if p["unit"]: add(p["t_unit"], "callout", "price unit")
    for r in tl.get("ribbons", []): add(r["t0"], "ribbon", "ribbon slides in")
    e = tl["end"]
    shots = tl.get("shots") or [{"keys": tl["camera"]}]
    for sh in shots:
        for a, b in zip(sh["keys"], sh["keys"][1:]):
            (t0, z0, x0, y0), (t1, z1, x1, y1) = a[:4], b[:4]
            if t0 <= 0 or any(p <= t0 < q for p, q in quiet): continue      # a punch-in has its own hits
            if tl.get("storyboard", 1) > 1 and t0 >= e["t0"]: continue        # the end card's own camera settle is silent
            if len(b) > 5 and b[5] == "lin": continue                       # a drift glides, silently
            if z0 - z1 >= S["camera_pull"]["min_zoom_out"]: add(t0 + S["camera_pull"]["offset"], "camera_pull", f"camera pulls back {t0}-{t1} s")
            elif math.hypot(x1 - x0, y1 - y0) >= S["camera_pan"]["min_move"] or z1 - z0 >= S["camera_pull"]["min_zoom_out"]:
                add(t0 + S["camera_pan"]["offset"], "camera_pan", f"camera moves {t0}-{t1} s")
    add(e["t0"], "end_card", "fade to the end card" if e["background"] == "blur" else "end panel")
    add(e["name"][0], "name", "shop name reveal")
    add(e["sheen"][0], "sheen", "shine sweep")
    if tl["shop"].get("phone"): add(e["phone"][0], "phone", "phone number")
    if tl["shop"].get("address"): add(e["loc1"][0], "location", "location")
    for x in e.get("info", []): add(x["t"][0], "location", f"the {x['slot']} line")
    add(e["button"][0], "button", "order button")
    ev.sort(key=lambda x: x["t"])
    return ev


def music_plan(tl, style):
    """Where the music's parts sit for this length: drums over the whole video, the melody from the first bar after the
    hook until the end card, the ending phrase on the name, the last notes on the button."""
    M = style["music"]
    E8 = 60 / M["bpm"] / M.get("steps_per_beat", 2)
    bar = len(M["pattern"]) * E8
    hk, e = tl["hook"], tl["end"]
    k = 0
    while r6(M["start"] + k * bar) < hk["exit"][0] - 1e-9: k += 1
    return {"eighth": E8, "drums": [M["start"], r6(tl["length"] - M["tail"])], "ghost_after": hk["exit"][1],
            "melody": [r6(M["start"] + k * bar), r6(e["t0"] - M["melody"]["stop_before_end_card"])],
            "ending": e["name"][0], "button": e["button"][0]}
