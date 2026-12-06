# Unit tests of the sound library (storyboard/sound/): the instruments and the registry, the effects, the packs' data, the
# sections and chords, the groove (fills, accents, ghost notes, human timing), the three packs rendered, and the README's two
# examples (an instrument and a pack added by one small module each).   cd render-service/python && <venv python> -m unittest discover -s tests
import copy
import os
import re
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from storyboard.sound import arrange as A, core as C, effects as FX  # noqa: E402

from bench_music import spectrum  # noqa: E402
from test_menu import ex, tl_of  # noqa: E402

PACKS = ("home", "grill", "sweets")
_clips = {}


def clip(pack):
    """The pack's 12 s clip (render_storyboard.py music), rendered once for all the tests: the band, its plan, what it played,
    the mastered stereo samples and the master's figures."""
    if pack not in _clips:
        band = A.load_pack(pack)
        pl = A.clip_plan(band, 12.0)
        out, info = A.render(band, pl, 4)
        y, m = FX.master(out, A.SR, -14.0, -2.0)
        _clips[pack] = (band, pl, info, y, m)
    return _clips[pack]


class Notes(unittest.TestCase):
    def test_names_and_quarter_tones(self):
        self.assertAlmostEqual(C.hz("A4"), 440.0)
        self.assertAlmostEqual(C.hz("C4"), 261.6256, places=3)
        self.assertAlmostEqual(C.hz("Eq4") / C.hz("Eb4"), 2 ** (.5 / 12), places=6)          # a quarter tone flat: between Eb and E
        self.assertAlmostEqual(C.hz("E4") / C.hz("Eq4"), 2 ** (.5 / 12), places=6)
        self.assertEqual(C.hz(123.0), 123.0)
        with self.assertRaises(ValueError):
            C.hz("H4")


class Instruments(unittest.TestCase):
    def test_the_registry_has_the_whole_band(self):
        C.load_all()
        self.assertEqual(set(C.REGISTRY), {"oud", "qanun", "santur", "ney", "keyboard", "zurna", "darbuka", "tabl", "riq", "frame_drum",
                                           "claps", "bass", "pad", "fx"})

    def test_every_instrument_plays_something_finite(self):
        C.load_all()
        notes = [{"t": 0.0, "f": 440.0, "dur": .4, "vel": .8, "orn": None, "to": 494.0},
                 {"t": .5, "f": 494.0, "dur": .6, "vel": .8, "orn": "vib", "to": 523.0}]
        for name in sorted(C.REGISTRY):
            with self.subTest(instrument=name):
                inst, rng = C.make(name), np.random.default_rng(3)
                if inst.kind == "pluck": outs = [inst.note(220.0, .3, .8, rng)]
                elif inst.kind == "legato": outs = [inst.phrase(notes, rng)]
                elif inst.kind == "drum": outs = [inst.hit(s, .8, rng) for s in inst.strokes]
                elif inst.kind == "chord": outs = [inst.chord([220.0, 330.0], 1.0, .8, rng)]
                elif inst.kind == "fx": outs = [inst.fx(k, 1.0, .8, rng) for k in ("riser", "impact", "crash", "downer")]
                else: self.fail(f"{name}: unknown kind {inst.kind}")
                for x in outs:
                    self.assertTrue(np.all(np.isfinite(x)))
                    self.assertGreater(float(np.abs(x).max()), 1e-3)
                    self.assertLess(float(np.abs(x).max()), 8.0)

    def test_the_same_seed_gives_the_same_sound(self):
        for name in ("oud", "darbuka", "tabl", "ney"):
            with self.subTest(instrument=name):
                inst = C.make(name)
                notes = [{"t": 0.0, "f": 440.0, "dur": .4, "vel": .8, "orn": None, "to": 494.0}]
                play = (lambda r: inst.hit(inst.strokes[0], .8, r)) if inst.kind == "drum" else \
                       (lambda r: inst.phrase(notes, r)) if inst.kind == "legato" else (lambda r: inst.note(330.0, .3, .8, r))
                self.assertTrue(np.array_equal(play(np.random.default_rng(5)), play(np.random.default_rng(5))))

    def test_parameters_are_checked(self):
        with self.assertRaises(ValueError) as e:
            C.make("oud", ring_time=2)
        self.assertIn("unknown parameters", str(e.exception))
        with self.assertRaises(ValueError) as e:
            C.make("theremin")
        self.assertIn("no instrument 'theremin'", str(e.exception))

    def test_a_parameter_changes_the_sound(self):
        a = C.make("oud").note(220.0, .3, .8, np.random.default_rng(1))
        b = C.make("oud", ring=.3).note(220.0, .3, .8, np.random.default_rng(1))
        self.assertGreater(len(a), len(b))                                       # a shorter ring: a shorter tail


