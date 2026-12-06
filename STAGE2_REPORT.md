# Stage 2 report — photo in, reel out (2026-10-14)

Status: **deployed to the VPS; MiniMax key accepted (free check, 2026-10-14 01:06 Baghdad time); MiniMax spend $0.**
Waiting for: Hassan's photos, then bake-off → live reel.

## Second deploy (2026-10-14 01:06): checker fix + raw responses

- Code backed up to `/opt/render/backups/code-202610140106.tgz`; `.env` not touched.
- Image rebuilt (4 s), render restarted, healthy; n8n/Caddy untouched.
- In each reel's log: every MiniMax response (create, query, image-01, errors; status + body, ≤ 4000 chars).
  Identical consecutive poll answers are counted, not repeated. Never the key, never the request body (which holds the photo).
- **Free key check (live):**
  ```
  raw: GET /v2/query/video_generation/0000000000000000 -> HTTP 500 {"type":"error","error":{"type":"server_error","message":"record not found (1000)","http_code":"500"},"request_id":"071dec94e45cb4de8b1f96cdf2770e2d"}
  key accepted (MiniMax looked up the made-up task id and found no record)
  ```
  Spend after the check: $0, 0 generations.
- Live API vs docs:
  - An unknown task gives HTTP 500 "record not found (1000)" (docs: 400 "invalid task_id").
  - No `error.code` field; the code is only inside the message.
  - `http_code` is a string ("500").
  - The client handles all three.

## Deploy (2026-10-14)

- Before the code was updated:
  - `/opt/render/backups/code-202610140057.tgz` (code only).
  - `.env` → `.env.bak-202610140057` (mode 600).
- `.env` gained `MAX_JOB_SPEND_USD=2` and `MAX_DAILY_SPEND_USD=10` (only key names were printed).
- `.dockerignore` keeps `backups/` and all `.env*` out of the build context.
- Image rebuilt (4 s, app layers only); `render-render-1` restarted, healthy.
- `/health` from inside n8n: `minimax.configured: true`, endpoint `api.minimax.io`, caps $2 / $10, today $0.
- n8n and Caddy were not restarted (same start time, 0 restarts).
- **Key check:** `bin/check-minimax.mjs` printed `MiniMax server error (record not found (1000))`, exit 1. Nothing was spent and the key wasn't printed.
  - The live API answers an unknown task id with a 5xx "record not found (1000)", not the documented 400 "invalid task_id".
  - That answer means the key passed authentication: a bad key gets 1004/2049 before any lookup. So the key is very likely valid.
  - Fixed locally:
    - "record not found" → "key accepted".
    - Codes are now also read from messages like "(1008)".
    - Polling treats a not-yet-visible task as transient.
  - The mock now answers exactly like the live API; S13–S15 pass. **Not deployed yet.**

## Changes after the first review (in this deploy)

- A cut/flash in a part of a shot the template never reads is trimmed instead of regenerated. Only a cut inside the used part (beyond the first 0.3 s) means regenerate; for shotB the zoom picks from what's left.
- Photo/music/clip URLs are downloaded at submit time; only the file name + a sha256 prefix are kept. Mock test S18 shows a Telegram-style bot token appears nowhere (job file, log, API, callback, service log, ledger).
- `shots.json`: per-slot `seconds` (6 each); first-frame modes request one more second. Checked at start against the template minimum and MiniMax's 4–15 s.
- Crash zoom: `power2.in` 1.0 → 1.5. Per frame from 7.75 s: 1.00, 1.01, 1.06, 1.13, 1.22, 1.35 on the last frame before the flash. `hyperframes check` passes.
- Mock suite: 19 scenarios, all pass. Unit tests: 24/24.

## What was built

- `POST /reels {photo, product, template, variables, music?, options?, callbackUrl?}` → `reelId`.
  - `GET /reels/:id` shows:
    - steps (photo, generation, prep, music, render, post, preview)
    - per slot: status, MiniMax attempts (task id, status, seconds, USD, error), cached, clip size, trim window
    - spend (reel, today, caps); timings (generation / prep / render / post); warnings
  - `/reels/:id/video`, `/preview`, `/log`; `GET /spend`. `/health` shows whether a MiniMax key is set (never the key).
- `src/minimax.js`: v2 create / query / download, image-01. Error codes read from `base_resp.status_code`, `error.code`, HTTP status and `task.error.code`:

  | Code | Meaning | Action |
  |---|---|---|
  | 1004 / 2049 | bad key | stop at once: "MiniMax key is invalid" |
  | 1008 | no balance | stop at once: "MiniMax balance is empty, top up" |
  | 1026 | blocked input | fail, no retry |
  | 1027 | blocked output | regenerate once |
  | 1002 / 5xx | rate limit / server error | retry with backoff |

  The key is never logged and is scrubbed from errors.
- `templates/product-reel-v1/shots.json`: Hassan's three slot prompts + shared rules, `{product}` filled in. MiniMax-H3, 768P, 9:16. Modes:
  - (b) `reference`: 6 s.
  - (a) `first-frame`: 7 s, first second skipped.
  - (c) `restyle`: 7 s, first second skipped.
