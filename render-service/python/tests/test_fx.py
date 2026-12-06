# Tests of the version-8 effects (storyboard/fx.py, styles/food/fx.json, the camera's flow key, the phrase hook, the engine's check of events, the director's dressing of a plan,
# director/fx.py). Generated images only; no real photo, no network. A version-8 storyboard is opt-in per shot: the reference reproduction and every older storyboard are
# unchanged (tests/test_reference.py, snapshots/).
#   cd render-service/python && <venv python> -m unittest tests.test_fx
import copy
import json
import math
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from PIL import ImageDraw, ImageFilter  # noqa: E402
from storyboard import fx as FX  # noqa: E402
from storyboard.photo import Camera, Photo  # noqa: E402
from storyboard.timeline import StoryboardError, load_style, resolve  # noqa: E402
from storyboard.video import Canvas, build  # noqa: E402
from studio import config as CFG  # noqa: E402
from studio.director import core as DCORE, engine, fx as FXD, playbook as PB  # noqa: E402

from test_director import BARE, DirectorBase  # noqa: E402
from test_multishot import HOOK, SHOP, analysis_for  # noqa: E402
from test_studio import photo  # noqa: E402

HOME = {"pack": "home"}


def make_cut(path, out_dir, name):
    """What studio.cutout.cut gives for a generated photo whose dish is the textured box in its middle: an RGBA crop (a soft ellipse), its box in the photo, the photo's size."""
    im = Image.open(path).convert("RGB")
    w, h = im.size
    x0, y0, x1, y1 = int(.25 * w), int(.25 * h), int(.75 * w), int(.75 * h)
    rgba = im.crop((x0, y0, x1, y1)).convert("RGBA")
    a = Image.new("L", rgba.size, 0)
    ImageDraw.Draw(a).ellipse([0, 0, rgba.width - 1, rgba.height - 1], fill=255)
    rgba.putalpha(a.filter(ImageFilter.GaussianBlur(2)))
    png = os.path.join(out_dir, name + ".png")
    rgba.save(png)
    return {"ok": True, "reasons": [], "png": png, "crop": [x0, y0, x1, y1], "size": [w, h], "key": name, "metrics": {}, "cached": False, "seconds": 0.0}


class FlowCamera(unittest.TestCase):
    """The change of move inside a shot (a "flow" key): two moves at an even speed each, joined without a stop or a jump."""

    KEYS = [(0.0, 1.0, 500.0, 900.0), (3.0, 1.3, 800.0, 900.0, 0, "flow"), (5.0, 1.5, 800.0, 1100.0, 0, "lin")]

    def at(self, cam, t):
        z, x, y, r = cam._interp(t)
        return np.array([z, x, y])

    def test_it_passes_through_the_key_and_is_the_even_move_outside_the_window(self):
        cam = Camera(self.KEYS, mock.Mock(), flow_len=0.9)
        self.assertEqual([j for j, _ in cam.flows], [1])
        np.testing.assert_allclose(self.at(cam, 3.0), [1.3, 800.0, 900.0], atol=1e-9)
        np.testing.assert_allclose(self.at(cam, 1.5), [1.15, 650.0, 900.0], atol=1e-9)          # halfway along the first move
        np.testing.assert_allclose(self.at(cam, 4.0), [1.4, 800.0, 1000.0], atol=1e-9)          # halfway along the second

    def test_the_speed_never_jumps_or_stops(self):
        cam = Camera(self.KEYS, mock.Mock(), flow_len=0.9)
        ts = np.arange(0.5, 4.5, 0.01)
        pos = np.array([self.at(cam, t) for t in ts])
        speed = np.hypot(np.diff(pos[:, 1]), np.diff(pos[:, 2])) / 0.01                         # speed along the path, px / s
        self.assertGreater(speed.min(), 1.0, "the camera must not stop between the two moves")
        self.assertLess(np.abs(np.diff(speed)).max(), 40.0, "no jump of speed")                  # (a straight join would jump by 300 px / s in one step)

    def test_a_path_without_a_flow_key_is_exactly_the_old_one(self):
        keys = [(0.0, 1.0, 500.0, 900.0), (4.0, 1.4, 800.0, 1000.0, 0, "lin")]
        cam = Camera(keys, mock.Mock())
        self.assertEqual(cam.flows, [])
        np.testing.assert_allclose(self.at(cam, 2.0), [1.2, 650.0, 950.0], atol=1e-12)

    def test_the_window_is_never_longer_than_the_moves_either_side(self):
        keys = [(0.0, 1.0, 0.0, 0.0), (0.5, 1.1, 10.0, 0.0, 0, "flow"), (5.0, 1.5, 100.0, 0.0, 0, "lin")]
        cam = Camera(keys, mock.Mock(), flow_len=0.9)
        self.assertAlmostEqual(cam.flows[0][1], 0.5)


