# The playbook (storyboard/styles/food/playbook.md), the text the AI writes (studio/director/writer.py), the ingredient callouts (storyboard version 7, camera.py) and the plan that
# follows them. The model is always a fake transport; nothing here reaches the network.
#   cd render-service/python && <venv python> -m unittest tests.test_playbook
import copy
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from studio.director import camera as CA, core as DCORE, engine, geometry, multi as MU, playbook as PB, plan as P, text as T, writer as WR  # noqa: E402

from test_camera import CameraBase  # noqa: E402
from pacing import legacy_playbook  # noqa: E402
from test_director import BARE, COPY  # noqa: E402
from test_studio import FakeGroq, ok  # noqa: E402

CHARS = {"hook_words": 3, "hook_word": 10, "label": 18, "cta": 12, "sub": 24}


class PlaybookFile(CameraBase):
    def test_the_shipped_playbook_loads_with_its_numbers_and_claim_words(self):
        pb = PB.load(self.cfg)
        self.assertEqual(len(pb["version"]), 10)
        S = pb["settings"]
        self.assertEqual((S["detail_shots"], S["callouts_per_video"], S["tagline"], S["punch_in"], S["drop_transition"]), ([2, 2], 3, True, False, False))
        self.assertEqual((S["shots_total"], S["shot_min_s"], S["hero_in_hook"]), ([4, 4], 4, True))                       # about 4 shots, none under 4 s, the hook is the hero shot
        self.assertEqual(S["moves_hero"], ["push_in"])
        self.assertEqual(PB.shape_of(S), {"shot_min_s": 4, "plain": [2, 2], "hero_in_hook": True})
        self.assertIn("الأفضل", pb["avoid"])
        self.assertIn("Opening shot, the hook and the hero in one", pb["text"])
        self.assertIn("Playbook version 4", pb["text"])

    def test_without_the_pacing_numbers_the_older_quicker_way_is_planned(self):
        cfg = copy.deepcopy(self.cfg)
        cfg["director"]["multi"]["playbook"]["path"] = legacy_playbook()
        pb = PB.load(cfg)
        self.assertIsNone(PB.shape_of(pb["settings"]))
        self.assertIsNone(PB.overlay(cfg, pb)["director"]["multi"]["shape"])
        self.assertEqual(PB.overlay(self.cfg, PB.load(self.cfg))["director"]["multi"]["shape"], {"shot_min_s": 4, "plain": [2, 2], "hero_in_hook": True})
        self.assertEqual(PB.shape_of({"shots_total": [4, 5], "shot_min_s": 0, "hero_in_hook": False})["plain"], [2, 3])
        self.assertEqual(PB.shot_type({"block": "shot"}, 1, {"shots": [{"block": "shot"}]}), "hero")
        self.assertEqual(PB.shot_type({"block": "shot"}, 1, {"shots": [{"block": "shot"}]}, hero=False), "quick")

    def test_editing_the_file_changes_the_numbers_and_the_version_without_code(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "pb.md")
        base = open(PB.DEFAULT_PATH, encoding="utf-8").read()
        open(path, "w", encoding="utf-8").write(base.replace("- detail_shots: 2\n", "- detail_shots: 1-1\n").replace("- punch_in: no", "- punch_in: yes").replace("- callouts_per_video: 3", "- callouts_per_video: 1")
                                                .replace("- shots_total: 4 (", "- shots_total: 4-5 ("))
        cfg = copy.deepcopy(self.cfg)
        cfg["director"]["multi"]["playbook"]["path"] = path
        pb = PB.load(cfg)
        self.assertNotEqual(pb["version"], PB.load(self.cfg)["version"])
        self.assertEqual((pb["settings"]["detail_shots"], pb["settings"]["punch_in"], pb["settings"]["callouts_per_video"], pb["settings"]["shots_total"]), ([1, 1], True, 1, [4, 5]))
        self.assertEqual(PB.overlay(cfg, pb)["director"]["multi"]["punch"]["max"], 1)
        self.assertEqual(PB.overlay(self.cfg, PB.load(self.cfg))["director"]["multi"]["punch"]["max"], 0)       # (the shipped playbook has no punch-in)
        self.assertEqual(self.cfg["director"]["multi"]["punch"]["max"], 1)                  # (the caller's config is not touched)
        self.assertEqual(PB.overlay(cfg, pb)["director"]["multi"]["detail_floor"], {"count": 1, "beats": 3})
        self.assertEqual(PB.overlay(cfg, pb)["director"]["multi"]["shape"]["plain"], [2, 3])

    def test_a_missing_file_or_a_damaged_line_falls_back_to_the_configs_numbers(self):
        cfg = copy.deepcopy(self.cfg)
        cfg["director"]["multi"]["playbook"]["path"] = os.path.join(tempfile.mkdtemp(), "nothing.md")
        pb = PB.load(cfg)
        self.assertEqual(pb["settings"], cfg["director"]["multi"]["playbook"]["defaults"])
        self.assertEqual(pb["avoid"], cfg["director"]["multi"]["playbook"]["avoid"])
        s, avoid = PB.parse("## Numbers\n- detail_shots: lots\n- callouts_per_video: 2\n- unknown_name: 5\n- tagline: maybe\n", cfg["director"]["multi"]["playbook"]["defaults"])
        self.assertEqual((s["detail_shots"], s["callouts_per_video"], s["tagline"], "unknown_name" in s), ([2, 3], 2, True, False))

    def test_the_playbooks_version_is_in_every_cache_key_the_ai_uses(self):
        pb = PB.load(self.cfg)
        other = dict(pb, version="0123456789")
        self.assertNotEqual(WR._key("copy", self.cfg, pb, {"a": 1}), WR._key("copy", self.cfg, other, {"a": 1}))
        from studio import camera_step as CS
        self.assertNotEqual(CS._variant(self.cfg, pb), CS._variant(self.cfg, other))
        self.assertIn(pb["text"][:200], CS.user_prompt(pb))