class Effects(unittest.TestCase):
    def test_master_reaches_the_target_under_the_ceiling(self):
        rng = np.random.default_rng(2)
        t = np.arange(A.SR * 4) / A.SR
        x = np.stack([np.sin(2 * np.pi * 196 * t), np.sin(2 * np.pi * 247 * t)], 1) * .12
        for k in range(8):                                                       # sharp hits well above the body: they need limiting
            i = int((.3 + k * .45) * A.SR)
            x[i:i + 200] += rng.standard_normal((200, 2)) * 1.2 * np.exp(-np.arange(200) / 40)[:, None]
        y, m = FX.master(x, A.SR, -14.0, -2.0)
        self.assertAlmostEqual(m["lufs"], -14.0, delta=.1)
        self.assertLessEqual(FX.true_peak(y, A.SR), -2.0 + .01)
        self.assertGreater(m["limited_ms"], 0)                                   # the limiter did work
        self.assertTrue(np.all(np.isfinite(y)))

    def test_master_leaves_a_quiet_signal_to_a_gain(self):
        t = np.arange(A.SR * 3) / A.SR
        x = np.stack([np.sin(2 * np.pi * 220 * t)] * 2, 1) * .01
        y, m = FX.master(x, A.SR, -14.0, -2.0)
        self.assertAlmostEqual(m["lufs"], -14.0, delta=.1)
        self.assertEqual(m["limited_ms"], 0.0)                                   # a sine at -14 LUFS peaks near -11 dBFS: nothing to limit
        g = float((y * x).sum() / (x * x).sum())
        self.assertTrue(np.allclose(y, x * g, rtol=0, atol=1e-9))                # the same gain on every sample, ends included

    def test_the_old_import_path_still_works(self):
        from storyboard import beats
        self.assertIs(beats.master, FX.master)
        self.assertIs(beats.lufs, FX.lufs)
        self.assertIs(beats.true_peak, FX.true_peak)

    def test_reverb_has_a_stereo_tail_and_no_bass(self):
        x = np.zeros((A.SR * 3, 2))
        x[1000] = 1.0
        w = FX.reverb(x, rt60=1.0, predelay=.01, damp=.5)
        self.assertEqual(w.shape, x.shape)
        first, last = (w[int(a * A.SR):int(b * A.SR)] for a, b in ((.1, .6), (1.6, 2.1)))
        self.assertGreater(float((first ** 2).sum()), 20 * float((last ** 2).sum()))      # it decays
        self.assertGreater(float((last ** 2).sum()), 0)                                    # and it is a tail, not a click
        self.assertGreater(float(np.abs(w[:, 0] - w[:, 1]).max()), 0)                      # the two sides differ
        low = FX.eq(w, high_cut=90)
        self.assertLess(float((low ** 2).sum()), .05 * float((w ** 2).sum()))              # the low end is cut: the bass stays dry

    def test_delay_echoes_on_the_beat(self):
        x = np.zeros((A.SR * 2, 2))
        x[100] = 1.0
        d = FX.delay(x, .5, feedback=.5, repeats=3)
        e = np.abs(d).sum(1)
        for k in (1, 2, 3):
            self.assertGreater(float(e[100 + int(k * .5 * A.SR) - 50:100 + int(k * .5 * A.SR) + 50].max()), 0)
        self.assertEqual(float(e[:100 + int(.5 * A.SR) - 100].max()), 0.0)

    def test_duck_dips_by_its_depth_and_comes_back(self):
        env = FX.duck(A.SR * 2, [.5], depth_db=6.0)
        self.assertAlmostEqual(float(env.min()), 10 ** (-6 / 20), places=3)
        self.assertEqual(float(env[:int(.45 * A.SR)].max()), 1.0)
        self.assertAlmostEqual(float(env[-1]), 1.0, places=3)

    def test_width_and_the_filter_sweep(self):
        x = np.random.default_rng(1).standard_normal((A.SR, 2))
        self.assertTrue(np.allclose(FX.width(x, 0)[:, 0], FX.width(x, 0)[:, 1]))
        self.assertTrue(np.allclose(FX.width(x, 1.0), x))
        n = np.random.default_rng(1).standard_normal(A.SR * 2)
        y = FX.sweep(n, 0, 2.0, 300, 9000)
        hi = lambda a, b: float(np.abs(FX.eq(y[int(a * A.SR):int(b * A.SR)], low_cut=5000)).mean())
        self.assertGreater(hi(1.6, 1.9), 5 * hi(.1, .4))                          # the filter opens: the top comes in late


