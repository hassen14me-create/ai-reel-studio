# The text rule: the director never writes, translates, edits or invents any text for the screen. It places exactly the strings
# the owner gave it, each in the one slot the engine has for it, and says so when a string does not fit. Nothing is dropped
# silently: a string that cannot be placed is a refusal with the reason. Every field is optional for the director, except the
# three the engine cannot draw a video without: the shop's name (the end card), at least one headline word (the hook) and the
# button text (the end card).
#   shop_name -> the end card's name (the profile) and the small watermark
#   headline  -> the hook's words (split at the spaces; each word as given)
#   tagline   -> the hook's line, and the end card's line, wherever it fits
#   price     -> a price badge (a number token, and the rest as its unit); only when typed
#   offer     -> the ribbon across the corner; only when typed
#   cta       -> the end card's button
#   address, hours, delivery -> a line each on the end card (a version-5 storyboard); only when typed, Arabic only, one line each
from storyboard.gfx import undrawable
from storyboard.timeline import DIGIT_RUN, INFO_SLOTS, info_unsafe

from .. import config as cfgmod
from .errors import DirectorRefusal

FIELDS = ("shop_name", "headline", "tagline", "price", "offer", "cta") + INFO_SLOTS
REQUIRED = ("shop_name", "headline", "cta")
NAMES = {"shop_name": "shop name", "headline": "headline", "tagline": "tagline", "price": "price", "offer": "offer", "cta": "button text (cta)",
         "price_unit": "the price's unit", "address": "address", "hours": "opening hours", "delivery": "delivery line", "phone": "phone number"}
TEXT_KEYS = ("words", "sub", "label", "title", "price", "unit", "summary", "cta", "callout", "callouts", "lines", "text", "info")


def field_name(cfg, key):
    """The name of a field as the messages say it: the catalogue's "field_<key>" in the config's language when it has one (labels
    keyed by the same field keys the refusals carry in details["fields"]), else the English name above."""
    texts = (cfg.get("messages") or {}).get(cfg.get("language", "en")) or {}
    return texts.get("field_" + key) or NAMES[key]


def read_copy(copy, cfg):
    """The owner's copy object -> {field: text} for the fields that were given (an empty or blank field is not given). A field the
    director does not know (other than a note starting with "_"), or one that is not one line of text, is refused."""
    if not isinstance(copy, dict):
        raise DirectorRefusal("copy_not_an_object", cfgmod.message(cfg, "director_copy_unknown_field", fields="(not an object)", known=", ".join(FIELDS)))
    unknown = [k for k in copy if k not in FIELDS and not str(k).startswith("_")]
    if unknown:
        raise DirectorRefusal("copy_unknown_field", cfgmod.message(cfg, "director_copy_unknown_field", fields=", ".join(map(str, unknown)),
                                                                known=", ".join(FIELDS)), fields=unknown)
    given, bad = {}, []
    for k in FIELDS:
        v = copy.get(k)
        if v is None:
            continue
        if not isinstance(v, str) or "\n" in v or "\r" in v:
            bad.append(k)
        elif v.strip():
            given[k] = v
    if bad:
        raise DirectorRefusal("copy_not_text", " ".join(cfgmod.message(cfg, "director_copy_not_text", field=field_name(cfg, k)) for k in bad), fields=bad)
    return given


