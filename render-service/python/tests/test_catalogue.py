# The look catalogue, the director's --picks and the end card's lines (address, hours, delivery, phone): the catalogue's schema against the packs; picks
# fall back to the code's; the model is never told the owner's strings; the slots are optional and verbatim; their right-to-left order checked on
# real rendered frames. Groq is always a fake.
#   cd render-service/python && <venv python> -m unittest tests.test_catalogue
import copy
import json
import os
import sys
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
import skia  # noqa: E402
from storyboard import catalogue as CAT, gfx  # noqa: E402
from storyboard.stage import variants  # noqa: E402
from storyboard.timeline import INFO_PLAIN, INFO_SLOTS, STYLES_DIR, info_unsafe, load_style, shop_from_profile  # noqa: E402
from storyboard.video import build  # noqa: E402
from studio.director import DirectorRefusal, core, engine, picks as PK, text as T  # noqa: E402

from test_director import BARE, COPY, DirectorBase, plan_json  # noqa: E402
from test_studio import FakeGroq, ok, status  # noqa: E402

INFO = {"address": "شارع الاستقلال، قرب الجسر", "hours": "من 10 الصبح الى 12 الليل", "delivery": "توصيل مجاني داخل البصرة", "phone": "07701234567"}
PACKS = ("home", "grill", "sweets")


def answer(**over):
    return dict({"kind": "multi_shot", "hook": "kinetic", "transition": "push", "moves": [], "backgrounds": [], "reason": "صورة واضحة وتتحمل لقطات"}, **over)


