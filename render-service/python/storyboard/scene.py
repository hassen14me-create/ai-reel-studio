# One frame of a storyboard video: render(c, t) draws the photo under its camera, the hook, the title, the callouts, the
# watermark and the end card. For a version-1 storyboard in the home pack these are the same drawing calls, in the same
# order, as render_dish2.py; every time comes from the resolved timeline, every position from the style's layout and every
# colour, font, pattern and emblem from the shop's pack. Version 2 adds the kinetic, stamp and calligraphy hooks, label
# bars, spotlights, punch-in flashes, the split screen, the list, the price card, the ribbon, the shots and the
# transitions between them (each shot has its own camera; while a transition runs both are drawn), and the end card's
# other layouts (its elements and their entrances are data: styles/<style>.json "end_cards"). Also places the callout
# labels that the storyboard leaves to the engine, and checks that every text stays inside the safe zone.
import math

import skia
from PIL import Image

from . import gfx
from .ease import clamp, drop_end, eic, eio, eob, eob_peak, eoc, lerp, prog
from .gfx import (C, P, SAMP, W, H, arch_path, draw_drop, draw_emblem, draw_emblem_fx, draw_img, draw_leak, draw_mini_emblem,
                  draw_particle_kind, draw_phone_icon, draw_pin_icon, draw_ribbon, draw_soft_reveal, draw_stamp, draw_wipe,
                  glyph_spans, ink_box, ink_width, pattern, record, rgba, text_img, to_skia, REPO_FONTS, undrawable)
from .photo import Camera, draw_gradients, draw_photo, draw_photo_in, draw_vignette
from .timeline import StoryboardError


def _inside(b, z):
    return b[0] >= z[0] and b[1] >= z[1] and b[2] <= z[2] and b[3] <= z[3]


def _overlap(a, b, m=10):
    return a[0] < b[2] + m and b[0] < a[2] + m and a[1] < b[3] + m and b[1] < a[3] + m


BLENDS = ("dip", "leak", "arch", "push", "zoom")


