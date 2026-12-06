# Unit tests of step B: the shots and transitions, the new camera moves and blocks, the digit guard, the packs' menus and
# pacing, and the new mix rules.   cd render-service/python && <venv python> -m unittest discover -s tests -v
import copy
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from storyboard.timeline import StoryboardError, load_style, resolve  # noqa: E402

from test_storyboard import ANALYSIS, SHOP, FakePhoto, drawn_photo, ex  # noqa: E402

TYPED = "صينية الخير: الصينية بس 25,000 دينار، اليوم فقط"
NINE = {"dish2-home-arch": {"pack": "home", "endCard": "arch"}, "dish2-home-split": {"pack": "home", "accent": "saffron", "endCard": "panel"},
        "dish2-home-price": {"pack": "home"}, "dish2-grill-stamp": {"pack": "grill", "endCard": "phone"},
        "dish2-grill-split": {"pack": "grill", "accent": "chili"}, "dish2-grill-price": {"pack": "grill", "endCard": "stack"},
        "dish2-sweets-list": {"pack": "sweets"}, "dish2-sweets-drift": {"pack": "sweets", "accent": "pistachio", "endCard": "arch"},
        "dish2-sweets-price": {"pack": "sweets", "endCard": "panel"}}


def tl_of(sb, look=None):
    return resolve(sb, ANALYSIS, load_style("food", look), FakePhoto(), {**SHOP, "look": look})


def problems(sb, look=None):
    try:
        tl_of(sb, look)
    except StoryboardError as e:
        return " | ".join(e.problems)
    return ""


def sb_with(name, **change):
    """An example storyboard with some scenes replaced: change = {index: scene or None (removed)}, or top-level fields."""
    sb = copy.deepcopy(ex(f"{name}.json"))
    for k, v in change.items():
        if k.startswith("s"):
            sb["scenes"][int(k[1:])] = v
        else: sb[k] = v
    sb["scenes"] = [s for s in sb["scenes"] if s is not None]
    return sb


class ShotsAndTransitions(unittest.TestCase):
    def test_a_transition_other_than_a_move_starts_a_new_shot(self):
        tl = tl_of(ex("dish2-grill-stamp.json"), NINE["dish2-grill-stamp"])
        self.assertEqual([sh["scenes"] for sh in tl["shots"]], [[0], [1], [2], [3, 4]])
        self.assertEqual([(t["type"], t["t"], t["w"]) for t in tl["transitions"]], [("flash", 3.0, [3.0, 3.1]), ("cut", 5.5, [5.5, 5.5]), ("zoom", 7.5, [7.32, 7.68])])
        self.assertEqual([f["t"] for f in tl["flashes"]], [3.0, 3.5, 4.0])          # the flash cut into a punch-in is its first step
        self.assertEqual([e["why"] for e in tl["sfx"] if e["why"].endswith("scenes[2]") or e["why"].endswith("scenes[3]")],
                         ["cut into scenes[2]", "zoom into scenes[3]"])

    def test_moves_only_join_shots(self):
        tl = tl_of(ex("dish2-packs.json"))
        self.assertEqual(len(tl["shots"]), 1)
        self.assertEqual(tl["transitions"], [])

    def test_blend_windows_are_centred_on_the_beat(self):
        tl = tl_of(ex("dish2-sweets-list.json"), NINE["dish2-sweets-list"])
        self.assertEqual([(t["type"], t["w"]) for t in tl["transitions"]], [("leak", [3.716667, 4.616667]), ("dip", [8.816667, 9.516667]), ("leak", [13.716667, 14.616667])])     # beats 5, 11 and 17 of 72 bpm


class CameraMoves(unittest.TestCase):
    def test_drift_glides_evenly_and_rolls(self):
        tl = tl_of(ex("dish2-home-split.json"), NINE["dish2-home-split"])
        keys = tl["shots"][1]["keys"]
        self.assertEqual([k[4:] for k in keys], [[-2.5, "io"], [2.5, "lin"]])
        self.assertTrue(all(k[1] >= 1.25 for k in keys))                          # enough photo round a rolled view

    def test_tilt_starts_at_the_top(self):
        tl = tl_of(ex("dish2-home-arch.json"), NINE["dish2-home-arch"])
        keys = tl["shots"][1]["keys"]
        self.assertEqual(keys[0][3], 0.0)                                          # the camera clamps it to the photo's top
        self.assertEqual(keys[2][2:4], [687.5, 1222])

    def test_tilt_needs_room(self):
        sb = sb_with("dish2-sweets-drift")
        sb["scenes"][3]["zoom"] = 1.0
        self.assertIn("no room to tilt down onto it at zoom 1.0", problems(sb, NINE["dish2-sweets-drift"]))

    def test_focus_pull_opens_blurred_until_the_first_beat(self):
        tl = tl_of(ex("dish2-home-price.json"), NINE["dish2-home-price"])
        self.assertEqual(tl["blurs"], [{"scene": 1, "t0": 3.85, "sharp": 4.45, "len": .22}])

    def test_rolled_camera_never_shows_past_the_photo(self):
        from storyboard.photo import Camera
        p = FakePhoto()
        cam = Camera([(0, 1.3, 0, 0, 3.0, "io"), (1, 1.3, 2000, 3000, -3.0, "lin")], p)
        for t in (0, .5, 1):
            z, fx, fy = cam.at(t)
            self.assertTrue(0 < fx < p.pw and 0 < fy < p.ph)