class PackData(unittest.TestCase):
    def test_each_pack_is_complete(self):
        for name in PACKS:
            with self.subTest(pack=name):
                P = A.load_pack(name)
                self.assertEqual(P["name"], name)
                per, tpb = A.METERS[P["meter"]]
                names = {c["bass"][0] for c in P["chords"]}
                self.assertTrue(2 <= len(names) <= 4, "two to four chords")
                self.assertIn(P["tonic"], P["chords"])
                for c in P["chords"]:
                    self.assertEqual(set(c), {"bass", "pad", "arp"})
                for layer, (inst, params) in P["instruments"].items():
                    C.make(inst, **params)                                        # every instrument exists and takes its parameters
                for layer, pats in P["drums"].items():
                    for pat, s in pats.items():
                        if pat != "fill":
                            self.assertEqual(len(s), per * tpb, f"{layer}.{pat}: one letter a tick")
                for layer in P["mix"]:
                    self.assertIn(layer, P["instruments"])
                for sec in A.SECTIONS:
                    self.assertIn(sec, P["sections"])

    def test_tempo_and_meter_of_the_three_packs(self):
        self.assertEqual([(A.load_pack(p)["bpm"], A.load_pack(p)["meter"]) for p in PACKS], [(100, "4/4"), (120, "4/4"), (72, "6/8")])

    def test_unknown_pack(self):
        with self.assertRaises(ValueError) as e:
            A.load_pack("jazz")
        self.assertIn("no music pack 'jazz'", str(e.exception))

    def test_lines_are_phrases_with_rests_long_notes_and_ornaments(self):
        for name in PACKS:
            with self.subTest(pack=name):
                P = A.load_pack(name)
                per, tpb = A.METERS[P["meter"]]
                tpbar = per * tpb
                phrases = [ph for by_sec in P["lines"].values() for phs in by_sec.values() for ph in phs]
                self.assertGreaterEqual(len(phrases), 6)
                longest = max(ln for ph in phrases for _, _, ln, *_ in ph["notes"])
                self.assertGreaterEqual(longest, tpb, "a note a beat long or more")
                self.assertTrue(any(len(n) > 3 for ph in phrases for n in ph["notes"]), "ornaments")
                rests = 0
                for ph in phrases:
                    ns = sorted(ph["notes"])
                    gaps = [b[0] - (a[0] + a[2]) for a, b in zip(ns, ns[1:])]
                    rests += (ns[0][0] > 0) + sum(g > 0 for g in gaps) + (ns[-1][0] + ns[-1][2] < ph["bars"] * tpbar)
                self.assertGreater(rests, 0, "a phrase breathes")
                self.assertGreater(len({n[1] for ph in phrases for n in ph["notes"]}), 5, "more than a few pitches")

    def test_the_packs_do_not_share_a_lead(self):
        leads = {p: set(A.load_pack(p)["lines"]) | set(A.load_pack(p).get("arps", {})) for p in PACKS}
        self.assertEqual(leads["home"] & leads["grill"], set())
        self.assertIn("keyboard", leads["grill"])
        self.assertIn("santur", leads["sweets"])
        self.assertIn("oud", leads["home"])


