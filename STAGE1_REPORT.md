# Stage 1 report — render service (2026-10-13)

## What was built

- `render-service/templates/product-reel-v1` — the reference reel as a template.
  - Fixed: the 17 cuts, whips, flash, shakes, text animations, SFX and 24 fps.
  - Clip slots: shotA / shotB / shotC (see PLAN.md for the cut map).
  - Variables: `word1-3`, `endTitle` (1–3 words), `cta`, `accent`. Text that is too wide auto-shrinks.
- `src/prep.js` — clip prep:
  - watermark auto-crop (only when the same logo is found through the whole clip)
  - hidden-cut split and re-join (cuts are returned as warnings)
  - minterpolate to 48 fps
  - upscale + unsharp + grain
  - reversed variant, and a native-24-fps "fastest window" for the zoom cut
  - only the seconds the template reads are processed; results are cached by input hash.
- Recipe check: the shipped `a1/a2/a2r/a3/zoom/h` were rebuilt from `raw-inputs`. Size, fps and frame counts are identical; SSIM is 0.988–0.993 against the CRF 18 copies.
- Audio:
  - Music is trimmed to 18 s, normalized to −15.5 LUFS and faded out over the last 1.5 s.
  - The final mix is set to −14 LUFS with a −1 dBTP ceiling.
- HTTP service (Node 22, `node:http`):
  - Endpoints: `POST /jobs`, `GET /jobs/:id`, `/video`, `/preview` (3x2 sheet), `/log`, `GET /jobs`, `/health`.
  - `RENDER_TOKEN` bearer is required.
  - One-at-a-time FIFO queue, persisted on disk (re-queued after a restart).
  - `nice 19` + `ionice -c3`; callback with retries; 7-day cleanup.
  - Delivery encode at 12 Mbps two-pass (~27 MB), with the 45 MB size guard as a backstop.
  - URL inputs: http(s) only, 200 MB cap, 180 s timeout.
- Container (`/opt/render`, compose project `render`):
  - Follows HyperFrames' own `Dockerfile.render`; chrome-headless-shell is pinned to 152.0.7977.30.
  - Runs as non-root under tini.
  - Joins `n8n_default` as an external network, with no published ports.
  - Limits: 5 GB RAM (no swap), 3 CPUs, CPU weight 256, `shm_size 1gb`, json-file logs 10 MB x 3.
- VPS: 4 GB `/swapfile` + `vm.swappiness=10` (fstab backed up to `/etc/fstab.bak-20261013`).
  Token generated into `/opt/render/.env` (600) without being printed.
- Tests: 13 unit tests, `hyperframes check` (0 errors, 0 warnings, contrast passes), done-test scripts in `render-service/test/`.

## Done-tests (VPS unless noted)

| # | Result |
|---|---|
| 1 Same video | **Pass.** Today's clips (shotA = raw seg 1 + seg 3, shotB = seg 2, shotC = hero) vs `reference-output`. Grain off: SSIM 0.962 / 0.962 / 0.968 / 0.997 / 0.979 / 0.973 at 0.1 / 2.6 / 4.0 / 8.0 / 8.2 / 15.3 s. Grain on: 0.881–0.998 (the grain lowers SSIM). Identical by eye. Only planned difference: the 7.75–8.0 s zoom cut (decision C). |
| 2 New text | **Pass.** New words + 3-word end title. Text-free frames (0.1 / 8.2 / 11.2 s) are bit-identical; only the text bands change. Extra local run: auto-shrink (title 176 → 142 px) and a silver accent. |
| 3 From n8n | **Pass.** `docker exec n8n-n8n-1 wget -qO- http://render:8080/health` → ok. Full job submitted and downloaded from inside n8n: **425 s total** (prep 215 s, render 188 s, post+preview 8 s). Peak host RAM **3.1 GiB used** (baseline 1.2), render container 2.55 GiB, 4.7 GiB still available, swap 0. Text-only re-render (cached prep): 215 s. |
| 4 Nothing broke | n8n + Caddy: same start time, 0 restarts. `/healthz` 200 in 45–58 ms afterwards, and 102/102 OK during the render (median 59 ms, max 85 ms). No new n8n error lines since the deploy. `/opt/n8n` unchanged. **Waiting on Hassan:** confirm a live bot still answers. |

Prep per shot on the VPS (3 shots in parallel, cold): shotA 215 s, shotB 197 s, shotC 99 s.
Laptop (i5-1135G7): 261–272 s cold, 97–132 s cached.

