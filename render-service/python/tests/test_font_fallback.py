# A letter a pack's font lacks comes from another font, so no slot shows an empty box: which fonts lack what; a text with nothing missing stays byte for byte what
# it was before the fallback existed (hashes made on the code before it, tests/snapshots/text-sprites.json); a word in two fonts still joins and reads right to
# left; numbers keep their order; every slot in every pack passes the engine's own checks with these letters.
#   cd render-service/python && <venv python> -m unittest tests.test_font_fallback
import hashlib
import json
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
import skia  # noqa: E402
from PIL import ImageFont  # noqa: E402
from storyboard import gfx  # noqa: E402
from storyboard.scene import Renderer  # noqa: E402
from storyboard.timeline import load_style  # noqa: E402
from studio.director import engine, text as T  # noqa: E402

from test_director import BARE, DirectorBase  # noqa: E402

TAJAWAL, LALEZAR, LEMONADA, AREF, CAIRO = "Tajawal-ExtraBold.ttf", "Lalezar-Regular.ttf", "Lemonada-Variable.ttf@Bold", "ArefRuqaa-Bold.ttf", "Cairo-Variable.ttf@ExtraBold"
PERSIAN = "۰۱۲۳۴۵۶۷۸۹"
CHAIN = ((LALEZAR, 1.0), (CAIRO, 1.0))
FILL = (255, 240, 220, 255)
PACKS = ("home", "grill", "sweets")
EVERY_SLOT = {"shop_name": "مطعم چوبي گرگور", "headline": "برگر چاي", "tagline": "پيتزا وژله وچاي گرم", "price": "۱۵۰۰۰ دينارچ", "offer": "خصم ۲۰٪ چاي", "cta": "اطلب چاي",
              "address": "شارع الگيارة ۱۴ قرب ژاله", "hours": "من ۱۰ الصبح الى ۱۲ الليل", "delivery": "توصيل پيك وگراج ۲۰۰۰", "phone": "07701234567"}


def pixels(img):
    return np.array(img.toarray(colorType=skia.kRGBA_8888_ColorType))


def ink_columns(img):
    return pixels(img)[:, :, 3].max(axis=0) > 40


class Coverage(unittest.TestCase):
    def test_which_fonts_lack_what(self):
        chars = "چگپژکی" + PERSIAN
        got = {f: "".join(c for c in chars if not gfx.has_glyph(f, c)) for f in (TAJAWAL, LALEZAR, LEMONADA, AREF, CAIRO)}
        self.assertEqual(got, {TAJAWAL: "چگژکی" + PERSIAN, LALEZAR: "", LEMONADA: "", AREF: "", CAIRO: ""})

    def test_the_character_map_agrees_with_what_is_really_drawn(self):
        for f in (TAJAWAL, LALEZAR, AREF):
            pf = ImageFont.truetype(os.path.join(gfx.FONT_DIR, f), 60)
            box = (pf.getmask("\U0010FFFF").getbbox(), bytes(pf.getmask("\U0010FFFF")))
            for c in "چگژپب" + PERSIAN:
                self.assertEqual((pf.getmask(c).getbbox(), bytes(pf.getmask(c))) != box, gfx.has_glyph(f, c), msg=(f, c))

    def test_each_digit_is_its_own_glyph_in_every_font_a_digit_can_come_from(self):
        for f in (LALEZAR, LEMONADA, AREF, CAIRO):
            fnt = gfx._font(f, 200)
            drawn = {(fnt.getmask(c).size, bytes(fnt.getmask(c))) for c in PERSIAN}
            self.assertEqual(len(drawn), 10, msg=f)

    def test_only_tajawal_needs_it_and_only_home_and_sweets_body_use_it(self):
        for pack in PACKS:
            fonts = load_style("food", {"pack": pack})["fonts"]
            for role, f in fonts.items():
                lacks = [c for c in "چگپژکی" + PERSIAN if not gfx.has_glyph(f, c)]
                self.assertEqual(bool(lacks), f == TAJAWAL, msg=(pack, role))
                self.assertEqual(f == TAJAWAL, pack in ("home", "sweets") and role == "body", msg=(pack, role))


