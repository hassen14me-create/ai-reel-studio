# No character no font can draw reaches a screen, in any slot, by any path: every slot refuses an emoji and a symbol with the same message, nothing is cleaned or cut
# (a price least of all), the refused text never reaches a render; letters another font can draw stay accepted; digits mixed with Latin keep raqm's order.
#   cd render-service/python && <venv python> -m unittest tests.test_undrawable
import copy
import io
import json
import os
import sys
import contextlib
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
import numpy as np  # noqa: E402
import skia  # noqa: E402
from storyboard import gfx  # noqa: E402
from storyboard.timeline import StoryboardError, info_unsafe, load_style, shop_from_profile  # noqa: E402
from storyboard.video import build  # noqa: E402
from studio import direct as CLI  # noqa: E402
from studio.director import DirectorRefusal, engine, text as T  # noqa: E402

from test_director import BARE, VISION, DirectorBase  # noqa: E402

EMOJI, SYMBOL = "🍔", "★"
TAJAWAL, LALEZAR, CAIRO = "Tajawal-ExtraBold.ttf", "Lalezar-Regular.ttf", "Cairo-Variable.ttf@ExtraBold"
CHAIN = ((LALEZAR, 1.0), (CAIRO, 1.0))
GOOD = {"shop_name": "مطعم الريان", "headline": "تمن ودجاج", "tagline": "طبخ بيتي", "price": "15000 دينار", "offer": "خصم ٢٠٪", "cta": "اطلب هسه",
        "address": "شارع الجسر", "hours": "من 9 الى 12", "delivery": "توصيل مجاني", "phone": "07701234567"}


class TheCheck(unittest.TestCase):
    def test_what_no_font_can_draw(self):
        for ch in (EMOJI, SYMBOL, "🔥", "☎", "✓", "→", "♥", "‍", "‮", "\t", "ࢠ"):
            self.assertEqual(gfx.undrawable("نص" + ch), [ch], msg=ascii(ch))

    def test_what_some_font_can(self):
        for text in ("چگژپکی", "۰۱۲۳۴۵۶۷۸۹", "٠١٢٣٤٥٦٧٨٩", "0123456789", "Pizza", "١٥٠٠٠ د.ع", "© ™ € £ $ % ° •", "جوعان؟"):
            self.assertEqual(gfx.undrawable(text), [], msg=text)

    def test_the_new_lines_go_by_the_same_check(self):
        with mock.patch("storyboard.gfx.undrawable", return_value=["x"]) as m:
            self.assertIn("no font here can draw", info_unsafe("شارع"))
        self.assertTrue(m.called)


class Library(DirectorBase):
    def test_every_slot_refuses_an_emoji_and_a_symbol_with_the_same_message(self):
        cfg = self.cfg
        style = load_style("food", {"pack": "home"})
        self.assertEqual(set(GOOD), set(T.FIELDS))
        for f, value in GOOD.items():
            for ch in (EMOJI, SYMBOL):
                given = dict(GOOD, **{f: value + " " + ch})
                with self.assertRaises(DirectorRefusal, msg=(f, ch)) as e:
                    T.place(T.read_copy(given, cfg), style, cfg)
                self.assertEqual((e.exception.code, e.exception.details["fields"]), ("text_too_long", [f]), msg=(f, ch))
                self.assertIn(T.field_name(cfg, f) + (" must be digits only" if f == "phone" else " must be in Arabic, with digits and plain marks only"), e.exception.message, msg=(f, ch))

    def test_direct_refuses_it_for_every_look_and_style_before_any_video(self):
        for f, value in GOOD.items():
            e = self.refused(copy_=dict(GOOD, **{f: value + " " + EMOJI}), pack="grill")
            self.assertEqual(e.details["fields"], [f])
        self.assertEqual(self.refused(copy_=dict(BARE, headline="نص " + EMOJI), pack="grill", style="multi").code, "text_too_long")

    def test_accepted_letters_still_pass(self):
        given = dict(BARE, headline="برگر چاي", tagline="پيتزا وژله ۱۴", price="۱۵۰۰۰ گرام", offer="خصم ۲۰٪", address="شارع الگيارة ۱۴", hours="من ۱۰ الى ۱۲", delivery="توصيل ژيان")
        v = self.run_direct(copy_=given, pack="home")["videos"][0]
        self.assertEqual(T.text_violations(v["storyboard"], T.read_copy(given, self.cfg)), [])
        self.assertEqual(self.run_direct(copy_=dict(BARE, tagline="Pizza © 2026"), pack="home")["videos"][0]["storyboard"]["scenes"][0].get("sub"), "Pizza © 2026")
        self.assertEqual(self.refused(copy_=dict(BARE, address="Pizza 2026"), pack="home").details["fields"], ["address"])   # the new lines stay Arabic

    def test_the_command_line_refuses_it(self):
        copy_path = os.path.join(self.dir, "emoji.json")
        with open(copy_path, "w", encoding="utf-8") as f:
            json.dump(dict(BARE, tagline="طبخ " + EMOJI), f, ensure_ascii=False)
        out = os.path.join(self.dir, "cli-emoji")
        report = {"file": self.photo_path, "image_sha256": None, "overall": None, "photo_check": self.item()["photo_check"], "vision": {"status": "ok", "data": VISION}}
        buf = io.StringIO()
        with mock.patch("studio.direct.CHECK.run", return_value=report), contextlib.redirect_stdout(buf):
            code = CLI.main([self.photo_path, "--copy", copy_path, "--length", "20", "--pack", "grill", "--no-llm", "--out", out])
        self.assertEqual(code, 1)
        self.assertIn("REFUSED (text_too_long)", buf.getvalue())
        self.assertFalse(os.path.exists(os.path.join(out, "render")))

    def test_a_storyboard_written_by_hand_fails_in_the_engine_not_on_the_screen(self):
        v = self.run_direct(copy_=BARE, pack="grill")["videos"][0]
        job = {"analysis": v["analysis"], "photo": v["photo"], "shop": shop_from_profile(v["profile"])}
        self.assertTrue(build(dict(job, storyboard=v["storyboard"])))
        for change in (lambda s: s["scenes"][-1].update(cta="اطلب " + EMOJI), lambda s: s["scenes"][0].update(words=["نص" + SYMBOL])):
            sb = copy.deepcopy(v["storyboard"])
            change(sb)
            with self.assertRaises(StoryboardError) as e:
                build(dict(job, storyboard=sb))
            self.assertIn("no font here can draw", " ".join(e.exception.problems))
            self.assertIn("no font here can draw", " ".join(engine.Checker(v["photo"], v["analysis"], v["profile"]).full(sb, 1.0)))
        named = dict(job, storyboard=v["storyboard"], shop=shop_from_profile(dict(v["profile"], name="مطعم " + EMOJI)))
        with self.assertRaises(StoryboardError):                                                 # a profile's text as well
            build(named)


