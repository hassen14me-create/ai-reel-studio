# Unit tests of the bigger block menu: the food packs, version-2 storyboards (beats, the new blocks) and the mix rules.
#   cd render-service/python && <venv python> -m unittest discover -s tests -v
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

LOOKS = [{"pack": "home", "accent": "gold", "endCard": "stack"}, {"pack": "home", "accent": "saffron", "endCard": "panel"},
         {"pack": "grill", "accent": "ember", "endCard": "panel"}, {"pack": "grill", "accent": "chili", "endCard": "stack"},
         {"pack": "sweets", "accent": "rose", "endCard": "stack"}, {"pack": "sweets", "accent": "pistachio", "endCard": "panel"}]


def tl_of(sb, look=None):
    return resolve(sb, ANALYSIS, load_style("food", look), FakePhoto(), {**SHOP, "look": look})


def problems(sb, look=None):
    try:
        tl_of(sb, look)
    except StoryboardError as e:
        return " | ".join(e.problems)
    return ""


def v2(*scenes, **over):
    """A version-2 storyboard for the home pack (beat 0.6 s from 0.25 s): hook, the given scenes, end card."""
    sb = {"version": 2, "style": "food", "scenes": [{"block": "hook", "beats": 5, "words": ["غدانا", "اليوم"]}, *scenes,
                                                    {"block": "end_card", "beats": 9, "cta": "اطلب هسه"}]}
    sb.update(over)
    return sb


class Packs(unittest.TestCase):
    def test_every_look_loads(self):
        for look in LOOKS:
            with self.subTest(look=look):
                st = load_style("food", look)
                self.assertEqual(st["look"], {"pack": look["pack"], "accent": look["accent"], "end_card": look["endCard"]})
                self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(storyboard.__file__), "assets", "fonts", st["fonts"]["display"].split("@")[0])))

    def test_no_look_is_the_reference(self):
        st = load_style("food")
        self.assertEqual(st["look"], {"pack": "home", "accent": "gold", "end_card": "stack"})
        self.assertEqual((st["palette"]["gold"], st["music"]["bpm"], st["fonts"]["display"]), ("#F6B94A", 100, "Lalezar-Regular.ttf"))

    def test_accent_changes_only_its_colours(self):
        a, b = load_style("food", {"pack": "grill"}), load_style("food", {"pack": "grill", "accent": "chili"})
        self.assertNotEqual(a["palette"]["gold"], b["palette"]["gold"])
        self.assertEqual(a["palette"]["shade"], b["palette"]["shade"])

    def test_unknown_parts_are_rejected(self):
        for look, want in [({"pack": "pizza"}, 'videoLook.pack: "pizza" is not a food pack'),
                           ({"pack": "home", "accent": "blue"}, 'videoLook.accent: "blue" is not a home colour'),
                           ({"pack": "sweets", "endCard": "receipt"}, 'videoLook.endCard: "receipt" is not a sweets end card'),
                           ({"pack": "home", "colour": "x"}, 'unknown field "colour"')]:
            with self.subTest(want=want):
                with self.assertRaises(StoryboardError) as e:
                    load_style("food", look)
                self.assertIn(want, " ".join(e.exception.problems))


