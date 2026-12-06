# Unit tests of the storyboard engine (no client photo needed: a stand-in photo or a drawn one).
#   cd render-service/python && <venv python> -m unittest discover -s tests -v
import copy
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from storyboard.timeline import StoryboardError, load_style, resolve, shop_from_profile, split_address  # noqa: E402

from PIL import Image, ImageDraw  # noqa: E402

EX = os.path.join(os.path.dirname(HERE), "examples")


def ex(name):
    with open(os.path.join(EX, name), encoding="utf-8") as f:
        return json.load(f)


class FakePhoto:
    """What resolve() reads of the fitted dish photo: 1375x1376 extended by 534 rows on top to 1375x2444."""
    source_size = (1375, 1376)
    pw, ph, oy = 1375, 2444, 534
    base = 1080 / 1375

    def to_fitted(self, x, y): return x, y + self.oy


SHOP = {"name": "بيت الريف", "phone": "07700000000", "address": ["شارع الأمثلة، البصرة"], "logo": None}
STYLE = load_style("food")
ANALYSIS = ex("dish2.analysis.json")


def problems(sb):
    try:
        resolve(sb, ANALYSIS, STYLE, FakePhoto(), SHOP)
    except StoryboardError as e:
        return " | ".join(e.problems)
    return ""


class Profile(unittest.TestCase):
    def test_address_split_at_the_last_dash(self):
        self.assertEqual(split_address("شارع الأمثلة، البصرة - شارع الأمثلة، البصرة - شارع الأمثلة، البصرة"), ["شارع الأمثلة، البصرة - شارع الأمثلة، البصرة", "شارع الأمثلة، البصرة"])
        self.assertEqual(split_address("البصرة - العشار"), ["البصرة", "العشار"])
        self.assertEqual(split_address("العشار قرب الساعة"), ["العشار قرب الساعة"])
        self.assertEqual(split_address("البصرة-العشار"), ["البصرة-العشار"])
        self.assertEqual(split_address(None), [])
        self.assertEqual(split_address("  "), [])

    def test_shop_from_profile(self):
        with tempfile.TemporaryDirectory() as d:
            p = {"name": "مطعم", "contact": {"phone": None, "whatsapp": "0770 111 2222", "address": "البصرة - الجزائر"}, "logo": {"file": "logo.png"}}
            s = shop_from_profile(p, d)
            self.assertEqual((s["phone"], s["address"], s["logo"]), ("0770 111 2222", ["البصرة", "الجزائر"], None))
            Image.new("RGBA", (40, 20), (200, 150, 50, 255)).save(os.path.join(d, "logo.png"))
            self.assertTrue(shop_from_profile(p, d)["logo"].endswith("logo.png"))
            self.assertIsNone(shop_from_profile({**p, "logo": None}, d)["logo"])


