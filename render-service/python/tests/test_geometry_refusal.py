# Unit tests of two things that used to be dead ends:
#  1. A photo the photo check fails only on its 9:16 crop (a crop the engine never makes: a wider photo is extended with mirrored bands) is no
#     longer refused by that reason; the director's geometry decides: refused only when the dish really is cut off (a tall photo whose middle
#     misses it), warned when partly, and the mirrored-band warning stays for a busy background.
#  2. A photo too narrow for more than one view of the dish, asked for as a multi-shot video: the director's refusal carries the real widths (for 2
#     views and for all of them).
# Generated images only; Groq is a fake.
#   cd render-service/python && <venv python> -m unittest tests.test_geometry_refusal
import os
import sys
import unittest

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from studio import check as CHECK, photo_check as PC  # noqa: E402
from studio.director import frames as FR, geometry, multi as MU, plan as P  # noqa: E402

from test_director import DirectorBase, VISION  # noqa: E402
from test_studio import FakeGroq, ok, photo  # noqa: E402

BOX = {"wide": (.05, .3, .95, .7), "narrow": (.25, .3, .75, .7), "tall_cut": (.25, .02, .75, .2), "tall_part": (.25, .12, .75, .30),
       "tall_mid": (.25, .4, .75, .6)}
FOCAL_Y = {"tall_cut": .11, "tall_part": .13}                              # the focal point of the tall photos (the others: the middle of the box)


def vision_for(name, **kw):
    x0, y0, x1, y1 = BOX[name]
    return dict(VISION, bbox={"x0": x0, "y0": y0, "x1": x1, "y1": y1}, focal_point={"x": (x0 + x1) / 2, "y": FOCAL_Y.get(name, (y0 + y1) / 2)}, **kw)


def make_photos(d):
    """name -> path: a wide photo whose dish is 90 % of its width (the photo check fails its 9:16 crop), the same on a busy background, the same
    blurred, tall photos with the dish cut / partly cut / in the middle, and a narrow photo."""
    out = {}
    rng = np.random.default_rng(3)
    specs = {"wide": (1800, 1350), "tall_cut": (900, 2400), "tall_part": (900, 2400), "tall_mid": (900, 2400), "narrow": (900, 1350)}
    for name, (w, h) in specs.items():
        out[name] = os.path.join(d, name + ".jpg")
        photo(w, h, boxes=(BOX[name],), bg=(120, 90, 60), fg=(200, 120, 60), seed=7).save(out[name], quality=92)
    arr = np.asarray(Image.open(out["wide"])).astype(np.float32)
    top, bottom = int(1350 * .28), int(1350 * .72)
    arr[:top] += rng.normal(0, 45, arr[:top].shape)
    arr[bottom:] += rng.normal(0, 45, arr[bottom:].shape)
    out["busy"] = os.path.join(d, "busy.jpg")
    Image.fromarray(arr.clip(0, 255).astype(np.uint8)).save(out["busy"], quality=92)
    out["blurred"] = os.path.join(d, "blurred.jpg")
    Image.open(out["wide"]).filter(ImageFilter.GaussianBlur(5)).save(out["blurred"], quality=92)
    return out


