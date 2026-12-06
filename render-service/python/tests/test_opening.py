# The opening clip (storyboard version 6): the hook played over a video clip, then the coded edit as before.
# The engine's rules for it (the validator), the director's use of it (the plan is unchanged, a clip it cannot take is left out and said), and real frames:
# the hook shows the clip, what follows shows the photo. Versions 1-5 are guarded by the snapshot tests in test_multishot / test_storyboard.
#   cd render-service/python && <venv python> -m unittest tests.test_opening
import copy
import os
import subprocess
import sys
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401
from studio import cutout as CUT  # noqa: E402
from studio.director import DirectorRefusal, engine, text as T  # noqa: E402
from storyboard.clip import Clip  # noqa: E402
from storyboard.photo import PhotoError  # noqa: E402
from storyboard.timeline import StoryboardError, base_version, shop_from_profile  # noqa: E402
from storyboard.video import Canvas, build  # noqa: E402

from test_cutout import fake_model  # noqa: E402
from test_director import BARE, COPY, DirectorBase, VISION  # noqa: E402


def make_clip(path, seconds, colour="magenta", size="540x960", fps=24):
    """A plain-colour clip with a changing counter-like stripe, so every frame differs; sound is added (it must be ignored)."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=%s:s=%s:r=%d:d=%s" % (colour, size, fps, seconds),
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=%s" % seconds, "-vf", "drawbox=x=iw/2-40:y='mod(t*200,ih)':w=80:h=40:color=white:t=fill",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path], check=True)
    return path


def job_of(v):
    return {"storyboard": v["storyboard"], "analysis": v["analysis"], "photo": v["photo"], "shop": shop_from_profile(v["profile"]), "sources": v.get("sources") or {}}


def dominant(arr):
    """Mean R, G, B of a frame."""
    return [float(arr[:, :, i].mean()) for i in range(3)]


class OpeningClip(DirectorBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clip = make_clip(os.path.join(cls.dir, "open5.mp4"), 5)
        cls.short = make_clip(os.path.join(cls.dir, "open1.mp4"), 1.5)

    def go(self, **kw):
        kw.setdefault("style", "multi")
        return self.run_direct(**kw)

    def test_the_plan_gets_a_version_6_storyboard_with_the_clip_as_its_hook(self):
        r = self.go(clip=self.clip)
        v = r["videos"][0]
        sb = v["storyboard"]
        self.assertEqual((sb["version"], base_version(sb)), (6, 3))
        self.assertEqual(sb["sources"][0], "clip")
        hook = sb["scenes"][0]
        self.assertEqual((hook["src"], hook["move"]), ("clip", "hold"))
        self.assertFalse({"crop", "focus", "zoom", "enter", "pop", "sweep", "punch"} & set(hook))
        self.assertTrue(all(s.get("src") != "clip" for s in sb["scenes"][1:]))
        self.assertTrue(v["opening"]["used"])
        self.assertEqual(v["sources"]["clip"], {"kind": "video", "video": os.path.abspath(self.clip)})
        self.assertEqual(T.text_violations(sb, COPY), [])                       # the text rule holds: only the owner's strings
        self.assertEqual(engine.Checker(v["photo"], v["analysis"], v["profile"], sources={"clip": v["sources"]["clip"], **{k: dict(s, path=s["photo"]) for k, s in v["sources"].items() if k != "clip"}}).full(sb, 0.5), [])

    def test_without_a_clip_the_storyboard_is_the_one_it_always_was(self):
        a = self.go()["videos"][0]["storyboard"]
        self.assertEqual(a["version"], 3)
        self.assertNotIn("clip", a["sources"])

    def test_a_clip_shorter_than_the_hook_is_left_out_and_the_warning_says_why(self):
        r = self.go(clip=self.short)
        v = r["videos"][0]
        self.assertFalse(v["opening"]["used"])
        self.assertIn("1.", v["opening"]["reason"])
        self.assertEqual(v["storyboard"]["version"], 3)                          # the video is the plain one
        self.assertIn("opening clip was not used", r["warnings"][0])
        self.assertIn("only 1.5", r["warnings"][0])

    def test_a_clip_that_is_not_a_video_is_left_out_and_said(self):
        junk = os.path.join(self.dir, "junk.mp4")
        with open(junk, "wb") as f:
            f.write(b"not a video at all")
        r = self.go(clip=junk)
        self.assertFalse(r["videos"][0]["opening"]["used"])
        self.assertIn("not a readable video", r["warnings"][0])

    def test_a_clip_that_is_not_there_is_refused(self):
        with self.assertRaises(DirectorRefusal) as cm:
            self.go(clip=os.path.join(self.dir, "nowhere.mp4"))
        self.assertEqual(cm.exception.code, "bad_clip")

    def test_a_clip_makes_the_video_a_multi_one_even_when_single_was_asked(self):
        self.assertEqual(self.go(style="single", clip=self.clip)["videos"][0]["storyboard"]["version"], 6)

    def test_the_engines_rules_for_version_6(self):
        v = self.go(clip=self.clip)["videos"][0]
        srcs = {"clip": v["sources"]["clip"], **{k: dict(s, path=s["photo"]) for k, s in v["sources"].items() if k != "clip"}}

        def problems(sb, sources=srcs):
            return engine.Checker(v["photo"], v["analysis"], v["profile"], sources=sources).resolve(sb)

        base = v["storyboard"]
        self.assertEqual(problems(base), [])
        longer = copy.deepcopy(base)
        longer["scenes"][0].pop("beats")
        longer["scenes"][0]["dur"] = 4.4
        short_srcs = {**srcs, "clip": {"kind": "video", "video": self.short}}
        self.assertTrue(any("the opening clip only 1.50 s" in p for p in problems(longer, short_srcs)))
        two = copy.deepcopy(base)
        two["scenes"][1]["src"] = "clip"
        self.assertTrue(any("only the hook shows the clip" in p for p in problems(two)))
        framed = copy.deepcopy(base)
        framed["scenes"][0]["crop"] = [0, 0, 100, 200]
        self.assertTrue(any("scenes[0].crop" in p for p in problems(framed)))
        not_first = copy.deepcopy(base)
        not_first["scenes"][0]["src"] = "main"
        self.assertTrue(any('scenes[0].src: "clip"' in p for p in problems(not_first)))
        no_source = copy.deepcopy(base)
        self.assertTrue(any("one video source" in p for p in problems(no_source, {k: s for k, s in srcs.items() if k != "clip"})))
        v5 = dict(copy.deepcopy(base), version=5)                                 # versions before 6 do not take a clip
        self.assertTrue(problems(v5))

    def test_the_hook_shows_the_clip_and_the_rest_shows_the_photo(self):
        v = self.go(clip=self.clip)["videos"][0]
        R = build(job_of(v))
        cv = Canvas()
        hook_end = R.tl["scenes"][0]["dur"]
        a = cv.frame(R, 0.6)
        r, g, b = dominant(a)
        self.assertGreater(min(r, b), 2 * g, "the hook is magenta (the clip), got %s" % [r, g, b])
        later = dominant(cv.frame(R, hook_end + 1.0))
        self.assertLess(later[2], later[0] * 0.8, "after the hook the photo (warm colours) is shown, got %s" % later)
        c1 = np.asarray(Clip(self.clip, 24).image_at(0.6))[:, :, :3].astype(int)
        self.assertEqual(c1.shape, (1920, 1080, 3))                                # the clip fills the frame: 9:16, cover-fitted

    def test_the_clip_moves(self):
        v = self.go(clip=self.clip)["videos"][0]
        R = build(job_of(v))
        cv = Canvas()
        a = cv.frame(R, 0.5)[:, :, :3].copy()                                     # (the canvas reuses one buffer)
        self.assertFalse(np.array_equal(a, cv.frame(R, 1.5)[:, :, :3]))

    def test_a_wide_clip_is_cover_fitted(self):
        wide = make_clip(os.path.join(self.dir, "wide.mp4"), 2, size="960x540")
        c = Clip(wide, 24)
        self.assertEqual(c.source_size, (960, 540))
        self.assertEqual((np.asarray(c.image_at(0.5)).shape[:2], c.frames), ((1920, 1080), 48))

    def test_the_cutout_look_takes_a_clip_too(self):
        with mock.patch.object(CUT, "run_model", fake_model()):
            r = self.go(clip=self.clip, look="cutout")
        v = r["videos"][0]
        sb = v["storyboard"]
        self.assertEqual((sb["version"], base_version(sb)), (6, 4))
        self.assertNotIn("clip", sb["stages"])
        self.assertTrue(v["opening"]["used"])
        R = build(job_of(v))
        red, green, blue = dominant(Canvas().frame(R, 0.6))
        self.assertGreater(min(red, blue), 2 * green)

    def test_a_clip_that_is_gone_at_render_time_is_refused_by_the_engine(self):
        v = self.go(clip=self.clip)["videos"][0]
        job = job_of(v)
        job["sources"] = {**job["sources"], "clip": {"kind": "video", "video": os.path.join(self.dir, "gone.mp4")}}
        with self.assertRaises(PhotoError):
            build(job)


class VersionsBefore6(unittest.TestCase):
    def test_a_bad_version_names_6_among_the_ones_there_are(self):
        from storyboard.timeline import load_style, resolve
        with self.assertRaises(StoryboardError) as cm:
            resolve({"version": 9, "scenes": []}, {"items": []}, load_style("food"), mock.Mock(base=1.0), {"name": "x"})
        self.assertTrue(any("or 6" in p for p in cm.exception.problems))


if __name__ == "__main__":
    unittest.main()