- `src/generate.js`, per slot in parallel:
  1. Generation cache (photo hash + prompt + settings, kept 30 days).
  2. Spend reservation.
  3. Create, poll every 10 s for ≤ 15 min, download as soon as the task succeeds (fresh URL if expired).
  4. Checks: length, vertical 9:16 ±10 %, resolution, hidden cuts.
  - A cut/flash only in the first or last 0.3 s is trimmed off (if the slot minimum still fits); a cut in the middle or a failed task → one regeneration.
  - A timeout fails the slot.
  - After bad key / no balance, no slot starts anything new. Finished shots stay cached, so the re-run pays only for the missing ones.
- `src/spend.js`:
  - Every generation reserves its estimate first. Success is billed at reported seconds × price; failed / timed-out tasks stay at the estimate; requests MiniMax refused cost $0.
  - Caps `MAX_JOB_SPEND_USD` (2) and `MAX_DAILY_SPEND_USD` (10); the day resets at Baghdad midnight.
  - The ledger is re-read when another process (the bake-off) writes to it.
- Zoom fix (7.75–8.0 s):
  - The zoom window skips the shotB ranges shown in the previous 2 s (computed from the cut list: v7 1.95–2.95 s, v10 0.55–0.80 s).
  - In first-frame modes the still-photo second is cut before prep, so the picker can't choose it.
  - Ramp 1.0 → 1.35 `power3.in` + horizontal blur (same as the whips).
  - `hyperframes check` still passes.
- Tools:
  - `bin/check-minimax.mjs`: key check that can't cost money (queries a made-up task id).
  - `bin/bakeoff.mjs`: shotC in (a)/(b)/(c), $3 budget, sheet + clips + summary.

## Mock tests (local, `node test/stage2-mock.mjs`, all 18 pass)

| # | Case | Result | MiniMax calls | Spend |
|---|---|---|---|---|
| S1 | full reel | done in 225 s (generation 9 s mock, prep 103 s, render 78 s, post 28 s) | 3 | $1.44 |
| S2 | same photo, new texts | done in 114 s | **0** | **$0** |
| S3 | hidden cut once on shotB | regenerated, done | 4 | $1.92 |
| S16 | first-frame mode | done; 7 s requests, every slot used from 1 s; zoom window 5.54 s raw | 3 | $1.68 |
| S17 | glitch in the first 0.21 s (A), flash in the last 0.25 s (C) | trimmed (A from 0.25 s, C to 5.75 s), **no regeneration** | 3 | $1.44 |
| S4 | hidden cut twice | failed: "shotC: no usable clip after 2 generations (… hidden cut …)" | 4 | $1.92 |
| S5 | failed twice (1026) | failed: "shotA: no usable clip after 2 generations (…1026…)" | 4 | $1.92 |
| S6 | task never finishes | failed: "shotB: MiniMax task … did not finish within …; counted at the estimate" | 3 | $1.44 |
| S7 | no balance on create (1008) | failed at once: "MiniMax balance is empty, top up … Finished shots are saved (shotA, shotB); a re-run only pays for shotC." | 3 | $0.96 |
| S7b | re-run after top-up | done, only shotC generated | 1 | $0.48 |
| S11 | balance runs out mid-task | failed at once, no regeneration, A/C saved | 3 | $1.44 |
| S12 | blocked output twice (1027) | regenerated once, then failed | 4 | $1.92 |
| S13 | bad key (`base_resp` 2049) | failed: "MiniMax key is invalid", one call per slot | 3 | $0 |
| S14 | wrong key (401/1004) | failed: "MiniMax key is invalid"; key not in response or log | 3 | $0 |
| S15 | key check tool | good key → "key accepted", bad → "MiniMax key is invalid" | 0 | $0 |
| S8 | job cap $1.00 | failed: "spend cap: this reel has used $0.96 of its $1.00 limit …" | 2 | $0.96 |
| S9 | daily cap | failed: "spend cap: … of today's … limit is used (…resets at midnight Asia/Baghdad)" | 1 | $0.48 |
| S10 | missing product | HTTP 400 | 0 | — |

Every failure produced a `failed` callback carrying the same error text. Unit tests: 22/22.

## Files

- Frame strip 7.6–8.1 s, old (top) vs new zoom (bottom): `test-renders/stage2/zoom-strip-7.6-8.1.jpg` (small copy: `-small.jpg`).
- New zoom test render (today's clips): `test-renders/stage2/zoom-fix-test-render.mp4`.

## Notes / differs from the brief

- MiniMax image-to-video copies the photo's aspect ratio, so (a) uses a 9:16 canvas.
- `image-01` subject reference is documented for portraits only; (c) may not keep the shoe.
- Today's shotB is only 3 s, so the new zoom (from 0–0.375 s) sits close to the 0.55–0.80 s shot before it. With 6 s production clips the picker uses the unused 3–6 s range (mock run: 5.54 s).
- Edge trims follow the 0.3 s rule exactly. The template only reads the first ~4.8 / 3.1 / 2.5 s of each 6 s shot, so a later rule could also trim any cut after that range instead of regenerating.
- The bake-off's 7 s first-frame/restyle clips cost $0.56 each: (a) + (b) + (c) ≈ $1.60.