class Blocks(unittest.TestCase):
    def test_price_times_and_digits(self):
        tl = tl_of(ex("dish2-home-price.json"), NINE["dish2-home-price"])
        p = tl["prices"][0]
        self.assertEqual((p["price"], p["unit"], p["label"], p["style"]), ("25,000", "دينار", "الصينية بس", "drop"))
        self.assertEqual((p["t_badge"], p["t_digits"], p["digits_end"]), (10.75, 11.2, 11.93))
        digits = [e["t"] for e in tl["sfx"] if e["why"].startswith("a digit")]
        self.assertEqual(len(digits), 6)                                            # 2 5 , 0 0 0: one tick each

    def test_drop_never_shows_a_wrong_character(self):
        from storyboard.ease import drop_end
        from storyboard.gfx import drop_schedule, glyph_spans
        txt = "25,000 دينار"[:6]
        spans = glyph_spans(txt, "Lalezar-Regular.ttf", 190)
        self.assertEqual(len(spans), len(txt))
        self.assertTrue(all(a[1] <= b[0] + .5 for a, b in zip(spans, spans[1:])))   # in order, side by side
        t, seen = 0.0, set()
        while t <= drop_end(txt, 0, .09) + .1:
            for k, _ in drop_schedule(txt, t, 0, .09):
                seen.add(k)
            t += 1 / 30
        self.assertEqual(seen, set(range(len(txt))))

    def test_dropped_digits_end_as_the_whole_number(self):
        import numpy as np
        import skia
        from storyboard.gfx import draw_drop, draw_img, glyph_spans, text_img
        img = text_img("25,000", "Lalezar-Regular.ttf", 190, (40, 20, 10, 255), 0, "ltr")
        spans = glyph_spans("25,000", "Lalezar-Regular.ttf", 190, "ltr")
        a, b = np.zeros((400, 900, 4), np.uint8), np.zeros((400, 900, 4), np.uint8)
        for arr, fn in ((a, lambda c: draw_drop(c, img, "25,000", spans, 450, 200, 5.0, 0, .09)), (b, lambda c: draw_img(c, img, 450, 200))):
            fn(skia.Surface(arr, colorType=skia.kRGBA_8888_ColorType).getCanvas())
        self.assertLess(np.abs(a.astype(int) - b.astype(int)).max(), 40)

    def test_split_and_list(self):
        tl = tl_of(ex("dish2-grill-split.json"), NINE["dish2-grill-split"])
        sp = tl["splits"][0]
        self.assertEqual([p["item"] for p in sp["panels"]], ["chicken", "rice", "raisins"])
        self.assertEqual([p["rect"][1:4:2] for p in sp["panels"]], [[0, 660], [660, 1120], [1120, 1920]])
        tl = tl_of(ex("dish2-sweets-list.json"), NINE["dish2-sweets-list"])
        l = tl["lists"][0]
        self.assertEqual((l["title"], len(l["lines"]), l["t_lines"]), ("بالصينية", 4, [9.766667, 10.6, 11.433334, 12.266667]))      # a line a beat, 72 bpm


class DigitGuard(unittest.TestCase):
    def test_numbers_only_as_typed(self):
        self.assertEqual(problems(ex("dish2-home-price.json"), NINE["dish2-home-price"]), "")
        for typed, want in [(TYPED.replace("25,000", "25000"), "scenes[3].price: «25,000» is not in what Hassan typed"),
                            (TYPED.replace("25,000", "٢٥٬٠٠٠"), "scenes[3].price: «25,000» is not in what Hassan typed")]:
            with self.subTest(typed=typed):
                self.assertIn(want, problems(sb_with("dish2-home-price", typed=typed), NINE["dish2-home-price"]))
        sb = sb_with("dish2-home-price")
        del sb["typed"]
        self.assertIn('a price needs "typed"', problems(sb, NINE["dish2-home-price"]))
        sb = sb_with("dish2-home-price")
        sb["scenes"][0]["words"] = ["صينية", "بـ6500"]
        self.assertIn("scenes[0].words[1]: «6500» is not a number Hassan typed", problems(sb, NINE["dish2-home-price"]))

    def test_offers_only_as_typed(self):
        sb = sb_with("dish2-grill-price", typed=TYPED.replace("اليوم فقط", ""))
        self.assertIn("«اليوم فقط» only when Hassan typed it", problems(sb, NINE["dish2-grill-price"]))
        sb = sb_with("dish2-home-price")
        sb["scenes"][3]["unit"] = "دولار"
        self.assertIn("scenes[3].unit: «دولار» is not in what Hassan typed", problems(sb, NINE["dish2-home-price"]))


