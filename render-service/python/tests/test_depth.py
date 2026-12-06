# Tests of the 3D camera moves of storyboard version 8 (storyboard/depth.py, the "layers" and "turn" events of a shot, styles/food/fx.json "depth", director/fx.py's placing of them).
# Generated pictures only (a light table with a plate on it); no real photo, no network. Opt-in per shot: a storyboard without these events is read and drawn exactly as before
# (tests/test_fx.py, snapshots/, the reference reproduction).
#   cd render-service/python && <venv python> -m unittest tests.test_depth
import copy
import math
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401  (first: on Windows it puts FriBiDi on PATH before PIL's font module loads)
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
from storyboard import depth as DP  # noqa: E402
from storyboard import fx as FX  # noqa: E402
from storyboard.photo import Camera, Photo  # noqa: E402
from storyboard.scene import Renderer  # noqa: E402
from storyboard.timeline import StoryboardError, load_style, resolve  # noqa: E402
from storyboard.video import Canvas  # noqa: E402
from studio.director import core as DCORE, engine, fx as FXD  # noqa: E402

from test_director import BARE, DirectorBase  # noqa: E402
from test_multishot import SHOP, analysis_for  # noqa: E402

HOME = {"pack": "home"}
W0, H0 = 1080, 1920


def table_photo(w=W0, h=H0, busy=False, tilt=1.0, seed=1, plate_y=0.52, rx_frac=0.40):
    """A light table (a gentle gradient and a little blurred noise, a lot of it when busy) with a round plate on it (a grey rim and a brown food texture; tilt < 1 squashes it
    like a plate seen at an angle). Returns (PIL RGB photo, PIL "L" mask of the plate's inside: it stops 14 px inside the rim, as the real cut-out does)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    base = 226 - 10 * (yy / h) - 6 * (xx / w)
    noise = np.asarray(Image.fromarray(np.clip(rng.normal(128, 40, (h, w)), 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(3 if busy else 1.5)), np.float32) - 128
    waves = 6 * np.sin(2 * np.pi * xx / 220 + 1.0) + 6 * np.sin(2 * np.pi * yy / 310 + 2.0)               # slow waves: a sideways slide shows in them, and they are no texture (their wavelength is far over the gate's)
    table = base + waves + noise * (4.0 if busy else 0.08)
    img = np.stack([table, table - 2, table - 5], -1)
    cx, cy, rx = w / 2, plate_y * h, rx_frac * w
    ry = rx * tilt
    ell = lambda r, q: [cx - r, cy - q, cx + r, cy + q]
    rim = Image.new("L", (w, h), 0)
    ImageDraw.Draw(rim).ellipse(ell(rx, ry), fill=255)
    inner = Image.new("L", (w, h), 0)
    ImageDraw.Draw(inner).ellipse(ell(rx - 18, ry - 18), fill=255)
    food = np.stack([150 + 0 * table, 100 + 0 * table, 60 + 0 * table], -1) + np.asarray(
        Image.fromarray(np.clip(rng.normal(128, 50, (h, w)), 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)), np.float32)[..., None] * 1.5 - 64 * 1.5
    a, b = (np.asarray(rim, np.float32) / 255)[..., None], (np.asarray(inner, np.float32) / 255)[..., None]
    img = img * (1 - a) + np.array([176, 176, 182], np.float32) * a
    img = img * (1 - b) + food * b
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).ellipse(ell(rx - 14, ry - 14), fill=255)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)), mask.filter(ImageFilter.GaussianBlur(1.2))


def plate_cut(photo_img, mask, out_dir, name):
    """What studio.cutout.cut gives for such a photo: an RGBA crop of the dish (the mask as alpha), its box in the photo, the photo's size."""
    box = mask.point(lambda v: 255 if v > 20 else 0).getbbox()
    rgba = photo_img.crop(box).convert("RGBA")
    rgba.putalpha(mask.crop(box))
    png = os.path.join(out_dir, name + ".png")
    rgba.save(png)
    return {"ok": True, "reasons": [], "png": png, "crop": list(box), "size": list(photo_img.size), "key": name, "metrics": {}, "cached": False, "seconds": 0.0}


class Geometry(unittest.TestCase):
    """The plate as an ellipse, the fill, the numbers of the gate."""

    def alpha(self, rx=300, ry=300, cx=540, cy=960, size=(1080, 1920), extra=None):
        m = Image.new("L", size, 0)
        d = ImageDraw.Draw(m)
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=255)
        for e in extra or []:
            d.ellipse(e, fill=255)
        return m

    def test_the_smallest_ellipse_around_the_mask_plus_the_pad(self):
        pad = DP.cfg()["plate"]["pad"]
        cx, cy, a, b, phi = DP.plate_ellipse(self.alpha(rx=300, ry=210))
        self.assertAlmostEqual(cx, 540, delta=3)
        self.assertAlmostEqual(cy, 960, delta=3)
        self.assertAlmostEqual(a, 300 + pad, delta=5)
        self.assertAlmostEqual(b, 210 + pad, delta=5)
        self.assertGreaterEqual(a, b)
        self.assertAlmostEqual(abs(math.sin(phi)), 0, delta=0.05)               # the long axis lies along x

    def test_a_circle_is_round_and_a_squashed_plate_is_not(self):
        self.assertGreater(DP.aspect(DP.plate_ellipse(self.alpha(300, 300))), 0.97)
        self.assertLess(DP.aspect(DP.plate_ellipse(self.alpha(300, 180))), 0.7)

    def test_only_the_biggest_piece_counts(self):
        e = DP.plate_ellipse(self.alpha(rx=250, ry=250, extra=[[40, 100, 120, 180]]))        # a crumb in a corner
        self.assertAlmostEqual(e[0], 540, delta=4)
        self.assertAlmostEqual(e[2], 250 + DP.cfg()["plate"]["pad"], delta=6)

    def test_no_mask_no_ellipse(self):
        self.assertIsNone(DP.plate_ellipse(Image.new("L", (1080, 1920), 0)))

    def test_the_ellipse_alpha_and_the_box_hold_the_ellipse(self):
        ell = (540.0, 960.0, 300.0, 200.0, math.radians(30))
        a = np.asarray(DP.ellipse_alpha((1080, 1920), ell))
        self.assertEqual(a[960, 540], 255)
        self.assertEqual(a[100, 100], 0)
        ys, xs = np.nonzero(a > 128)
        x0, y0, x1, y1 = DP._box(ell, (1080, 1920), 0)
        self.assertLessEqual(x0, xs.min() + 1)
        self.assertGreaterEqual(x1, xs.max())
        self.assertLessEqual(y0, ys.min() + 1)
        self.assertGreaterEqual(y1, ys.max())

    def test_the_turn_keeps_the_ellipse_whole_and_the_area(self):
        for ell in ((540.0, 960.0, 300.0, 300.0, 0.0), (540.0, 960.0, 320.0, 200.0, math.radians(25))):
            cx, cy, a, b, phi = ell
            for th in (0.0, 0.3, 0.6):
                A = DP.turn_matrix(ell, th)
                self.assertAlmostEqual(np.linalg.det(A), 1.0, places=6)
                for t in np.linspace(0, 2 * math.pi, 9):                              # a point on the rim stays on the rim
                    p = np.array([a * math.cos(t), b * math.sin(t)])
                    c, s = math.cos(phi), math.sin(phi)
                    q = np.array([c * p[0] - s * p[1], s * p[0] + c * p[1]])
                    r = A @ q
                    u, v = c * r[0] + s * r[1], -s * r[0] + c * r[1]
                    self.assertAlmostEqual((u / a) ** 2 + (v / b) ** 2, 1.0, places=6)
            self.assertTrue(np.allclose(DP.turn_matrix(ell, 0.0), np.eye(2)))

    def test_a_circle_turns_like_a_plain_rotation(self):
        A = DP.turn_matrix((0, 0, 100.0, 100.0, 0.0), 0.4)
        self.assertTrue(np.allclose(A, [[math.cos(0.4), -math.sin(0.4)], [math.sin(0.4), math.cos(0.4)]]))

    def test_the_turn_angle_starts_at_nothing_ends_at_its_degrees_and_never_passes_the_limit(self):
        e = {"t0": 1.0, "t1": 4.0, "deg": 34.0, "dir": 1}
        self.assertEqual(DP.turn_angle(0.5, e), 0.0)
        self.assertAlmostEqual(math.degrees(DP.turn_angle(4.0, e)), 34.0, places=6)
        self.assertAlmostEqual(math.degrees(DP.turn_angle(9.0, e)), 34.0, places=6)
        self.assertLess(DP.turn_angle(1.5, e), DP.turn_angle(2.5, e))
        self.assertAlmostEqual(math.degrees(DP.turn_angle(4.0, dict(e, deg=80.0))), DP.cfg()["turn"]["max_deg"], places=6)
        self.assertLess(DP.turn_angle(4.0, dict(e, dir=-1)), 0)

    def test_the_lag_starts_at_nothing_and_grows_smoothly_to_its_share(self):
        e = {"t0": 1.0, "t1": 1.9}
        self.assertEqual(DP.lag_at(0.9, e), 0.0)
        self.assertAlmostEqual(DP.lag_at(1.9, e), DP.cfg()["layers"]["lag"])
        self.assertAlmostEqual(DP.lag_at(5.0, e), DP.cfg()["layers"]["lag"])
        steps = [DP.lag_at(1.0 + k * 0.09, e) for k in range(11)]
        self.assertTrue(all(b >= a for a, b in zip(steps, steps[1:])))

    def test_the_lagging_table_never_shows_past_the_photo_and_is_the_dishs_own_with_no_lag(self):
        photo = type("P", (), {"base": 1080 / 720, "pw": 720, "ph": 1280})()
        keys = [(0.0, 1.0, 360.0, 640.0), (4.8, 1.4, 500.0, 500.0, 0, "lin")]
        cam = Camera(keys, photo)
        mats = []
        for t in (0.0, 4.8):
            z, fx, fy = cam.at(t)
            k = photo.base * z
            M = np.eye(3)
            M[:2, :2] = np.eye(2) * k
            M[:2, 2] = np.array([540.0, 960.0]) - k * np.array([fx, fy])
            mats.append(M)
        self.assertTrue(np.allclose(DP.lagged(mats[1], mats[0], 0.0), mats[1]))
        Mt = DP.lagged(mats[1], mats[0], 0.35)
        inv = np.linalg.inv(Mt)
        for sx, sy in ((0, 0), (1080, 0), (0, 1920), (1080, 1920)):
            qx, qy, _ = inv @ np.array([sx, sy, 1.0])
            self.assertTrue(0 <= qx <= 720 and 0 <= qy <= 1280, (sx, sy, qx, qy))
        self.assertGreater(np.abs(Mt - mats[1]).max(), 0.01, "the table is behind the dish")
        self.assertLess(Mt[0, 0], mats[1][0, 0], "it grows less than the dish")


