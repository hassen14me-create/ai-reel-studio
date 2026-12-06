# The reproduction test: the storyboard engine's render of dish2-reference.json against the reference scripts' own output.
#   python compare_reference.py --baseline <dir with d2prev_*.png, dish2_video_only.mp4, dish2_audio.wav>
#                               --new <render dir with frames/f_*.png, video_only.mp4, audio.wav, events.json>
#                               --out <dir>
# Writes <out>/compare.jpg (baseline | new for every still, with its difference) and <out>/compare.json, and prints the
# sound events side by side with the reference's (transcribed from audio_dish2.py). Exit 0 when every still and the
# whole video are within the tolerance (PSNR >= 40 dB) and the soundtrack's samples match.
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# audio_dish2.py's sound effects, in its order: (seconds, sound, what the comment there says)
REFERENCE_SFX = [
    (.3, "pop 1100/260", "تمن pops in"), (.7, "pop 1100/260", "دجاج pops in"), (1.1, "pop 1100/260", "ولحم pops in"),
    (1.45, "whoosh 0.4", "بصينية وحدة! wipe"), (2.55, "whoosh 0.6", "hook text leaves"), (3.05, "pop 900/300", "title"),
    (3.7, "pop 800/250", "chicken callout"), (5.0, "whoosh 0.6", "pan to the meat"), (5.95, "pop 800/250", "meat callout"),
    (6.75, "whoosh 0.9", "pull back to the whole tray"), (8.5, "pop 850/260", "label 1"), (8.7, "pop 910/260", "label 2"),
    (8.9, "pop 970/260", "label 3"), (9.1, "pop 1030/260", "label 4"), (11.8, "whoosh 0.8 down", "fade to the end card"),
    (12.85, "bell 587/740/880", "name reveal"), (13.75, "bell 1175/1480", "shine sweep"), (14.0, "pop 1000/300", "phone number"),
    (14.45, "pop 900/280", "location"), (15.15, "pop 1200/400", "order button"),
]
REFERENCE_MUSIC = {"drums": "0.25 until t < 16.9, ghost notes after 3.0", "melody": "2.65, every 0.3 s while t <= 11.7",
                   "drone": "every 2.4 s from 2.65 before 11.7", "ending": "12.85, every 0.15 s", "final": "D3 at 15.0, D4 at 15.15, doum at 15.15"}


def describe(e):
    if e["sound"] == "pop": return f"pop {e['f0']}/{e['f1']}"
    if e["sound"] == "whoosh": return f"whoosh {e['len']:g}" + ("" if e.get("up", True) else " down")
    return "bell " + "/".join(str(round(f)) for f in e["freqs"])


def psnr(a, b):
    mse = np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2)
    return float("inf") if mse == 0 else 10 * np.log10(255 ** 2 / mse)