class ReferenceTimeline(unittest.TestCase):
    """dish2-reference.json must resolve to exactly the times hardcoded in render_dish2.py and audio_dish2.py."""

    @classmethod
    def setUpClass(cls):
        cls.tl = resolve(ex("dish2-reference.json"), ANALYSIS, STYLE, FakePhoto(), SHOP)

    def test_camera_is_the_reference_path(self):
        CAM = [(0.0, 1.55, 690, 1130), (3.6, 1.75, 720, 1120), (4.95, 1.75, 720, 1120), (5.65, 1.75, 900, 965),
               (6.75, 1.8, 900, 965), (8.35, 1.0, 687.5, 1222), (12.6, 1.07, 687.5, 1222)]
        self.assertEqual([tuple(k) for k in self.tl["camera"]], CAM)

    def test_callout_windows(self):
        got = [(c["label"], c["t0"], c["t1"], tuple(c["point"])) for c in self.tl["callouts"]]
        self.assertEqual(got, [("دجاج محمّر", 3.7, 5.15, (770, 1144)), ("لحم", 5.95, 6.8, (900, 954)),
                               ("دجاج محمّر", 8.5, 11.75, (770, 1144)), ("لحم", 8.7, 11.75, (900, 954)),
                               ("تمن بالشعرية", 8.9, 11.75, (520, 1544)), ("زبيب", 9.1, 11.75, (970, 1514))])

    def test_text_and_end_card_times(self):
        tl = self.tl
        self.assertEqual((tl["length"], tl["frames"]), (18.0, 540))
        self.assertEqual(tl["hook"]["pops"], [.3, .7, 1.1])
        self.assertEqual((tl["hook"]["sub_t"], tl["hook"]["exit"], tl["hook"]["gate"]), ([1.5, 2.05], [2.6, 3.0], 3.2))
        self.assertEqual((tl["title"]["t0"], tl["title"]["t1"], tl["title"]["out"], tl["title"]["gate"]), (3.05, 3.6, [11.6, 11.9], [3.0, 12.0]))
        self.assertEqual((tl["watermark"]["t0"], tl["watermark"]["t1"]), (3.2, 3.7))
        self.assertEqual((tl["steam"]["t0"], tl["steam"]["t1"], tl["steam"]["point"]), (.3, 1.0, [700, 1094]))
        e = tl["end"]
        self.assertEqual((e["t0"], e["show"], e["house"]), (11.8, 12.4, 12.45))
        self.assertEqual([e[k] for k in ("house_steam", "name", "sheen", "divider", "summary", "phone", "loc1", "loc2", "button", "pulse")],
                         [[13.0, 13.5], [12.85, 13.4], [13.75, 14.35], [13.3, 13.7], [13.45, 13.95], [14.0, 14.45],
                          [14.45, 14.95], [14.65, 15.15], [15.15, 15.65], [15.7, 16.0]])

    def test_sound_events_are_audio_dish2s(self):
        ref = [(.3, "pop"), (.7, "pop"), (1.1, "pop"), (1.45, "whoosh"), (2.55, "whoosh"), (3.05, "pop"), (3.7, "pop"),
               (5.0, "whoosh"), (5.95, "pop"), (6.75, "whoosh"), (8.5, "pop"), (8.7, "pop"), (8.9, "pop"), (9.1, "pop"),
               (11.8, "whoosh"), (12.85, "bell"), (13.75, "bell"), (14.0, "pop"), (14.45, "pop"), (15.15, "pop")]
        self.assertEqual([(e["t"], e["sound"]) for e in self.tl["sfx"]], ref)
        pops = [e["f0"] for e in self.tl["sfx"] if 8.4 < e["t"] < 9.2]
        self.assertEqual(pops, [850, 910, 970, 1030])
        whooshes = [(e["len"], e["gain"], e.get("up", True)) for e in self.tl["sfx"] if e["sound"] == "whoosh"]
        self.assertEqual(whooshes, [(.4, .3, True), (.6, .45, True), (.6, .35, True), (.9, .45, True), (.8, .4, False)])

    def test_music_plan(self):
        m = self.tl["music"]
        self.assertEqual((m["eighth"], m["drums"], m["ghost_after"], m["melody"], m["ending"], m["button"]),
                         (.3, [.25, 16.9], 3.0, [2.65, 11.7], 12.85, 15.15))


def minimal(**over):
    sb = {"version": 1, "style": "food", "scenes": [
        {"block": "hook", "dur": 3.0, "words": ["غدانا", "اليوم"]},
        {"block": "closeup", "dur": 3.0, "focus": "chicken", "callout": True},
        {"block": "overview", "dur": 5.0, "callouts": ["chicken", "meat"]},
        {"block": "end_card", "dur": 6.0, "cta": "اطلب هسه"}]}
    sb.update(over)
    return sb


class Limits(unittest.TestCase):
    def test_minimal_storyboard_fills_the_defaults(self):
        tl = resolve(minimal(), ANALYSIS, STYLE, FakePhoto(), SHOP)
        self.assertEqual(tl["length"], 17.0)
        self.assertTrue(tl["safe_zone"])
        self.assertEqual([c["t0"] for c in tl["callouts"]], [3.9, 7.75, 7.95])   # arrive .6 + .3; pull 1.6 + .15, then .2 apart
        kinds = [e["why"].split(" ")[1] for e in tl["sfx"] if e["sound"] == "whoosh" and e["why"].startswith("camera")]
        self.assertEqual(kinds, ["pulls"])                                        # closeup -> overview pulls back

    def test_rules(self):
        cases = [
            (minimal(scenes=minimal()["scenes"][1:]), "first scene, and only the first, is the hook"),
            (minimal(scenes=minimal()["scenes"][:-1]), "last scene, and only the last, is the end card"),
            (minimal(scenes=[minimal()["scenes"][0]] + [{"block": "overview", "dur": 8, "callouts": ["chicken"]}] * 4 + [minimal()["scenes"][-1]]), "total length 41.0 s"),
            (minimal(scenes=[minimal()["scenes"][0]] + [{"block": "closeup", "dur": 2, "focus": "meat"}] * 7 + [minimal()["scenes"][-1]]), "scenes: 9, allowed 3-8"),
            (minimal(fps=60), "fps: 24, 25 or 30"),
            (minimal(colour="red"), 'unknown field "colour"'),
        ]
        for sb, want in cases:
            with self.subTest(want=want):
                self.assertIn(want, problems(sb))

    def test_scene_rules(self):
        def with_scene(i, **kw):
            sb = minimal()
            sb["scenes"][i] = {**sb["scenes"][i], **kw}
            return sb
        cases = [
            (with_scene(1, dur=9), "closeup lasts 1.2-8 s"),
            (with_scene(1, zoom=2.5), "zoom: 1.0-1.80"),
            (with_scene(1, focus="fish"), 'no item "fish"'),
            (with_scene(2, callouts=["chicken", "meat", "rice", "raisins", "chicken"]), "callouts: 5, at most 4"),
            (with_scene(0, words=["هذا", "كلش", "طويل", "جدا"]), "words: 1-3 words"),
            (with_scene(0, words=["صينيةصينيةصينية"]), "at most 10"),
            (with_scene(3, cta=None), "end_card.cta: missing"),
            (with_scene(1, camera=[{"at": 9, "focus": "meat"}]), "camera[0].at"),
            (with_scene(1, callouts=[{"item": "meat", "at": 2, "until": 1}]), "0 <= at < until"),
        ]
        for sb, want in cases:
            with self.subTest(want=want):
                self.assertIn(want, problems(sb))

    def test_zoom_cap_follows_the_photo_resolution(self):
        small = FakePhoto(); small.base = 1080 / 896            # a 896 px wide photo: 1.45 / 1.205 = 1.2x at most
        sb = minimal()
        with self.assertRaises(StoryboardError) as e:
            resolve(sb, ANALYSIS, STYLE, small, SHOP)
        self.assertIn("1.0-1.20", " ".join(e.exception.problems))

    def test_music_follows_the_length(self):
        sb = minimal()
        sb["scenes"][2]["dur"] = 8.0
        sb["scenes"].insert(2, {"block": "closeup", "dur": 5.0, "focus": "meat", "callout": True})
        tl = resolve(sb, ANALYSIS, STYLE, FakePhoto(), SHOP)
        self.assertEqual(tl["length"], 25.0)
        self.assertEqual(tl["music"]["drums"], [.25, 23.9])
        self.assertEqual(tl["music"]["melody"], [2.65, 18.9])
        self.assertEqual(tl["music"]["button"], tl["end"]["button"][0])


