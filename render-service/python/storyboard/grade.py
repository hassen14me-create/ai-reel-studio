# One look for several photos. A video that cuts between different photos looks like one brand when their exposure, colour and vignette
# agree, so each photo is measured (its middle, where the dish is, not the mirrored bands) and nudged toward the look the pack sets
# (styles/food.json multishot.packs.<pack>.grade: target luma, warmth, saturation, vignette). The nudge is a fraction of the way
# and clamped, so a dark moody photo stays moody and a red dish is not turned orange; the vignette is drawn on screen over every shot
# (photo.draw_vignette), the same whatever the crop. Only for version-3 storyboards with two or more sources.
# Order: the exposure curve first (a gamma curve changes the ratio of red to blue too), then the warmth and the saturation of what is left.
import math

import numpy as np
from PIL import Image

LUMA = np.array([.299, .587, .114], np.float32)


def _stats(a):
    """{"luma", "warmth" (ln red / blue), "saturation"} of the middle 60 % of a float RGB array (0-1)."""
    h, w = a.shape[:2]
    m = a[int(h * .2):max(int(h * .8), int(h * .2) + 1), int(w * .2):max(int(w * .8), int(w * .2) + 1)]
    r, g, b = (float(m[..., k].mean()) for k in range(3))
    mx, mn = m.max(axis=2), m.min(axis=2)
    return {"luma": .299 * r + .587 * g + .114 * b, "warmth": math.log((r + 1e-3) / (b + 1e-3)),
            "saturation": float((((mx - mn) / np.maximum(mx, 1e-3))).mean())}


def measure(im):
    """The look of an RGB image: luma, warmth and saturation of its middle."""
    return _stats(np.asarray(im.convert("RGB"), np.float32) / 255.0)


def correction(stats, target, how):
    """How far to move: {"gamma", "warmth", "saturation"} for a photo's stats and the pack's target (how: the style's strength and clamp)."""
    s, c = how["strength"], how["clamp"]
    luma = min(max(stats["luma"], .05), .95)
    gamma = math.log(min(max(target["luma"], .05), .95)) / math.log(luma)            # the curve that takes the mean to the target
    gamma = min(max(1 + (gamma - 1) * s["exposure"], c["gamma"][0]), c["gamma"][1])
    warm = min(max((target["warmth"] - stats["warmth"]) * s["warmth"], -c["warmth"]), c["warmth"])
    ratio = target["saturation"] / max(stats["saturation"], .02)
    sat = min(max(1 + (ratio - 1) * s["saturation"], c["saturation"][0]), c["saturation"][1])
    return {"gamma": gamma, "warmth": warm, "saturation": sat}


def apply(im, stats, grade):
    """The image nudged toward the pack's look. stats: measure() of the photo; grade: {"target": {luma, warmth, saturation, vignette},
    "how": {strength, clamp}}."""
    a = np.asarray(im.convert("RGB"), np.float32) / 255.0
    a = np.power(a, correction(stats, grade["target"], grade["how"])["gamma"])
    k = correction(_stats(a), grade["target"], grade["how"])
    a = a * np.array([math.exp(k["warmth"] / 2), 1.0, math.exp(-k["warmth"] / 2)], np.float32)     # red up and blue down, or the other way
    y = (a * LUMA).sum(axis=2, keepdims=True)
    a = np.clip(y + (a - y) * k["saturation"], 0.0, 1.0)
    return Image.fromarray((np.clip(a, 0.0, 1.0) * 255.0 + .5).astype(np.uint8), "RGB")