class NothingMissing(unittest.TestCase):
    def test_a_text_with_no_missing_glyph_is_byte_identical_to_before_the_fallback(self):
        with open(os.path.join(HERE, "snapshots", "text-sprites.json"), encoding="utf-8") as f:
            snap = json.load(f)
        self.assertEqual(len(snap["sprites"]), 198)
        for x in snap["sprites"]:
            for fallback in ((), CHAIN):                                                 # with no chain, and with one that has nothing to do
                gfx._tc.clear()
                img = gfx.text_img(x["text"], x["font"], x["size"], tuple(snap["fill"]), x["shadow"], x["direction"], tuple(snap["shadow_rgb"]), fallback)
                a = img.toarray(colorType=skia.kRGBA_8888_ColorType)
                self.assertEqual((img.width(), img.height(), hashlib.sha256(a.tobytes()).hexdigest()), (x["w"], x["h"], x["sha256"]), msg=(x["text"], x["font"], x["size"], bool(fallback)))

    def test_it_takes_one_run_in_its_own_font(self):
        self.assertEqual(gfx.font_runs("غدانا اليوم 12", TAJAWAL, CHAIN), [("غدانا اليوم 12", TAJAWAL, 1.0)])

    def test_a_letter_no_font_has_stays_as_it_was(self):
        self.assertEqual(gfx.font_runs("بࢠ", TAJAWAL, CHAIN), [("بࢠ", TAJAWAL, 1.0)])
        self.assertFalse(gfx.can_draw("ࢠ"))
        self.assertTrue(gfx.can_draw("گ"))


