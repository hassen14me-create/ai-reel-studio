# A video clip as a source (storyboard version 6): the opening, played under the hook's text. It follows the source contract of
# source.py and photo.py: kind, source_size, pw, ph, oy, base, to_fitted, image_at(t), blur. The clip is cover-fitted to 9:16 (1080x1920,
# a wider clip loses its sides), cut into still frames at the storyboard's fps by ffmpeg on the first frame drawn (not when the
# validator loads it: it only asks ffprobe for the size and the length), and the frames are kept in a folder named after the clip's
# bytes and the fps, so every render worker, and every later render of the same clip, reads the same pictures. The clip's own sound is
# never used: the music is the pack's. The clip starts with the video (t = 0, the hook is the first scene); a time past its last frame
# shows the last frame.
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from collections import OrderedDict

from PIL import Image, ImageFilter

from .gfx import H, W, to_skia
from .photo import PhotoError

FRAMES_ROOT = os.path.join(tempfile.gettempdir(), "reel-studio-clip-frames")
KEEP = 24                                                  # decoded frames held in memory per process


def probe(path):
    """(width, height, seconds) of the clip's first video stream, by ffprobe; PhotoError when it is not a video."""
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,duration:format=duration",
                            "-of", "json", path], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PhotoError("the opening clip %s could not be read (ffprobe: %s)" % (os.path.basename(path), e))
    try:
        info = json.loads(p.stdout or "{}")
        st = info["streams"][0]
        secs = float(st.get("duration") or info["format"]["duration"])
        w, h = int(st["width"]), int(st["height"])
    except (ValueError, KeyError, IndexError, TypeError):
        raise PhotoError("the opening clip %s is not a readable video file" % os.path.basename(path))
    if secs <= 0 or w < 2 or h < 2:
        raise PhotoError("the opening clip %s has no picture" % os.path.basename(path))
    if secs < 0.3:
        raise PhotoError("the opening clip %s is a still picture, not a video" % os.path.basename(path))
    return w, h, secs


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class Clip:
    kind = "video"                       # the source contract: see source.py

    def __init__(self, path, fps=30):
        if not os.path.isfile(path):
            raise PhotoError("the opening clip %s is not there" % os.path.basename(path))
        self.path, self.fps = os.path.abspath(path), fps
        w, h, self.duration = probe(path)
        self.source_size = (w, h)
        self.oy = 0
        self.pw, self.ph = W, H
        self.base = W / self.pw
        self.frames = max(1, int(self.duration * fps + 1e-6))
        self._dir, self._held, self._blur = None, OrderedDict(), None

    def to_fitted(self, x, y):
        return x, y

    def prepare(self):
        """The still frames on disk (the folder is made once per clip and fps; a render's workers may race, the first rename wins)."""
        if self._dir:
            return self._dir
        final = os.path.join(FRAMES_ROOT, "%s-%d" % (_sha(self.path)[:24], self.fps))
        if not os.path.isfile(os.path.join(final, "done")):
            os.makedirs(FRAMES_ROOT, exist_ok=True)
            tmp = tempfile.mkdtemp(prefix="tmp-", dir=FRAMES_ROOT)
            try:
                vf = "fps=%d,scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d" % (self.fps, W, H, W, H)
                p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", self.path, "-an", "-vf", vf, "-frames:v", str(self.frames),
                                    "-q:v", "2", os.path.join(tmp, "%05d.jpg")], capture_output=True, text=True, encoding="utf-8", errors="replace")
                n = len([f for f in os.listdir(tmp) if f.endswith(".jpg")])
                if p.returncode != 0 or n == 0:
                    raise PhotoError("the opening clip %s could not be decoded: %s" % (os.path.basename(self.path), (p.stderr or "no frames").strip()[-300:]))
                open(os.path.join(tmp, "done"), "w").write(str(n))
                try:
                    os.rename(tmp, final)
                except OSError:                                 # another worker finished first
                    shutil.rmtree(tmp, ignore_errors=True)
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
        self._dir = final
        self.frames = min(self.frames, int(open(os.path.join(final, "done")).read()))
        return final

    def _frame(self, k):
        k = min(max(k, 0), self.frames - 1)
        if k not in self._held:
            d = self.prepare()
            k = min(k, self.frames - 1)
            self._held[k] = Image.open(os.path.join(d, "%05d.jpg" % (k + 1))).convert("RGBA")
            while len(self._held) > KEEP:
                self._held.popitem(last=False)
        self._held.move_to_end(k)
        return self._held[k]

    def image_at(self, t):
        """The frame to draw at time t (the clip plays from t = 0 and holds its last frame)."""
        return to_skia(self._frame(int(t * self.fps + 1e-6)))

    @property
    def pil(self):
        return self._frame(0)

    @property
    def blur(self):
        if self._blur is None:
            bl = self._frame(0).convert("RGB").resize((W // 2, H // 2), Image.LANCZOS).filter(ImageFilter.GaussianBlur(14))
            bl = Image.eval(bl, lambda v: int(v * .55)).resize((W, H), Image.LANCZOS)
            self._blur = to_skia(bl.convert("RGBA"))
        return self._blur
