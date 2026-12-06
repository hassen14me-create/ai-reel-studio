# The text the AI writes: the dish name, the headline, one tagline, the button text and the ingredient labels of the callouts, in the shop's language, from the playbook
# (playbook.py), the vision step's description of the photos and the shop's own words. The shop owner does not approve any of it, so every text is checked here, by code,
# before it can reach a screen: one line, the language's letters only (Arabic: no Latin letters, no digits, nothing a font here cannot draw), inside the pack's character and word
# limits, and none of the playbook's claim words unless the shop wrote that word itself. The AI never writes a fact: prices, offers, phone numbers, addresses, delivery and hours stay the
# shop's exact strings (text.py), so the model is not even shown them (only that they exist). A text that fails is asked for again once with the reasons; after that the shop's own
# text or the default below is used, and a label that fails is dropped (its shot simply has no callout). Texts the shop gave are never replaced.
#   write_copy(cfg, pb, given, items, chars, language, ...) -> {"fields": {"headline"?, "tagline"?, "cta"?}, "dish": str|None, "source", "usage", "problems"}
#   write_labels(cfg, pb, given, items, spots, dish, chars, language, ...) -> {"labels": {(photo, spot): label}, "source", "usage", "problems"}
import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path

from storyboard.gfx import undrawable

from .. import config as cfgmod
from .. import vision_step as VS
from . import geometry

PROMPT_VERSION = 1
LANGUAGES = {"ar": "Arabic, in the Iraqi (Basra) way people really speak, short and warm, never formal or stiff",
             "en": "English, short and plain"}
DIGITS = re.compile(r"\d")

SYSTEM = ("You write the few short texts that appear on screen in a short vertical video of a restaurant's dish. Follow the playbook you are given: it is the brief. "
          "You only describe what can be seen in the photos. You never write a number, a price, an offer, a discount, a phone number, an address, an opening time, or any "
          "claim about quality, taste, freshness, health, origin, being the best or the first, or about delivery. You never use a word from `forbidden_words`. "
          "Answer with one JSON object that follows the schema, and nothing else.")


def _arabic(ch):
    return unicodedata.category(ch)[0] in "LM" and unicodedata.name(ch, "").startswith("ARABIC")


def problems_of(text, kind, cfg, pb, shop_texts, chars, language):
    """Why a written text cannot be used (a list of short English reasons for the model; empty when it is fine). kind: headline, tagline, cta, label, dish."""
    S = pb["settings"]
    t = text.strip() if isinstance(text, str) else ""
    if not t:
        return ["empty"]
    out = []
    if "\n" in t or "\r" in t:
        out.append("more than one line")
    if DIGITS.search(t):
        out.append("a digit (the AI never writes a number)")
    if language == "ar":
        if re.search(r"[A-Za-z]", t):
            out.append("Latin letters (write only in Arabic)")
        if not any(_arabic(ch) for ch in t):
            out.append("no Arabic letter")
    bad_chars = undrawable(t)
    if bad_chars:
        out.append("a character no font here can draw (%s)" % " ".join(sorted(set(bad_chars))))
    low, given = t.lower(), "\n".join(shop_texts).lower()
    for w in pb["avoid"]:
        if w.lower() in low and w.lower() not in given:
            out.append("the claim word «%s» (never used unless the shop wrote it)" % w)
    words = t.split()
    limit = {"headline": min(S["headline_max_words"], chars["hook_words"]), "label": S["callout_max_words"], "cta": 3, "tagline": 6, "dish": 4}[kind]
    if len(words) > limit:
        out.append("%d words, at most %d" % (len(words), limit))
    if kind == "headline" and any(len(w) > chars["hook_word"] for w in words):
        out.append("a word longer than %d letters" % chars["hook_word"])
    cap = {"headline": 40, "label": chars["label"], "cta": chars["cta"], "tagline": chars["sub"], "dish": 30}[kind]
    if len(t) > cap:
        out.append("%d characters, at most %d" % (len(t), cap))
    return out


def _cache_path(cfg, kind, key):
    d = Path(cfg["director"]["multi"]["writer"]["cache_dir"])
    return (d if d.is_absolute() else cfgmod.SERVICE_DIR / d) / ("%s-%s.json" % (kind, key))


