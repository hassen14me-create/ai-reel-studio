# The endpoints, as plain functions of a parsed request (server.py is the HTTP around them; tests call them with or without it). Every answer is a
# JSON-able dict; every refusal an ApiError (status, short machine code, English reason). The engine and the director are used as they are.
#   photos_check(req)  POST /photos/check     catalogue()  GET /catalogue     text_check(req)  POST /text/check
#   cutout(req)        POST /cutout           render(req)  POST /render       render_status(id)  GET /render/{id}
#   media_folder(req)  POST /media/folder     photos_fit(req)  POST /photos/fit
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid

from storyboard import catalogue as CAT
from storyboard import clip as CLIP
from storyboard import stage as ST
from storyboard.gfx import undrawable
from storyboard.photo import PhotoError
from storyboard.timeline import INFO_SLOTS, info_unsafe, load_style

from .. import check as CHECK
from .. import config as cfgmod
from .. import cutout as CUT
from ..director import DirectorRefusal, direct, engine, write_outputs
from ..director import text as T
from ..director.core import CUTOUT_WHY
from .media import ApiError, Media, save_upload

LOOKS = ("photo", "cutout", "auto")
EDGE = 0.012                                        # a dish box this near the photo's edge is cut off by it
FIT_SIDE = 2048                                     # the image model takes 384-2048 px a side, 10 MB at most, no alpha
FIT_BYTES = 10 * 1024 * 1024
KEY_FRAMES = 4                                      # stills across a finished video, for a reviewer
KEY_FRAME_WIDTH = 540
ENGINE_W, ENGINE_H = 1080, 1920                     # the engine's frame: a picture of this size plans the same way every time
ENGINE_ASPECT_TOLERANCE = 0.08                      # a picture whose width / height is within this share of 9:16 is "close to 9:16"
ENGINE_MIN_WIDTH = 960                              # narrower is left to the director's own too-small handling (enlarging it more than 12.5 percent would only look soft)


class Request:
    """What a handler is given: the JSON body (for multipart, its text fields) and the uploaded files by field name, {field: [(file name, path)]}."""

    def __init__(self, json_body=None, files=None):
        self.json, self.files = json_body if json_body is not None else {}, files or {}


def _obj(req):
    if not isinstance(req.json, dict):
        raise ApiError(400, "bad_json", "the body must be a JSON object")
    return req.json


def _reasons(cfg, reasons):
    return [{"code": c, "message": cfgmod.message(cfg, CUTOUT_WHY[c], **{k: v for k, v in vals.items() if k != "error"})} for c, vals in reasons]