## Follow-ups after approval (2026-10-13)

Both were run on the VPS from inside n8n with the same sampler, using today's clips with prep cached.

**1. Speed: 2 capture workers, low-memory mode off. Reverted.**

| | Current (auto = low-memory, 1 worker, screenshot) | Experiment (2 workers, BeginFrame) |
|---|---|---|
| Render step | 186–192 s | 150 s (**−20 %**; capture alone −26 %) |
| Peak host RAM used | 3.1 GiB | 4.3 GiB |
| Render container peak | 2.5 GiB | **4.34 GiB** (cap 5 GB) |
| n8n /healthz | all 200, max 79–85 ms | 55/55 200, max 143 ms |

- BeginFrame did engage with chrome-headless-shell once low-memory mode was off.
- The gain is under the 30 % bar, and the container came within 0.7 GB of its memory cap. The override was deleted and the service is back on `auto`.
- The switches stay available in `docker-compose.yml` (`RENDER_WORKERS`, `RENDER_LOW_MEMORY`).

**2. Delivery size: two-pass 12 Mbps. Kept.**

- After HyperFrames renders (CRF 16), a two-pass x264 encode runs at 12 Mbps (max 15 Mbps) with `-tune grain`. Audio is copied, and the 45 MB guard stays as a backstop.
- Size per reel: **43.5 MB → 27.2 MB**.
- Grain energy on the hero's light-beam gradient, VPS before → after: 1.10 → 1.01 (92 % kept; the no-grain level is 0.60). Leather texture is unchanged (8.04 → 8.11). The grain is still visible by eye.
- Alternatives compared locally:
  - HyperFrames' own one-pass `--video-bitrate 12M` (23.8 MB) kept only ~68 % of the grain and showed banding.
  - Two-pass without `-tune grain` kept 83 %.
- Cost: the encode adds **56 s** on the VPS (24 s on the laptop).

**Final VPS numbers (current config):**
- Text-only re-render (prep cached): 266 s = render 192 + encode 56 + loudness 4 + preview 3 + music/build ~8.
- New clips (cold prep): about 215 s prep + 266 s ≈ **8 min**.
- Peak host RAM 3.1 GiB, render container 2.5 GiB, swap unused.
- n8n /healthz 64/64 OK, median 54 ms.
- Output: 27.2 MB, −14.22 LUFS, −1.13 dBTP.

## Differs from the project brief

1. The zoom source was raw seg 3 (the `a3` side), not shotB. As decided, production uses shotB's fastest 0.375 s at 24 fps with a stronger ramp (scale 1.0→1.5 `power3.in`, was 1.0→1.12).
2. The reference has no grain, so grain-on output is not pixel-identical. At CRF 16 the grain raised the size to 43.5 MB; the two-pass 12 Mbps delivery encode (follow-up 2) brings it to ~27 MB.
3. `--variables` reaches only the root composition. Sub-compositions get values only from the host's `data-variable-values` at compile time, so the service writes those into each job's `index.html`. Clips are fixed-path slot files per job, not `data-var-src`.
4. There is no published HyperFrames image (`--docker` builds a local one). Ours follows it but pins the browser; theirs uses `@stable` and `--shm-size=2g`.
5. Render is ~3 min 10 s, not ~2 min. On ≤ 8 GB, HyperFrames' low-memory mode forces screenshot capture with 1 worker, and we add `nice` + 3 CPUs. 2 workers + BeginFrame was only 20 % faster and used 4.3 GiB (follow-up 1), so it was not kept.
6. The n8n image has no curl; the tests use wget / node.
7. Final loudness uses gain + an oversampled limiter at −2 dBFS instead of loudnorm. loudnorm's dynamic mode overshot after AAC, and the native AAC encoder made a one-sample spike at a −1.5 ceiling. Results: −14.06 to −14.28 LUFS, −1.2 to −2.0 dBTP.
8. Minimum shot lengths: A ≥ 4.79 s, B ≥ 3.08 s, C ≥ 2.5 s. The template only reads the first ~4.8 / 3.1 / 2.5 s of each shot.
9. Container ffmpeg is Debian 5.1.9 (laptop 9.0.2); both give matching results. HyperFrames 0.8.153 came out today; pinned to .152.
10. The default music is stored as FLAC in the template (3.6 MB), because `*.wav` is git-ignored.
11. VPS disk: +7 GB (swap 4 GB, image 1.7 GB + build cache). Test jobs/clips in `/opt/render/data` (~0.4 GB) expire after 7 days.
