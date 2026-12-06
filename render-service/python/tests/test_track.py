# Unit tests of track mode: the beat tracker on test tracks with a known answer (track_synth.py), track.json, the
# video planned on a track (beats, start, loop, ending, fade), the effects over it and its soundtrack.
#   cd render-service/python && <venv python> -m unittest tests.test_track -v
import copy
import json
import math
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from storyboard import beats as BT, track as T  # noqa: E402
from storyboard.audio import Mix, soundtrack, write_wav  # noqa: E402
from storyboard.timeline import StoryboardError, load_style, music_plan, resolve  # noqa: E402

import track_synth as TS  # noqa: E402
from test_storyboard import ANALYSIS, SHOP, FakePhoto, ex  # noqa: E402

MUSIC = os.path.join(os.path.dirname(HERE), "..", "music")
GRILL = {"pack": "grill", "endCard": "phone"}


def pack_clip(pack, path, seconds=12.0):
    """The pack's music alone, as render_storyboard.py music makes it (before the service's loudness pass)."""
    st = load_style("food", {"pack": pack})
    M = st["music"]
    bar = len(M["pattern"]) * 60 / M["bpm"] / M.get("steps_per_beat", 2)
    tl = {"length": seconds, "seed": 4, "sfx": [], "hook": {"exit": [bar, bar]},
          "end": {"t0": seconds - 2.6, "name": [seconds - 2.4], "button": [seconds - 1.5]}}
    tl["music"] = music_plan(tl, st)
    write_wav(soundtrack(tl, st), path)


def grill_track(d):
    """The committed synth-grill-12s track.json over the same music made again here (44.1 kHz, before the service's
    loudness pass, so without its sha256)."""
    pack_clip("grill", os.path.join(d, "grill.wav"))
    with open(os.path.join(MUSIC, "grill", "synth-grill-12s", "track.json"), encoding="utf-8") as f: tr = json.load(f)
    tr.pop("sha256")
    p = os.path.join(d, "track.json")
    with open(p, "w", encoding="utf-8") as f: json.dump(tr, f)
    return T.load_track(p)


def plain(**over):
    """A track as a dict (no file needed for planning): 120 bpm 4/4 from 0 s, 16 bars."""
    tr = {"id": "t", "file": "t.wav", "length": 32.0, "tempo": 120, "meter": "4/4", "first_beat": 0.0,
          "bar_starts": [2.0 * k for k in range(16)], "drop": 8.0, "loop": [8.0, 16.0], "ending": None, "key": None}
    tr.update(over)
    return tr


class Loudness(unittest.TestCase):
    def test_a_sine_reads_its_level(self):
        t = np.arange(5 * 44100) / 44100
        x = .1 * np.sin(2 * np.pi * 997 * t)
        self.assertAlmostEqual(BT.lufs(np.stack([x, x], 1), 44100), -20.0, delta=.1)    # stereo, both channels
        self.assertAlmostEqual(BT.lufs(x, 44100), -23.0, delta=.1)                      # one channel