class PackMenus(unittest.TestCase):
    def test_each_pack_has_its_own_middle(self):
        cases = [
            ("dish2-sweets-drift", {"s1": {"block": "closeup", "beats": 6, "in": "flash", "focus": "chicken"}}, "sweets", "scenes[1].in: the sweets pack's transitions are move, leak, dip, arch"),
            ("dish2-grill-split", {"s2": {"block": "overview", "beats": 7, "in": "push", "move": "drift"}}, "grill", "scenes[2].move: a overview in the grill pack moves pull"),
            ("dish2-sweets-list", {"s0": {"block": "hook", "beats": 5, "style": "stamp", "words": ["تعال"]}}, "sweets", "scenes[0].style: the sweets pack's hooks are pop or kinetic or calligraphy"),
            ("dish2-sweets-price", {"s3": {"block": "price", "beats": 6, "style": "slam", "price": "25,000"}}, "sweets", "the sweets pack shows a price with drop"),
            ("dish2-grill-stamp", {"s2": {"block": "list", "beats": 4, "lines": ["تمن", "لحم"]}}, "grill", "the grill pack has no list"),
        ]
        for name, change, pack, want in cases:
            with self.subTest(want=want):
                self.assertIn(want, problems(sb_with(name, **change), {**NINE[name], "pack": pack}))
        with self.assertRaises(StoryboardError) as e:
            load_style("food", {"pack": "sweets", "endCard": "phone"})
        self.assertIn('"phone" is not a sweets end card', " ".join(e.exception.problems))

    def test_each_pack_has_its_own_pacing(self):
        long = sb_with("dish2-grill-split", s2={"block": "overview", "beats": 11, "in": "push"})
        self.assertIn("scenes[2]: 5.5 s, at most 10 beats in the grill pack (5.0 s)", problems(long, NINE["dish2-grill-split"]))
        short = sb_with("dish2-sweets-drift", s1={"block": "closeup", "beats": 3, "in": "leak", "focus": "chicken", "callout": True})
        self.assertIn("scenes[1]: 2.5 s, at least 4 beats (3.333332 s)", problems(short, NINE["dish2-sweets-drift"]))
        slow_hook = sb_with("dish2-sweets-drift", s0={"block": "hook", "beats": 7, "words": ["صينية", "الخير"]})      # 7 beats of 72 bpm
        self.assertIn("scenes[0].dur: hook lasts 2.4-5.0 s (7 beats of the sweets pack's 72 bpm = 5.83333 s)", problems(slow_hook, NINE["dish2-sweets-drift"]))