def place(given, style, cfg):
    """The strings in their slots: {"shop_name", "words", "hook_styles", "sub", "summary", "cta", "price", "unit", "ribbon", "info", "typed"}.
    style: the pack's engine style (its limits and hook styles). Raises DirectorRefusal naming every field that is missing or does
    not fit, all at once."""
    missing = [k for k in REQUIRED if k not in given]
    if missing:
        raise DirectorRefusal("missing_text", cfgmod.message(cfg, "director_missing_text", fields=", ".join(field_name(cfg, k) for k in missing)), fields=missing)
    ch, hooks = style["limits"]["chars"], style["hooks"]
    msg = lambda code, **kw: cfgmod.message(cfg, code, **kw)
    problems, fields = [], []

    def bad(field, text):
        problems.append(text)
        fields.append(field)

    for k in given:                                               # a box on the screen, in any slot: refused as typed, never cleaned
        if k not in INFO_SLOTS and undrawable(given[k]):
            bad(k, msg("director_text_why_arabic", field=field_name(cfg, k)))

    words = given["headline"].split()
    most = ch["kinetic_words"] if "kinetic" in hooks else ch["hook_words"]
    if len(words) > most:
        bad("headline", msg("director_text_why_words", count=len(words), style="this pack", limit=most))
    for w in words:
        if len(w) > ch["hook_word"]:
            bad("headline", msg("director_text_why_word", word=w, count=len(w), limit=ch["hook_word"]))
    styles = list(hooks) if len(words) <= ch["hook_words"] else (["kinetic"] if "kinetic" in hooks else [])

    sub = summary = None
    if "tagline" in given:
        t = given["tagline"]
        sub = t if len(t) <= ch["sub"] else None
        summary = t if len(t) <= ch["summary"] else None
        if sub is None and summary is None:
            bad("tagline", msg("director_text_why_chars", field=field_name(cfg, "tagline"), count=len(t), limit=ch["summary"]))

    price = unit = None
    if "price" in given:
        p = given["price"]
        toks = p.split()
        if not DIGIT_RUN.search(p):
            bad("price", msg("director_text_why_number", field=field_name(cfg, "price")))
        elif len(toks) == 2 and any(DIGIT_RUN.search(x) for x in toks):
            i = 0 if DIGIT_RUN.search(toks[0]) else 1
            price, unit = toks[i], toks[1 - i]                    # the number token and the other word, each as given
        else:
            price = p
        if price and len(price) > ch["price"]:
            bad("price", msg("director_text_why_chars", field=field_name(cfg, "price"), count=len(price), limit=ch["price"]))
        if unit and len(unit) > ch["price_unit"]:
            bad("price", msg("director_text_why_chars", field=field_name(cfg, "price_unit"), count=len(unit), limit=ch["price_unit"]))
    ribbon = given.get("offer")
    if ribbon and len(ribbon) > ch["ribbon"]:
        bad("offer", msg("director_text_why_chars", field=field_name(cfg, "offer"), count=len(ribbon), limit=ch["ribbon"]))
    if len(given["cta"]) > ch["cta"]:
        bad("cta", msg("director_text_why_chars", field=field_name(cfg, "cta"), count=len(given["cta"]), limit=ch["cta"]))
    info = []
    for k in INFO_SLOTS:
        if k in given:
            v = given[k]
            if len(v) > ch["info_line"]:
                bad(k, msg("director_text_why_chars", field=field_name(cfg, k), count=len(v), limit=ch["info_line"]))
            elif info_unsafe(v, k):
                bad(k, msg("director_text_why_phone" if k == "phone" else "director_text_why_arabic", field=field_name(cfg, k)))
            else:
                info.append({"slot": k, "text": v})
    if problems:
        raise DirectorRefusal("text_too_long", cfgmod.message(cfg, "director_text_too_long", problems="; ".join(problems) + "."), fields=sorted(set(fields)))
    return {"shop_name": given["shop_name"], "words": words, "hook_styles": styles, "sub": sub, "summary": summary, "cta": given["cta"],
            "price": price, "unit": unit, "ribbon": ribbon, "info": info, "typed": "\n".join(given[k] for k in FIELDS if k in given)}


def screen_strings(sb):
    """Every text a storyboard shows on screen (what the Node side's digit guard reads too)."""
    out = []

    def add(v):
        if isinstance(v, str) and v:
            out.append(v)
        elif isinstance(v, list):
            for x in v:
                add(x.get("label", x.get("text")) if isinstance(x, dict) else x)

    for s in sb.get("scenes", []):
        for k in TEXT_KEYS:
            add(s.get(k))
        for e in (s.get("fx") or {}).get("events", []):          # version 8: a phrase's text, an ingredient's name
            add(e.get("label", e.get("text")))
    for o in sb.get("overlays", []):
        add(o.get("text"))
    return out


def text_violations(sb, given):
    """The strings of a storyboard that are not (part of) something the owner gave: none, by the text rule. The "typed" text is
    the owner's words too, line by line."""
    allowed = list(given.values())
    bad = [s for s in screen_strings(sb) if not any(s in a for a in allowed)]
    bad += [line for line in (sb.get("typed") or "").split("\n") if line and line not in allowed]
    return bad
