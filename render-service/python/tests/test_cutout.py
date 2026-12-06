# Unit tests of the cut-out look: the cut-out step and its quality gate (generated images with known subjects and masks, the model replaced by
# a function that returns the known mask), the stage (backgrounds, parallax, entrances), the engine's version-4 storyboards, and the director's
# --look (fallback, refusal, backgrounds, camera, the text rule, 12 / 20 / 40 s in every pack). No real photo, no model, no network.
#   cd render-service/python && <venv python> -m unittest tests.test_cutout
import copy
import json
import math
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
import skia  # noqa: E402
from PIL import Image  # noqa: E402
from storyboard import stage as ST  # noqa: E402
from storyboard.gfx import H, W  # noqa: E402
from storyboard.photo import Camera, draw_photo  # noqa: E402
from storyboard.timeline import load_style, resolve, shop_from_profile  # noqa: E402
from storyboard.video import build  # noqa: E402
from studio import config as CFG, cutout as CUT  # noqa: E402
from studio.director import DirectorRefusal, cutout_look as CL, engine, text as T  # noqa: E402
from test_director import BARE, COPY, DirectorBase  # noqa: E402
from test_studio import FakeGroq, ok, photo  # noqa: E402

PACKS = ("home", "grill", "sweets")
BOX = (.25, .25, .75, .75)                # where test_studio.photo() puts its subject


