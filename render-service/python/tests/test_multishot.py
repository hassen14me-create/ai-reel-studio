# Unit tests of the multi-shot work (docs/multishot-design.md): the engine's version-3 storyboards (sources, crop windows, upscale limits,
# the grade across photos, cuts on the beat, punch-ins, the loosened rules and the new jump-cut rule), the director's multi mode (frames, text
# zones, pacing, the shortest valid length, the text rule, the refusals, the LLM layer with a fake Groq) and the single-photo regression guard.
# Generated images only; no real photo, no network.
#   cd render-service/python && <venv python> -m unittest tests.test_multishot
import json
import math
import os
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from storyboard import grade as GR, source as SRC  # noqa: E402
from storyboard.photo import Photo, fit_916  # noqa: E402
from storyboard.timeline import StoryboardError, load_style, resolve, shop_from_profile  # noqa: E402
from storyboard.video import Canvas, build  # noqa: E402
from studio import config as CFG, direct as CLI  # noqa: E402
from studio.director import DirectorRefusal, frames as FR, geometry, llm, multi as MU, plan as P, summary, text as T, write_outputs  # noqa: E402
from studio.director import engine  # noqa: E402

import snapshot_v2  # noqa: E402
from test_director import BARE, COPY, VISION, DirectorBase  # noqa: E402
from test_studio import FakeGroq, ok, photo  # noqa: E402

SHOP = {"name": "مطعم الريان", "phone": None, "address": [], "logo": None}
FULL = [0, -583, 1500, 2084]              # the whole 1500 x 1500 photo as the camera sees it (zoom 1): 9:16, with the mirrored bands above and below
HOOK = [150, 100, 1050, 1700]
STRUCTURAL = {"block", "style", "move", "in", "type", "note", "version", "typed", "src", "sources", "grade", "ease"}       # (ease: a camera keyframe's)