class WriterChecks(CameraBase):
    def setUp(self):
        super().setUp()
        self.cfg["director"]["multi"]["writer"]["cache_dir"] = tempfile.mkdtemp()           # (not the service's own cache: a test must not read another run's words)
        self.pb = PB.load(self.cfg)
        self.given = {"shop_name": "مطعم الواحة"}

    def bad(self, text, kind="headline", shop_texts=()):
        return WR.problems_of(text, kind, self.cfg, self.pb, list(shop_texts), CHARS, "ar")

    def test_what_the_ai_may_never_put_on_the_screen(self):
        self.assertEqual(self.bad("دجاج مشوي بالرز"), [])
        self.assertTrue(any("digit" in p for p in self.bad("دجاج ٣ قطع")))
        self.assertTrue(any("digit" in p for p in self.bad("دجاج 3 قطع")))
        self.assertTrue(any("Latin" in p for p in self.bad("دجاج grill")))
        self.assertTrue(any("claim word" in p for p in self.bad("أفضل دجاج")))
        self.assertTrue(any("claim word" in p for p in self.bad("توصيل مجاني", "tagline")))
        self.assertTrue(any("more than one line" in p for p in self.bad("دجاج\nمشوي")))
        self.assertTrue(any("words" in p for p in self.bad("دجاج مشوي بالرز مع الخضرة")))
        self.assertTrue(any("characters" in p for p in self.bad("ا" * 30, "label")))
        self.assertTrue(self.bad("   "))
        self.assertTrue(any("Arabic" in p for p in WR.problems_of("....", "label", self.cfg, self.pb, [], CHARS, "ar")))

    def test_a_claim_word_the_shop_wrote_itself_is_allowed(self):
        self.assertEqual(self.bad("أفضل دجاج", shop_texts=["مطعم أفضل دجاج"]), [])

    def test_the_copy_the_shop_gave_is_never_asked_for_or_replaced(self):
        given = dict(self.given, headline="دجاج المطعم", cta="اطلب الحين", tagline="من بيتنا")
        t = FakeGroq()
        r = WR.write_copy(self.cfg, self.pb, given, [self.item()], CHARS, "ar", t, self.sleeps.append)
        self.assertEqual((r["fields"], r["source"], t.calls), ({}, "shop", []))

    def test_the_model_writes_the_missing_texts_and_never_sees_a_price(self):
        good = {"dish_name": "دجاج مشوي", "headline": "دجاج مشوي بالرز", "tagline": "دجاج ورز", "cta": "اطلب هسه"}
        given = dict(self.given, price="٧٠٠٠ دينار", offer="عرض خاص")
        t = FakeGroq(ok(good))
        r = WR.write_copy(self.cfg, self.pb, given, [self.item()], CHARS, "ar", t, self.sleeps.append)
        self.assertEqual((r["fields"], r["dish"], r["source"]), ({"headline": "دجاج مشوي بالرز", "tagline": "دجاج ورز", "cta": "اطلب هسه"}, "دجاج مشوي", "llm"))
        sent = json.dumps(t.calls[0]["payload"], ensure_ascii=False)
        self.assertNotIn("٧٠٠٠", sent)
        self.assertNotIn("عرض خاص", sent)
        content = t.calls[0]["payload"]["messages"][1]["content"]
        facts = json.loads(content[content.index('{"language"'):])
        self.assertEqual((facts["shop"]["gave_price"], facts["shop"]["gave_offer"]), (True, True))
        self.assertEqual(facts["playbook"], self.pb["text"])                                    # the playbook is in every call
        again = WR.write_copy(self.cfg, self.pb, given, [self.item()], CHARS, "ar", FakeGroq(), self.sleeps.append)
        self.assertEqual((again["fields"], again["usage"]), (r["fields"], {"cached": True}))      # the same facts, the same words: from the cache

    def test_a_bad_answer_is_sent_back_once_and_then_the_defaults_are_used(self):
        bad = {"dish_name": "دجاج", "headline": "أفضل دجاج", "tagline": "ممتاز 100", "cta": "اطلب هسه"}
        good = {"dish_name": "دجاج", "headline": "دجاج مشوي", "tagline": "رز ودجاج", "cta": "اطلب هسه"}
        t = FakeGroq(ok(bad), ok(good))
        r = WR.write_copy(self.cfg, self.pb, self.given, [self.item()], CHARS, "ar", t, self.sleeps.append, use_cache=False)
        self.assertEqual((len(t.calls), r["fields"]["headline"]), (2, "دجاج مشوي"))
        self.assertIn("claim word", json.dumps(t.calls[1]["payload"], ensure_ascii=False))
        t = FakeGroq(ok(bad), ok(bad))
        r = WR.write_copy(self.cfg, self.pb, self.given, [self.item()], CHARS, "ar", t, self.sleeps.append, use_cache=False)
        self.assertEqual(r["fields"].get("headline"), None)                                       # the bad texts are not used ...
        self.assertEqual(r["fields"].get("cta"), "اطلب هسه")                                      # ... the good one beside them is
        d = WR.defaults(self.cfg, self.given, r["fields"])
        self.assertEqual((d["headline"], d["cta"]), ("مطعم الواحة", "اطلب هسه"))                   # the shop's name and the config's button
        r = WR.write_copy(self.cfg, self.pb, self.given, [self.item()], CHARS, "ar", FakeGroq(ok("junk"), ok("junk")), self.sleeps.append, use_cache=False)
        self.assertEqual((r["source"], r["fields"]), ("default", {}))

    def test_a_label_that_fails_is_dropped_and_the_others_kept(self):
        spots = [[{"what": "rice grains"}, {"what": "chicken skin"}, {"what": "green peas"}]]
        ans = {"labels": [{"photo": 0, "spot": 0, "label": "حبوب الرز"}, {"photo": 0, "spot": 1, "label": "أفضل جلد"}, {"photo": 0, "spot": 2, "label": "بازلاء"}, {"photo": 5, "spot": 0, "label": "غريب"}]}
        t = FakeGroq(ok(ans), ok(ans))
        r = WR.write_labels(self.cfg, self.pb, self.given, [self.item()], spots, "دجاج", CHARS, "ar", t, self.sleeps.append, use_cache=False)
        self.assertEqual(r["labels"], {(0, 0): "حبوب الرز", (0, 2): "بازلاء"})


