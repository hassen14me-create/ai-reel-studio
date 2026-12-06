# One command for a photo: the photo check, then the vision step, then what they say together, as one JSON report on stdout.
#   cd render-service/python && python -m studio.check <image> [--no-vision] [--vision-anyway] [--no-cache] [--config file.json]
# The vision step is skipped (and costs nothing) when the photo check fails, because the owner will be asked for a new photo
# anyway, unless it fails only on its 9:16 crop reasons (photo_check.crop_only_fail: the engine does not make that crop, the director's
# geometry decides, so the vision step runs); --vision-anyway runs it regardless. Exit code: 0 pass or warn, 1 the photo failed, 2 the
# vision step failed, 3 bad usage (a crop-only failure still exits 1: the report says what the check always said).
# The report never holds the API key; it is only read from GROQ_API_KEY inside vision_step.
import argparse
import hashlib
import json
import sys
import time

from . import config as cfgmod
from . import photo_check, vision_step


def _sha256(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _vision_reasons(cfg, vision, metrics):
    """What the vision step adds to the verdict: not food, unsure, could not run, and whether a 9:16 frame keeps the model's box."""
    rs = []
    v = cfg["vision"]
    if vision["status"] == "error":
        photo_check._reason(cfg, rs, "vision_unavailable", "warn", reason=vision["error"]["message"].rstrip("."))
    elif vision["status"] == "ok":
        d = vision["data"]
        if not d["is_food"]:
            photo_check._reason(cfg, rs, "not_food", "warn")
        if d["confidence"] < v["min_confidence_warn"]:
            photo_check._reason(cfg, rs, "low_confidence", "warn", d["confidence"], v["min_confidence_warn"], confidence=d["confidence"])
        if "width" in metrics:
            b, f = d["bbox"], d["focal_point"]
            cross = photo_check.box_in_crop(metrics["width"], metrics["height"], (b["x0"], b["y0"], b["x1"], b["y1"]),
                                            cfg["photo_check"]["crop_ratio"], (f["x"], f["y"]))
            vision["crop_vs_subject"] = cross
            if cross["keeps"] < cfg["photo_check"]["crop_keeps_warn"]:
                photo_check._reason(cfg, rs, "vision_crop_cuts", "warn", cross["keeps"], cfg["photo_check"]["crop_keeps_warn"],
                                    kept_pct=round(cross["keeps"] * 100))
            if not cross["focal_inside"]:
                photo_check._reason(cfg, rs, "vision_focal_outside", "warn")
    return rs


def run(image, cfg=None, *, vision=True, vision_anyway=False, use_cache=True, transport=None, sleep=time.sleep):
    cfg = cfg or cfgmod.load()
    pc = photo_check.check(image, cfg)
    report = {"file": pc["file"], "image_sha256": _sha256(image), "overall": None, "photo_check": pc, "vision": None}
    if not vision:
        report["vision"] = {"status": "skipped", "reason": "vision step switched off (--no-vision)"}
    elif pc["status"] == "fail" and not vision_anyway and not photo_check.crop_only_fail(pc, cfg):
        report["vision"] = {"status": "skipped", "reason": "the photo check failed, so the photo will be asked for again (--vision-anyway runs it)"}
    else:
        try:
            r = vision_step.analyze(image, cfg, transport=transport, sleep=sleep, use_cache=use_cache)
            report["vision"] = {"status": "ok", "model": r["model"], "cached": r["cached"], "data": r["data"], "notes": r["notes"],
                                "usage": r["usage"]}
        except vision_step.VisionError as e:
            report["vision"] = {"status": "error", "error": {"code": e.code, "message": e.message}}
    reasons = pc["reasons"] + _vision_reasons(cfg, report["vision"], pc["metrics"])
    status, summary = photo_check.summarize(cfg, reasons)
    report["overall"] = {"status": status, "summary": summary, "reasons": reasons}
    return report


def main(argv=None, **kw):
    ap = argparse.ArgumentParser(prog="python -m studio.check", description="Photo check, then the vision step, one report.")
    ap.add_argument("image")
    ap.add_argument("--no-vision", action="store_true", help="only the photo check (no network)")
    ap.add_argument("--vision-anyway", action="store_true", help="run the vision step even when the photo check failed")
    ap.add_argument("--no-cache", action="store_true", help="ask the model even if this photo is cached (the answer is still cached)")
    ap.add_argument("--config", help="another config file (default: studio/config.json)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 3 if e.code else 0
    try:
        cfg = cfgmod.load(a.config)
    except (OSError, ValueError) as e:
        print("could not read the config file: %s" % e, file=sys.stderr)
        return 3
    report = run(a.image, cfg, vision=not a.no_vision, vision_anyway=a.vision_anyway, use_cache=not a.no_cache, **kw)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["photo_check"]["status"] == "fail":
        return 1
    return 2 if report["vision"]["status"] == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