class PlanAndHarmony(unittest.TestCase):
    starts = [0.0, 3.0, 6.0, 10.0, 15.0]
    blocks = ["hook", "closeup", "split", "overview", "end_card"]

    def plan(self, pack="grill", **kw):
        P = A.load_pack(pack)
        beat = 60 / P["bpm"]
        return P, A.plan(P, 17.0, beat, P.get("start", 0.0), self.starts, self.blocks, 15.0, 16.2, **kw)

    def test_the_drop_lands_on_the_showpiece(self):
        _, pl = self.plan()
        self.assertEqual((pl["drop_scene"], pl["drop"]), (2, 6.0))                # the first split / list / price / punch / spotlight
        names = [s["name"] for s in pl["sections"]]
        self.assertEqual(names, ["intro", "main", "build", "drop", "ending"])
        self.assertEqual([(s["t0"], s["t1"]) for s in pl["sections"]][-2:], [(6.0, 15.0), (15.0, 17.0)])
        for a, b in zip(pl["sections"], pl["sections"][1:]):
            self.assertEqual(a["t1"], b["t0"])                                    # the sections follow each other
        self.assertEqual(pl["sections"][0]["t0"], 0.0)
        self.assertEqual(pl["sections"][-1]["t1"], 17.0)
        self.assertEqual(pl["end"], 15.0)

    def test_the_storyboards_drop_scene_wins(self):
        _, pl = self.plan(drop_scene=3)
        self.assertEqual((pl["drop_scene"], pl["drop"]), (3, 10.0))
        P = A.load_pack("grill")
        pl = A.plan(P, 12.0, .5, 0.0, [0.0, 3.0, 8.0, 12.0 - 2.6], ["hook", "closeup", "closeup", "end_card"], 9.4, 10.5)
        self.assertEqual(pl["drop_scene"], 1)                                     # no showpiece: the cut after the hook

    def test_the_build_is_the_bar_or_two_before_the_drop(self):
        for pack in PACKS:
            with self.subTest(pack=pack):
                P, pl = self.plan(pack)
                b = next(s for s in pl["sections"] if s["name"] == "build")
                self.assertAlmostEqual(b["t1"] - b["t0"], 2 * pl["bar"] if pl["bar"] < 1.8 else pl["bar"], places=3)       # two short bars, else one
                self.assertEqual(b["t1"], pl["drop"])

    def test_chords_walk_the_pack_from_the_drop_and_resolve_on_the_button(self):
        for pack in PACKS:
            with self.subTest(pack=pack):
                P, pl = self.plan(pack)
                B = A.Band(P, pl, 1)
                prog = P["chords"]
                self.assertGreaterEqual(pl["end"] - pl["drop"], 3 * pl["bar"])
                for k in range(3):
                    self.assertIs(B.chord(pl["drop"] + (k + .5) * pl["bar"]), prog[k % len(prog)])     # one chord a bar, the drop on the first
                b = next(s for s in pl["sections"] if s["name"] == "build")
                self.assertIs(B.chord(b["t0"] + .1), prog[-1])                    # the build sits on the dominant
                self.assertIs(B.chord(pl["end"] + .1), prog[-1])                  # so does the ending until the button
                self.assertIs(B.chord(pl["button"] + .1), P["tonic"])             # and the button resolves to the tonic
                self.assertIs(B.chord(.1), P["tonic"])                            # the intro sits on the tonic


