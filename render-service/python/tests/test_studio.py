# Unit tests of the photo check (generated sharp, blurry, dark, washed-out, tiny, cropped and broken images, no real photos needed),
# of the vision step (Groq is always a fake transport here: the schema, the retry on invalid output, the cache, the backoff, the key
# never leaving the Authorization header) and of the combined `python -m studio.check` report.
#   cd render-service/python && <venv python> -m unittest tests.test_studio   (or discover -s tests, with the rest)
import base64
import contextlib
import copy
import io
import json
import os
import re
import socket
import string
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from studio import check as CHECK, config as CFG, photo_check as PC, vision_step as VS  # noqa: E402

PY = os.path.dirname(HERE)
KEY = "gsk_TESTSENTINEL_do_not_leak_0123456789"      # a fake key: it must never show up in an output, a message or a file


def photo(w, h, boxes=((.3, .3, .7, .7),), bg=(235, 225, 210), fg=(200, 60, 40), fg_noise=40, seed=1):
    """A plain background with textured rectangles on it (fractions of the photo): sharp, with detail, a clear subject."""
    rng = np.random.default_rng(seed)
    img = np.empty((h, w, 3), np.float32)
    img[:] = bg
    img += rng.normal(0, 1.5, img.shape)
    for x0, y0, x1, y1 in boxes:
        sl = (slice(int(y0 * h), int(y1 * h)), slice(int(x0 * w), int(x1 * w)))
        img[sl] = np.array(fg, np.float32) + rng.normal(0, fg_noise, img[sl].shape)
    return Image.fromarray(img.clip(0, 255).astype(np.uint8))


def read(path, mode="r"):
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf8"})) as f:
        return f.read()


def codes(report, level=None):
    return {r["code"] for r in report["reasons"] if level is None or r["level"] == level}


class WithFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = copy.deepcopy(CFG.load())

    def path(self, img, name="a.jpg", **kw):
        p = os.path.join(self.tmp.name, name)
        img.save(p, **({"quality": 95} if name.endswith((".jpg", ".jpeg")) else {}), **kw)
        return p

    def write(self, data, name):
        p = os.path.join(self.tmp.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def check(self, img, name="a.jpg", cfg=None, **kw):
        return PC.check(self.path(img, name, **kw), cfg or self.cfg)


class PhotoCheckTests(WithFiles):
    def test_good_photos_pass(self):
        r = self.check(photo(1080, 1920))
        self.assertEqual((r["status"], r["summary"]), ("pass", CFG.message(self.cfg, "ok")))
        self.assertEqual(r["crop"]["subject_kept"], 1.0)
        r = self.check(photo(1800, 1350, boxes=((.35, .25, .65, .75),)))      # landscape, subject in the middle: a 9:16 frame keeps it
        self.assertEqual(r["status"], "pass", r["reasons"])
        self.assertEqual(r["metrics"]["orientation"], "landscape")
        self.assertIn("crop_info", codes(r, "info"))

    def test_report_is_plain_json_with_messages_for_the_agent(self):
        for r in (self.check(photo(1080, 1920)), self.check(photo(200, 200))):
            json.dumps(r)
            self.assertEqual(set(r), {"file", "status", "summary", "reasons", "metrics", "crop"})
            for x in r["reasons"]:
                self.assertEqual(set(x), {"code", "level", "message", "value", "threshold"})
                self.assertTrue(x["message"] and "{" not in x["message"])

    def test_blurry_photo_fails_and_the_score_orders(self):
        sharp = photo(1080, 1920)
        scores = {}
        for name, img in (("sharp", sharp), ("soft", sharp.filter(ImageFilter.GaussianBlur(2))), ("blurry", sharp.filter(ImageFilter.GaussianBlur(6)))):
            r = self.check(img, name + ".jpg")
            scores[name] = r["metrics"]["blur_score"]
            if name == "blurry":
                self.assertEqual(r["status"], "fail")
                self.assertIn("blurry", codes(r, "fail"))
                self.assertIn("blurry", r["summary"].lower())
            if name == "sharp":
                self.assertEqual(r["status"], "pass")
        self.assertGreater(scores["sharp"], scores["soft"])
        self.assertGreater(scores["soft"], scores["blurry"])

    def test_sharp_subject_on_a_plain_background_is_not_blurry(self):
        r = self.check(photo(1080, 1920, boxes=((.4, .4, .6, .6),)))        # a small subject: most tiles are flat
        self.assertEqual(r["status"], "pass", r["reasons"])

    def test_thresholds_are_read_from_the_config(self):
        img = photo(1080, 1920)
        base = self.check(img)
        self.assertEqual(base["status"], "pass")
        for key, value, code, level in (("blur_warn", 1e9, "soft", "warn"), ("blur_fail", 1e9, "blurry", "fail"),
                                        ("min_side_warn", 5000, "small", "warn"), ("min_side_fail", 5000, "too_small", "fail"),
                                        ("crop_min_width_warn", 5000, "crop_small", "warn"), ("crop_min_width_fail", 5000, "crop_too_small", "fail"),
                                        ("max_file_mb", 0.0001, "file_too_big", "fail"), ("max_megapixels", 0.5, "too_many_pixels", "fail"),
                                        ("dark_hi_max", 256, "dark", "warn"), ("bright_lo_min", 0, "bright", "warn")):
            cfg = copy.deepcopy(self.cfg)
            cfg["photo_check"][key] = value
            if key == "dark_hi_max":
                cfg["photo_check"]["dark_mean_warn"] = 255
            if key == "bright_lo_min":
                cfg["photo_check"]["bright_mean_warn"] = 0
            with self.subTest(key=key):
                self.assertIn(code, codes(self.check(img, cfg=cfg), level))

    def test_dark_and_washed_out(self):
        base = photo(1080, 1920)
        arr = np.asarray(base, np.float32)
        for name, img, want in (("dark", arr * 0.3, "dark"), ("too_dark", arr * 0.15, "too_dark"),
                                ("bright", 255 - (255 - arr) * 0.7, "bright"), ("too_bright", 255 - (255 - arr) * 0.12, "too_bright")):
            r = self.check(Image.fromarray(img.clip(0, 255).astype(np.uint8)), name + ".jpg")
            with self.subTest(name):
                self.assertIn(want, codes(r), (r["metrics"], r["reasons"]))
                self.assertEqual(r["status"], "fail" if want.startswith("too_") else "warn")

    def test_a_white_or_a_black_background_is_not_a_fault(self):
        white = self.check(photo(1080, 1920, bg=(252, 252, 252), fg=(90, 60, 40)))      # the way a product is best photographed
        self.assertEqual(white["status"], "pass", white["reasons"])
        moody = self.check(photo(1080, 1920, bg=(5, 5, 5), fg=(230, 200, 160)))           # dark background, lit food
        self.assertEqual(moody["status"], "pass", moody["reasons"])

    def test_clipped_subject(self):
        black = self.check(photo(1080, 1920, boxes=((.3, .3, .7, .7),), fg=(0, 0, 0), fg_noise=0), "black.jpg")
        self.assertIn("shadow_clip_fail", codes(black, "fail"))
        white = self.check(photo(1080, 1920, boxes=((.3, .3, .7, .7),), bg=(30, 30, 30), fg=(255, 255, 255), fg_noise=0), "white.jpg")
        self.assertIn("highlight_clip_fail", codes(white, "fail"))

    def test_resolution(self):
        self.assertEqual(self.check(photo(200, 200))["reasons"][0]["code"], "too_small")
        self.assertEqual(self.check(photo(200, 200))["status"], "fail")
        r = self.check(photo(560, 1000))
        self.assertEqual((r["status"], "small" in codes(r, "warn")), ("warn", True))
        r = self.check(photo(1200, 720, boxes=((.4, .3, .6, .7),)))                       # a wide photo: the 9:16 crop is 405 px wide
        self.assertIn("crop_small", codes(r, "warn"))
        self.assertEqual(r["crop"]["size"], [405, 720])

    def test_nine_sixteen_crop(self):
        self.assertEqual(PC.crop_size(1800, 1350, (9, 16)), (759, 1350, "width"))
        self.assertEqual(PC.crop_size(1000, 2000, (9, 16)), (1000, 1778, "height"))
        self.assertEqual(PC.crop_size(1080, 1920, (9, 16)), (1080, 1920, "width"))
        wide = self.check(photo(1800, 1350, boxes=((.05, .3, .95, .7),)), "wide.jpg")           # a subject as wide as the photo
        self.assertEqual(wide["status"], "fail")
        self.assertIn("crop_cuts_subject", codes(wide, "fail"))
        two = self.check(photo(1800, 1350, boxes=((.02, .3, .22, .7), (.78, .3, .98, .7))), "two.jpg")       # one on each edge
        self.assertIn("crop_cuts_subject", codes(two, "fail"))
        trim = self.check(photo(1800, 1350, boxes=((.2, .3, .8, .7),)), "trim.jpg")             # 60% wide in a frame of 42%
        self.assertIn("crop_trims_subject", codes(trim, "warn"))
        self.assertNotIn("crop_cuts_subject", codes(trim))
        self.assertTrue(0.6 <= trim["crop"]["subject_kept"] < 0.85, trim["crop"])
        tall = self.check(photo(1000, 2000, boxes=((.05, .1, .95, .9),)), "tall.jpg")           # a tall photo: the frame is full width
        self.assertEqual(tall["crop"]["axis"], "height")
        self.assertEqual(tall["status"], "pass", tall["reasons"])

    def test_box_in_crop_for_the_vision_boxes(self):
        mid = PC.box_in_crop(1800, 1350, (.35, .2, .65, .8), (9, 16), (.5, .5))
        self.assertEqual((mid["keeps"], mid["focal_inside"], mid["axis"]), (1.0, True, "width"))
        wide = PC.box_in_crop(1800, 1350, (.1, .2, .95, .8), (9, 16), (.12, .5))
        self.assertAlmostEqual(wide["keeps"], 0.4217 / 0.85, places=2)
        self.assertFalse(wide["focal_inside"])
        tall = PC.box_in_crop(1000, 2000, (.1, .1, .9, .9), (9, 16), (.5, .5))
        self.assertEqual((tall["axis"], tall["keeps"]), ("height", 1.0))

    def test_exif_orientation_is_applied(self):
        exif = Image.Exif()
        exif[0x0112] = 6                                                                  # stored sideways, to be turned upright
        r = self.check(photo(1500, 1000), "sideways.jpg", exif=exif)
        self.assertEqual((r["metrics"]["width"], r["metrics"]["height"], r["metrics"]["orientation"]), (1000, 1500, "portrait"))

    def test_png_with_transparency_and_webp(self):
        rgba = photo(1080, 1920).convert("RGBA")
        rgba.putalpha(Image.new("L", rgba.size, 255))
        self.assertEqual(self.check(rgba, "a.png")["status"], "pass")
        self.assertEqual(self.check(photo(1080, 1920), "a.webp")["status"], "pass")

    def test_file_problems(self):
        good = self.path(photo(1080, 1920), "good.jpg")
        data = read(good, "rb")
        heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + bytes(64)
        gif = io.BytesIO()
        photo(100, 100).save(gif, "GIF")
        cases = {
            "missing": (os.path.join(self.tmp.name, "nope.jpg"), "file_missing"),
            "empty": (self.write(b"", "empty.jpg"), "file_empty"),
            "text": (self.write(b"this is not a photo at all, just words", "text.jpg"), "not_an_image"),
            "truncated": (self.write(data[:len(data) * 2 // 5], "cut.jpg"), "corrupt"),
            "garbage": (self.write(b"\xff\xd8\xff" + os.urandom(3000), "garbage.jpg"), "corrupt"),
            "heic": (self.write(heic, "phone.heic"), "unsupported_type"),
            "gif": (self.write(gif.getvalue(), "a.gif"), "unsupported_type"),
        }
        for name, (p, code) in cases.items():
            r = PC.check(p, self.cfg)
            with self.subTest(name):
                self.assertEqual((r["status"], r["reasons"][0]["code"]), ("fail", code), r["reasons"])
                self.assertEqual(len(r["reasons"]), 1)
                self.assertIsNone(r["crop"])
        self.assertIn("HEIC", PC.check(cases["heic"][0], self.cfg)["summary"])

    def test_animated_image_fails(self):
        frames = [photo(300, 300, seed=s) for s in (1, 2)]
        p = os.path.join(self.tmp.name, "anim.webp")
        try:
            frames[0].save(p, "WEBP", save_all=True, append_images=frames[1:], duration=100)
            with Image.open(p) as im:
                im.n_frames
        except Exception:
            self.skipTest("this Pillow cannot write animated WebP")
        self.assertIn("animated", codes(PC.check(p, self.cfg), "fail"))

    def test_every_code_has_a_message_that_formats(self):
        used = set()
        for f in ("photo_check.py", "check.py"):
            used |= set(re.findall(r'_reason\(cfg, rs, "([a-z_]+)"', read(os.path.join(PY, "studio", f))))
        ddir = os.path.join(PY, "studio", "director")                       # the director's codes: "director_..." wherever they are used
        for f in [os.path.join(ddir, x) for x in os.listdir(ddir) if x.endswith(".py")] + [os.path.join(PY, "studio", "direct.py")]:
            used |= set(re.findall(r'"(director_[a-z_]+)"', read(f)))
        msgs = self.cfg["messages"][self.cfg["language"]]
        self.assertTrue(used and used <= set(msgs), used - set(msgs))
        self.assertEqual(set(msgs) - used, {"ok"}, "a message nothing uses")
        for code, text in msgs.items():
            fields = {f for _, f, _, _ in string.Formatter().parse(text) if f}
            self.assertTrue(CFG.message(self.cfg, code, **{f: 1 for f in fields}))


# ---------------------------------------------------------------------------------------------------- the vision step

GOOD = {"is_food": True, "dish_name": "mixed fried appetizer platter", "category": "grill", "main_colors": ["golden brown", "white"],
        "focal_point": {"x": 0.5, "y": 0.55}, "bbox": {"x0": 0.1, "y0": 0.3, "x1": 0.95, "y1": 0.85},
        "plating": "a large round tray lined with paper", "background": "a grey counter with plants behind", "quality_issues": [],
        "confidence": 0.9}


def ok(content, usage=(100, 50)):
    body = {"choices": [{"message": {"content": content if isinstance(content, str) else json.dumps(content)}}],
            "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]}}
    return 200, {}, json.dumps(body).encode()


def status(code, headers=None, message="x"):
    return code, headers or {}, json.dumps({"error": {"message": message}}).encode()


class FakeGroq:
    """A transport: answers the queued responses in order (a tuple is returned, an exception is raised) and records every request."""

    def __init__(self, *responses):
        self.queue = list(responses)
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": headers, "payload": json.loads(body), "timeout": timeout})
        r = self.queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class VisionBase(WithFiles):
    def setUp(self):
        super().setUp()
        self.cache = os.path.join(self.tmp.name, "cache")
        patcher = mock.patch.dict(os.environ, {"GROQ_API_KEY": KEY, "STUDIO_CACHE_DIR": self.cache})
        patcher.start()
        self.addCleanup(patcher.stop)
        net = mock.patch.object(VS, "_urllib_transport", side_effect=AssertionError("a test reached the network"))
        net.start()
        self.addCleanup(net.stop)
        self.sleeps = []
        self.img = self.path(photo(960, 960))                  # (square: the model's fractions are the photo's own; a tall or wide photo is mapped back, see the canvas tests)

    def analyze(self, *responses, img=None, cfg=None, **kw):
        t = FakeGroq(*responses)
        try:
            return t, VS.analyze(img or self.img, cfg or self.cfg, transport=t, sleep=self.sleeps.append, **kw)
        except VS.VisionError as e:
            e.transport = t
            raise

    def files_under(self, d):
        return [os.path.join(r, f) for r, _, fs in os.walk(d) for f in fs] if os.path.isdir(d) else []


class VisionStepTests(VisionBase):
    def test_answer_and_request(self):
        t, r = self.analyze(ok(GOOD))
        self.assertEqual((r["data"], r["cached"], r["model"]), (GOOD, False, self.cfg["vision"]["model"]))
        self.assertEqual(r["usage"], {"prompt_tokens": 100, "completion_tokens": 50, "calls": 1})
        self.assertEqual(len(t.calls), 1)
        c = t.calls[0]
        self.assertEqual(c["url"], self.cfg["vision"]["endpoint"])
        self.assertEqual(c["headers"]["Authorization"], "Bearer " + KEY)
        p = c["payload"]
        self.assertEqual((p["model"], p["response_format"], p["temperature"]), (self.cfg["vision"]["model"], {"type": "json_object"}, 0))
        user = p["messages"][1]["content"]
        self.assertEqual([x["type"] for x in user], ["text", "image_url"])
        self.assertTrue(user[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        for word in ("price", "offer", "text", "never"):
            self.assertIn(word, p["messages"][0]["content"].lower())
        for cat in self.cfg["vision"]["categories"]:
            self.assertIn('"%s"' % cat, user[0]["text"])

    def test_the_model_name_comes_from_the_config(self):
        self.cfg["vision"]["model"] = "some/other-model"
        t, r = self.analyze(ok(GOOD))
        self.assertEqual((t.calls[0]["payload"]["model"], r["model"]), ("some/other-model",) * 2)
        self.cfg["vision"]["request_extra"] = {"reasoning_effort": "none"}
        t, _ = self.analyze(ok(GOOD))
        self.assertEqual(t.calls[0]["payload"]["reasoning_effort"], "none")

    def test_image_is_sent_small_and_upright(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        big = self.path(photo(3000, 2000), "big.jpg", exif=exif)                        # sideways: upright it is 2000 x 3000
        t, _ = self.analyze(ok(GOOD), img=big)
        url = t.calls[0]["payload"]["messages"][1]["content"][1]["image_url"]["url"]
        sent = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
        side = self.cfg["vision"]["max_image_side"]
        self.assertEqual((sent.format, sent.size), ("JPEG", (side, side)))               # a square canvas, the upright photo (taller than wide) in the middle of it
        w = round(2000 * side / 3000)
        row = np.asarray(sent.convert("L"))[side // 2]
        self.assertLess(abs(int(row[(side - w) // 2 - 6]) - 128), 4)                     # grey bars at both sides of the photo ...
        self.assertLess(abs(int(row[(side + w) // 2 + 6]) - 128), 4)
        self.assertGreater(np.asarray(sent.convert("L"))[side // 2, side // 2 - 40:side // 2 + 40].std(), 2)   # ... and the photo's own texture between them

    def test_a_tall_photo_is_answered_in_canvas_fractions_and_mapped_back(self):
        """Measured on real pictures: asked for fractions of a tall photo the model divides x by the HEIGHT. On a square canvas both axes mean the same; the
        answer is mapped back to fractions of the photo (and cached so)."""
        tall = self.path(photo(600, 1200), "tall.jpg")                                   # on a 1200 canvas: the photo spans canvas x 0.25 - 0.75
        raw = dict(GOOD, focal_point={"x": 0.5, "y": 0.55}, bbox={"x0": 0.3, "y0": 0.3, "x1": 0.7, "y1": 0.85})
        t, r = self.analyze(ok(raw), img=tall)
        self.assertEqual(r["data"]["bbox"], {"x0": 0.1, "y0": 0.3, "x1": 0.9, "y1": 0.85})
        self.assertEqual(r["data"]["focal_point"], {"x": 0.5, "y": 0.55})
        self.assertIn("square", t.calls[0]["payload"]["messages"][1]["content"][0]["text"])        # the prompt says what the grey bars are
        t, again = self.analyze(img=tall)
        self.assertEqual((again["cached"], again["data"], t.calls), (True, r["data"], []))

    def test_a_point_off_the_photo_is_kept_on_it_and_a_square_photo_is_not_touched(self):
        m = {"w": 600, "h": 1200, "side": 1200, "ox": 300, "oy": 0}
        self.assertEqual(VS.unsquare_point(0.1, 0.5, m), (0.0, 0.5))
        self.assertEqual(VS.unsquare_point(0.9, 1.2, m), (1.0, 1.0))
        data = dict(GOOD)
        self.assertIs(VS.unsquare(data, {"w": 800, "h": 800, "side": 800, "ox": 0, "oy": 0}), data)
        out = VS.unsquare(dict(GOOD, bbox={"x0": 0.0, "y0": 0.3, "x1": 0.1, "y1": 0.85}, focal_point={"x": 0.5, "y": 0.5}), m)
        self.assertEqual((out["bbox"]["x0"], out["bbox"]["x1"] - out["bbox"]["x0"] >= VS.BOX_MIN), (0.0, True))
        self.assertTrue(out["bbox"]["x0"] <= out["focal_point"]["x"] <= out["bbox"]["x1"])

    def test_missing_key(self):
        del os.environ["GROQ_API_KEY"]
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(ok(GOOD))
        self.assertEqual(cm.exception.code, "missing_key")
        self.assertIn("GROQ_API_KEY", cm.exception.message)
        self.assertEqual(cm.exception.transport.calls, [])
        os.environ["GROQ_API_KEY"] = "   "
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(ok(GOOD))
        self.assertEqual(cm.exception.code, "missing_key")

    def test_cache_by_image_hash(self):
        t, first = self.analyze(ok(GOOD))
        files = self.files_under(self.cache)
        self.assertEqual(len(files), 1)
        self.assertTrue(os.path.basename(files[0]).startswith(first["image_sha256"]))
        del os.environ["GROQ_API_KEY"]                                                   # a cached photo needs no key and no call
        t, again = self.analyze(img=self.img)
        self.assertEqual((again["cached"], again["data"], t.calls), (True, GOOD, []))
        copy_of = os.path.join(self.tmp.name, "other-name.jpg")                          # same bytes, other name: still the same photo
        with open(self.img, "rb") as a, open(copy_of, "wb") as b:
            b.write(a.read())
        self.assertTrue(self.analyze(img=copy_of)[1]["cached"])
        os.environ["GROQ_API_KEY"] = KEY
        t, other = self.analyze(ok(GOOD), img=self.path(photo(1280, 960, seed=2), "different.jpg"))    # other pixels: a new call
        self.assertEqual((other["cached"], len(t.calls)), (False, 1))

    def test_cache_is_per_model_prompt_and_can_be_skipped(self):
        self.analyze(ok(GOOD))
        self.cfg["vision"]["model"] = "some/other-model"
        t, r = self.analyze(ok(GOOD))
        self.assertEqual((r["cached"], len(t.calls)), (False, 1))
        t, r = self.analyze(ok(GOOD), use_cache=False)
        self.assertEqual((r["cached"], len(t.calls)), (False, 1))
        self.cfg["vision"]["categories"] = dict(self.cfg["vision"]["categories"], cakes="cakes")
        self.assertEqual(self.analyze(ok(dict(GOOD, category="cakes")))[1]["cached"], False)

    def test_a_broken_cache_entry_is_asked_again(self):
        self.analyze(ok(GOOD))
        (path,) = self.files_under(self.cache)
        with open(path, "w") as f:
            f.write("{not json")
        t, r = self.analyze(ok(GOOD))
        self.assertEqual((r["cached"], len(t.calls)), (False, 1))

    def test_invalid_answer_is_asked_again_once(self):
        t, r = self.analyze(ok("here is the dish: yummy"), ok(GOOD))
        self.assertEqual((r["data"], len(t.calls), r["usage"]["calls"]), (GOOD, 2, 2))
        again = t.calls[1]["payload"]["messages"]
        self.assertEqual([m["role"] for m in again], ["system", "user", "assistant", "user"])
        self.assertIn("not valid", again[3]["content"])

    def test_two_invalid_answers_fail_cleanly_and_are_not_cached(self):
        bad = dict(GOOD, confidence=7)
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(ok(bad), ok(bad), ok(GOOD))
        self.assertEqual(cm.exception.code, "invalid_output")
        self.assertEqual(len(cm.exception.transport.calls), 2)                           # one retry, no more
        self.assertIn("confidence", cm.exception.message)
        self.assertEqual(self.files_under(self.cache), [])

    def test_wrapped_answers_are_read(self):
        for text in ("```json\n%s\n```" % json.dumps(GOOD), "<think>hmm, a platter</think>\n" + json.dumps(GOOD),
                     "Sure! " + json.dumps(GOOD) + " Hope it helps."):
            with self.subTest(text[:12]):
                self.assertEqual(VS.parse_answer(text, self.cfg)[0], GOOD)

    def test_schema_rejects_what_is_wrong(self):
        def mutated(**kw):
            d = copy.deepcopy(GOOD)
            d.update(kw)
            return d
        bad = {"is_food as text": mutated(is_food="yes"), "unknown category": mutated(category="pizza"),
               "confidence above 1": mutated(confidence=1.5), "confidence true": mutated(confidence=True),
               "confidence nan": mutated(confidence=float("nan")), "no colours": mutated(main_colors=[]),
               "six colours": mutated(main_colors=list("abcdef")), "colour not text": mutated(main_colors=[3]),
               "box upside down": mutated(bbox={"x0": .6, "y0": .3, "x1": .2, "y1": .8}),
               "box a dot": mutated(bbox={"x0": .5, "y0": .5, "x1": .5, "y1": .5}),
               "box outside": mutated(bbox={"x0": .1, "y0": .3, "x1": 1.4, "y1": .8}),
               "focal off the box": mutated(focal_point={"x": .02, "y": .95}), "focal missing y": mutated(focal_point={"x": .5}),
               "extra key": mutated(price="5000"), "long plating": mutated(plating="x" * 301), "issues not a list": mutated(quality_issues="blurry")}
        for name, d in bad.items():
            with self.subTest(name):
                data, _, errs = VS.parse_answer(json.dumps(d, allow_nan=True), self.cfg)
                self.assertIsNone(data)
                self.assertTrue(errs)
        missing = {k: v for k, v in GOOD.items() if k != "dish_name"}
        self.assertIn("missing", VS.parse_answer(json.dumps(missing), self.cfg)[2][0])
        for text in ("", "[]", "null", "{"):
            self.assertIsNone(VS.parse_answer(text, self.cfg)[0])

    def test_normalizing_is_noted(self):
        data, notes, errs = VS.parse_answer(json.dumps(dict(GOOD, is_food=False, dish_name="", category="grill",
                                                           quality_issues=["noisy", "blurry", "blurry", "noisy"])), self.cfg)
        self.assertEqual(errs, [])
        self.assertEqual((data["category"], data["quality_issues"]), ("unknown", ["other", "blurry"]))
        self.assertEqual(len(notes), 3)

    def test_categories_are_the_style_packs(self):
        with open(os.path.join(PY, "storyboard", "styles", "food.json"), encoding="utf8") as f:
            packs = json.load(f)["packs"]["known"]
        self.assertEqual(sorted(self.cfg["vision"]["categories"]), sorted(packs))
        self.assertEqual(VS.schema(self.cfg)["properties"]["category"]["enum"], packs + ["unknown"])

    def test_rate_limit_backs_off_then_works(self):
        t, r = self.analyze(status(429, {"retry-after": "2"}), status(429), ok(GOOD))
        self.assertEqual((r["data"], len(t.calls), self.sleeps), (GOOD, 3, [2.0, 4]))

    def test_a_long_retry_after_fails_at_once(self):
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(status(429, {"retry-after": "3000"}), ok(GOOD))
        self.assertEqual((cm.exception.code, len(cm.exception.transport.calls), self.sleeps), ("rate_limited", 1, []))
        self.assertIn("3000", cm.exception.message)

    def test_server_errors_give_up_after_the_attempts(self):
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(status(503), status(500), status(502), ok(GOOD))
        self.assertEqual((cm.exception.code, len(cm.exception.transport.calls), self.sleeps), ("unavailable", 3, [1.5, 4]))
        self.assertEqual(self.files_under(self.cache), [])

    def test_timeouts_and_dropped_connections(self):
        t, r = self.analyze(socket.timeout("slow"), urllib.error.URLError(socket.timeout("slow")), ok(GOOD))
        self.assertEqual((r["data"], self.sleeps), (GOOD, [1.5, 4]))
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(socket.timeout(), socket.timeout(), socket.timeout(), use_cache=False)
        self.assertEqual(cm.exception.code, "timeout")
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(urllib.error.URLError(ConnectionRefusedError("refused")), ConnectionResetError(), OSError("down"), use_cache=False)
        self.assertEqual(cm.exception.code, "network")

    def test_errors_that_do_not_heal_are_not_retried(self):
        for code, name in ((401, "auth"), (403, "auth"), (413, "too_large"), (400, "bad_request")):
            with self.subTest(code):
                with self.assertRaises(VS.VisionError) as cm:
                    self.analyze(status(code, message="no"), ok(GOOD))
                self.assertEqual((cm.exception.code, len(cm.exception.transport.calls)), (name, 1))
        self.assertEqual(self.sleeps, [])

    def test_unreadable_photo_is_not_sent(self):
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(ok(GOOD), img=self.write(b"not an image", "x.jpg"))
        self.assertEqual((cm.exception.code, cm.exception.transport.calls), ("image_unreadable", []))
        with self.assertRaises(VS.VisionError) as cm:
            self.analyze(ok(GOOD), img=os.path.join(self.tmp.name, "missing.jpg"))
        self.assertEqual(cm.exception.code, "image_unreadable")

    def test_the_key_never_leaves_the_header(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.analyze(ok(GOOD))
            for resp in ((status(400, message="invalid key %s for this model" % KEY),), (status(401, message=KEY),), (status(500),) * 3):
                with self.assertRaises(VS.VisionError) as cm:
                    self.analyze(*resp, use_cache=False)
                self.assertNotIn(KEY, cm.exception.message)
                self.assertNotIn(KEY, str(cm.exception))
        self.assertIn("[key]", VS.Groq._api_message(status(400, message="bad %s" % KEY)[2], KEY))
        self.assertNotIn(KEY, out.getvalue())
        for f in self.files_under(self.cache):
            self.assertNotIn(KEY, read(f))
        for f in ("vision_step.py", "check.py", "photo_check.py", "config.json", "config.py"):          # nor printed or logged by the code
            src = read(os.path.join(PY, "studio", f))
            self.assertNotRegex(src, r"print\([^)]*(key|KEY)", f)
            self.assertNotIn("gsk_", src)


# ---------------------------------------------------------------------------------------------------- the combined report

class CheckTests(VisionBase):
    def setUp(self):
        super().setUp()
        self.good = self.path(photo(1080, 1920), "good.jpg")

    def run_check(self, *responses, img=None, **kw):
        t = FakeGroq(*responses)
        return t, CHECK.run(img or self.good, self.cfg, transport=t, sleep=self.sleeps.append, **kw)

    def test_good_photo_gets_both_halves(self):
        t, r = self.run_check(ok(GOOD))
        self.assertEqual(set(r), {"file", "image_sha256", "overall", "photo_check", "vision"})
        self.assertEqual((r["overall"]["status"], r["photo_check"]["status"], r["vision"]["status"]), ("pass", "pass", "ok"))
        mapping = VS.prepare_canvas(read(self.good, "rb"), self.cfg["vision"])[1]            # (a tall photo: the model's fractions are of its square canvas)
        self.assertEqual((r["vision"]["data"], r["vision"]["cached"], len(t.calls)), (VS.unsquare(GOOD, mapping), False, 1))
        self.assertEqual(r["vision"]["crop_vs_subject"]["keeps"], 1.0)
        json.dumps(r)
        t, r = self.run_check()                                                          # the same photo again: from the cache
        self.assertEqual((r["vision"]["cached"], t.calls), (True, []))

    def test_failed_photo_skips_vision_unless_asked(self):
        small = self.path(photo(200, 200), "small.jpg")
        t, r = self.run_check(ok(GOOD), img=small)
        self.assertEqual((r["overall"]["status"], r["vision"]["status"], t.calls), ("fail", "skipped", []))
        self.assertIn("too small", r["overall"]["summary"])
        t, r = self.run_check(ok(GOOD), img=small, vision_anyway=True)
        self.assertEqual((r["vision"]["status"], len(t.calls)), ("ok", 1))
        t, r = self.run_check(ok(GOOD), vision=False)
        self.assertEqual((r["vision"]["status"], t.calls), ("skipped", []))
        missing = os.path.join(self.tmp.name, "gone.jpg")
        t, r = self.run_check(ok(GOOD), img=missing, vision_anyway=True)                 # nothing to send, and it says so
        self.assertEqual((r["photo_check"]["reasons"][0]["code"], r["vision"]["error"]["code"], r["image_sha256"]), ("file_missing", "image_unreadable", None))

    def test_vision_failure_is_reported_not_raised(self):
        t, r = self.run_check(status(500), status(500), status(500))
        self.assertEqual((r["vision"]["status"], r["vision"]["error"]["code"], r["overall"]["status"]), ("error", "unavailable", "warn"))
        self.assertIn("vision_unavailable", codes(r["overall"], "warn"))

    def test_what_the_vision_step_adds(self):
        t, r = self.run_check(ok(dict(GOOD, is_food=False, dish_name="", category="unknown")))
        self.assertIn("not_food", codes(r["overall"], "warn"))
        self.assertEqual(r["overall"]["status"], "warn")
        t, r = self.run_check(ok(dict(GOOD, confidence=0.2)), use_cache=False)
        self.assertIn("low_confidence", codes(r["overall"], "warn"))
        land = self.path(photo(1800, 1350, boxes=((.4, .3, .6, .7),)), "land.jpg")       # the check is happy with this photo ...
        box = dict(GOOD, bbox={"x0": .1, "y0": .2, "x1": .95, "y1": .8}, focal_point={"x": .12, "y": .5})   # ... the model sees a wide dish
        t, r = self.run_check(ok(box), img=land)
        self.assertEqual(r["photo_check"]["status"], "pass")
        self.assertEqual({"vision_crop_cuts", "vision_focal_outside"} - codes(r["overall"], "warn"), set())
        self.assertIn("50%", r["overall"]["summary"])

    def test_command_line(self):
        def main(*args, responses=()):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = CHECK.main(list(args), transport=FakeGroq(*responses), sleep=self.sleeps.append)
            return code, out.getvalue(), err.getvalue()
        code, out, _ = main(self.good, responses=[ok(GOOD)])
        self.assertEqual((code, json.loads(out)["overall"]["status"]), (0, "pass"))
        code, out, _ = main(self.good, "--no-vision")
        self.assertEqual((code, json.loads(out)["vision"]["status"]), (0, "skipped"))
        code, out, _ = main(self.path(photo(200, 200), "small.jpg"))
        self.assertEqual((code, json.loads(out)["overall"]["status"]), (1, "fail"))
        code, out, _ = main(self.path(photo(1080, 1920, seed=5), "other.jpg"), responses=[status(500)] * 3)
        self.assertEqual((code, json.loads(out)["vision"]["status"]), (2, "error"))
        del os.environ["GROQ_API_KEY"]
        code, out, _ = main(self.path(photo(1080, 1920, seed=6), "third.jpg"))
        self.assertEqual((code, json.loads(out)["vision"]["error"]["code"]), (2, "missing_key"))
        self.assertNotIn(KEY, out)
        code, _, err = main()
        self.assertEqual(code, 3)
        code, _, err = main(self.good, "--config", os.path.join(self.tmp.name, "nope.json"))
        self.assertEqual(code, 3)

    def test_the_cli_runs_as_a_module(self):
        import subprocess
        env = dict(os.environ, GROQ_API_KEY="", STUDIO_CACHE_DIR=self.cache)
        p = subprocess.run([sys.executable, "-m", "studio.check", self.good, "--no-vision"], cwd=PY, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["overall"]["status"], "pass")


if __name__ == "__main__":
    unittest.main()
