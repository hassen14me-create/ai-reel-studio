# The beat tracker's proof as a table: the test tracks (track_synth.py) and the three synthesized pack clips, each run
# through track-detect (a draft track.json and its preview clip), the detected values next to the true ones.
#   cd render-service/python && <venv python> tests/bench_tracks.py [--out ../test/out/storyboard/tracks] [--clips <dir of home/grill/sweets.wav>]
import argparse
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from storyboard import beats as BT, track as T  # noqa: E402
import track_synth as TS  # noqa: E402

# the pack clips (render_storyboard.py music --seconds 12 --classic, version 1's synthesized music: the band's clips have their own
# sections, see bench_music.py): drums from "start", the melody and the drone from the second
# bar (the drop: where the clip becomes full), the ending (the last bar before the button at 10.5 s)
CLIPS = {"home": {"tempo": 100, "meter": "4/4", "first_beat": .25, "first_bar": .25, "drop": 2.65, "ending": 9.85},
         "grill": {"tempo": 120, "meter": "4/4", "first_beat": 0.0, "first_bar": 0.0, "drop": 2.0, "ending": 10.0},
         "sweets": {"tempo": 100, "meter": "6/8", "first_beat": 0.0, "first_bar": 0.0, "drop": 1.2, "ending": 9.6}}


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "..", "..", "test", "out", "storyboard", "tracks"))
    ap.add_argument("--clips", default=os.path.join(HERE, "..", "..", "test", "out", "storyboard", "audio"))
    a = ap.parse_args()
    rows = []
    for c in TS.CASES:
        d = os.path.join(a.out, slug(c["name"]))
        os.makedirs(d, exist_ok=True)
        x, truth = TS.make(c)
        wav = os.path.join(d, "track.wav")
        TS.write(wav, x)
        rows.append((c["name"], truth, d, wav))
    for name, truth in CLIPS.items():
        src = os.path.join(a.clips, f"{name}.wav")
        if not os.path.isfile(src): print(f"(no {src}: skipped)"); continue
        d = os.path.join(a.out, f"pack-{name}")
        os.makedirs(d, exist_ok=True)
        wav = os.path.join(d, f"{name}.wav")
        shutil.copyfile(src, wav)
        rows.append((f"{name} pack clip", truth, d, wav))
    tol = .02
    out = []
    for name, truth, d, wav in rows:
        tr = T.detect(wav, os.path.join(d, "track.json"))
        pv = T.preview(T.load_track(os.path.join(d, "track.json"), need_checked=False), os.path.join(d, "preview.m4a"))
        bad = []
        if abs(tr["tempo"] - truth["tempo"]) / truth["tempo"] > .005: bad.append("tempo")
        if tr["meter"] != truth["meter"]: bad.append("meter")
        if abs(tr["first_beat"] - truth["first_beat"]) > tol: bad.append("first beat")
        if abs(tr["bar_starts"][0] - truth["first_bar"]) > tol: bad.append("bars")
        want_drop = f"{truth['drop']:.3f}"
        if tr["drop"] is None or abs(tr["drop"] - truth["drop"]) > tol: bad.append("drop")
        en = tr["ending"]["start"] if tr["ending"] else None
        if (truth["ending"] is None) != (en is None) or (en is not None and abs(en - truth["ending"]) > tol): bad.append("ending")
        f = lambda v: "-" if v is None else f"{v:.3f}"
        out.append([name, f"{truth['tempo']} / {tr['tempo']:.2f}", f"{truth['meter']} / {tr['meter']}",
                    f"{truth['first_beat']:.3f} / {tr['first_beat']:.3f}", f"{truth['first_bar']:.3f} / {tr['bar_starts'][0]:.3f}",
                    f"{want_drop} / {f(tr['drop'])}", f"{f(truth['ending'])} / {f(en)}", (tr["key"] or {}).get("tonic", "-"),
                    f"{tr['detected']['timing_spread_ms']}", "ok" if not bad else "off: " + ", ".join(bad),
                    os.path.relpath(os.path.join(d, "preview.m4a"), a.out).replace(os.sep, "/")])
    head = ["track", "tempo true / found", "meter", "first beat (s)", "first bar (s)", "drop (s)", "ending (s)", "key", "spread ms", "result", "preview"]
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for r in out: print("| " + " | ".join(r) + " |")


if __name__ == "__main__":
    main()