class VersionSevenInTheEngine(CameraBase):
    def labelled(self, geos):
        out = []
        for g in geos:
            h = CA.default_hints(g, self.cfg)
            for s, name in zip(h["spots"], ["حبوب الرز", "قشرة الدجاج", "بازلاء", "حواف الصينية", "بطاطا", "صوص"]):
                s["label"] = name
            out.append(h)
        return out

    def video(self, n=3, **kw):
        with mock.patch.object(DCORE, "camera_hints", lambda geos, cfg, uv, uc=True, t=None, s=None, pb=None: (self.labelled(geos), [])):
            return self.multi(n=n, **kw)

    def test_a_plan_with_labels_is_a_version_7_the_engine_accepts_with_the_labels_on_beat(self):
        v = self.video(n=3, pack="home", length=24)
        sb = v["storyboard"]
        self.assertEqual((sb["version"], sb["of"]), (7, 3))
        self.assertEqual(self.valid(v), [])
        shots = [s for s in sb["scenes"] if s.get("callouts")]
        S = PB.load(self.cfg)["settings"]
        self.assertTrue(1 <= len(shots) <= min(S["detail_shots"][1], S["callouts_per_video"]), len(shots))
        info = P.pack_info("home")
        labels = []
        for s in shots:
            self.assertGreaterEqual(s["beats"], S["callout_min_shot_beats"])
            c = s["callouts"][0]
            self.assertEqual(c["at"], 0.0)                                                      # pops in on the shot's first beat
            self.assertGreater(c["until"] - c["at"], info["style"]["rules"]["min_readable"])
            labels.append(c["label"])
        self.assertEqual(len(set(labels)), len(labels), labels)                                  # not the same label twice in a video
        first = next(s for s in sb["scenes"] if s["block"] == "shot")
        self.assertNotIn("callouts", first)                                                      # the hero shot has none
        given = T.read_copy(COPY, self.cfg)
        self.assertEqual(T.text_violations(sb, dict(given, **{"callout_%d" % i: x for i, x in enumerate(labels)})), [])
        self.assertTrue(any("on " in line and "[camera:" in line for line in v["scenes"]))

    def test_the_playbook_decides_how_many_callouts_and_which_moves_a_detail_shot_makes(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "pb.md")
        base = open(PB.DEFAULT_PATH, encoding="utf-8").read()
        open(path, "w", encoding="utf-8").write(base.replace("- callouts_per_video: 3", "- callouts_per_video: 1").replace("- moves_detail: push_in, pan_left, pan_right, rise, fall", "- moves_detail: rise, fall"))
        self.cfg["director"]["multi"]["playbook"]["path"] = path
        try:
            v = self.video(n=3, pack="home", length=24)
        finally:
            self.cfg["director"]["multi"]["playbook"]["path"] = None
        detail = [s for s in v["plan"]["shots"] if s.get("camera_type") == "detail"]          # (a label the engine cannot place is dropped, so count the detail shots, not the labels)
        self.assertEqual(len(detail), 1)
        self.assertIn(detail[0]["camera_kind"], ("rise", "fall"))
        self.assertLessEqual(sum(1 for s in v["storyboard"]["scenes"] if s.get("callouts")), 1)
        self.assertEqual(self.valid(v), [])

    def test_no_labels_means_no_callouts_and_the_storyboard_stays_version_3(self):
        v = self.multi(n=3, pack="home", length=24)
        self.assertEqual(v["storyboard"]["version"], 3)
        self.assertFalse(any(s.get("callouts") for s in v["storyboard"]["scenes"]))

    def test_the_engine_refuses_callouts_where_they_do_not_belong(self):
        v = self.video(n=3, pack="home", length=24)
        sb = copy.deepcopy(v["storyboard"])
        i = next(i for i, s in enumerate(sb["scenes"]) if s.get("callouts"))
        check = lambda x: engine.Checker(v["photo"], v["analysis"], v["profile"], sources={k: {"path": s["photo"], "analysis": s["analysis"]} for k, s in (v.get("sources") or {}).items()}).resolve(x)
        old = dict(sb, version=3)
        old.pop("of")
        self.assertTrue(any("callouts" in p for p in check(old)))                                # a version 3 has no callouts on its shots
        bad = copy.deepcopy(sb)
        bad["scenes"][i]["callouts"][0]["pt"] = [99999, 5]
        self.assertTrue(any("outside the photo" in p for p in check(bad)))
        bad = copy.deepcopy(sb)
        bad["scenes"][i]["callouts"][0]["at"] = 5.0
        self.assertTrue(any("at < until" in p for p in check(bad)))
        bad = copy.deepcopy(sb)
        bad["scenes"][i]["callouts"][0]["label"] = "x" * 60
        self.assertTrue(any("characters" in p for p in check(bad)))
        bad = copy.deepcopy(sb)
        bad["of"] = 4
        self.assertTrue(any("of:" in p for p in check(bad)))

    def test_a_hook_style_the_engine_refuses_for_the_words_is_not_offered_to_the_model(self):
        real = engine.Checker.full

        def full(checker, sb, step):
            if sb["scenes"][0].get("style") == "pop":
                return ["hook leaves the safe zone at 0.5 s"]
            return real(checker, sb, step)
        t = FakeGroq(ok("junk"), ok("junk"))
        with mock.patch.object(engine.Checker, "full", full):
            v = self.run_direct(use_llm=True, transport=t, style="multi", pack="grill", items=[self.item(), self.item(self.p2)])["videos"][0]
        facts = json.loads(t.calls[0]["payload"]["messages"][1]["content"].split("\n", 1)[1])
        self.assertNotIn("pop", facts["hook"]["styles_and_beats"])
        self.assertTrue(set(facts["hook"]["styles_and_beats"]) <= {"kinetic", "stamp", "calligraphy"})
        self.assertIn("playbook", facts)
        self.assertEqual(v["storyboard"]["scenes"][0]["style"] != "pop", True)

    def test_a_label_the_engine_cannot_place_is_dropped_and_not_the_plan(self):
        plan = {"shots": [{"callouts": [{"label": "بازلاء"}], "detail": True}, {"callouts": [{"label": "رز"}], "detail": True}, {"callouts": [{"label": "جلد"}], "detail": True}, {}]}
        probs = ["label بازلاء leaves the safe zone at 10.1 s", "callout «رز» at 6.8 s: no place for its label inside the safe zone clear of the other texts"]
        self.assertTrue(DCORE.strip_bad_labels(plan, probs))
        self.assertEqual([bool(s.get("callouts")) for s in plan["shots"]], [False, False, True, False])
        self.assertNotIn("detail", plan["shots"][0])
        self.assertFalse(DCORE.strip_bad_labels(plan, ["hook leaves the safe zone at 0.5 s"]))               # other problems are not about labels

    def test_the_variety_number_rotates_the_hook_style(self):
        styles = []
        for variety in (0, 1, 2):
            v = self.run_direct(use_llm=False, style="multi", pack="grill", variety=variety, items=[self.item(), self.item(self.p2)])["videos"][0]
            styles.append(v["storyboard"]["scenes"][0]["style"])
        self.assertGreater(len(set(styles)), 1, styles)


