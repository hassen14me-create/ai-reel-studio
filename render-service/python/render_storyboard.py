# Storyboard video engine, command line. Run with the storyboard venv's Python (render-service/python/requirements.txt).
#   check  --storyboard sb.json --analysis photo.analysis.json --photo photo.jpg --profile profile.json
#          resolves the storyboard, places the labels, runs the safe-zone check; prints the summary as JSON
#   render (same inputs) --out <dir> [--frames 0.5,4.3] [--no-video] [--workers N]
#          <dir>/ video_only.mp4 (x264, no sound), audio.wav, timeline.json, events.json, textboxes.json,
#          frames/f_<t>.png (with --frames), render.json; the last line on stdout is the summary as JSON
#          with --track track.json: cut to a checked track instead of the pack's own music (track mode, storyboard/track.py)
#          with --sources sources.json: the other photos of a version-3 storyboard, {"<id>": {"photo": "b.jpg", "analysis": "b.analysis.json"}}
#          (paths relative to that file; the --photo and --analysis are the source "main")
#   music  --pack home|grill|sweets --out clip.wav [--seconds 12] [--classic]
#          the pack's band alone (sound/packs/<pack>.py) over a short clip's sections (intro, build, drop, ending), no picture
#          effects, for listening; --classic: the version-1 synthesized music instead (needs the pack's look, styles/food/)
#   track-detect  --audio <file next to the json> --out track.json [--meter 4/4|3/4|6/8] [--preview preview.m4a]
#          the beat tracker on a new file: a draft track.json (checked: false) and the clip to check it by ear
#   track-preview --track track.json --out preview.m4a     the clip again (after a hand correction)
#   track-check   --track track.json [--ok]                 checks the json and its file; --ok marks it checked
#   sheet  --manifest sheet.json --out sheet.jpg [--width 270]
#          one row of key frames per storyboard; the manifest lists {name, storyboard, analysis, photo, profile}
#          with paths relative to the manifest
# A storyboard that breaks a rule exits 2 with {"error", "problems": [...]} on stderr.
import argparse
import json
import os
import sys
import time

from storyboard.beats import AudioError
from storyboard.photo import PhotoError
from storyboard.timeline import StoryboardError, shop_from_profile