def drawn_photo(path):
    """A stand-in dish: a 1375x1376 photo with a plain band above and below a round tray."""
    im = Image.new("RGB", (1375, 1376), (92, 60, 38))
    d = ImageDraw.Draw(im)
    d.ellipse((230, 170, 1230, 1140), fill=(200, 200, 205))
    d.ellipse((280, 220, 1180, 1090), fill=(214, 168, 96))
    im.save(path)


class Frames(unittest.TestCase):
    """The renderer itself, on a drawn photo: label placement, the safe zone, the logo, the audio length."""

    @classmethod
    def setUpClass(cls):
        from storyboard.video import build
        cls.tmp = tempfile.TemporaryDirectory()
        cls.photo = os.path.join(cls.tmp.name, "dish.jpg")
        drawn_photo(cls.photo)
        logo = os.path.join(cls.tmp.name, "logo.png")
        im = Image.new("RGBA", (300, 160), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((10, 10, 290, 150), outline=(240, 190, 80, 255), width=14)
        im.save(logo)
        cls.build = staticmethod(build)
        cls.shop_logo = {**SHOP, "logo": logo}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def job(self, sb, shop=SHOP):
        return {"storyboard": sb, "analysis": ANALYSIS, "photo": self.photo, "shop": shop}

    def test_second_storyboard_stays_inside_the_safe_zone(self):
        R = self.build(self.job(ex("dish2-overview.json"), self.shop_logo))
        self.assertTrue(all(c["placed"] == "auto" for c in R.tl["callouts"]))
        boxes, bad = R.probe(step=0.25)
        self.assertGreater(len(boxes), 50)
        self.assertEqual(bad, [])
        self.assertIn("logo", {b["what"] for b in boxes})

    def test_reference_layout_is_outside_the_safe_zone_where_the_reference_was(self):
        R = self.build(self.job(ex("dish2-reference.json")))
        _, bad = R.probe(step=0.25)
        self.assertTrue({"watermark", "button", "location"} <= {b["what"] for b in bad})

    def test_end_card_frame_with_a_logo(self):
        from storyboard.video import Canvas
        R = self.build(self.job(ex("dish2-overview.json"), self.shop_logo))
        f = Canvas().frame(R, R.tl["end"]["button"][1] + .5)
        ly = STYLE["layouts"]["safe"]["end_card"]["house"][0]
        px = f[ly - 110:ly + 110, 540 - 200:540 + 200, :3].reshape(-1, 3)
        gold = ((abs(px[:, 0].astype(int) - 240) < 30) & (abs(px[:, 1].astype(int) - 190) < 30)).mean()
        self.assertGreater(gold, .05)                                             # the logo's ring is drawn there

    def test_audio_follows_the_length(self):
        from storyboard.audio import SR, soundtrack
        R = self.build(self.job(minimal()))
        mix = soundtrack(R.tl, R.st)
        self.assertEqual(len(mix), int(SR * 17.0))
        self.assertAlmostEqual(float(abs(mix).max()), .89, places=6)


if __name__ == "__main__":
    unittest.main()