class Mixed(unittest.TestCase):
    def setUp(self):
        gfx._tc.clear()

    def sprite(self, txt, size=120, font=TAJAWAL, chain=CHAIN, direction="rtl", shadow=0):
        return gfx.text_img(txt, font, size, FILL, shadow, direction, (25, 5, 3), chain)

    def test_only_the_missing_letters_change_font(self):
        self.assertEqual(gfx.font_runs("برگر", TAJAWAL, CHAIN), [("بر", TAJAWAL, 1.0), ("گ", LALEZAR, 1.0), ("ر", TAJAWAL, 1.0)])
        self.assertEqual(gfx.font_runs("چاي", TAJAWAL, CHAIN), [("چ", LALEZAR, 1.0), ("اي", TAJAWAL, 1.0)])

    def test_the_first_font_in_the_chain_with_the_letter_is_used(self):
        self.assertEqual(gfx.font_runs("گ", TAJAWAL, ((LEMONADA, .65), (CAIRO, 1.0)))[0][1:], (LEMONADA, .65))

    def test_a_number_stays_whole_in_one_font(self):
        self.assertEqual(gfx.font_runs("۱۲:۳۰", TAJAWAL, CHAIN), [("۱۲:۳۰", LALEZAR, 1.0)])
        self.assertEqual(gfx.font_runs("۲۰٪", TAJAWAL, CHAIN), [("۲۰٪", LALEZAR, 1.0)])          # its % sign reads with it
        self.assertEqual(gfx.font_runs("12۳", TAJAWAL, CHAIN), [("12۳", LALEZAR, 1.0)])         # one digit it lacks takes the whole number

    def test_a_mark_stays_on_its_letter(self):
        self.assertEqual(gfx.font_runs("گَب", TAJAWAL, CHAIN), [("گَ", LALEZAR, 1.0), ("ب", TAJAWAL, 1.0)])

    def test_no_box_where_the_font_lacks_the_letter(self):
        box = gfx.text_img("گ", TAJAWAL, 120, FILL, 0)
        real = self.sprite("گ")
        self.assertFalse(np.array_equal(pixels(box)[:, :, 3], pixels(real)[:, :, 3]) if box.width() == real.width() and box.height() == real.height() else False)

    def test_who_joins_whom(self):
        for a, b, want in (("ب", "چ", True), ("چ", "ا", True), ("گ", "ر", True), ("ا", "چ", False), ("ر", "گ", False), ("و", "چ", False), ("ژ", "ا", False), ("ء", "چ", False),
                           ("ب", " ", False), ("ب", "1", False)):
            self.assertEqual(gfx._joins(a, b), want, msg=(a, b))

    def test_a_word_in_two_fonts_joins_with_no_gap(self):
        for word in ("بچب", "سگم", "بگ", "لچم", "کيک"):                                       # every letter here connects to the next
            runs = gfx.font_runs(word, TAJAWAL, CHAIN)
            self.assertGreater(len(runs), 1, msg=word)
            cols = ink_columns(self.sprite(word))
            xs = np.nonzero(cols)[0]
            self.assertTrue(cols[xs[0]:xs[-1] + 1].all(), msg=(word, "a gap in the ink"))

    def test_the_joiner_is_what_connects_them(self):
        fnt = gfx._font(LALEZAR, 120)
        self.assertNotEqual(fnt.getlength("چ" + gfx.ZWJ, direction="rtl"), fnt.getlength("چ", direction="rtl"))
        self.assertEqual(gfx._placed([("ب", TAJAWAL, 1.0), ("چ", LALEZAR, 1.0)], 120, "rtl")[0][0][0], "ب" + gfx.ZWJ)
        self.assertEqual(gfx._placed([("ب", TAJAWAL, 1.0), ("چ", LALEZAR, 1.0)], 120, "rtl")[0][1][0], gfx.ZWJ + "چ")
        self.assertEqual(gfx._placed([("ا", TAJAWAL, 1.0), ("چ", LALEZAR, 1.0)], 120, "rtl")[0][1][0], "چ")   # alef never connects forward

    def test_reading_order_right_to_left_in_reverse_for_a_left_to_right_text(self):
        rtl = gfx._placed(gfx.font_runs("بچ سگ", TAJAWAL, CHAIN), 120, "rtl")[0]
        self.assertEqual([x[2] for x in rtl], sorted([x[2] for x in rtl], reverse=True))
        ltr = gfx._placed(gfx.font_runs("۱ a ۲", TAJAWAL, CHAIN), 120, "ltr")[0]
        self.assertEqual([x[2] for x in ltr], sorted(x[2] for x in ltr))

    def where(self, line, word, size, font, chain):
        """Where a word sits on a line's ink, matched column by column against the word drawn alone."""
        a = pixels(self.sprite(word, size, font, chain))[:, :, 3].astype(np.float64).sum(axis=0)
        a = a[np.nonzero(a)[0][0]:np.nonzero(a)[0][-1] + 1]
        b = pixels(line)[:, :, 3].astype(np.float64).sum(axis=0)
        best, at = -1, 0
        for x in range(0, len(b) - len(a)):
            w = b[x:x + len(a)]
            if w.std() == 0:
                continue
            c = float(np.corrcoef(a, w)[0, 1])
            if c > best:
                best, at = c, x
        return at, best

    def test_the_words_of_a_line_read_right_to_left_and_digits_left_to_right(self):
        for chain in (CHAIN, ((LEMONADA, .65), (CAIRO, 1.0))):
            words = ["چاي", "۱۲", "برگر", "15", "گيمر"]
            line = self.sprite(" ".join(words), 90, TAJAWAL, chain)
            at = [self.where(line, w, 90, TAJAWAL, chain) for w in words]
            self.assertTrue(all(s > .8 for _, s in at), msg=at)
            xs = [x for x, _ in at]
            self.assertEqual(xs, sorted(xs, reverse=True), msg=at)                            # the first word typed is the rightmost
        one = self.sprite("۱۲۳", 120, direction="rtl")
        at = [self.where(one, d, 120, TAJAWAL, CHAIN)[0] for d in "۱۲۳"]
        self.assertEqual(at, sorted(at), msg=at)                                              # inside a number: left to right, the way numbers read

    def test_a_shadow_is_drawn_under_every_run(self):
        flat, soft = self.sprite("برگر"), self.sprite("برگر", shadow=.85)
        self.assertEqual((flat.width(), flat.height()), (soft.width(), soft.height()))
        self.assertGreater(pixels(soft)[:, :, 3].astype(int).sum(), pixels(flat)[:, :, 3].astype(int).sum())

    def test_the_spans_of_a_number_in_another_font_are_in_order_and_inside_the_sprite(self):
        img = self.sprite("۱۵۰۰۰", 120, direction="ltr")
        spans = gfx.glyph_spans("۱۵۰۰۰", TAJAWAL, 120, "ltr", CHAIN)
        self.assertEqual(len(spans), 5)
        for (a, b), (c, _) in zip(spans, spans[1:]):
            self.assertLess(a, b)
            self.assertAlmostEqual(b, c, places=3)
        self.assertGreaterEqual(spans[0][0], 0)
        self.assertLessEqual(spans[-1][1], img.width())
        self.assertEqual(gfx.glyph_spans("15000", TAJAWAL, 120, "ltr", CHAIN), gfx.glyph_spans("15000", TAJAWAL, 120, "ltr"))