def _read(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def job_of(storyboard, analysis, photo, profile, track=None, sources=None):
    pf = _read(profile)
    job = {"storyboard": _read(storyboard), "analysis": _read(analysis), "photo": os.path.abspath(photo),
           "shop": shop_from_profile(pf, os.path.dirname(os.path.abspath(profile)))}
    if sources:
        base = os.path.dirname(os.path.abspath(sources))
        job["sources"] = {k: ({"kind": "video", "video": os.path.join(base, v["video"])} if v.get("kind") == "video" else
                              {"photo": os.path.join(base, v["photo"]), "analysis": _read(os.path.join(base, v["analysis"])), **({"kind": v["kind"]} if "kind" in v else {}),
                               **({"cutout": os.path.join(base, v["cutout"]), "place": v["place"]} if "cutout" in v else {}),
                               **({"matte": v["matte"]} if "matte" in v else {})})
                          for k, v in _read(sources).items()}
    if track:
        from storyboard.track import load_track
        job["track"] = load_track(track)
    return job


def default_workers():
    env = os.environ.get("STORYBOARD_WORKERS")
    if env: return max(1, int(env))
    return max(1, min(4, (os.cpu_count() or 2) - 1))


def summary_of(R, boxes, bad):
    from storyboard.sheet import key_moments
    tl = R.tl
    return {"length": tl["length"], "fps": tl["fps"], "frames": tl["frames"], "layout": tl["layout"], "look": tl["look"],
            "hook": tl["hook"].get("style", "pop"), "labels": tl.get("labels", "pill"),
            "scenes": [f"{s['block']} {s['dur']}s" for s in tl["scenes"]],
            "key_moments": [{"what": w, "t": t} for w, t in key_moments(tl)],
            "labels": [{"label": c["label"], "t": [c["t0"], c["t1"]], "offset": c["offset"], "placed": c["placed"]} for c in tl["callouts"] if not c.get("dropped")],
            "sound_events": len(tl["sfx"]), "text_boxes": len(boxes), "outside_safe_zone": len(bad),
            "outside": sorted({b["what"] for b in bad}),
            **({"track": {k: tl["music"][k] for k in ("track", "tempo", "meter", "beat", "multiplier", "start", "drop_at", "hook_end",
                                                      "end", "jump", "card_shift", "fade")} | {"segments": len(tl["music"]["segments"])}}
               if tl.get("track") else {})}


def main(argv=None):
    from storyboard.video import build, render_video, save_frames
    ap = argparse.ArgumentParser(prog="render_storyboard.py")
    ap.add_argument("command", choices=["check", "render", "sheet", "music", "track-detect", "track-preview", "track-check"])
    for k in ("storyboard", "analysis", "photo", "profile", "out", "frames", "manifest", "pack", "track", "audio", "meter", "preview", "sources"):
        ap.add_argument(f"--{k}")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--workers", type=int)
    ap.add_argument("--width", type=int, default=270)
    ap.add_argument("--seconds", type=float, default=12.0)
    ap.add_argument("--ok", action="store_true")
    ap.add_argument("--classic", action="store_true")
    a = ap.parse_args(argv)

    if a.command.startswith("track-"):
        from storyboard import track as T
        if a.command == "track-detect":
            if not (a.audio and a.out): ap.error("track-detect needs --audio and --out")
            if a.meter and a.meter not in T.METERS: ap.error(f"--meter: {', '.join(T.METERS)}")
            tr = T.detect(a.audio, a.out, a.meter)
            res = {"track": os.path.abspath(a.out), **{k: tr[k] for k in ("tempo", "meter", "first_beat", "drop", "loop", "ending", "key")},
                   "bars": len(tr["bar_starts"]), "warnings": tr["detected"]["warnings"]}
            if a.preview: res["preview"] = T.preview(T.load_track(a.out, need_checked=False), a.preview)
            print(json.dumps(res, ensure_ascii=False))
            return 0
        if not a.track: ap.error(f"{a.command} needs --track")
        if a.command == "track-preview":
            if not a.out: ap.error("track-preview needs --out")
            print(json.dumps(T.preview(T.load_track(a.track, need_checked=False), a.out)))
            return 0
        tr = T.mark_checked(a.track) if a.ok else T.load_track(a.track, need_checked=False)
        print(json.dumps({"track": os.path.abspath(a.track), "checked": tr["checked"], "tempo": tr["tempo"], "meter": tr["meter"],
                          "bars": len(tr["bar_starts"]), "drop": tr.get("drop"), "loop": tr.get("loop"), "ending": tr.get("ending")}))
        return 0

    if a.command == "music":
        from storyboard.audio import soundtrack, write_wav
        from storyboard.timeline import load_style, music_plan
        if not (a.pack and a.out): ap.error("music needs --pack and --out")
        L = a.seconds
        if not a.classic:
            from storyboard.sound import arrange as A, effects as FX
            band = A.load_pack(a.pack)
            pl = A.clip_plan(band, L)
            music, info = A.render(band, pl, 4)
            mix, m = FX.master(music, A.SR, -14.0, -2.0)
            out = write_wav(mix, a.out)
            print(json.dumps({"music": os.path.abspath(a.out), "pack": a.pack, "seconds": L, **out, "lufs": m["lufs"], "true_peak": m["true_peak"],
                              "sections": [[s["name"], s["t0"], s["t1"]] for s in pl["sections"]], "melody_share": info["melody_share"]}))
            return 0
        st = load_style("food", {"pack": a.pack})
        bar = len(st["music"]["pattern"]) * 60 / st["music"]["bpm"] / st["music"].get("steps_per_beat", 2)
        # a short timeline with no pictures: the melody from the second bar, the ending and the last notes before the end
        tl = {"length": L, "seed": 4, "sfx": [], "hook": {"exit": [bar, bar]},
              "end": {"t0": round(L - 2.6, 6), "name": [round(L - 2.4, 6)], "button": [round(L - 1.5, 6)]}}
        tl["music"] = music_plan(tl, st)
        info = write_wav(soundtrack(tl, st), a.out)
        print(json.dumps({"music": os.path.abspath(a.out), "pack": a.pack, "seconds": L, **info}))
        return 0

    if a.command == "sheet":
        from storyboard.sheet import contact_sheet, frames_row
        if not (a.manifest and a.out): ap.error("sheet needs --manifest and --out")
        base = os.path.dirname(os.path.abspath(a.manifest))
        rows = []
        for it in _read(a.manifest):
            p = lambda k: os.path.join(base, it[k])
            R = build(job_of(p("storyboard"), p("analysis"), p("photo"), p("profile"), it.get("track") and p("track")))
            t0 = time.perf_counter()
            tiles = frames_row(R, a.width)
            lk = R.tl["look"]
            rows.append((f"{it['name']}  ·  {lk['pack']} / {lk['accent']} / {lk['end_card']}  ·  {R.tl['length']} s  ·  {len(R.tl['scenes'])} scenes  ·  {R.tl['layout']} layout", tiles))
            print(f"{it['name']}: {len(tiles)} frames in {time.perf_counter() - t0:.1f} s", flush=True)
        contact_sheet(rows, a.out, a.width)
        print(json.dumps({"sheet": os.path.abspath(a.out), "rows": len(rows)}))
        return 0

    for k in ("storyboard", "analysis", "photo", "profile"):
        if not getattr(a, k): ap.error(f"--{k} is required")
    job = job_of(a.storyboard, a.analysis, a.photo, a.profile, a.track, a.sources)
    t0 = time.perf_counter()
    R = build(job)
    boxes, bad = R.probe()
    timings = {"build_and_check": round(time.perf_counter() - t0, 1)}
    summ = summary_of(R, boxes, bad)
    if R.tl["safe_zone"] and bad:
        raise StoryboardError([f"{b['what']} leaves the safe zone at {b['t']} s ({[round(v) for v in b['box']]})" for b in bad[:12]])
    if a.command == "check":
        print(json.dumps(summ, ensure_ascii=False))       # one line, like render's summary (the Node side reads the last line)
        return 0

    if not a.out: ap.error("render needs --out")
    os.makedirs(a.out, exist_ok=True)

    def public(o):
        """The timeline without the renderer's own sprites and cameras (its "_" keys)."""
        if isinstance(o, dict): return {k: public(v) for k, v in o.items() if not k.startswith("_")}
        if isinstance(o, list): return [public(v) for v in o]
        return o

    def w(name, obj):
        with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
            json.dump(public(obj), f, ensure_ascii=False, indent=1)
    w("timeline.json", R.tl)
    w("events.json", {"sfx": R.tl["sfx"], "music": R.tl["music"]})
    w("textboxes.json", {"safe_zone": R.safe, "outside": bad, "boxes": boxes})
    if a.frames:
        t = time.perf_counter()
        save_frames(R, [float(x) for x in a.frames.split(",")], os.path.join(a.out, "frames"))
        timings["frames"] = round(time.perf_counter() - t, 1)
    if not a.no_video:
        from storyboard.audio import soundtrack, write_wav
        from storyboard.track import track_soundtrack
        t = time.perf_counter()
        mix = track_soundtrack(R.tl, R.st, job["track"]) if R.tl.get("track") else soundtrack(R.tl, R.st)
        summ["audio"] = write_wav(mix, os.path.join(a.out, "audio.wav"))
        if R.tl.get("master"): summ["audio"]["master"] = R.tl["master"]
        timings["audio"] = round(time.perf_counter() - t, 1)
        workers = a.workers or default_workers()
        v = render_video(R, job, os.path.join(a.out, "video_only.mp4"), workers, log=lambda m: print(m, flush=True))
        timings.update({"video": v["seconds"], "seconds_per_frame": v["seconds_per_frame"], "workers": v["workers"]})
    timings["total"] = round(time.perf_counter() - t0, 1)
    summ["timings"] = timings
    w("render.json", summ)
    print(json.dumps(summ, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr): s.reconfigure(encoding="utf-8")   # Arabic labels on a Windows console
    try:
        sys.exit(main())
    except (StoryboardError, PhotoError, AudioError) as e:
        problems = getattr(e, "problems", [str(e)])
        print(json.dumps({"error": str(e), "problems": problems}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