class Pacing(CameraBase):
    """The shipped playbook's pacing: about 4 shots, none under 4 s, the hook is also the hero shot, hard cuts only (Hassan found the videos cut too often). Plans with the file as shipped."""

    def items3(self):
        return [self.item(), self.item(self.p2), self.item(self.p3)]

    def labelled(self, geos):
        out = []
        for g in geos:
            h = CA.default_hints(g, self.cfg)
            for s, name in zip(h["spots"], ["حبوب الرز", "قشرة الدجاج", "بازلاء", "حواف الصينية", "بطاطا", "صوص"]):
                s["label"] = name
            out.append(h)
        return out

    def video(self, labels=False, **kw):
        kw.setdefault("pack", "home")
        kw.setdefault("length", 20)
        kw.setdefault("copy_", BARE)                      # (no price or offer: the plan is the hook, the shots and the end card)
        if labels:
            with mock.patch.object(DCORE, "camera_hints", lambda geos, cfg, uv, uc=True, t=None, s=None, pb=None: (self.labelled(geos), [])):
                return self.multi(n=3, **kw)
        return self.multi(n=3, **kw)

    def raw_of(self, plan):
        shots = [s for s in plan["shots"] if s["block"] == "shot"]
        return {"hook_style": plan["hook_style"], "hook_beats": plan["hook_beats"], "hook_frame": plan["hook"]["frame"],
                "shots": [{"frame": s["frame"], "beats": s["beats"], "move": s["move"], "transition": s["transition"]} for s in shots],
                "price_beats": None, "end_card": plan["end_card"], "end_beats": plan["end_beats"], "ribbon_shot": None, "drop_shot": None, "punch_shot": None}

    def llm(self, raw, **kw):
        t = FakeGroq(ok(raw))
        v = self.run_direct(copy_=BARE, use_llm=True, transport=t, style="multi", pack="home", length=20, items=self.items3(), use_cache=False, **kw)["videos"][0]
        return t, v

    def test_the_baseline_plans_four_shots_each_at_least_four_seconds_with_hard_cuts_and_moves(self):
        v = self.video(labels=True)
        sb = v["storyboard"]
        self.assertEqual([s["block"] for s in sb["scenes"]], ["hook", "shot", "shot", "end_card"])
        info = P.pack_info("home")
        self.assertGreaterEqual(info["g0"] + sb["scenes"][0]["beats"] * info["beat"], 4.0 - 1e-9)                    # the opening shot
        for s in sb["scenes"][1:3]:
            self.assertGreaterEqual(s["beats"] * info["beat"], 4.0 - 1e-9)
            self.assertNotIn("in", s)                                                                              # hard cuts
            self.assertFalse(s.get("punch"))
        self.assertNotIn("drop", sb)
        self.assertEqual(self.valid(v), [])
        self.assert_moving(sb)                                                                                     # nothing is ever still
        self.assertTrue(16 <= v["length"]["actual"] <= v["length"]["requested"], v["length"])                       # shorter than asked is fine
        self.assertEqual([s["camera_type"] for s in v["plan"]["shots"]], ["detail", "detail"])                    # the hook is the hero shot: both shots are detail shots
        self.assertGreaterEqual(sum(1 for s in sb["scenes"] if s.get("callouts")), 1)
        for s in sb["scenes"]:
            for c in s.get("callouts") or []:
                self.assertGreaterEqual(s["beats"], PB.load(self.cfg)["settings"]["callout_min_shot_beats"])       # (the callout rule is unchanged)

    def test_a_price_and_an_offer_come_on_top_of_the_four_shots_and_the_price_scene_is_not_stretched(self):
        v = self.video(copy_=COPY, labels=True)
        sb = v["storyboard"]
        self.assertEqual([s["block"] for s in sb["scenes"]], ["hook", "shot", "shot", "price", "end_card"])
        info = P.pack_info("home")
        for s in sb["scenes"][1:3]:
            self.assertGreaterEqual(s["beats"] * info["beat"], 4.0 - 1e-9)
        self.assertEqual(self.valid(v), [])
        self.assertTrue(any(o["type"] == "ribbon" for o in sb["overlays"]))
        pr = MU.price_range(info, T.read_copy(COPY, self.cfg))
        self.assertLessEqual(sb["scenes"][3]["beats"], pr[0] + 2)

    def test_a_short_target_gets_the_same_four_shots_not_fewer_and_the_longest_shots_stop_short_of_a_long_one(self):
        short = self.video(length=15)
        self.assertEqual([s["block"] for s in short["storyboard"]["scenes"]], ["hook", "shot", "shot", "end_card"])
        self.assertGreater(short["length"]["actual"], 15)                                                          # it cannot be shorter than its shots allow
        long = self.video(length=30)
        self.assertEqual([s["block"] for s in long["storyboard"]["scenes"]], ["hook", "shot", "shot", "end_card"])      # no extra cuts to fill the time
        self.assertLess(long["length"]["actual"], 21)
        self.assertEqual(self.valid(long), [])

    def test_the_playbooks_shortest_shot_sets_the_beat_ranges_inside_what_the_pack_allows(self):
        for pack, want in (("home", (7, 8)), ("sweets", (5, 8)), ("grill", (8, 8))):                               # (home: 0.6 s a beat, sweets 0.83 s, grill 0.5 s: its longest shot, food.json multishot.packs.grill.max_beats, is 8 beats = 4 s, so the playbook's 4 s minimum holds there too)
            info = dict(P.pack_info(pack), min_shot_s=4)
            self.assertEqual(MU.engine_shot_range(info), want, pack)
            self.assertEqual([MU.section_range(info, self.cfg, k) for k in ("intro", "main", "fast")], [want] * 3, pack)
            hook = P.hook_range(info, "kinetic", {"words": ["دجاج", "مشوي"], "sub": None})
            self.assertGreaterEqual(info["g0"] + hook[0] * info["beat"], 4.0 - info["beat"] / 2 if pack == "grill" else 4.0 - 1e-9, pack)
        plain = P.pack_info("home")
        self.assertEqual(MU.engine_shot_range(plain), (2, 8))                                                      # no playbook minimum: the engine's own range

    def test_the_ai_gets_the_pacing_in_its_facts_and_a_plan_with_the_four_shots_is_used(self):
        raw = self.raw_of(self.video()["plan"])
        t, v = self.llm(raw)
        self.assertEqual((v["source"], len(t.calls)), ("llm", 1), v["fallback_reason"])
        facts = json.loads(t.calls[0]["payload"]["messages"][1]["content"].split("\n", 1)[1])
        self.assertEqual(facts["pacing"]["shots_between_the_hook_and_the_end_card"], [2, 2])
        self.assertEqual(facts["shot_beats"]["never_outside"], [7, 8])
        self.assertTrue(any("pacing:" in r for r in facts["rules"]))
        self.assertIn("Playbook version 4", facts["playbook"])
        self.assertEqual(self.valid(v), [])

    def test_a_plan_with_fewer_cuts_is_not_refused_for_being_short_and_one_with_more_is_cut_down(self):
        raw = self.raw_of(self.video()["plan"])
        fewer = dict(raw, shots=raw["shots"][:1])                                                                  # hook, one shot, the end card: 14 s of 20
        t, v = self.llm(fewer)
        self.assertEqual((v["source"], len(t.calls)), ("llm", 1), v["fallback_reason"])
        self.assertEqual(len([s for s in v["plan"]["shots"] if s["block"] == "shot"]), 1)
        more = dict(raw, shots=raw["shots"] + [dict(raw["shots"][0])])
        t, v = self.llm(more)
        self.assertEqual(v["source"], "llm", v["fallback_reason"])
        self.assertEqual(len([s for s in v["plan"]["shots"] if s["block"] == "shot"]), 2)
        self.assertTrue(any("more shots than the playbook asks for" in n for n in v["repairs"]), v["repairs"])

    def test_the_ai_cannot_bring_back_the_punch_in_or_a_transition_the_playbook_switched_off(self):
        raw = self.raw_of(self.video()["plan"])
        loud = dict(raw, punch_shot=1, drop_shot=2, shots=[dict(raw["shots"][0], transition="push"), dict(raw["shots"][1])])
        t, v = self.llm(loud)
        self.assertEqual(v["source"], "llm", v["fallback_reason"])
        self.assertFalse(any(s.get("punch") or s.get("in") for s in v["storyboard"]["scenes"]))
        self.assertNotIn("drop", v["storyboard"])


if __name__ == "__main__":
    unittest.main()