class Renderer:
    def __init__(self, tl, style, photo, sources=None):
        """sources: {id: Photo} for a version-3 storyboard's shots (each shot names its source; the default is `photo`)."""
        self.tl, self.st, self.photo = tl, style, photo
        srcs = sources or {}
        self.v2 = tl.get("storyboard", 1) > 1
        self.L = style["layouts"][tl["layout"]]
        self.EC = self.L[style["end_cards"][tl["end"]["card"]]["positions"]]
        self.pal = pal = style["palette"]
        self.fonts = style["fonts"]
        self.kind = {k: style.get(k) for k in ("pattern", "particles", "emblem")}
        shots = tl.get("shots") or [{"t0": 0.0, "t1": tl["length"], "keys": tl["camera"], "scenes": list(range(len(tl["scenes"])))}]
        flow_len = (tl.get("fx") or {}).get("flow_len", 0.9)
        self.shots = [{"t0": sh["t0"], "t1": sh["t1"], "scenes": sh["scenes"], "cam": Camera([tuple(k) for k in sh["keys"]], srcs.get(sh.get("src"), photo), flow_len=flow_len)} for sh in shots]
        self.shot_of = {i: k for k, sh in enumerate(self.shots) for i in sh["scenes"]}
        for sh in self.shots:                          # a stage (version 4) is told what happens to its dish in this shot
            if sh["cam"].photo.kind == "cutout":
                ev = tl.get("stage") or {}
                sh["cam"].events = {k: [e for e in ev.get(k, []) if e["scene"] in sh["scenes"]] for k in ("enters", "pops", "sweeps")}
        self.fx_by_scene, self.fx_phrases = {}, []
        if tl.get("fx"):                               # version 8: the effects of a hook or a shot (fx.py): its grade, backdrop and sweeps; phrases are drawn with the texts
            from . import fx as FXM
            every = dict(srcs)
            every.setdefault("main", photo)
            for i, spec in tl["fx"]["scenes"].items():
                i = int(i)
                self.fx_by_scene[i] = FXM.ShotFx(spec, self.shots[self.shot_of.get(i, 0)]["cam"].photo, every, style["palette"])
        self.cam = self.shots[0]["cam"]
        self.end_cam = self.shots[-1]["cam"]
        self.vignette = (tl.get("grade") or {}).get("vignette", 0)
        for sp in tl.get("splits", []):
            for p in sp["panels"]:
                r = p["rect"]
                p["_cam"] = Camera([tuple(k) for k in p["keys"]], photo, ext=((r[2] - r[0]) / 2, (r[3] - r[1]) / 2))
        self.cream, self.gold, self.dark = rgba(pal["cream"]), rgba(pal["gold"]), rgba(pal["dark"])
        # the end card's colours: the light text on a dark card unless the pack says otherwise
        self.card_text = rgba(pal.get("card_text", pal["cream"]))
        self.card_accent_hex = pal.get("card_accent", pal["gold"])
        self.card_accent = rgba(self.card_accent_hex)
        self.card_shadow = pal.get("card_shadow", .55)
        self.button_text = rgba(pal.get("button_text", pal["dark"]))
        self.pill_text = rgba(pal.get("card_pill_text", pal["cream"]))
        self.shadow = rgba(pal["text_shadow"])[:3]
        sz = style["safe_zone"]
        self.safe = (sz["x0"], sz["y0"], sz["x1"], sz["y1"])
        self.spots = tl.get("spotlights", [])
        self.bars = tl.get("labels") == "bar"
        self.info = {}
        self.probing = False
        E = []
        self.undrawable = set()
        self._texts(E)
        if self.undrawable: E.append("a text holds a character no font here can draw (%s): it would show as a box" % " ".join(sorted(self.undrawable)))
        if E: raise StoryboardError(E)
        self._place_labels()

    def scam(self, i):
        """The camera of scene i's shot."""
        return self.shots[self.shot_of.get(i, 0)]["cam"]

    # ---------- text sprites, sized and checked once ----------
    def _t(self, txt, role, size, fill, shadow=0.55, direction='rtl'):
        k = self.st.get("font_scale", {}).get(role, 1)
        s = size if k == 1 else round(size * k)
        chain = self._font_chain(role)
        self.undrawable.update(ch for ch in undrawable(txt))
        img = text_img(txt, self.fonts[role], s, fill, shadow, direction, self.shadow, chain)
        self.info[id(img)] = (txt, self.fonts[role], s, direction, chain)
        return img

    def _font_chain(self, role):
        """Where a letter this role's font lacks comes from: the pack's own other fonts, each at its size in this pack, then the repo's, the one that has them all first."""
        scale = self.st.get("font_scale", {})
        own = [(self.fonts[r], scale.get(r, 1) / scale.get(role, 1)) for r in ("display", "body") if r != role and r in self.fonts and self.fonts[r] != self.fonts[role]]
        taken = {f for f, _ in own} | {self.fonts[role]}
        return tuple(own) + tuple((f, 1.0) for f in REPO_FONTS if f not in taken)

    def _spans(self, img):
        txt, font, size, direction, chain = self.info[id(img)]
        return glyph_spans(txt, font, size, direction, chain)

    def _fit(self, txt, role, size, fill, width, smallest, what, E, **kw):
        """The largest size from `size` down to `smallest` whose letters fit `width` (texts from the profile can't be cut)."""
        s = size
        while True:
            img = self._t(txt, role, s, fill, **kw)
            if ink_width(img) <= width: return img
            if s - 4 < smallest:
                E.append(f"{what} «{txt}» is too wide even at {s}px ({ink_width(img)} px, room {width} px)"); return img
            s -= 4

    def _texts(self, E):
        tl, L = self.tl, self.L
        room = self.safe[2] - self.safe[0] if tl["safe_zone"] else W - 40
        hk = tl["hook"]
        hs = hk.get("style")
        if hs == "kinetic":
            K = L["kinetic"]
            # big words over the dish: a heavier shadow than the reference's .55, and the line under them in cream
            self.word_imgs = [self._fit(w, "display", K["size"], self.cream if i % 2 == 0 else self.gold, room / eob_peak(2.2) - 20,
                                        K["min"], "hook word", E, shadow=K["shadow"]) for i, w in enumerate(hk["words"])]
            self.sub_img = self._t(hk["sub"], "body", K["sub_size"], self.cream, shadow=K["shadow"]) if hk["sub"] else None
        elif hs == "stamp":
            K = L["stamp"]
            self.word_imgs = [self._fit(" ".join(hk["words"]), "display", K["size"], self.button_text, room - 140, 60, "the hook", E, shadow=0)]
            self.sub_img = self._t(hk["sub"], "body", K["sub_size"], self.cream, shadow=.85) if hk["sub"] else None
        elif hs == "calligraphy":
            K = L["script"]
            self.word_imgs = [self._fit(" ".join(hk["words"]), "script", K["size"], self.cream, room - 20, K["min"], "the hook", E, shadow=.85)]
            self.sub_img = self._t(hk["sub"], "body", K["sub_size"], self.gold, shadow=.85) if hk["sub"] else None
        elif hs == "phrase":
            from . import fx as FXM
            K, peak = L["phrase"], FXM.phrase_peak()
            self.word_imgs = [self._fit(" ".join(hk["words"]), "display", K["size"], self.cream, room / peak - 20, K["min"], "the hook", E, shadow=K["shadow"])]
            self.sub_img = self._fit(hk["sub"], "body", K["sub_size"], self.gold, room / peak - 20, 40, "hook line", E, shadow=K["shadow"]) if hk["sub"] else None
        else:
            h = L["hook"]
            self.word_imgs = [self._t(w, "display", h["words_size"], self.cream) for w in hk["words"]]
            row = sum(ink_width(im) for im in self.word_imgs) + h["gap"] * (len(self.word_imgs) - 1)
            if row > room: E.append(f"hook words are {row} px wide together, room {room} px: fewer or shorter words")
            self.sub_img = self._t(hk["sub"], "body", h["sub_size"], self.gold) if hk["sub"] else None
        if self.sub_img and ink_width(self.sub_img) > room: E.append(f"hook line «{hk['sub']}» is too wide ({ink_width(self.sub_img)} px, room {room} px)")
        self.title_img = None
        ti = tl["title"]
        if ti:
            ts = ti.get("style", "wipe")
            if ts == "stamp": self.title_img = self._fit(ti["text"], "display", 104, self.button_text, room - 140, 60, "the title", E, shadow=0)
            elif ts == "script": self.title_img = self._fit(ti["text"], "script", L["script"]["title_size"], self.cream, room - 20, 80, "the title", E, shadow=.85)
            else: self.title_img = self._t(ti["text"], "display", L["title"]["size"], self.cream)
            if ink_width(self.title_img) > room: E.append(f"title «{ti['text']}» is too wide ({ink_width(self.title_img)} px, room {room} px)")
        if tl.get("fx"):                                       # a phrase in a shot: one line, as wide as the title may be, easing in (fx.draw_phrase)
            from . import fx as FXM
            F = FXM.config()
            for i, sp in tl["fx"]["scenes"].items():
                for e in sp["events"]:
                    if e["type"] == "phrase":
                        img = self._fit(e["text"], "display", L["title"]["size"], self.cream, room / FXM.phrase_peak() - 20, 60, "a phrase", E, shadow=.85)
                        end_t = min(e["t0"] + e["len"] + F["phrase"]["hold_s"], tl["scenes"][int(i)]["start"] + tl["scenes"][int(i)]["dur"] - 0.15)
                        self.fx_phrases.append({"t0": e["t0"], "len": e["len"], "t1": end_t, "img": img, "scene": int(i)})
        shop = tl["shop"]
        self.wm_img = self._t(shop["name"], "body", L["watermark"]["size"], self.cream, shadow=.5) if tl["watermark"] else None
        bar_text = rgba(self.pal.get("bar_text", self.pal["dark"]))
        if self.bars:
            self.label_imgs = [self._t(c["label"], "body", L["bar"]["size"], bar_text, shadow=0) for c in tl["callouts"]]
            self.spot_imgs = [self._t(s["label"], "body", L["spotlight"]["bar"][0], bar_text, shadow=0) for s in self.spots]
        else:
            self.label_imgs = [self._t(c["label"], "body", L["callout"]["size"], self.cream, shadow=0) for c in tl["callouts"]]
            self.spot_imgs = [self._t(s["label"], "body", L["spotlight"]["pill"][0], self.cream, shadow=0) for s in self.spots]
        for c, im in zip(tl["callouts"], self.label_imgs):
            if im.width() > room - 40: E.append(f"label «{c['label']}» is too wide")
        for s, im in zip(self.spots, self.spot_imgs):
            if self._label_size(im, big=True)[0] > room - 40: E.append(f"spotlight label «{s['label']}» is too wide")
        # step-B scenes (their sprites and cameras under "_" keys: the renderer's own, left out of timeline.json)
        for sp in tl.get("splits", []):
            for p in sp["panels"]:
                p["_img"] = (self._t(p["label"], "body", L["split"]["label_size"], bar_text if self.bars else self.cream, shadow=0)
                            if p["label"] else None)
        for l in tl.get("lists", []):
            LL = L["list"]
            l["_title_img"] = self._fit(l["title"], "display", LL["title_size"], self.card_accent, room - 20, 50, "the list heading", E, shadow=self.card_shadow) if l["title"] else None
            l["_imgs"] = [self._fit(x, "body", LL["size"], self.card_text, room - 80, 36, "a list line", E, shadow=self.card_shadow) for x in l["lines"]]
        for p in tl.get("prices", []):
            LP = L["price"]
            bw = LP["badge"][0] * 2 - 80
            p["_img"] = self._fit(p["price"], "display", LP["size"], self.button_text, bw, LP["min"], "the price", E, shadow=0, direction='ltr')
            p["_spans"] = self._spans(p["_img"])
            p["_label_img"] = self._fit(p["label"], "body", LP["label_size"], self.cream, room - 20, 36, "the price label", E, shadow=.85) if p["label"] else None
            p["_unit_img"] = self._fit(p["unit"], "body", LP["unit_size"], self.button_text, bw, 30, "the price unit", E, shadow=0) if p["unit"] else None
        for r in tl.get("ribbons", []):
            r["_img"] = self._t(r["text"], "body", L["ribbon"]["size"], self.button_text, shadow=0)
        # the end card's elements (only those its layout has)
        ec, e = self.EC, tl["end"]
        ids = {el["id"] for el in e["elements"]}
        # the name pops in with an overshoot: in the safe layout it must fit at its largest, not only at rest
        name_w = min(ec["name_width"], room / eob_peak(2.2)) if tl["safe_zone"] else ec["name_width"]
        cs = self.card_shadow
        self.name_img = self._fit(shop["name"], "display", ec["name"][1], self.card_accent, name_w, ec["name_min"], "the shop name", E, shadow=cs)
        self.summary_img = self._t(e["summary_text"], "body", ec["summary"][1], self.card_text, shadow=cs) if e["summary_text"] and "summary" in ids else None
        if self.summary_img and ink_width(self.summary_img) > room: E.append(f"end-card line «{e['summary_text']}» is too wide ({ink_width(self.summary_img)} px, room {room} px)")
        self.phone_img = None
        if shop.get("phone") and "phone" in ids:
            py, psz, pw, ph = ec["phone"]
            hero = any(el["id"] == "phone" and el["enter"] == "drop" for el in e["elements"])     # its icon sits in a badge above
            width = 2 * (pw - 44) - 20 if hero else 2 * (pw - 80 - 30 + 34) - 20
            self.phone_img = self._fit(shop["phone"], "body", psz, self.pill_text, width, 40, "the phone number", E, shadow=0, direction='ltr')
            self.phone_spans = self._spans(self.phone_img)
        self.loc_imgs = []
        for k, line in enumerate(shop.get("address") or [] if "loc1" in ids else []):
            key = "loc1" if k == 0 else "loc2"
            self.loc_imgs.append(self._fit(line, "body", ec[key][1], self.card_text if k == 0 else self.card_accent,
                                           ec["loc_width"] - (60 if k == 0 else 0), 32, "the address", E, shadow=cs))
        self.info_imgs = []                                    # version 5: the owner's lines (only ever a storyboard with "info" reaches this)
        for x in e.get("info", []):
            I = ec["info"]
            self.info_imgs.append(self._fit(x["text"], "body", I["size"][x["row"]], self.card_accent if x["slot"] == "delivery" else self.card_text,
                                            I["width"] - (60 if x["slot"] in ("address", "phone") else 0), 32, f"the {x['slot']} line", E, shadow=cs,
                                            **({"direction": "ltr"} if x["slot"] == "phone" else {})))
        by, bsz, bw, bh = ec["button"]
        self.cta_img = self._t(e["cta"], "display", bsz, self.button_text, shadow=0)
        if ink_width(self.cta_img) > 2 * bw - 50: E.append(f"button text «{e['cta']}» is too wide for the button")
        self.logo = None
        if shop.get("logo"):
            im = Image.open(shop["logo"]).convert("RGBA")
            mw, mh = ec["logo_box"]
            k = min(mw / im.width, mh / im.height)
            self.logo = to_skia(im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS))
            self.logo_small = to_skia(im.resize((max(1, round(im.width * 44 / im.height)), 44), Image.LANCZOS))

    # ---------- callout labels: the storyboard's offset, or the first offset that keeps the label clear ----------
    def _label_size(self, img, big=False):
        if self.bars:
            B = self.L["bar"]
            return ink_width(img) + 2 * B["pad"] + B["tab"], (self.L["spotlight"]["bar"][1] if big else B["h"])
        return img.width() - 10, (self.L["spotlight"]["pill"][1] if big else self.L["callout"]["pill_h"])

    def _label_box(self, c, img, t, off):
        x, y = self.scam(c["scene"]).to_screen(t, *c["point"])
        pw, ph = self._label_size(img)
        lx, ly = x + off[0], y + off[1]
        return (lx - pw / 2, ly - ph / 2, lx + pw / 2, ly + ph / 2)

    def _static_boxes(self):
        tl, L, out = self.tl, self.L, []
        if self.title_img: out.append((tl["title"]["t0"], tl["title"]["out"][1], ink_box(self.title_img, 540, L["title"]["y"])))
        if self.wm_img:
            b = ink_box(self.wm_img, 540 - 18, L["watermark"]["y"])
            out.append((tl["watermark"]["t0"], tl["watermark"]["out"][1], (b[0], b[1], b[2] + 50, b[3])))
        for r in tl.get("ribbons", []):
            R, img = self.L["ribbon"], r["_img"]
            hw, hh = ink_width(img) / 2 + 30, img.height() / 2
            out.append((r["t0"], r["t1"] + .3, (R["x"] - hw - hh, R["y"] - hw * .5 - hh, R["x"] + hw + hh, R["y"] + hw * .5 + hh)))
        return out

    def _place_labels(self):
        from . import fx as FXM
        tl = self.tl
        zone = self.safe if tl["safe_zone"] else (20, 20, W - 20, H - 20)
        static, placed, E = self._static_boxes(), [], []
        for c, img in zip(tl["callouts"], self.label_imgs):
            if c.get("dropped"): continue
            t0, t1 = c["t0"], c["t1"]
            times = [min(t1, t0 + .45), (t0 + t1) / 2, t1]
            if c["offset"]:
                c["placed"] = "storyboard"
            else:
                more = [tuple(o) for o in FXM.config()["ingredient"]["offsets"]] if c.get("soft") else []          # (an ingredient's name has no dot to keep near: it may sit farther out)
                for off in list(self.st["label_offsets"]) + more:
                    boxes = [(t, self._label_box(c, img, t, off)) for t in times]
                    if not all(_inside(b, zone) for _, b in boxes): continue
                    if any(s0 <= t <= s1 and _overlap(b, sb) for t, b in boxes for s0, s1, sb in static): continue
                    if any(p["t0"] <= t <= p["t1"] and _overlap(b, self._label_box(p, pi, t, p["offset"])) for t, b in boxes for p, pi in placed): continue
                    c["offset"], c["placed"] = list(off), "auto"
                    break
                else:
                    if c.get("soft"):
                        c["dropped"] = True
                        tl["fx"]["dropped"].append({"scene": c["scene"], "type": "ingredient", "t0": t0, "why": "no_place"})
                        continue
                    E.append(f"callout «{c['label']}» at {t0} s: no place for its label inside the {'safe zone' if tl['safe_zone'] else 'frame'} clear of the other texts")
                    continue
            placed.append((c, img))
        # a spotlight's label sits under the item, or over it, wherever it stays clear (fixed on screen)
        for sp, img in zip(self.spots, self.spot_imgs):
            S = self.L["spotlight"]
            x, y = self.scam(sp["scene"]).to_screen(sp["t1"], *sp["point"])
            w, h = self._label_size(img, big=True)
            for dy in (S["gap"], -S["gap"]):
                lx = clamp(x, zone[0] + w / 2 + 4, zone[2] - w / 2 - 4)
                b = (lx - w / 2, y + dy - h / 2, lx + w / 2, y + dy + h / 2)
                if not _inside(b, zone): continue
                if any(s0 <= sp["t1"] and sp["t0"] <= s1 and _overlap(b, sb) for s0, s1, sb in static): continue
                sp["place"] = [round(lx, 1), round(y + dy, 1)]
                break
            else:
                E.append(f"spotlight «{sp['label']}» at {sp['t0']} s: no place for its label inside the safe zone clear of the title")
        if E: raise StoryboardError(E)

    # ---------- the frame ----------
    def render(self, c, t):
        shaken = self.v2 and self._shake(c, t)
        tl, L, pal = self.tl, self.L, self.pal
        e = tl["end"]
        X0 = e["t0"]
        end = prog(t, X0, X0 + e["fade"])          # crossfade from the photo to the end-card background
        blur_bg = e.get("background", "blur") == "blur"
        if (end < 1 or not blur_bg) and not self.probing:
            if self.v2: self.draw_photo_layer(c, t, end, blur_bg)
            else:
                draw_photo(c, t, self.cam, pal["shade"], L["gradients"])
                if tl["steam"]:
                    cx, cy = self.cam.to_screen(t, *tl["steam"]["point"])
                    z = self.cam.at(t)[0]
                    draw_steam_k = prog(t, tl["steam"]["t0"], tl["steam"]["t1"]) * ((1 - end) if blur_bg else 1)
                    gfx.draw_steam(c, cx, cy, t, .9 * z / 1.4, draw_steam_k, pal["steam"])
        if end > 0 and not self.probing:
            if blur_bg:
                p = skia.Paint(); p.setAlphaf(end)
                c.drawImage(self.end_cam.photo.blur, 0, 0, SAMP, p)
                c.drawPaint(P(C(pal["tint"], pal.get("tint_alpha", .45) * end)))
                c.drawImage(pattern(pal["pattern"], self.kind["pattern"]), -100, -200 - (t * 14) % 180, SAMP, p)
                draw_particle_kind(self.kind["particles"], c, t, pal["particle"], end)
            else:
                c.drawPaint(P(C(pal["shade"], .3 * end)))
                draw_particle_kind(self.kind["particles"], c, t, pal["particle"], .7 * end)

        # hook: the words pop in one by one, the line under them wipes in, then both leave upwards
        hk = tl["hook"]
        if t < hk["gate"]:
            hs = hk.get("style")
            if hs == "kinetic": self.draw_kinetic(c, t)
            elif hs in ("stamp", "calligraphy"): self.draw_hook_one(c, t)
            elif hs == "phrase": self.draw_hook_phrase(c, t)
            else:
                h = L["hook"]
                out = eic(prog(t, *hk["exit"]))
                gap = h["gap"]
                inner = [ink_width(im) for im in self.word_imgs]
                right = 540 + (sum(inner) + gap * (len(inner) - 1)) / 2      # lay the words out right-to-left
                for i, im in enumerate(self.word_imgs):
                    x = right - inner[i] / 2; right -= inner[i] + gap
                    p0 = hk["pops"][i]
                    s = eob(prog(t, p0, p0 + hk["pop_len"]), 2.4)
                    draw_img(c, im, x, h["words_y"] - out * h["rise"], s, 1 - out, what="hook")
                if self.sub_img:
                    draw_wipe(c, self.sub_img, 540, h["sub_y"] - out * h["rise"], prog(t, *hk["sub_t"]), 1 - out, what="hook line")

        hide = self._hide_overlays(t) if self.v2 else 0
        ti = tl["title"]
        if ti:
            ta = 1 - prog(t, *ti["out"])
            if hide: ta *= 1 - hide
            if ti["gate"][0] < t < ti["gate"][1]:
                ts = ti.get("style", "wipe")
                if ts == "stamp": draw_stamp(c, self.title_img, 540, L["title"]["y"], prog(t, ti["t0"], ti["t0"] + .16), ta, -3, pal["gold"], pal["cream"], pad=26, what="title")
                elif ts == "script": draw_soft_reveal(c, self.title_img, 540, L["title"]["y"], prog(t, ti["t0"], ti["t0"] + .9), ta, what="title")
                else: draw_wipe(c, self.title_img, 540, L["title"]["y"], prog(t, ti["t0"], ti["t1"]), ta, what="title")
        for ph in self.fx_phrases:
            if ph["t0"] <= t < ph["t1"] + .3:
                from . import fx as FXM
                FXM.draw_phrase(c, ph["img"], 540, L["title"]["y"], prog(t, ph["t0"], ph["t0"] + ph["len"]), 1 - prog(t, ph["t1"], ph["t1"] + .3), what="phrase")
        if t < tl["callout_gate"]:
            if self.bars: self.draw_bars(c, t)
            else: self.draw_callouts(c, t)
            if self.spots: self.draw_spot_labels(c, t)
        if self.v2:
            self.draw_split_labels(c, t)
            self.draw_lists(c, t)
            self.draw_prices(c, t)
            self.draw_ribbons(c, t)

        wm = tl["watermark"]
        if wm:
            k = prog(t, wm["t0"], wm["t1"]) * (1 - prog(t, *wm["out"]))
            if hide: k *= 1 - hide
            if k > 0:
                y = L["watermark"]["y"]
                draw_img(c, self.wm_img, 540 - 18, y, 1, .9 * k, what="watermark")
                if self.logo:
                    lp = skia.Paint(AntiAlias=True); lp.setAlphaf(.95 * k)
                    c.drawImage(self.logo_small, 540 + self.wm_img.width() / 2 - 12, y - 4 - 22, SAMP, lp)
                else:
                    draw_mini_emblem(self.kind["emblem"], c, 540 + self.wm_img.width() / 2 + 2, y - 4, 1.25, .95 * k, pal["gold"])

        if t >= e["show"]:
            self.draw_end_card(c, t)

        if t < .2:
            c.drawPaint(P(C('#000000', 1 - t / .2)))
        if shaken: c.restore()

    def _hide_overlays(self, t):
        """A list has its own heading on its own background: the title and the watermark step aside while it is on."""
        k = 0
        for l in self.tl.get("lists", []):
            k = max(k, prog(t, l["t0"] - .25, l["t0"]) * (1 - prog(t, l["t1"] - .25, l["t1"])))
        return k

    def _shake(self, c, t):
        """A stamp's thud: the whole frame jolts for three frames."""
        for ts in self.tl.get("shakes", []):
            if ts <= t < ts + .1:
                k = 1 - (t - ts) / .1
                c.save(); c.translate(11 * k * math.sin(t * 157), 9 * k * math.cos(t * 131))
                return True
        return False

    # ---------- version 2: the shots and the transitions between them ----------
    def shot_at(self, t):
        for sh in reversed(self.shots):
            if t >= sh["t0"]: return sh
        return self.shots[0]

    def scene_in(self, sh, t):
        sc = self.tl["scenes"]
        cur = sh["scenes"][0]
        for i in sh["scenes"]:
            if t >= sc[i]["start"]: cur = i
        return cur

    def draw_photo_layer(self, c, t, end, blur_bg):
        tl, pal = self.tl, self.pal
        tr = next((x for x in tl["transitions"] if x["type"] in BLENDS and x["w"][0] <= t < x["w"][1]), None)
        if tr is None: self.draw_shot(c, t, self.shot_at(t), end, blur_bg)
        else:
            A, B = self.shots[tr["from"]], self.shots[tr["to"]]
            p = prog(t, *tr["w"])
            ty = tr["type"]
            if ty == "dip":
                self.draw_shot(c, t, A if t < tr["t"] else B, end, blur_bg)
            elif ty == "leak":
                self.draw_shot(c, t, A, end, blur_bg)
                c.saveLayerAlpha(None, int(255 * eio(p)))
                self.draw_shot(c, t, B, end, blur_bg)
                c.restore()
            elif ty == "arch":
                self.draw_shot(c, t, A, end, blur_bg)
                w = lerp(80, 2700, eio(p)); base = 1500 + w * .4
                path = arch_path(540 - w / 2, base - w * 1.25, 540 + w / 2, H + 400)
                c.save(); c.clipPath(path, skia.ClipOp.kIntersect, True)
                self.draw_shot(c, t, B, end, blur_bg)
                c.restore()
                c.drawPath(path, P(C(self.card_accent_hex if False else pal["gold"], .9 * (1 - p)), stroke=8))
            elif ty == "push":
                e2 = eio(p)
                c.save(); c.clipRect(skia.Rect.MakeLTRB(W * e2, 0, W, H)); c.translate(W * e2, 0)
                self.draw_shot(c, t, A, end, blur_bg); c.restore()
                c.save(); c.clipRect(skia.Rect.MakeLTRB(0, 0, W * e2, H)); c.translate(-W * (1 - e2), 0)
                self.draw_shot(c, t, B, end, blur_bg); c.restore()
                c.drawLine(W * e2, 0, W * e2, H, P(C(pal["gold"], .9), stroke=6))
            elif ty == "zoom":
                first = p < .5
                q = p * 2 if first else (p - .5) * 2
                s = 1 + .8 * eic(q) if first else 1.35 - .35 * eoc(q)
                sig = 16 * q if first else 16 * (1 - q)
                bp = skia.Paint(); bp.setImageFilter(skia.ImageFilters.Blur(max(.1, sig), max(.1, sig)))
                c.saveLayer(None, bp)
                c.translate(W / 2, H / 2); c.scale(s, s); c.translate(-W / 2, -H / 2)
                self.draw_shot(c, t, A if first else B, end, blur_bg)
                c.restore()
        draw_gradients(c, pal["shade"], self.L["gradients"])
        for x in tl["transitions"]:
            if x["type"] == "dip" and x["w"][0] <= t < x["w"][1]:
                c.drawPaint(P(C(pal["shade"], 1 - abs(2 * prog(t, *x["w"]) - 1))))
            if x["type"] == "leak" and x["w"][0] - .15 <= t < x["w"][1] + .15:
                draw_leak(c, prog(t, x["w"][0] - .15, x["w"][1] + .15), pal.get("leak", pal["gold"]))
        for f in tl.get("flashes", []):
            if f["t"] <= t < f["t"] + f["len"]:
                c.drawPaint(P(C(pal.get("flash", "#FFFFFF"), (.7 if f.get("cut") else .55) * (1 - (t - f["t"]) / f["len"]))))

    def draw_shot(self, c, t, sh, end, blur_bg):
        """One shot at t: its scene's photo under its camera (or the split panels, or the list's blurred photo)."""
        tl, pal = self.tl, self.pal
        i = self.scene_in(sh, t)
        b = tl["scenes"][i]["block"]
        if b == "split": return self.draw_split(c, t, i)
        if b == "list": return self.draw_list_bg(c, t, i)
        cam = sh["cam"]
        blur = next((x for x in tl.get("blurs", []) if x["scene"] == i), None)
        sig = 0
        if blur and t < blur["sharp"] + blur["len"]:
            sig = self.st["defaults"]["focus"]["blur"] * (1 - eoc(prog(t, blur["sharp"], blur["sharp"] + blur["len"])))
        if sig > .3:
            bp = skia.Paint(); bp.setImageFilter(skia.ImageFilters.Blur(sig, sig))
            c.saveLayer(None, bp)
        fxs = self.fx_by_scene.get(i)
        if fxs: fxs.draw_photo(c, t, cam)
        else: draw_photo(c, t, cam, pal["shade"], None)
        if sig > .3: c.restore()
        if self.vignette: draw_vignette(c, self.vignette)
        if fxs: fxs.draw_over(c, t, cam)
        if tl["steam"]:
            cx, cy = cam.to_screen(t, *tl["steam"]["point"])
            z = cam.at(t)[0]
            gfx.draw_steam(c, cx, cy, t, .9 * z / 1.4, prog(t, tl["steam"]["t0"], tl["steam"]["t1"]) * ((1 - end) if blur_bg else 1), pal["steam"])
        if self.spots: self.draw_spot_dark(c, t, sh)
        if b == "price":
            p = next(x for x in tl["prices"] if x["scene"] == i)
            c.drawPaint(P(C(pal["shade"], .55 * prog(t, p["t0"], p["t0"] + .4) * (1 - prog(t, *p["out"])))))

    def draw_split(self, c, t, i):
        sp = next(x for x in self.tl["splits"] if x["scene"] == i)
        c.drawPaint(P(C(self.pal["shade"])))
        n = len(sp["panels"])
        for k, p in enumerate(sp["panels"]):
            q = eoc(prog(t, p["in"], p["in"] + sp["slide"]))
            if q <= 0: continue
            dx = (1 - q) * W * (1 if k % 2 else -1)
            x0, y0, x1, y1 = p["rect"]
            c.save(); c.translate(dx, 0)
            draw_photo_in(c, t, p["_cam"], (x0, y0 + (3 if k else 0), x1, y1 - (3 if k < n - 1 else 0)))
            c.restore()
        a = prog(t, sp["panels"][-1]["in"] + sp["slide"] * .6, sp["panels"][-1]["in"] + sp["slide"])
        for p in sp["panels"][1:]:
            y = p["rect"][1]
            c.drawLine(0, y, W * a, y, P(C(self.pal["gold"], .95), stroke=self.L["split"]["line"]))

    def draw_list_bg(self, c, t, i):
        l = next(x for x in self.tl["lists"] if x["scene"] == i)
        pal = self.pal
        s = 1 + .05 * prog(t, l["t0"], l["t1"])
        c.save(); c.translate(W / 2, H / 2); c.scale(s, s); c.translate(-W / 2, -H / 2)
        c.drawImage(self.photo.blur, 0, 0, SAMP, skia.Paint())
        c.restore()
        c.drawPaint(P(C(pal["tint"], pal.get("tint_alpha", .45) + .1)))
        pp = skia.Paint(); pp.setAlphaf(1.0)
        c.drawImage(pattern(pal["pattern"], self.kind["pattern"]), -100, -200 - (t * 14) % 180, SAMP, pp)
        draw_particle_kind(self.kind["particles"], c, t, pal["particle"], .6)

    # ---------- the hook ----------
    def draw_kinetic(self, c, t):
        """One big word per beat, each replacing the last (it grows and fades), alternating tilt; then the line."""
        hk, K = self.tl["hook"], self.L["kinetic"]
        out = eic(prog(t, *hk["exit"]))
        times = hk["pops"]
        for i, im in enumerate(self.word_imgs):
            t0 = times[i]
            if t < t0: break
            p = prog(t, t0, t0 + hk["pop_len"])
            s, a = eob(p, 2.2), 1 - out
            if i + 1 < len(times) and t >= times[i + 1]:
                q = prog(t, times[i + 1], times[i + 1] + hk["out_len"])
                if q >= 1: continue
                s *= 1 + .3 * q; a *= 1 - q
            rot = (hk["tilt"] if i % 2 == 0 else -hk["tilt"]) * (1 - eoc(p))
            draw_img(c, im, 540, K["y"] - out * K["rise"], s, a, rot, what="hook")
        if self.sub_img:
            draw_wipe(c, self.sub_img, 540, K["sub_y"] - out * K["rise"], prog(t, *hk["sub_t"]), 1 - out, what="hook line")

    def draw_hook_one(self, c, t):
        """The hook's words as one stamp that slams down, or as one line of calligraphy flowing in; then the line."""
        hk, pal = self.tl["hook"], self.pal
        K = self.L["stamp" if hk["style"] == "stamp" else "script"]
        out = eic(prog(t, *hk["exit"]))
        y = K["y"] - out * K["rise"]
        if hk["pops"]:
            if hk["style"] == "stamp":
                t0 = hk["pops"][0]
                draw_stamp(c, self.word_imgs[0], 540, y, prog(t, t0, t0 + self.st["defaults"]["stamp"]["land"]), 1 - out, hk["rot"], pal["gold"], pal["cream"], what="hook")
            else:
                draw_soft_reveal(c, self.word_imgs[0], 540, y, prog(t, *hk["reveal"]), 1 - out, what="hook")
        if self.sub_img:
            draw_wipe(c, self.sub_img, 540, K["sub_y"] - out * K["rise"], prog(t, *hk["sub_t"]), 1 - out, what="hook line")

    def draw_hook_phrase(self, c, t):
        """The hook's words as one phrase that eases in (grows from a little smaller with a small bounce, clears out of a blur); then the line the same way."""
        from . import fx as FXM
        hk, K = self.tl["hook"], self.L["phrase"]
        out = eic(prog(t, *hk["exit"]))
        if hk["pops"]:
            FXM.draw_phrase(c, self.word_imgs[0], 540, K["y"] - out * K["rise"], prog(t, *hk["reveal"]), 1 - out, what="hook")
        if self.sub_img:
            FXM.draw_phrase(c, self.sub_img, 540, K["sub_y"] - out * K["rise"], prog(t, *hk["sub_t"]), 1 - out, what="hook line")

    # ---------- labels ----------
    def draw_ingredient(self, c, t, co, img):
        """An ingredient's name beside the dish with no dot: it slides out from the dish to its place (or just fades in), stays, and fades out."""
        t0, t1 = co["t0"], co["t1"]
        if not (t0 <= t <= t1 + .3): return
        a = prog(t, t0, t0 + .3) * (1 - prog(t, t1, t1 + .3))
        if a <= 0: return
        x, y = self.scam(co["scene"]).to_screen(t, *co["point"])
        ox, oy = co["offset"]
        k = .45 + .55 * eoc(prog(t, t0, t0 + .45)) if co["how"] == "slide" else 1.0
        self._pill(c, img, x + ox * k, y + oy * k, img.width() - 10, self.L["callout"]["pill_h"], 1.0, a, f"label {co['label']}")

    def draw_callouts(self, c, t):
        gold, ring_c, dark = self.pal["gold"], self.pal["ring"], self.pal["dark"]
        ph = self.L["callout"]["pill_h"]
        for co, img in zip(self.tl["callouts"], self.label_imgs):
            if co.get("dropped"): continue
            if co.get("how"): self.draw_ingredient(c, t, co, img); continue
            t0, t1 = co["t0"], co["t1"]
            if not (t0 <= t <= t1 + .3): continue
            a = prog(t, t0, t0 + .25) * (1 - prog(t, t1, t1 + .25))
            if a <= 0: continue
            x, y = self.scam(co["scene"]).to_screen(t, *co["point"])
            g = eoc(prog(t, t0, t0 + .35))
            ox, oy = co["offset"]
            lx, ly = x + ox * g, y + oy * g
            ring = (t - t0) * 1.4 % 1.0
            c.drawCircle(x, y, 12 + ring * 26, P(C(gold, a * (1 - ring) * .8), stroke=4))
            c.drawCircle(x, y, 11, P(C(gold, a)))
            c.drawCircle(x, y, 11, P(C(ring_c, a * .8), stroke=3))
            c.drawLine(x, y, lx, ly, P(C(gold, a), stroke=4))
            pw = img.width() - 10
            ps = eob(prog(t, t0 + .1, t0 + .45), 2.0)
            if ps <= 0: continue
            self._pill(c, img, lx, ly, pw, ph, ps, a, f"label {co['label']}")

    def _pill(self, c, img, lx, ly, pw, ph, ps, a, what, stroke=3):
        gold, dark = self.pal["gold"], self.pal["dark"]
        c.save(); c.translate(lx, ly); c.scale(ps, ps)
        r = skia.Rect.MakeLTRB(-pw / 2, -ph / 2, pw / 2, ph / 2)
        c.drawRoundRect(r.makeOffset(0, 6), ph / 2, ph / 2, P(C('#000000', .45 * a), blur=10))
        c.drawRoundRect(r, ph / 2, ph / 2, P(C(dark, .92 * a)))
        c.drawRoundRect(r, ph / 2, ph / 2, P(C(gold, a), stroke=stroke))
        c.restore()
        if ps >= .5: record(what, (lx - pw / 2 * ps, ly - ph / 2 * ps, lx + pw / 2 * ps, ly + ph / 2 * ps), a)
        draw_img(c, img, lx, ly + 2, ps, a, what=what)

    def _bar(self, c, img, lx, ly, w, h, grow, a, what):
        """A colour bar that grows from its right edge (the reading direction) with its label riding in on it."""
        B, gold, dark = self.L["bar"], self.pal["gold"], self.pal["dark"]
        right = lx + w / 2
        rect = skia.Rect.MakeLTRB(lx - w / 2, ly - h / 2, right, ly + h / 2)
        c.save()
        c.clipRect(skia.Rect.MakeLTRB(right - w * grow - 2, ly - h / 2 - 30, right + 30, ly + h / 2 + 30))
        c.drawRect(rect.makeOffset(0, 6), P(C('#000000', .4 * a), blur=10))
        c.drawRect(rect, P(C(gold, a)))
        c.drawRect(skia.Rect.MakeLTRB(right - B["tab"], ly - h / 2, right, ly + h / 2), P(C(dark, .85 * a)))
        draw_img(c, img, lx - B["tab"] / 2, ly + 2, 1, a, what=what)
        c.restore()

    def draw_bars(self, c, t):
        gold, dark = self.pal["gold"], self.pal["dark"]
        D = self.st["defaults"]["bar"]
        for co, img in zip(self.tl["callouts"], self.label_imgs):
            t0, t1 = co["t0"], co["t1"]
            if not (t0 <= t <= t1 + .3): continue
            a = prog(t, t0, t0 + .2) * (1 - prog(t, t1, t1 + D["out"]))
            if a <= 0: continue
            x, y = self.scam(co["scene"]).to_screen(t, *co["point"])
            g = eoc(prog(t, t0, t0 + .3))
            ox, oy = co["offset"]
            lx, ly = x + ox * g, y + oy * g
            c.drawLine(x, y, lx, ly, P(C(gold, a), stroke=3))
            c.drawCircle(x, y, 10, P(C(gold, a)))
            c.drawCircle(x, y, 10, P(C(dark, a * .8), stroke=3))
            grow = eoc(prog(t, t0 + .1, t0 + .1 + D["grow"]))
            if grow <= 0: continue
            w, h = self._label_size(img)
            self._bar(c, img, lx, ly, w, h, grow, a, f"label {co['label']}")

    def draw_spot_dark(self, c, t, sh=None):
        """The dish darkened around the spotlit item, and a thin ring drawn round it."""
        S, shade, gold = self.L["spotlight"], self.pal["shade"], self.pal["gold"]
        for sp in self.spots:
            if sh is not None and sp["scene"] not in sh["scenes"]: continue
            k = eoc(prog(t, *sp["dark"])) * (1 - prog(t, *sp["out"]))
            if k <= 0: continue
            x, y = self.scam(sp["scene"]).to_screen(t, *sp["point"])
            r0, r1 = S["r0"], S["r1"]
            g = skia.GradientShader.MakeRadial((x, y), r1, [C(shade, 0), C(shade, 0), C(shade, S["dark"] * k)], [0, r0 / r1, 1])
            c.drawPaint(P(shader=g))
            rp = eio(prog(t, sp["dark"][0] + .1, sp["dark"][1] + .25))
            if rp > 0:
                oval = skia.Rect.MakeLTRB(x - r0 - 8, y - r0 - 8, x + r0 + 8, y + r0 + 8)
                c.drawArc(oval, -90, 360 * rp, False, P(C(gold, .8 * k), stroke=S["ring"]))

    def draw_spot_labels(self, c, t):
        for sp, img in zip(self.spots, self.spot_imgs):
            a = prog(t, sp["t0"], sp["t0"] + .25) * (1 - prog(t, sp["t1"], sp["t1"] + .25))
            if a <= 0: continue
            lx, ly = sp["place"]
            w, h = self._label_size(img, big=True)
            what = f"spotlight label {sp['label']}"
            if self.bars:
                grow = eoc(prog(t, sp["t0"], sp["t0"] + .4))
                if grow > 0: self._bar(c, img, lx, ly, w, h, grow, a, what)
                continue
            ps = eob(prog(t, sp["t0"], sp["t0"] + .4), 2.0)
            if ps <= 0: continue
            self._pill(c, img, lx, ly + 1, w, h, ps, a, what, stroke=4)

    # ---------- the step-B scenes' texts ----------
    def draw_split_labels(self, c, t):
        for sp in self.tl.get("splits", []):
            for p in sp["panels"]:
                img = p["_img"]
                if img is None: continue
                a = prog(t, p["label_t"], p["label_t"] + .25) * (1 - prog(t, sp["out"], sp["t1"]))
                if a <= 0: continue
                ly = p["label_y"]
                w, h = self._label_size(img)
                if self.bars:
                    self._bar(c, img, 540, ly, w, h, eoc(prog(t, p["label_t"], p["label_t"] + .35)), a, f"split label {p['label']}")
                else:
                    ps = eob(prog(t, p["label_t"], p["label_t"] + .35), 2.0)
                    if ps > 0: self._pill(c, img, 540, ly, w, h, ps, a, f"split label {p['label']}")

    def draw_lists(self, c, t):
        LL, accent = self.L["list"], self.card_accent_hex
        for l in self.tl.get("lists", []):
            if not (l["t0"] <= t < l["t1"] + .05): continue
            a = 1 - prog(t, *l["out"])
            if l["_title_img"]: draw_wipe(c, l["_title_img"], 540, LL["title_y"], prog(t, l["t_title"], l["t_title"] + l["wipe"]), a, what="list heading")
            for k, (img, t0) in enumerate(zip(l["_imgs"], l["t_lines"])):
                p = prog(t, t0, t0 + l["wipe"])
                if p <= 0: continue
                y = LL["y"] + k * LL["gap"]
                x = 540 - 22
                draw_wipe(c, img, x, y, p, a, what=f"list line {k + 1}")
                bx = x + ink_width(img) / 2 + 34
                s = eob(p, 2.2) * LL["bullet"]
                c.save(); c.translate(bx, y + 2); c.rotate(45)
                c.drawRect(skia.Rect.MakeLTRB(-s, -s, s, s), P(C(accent, a))); c.restore()

    def draw_prices(self, c, t):
        LP, pal = self.L["price"], self.pal
        for p in self.tl.get("prices", []):
            if not (p["t0"] <= t < p["t1"] + .05): continue
            a = 1 - prog(t, *p["out"])
            if p["_label_img"]: draw_wipe(c, p["_label_img"], 540, LP["label_y"], prog(t, p["t0"] + .35, p["t0"] + .8), a, what="price label")
            bw, bh, br = LP["badge"]
            bs = eob(prog(t, p["t_badge"], p["t_badge"] + .45), 2.0)
            if bs > 0:
                c.save(); c.translate(540, LP["y"]); c.scale(bs, bs)
                r = skia.Rect.MakeLTRB(-bw, -bh, bw, bh)
                c.drawRoundRect(r.makeOffset(0, 14), br, br, P(C('#000000', .45 * a), blur=22))
                g = skia.GradientShader.MakeLinear([(0, -bh), (0, bh)], [C(pal["button_top"], a), C(pal["button_bottom"], a)])
                c.drawRoundRect(r, br, br, P(shader=g))
                c.drawRoundRect(r.makeInset(14, 14), br - 10, br - 10, P(C(pal["cream"], .85 * a), stroke=3))
                c.restore()
                if bs >= .5: record("price badge", (540 - bw * bs, LP["y"] - bh * bs, 540 + bw * bs, LP["y"] + bh * bs), a)
            if p["style"] == "slam":
                draw_img(c, p["_img"], 540, LP["digits_y"], 1.9 - .9 * eoc(prog(t, p["t_digits"], p["t_digits"] + .16)) if t >= p["t_digits"] else 0,
                         a * min(1.0, prog(t, p["t_digits"], p["t_digits"] + .05)), what="price")
            else:
                draw_drop(c, p["_img"], p["price"], p["_spans"], 540, LP["digits_y"], t, p["t_digits"], p["every"], a, what="price")
            if p["_unit_img"]: draw_wipe(c, p["_unit_img"], 540, LP["unit_y"], prog(t, p["t_unit"], p["t_unit"] + .4), a, what="price unit")

    def draw_ribbons(self, c, t):
        R, pal = self.L["ribbon"], self.pal
        for r in self.tl.get("ribbons", []):
            if not (r["t0"] <= t < r["t1"] + .3): continue
            draw_ribbon(c, r["_img"], R["x"], R["y"], R["angle"], prog(t, r["t0"], r["t0"] + .45), 1 - prog(t, r["t1"], r["t1"] + .3), pal["gold"], pal["cream"])

    # ---------- the end card: its layout's elements, in order, each with its position and entrance ----------
    def draw_end_card(self, c, t):
        for el in self.tl["end"]["elements"]:
            getattr(self, "_ec_" + el["id"])(c, t, el["enter"])
        if self.info_imgs: self._ec_info(c, t)

    def _ec_panel(self, c, t, enter):
        e, pal = self.tl["end"], self.pal
        x0, y0, x1, y1, rad = self.EC["panel"]
        p = prog(t, *e["panel"])
        if p <= 0: return
        dy = (1 - eoc(p)) * 90 if enter == "rise" else 0
        r = skia.Rect.MakeLTRB(x0, y0 + dy, x1, y1 + dy)
        c.drawRoundRect(r.makeOffset(0, 12), rad, rad, P(C('#000000', .45 * p), blur=24))
        c.drawRoundRect(r, rad, rad, P(C(pal.get("panel", pal["deep"]), pal.get("panel_alpha", .88) * p)))
        c.save(); c.clipRRect(skia.RRect.MakeRectXY(r, rad, rad), True)
        pp = skia.Paint(); pp.setAlphaf(p)
        c.drawImage(pattern(pal["pattern"], self.kind["pattern"]), -100, -200 - (t * 14) % 180, SAMP, pp)
        c.restore()
        c.drawRoundRect(r, rad, rad, P(C(self.card_accent_hex, .9 * p), stroke=3))

    def _ec_arch(self, c, t, enter):
        """The dish in a doorway arch: the arch opens from its sill, the photo under the end card's camera inside it."""
        e = self.tl["end"]
        x0, top, x1, bottom = self.EC["arch"]
        p = prog(t, *e["arch"])
        if p <= 0 or self.probing: return
        q = eoc(p)
        cx, w = (x0 + x1) / 2, (x1 - x0) * lerp(.55, 1, q)
        h = (bottom - top) * lerp(.55, 1, q)
        path = arch_path(cx - w / 2, bottom - h, cx + w / 2, bottom)
        c.drawPath(path.makeOffset(0, 14) if hasattr(path, "makeOffset") else path, P(C('#000000', .5 * p), blur=26))
        c.save(); c.clipPath(path, skia.ClipOp.kIntersect, True)
        lp = skia.Paint(); lp.setAlphaf(min(1.0, p * 2))
        c.saveLayer(None, lp)
        draw_photo(c, t, self.end_cam, self.pal["shade"], None)
        c.restore(); c.restore()
        c.drawPath(path, P(C(self.card_accent_hex, p), stroke=7))
        inner = arch_path(cx - w / 2 + 16, bottom - h + 16, cx + w / 2 - 16, bottom - 16)
        c.drawPath(inner, P(C(self.pal["cream"], .55 * p), stroke=2))

    def _ec_house(self, c, t, enter):
        """The emblem's spot: the shop's logo (with the sheen) when it has one, else the pack's line drawing."""
        e, pal = self.tl["end"], self.pal
        hy, hs = self.EC["house"]
        if self.logo:
            ls = eob(prog(t, e["house"], e["house"] + .5), 2.0)
            if ls > 0:
                c.saveLayer(None, None)
                lp = skia.Paint(AntiAlias=True); lp.setAlphaf(prog(t, e["house"], e["house"] + .3))
                c.save(); c.translate(540, hy); c.scale(ls, ls)
                c.drawImage(self.logo, -self.logo.width() / 2, -self.logo.height() / 2, SAMP, lp)
                c.restore()
                self._sheen(c, t, hy - self.logo.height() / 2 - 40, hy + self.logo.height() / 2 + 40)
                c.restore()
                if ls >= .5: record("logo", (540 - self.logo.width() / 2 * ls, hy - self.logo.height() / 2 * ls, 540 + self.logo.width() / 2 * ls, hy + self.logo.height() / 2 * ls))
        else:
            draw_emblem(self.kind["emblem"], c, t, e["house"], 540, hy, hs, self.card_accent_hex)
            draw_emblem_fx(self.kind["emblem"], c, t, 540, hy, hs, prog(t, *e["house_steam"]), pal)

    def _ec_name(self, c, t, enter):
        e, ny = self.tl["end"], self.EC["name"][0]
        ns = eob(prog(t, *e["name"]), 2.2)
        if ns > 0:
            c.saveLayer(None, None)
            draw_img(c, self.name_img, 540, ny, ns, what="shop name")
            self._sheen(c, t, ny - 175, ny + 185)
            c.restore()

    def _ec_divider(self, c, t, enter):
        op = eoc(prog(t, *self.tl["end"]["divider"]))
        if op > 0:
            gold, y = self.card_accent_hex, self.EC["divider"]
            c.drawLine(540 - 60 - 230 * op, y, 540 - 30, y, P(C(gold, .9), stroke=5))
            c.drawLine(540 + 30, y, 540 + 60 + 230 * op, y, P(C(gold, .9), stroke=5))
            c.save(); c.translate(540, y); c.rotate(45); c.scale(op, op)
            c.drawRect(skia.Rect.MakeLTRB(-11, -11, 11, 11), P(C(gold))); c.restore()

    def _ec_summary(self, c, t, enter):
        if self.summary_img:
            draw_wipe(c, self.summary_img, 540, self.EC["summary"][0], prog(t, *self.tl["end"]["summary"]), what="end-card line")

    def _ec_phone(self, c, t, enter):
        if not self.phone_img: return
        e, pal, gold = self.tl["end"], self.pal, self.card_accent_hex
        py, _, pwh, phh = self.EC["phone"]
        pp = eob(prog(t, *e["phone"]), 2.0)
        if pp > 0:
            c.save(); c.translate(540, py); c.scale(pp, pp)
            r = skia.Rect.MakeLTRB(-pwh, -phh, pwh, phh)
            c.drawRoundRect(r.makeOffset(0, 8), phh, phh, P(C('#000000', .35), blur=14))
            c.drawRoundRect(r, phh, phh, P(C(pal.get("card_pill", pal["deep"]), .8)))
            c.drawRoundRect(r, phh, phh, P(C(gold), stroke=4))
            c.restore()
            if pp >= .5: record("phone pill", (540 - pwh * pp, py - phh * pp, 540 + pwh * pp, py + phh * pp))
            if enter == "drop":
                # the hero number: its digits drop in one by one once the pill is there; the call icon in a pulsing badge
                draw_drop(c, self.phone_img, self.info[id(self.phone_img)][0], self.phone_spans, 540, py - 3, t,
                          e["phone"][1] - .15, .07, what="phone")
                cy, cr = self.EC["call"]
                pulse = 1 + .1 * max(0, math.sin((t - e["phone"][1]) * 5.5)) * prog(t, e["phone"][1], e["phone"][1] + .3)
                ring = (t - e["phone"][0]) * 1.2 % 1.0
                c.drawCircle(540, cy, cr * (1 + .6 * ring) * pp, P(C(gold, .7 * (1 - ring) * pp), stroke=4))
                c.drawCircle(540, cy, cr * pp * pulse, P(C(gold, pp)))
                draw_phone_icon(c, 540, cy, 1.2 * pp * pulse, 1, pal.get("card_pill", pal["deep"]))
            else:
                draw_img(c, self.phone_img, 540 - 34 * pp, py - 3, pp, what="phone")
                draw_phone_icon(c, 540 + (pwh - 80) * pp, py, 1.25 * pp, 1, gold)

    def _ec_loc1(self, c, t, enter):
        if not self.loc_imgs: return
        lp = prog(t, *self.tl["end"]["loc1"])
        if lp > 0:
            l1, y1 = self.loc_imgs[0], self.EC["loc1"][0]
            draw_wipe(c, l1, 540 - 24, y1, lp, what="location")
            draw_pin_icon(c, 540 - 24 + l1.width() / 2 + 14, y1 - 4, 1.0 * eob(lp, 2.2), 1, self.card_accent_hex, self.pal["dark"])

    def _ec_loc2(self, c, t, enter):
        if len(self.loc_imgs) > 1:
            draw_wipe(c, self.loc_imgs[1], 540, self.EC["loc2"][0], prog(t, *self.tl["end"]["loc2"]), what="location 2")

    def _ec_info(self, c, t):
        """Version 5: the owner's lines, as typed; the address with the same pin as a profile's address."""
        for x, img in zip(self.tl["end"]["info"], self.info_imgs):
            lp, y = prog(t, *x["t"]), self.EC["info"]["y"][x["row"]]
            if lp <= 0: continue
            pin = x["slot"] == "address"
            ph = x["slot"] == "phone"
            draw_wipe(c, img, 540 - 24 if (pin or ph) else 540, y, lp, what=f"the {x['slot']} line")
            if pin: draw_pin_icon(c, 540 - 24 + img.width() / 2 + 14, y - 4, 1.0 * eob(lp, 2.2), 1, self.card_accent_hex, self.pal["dark"])
            if ph: draw_phone_icon(c, 540 - 24 + img.width() / 2 + 20, y - 2, 0.85 * eob(lp, 2.2), 1, self.card_accent_hex)

    def _ec_button(self, c, t, enter):
        e, pal = self.tl["end"], self.pal
        by, _, bw, bh = self.EC["button"]
        bs = eob(prog(t, *e["button"]), 2.6)
        if bs > 0:
            pulse = 1 + .035 * math.sin((t - e["pulse"][0]) * 6.5) * prog(t, *e["pulse"])
            s = bs * pulse
            c.save(); c.translate(540, by); c.scale(s, s)
            c.drawRoundRect(skia.Rect.MakeLTRB(-(bw + 5), -(bh - 8), bw + 5, bh + 8), bh, bh, P(C('#000000', .35), blur=16))
            g = skia.GradientShader.MakeLinear([(0, -bh), (0, bh)], [C(pal["button_top"]), C(pal["button_bottom"])])
            c.drawRoundRect(skia.Rect.MakeLTRB(-bw, -bh, bw, bh), bh, bh, P(shader=g))
            c.restore()
            if s >= .5: record("button", (540 - bw * s, by - bh * s, 540 + bw * s, by + bh * s))
            draw_img(c, self.cta_img, 540, by - 4, s, what="button text")

    def _sheen(self, c, t, y0, y1):
        sp = prog(t, *self.tl["end"]["sheen"])
        if 0 < sp < 1:
            sx = lerp(-200, W + 200, eio(sp))
            band = skia.Path(); band.moveTo(sx - 60, y0); band.lineTo(sx + 40, y0); band.lineTo(sx - 60, y1); band.lineTo(sx - 160, y1); band.close()
            bp = P(C(self.pal["sheen"], .85), blur=12); bp.setBlendMode(skia.BlendMode.kSrcATop)
            c.drawPath(band, bp)

    # ---------- safe zone ----------
    def probe(self, step=0.1):
        """Every text, label, pill and button drawn at least half visible, sampled every `step` s (the photo is skipped).
        Returns (boxes, violations); a violation is a box outside the safe zone."""
        surf = skia.Surface(W, H)
        c = surf.getCanvas()
        n = int(self.tl["length"] / step)
        times = sorted(set([round(k * step, 3) for k in range(n + 1)] + [round(self.tl["length"] - 1 / self.tl["fps"], 3)]))
        boxes, bad = [], []
        self.probing = True
        try:
            for t in times:
                gfx.REC = []
                self.render(c, t)
                for what, b, a in gfx.REC:
                    boxes.append({"t": t, "what": what, "box": b, "alpha": a})
                    if not _inside(b, self.safe): bad.append({"t": t, "what": what, "box": b})
        finally:
            gfx.REC = None
            self.probing = False
        return boxes, bad