# ======================================================================================================== the director
class GeometryDecides(DirectorBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.p = make_photos(cls.dir)

    def build(self, name, style="single", box=None, **kw):
        path = self.p[name]
        return self.run_direct(items=[self.item(path, vision=vision_for(box or name))], style=style, **kw)["videos"][0]

    def test_a_crop_only_failure_is_the_geometrys_to_judge(self):
        pc = PC.check(self.p["wide"], self.cfg)
        self.assertEqual(pc["status"], "fail")                                                # what the check always said, unchanged
        self.assertEqual([r["code"] for r in pc["reasons"] if r["level"] == "fail"], ["crop_cuts_subject"])
        self.assertTrue(PC.crop_only_fail(pc, self.cfg))
        for style in ("single", "multi"):
            v = self.build("wide", style)                                                     # was refused as "photo_failed", now built
            self.assertEqual(v["length"]["actual"], 20.0, msg=style)
            self.assertFalse(any("cut off the main subject" in w or "photo check failed" in w for w in v["warnings"]), msg=v["warnings"])

    def test_a_real_failure_next_to_a_crop_failure_still_refuses(self):
        pc = PC.check(self.p["blurred"], self.cfg)
        fails = {r["code"] for r in pc["reasons"] if r["level"] == "fail"}
        self.assertTrue({"blurry", "crop_cuts_subject"} <= fails, fails)
        self.assertFalse(PC.crop_only_fail(pc, self.cfg))
        e = self.refused(items=[self.item(self.p["blurred"], vision=vision_for("wide"), check=pc)])
        self.assertEqual(e.code, "photo_failed")
        self.assertIn(pc["summary"], e.message)                                               # the director's words are what they were

    def test_crop_only_fail_helper(self):
        crop = lambda code, level="fail": {"code": code, "level": level}
        self.assertTrue(PC.crop_only_fail({"reasons": [crop("crop_cuts_subject"), crop("crop_too_small")]}, self.cfg))
        self.assertFalse(PC.crop_only_fail({"reasons": [crop("crop_cuts_subject"), crop("blurry")]}, self.cfg))
        self.assertFalse(PC.crop_only_fail({"reasons": [crop("crop_trims_subject", "warn")]}, self.cfg))            # nothing failed
        self.assertFalse(PC.crop_only_fail({"reasons": []}, self.cfg))
        self.assertTrue(PC.crop_only_fail({"reasons": [crop("blurry", "warn"), crop("crop_cuts_subject")]}, self.cfg))     # a warning elsewhere is not a failure

    def test_the_check_runs_the_vision_step_for_a_crop_only_failure_and_not_for_a_real_one(self):
        t = FakeGroq(ok(VISION))
        r = CHECK.run(self.p["wide"], self.cfg, transport=t, sleep=self.sleeps.append)
        self.assertEqual((r["vision"]["status"], len(t.calls)), ("ok", 1))
        self.assertEqual(r["photo_check"], PC.check(self.p["wide"], self.cfg))                # the photo check's own report is untouched
        self.assertEqual((set(r), r["photo_check"]["status"]), ({"file", "image_sha256", "overall", "photo_check", "vision"}, "fail"))
        t = FakeGroq(ok(VISION))
        r = CHECK.run(self.p["blurred"], self.cfg, transport=t, sleep=self.sleeps.append)     # a real failure: the owner will be asked again, no call
        self.assertEqual((r["vision"]["status"], t.calls), ("skipped", []))

    def test_a_busy_background_keeps_the_mirrored_band_warning(self):
        for style in ("single", "multi"):
            v = self.build("busy", style, box="wide")
            self.assertTrue(any("not plain" in w for w in v["warnings"]), msg=(style, v["warnings"]))
            self.assertFalse(any("not plain" in w for w in self.build("wide", style)["warnings"]))

    def test_a_tall_photo_whose_dish_the_engine_cuts_is_refused_partly_cut_is_warned_centred_is_fine(self):
        for name in ("tall_cut", "tall_part", "tall_mid"):
            self.assertEqual(PC.check(self.p[name], self.cfg)["status"], "pass", name)       # the check sees nothing wrong in any of them
        for style in ("single", "multi"):
            e = self.refused(items=[self.item(self.p["tall_cut"], vision=vision_for("tall_cut"))], style=style)
            self.assertEqual(e.code, "dish_cut", msg=style)
            self.assertLess(e.details["keeps"], self.cfg["photo_check"]["crop_keeps_fail"])
            self.assertIn("tall_cut.jpg", e.message)
        v = self.build("tall_part")
        self.assertTrue(any("partly outside" in w for w in v["warnings"]), v["warnings"])
        self.assertEqual(self.build("tall_mid")["warnings"], [])

    def test_a_square_photo_is_built(self):
        v = self.run_direct(style="single")["videos"][0]
        self.assertEqual((v["length"]["actual"], v["warnings"]), (20.0, []))


class ViewWidths(DirectorBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.p = make_photos(cls.dir)

    def geo(self, path, **kw):
        info = P.pack_info("grill")
        g = geometry.build(self.item(path, vision=vision_for("narrow")), info["style"], self.cfg, os.path.join(self.dir, "prep"), **kw)
        return info, g

    def test_one_view_is_refused_for_multi_with_the_real_widths_in_the_refusal(self):
        info, g = self.geo(self.p["narrow"])
        vw = FR.view_widths(g, info["style"], self.cfg)
        self.assertEqual(vw["have"], 1)
        e = self.refused(items=[self.item(self.p["narrow"], vision=vision_for("narrow"))], style="multi")
        self.assertEqual(e.code, "too_few_views")
        self.assertEqual((e.details["width"], e.details["views"], e.details["need_two"], e.details["need_all"], e.details["all_views"]),
                         (900, 1, vw["two"], vw["all"], vw["all_views"]))
        for n in (900, vw["two"], vw["all"], vw["all_views"]):
            self.assertIn(str(n), e.message)
        self.assertLess(vw["two"], vw["all"])
        self.assertGreater(vw["two"], 900)

    def test_the_widths_are_the_real_thresholds_a_photo_of_that_width_gives_that_many_views(self):
        info, g = self.geo(self.p["narrow"])
        vw = FR.view_widths(g, info["style"], self.cfg)

        def views_at(w):
            path = os.path.join(self.dir, "w%d.jpg" % w)
            photo(w, round(w * 1.5), boxes=(BOX["narrow"],), bg=(120, 90, 60), fg=(200, 120, 60), seed=7).save(path, quality=92)
            it = self.item(path, vision=vision_for("narrow"))
            gg = geometry.build(it, info["style"], self.cfg, os.path.join(self.dir, "prep"), True)
            return MU.Pool([gg], [it], self.cfg).count()

        self.assertLess(views_at(vw["two"] - 10), 2)
        self.assertGreaterEqual(views_at(vw["two"]), 2)
        self.assertLess(views_at(vw["all"] - 10), vw["all_views"])
        self.assertEqual(views_at(vw["all"]), vw["all_views"])

    def test_auto_with_one_narrow_photo_is_single_and_two_narrow_photos_can_be_cut_between(self):
        r = self.run_direct(items=[self.item(self.p["narrow"], vision=vision_for("narrow"))], style="auto")
        self.assertEqual((r["mode"], len(r["videos"])), ("single", 1))
        two = [self.item(self.p["narrow"], vision=vision_for("narrow")), self.item(self.p["tall_mid"], vision=vision_for("tall_mid"))]
        r = self.run_direct(items=two, style="auto")
        self.assertEqual((r["mode"], r["videos"][0]["storyboard"]["version"]), ("multi", 3))


if __name__ == "__main__":
    unittest.main()