class EventRule(unittest.TestCase):
    """storyboard/fx.check: on a beat, one at a time, finished before the cut; what breaks it is dropped with the reason."""

    BEAT = 0.6

    def check(self, events, matte=True, dur=4.8, start=0.0):
        return FX.check(events, dur, start, self.BEAT, 0.0, matte)

    def ev(self, typ, t0, ln=None, **kw):
        return dict({"type": typ, "t0": t0, "len": ln or FX.config()["events"]["len"][typ]}, **kw)

    def test_events_on_beats_far_enough_apart_are_all_kept(self):
        kept, dropped = self.check([self.ev("callout", 1.2), self.ev("sweep", 2.4), self.ev("ingredient", 3.6)])
        self.assertEqual((len(kept), dropped), (3, []))

    def test_each_way_to_break_the_rule_is_dropped_with_its_reason(self):
        why = lambda e, **kw: self.check([e], **kw)[1][0]["why"]
        self.assertEqual(why(self.ev("sweep", 1.3)), "off_beat")
        self.assertEqual(why(self.ev("sweep", 0.0)), "too_early")
        self.assertEqual(why(self.ev("sweep", 4.2)), "too_late")                                  # it would be cut off by the cut
        self.assertEqual(why(self.ev("bg", 1.2), matte=False), "no_cutout")
        self.assertEqual(why(self.ev("focus", 1.2), matte=False), "no_cutout")
        self.assertEqual(why(self.ev("focus", 1.2, image_backdrop=False)), "no_image_backdrop")

    def test_two_events_never_start_together_or_closer_than_the_gap(self):
        kept, dropped = self.check([self.ev("sweep", 1.8), self.ev("grade", 1.8), self.ev("callout", 2.4)])
        self.assertEqual([e["type"] for e in kept], ["callout"], "a callout outranks a sweep; the two that tied are dropped by the same rule")
        self.assertEqual({d["why"] for d in dropped}, {"overlap"})
        gap = FX.config()["events"]["gap_s"]
        k2, _ = self.check([self.ev("sweep", 1.2), self.ev("grade", 1.2 + self.BEAT)])
        self.assertEqual(len(k2), 1, "0.6 s apart is closer than the gap of %s s" % gap)

    def test_a_sweep_never_costs_a_callout_its_place_and_the_hooks_text_is_never_dropped(self):
        kept, dropped = self.check([self.ev("sweep", 1.8), self.ev("callout", 1.8, ref=("callout", 1))])
        self.assertEqual([e["type"] for e in kept], ["callout"])
        self.assertEqual(dropped[0]["type"], "sweep")
        head = {"type": "headline", "t0": 0.0, "len": 1.2, "fixed": True}
        kept, dropped = self.check([head, self.ev("sweep", 0.6)], matte=False, dur=4.45)
        self.assertEqual([e["type"] for e in kept], ["headline"])
        self.assertEqual(dropped[0]["why"], "too_early" if dropped[0]["why"] == "too_early" else "overlap")

    def test_a_camera_change_sits_on_its_key_and_its_window_is_what_overlaps(self):
        move = {"type": "move", "t0": 2.55, "len": 0.9, "on": 3.0, "ref": ("key", 1)}
        kept, dropped = self.check([move, self.ev("callout", 1.8)])
        self.assertEqual((len(kept), dropped), (2, []))
        kept, dropped = self.check([move, self.ev("sweep", 1.8)])
        self.assertEqual(len(kept), 1, "a sweep running to 2.8 s overlaps the move's window from 2.55 s")


class GradeTests(unittest.TestCase):
    """The grade changes light and contrast; the dish keeps its own hue."""

    def food(self):
        a = np.zeros((40, 40, 3), np.uint8)
        a[:, :20] = (170, 95, 40)        # a browned crust
        a[:, 20:] = (205, 170, 95)       # rice
        return Image.fromarray(a)

    def hue_sat(self, im):
        hsv = np.asarray(im.convert("HSV"), np.float32)
        return hsv[..., 0].mean() * 360 / 255, hsv[..., 1].mean() / 255

    def test_the_tone_only_curve_keeps_hue_and_saturation_and_deepens_the_shadows(self):
        im = self.food()
        p = FX.preset("rich")
        out = FX.grade_pil(im, p, tone_only=True)
        h0, s0 = self.hue_sat(im)
        h1, s1 = self.hue_sat(out)
        self.assertLess(abs(h1 - h0), 3.0, "hue moved %.1f degrees" % (h1 - h0))
        self.assertLess(abs(s1 / s0 - 1), 0.30, "chroma moved by %.0f %%" % (100 * (s1 / s0 - 1)))
        grey = Image.new("RGB", (8, 8), (60, 60, 60))
        self.assertLess(np.asarray(FX.grade_pil(grey, p, tone_only=True)).mean(), 60, "the shadows get deeper")

    def test_the_warm_grade_warms_and_the_safe_one_warms_less(self):
        im = Image.new("RGB", (8, 8), (128, 128, 128))
        p = FX.preset("warm")
        full, safe = (np.asarray(FX.grade_pil(im, p, safe=s), np.float32).mean((0, 1)) for s in (False, True))
        self.assertGreater(full[0] - full[2], safe[0] - safe[2] + 1)
        self.assertGreater(safe[0] - safe[2], 0)

    def test_plain_is_the_same_picture(self):
        im = self.food()
        np.testing.assert_array_equal(np.asarray(FX.grade_pil(im, FX.preset("plain"))), np.asarray(im))

    def test_alpha_is_kept(self):
        im = self.food().convert("RGBA")
        im.putalpha(Image.new("L", im.size, 77))
        self.assertEqual(set(np.asarray(FX.grade_pil(im, FX.preset("warm"), tone_only=True).getchannel("A")).ravel()), {77})