class Gate(unittest.TestCase):
    """What the engine says of a picture: layers only on a plain table with a clean fill, a turn only on a plate seen from above."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.style = load_style("food", HOME)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def photo(self, **kw):
        img, mask = table_photo(**kw)
        p = os.path.join(self.tmp.name, "p%d.jpg" % (len(os.listdir(self.tmp.name)),))
        img.save(p, quality=95)
        ph = Photo(p, analysis_for(*img.size), self.style["photo_finish"])
        m = ph.pil.convert("RGB").convert("RGBA")
        m.putalpha(mask)
        ph.matte_pil = m
        return ph

    def test_a_plain_table_and_a_round_plate_take_both_moves(self):
        d = DP.assess(self.photo())
        self.assertEqual((d["layers"], d["turn"]), ((True, ""), (True, "")), d["metrics"])
        self.assertLess(d["metrics"]["texture"], DP.cfg()["gate"]["max_texture"])
        self.assertLess(abs(d["metrics"]["pale"]), DP.cfg()["gate"]["max_pale"])

    def test_a_busy_table_takes_no_layers(self):
        d = DP.assess(self.photo(busy=True, seed=4))
        self.assertEqual(d["layers"], (False, "busy_background"), d["metrics"])
        self.assertGreater(d["metrics"]["texture"], DP.cfg()["gate"]["max_texture"])
        self.assertEqual(d["turn"], (True, ""), "a turn shows nothing of the table under the dish, so any table does")

    def test_a_plate_seen_at_an_angle_takes_no_turn_but_still_layers(self):
        d = DP.assess(self.photo(tilt=0.7, seed=5))
        self.assertEqual(d["turn"], (False, "not_top_down"), d["aspect"])
        self.assertTrue(d["layers"][0])

    def test_a_pale_ring_is_refused_even_on_a_smooth_table(self):
        G = DP.cfg()["gate"]
        ell = (540.0, 960.0, 300.0, 300.0, 0.0)
        flat = {"texture": 1.0, "pale": 0.5, "dist_px": 0.6}
        self.assertEqual(DP.verdict(flat, ell)[:2], (True, ""))
        self.assertEqual(DP.verdict(dict(flat, pale=G["max_pale"] + 1), ell)[:2], (False, "pale_ring"))
        self.assertEqual(DP.verdict(dict(flat, pale=-G["max_pale"] - 1), ell)[:2], (False, "pale_ring"), "darker is a ring too")
        self.assertEqual(DP.verdict(dict(flat, dist_px=G["max_colour_gap"] + 1), ell)[:2], (False, "pale_ring"))
        self.assertEqual(DP.verdict({"texture": None, "pale": None, "dist_px": None}, ell)[:2], (False, "no_table_to_measure"))

    def test_a_pale_fill_is_measured_wedge_by_wedge_and_a_good_fill_is_not_flagged(self):
        img, mask = table_photo(seed=6)
        ell = DP.plate_ellipse(mask)
        plate = DP.make_plate(img, ell)
        good = DP.metrics(img, plate, ell, mask)
        G = DP.cfg()["gate"]
        self.assertLess(abs(good["pale"]), G["max_pale"], good)
        self.assertLess(good["dist_px"], G["max_colour_gap"], good)
        d, sec = DP._geom(img.size, ell, 1.0)
        a = np.asarray(plate, np.float32).copy()
        strip = (d > 2) & (d < DP.cfg()["plate"]["hole_extra"] - 2) & (sec == 3)                    # one wedge of the fill's strip comes out paler than the table beside it
        a[strip] += 40
        bad = DP.metrics(img, Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)), ell, mask)
        self.assertGreater(bad["pale"], G["max_pale"], bad)                                         # (a mean over the whole ring would have hidden it: 1/12 of it is off)
        self.assertEqual(DP.verdict(bad, ell)[:2], (False, "pale_ring"))

    def test_the_fill_has_no_dish_in_it_and_the_table_outside_the_hole_is_the_photos_own(self):
        img, mask = table_photo(seed=7)
        ell = DP.plate_ellipse(mask)
        plate = DP.make_plate(img, ell)
        pa, ia = np.asarray(plate, np.float32), np.asarray(img, np.float32)
        d, _ = DP._geom(img.size, ell, 1.0)
        far = d > DP.cfg()["plate"]["hole_extra"] * img.width / 1080 + 12
        self.assertLess(np.abs(pa[far] - ia[far]).max(), 1.0)
        inside = d < -20
        self.assertLess(np.abs(pa[inside] - 224).max(), 25, "the fill is table-coloured, none of the food or the rim")
        self.assertGreater(np.abs(pa[inside] - ia[inside]).mean(), 20)

    def test_the_depth_data_is_made_once_per_picture_and_kept(self):
        ph = self.photo(seed=8)
        a = DP.assess(ph)
        self.assertIs(DP.assess(ph), a)
        with mock.patch.object(DP, "make_plate", side_effect=AssertionError("made again")):          # a second Photo of the same pixels takes what was made
            ph2 = self.photo(seed=8)
            self.assertEqual(DP.assess(ph2)["layers"], a["layers"])

    def test_a_photo_without_a_cutout_has_none(self):
        img, _ = table_photo(seed=9)
        p = os.path.join(self.tmp.name, "nocut.jpg")
        img.save(p)
        self.assertIsNone(DP.assess(Photo(p, analysis_for(*img.size), self.style["photo_finish"])))

    def test_the_cache_folder_gives_the_same_answer_without_the_work(self):
        ph = self.photo(seed=10)
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {DP.CACHE_ENV: folder}):
            DP._MEMO.clear()
            a = DP.assess(ph)
            self.assertTrue(any(f.endswith(".png") for f in os.listdir(folder)))
            DP._MEMO.clear()
            ph2 = self.photo(seed=10)
            ph2.matte_pil = ph.matte_pil
            with mock.patch.object(DP, "make_plate", side_effect=AssertionError("made again")):
                b = DP.assess(ph2)
            self.assertEqual((a["layers"], a["turn"]), (b["layers"], b["turn"]))
            self.assertEqual(b["plate"].size, a["plate"].size)


class DepthBase(unittest.TestCase):
    """Version-8 storyboards on generated table photos: main = a plain table and a round plate, b = a busy table, c = a plain table and a tilted plate."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.style = load_style("food", HOME)
        cls.imgs = {"main": table_photo(seed=1), "b": table_photo(busy=True, seed=2), "c": table_photo(tilt=0.7, seed=3)}
        cls.paths = {}
        for k, (img, _) in cls.imgs.items():
            cls.paths[k] = os.path.join(cls.tmp.name, k + ".jpg")
            img.save(cls.paths[k], quality=95)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def photos(self, matte=("main", "b", "c")):
        out = {}
        for k in ("main", "b", "c"):
            ph = Photo(self.paths[k], analysis_for(W0, H0), self.style["photo_finish"])
            if k in matte:
                m = ph.pil.convert("RGB").convert("RGBA")
                m.putalpha(self.imgs[k][1])
                ph.matte_pil = m
            out[k] = {"photo": ph, "analysis": analysis_for(W0, H0), "kind": "photo"}
        return out

    PUSH = [{"at": 0.0, "focus": [540.0, 1000.0], "zoom": 1.0}, {"at": 4.8, "focus": [540.0, 900.0], "zoom": 1.3, "ease": "lin"}]
    STILL = [{"at": 0.0, "focus": [540.0, 960.0], "zoom": 1.0}, {"at": 4.8, "focus": [540.0, 960.0], "zoom": 1.0, "ease": "lin"}]

    def sb(self, fx1=None, fx2=None, k1=None, k2=None, callouts1=None):
        s1 = {"block": "shot", "beats": 8, "src": "main", "camera": copy.deepcopy(k1 or self.PUSH)}
        s2 = {"block": "shot", "beats": 8, "src": "b", "camera": copy.deepcopy(k2 or self.PUSH)}
        if fx1 is not None:
            s1["fx"] = fx1
        if fx2 is not None:
            s2["fx"] = fx2
        if callouts1:
            s1["callouts"] = callouts1
        hook = {"block": "hook", "beats": 7, "style": "phrase", "words": ["تمن", "ولحم"], "src": "c", "camera": copy.deepcopy(self.PUSH), "sub": "طبخ بيتي"}
        return {"version": 8, "of": 3, "style": "food", "typed": "تمن ولحم\nطبخ بيتي\nاطلب هسه", "sources": ["main", "b", "c"],
                "scenes": [hook, s1, s2, {"block": "end_card", "beats": 8, "cta": "اطلب هسه"}]}

    def resolve(self, sb, **kw):
        ph = self.photos(**kw)
        main = ph["main"]
        return resolve(sb, main["analysis"], self.style, main["photo"], SHOP, sources={k: v for k, v in ph.items() if k != "main"})

    def refused(self, sb, **kw):
        with self.assertRaises(StoryboardError) as cm:
            self.resolve(sb, **kw)
        return " | ".join(cm.exception.problems)


