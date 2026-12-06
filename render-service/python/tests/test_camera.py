# Camera paths (studio/director/camera.py, studio/camera_step.py, the version-3 shot's own "camera" in storyboard/timeline.py): every shot of a multi-shot video moves
# the way an operator moves a camera by hand, from the vision model's spots and moves or, with no model or when it failed, from the geometry's own: the fallback
# is never a run of static cuts. The model is always a fake transport here.
#   cd render-service/python && <venv python> -m unittest tests.test_camera
import copy
import json
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from studio import camera_step as CS, vision_step as VS  # noqa: E402
from studio.director import camera as CA, core as DCORE, engine, frames as FR, geometry, plan as P  # noqa: E402

from test_director import COPY, DirectorBase  # noqa: E402
from test_studio import FakeGroq, ok, photo  # noqa: E402

SPOTS = {"spots": [{"what": "the skin of the chicken", "x": 0.5, "y": 0.45}, {"what": "the rice", "x": 0.3, "y": 0.6}, {"what": "the rim", "x": 0.8, "y": 0.4}],
         "moves": [{"kind": "push_in", "spot": 0}, {"kind": "pan_left", "spot": 1}, {"kind": "pull_back", "spot": 2}, {"kind": "fall", "spot": 1}]}


class CameraBase(DirectorBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.p2 = os.path.join(cls.dir, "plate2.jpg")
        photo(1200, 1800, boxes=((.2, .3, .8, .7),), bg=(60, 70, 90), fg=(90, 170, 110), seed=2).save(cls.p2, quality=92)
        cls.p3 = os.path.join(cls.dir, "plate3.jpg")
        photo(1500, 1000, boxes=((.3, .25, .7, .75),), bg=(230, 220, 190), fg=(190, 70, 50), seed=3).save(cls.p3, quality=92)

    def geo(self, path=None, pack="grill"):
        return geometry.build(self.item(path), P.pack_info(pack)["style"], self.cfg, os.path.join(self.dir, "prep"))

    def multi(self, n=1, **kw):
        items = [self.item()] + [self.item(p) for p in (self.p2, self.p3)[:n - 1]]
        kw.setdefault("style", "multi")
        return self.run_direct(items=items, **kw)["videos"][0]

    def valid(self, v):
        return engine.Checker(v["photo"], v["analysis"], v["profile"], sources={k: {"path": s["photo"], "analysis": s["analysis"]} for k, s in (v.get("sources") or {}).items()}).resolve(v["storyboard"])

    def assert_moving(self, sb):
        """Every hook and shot moves: its own camera path really changes (zoom or place), or it pushes or pulls; only the punch-in's shot holds (it steps on the beat)."""
        for i, s in enumerate(sb["scenes"]):
            if s["block"] not in ("hook", "shot", "price"):
                continue
            if s.get("camera"):
                a, b = s["camera"][0], s["camera"][-1]
                self.assertGreater(len(s["camera"]), 1, i)
                self.assertTrue(abs(a["zoom"] - b["zoom"]) > 0.05 or math.dist(a["focus"], b["focus"]) > 40, (i, s["camera"]))
            elif s.get("punch"):
                self.assertEqual(s.get("move"), "hold")
            else:
                self.assertIn(s.get("move"), ("push", "pull"), (i, s))


class PathGeometry(CameraBase):
    def test_every_kind_travels_the_way_it_says_and_stays_inside_the_photo(self):
        g = self.geo()
        w, h = g["size"]
        for spot in ((0.5, 0.5), (0.15, 0.2), (0.9, 0.9)):
            P_ = [spot[0] * w, spot[1] * h]
            for kind in CA.KINDS:
                path = CA.make_path(g, kind, P_, self.cfg, 1.8)
                self.assertIsNotNone(path, (kind, spot))
                self.assertEqual([k["at"] for k in path], [0.0, 1.8])
                self.assertIn(path[-1]["ease"], ("io", "lin"))
                for k in path:
                    self.assertTrue(max(g["zmin"], 1.0) <= k["zoom"] <= g["zmax"], (kind, spot, k))
                    cx, cy = FR.centre_of(FR.window(g, k["zoom"], *k["focus"]))
                    self.assertTrue(abs(cx - k["focus"][0]) < 1.5 and abs(cy - k["focus"][1]) < 1.5, (kind, spot, k, (cx, cy)))      # the camera is where it says: nothing is clamped later
                (a, b) = path
                dx, dy, dz = b["focus"][0] - a["focus"][0], b["focus"][1] - a["focus"][1], b["zoom"] / a["zoom"] - 1
                if kind == "push_in":
                    self.assertGreater(dz, 0.1)
                if kind == "pull_back":
                    self.assertLess(dz, -0.1)
                if kind == "pan_left":
                    self.assertLess(dx, -0.07 * w)
                if kind == "pan_right":
                    self.assertGreater(dx, 0.07 * w)
                if kind == "rise":
                    self.assertLess(dy, 0)
                if kind == "fall":
                    self.assertGreater(dy, 0)

    def test_a_push_ends_on_the_spot(self):
        g = self.geo()
        w, h = g["size"]
        path = CA.make_path(g, "push_in", [0.45 * w, 0.5 * h], self.cfg, 2.0)
        self.assertTrue(abs(path[-1]["focus"][0] - 0.45 * w) < 2 and abs(path[-1]["focus"][1] - 0.5 * h) < 2, path)

    def test_a_photo_that_cannot_zoom_gets_no_path_and_keeps_its_classic_move(self):
        flat = dict(self.geo(), zmax=1.02)
        for kind in CA.KINDS:
            self.assertIsNone(CA.make_path(flat, kind, [700, 700], self.cfg, 2.0), kind)

    def test_the_zoom_never_passes_what_the_photo_allows(self):
        g = dict(self.geo(), zmax=1.3)
        for kind in CA.KINDS:
            path = CA.make_path(g, kind, [700, 700], self.cfg, 2.0)
            if path:
                self.assertTrue(all(k["zoom"] <= 1.3 - self.cfg["director"]["multi"]["frames"]["zoom_margin"] for k in path), (kind, path))

    def test_the_default_hints_are_the_geometrys_and_a_pan_turns_the_other_way_when_it_repeats(self):
        g = self.geo()
        h = CA.default_hints(g, self.cfg)
        self.assertEqual(h["source"], "default")
        self.assertTrue(all(0 <= s["x"] <= 1 and 0 <= s["y"] <= 1 for s in h["spots"]))
        self.assertTrue(all(m["kind"] in CA.KINDS and 0 <= m["spot"] < len(h["spots"]) for m in h["moves"]))
        self.assertEqual(CA.alternate("pan_left", {"side": "pan_left"}), "pan_right")
        self.assertEqual(CA.alternate("pan_left", {"side": "pan_right"}), "pan_left")
        self.assertEqual(CA.alternate("rise", {"lift": "rise"}), "fall")
        self.assertEqual(CA.alternate("push_in", {"side": "push_in"}), "push_in")


class MovingVideos(CameraBase):
    def test_every_plan_moves_and_the_engine_accepts_it(self):
        for pack, n, length in (("grill", 1, 20), ("home", 2, 20), ("sweets", 3, 24), ("grill", 1, 12), ("grill", 2, 40)):
            v = self.multi(n=n, pack=pack, length=length)
            self.assertEqual(self.valid(v), [], (pack, n, length))
            self.assert_moving(v["storyboard"])
            self.assertTrue(any(s.get("camera") for s in v["storyboard"]["scenes"]), (pack, n, length))
            self.assertTrue(any("[camera:" in line for line in v["scenes"]), v["scenes"])

    def test_a_pan_or_a_rise_does_not_repeat_its_direction_and_no_kind_repeats_in_a_row(self):
        v = self.multi(n=1, length=30)
        kinds = [s["camera_kind"] for s in [v["plan"]["hook"]] + v["plan"]["shots"] if s.get("camera")]
        self.assertGreaterEqual(len(kinds), 4)
        for a, b in zip(kinds, kinds[1:]):
            self.assertNotEqual(a, b, kinds)
        sides = [k for k in kinds if k in ("pan_left", "pan_right")]
        for a, b in zip(sides, sides[1:]):
            self.assertNotEqual(a, b, kinds)

    def test_the_fallback_after_a_refused_llm_plan_still_moves(self):
        t = FakeGroq(ok("not a plan"), ok("still not a plan"))
        v = self.run_direct(use_llm=True, transport=t, style="multi", pack="grill", items=[self.item(), self.item(self.p2)])["videos"][0]
        self.assertEqual((v["source"], len(t.calls)), ("fallback", 2))
        self.assertEqual(self.valid(v), [])
        self.assert_moving(v["storyboard"])
        self.assertTrue(any(s.get("camera") for s in v["storyboard"]["scenes"]))

    def test_the_classic_path_never_holds_either(self):
        self.cfg["director"]["multi"]["camera"]["enabled"] = False
        try:
            for pack, n in (("grill", 1), ("home", 2), ("sweets", 3)):
                v = self.multi(n=n, pack=pack, length=24)
                self.assertEqual(self.valid(v), [])
                self.assertFalse(any(s.get("camera") for s in v["storyboard"]["scenes"]))
                self.assert_moving(v["storyboard"])
        finally:
            self.cfg["director"]["multi"]["camera"]["enabled"] = True

    def test_the_text_is_untouched_by_the_camera(self):
        v = self.multi(n=2)
        sb = copy.deepcopy(v["storyboard"])
        for s in sb["scenes"]:
            s.pop("camera", None)
        from studio.director import text as T
        self.assertEqual(T.text_violations(v["storyboard"], T.read_copy(COPY, self.cfg)), [])
        self.assertEqual(T.screen_strings(v["storyboard"]), T.screen_strings(sb))

    def test_a_photo_too_small_to_zoom_keeps_its_push_or_pull(self):
        g = [self.geo(), self.geo(self.p2)]
        for x in g:
            x["zmax"] = 1.03
        pl = CA.Planner(g, self.cfg)
        plan = {"hook": {"photo": 0, "crop": [0, 0, 100, 100]}, "hook_beats": 4, "hook_style": "pop", "variant": 0, "shots": [{"block": "shot", "photo": 0, "beats": 3, "crop": [0, 0, 100, 177]}], "ribbon_scene": None}
        info = P.pack_info("grill")
        from studio.director import text as T
        text = T.place(T.read_copy(COPY, self.cfg), info["style"], self.cfg)
        pl.attach(plan, info, text)
        self.assertNotIn("camera", plan["shots"][0])
        self.assertNotIn("camera", plan["hook"])


class VisionHints(CameraBase):
    def test_the_hints_come_from_the_model_and_a_failure_falls_back_to_the_geometry(self):
        g = self.geo()
        hints, warns = DCORE.camera_hints([g], self.cfg, True, True, FakeGroq(ok(SPOTS)), self.sleeps.append)
        self.assertEqual((hints[0]["source"], warns), ("vision", []))
        self.assertEqual([m["kind"] for m in hints[0]["moves"]], [m["kind"] for m in SPOTS["moves"]])
        hints, warns = DCORE.camera_hints([self.geo(self.p2)], self.cfg, True, True, FakeGroq(ok("junk"), ok("junk")), self.sleeps.append)
        self.assertEqual(hints[0]["source"], "default")
        self.assertEqual([w[0] for w in warns], ["director_warn_camera_default"])
        hints, warns = DCORE.camera_hints([g], self.cfg, False)
        self.assertEqual((hints[0]["source"], warns), ("default", []))

    def test_a_planner_follows_the_models_spots(self):
        g = self.geo()
        hints = [CA.hints_from_vision(CS.analyze(g["path"], self.cfg, transport=FakeGroq(ok(SPOTS)), sleep=self.sleeps.append)["data"])]
        w, h = g["size"]
        pl = CA.Planner([g], self.cfg, hints)
        info = P.pack_info("grill")
        from studio.director import text as T
        text = T.place(T.read_copy(COPY, self.cfg), info["style"], self.cfg)
        crop = FR.window(g, 1.3, w / 2, h / 2)
        plan = {"hook": {"photo": 0, "crop": crop}, "hook_beats": 4, "hook_style": "pop", "variant": 0, "ribbon_scene": None,
                "shots": [{"block": "shot", "photo": 0, "beats": 4, "crop": crop}, {"block": "shot", "photo": 0, "beats": 4, "crop": crop}, {"block": "shot", "photo": 0, "beats": 3, "crop": crop}]}
        pl.attach(plan, info, text)
        s = plan["shots"]
        self.assertEqual([x["camera_kind"] for x in s], ["push_in", "pan_left", "pull_back"])
        self.assertEqual(s[0]["camera_what"], "the skin of the chicken")
        self.assertTrue(abs(s[0]["camera"][-1]["focus"][0] - 0.5 * w) < 2 and abs(s[0]["camera"][-1]["focus"][1] - 0.45 * h) < 2)        # the push ends on the first spot
        self.assertLess(s[1]["camera"][-1]["focus"][0], s[1]["camera"][0]["focus"][0])                                                  # the pan goes left
        self.assertEqual(s[0]["camera"][-1]["at"], 4 * info["beat"])

    def test_the_camera_step_maps_a_tall_photos_spots_back_and_caches_them(self):
        tall = os.path.join(self.dir, "tall_cam.jpg")
        photo(600, 1200).save(tall, quality=92)                                           # on its 1200 canvas the photo spans x 0.25 - 0.75
        raw = dict(SPOTS, spots=[{"what": "a", "x": 0.5, "y": 0.5}, {"what": "b", "x": 0.3, "y": 0.2}, {"what": "c", "x": 0.7, "y": 0.8}])
        t = FakeGroq(ok(raw))
        e = CS.analyze(tall, self.cfg, transport=t, sleep=self.sleeps.append)
        self.assertEqual([(s["x"], s["y"]) for s in e["data"]["spots"]], [(0.5, 0.5), (0.1, 0.2), (0.9, 0.8)])
        sent = json.dumps(t.calls[0]["payload"], ensure_ascii=False)
        for word in ("price", "never", "grey"):
            self.assertIn(word, sent)
        t2 = FakeGroq()
        again = CS.analyze(tall, self.cfg, transport=t2, sleep=self.sleeps.append)
        self.assertEqual((again["cached"], again["data"], t2.calls), (True, e["data"], []))

    def test_the_camera_step_asks_again_once_and_then_fails_cleanly(self):
        tall = os.path.join(self.dir, "tall_cam2.jpg")
        photo(600, 1200, seed=5).save(tall, quality=92)
        good = dict(SPOTS, spots=[{"what": "a", "x": 0.5, "y": 0.5}, {"what": "b", "x": 0.3, "y": 0.2}, {"what": "c", "x": 0.7, "y": 0.8}])     # (on this photo: x 0.25 - 0.75 is the photo)
        bar = dict(good, spots=[{"what": "nothing", "x": 0.05, "y": 0.5}] + good["spots"][1:])        # x 0.05 is in the grey bar
        t = FakeGroq(ok(bar), ok(good))
        e = CS.analyze(tall, self.cfg, transport=t, sleep=self.sleeps.append, use_cache=False)
        self.assertEqual((len(t.calls), e["usage"]["calls"]), (2, 2))
        self.assertIn("grey bar", json.dumps(t.calls[1]["payload"]))
        wrong = dict(good, moves=[{"kind": "spin", "spot": 0}] * 3)
        with self.assertRaises(VS.VisionError) as cm:
            CS.analyze(tall, self.cfg, transport=FakeGroq(ok(wrong), ok(wrong), ok(good)), sleep=self.sleeps.append, use_cache=False)
        self.assertEqual(cm.exception.code, "invalid_output")


class ShotCameraInTheEngine(CameraBase):
    def setUp(self):
        super().setUp()
        self.v = self.multi(n=2, pack="grill", length=20)
        self.sb = copy.deepcopy(self.v["storyboard"])
        self.i = next(i for i, s in enumerate(self.sb["scenes"]) if s["block"] == "shot" and s.get("camera"))

    def problems(self, sb):
        return engine.Checker(self.v["photo"], self.v["analysis"], self.v["profile"], sources={k: {"path": s["photo"], "analysis": s["analysis"]} for k, s in (self.v.get("sources") or {}).items()}).resolve(sb)

    def test_a_shot_with_its_own_camera_is_valid(self):
        self.assertEqual(self.problems(self.sb), [])

    def test_the_cameras_own_path_replaces_the_framing(self):
        self.sb["scenes"][self.i]["crop"] = [0, 0, 100, 177]
        self.assertTrue(any("the shot's own camera path replaces its framing" in p for p in self.problems(self.sb)))

    def test_only_a_shot_in_version_three_may_ease_and_only_io_or_lin(self):
        self.sb["scenes"][self.i]["camera"][-1]["ease"] = "bounce"
        self.assertTrue(any("ease" in p for p in self.problems(self.sb)))
        self.sb["scenes"][self.i]["camera"][-1]["ease"] = "lin"
        self.assertEqual(self.problems(self.sb), [])

    def test_a_zoom_the_photo_cannot_take_is_refused(self):
        self.sb["scenes"][self.i]["camera"][-1]["zoom"] = 9.0
        self.assertTrue(any("zoom" in p for p in self.problems(self.sb)))

    def test_a_keyframe_after_the_end_of_the_shot_is_refused(self):
        self.sb["scenes"][self.i]["camera"][-1]["at"] = 99
        self.assertTrue(any(".at" in p for p in self.problems(self.sb)))


if __name__ == "__main__":
    unittest.main()