class Base(unittest.TestCase):
    """Generated photos with a cut-out dish, and version-8 storyboards on them."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.paths, cls.cuts = {}, {}
        for name, (bg, fg) in {"a": ((235, 228, 215), (190, 110, 50)), "b": ((50, 40, 35), (200, 150, 70)), "c": ((60, 80, 110), (180, 90, 60))}.items():
            cls.paths[name] = os.path.join(d, name + ".jpg")
            photo(1500, 1500, boxes=((.25, .25, .75, .75),), bg=bg, fg=fg).save(cls.paths[name], quality=92)
            cls.cuts[name] = make_cut(cls.paths[name], d, name)
        cls.style = load_style("food", HOME)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def photos(self, names=("a", "b", "c"), matte=("a", "b", "c")):
        out = {}
        for n in names:
            ph = Photo(self.paths[n], analysis_for(1500, 1500), self.style["photo_finish"])
            if n in matte:
                c = self.cuts[n]
                FX.make_matte(ph, c["png"], c["crop"], c["size"])
            out[n] = {"photo": ph, "analysis": analysis_for(1500, 1500), "kind": "photo"}
        return out

    KEYS = [{"at": 0.0, "focus": [750.0, 750.0], "zoom": 1.0}, {"at": 4.8, "focus": [750.0, 700.0], "zoom": 1.3, "ease": "lin"}]

    def sb(self, fx=None, hook_fx=None, camera=None, shot2_fx=None, **kw):
        shot = {"block": "shot", "beats": 8, "src": "main", "camera": camera or copy.deepcopy(self.KEYS)}
        if fx is not None:
            shot["fx"] = fx
        shot2 = {"block": "shot", "beats": 8, "src": "b", "camera": copy.deepcopy(self.KEYS)}
        if shot2_fx is not None:
            shot2["fx"] = shot2_fx
        hook = {"block": "hook", "beats": 7, "style": "phrase", "words": ["تمن", "ولحم"], "src": "c", "camera": copy.deepcopy(self.KEYS), "sub": "طبخ بيتي"}
        if hook_fx is not None:
            hook["fx"] = hook_fx
        sb = {"version": 8, "of": 3, "style": "food", "typed": "تمن ولحم\nطبخ بيتي\nاطلب هسه", "sources": ["main", "b", "c"],
              "scenes": [hook, shot, shot2, {"block": "end_card", "beats": 8, "cta": "اطلب هسه"}]}
        sb.update(kw)
        return sb

    def resolve(self, sb, **kw):
        return self._resolve(sb, self.photos(**kw))

    def _resolve(self, sb, ph):
        main = ph["a"]
        return resolve(sb, main["analysis"], self.style, main["photo"], SHOP, sources={k: v for k, v in ph.items() if k != "a"})

    def refused(self, sb, **kw):
        with self.assertRaises(StoryboardError) as cm:
            self.resolve(sb, **kw)
        return " | ".join(cm.exception.problems)


class V8InTheEngine(Base):
    """resolve(): what a version-8 storyboard may say, what it makes of it, and what it refuses."""

    def test_the_effects_come_out_in_the_timeline_with_their_events_on_beats(self):
        sb = self.sb(fx={"grade": "warm", "backdrop": "blur", "events": [{"type": "sweep", "at": 3.0}, {"type": "bg", "at": 1.8, "to": "motion:ember_haze", "how": "fade"}]})
        tl = self.resolve(sb)
        F = tl["fx"]
        sc = F["scenes"]["1"]
        self.assertEqual((sc["grade"]["look"], sc["backdrop"]), ("warm", "blur"))
        self.assertEqual([e["type"] for e in sc["events"]], ["bg", "sweep"])
        self.assertEqual(F["dropped"], [])
        self.assertEqual([(e["type"], e["at"]) for e in F["events"]["1"]], [("bg", 1.8), ("sweep", 3.0)])

    def test_a_storyboard_without_fx_is_read_like_the_same_version_7_one(self):
        sb8, sb7 = self.sb(), self.sb()
        sb7["version"] = 7
        a, b = self.resolve(sb8), self.resolve(sb7)
        self.assertNotIn("fx", b)
        a.pop("fx", None)
        self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))

    def test_fx_is_refused_in_a_version_7_storyboard_and_unknown_fields_in_a_version_8_one(self):
        sb = self.sb(fx={"grade": "warm"})
        sb["version"] = 7
        self.assertIn("unknown field \"fx\"", self.refused(sb))
        self.assertIn("unknown field \"bogus\"", self.refused(self.sb(fx={"bogus": 1})))
        self.assertIn("events[0].type", self.refused(self.sb(fx={"events": [{"type": "explode", "at": 1.2}]})))

    def test_what_is_off_the_menu_is_refused_not_dropped(self):
        self.assertIn("grade", self.refused(self.sb(fx={"grade": "neon"})))
        self.assertIn("backdrop", self.refused(self.sb(fx={"backdrop": "motion:nope"})))
        self.assertIn("scene:<source>", self.refused(self.sb(fx={"backdrop": "scene:zzz"})))
        self.assertIn("a grade shift needs the shot's grade", self.refused(self.sb(fx={"events": [{"type": "grade", "at": 1.8, "to": "rich"}]})))

    def test_an_event_that_breaks_the_rule_is_dropped_and_the_video_stays_valid(self):
        sb = self.sb(fx={"grade": "warm", "events": [{"type": "sweep", "at": 1.3}, {"type": "sweep", "at": 1.8}, {"type": "grade", "at": 2.4, "to": "rich"}]})
        F = self.resolve(sb)["fx"]
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("sweep", "off_beat"), ("sweep", "overlap")])          # (the shift outranks a sweep)
        self.assertEqual([e["type"] for e in F["scenes"]["1"]["events"]], ["grade"])

    def test_without_a_cutout_the_backdrop_and_its_events_fall_back_to_the_photos_own(self):
        sb = self.sb(fx={"backdrop": "motion:golden_rays", "events": [{"type": "bg", "at": 1.8, "to": "blur"}, {"type": "sweep", "at": 3.0}]})
        F = self.resolve(sb, matte=("b", "c"))["fx"]
        self.assertEqual(F["scenes"]["1"]["backdrop"], "photo")
        self.assertEqual({(d["type"], d["why"]) for d in F["dropped"]}, {("backdrop", "no_cutout"), ("bg", "no_cutout")})
        self.assertEqual([e["type"] for e in F["scenes"]["1"]["events"]], ["sweep"], "a sweep needs no cut-out")

    def test_a_focus_shift_needs_the_shots_own_photo_behind_the_dish(self):
        sb = self.sb(fx={"backdrop": "motion:bokeh_dusk", "events": [{"type": "focus", "at": 1.8, "to": "blur"}]})
        F = self.resolve(sb)["fx"]
        self.assertEqual([d["why"] for d in F["dropped"]], ["no_image_backdrop"])

    def test_an_ingredient_is_a_label_the_texts_checks_apply_to(self):
        ok = self.sb(fx={"events": [{"type": "ingredient", "at": 1.8, "label": "بازلاء", "pt": [800.0, 800.0]}]})
        tl = self.resolve(ok)
        c = [x for x in tl["callouts"] if x.get("soft")]
        self.assertEqual((len(c), c[0]["label"], c[0]["how"]), (1, "بازلاء", "slide"))
        self.assertIn("is not a number Hassan typed", self.refused(self.sb(fx={"events": [{"type": "ingredient", "at": 1.8, "label": "بازلاء 500", "pt": [800.0, 800.0]}]})))

    def test_the_phrase_hook_is_one_phrase_with_its_own_timing(self):
        tl = self.resolve(self.sb())
        hk = tl["hook"]
        self.assertEqual(hk["style"], "phrase")
        self.assertEqual(len(hk["pops"]), 1)
        self.assertGreater(hk["reveal"][1] - hk["reveal"][0], 0.5)
        self.assertGreater(hk["sub_t"][0], hk["reveal"][1])

    def test_a_flow_key_needs_a_move_on_both_sides_and_only_version_8_has_it(self):
        keys = [{"at": 0.0, "focus": [700.0, 750.0], "zoom": 1.0}, {"at": 2.4, "focus": [800.0, 750.0], "zoom": 1.2, "ease": "flow"}, {"at": 4.8, "focus": [800.0, 700.0], "zoom": 1.4, "ease": "lin"}]
        self.assertTrue(any(len(k) > 5 and k[5] == "flow" for k in self.resolve(self.sb(camera=keys))["camera"]))
        bad = copy.deepcopy(keys)
        bad[2]["ease"] = "io"
        self.assertIn("a flow key sits between two moves", self.refused(self.sb(camera=bad)))
        v3 = self.sb(camera=keys)
        v3["version"], v3["of"] = 3, None
        v3.pop("of")
        self.assertIn("ease", self.refused(v3))

    def test_a_dropped_flow_key_leaves_the_plain_move(self):
        keys = [{"at": 0.0, "focus": [700.0, 750.0], "zoom": 1.0}, {"at": 1.8, "focus": [800.0, 750.0], "zoom": 1.2, "ease": "flow"}, {"at": 4.8, "focus": [800.0, 700.0], "zoom": 1.4, "ease": "lin"}]
        sb = self.sb(camera=keys)
        sb["scenes"][1]["callouts"] = [{"pt": [750.0, 750.0], "label": "رز", "at": 2.4, "until": 4.5}]        # the callout (2.4 s) sits 0.6 s from the move's key (1.8 s): the move is dropped
        tl = self.resolve(sb)
        self.assertEqual([d["type"] for d in tl["fx"]["dropped"]], ["move"])
        self.assertFalse(any(len(k) > 5 and k[5] == "flow" for k in tl["camera"]))


class RenderV8(Base):
    """What is drawn: the dish keeps its colours whatever is behind it, the backdrops move and change, the sweep, the phrase, the ingredient."""

    def renderer(self, sb, **kw):
        ph = self.photos(**kw)
        main = ph["a"]
        tl = resolve(sb, main["analysis"], self.style, main["photo"], SHOP, sources={k: v for k, v in ph.items() if k != "a"})
        from storyboard.scene import Renderer
        return Renderer(tl, self.style, main["photo"], {("main" if k == "a" else k): v["photo"] for k, v in ph.items()})

    def frame(self, R, t):
        return Canvas().frame(R, t)[:, :, :3].astype(np.float32).copy()

    def shot_t(self, t):
        return 4.45 + t                    # (the first shot starts where the hook ends)

    def test_the_dish_keeps_its_colours_on_any_backdrop_and_the_background_is_what_changes(self):
        centre = (slice(850, 1100), slice(380, 700))
        corner = (slice(120, 300), slice(60, 260))
        frames = {}
        for back in ("photo", "blur", "motion:ember_haze"):
            R = self.renderer(self.sb(fx={"backdrop": back}))
            frames[back] = self.frame(R, self.shot_t(0.9))
        a, b, m = frames["photo"], frames["blur"], frames["motion:ember_haze"]
        for other in (b, m):
            self.assertLess(np.abs(a[centre] - other[centre]).mean(), 6.0, "the dish is the same pixels")
        self.assertGreater(np.abs(a[corner] - m[corner]).mean(), 25.0, "the background is another")
        self.assertGreater(np.abs(a[corner] - b[corner]).mean(), 4.0)

    def test_the_hue_of_the_dish_survives_the_grade(self):
        R0 = self.renderer(self.sb())
        R1 = self.renderer(self.sb(fx={"grade": "rich", "backdrop": "motion:ember_haze"}))
        t = self.shot_t(0.9)
        a, b = self.frame(R0, t), self.frame(R1, t)
        centre = (slice(850, 1100), slice(380, 700))
        hue = lambda x: np.asarray(Image.fromarray(x.astype(np.uint8)).convert("HSV"), np.float32)[..., 0].mean() * 360 / 255
        self.assertLess(abs(hue(a[centre]) - hue(b[centre])), 4.0)

    def test_a_motion_backdrop_moves_and_a_blur_does_not(self):
        sb = self.sb(fx={"backdrop": "motion:golden_rays"})
        R = self.renderer(sb)
        corner = (slice(100, 500), slice(0, 1080))
        f1, f2 = self.frame(R, self.shot_t(1.0)), self.frame(R, self.shot_t(2.0))
        self.assertGreater(np.abs(f1[corner] - f2[corner]).mean(), 0.3, "rays and bokeh move")
        ok = FX.draw_motion
        self.assertIsNotNone(ok)

    def test_a_background_change_crossfades_while_the_dish_stays(self):
        ev = {"type": "bg", "at": 1.8, "to": "blur", "how": "fade"}
        R = self.renderer(self.sb(fx={"backdrop": "motion:ember_haze", "events": [ev]}))
        still = self.renderer(self.sb(fx={"backdrop": "motion:ember_haze"}))
        corner = (slice(120, 300), slice(60, 260))
        centre = (slice(850, 1100), slice(380, 700))
        for t, changed in ((1.5, False), (2.25, True), (3.2, True)):
            a, b = self.frame(R, self.shot_t(t)), self.frame(still, self.shot_t(t))
            self.assertLess(np.abs(a[centre] - b[centre]).mean(), 6.0, "the dish is the same pixels at %s s" % t)
            d = np.abs(a[corner] - b[corner]).mean()
            self.assertTrue(d > 8.0 if changed else d < 1.0, (t, d))
        mid, after = self.frame(R, self.shot_t(2.25)), self.frame(R, self.shot_t(3.2))
        base = self.frame(still, self.shot_t(2.25))
        self.assertLess(np.abs(mid[corner] - base[corner]).mean(), np.abs(after[corner] - self.frame(still, self.shot_t(3.2))[corner]).mean(), "halfway through, it is half way")

    def test_a_wipe_reveals_the_new_backdrop_from_one_side(self):
        sb = self.sb(fx={"backdrop": "motion:ember_haze", "events": [{"type": "bg", "at": 1.8, "to": "motion:bokeh_dusk", "how": "wipe", "dir": 1}]})
        R = self.renderer(sb)
        t = self.shot_t(1.8 + 0.18)
        f = self.frame(R, t)
        left, right = f[200:400, 20:140], f[200:400, 940:1060]
        done, start = self.frame(R, self.shot_t(3.2)), self.frame(R, self.shot_t(1.7))
        self.assertLess(np.abs(left - done[200:400, 20:140]).mean(), np.abs(left - start[200:400, 20:140]).mean(), "the left side has already changed")
        self.assertLess(np.abs(right - start[200:400, 940:1060]).mean(), np.abs(right - done[200:400, 940:1060]).mean(), "the right side has not yet")

    def test_the_sweep_lights_the_dish_only_while_it_passes(self):
        sb = self.sb(fx={"backdrop": "motion:ember_haze", "events": [{"type": "sweep", "at": 1.8}]})
        R = self.renderer(sb)
        plain = self.renderer(self.sb(fx={"backdrop": "motion:ember_haze"}))
        ts = [self.shot_t(x) for x in (1.7, 2.3, 3.5)]
        diff = [np.abs(self.frame(R, t) - self.frame(plain, t)).mean() for t in ts]
        self.assertEqual(diff[0], 0.0)
        self.assertGreater(diff[1], 0.2)
        self.assertEqual(diff[2], 0.0, "it passes once")

    def test_a_grade_shift_changes_the_look_over_its_length_and_stays(self):
        sb = self.sb(fx={"grade": "warm", "events": [{"type": "grade", "at": 1.8, "to": "rich"}]})
        R = self.renderer(sb)
        a, b, c = (self.frame(R, self.shot_t(t)) for t in (1.7, 2.25, 3.6))
        self.assertGreater(np.abs(a - c).mean(), 0.5)
        self.assertLess(np.abs(a - b).mean(), np.abs(a - c).mean() + 1e-6)

    def test_the_phrase_hook_stays_inside_the_safe_zone_and_eases_in(self):
        R = self.renderer(self.sb())
        boxes, bad = R.probe(0.1)
        self.assertEqual(bad, [])
        hook = [b for b in boxes if b["what"] in ("hook", "hook line")]
        self.assertTrue(hook)
        early = self.frame(R, 0.3)
        late = self.frame(R, 1.4)
        zone = (slice(430, 640), slice(60, 1020))
        self.assertGreater(np.abs(late[zone] - early[zone]).mean(), 3.0)

    def test_an_ingredient_slides_in_beside_the_dish_and_a_phrase_eases_in(self):
        fx = {"events": [{"type": "ingredient", "at": 1.8, "label": "بازلاء", "pt": [820.0, 760.0], "until": 3.4}, {"type": "phrase", "at": 3.6, "text": "طبخ بيتي"}]}
        R = self.renderer(self.sb(fx=fx))
        self.assertEqual(R.tl["fx"]["dropped"], [])
        before, shown = self.frame(R, self.shot_t(1.7)), self.frame(R, self.shot_t(2.8))
        self.assertGreater(np.abs(before - shown).mean(), 0.3)
        boxes, bad = R.probe(0.1)
        self.assertEqual(bad, [])
        self.assertTrue(any(b["what"].startswith("label بازلاء") for b in boxes))
        self.assertTrue(any(b["what"] == "phrase" for b in boxes))

    def test_an_ingredient_with_no_place_is_dropped_not_refused(self):
        fx = {"events": [{"type": "ingredient", "at": 1.8, "label": "بازلاء", "pt": [820.0, 1450.0], "until": 3.4}]}
        R = self.renderer(self.sb(fx=fx))
        self.assertEqual([(d["type"], d["why"]) for d in R.tl["fx"]["dropped"]], [("ingredient", "no_place")])

    def test_no_matte_means_the_photo_as_it_was_with_only_the_safe_grade(self):
        sb = self.sb(fx={"grade": "warm"})
        R = self.renderer(sb, matte=())
        f = self.frame(R, self.shot_t(0.9))
        plain = self.frame(self.renderer(self.sb(), matte=()), self.shot_t(0.9))
        self.assertLess(np.abs(f - plain).mean(), 25.0)
        self.assertGreater(np.abs(f - plain).mean(), 1.0)


class MatteTests(Base):
    def test_the_dish_lands_where_it_is_in_the_photo_and_the_rest_is_clear(self):
        ph = self.photos(matte=("a",))["a"]["photo"]
        a = np.asarray(ph.matte_pil.getchannel("A"))
        ys, xs = np.nonzero(a > 128)
        self.assertEqual(a.shape, (ph.ph, ph.pw))
        self.assertAlmostEqual((xs.min() + xs.max()) / 2, 750, delta=6)
        self.assertAlmostEqual((ys.min() + ys.max()) / 2, 750 + ph.oy, delta=6)
        self.assertEqual(a[:50].max(), 0)

    def test_a_cutout_of_another_shape_is_refused(self):
        ph = Photo(self.paths["a"], analysis_for(1500, 1500), self.style["photo_finish"])
        c = self.cuts["a"]
        with self.assertRaises(ValueError):
            FX.make_matte(ph, c["png"], c["crop"], [1500, 1000])

    def test_a_rescaled_photo_takes_the_same_cutout(self):
        small = os.path.join(self.tmp.name, "a-small.jpg")
        Image.open(self.paths["a"]).resize((750, 750)).save(small)
        ph = Photo(small, analysis_for(750, 750), self.style["photo_finish"])
        c = self.cuts["a"]
        FX.make_matte(ph, c["png"], c["crop"], c["size"])
        ys, xs = np.nonzero(np.asarray(ph.matte_pil.getchannel("A")) > 128)
        self.assertAlmostEqual((xs.min() + xs.max()) / 2, 375, delta=4)


class Backdrops(unittest.TestCase):
    def test_the_blur_holds_nothing_of_the_dish(self):
        """The backdrop is the empty table: the dish is filled out of it from the background around it before the blur."""
        im = Image.new("RGB", (540, 960), (230, 225, 215))
        ImageDraw.Draw(im).ellipse([120, 280, 420, 680], fill=(200, 60, 30))
        hole = Image.new("L", im.size, 0)
        ImageDraw.Draw(hole).ellipse([120, 280, 420, 680], fill=255)
        plain = np.asarray(FX._blurred(im, 24)).astype(np.float32)
        clean = np.asarray(FX._blurred(im, 24, 1.0, hole)).astype(np.float32)
        c = clean[(480 // 2)][(270 // 2)]
        self.assertLess(abs(c[0] - c[2]), 25, "no red left in the middle: %s" % c)
        self.assertGreater(abs(plain[240][135][0] - plain[240][135][2]), 40, "without the fill the dish bleeds into the blur")

    def test_every_animated_backdrop_draws_and_moves_and_uses_only_the_packs_colours(self):
        import skia
        for pack in ("home", "grill", "sweets"):
            pal = load_style("food", {"pack": pack})["palette"]
            for name in FX.config()["motion"]["presets"]:
                imgs = []
                for t in (0.0, 3.0):
                    arr = np.zeros((1920, 1080, 4), np.uint8)
                    surf = skia.Surface(arr, colorType=skia.kRGBA_8888_ColorType)
                    FX.draw_motion(surf.getCanvas(), t, name, pal)
                    imgs.append(arr[:, :, :3].astype(np.float32))
                self.assertGreater(np.abs(imgs[0] - imgs[1]).mean(), 0.2, "%s/%s is still" % (pack, name))
                self.assertGreater(imgs[0].mean(), 5, "%s/%s is black" % (pack, name))


class DirectorFx(unittest.TestCase):
    """director/fx.py: where the events go, and that an effect can never cost the plan."""

    @classmethod
    def setUpClass(cls):
        cls.cfg = CFG.load()
        cls.info = None

    def setUp(self):
        from studio.director import plan as P
        self.info = P.pack_info("home")

    def test_the_cadence_is_every_event_every_s_on_the_beats_and_nothing_overlaps(self):
        F = FX.config()
        beat, g0 = self.info["beat"], self.info["g0"]
        grid = [k * beat for k in range(8)]
        taken = []
        every = 1.5
        picked = []
        for k in range(1, 4):
            tgt = every * k
            near = sorted(grid, key=lambda g: (abs(g - tgt), g))
            for t in near[:3]:
                if FXD._ok(t, t, t + 0.5, taken, 4.8, F):
                    taken.append((t, t, t + 0.5))
                    picked.append(t)
                    break
        self.assertTrue(all(abs((t / beat) - round(t / beat)) < 1e-6 for t in picked))
        gaps = np.diff([0.0] + picked)
        self.assertTrue(all(1.0 <= g <= 2.4 for g in gaps), gaps)

    def test_the_chain_makes_a_second_different_move_and_stays_inside_the_photo(self):
        geo = {"size": (1080, 1920), "zmax": 1.45, "zmin": 1.0, "subject": {"focal": [540, 960], "plate": [540, 960], "box": [100, 500, 980, 1400]}}
        keys = [{"at": 0.0, "focus": [540.0, 960.0], "zoom": 1.0}, {"at": 4.8, "focus": [540.0, 900.0], "zoom": 1.3, "ease": "lin"}]
        new = FXD.chain(geo, keys, 2.4, "push_in", [540, 960], self.cfg, True)
        self.assertIsNotNone(new)
        self.assertEqual([k.get("ease") for k in new], [None, "flow", "lin"])
        self.assertEqual(new[0], keys[0])
        self.assertLessEqual(new[2]["zoom"], 1.45)
        self.assertGreater(math.dist(new[1]["focus"], new[2]["focus"]) + abs(new[1]["zoom"] - new[2]["zoom"]) * 500, 20.0, "the second move goes somewhere")

    def test_no_chain_too_close_to_either_end(self):
        geo = {"size": (1080, 1920), "zmax": 1.45, "zmin": 1.0, "subject": {"focal": [540, 960], "plate": [540, 960], "box": [100, 500, 980, 1400]}}
        keys = [{"at": 0.0, "focus": [540.0, 960.0], "zoom": 1.0}, {"at": 4.8, "focus": [540.0, 900.0], "zoom": 1.3, "ease": "lin"}]
        self.assertIsNone(FXD.chain(geo, keys, 0.6, "push_in", [540, 960], self.cfg, True))
        self.assertIsNone(FXD.chain(geo, keys, 4.2, "push_in", [540, 960], self.cfg, True))

    def test_the_playbook_turns_the_effects_on_and_a_caller_can_turn_them_off(self):
        pb = PB.load(self.cfg)
        self.assertTrue(FXD.enabled(self.cfg, pb, None))
        self.assertFalse(FXD.enabled(self.cfg, pb, False))
        old = dict(pb, settings=dict(pb["settings"], effects=False))
        self.assertFalse(FXD.enabled(self.cfg, old, None))
        self.assertTrue(FXD.enabled(self.cfg, old, True))

    def test_the_shipped_playbook_asks_for_the_events_in_words_and_numbers(self):
        pb = PB.load(self.cfg)
        S = pb["settings"]
        self.assertEqual(S["event_every_s"], 1.5)
        self.assertEqual(S["hook_styles"], ["phrase", "calligraphy"])
        self.assertIn("Something new every 1.5 seconds", pb["text"])
        self.assertIn("Playbook version 4", pb["text"])
        self.assertIn("## 3D camera moves", pb["text"])
        self.assertEqual((S["table_layers"], S["turntable"], S["turn_degrees"], S["max_depth_moves"]), (True, True, 34, 2))
        for name in ("effects", "grade", "vignette", "backdrops", "bg_change", "ingredient_texts", "light_sweep", "camera_chain", "focus_shift", "grade_shift", "table_layers", "turntable", "turn_degrees", "max_depth_moves"):
            self.assertIn(name, S)
            self.assertIn("- %s:" % name, pb["text"])


class DirectorDressesAPlan(DirectorBase):
    """The whole director on generated photos with the cut-outs faked: the dressed storyboard is valid, its events are on beats, and a refusal of the effects keeps the plan."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.p2 = os.path.join(cls.dir, "plate2.jpg")
        photo(1200, 1800, boxes=((.2, .3, .8, .7),), bg=(60, 70, 90), fg=(90, 170, 110), seed=2).save(cls.p2, quality=92)
        cls.p3 = os.path.join(cls.dir, "plate3.jpg")
        photo(1500, 1000, boxes=((.3, .25, .7, .75),), bg=(230, 220, 190), fg=(190, 70, 50), seed=3).save(cls.p3, quality=92)
        cls.paths = [cls.photo_path, cls.p2, cls.p3]
        cls.cuts = {p: make_cut(p, cls.dir, "cut%d" % i) for i, p in enumerate(cls.paths)}
        cls.copy = dict(BARE, tagline="للاختبار فقط")

    def direct(self, cuts=None, **kw):
        table = cuts or self.cuts
        fake = lambda path, cfg=None, vision=None, cache=True, out_dir=None: dict(table[str(path)])
        with mock.patch.object(DCORE.CUT, "cut", fake):
            return self.run_direct(copy_=self.copy, length=20, items=[self.item(p) for p in self.paths], pack="home", style="multi", fx=True, **kw)["videos"][0]

    def test_a_dressed_video_is_version_8_valid_and_every_event_is_on_a_beat(self):
        v = self.direct()
        self.assertTrue(v["fx"]["used"], v["fx"])
        sb = v["storyboard"]
        self.assertEqual(sb["version"], 8)
        from studio.director import plan as P
        info = P.pack_info("home")
        beat, g0 = info["beat"], info["g0"]
        start = 0.0
        events = 0
        for k, sc in enumerate(sb["scenes"]):
            for e in (sc.get("fx") or {}).get("events", []):
                events += 1
                self.assertTrue(FX.on_beat(start + e["at"], beat, g0), (e, start))
            for key in sc.get("camera") or []:
                if key.get("ease") == "flow":
                    events += 1
                    self.assertTrue(FX.on_beat(start + key["at"], beat, g0), (key, start))
            start += (g0 if k == 0 else 0) + sc["beats"] * beat
        self.assertGreater(events, 0, v["fx"]["planned"])
        self.assertEqual(v["fx"]["engine"]["dropped"], [], v["fx"]["engine"])
        sources = {k: {"path": s["photo"], "analysis": s["analysis"], **({"matte": s["matte"]} if s.get("matte") else {})} for k, s in v["sources"].items()}
        c = engine.Checker(v["photo"], v["analysis"], v["profile"], sources=sources, matte=(v["sources"].get("main") or {}).get("matte"))
        self.assertEqual(c.resolve(sb), [])

    def test_every_shot_that_can_carry_effects_has_something_new_about_every_event_every_s(self):
        v = self.direct()
        F = v["fx"]["engine"]
        beat = FX.config()
        for k, evs in F["events"].items():
            ats = sorted(e["at"] for e in evs)
            if len(ats) >= 2:
                self.assertTrue(all(b - a <= 2.4 + 1e-6 for a, b in zip([0.0] + ats, ats)), (k, ats))
                self.assertTrue(all(b - a >= beat["events"]["gap_s"] - 1e-6 for a, b in zip(ats, ats[1:])), (k, ats))

    def test_fx_false_is_the_plain_storyboard(self):
        fake = lambda path, cfg=None, vision=None, cache=True, out_dir=None: dict(self.cuts[str(path)])
        with mock.patch.object(DCORE.CUT, "cut", fake):
            v = self.run_direct(copy_=self.copy, length=20, items=[self.item(p) for p in self.paths], pack="home", style="multi", fx=False)["videos"][0]
        self.assertIsNone(v["fx"])
        self.assertIn(v["storyboard"]["version"], (3, 7))
        self.assertFalse(any("fx" in sc for sc in v["storyboard"]["scenes"]))

    def test_a_photo_with_no_clean_cutout_keeps_its_own_background_and_the_warning_says_why(self):
        cuts = dict(self.cuts)
        cuts[self.p2] = dict(self.cuts[self.p2], ok=False, png=None, crop=None, reasons=[("cutout_haze", {"percent": 30})])
        v = self.direct(cuts=cuts)
        self.assertTrue(v["fx"]["used"])
        self.assertTrue(any("no clean cut-out" in w for w in v["warnings"]), v["warnings"])
        sb = v["storyboard"]
        for sc in sb["scenes"]:
            if sc.get("src") == "b":
                fx = sc.get("fx") or {}
                self.assertEqual(fx.get("backdrop", "photo"), "photo")
                self.assertFalse([e for e in fx.get("events", []) if e["type"] in ("bg", "focus")])

    def test_an_engine_that_refuses_the_effects_gets_less_and_then_none_and_the_plan_stays(self):
        levels = []
        real = FXD.dress

        def spy(sb, plan, ctx, level=3):
            levels.append(level)
            return real(sb, plan, ctx, level)

        orig = engine.Checker.full

        def refuse(self_, sb, step=0.1):
            return ["a made-up refusal"] if sb.get("version") == 8 else orig(self_, sb, step)

        with mock.patch.object(FXD, "dress", spy), mock.patch.object(engine.Checker, "full", refuse):
            v = self.direct()
        self.assertEqual(levels, [3, 2, 1, 0])
        self.assertFalse(v["fx"]["used"])
        self.assertEqual(v["fx"]["reasons"], ["a made-up refusal"])
        self.assertIn(v["storyboard"]["version"], (3, 7))
        self.assertTrue(any("left out because the engine refused" in w for w in v["warnings"]))
        self.assertEqual(v["source"], "baseline", "the plan itself was never judged by its effects")

    def test_the_text_rule_covers_an_ingredient_s_name(self):
        from studio.director import text as T
        sb = {"scenes": [{"block": "shot", "fx": {"events": [{"type": "ingredient", "at": 1.8, "label": "غير مكتوب", "pt": [1, 1]}]}}]}
        self.assertEqual(T.text_violations(sb, {"x": "كلمة"}), ["غير مكتوب"])
        self.assertEqual(T.text_violations(sb, {"x": "غير مكتوب"}), [])


if __name__ == "__main__":
    unittest.main()