class EngineChecks(DepthBase):
    """resolve(): a 3D move is kept where the picture allows it and dropped, with its reason, where it does not; the shot keeps its plain move and the storyboard stays valid."""

    def test_layers_on_a_plain_table_is_kept_with_its_lag(self):
        tl = self.resolve(self.sb(fx1={"grade": "warm", "events": [{"type": "layers", "at": 1.2}]}))
        F = tl["fx"]
        self.assertEqual(F["dropped"], [])
        ev = F["scenes"]["1"]["events"]
        self.assertEqual([(e["type"], e["lag"]) for e in ev], [("layers", DP.cfg()["layers"]["lag"])])
        self.assertEqual([(e["type"], e["at"]) for e in F["events"]["1"]], [("layers", 1.2)])

    def test_a_turn_on_a_round_plate_is_kept_with_its_degrees_and_direction(self):
        tl = self.resolve(self.sb(fx1={"events": [{"type": "turn", "at": 0.6, "deg": 30, "dir": -1}]}))
        e = tl["fx"]["scenes"]["1"]["events"][0]
        self.assertEqual((e["type"], e["deg"], e["dir"], e["len"]), ("turn", 30.0, -1, 3.0))
        self.assertEqual(tl["fx"]["dropped"], [])

    def test_a_busy_table_drops_the_layers_and_says_why(self):
        F = self.resolve(self.sb(fx2={"events": [{"type": "layers", "at": 1.2}]}))["fx"]
        self.assertEqual([(d["scene"], d["type"], d["why"]) for d in F["dropped"]], [(2, "layers", "busy_background")])
        self.assertEqual(F["scenes"]["2"]["events"], [])

    def test_a_turn_on_a_busy_table_is_kept(self):
        tl = self.resolve(self.sb(fx2={"events": [{"type": "turn", "at": 0.6}]}))                                     # (b: a busy table, a round plate)
        self.assertEqual(tl["fx"]["dropped"], [])
        self.assertEqual([e["type"] for e in tl["fx"]["scenes"]["2"]["events"]], ["turn"])

    def test_a_picture_without_a_cutout_drops_either_move(self):
        sb = self.sb()
        sb["scenes"][0]["fx"] = {"events": [{"type": "layers", "at": 2.65}]}                                          # (the hook's photo is c)
        sb["scenes"][1]["fx"] = {"events": [{"type": "turn", "at": 0.6}]}
        F = self.resolve(sb, matte=("main", "b"))["fx"]                                                               # c has no cut-out
        self.assertEqual({(d["scene"], d["type"], d["why"]) for d in F["dropped"]}, {(0, "layers", "no_cutout")})
        F = self.resolve(self.sb(fx1={"events": [{"type": "turn", "at": 0.6}]}), matte=("b", "c"))["fx"]              # main has none
        self.assertEqual([(d["scene"], d["type"], d["why"]) for d in F["dropped"]], [(1, "turn", "no_cutout")])

    def test_a_turn_on_a_tilted_plate(self):
        sb = self.sb()
        sb["scenes"][1]["src"] = "c"
        sb["scenes"][1]["fx"] = {"events": [{"type": "turn", "at": 0.6}]}
        F = self.resolve(sb)["fx"]
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("turn", "not_top_down")])

    def test_a_turn_drops_with_a_callout_on_the_shot_but_layers_keeps_it(self):
        callout = [{"pt": [540.0, 960.0], "label": "رز", "at": 3.0, "until": 4.5}]
        F = self.resolve(self.sb(fx1={"events": [{"type": "turn", "at": 0.6}]}, callouts1=callout))["fx"]
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("turn", "turn_with_labels")])
        tl = self.resolve(self.sb(fx1={"events": [{"type": "layers", "at": 0.6}]}, callouts1=callout))
        self.assertEqual(tl["fx"]["dropped"], [])
        self.assertEqual(len(tl["callouts"]), 1)

    def test_a_3d_move_needs_the_photos_own_backdrop(self):
        F = self.resolve(self.sb(fx1={"backdrop": "blur", "events": [{"type": "layers", "at": 0.6}]}))["fx"]
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("layers", "backdrop_not_photo")])
        F = self.resolve(self.sb(fx1={"events": [{"type": "layers", "at": 0.6}, {"type": "bg", "at": 3.0, "to": "blur"}]}))["fx"]
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("layers", "backdrop_not_photo")])
        self.assertEqual([e["type"] for e in F["scenes"]["1"]["events"]], ["bg"])

    def test_one_3d_move_a_shot(self):
        F = self.resolve(self.sb(fx1={"events": [{"type": "layers", "at": 0.6}, {"type": "turn", "at": 2.4}]}))["fx"]
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("turn", "one_3d_move")])

    def test_the_event_rule_applies_to_them_like_any_other(self):
        F = self.resolve(self.sb(fx1={"events": [{"type": "layers", "at": 0.9}]}))["fx"]                       # off the beat
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("layers", "off_beat")])
        F = self.resolve(self.sb(fx1={"events": [{"type": "turn", "at": 2.4}]}))["fx"]                         # it would run past the cut
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("turn", "too_late")])
        F = self.resolve(self.sb(fx1={"events": [{"type": "layers", "at": 1.2}, {"type": "sweep", "at": 1.8}]}))["fx"]
        self.assertEqual([(d["type"], d["why"]) for d in F["dropped"]], [("sweep", "overlap")])

    def test_what_is_off_the_menu_is_refused(self):
        self.assertIn("lag", self.refused(self.sb(fx1={"events": [{"type": "layers", "at": 1.2, "lag": 0.9}]})))
        self.assertIn("deg", self.refused(self.sb(fx1={"events": [{"type": "turn", "at": 0.6, "deg": 55}]})))
        self.assertIn("dir", self.refused(self.sb(fx1={"events": [{"type": "turn", "at": 0.6, "dir": 0}]})))
        self.assertIn("unknown field", self.refused(self.sb(fx1={"events": [{"type": "layers", "at": 1.2, "deg": 10}]})))

    def test_a_storyboard_with_no_3d_move_has_no_depth_data_made(self):
        with mock.patch.object(DP, "assess", side_effect=AssertionError("depth was looked at")):
            self.resolve(self.sb(fx1={"grade": "warm", "events": [{"type": "sweep", "at": 1.8}]}))