class NewRules(unittest.TestCase):
    def test_rules(self):
        G, H = NINE["dish2-grill-stamp"], NINE["dish2-home-price"]
        cases = [
            (sb_with("dish2-home-price", s1=None, s2=None, s0={"block": "hook", "beats": 6, "words": ["غدا"]}), H,
             "scenes[1]: a price comes after the dish has been shown, not right after the hook"),
            (sb_with("dish2-home-price", s2={"block": "price", "beats": 6, "in": "dip", "price": "25,000"}), H, "price: 2 times, once per video"),
            (sb_with("dish2-grill-price", overlays=[{"type": "ribbon", "text": "اليوم فقط", "scene": 1}]), NINE["dish2-grill-price"],
             "the ribbon «اليوم فقط» on scenes[1]: only after the dish has been shown"),
            (sb_with("dish2-grill-split", s1={"block": "split", "beats": 7, "in": "flash", "items": ["chicken", "meat"]}), NINE["dish2-grill-split"],
             "chicken and meat are 238 px apart in the photo, a split needs 250: use a closeup"),
            (sb_with("dish2-home-split", s3={"block": "list", "beats": 7, "in": "push", "lines": ["تمن", "لحم"]}), NINE["dish2-home-split"],
             "showpiece blocks: split, list, at most 1 per video"),
            (sb_with("dish2-home-price", s2={"block": "overview", "beats": 6, "in": "push", "callouts": ["meat", "rice"]}), H,
             "transitions: 3 kinds (arch, dip, push; flash cuts are an accent), at most 2"),
            (sb_with("dish2-grill-stamp", s2={"block": "closeup", "beats": 3, "in": "zoom", "focus": "rice", "callout": True}), G,
             "the zoom-through into scenes[2] and the stamp at 5.71 s: 0.03 s of calm between two fast moments, at least 1.0 s"),
            (sb_with("dish2-grill-split", s3={"block": "punch", "beats": 4, "in": "zoom", "focus": "rice"}), NINE["dish2-grill-split"],
             "the punch-in of scenes[3]"),
            (sb_with("dish2-grill-price", overlays=[{"type": "ribbon", "text": "اليوم فقط", "scene": 3}, {"type": "title", "text": "صينية الخير"}]), NINE["dish2-grill-price"],
             "3 groups of text on screen"),
            (sb_with("dish2-grill-split", s2={"block": "punch", "beats": 4, "in": "flash", "focus": "meat"}), NINE["dish2-grill-split"],
             "flashes: 7 (6 punch-in steps, 1 flash cut), at most 6"),
        ]
        for sb, look, want in cases:
            with self.subTest(want=want):
                self.assertIn(want, problems(sb, look))

    def test_a_transition_fits_its_scenes(self):
        # the packs' transitions are all short enough for their shortest scenes; a longer one would hit this rule
        st = load_style("food", NINE["dish2-sweets-list"])
        st["transition_len"] = {**st["transition_len"], "leak": 2.4}
        with self.assertRaises(StoryboardError) as e:
            resolve(ex("dish2-sweets-list.json"), ANALYSIS, st, FakePhoto(), SHOP)
        self.assertIn("scenes[1].in: a leak takes 2.4 s, more than half a scene next to it (2.083334 s)", " ".join(e.exception.problems))


class Frames(unittest.TestCase):
    """The nine examples on a drawn photo: every text inside the safe zone, each frame drawn, each pack's music."""

    @classmethod
    def setUpClass(cls):
        from storyboard.video import build
        cls.tmp = tempfile.TemporaryDirectory()
        cls.photo = os.path.join(cls.tmp.name, "dish.jpg")
        drawn_photo(cls.photo)
        cls.build = staticmethod(build)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_nine_examples_stay_inside_the_safe_zone(self):
        from storyboard.video import Canvas
        from storyboard.sheet import key_moments
        cv = Canvas()
        for name, look in NINE.items():
            with self.subTest(sb=name):
                shop = {**SHOP, "look": look, "phone": "0780 123 4567"}
                R = self.build({"storyboard": ex(f"{name}.json"), "analysis": ANALYSIS, "photo": self.photo, "shop": shop})
                _, bad = R.probe(step=.5)
                self.assertEqual(bad, [])
                for what, t in key_moments(R.tl):
                    self.assertGreater(float(cv.frame(R, t)[:, :, :3].std()), 8, what)
                for tr in R.tl["transitions"]:                                        # every transition draws on its way
                    t = tr["w"][0] + (tr["w"][1] - tr["w"][0]) * .3
                    self.assertGreater(float(cv.frame(R, t)[:, :, :3].max()), 30, tr["type"])

    def test_title_and_watermark_step_aside_for_a_list(self):
        R = self.build({"storyboard": ex("dish2-sweets-list.json"), "analysis": ANALYSIS, "photo": self.photo, "shop": {**SHOP, "look": NINE["dish2-sweets-list"]}})
        l = R.tl["lists"][0]
        self.assertEqual(R._hide_overlays(l["t0"] + 1), 1)
        self.assertEqual(R._hide_overlays(l["t0"] - .5), 0)

    def test_music_clip_per_pack(self):
        import subprocess
        here = os.path.dirname(HERE)
        for pack in ("home", "grill", "sweets"):
            with self.subTest(pack=pack):
                out = os.path.join(self.tmp.name, f"{pack}.wav")
                r = subprocess.run([sys.executable, os.path.join(here, "render_storyboard.py"), "music", "--pack", pack, "--out", out],
                                   capture_output=True, text=True, encoding="utf-8", cwd=here)
                self.assertEqual(r.returncode, 0, r.stderr[-500:])
                j = json.loads(r.stdout.strip().splitlines()[-1])
                self.assertEqual((j["seconds"], j["samples"]), (12.0, 12 * 44100))
                self.assertAlmostEqual(j["lufs"], -14.0, delta=.1)                    # the band's own master: -14 LUFS, -2 dBTP
                self.assertLessEqual(j["true_peak"], -2.0 + .01)
                self.assertEqual([n for n, *_ in j["sections"]], ["intro", "build", "drop", "ending"])


if __name__ == "__main__":
    unittest.main()