# ======================================================================================================== the file itself
class Schema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = CAT.load()

    def mutated(self, fn):
        c = copy.deepcopy(self.cat)
        fn(c)
        return CAT.validate(c)

    def test_the_catalogue_is_valid_and_only_lists_what_the_packs_have(self):
        self.assertEqual(CAT.validate(self.cat), [])
        for p in PACKS:
            st = load_style("food", {"pack": p})
            L = self.cat["looks"]
            for h in st["hooks"]:
                self.assertIn(p, L["hooks"][h]["packs"])
            for t in st["transitions"]:
                if t != "move":
                    self.assertIn(p, L["transitions"][t]["packs"])
            for b in variants(p):
                self.assertIn(p, L["backgrounds"][b]["packs"])

    def test_the_kinds_and_their_slots(self):
        self.assertEqual(set(self.cat["kinds"]), {"dish_hero", "multi_shot", "menu_reel", "offer_push"})
        for k, v in self.cat["kinds"].items():
            self.assertEqual(set(v["slots"]["required"]), {"shop_name", "headline", "cta"}, msg=k)
            for s in INFO_SLOTS:
                self.assertIn(s, v["slots"]["optional"], msg=k)
        self.assertEqual(self.cat["kinds"]["offer_push"]["slots"]["needs_one_of"], ["price", "offer"])
        self.assertEqual(self.cat["kinds"]["menu_reel"]["pacing"]["photos"], [2, 6])

    def test_what_does_not_exist_is_refused(self):
        for why, fn, word in (("a hook the pack lacks", lambda c: c["looks"]["hooks"]["stamp"]["packs"].append("home"), "no such hook"),
                              ("a background the pack lacks", lambda c: c["looks"]["backgrounds"]["ember_floor"]["packs"].append("sweets"), "no such background"),
                              ("a transition the pack lacks", lambda c: c["looks"]["transitions"]["flash"]["packs"].append("home"), "no such transition"),
                              ("a new move", lambda c: c["looks"]["moves"].update(spin=dict(c["looks"]["moves"]["rise"])), "not a move"),
                              ("a new engine block", lambda c: c["kinds"]["dish_hero"]["blocks"]["photo"].insert(1, "countdown"), "not a block of the engine"),
                              ("a block that prints item names", lambda c: c["kinds"]["dish_hero"]["blocks"]["photo"].insert(1, "split"), "prints item names"),
                              ("a slot the engine lacks", lambda c: c["kinds"]["dish_hero"]["slots"]["optional"].append("fax"), "not a slot"),
                              ("a required slot dropped", lambda c: c["kinds"]["dish_hero"]["slots"]["required"].remove("cta"), "exactly"),
                              ("a limit that is not the engine's", lambda c: c["slots"]["cta"].update(max_chars=40), "the engine's cta limit"),
                              ("a look no section lists", lambda c: c["kinds"]["menu_reel"]["looks"]["hooks"].append("neon"), "not in the catalogue"),
                              ("a pack's hook forgotten", lambda c: c["looks"]["hooks"].pop("calligraphy"), "is not listed"),
                              ("a word outside the vocabulary", lambda c: c["looks"]["hooks"]["pop"]["moods"].append("sad"), "not in the vocabulary"),
                              ("pacing past the engine", lambda c: c["kinds"]["multi_shot"]["pacing"]["shot_beats"].update(grill=[1, 40]), "the engine allows"),
                              ("a section past its range", lambda c: c["kinds"]["offer_push"]["pacing"]["shots"]["grill"].update(main=[1, 9]), "outside its shot_beats")):
            problems = self.mutated(fn)
            self.assertTrue(any(word in p for p in problems), msg="%s: %s" % (why, problems[:3]))

    def test_a_pick_is_checked_id_by_id(self):
        ctx = {"pack": "grill", "look": "photo", "n_photos": 1, "has": [], "locked_style": None, "hook_styles": ["kinetic", "pop", "stamp"], "max_backgrounds": 3}
        good = {"kind": "multi_shot", "looks": {"hook": "kinetic", "transition": "push", "moves": [], "backgrounds": []}}
        self.assertEqual(CAT.check_pick(self.cat, good, ctx), [])
        cut = dict(ctx, look="cutout")
        good_cut = {"kind": "multi_shot", "looks": {"hook": "stamp", "transition": "cut", "moves": ["rise", "orbit"], "backgrounds": ["ember_floor"]}}
        self.assertEqual(CAT.check_pick(self.cat, good_cut, cut), [])
        for why, c, pick in (("no such kind", ctx, dict(good, kind="story")), ("menu of one photo", ctx, dict(good, kind="menu_reel")),
                             ("offer with no offer", ctx, dict(good, kind="offer_push")), ("style locked", dict(ctx, locked_style="single"), good),
                             ("hook from another pack", ctx, {"kind": "multi_shot", "looks": dict(good["looks"], hook="calligraphy")}),
                             ("hook the headline does not fit", dict(ctx, hook_styles=["kinetic"]), {"kind": "multi_shot", "looks": dict(good["looks"], hook="pop")}),
                             ("transition from another pack", ctx, {"kind": "multi_shot", "looks": dict(good["looks"], transition="leak")}),
                             ("a background on a photo look", ctx, {"kind": "multi_shot", "looks": dict(good["looks"], backgrounds=["ember_floor"])}),
                             ("a move on a photo look", ctx, {"kind": "multi_shot", "looks": dict(good["looks"], moves=["orbit"])}),
                             ("a background from another pack", cut, {"kind": "multi_shot", "looks": dict(good_cut["looks"], backgrounds=["rose_blush"])}),
                             ("one move only", cut, {"kind": "multi_shot", "looks": dict(good_cut["looks"], moves=["orbit"])}),
                             ("too many backgrounds", cut, {"kind": "multi_shot", "looks": dict(good_cut["looks"], backgrounds=["ember_floor", "flame_spot", "brick_wall", "neon_ring"])}),
                             ("a move this kind lacks", cut, {"kind": "offer_push", "looks": dict(good_cut["looks"], moves=["orbit", "rise"])}),
                             ("not a pick", ctx, "multi_shot")):
            self.assertTrue(CAT.check_pick(self.cat, pick, dict(c, has=["price"]) if why == "a move this kind lacks" else c), msg=why)


