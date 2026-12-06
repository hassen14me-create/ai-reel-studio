# The local HTTP service (studio/service): every endpoint over a real socket on 127.0.0.1, the shared secret, the media folder's walls, uploads,
# the text checks, the photo check and cut-out reports, the render queue (the director's fallbacks reported, one worker, restarts) and one real
# render with an opening clip. Groq is a fake transport and the cut-out model a fake (as in the other suites): nothing reaches the network.
#   cd render-service/python && <venv python> -m unittest tests.test_service
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401
from PIL import Image  # noqa: E402
from studio import config as CFG, cutout as CUT, vision_step as VS  # noqa: E402
from studio.director import engine  # noqa: E402
from studio.service import media  # noqa: E402
from studio.service.api import Api  # noqa: E402
from studio.service.server import Server  # noqa: E402

from test_cutout import fake_model  # noqa: E402
from test_director import BARE, COPY, VISION  # noqa: E402
from test_opening import make_clip  # noqa: E402
from test_studio import KEY, ok, photo  # noqa: E402

SECRET = "test-secret-0123456789abcdef"


def vision_or_garbage(vision=VISION, plan_answer="this is not json"):
    """A Groq transport for the whole service: a call with an image gets the vision answer, any other (the director's plan) the plan answer."""
    calls = []

    def transport(url, headers, body, timeout):
        payload = json.loads(body)
        has_image = "image_url" in json.dumps(payload["messages"])
        calls.append("vision" if has_image else "plan")
        return ok(vision if has_image else plan_answer)
    transport.calls = calls
    return transport


