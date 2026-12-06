# Stage 2.5 A1 report — shot detector + paid-test tools (2026-10-14)

Status: **built and tested locally on mock. Not deployed. $0 spent, no paid calls, VPS untouched.**
Waiting for: provider choice (MiniMax direct or fal), prompt files + photos, then deploy approval and the paid test.

## What was built

- `src/scenes.js` — shot detector v1, from the pixels only (never the prompt, never provider metadata):
  - signals: ffmpeg `scdet` score + 64-px grey thumbnails per frame
  - **cut**: scdet ≥ 4 and a thumbnail step ≥ 12, ≥ 3.5× the motion around it, and a single peak (a cut smeared over 2 frames also counts)
  - **flash / insert** (≤ 4 frames, the picture comes back): frames dropped, both sides kept as shots
  - **dissolve**: the ends differ like different pictures, the change is monotonic, the middle frame is a blend of the ends; all blend frames dropped
  - shots = spans between boundaries minus 1 safety frame each side; < 0.5 s not usable; no boundaries = one shot; first-frame mode skips the first second
  - per shot: range, length, motion (slow / fast, for the no-interpolation rule), brightness
- `src/shotfiles.js` — per clip: `shots/sNN.mp4` (frame-exact, CRF 12), `sheet.jpg` (first / middle / last frame per shot), `cuts.jpg` (frames around each boundary, dropped frames framed in red), `check.mp4` (shots back to back, labelled), `detect.json`.
- `bin/split-shots.mjs` — free: the above for any local video.
- `bin/reel-shots.mjs` — the paid-test tool:
  - flags: `--photo --product --prompt-file --mode --model --seconds --resolution --provider --usd-per-second --extra --budget --run --tasks --dry-run --fresh`
  - `--budget` is required and caps the whole run: every task, and every invocation with the same `--run`. It's checked up front (nothing is sent if the estimates don't fit) and again on every reservation.
  - `--dry-run` prints each exact request body (photo shortened) and the estimate, and sends nothing.
  - one generation per task, no automatic regeneration, so the spend stays predictable
  - a clip with the same photo + prompt + settings is reused at $0 (unless `--fresh`)
  - output per task: `raw.mp4`, shots, sheets, check video, `task.json`, and `log.txt` (provider's raw responses; never the key or the request body). Run summary in `summary.json`.
- `src/providers/` — swappable providers, one interface:
  - `minimax`: the existing client, unchanged behaviour
  - `fal`: queue API per fal's docs; `Authorization: Key …`, uses the returned status/response URLs; errors mapped: bad key, balance, content policy, rate limit, server
- `src/prompt.js` — the prompt is an input. Only `{product}` and `{seconds}` are filled; any other `{placeholder}` is refused. The filled text's hash is part of every reuse key.
- `src/generate.js` — the shared helper `runVideoTask` (reserve → create → poll → download → bill) is now used by Stage 2 slots and reel-shots. Stage 2 messages and billing are unchanged.
- `src/config.js` — provider + technical defaults only (model, resolution, ratio, 10 s, mode). `src/pricing.js` — an unknown model's price must be given (`--usd-per-second`), so a budget can't under-count.
- `test-inputs/` (repo root, outside the Docker build context) — `README.md` (test inputs only), `tasks.example.json` (file references only, no wording). Photos there are git-ignored.

## Test results (local, mock, $0)

**Detector — `node test/scenes-check.mjs`: all gated checks pass**

| # | Input | Result |
|---|---|---|
| D1 | F1: cuts at 2.04 / 3.58 / 5.04 / 6.54 s, 24 fps | **pass** — cuts at frames 49 / 86 / 121 / 157 (2.042 / 3.583 / 5.042 / 6.542 s), exact; shots 48 / 35 / 33 / 34 / 82 frames; each shot re-checks clean and its first / last frame match the source |
| D2 | F1 at 30 fps | **pass** — frames 61 / 107 / 151 / 196 (2.033 / 3.567 / 5.033 / 6.533 s), exact |
| D3 | F2: one continuous 10 s shot with two direction reversals and a light change | **pass** — 0 boundaries, 1 shot of 240 frames |
| D4 | F3: soft and fast | **pass** — 0.5 s dissolve found and dropped; crash zoom not a cut; both cuts around the 6-frame shot found, that shot not used; 2-frame flash dropped; 0.25 s dissolve found and dropped |
| D5 | jump cut inside one scene (probe) | **found** (scdet 8.0, step 22× the motion around it) |
| D6 | the real raw MiniMax reel (watermarked) | **pass** — cuts at 2.875 s and 5.958 s, exact; the real crash zoom after the second cut rejected as motion; 3 usable shots |
| D7 | limits sweep | dissolves 4 / 8 / 12 / 24 frames: all found (on the 24-frame one, 2 faint frames ≈ 4 % ghost are kept, one at each end); flashes 1 / 2 / 4 frames: all found; same-scene jump cuts 1 s and 2 s apart: found; **0.5 s apart: missed** (scdet 3.5 < 4, a very small change) |
| D8 | `reference-output` | 16 / 16 cut points found (whip pans at the end of their blur); 2 extra: the 5.0 s beat punch (a sudden 1.00 → 1.12 zoom) and the white flash at 8.0 s |

**Other tests**

- Paid-test tool on mock — `node test/reel-shots-mock.mjs`: **13/13 pass.**
  - dry run sends nothing
  - MiniMax reference mode (cuts found exactly)
  - the re-run reuses the cached clip at $0
  - first-frame mode: no 9:16 ratio sent; nothing from the first second is used
  - fal mode: exact input fields checked
  - fal model without a price is refused before any call
  - budget too small: nothing sent
  - the budget spans invocations of the same `--run`
  - 2 tasks (MiniMax + fal) run in parallel in one run
  - a failed task counts at its estimate and is not retried
  - bad MiniMax key, bad fal key and empty fal balance all stop clearly, and no key appears in the output or the logs
  - an unknown placeholder is refused
  - a fal timeout counts at the estimate
- Unit tests: **40/40** (24 old + 9 detector + 7 prompt / provider).
- **Stage 2 regression (the refactor): the full mock suite passes, all 19 scenarios** (S1–S18, S7b). Messages, call counts and spend are identical; S1 renders a full reel in 276 s.
- Split time for a 10 s 720×1280 clip (laptop): detection ~2.3 s; with shot files, sheets and check video ~10–15 s.

## Differs from the plan / open items

1. **The paid-test budget:** 4 tasks × 10 s × $0.08 = **$3.20** (MiniMax H3 or H3-Max at 768P), so `--budget 3` would refuse the 4th task up front. Options: `--budget 3.2`, an 8 s model comparison, or H3-Max at 480P ($0.50).
2. **fal still needs one free check** once you pick a model:
   - Input field names differ per fal model. Defaults are `prompt`, `image_url`, `duration` (string), `resolution`, `aspect_ratio`; `--extra` adjusts them. I'll check the chosen model's API page before the test.
   - fal's price per model: I'll add it to the price table, or the run uses `--usd-per-second`.
   - Whether fal bills failed tasks: unknown, so they count at the estimate.
   - The photo goes as a ≤ 1280 px JPEG data URI (fal advises small data URIs).
3. **"Max vs Turbo":** MiniMax lists H3 and H3-Max. I found no "Turbo" model in what I've checked. The model is just a flag, and a model without a known price needs `--usd-per-second`.
4. **Detector limits:**
   - jump cuts within one scene smaller than ~1 s of camera movement can be missed
   - on dissolves as long as 1 s, one faint frame (≈ 4 % ghost) may stay at each end
   - a dissolve between two very similar pictures would be missed (the ends must differ)
5. **Stage 2's `templates/product-reel-v1/shots.json` still holds slot prompt wording** (this conflicts with change 2). It isn't touched in A1; moving it out is your call.
6. Not in the plan's file list: `src/shotfiles.js` and `src/prompt.js` (split out to keep `scenes.js` pure). No Dockerfile change was needed.
7. `/data/shots-test/` results are not auto-deleted (you'll want to review them); the raw clips are also in the 30-day generation cache.
8. **Container ffmpeg is Debian 5.1.9.** scdet exists there, but the boundaries haven't been confirmed in the container yet. That's deploy step 4 (free).

## Next steps (each needs your OK)

1. Tell me the provider (MiniMax direct or fal) and the models; I check their docs and prices (free).
2. Put your prompt files and photos in `test-inputs/` and fill the tasks file.
3. Deploy A1 to the VPS, asking at each step:
   - back up the code
   - copy the files
   - run `docker compose build`, then `up -d` while the queue is idle
   - copy the fixtures and `test-inputs/` into `/opt/render/data/inbox/`
   - run `split-shots` on the fixtures in the container (free)
4. I show you the exact command and its `--dry-run` output; **you run the paid test**:
   ```bash
   docker exec render-render-1 node bin/reel-shots.mjs --dry-run --tasks test-inputs/tasks.json --budget 3.2 --run paidtest1
   docker exec render-render-1 node bin/reel-shots.mjs --tasks test-inputs/tasks.json --budget 3.2 --run paidtest1
   ```
   Results go to `/opt/render/data/shots-test/paidtest1/`: per task, `sheet.jpg`, `cuts.jpg`, `check.mp4`, `task.json`.