def _ask(cfg, messages, schema_check, transport, sleep):
    """One or two model calls (the second with the problems); returns (answer dict | None, usage, problems_left)."""
    D, W = cfg["director"], cfg["director"]["multi"]["writer"]
    client = VS.Groq(cfg, section="director", transport=transport, sleep=sleep)
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}
    last, errs = None, []
    for attempt in (1, 2):
        payload = {"model": D["model"], "messages": messages, "temperature": W["temperature"], "max_tokens": W["max_tokens"],
                   "response_format": {"type": "json_object"}, **D.get("request_extra", {})}
        try:
            resp = client.chat(payload)
        except VS.VisionError as e:
            return last, usage, errs or ["%s: %s" % (e.code, e.message)]
        usage["calls"] += 1
        for k in ("prompt_tokens", "completion_tokens"):
            usage[k] += int((resp.get("usage") or {}).get(k) or 0)
        try:
            reply = resp["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            reply = ""
        ans = VS.extract_json(reply)
        errs = ["the answer is not a JSON object"] if not isinstance(ans, dict) else schema_check(ans)
        if isinstance(ans, dict):
            last = ans
        if not errs:
            return ans, usage, []
        if attempt == 1:
            messages = messages + [{"role": "assistant", "content": reply[:2500] or "(empty)"},
                                   {"role": "user", "content": "These texts cannot be used: %s. Answer again with the whole JSON object, with those texts rewritten." % "; ".join(errs[:10])}]
    return last, usage, errs


def _facts(cfg, pb, given, items, language):
    """What the model is told about the shop and the photos: never a price, offer, phone, address, delivery or hours (only that they exist)."""
    vis = [geometry.vision_data(it) for it in items]
    return {"language": LANGUAGES.get(language, language), "playbook": pb["text"], "forbidden_words": pb["avoid"],
            "shop": {"name": given.get("shop_name"), "wrote": {k: given[k] for k in ("headline", "tagline", "cta") if k in given},
                     "gave_price": "price" in given, "gave_offer": "offer" in given},
            "dish": {"seen_in_photo_1": vis[0].get("dish_name"), "category": vis[0].get("category"), "plating": vis[0].get("plating"), "colors": vis[0].get("main_colors")}}


def _key(kind, cfg, pb, facts_):
    blob = json.dumps({"kind": kind, "v": PROMPT_VERSION, "model": cfg["director"]["model"], "playbook": pb["version"], "facts": facts_}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


def write_copy(cfg, pb, given, items, chars, language="ar", transport=None, sleep=time.sleep, use_cache=True):
    """The headline, tagline and button text the shop did not write, and the dish name (for the labels). Fields the shop gave are not asked for."""
    S = pb["settings"]
    need = [k for k in ("headline", "tagline", "cta") if k not in given and (k != "tagline" or S["tagline"])]
    out = {"fields": {}, "dish": None, "source": "shop" if not need else "default", "usage": None, "problems": []}
    if not need:
        return out
    facts_ = dict(_facts(cfg, pb, given, items, language), write=need, limits={"headline": "2 to %d words naming the dish" % min(S["headline_max_words"], chars["hook_words"]),
                  "tagline": "a short line of up to 6 words that says nothing the photo does not show", "cta": "2 or 3 words asking for the order",
                  "dish_name": "1 to 4 words, the dish as it is called in the shop's language"})
    key = _key("copy", cfg, pb, facts_)
    path = _cache_path(cfg, "copy", key)
    shop_texts = [v for v in given.values() if isinstance(v, str)]

    def check(ans):
        errs = []
        for k in ["dish_name"] + need:
            kind = "dish" if k == "dish_name" else k
            for p in problems_of(ans.get(k), kind, cfg, pb, shop_texts, chars, language):
                errs.append("%s: %s" % (k, p))
        return errs

    ans = None
    if use_cache and path.is_file():
        try:
            ans = json.loads(path.read_text(encoding="utf-8"))["answer"]
            if check(ans):
                ans = None
            else:
                out["usage"] = {"cached": True}
        except (OSError, ValueError, KeyError, TypeError):
            ans = None
    if ans is None:
        messages = [{"role": "system", "content": SYSTEM},
                    {"role": "user", "content": "Write the texts named in `write`. Return JSON: {\"dish_name\": ..., \"headline\": ..., \"tagline\": ..., \"cta\": ...} "
                                                 "(leave out the keys not in `write`, but always give dish_name).\n" + json.dumps(facts_, ensure_ascii=False)}]
        ans, usage, left = _ask(cfg, messages, check, transport, sleep)
        out["usage"] = usage
        if not left and ans is not None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"answer": ans, "usage": usage, "model": cfg["director"]["model"], "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError:
                pass
        else:
            out["problems"] = left
    if ans is not None:
        ok_texts = {}
        for k in ["dish_name"] + need:
            if not problems_of(ans.get(k), "dish" if k == "dish_name" else k, cfg, pb, shop_texts, chars, language):
                ok_texts[k] = ans[k].strip()
        out["dish"] = ok_texts.pop("dish_name", None)
        out["fields"] = ok_texts
        out["source"] = "llm" if ok_texts else "default"
    return out


def defaults(cfg, given, fields):
    """The shop's own words or the config's defaults for what the AI did not give: the headline from the shop's name, the button text from the config. (The shop's own are never replaced.)"""
    W = cfg["director"]["multi"]["writer"]
    out = dict(fields)
    if "headline" not in given and "headline" not in out and W["headline_from_shop_name"]:
        out["headline"] = given["shop_name"]
    if "cta" not in given and "cta" not in out:
        out["cta"] = W["default_cta"]
    return out


def write_labels(cfg, pb, given, items, spots, dish, chars, language="ar", transport=None, sleep=time.sleep, use_cache=True):
    """A label for the first spots of every photo: spots = [[{"what": ...}, ...] per photo]. Returns {"labels": {(photo, spot): label}, ...}; a label that fails its checks is dropped."""
    W = cfg["director"]["multi"]["writer"]
    out = {"labels": {}, "source": "default", "usage": None, "problems": []}
    want = [{"photo": i, "spot": j, "seen": s["what"]} for i, sp in enumerate(spots) for j, s in enumerate(sp[:W["labels_per_photo"]])]
    if not want:
        return out
    facts_ = dict(_facts(cfg, pb, given, items, language), dish_name=dish, labels_to_write=want,
                  limits={"label": "1 to %d words naming exactly what `seen` says is there; never a word about taste or quality" % pb["settings"]["callout_max_words"]})
    key = _key("labels", cfg, pb, facts_)
    path = _cache_path(cfg, "labels", key)
    shop_texts = [v for v in given.values() if isinstance(v, str)]

    def one(row):
        return problems_of(row.get("label") if isinstance(row, dict) else None, "label", cfg, pb, shop_texts, chars, language)

    def check(ans):
        rows = ans.get("labels")
        if not isinstance(rows, list):
            return ["labels: a list of {photo, spot, label}"]
        return ["photo %s spot %s: %s" % (r.get("photo"), r.get("spot"), p) for r in rows if isinstance(r, dict) for p in one(r)][:10]

    ans = None
    if use_cache and path.is_file():
        try:
            ans = json.loads(path.read_text(encoding="utf-8"))["answer"]
            out["usage"] = {"cached": True}
        except (OSError, ValueError, KeyError, TypeError):
            ans = None
    if ans is None:
        messages = [{"role": "system", "content": SYSTEM},
                    {"role": "user", "content": "Write one label for each entry of `labels_to_write`, naming what `seen` describes, in the language of the shop. Return JSON: "
                                                 "{\"labels\": [{\"photo\": n, \"spot\": n, \"label\": ...}, ...]}.\n" + json.dumps(facts_, ensure_ascii=False)}]
        ans, usage, left = _ask(cfg, messages, check, transport, sleep)
        out["usage"] = usage
        out["problems"] = left
        if ans is not None and not left:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"answer": ans, "usage": usage, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError:
                pass
    if ans is not None and isinstance(ans.get("labels"), list):
        wanted = {(w["photo"], w["spot"]) for w in want}
        for r in ans["labels"]:
            if isinstance(r, dict) and isinstance(r.get("photo"), int) and isinstance(r.get("spot"), int) and (r["photo"], r["spot"]) in wanted and not one(r):
                out["labels"].setdefault((r["photo"], r["spot"]), r["label"].strip())
        out["source"] = "llm" if out["labels"] else "default"
    return out
