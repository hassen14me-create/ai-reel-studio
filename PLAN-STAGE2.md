# Stage 2 plan — photo in, reel out (approved 2026-10-14)

Approved by Hassan with changes 1–3 and a note (folded in below).

## MiniMax facts (docs checked 2026-10-14)

- API flow:
  - `POST /v2/video_generation` → `task_id`.
  - Poll `GET /v2/query/video_generation/{id}` about every 10 s.
  - Download `content.url` (time-limited) the moment the task succeeds.
  - Limits: 300 RPM, 30 in flight.
- Models:
  - `MiniMax-H3`: 768P/2K, 4–15 s.
  - `MiniMax-H3-Max`: 480P/768P, 5–15 s.
- Prices:
  - Both models: $0.08/s at 768P.
  - Input images: first 5 free per task on H3 (2 on H3-Max).
  - `image-01`: $0.0035 per image.
- Query `usage.output_seconds` has no price field: cost = seconds × price from config.
- Image-to-video (first frame): the ratio always follows the input image. Reference-to-video (`reference_image`) accepts `ratio: "9:16"`.
- `image-01` image-to-image `subject_reference` is documented for portraits only (`type: character`).
- No bracket camera tokens for H3: camera moves are written as prose.

## Changes from Hassan

1. Failed tasks count at the estimated cost (seconds × price) until the console confirms failures aren't billed. Caps must never under-count.
2. Each MiniMax task waits at most ~15 min, then the slot fails with a clear error. Each clip is downloaded as soon as it's ready.
3. Generated shots are kept 30 days; job files 7 days.
4. Note: if first-frame (a) or restyle (c) wins the bake-off, use 7 s shots (the first second is skipped).

Defaults: model `MiniMax-H3`, daily cap resets at midnight Baghdad time, HEIC rejected (JPG/PNG/WEBP only).

## Build

- `src/minimax.js`:
  - create / poll / download; `image-01`.
  - Retries on 429/5xx; clear errors for 401 / 402 / 1026.
  - Key never logged; `MINIMAX_BASE_URL` for the mock.
- `templates/product-reel-v1/shots.json`: per-slot prompts with `{product}`, the shared rules, model 768P 6 s 9:16, mode wording.
- `src/generate.js`:
  - 3 slots in parallel: cache → spend check → create → poll (≤ 15 min) → download → validate (length, vertical ±10 % of 9:16, hidden cuts, watermark).
  - One automatic retry per slot, then a clear failure.
  - Cache key: photo hash + filled prompt + model/resolution/duration/mode.
- Spend:
  - `/data/spend/ledger.jsonl`; estimate reserved before create.
  - Settled with `usage.output_seconds` on success, at the estimate on failure.
  - `MAX_JOB_SPEND_USD` (2), `MAX_DAILY_SPEND_USD` (10).
- API:
  - `POST /reels {photo, product, template, variables, music?, callbackUrl?}` → `reelId`.
  - `GET /reels/:id`: per-step and per-slot status, attempts, costs, warnings, timings (generation / prep / render / post).
  - `/video`, `/preview`, `/log`. Same one-at-a-time queue as jobs.
- Zoom fix: the fastest window skips shotB ranges shown in the previous 2 s. Ramp 1.0 → 1.35 `power3.in` plus horizontal blur. Frame strip of 7.6–8.1 s.
- Mock MiniMax with scripted per-slot outcomes and a call counter.

## Tests

- Local (mock):
  - Full reel.
  - Text-only re-render: 0 calls, $0.
  - Hidden cut once → retry → OK.
  - Hidden cut ×2 → fail.
  - Failure ×2 → fail.
  - Timeout → fail.
  - Job cap → fail; daily cap → fail.
  - All failures: clear error + failed callback.
- VPS (later, asking before each change):
  - Bake-off (a)/(b)/(c) on shotC, ≤ $3 → show Hassan.
  - Full reel from inside n8n (time split, cost, RAM, n8n health).
  - Text-only re-render at $0.
  - Stage total ≤ $6.
