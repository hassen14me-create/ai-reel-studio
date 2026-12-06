# Unit tests of the director (studio/director): the refusals, the text rule (the screen shows only what the owner typed; a price and an
# offer only when typed), the baseline plans being valid for the engine at 8, 20 and 40 s in every pack, the Groq plan layer with Groq
# always a fake transport (a valid plan, garbage -> the fallback, no key -> the fallback, the cache), the photo geometry and the CLI.
#   cd render-service/python && <venv python> -m unittest tests.test_director   (or discover -s tests, with the rest)
import contextlib
import copy
import io
import json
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
from studio import config as CFG, direct as CLI, photo_check as PC, vision_step as VS  # noqa: E402
from studio.director import DirectorRefusal, direct, geometry, llm, plan as P, summary, text as T, write_outputs  # noqa: E402
from studio.director import engine  # noqa: E402
from storyboard.timeline import resolve  # noqa: E402

from test_studio import FakeGroq, KEY, ok, photo, read, status  # noqa: E402

COPY = {"shop_name": "محل تجريبي", "headline": "نص تجريبي", "tagline": "للاختبار فقط", "price": "٧٠٠٠ دينار", "offer": "عرض تجريبي", "cta": "زر تجريبي"}
BARE = {"shop_name": "محل تجريبي", "headline": "نص تجريبي", "cta": "زر تجريبي"}
VISION = {"is_food": True, "dish_name": "a test dish", "category": "grill", "main_colors": ["brown"], "focal_point": {"x": 0.5, "y": 0.5},
          "bbox": {"x0": 0.2, "y0": 0.2, "x1": 0.8, "y1": 0.8}, "plating": "a round tray", "background": "a table", "quality_issues": [],
          "confidence": 0.9}
STRUCTURAL = {"block", "style", "focus", "move", "in", "type", "note", "version", "typed", "ease"}      # "typed" is checked line by line


def strings(o, key=None):
    """Every string in a JSON value, except the values of structural keys (block names, styles, focus ids ...)."""
    if isinstance(o, str):
        return [] if key in STRUCTURAL else [o]
    if isinstance(o, dict):
        return [s for k, v in o.items() for s in strings(v, k)]
    if isinstance(o, list):
        return [s for v in o for s in strings(v, key)]
    return []


class DirectorBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = cls.tmp.name
        cls.cfg = CFG.load()
        cls.cfg["director"]["probe_step"] = 0.5          # the safe-zone probe at half the engine's resolution: four times faster (the CLI test uses 0.1)
        cls.photo_path = os.path.join(cls.dir, "dish.jpg")
        photo(1400, 1400, boxes=((.25, .25, .75, .75),), bg=(120, 90, 60), fg=(200, 120, 60)).save(cls.photo_path, quality=92)
        cls.out = os.path.join(cls.dir, "out")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        patcher = mock.patch.dict(os.environ, {"GROQ_API_KEY": KEY, "STUDIO_CACHE_DIR": self.cache.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        net = mock.patch.object(VS, "_urllib_transport", side_effect=AssertionError("a test reached the network"))
        net.start()
        self.addCleanup(net.stop)
        self.sleeps = []

    def item(self, path=None, vision=None, check=None):
        path = path or self.photo_path
        return {"path": path, "photo_check": check or PC.check(path, self.cfg), "vision": {"status": "ok", "data": dict(VISION, **(vision or {}))}}

    def run_direct(self, copy_=None, length=20, items=None, **kw):
        kw.setdefault("use_llm", False)
        return direct([self.item()] if items is None else items, COPY if copy_ is None else copy_, length, cfg=self.cfg, out_dir=os.path.join(self.dir, "prep"),
                      sleep=self.sleeps.append, **kw)

    def refused(self, **kw):
        with self.assertRaises(DirectorRefusal) as cm:
            self.run_direct(**kw)
        return cm.exception


class RefusalTests(DirectorBase):
    def test_not_food(self):
        e = self.refused(items=[self.item(vision={"is_food": False, "category": "unknown"})])
        self.assertEqual(e.code, "not_food")
        self.assertIn("dish.jpg", e.message)
        self.assertIn("food", e.message)

    def test_failed_photo_check(self):
        tiny = os.path.join(self.dir, "tiny.jpg")
        photo(200, 200).save(tiny)
        check = PC.check(tiny, self.cfg)
        self.assertEqual(check["status"], "fail")
        e = self.refused(items=[self.item(path=tiny, check=check)])
        self.assertEqual(e.code, "photo_failed")
        self.assertIn(check["summary"], e.message)                  # the photo check's own words, for the owner

    def test_any_bad_photo_refuses_the_lot_and_says_which(self):
        e = self.refused(items=[self.item(), self.item(vision={"is_food": False})])
        self.assertEqual([p["code"] for p in e.details["problems"]], ["not_food"])

    def test_incomplete_report(self):
        it = self.item()
        it["vision"] = {"status": "error", "error": {"code": "missing_key"}}
        self.assertEqual(self.refused(items=[it]).code, "photo_incomplete")
        self.assertEqual(self.refused(items=[]).code, "no_photos")

    def test_pack(self):
        e = self.refused(items=[self.item(vision={"category": "unknown"})])
        self.assertEqual(e.code, "unknown_category")                # without a pack: ask for one
        self.assertIn("home, grill, sweets", e.message)
        r = self.run_direct(items=[self.item(vision={"category": "unknown"})], pack="sweets", length=20)
        self.assertEqual((r["pack"], r["pack_source"]), ("sweets", "override"))
        self.assertEqual(self.refused(pack="pizza").code, "bad_pack")
        two = [self.item(vision={"category": "grill"}), self.item(vision={"category": "home"})]
        self.assertEqual(self.refused(items=two).code, "mixed_categories")

    def test_length(self):
        for bad in (50, 41, 7.9, 0, -3, "20", None, True):
            with self.subTest(bad):
                self.assertEqual(self.refused(length=bad).code, "bad_length")

    def test_copy_fields(self):
        self.assertEqual(self.refused(copy_=dict(COPY, color="red")).code, "copy_unknown_field")
        self.assertEqual(self.refused(copy_=dict(COPY, price=7000)).code, "copy_not_text")
        self.assertEqual(self.refused(copy_=dict(COPY, headline="a\nb")).code, "copy_not_text")
        self.assertEqual(self.refused(copy_="text").code, "copy_not_an_object")
        T.read_copy(dict(COPY, _note="a note is fine"), self.cfg)

    def test_the_engine_needs_three_texts(self):
        for missing in (["shop_name"], ["headline"], ["cta"], ["shop_name", "headline", "cta"]):
            with self.subTest(missing):
                e = self.refused(copy_={k: v for k, v in COPY.items() if k not in missing})
                self.assertEqual((e.code, e.details["fields"]), ("missing_text", missing))
        e = self.refused(copy_=dict(COPY, headline="   ", cta=""))                  # blank is missing
        self.assertEqual(e.details["fields"], ["headline", "cta"])

    def test_text_that_does_not_fit_is_refused_not_cut(self):
        self.assertEqual(self.refused(copy_=dict(COPY, headline="واحد اثنين ثلاثة اربعة خمسة")).code, "text_too_long")
        self.assertEqual(self.refused(copy_=dict(COPY, headline="كلمةطويلةجداجدا")).code, "text_too_long")
        e = self.refused(copy_=dict(COPY, tagline="x" * 33, offer="x" * 15, cta="x" * 13, price="٧٠٠٠" * 5))
        self.assertEqual(e.details["fields"], ["cta", "offer", "price", "tagline"])  # every problem at once
        self.assertEqual(self.refused(copy_=dict(COPY, price="سعر خاص")).code, "text_too_long")     # a price needs a number

    def test_photo_too_narrow_for_the_engine(self):
        narrow = os.path.join(self.dir, "narrow.jpg")
        photo(720, 1280).save(narrow, quality=92)
        e = self.refused(items=[self.item(path=narrow)])
        self.assertEqual((e.code, e.details["min_width"]), ("photo_too_small", 745))
        r = self.run_direct(items=[self.item(path=narrow)], allow_upscale=True)     # opt-in: enlarged, and it says so
        v = r["videos"][0]
        self.assertNotEqual(v["photo"], os.path.abspath(narrow))
        self.assertEqual(Image.open(v["photo"]).size[0], self.cfg["director"]["upscale"]["width"])
        self.assertTrue(any("enlarged" in w for w in v["warnings"]))


class TextTests(DirectorBase):
    def style(self, pack="grill"):
        return P.pack_info(pack)["style"]

    def test_placement(self):
        t = T.place(T.read_copy(COPY, self.cfg), self.style(), self.cfg)
        self.assertEqual((t["words"], t["sub"], t["summary"], t["cta"]), (["نص", "تجريبي"], "للاختبار فقط", "للاختبار فقط", "زر تجريبي"))
        self.assertEqual((t["price"], t["unit"], t["ribbon"]), ("٧٠٠٠", "دينار", "عرض تجريبي"))
        self.assertEqual(t["typed"].split("\n"), list(COPY.values()))               # the owner's words, in order, nothing else
        t = T.place(T.read_copy(BARE, self.cfg), self.style(), self.cfg)
        self.assertEqual((t["sub"], t["summary"], t["price"], t["unit"], t["ribbon"]), (None,) * 5)
        t = T.place(T.read_copy(dict(BARE, price="٥٠٠٠"), self.cfg), self.style(), self.cfg)
        self.assertEqual((t["price"], t["unit"]), ("٥٠٠٠", None))

    def test_tagline_goes_where_it_fits(self):
        long_ = "x" * 28                                                                # fits the end card's line, not the hook's
        t = T.place(T.read_copy(dict(BARE, tagline=long_), self.cfg), self.style(), self.cfg)
        self.assertEqual((t["sub"], t["summary"]), (None, long_))

    def test_four_words_only_with_a_kinetic_hook(self):
        t = T.place(T.read_copy(dict(BARE, headline="أ ب ج د"), self.cfg), self.style("grill"), self.cfg)
        self.assertEqual(t["hook_styles"], ["kinetic"])
        t = T.place(T.read_copy(dict(BARE, headline="أ ب ج"), self.cfg), self.style("grill"), self.cfg)
        self.assertEqual(t["hook_styles"], ["kinetic", "pop", "stamp", "phrase"])

    def test_the_rule_checker_catches_invented_text(self):
        given = T.read_copy(COPY, self.cfg)
        good = {"scenes": [{"block": "hook", "words": ["نص"], "sub": "للاختبار فقط"}], "overlays": [{"type": "ribbon", "text": "عرض تجريبي"}], "typed": "\n".join(given.values())}
        self.assertEqual(T.text_violations(good, given), [])
        bad = {"scenes": [{"block": "hook", "words": ["خصم"], "sub": "٥٠٪"}, {"block": "price", "price": "١٢٣"}], "typed": "٥٠٪"}
        self.assertEqual(T.text_violations(bad, given), ["خصم", "٥٠٪", "١٢٣", "٥٠٪"])


class GeometryTests(DirectorBase):
    def test_zoom_limits_are_the_engines(self):
        st = P.pack_info("home")["style"]
        self.assertEqual(geometry.min_width(st), 745)
        zmin, zmax, base = geometry.zoom_limits(st, 1375)
        self.assertAlmostEqual(zmax, 1.8)
        self.assertLess(geometry.zoom_limits(st, 960)[1], 1.3)               # a Telegram-sized photo may hardly zoom
        self.assertLess(geometry.zoom_limits(st, 720)[1], 1.0)               # and a 720 px one not at all

    def test_exif_orientation_is_turned_upright_for_the_engine(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        p = os.path.join(self.dir, "sideways.jpg")
        photo(1500, 1100, boxes=((.3, .3, .7, .7),)).save(p, quality=92, exif=exif)
        g = geometry.build(self.item(path=p), P.pack_info("grill")["style"], self.cfg, os.path.join(self.dir, "prep"))
        self.assertEqual(g["size"], (1100, 1500))
        self.assertNotEqual(g["path"], os.path.abspath(p))
        self.assertEqual(Image.open(g["path"]).size, (1100, 1500))           # the copy the engine reads has no sideways flag to miss
        self.assertEqual([c for c, _ in g["warnings"]], ["director_warn_rotated"])

    def test_bands_focus_and_analysis(self):
        g = geometry.build(self.item(), P.pack_info("grill")["style"], self.cfg, os.path.join(self.dir, "prep"))
        a = g["analysis"]
        self.assertEqual(a["size"], [1400, 1400])
        ext = a["extend"]                                                     # a square needs the plain bands above and below the dish
        self.assertTrue(0 < ext["top_band"][1] <= 1400 // 3 and 1400 * 2 // 3 <= ext["bottom_start"] < 1400, ext)
        self.assertTrue(ext["top_band"][1] > 100 and ext["bottom_start"] < 1300, "the plain bands are found, not the minimum")
        self.assertEqual(g["plain"], {"top": True, "bottom": True})
        ids = [i["id"] for i in a["items"]]
        self.assertEqual(ids, ["main", "detail_1", "detail_2"])
        self.assertTrue(all("name" not in i for i in a["items"]))            # no item has a name: the director writes no text
        main = a["items"][0]
        self.assertLess(main["focus"][1], main["point"][1])                   # the camera looks above the dish: it sits below the hook's text
        self.assertEqual(main["point"], [700.0, 700.0])

    def test_crop_window_moves_the_focus_into_the_photos_window(self):
        check = copy.deepcopy(PC.check(self.photo_path, self.cfg))
        check["crop"] = {"axis": "width", "window": [0.0, 0.4], "subject_kept": 0.9, "subject_method": "colour"}
        g = geometry.build(self.item(check=check), P.pack_info("grill")["style"], self.cfg, os.path.join(self.dir, "prep"))
        self.assertLessEqual(g["analysis"]["items"][0]["point"][0], 0.4 * 1400 + 1)
        self.assertIn("director_warn_crop_window", [c for c, _ in g["warnings"]])


class PlanTests(DirectorBase):
    def test_hook_range_needs_time_to_read_the_line(self):
        info = P.pack_info("home")
        t_with = T.place(T.read_copy(COPY, self.cfg), info["style"], self.cfg)
        t_without = T.place(T.read_copy(BARE, self.cfg), info["style"], self.cfg)
        lo_with, lo_without = P.hook_range(info, "pop", t_with)[0], P.hook_range(info, "pop", t_without)[0]
        self.assertGreater(lo_with, lo_without)
        self.assertGreaterEqual(info["g0"] + lo_with * info["beat"], 1.5 + 1.2 + 0.4)   # sub at 1.5 s, 1.2 s to read, 0.4 s exit

    def test_allocation_lands_on_the_target_or_the_nearest_possible(self):
        for pack in ("home", "grill", "sweets"):
            info = P.pack_info(pack)
            kinds, plan_cfg = ["hook", "closeup", "overview", "end_card"], self.cfg["director"]["plan"]
            total = lambda n: info["g0"] + info["beat"] * sum(n)
            fewest, most = total(P.allocate(info, kinds, 0, plan_cfg)), total(P.allocate(info, kinds, 1000, plan_cfg))
            for target in (12, 16, 20, 24, 30):                                      # four scenes top out near 22-27 s: then the most they can
                got = total(P.allocate(info, kinds, target, plan_cfg))
                self.assertLessEqual(abs(got - min(max(target, fewest), most)), info["beat"] / 2 + 1e-6, (pack, target, got))
            n = P.allocate(info, ["hook", "closeup", "end_card"], 8, self.cfg["director"]["plan"])       # below the fewest beats: the fewest
            self.assertEqual(n, [P.beat_range(info, k)[0] for k in ("hook", "closeup", "end_card")])

    def test_candidates_are_richer_first_and_never_hold_text(self):
        info = P.pack_info("grill")
        g = geometry.build(self.item(), info["style"], self.cfg, os.path.join(self.dir, "prep"))
        t = T.place(T.read_copy(COPY, self.cfg), info["style"], self.cfg)
        plans = list(P.candidate_plans(info, g, t, self.cfg, 20))
        self.assertGreater(len(plans), 3)
        counts = [len(p["scenes"]) for p in plans]
        self.assertEqual(counts[0], 2)                                    # 20 s: the hook, two middle scenes and the end card first
        self.assertEqual((min(counts), max(counts)), (2, 6))              # then fewer or more, if the engine refuses it
        self.assertEqual(len({json.dumps(p, sort_keys=True) for p in plans}), len(plans))
        for p in plans:
            self.assertEqual(sum(s["block"] == "price" for s in p["scenes"]), 1)      # the price is typed: its scene is always there
            self.assertEqual(p["ribbon_scene"], 2)
            self.assertTrue(all(isinstance(x, (str, int, type(None))) and "text" not in x for s in p["scenes"] for x in s))
            self.assertEqual(P.check_plan(p, info, g, t, self.cfg, 20), [])

    def test_no_price_scene_without_a_price(self):
        info = P.pack_info("grill")
        g = geometry.build(self.item(), info["style"], self.cfg, os.path.join(self.dir, "prep"))
        t = T.place(T.read_copy(BARE, self.cfg), info["style"], self.cfg)
        for p in P.candidate_plans(info, g, t, self.cfg, 30):
            self.assertNotIn("price", [s["block"] for s in p["scenes"]])
            self.assertIsNone(p["ribbon_scene"])

    def test_check_plan_names_what_is_wrong(self):
        info = P.pack_info("home")
        g = geometry.build(self.item(), info["style"], self.cfg, os.path.join(self.dir, "prep"))
        t = T.place(T.read_copy(COPY, self.cfg), info["style"], self.cfg)
        p = next(P.candidate_plans(info, g, t, self.cfg, 20))
        self.assertEqual(P.check_plan(p, info, g, t, self.cfg, 20), [])
        bad = copy.deepcopy(p)
        bad["scenes"] = [s for s in bad["scenes"] if s["block"] != "price"]             # the owner's price left out
        bad["scenes"][0]["beats"] = 99
        bad["ribbon_scene"] = None                                                        # the owner's offer left out
        errs = " | ".join(P.check_plan(bad, info, g, t, self.cfg, 20))
        for word in ("price", "beats", "ribbon_scene", "length"):
            self.assertIn(word, errs)


class BaselineTests(DirectorBase):
    """The baseline (no API call) is valid for the engine at 8, 20 and 40 s in every pack; the engine's own validator says so."""
    results = {}

    def baseline(self, pack, length, copy_=None):
        key = (pack, length, copy_ is None)
        if key not in self.results:
            self.results[key] = self.run_direct(copy_=copy_, length=length, pack=pack)
        return self.results[key]

    def test_valid_at_8_20_and_40_s_in_every_pack(self):
        for pack in ("home", "grill", "sweets"):
            for length in (8, 20, 40):
                with self.subTest(pack=pack, length=length):
                    r = self.baseline(pack, length)
                    v = r["videos"][0]
                    self.assertEqual((r["source"], v["source"]), ("baseline", "baseline"))
                    chk = engine.Checker(v["photo"], v["analysis"], v["profile"])
                    self.assertEqual(chk.resolve(v["storyboard"]), [])                   # the engine's own validator
                    actual = resolve(v["storyboard"], v["analysis"], chk.style, chk.photo, chk.shop)["length"]
                    self.assertAlmostEqual(actual, v["length"]["actual"], places=3)       # the director's length is the engine's
                    beat = P.pack_info(pack)["beat"]
                    if length >= 20:
                        self.assertLessEqual(abs(actual - length), 1.5 * beat + 0.05, (actual, length))
                    else:                                                                 # 8 s is below what the engine's scene limits allow
                        self.assertGreaterEqual(actual, 8)
                        self.assertTrue(any("not the 8" in w for w in v["warnings"]) or actual <= 8 + 1.5 * beat)

    def test_text_rule_and_typed_price(self):
        for copy_ in (COPY, BARE, dict(BARE, tagline="للاختبار فقط"), dict(BARE, offer="عرض تجريبي")):
            with self.subTest(sorted(copy_)):
                r = self.run_direct(copy_=copy_, length=20, pack="home")
                sb = r["videos"][0]["storyboard"]
                allowed = list(copy_.values())
                loose = [s for s in strings(sb) if not any(s in a for a in allowed) and s not in sb["typed"].split("\n")]
                self.assertEqual(loose, [])                                               # not one string that was not in the copy
                self.assertEqual(T.text_violations(sb, copy_), [])
                blocks = [s["block"] for s in sb["scenes"]]
                self.assertEqual("price" in blocks, "price" in copy_)                     # a price only when typed
                self.assertEqual(any(o["type"] == "ribbon" for o in sb["overlays"]), "offer" in copy_)
                if "price" not in copy_:
                    self.assertFalse(any(ch.isdigit() for s in strings(sb) for ch in s), "no number appears that was not typed")
                self.assertEqual(sb["typed"].split("\n"), [copy_[k] for k in T.FIELDS if k in copy_])

    def test_one_video_per_photo_in_one_look(self):
        other = os.path.join(self.dir, "dish2.jpg")
        photo(1400, 1400, boxes=((.3, .2, .7, .8),), bg=(120, 90, 60), fg=(60, 120, 200), seed=7).save(other, quality=92)
        r = self.run_direct(items=[self.item(), self.item(path=other)], pack="home", length=12, style="single")      # (auto would cut one video from both)
        self.assertEqual(len(r["videos"]), 2)
        self.assertEqual({json.dumps(v["profile"], sort_keys=True) for v in r["videos"]}, {json.dumps(r["videos"][0]["profile"], sort_keys=True)})
        self.assertEqual(len({v["name"] for v in r["videos"]}), 2)
        folders = write_outputs(r, os.path.join(self.dir, "written"))
        for name, d in folders.items():
            for f in ("storyboard.json", "analysis.json", "profile.json", "director.json"):
                self.assertTrue(os.path.isfile(os.path.join(d, f)), (name, f))
        self.assertIn("pack: home", summary(r))


def plan_json(plan):
    """A director plan as the model would answer it (the LLM schema's fields)."""
    return {"hook_style": plan["hook_style"], "hook_beats": plan["hook_beats"], "end_card": plan["end_card"], "end_beats": plan["end_beats"],
            "ribbon_scene": plan["ribbon_scene"],
            "scenes": [{"block": s["block"], "beats": s["beats"], "focus": s["focus"], "transition": s["transition"]} for s in plan["scenes"]]}


class LLMTests(DirectorBase):
    def valid_plan(self, copy_=None, length=20, pack="grill"):
        info = P.pack_info(pack)
        g = geometry.build(self.item(), info["style"], self.cfg, os.path.join(self.dir, "prep"))
        t = T.place(T.read_copy(copy_ or COPY, self.cfg), info["style"], self.cfg)
        return plan_json(next(P.candidate_plans(info, g, t, self.cfg, length)))

    def with_groq(self, *responses, **kw):
        t = FakeGroq(*responses)
        kw.setdefault("pack", "grill")
        return t, self.run_direct(use_llm=True, transport=t, **kw)

    def test_a_valid_plan_is_used_and_cached(self):
        plan = self.valid_plan()
        t, r = self.with_groq(ok(plan))
        v = r["videos"][0]
        self.assertEqual((r["source"], v["source"], v["cached"], len(t.calls)), ("llm", "llm", False, 1))
        self.assertEqual(v["plan"]["scenes"][0]["block"], plan["scenes"][0]["block"])
        self.assertEqual(engine.Checker(v["photo"], v["analysis"], v["profile"]).resolve(v["storyboard"]), [])
        self.assertEqual(v["usage"]["calls"], 1)
        c = t.calls[0]
        self.assertEqual(c["url"], self.cfg["director"]["endpoint"])
        self.assertEqual(c["payload"]["model"], self.cfg["director"]["model"])
        self.assertEqual(c["payload"]["response_format"]["type"], "json_schema")
        self.assertEqual(c["headers"]["Authorization"], "Bearer " + KEY)
        t2, again = self.with_groq()                                                      # the same inputs: no call, even with no key
        del os.environ["GROQ_API_KEY"]
        t3, third = self.with_groq()
        for tt, rr in ((t2, again), (t3, third)):
            self.assertEqual((tt.calls, rr["videos"][0]["cached"], rr["videos"][0]["source"]), ([], True, "llm"))
        self.assertEqual(again["videos"][0]["storyboard"], v["storyboard"])

    def test_changed_inputs_miss_the_cache(self):
        plan = self.valid_plan()
        self.with_groq(ok(plan))
        longer = dict(COPY, headline="نص آخر هنا")                                          # one word more: the hook's length depends on it, the model is told
        t, r = self.with_groq(ok(self.valid_plan(copy_=longer)), copy_=longer)
        self.assertEqual((len(t.calls), r["videos"][0]["cached"]), (1, False))
        no_price = {k: v for k, v in COPY.items() if k != "price"}                           # no price: no price scene, the model is told
        # (the plan the baseline settles on: valid_plan's first candidate breaks the engine's camera rule here, and the baseline itself skips that one)
        plan = plan_json(self.run_direct(copy_=no_price, pack="grill")["videos"][0]["plan"])
        t, r = self.with_groq(ok(plan), copy_=no_price)
        self.assertEqual((len(t.calls), r["videos"][0]["cached"], r["videos"][0]["source"]), (1, False, "llm"))

    def test_new_words_of_the_same_shape_reuse_the_plan_and_only_the_new_words_are_on_screen(self):
        _, first = self.with_groq(ok(self.valid_plan()))
        for field, value in (("headline", "طعم حلو"), ("cta", "تعال هسه"), ("shop_name", "مطعم الريان")):
            given = dict(COPY, **{field: value})
            t, r = self.with_groq(copy_=given)                                               # (no answer queued: a call would fail)
            v = r["videos"][0]
            self.assertEqual((t.calls, v["cached"], v["source"]), ([], True, "llm"), msg=field)
            self.assertEqual(v["plan"]["scenes"], first["videos"][0]["plan"]["scenes"], msg=field)
            self.assertEqual(T.text_violations(v["storyboard"], T.read_copy(given, self.cfg)), [], msg=field)
            self.assertEqual(engine.Checker(v["photo"], v["analysis"], v["profile"]).resolve(v["storyboard"]), [], msg=field)
        self.assertEqual(self.with_groq(copy_=dict(COPY, headline="طعم حلو"))[1]["videos"][0]["storyboard"]["scenes"][0]["words"], ["طعم", "حلو"])
        self.assertEqual(len(self.files()), 1)

    def test_a_reused_plan_is_checked_in_full_against_the_new_words(self):
        plan = self.valid_plan()
        self.with_groq(ok(plan))
        given = dict(COPY, headline="طعم حلو")
        real = engine.Checker.full
        with mock.patch.object(engine.Checker, "full", autospec=True, side_effect=real) as full:
            t, r = self.with_groq(copy_=given)
        self.assertEqual(t.calls, [])
        self.assertTrue(full.called)
        with mock.patch.object(engine.Checker, "full", autospec=True, return_value=["this text does not fit"]):
            t = FakeGroq(ok(plan), ok(plan))
            with self.assertRaises(DirectorRefusal):                                         # nothing fits at all here: the old plan was not taken on trust
                self.run_direct(use_llm=True, transport=t, pack="grill", copy_=given)
        self.assertEqual(len(t.calls), 2)                                                    # the model was asked, and told why, instead

    def test_no_owner_text_reaches_the_model(self):
        t, _ = self.with_groq(ok(self.valid_plan()))
        sent = json.dumps(t.calls[0]["payload"], ensure_ascii=False)
        for value in COPY.values():
            self.assertNotIn(value, sent)
        for word in ("تجريبي", "٧٠٠٠"):
            self.assertNotIn(word, sent)
        content = t.calls[0]["payload"]["messages"][1]["content"]
        facts = json.loads(content[content.index("{"):])
        self.assertEqual(facts["owner_gave"], {"price": True, "offer": True})                # only that the owner gave them

    def test_garbage_falls_back_to_the_baseline_and_says_so(self):
        t, r = self.with_groq(ok("sure, here is a nice video!"), ok("{}"))
        v = r["videos"][0]
        self.assertEqual((r["source"], v["source"], len(t.calls)), ("fallback", "fallback", 2))            # one retry, no more
        self.assertIn("invalid_output", v["fallback_reason"])
        self.assertTrue(any("deterministic baseline" in w for w in v["warnings"]))
        self.assertIn("FELL BACK", summary(r))
        self.assertEqual(engine.Checker(v["photo"], v["analysis"], v["profile"]).resolve(v["storyboard"]), [])
        retry = t.calls[1]["payload"]["messages"]
        self.assertEqual([m["role"] for m in retry], ["system", "user", "assistant", "user"])
        self.assertIn("not valid", retry[3]["content"])
        self.assertEqual(self.files(), [])                                                   # a failed plan is not cached

    def files(self):
        d = os.path.join(self.cache.name, "director")
        return os.listdir(d) if os.path.isdir(d) else []

    def test_a_plan_the_engine_refuses_is_sent_back_once_with_the_reasons(self):
        plan = self.valid_plan()
        bad = copy.deepcopy(plan)
        bad["scenes"][0]["beats"] = 40                                                       # a scene the pack cannot last that long
        t, r = self.with_groq(ok(bad), ok(plan))
        self.assertEqual((r["videos"][0]["source"], len(t.calls)), ("llm", 2))
        self.assertIn("beats", t.calls[1]["payload"]["messages"][3]["content"])

    def test_other_failures_fall_back_without_a_second_ask(self):
        del os.environ["GROQ_API_KEY"]
        t, r = self.with_groq()
        self.assertEqual((r["videos"][0]["source"], t.calls), ("fallback", []))
        self.assertIn("missing_key", r["videos"][0]["fallback_reason"])
        os.environ["GROQ_API_KEY"] = KEY
        t, r = self.with_groq(status(401), ok(self.valid_plan()))
        self.assertEqual((r["videos"][0]["source"], len(t.calls)), ("fallback", 1))
        self.assertIn("auth", r["videos"][0]["fallback_reason"])
        t, r = self.with_groq(status(429), status(429), status(429), ok(self.valid_plan()))   # backs off, then gives up on the model
        self.assertEqual((r["videos"][0]["source"], len(t.calls), self.sleeps[-2:]), ("fallback", 3, [2, 5]))
        self.assertIn("rate_limited", r["videos"][0]["fallback_reason"])

    def test_the_key_is_never_in_an_output(self):
        t, r = self.with_groq(ok(self.valid_plan()))
        out = json.dumps(r, ensure_ascii=False) + summary(r)
        self.assertNotIn(KEY, out)
        for f in self.files():
            self.assertNotIn(KEY, read(os.path.join(self.cache.name, "director", f)))
        src = "".join(read(os.path.join(os.path.dirname(HERE), "studio", "director", f)) for f in os.listdir(os.path.join(os.path.dirname(HERE), "studio", "director"))
                      if f.endswith(".py"))
        self.assertNotRegex(src, r"print\([^)]*(key|KEY)")
        self.assertNotIn("gsk_", src)

    def test_schema_only_offers_what_exists(self):
        info = P.pack_info("sweets")
        g = geometry.build(self.item(), info["style"], self.cfg, os.path.join(self.dir, "prep"))
        t = T.place(T.read_copy(COPY, self.cfg), info["style"], self.cfg)
        sch = llm.schema(info, g, t, self.cfg)
        blocks = sch["properties"]["scenes"]["items"]["properties"]["block"]["enum"]
        self.assertEqual(set(blocks) - {"closeup", "overview", "price"}, set())              # sweets has no punch-in; no block that prints names
        self.assertNotIn("phone", sch["properties"]["end_card"]["enum"])
        self.assertEqual(VS.validate(plan_json(next(P.candidate_plans(info, g, t, self.cfg, 20))), sch), [])
        self.assertTrue(VS.validate({"hook_style": "pop"}, sch))


ARABIC = {"shop_name": "مَطعَم النَّخيل", "headline": "تَمَّن ودَجاج", "tagline": "وجبة لـ ٣ أشخاص – 15000", "price": "15000 دينار",
          "offer": "خصم ٢٠٪", "cta": "اطلُب هسّه"}


class ArabicTests(DirectorBase):
    """Dialect, diacritics (fatha, damma, shadda), eastern and western digits in one line, a percent sign and a dash. The director must
    pass every character through unchanged; the engine must draw it (shaping needs Pillow's raqm). That the joined letters, the right
    to left order and the marks look right was checked by eye on the rendered frames (see the director's report); a test cannot."""

    def test_raqm_shaping_is_available(self):
        from PIL import features
        self.assertTrue(features.check("raqm"), "without raqm (FriBiDi) Arabic letters are drawn unjoined and in the wrong order")

    def test_text_passes_through_unchanged_and_the_engine_draws_a_frame(self):
        import unicodedata
        r = self.run_direct(copy_=ARABIC, length=20, pack="home")
        v = r["videos"][0]
        sb = v["storyboard"]
        self.assertEqual(sb["scenes"][0]["words"], ARABIC["headline"].split())
        self.assertEqual(sb["scenes"][0]["sub"], ARABIC["tagline"])
        self.assertEqual(sb["scenes"][-1]["cta"], ARABIC["cta"])
        self.assertEqual(v["profile"]["name"], ARABIC["shop_name"])
        for s in strings(sb):                                                 # nothing normalised, nothing dropped (marks and signs stay)
            self.assertTrue(any(s in a for a in ARABIC.values()), s)
        for value in ARABIC.values():
            self.assertEqual(unicodedata.normalize("NFC", value), value)       # (the strings above are already NFC: the point is that none changes)
        self.assertEqual(sb["typed"].split("\n"), list(ARABIC.values()))
        price = next(s for s in sb["scenes"] if s["block"] == "price")
        self.assertEqual((price["price"], price["unit"]), ("15000", "دينار"))
        chk = engine.Checker(v["photo"], v["analysis"], v["profile"])
        self.assertEqual(chk.full(sb, 0.5), [])                                   # every text placed and inside the safe zone
        from storyboard.video import Canvas, build
        R = build({"storyboard": sb, "analysis": v["analysis"], "photo": v["photo"], "shop": chk.shop})
        frame = Canvas().frame(R, 2.6)
        hook_rows = frame[330:720, :, :3].astype(int)
        self.assertGreater((hook_rows.max(axis=2) > 235).sum(), 2000)             # the cream hook words are on the frame

    def test_hook_words_that_do_not_fit_are_refused_not_shrunk_by_the_director(self):
        e = self.refused(copy_=dict(ARABIC, headline="تَمَّنـودَجاجـالبصرة"))      # one word of 17 letters
        self.assertEqual(e.code, "text_too_long")


class CLITests(DirectorBase):
    def run_cli(self, *args, responses=()):
        out, err = io.StringIO(), io.StringIO()
        copy_file = os.path.join(self.dir, "copy.json")
        with open(copy_file, "w", encoding="utf-8") as f:
            json.dump(COPY, f, ensure_ascii=False)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = CLI.main([*args, "--copy", copy_file, "--out", os.path.join(self.dir, "cli")], transport=FakeGroq(*responses), sleep=self.sleeps.append)
        return code, out.getvalue(), err.getvalue()

    def test_baseline_run_writes_a_storyboard(self):
        code, out, _ = self.run_cli(self.photo_path, "--length", "20", "--no-llm", responses=[ok(VISION)])
        self.assertEqual(code, 0, out)
        self.assertIn("storyboard: ", out)
        path = [l[len("storyboard: "):] for l in out.splitlines() if l.startswith("storyboard: ")][0]
        sb = json.loads(read(path))
        self.assertEqual(sb["version"], 2)
        self.assertIn("deterministic baseline", out)

    def test_refusals_print_the_reason(self):
        def another(seed):
            p = os.path.join(self.dir, "cli%d.jpg" % seed)
            photo(1400, 1400, boxes=((.25, .25, .75, .75),), bg=(120, 90, 60), fg=(200, 120, 60), seed=seed).save(p, quality=92)
            return p
        code, out, _ = self.run_cli(another(11), "--length", "20", "--no-llm", responses=[ok(dict(VISION, is_food=False, category="unknown"))])
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("REFUSED (not_food)"), out)
        code, out, _ = self.run_cli(another(12), "--length", "20", "--no-llm", "--json", responses=[ok(dict(VISION, category="unknown"))])
        self.assertEqual((code, json.loads(out)["code"]), (1, "unknown_category"))
        code, out, err = self.run_cli(self.photo_path)
        self.assertEqual(code, 3)

    def test_runs_as_a_module(self):
        import subprocess
        p = subprocess.run([sys.executable, "-m", "studio.direct", "--help"], cwd=os.path.dirname(HERE), capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--no-llm", p.stdout)


if __name__ == "__main__":
    unittest.main()