class Version2(unittest.TestCase):
    def test_beats_follow_each_packs_tempo(self):
        sb = ex("dish2-packs.json")
        got = {}
        for look in ({"pack": "home"}, {"pack": "grill"}, {"pack": "sweets"}):
            tl = tl_of(sb, look)
            got[look["pack"]] = (tl["length"], [s["start"] for s in tl["scenes"]])
        self.assertEqual(got["home"], (20.65, [0.0, 3.85, 6.85, 10.45, 15.25]))     # beat 0.6 from 0.25
        self.assertEqual(got["grill"], (17.0, [0.0, 3.0, 5.5, 8.5, 12.5]))          # beat 0.5 from 0
        self.assertEqual(got["sweets"], (28.333334, [0.0, 5.0, 9.166667, 14.166667, 20.833334]))     # beat 0.8333 (72 bpm, 6/8) from 0

    def test_pack_defaults_for_the_hook_and_the_labels(self):
        sb = ex("dish2-packs.json")
        styles = {p: (tl_of(sb, {"pack": p})["hook"]["style"], tl_of(sb, {"pack": p})["labels"]) for p in ("home", "grill", "sweets")}
        self.assertEqual(styles, {"home": ("pop", "pill"), "grill": ("kinetic", "bar"), "sweets": ("pop", "pill")})

    def test_kinetic_words_land_on_the_beat(self):
        tl = tl_of(ex("dish2-punch.json"), {"pack": "grill"})
        self.assertEqual(tl["hook"]["pops"], [0.5, 1.0])
        self.assertEqual(tl["hook"]["sub_t"][0], 1.25)

    def test_punch_in_steps_flashes_and_hits(self):
        tl = tl_of(ex("dish2-punch.json"), {"pack": "grill"})
        p = tl["punches"][0]
        self.assertEqual((p["steps"], p["zooms"]), ([3.0, 3.5, 4.0], [1.2, 1.45, 1.7]))
        self.assertEqual([f["t"] for f in tl["flashes"]], [3.0, 3.5, 4.0])
        hits = [e["t"] for e in tl["sfx"] if e["why"].startswith("punch-in")]
        self.assertEqual(hits, [3.0, 3.5, 4.0])
        self.assertFalse([e for e in tl["sfx"] if e["why"].startswith("camera") and 3.0 <= e["t"] < 5.5])   # no whoosh over the hits
        zooms = [k[1] for k in tl["camera"] if 3.0 <= k[0] <= 5.5]
        self.assertEqual(zooms, [1.0, 1.2, 1.23, 1.45, 1.48, 1.7, 1.73])       # from the wide hook; a slight drift between the steps

    def test_spotlight_times(self):
        tl = tl_of(ex("dish2-packs.json"))
        sp = tl["spotlights"][0]
        self.assertEqual((sp["item"], sp["label"], sp["dark"], sp["t0"], sp["out"]), ("meat", "لحم", [7.35, 7.85], 7.8, [10.1, 10.45]))

    def test_panel_end_card_keeps_the_dish(self):
        tl = tl_of(ex("dish2-packs.json"), {"pack": "home", "endCard": "panel"})
        self.assertEqual((tl["end"]["card"], tl["end"]["background"]), ("panel", "photo"))
        self.assertEqual(tl["camera"][-1][0], tl["length"])
        self.assertEqual([el["id"] for el in tl["end"]["elements"]][0], "panel")

    def test_version_1_is_unchanged_by_a_look(self):
        a = resolve(ex("dish2-reference.json"), ANALYSIS, load_style("food"), FakePhoto(), SHOP)
        b = tl_of(ex("dish2-reference.json"), {"pack": "home"})
        for k in ("camera", "callouts", "hook", "end", "sfx", "music"):
            self.assertEqual(a[k], b[k], k)