def analysis_for(w, h):
    a = {"size": [w, h], "plate": {"focus": [w / 2, h / 2]}, "items": []}
    if h < round(w * 16 / 9):
        a["extend"] = {"top_band": [0, h // 10], "bottom_start": h - h // 10}
    return a


class Engine(unittest.TestCase):
    """The engine side: resolve() and build() of version-3 storyboards on generated photos."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.paths = {}
        for name, (w, h, bg, fg) in {"a": (1500, 1500, (120, 90, 60), (200, 120, 60)), "b": (1500, 1500, (40, 60, 110), (60, 160, 90)),
                                     "narrow": (800, 1200, (120, 90, 60), (200, 120, 60))}.items():
            cls.paths[name] = os.path.join(d, name + ".jpg")
            photo(w, h, boxes=((.25, .25, .75, .75),), bg=bg, fg=fg).save(cls.paths[name], quality=92)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def style(self, pack="grill"):
        return load_style("food", {"pack": pack})

    def photo(self, name, style=None, grade=None):
        w, h = Image.open(self.paths[name]).size
        return Photo(self.paths[name], analysis_for(w, h), (style or self.style())["photo_finish"], grade), analysis_for(w, h)

    def sb(self, shots, pack="grill", hook=None, end=None, **kw):
        beat = {"grill": 6, "home": 6, "sweets": 5}[pack]
        end = end or {"grill": 10, "home": 10, "sweets": 7}[pack]
        scenes = [dict({"block": "hook", "beats": beat, "style": "kinetic", "words": ["تمن", "ولحم"], "crop": HOOK}, **(hook or {}))] + shots + \
                 [{"block": "end_card", "beats": end, "cta": "اطلب هسه"}]
        return dict({"version": 3, "style": "food", "typed": "تمن ولحم\nاطلب هسه", "scenes": scenes}, **kw)

    def resolve(self, sb, pack="grill", names=("a",)):
        st = self.style(pack)
        ph = {n: self.photo(n, st) for n in names}
        main = names[0]
        src = {k: {"photo": v[0], "analysis": v[1], "kind": "photo"} for k, v in ph.items() if k != main}
        if main != "a":
            pass
        sources = dict(src)
        if len(names) > 1:
            sb = dict(sb, sources=["main"] + list(names[1:]))
        return resolve(sb, ph[main][1], st, ph[main][0], SHOP, sources=sources or None)

    def refused(self, sb, **kw):
        with self.assertRaises(StoryboardError) as cm:
            self.resolve(sb, **kw)
        return " | ".join(cm.exception.problems)

    # ---- crop windows ----
    def test_a_crop_window_becomes_a_zoom_and_a_centre(self):
        tl = self.resolve(self.sb([{"block": "shot", "beats": 3, "crop": [300, 100, 1200, 1700]}]))
        f = tl["framing"]["1"]
        self.assertAlmostEqual(f["zoom"], 1500 / 900, 4)                  # the tightest 9:16 view that holds the window
        oy = (round(1500 * 16 / 9) - 1500) // 2
        self.assertEqual(f["centre"], [750.0, 900.0 + oy])
        key = tl["shots"][1]["keys"][0]
        self.assertEqual(key[0], tl["scenes"][1]["start"])
        self.assertAlmostEqual(key[1], f["zoom"], 3)

    def test_a_wide_crop_is_held_by_its_width_and_a_tall_one_by_its_height(self):
        wide = self.resolve(self.sb([{"block": "shot", "beats": 3, "crop": [0, 700, 1500, 1000]}]))["framing"]["1"]["zoom"]
        self.assertEqual(wide, 1.0)                                       # 1500 x 300 still needs the whole width
        tall = self.resolve(self.sb([{"block": "shot", "beats": 3, "crop": [500, 0, 1000, 1500]}]))["framing"]["1"]["zoom"]
        self.assertAlmostEqual(tall, 1500 / (1500 * 9 / 16), 4)           # 500 x 1500: held by its height, 1500 rows = a 844 px wide 9:16 view

    def test_no_framing_is_the_whole_photo(self):
        f = self.resolve(self.sb([{"block": "shot", "beats": 3}]))["framing"]["1"]
        self.assertEqual(f["zoom"], 1.0)

    def test_a_focus_with_its_zoom_is_another_way_to_say_it(self):
        f = self.resolve(self.sb([{"block": "shot", "beats": 3, "focus": [750, 750], "zoom": 1.4}]))["framing"]["1"]
        self.assertEqual((f["zoom"], f["centre"][0]), (1.4, 750))
        self.assertIn("a focus needs its zoom", self.refused(self.sb([{"block": "shot", "beats": 3, "focus": [750, 750]}])))
        self.assertIn("not both", self.refused(self.sb([{"block": "shot", "beats": 3, "crop": [0, 0, 900, 1600], "focus": [1, 1], "zoom": 1.2}])))

    def test_a_crop_outside_the_photo_is_refused(self):
        self.assertIn("outside what the camera sees", self.refused(self.sb([{"block": "shot", "beats": 3, "crop": [900, 0, 1800, 1600]}])))
        self.assertIn("x0 < x1", self.refused(self.sb([{"block": "shot", "beats": 3, "crop": [500, 0, 400, 1600]}])))

    # ---- the upscale limit, per crop and per photo ----
    def test_a_crop_that_would_be_too_soft_is_refused_with_the_numbers(self):
        why = self.refused(self.sb([{"block": "shot", "beats": 3, "crop": [500, 400, 1100, 1250]}]))
        self.assertIn("needs zoom 2.50", why)
        self.assertIn("allows 1.80", why)
        self.assertIn("too soft", why)
        self.assertTrue(self.resolve(self.sb([{"block": "shot", "beats": 3, "crop": [300, 0, 1200, 1600]}])))          # 900 wide: zoom 1.67, sharp enough

    def test_the_upscale_limit_is_each_photos_own(self):
        st = self.style()
        pn, an = self.photo("narrow", st)
        self.assertAlmostEqual(min(st["limits"]["zoom"][1], st["limits"]["max_upscale"] / pn.base), 1.45 / (1080 / 800), 4)
        sb = self.sb([{"block": "shot", "beats": 3, "src": "main", "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 3, "src": "narrow", "crop": [0, -111, 800, 1311]},
                     {"block": "shot", "beats": 3, "src": "narrow", "crop": [0, 0, 700, 1244], "in": "cut"}], sources=["main", "narrow"])
        why = self.refused(sb, names=("a", "narrow"))
        self.assertNotIn("scenes[1]", why)                                  # 1500 / 900 = 1.67 is fine on the big photo
        self.assertIn("scenes[3].crop: needs zoom 1.14", why)               # 800 / 700 on the narrow one (limit 1.07)
        self.assertNotIn("scenes[2]", why)                                  # the whole 800 px width: zoom 1.0

    def test_the_director_leaves_a_soft_view_out_and_says_so(self):
        g = {"size": (800, 1200), "name": "n.jpg", "zmax": 1.07, "subject": {"focal": [400, 600], "box": [200, 300, 600, 900], "plate": [400, 600]}}
        cfg = CFG.load()
        fs, warnings = FR.frame_set(g, cfg, 0)
        names = [f["name"] for f in fs]
        self.assertIn("full", names)
        self.assertNotIn("tight", names)
        self.assertNotIn("detail_1", names)
        self.assertTrue(any(c == "director_warn_crop_soft" for c, _ in warnings))
        self.assertTrue(all(f["zoom"] <= g["zmax"] for f in fs))

    # ---- sources ----
    def test_each_shot_is_cut_from_its_own_source(self):
        sb = self.sb([{"block": "shot", "beats": 3, "src": "main", "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 3, "src": "b", "crop": [0, 0, 900, 1600]},
                     {"block": "shot", "beats": 3, "src": "main"}], sources=["main", "b"])
        tl = self.resolve(sb, names=("a", "b"))
        self.assertEqual([s["src"] for s in tl["shots"]], ["main", "main", "b", "main"])             # a cut starts a new shot, with its own camera
        self.assertEqual({k: tl["framing"][k]["src"] for k in tl["framing"]}, {"0": "main", "1": "main", "2": "b", "3": "main"})
        self.assertEqual(sorted(tl["sources"]), ["b", "main"])
        self.assertEqual(tl["grade"]["vignette"], self.style()["multishot"]["packs"]["grill"]["grade"]["vignette"])    # two photos: the pack's grade

    def test_one_source_has_no_grade_unless_asked_for_and_off_turns_it_off(self):
        one = self.resolve(self.sb([{"block": "shot", "beats": 3}]))
        self.assertIsNone(one["grade"])
        two = [{"block": "shot", "beats": 3, "src": "main"}, {"block": "shot", "beats": 3, "src": "b"}]
        self.assertIsNone(self.resolve(self.sb(two, sources=["main", "b"], grade="off"), names=("a", "b"))["grade"])
        self.assertIsNotNone(self.resolve(self.sb(two, sources=["main", "b"], grade="pack"), names=("a", "b"))["grade"])
        self.assertTrue(SRC.grade_on({"sources": ["main", "b"]}) and not SRC.grade_on({}) and SRC.grade_on({"grade": "pack"}))

    def test_a_glide_cannot_cross_photos_and_unknown_sources_are_refused(self):
        two = [{"block": "shot", "beats": 3, "src": "main"}, {"block": "shot", "beats": 3, "src": "b", "in": "move"}]
        self.assertIn("a glide stays in one source", self.refused(self.sb(two, sources=["main", "b"]), names=("a", "b")))
        self.assertIn('"zzz" is not one of the storyboard\'s sources', self.refused(self.sb([{"block": "shot", "beats": 3, "src": "zzz"}])))
        self.assertIn('"b" is not in the job', self.refused(self.sb([{"block": "shot", "beats": 3}], sources=["main", "b"])))

    def test_a_video_source_is_designed_for_but_not_built(self):
        st = self.style()
        ph, an = self.photo("a", st)
        bad = {"b": {"photo": ph, "analysis": an, "kind": "video"}}
        sb = self.sb([{"block": "shot", "beats": 3, "src": "b"}], sources=["main", "b"])
        with self.assertRaises(StoryboardError) as cm:
            resolve(sb, an, st, ph, SHOP, sources=bad)
        self.assertIn('"video" is not supported yet', " ".join(cm.exception.problems))
        job = {"storyboard": sb, "analysis": an, "photo": self.paths["a"], "shop": dict(SHOP, look={"pack": "grill"}), "sources": {"b": {"photo": self.paths["b"], "analysis": an, "kind": "video"}}}
        with self.assertRaises(StoryboardError) as cm:
            build(job)
        self.assertIn("not supported yet", " ".join(cm.exception.problems))
        self.assertEqual(SRC.SOURCE_KINDS, ("photo",))

    def test_the_renderer_draws_each_shot_from_its_source(self):
        sb = self.sb([{"block": "shot", "beats": 4, "src": "main", "crop": FULL}, {"block": "shot", "beats": 4, "src": "b", "crop": FULL}],
                     sources=["main", "b"], grade="off")
        an = analysis_for(1500, 1500)
        job = {"storyboard": sb, "analysis": an, "photo": self.paths["a"], "shop": dict(SHOP, look={"pack": "grill"}), "sources": {"b": {"photo": self.paths["b"], "analysis": an}}}
        R = build(job)
        cv = Canvas()
        t1, t2 = R.tl["scenes"][1]["start"] + 1.2, R.tl["scenes"][2]["start"] + 1.2
        top = lambda t: cv.frame(R, t)[40:200, 40:1040, :3].reshape(-1, 3).mean(axis=0)
        a, b = top(t1), top(t2)
        self.assertGreater(a[0], a[2])                                       # photo a: warm brown
        self.assertGreater(b[2], b[0])                                       # photo b: blue

    # ---- the grade ----
    def test_the_grade_pulls_photos_toward_the_packs_look_and_each_other(self):
        st = self.style("grill")
        g = SRC.grade_of(st, {"sources": ["main", "b"]})
        dark = Image.fromarray(np.full((200, 200, 3), (90, 60, 40), np.uint8))               # a dark warm photo ...
        bright = Image.fromarray(np.full((200, 200, 3), (225, 215, 200), np.uint8))          # ... and a bright, nearly neutral one
        d0, b0 = GR.measure(dark), GR.measure(bright)
        d1, b1 = GR.measure(GR.apply(dark, d0, g)), GR.measure(GR.apply(bright, b0, g))
        self.assertLess(abs(d1["luma"] - b1["luma"]), abs(d0["luma"] - b0["luma"]))
        self.assertLess(abs(d1["warmth"] - b1["warmth"]), abs(d0["warmth"] - b0["warmth"]))
        t = g["target"]
        self.assertLess(abs(d1["luma"] - t["luma"]), abs(d0["luma"] - t["luma"]))
        self.assertLess(abs(b1["luma"] - t["luma"]), abs(b0["luma"] - t["luma"]))

    def test_the_grade_is_a_nudge_not_a_repaint(self):
        st = self.style("grill")
        g = SRC.grade_of(st, {"sources": ["main", "b"]})
        near_black = Image.fromarray(np.full((100, 100, 3), (8, 8, 10), np.uint8))
        k = GR.correction(GR.measure(near_black), g["target"], g["how"])
        c = g["how"]["clamp"]
        self.assertTrue(c["gamma"][0] <= k["gamma"] <= c["gamma"][1] and abs(k["warmth"]) <= c["warmth"] and c["saturation"][0] <= k["saturation"] <= c["saturation"][1])
        same = Image.fromarray(np.full((100, 100, 3), (150, 100, 60), np.uint8))
        out = GR.apply(same, GR.measure(same), {"target": GR.measure(same) | {"vignette": 0}, "how": g["how"]})
        self.assertLess(np.abs(np.asarray(out, int) - np.asarray(same, int)).max(), 3)        # already on target: unchanged

    def test_no_grade_means_the_same_pixels_as_before(self):
        st = self.style()
        im = Image.open(self.paths["a"]).convert("RGB")
        ext, _ = fit_916(im, analysis_for(1500, 1500).get("extend"), st["photo_finish"])
        p = Photo(self.paths["a"], analysis_for(1500, 1500), st["photo_finish"])
        self.assertTrue(np.array_equal(np.asarray(p.pil.convert("RGB")), np.asarray(ext)))
        graded = Photo(self.paths["a"], analysis_for(1500, 1500), st["photo_finish"], SRC.grade_of(st, {"sources": ["main", "b"]}))
        self.assertFalse(np.array_equal(np.asarray(graded.pil.convert("RGB")), np.asarray(ext)))

    def test_the_vignette_is_drawn_over_every_shot_only_with_a_grade(self):
        an = analysis_for(1500, 1500)
        two = [{"block": "shot", "beats": 4, "src": "main"}, {"block": "shot", "beats": 4, "src": "b"}]

        def corner(grade):
            sb = self.sb(two, sources=["main", "b"], grade=grade)
            job = {"storyboard": sb, "analysis": an, "photo": self.paths["a"], "shop": dict(SHOP, look={"pack": "grill"}), "sources": {"b": {"photo": self.paths["a"], "analysis": an}}}
            R = build(job)
            t = R.tl["scenes"][1]["start"] + 1.0
            f = Canvas().frame(R, t)
            return f[10:60, 10:60, :3].mean(), f[900:1000, 440:640, :3].mean()
        on, off = corner("pack"), corner("off")
        self.assertLess(on[0], off[0] - 5)                                   # the corner is darker with the pack's vignette
        self.assertLess(abs(on[1] - off[1]), 40)                              # the middle is not (only the colour nudge)

    # ---- cuts, beats, the loosened rules ----
    def test_scenes_are_cut_on_the_beat_and_a_cut_is_the_default(self):
        for pack in ("grill", "home", "sweets"):
            tl = self.resolve(self.sb([{"block": "shot", "beats": 2, "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 3, "crop": [600, 0, 1500, 1600]},
                                      {"block": "shot", "beats": 2, "crop": [300, 400, 1200, 2000]}], pack=pack), pack=pack)
            beat, g0 = tl["beat"], tl["beat_start"]
            for s in tl["scenes"][1:]:
                k = (s["start"] - g0) / beat
                self.assertAlmostEqual(k, round(k), 3, msg=pack)
            self.assertEqual([t["type"] for t in tl["transitions"]], ["cut", "cut", "cut"])         # no "in": a cut, in every pack

    def test_an_off_beat_scene_is_refused(self):
        why = self.refused(self.sb([{"block": "shot", "dur": 1.2}]))
        self.assertIn("off the grill pack's beat", why)

    def test_a_shot_may_be_as_short_as_the_pack_allows_and_not_shorter(self):
        ms = self.style("grill")["multishot"]
        self.assertEqual(ms["pack"]["min_beats"], 1)
        self.assertTrue(self.resolve(self.sb([{"block": "shot", "beats": 1}, {"block": "shot", "beats": 1, "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 3}]))["scenes"])
        why = self.refused(self.sb([{"block": "shot", "beats": 1}, {"block": "shot", "beats": 3}], pack="home"), pack="home")
        self.assertIn("at least 2 beats", why)                               # home: 2 beats = 1.2 s
        self.assertIn("at most 8 beats", self.refused(self.sb([{"block": "shot", "beats": 9}, {"block": "shot", "beats": 3}], pack="home"), pack="home"))

    def test_more_than_eight_scenes_and_more_than_two_of_a_block_are_fine_in_version_3(self):
        crops = [[x, y, x + 900, y + 1600] for x, y in [(0, -100), (600, 400), (300, 100), (0, 480), (600, -200), (300, 480)]]      # six different views ...
        order = [2, 1, 4, 3, 2, 3, 5, 0, 1, 5, 0, 4]                                                                              # ... twice each, never the same twice in a row
        tl = self.resolve(self.sb([{"block": "shot", "beats": 2, "crop": crops[k]} for k in order], end=11))
        self.assertEqual(len(tl["scenes"]), 14)                              # version 2 stops at 8 scenes
        self.assertIn("scenes: 30, allowed 3-24", self.refused(self.sb([{"block": "shot", "beats": 2}] * 28, end=11)))

    def test_a_jump_cut_and_an_overused_framing_are_refused(self):
        why = self.refused(self.sb([{"block": "shot", "beats": 3, "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 3, "crop": [10, 5, 905, 1595]}]))
        self.assertIn("the same framing twice in a row", why)
        a, b, c = [0, 0, 900, 1600], [600, 0, 1500, 1600], [300, 400, 1200, 2000]
        why = self.refused(self.sb([{"block": "shot", "beats": 2, "crop": x} for x in (a, b, a, b, a)], end=10))
        self.assertIn("used 3 times", why)
        self.assertTrue(self.resolve(self.sb([{"block": "shot", "beats": 2, "crop": x} for x in (a, b, a, c, b, c)], end=11)))

    def test_transition_kinds_stay_at_two_and_a_glide_needs_one_source(self):
        shots = [{"block": "shot", "beats": 3, "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 3, "crop": [600, 0, 1500, 1600], "in": "push"},
                 {"block": "shot", "beats": 3, "crop": [300, 400, 1200, 2000], "in": "zoom"}, {"block": "shot", "beats": 3}]
        self.assertIn("transitions: 3 kinds", self.refused(self.sb(shots)))
        glide = self.resolve(self.sb([{"block": "shot", "beats": 3, "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 4, "crop": [600, 0, 1500, 1600], "in": "move"}]))
        self.assertEqual(len(glide["shots"]), 2)                             # the hook, then one camera for shots 1 and 2 (the glide) and the end card
        self.assertEqual(glide["shots"][1]["scenes"], [1, 2, 3])

    def test_cut_is_allowed_in_every_pack_but_the_packs_other_transitions_stay_theirs(self):
        sweets = [{"block": "shot", "beats": 3, "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 3, "crop": [600, 0, 1500, 1600], "in": "leak"}]
        self.assertTrue(self.resolve(self.sb(sweets, pack="sweets"), pack="sweets"))
        self.assertIn("the sweets pack's transitions are", self.refused(self.sb([{"block": "shot", "beats": 3}, {"block": "shot", "beats": 3, "in": "push"}], pack="sweets"), pack="sweets"))

    # ---- moves and punch-ins ----
    def test_moves_push_pull_hold(self):
        tl = self.resolve(self.sb([{"block": "shot", "beats": 4, "crop": [0, 0, 900, 1600], "move": "push"}, {"block": "shot", "beats": 4, "crop": [600, 0, 1500, 1600], "move": "hold"},
                                  {"block": "shot", "beats": 4, "crop": [300, 400, 1200, 2000], "move": "pull"}]))
        zs = lambda i: [k[1] for k in tl["shots"][i]["keys"]]
        self.assertLess(zs(1)[0], zs(1)[1])                                  # push: in
        self.assertEqual(len(zs(2)), 1)                                      # hold: one key
        self.assertGreater(zs(3)[0], zs(3)[1])                               # pull: out, and it ends on the framing
        self.assertAlmostEqual(zs(3)[1], tl["framing"]["3"]["zoom"], 4)
        self.assertIn("moves hold or push or pull", self.refused(self.sb([{"block": "shot", "beats": 3, "move": "drift"}])))

    def test_a_punch_in_snaps_on_the_beat_and_uses_the_packs_punch(self):
        tl = self.resolve(self.sb([{"block": "shot", "beats": 3, "crop": FULL, "punch": 2}, {"block": "shot", "beats": 3, "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 3, "crop": [600, 0, 1500, 1600]}]))
        p = tl["punches"][0]
        beat = tl["beat"]
        s = tl["scenes"][1]["start"]
        self.assertEqual(p["steps"], [round(s + beat, 6), round(s + 2 * beat, 6)])      # on the beats after the cut
        self.assertEqual(len(tl["flashes"]), 2)                                         # the pack's punch-in flash
        self.assertTrue(any(e["why"].startswith("punch-in step") for e in tl["sfx"]))
        self.assertEqual(tl["drop"], 1)                                                  # the drop lands on the first punch-in by default

    def test_a_punch_in_needs_the_packs_blessing_and_room(self):
        self.assertIn("the sweets pack has no punch-in", self.refused(self.sb([{"block": "shot", "beats": 4, "punch": 1, "crop": FULL}], pack="sweets"), pack="sweets"))
        self.assertIn("is its own move", self.refused(self.sb([{"block": "shot", "beats": 4, "punch": 1, "move": "push", "crop": FULL}])))
        self.assertIn("starts on a cut", self.refused(self.sb([{"block": "shot", "beats": 3, "crop": FULL}, {"block": "shot", "beats": 4, "punch": 1, "in": "move", "crop": [150, -583, 1350, 1550]}])))
        self.assertIn("need a photo that allows", self.refused(self.sb([{"block": "shot", "beats": 4, "punch": 2, "crop": [0, 0, 900, 1600]}])))   # 1.67 * 1.3 = 2.17 > 1.8
        three = [{"block": "shot", "beats": 4, "punch": 1, "crop": FULL}, {"block": "shot", "beats": 3, "crop": [0, 0, 900, 1600]}, {"block": "shot", "beats": 4, "punch": 1, "crop": [150, -583, 1350, 1550]},
                 {"block": "shot", "beats": 3, "crop": [300, 400, 1200, 2000]}, {"block": "shot", "beats": 4, "punch": 1, "crop": [75, -583, 1425, 1817]}]
        self.assertIn("at most 2 per video", self.refused(self.sb(three, end=11)))

    def test_text_free_blocks_only(self):
        for b in ("closeup", "overview", "spotlight", "split", "list"):
            self.assertIn("block: one of hook, shot, price, end_card", self.refused(self.sb([{"block": b, "beats": 4}])))
        self.assertIn("no steam", self.refused(self.sb([{"block": "shot", "beats": 3}], overlays=[{"type": "steam"}])))


class SingleRegression(unittest.TestCase):
    """The single-photo path must be what it was before the multi-shot work (commit 870a58a)."""

    def test_every_example_storyboard_resolves_to_the_same_timeline_in_every_pack(self):
        snap = snapshot_v2.snapshot()
        with open(snapshot_v2.FILE, encoding="utf-8") as f:
            want = json.load(f)
        self.assertEqual(sorted(want), sorted(snap))
        self.assertEqual([k for k in want if want[k] != snap[k]], [])
        self.assertGreaterEqual(sum(1 for v in want.values() if v.startswith("ok")), 20)

    def test_the_pixels_of_the_single_photo_path_are_unchanged(self):
        import snapshot_pixels as SP
        if not SP.available():
            self.skipTest("the reference dish (reference-coded-video/dish/gemini.jpg, git-ignored) is not here")
        want = SP.recorded()
        if want["skia"] != SP.skia.__version__:
            self.skipTest("the pixels were recorded with skia %s, this is %s" % (want["skia"], SP.skia.__version__))
        got = SP.snapshot()
        self.assertEqual(sorted(want["frames"]), sorted(got))
        self.assertEqual([k for k in want["frames"] if want["frames"][k] != got[k]], [])

    def test_versions_one_and_two_ignore_the_multishot_menu(self):
        st = load_style("food", {"pack": "grill"})
        self.assertIn("multishot", st)
        self.assertEqual(st["limits"]["scenes"], [3, 8])                      # version 2's own limits are not touched
        self.assertEqual(st["rules"]["min_beats"], 3)
        sb = {"version": 2, "style": "food", "scenes": [{"block": "hook", "dur": 3, "words": ["a"]}, {"block": "shot", "dur": 2}, {"block": "end_card", "dur": 5, "cta": "x"}]}
        with self.assertRaises(StoryboardError) as cm:
            snapshot_v2.resolve(sb, snapshot_v2.ANALYSIS, st, snapshot_v2.FakePhoto(), snapshot_v2.SHOP)
        self.assertIn("scenes[1].block: one of", " ".join(cm.exception.problems))     # "shot" is a version-3 block


class DirectorMulti(DirectorBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.p2 = os.path.join(cls.dir, "plate2.jpg")
        photo(1200, 1800, boxes=((.2, .3, .8, .7),), bg=(60, 70, 90), fg=(90, 170, 110), seed=2).save(cls.p2, quality=92)
        cls.p3 = os.path.join(cls.dir, "plate3.jpg")
        photo(1500, 1000, boxes=((.3, .25, .7, .75),), bg=(230, 220, 190), fg=(190, 70, 50), seed=3).save(cls.p3, quality=92)

    def multi(self, copy_=None, length=20, n=1, pack="grill", **kw):
        items = [self.item()] + [self.item(p) for p in (self.p2, self.p3)[:n - 1]]
        return self.run_direct(copy_=copy_, length=length, items=items, pack=pack, style="multi", **kw)["videos"][0]

    def valid(self, v):
        return engine.Checker(v["photo"], v["analysis"], v["profile"], sources={k: {"path": s["photo"], "analysis": s["analysis"]} for k, s in (v.get("sources") or {}).items()}).resolve(v["storyboard"])

    # ---- the modes ----
    def test_auto_picks_single_for_one_photo_and_multi_for_two_and_the_styles_can_be_forced(self):
        r1 = self.run_direct(length=20, pack="grill")
        self.assertEqual((r1["mode"], len(r1["videos"]), r1["videos"][0]["storyboard"]["version"]), ("single", 1, 2))
        r2 = self.run_direct(length=20, pack="grill", items=[self.item(), self.item(self.p2)])
        self.assertEqual((r2["mode"], len(r2["videos"]), r2["videos"][0]["storyboard"]["version"]), ("multi", 1, 3))
        self.assertEqual(r2["videos"][0]["storyboard"]["sources"], ["main", "b"])
        r3 = self.run_direct(length=20, pack="grill", items=[self.item(), self.item(self.p2)], style="single")
        self.assertEqual((r3["mode"], len(r3["videos"])), ("single", 2))                 # one classic video per photo, as before
        r4 = self.run_direct(length=20, pack="grill", style="multi")
        self.assertEqual((r4["mode"], r4["videos"][0]["storyboard"]["sources"]), ("multi", ["main"]))        # multi-crop of one photo
        self.assertEqual(self.refused(style="movie").code, "bad_style")
        self.assertEqual(r1["videos"][0]["storyboard"], self.run_direct(length=20, pack="grill", style="single")["videos"][0]["storyboard"])

    def test_the_validator_passes_at_12_20_and_40_s_in_every_pack_and_mode(self):
        for pack in ("grill", "home", "sweets"):
            for length in (12, 20, 40):
                for mode, n in (("single", 1), ("multi-crop", 1), ("multi-photo", 2)):
                    with self.subTest(pack=pack, length=length, mode=mode):
                        items = [self.item()] + ([self.item(self.p2)] if n == 2 else [])
                        r = self.run_direct(copy_=BARE if mode == "single" else COPY, length=length, items=items, pack=pack, style="single" if mode == "single" else "multi")
                        for v in r["videos"]:
                            self.assertEqual(self.valid(v), [])
                            if mode != "single":
                                self.assertLessEqual(abs(v["length"]["actual"] - length), 1.75, msg=v["length"])

    def test_multi_photo_uses_every_photo_and_changes_photo_at_the_cuts(self):
        v = self.multi(length=20, n=3)
        used = {s["photo"] for s in v["plan"]["shots"]} | {v["plan"]["hook"]["photo"]}
        self.assertEqual(used, {0, 1, 2})
        photos = [v["plan"]["hook"]["photo"]] + [s["photo"] for s in v["plan"]["shots"]]
        self.assertGreaterEqual(sum(1 for a, b in zip(photos, photos[1:]) if a != b), len(photos) - 3)       # nearly every cut changes photo
        self.assertEqual(sorted(v["sources"]), ["b", "c"])
        self.assertEqual(self.valid(v), [])

    def test_multi_crop_of_one_photo_changes_size_and_place_at_the_cuts(self):
        v = self.multi(length=20)
        crops = [v["plan"]["hook"]["crop"]] + [s["crop"] for s in v["plan"]["shots"]]
        self.assertEqual(len({tuple(c) for c in crops}) >= 4, True)
        g = geometry.build(self.item(), P.pack_info("grill")["style"], self.cfg, os.path.join(self.dir, "prep"))
        for a, b in zip(crops, crops[1:]):
            self.assertNotEqual(a, b)
            za, zb = FR.zoom_of(g, a), FR.zoom_of(g, b)
            self.assertTrue(abs(math.log(za / zb)) > 0.03 or math.dist(FR.centre_of(a), FR.centre_of(b)) > 60)

    # ---- pacing ----
    def test_the_drop_cuts_faster_than_the_intro(self):
        for pack in ("grill", "home", "sweets"):
            v = self.multi(length=40, pack=pack, n=2)
            shots = [s for s in v["plan"]["shots"] if s["block"] == "shot"]
            drop = v["plan"]["drop_scene"]
            self.assertIsNotNone(drop, pack)
            intro, fast = shots[0]["beats"], [s["beats"] for i, s in enumerate(v["plan"]["shots"], 1) if i >= drop and s["block"] == "shot"]
            self.assertLess(sum(fast) / len(fast), intro, msg=pack)
            self.assertLessEqual(max(fast), 3)
            info = P.pack_info(pack)
            tl = self.timeline(v, pack)
            self.assertEqual(tl["music"]["drop_scene"], drop)                   # the music drops where the fast cutting starts
            self.assertAlmostEqual(tl["music"]["drop"], tl["scenes"][drop]["start"], 3)
            lo, hi = MU.engine_shot_range(info)
            self.assertTrue(all(lo <= s["beats"] <= hi for s in shots))

    def timeline(self, v, pack):
        st = load_style("food", v["profile"]["videoLook"])
        ph = {"main": (Photo(v["photo"], v["analysis"], st["photo_finish"]), v["analysis"])}
        src = {k: {"photo": Photo(s["photo"], s["analysis"], st["photo_finish"]), "analysis": s["analysis"], "kind": "photo"} for k, s in (v["sources"] or {}).items()}
        return resolve(v["storyboard"], v["analysis"], st, ph["main"][0], shop_from_profile(v["profile"]), sources=src or None)

    def test_the_hook_comes_first_the_end_card_last_and_every_cut_lands_on_the_beat(self):
        for pack in ("grill", "home", "sweets"):
            v = self.multi(length=20, pack=pack, n=2)
            sc = v["storyboard"]["scenes"]
            self.assertEqual((sc[0]["block"], sc[-1]["block"]), ("hook", "end_card"))
            tl = self.timeline(v, pack)
            self.assertGreaterEqual(tl["scenes"][1]["start"], 2.4)              # the hook shot: 2.4 s or more (the engine's minimum)
            self.assertEqual([s["block"] for s in tl["scenes"]].count("end_card"), 1)
            for s in tl["scenes"][1:]:
                k = (s["start"] - tl["beat_start"]) / tl["beat"]
                self.assertAlmostEqual(k, round(k), 3, msg=(pack, s))

    def test_the_new_shortest_valid_length(self):
        out, olds = {}, {}
        for pack in ("grill", "home", "sweets"):
            info = P.pack_info(pack)
            for label, copy_ in (("plain", BARE), ("price+offer", COPY)):
                text = T.place(T.read_copy(copy_, self.cfg), info["style"], self.cfg)
                s = MU.shortest(info, text, self.cfg)
                out[(pack, label)] = s
                self.assertGreaterEqual(s, info["style"]["limits"]["total"][0])
                v = self.multi(copy_=copy_, length=s, pack=pack)                  # a video of exactly that length is valid, with no length warning
                self.assertEqual(self.valid(v), [])
                self.assertLessEqual(abs(v["length"]["actual"] - s), 1.0, msg=(pack, label))
                self.assertFalse(any("shortest video" in w for w in v["warnings"]))
                if s > 9.5:                                                       # asked for less: the shortest it can, and it says so
                    short = self.multi(copy_=copy_, length=8, pack=pack)
                    self.assertEqual(self.valid(short), [])
                    self.assertTrue(any("The shortest video" in w for w in short["warnings"]), msg=(pack, label))
                old = self.run_direct(copy_=copy_, length=8, pack=pack, style="single")["videos"][0]["length"]["actual"]    # the same texts, the classic video
                self.assertLessEqual(s, old + 1e-6, msg=(pack, label))                                                   # the new menu never needs more
                olds[(pack, label)] = old
        self.assertLess(out[("grill", "price+offer")], 11.5)                      # below the old 11.5-15 s floor
        self.assertLess(out[("home", "price+offer")], 15)
        self.assertLessEqual(out[("grill", "plain")], 8.5)
        print("\nshortest multi-shot video (s):", {"%s %s" % k: v for k, v in out.items()})
        print("shortest single-photo video (s):", {"%s %s" % k: v for k, v in olds.items()})

    # ---- text ----
    def test_the_text_rule_holds_in_every_multi_storyboard(self):
        given = T.read_copy(COPY, self.cfg)
        runs = [("grill", 1, 20), ("home", 2, 20), ("sweets", 1, 20), ("grill", 1, 12), ("grill", 2, 40)]
        for pack, n, length in runs:
            v = self.multi(length=length, pack=pack, n=n)
            sb = v["storyboard"]
            self.assertEqual(T.text_violations(sb, given), [])
            for s in _strings(sb):
                self.assertTrue(any(s in a for a in given.values()), msg=(pack, s))
            self.assertEqual(sb["typed"], "\n".join(given[k] for k in T.FIELDS if k in given))

    def test_a_price_and_an_offer_only_when_typed(self):
        v = self.multi(copy_=BARE, length=20)
        blocks = [s["block"] for s in v["storyboard"]["scenes"]]
        self.assertNotIn("price", blocks)
        self.assertEqual([o["type"] for o in v["storyboard"]["overlays"]], ["watermark"])
        self.assertFalse(any(k in json.dumps(v["storyboard"], ensure_ascii=False) for k in ("٧٠٠٠", "عرض تجريبي")))
        w = self.multi(copy_=COPY, length=20)
        self.assertEqual([s["block"] for s in w["storyboard"]["scenes"]].count("price"), 1)
        self.assertIn("ribbon", [o["type"] for o in w["storyboard"]["overlays"]])
        self.assertEqual(w["storyboard"]["scenes"][-2]["price"], "٧٠٠٠")                    # the price scene is last before the end card
        self.assertEqual(w["storyboard"]["scenes"][-2]["unit"], "دينار")

    # ---- text zones ----
    def test_text_is_kept_off_the_dish_in_the_hook_the_price_and_the_ribbon(self):
        v = self.multi(length=20, pack="grill")
        g = geometry.build(self.item(), P.pack_info("grill")["style"], self.cfg, os.path.join(self.dir, "prep"))
        allow = self.cfg["director"]["multi"]["zones"]["allow_frac"]
        hook_zone = FR.zone_rects(self.cfg, "hook", v["plan"]["hook_style"], True)
        self.assertLessEqual(FR.covered(FR.subject_screen(g, v["plan"]["hook"]["crop"]), hook_zone), allow)
        for i, s in enumerate(v["plan"]["shots"], 1):
            if s["block"] == "price":
                self.assertLessEqual(FR.covered(FR.subject_screen(g, s["crop"]), FR.zone_rects(self.cfg, "price")), allow)
            if i == v["plan"]["ribbon_scene"] and s["block"] == "shot":
                self.assertLessEqual(FR.covered(FR.subject_screen(g, s["crop"]), FR.zone_rects(self.cfg, "ribbon")), allow)
        self.assertFalse(any("covers part of the dish" in w for w in v["warnings"]))

    def test_a_dish_that_fills_the_frame_gets_a_warning_not_a_silent_overlap(self):
        full = os.path.join(self.dir, "fill.jpg")
        photo(1080, 1920, boxes=((.02, .02, .98, .98),), bg=(120, 90, 60), fg=(200, 120, 60)).save(full, quality=92)
        v = self.run_direct(items=[self.item(full, vision={"bbox": {"x0": .02, "y0": .02, "x1": .98, "y1": .98}})], length=20, pack="grill", style="multi")["videos"][0]
        self.assertTrue(any("covers part of the dish" in w for w in v["warnings"]))
        self.assertEqual(self.valid(v), [])

    # ---- the frames ----
    def test_frames_are_integer_windows_inside_the_photo_and_inside_its_limit(self):
        g = geometry.build(self.item(), P.pack_info("grill")["style"], self.cfg, os.path.join(self.dir, "prep"))
        fs, _ = FR.frame_set(g, self.cfg, 0)
        self.assertEqual([f["name"] for f in fs][:3], ["full", "mid", "tight"])
        w, eh, oy = FR.fitted(g)
        for f in fs:
            c = FR.window(g, f["z"], *f["centre"])
            self.assertTrue(all(isinstance(x, int) for x in c))
            self.assertTrue(0 <= c[0] < c[2] <= w and 0 <= c[1] + oy and c[3] + oy <= eh)
            self.assertLessEqual(FR.zoom_of(g, c), g["zmax"])
            self.assertAlmostEqual(FR.zoom_of(g, c), f["zoom"], 2)
        self.assertEqual(len({(round(f["zoom"], 1), round(f["centre_c"][0] / 100), round(f["centre_c"][1] / 100)) for f in fs}), len(fs))      # no two the same view

    def test_a_soft_photo_is_used_in_wide_views_only(self):
        soft = self.item(check=dict(PC_SOFT))
        self.assertTrue(MU.wide_only(soft, self.cfg))
        v = self.run_direct(items=[soft], length=20, pack="grill", style="multi")["videos"][0]
        self.assertTrue(all(s["frame"].split(":")[1] in ("full", "mid") for s in v["plan"]["shots"]))
        self.assertTrue(any("only used in wide views" in w for w in v["warnings"]))
        self.assertFalse(MU.wide_only(self.item(), self.cfg))

    # ---- refusals, as before, in multi mode ----
    def test_the_refusals_still_hold(self):
        two = lambda **kw: [self.item(), self.item(self.p2, **kw)]
        self.assertEqual(self.refused(items=two(vision={"is_food": False}), style="multi").code, "not_food")
        e = self.refused(items=two(vision={"category": "unknown"}), style="multi")
        self.assertEqual(e.code, "unknown_category")
        self.assertEqual(self.run_direct(items=two(vision={"category": "unknown"}), pack="grill", style="multi")["pack"], "grill")
        self.assertEqual(self.refused(items=two(vision={"category": "sweets"}), style="multi").code, "mixed_categories")
        bad = dict(PC_SOFT, status="fail", summary="blurry")
        self.assertEqual(self.refused(items=[self.item(), self.item(self.p2, check=bad)], style="multi").code, "photo_failed")
        self.assertEqual(self.refused(copy_={"shop_name": "x"}, style="multi").code, "missing_text")
        self.assertEqual(self.refused(pack="pizza", style="multi").code, "bad_pack")
        tiny = os.path.join(self.dir, "tiny.jpg")
        photo(600, 900).save(tiny)
        self.assertEqual(self.refused(items=[self.item(), self.item(tiny)], style="multi").code, "photo_too_small")
        self.assertEqual(self.refused(length=60, style="multi").code, "bad_length")

    # ---- the LLM layer ----
    def raw_of(self, plan):
        shots = [s for s in plan["shots"] if s["block"] == "shot"]
        price = next((s for s in plan["shots"] if s["block"] == "price"), None)
        return {"hook_style": plan["hook_style"], "hook_beats": plan["hook_beats"], "hook_frame": plan["hook"]["frame"],
                "shots": [{"frame": s["frame"], "beats": s["beats"], "move": s["move"], "transition": s["transition"]} for s in shots],
                "price_beats": price["beats"] if price else None, "end_card": plan["end_card"], "end_beats": plan["end_beats"],
                "ribbon_shot": plan["ribbon_scene"], "drop_shot": plan["drop_scene"],
                "punch_shot": next((i for i, s in enumerate(plan["shots"], 1) if s["punch"]), None)}

    def with_groq(self, *responses, **kw):
        t = FakeGroq(*responses)
        kw.setdefault("pack", "grill")
        kw.setdefault("style", "multi")
        return t, self.run_direct(use_llm=True, transport=t, **kw)

    def test_a_valid_llm_plan_is_used_and_cached_and_never_sees_or_writes_text(self):
        base = self.multi(length=20)
        raw = self.raw_of(base["plan"])
        t, r = self.with_groq(ok(raw))
        v = r["videos"][0]
        self.assertEqual((v["source"], v["cached"], len(t.calls)), ("llm", False, 1))
        self.assertEqual(self.valid(v), [])
        sent = json.dumps(t.calls[0]["payload"], ensure_ascii=False)
        for value in COPY.values():
            self.assertNotIn(value, sent)
        facts = json.loads(t.calls[0]["payload"]["messages"][1]["content"].split("\n", 1)[1])
        self.assertEqual(facts["owner_gave"], {"price": True, "offer": True})
        self.assertIn("0:full", facts["views"])
        self.assertNotIn("crop", sent)                                              # it names views, it never gives coordinates
        self.assertEqual(T.text_violations(v["storyboard"], T.read_copy(COPY, self.cfg)), [])
        t2, again = self.with_groq()                                                 # same inputs: no second call
        self.assertEqual((t2.calls, again["videos"][0]["cached"], again["videos"][0]["storyboard"]), ([], True, v["storyboard"]))

    def test_new_words_of_the_same_shape_reuse_the_llm_plan_and_a_new_shape_asks_again(self):
        raw = self.raw_of(self.multi(length=20)["plan"])
        self.with_groq(ok(raw))
        for field, value in (("headline", "طعم حلو"), ("cta", "تعال هسه"), ("shop_name", "مطعم الريان")):
            given = dict(COPY, **{field: value})
            t, r = self.with_groq(copy_=given)                                          # (no answer queued: a call would fail)
            v = r["videos"][0]
            self.assertEqual((t.calls, v["cached"], v["source"]), ([], True, "llm"), msg=field)
            self.assertEqual(self.valid(v), [], msg=field)
            self.assertEqual(T.text_violations(v["storyboard"], T.read_copy(given, self.cfg)), [], msg=field)
        no_price = {k: x for k, x in COPY.items() if k != "price"}
        t, r = self.with_groq(ok(self.raw_of(self.multi(length=20, copy_=no_price)["plan"])), copy_=no_price)
        self.assertEqual((len(t.calls), r["videos"][0]["cached"]), (1, False))

    def test_garbage_from_the_llm_falls_back_to_the_baseline_and_says_so(self):
        t, r = self.with_groq(ok("a lovely video!"), ok("{}"))
        v = r["videos"][0]
        self.assertEqual((v["source"], len(t.calls)), ("fallback", 2))
        self.assertIn("invalid_output", v["fallback_reason"])
        self.assertTrue(any("deterministic baseline" in w for w in v["warnings"]))
        self.assertEqual(self.valid(v), [])
        self.assertEqual(v["storyboard"]["version"], 3)

    def test_a_plan_that_breaks_the_rules_is_sent_back_once_then_the_baseline(self):
        raw = self.raw_of(self.multi(length=20)["plan"])
        bad = dict(raw, shots=[dict(raw["shots"][0], frame="0:nope")] + raw["shots"][1:])
        t, r = self.with_groq(ok(bad), ok(raw))
        self.assertEqual((r["videos"][0]["source"], len(t.calls)), ("llm", 2), msg=r["videos"][0]["fallback_reason"])
        self.assertIn("0:nope", t.calls[1]["payload"]["messages"][3]["content"].replace("'", ""))
        short = dict(raw, shots=raw["shots"][:1])
        t, r = self.with_groq(ok(short), ok(short), use_cache=False)
        self.assertEqual((r["videos"][0]["source"], len(t.calls)), ("fallback", 2))

    # ---- outputs and the CLI ----
    def test_outputs_for_a_multi_photo_video_list_the_other_photos(self):
        r = self.run_direct(length=20, pack="grill", items=[self.item(), self.item(self.p2)])
        folders = write_outputs(r, os.path.join(self.dir, "o"))
        d = next(iter(folders.values()))
        listing = json.load(open(os.path.join(d, "sources.json"), encoding="utf-8"))
        self.assertEqual(list(listing), ["b"])
        self.assertTrue(os.path.isfile(listing["b"]["photo"]) and os.path.isfile(os.path.join(d, "b.analysis.json")))
        self.assertIn("style: multi", summary(r))
        one = write_outputs(self.run_direct(length=20, pack="grill"), os.path.join(self.dir, "o1"))
        self.assertFalse(os.path.exists(os.path.join(next(iter(one.values())), "sources.json")))      # a single-photo video: nothing new

    def test_the_cli_has_a_style_option(self):
        import contextlib
        import io
        cp = os.path.join(self.dir, "copy.json")
        json.dump(COPY, open(cp, "w", encoding="utf-8"), ensure_ascii=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = CLI.main([self.photo_path, self.p2, "--copy", cp, "--length", "12", "--pack", "grill", "--no-llm", "--style", "multi", "--out", os.path.join(self.dir, "cli")],
                            transport=FakeGroq(ok(VISION), ok(VISION)), sleep=self.sleeps.append)
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("style: multi", out.getvalue())
        self.assertTrue(os.path.isfile([l[len("storyboard: "):] for l in out.getvalue().splitlines() if l.startswith("storyboard: ")][0]))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(CLI.main([self.photo_path, "--copy", cp, "--length", "12", "--style", "movie"]), 3)


def _strings(sb):
    out = []

    def walk(o, key=None):
        if isinstance(o, str):
            if key not in STRUCTURAL:
                out.append(o)
        elif isinstance(o, dict):
            for k, v in o.items():
                walk(v, k)
        elif isinstance(o, list):
            for v in o:
                walk(v, key)
    walk(sb)
    return out


def _soft_check():
    from studio import config as CFG, photo_check as PC
    p = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
    p.close()
    photo(1400, 1400, boxes=((.25, .25, .75, .75),), bg=(120, 90, 60), fg=(200, 120, 60)).save(p.name, quality=92)
    r = PC.check(p.name, CFG.load())
    os.unlink(p.name)
    r = dict(r, status="warn", summary="soft", reasons=[{"code": "soft", "level": "warn"}])
    return r


PC_SOFT = _soft_check()


if __name__ == "__main__":
    unittest.main()