class Tracker(unittest.TestCase):
    """The proof: test tracks with a known tempo, first beat, bars, drop and ending."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.got = []
        for k, c in enumerate(TS.CASES):
            x, truth = TS.make(c)
            p = os.path.join(cls.tmp.name, f"case{k}.wav")
            TS.write(p, x)
            cls.got.append((c, truth, BT.analyze(p)))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_tempo_meter_first_beat_and_bars(self):
        for c, truth, a in self.got:
            with self.subTest(c["name"]):
                self.assertLess(abs(a["tempo"] - truth["tempo"]) / truth["tempo"], .005)
                self.assertEqual(a["meter"], truth["meter"])
                self.assertLess(abs(a["first_beat"] - truth["first_beat"]), .02)
                self.assertLess(abs(a["bar_starts"][0] - truth["first_bar"]), .02)

    def test_drop_and_ending(self):
        for c, truth, a in self.got:
            with self.subTest(c["name"]):
                self.assertIsNotNone(a["drop"])
                self.assertLess(abs(a["drop"] - truth["drop"]), .02)
                if truth["ending"] is None: self.assertIsNone(a["ending"])
                else: self.assertLess(abs(a["ending"]["start"] - truth["ending"]), .02)

    def test_key_note_and_steady_timing(self):
        for c, truth, a in self.got:
            with self.subTest(c["name"]):
                self.assertEqual((a["key"] or {}).get("tonic"), "D")
                self.assertLess(a["timing_spread_ms"], 8)

    def test_the_pack_clips(self):
        """The three packs' own music: drums from "start", the melody and drone from the second bar (the drop), the ending
        from the last bar before the button (10.5 s). Sweets is 6/8 with the doum on both beats and a melody moving on
        every beat, so only the level and the onsets mark its bars; home's and grill's phrases make every other bar
        quieter."""
        truth = {"home": (100, "4/4", .25, 2.65, 9.85), "grill": (120, "4/4", 0.0, 2.0, 10.0), "sweets": (100, "6/8", 0.0, 1.2, 9.6)}
        for pack, (bpm, meter, first, drop, ending) in truth.items():
            with self.subTest(pack):
                p = os.path.join(self.tmp.name, f"{pack}.wav")
                pack_clip(pack, p)
                a = BT.analyze(p)
                self.assertLess(abs(a["tempo"] - bpm) / bpm, .005)
                self.assertEqual(a["meter"], meter)
                self.assertLess(abs(a["first_beat"] - first), .02)
                self.assertLess(abs(a["bar_starts"][0] - first), .02)
                self.assertLess(abs(a["drop"] - drop), .02)
                self.assertLess(abs(a["ending"]["start"] - ending), .02)

    def test_a_draft_is_used_only_once_checked(self):
        d = tempfile.mkdtemp()
        x, truth = TS.make(TS.CASES[0])
        TS.write(os.path.join(d, "song.wav"), x)
        p = os.path.join(d, "track.json")
        tr = T.detect(os.path.join(d, "song.wav"), p)
        self.assertFalse(tr["checked"])
        self.assertEqual(tr["file"], "song.wav")
        with self.assertRaises(StoryboardError) as e: T.load_track(p)
        self.assertIn("not checked yet", e.exception.problems[0])
        pv = T.preview(T.load_track(p, need_checked=False), os.path.join(d, "preview.wav"))
        self.assertEqual(pv["window"], [0.0, 15.0])
        self.assertEqual(pv["clicks"], 25)                                  # 15 s at 100 bpm
        self.assertAlmostEqual(pv["drop_at"], truth["drop"], delta=.02)
        T.mark_checked(p)
        self.assertTrue(T.load_track(p)["checked"])
        with open(os.path.join(d, "song.wav"), "ab") as f: f.write(b"\0\0\0\0")
        with self.assertRaises(StoryboardError) as e: T.load_track(p)
        self.assertIn("sha256 differs", e.exception.problems[0])


class TrackJson(unittest.TestCase):
    def test_bad_fields_are_refused_with_their_reasons(self):
        d = tempfile.mkdtemp()
        open(os.path.join(d, "t.wav"), "wb").close()
        bad = plain(bar_starts=[0.0, 2.0, 4.3], drop=9.0, loop=[8.0, 15.0], ending={"start": 29.0, "hit": 29.3, "end": 31.0},
                    checked=True, colour="red")
        p = os.path.join(d, "track.json")
        with open(p, "w") as f: json.dump(bad, f)
        with self.assertRaises(StoryboardError) as e: T.load_track(p)
        msg = " | ".join(e.exception.problems)
        self.assertIn("track.colour: unknown", msg)
        with open(p, "w") as f: json.dump({k: v for k, v in bad.items() if k != "colour"}, f)
        with self.assertRaises(StoryboardError) as e: T.load_track(p)
        msg = " | ".join(e.exception.problems)
        for want in ("2.0 -> 4.3 s is not one bar", "track.drop", "track.loop", "track.ending"):
            self.assertIn(want, msg)


class Planning(unittest.TestCase):
    def plan(self, tr, starts, length, button, rng=(-.6, 1.2), drop_scene=1):
        E = []
        p = T.plan_music(tr, 60 / tr["tempo"], 1, starts, length, button, list(rng), drop_scene, E)
        return p, E

    def test_beats_halve_or_double_when_the_tempo_is_far_off(self):
        self.assertEqual(T.storyboard_beat(plain(tempo=120), .5), (.5, 1))
        self.assertEqual(T.storyboard_beat(plain(tempo=62), .5)[1], .5)        # 0.97 s beats: half beats of 0.48 s
        self.assertEqual(T.storyboard_beat(plain(tempo=172), .5)[1], 2)        # 0.35 s beats: double, 0.70 s
        self.assertEqual(T.storyboard_beat(plain(tempo=172, meter="3/4"), .5)[1], 1)   # odd bars: never double
        self.assertEqual(T.storyboard_beat(plain(tempo=100, meter="6/8"), .6), (.6, 1))

    def test_the_drop_lands_on_the_cut_after_the_hook(self):
        p, E = self.plan(plain(), [0, 3.0, 6.0, 9.0, 13.0], 18.0, 16.0)
        self.assertEqual(E, [])
        self.assertEqual((p["start"], p["drop_at"]), (5.0, 3.0))
        self.assertEqual(p["segments"], [{"v": 0.0, "t": 5.0, "len": 16.0}])
        self.assertEqual(p["bar_lines"][:3], [1.0, 3.0, 5.0])                  # 5 s into the track: bars at 1, 3, 5 s of video

    def test_a_drop_before_the_hook_ends_starts_on_the_first_bar(self):
        p, E = self.plan(plain(drop=2.0), [0, 3.0, 6.0, 9.0, 13.0], 18.0, 16.0)
        self.assertEqual((p["start"], p["drop_at"]), (0.0, 2.0))

    def test_a_short_track_repeats_its_loop_on_bar_lines(self):
        tr = plain(length=20.0, bar_starts=[2.0 * k for k in range(10)], loop=[8.0, 16.0])
        p, E = self.plan(tr, [0, 3.0, 9.0, 15.0, 21.0], 26.0, 24.0)
        self.assertEqual(E, [])
        segs = p["segments"]
        self.assertEqual([(s["v"], s["t"], s["len"]) for s in segs], [(0.0, 5.0, 11.0), (11.0, 8.0, 8.0), (19.0, 8.0, 5.0)])
        bar_lines = set(p["bar_lines"])
        for s in segs[1:]: self.assertIn(s["v"], bar_lines)                   # every joint on a bar line of the video
        self.assertEqual(p["fade"], [22.0, 24.0])                              # no ending: the last bar fades onto the button

    def test_a_track_too_short_without_a_loop_is_refused(self):
        tr = plain(length=20.0, bar_starts=[2.0 * k for k in range(10)], loop=None)
        p, E = self.plan(tr, [0, 3.0, 9.0, 15.0, 21.0], 26.0, 24.0)
        self.assertIsNone(p)
        self.assertIn("it has 15.0 s of music from where this video starts it (5.00 s) and the video needs 24.0 s", E[0])

    def test_the_ending_hit_lands_on_the_button(self):
        tr = plain(ending={"start": 24.0, "hit": 24.5, "end": 28.0}, loop=None)
        p, E = self.plan(tr, [0, 3.0, 6.0, 9.0, 13.0], 18.0, 15.6)
        self.assertEqual(p["end"], "ending")
        self.assertEqual(p["jump"], 15.0)                                      # a bar line of the video
        self.assertAlmostEqual(p["jump"] + .5, 15.6 + p["card_shift"])         # the hit on the (moved) button
        self.assertEqual(p["segments"][-1], {"v": 15.0, "t": 24.0, "len": 3.0, "ending": True})
        self.assertEqual(p["fade"], [17.7, 18.0])                              # the ending is longer than the video: cut softly

    def test_no_bar_line_near_the_button_falls_back_to_the_fade(self):
        tr = plain(ending={"start": 24.0, "hit": 24.5, "end": 28.0})
        p, E = self.plan(tr, [0, 3.0, 6.0, 9.0, 13.0], 18.0, 14.6, rng=(-.2, .2))
        self.assertEqual((p["end"], p["card_shift"], p["fade"]), ("fade", 0.0, [12.6, 14.6]))


class OnTheGrillMusic(unittest.TestCase):
    """The grill storyboard over the grill pack's own synthesized music as a track: the same cuts, the ending's hit on
    the button, the effects on the track's grid and key, the music under them."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tr = grill_track(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def tl(self, sb, track=True, look=GRILL):
        return resolve(sb, ANALYSIS, load_style("food", look), FakePhoto(), {**SHOP, "look": look}, self.tr if track else None)

    def test_same_cuts_as_the_pack_music_and_the_hit_on_the_button(self):
        sb = ex("dish2-grill-stamp.json")
        a, b = self.tl(sb, track=False), self.tl(sb)
        self.assertEqual([s["start"] for s in a["scenes"]], [s["start"] for s in b["scenes"]])
        m = b["music"]
        self.assertEqual((m["start"], m["drop_at"], m["hook_end"], m["end"], m["jump"], m["card_shift"]), (0.0, 2.0, 3.0, "ending", 12.0, -.45))
        self.assertEqual([(s["v"], s["t"], s["len"]) for s in m["segments"]], [(0.0, 0.0, 6.0), (6.0, 2.0, 4.0), (10.0, 2.0, 2.0), (12.0, 8.0, 4.0)])
        self.assertAlmostEqual(b["end"]["button"][0], a["end"]["button"][0] - .45)
        self.assertAlmostEqual(b["end"]["button"][0], m["jump"] + 2.5)       # the tabl of the track's ending
        btn = [e for e in b["sfx"] if e["why"] == "order button"][0]
        self.assertTrue(btn.get("duck"))

    def test_effects_snap_a_little_and_take_the_key(self):
        b = self.tl(ex("dish2-grill-stamp.json"))
        for e in b["sfx"]:
            if "snapped" in e: self.assertTrue(-.03 - 1e-9 <= e["snapped"] <= .06 + 1e-9)
            if e["sound"] == "bell":                                           # every bell note a D or an A
                for f in e["freqs"]:
                    self.assertLess(min(abs(math.log2(f / (73.42 * r)) - round(math.log2(f / (73.42 * r)))) for r in (1, 1.5)), 1e-3)
        name = [e for e in b["sfx"] if e["why"] == "shop name reveal"][0]
        self.assertEqual((name["freqs"], name["tuned"]), ([293.68, 440.52, 587.36], "D"))
        tr = dict(self.tr, key=None)
        sb = ex("dish2-grill-stamp.json")
        c = resolve(sb, ANALYSIS, load_style("food", GRILL), FakePhoto(), {**SHOP, "look": GRILL}, tr)
        name = [e for e in c["sfx"] if e["why"] == "shop name reveal"][0]
        self.assertEqual((name["sound"], name["was"]), ("shimmer", "bell"))

    def test_scenes_count_in_the_tracks_beats(self):
        slow = dict(self.tr, tempo=62, bar_starts=[0.0, 3.871, 7.742, 11.613], first_beat=0.0, drop=3.871, loop=None,
                    ending=None, length=40.0)
        sb = ex("dish2-grill-stamp.json")
        tl = resolve(sb, ANALYSIS, load_style("food", GRILL), FakePhoto(), {**SHOP, "look": GRILL}, slow)
        self.assertAlmostEqual(tl["beat"], 60 / 62 / 2, places=5)              # half beats: near the grill pack's 0.5 s
        self.assertAlmostEqual(tl["length"], 33 * 60 / 62 / 2, places=4)
        sec = copy.deepcopy(sb)
        for s in sec["scenes"]: s["dur"] = round(s.pop("beats") * .5 + .07, 2)
        tl2 = resolve(sec, ANALYSIS, load_style("food", GRILL), FakePhoto(), {**SHOP, "look": GRILL}, slow)
        for s in tl2["scenes"]:
            self.assertAlmostEqual(s["dur"] / tl2["beat"], round(s["dur"] / tl2["beat"]), places=4)   # snapped to whole beats

    def test_drop_scene_and_version_one(self):
        sb = dict(ex("dish2-grill-stamp.json"), drop=2)
        long = dict(self.tr, drop=6.0)
        tl = resolve(sb, ANALYSIS, load_style("food", GRILL), FakePhoto(), {**SHOP, "look": GRILL}, long)
        self.assertEqual((tl["music"]["start"], tl["music"]["drop_at"]), (0.5, 5.5))   # the cut into scenes[2]
        with self.assertRaises(StoryboardError) as e:
            resolve(dict(sb, drop=4), ANALYSIS, load_style("food", GRILL), FakePhoto(), {**SHOP, "look": GRILL}, long)
        self.assertIn("drop: the index of a middle scene, 1-3", e.exception.problems[0])
        with self.assertRaises(StoryboardError) as e:
            resolve(ex("dish2-reference.json"), ANALYSIS, load_style("food"), FakePhoto(), SHOP, self.tr)
        self.assertIn("version-2 storyboards", e.exception.problems[0])

    def test_the_soundtrack_over_the_track(self):
        tl = self.tl(ex("dish2-grill-stamp.json"))
        st = load_style("food", GRILL)
        mix = T.track_soundtrack(tl, st, self.tr)
        self.assertEqual(mix.shape, (int(round(16.5 * 44100)), 2))
        self.assertAlmostEqual(tl["master"]["lufs"], -14, delta=.15)          # the delivery loudness, with headroom
        self.assertLessEqual(BT.true_peak(mix, 44100), -1.99)
        music = T.music_from_plan(BT.decode(self.tr["_audio"], 44100, 2), tl["music"], tl["length"], st["track"])
        self.assertLess(np.max(np.abs(music[int(16.05 * 44100):])), 1e-3)       # the ending is over by 16 s
        rms = lambda t: float(np.sqrt(np.mean(music[int((t - .05) * 44100):int((t + .05) * 44100)] ** 2)))
        for j in (6.0, 10.0, 12.0):                                            # no gap or doubling at the joints
            self.assertTrue(.7 < rms(j) / rms(j - 2.0) < 1.4, j)
        env = T.duck_envelope(len(mix), tl["sfx"], st["track"])
        hit = [e for e in tl["sfx"] if e.get("duck")][0]
        self.assertAlmostEqual(env[int((hit["t"] + .05) * 44100)], 10 ** (-4 / 20), places=3)


if __name__ == "__main__":
    unittest.main()
