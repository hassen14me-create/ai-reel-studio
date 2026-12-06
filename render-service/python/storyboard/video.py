# Frames -> video: every frame is render(c, f / fps) on a fresh black canvas, piped as raw RGBA into ffmpeg (x264, the
# reference's settings). Frames do not depend on each other, so worker processes render them in parallel and the main
# process writes them in order: the pixels are the same as with one process.
import multiprocessing as mp
import os
import subprocess
import time

import numpy as np
import skia
from PIL import Image

from .gfx import H, W
from .photo import Photo
from .scene import Renderer
from .source import load as load_sources
from .timeline import base_version, load_style, resolve


def build(job):
    """job: {storyboard, analysis, photo (path), shop, track?, sources?} -> a Renderer (resolves and checks the storyboard). The
    pack, accent and end card come from the shop (its profile's videoLook); a track (track.load_track) times the cuts. sources:
    {id: {photo (path), analysis}} for the other photos of a version-3 storyboard (the job's own photo is "main")."""
    sb = job["storyboard"]
    style = load_style(sb.get("style", "food"), job["shop"].get("look"))
    if isinstance(sb, dict) and base_version(sb) in (3, 4):     # the cut-based menu: several sources, one grade (source.py); 4: cut-outs on stages
        src = load_sources(job, style, sb)
        photo = src.get("main", next(iter(src.values())))["photo"] if src else Photo(job["photo"], job["analysis"], style.get("photo_finish"))
        tl = resolve(sb, job["analysis"], style, photo, job["shop"], job.get("track"), sources=src)
        return Renderer(tl, style, photo, {k: v["photo"] for k, v in src.items()})
    photo = Photo(job["photo"], job["analysis"], style.get("photo_finish"))
    tl = resolve(sb, job["analysis"], style, photo, job["shop"], job.get("track"))
    return Renderer(tl, style, photo)


class Canvas:
    def __init__(self):
        self.arr = np.zeros((H, W, 4), np.uint8)
        self.surf = skia.Surface(self.arr, colorType=skia.kRGBA_8888_ColorType)
        self.c = self.surf.getCanvas()

    def frame(self, R, t):
        self.c.clear(skia.ColorBLACK)
        R.render(self.c, t)
        return self.arr


_W = {}


def _init(job):
    _W["R"] = build(job)
    _W["cv"] = Canvas()


def _frame(f):
    R = _W["R"]
    return _W["cv"].frame(R, f / R.tl["fps"]).tobytes()


def save_frames(R, times, out_dir):
    """Still frames (PNG, RGB) at the given seconds, named like the reference's previews: f_<t>.png."""
    os.makedirs(out_dir, exist_ok=True)
    cv, files = Canvas(), []
    for t in times:
        arr = cv.frame(R, t)
        f = os.path.join(out_dir, f"f_{t:05.2f}.png")
        Image.fromarray(arr[:, :, :3].copy()).save(f)
        files.append(f)
    return files


def render_video(R, job, out_mp4, workers=1, log=print):
    tl = R.tl
    n, fps = tl["frames"], tl["fps"]
    for sh in R.shots:                                   # an opening clip is cut into frames once, here, not by every worker
        getattr(sh["cam"].photo, "prepare", lambda: None)()
    ff = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgba',
                           '-s', f'{W}x{H}', '-r', str(fps), '-i', '-', '-c:v', 'libx264', '-preset', 'veryfast',
                           '-crf', '18', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out_mp4],
                          stdin=subprocess.PIPE)
    t0 = time.perf_counter()
    try:
        if workers <= 1:
            cv = Canvas()
            for f in range(n):
                ff.stdin.write(cv.frame(R, f / fps).tobytes())
                if f % 60 == 0: log(f"frame {f} / {n}")
        else:
            with mp.get_context("spawn").Pool(workers, initializer=_init, initargs=(job,)) as pool:
                for f, buf in enumerate(pool.imap(_frame, range(n), chunksize=2)):
                    ff.stdin.write(buf)
                    if f % 60 == 0: log(f"frame {f} / {n}")
    finally:
        ff.stdin.close()
        code = ff.wait()
    if code != 0: raise RuntimeError(f"ffmpeg exited with {code}")
    secs = time.perf_counter() - t0
    return {"frames": n, "seconds": round(secs, 1), "seconds_per_frame": round(secs / n, 3), "workers": workers}