class Groove(unittest.TestCase):
    """The drums and the bass on a long video (dish2-long, home and grill)."""

    @classmethod
    def setUpClass(cls):
        cls.setups = {}
        for pack in ("home", "grill"):
            pl = tl_of(ex("dish2-long.json"), {"pack": pack})["music"]
            band = copy.deepcopy(A.load_pack(pack))
            band["ghosts"] = {}                                                   # without the random ghost notes: the pattern alone
            B = A.Band(band, pl, 4)
            B.drums()
            B.pattern_notes(band["bass"], "bass", lambda c: c["bass"])
            cls.setups[pack] = (band, pl, B)

    def ticks_by_bar(self, B, layer):
        out = {}
        for kind, lay, t, st, _, v in B.events:
            if kind == "drum" and lay == layer and t < B.button - 1e-6:
                k = round((t - B.anchor) / B.tick)
                out.setdefault(k // B.tpbar, set()).add(k % B.tpbar)
        return out

    def test_a_fill_on_every_fourth_bar(self):
        for pack, layer in (("home", "darbuka"), ("grill", "tabl")):
            with self.subTest(pack=pack):
                band, pl, B = self.setups[pack]
                sp = band["sections"]["drop"]["drums"][layer]
                pat = band["drums"][layer][sp if isinstance(sp, str) else sp[0]]
                plain = {i for i, c in enumerate(pat) if c != "."}
                fill = band["drums"][layer]["fill"]
                filled = plain | set(range(B.tpbar - len(fill), B.tpbar))
                ticks = self.ticks_by_bar(B, layer)
                last = int((pl["end"] - pl["anchor"]) // pl["bar"]) - 1               # the last whole bar of the drop
                self.assertGreaterEqual(last, 4)
                for b in range(0, last + 1):
                    self.assertEqual(ticks[b], filled if (b + 1) % 4 == 0 else plain, f"bar {b} of the drop")
                self.assertNotEqual(filled, plain)

    def test_accents_fall_on_the_downbeat(self):
        band, pl, B = self.setups["grill"]
        down, weak = [], []
        for kind, lay, t, st, _, v in B.events:
            if kind == "drum" and lay == "tabl" and pl["drop"] <= t < pl["end"] - pl["bar"]:
                k = round((t - B.anchor) / B.tick) % B.tpbar
                if k == 0: down.append(v)
                elif k % B.tpb: weak.append(v)
        self.assertGreater(len(down), 3)
        self.assertGreater(np.mean(down), 1.15 * np.mean(weak))

    def test_ghost_notes_fill_some_of_the_rests(self):
        band = A.load_pack("home")
        _, pl, _ = self.setups["home"]
        B = A.Band(band, pl, 4)
        B.drums()
        sp = band["sections"]["drop"]["drums"]["darbuka"]
        plain = sum(c != "." for c in band["drums"]["darbuka"][sp if isinstance(sp, str) else sp[0]])
        ticks = self.ticks_by_bar(B, "darbuka")
        extra = [len(ticks[b]) - plain for b in range(0, 3)]                       # three plain bars of the drop
        self.assertGreater(sum(extra), 0)
        self.assertLess(sum(extra), 3 * (B.tpbar - plain))                        # some, not all

    def test_human_timing_is_within_ten_milliseconds(self):
        for pack in PACKS:
            with self.subTest(pack=pack):
                band, pl, B = (self.setups[pack] if pack in self.setups else (A.load_pack(pack), None, None))
                if B is None:
                    pl = A.clip_plan(band, 12.0)
                    B = A.Band(band, pl, 4)
                d = np.array([B.human(5.0) - 5.0 for _ in range(3000)])
                self.assertLessEqual(float(np.abs(d).max()), .010 + 1e-9)
                self.assertGreater(float(d.std()), .002)                          # it is really off the grid, by a few milliseconds
                v = np.array([B.vel(.8) for _ in range(3000)])
                self.assertGreater(float(v.std()), .02)

    def test_the_bass_walks_the_chords(self):
        for pack in ("home", "grill"):
            with self.subTest(pack=pack):
                band, pl, B = self.setups[pack]
                bass = [(t, f) for kind, lay, t, f, d, v in B.events if kind == "bass" and pl["drop"] <= t < pl["end"]]
                roots = {}
                for t, f in bass:
                    roots.setdefault(int((t - pl["anchor"]) / pl["bar"] + 1e-6), []).append(f)
                firsts = [roots[b][0] for b in sorted(roots)[:len(band["chords"])]]
                self.assertEqual(len({round(f, 1) for f in firsts}), len({c["bass"][0] for c in band["chords"]}))
                self.assertEqual([round(f, 1) for f in firsts], [round(C.hz(c["bass"][0]), 1) for c in band["chords"]][:len(firsts)])


class Rendered(unittest.TestCase):
    """The three packs' 12 s clips: hook, build, drop, ending."""

    def test_stereo_loudness_and_peak(self):
        for pack in PACKS:
            with self.subTest(pack=pack):
                band, pl, info, y, m = clip(pack)
                self.assertEqual(y.shape, (int(12 * A.SR), 2))
                self.assertTrue(np.all(np.isfinite(y)))
                self.assertAlmostEqual(FX.lufs(y, A.SR), -14.0, delta=.1)
                self.assertLessEqual(FX.true_peak(y, A.SR), -2.0 + .01)
                self.assertLess(float(np.abs(y[-20:]).max()), 1e-3)               # faded out at the end
                side = (y[:, 0] - y[:, 1]) / 2
                mid = (y[:, 0] + y[:, 1]) / 2
                self.assertGreater(float((side ** 2).mean() / (mid ** 2).mean()), 10 ** (-2.4))        # not mono: side above -24 dB
                self.assertLess(float(np.corrcoef(y[:, 0], y[:, 1])[0, 1]), .995)

    def test_the_drop_is_louder_than_the_intro_and_the_build_rises(self):
        for pack in PACKS:
            with self.subTest(pack=pack):
                band, pl, info, y, m = clip(pack)
                sec = {s["name"]: s for s in pl["sections"]}
                lv = lambda a, b: FX.lufs(y[int(a * A.SR):int(b * A.SR)], A.SR)
                intro = lv(sec["intro"]["t0"] + .2, sec["intro"]["t1"])
                drop = lv(sec["drop"]["t0"] + .2, sec["drop"]["t1"])
                self.assertGreater(drop - intro, 3.0)
                b = sec["build"]
                mid = (b["t0"] + b["t1"]) / 2
                self.assertGreater(lv(mid - .2, b["t1"] + .2), lv(b["t0"] - .2, mid + .2) + .5)

    def test_the_melody_carries_a_good_share_of_the_music(self):
        for pack in PACKS:
            with self.subTest(pack=pack):
                info = clip(pack)[2]
                self.assertTrue(.3 <= info["melody_share"] <= .8, info["melody_share"])
                self.assertGreater(len(info["lines"]), 8)
                for layer in ("bass",):
                    self.assertGreater(info["per_layer"][layer], 6)

    def test_the_packs_sound_clearly_different(self):
        spec = {p: spectrum(clip(p)[3].mean(1)) for p in PACKS}
        for i, a in enumerate(PACKS):
            for b in PACKS[i + 1:]:
                sa, sb = np.array(spec[a][0]), np.array(spec[b][0])
                dist = float(np.mean(np.abs(10 * np.log10(sa + 1e-9) - 10 * np.log10(sb + 1e-9))))
                self.assertGreater(dist, 3.0, f"{a} / {b}: the band levels differ by {dist:.1f} dB")

    def test_the_same_seed_is_the_same_music(self):
        band = A.load_pack("grill")
        pl = A.clip_plan(band, 8.0)
        a, _ = A.render(band, pl, 7)
        b, _ = A.render(band, pl, 7)
        c, _ = A.render(band, pl, 8)
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, c))                                    # another seed: other human timing

    def test_the_low_end_is_kept_for_small_speakers(self):
        # a phone plays little below 100 Hz: the grill's sub-bass and tabl must not be nearly all of its power
        sub = spectrum(clip("grill")[3].mean(1))[0][0]
        self.assertLess(sub, .5)