class Chain(unittest.TestCase):
    def chain(self, pack, role):
        r = Renderer.__new__(Renderer)
        st = load_style("food", {"pack": pack})
        r.st, r.fonts = st, st["fonts"]
        return r._font_chain(role)

    def test_a_pack_font_comes_first_at_its_size_in_the_pack_then_the_last_resort(self):
        self.assertEqual(self.chain("home", "body")[:2], ((LALEZAR, 1.0), (gfx.LAST_RESORT, 1.0)))
        self.assertEqual(self.chain("sweets", "body")[:2], ((LEMONADA, .65), (gfx.LAST_RESORT, 1.0)))
        self.assertEqual(self.chain("grill", "body")[0], ("Cairo-Variable.ttf@Black", .85))    # (a different weight of its own font)

    def test_what_can_draw_promises_every_chain_can_draw(self):
        files = {f for f in os.listdir(gfx.FONT_DIR) if f.endswith(".ttf")}
        self.assertEqual({f.partition("@")[0] for f in gfx.REPO_FONTS}, files)                  # a new font has to be listed
        for pack in PACKS:
            fonts = load_style("food", {"pack": pack})["fonts"]
            for role, f in fonts.items():
                got = {x.partition("@")[0] for x, _ in self.chain(pack, role)} | {f.partition("@")[0]}
                self.assertEqual(got, files, msg=(pack, role))


class EverySlot(DirectorBase):
    def test_every_slot_in_every_pack_passes_the_engines_own_checks_and_stays_verbatim(self):
        self.assertEqual(set(EVERY_SLOT), set(T.FIELDS))
        for pack in PACKS:
            for style in ("single", "multi"):
                v = self.run_direct(copy_=EVERY_SLOT, pack=pack, style=style)["videos"][0]
                sb = v["storyboard"]
                self.assertEqual(T.text_violations(sb, T.read_copy(EVERY_SLOT, self.cfg)), [], msg=(pack, style))
                self.assertEqual(engine.Checker(v["photo"], v["analysis"], v["profile"]).full(sb, 1.0) if style == "single" else [], [], msg=(pack, style))
                for k in ("hours", "address", "delivery"):
                    self.assertIn(EVERY_SLOT[k], T.screen_strings(sb), msg=(pack, style, k))

    def test_no_slot_is_refused_for_these_letters(self):
        for k, value in EVERY_SLOT.items():
            base = dict(BARE, **{k: value})
            self.assertEqual(T.place(T.read_copy(base, self.cfg), load_style("food", {"pack": "home"}), self.cfg)["typed"].count(value), 1, msg=k)


if __name__ == "__main__":
    unittest.main()