# ======================================================================================================== --picks
class Picks(DirectorBase):
    def setUp(self):
        super().setUp()
        self.base = self.run_direct(copy_=BARE, pack="grill")["videos"][0]

    def ai(self, *responses, **kw):
        t = FakeGroq(*responses)
        kw.setdefault("pack", "grill")
        kw.setdefault("copy_", BARE)
        return t, self.run_direct(picks="ai", transport=t, **kw)

    def test_code_is_the_default_and_asks_nothing(self):
        t = FakeGroq()
        r = self.run_direct(copy_=BARE, pack="grill", transport=t)
        v = r["videos"][0]
        self.assertEqual(t.calls, [])
        self.assertEqual((v["picks"]["kind"], v["picks"]["source"], v["picks"]["reason"], v["picks"]["asked"]), ("dish_hero", "code", "", None))
        self.assertEqual(v["storyboard"], self.base["storyboard"])

    def test_a_valid_pick_is_used(self):
        t, r = self.ai(ok(answer()))
        v = r["videos"][0]
        self.assertEqual(len(t.calls), 1)
        self.assertEqual((v["picks"]["source"], v["picks"]["kind"], r["mode"], r["style"]), ("ai", "multi_shot", "multi", "multi"))
        self.assertEqual(v["storyboard"]["scenes"][0]["style"], "kinetic")
        self.assertEqual(v["picks"]["used"]["hook"], "kinetic")
        self.assertEqual(v["picks"]["reason"], "صورة واضحة وتتحمل لقطات")
        self.assertEqual(v["storyboard"]["version"], 3)
        self.assertEqual(T.text_violations(v["storyboard"], T.read_copy(BARE, self.cfg)), [])

    def test_the_model_is_told_ids_conditions_photos_and_shape_never_the_strings(self):
        t, _ = self.ai(ok(answer()), copy_=dict(COPY, **INFO))
        sent = json.dumps(t.calls[0]["payload"], ensure_ascii=False)
        for value in list(COPY.values()) + list(INFO.values()):
            self.assertNotIn(value, sent)
        facts = json.loads(t.calls[0]["payload"]["messages"][1]["content"].split("\n", 1)[1])
        self.assertEqual(facts["catalogue_version"], CAT.load()["version"])
        self.assertEqual(facts["text_shape"]["headline_words"], 2)
        self.assertEqual(set(facts["text_shape"]["typed_slots"]), {"tagline", "price", "offer", "address", "hours", "delivery", "phone"})
        self.assertEqual(facts["text_shape"]["info_lines"], 4)
        self.assertEqual(facts["photos"][0]["shows"], "a test dish")
        self.assertEqual(set(facts["kinds"]), {"dish_hero", "multi_shot", "offer_push"})     # not the menu of several photos
        hooks = facts["kinds"]["multi_shot"]["looks"]["hooks"]
        self.assertEqual(set(hooks), {"pop", "kinetic", "stamp", "phrase"})                  # this pack's (phrase: the version-8 hook, offered to every pack)
        self.assertEqual(set(hooks["stamp"]), {"dish_types", "view_angles", "moods"})
        self.assertEqual(facts["kinds"]["multi_shot"]["looks"]["backgrounds"], {})           # a photo look

    def test_the_reason_never_reaches_a_storyboard_or_a_warning(self):
        _, r = self.ai(ok(answer(reason="كلمة_سرية يبين الطبق")))
        v = r["videos"][0]
        self.assertNotIn("كلمة_سرية", json.dumps([v["storyboard"], v["warnings"], v["profile"]], ensure_ascii=False))
        self.assertIn("كلمة_سرية", v["picks"]["reason"])
        _, r = self.ai(ok(answer(reason="سطر\nثاني " + "طويل " * 100)), copy_=dict(BARE, headline="نص ثاني"))
        self.assertLessEqual(len(r["videos"][0]["picks"]["reason"]), PK.REASON_CHARS)
        self.assertNotIn("\n", r["videos"][0]["picks"]["reason"])

    def test_anything_outside_the_catalogue_falls_back_to_the_codes_picks_and_says_why(self):
        for why, bad, kw in (("no such kind", answer(kind="story"), {}), ("no such hook", answer(hook="neon"), {}),
                             ("another pack's transition", answer(transition="leak"), {}), ("a background on a photo", answer(backgrounds=["ember_floor"]), {}),
                             ("a move on a photo", answer(moves=["orbit"]), {}), ("offer with no offer", answer(kind="offer_push"), {}),
                             ("menu of one photo", answer(kind="menu_reel"), {}), ("hook the pack lacks", answer(hook="calligraphy"), {}),
                             ("not an object", "sure, a nice video", {}), ("missing fields", {"kind": "multi_shot"}, {})):
            self.cache.cleanup()
            os.makedirs(self.cache.name, exist_ok=True)
            with self.assertLogs("studio.director", "WARNING"):
                t, r = self.ai(ok(bad), **kw)
            v = r["videos"][0]
            self.assertEqual(len(t.calls), 1, msg=why)                                        # asked once, never again
            self.assertEqual((v["picks"]["source"], v["picks"]["kind"]), ("fallback", "dish_hero"), msg=why)
            self.assertTrue(v["picks"]["problems"], msg=why)
            self.assertEqual(v["storyboard"], self.base["storyboard"], msg=why)
            self.assertEqual(self.pick_files(), [], msg=why)                                 # a refused pick is not kept

    def pick_files(self):
        d = os.path.join(self.cache.name, "director")
        return os.listdir(d) if os.path.isdir(d) else []

    def test_a_failed_call_falls_back(self):
        t, r = self.ai(status(500), status(500), status(500))
        v = r["videos"][0]
        self.assertEqual((len(t.calls), v["picks"]["source"]), (3, "fallback"))
        self.assertEqual(v["storyboard"], self.base["storyboard"])
        del os.environ["GROQ_API_KEY"]
        t, r = self.ai(copy_=dict(BARE, headline="نص ثاني"))
        self.assertEqual((t.calls, r["videos"][0]["picks"]["source"]), ([], "fallback"))

    def test_a_pick_the_build_refuses_falls_back(self):
        real, calls = core._make_multi, []

        def refuse(*a, **k):
            calls.append(1)
            raise DirectorRefusal("too_few_views", "too narrow", photo="x", width=900, have=1, need_two=1050, need_all=1150, all_views=8, views=1)
        with mock.patch.object(core, "_make_multi", side_effect=refuse):
            _, r = self.ai(ok(answer()))
        v = r["videos"][0]
        self.assertEqual((calls, v["picks"]["source"], v["picks"]["kind"], r["mode"]), ([1], "fallback", "dish_hero", "single"))
        self.assertIn("too_few_views", v["picks"]["problems"][0])
        self.assertEqual(real, core._make_multi)

    def test_the_owners_style_is_not_overruled(self):
        t, r = self.ai(ok(answer()), style="single")
        self.assertEqual((r["mode"], r["videos"][0]["picks"]["source"]), ("single", "fallback"))
        t, r = self.ai(ok(answer(kind="dish_hero", hook="pop", transition="cut")), style="single", copy_=dict(BARE, headline="نص ثاني"))
        self.assertEqual((r["mode"], r["videos"][0]["picks"]["source"], r["videos"][0]["storyboard"]["scenes"][0]["style"]), ("single", "ai", "pop"))
        t, r = self.ai(ok(answer()), style="single", style_free=True, copy_=dict(BARE, cta="زر ثاني"))
        self.assertEqual((r["mode"], r["style"], r["videos"][0]["picks"]["source"]), ("multi", "multi", "ai"))

    def test_picks_are_cached_by_what_was_asked_and_new_words_of_the_same_shape_ask_nothing(self):
        self.ai(ok(answer()))
        t, r = self.ai()
        self.assertEqual((t.calls, r["videos"][0]["picks"]["source"]), ([], "ai"))
        t, r = self.ai(copy_=dict(BARE, headline="طعم حلو", cta="تعال هسه", shop_name="مطعم الريان"))
        self.assertEqual((t.calls, r["videos"][0]["picks"]["source"]), ([], "ai"))
        t, r = self.ai(ok(answer()), copy_=dict(BARE, address=INFO["address"]))              # a new slot is a new shape
        self.assertEqual((len(t.calls), r["videos"][0]["picks"]["source"]), (1, "ai"))

    def test_the_catalogue_version_is_in_the_plan_cache_key(self):
        plan = plan_json(self.base["plan"])
        t = FakeGroq(ok(plan))
        self.run_direct(copy_=BARE, pack="grill", use_llm=True, transport=t)
        t = FakeGroq()
        r = self.run_direct(copy_=BARE, pack="grill", use_llm=True, transport=t)
        self.assertEqual((t.calls, r["videos"][0]["cached"]), ([], True))
        newer = dict(CAT.load(), version=CAT.load()["version"] + 1)
        with mock.patch.object(core.CATALOGUE, "load", return_value=newer):
            t = FakeGroq(ok(plan))
            r = self.run_direct(copy_=BARE, pack="grill", use_llm=True, transport=t)
        self.assertEqual((len(t.calls), r["videos"][0]["cached"]), (1, False))

    def test_the_offer_push_is_faster_and_needs_an_offer(self):
        code = self.run_direct(copy_=COPY, pack="grill", style="multi")["videos"][0]
        _, r = self.ai(ok(answer(kind="offer_push", hook="stamp")), copy_=COPY)
        v = r["videos"][0]
        self.assertEqual((v["picks"]["source"], v["picks"]["kind"], v["picks"]["used"]["hook"]), ("ai", "offer_push", "stamp"))
        lo, hi = CAT.load()["kinds"]["offer_push"]["pacing"]["shot_beats"]["grill"]
        shots = [s["beats"] for s in v["plan"]["shots"] if s["block"] == "shot"]
        self.assertTrue(all(lo <= b <= hi for b in shots), msg=shots)
        self.assertGreater(len(shots), len([s for s in code["plan"]["shots"] if s["block"] == "shot"]) - 1)
        self.assertEqual(T.text_violations(v["storyboard"], T.read_copy(COPY, self.cfg)), [])

    def test_a_transition_pick_reaches_the_plan(self):
        _, r = self.ai(ok(answer(transition="flash")))
        self.assertIn("flash", r["videos"][0]["picks"]["used"]["transitions"])

    def test_what_the_code_makes_is_all_in_the_catalogue(self):
        cat = CAT.load()
        for pack in PACKS:
            for style, kind in (("single", "dish_hero"), ("multi", "multi_shot")):
                v = self.run_direct(copy_=COPY if pack != "grill" else BARE, pack=pack, style=style)["videos"][0]
                p, K = v["picks"], cat["kinds"][kind]
                self.assertEqual(p["kind"], kind)
                self.assertIn(p["used"]["hook"], K["looks"]["hooks"], msg=(pack, style))
                self.assertIn(pack, cat["looks"]["hooks"][p["used"]["hook"]]["packs"])
                for tr in p["used"]["transitions"]:
                    if tr != "move":
                        self.assertIn(tr, K["looks"]["transitions"], msg=(pack, style))
                for m in p["used"]["moves"]:
                    self.assertIn(m, K["looks"]["moves"], msg=(pack, style))
                lo, hi = K["pacing"]["shot_beats"][pack]
                beats = [s["beats"] for s in v["storyboard"]["scenes"][1:-1] if s["block"] in ("shot", "closeup", "overview")]
                self.assertTrue(all(lo <= b <= hi for b in beats), msg=(pack, style, beats))

    def test_the_summary_names_the_picks(self):
        _, r = self.ai(ok(answer(reason="سبب قصير")))
        from studio.director import summary
        s = summary(r)
        self.assertIn("picks: multi_shot (ai)", s)
        self.assertIn("reason: سبب قصير", s)

    def test_a_bad_picks_value_is_refused(self):
        self.assertEqual(self.refused(picks="maybe").code, "bad_picks")


