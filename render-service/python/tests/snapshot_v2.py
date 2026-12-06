# The single-photo regression guard: every example storyboard (versions 1 and 2) resolved in every pack, reduced to a hash of its
# timeline (or of its error text). Taken from the engine as it was before the multi-shot work (commit 870a58a); the multi-shot work must
# not change one of them. test_multishot.py compares against tests/snapshots/v2-timelines.json.
#   cd render-service/python && <venv python> tests/snapshot_v2.py --write     (only when a single-photo change is meant)
import glob
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import storyboard  # noqa: E402,F401
from storyboard.timeline import StoryboardError, load_style, resolve  # noqa: E402

from test_storyboard import ANALYSIS, EX, SHOP, FakePhoto  # noqa: E402

FILE = os.path.join(HERE, "snapshots", "v2-timelines.json")
PACKS = ("home", "grill", "sweets")


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:16]


def snapshot():
    out = {}
    for f in sorted(glob.glob(os.path.join(EX, "dish2-*.json"))):
        with open(f, encoding="utf-8") as fh:
            sb = json.load(fh)
        for pack in PACKS:
            style = load_style("food", {"pack": pack})
            try:
                tl = resolve(sb, ANALYSIS, style, FakePhoto(), SHOP)
                out["%s/%s" % (os.path.basename(f), pack)] = "ok " + digest(tl)
            except StoryboardError as e:
                out["%s/%s" % (os.path.basename(f), pack)] = "refused " + digest(e.problems)
    return out


if __name__ == "__main__":
    snap = snapshot()
    if "--write" in sys.argv:
        os.makedirs(os.path.dirname(FILE), exist_ok=True)
        with open(FILE, "w", encoding="utf-8") as fh:
            json.dump(snap, fh, indent=1, sort_keys=True)
        print("wrote %d entries to %s" % (len(snap), FILE))
    else:
        with open(FILE, encoding="utf-8") as fh:
            want = json.load(fh)
        bad = sorted(k for k in set(want) | set(snap) if want.get(k) != snap.get(k))
        print("same" if not bad else "DIFFERENT: " + ", ".join(bad))
        sys.exit(1 if bad else 0)
