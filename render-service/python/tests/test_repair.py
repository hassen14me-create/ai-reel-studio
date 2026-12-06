# Unit tests of the multi-shot plan repair (studio/director/repair.py) and of the rules the multi-shot prompt carries: a plan from Groq (always a
# fake transport here) that repeats a camera direction, a view, or breaks a number is repaired in code and used, with no second call; garbage and
# plans that cannot be repaired still go back once and then fall back to the baseline; the repair never touches text or coordinates.
#   cd render-service/python && <venv python> -m unittest tests.test_repair
import copy
import itertools
import json
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from studio.director import core as DCORE, engine, geometry, llm, multi as MU, plan as P, repair as REP, text as T  # noqa: E402

from test_director import COPY, DirectorBase, VISION  # noqa: E402
from test_studio import FakeGroq, ok, photo  # noqa: E402


class RepairBase(DirectorBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.p2 = os.path.join(cls.dir, "plate2.jpg")
        photo(1200, 1800, boxes=((.2, .3, .8, .7),), bg=(60, 70, 90), fg=(90, 170, 110), seed=2).save(cls.p2, quality=92)

    # ---- the director's own pieces, as core._make_multi uses them
    def context(self, copy_=None, pack="grill", items=None):
        items = items or [self.item()]
        info = P.pack_info(pack)
        text = T.place(T.read_copy(COPY if copy_ is None else copy_, self.cfg), info["style"], self.cfg)
        geos = [geometry.build(it, info["style"], self.cfg, os.path.join(self.dir, "prep")) for it in items]
        pool = MU.Pool(geos, items, self.cfg)
        ids = ["main"] + [chr(ord("b") + i) for i in range(len(geos) - 1)]
        sources = {ids[i]: {"path": g["path"], "analysis": g["analysis"]} for i, g in enumerate(geos) if i}
        return {"info": info, "text": text, "pool": pool, "ids": ids, "geos": geos, "sources": sources, "pack": pack}

    def evaluator(self, ctx, length):
        info, text, pool, ids = ctx["info"], ctx["text"], ctx["pool"], ctx["ids"]
        cache = {}

        def evaluate(r):
            plan, errs = MU.plan_from_llm(r, info, pool, text, self.cfg)
            if errs:
                return errs
            card = plan["end_card"]
            if card not in cache:
                prof = DCORE._profile(text, ctx["pack"], card)
                cache[card] = engine.Checker(ctx["geos"][0]["path"], ctx["geos"][0]["analysis"], prof, sources=ctx["sources"])
            return MU.check_plan(plan, info, pool, text, self.cfg, length) + cache[card].resolve(MU.assemble(plan, text, pool, info, self.cfg, "llm", ids))

        return evaluate

    def raw_of(self, plan):
        shots = [s for s in plan["shots"] if s["block"] == "shot"]
        price = next((s for s in plan["shots"] if s["block"] == "price"), None)
        return {"hook_style": plan["hook_style"], "hook_beats": plan["hook_beats"], "hook_frame": plan["hook"]["frame"],
                "shots": [{"frame": s["frame"], "beats": s["beats"], "move": s["move"], "transition": s["transition"]} for s in shots],
                "price_beats": price["beats"] if price else None, "end_card": plan["end_card"], "end_beats": plan["end_beats"],
                "ribbon_shot": plan["ribbon_scene"], "drop_shot": plan["drop_scene"],
                "punch_shot": next((i for i, s in enumerate(plan["shots"], 1) if s["punch"]), None)}

    def baseline_raw(self, length=20, pack="grill", copy_=None, items=None):
        r = self.run_direct(copy_=copy_, length=length, pack=pack, style="multi", items=items)
        return self.raw_of(r["videos"][0]["plan"]), r["videos"][0]

    def with_groq(self, *responses, **kw):
        t = FakeGroq(*responses)
        kw.setdefault("pack", "grill")
        kw.setdefault("style", "multi")
        return t, self.run_direct(use_llm=True, transport=t, **kw)

    def valid(self, v):
        return engine.Checker(v["photo"], v["analysis"], v["profile"], sources={k: {"path": s["photo"], "analysis": s["analysis"]} for k, s in (v.get("sources") or {}).items()}).resolve(v["storyboard"])

    def a_plan_that_repeats_the_camera_direction(self, ctx, raw, evaluate, wanted="the camera moves the same way twice in a row"):
        """A rearrangement of the baseline plan's views that the engine refuses for `wanted` (found by trying the orders of the views)."""
        ids = list(ctx["pool"].by_id)
        n = len(raw["shots"])
        for order in itertools.islice(itertools.permutations(ids, n + 1), 4000):
            r = copy.deepcopy(raw)
            r["hook_frame"] = order[0]
            for s, f in zip(r["shots"], order[1:]):
                s["frame"] = f
            errs = evaluate(r)
            if any(wanted in e for e in errs):
                return r, errs
        self.fail("no order of the views repeats the camera direction")


class RepairSteps(RepairBase):
    """tidy: the numbers of a plan brought inside the pack's and the texts' ranges, by code, the same every time."""

    def setUp(self):
        super().setUp()
        self.ctx = self.context()
        self.info, self.text, self.pool = self.ctx["info"], self.ctx["text"], self.ctx["pool"]

    def test_beats_outside_their_ranges_are_brought_inside_and_the_length_is_met(self):
        raw, _ = self.baseline_raw(20)
        bad = copy.deepcopy(raw)
        bad.update(hook_beats=60, end_beats=1, price_beats=99)
        for s in bad["shots"]:
            s["beats"] = 40
        before = json.dumps(bad, sort_keys=True)
        fixed, notes = REP.repair(bad, self.info, self.pool, self.text, self.cfg, 20)
        self.assertEqual(json.dumps(bad, sort_keys=True), before)                         # the input is not touched
        lo, hi = MU.engine_shot_range(self.info)
        self.assertTrue(all(lo <= s["beats"] <= hi for s in fixed["shots"]))
        self.assertEqual(MU.check_plan(MU.plan_from_llm(fixed, self.info, self.pool, self.text, self.cfg)[0], self.info, self.pool, self.text, self.cfg, 20), [])
        total = fixed["hook_beats"] + fixed["end_beats"] + fixed["price_beats"] + sum(s["beats"] for s in fixed["shots"])
        self.assertEqual(total, REP.target_beats(self.info, 20))
        self.assertTrue(notes)

    def test_it_is_deterministic_and_leaves_a_valid_plan_alone(self):
        raw, _ = self.baseline_raw(20)
        a = REP.repair(raw, self.info, self.pool, self.text, self.cfg, 20)
        b = REP.repair(raw, self.info, self.pool, self.text, self.cfg, 20)
        self.assertEqual(a, b)
        self.assertEqual(a, (raw, []))                                                      # nothing to repair: the same plan, no notes

    def test_a_ribbon_and_a_price_exist_only_when_the_owner_typed_them(self):
        raw, _ = self.baseline_raw(20)
        bare = T.place(T.read_copy({"shop_name": "م", "headline": "طعم البيت", "cta": "اطلب"}, self.cfg), self.info["style"], self.cfg)
        wrong = dict(copy.deepcopy(raw), ribbon_shot=2, price_beats=5)
        fixed, _ = REP.repair(wrong, self.info, self.pool, bare, self.cfg, 20)
        self.assertEqual((fixed["ribbon_shot"], fixed["price_beats"]), (None, None))
        lost = dict(copy.deepcopy(raw), ribbon_shot=None, price_beats=None)                  # the owner typed both: they are put back
        fixed, _ = REP.repair(lost, self.info, self.pool, self.text, self.cfg, 20)
        self.assertGreaterEqual(fixed["ribbon_shot"], 2)
        self.assertGreaterEqual(fixed["shots"][fixed["ribbon_shot"] - 1]["beats"], MU.ribbon_beats(self.info))
        self.assertIsNotNone(fixed["price_beats"])

    def test_one_kind_of_transition_and_only_where_there_is_room(self):
        raw, _ = self.baseline_raw(20)
        shots = copy.deepcopy(raw["shots"])
        shots[0].update(transition="push", beats=6)
        shots[1].update(transition="zoom", beats=6)
        shots[2].update(transition="push", beats=1)
        fixed, notes = REP.repair(dict(raw, shots=shots), self.info, self.pool, self.text, self.cfg, 20)
        kinds = {s["transition"] for s in fixed["shots"]} - {None, "cut"}
        self.assertLessEqual(len(kinds), 1)
        beat = self.info["beat"]
        for k, s in enumerate(fixed["shots"], 1):
            if s["transition"] not in (None, "cut"):
                prev = fixed["hook_beats"] if k == 1 else fixed["shots"][k - 2]["beats"]
                self.assertLessEqual(self.info["style"]["transition_len"][s["transition"]], min(prev, s["beats"]) * beat / 2 + 1e-9)
        self.assertTrue(any("transition" in n for n in notes))


class RepairWithGroq(RepairBase):
    def test_a_plan_that_repeats_the_camera_direction_is_repaired_in_code_and_used_without_a_second_call(self):
        self.cfg["director"]["multi"]["camera"]["enabled"] = False                           # (the classic crops: the camera paths never repeat a direction, see test_camera.py)
        ctx = self.context()
        evaluate = self.evaluator(ctx, 20)
        base, _ = self.baseline_raw(20)
        raw, errs = self.a_plan_that_repeats_the_camera_direction(ctx, base, evaluate)
        self.assertTrue(any("same way" in e for e in errs))                                  # the engine would have refused it as it is
        t, r = self.with_groq(ok(raw), use_cache=False)
        v = r["videos"][0]
        self.assertEqual((v["source"], len(t.calls), v["fallback_reason"]), ("llm", 1, None), msg=v["fallback_reason"])
        self.assertTrue(v["repairs"], msg="nothing was repaired")
        self.assertEqual(self.valid(v), [])
        self.assertNotIn("same way", " ".join(self.valid(v)))
        self.assertIn("repaired in code", __import__("studio.director", fromlist=["summary"]).summary(r))
        sent = json.dumps(t.calls[0]["payload"], ensure_ascii=False)
        for value in COPY.values():
            self.assertNotIn(value, sent)

    def test_the_repaired_plan_is_cached_and_comes_back_the_same(self):
        ctx = self.context()
        evaluate = self.evaluator(ctx, 20)
        base, _ = self.baseline_raw(20)
        raw, _ = self.a_plan_that_repeats_the_camera_direction(ctx, base, evaluate)
        t, r = self.with_groq(ok(raw))
        v = r["videos"][0]
        t2, again = self.with_groq()
        v2 = again["videos"][0]
        self.assertEqual((t2.calls, v2["cached"], v2["source"]), ([], True, "llm"))
        self.assertEqual((v2["storyboard"], v2["repairs"]), (v["storyboard"], v["repairs"]))

    def test_numbers_outside_the_ranges_are_repaired_not_sent_back(self):
        base, _ = self.baseline_raw(20)
        raw = dict(copy.deepcopy(base), hook_beats=40, end_beats=2)
        raw["shots"][0]["beats"] = 30
        t, r = self.with_groq(ok(raw), use_cache=False)
        v = r["videos"][0]
        self.assertEqual((v["source"], len(t.calls)), ("llm", 1), msg=v["fallback_reason"])
        self.assertEqual(self.valid(v), [])
        self.assertLessEqual(abs(v["length"]["actual"] - 20), 1.0)

    def test_the_repair_never_touches_the_text_or_the_coordinates(self):
        ctx = self.context()
        evaluate = self.evaluator(ctx, 20)
        base, _ = self.baseline_raw(20)
        raw, _ = self.a_plan_that_repeats_the_camera_direction(ctx, base, evaluate)
        fixed, notes = REP.repair(raw, ctx["info"], ctx["pool"], ctx["text"], self.cfg, 20, evaluate)
        self.assertEqual(set(fixed), set(raw))                                              # no field added, none dropped
        self.assertTrue(set(s["frame"] for s in fixed["shots"]) | {fixed["hook_frame"]} <= set(ctx["pool"].by_id))        # views by name only
        self.assertEqual(notes and all(isinstance(n, str) for n in notes), True)
        t, r = self.with_groq(ok(raw), use_cache=False)
        v = r["videos"][0]
        given = T.read_copy(COPY, self.cfg)
        self.assertEqual(T.text_violations(v["storyboard"], given), [])
        self.assertNotIn("crop", json.dumps(t.calls[0]["payload"]))

    def test_garbage_and_plans_that_cannot_be_repaired_still_go_back_once_then_the_baseline(self):
        t, r = self.with_groq(ok("a lovely video!"), ok("{}"), use_cache=False)
        v = r["videos"][0]
        self.assertEqual((v["source"], len(t.calls)), ("fallback", 2))
        self.assertIn("invalid_output", v["fallback_reason"])
        self.assertEqual(v["repairs"], [])
        self.assertEqual(self.valid(v), [])
        base, _ = self.baseline_raw(20)
        short = dict(copy.deepcopy(base), shots=base["shots"][:1])                           # one shot cannot fill 20 s: no repair makes it long enough
        t, r = self.with_groq(ok(short), ok(short), use_cache=False)
        self.assertEqual((r["videos"][0]["source"], len(t.calls)), ("fallback", 2))
        self.assertEqual(self.valid(r["videos"][0]), [])

    def test_a_first_answer_that_cannot_be_repaired_gets_one_retry_and_the_second_is_repaired(self):
        base, _ = self.baseline_raw(20)
        short = dict(copy.deepcopy(base), shots=base["shots"][:1])
        loose = dict(copy.deepcopy(base), hook_beats=40)
        t, r = self.with_groq(ok(short), ok(loose), use_cache=False)
        v = r["videos"][0]
        self.assertEqual((v["source"], len(t.calls)), ("llm", 2), msg=v["fallback_reason"])
        self.assertTrue(v["repairs"])
        self.assertIn("not valid", t.calls[1]["payload"]["messages"][3]["content"])         # the retry carried what was still wrong
        self.assertEqual(self.valid(v), [])

    def test_the_facts_carry_the_combined_rules_and_where_each_view_is(self):
        base, _ = self.baseline_raw(20)
        t, _ = self.with_groq(ok(base), use_cache=False)
        facts = json.loads(t.calls[0]["payload"]["messages"][1]["content"].split("\n", 1)[1])
        rules = " ".join(facts["rules"])
        for phrase in ("the camera path", "same way", "degrees", "jump cut", "at least", "calm", "half of each of the two scenes", "transition_seconds"):
            self.assertIn(phrase, rules)
        self.assertEqual(facts["calm_seconds"], P.pack_info("grill")["style"]["rules"]["calm_after_fast"])
        self.assertTrue(set(facts["transition_seconds"]) <= set(facts["transitions"]))
        self.assertTrue(all(isinstance(v["where"], str) and v["where"] for v in facts["views"].values()))
        self.assertIn("centre", {v["where"] for v in facts["views"].values()})
        self.assertGreaterEqual(llm.MULTI_PROMPT_VERSION, 2)                                 # the old cached plans were made for the old prompt
        self.assertIn("combined rules", llm.MULTI_SYSTEM)


class RepairFuzz(RepairBase):
    """Scrambled plans (random views, beats, transitions, punch and ribbon places) in the three lengths and two packs: every plan the repair
    hands on passes the engine's validator; and most scrambled plans are repaired."""

    def scramble(self, base, ctx, rng, n_shots):
        ids = list(ctx["pool"].by_id)
        r = copy.deepcopy(base)
        r["hook_frame"] = rng.choice(ids)
        r["hook_beats"] = rng.randint(1, 12)
        r["end_beats"] = rng.randint(1, 16)
        allowed = [t for t in ctx["info"]["style"]["transitions"] if t not in ("move", "cut")]          # the pack's own transitions (the schema's enum)
        trans = [None, None, "cut"] + allowed
        r["shots"] = [{"frame": rng.choice(ids), "beats": rng.randint(1, 9), "move": rng.choice(["push", "pull", "hold"]), "transition": rng.choice(trans)} for _ in range(n_shots)]
        r["punch_shot"] = rng.choice([None, 1, 2, n_shots])
        r["drop_shot"] = rng.choice([None, 2, n_shots])
        r["ribbon_shot"] = rng.choice([None, 1, 2, n_shots])
        r["price_beats"] = rng.choice([None, 3, 6])
        return r

    def test_scrambled_plans_in_every_length_and_pack(self):
        stats = {"repaired": 0, "fell_back": 0}
        rng = random.Random(20261029)
        for pack, length in (("grill", 12), ("grill", 20), ("grill", 40), ("home", 12), ("home", 20), ("home", 40)):
            ctx = self.context(pack=pack)
            evaluate = self.evaluator(ctx, length)
            base, _ = self.baseline_raw(length, pack=pack)
            for n_shots in (rng.randint(2, 5), rng.randint(3, 7)):
                raw = self.scramble(base, ctx, rng, n_shots)
                t, r = self.with_groq(ok(raw), ok(raw), pack=pack, length=length, use_cache=False)
                v = r["videos"][0]
                self.assertEqual(self.valid(v), [], msg=(pack, length))                                  # whatever happened, the video is valid
                self.assertEqual(T.text_violations(v["storyboard"], T.read_copy(COPY, self.cfg)), [])
                stats["repaired" if v["source"] == "llm" else "fell_back"] += 1
        print("\nscrambled plans: %(repaired)d used after repair, %(fell_back)d fell back to the baseline" % stats)
        self.assertGreaterEqual(stats["repaired"], 3)


if __name__ == "__main__":
    unittest.main()