# ======================================================================================================== the lines on the end card
class Slots(DirectorBase):
    def test_optional_and_verbatim(self):
        plain = self.run_direct(copy_=BARE, pack="grill")["videos"][0]["storyboard"]
        self.assertEqual(plain["version"], 2)
        self.assertNotIn("info", plain["scenes"][-1])
        for style, base in (("single", 2), ("multi", 3)):
            v = self.run_direct(copy_=dict(BARE, **INFO), pack="grill", style=style)["videos"][0]
            sb = v["storyboard"]
            self.assertEqual((sb["version"], sb["base"]), (5, base))
            self.assertEqual(sb["scenes"][-1]["info"], [{"slot": k, "text": INFO[k]} for k in INFO_SLOTS])
            self.assertEqual(T.text_violations(sb, T.read_copy(dict(BARE, **INFO), self.cfg)), [])
            for value in INFO.values():
                self.assertIn(value, sb["typed"].split("\n"))
                self.assertIn(value, T.screen_strings(sb))
        one = self.run_direct(copy_=dict(BARE, hours=INFO["hours"]), pack="grill")["videos"][0]["storyboard"]
        self.assertEqual(one["scenes"][-1]["info"], [{"slot": "hours", "text": INFO["hours"]}])

    def test_a_string_that_is_not_the_owners_is_a_violation(self):
        sb = self.run_direct(copy_=dict(BARE, **INFO), pack="grill")["videos"][0]["storyboard"]
        forged = copy.deepcopy(sb)
        forged["scenes"][-1]["info"][0]["text"] = "شارع ثاني"
        self.assertEqual(T.text_violations(forged, T.read_copy(dict(BARE, **INFO), self.cfg)), ["شارع ثاني"])

    def test_the_slots_refuse_what_is_not_safe_to_draw(self):
        for bad in ("Zayona street", "شارع Zayona", "شارع‮ معكوس", "شارع 🍔", "1234", "شارع\tالجسر", "شارع \u08a0"):     # (the last: a letter no font here has)
            self.assertTrue(info_unsafe(bad), msg=bad)
        for good in (INFO["address"], INFO["hours"], "٩ صباحاً - ١٢ ليلاً", "توصيل: 2,000 دينار", "من 9:30 الى 11:30", "مجمع (الرافدين) / الطابق 2",
                     "شارع الگيارة", "چاي", "شارع ۱۴", "ژاله", "پيتزا"):                      # a letter a pack's font lacks comes from another font
            self.assertIsNone(info_unsafe(good), msg=good)
        e = self.refused(copy_=dict(BARE, address="Zayona street"), pack="grill")
        self.assertEqual((e.code, e.details["fields"]), ("text_too_long", ["address"]))
        self.assertIn("Arabic", e.message)
        e = self.refused(copy_=dict(BARE, address="شارع \u08a0"), pack="grill")
        self.assertEqual(e.details["fields"], ["address"])
        e = self.refused(copy_=dict(BARE, delivery="ت" * 35), pack="grill")
        self.assertEqual(e.details["fields"], ["delivery"])

    def job(self, copy_, pack="grill", card=None, style="single"):
        v = self.run_direct(copy_=copy_, pack=pack, style=style)["videos"][0]
        profile = v["profile"]
        if card:
            profile = dict(profile, videoLook=dict(profile["videoLook"], endCard=card))
        return v, profile

    def resolve(self, sb, v, profile):
        return engine.Checker(v["photo"], v["analysis"], profile).resolve(sb)

    def test_the_engine_checks_the_lines_itself(self):
        v, profile = self.job(dict(BARE, **INFO))
        sb = v["storyboard"]
        self.assertEqual(self.resolve(sb, v, profile), [])

        def changed(fn):
            s = copy.deepcopy(sb)
            fn(s)
            return " ".join(self.resolve(s, v, profile))
        self.assertIn("only when Hassan typed it", changed(lambda s: s["scenes"][-1]["info"][0].update(text="شارع ثاني")))
        self.assertIn("characters, at most 34", changed(lambda s: s["scenes"][-1]["info"][0].update(text="ش" * 35)))
        self.assertIn("no font here can draw", changed(lambda s: (s.update(typed=s["typed"] + "\nشارع Zayona"), s["scenes"][-1]["info"][0].update(text="شارع Zayona"))))
        self.assertIn("each slot once", changed(lambda s: s["scenes"][-1]["info"].reverse()))
        self.assertIn('{"slot"', changed(lambda s: s["scenes"][-1]["info"][0].update(slot="fax")))
        self.assertIn("a version-5 storyboard exists to carry them", changed(lambda s: s["scenes"][-1].pop("info")))
        self.assertIn("base:", changed(lambda s: s.update(base=1)))
        self.assertIn("base:", changed(lambda s: s.update(base=5)))
        with_phone = dict(profile, contact={"phone": "0780 123 4567"})
        self.assertIn("same places", " ".join(self.resolve(sb, v, with_phone)))
        phone_card = dict(profile, videoLook=dict(profile["videoLook"], endCard="phone"))
        self.assertIn("no room", " ".join(self.resolve(sb, v, phone_card)))

    def test_versions_one_to_four_refuse_the_field(self):
        v, profile = self.job(dict(BARE, **INFO))
        for ver in (2, 3, 4):
            s = copy.deepcopy(v["storyboard"])
            s.pop("base")
            s["version"] = ver
            self.assertIn('unknown field "info"', " ".join(self.resolve(s, v, profile)), msg=ver)
        self.assertIn('unknown field "base"', " ".join(self.resolve({**self.run_direct(copy_=BARE, pack="grill")["videos"][0]["storyboard"], "base": 2}, v, profile)))

    def test_every_pack_and_end_card_holds_the_longest_lines_inside_the_safe_zone(self):
        long = {"address": "مم" * 17, "hours": "من 10 الصبح الى 12 الليل كل يوم عد", "delivery": "توصيل مجاني لكل مناطق البصرة والق", "phone": "+964 (770) 123-4567"}
        self.assertTrue(all(len(x) <= 34 for x in long.values()))
        given = dict(BARE, **long)
        for pack in PACKS:
            with open(os.path.join(STYLES_DIR, "food", pack + ".json"), encoding="utf-8") as f:
                cards = json.load(f)["end_cards"]
            for card in [c for c in cards if c != "phone"]:
                v, profile = self.job(given, pack, card)
                self.assertEqual(engine.Checker(v["photo"], v["analysis"], profile).full(v["storyboard"], 1.0), [], msg=(pack, card))

    def test_the_lines_keep_clear_of_the_button_and_of_each_other(self):
        for card in ("end_card", "end_card_panel", "end_card_arch"):
            L = load_style("food")["layouts"]["safe"][card]
            I = L["info"]
            self.assertEqual(len(I["y"]), 4)
            for a, b, size in zip(I["y"], I["y"][1:], I["size"]):
                self.assertGreater(b - a, size, msg=card)
            self.assertLess(I["y"][-1] + I["size"][-1] * .8, L["button"][0] - L["button"][3], msg=card)

    def test_every_plain_mark_and_digit_the_lines_accept_can_be_drawn(self):
        for ch in INFO_PLAIN:
            self.assertTrue(gfx.can_draw(ch), msg=ch)

    def frame(self, R, t):
        surf = skia.Surface(gfx.W, gfx.H)
        R.render(surf.getCanvas(), t)
        return np.array(surf.toarray(colorType=skia.kRGBA_8888_ColorType))[:, :, :3].astype(np.int16)

    def where(self, R, ink, word, size):
        """The middle x of a word on a line's ink (column by column), by matching the word drawn alone with the same font, and how well it matched."""
        img = R._t(word, "body", size, gfx.rgba("#FFFFFF"), shadow=0)
        a = np.array(img.toarray(colorType=skia.kRGBA_8888_ColorType))[:, :, 3].astype(np.float64).sum(axis=0)
        a = a[np.nonzero(a)[0][0]:np.nonzero(a)[0][-1] + 1]
        best, at = -1, 0
        b = ink.astype(np.float64)
        for x in range(0, len(b) - len(a)):
            w = b[x:x + len(a)]
            if w.std() == 0:
                continue
            c = float(np.corrcoef(a, w)[0, 1])
            if c > best:
                best, at = c, x
        return at + len(a) / 2, best

    def test_right_to_left_on_real_rendered_frames(self):
        words = {"address": ["شارع", "الاستقلال", "14"], "hours": ["من", "10", "الصبح", "الى", "12", "الليل"], "delivery": ["توصيل", "مجاني", "2000", "دينار"],
                 "phone": ["0770", "123", "4567"]}
        lines = {k: " ".join(w) for k, w in words.items()}
        for pack, style in (("grill", "single"), ("home", "multi"), ("sweets", "multi")):
            v0, profile = self.job(BARE, pack, style=style)
            v1, _ = self.job(dict(BARE, **lines), pack, style=style)
            self.assertEqual(v1["plan"], v0["plan"], msg=pack)                                # the lines change nothing else of the plan
            job = {"analysis": v1["analysis"], "photo": v1["photo"], "shop": shop_from_profile(profile)}
            if v1.get("sources"):
                job["sources"] = {k: {"photo": s["photo"], "analysis": s["analysis"]} for k, s in v1["sources"].items()}
            R1, R0 = build(dict(job, storyboard=v1["storyboard"])), build(dict(job, storyboard=v0["storyboard"]))
            t = R1.tl["length"] - 0.2
            with_lines, without = self.frame(R1, t), self.frame(R0, t)
            diff = np.abs(with_lines - without).sum(axis=2)
            ec, I = R1.EC, R1.EC["info"]
            ys = np.nonzero(diff.sum(axis=1))[0]
            self.assertGreater(len(ys), 0, msg=pack)
            self.assertLess(ys.max(), ec["button"][0] - ec["button"][3], msg=pack)            # only the lines' own rows changed: nothing else on the frame moved
            for x in R1.tl["end"]["info"]:
                y, size = I["y"][x["row"]], I["size"][x["row"]]
                ink = diff[int(y - size * .75):int(y + size * .75)].sum(axis=0)
                self.assertGreater(ink.sum(), 0, msg=(pack, x["slot"]))
                placed = [self.where(R1, ink, w, size) for w in words[x["slot"]]]
                for w, (_, score) in zip(words[x["slot"]], placed):
                    self.assertGreater(score, .85, msg=(pack, x["slot"], w))
                xs = [p[0] for p in placed]
                if x["slot"] == "phone":
                    self.assertEqual(xs, sorted(xs), msg=(pack, x["slot"], words[x["slot"]], xs))              # a number reads left to right: the first group is the leftmost
                else:
                    self.assertEqual(xs, sorted(xs, reverse=True), msg=(pack, x["slot"], words[x["slot"]], xs))   # the first word typed is the rightmost


if __name__ == "__main__":
    unittest.main()