def ellipse(w, h, box=BOX, soft=3.0):
    """A float mask 0-1 of an ellipse inside `box` (fractions), its edge `soft` pixels wide."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = (box[0] + box[2]) / 2 * w, (box[1] + box[3]) / 2 * h
    rx, ry = (box[2] - box[0]) / 2 * w, (box[3] - box[1]) / 2 * h
    d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    return np.clip((1 - d) * min(rx, ry) / soft + 0.5, 0, 1)


def fake_model(box=BOX):
    return lambda im, S: ellipse(im.width, im.height, box)


class Gate(unittest.TestCase):
    """metrics() and judge() on masks whose shape is known."""

    @classmethod
    def setUpClass(cls):
        cls.S = CFG.load()["cutout"]
        cls.G = cls.S["gate"]

    def verdict(self, a, vision=None):
        m = CUT.metrics(a, vision, self.G)
        return m, [c for c, _ in CUT.judge(m, self.G)]

    def test_a_clean_dish_passes(self):
        m, why = self.verdict(ellipse(800, 800))
        self.assertEqual(why, [])
        self.assertTrue(0.15 < m["coverage"] < 0.4 and m["pieces"] == 1 and m["frame_touch"] == 0 and m["haze"] < 0.1)

    def test_a_speck_of_a_subject_is_too_small(self):
        self.assertIn("cutout_too_small", self.verdict(ellipse(800, 800, (.45, .45, .55, .55)))[1])

    def test_a_subject_that_fills_the_photo_is_too_big(self):
        self.assertIn("cutout_too_big", self.verdict(np.ones((800, 800), np.float32) * (ellipse(800, 800, (-.1, -.1, 1.1, 1.1)) > 0.5))[1])

    def test_half_see_through_haze_fails(self):
        a = ellipse(800, 800) * 0.5
        m, why = self.verdict(a)
        self.assertIn("cutout_haze", why)

    def test_a_dish_cut_by_the_frame_fails(self):
        self.assertIn("cutout_touches_frame", self.verdict(ellipse(800, 800, (.1, .3, 1.15, .8)))[1])

    def test_three_separate_pieces_fail(self):
        a4 = np.maximum.reduce([ellipse(800, 800, (.02, .1, .2, .3)), ellipse(800, 800, (.28, .1, .46, .3)), ellipse(800, 800, (.54, .1, .72, .3)),
                                ellipse(800, 800, (.8, .1, .98, .3)), ellipse(800, 800, (.2, .5, .8, .9))])
        self.assertIn("cutout_pieces", self.verdict(a4)[1])

    def test_a_ragged_outline_fails(self):
        yy, xx = np.mgrid[0:800, 0:800].astype(np.float32)
        ang = np.arctan2(yy - 400, xx - 400)
        r = 220 * (1 + 0.28 * np.sign(np.sin(14 * ang)))
        a = (np.hypot(yy - 400, xx - 400) < r).astype(np.float32)
        m, why = self.verdict(a)
        self.assertTrue({"cutout_ragged", "cutout_hollow"} & set(why), (m, why))

    def test_a_c_shaped_cutout_is_hollow(self):
        a = ellipse(800, 800, (.1, .1, .9, .9))
        a[250:550, 400:] = 0
        self.assertIn("cutout_hollow", self.verdict(a)[1])

    def test_a_cutout_away_from_the_dish_the_vision_step_saw_fails(self):
        v = {"bbox": {"x0": 0.05, "y0": 0.05, "x1": 0.3, "y1": 0.3}}
        self.assertIn("cutout_off_focus", self.verdict(ellipse(800, 800), v)[1])
        v = {"bbox": {"x0": 0.2, "y0": 0.2, "x1": 0.8, "y1": 0.8}}
        self.assertNotIn("cutout_off_focus", self.verdict(ellipse(800, 800), v)[1])

    def test_every_reason_has_a_message_that_formats(self):
        cfg = CFG.load()
        for code, vals in (("cutout_too_small", {"percent": 3}), ("cutout_too_big", {"percent": 90}), ("cutout_haze", {"percent": 40}), ("cutout_touches_frame", {"percent": 9}),
                           ("cutout_pieces", {"pieces": 4}), ("cutout_ragged", {"value": 4.2}), ("cutout_hollow", {"percent": 50}), ("cutout_off_focus", {"covered": 10, "inside": 20}),
                           ("cutout_unavailable", {}), ("cutout_unreadable", {})):
            self.assertTrue(CFG.message(cfg, "director_" + code, **vals))


class Step(unittest.TestCase):
    """cut(): the model (replaced), the refinement, the cache, the failures."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = mock.patch.dict(os.environ, {"STUDIO_CACHE_DIR": os.path.join(self.tmp.name, "cache")})
        self.cache.start()
        self.addCleanup(self.cache.stop)
        self.path = os.path.join(self.tmp.name, "dish.jpg")
        photo(800, 800, boxes=(BOX,), bg=(120, 90, 60), fg=(200, 60, 40)).save(self.path, quality=95)
        self.cfg = CFG.load()

    def test_a_clean_subject_is_cut_out_with_a_soft_edge_and_the_gate_says_yes(self):
        with mock.patch.object(CUT, "run_model", fake_model()):
            r = CUT.cut(self.path, self.cfg)
        self.assertTrue(r["ok"], r["reasons"])
        im = Image.open(r["png"])
        self.assertEqual(im.mode, "RGBA")
        a = np.asarray(im.getchannel("A"))
        x0, y0, x1, y1 = r["crop"]
        self.assertLess(abs((x1 - x0) - 400), 40)                       # the crop is the subject (400 px) plus a margin
        self.assertEqual(a[a.shape[0] // 2, a.shape[1] // 2], 255)      # the inside is solid
        self.assertTrue(((a > 10) & (a < 245)).any())                    # the edge is feathered, not a hard cut
        self.assertLess(int((a < 5).sum()), a.size * 0.5)

    def test_the_edge_takes_its_colour_from_inside_the_dish_not_from_the_table(self):
        with mock.patch.object(CUT, "run_model", fake_model()):
            r = CUT.cut(self.path, self.cfg)
        im = np.asarray(Image.open(r["png"]), np.float32)
        edge = (im[..., 3] > 60) & (im[..., 3] < 200)
        self.assertTrue(edge.any())
        red, blue = im[..., 0][edge].mean(), im[..., 2][edge].mean()
        self.assertGreater(red - blue, 60)                              # the subject is red (200, 60, 40); the table is brown (120, 90, 60)

    def test_a_bad_cutout_says_no_and_gives_no_file(self):
        with mock.patch.object(CUT, "run_model", fake_model((.45, .45, .5, .5))):
            r = CUT.cut(self.path, self.cfg)
        self.assertFalse(r["ok"])
        self.assertIsNone(r["png"])
        self.assertEqual(r["reasons"][0][0], "cutout_too_small")

    def test_the_masks_are_cached_by_the_photo_and_the_gate_runs_again_from_them(self):
        m = mock.Mock(side_effect=fake_model())
        with mock.patch.object(CUT, "run_model", m):
            a = CUT.cut(self.path, self.cfg)
            b = CUT.cut(self.path, self.cfg)
            self.assertEqual(m.call_count, 1)
            self.assertFalse(a["cached"])
            self.assertTrue(b["cached"])
            self.assertEqual(a["key"], b["key"])
            tight = copy.deepcopy(self.cfg)
            tight["cutout"]["gate"]["coverage"] = [0.5, 0.9]            # a threshold change needs no new model run
            c = CUT.cut(self.path, tight)
            self.assertEqual(m.call_count, 1)
            self.assertEqual(c["reasons"][0][0], "cutout_too_small")
            CUT.cut(self.path, self.cfg, cache=False)
            self.assertEqual(m.call_count, 2)

    def test_another_photo_is_another_cache_entry(self):
        other = os.path.join(self.tmp.name, "other.jpg")
        photo(800, 800, boxes=(BOX,), bg=(20, 40, 60), fg=(200, 60, 40), seed=5).save(other, quality=95)
        m = mock.Mock(side_effect=fake_model())
        with mock.patch.object(CUT, "run_model", m):
            CUT.cut(self.path, self.cfg)
            CUT.cut(other, self.cfg)
        self.assertEqual(m.call_count, 2)

    def test_a_missing_model_or_an_unreadable_file_is_a_no_not_a_crash(self):
        with mock.patch.object(CUT, "run_model", side_effect=CUT.CutoutUnavailable("no model")):
            r = CUT.cut(self.path, self.cfg, cache=False)
        self.assertEqual((r["ok"], r["reasons"][0][0]), (False, "cutout_unavailable"))
        junk = os.path.join(self.tmp.name, "junk.jpg")
        with open(junk, "wb") as f:
            f.write(b"not an image")
        self.assertEqual(CUT.cut(junk, self.cfg)["reasons"][0][0], "cutout_unreadable")


def dish_png(path, size=(700, 520)):
    """A made-up dish: an ellipse of a warm colour with a lighter rim, RGBA."""
    w, h = size
    a = ellipse(w, h, (0.02, 0.02, 0.98, 0.98), soft=2.0)
    rim = ellipse(w, h, (0.1, 0.1, 0.9, 0.9), soft=2.0)
    rgb = np.zeros((h, w, 3), np.float32)
    rgb[:] = (205, 130, 55)
    rgb = rgb * rim[..., None] + np.array([210, 210, 215], np.float32) * (1 - rim[..., None])
    Image.fromarray(np.dstack([rgb, a * 255]).astype(np.uint8), "RGBA").save(path)
    return path


class StageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.png = dish_png(os.path.join(cls.tmp.name, "dish.png"))
        cls.cut = Image.open(cls.png).convert("RGBA")
        cls.place = ST.layout(cls.cut.size)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def art(self, pack, variant, seed=1):
        st = load_style("food", {"pack": pack})
        return StageArt(self, st, pack, variant, seed)

    def test_the_dish_stands_inside_its_box_on_a_9_16_stage(self):
        pl = self.place
        self.assertEqual(pl["ph"], round(pl["pw"] * 16 / 9))
        s = W / pl["pw"]
        x0, y0, x1, y1 = pl["x"] * s, pl["y"] * s, (pl["x"] + self.cut.width) * s, (pl["y"] + self.cut.height) * s
        L = ST.config()["layout"]["box"]
        self.assertTrue(L[0] - 2 <= x0 and x1 <= L[2] + 2 and y1 <= L[3] + 2, (x0, y0, x1, y1))
        self.assertAlmostEqual(y1, L[3], delta=2)                      # standing on its bottom edge
        self.assertLessEqual(s, ST.config()["layout"]["max_scale"] + 1e-6)

    def test_a_tiny_cutout_is_not_blown_up_and_a_huge_one_is_fitted(self):
        small, big = ST.layout((200, 150)), ST.layout((3000, 2000))
        self.assertLessEqual(small["scale"], ST.config()["layout"]["max_scale"] + 1e-9)
        self.assertLessEqual(3000 * big["scale"], 900.5)

    def test_every_pack_has_four_or_more_backgrounds_and_they_look_different(self):
        for pack in PACKS:
            vs = ST.variants(pack)
            self.assertGreaterEqual(len(vs), 4, pack)
            small = []
            for v in vs:
                a = self.art(pack, v).bg_np
                small.append(np.asarray(Image.fromarray(a.astype(np.uint8)).resize((54, 96), Image.BILINEAR), np.float32))
            diffs = [float(np.abs(small[i] - small[j]).mean()) for i in range(len(vs)) for j in range(i + 1, len(vs))]
            self.assertGreater(min(diffs), 6.0, (pack, sorted(diffs)[:3]))

    def test_the_same_inputs_draw_the_same_picture(self):
        a, b = self.art("grill", "ember_floor", 5), self.art("grill", "ember_floor", 5)
        self.assertTrue(np.array_equal(a.bg_np, b.bg_np))
        self.assertTrue(np.array_equal(np.asarray(a.fg_pil), np.asarray(b.fg_pil)))

    def test_the_dish_has_a_contact_shadow_and_the_background_takes_its_warmth(self):
        art = self.art("home", "lantern_glow")
        fg = np.asarray(art.fg_pil)
        x0, y0, x1, y1 = art.box
        below = fg[y1:y1 + 25, x0 + (x1 - x0) // 4:x1 - (x1 - x0) // 4, 3]
        self.assertGreater(float(below.mean()), 10)                    # something dark and soft right under the dish
        cool = StageArt(self, load_style("food", {"pack": "home"}), "home", "lantern_glow", 1, cut=self._tinted((120, 160, 230)))
        warm = StageArt(self, load_style("food", {"pack": "home"}), "home", "lantern_glow", 1, cut=self._tinted((240, 140, 60)))
        wb = lambda a: math.log(a.bg_np[..., 0].mean() / a.bg_np[..., 2].mean())
        self.assertGreater(wb(warm), wb(cool))                         # the same background is warmer behind a warm dish

    def _tinted(self, rgb):
        im = np.asarray(self.cut).copy()
        im[..., :3] = rgb
        return Image.fromarray(im, "RGBA")

    def test_the_camera_moves_the_background_less_than_the_dish(self):
        marker = os.path.join(self.tmp.name, "marker.png")
        Image.fromarray(np.dstack([np.full((300, 300, 3), 255, np.uint8), np.full((300, 300), 255, np.uint8)]), "RGBA").save(marker)
        cfg = ST.config()
        cfg["variants"]["home"]["_t"] = {"layers": [{"t": "fill", "c": "#000000"}, {"t": "disc", "at": [0.5, 0.3], "r": 0.04, "c": "#00ff00"}], "particles": [], "shadow": 0, "reflect": 0, "match": 0}
        self.addCleanup(lambda: cfg["variants"]["home"].pop("_t", None))
        pl = ST.layout((300, 300))
        st = load_style("food", {"pack": "home"})
        still = os.path.join(self.tmp.name, "marker-still.png")
        stage = ST.Stage({"photo": still, "cutout": marker, "place": pl}, st, {"bg": "_t"})
        out = []
        for dx in (0, 0.05 * pl["pw"]):
            cam = Camera([(0, 1.2, pl["pw"] / 2 + dx, pl["ph"] / 2)], stage)
            cam.events = {"enters": [], "pops": [], "sweeps": []}
            arr = np.zeros((H, W, 4), np.uint8)
            c = skia.Surface(arr, colorType=skia.kRGBA_8888_ColorType).getCanvas()
            c.clear(skia.ColorBLACK)
            draw_photo(c, 0.0, cam, "#000000", None)
            white = (arr[..., 0] > 200) & (arr[..., 1] > 200) & (arr[..., 2] > 200)
            green = (arr[..., 1] > 150) & (arr[..., 0] < 80) & (arr[..., 2] < 80)
            self.assertTrue(white.any() and green.any())
            out.append((np.nonzero(white)[1].mean(), np.nonzero(green)[1].mean()))
        fg_shift, bg_shift = out[0][0] - out[1][0], out[0][1] - out[1][1]
        self.assertGreater(fg_shift, 20)
        self.assertTrue(0.25 < bg_shift / fg_shift < 0.6, (fg_shift, bg_shift))

    def test_the_dish_comes_in_and_pops_by_the_times_it_is_given(self):
        st = load_style("food", {"pack": "grill"})
        still = os.path.join(self.tmp.name, "grill-still.png")
        stage = ST.Stage({"photo": still, "cutout": self.png, "place": self.place}, st, {"bg": "flame_spot"})
        box = stage.art.box
        sx = W / self.place["pw"]
        cx, cy = int((box[0] + box[2]) / 2 * sx), int((box[1] + box[3]) / 2 * sx)

        def look(t, ev):
            cam = Camera([(0, 1.0, self.place["pw"] / 2, self.place["ph"] / 2)], stage)
            cam.events = ev
            arr = np.zeros((H, W, 4), np.uint8)
            c = skia.Surface(arr, colorType=skia.kRGBA_8888_ColorType).getCanvas()
            draw_photo(c, t, cam, "#000000", None)
            return arr[cy - 20:cy + 20, cx - 20:cx + 20, :3].astype(np.float32).mean(), arr
        none = {"enters": [], "pops": [], "sweeps": []}
        enter = {"enters": [{"scene": 0, "kind": "punch_in", "t0": 0.2, "t1": 0.8}], "pops": [], "sweeps": []}
        before, _ = look(0.1, enter)
        after, _ = look(1.0, enter)
        settled, _ = look(1.0, none)
        self.assertAlmostEqual(after, settled, delta=0.5)              # the dish has landed
        self.assertGreater(abs(after - before), 15)                    # and was not there before it came in
        pop = {"enters": [], "pops": [{"scene": 0, "t": 1.0, "amp": 0.05, "len": 0.24}], "sweeps": []}
        _, a0 = look(1.02, pop)
        _, a1 = look(1.5, pop)
        self.assertGreater(float(np.abs(a0.astype(np.int16) - a1.astype(np.int16)).mean()), 0.2)       # the dish is bigger on the beat than after it


class StageArt(ST.StageArt):
    """A StageArt for a test's dish: StageArt(test, style, pack, variant, seed[, cut=])."""

    def __init__(self, t, style, pack, variant, seed=1, cut=None):
        super().__init__(cut or t.cut, t.place, style["palette"], style.get("pattern"), pack, variant, seed)


class EngineV4(DirectorBase):
    """A version-4 storyboard as the director makes it, then broken one rule at a time."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cutpath = os.path.join(cls.dir, "cut-dish.jpg")
        photo(1400, 1400, boxes=(BOX,), bg=(120, 90, 60), fg=(200, 120, 60)).save(cls.cutpath, quality=92)

    def setUp(self):
        super().setUp()
        p = mock.patch.object(CUT, "run_model", fake_model())
        p.start()
        self.addCleanup(p.stop)

    def video(self, **kw):
        kw.setdefault("look", "cutout")
        kw.setdefault("style", "multi")
        kw.setdefault("pack", "grill")
        r = self.run_direct(items=[self.item(self.cutpath)], **kw)
        return r["videos"][0]

    def checker(self, v):
        srcs = {k: {"kind": "cutout", "path": s["photo"], "analysis": s["analysis"], "cutout": s["cutout"], "place": s["place"],
                    "bg": v["storyboard"]["stages"][k]["bg"]} for k, s in v["sources"].items()}
        return engine.Checker(v["photo"], v["analysis"], v["profile"], sources=srcs)

    def problems(self, v, mutate):
        sb = copy.deepcopy(v["storyboard"])
        mutate(sb)
        return self.checker(v).resolve(sb)

    def test_the_directors_storyboard_is_version_4_and_valid(self):
        v = self.video()
        sb = v["storyboard"]
        self.assertEqual(sb["version"], 4)
        self.assertEqual(self.checker(v).resolve(sb), [])
        self.assertTrue(all(s["kind"] == "cutout" for s in v["sources"].values()))
        self.assertEqual(set(sb["sources"]), set(sb["stages"]))

    def test_each_rule_of_version_4_is_enforced(self):
        v = self.video()
        sid = v["storyboard"]["sources"][0]

        def bad_bg(sb): sb["stages"][sid]["bg"] = "no_such_background"
        def no_stages(sb): del sb["stages"]
        def bad_enter(sb): sb["scenes"][0]["enter"] = "fly"
        def bad_pop(sb): sb["scenes"][1]["pop"] = 3
        def grade(sb): sb["grade"] = "pack"
        def bad_move(sb): sb["scenes"][1]["move"] = "teleport"
        def photo_kind(sb): sb["version"] = 3
        for fn, word in ((bad_bg, "backgrounds are"), (no_stages, "stages"), (bad_enter, "enter"), (bad_pop, "pop"), (grade, "grade"), (bad_move, "move")):
            self.assertTrue(any(word in p for p in self.problems(v, fn)), (fn.__name__, self.problems(v, fn)))
        self.assertTrue(any("kind" in p or "stages" in p for p in self.problems(v, photo_kind)))     # a version-3 storyboard cannot use a cut-out

    def test_the_hook_dish_lands_on_the_first_beat_with_a_sweep_and_pops_are_on_the_beat(self):
        v = self.video(length=24)
        c = self.checker(v)
        tl = resolve(v["storyboard"], c.analysis, c.style, c.photo, c.shop, sources=c._loaded())
        en = tl["stage"]["enters"][0]
        self.assertEqual((en["scene"], en["kind"]), (0, "punch_in"))
        self.assertAlmostEqual(en["t0"], max(0.0, en["t1"] - 0.6), places=5)
        beat, g0 = tl["beat"], tl["beat_start"]
        k = (en["t1"] - g0) / beat
        self.assertAlmostEqual(k, round(k), places=3)                  # it lands on a beat of the pack's music
        self.assertGreaterEqual(en["t1"], 0.3 - 1e-9)
        self.assertEqual(tl["stage"]["sweeps"][0]["t0"], en["t1"])      # the light crosses right after it
        self.assertTrue(any(e["why"].startswith("the dish lands") for e in tl["sfx"]))
        for p in tl["stage"]["pops"]:
            k = (p["t"] - g0) / beat
            self.assertAlmostEqual(k, round(k), places=3)

    def test_the_camera_is_more_than_a_zoom(self):
        v = self.video(length=24)
        moves = {s.get("move") for s in v["storyboard"]["scenes"] if s["block"] in ("hook", "shot")}
        self.assertGreaterEqual(len(moves - {"push", "pull", "hold", None}), 2, moves)
        c = self.checker(v)
        tl = resolve(v["storyboard"], c.analysis, c.style, c.photo, c.shop, sources=c._loaded())
        travel = [math.hypot(b[2] - a[2], b[3] - a[3]) for sh in tl["shots"] for a, b in zip(sh["keys"], sh["keys"][1:])]
        rolled = [k for sh in tl["shots"] for k in sh["keys"] if len(k) > 4 and abs(k[4]) > 0.5]
        self.assertTrue(max(travel) > 25 or rolled, "the camera only zooms")
        mv = [m for m in v["storyboard"]["scenes"][1:-1]]
        self.assertTrue(all(a.get("move") != b.get("move") for a, b in zip(mv, mv[1:]) if a["block"] == b["block"] == "shot" and not a.get("punch") and not b.get("punch")))

    def test_the_background_changes_between_sections_and_the_dish_stays_the_same(self):
        v = self.video(length=24)
        sb = v["storyboard"]
        bgs = [sb["stages"][s["src"]]["bg"] for s in sb["scenes"][:-1]]
        self.assertGreaterEqual(len(set(bgs)), 2, bgs)
        self.assertTrue(any(a != b for a, b in zip(bgs, bgs[1:])))
        self.assertEqual(len({s["cutout"] for s in v["sources"].values()}), 1)

    def test_versions_one_to_three_do_not_know_the_new_keys(self):
        v = self.video()
        sb = copy.deepcopy(v["storyboard"])
        sb["version"] = 3
        sb.pop("stages")
        self.assertTrue(self.checker(v).resolve(sb))


class DirectorLook(DirectorBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dish = os.path.join(cls.dir, "dish-a.jpg")
        photo(1400, 1400, boxes=(BOX,), bg=(120, 90, 60), fg=(200, 120, 60), seed=3).save(cls.dish, quality=92)
        cls.dish2 = os.path.join(cls.dir, "dish-b.jpg")
        photo(1500, 1000, boxes=(BOX,), bg=(40, 60, 90), fg=(190, 80, 50), seed=4).save(cls.dish2, quality=92)

    def setUp(self):
        super().setUp()
        self.model = mock.patch.object(CUT, "run_model", fake_model())
        self.model.start()
        self.addCleanup(self.model.stop)

    def go(self, items=None, **kw):
        kw.setdefault("style", "multi")
        kw.setdefault("pack", "grill")
        kw.setdefault("look", "cutout")
        return self.run_direct(items=items or [self.item(self.dish)], **kw)

    def test_auto_uses_the_cutout_when_it_passes(self):
        r = self.go(look="auto")
        v = r["videos"][0]
        self.assertEqual((r["look"], r["mode"], v["look"], v["storyboard"]["version"]), ("cutout", "multi", "cutout", 4))
        self.assertIn("cutout", v["name"])
        self.assertEqual(T.text_violations(v["storyboard"], COPY), [])

    def test_a_pick_chooses_the_backgrounds_and_the_moves_and_code_checks_them(self):
        pick = {"kind": "multi_shot", "hook": "stamp", "transition": "push", "moves": ["rise", "orbit", "fall"], "backgrounds": ["flame_spot", "neon_ring"], "reason": "سبب"}
        t = FakeGroq(ok(pick))
        v = self.go(picks="ai", transport=t)["videos"][0]
        self.assertEqual((len(t.calls), v["picks"]["source"], v["picks"]["used"]["hook"], v["storyboard"]["version"]), (1, "ai", "stamp", 4))
        self.assertTrue(set(v["picks"]["used"]["backgrounds"]) <= {"flame_spot", "neon_ring"}, msg=v["picks"]["used"])
        self.assertTrue(set(v["picks"]["used"]["moves"]) <= {"rise", "orbit", "fall", "push", "hold"}, msg=v["picks"]["used"])         # (the hook and the price always push; a punch holds)
        self.assertEqual(T.text_violations(v["storyboard"], COPY), [])
        facts = json.loads(t.calls[0]["payload"]["messages"][1]["content"].split("\n", 1)[1])
        self.assertEqual(facts["look"], "cutout")
        self.assertEqual(set(facts["kinds"]["multi_shot"]["looks"]["backgrounds"]), set(ST.variants("grill")))
        for bad in (dict(pick, backgrounds=["rose_blush"]), dict(pick, moves=["orbit"]), dict(pick, moves=["tilt", "focus"])):
            r = self.go(picks="ai", transport=FakeGroq(ok(bad)), copy_=dict(COPY, cta="زر ثاني"), use_cache=False)
            self.assertEqual(r["videos"][0]["picks"]["source"], "fallback", msg=bad)

    def test_the_end_cards_lines_on_a_cut_out_video(self):
        given = dict(COPY, address="شارع الاستقلال، قرب الجسر", hours="من 10 الصبح الى 12 الليل", delivery="توصيل مجاني")
        v = self.go(copy_=given)["videos"][0]
        sb = v["storyboard"]
        self.assertEqual((sb["version"], sb["base"]), (5, 4))
        self.assertEqual(T.text_violations(sb, given), [])
        job = {"storyboard": sb, "analysis": v["analysis"], "photo": v["photo"], "shop": shop_from_profile(v["profile"]),
               "sources": {k: {"kind": s["kind"], "photo": s["photo"], "cutout": s["cutout"], "place": s["place"], "analysis": s["analysis"]} for k, s in v["sources"].items()}}
        R = build(job)
        self.assertEqual([x["slot"] for x in R.tl["end"]["info"]], ["address", "hours", "delivery"])
        self.assertEqual(R.probe(1.0)[1], [])

    def test_auto_falls_back_to_the_photo_and_says_why(self):
        with mock.patch.object(CUT, "run_model", fake_model((.4, .4, .45, .45))):
            r = self.go(look="auto", items=[self.item(self.dish2)])
        v = r["videos"][0]
        self.assertEqual((r["look"], v["storyboard"]["version"]), ("photo", 3))
        self.assertTrue(any("could not be cut out" in w and "dish-b.jpg" in w and "covers only" in w for w in v["warnings"]), v["warnings"])

    def test_a_forced_cutout_that_fails_is_refused_with_the_reasons(self):
        with mock.patch.object(CUT, "run_model", fake_model((.4, .4, .45, .45))):
            with self.assertRaises(DirectorRefusal) as cm:
                self.go(look="cutout")
        self.assertEqual(cm.exception.code, "cutout_failed")
        self.assertIn("covers only", cm.exception.message)

    def test_the_photo_look_never_touches_the_cutout_step(self):
        with mock.patch.object(CUT, "cut", side_effect=AssertionError("the photo look must not cut")):
            r = self.go(look="photo")
        self.assertEqual(r["look"], "photo")

    def test_a_bad_look_is_refused(self):
        with self.assertRaises(DirectorRefusal) as cm:
            self.go(look="sparkly")
        self.assertEqual(cm.exception.code, "bad_look")

    def test_one_failing_photo_sends_the_whole_multi_photo_video_back_to_photos(self):
        m = mock.Mock(side_effect=lambda im, S: ellipse(im.width, im.height, (.45, .45, .5, .5)) if im.width == 1500 else ellipse(im.width, im.height))
        with mock.patch.object(CUT, "run_model", m):
            r = self.go(look="auto", items=[self.item(self.dish), self.item(self.dish2)])
        self.assertEqual(r["look"], "photo")
        self.assertTrue(any("dish-b.jpg" in w for w in r["videos"][0]["warnings"]))

    def test_single_makes_one_video_per_photo_and_multi_one_from_all(self):
        both = [self.item(self.dish), self.item(self.dish2)]
        single = self.go(items=both, style="single")
        multi = self.go(items=both, style="multi")
        self.assertEqual((len(single["videos"]), len(multi["videos"])), (2, 1))
        self.assertTrue(all(v["storyboard"]["version"] == 4 for v in single["videos"] + multi["videos"]))
        photos_in_multi = {s["cutout"] for s in multi["videos"][0]["sources"].values()}
        self.assertEqual(len(photos_in_multi), 2)

    def test_the_backgrounds_come_from_the_pack_differ_inside_a_video_and_between_videos(self):
        for pack in PACKS:
            known = set(ST.variants(pack))
            firsts = set()
            for seed in range(12):
                bgs = CL.pick_backgrounds(pack, seed, self.cfg)
                self.assertEqual(len(set(bgs)), len(bgs))
                self.assertTrue(set(bgs) <= known)
                firsts.add(bgs[0])
            self.assertGreaterEqual(len(firsts), 3, pack)
        items = [self.item(self.dish)]
        heads = ["تمن وقيمة", "شاورما اليوم", "كباب حار", "حلى العيد", "مشاوي الدار", "سمك مسكوف", "برياني الهند", "فطور الصباح"]
        firsts = {CL.pick_backgrounds("home", CL.seed_of(items, dict(COPY, headline=h), "home"), self.cfg)[0] for h in heads}
        self.assertGreaterEqual(len(firsts), 3)                        # other copy, other background
        a = self.go(copy_=dict(COPY, headline="تمن وقيمة"))["videos"][0]["storyboard"]["stages"]
        c = self.go(copy_=dict(COPY, headline="تمن وقيمة"))["videos"][0]["storyboard"]["stages"]
        self.assertEqual(a, c)                                         # the same input is the same video

    def test_the_text_never_sits_on_the_dish_without_the_director_saying_so(self):
        r = self.go(length=24)
        v = r["videos"][0]
        allow = self.cfg["director"]["multi"]["zones"]["allow_frac"]
        self.assertLessEqual(v["plan"]["hook"]["covered"], allow)
        for i, s in enumerate(v["plan"]["shots"], 1):
            if s["covered"] > allow and (s["block"] == "price" or i == v["plan"].get("ribbon_scene")):
                self.assertTrue(any("covers part of the dish" in w for w in v["warnings"]), (i, s["covered"], v["warnings"]))

    def test_the_text_rule_holds_for_every_cutout_storyboard(self):
        for pack in PACKS:
            for copy_ in (COPY, BARE):
                v = self.go(pack=pack, copy_=copy_)["videos"][0]
                self.assertEqual(T.text_violations(v["storyboard"], copy_), [], (pack, copy_))

    def test_the_engine_accepts_12_20_and_40_seconds_in_every_pack(self):
        for pack in PACKS:
            for length in (12, 20, 40):
                v = self.go(pack=pack, length=length)["videos"][0]
                srcs = {k: {"kind": "cutout", "path": s["photo"], "analysis": s["analysis"], "cutout": s["cutout"], "place": s["place"],
                            "bg": v["storyboard"]["stages"][k]["bg"]} for k, s in v["sources"].items()}
                c = engine.Checker(v["photo"], v["analysis"], v["profile"], sources=srcs)
                self.assertEqual(c.resolve(v["storyboard"]), [], (pack, length))
                self.assertEqual(c.full(v["storyboard"], 0.5), [], (pack, length))
                self.assertLessEqual(v["length"]["actual"], 40.0, (pack, length))
                if length >= 20 and abs(v["length"]["actual"] - length) >= 2.5:      # a small dish (700 px here) allows little zoom, so few different views: the director says so
                    self.assertTrue(any("shorter than" in w or "different views" in w for w in v["warnings"]), (pack, length, v["length"], v["warnings"]))

    def test_the_outputs_a_render_needs_are_written(self):
        v = self.go()["videos"][0]
        from studio.director import write_outputs
        out = os.path.join(self.dir, "written")
        folder = write_outputs({"videos": [v]}, out)[v["name"]]
        with open(os.path.join(folder, "sources.json"), encoding="utf-8") as fh:
            listing = json.load(fh)
        self.assertTrue(all(e["kind"] == "cutout" and os.path.isfile(e["cutout"]) and "place" in e for e in listing.values()))
        self.assertEqual(set(listing), set(v["storyboard"]["sources"]))


if __name__ == "__main__":
    unittest.main()