class MixRules(unittest.TestCase):
    def test_a_good_mix_passes(self):
        for name in ("dish2-packs.json", "dish2-punch.json", "dish2-long.json"):
            for look in ({"pack": "home"}, {"pack": "grill"}, {"pack": "sweets"}):
                if name != "dish2-packs.json" and look["pack"] == "sweets" and "punch" in json.dumps(ex(name)): continue
                if name == "dish2-long.json" and look["pack"] == "sweets":        # 49 beats at 72 bpm: too slow for its hook and end card
                    self.assertIn("hook lasts 2.4-5.0 s (7 beats of the sweets pack's 72 bpm = 5.83333 s)", problems(ex(name), look))
                    continue
                with self.subTest(sb=name, look=look):
                    self.assertEqual(problems(ex(name), look), "")

    def test_rules(self):
        C = lambda item, **kw: {"block": "closeup", "focus": item, "callout": True, **({"beats": 5} if "dur" not in kw else {}), **kw}
        S = lambda item, beats=6: {"block": "spotlight", "beats": beats, "focus": item}
        Pn = lambda item, steps=3: {"block": "punch", "beats": 5, "focus": item, "steps": steps}
        O = lambda: {"block": "overview", "beats": 8, "callouts": ["chicken", "meat"]}
        cases = [
            (v2(C("chicken", dur=2.8)), "scenes[2] starts at 6.05 s, off the home pack's beat (100 bpm): the nearest beats are 5.65 and 6.25 s"),
            (v2(C("chicken"), S("chicken")), 'a second close view of "chicken" right after'),
            (v2(C("chicken"), Pn("meat")), "a punch-in comes after the hook or an overview"),
            (v2(Pn("chicken"), O(), Pn("meat")), "flashes: 6 (one per punch-in step), at most 4"),
            (v2(Pn("chicken", 2), C("rice", beats=2), Pn("meat", 2)), "scenes[1] and scenes[3]: 1.2 s of calm between two fast blocks, at least 1.5 s"),
            (v2(C("rice"), C("chicken"), C("meat")), "the camera moves the same way twice in a row"),
            (v2(C("chicken"), O(), C("meat"), O(), C("rice")), "closeup: 3 times, at most 2"),
            (v2(C("chicken", dur=1.8)), "label «دجاج محمّر» at 4.15 s: on screen 0.95 s, at least 1.2 s"),
            (v2(C("chicken"), S("meat"), overlays=[{"type": "title", "text": "صينية"}]) | {"scenes": [
                {"block": "hook", "beats": 5, "words": ["غدانا"]},
                {"block": "closeup", "beats": 5, "focus": "chicken", "callouts": [{"item": "chicken", "until": 3.8}]},
                S("meat"), {"block": "end_card", "beats": 9, "cta": "اطلب هسه"}]}, "3 groups of text on screen"),
            (v2(O(), safe_zone=False), "safe_zone: false is only for the reference reproduction"),
            (v2(O(), labels="tags"), "labels: the home pack uses pill or bar"),
            (v2({"block": "closeup", "beats": 5, "dur": 3.0, "focus": "meat"}), "dur or beats, not both"),
        ]
        for sb, want in cases:
            with self.subTest(want=want):
                self.assertIn(want, problems(sb))

    def test_scenes_of_at_least_two_beats(self):
        # every block's shortest duration is 2 beats or more at these packs' tempos; a slower pack would hit this rule
        st = load_style("food")
        st["rules"] = {**st["rules"], "min_beats": 3}
        sb = v2({"block": "closeup", "beats": 2, "focus": "chicken"}, {"block": "overview", "beats": 8})
        with self.assertRaises(StoryboardError) as e:
            resolve(sb, ANALYSIS, st, FakePhoto(), SHOP)
        self.assertIn("scenes[1]: 1.2 s, at least 3 beats (1.8 s)", " ".join(e.exception.problems))

    def test_pack_menus(self):
        punch = v2({"block": "punch", "beats": 5, "focus": "chicken"}, {"block": "overview", "beats": 8})
        punch["scenes"][0]["beats"] = 6                                  # the grill's kinetic hook needs 6 of its beats
        self.assertIn("the sweets pack has no punch", problems(punch, {"pack": "sweets"}))
        self.assertIn("labels: the grill pack uses bar", problems(v2({"block": "overview", "beats": 8}, labels="pill"), {"pack": "grill"}))
        self.assertEqual(problems(punch, {"pack": "grill"}), "")


class Frames(unittest.TestCase):
    """Every look on a drawn photo: the safe zone holds, labels and spotlights are placed, the audio is the right length."""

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

    def test_every_look_stays_inside_the_safe_zone(self):
        for look in LOOKS:
            for name in ("dish2-packs.json", "dish2-punch.json"):
                if look["pack"] == "sweets" and name == "dish2-punch.json": continue
                with self.subTest(look=look, sb=name):
                    R = self.build({"storyboard": ex(name), "analysis": ANALYSIS, "photo": self.photo, "shop": {**SHOP, "look": look}})
                    boxes, bad = R.probe(step=0.25)
                    self.assertEqual(bad, [])
                    whats = {b["what"] for b in boxes}
                    self.assertTrue(any(w.startswith("spotlight label ") for w in whats))
                    self.assertIn("button", whats)
                    self.assertTrue(R.tl["spotlights"][0]["place"])

    def test_frames_and_audio_for_each_pack(self):
        from storyboard.audio import SR, soundtrack
        from storyboard.video import Canvas
        cv = Canvas()
        for look in ({"pack": "home", "endCard": "panel"}, {"pack": "grill"}, {"pack": "sweets"}):
            with self.subTest(look=look):
                R = self.build({"storyboard": ex("dish2-packs.json"), "analysis": ANALYSIS, "photo": self.photo, "shop": {**SHOP, "look": look}})
                for t in (1.0, R.tl["spotlights"][0]["t0"] + .5, R.tl["end"]["button"][1] + .3):
                    f = cv.frame(R, t)
                    self.assertGreater(float(f[:, :, :3].std()), 10)
                mix = soundtrack(R.tl, R.st)
                self.assertEqual(mix.shape, (int(SR * R.tl["length"]), 2))                     # the band: stereo
                self.assertAlmostEqual(R.tl["master"]["lufs"], -14.0, delta=.1)
                self.assertLessEqual(R.tl["master"]["true_peak"], -2.0 + .01)


if __name__ == "__main__":
    unittest.main()