class Api:
    def __init__(self, settings, cfg=None, transport=None, sleep=None, worker=True):
        """settings: media.load(); cfg: the studio config (studio/config.json); transport/sleep: the Groq client's (tests give fakes)."""
        self.settings, self.cfg = settings, cfg or cfgmod.load()
        self.media = Media(settings)
        self.kw = {k: v for k, v in (("transport", transport), ("sleep", sleep)) if v is not None}
        self.cutout_lock = threading.Lock()
        self.jobs, self.jobs_lock = {}, threading.Lock()
        self.jobs_dir = os.path.join(self.media.state, "jobs")
        os.makedirs(self.jobs_dir, exist_ok=True)
        self._restore()
        self.queue = []
        self.wake = threading.Condition()
        self.stopping = False
        self.thread = None
        if worker:
            self.thread = threading.Thread(target=self._worker, name="render-worker", daemon=True)
            self.thread.start()

    def close(self):
        with self.wake:
            self.stopping = True
            self.wake.notify_all()

    # ---------- input ----------
    def _photo_refs(self, req, key="photos"):
        """[(name, real path)] of the photos of a request: uploads (field "photos") or paths in the media folder (JSON "photos": ["a.jpg", {"path": "b.jpg"}])."""
        refs = []
        for name, path in req.files.get(key, []):
            refs.append((name, path))
        listed = _obj(req).get(key)
        if listed is not None:
            if not isinstance(listed, list):
                raise ApiError(400, "bad_photos", "%s: a list of paths inside the media folder" % key)
            for i, x in enumerate(listed):
                ref = x.get("path") if isinstance(x, dict) else x
                refs.append((os.path.basename(str(ref)), self.media.resolve(ref, "%s[%d]" % (key, i))))
        if not refs:
            raise ApiError(400, "no_photos", "send photos: uploads in the field %s, or \"%s\": [paths inside the media folder]" % (key, key))
        return refs

    # ---------- POST /photos/check ----------
    def photos_check(self, req):
        refs = self._photo_refs(req)
        most = CAT.max_photos()
        if len(refs) > most:
            raise ApiError(400, "too_many_photos", "%d photos is more than a video can use (at most %d)" % (len(refs), most), count=len(refs), max=most)
        with_cutout = _obj(req).get("cutout", True) is not False
        return {"photos": [self._check_one(name, path, with_cutout) for name, path in refs]}

    def _check_one(self, name, path, with_cutout):
        cfg = self.cfg
        r = CHECK.run(path, cfg, **self.kw)
        pc, vis, overall = r["photo_check"], r["vision"], r["overall"]
        m = pc["metrics"]
        codes = [x["code"] for x in overall["reasons"]]
        sharp = "blurry" if "blurry" in codes else "soft" if "soft" in codes else "ok" if "blur_score" in m else None
        data = vis.get("data") if vis.get("status") == "ok" else None
        edges = []
        if data:
            b = data["bbox"]
            edges = [e for e, hit in (("left", b["x0"] <= EDGE), ("top", b["y0"] <= EDGE), ("right", b["x1"] >= 1 - EDGE), ("bottom", b["y1"] >= 1 - EDGE)) if hit]
        out = {"file": name, "status": overall["status"], "summary": overall["summary"],
               "size": {k: m[k] for k in ("width", "height", "orientation") if k in m},
               "sharpness": {"status": sharp, "score": m.get("blur_score")},
               "cut_off": {"cut_off": bool(edges), "edges": edges, "by": "vision_box" if edges else None,
                           "crop_9x16_keeps": (vis.get("crop_vs_subject") or {}).get("keeps")},
               "vision": ({"status": "ok", "model": vis["model"], "cached": vis["cached"], **vis["data"]} if data else
                          {"status": vis["status"], **({"code": vis["error"]["code"], "message": vis["error"]["message"]} if vis.get("error") else {"message": vis.get("reason")})}),
               "reasons": [{"code": x["code"], "level": x["level"], "message": x["message"]} for x in overall["reasons"]],
               "codes": codes, "cutout": None}
        if with_cutout and pc["status"] != "fail":
            with self.cutout_lock:
                c = CUT.cut(path, cfg, vision=data, out_dir=os.path.join(self.media.state, "cutout"))
            ccodes = [x[0] for x in c["reasons"]]
            out["cutout"] = {"ok": c["ok"], "codes": ccodes, "reasons": _reasons(cfg, c["reasons"]), "coverage": (c["metrics"] or {}).get("coverage"),
                             "frame_touch": (c["metrics"] or {}).get("frame_touch"), "seconds": c["seconds"]}
            if "cutout_touches_frame" in ccodes and not edges:
                out["cut_off"].update(cut_off=True, by="cutout")
        return out

    # ---------- POST /photos/fit ----------
    def photos_fit(self, req):
        """A photo as the image model can take it: upright, a JPEG, at most FIT_SIDE a side. A photo that is already so is left alone (changed: false);
        else the result is written next to it as <name>-fit.jpg. Never enlarges."""
        from PIL import Image, ImageOps, UnidentifiedImageError
        path = self.media.resolve(_obj(req).get("photo"), "photo")
        try:
            with Image.open(path) as im:
                fmt, turned = im.format, im.getexif().get(0x0112, 1) not in (0, 1)
                w, h = im.size
                if fmt == "JPEG" and not turned and max(w, h) <= FIT_SIDE and os.path.getsize(path) <= FIT_BYTES:
                    return {"path": path, "rel": self.media.relative(path), "width": w, "height": h, "changed": False}
                out = self._flat_rgb(ImageOps.exif_transpose(im))
                out.thumbnail((FIT_SIDE, FIT_SIDE), Image.LANCZOS)
                target = os.path.splitext(path)[0] + "-fit.jpg"
                out.save(target, "JPEG", quality=92)
        except (UnidentifiedImageError, OSError) as e:
            raise ApiError(400, "unreadable", "the file is not a picture this service can read: %s" % str(e)[:200])
        return {"path": target, "rel": self.media.relative(target), "width": out.width, "height": out.height, "changed": True}

    @staticmethod
    def _flat_rgb(im):
        """The picture as plain RGB; a transparent background becomes white, never black."""
        from PIL import Image
        if "A" in im.getbands() or im.mode == "P":
            rgba = im.convert("RGBA")
            flat = Image.new("RGB", rgba.size, (255, 255, 255))
            flat.paste(rgba, mask=rgba.getchannel("A"))
            return flat
        return im.convert("RGB")

    def _for_engine(self, path, folder):
        """(path, note) of a picture as the engine plans it. A picture close to 9:16 (within ENGINE_ASPECT_TOLERANCE, at least ENGINE_MIN_WIDTH wide) is scaled to
        cover ENGINE_W x ENGINE_H and the excess is cropped from the middle, into a copy under `folder` (the original is never touched), because the director's plan
        fits some widths and refuses their neighbours (1072 and 1152 wide were refused, 1080 and 1088 planned, for one dish). Any other picture (a 3:4 dish photo, a
        small one, one already ENGINE_W x ENGINE_H) is returned as it is, for the engine's own handling. note: None, or what was done, for the job's answer."""
        from PIL import Image, UnidentifiedImageError
        try:
            with Image.open(path) as im:
                w, h = im.size
                if (w, h) == (ENGINE_W, ENGINE_H) or w < ENGINE_MIN_WIDTH or abs((w / h) / (ENGINE_W / ENGINE_H) - 1) > ENGINE_ASPECT_TOLERANCE:
                    return path, None
                scale = max(ENGINE_W / w, ENGINE_H / h)
                sw, sh = max(ENGINE_W, round(w * scale)), max(ENGINE_H, round(h * scale))
                scaled = self._flat_rgb(im).resize((sw, sh), Image.LANCZOS)
                left, top = (sw - ENGINE_W) // 2, (sh - ENGINE_H) // 2
                out = scaled.crop((left, top, left + ENGINE_W, top + ENGINE_H))
        except (UnidentifiedImageError, OSError):
            return path, None                                       # unreadable: the photo check says so, in its own words
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(folder, os.path.splitext(os.path.basename(path))[0] + ".jpg")
        out.save(target, "JPEG", quality=95)
        return target, {"file": os.path.basename(path), "from": [w, h], "to": [ENGINE_W, ENGINE_H], "how": "scaled to cover and cropped from the middle"}

    # ---------- POST /media/folder ----------
    def media_folder(self, req):
        """Makes a folder inside the media folder (n8n's file node writes files but cannot make folders)."""
        name = _obj(req).get("folder")
        if not isinstance(name, str) or not name.strip():
            raise ApiError(400, "bad_path", "folder: a path inside the media folder")
        p = name if os.path.isabs(name) else os.path.join(self.media.root, name)
        if not self.media.inside(p):
            raise ApiError(400, "path_outside_media", "folder: the path is outside the media folder")
        os.makedirs(p, exist_ok=True)
        return {"path": os.path.realpath(p), "rel": self.media.relative(p)}

    # ---------- GET /catalogue ----------
    def catalogue(self):
        cat = CAT.load()
        base = load_style("food")
        packs = {}
        for p in base["packs"]["known"]:
            st = load_style("food", {"pack": p})
            packs[p] = {"hooks": st["hooks"], "transitions": st["transitions"], "moves": st["moves"], "price_styles": st["prices"], "backgrounds": ST.variants(p)}
        D = self.cfg["director"]
        return {"version": cat["version"], "packs": packs, "looks": ["photo", "cutout", "auto"], "kinds": cat["kinds"], "slots": self._slots(cat, base),
                "looks_catalogue": cat["looks"], "vocabulary": cat["vocabulary"], "length": {"min": D["length"]["min_s"], "max": D["length"]["max_s"]},
                "photos": {"max": CAT.max_photos()},
                "camera_moves": sorted(cat["looks"]["moves"]), "hooks": sorted(cat["looks"]["hooks"]),
                "opening_clip": {"hook_seconds": base["limits"]["dur"]["hook"], "fills": "the hook (the first scene), 9:16, sound ignored"}}

    @staticmethod
    def _slots(cat, base):
        ch = base["limits"]["chars"]
        out = {}
        for k, v in cat["slots"].items():
            out[k] = {"required": k in CAT.ENGINE_REQUIRED, "max_chars": ch[v["chars_key"]] if v.get("chars_key") else v["max_chars"], "shows_in": v["shows_in"], "about": v["about"],
                      **({"max_words": v["max_words"], "words_note": "per word max_chars; 3 words, 4 only in a kinetic hook"} if "max_words" in v else {})}
        return out

    # ---------- POST /text/check ----------
    def text_check(self, req):
        body = _obj(req)
        if "items" in body:
            if not isinstance(body["items"], list) or not body["items"] or len(body["items"]) > 20:
                raise ApiError(400, "bad_items", "items: a list of 1-20 {slot, value}")
            return {"results": [self._text_one(i.get("slot") if isinstance(i, dict) else None, i.get("value") if isinstance(i, dict) else None) for i in body["items"]]}
        return self._text_one(body.get("slot"), body.get("value"))

    def _text_one(self, slot, value):
        cat = CAT.load()
        base = load_style("food")
        ch = base["limits"]["chars"]
        if slot not in cat["slots"]:
            return {"slot": slot if isinstance(slot, str) else None, "ok": False, "code": "unknown_slot", "reason": "not a text slot (%s)" % ", ".join(cat["slots"])}
        spec = cat["slots"][slot]
        limit = ch[spec["chars_key"]] if spec.get("chars_key") else spec["max_chars"]

        def no(code, reason, **kw):
            return {"slot": slot, "ok": False, "code": code, "reason": reason, **kw}

        if not isinstance(value, str):
            return no("not_text", "the value must be one line of text")
        if "\n" in value or "\r" in value:
            return no("not_one_line", "the value must be one line (no line breaks)")
        if not value.strip():
            return no("empty", "the value is empty")
        if slot not in INFO_SLOTS and undrawable(value):
            return no("glyph", "no font here can draw: %s (it would show as a box)" % " ".join(undrawable(value)), chars=undrawable(value))
        if slot in INFO_SLOTS and info_unsafe(value, slot):
            return no("glyph", "this line may only hold Arabic letters, digits and the usual marks%s" % (" (a phone number: digits, spaces, + and -)" if slot == "phone" else ""))
        count, unit = len(value), "characters"
        if slot == "headline":
            words = value.split()
            if len(words) > ch["kinetic_words"]:
                return no("too_many_words", "%d words, at most %d" % (len(words), ch["kinetic_words"]), limit=ch["kinetic_words"], count=len(words), unit="words")
            for w in words:
                if len(w) > limit:
                    return no("word_too_long", "the word %s has %d characters, at most %d per word" % (w, len(w), limit), limit=limit, count=len(w), unit="characters")
        elif slot == "price":
            if not T.DIGIT_RUN.search(value):
                return no("no_number", "a price needs a number")
            toks = value.split()
            num = [t for t in toks if T.DIGIT_RUN.search(t)]
            number = num[0] if len(toks) == 2 and num else value
            if len(number) > limit:
                return no("too_long", "the price has %d characters, at most %d" % (len(number), limit), limit=limit, count=len(number), unit="characters")
            count = len(number)
        elif count > limit:
            return no("too_long", "%d characters, at most %d" % (count, limit), limit=limit, count=count, unit="characters")
        try:                                                    # the director's own check has the last word
            probe = {**self.settings["slots_probe"], slot: value}
            T.place(T.read_copy(probe, self.cfg), base, self.cfg)
        except DirectorRefusal as e:
            return no("refused", e.message, limit=limit)
        return {"slot": slot, "ok": True, "limit": limit, "count": count, "unit": unit}

    # ---------- POST /cutout ----------
    def cutout(self, req):
        body = _obj(req)
        photo = req.files.get("photo")
        if photo:
            name, path = photo[0]
        else:
            ref = body.get("photo")
            if ref is None:
                raise ApiError(400, "no_photo", "send one photo: an upload in the field photo, or \"photo\": a path inside the media folder")
            path = self.media.resolve(ref, "photo")
            name = os.path.basename(path)
        pack = body.get("pack", "home")
        known = load_style("food")["packs"]["known"]
        if pack not in known:
            raise ApiError(400, "bad_pack", "pack: %s" % ", ".join(known), known=known)
        bg = body.get("bg") or ST.variants(pack)[0]
        if bg not in ST.variants(pack):
            raise ApiError(400, "bad_background", "bg: one of %s" % ", ".join(ST.variants(pack)), known=ST.variants(pack))
        data = None
        if body.get("vision", True) is not False:
            r = CHECK.run(path, self.cfg, **self.kw)
            data = r["vision"].get("data") if r["vision"].get("status") == "ok" else None
        key = uuid.uuid4().hex[:12]
        folder = os.path.join(self.media.root, self.settings.get("render_dir", "renders"), "cutout-" + key)
        with self.cutout_lock:
            c = CUT.cut(path, self.cfg, vision=data, out_dir=folder)
        out = {"file": name, "ok": c["ok"], "codes": [x[0] for x in c["reasons"]], "reasons": _reasons(self.cfg, c["reasons"]), "seconds": c["seconds"], "cached": c["cached"]}
        if not c["ok"]:
            return out
        from PIL import Image
        cutpng = str(c["png"])
        cut_img = Image.open(cutpng).convert("RGBA")
        style = load_style("food", {"pack": pack})
        place = ST.layout(cut_img.size)
        art = ST.StageArt(cut_img, place, style["palette"], style.get("pattern"), pack, bg, 1)
        backup = os.path.join(folder, "backup-%s-%s.png" % (pack, bg))
        frame = art.still().convert("RGB").resize((1080, 1920), Image.LANCZOS)            # a 1080x1920 frame, the size of the video
        frame.save(backup)
        w, h = cut_img.size
        out.update(cutout={"path": cutpng, "rel": self.media.relative(cutpng), "width": w, "height": h, "crop": c["crop"]},
                   backup={"path": backup, "rel": self.media.relative(backup), "pack": pack, "bg": bg, "width": 1080, "height": 1920})
        return out

    # ---------- POST /render, GET /render/{id} ----------
    def render(self, req):
        body = _obj(req)
        D = self.cfg["director"]
        spec = {k: body.get(k) for k in ("copy", "choices", "use_llm")}
        spec["use_llm"] = spec["use_llm"] is not False
        copy = spec["copy"]
        if not isinstance(copy, dict):
            raise ApiError(400, "no_copy", "copy: an object with the exact on-screen strings (shop_name, headline, cta, and any of tagline, price, offer, address, hours, delivery, phone)")
        probe = dict(copy)
        if spec["use_llm"]:                                         # the director's AI writes the headline and the button text the shop did not (director/writer.py)
            probe.setdefault("headline", "طبق")
            probe.setdefault("cta", "اطلب")
        try:
            T.place(T.read_copy(probe, self.cfg), load_style("food"), self.cfg)
        except DirectorRefusal as e:
            raise ApiError(400, e.code, e.message, **{k: v for k, v in e.details.items() if k == "fields"})
        ch = spec["choices"] = body.get("choices") or {}
        if not isinstance(ch, dict):
            raise ApiError(400, "bad_choices", "choices: an object")
        known = {"kind", "pack", "look", "hook", "transition", "moves", "backgrounds", "length", "variety", "language", "fx"}
        if set(ch) - known:
            raise ApiError(400, "bad_choices", "choices: unknown %s (known: %s)" % (", ".join(sorted(set(ch) - known)), ", ".join(sorted(known))))
        packs = load_style("food")["packs"]["known"]
        if ch.get("pack") is not None and ch["pack"] not in packs:
            raise ApiError(400, "bad_pack", "choices.pack: %s" % ", ".join(packs), known=packs)
        if ch.get("look", "photo") not in LOOKS:
            raise ApiError(400, "bad_look", "choices.look: %s" % ", ".join(LOOKS))
        for k in ("moves", "backgrounds"):
            if k in ch and not (isinstance(ch[k], list) and all(isinstance(x, str) for x in ch[k])):
                raise ApiError(400, "bad_choices", "choices.%s: a list of ids" % k)
        if "variety" in ch and (isinstance(ch["variety"], bool) or not isinstance(ch["variety"], int) or ch["variety"] < 0):
            raise ApiError(400, "bad_choices", "choices.variety: a whole number from 0 (how many videos the shop has had)")
        if "language" in ch and ch["language"] not in ("ar", "en"):
            raise ApiError(400, "bad_choices", "choices.language: ar or en")
        if "fx" in ch and ch["fx"] not in (True, False, "auto"):
            raise ApiError(400, "bad_choices", "choices.fx: true, false or \"auto\" (auto: what the playbook's `effects` line says)")
        lo, hi = D["length"]["min_s"], D["length"]["max_s"]
        length = ch.get("length", 20)
        if isinstance(length, bool) or not isinstance(length, (int, float)) or not lo <= length <= hi:
            raise ApiError(400, "bad_length", "choices.length: %g to %g seconds" % (lo, hi))
        photos = [p for _, p in self._photo_refs(req)]
        if len(photos) > CAT.max_photos():
            raise ApiError(400, "too_many_photos", "%d photos is more than a video can use (at most %d)" % (len(photos), CAT.max_photos()))
        backdrops = []
        if body.get("backdrops") is not None:                       # scenes of this order kept for the dish's background to change to (effects): paths inside the media folder
            if not isinstance(body["backdrops"], list) or len(body["backdrops"]) > 3:
                raise ApiError(400, "bad_backdrops", "backdrops: a list of at most 3 paths inside the media folder")
            backdrops = [self.media.resolve(x, "backdrops[%d]" % i) for i, x in enumerate(body["backdrops"])]
        clip = None
        c = req.files.get("clip")
        if c:
            clip = c[0][1]
        elif body.get("clip") is not None:
            clip = self.media.resolve(body["clip"], "clip")
        if clip:
            try:
                CLIP.probe(clip)
            except PhotoError as e:
                raise ApiError(400, "bad_clip", str(e))
        jid = time.strftime("%Y%m%d-%H%M%S-", time.gmtime()) + uuid.uuid4().hex[:6]
        job = {"id": jid, "status": "queued", "step": None, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "finished": None,
               "spec": {"copy": copy, "choices": ch, "use_llm": spec["use_llm"], "photos": photos, "clip": clip, **({"backdrops": backdrops} if backdrops else {})}, "result": None}
        with self.jobs_lock:
            self.jobs[jid] = job
            self._save(job)
        with self.wake:
            self.queue.append(jid)
            self.wake.notify()
            position = len(self.queue) + (1 if any(j["status"] == "running" for j in self.jobs.values()) else 0)
        return {"id": jid, "status": "queued", "position": position}

    def render_status(self, jid):
        job = self.jobs.get(jid)
        if job is None:
            raise ApiError(404, "job_not_found", "no render with this id")
        with self.jobs_lock:
            out = {k: job[k] for k in ("id", "status", "step", "created", "finished")}
            out.update(job["result"] or {})
            if job["status"] == "queued":
                out["position"] = (self.queue.index(jid) + 1) if jid in self.queue else None
            return json.loads(json.dumps(out))

    def _save(self, job):
        d = os.path.join(self.jobs_dir, job["id"])
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, "job.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(d, "job.json"))

    def _restore(self):
        """Jobs from an earlier run: finished ones are kept for GET; one that was queued or running died with the service, and says so."""
        for jid in os.listdir(self.jobs_dir):
            f = os.path.join(self.jobs_dir, jid, "job.json")
            try:
                with open(f, encoding="utf-8") as fh:
                    job = json.load(fh)
            except (OSError, ValueError):
                continue
            if job.get("status") in ("queued", "running"):
                job.update(status="failed", finished=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           result={"error": {"code": "service_restarted", "message": "the service stopped before this render finished; send it again"}})
                self._save(job)
            self.jobs[job["id"]] = job

    def _worker(self):
        while True:
            with self.wake:
                while not self.queue and not self.stopping:
                    self.wake.wait()
                if self.stopping:
                    return
                jid = self.queue.pop(0)
            self.run_job(jid)

    def _set(self, job, **kw):
        with self.jobs_lock:
            job.update(kw)
            self._save(job)

    def run_job(self, jid):
        """One render, start to end (the worker calls this; a test may call it directly). The job's result is a dict, never an exception."""
        job = self.jobs[jid]
        spec, ch = job["spec"], job["spec"]["choices"]
        folder = os.path.join(self.jobs_dir, jid)
        try:
            self._set(job, status="running", step="photo check")
            items, prepared = [], []
            for i, original in enumerate(spec["photos"]):
                p, note = self._for_engine(original, os.path.join(folder, "input", str(i)))
                if note:
                    prepared.append(note)
                r = CHECK.run(p, self.cfg, **self.kw)
                items.append({"path": p, "photo_check": r["photo_check"], "vision": r["vision"]})
            self._set(job, step="plan")
            want = {k: ch[k] for k in ("kind", "hook", "transition", "moves", "backgrounds") if k in ch} or None
            result = direct(items, spec["copy"], ch.get("length", 20), pack=ch.get("pack"), use_llm=spec["use_llm"], cfg=self.cfg, out_dir=os.path.join(folder, "prepared"),
                            style="auto", look=ch.get("look", "photo"), clip=spec["clip"], want=want, variety=ch.get("variety", 0), language=ch.get("language"),
                            fx=ch.get("fx"), backdrops=[self._for_engine(b, os.path.join(folder, "input", "backdrop%d" % k))[0] for k, b in enumerate(spec.get("backdrops") or [])],
                            **self.kw)
            folders = write_outputs(result, os.path.join(folder, "plans"))
            v = result["videos"][0]
            self._set(job, step="render")
            # (the Node render tool takes letters, digits, . _ - only, up to 64; a video of several photos is named <stem>+<n>-<pack>-multi-..., and a live job of three
            # pictures failed with "--name: letters, digits, . _ - only". The director's folder keeps its own name; the rendered folder is named safely.)
            safe = re.sub(r"[^A-Za-z0-9_.-]", "-", v["name"])[:64]
            rendered = engine.render(folders[v["name"]], safe, os.path.join(folder, "render"), v["photo"])
            out = os.path.join(self.media.root, self.settings.get("render_dir", "renders"), jid)
            os.makedirs(out, exist_ok=True)
            video, frames = os.path.join(out, "video.mp4"), os.path.join(out, "keyframes.jpg")
            shutil.copyfile(os.path.join(rendered, "video.mp4"), video)
            if os.path.isfile(os.path.join(rendered, "keyframes.jpg")):
                shutil.copyfile(os.path.join(rendered, "keyframes.jpg"), frames)
            shutil.copyfile(os.path.join(folders[v["name"]], "storyboard.json"), os.path.join(out, "storyboard.json"))
            res = {"video": video, "video_rel": self.media.relative(video), "keyframes": frames if os.path.isfile(frames) else None,
                   "key_frames": self._key_frames(video, out), "prepared": prepared,
                   "storyboard": os.path.join(out, "storyboard.json"), "warnings": result["warnings"], "plan": self._plan_of(result, v)}
            self._set(job, status="done", step=None, finished=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), result=res)
        except DirectorRefusal as e:
            self._set(job, status="refused", step=None, finished=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), result={"refusal": e.to_dict()})
        except Exception as e:                                      # a bug or a broken render: the caller is told, the service keeps running
            self._set(job, status="failed", step=None, finished=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                      result={"error": {"code": "render_failed", "message": str(e)[-1500:]}})

    @staticmethod
    def _key_frames(video, folder):
        """[paths] of KEY_FRAMES stills evenly across the finished video, for a reviewer. Whatever goes wrong gives [] and never fails the render."""
        try:
            secs = CLIP.probe(video)[2]
            frames = []
            for i in range(KEY_FRAMES):
                path = os.path.join(folder, "frame-%d.jpg" % (i + 1))
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "%.3f" % (secs * (i + 0.5) / KEY_FRAMES), "-i", video, "-frames:v", "1",
                                "-vf", "scale=%d:-2" % KEY_FRAME_WIDTH, "-q:v", "3", path], check=True, capture_output=True, timeout=120)
                frames.append(path)
            return frames if all(os.path.isfile(f) for f in frames) else []
        except (PhotoError, OSError, subprocess.SubprocessError):
            return []

    @staticmethod
    def _plan_of(result, v):
        return {"source": v["source"], "fallback_reason": v["fallback_reason"], "pack": result["pack"], "look": result["look"], "style": result["style"],
                "kind": result["picks"]["kind"], "choices": {"source": result["picks"]["source"], "used": result["picks"]["used"], "problems": result["picks"]["problems"]},
                "length": v["length"], "scenes": v["scenes"], "opening": v.get("opening", {"used": False, "clip": None}),
                "playbook": v.get("playbook"), "ai": v.get("ai"), "fx": v.get("fx")}
