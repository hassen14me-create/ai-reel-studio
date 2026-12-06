# The director on the command line: photos + the owner's copy + a length -> storyboards (and, with --render, the videos).
#   cd render-service/python && python -m studio.direct <photo...> --copy copy.json --length 20 [--pack grill] [--style single|multi|auto]
#        [--look photo|cutout|auto] [--picks code|ai] [--clip opening.mp4] [--no-llm]
#        [--out dir] [--name n] [--render] [--upscale] [--no-cache] [--workers N] [--json] [--config file.json]
# Each photo first goes through `studio.check` (the photo check, then the vision step: one Groq call per photo, cached by image hash).
# The director then writes <out>/<name>/storyboard.json, analysis.json, profile.json and director.json for each video; --render also
# renders it through the existing pipeline into <out>/render/<name>/ and copies <name>.mp4 (and its key frames) to <out>/.
# Prints the storyboard path(s) and a short summary. Exit code: 0 made, 1 refused (the reason is printed), 2 the render failed, 3 bad usage.
import argparse
import json
import os
import shutil
import sys

from . import check as CHECK
from . import config as cfgmod
from .director import DirectorRefusal, direct, summary, write_outputs
from .director import engine


def _json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def main(argv=None, **kw):
    ap = argparse.ArgumentParser(prog="python -m studio.direct", description="Photos + the owner's copy + a length -> storyboards.")
    ap.add_argument("photos", nargs="+")
    ap.add_argument("--copy", required=True, help="a JSON file: shop_name, headline, tagline, price, offer, cta, address, hours, delivery (the only text on screen)")
    ap.add_argument("--length", type=float, required=True, help="the target length in seconds (8 to 40)")
    ap.add_argument("--pack", help="home, grill or sweets (else from the photo)")
    ap.add_argument("--style", choices=["single", "multi", "auto"], default="auto",
                    help="single: one classic video per photo; multi: one video cut from several framings of the photo, or from all the photos; "
                         "auto (default): two or more photos make a multi video, one photo a single one")
    ap.add_argument("--look", choices=["photo", "cutout", "auto"], default="photo",
                    help="photo: the dish in its photo; cutout: the dish cut out and placed on a background drawn by code (refused, with the reasons, "
                         "when a cut-out is not clean); auto: cutout when every photo's cut-out passes the quality gate, else the photo, said in the warnings (the service uses auto); "
                         "photo (default): the dish in its photo, as before")
    ap.add_argument("--picks", choices=["code", "ai"], default="code",
                    help="code (default): the code's own choice of video kind and looks; ai: a Groq model chooses from the catalogue, code checks every id, anything outside it falls back to code (said in the summary)")
    ap.add_argument("--clip", help="an opening video (mp4): the hook is played over it (a version-6 storyboard); the video is a multi-style one")
    ap.add_argument("--no-llm", action="store_true", help="the deterministic baseline plan only (no Groq plan call)")
    ap.add_argument("--no-cache", action="store_true", help="ask the model even if this plan is cached (the answer is still cached)")
    ap.add_argument("--out", help="where to write (default: data/director)")
    ap.add_argument("--render", action="store_true", help="also render each video with the existing pipeline")
    ap.add_argument("--upscale", action="store_true", help="enlarge a photo too narrow for the engine's zoom limit (it will look soft)")
    ap.add_argument("--workers", type=int)
    ap.add_argument("--name", action="append", help="a name for the video of each photo, in order (default: the photo's file name)")
    ap.add_argument("--json", action="store_true", help="print the whole result (or the refusal) as JSON")
    ap.add_argument("--config")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 3 if e.code else 0
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        cfg = cfgmod.load(a.config)
        copy = _json(a.copy)
    except (OSError, ValueError) as e:
        print("could not read the config or copy file: %s" % e, file=sys.stderr)
        return 3
    out = os.path.abspath(a.out or os.path.join(cfgmod.SERVICE_DIR, cfg["director"]["out_dir"]))
    photos = []
    for p in a.photos:
        r = CHECK.run(p, cfg, **{k: v for k, v in kw.items() if k in ("transport", "sleep")})
        photos.append({"path": p, "photo_check": r["photo_check"], "vision": r["vision"]})
    try:
        result = direct(photos, copy, a.length, pack=a.pack, use_llm=not a.no_llm, cfg=cfg, out_dir=os.path.join(out, "prepared"),
                        allow_upscale=True if a.upscale else None, use_cache=not a.no_cache, names=dict(enumerate(a.name or [])), style=a.style, look=a.look, picks=a.picks, clip=a.clip, **kw)
    except DirectorRefusal as e:
        print(json.dumps(e.to_dict(), ensure_ascii=False, indent=1) if a.json else "REFUSED (%s): %s" % (e.code, e.message))
        return 1
    folders = write_outputs(result, out)
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print(summary(result))
        for name, d in folders.items():
            print("storyboard: " + os.path.join(d, "storyboard.json"))
    if a.render:
        for v in result["videos"]:
            try:
                folder = engine.render(folders[v["name"]], v["name"], os.path.join(out, "render"), v["photo"], a.workers)
            except RuntimeError as e:
                print("RENDER FAILED (%s): %s" % (v["name"], e), file=sys.stderr)
                return 2
            for src, dst in (("video.mp4", v["name"] + ".mp4"), ("keyframes.jpg", v["name"] + "-keyframes.jpg")):
                shutil.copyfile(os.path.join(folder, src), os.path.join(out, dst))
            print("video: " + os.path.join(out, v["name"] + ".mp4"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