def font(size):
    for f in ("arial.ttf", "DejaVuSans.ttf"):
        try: return ImageFont.truetype(f, size)
        except OSError: pass
    return ImageFont.load_default()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    res = {"frames": [], "ok": True}

    # stills
    pairs = []
    for f in sorted(glob.glob(os.path.join(a.baseline, "d2prev_*.png"))):
        t = re.search(r"d2prev_([\d.]+)\.png$", f).group(1)
        g = os.path.join(a.new, "frames", f"f_{t}.png")
        if not os.path.exists(g): continue
        A, B = np.array(Image.open(f).convert("RGB")), np.array(Image.open(g).convert("RGB"))
        d = np.abs(A.astype(int) - B.astype(int))
        r = {"t": float(t), "psnr": psnr(A, B), "max_diff": int(d.max()), "pixels_differing": round(float((d.max(2) > 0).mean() * 100), 4)}
        res["frames"].append(r)
        res["ok"] &= r["psnr"] >= 40
        pairs.append((r, A, B, d))

    # contact sheet: per still, baseline | new | difference x8
    tw, th = 216, 384
    cols = 3
    rows = (len(pairs) + cols - 1) // cols
    cell_w = 3 * tw + 2 * 4 + 16
    sheet = Image.new("RGB", (cols * cell_w + 8, rows * (th + 34) + 50), (18, 18, 18))
    dr = ImageDraw.Draw(sheet)
    dr.text((8, 10), "baseline (render_dish2.py as sent)  |  new (storyboard engine, dish2-reference.json)  |  difference x8",
            fill=(240, 240, 240), font=font(22))
    for k, (r, A, B, d) in enumerate(pairs):
        x0, y0 = 8 + (k % cols) * cell_w, 50 + (k // cols) * (th + 34)
        diff = np.clip(d * 8, 0, 255).astype(np.uint8)
        for j, im in enumerate((A, B, diff)):
            sheet.paste(Image.fromarray(im).resize((tw, th), Image.LANCZOS), (x0 + j * (tw + 4), y0))
        p = "identical" if r["max_diff"] == 0 else f"PSNR {r['psnr']:.1f} dB, max {r['max_diff']}, {r['pixels_differing']}% px"
        dr.text((x0, y0 + th + 6), f"t = {r['t']:.2f} s   {p}", fill=(200, 200, 200), font=font(17))
    sheet.save(os.path.join(a.out, "compare.jpg"), quality=90)

    # whole video: PSNR over every frame
    va, vb = os.path.join(a.baseline, "dish2_video_only.mp4"), os.path.join(a.new, "video_only.mp4")
    if os.path.exists(va) and os.path.exists(vb):
        p = subprocess.run(["ffmpeg", "-hide_banner", "-i", va, "-i", vb, "-lavfi", "psnr", "-f", "null", "-"], capture_output=True, text=True)
        m = re.search(r"PSNR .*average:([\w.]+) min:([\w.]+)", p.stderr)
        res["video"] = {"average_psnr": m.group(1), "min_psnr": m.group(2)} if m else {"error": p.stderr[-400:]}
        if m: res["ok"] &= m.group(2) == "inf" or float(m.group(2)) >= 40

    # soundtrack: sample by sample
    wa, wb = os.path.join(a.baseline, "dish2_audio.wav"), os.path.join(a.new, "audio.wav")
    if os.path.exists(wa) and os.path.exists(wb):
        def pcm(f):
            with wave.open(f) as w: return np.frombuffer(w.readframes(w.getnframes()), np.int16)
        A, B = pcm(wa), pcm(wb)
        same = len(A) == len(B)
        md = int(np.abs(A.astype(int) - B.astype(int)).max()) if same else None
        res["audio"] = {"samples": [len(A), len(B)], "max_diff": md, "identical": same and md == 0}
        res["ok"] &= same and md is not None and md <= 1

    # sound events side by side
    ev = json.load(open(os.path.join(a.new, "events.json"), encoding="utf-8"))
    rows = []
    for i in range(max(len(REFERENCE_SFX), len(ev["sfx"]))):
        r = REFERENCE_SFX[i] if i < len(REFERENCE_SFX) else None
        n = ev["sfx"][i] if i < len(ev["sfx"]) else None
        rows.append({"reference": r and [r[0], r[1], r[2]], "new": n and [n["t"], describe(n), n["why"]],
                     "same": bool(r and n and r[0] == n["t"] and r[1] == describe(n))})
    res["sfx"] = rows
    res["sfx_all_same"] = all(r["same"] for r in rows)
    res["music"] = {"reference": REFERENCE_MUSIC, "new": ev["music"]}
    res["ok"] &= res["sfx_all_same"]
    json.dump(res, open(os.path.join(a.out, "compare.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)

    sys.stdout.reconfigure(encoding="utf-8")
    for r in res["frames"]:
        print(f"still {r['t']:5.2f} s  " + ("identical" if r["max_diff"] == 0 else f"PSNR {r['psnr']:.2f} dB, max diff {r['max_diff']}, {r['pixels_differing']}% of pixels"))
    print("video:", res.get("video"))
    print("audio:", res.get("audio"))
    print(f"{'reference':>8} {'sound':<17}{'new':>8} {'sound':<17} new: why")
    for r in rows:
        ref, new = r["reference"] or ["", "", ""], r["new"] or ["", "", ""]
        print(f"{ref[0]:>8} {ref[1]:<17}{new[0]:>8} {new[1]:<17} {new[2]}  {'same' if r['same'] else 'DIFFERENT'}")
    print("OK" if res["ok"] else "NOT OK")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