class RenderDepth(DepthBase):
    """What is drawn: the dish is the one a plain shot draws, the table is what lags or stays, the turn turns the dish without bending it."""

    def renderer(self, sb, **kw):
        ph = self.photos(**kw)
        main = ph["main"]
        tl = resolve(sb, main["analysis"], self.style, main["photo"], SHOP, sources={k: v for k, v in ph.items() if k != "main"})
        return tl, Renderer(tl, self.style, main["photo"], {k: v["photo"] for k, v in ph.items()})

    @staticmethod
    def frame(R, t):
        return Canvas().frame(R, t)[:, :, :3].astype(np.float32).copy()

    CENTRE = (slice(820, 1180), slice(380, 700))          # inside the plate (screen px, rows then columns)
    CORNER = (slice(100, 330), slice(40, 300))            # the table, far from the plate

    def test_layers_leave_the_dish_as_a_plain_shot_draws_it_and_move_the_table(self):
        ev = {"events": [{"type": "layers", "at": 0.6}]}
        tl, R3 = self.renderer(self.sb(fx1=dict(ev, grade="warm")))
        _, R0 = self.renderer(self.sb(fx1={"grade": "warm"}))
        t0 = tl["scenes"][1]["start"]
        before3, before0 = self.frame(R3, t0 + 0.4), self.frame(R0, t0 + 0.4)
        end3, end0 = self.frame(R3, t0 + 4.4), self.frame(R0, t0 + 4.4)
        self.assertLess(np.abs(before3[self.CORNER] - before0[self.CORNER]).mean(), 0.6, "before the move starts the table is where it always is")
        self.assertLess(np.abs(end3[self.CENTRE] - end0[self.CENTRE]).mean(), 1.5, "the dish is the same pixels")
        self.assertGreater(np.abs(end3[self.CORNER] - end0[self.CORNER]).mean(), 0.5, "the table is somewhere else")

    def test_the_table_lags_behind_the_dish_the_way_the_camera_has_moved(self):
        ev = {"events": [{"type": "layers", "at": 0.6}]}
        tl, R3 = self.renderer(self.sb(fx1=ev))
        _, R0 = self.renderer(self.sb())
        t0 = tl["scenes"][1]["start"]
        a, b = self.frame(R3, t0 + 4.4), self.frame(R0, t0 + 4.4)
        d1, d0 = np.abs(a - b).mean((0, 1, 2)), 0.0
        self.assertGreater(d1, d0 + 0.2)
        early, late = (np.abs(self.frame(R3, t0 + t)[self.CORNER] - self.frame(R0, t0 + t)[self.CORNER]).mean() for t in (1.2, 4.4))
        self.assertLess(early, late, "the lag grows as the camera goes on")

    def test_a_turn_keeps_the_table_and_the_plates_edge_and_turns_what_is_inside(self):
        tl, R = self.renderer(self.sb(fx1={"events": [{"type": "turn", "at": 0.6}]}, k1=self.STILL))
        _, R0 = self.renderer(self.sb(k1=self.STILL))
        t0 = tl["scenes"][1]["start"]
        a, b, plain = self.frame(R, t0 + 0.4), self.frame(R, t0 + 4.2), self.frame(R0, t0 + 4.2)
        self.assertLess(np.abs(a[self.CORNER] - b[self.CORNER]).mean(), 0.3, "the table stays")
        self.assertLess(np.abs(b[self.CORNER] - plain[self.CORNER]).mean(), 0.6)
        self.assertGreater(np.abs(a[self.CENTRE] - b[self.CENTRE]).mean(), 8.0, "the dish has turned")
        cy, cx, rx = 960 + 0.02 * 1920, 540, 0.4 * 1080
        yy, xx = np.mgrid[0:1920, 0:1080]
        outside = ((xx - cx) ** 2 + (yy - cy) ** 2 > (rx + 40) ** 2) & ((xx - cx) ** 2 + (yy - cy) ** 2 < (rx + 140) ** 2)
        self.assertLess(np.abs(a[outside] - b[outside]).mean(), 0.5, "nothing outside the plate moves (its shadow aside)")
        for ch in range(3):                                                                                      # the food is turned, not stretched or recoloured
            ia, ib = a[self.CENTRE][..., ch], b[self.CENTRE][..., ch]
            self.assertAlmostEqual(ia.mean(), ib.mean(), delta=6.0)
            self.assertAlmostEqual(ia.std(), ib.std(), delta=6.0)

    def test_the_turn_is_smooth_and_goes_one_way(self):
        tl, R = self.renderer(self.sb(fx1={"events": [{"type": "turn", "at": 0.6}]}, k1=self.STILL))
        _, R0 = self.renderer(self.sb(k1=self.STILL))
        t0 = tl["scenes"][1]["start"]
        base = self.frame(R, t0 + 0.4)[self.CENTRE]
        d = [np.abs(self.frame(R, t0 + t)[self.CENTRE] - base).mean() for t in (0.6, 1.2, 1.8, 2.4)]
        self.assertTrue(d[0] < 0.5, d)
        self.assertTrue(d[1] > d[0] and d[3] > d[1], d)

    def test_a_shot_that_loses_its_3d_move_is_drawn_like_a_plain_one(self):
        sb = self.sb(fx2={"grade": "warm", "events": [{"type": "layers", "at": 1.2}]})              # b is a busy table: dropped
        tl, R = self.renderer(sb)
        self.assertEqual(tl["fx"]["dropped"][0]["why"], "busy_background")
        _, R0 = self.renderer(self.sb(fx2={"grade": "warm"}))
        t = tl["scenes"][2]["start"] + 3.0
        self.assertEqual(float(np.abs(self.frame(R, t) - self.frame(R0, t)).max()), 0.0)

    def test_the_sweep_and_the_grade_still_work_on_a_3d_shot(self):
        sb = self.sb(fx1={"grade": "warm", "events": [{"type": "layers", "at": 0.6}, {"type": "grade", "at": 1.8, "to": "rich"}, {"type": "sweep", "at": 3.0}]})
        tl, R = self.renderer(sb)
        self.assertEqual(tl["fx"]["dropped"], [])
        t0 = tl["scenes"][1]["start"]
        before, after, sweeping = self.frame(R, t0 + 1.4), self.frame(R, t0 + 2.8), self.frame(R, t0 + 3.25)               # (a quarter of the way into the sweep: its band is over the dish)
        self.assertGreater(np.abs(before[self.CORNER] - after[self.CORNER]).mean(), 1.0, "the grade shifted the look of the table")
        _, R0 = self.renderer(self.sb(fx1={"grade": "warm", "events": [{"type": "layers", "at": 0.6}, {"type": "grade", "at": 1.8, "to": "rich"}]}))
        self.assertGreater(np.abs(sweeping[self.CENTRE] - self.frame(R0, t0 + 3.25)[self.CENTRE]).mean(), 1.0, "and the sweep passes over the dish")


