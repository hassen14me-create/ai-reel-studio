# The existing engine, used as it is: its validator (storyboard.timeline.resolve: the limits, the mix rules, the digit guard; and what
# `render_storyboard.py check` adds: the text placed and the safe zone probed) and its renderer (bin/storyboard-video.mjs: the frames,
# the pack's music, the mix, the delivery encode). Nothing of the engine is changed or copied here.
import os
import shutil
import subprocess
import sys

from storyboard.photo import Photo, PhotoError
from storyboard.timeline import StoryboardError, load_style, resolve, shop_from_profile
from storyboard.video import build

from .. import config as cfgmod


def _attach(photo, m):
    """Give a loaded photo its cut-out (version 8): a cut-out that does not fit is left out, the photo keeps its own background."""
    from storyboard.fx import make_matte
    try:
        make_matte(photo, m["png"], m["crop"], m["size"])
    except (OSError, ValueError, KeyError):
        pass


class Checker:
    """The engine's validator for one photo, its analysis and the shop's profile; the photo is loaded once."""

    def __init__(self, photo_path, analysis, profile, photo=None, sources=None, matte=None):
        """sources: a version-3 storyboard's other photos, {id: {"path", "analysis"}} (the loaded Photo is kept in the entry's "photo", so
        checkers made with the same dict share it)."""
        self.photo_path, self.analysis, self.profile = photo_path, analysis, profile
        self.shop = shop_from_profile(profile)
        self.style = load_style("food", self.shop["look"])
        self.sources = sources if sources is not None else {}
        self.matte, self.last_tl = matte, None
        try:
            cut_look = bool(self.sources) and next(iter(self.sources.values())).get("kind") == "cutout"      # a cut-out video has only stages
            self.photo, self.photo_error = photo or (None if cut_look else Photo(photo_path, analysis, self.style.get("photo_finish"))), None
            for s in self.sources.values():
                if "photo" in s:
                    continue
                if s.get("kind") == "video":                  # version 6: the opening clip (only probed here, its frames are cut when a frame is drawn)
                    from storyboard.clip import Clip
                    s["photo"] = Clip(s["video"], s.get("fps", 30))
                    s["analysis"] = {}
                elif s.get("kind") == "cutout":                 # the cut-out look: a stage (its artwork is made on its first frame, not here)
                    from storyboard.stage import Stage
                    s["photo"] = Stage({"photo": s["path"], "cutout": s["cutout"], "place": s["place"]}, self.style, {"bg": s["bg"], "seed": s.get("seed", 1)})
                else:
                    s["photo"] = Photo(s["path"], s["analysis"], self.style.get("photo_finish"))
            if self.photo is None and cut_look:
                self.photo = next(iter(self.sources.values()))["photo"]
            if self.matte and self.photo is not None and getattr(self.photo, "matte_pil", None) is None:
                _attach(self.photo, self.matte)
            for s in self.sources.values():
                if s.get("matte") and getattr(s.get("photo"), "matte_pil", None) is None and s.get("kind", "photo") == "photo":
                    _attach(s["photo"], s["matte"])
        except PhotoError as e:
            self.photo, self.photo_error = None, str(e)

    def _loaded(self):
        return {k: {"photo": s["photo"], "analysis": s["analysis"], "kind": s.get("kind", "photo")} for k, s in self.sources.items()} or None

    def resolve(self, sb):
        """The storyboard's problems by the engine's rules (fast); [] when it is valid."""
        if self.photo is None:
            return [self.photo_error]
        try:
            self.last_tl = resolve(sb, self.analysis, self.style, self.photo, self.shop, sources=self._loaded())
        except StoryboardError as e:
            return list(e.problems)
        return []

    def full(self, sb, step=0.1):
        """What `render_storyboard.py check` does, the same function the renderer runs first: resolve, place every text, and probe
        that every text stays inside the safe zone. [] when the engine would render it."""
        job = {"storyboard": sb, "analysis": self.analysis, "photo": self.photo_path, "shop": self.shop, **({"matte": self.matte} if self.matte else {})}
        if self.sources:
            job["sources"] = {k: ({"photo": s["path"], "analysis": s["analysis"], "kind": "cutout", "cutout": s["cutout"], "place": s["place"]} if s.get("kind") == "cutout"
                                  else {"kind": "video", "video": s["video"]} if s.get("kind") == "video"
                                  else {"photo": s["path"], "analysis": s["analysis"], **({"matte": s["matte"]} if s.get("matte") else {})}) for k, s in self.sources.items()}
        try:
            R = build(job)
            self.last_tl = R.tl
            boxes, bad = R.probe(step)
        except (StoryboardError, PhotoError) as e:
            return list(getattr(e, "problems", [str(e)]))
        if R.tl["safe_zone"] and bad:
            return ["%s leaves the safe zone at %s s" % (b["what"], b["t"]) for b in bad[:6]]
        return []


def render(directory, name, out_root, photo, workers=None):
    """Render <directory>/storyboard.json, analysis.json and profile.json (and sources.json, when a multi-photo video wrote one) with the
    existing pipeline (the Node tool: engine frames, music, mux, loudness, delivery encode). Returns the folder it wrote
    (<out_root>/<name>/video.mp4, keyframes.jpg, ...)."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node is not on the PATH, and the existing render pipeline is a Node tool")
    script = os.path.join(cfgmod.SERVICE_DIR, "bin", "storyboard-video.mjs")
    args = [node, script, "--storyboard", os.path.join(directory, "storyboard.json"), "--analysis", os.path.join(directory, "analysis.json"),
            "--photo", photo, "--profile", os.path.join(directory, "profile.json"), "--name", name, "--out", out_root]
    if os.path.isfile(os.path.join(directory, "sources.json")):
        args += ["--sources", os.path.join(directory, "sources.json")]
    if workers:
        args += ["--workers", str(workers)]
    env = dict(os.environ, STORYBOARD_PYTHON=sys.executable, PYTHONIOENCODING="utf-8")
    env.pop("GROQ_API_KEY", None)                       # the render has no use for it
    p = subprocess.run(args, cwd=cfgmod.SERVICE_DIR, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError("the render failed (exit %d): %s" % (p.returncode, (p.stdout + p.stderr).strip()[-1500:]))
    return os.path.join(out_root, name)