class Base(unittest.TestCase):
    """A service on a free port, with its own media folder, state folder and caches."""
    transport = None
    vision = VISION

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        cls.settings = media.load()
        cls.settings.update(port=0, media_dir=os.path.join(d, "media"), state_dir=os.path.join(d, "state"))
        cls.cfg = CFG.load()
        cls.cfg["director"]["probe_step"] = 0.5
        cls.patches = [mock.patch.dict(os.environ, {"GROQ_API_KEY": KEY, "STUDIO_CACHE_DIR": os.path.join(d, "cache")}),
                       mock.patch.object(VS, "_urllib_transport", side_effect=AssertionError("a test reached the network")),
                       mock.patch.object(CUT, "run_model", fake_model())]
        for p in cls.patches:
            p.start()
        os.makedirs(cls.settings["media_dir"])
        cls.photo = os.path.join(cls.settings["media_dir"], "dish.jpg")
        photo(1400, 1400, boxes=((.25, .25, .75, .75),), bg=(120, 90, 60), fg=(200, 120, 60)).save(cls.photo, quality=92)
        cls.transport = vision_or_garbage(cls.vision)
        cls.api = Api(cls.settings, cls.cfg, transport=cls.transport, sleep=lambda s: None)
        cls.server = Server(cls.api, cls.settings, SECRET)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.api.close()
        for p in cls.patches:
            p.stop()
        cls.tmp.cleanup()

    def call(self, method, path, body=None, key=SECRET, raw=None, ctype="application/json"):
        data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
        headers = {"Content-Type": ctype, **({"X-Service-Key": key} if key is not None else {})}
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def multipart(self, fields=None, files=None):
        """(content type, body) of a multipart/form-data request: fields {name: text}, files [(name, file name, bytes)]."""
        b = uuid.uuid4().hex
        out = b""
        for k, v in (fields or {}).items():
            out += ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (b, k, v)).encode("utf-8")
        for name, fn, data in files or []:
            out += ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n' % (b, name, fn)).encode() + data + b"\r\n"
        return "multipart/form-data; boundary=%s" % b, out + ("--%s--\r\n" % b).encode()

    def put_media(self, name, img):
        path = os.path.join(self.settings["media_dir"], name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        img.save(path, quality=92)
        return path


class Wall(Base):
    """The secret, the routes, the media folder."""

    def test_no_key_and_a_wrong_key_get_401_and_the_right_one_does_not(self):
        self.assertEqual(self.call("GET", "/health", key=None)[0], 401)
        s, body = self.call("GET", "/health", key="wrong")
        self.assertEqual((s, body["error"]["code"]), (401, "unauthorized"))
        self.assertEqual(self.call("GET", "/health"), (200, {"ok": True}))

    def test_the_key_guards_every_endpoint(self):
        for m, p in (("GET", "/catalogue"), ("POST", "/photos/check"), ("POST", "/text/check"), ("POST", "/cutout"), ("POST", "/render"), ("GET", "/render/abc")):
            self.assertEqual(self.call(m, p, {} if m == "POST" else None, key=None)[0], 401, p)

    def test_the_service_will_not_start_without_a_secret_or_off_this_computer(self):
        with self.assertRaises(ValueError):
            Server(self.api, self.settings, "")
        with self.assertRaises(ValueError):
            Server(self.api, dict(self.settings, host="0.0.0.0"), SECRET)

    def test_unknown_paths_wrong_methods_and_bad_json(self):
        self.assertEqual(self.call("GET", "/nope")[1]["error"]["code"], "not_found")
        self.assertEqual(self.call("GET", "/text/check")[1]["error"]["code"], "method_not_allowed")
        s, body = self.call("POST", "/text/check", raw=b"{not json")
        self.assertEqual((s, body["error"]["code"]), (400, "bad_json"))
        self.assertEqual(self.call("POST", "/text/check", raw=b"[1]")[1]["error"]["code"], "bad_json")

    def test_a_path_must_be_inside_the_media_folder(self):
        outside = os.path.join(self.tmp.name, "secret.jpg")
        photo(300, 300).save(outside)
        for ref in ("../secret.jpg", outside, "..\\secret.jpg", "sub/../../secret.jpg"):
            s, body = self.call("POST", "/photos/check", {"photos": [ref]})
            self.assertEqual((s, body["error"]["code"]), (400, "path_outside_media"), ref)
        self.assertEqual(self.call("POST", "/photos/check", {"photos": ["missing.jpg"]})[1]["error"]["code"], "file_not_found")
        self.assertEqual(self.call("POST", "/photos/check", {"photos": [5]})[1]["error"]["code"], "bad_path")
        self.assertEqual(self.call("POST", "/photos/check", {})[1]["error"]["code"], "no_photos")

    def test_a_body_over_the_limit_is_refused(self):
        s = dict(self.settings, max_body_mb=0)
        with mock.patch.dict(self.server.settings, {"max_body_mb": 0}):
            self.assertEqual(self.call("POST", "/text/check", {"slot": "cta", "value": "x"})[1]["error"]["code"], "too_big")


class TextChecks(Base):
    def check(self, slot, value):
        s, body = self.call("POST", "/text/check", {"slot": slot, "value": value})
        self.assertEqual(s, 200)
        return body

    def test_a_good_line_is_ok_with_its_limit(self):
        self.assertEqual(self.check("cta", "اطلب هسه"), {"slot": "cta", "ok": True, "limit": 12, "count": 8, "unit": "characters"})

    def test_too_long_says_the_limit_and_the_count(self):
        r = self.check("cta", "اطلب هسه فورا الان جدا")
        self.assertEqual((r["ok"], r["code"], r["limit"], r["count"]), (False, "too_long", 12, 22))
        self.assertEqual(self.check("tagline", "ا" * 33)["code"], "too_long")
        self.assertEqual(self.check("offer", "ا" * 15)["limit"], 14)

    def test_a_letter_no_font_draws_is_refused_with_the_letter(self):
        r = self.check("tagline", "طعم 😀")
        self.assertEqual((r["ok"], r["code"], r["chars"]), (False, "glyph", ["😀"]))

    def test_the_headline_has_words_and_each_word_a_length(self):
        self.assertTrue(self.check("headline", "تمن ودجاج")["ok"])
        r = self.check("headline", "واحد اثنين ثلاثة اربعة خمسة")
        self.assertEqual((r["code"], r["limit"], r["count"]), ("too_many_words", 4, 5))
        r = self.check("headline", "كلمةطويلةجدا")
        self.assertEqual((r["code"], r["limit"], r["count"]), ("word_too_long", 10, 12))

    def test_a_price_needs_a_number(self):
        self.assertTrue(self.check("price", "٧٠٠٠ دينار")["ok"])
        self.assertEqual(self.check("price", "رخيص")["code"], "no_number")

    def test_the_end_card_lines_and_the_phone(self):
        self.assertTrue(self.check("address", "شارع الاستقلال، قرب الجسر")["ok"])
        self.assertTrue(self.check("phone", "0770 123 4567")["ok"])
        self.assertEqual(self.check("phone", "call me")["code"], "glyph")

    def test_bad_values(self):
        self.assertEqual(self.check("cta", 5)["code"], "not_text")
        self.assertEqual(self.check("cta", "a\nb")["code"], "not_one_line")
        self.assertEqual(self.check("cta", "   ")["code"], "empty")
        self.assertEqual(self.check("colour", "red")["code"], "unknown_slot")

    def test_several_at_once(self):
        s, body = self.call("POST", "/text/check", {"items": [{"slot": "cta", "value": "اطلب"}, {"slot": "cta", "value": "ا" * 20}, {"slot": "x", "value": "y"}]})
        self.assertEqual([r["ok"] for r in body["results"]], [True, False, False])
        self.assertEqual(self.call("POST", "/text/check", {"items": []})[1]["error"]["code"], "bad_items")

    def test_the_slot_limits_are_the_engines_own(self):
        from storyboard.timeline import load_style
        ch = load_style("food")["limits"]["chars"]
        self.assertEqual(self.check("shop_name", "ا" * 1)["limit"], 30)
        self.assertEqual((self.check("cta", "ا")["limit"], self.check("tagline", "ا")["limit"], self.check("address", "ا")["limit"]), (ch["cta"], ch["summary"], ch["info_line"]))


class CatalogueTests(Base):
    def test_the_catalogue_lists_kinds_slots_looks_moves_and_hooks(self):
        s, c = self.call("GET", "/catalogue")
        self.assertEqual(s, 200)
        self.assertEqual(set(c["kinds"]), {"dish_hero", "multi_shot", "menu_reel", "offer_push"})
        self.assertEqual({k for k, v in c["slots"].items() if v["required"]}, {"shop_name", "headline", "cta"})
        self.assertEqual(c["slots"]["cta"]["max_chars"], 12)
        self.assertEqual(c["slots"]["headline"]["max_words"], 4)
        self.assertEqual(set(c["packs"]), {"home", "grill", "sweets"})
        self.assertIn("kinetic", c["hooks"])
        self.assertIn("orbit", c["camera_moves"])
        self.assertEqual(c["looks"], ["photo", "cutout", "auto"])
        self.assertEqual((c["length"]["min"], c["length"]["max"]), (8, 40))
        self.assertIn("lantern_glow", c["packs"]["home"]["backgrounds"])
        self.assertEqual(c["opening_clip"]["hook_seconds"], [2.4, 4.5])


class PhotosCheck(Base):
    def test_one_photo_by_path_has_size_sharpness_cut_off_vision_and_the_cutout_gate(self):
        s, body = self.call("POST", "/photos/check", {"photos": ["dish.jpg"]})
        self.assertEqual(s, 200)
        p = body["photos"][0]
        self.assertEqual((p["file"], p["size"]["width"], p["size"]["orientation"]), ("dish.jpg", 1400, "square"))
        self.assertEqual(p["sharpness"]["status"], "ok")
        self.assertEqual(p["cut_off"]["cut_off"], False)
        self.assertEqual((p["vision"]["status"], p["vision"]["category"], p["vision"]["is_food"]), ("ok", "grill", True))
        self.assertTrue(p["cutout"]["ok"])
        self.assertEqual(p["cutout"]["codes"], [])
        self.assertIn(p["status"], ("pass", "warn"))
        self.assertTrue(all({"code", "level", "message"} == set(r) for r in p["reasons"]))

    def test_an_upload_is_checked_like_a_path(self):
        with open(self.photo, "rb") as f:
            ctype, body = self.multipart(files=[("photos", "up.jpg", f.read())])
        s, out = self.call("POST", "/photos/check", raw=body, ctype=ctype)
        self.assertEqual((s, out["photos"][0]["file"], out["photos"][0]["size"]["width"]), (200, "up.jpg", 1400))

    def test_a_small_photo_fails_with_codes_and_english_reasons_and_no_vision_call(self):
        self.put_media("tiny.jpg", photo(200, 200))
        before = len(self.transport.calls)
        p = self.call("POST", "/photos/check", {"photos": ["tiny.jpg"]})[1]["photos"][0]
        self.assertEqual(p["status"], "fail")
        self.assertIn("too_small", p["codes"])
        self.assertEqual(p["vision"]["status"], "skipped")
        self.assertIsNone(p["cutout"])
        self.assertEqual(len(self.transport.calls), before)
        self.assertTrue(all(isinstance(r["message"], str) and r["message"].isascii() for r in p["reasons"]))

    def test_a_blurry_photo_says_so(self):
        from PIL import ImageFilter
        self.put_media("blur.jpg", photo(1400, 1400).filter(ImageFilter.GaussianBlur(30)))
        p = self.call("POST", "/photos/check", {"photos": ["blur.jpg"], "cutout": False})[1]["photos"][0]
        self.assertIn(p["sharpness"]["status"], ("soft", "blurry"))
        self.assertIn(p["sharpness"]["status"], p["codes"])
        self.assertIsNone(p["cutout"])

    def test_a_dish_touching_the_edge_is_reported_cut_off(self):
        self.put_media("edge.jpg", photo(1400, 1400, boxes=((.0, .25, .75, .75),)))
        t = vision_or_garbage(dict(VISION, bbox={"x0": 0.0, "y0": 0.25, "x1": 0.75, "y1": 0.75}))
        api = Api(self.settings, self.cfg, transport=t, sleep=lambda s: None, worker=False)
        p = api.photos_check(__import__("studio.service.api", fromlist=["Request"]).Request({"photos": ["edge.jpg"]}))["photos"][0]
        self.assertEqual((p["cut_off"]["cut_off"], p["cut_off"]["edges"], p["cut_off"]["by"]), (True, ["left"], "vision_box"))

    def test_a_cutout_that_fails_the_gate_gives_codes(self):
        self.put_media("odd.jpg", photo(1400, 1400))
        with mock.patch.object(CUT, "run_model", fake_model((.45, .45, .5, .5))):
            p = self.call("POST", "/photos/check", {"photos": ["odd.jpg"]})[1]["photos"][0]
        self.assertFalse(p["cutout"]["ok"])
        self.assertIn("cutout_too_small", p["cutout"]["codes"])
        self.assertTrue(p["cutout"]["reasons"][0]["message"])

    def test_more_photos_than_a_video_takes_is_refused(self):
        s, body = self.call("POST", "/photos/check", {"photos": ["dish.jpg"] * 12})
        self.assertEqual((s, body["error"]["code"]), (400, "too_many_photos"))

    def test_vision_down_is_reported_not_raised(self):
        self.put_media("novision.jpg", photo(1400, 1400, seed=11))                  # (a photo of its own: a cached answer would hide the failure)
        t = lambda *a: (500, {}, b"{}")
        api = Api(self.settings, self.cfg, transport=t, sleep=lambda s: None, worker=False)
        p = api.photos_check(__import__("studio.service.api", fromlist=["Request"]).Request({"photos": ["novision.jpg"], "cutout": False}))["photos"][0]
        self.assertEqual(p["vision"]["status"], "error")
        self.assertIn("vision_unavailable", p["codes"])


class CutoutTests(Base):
    def test_a_cutout_png_and_a_backup_frame_with_a_code_background(self):
        s, c = self.call("POST", "/cutout", {"photo": "dish.jpg", "pack": "grill", "bg": "ember_floor"})
        self.assertEqual(s, 200)
        self.assertTrue(c["ok"])
        cut = Image.open(c["cutout"]["path"])
        self.assertEqual(cut.mode, "RGBA")
        self.assertEqual(cut.size, (c["cutout"]["width"], c["cutout"]["height"]))
        self.assertEqual(c["cutout"]["rel"][:8], "renders/")
        back = Image.open(c["backup"]["path"])
        self.assertEqual(back.size, (1080, 1920))                                    # a frame of the video's own size
        self.assertEqual((c["backup"]["width"], c["backup"]["height"]), (1080, 1920))
        self.assertEqual((c["backup"]["pack"], c["backup"]["bg"]), ("grill", "ember_floor"))

    def test_an_upload_works_and_the_default_background_is_the_packs_first(self):
        with open(self.photo, "rb") as f:
            ctype, body = self.multipart(fields={"pack": json.dumps("sweets")}, files=[("photo", "up.jpg", f.read())])
        s, c = self.call("POST", "/cutout", raw=body, ctype=ctype)
        self.assertEqual((s, c["ok"], c["backup"]["pack"]), (200, True, "sweets"))

    def test_a_bad_cutout_says_no_with_codes_and_writes_no_file(self):
        self.put_media("odd2.jpg", photo(1400, 1400, seed=7))                       # (the cut-out cache is by photo: a mock that differs needs its own)
        with mock.patch.object(CUT, "run_model", fake_model((.45, .45, .5, .5))):
            s, c = self.call("POST", "/cutout", {"photo": "odd2.jpg", "vision": False})
        self.assertEqual((s, c["ok"]), (200, False))
        self.assertIn("cutout_too_small", c["codes"])
        self.assertNotIn("cutout", c)

    def test_bad_arguments(self):
        self.assertEqual(self.call("POST", "/cutout", {})[1]["error"]["code"], "no_photo")
        self.assertEqual(self.call("POST", "/cutout", {"photo": "dish.jpg", "pack": "pizza"})[1]["error"]["code"], "bad_pack")
        self.assertEqual(self.call("POST", "/cutout", {"photo": "dish.jpg", "bg": "nope"})[1]["error"]["code"], "bad_background")


class Helpers(Base):
    """POST /photos/fit and POST /media/folder: what n8n's file node cannot do itself."""

    def test_a_photo_that_already_fits_is_left_alone(self):
        self.put_media("fit/ok.jpg", photo(1000, 1200))
        s, r = self.call("POST", "/photos/fit", {"photo": "fit/ok.jpg"})
        self.assertEqual((s, r["changed"], r["rel"], r["width"], r["height"]), (200, False, "fit/ok.jpg", 1000, 1200))

    def test_a_big_photo_shrinks_to_the_longest_side_and_the_original_stays(self):
        original = self.put_media("fit/big.jpg", photo(4000, 3000))
        s, r = self.call("POST", "/photos/fit", {"photo": "fit/big.jpg"})
        self.assertEqual((s, r["changed"], r["rel"], r["width"], r["height"]), (200, True, "fit/big-fit.jpg", 2048, 1536))
        self.assertTrue(os.path.isfile(r["path"]))
        with Image.open(original) as im:
            self.assertEqual(im.size, (4000, 3000))

    def test_a_sideways_phone_photo_is_turned_upright(self):
        exif = Image.Exif()
        exif[0x0112] = 6                                          # "turn 90 degrees to show": what a phone writes
        path = os.path.join(self.settings["media_dir"], "fit-side.jpg")
        photo(800, 600).save(path, quality=92, exif=exif)
        s, r = self.call("POST", "/photos/fit", {"photo": "fit-side.jpg"})
        self.assertEqual((s, r["changed"], r["width"], r["height"]), (200, True, 600, 800))

    def test_a_transparent_png_becomes_a_jpeg_on_white(self):
        path = os.path.join(self.settings["media_dir"], "fit-alpha.png")
        Image.new("RGBA", (500, 500), (0, 0, 0, 0)).save(path)
        s, r = self.call("POST", "/photos/fit", {"photo": "fit-alpha.png"})
        self.assertEqual((s, r["changed"]), (200, True))
        with Image.open(r["path"]) as im:
            self.assertEqual((im.format, im.mode), ("JPEG", "RGB"))
            self.assertGreater(im.getpixel((10, 10))[0], 250)

    def test_a_file_that_is_no_picture_is_refused(self):
        with open(os.path.join(self.settings["media_dir"], "fit-bad.jpg"), "wb") as f:
            f.write(b"not a picture")
        s, r = self.call("POST", "/photos/fit", {"photo": "fit-bad.jpg"})
        self.assertEqual((s, r["error"]["code"]), (400, "unreadable"))

    def test_a_folder_is_made_inside_the_media_folder_and_again_is_fine(self):
        for _ in range(2):
            s, r = self.call("POST", "/media/folder", {"folder": "shop-1"})
            self.assertEqual((s, r["rel"]), (200, "shop-1"))
        self.assertTrue(os.path.isdir(os.path.join(self.settings["media_dir"], "shop-1")))

    def test_a_folder_outside_the_media_folder_is_refused(self):
        for bad in ("../out", os.path.join(self.tmp.name, "elsewhere")):
            s, r = self.call("POST", "/media/folder", {"folder": bad})
            self.assertEqual((s, r["error"]["code"]), (400, "path_outside_media"))
        s, r = self.call("POST", "/media/folder", {"folder": ""})
        self.assertEqual((s, r["error"]["code"]), (400, "bad_path"))


class EngineInput(Base):
    """A picture close to 9:16 reaches the plan as 1080 x 1920 (the director's plan fits some widths and refuses their neighbours: 1072 and 1152 wide were refused, 1080
    and 1088 planned, for one dish); every other picture is left exactly as it is. Only the service's input path changes: the engine and the director are as they were."""

    def setUp(self):
        self.seen, self.names = [], []

        def fake_render(directory, name, out_root, photo, workers=None):
            self.seen.append(photo)
            self.names.append(name)
            out = os.path.join(out_root, name)
            os.makedirs(out, exist_ok=True)
            open(os.path.join(out, "video.mp4"), "wb").write(b"mp4")
            return out
        p = mock.patch.object(engine, "render", fake_render)
        p.start()
        self.addCleanup(p.stop)
        self.folder = tempfile.mkdtemp(dir=self.tmp.name)

    @staticmethod
    def size(path):
        with Image.open(path) as im:
            return im.size

    def wait(self, jid, timeout=120):
        end = time.time() + timeout
        while time.time() < end:
            s, st = self.call("GET", "/render/" + jid)
            if st["status"] in ("done", "failed", "refused"):
                return st
            time.sleep(0.1)
        self.fail("the job did not finish")

    def test_the_widths_the_director_refused_come_out_1080_by_1920_and_the_original_stays(self):
        for w, h in ((1072, 1920), (1088, 1920), (1152, 2048), (1040, 1849), (1100, 1956)):
            path = self.put_media("in/w%d.jpg" % w, photo(w, h))
            out, note = self.api._for_engine(path, self.folder)
            self.assertEqual(self.size(out), (1080, 1920), w)
            self.assertEqual(os.path.dirname(out), self.folder)
            self.assertNotEqual(out, path)
            self.assertEqual(self.size(path), (w, h))                       # the original is never touched
            self.assertEqual((note["from"], note["to"]), ([w, h], [1080, 1920]))
            with Image.open(out) as im:
                self.assertEqual((im.format, im.mode), ("JPEG", "RGB"))

    def test_a_picture_a_little_off_9_16_keeps_its_middle_and_loses_only_the_excess(self):
        wide = np.zeros((1920, 1150, 3), np.uint8)
        wide[:, :35] = (0, 255, 0)                                          # the columns the crop takes off the left
        wide[:, 1115:] = (0, 255, 0)                                        # and the right
        wide[:, 500:650] = (255, 0, 0)                                      # the middle
        out, _ = self.api._for_engine(self.put_media("in/wide.png", Image.fromarray(wide)), self.folder)
        with Image.open(out) as im:
            self.assertEqual(im.size, (1080, 1920))
            self.assertGreater(im.getpixel((540 - 35 + 100, 960))[0], 200)      # the red band is where it was, less the 35 columns
            self.assertLess(im.getpixel((2, 960))[1], 100)                      # no green at the new edge
        tall = np.zeros((1990, 1080, 3), np.uint8)
        tall[:35] = (0, 255, 0)
        tall[-35:] = (0, 255, 0)
        out, _ = self.api._for_engine(self.put_media("in/tall.png", Image.fromarray(tall)), self.folder)
        with Image.open(out) as im:
            self.assertEqual(im.size, (1080, 1920))
            self.assertLess(im.getpixel((540, 2))[1], 100)
            self.assertLess(im.getpixel((540, 1917))[1], 100)

    def test_a_big_picture_close_to_9_16_is_scaled_down_to_the_frame(self):
        out, note = self.api._for_engine(self.put_media("in/big.jpg", photo(1440, 2560)), self.folder)
        self.assertEqual((self.size(out), note["from"]), ((1080, 1920), [1440, 2560]))

    def test_any_other_picture_is_left_alone(self):
        text = os.path.join(self.settings["media_dir"], "in", "not-a-picture.jpg")
        os.makedirs(os.path.dirname(text), exist_ok=True)
        open(text, "wb").write(b"not a picture")
        for name, img in (("3x4", photo(1500, 2000)), ("small", photo(720, 1280)), ("exact", photo(1080, 1920)), ("off", photo(1080, 1500)),
                          ("landscape", photo(1920, 1080)), ("square", photo(1375, 1376))):
            path = self.put_media("in/%s.jpg" % name, img)
            self.assertEqual(self.api._for_engine(path, self.folder), (path, None), name)
        self.assertEqual(self.api._for_engine(text, self.folder), (text, None))
        self.assertEqual(os.listdir(self.folder), [])                       # nothing was written

    def test_a_transparent_png_becomes_white_not_black(self):
        path = os.path.join(self.settings["media_dir"], "in", "alpha.png")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.new("RGBA", (1100, 1956), (0, 0, 0, 0)).save(path)
        out, _ = self.api._for_engine(path, self.folder)
        with Image.open(out) as im:
            self.assertEqual(im.mode, "RGB")
            self.assertGreater(im.getpixel((10, 10))[0], 250)

    def test_the_job_plans_the_prepared_picture_and_says_so(self):
        for w, h in ((1072, 1920), (1088, 1920), (1152, 2048)):
            rel = "in/job%d.jpg" % w
            self.put_media(rel, photo(w, h))
            r = self.call("POST", "/render", {"copy": COPY, "photos": [rel], "use_llm": False, "choices": {"length": 20}})[1]
            st = self.wait(r["id"])
            self.assertEqual(st["status"], "done", st)
            self.assertEqual(self.size(self.seen[-1]), (1080, 1920), w)
            self.assertEqual([(p["file"], p["from"], p["to"]) for p in st["prepared"]], [("job%d.jpg" % w, [w, h], [1080, 1920])])
            self.assertEqual(self.size(os.path.join(self.settings["media_dir"], rel)), (w, h))

    def test_a_video_of_several_pictures_is_rendered_under_a_name_the_render_tool_takes(self):
        # the director names it <stem>+<n>-<pack>-multi-<source>; the Node tool takes [\w.-]{1,64} (the live failure: "--name: letters, digits, . _ - only")
        rels = []
        for i in range(3):
            rels.append("in/multi%d.jpg" % i)
            self.put_media(rels[-1], photo(1088, 1920))
        r = self.call("POST", "/render", {"copy": COPY, "photos": rels, "use_llm": False, "choices": {"length": 20, "kind": "menu_reel", "pack": "grill"}})[1]
        st = self.wait(r["id"])
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(len(self.names), 1)
        self.assertRegex(self.names[0], r"^[A-Za-z0-9_.\-]{1,64}$")
        self.assertIn("multi0", self.names[0])                                     # still the director's name, only made safe
        self.assertTrue(os.path.isfile(st["video"]))

    def test_a_3_by_4_photo_goes_through_as_it_always_did(self):
        path = self.put_media("in/dish34.jpg", photo(1500, 2000))
        r = self.call("POST", "/render", {"copy": COPY, "photos": ["in/dish34.jpg"], "use_llm": False, "choices": {"length": 20}})[1]
        st = self.wait(r["id"])
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(st["prepared"], [])
        self.assertEqual(os.path.realpath(self.seen[-1]), os.path.realpath(path))
        self.assertEqual(self.size(self.seen[-1]), (1500, 2000))


class Jobs(Base):
    """The render queue and what a finished job says. The engine's render (the Node tool) is a fake here; RenderWithClip runs the real one."""

    def setUp(self):
        self.rendered = []
        self.order = []

        def fake_render(directory, name, out_root, photo, workers=None):
            self.order.append(name)
            time.sleep(0.05)
            out = os.path.join(out_root, name)
            os.makedirs(out, exist_ok=True)
            open(os.path.join(out, "video.mp4"), "wb").write(b"mp4")
            self.rendered.append(directory)
            return out
        p = mock.patch.object(engine, "render", fake_render)
        p.start()
        self.addCleanup(p.stop)

    def post(self, **kw):
        body = {"copy": COPY, "photos": ["dish.jpg"], "use_llm": False, "choices": {"length": 20}}
        body.update(kw)
        s, r = self.call("POST", "/render", body)
        self.assertEqual(s, 202, r)
        return r

    def wait(self, jid, timeout=120):
        end = time.time() + timeout
        while time.time() < end:
            s, st = self.call("GET", "/render/" + jid)
            if st["status"] in ("done", "failed", "refused"):
                return st
            time.sleep(0.1)
        self.fail("the job did not finish")

    def test_a_render_is_queued_then_done_with_the_video_path_and_the_plan(self):
        r = self.post()
        self.assertEqual((r["status"], r["position"]), ("queued", 1))
        st = self.wait(r["id"])
        self.assertEqual(st["status"], "done", st)
        self.assertTrue(os.path.isfile(st["video"]))
        self.assertEqual(st["video_rel"], "renders/%s/video.mp4" % r["id"])
        self.assertEqual(st["plan"]["source"], "baseline")
        self.assertEqual((st["plan"]["pack"], st["plan"]["look"], st["plan"]["kind"]), ("grill", "photo", "dish_hero"))
        self.assertEqual(st["plan"]["opening"]["used"], False)
        self.assertTrue(st["plan"]["scenes"][0].startswith("hook"))
        self.assertEqual(json.load(open(st["storyboard"], encoding="utf-8"))["version"], 2)      # one photo, no clip: the classic video

    def test_a_finished_job_has_four_key_frames_across_the_real_video(self):
        real = make_clip(os.path.join(self.tmp.name, "real.mp4"), 4)

        def fake_render(directory, name, out_root, photo, workers=None):
            out = os.path.join(out_root, name)
            os.makedirs(out, exist_ok=True)
            shutil.copyfile(real, os.path.join(out, "video.mp4"))
            return out
        with mock.patch.object(engine, "render", fake_render):
            st = self.wait(self.post()["id"])
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(len(st["key_frames"]), 4)
        self.assertEqual(len(set(st["key_frames"])), 4)
        for f in st["key_frames"]:
            self.assertEqual(os.path.dirname(f), os.path.dirname(st["video"]))
            with Image.open(f) as im:
                self.assertEqual((im.format, im.width), ("JPEG", 540))

    def test_a_video_that_cannot_be_read_gives_no_key_frames_and_the_job_is_still_done(self):
        st = self.wait(self.post()["id"])                         # (the fake render above writes bytes that are not a video)
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(st["key_frames"], [])

    def test_the_director_fallback_is_reported_when_the_model_gives_nonsense(self):
        r = self.post(use_llm=True, choices={"length": 20})
        st = self.wait(r["id"])
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(st["plan"]["source"], "fallback")
        self.assertTrue(st["plan"]["fallback_reason"])
        self.assertTrue(any("baseline" in w.lower() or "fell back" in w.lower() or "plan" in w.lower() for w in st["warnings"]), st["warnings"])

    def test_choices_the_catalogue_refuses_are_not_used_and_the_warning_says_so(self):
        r = self.post(choices={"length": 20, "hook": "wobble", "moves": ["push"]})
        st = self.wait(r["id"])
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(st["plan"]["choices"]["source"], "fallback")
        self.assertIn("requested choices were not used", st["warnings"][0])
        self.assertIn("hook: wobble", st["warnings"][0])

    def test_choices_that_fit_are_used(self):
        r = self.post(choices={"length": 20, "kind": "multi_shot", "hook": "pop", "transition": "flash"})
        st = self.wait(r["id"])
        self.assertEqual(st["status"], "done", st)
        self.assertEqual(st["plan"]["choices"]["source"], "caller")
        self.assertEqual(st["plan"]["choices"]["used"]["hook"], "pop")
        self.assertEqual(st["plan"]["choices"]["used"]["transitions"], ["flash"])

    def test_a_clip_the_plan_cannot_take_is_left_out_and_reported(self):
        short = make_clip(os.path.join(self.settings["media_dir"], "short.mp4"), 1.5)
        st = self.wait(self.post(clip="short.mp4")["id"])
        self.assertEqual(st["status"], "done", st)
        self.assertFalse(st["plan"]["opening"]["used"])
        self.assertIn("opening clip was not used", st["warnings"][0])

    def test_a_refusal_of_the_director_is_a_refused_job_with_its_code(self):
        self.put_media("boot.jpg", photo(1400, 1400, seed=9))                       # (the vision cache is by photo too)
        t = vision_or_garbage(dict(VISION, is_food=False, category="unknown"))
        api = Api(self.settings, self.cfg, transport=t, sleep=lambda s: None, worker=False)
        from studio.service.api import Request
        jid = api.render(Request({"copy": COPY, "photos": ["boot.jpg"], "use_llm": False}))["id"]
        api.queue.clear()
        api.run_job(jid)
        st = api.render_status(jid)
        self.assertEqual((st["status"], st["refusal"]["code"]), ("refused", "not_food"))

    def test_a_render_that_breaks_is_a_failed_job_and_the_service_goes_on(self):
        with mock.patch.object(engine, "render", side_effect=RuntimeError("the render failed (exit 1): boom")):
            st = self.wait(self.post()["id"])
        self.assertEqual((st["status"], st["error"]["code"]), ("failed", "render_failed"))
        self.assertIn("boom", st["error"]["message"])
        self.assertEqual(self.call("GET", "/health")[0], 200)

    def test_one_worker_runs_the_jobs_in_order(self):
        ids = [self.post(choices={"length": 20 + i})["id"] for i in range(3)]
        states = [self.wait(i) for i in ids]
        self.assertEqual([s["status"] for s in states], ["done"] * 3)
        self.assertEqual(len(self.order), 3)
        self.assertEqual([s["finished"] for s in states], sorted(s["finished"] for s in states))

    def test_bad_requests_are_400_before_anything_is_queued(self):
        for body, code in (({"photos": ["dish.jpg"]}, "no_copy"),
                           ({"copy": {"shop_name": "x"}, "photos": ["dish.jpg"], "use_llm": False}, "missing_text"),       # (with the AI on, the director writes the headline and the button text)
                           ({"copy": {"headline": "x", "cta": "y"}, "photos": ["dish.jpg"]}, "missing_text"),              # (the shop's name is the one thing it never writes)
                           ({"copy": dict(BARE, cta="ا" * 20), "photos": ["dish.jpg"]}, "text_too_long"),
                           ({"copy": BARE, "photos": ["dish.jpg"], "choices": {"length": 99}}, "bad_length"),
                           ({"copy": BARE, "photos": ["dish.jpg"], "choices": {"look": "x"}}, "bad_look"),
                           ({"copy": BARE, "photos": ["dish.jpg"], "choices": {"pack": "x"}}, "bad_pack"),
                           ({"copy": BARE, "photos": ["dish.jpg"], "choices": {"colour": "x"}}, "bad_choices"),
                           ({"copy": BARE, "photos": ["nope.jpg"]}, "file_not_found"),
                           ({"copy": BARE, "photos": ["dish.jpg"], "clip": "dish.jpg"}, "bad_clip"),
                           ({"copy": BARE, "photos": ["dish.jpg"], "clip": "../x.mp4"}, "path_outside_media")):
            s, r = self.call("POST", "/render", body)
            self.assertEqual((s >= 400, r["error"]["code"]), (True, code), body)
        self.assertEqual(self.call("GET", "/render/20200101-000000-aaaaaa")[1]["error"]["code"], "job_not_found")

    def test_photos_may_be_uploaded_with_the_rest_in_a_spec_field(self):
        with open(self.photo, "rb") as f:
            ctype, body = self.multipart(fields={"spec": json.dumps({"copy": COPY, "use_llm": False})}, files=[("photos", "up.jpg", f.read())])
        s, r = self.call("POST", "/render", raw=body, ctype=ctype)
        self.assertEqual(s, 202, r)
        self.assertEqual(self.wait(r["id"])["status"], "done")

    def test_a_job_that_was_running_when_the_service_stopped_says_so_afterwards(self):
        jid = "20200101-000000-dead01"
        d = os.path.join(self.api.jobs_dir, jid)
        os.makedirs(d)
        json.dump({"id": jid, "status": "running", "step": "render", "created": "x", "finished": None, "spec": {}, "result": None}, open(os.path.join(d, "job.json"), "w"))
        api = Api(self.settings, self.cfg, transport=self.transport, sleep=lambda s: None, worker=False)
        st = api.render_status(jid)
        self.assertEqual((st["status"], st["error"]["code"]), ("failed", "service_restarted"))


class RenderWithClip(Base):
    """One real render through the service: photo + opening clip -> the video, its first frames from the clip."""

    def test_a_real_video_with_the_clip_as_its_opening(self):
        make_clip(os.path.join(self.settings["media_dir"], "open.mp4"), 5)
        s, r = self.call("POST", "/render", {"copy": COPY, "photos": ["dish.jpg"], "clip": "open.mp4", "use_llm": False, "choices": {"length": 12}})
        self.assertEqual(s, 202, r)
        end = time.time() + 900
        while time.time() < end:
            st = self.call("GET", "/render/" + r["id"])[1]
            if st["status"] in ("done", "failed", "refused"):
                break
            time.sleep(2)
        self.assertEqual(st["status"], "done", st)
        self.assertTrue(st["plan"]["opening"]["used"], st["warnings"])
        import subprocess
        info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,codec_type", "-show_entries", "format=duration", "-of", "json", st["video"]],
                              capture_output=True, text=True).stdout
        j = json.loads(info)
        v = next(x for x in j["streams"] if x["codec_type"] == "video")
        self.assertEqual((v["width"], v["height"]), (1080, 1920))
        self.assertAlmostEqual(float(j["format"]["duration"]), 12, delta=2)
        frame = os.path.join(self.tmp.name, "f.png")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.8", "-i", st["video"], "-frames:v", "1", frame], check=True)
        import numpy as np
        a = np.asarray(Image.open(frame).convert("RGB"), float)
        red, green, blue = a[:, :, 0].mean(), a[:, :, 1].mean(), a[:, :, 2].mean()
        self.assertGreater(min(red, blue), 2 * green, "the first second is the magenta clip, got %s" % [red, green, blue])
        self.assertEqual(json.load(open(st["storyboard"], encoding="utf-8"))["version"], 6)


if __name__ == "__main__":
    unittest.main()