class DirectorDepth(DirectorBase):
    """The whole director with the cut-outs faked: it places a 3D move only where the engine's own gate allows it, never twice in a row, never more than max_depth_moves."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gen = {}
        for name, kw in {"round": dict(seed=11), "round2": dict(seed=12, rx_frac=0.38), "busy": dict(busy=True, seed=13), "tilt": dict(tilt=0.7, seed=14)}.items():
            img, mask = table_photo(**kw)
            p = os.path.join(cls.dir, name + ".jpg")
            img.save(p, quality=95)
            cls.gen[name] = (p, plate_cut(img, mask, cls.dir, name))
        cls.copy = dict(BARE, tagline="للاختبار فقط")

    def direct(self, names, **kw):
        paths = [self.gen[n][0] for n in names]
        table = {self.gen[n][0]: self.gen[n][1] for n in names}
        fake = lambda path, cfg=None, vision=None, cache=True, out_dir=None: dict(table[str(path)])
        with mock.patch.object(DCORE.CUT, "cut", fake):
            return self.run_direct(copy_=self.copy, length=20, items=[self.item(p) for p in paths], pack="home", style="multi", fx=True, **kw)["videos"][0]

    @staticmethod
    def moves(sb):
        return [[e["type"] for e in (sc.get("fx") or {}).get("events", []) if e["type"] in ("layers", "turn")] for sc in sb["scenes"]]

    def photo_of(self, v, sc):
        src = sc.get("src", "main")
        return v["sources"][src]["photo"] if src in v["sources"] else v["photo"]

    def test_good_pictures_get_3d_moves_that_follow_the_rules(self):
        v = self.direct(["round", "round2", "tilt"])
        self.assertTrue(v["fx"]["used"], v["fx"])
        sb = v["storyboard"]
        mv = self.moves(sb)
        flat = [m for ms in mv for m in ms]
        self.assertGreaterEqual(len(flat), 1, v["fx"]["planned"])
        self.assertLessEqual(len(flat), 2, "max_depth_moves")
        for a, b in zip(mv, mv[1:]):
            self.assertFalse(a and b and a[0] == b[0], "never the same move twice in a row: %s" % mv)
        self.assertEqual([d for d in v["fx"]["engine"]["dropped"] if d["type"] in ("layers", "turn")], [])
        for sc, ms in zip(sb["scenes"], mv):
            for m in ms:
                fx = sc["fx"]
                self.assertEqual(fx.get("backdrop", "photo"), "photo")
                self.assertFalse([e for e in fx["events"] if e["type"] in ("bg", "focus")])
                if m == "turn":
                    self.assertEqual(sc["block"], "shot")
                    self.assertFalse(sc.get("callouts"), "a turning dish has no callout")
                    self.assertFalse([e for e in fx["events"] if e["type"] == "ingredient"])
                    ev = next(e for e in fx["events"] if e["type"] == "turn")
                    self.assertLessEqual(ev["deg"], 40)
        self.assertEqual(engine.Checker(v["photo"], v["analysis"], v["profile"],
                                        sources={k: {"path": s["photo"], "analysis": s["analysis"], **({"matte": s["matte"]} if s.get("matte") else {})} for k, s in v["sources"].items()},
                                        matte=(v["sources"].get("main") or {}).get("matte")).resolve(sb), [])

    def test_every_3d_move_sits_on_a_beat_and_early_in_its_shot(self):
        v = self.direct(["round", "round2", "tilt"])
        from studio.director import plan as P
        info = P.pack_info("home")
        for k, sc in enumerate(v["storyboard"]["scenes"]):
            for e in (sc.get("fx") or {}).get("events", []):
                if e["type"] in ("layers", "turn"):
                    self.assertTrue(FX.on_beat(e["at"] + (0 if k else 0), info["beat"], info["g0"] if k == 0 else 0.0), (k, e))
                    self.assertLessEqual(e["at"], 3.0, "early, so there is time to show")

    def test_a_busy_table_is_never_given_layers_and_a_tilted_plate_never_a_turn(self):
        names = ["busy", "tilt", "busy"]
        v = self.direct(names)
        sb = v["storyboard"]
        for sc in sb["scenes"]:
            name = names[{"main": 0, "b": 1, "c": 2}[sc.get("src", "main")]]
            for e in (sc.get("fx") or {}).get("events", []):
                if e["type"] == "turn":
                    self.assertNotEqual(name, "tilt", "a tilted plate takes no turn")
                if e["type"] == "layers":
                    self.assertNotEqual(name, "busy", "a busy table takes no layers")
        self.assertEqual([d for d in v["fx"]["engine"]["dropped"] if d["type"] in ("layers", "turn")], [])

    def test_only_busy_tables_means_no_layers_at_all(self):
        v = self.direct(["busy", "busy", "busy"])
        self.assertNotIn("layers", [m for ms in self.moves(v["storyboard"]) for m in ms])

    def test_the_playbook_can_turn_the_moves_off(self):
        from studio.director import playbook as PB
        real = PB.load

        def off(cfg):
            pb = real(cfg)
            return dict(pb, settings=dict(pb["settings"], table_layers=False, turntable=False))

        with mock.patch.object(PB, "load", off):
            v = self.direct(["round", "round2", "tilt"])
        self.assertEqual(sum(len(m) for m in self.moves(v["storyboard"])), 0)

    def test_a_dropped_3d_move_is_in_the_warnings_with_its_reason(self):
        orig = engine.Checker.full

        def full(self_, sb, step=0.1):                                                    # (the engine says it dropped a 3D move)
            out = orig(self_, sb, step)
            if not out and sb.get("version") == 8 and self_.last_tl and self_.last_tl.get("fx"):
                self_.last_tl["fx"]["dropped"] = list(self_.last_tl["fx"]["dropped"]) + [{"scene": 1, "type": "layers", "t0": 5.0, "why": "busy_background"}]
            return out

        with mock.patch.object(engine.Checker, "full", full):
            v = self.direct(["round", "round2", "tilt"])
        self.assertTrue(any("not used (busy_background)" in w and w.startswith("Shot 2") for w in v["warnings"]), v["warnings"])


if __name__ == "__main__":
    unittest.main()