class Timeline(unittest.TestCase):
    def test_the_drop_follows_the_showpiece_and_the_storyboards_choice(self):
        tl = tl_of(ex("dish2-packs.json"), {"pack": "home"})
        sp = next(s for s in tl["scenes"] if s["block"] == "spotlight")
        self.assertEqual(tl["music"]["drop"], sp["start"])
        self.assertEqual(tl["music"]["pack"], "home")
        self.assertEqual(tl["music"]["bpm"], 100)
        sb = copy.deepcopy(ex("dish2-packs.json"))
        sb["drop"] = 1
        tl = tl_of(sb, {"pack": "home"})
        self.assertEqual(tl["music"]["drop"], tl["scenes"][1]["start"])
        self.assertEqual(tl["music"]["button"], tl["end"]["button"][0])
        self.assertEqual(tl["music"]["end"], tl["end"]["t0"])


class Readme(unittest.TestCase):
    """The two examples in sound/README.md (an instrument and a pack) are run as they stand."""

    def blocks(self):
        with open(os.path.join(os.path.dirname(HERE), "storyboard", "sound", "README.md"), encoding="utf-8") as f:
            text = f.read()
        return re.findall(r"```python\n(.*?)```", text, re.S)

    def test_an_instrument_and_a_pack_from_the_readme(self):
        code = self.blocks()
        self.assertEqual(len(code), 2)                                            # the instrument, then the pack (its chords and its dict)
        ns = {}
        try:
            exec(code[0], ns)
            exec(code[1], ns)
            inst = C.make("kalimba", tines=2)
            x = inst.note(440.0, .3, .8, np.random.default_rng(1))
            self.assertTrue(np.all(np.isfinite(x)) and float(np.abs(x).max()) > 0)
            P = ns["PACK"]
            for k in ("name", "bpm", "meter", "scale", "instruments", "chords", "tonic", "sections", "mix", "space", "master"):
                self.assertIn(k, P)
            pl = A.clip_plan(P, 10.0)
            out, info = A.render(P, pl, 1)
            self.assertEqual(out.shape, (int(10 * A.SR), 2))
            self.assertTrue(np.all(np.isfinite(out)))
            self.assertAlmostEqual(FX.lufs(out, A.SR), A.LEVEL, delta=.3)
            self.assertGreater(info["per_layer"]["kal"], 4)
            self.assertGreater(info["per_layer"]["kick"], 10)
        finally:
            C.REGISTRY.pop("kalimba", None)


if __name__ == "__main__":
    unittest.main()