class Order(unittest.TestCase):
    def sprite(self, txt, font=TAJAWAL, chain=CHAIN, size=64):
        return gfx.text_img(txt, font, size, (20, 20, 20, 255), 0, "rtl", (25, 5, 3), chain)

    def profile(self, img):
        a = np.array(img.toarray(colorType=skia.kRGBA_8888_ColorType))[:, :, 3].astype(np.float64).sum(axis=0)
        return a[np.nonzero(a)[0][0]:np.nonzero(a)[0][-1] + 1]

    def test_digits_and_latin_stay_one_stretch(self):
        for txt in ("a۱", "۱a", "x۱y", "Pizza ۱۲", "abc! ۱۲", "a-۱", "A1 ۲۰٪", "۲۰٪", "%۲۰", "۱,۵۰۰"):
            self.assertEqual(gfx.font_runs(txt, TAJAWAL, CHAIN), [(txt, LALEZAR, 1.0)], msg=txt)
        self.assertEqual(gfx.font_runs("a١", TAJAWAL, CHAIN), [("a١", TAJAWAL, 1.0)])           # (Tajawal has these digits: nothing to do)
        self.assertEqual(gfx.font_runs("برگر a۱ چاي", TAJAWAL, CHAIN)[3][0], "a۱ چ")
        self.assertEqual([r[0] for r in gfx.font_runs("۱۲ abc", TAJAWAL, CHAIN)], ["۱۲ ", "abc"])   # apart by a space, a number before Latin stays apart: the bidi rule

    def test_the_stretch_comes_out_as_one_font_shapes_it(self):
        """Forced to one font for the stretch, the sprite is what raqm makes of the whole text in that font (its bidi is the reference)."""
        chain = ((CAIRO, 1.0),)
        for txt in ("a۱", "۱a", "x۱y", "Pizza ۱۲", "abc! ۱۲", "a-۱", "A1 ۲۰٪", "۲۰٪", "۱,۵۰۰"):
            mixed, whole = self.profile(self.sprite(txt, TAJAWAL, chain)), self.profile(gfx.text_img(txt, CAIRO, 64, (20, 20, 20, 255), 0))
            self.assertLessEqual(abs(len(mixed) - len(whole)), 2, msg=txt)
            n = min(len(mixed), len(whole))
            self.assertGreater(float(np.corrcoef(mixed[:n], whole[:n])[0, 1]), .97, msg=txt)

    def test_it_does_not_touch_a_text_with_nothing_missing(self):
        self.assertEqual(gfx.font_runs("Pizza 12 برگ", LALEZAR, CHAIN), [("Pizza 12 برگ", LALEZAR, 1.0)])
        self.assertEqual(gfx.font_runs("بيت a1", TAJAWAL, CHAIN), [("بيت a1", TAJAWAL, 1.0)])


if __name__ == "__main__":
    unittest.main()
