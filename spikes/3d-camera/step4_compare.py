"""Step 4 (spike venv): the one comparison video (8 clips x 3 s, labelled in Arabic) and the render timings of every clip."""
import subprocess, time, numpy as np, cv2
import common, render

CLIPS = [   # (photo, move, approach)
    ("scene", "push", "today"), ("scene", "push", "A1"), ("scene", "push", "A2"),
    ("side", "glide", "today"), ("side", "glide", "A1"), ("side", "glide", "A2"),
    ("top", "push", "today"), ("top", "push", "B"),
]
out = common.OUT / "compare.mp4"
ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{common.W}x{common.H}", "-r", str(common.FPS), "-i", "-",
                       "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
preps, prep_s, timings = {}, {}, {}
t_all = time.perf_counter()
for photo, move, ap in CLIPS:
    if photo not in preps:
        t = time.perf_counter(); preps[photo] = render.Prep(photo); prep_s[photo] = round(time.perf_counter() - t, 2)
    P = preps[photo]
    fn = render.FRAMES[ap]
    lab = cv2.cvtColor(cv2.imread(str(common.OUT / "labels" / f"{photo}-{move}-{ap}.png"), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGBA).astype(np.float32)
    la = lab[..., 3:4] / 255
    gen = 0.0
    for i in range(render.NF):
        t = time.perf_counter(); fr = fn(P, move, i / (render.NF - 1)); gen += time.perf_counter() - t
        y0 = 100
        reg = fr[y0:y0 + 260].astype(np.float32)
        fr[y0:y0 + 260] = np.clip(reg * (1 - la) + lab[..., :3] * la, 0, 255).astype(np.uint8)
        ff.stdin.write(fr.tobytes())
    timings[f"{photo}-{move}-{ap}"] = {"frames": render.NF, "gen_s": round(gen, 2), "ms_per_frame": round(1000 * gen / render.NF, 1)}
    print(photo, move, ap, timings[f"{photo}-{move}-{ap}"], flush=True)
ff.stdin.close(); ff.wait()
total = time.perf_counter() - t_all
common.write_json("compare-timings.json", {"prep_s": prep_s, "prep_detail_s": {k: {a: round(b, 2) for a, b in v.prep_s.items()} for k, v in preps.items()}, "clips": timings, "total_wall_s": round(total, 1),
                                           "frames": len(CLIPS) * render.NF, "video_bytes": out.stat().st_size})
print("done", round(total, 1), "s,", round(out.stat().st_size / 1e6, 1), "MB")
