# The single-photo regression guard, pixels: seven frames of each of six example storyboards (versions 1 and 2, three packs) rendered on the
# reference dish, hashed. Recorded from the engine as it was before the multi-shot work (commit 870a58a). Skia and the fonts decide the
# pixels, so the file also records the skia version: on another machine (or another skia) the check is skipped, not failed. The photo is
# git-ignored (reference-coded-video/dish/gemini.jpg); without it the check is skipped too.
#   cd render-service/python && <venv python> tests/snapshot_pixels.py [--write]
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import skia  # noqa: E402
import storyboard  # noqa: E402,F401
from storyboard.video import Canvas, build  # noqa: E402

FILE = os.path.join(HERE, "snapshots", "v2-pixels.json")
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
PHOTO = os.path.join(ROOT, "reference-coded-video", "dish", "gemini.jpg")
EX = os.path.join(os.path.dirname(HERE), "examples")
SHOP = {"name": "بيت الريف", "phone": "07700000000", "address": ["شارع الأمثلة، البصرة"], "logo": None}
RUNS = (("dish2-reference.json", None), ("dish2-punch.json", "grill"), ("dish2-home-arch.json", "home"), ("dish2-sweets-drift.json", "sweets"),
        ("dish2-grill-price.json", "grill"), ("dish2-home-split.json", "home"))


def available():
    return os.path.isfile(PHOTO)


def snapshot():
    with open(os.path.join(EX, "dish2.analysis.json"), encoding="utf-8") as f:
        analysis = json.load(f)
    out = {}
    for name, pack in RUNS:
        with open(os.path.join(EX, name), encoding="utf-8") as f:
            sb = json.load(f)
        R = build({"storyboard": sb, "analysis": analysis, "photo": PHOTO, "shop": dict(SHOP, look={"pack": pack} if pack else None)})
        cv, L = Canvas(), R.tl["length"]
        for t in (0.5, 1.5, L * .3, L * .5, L * .7, L - 3, L - .5):
            out["%s@%.2f" % (name, t)] = hashlib.sha256(cv.frame(R, t).tobytes()).hexdigest()[:16]
    return out


def recorded():
    with open(FILE, encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    if "--write" in sys.argv:
        with open(FILE, "w", encoding="utf-8") as f:
            json.dump({"skia": skia.__version__, "frames": snapshot()}, f, indent=1, sort_keys=True)
        print("wrote", FILE)
    else:
        want, got = recorded(), snapshot()
        bad = sorted(k for k in want["frames"] if want["frames"][k] != got.get(k))
        print("same (%d frames)" % len(got) if not bad else "DIFFERENT: " + ", ".join(bad))
        sys.exit(1 if bad else 0)
