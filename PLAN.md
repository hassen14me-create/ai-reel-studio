# Stage 1 plan — render service (approved 2026-10-13)

Approved by Hassan with decisions A–C and changes 1–9 (folded in below).

## Facts found while exploring

- Reference reel: 18.000 s, 432 frames @ 24 fps, 26 MB. Detected cuts match the 17 cuts in `reference-reel/index.html`.
- Raw MiniMax reel (768×1344, 24 fps, 8 s) has hidden cuts at 2.875 s and 5.958 s:
  - seg 1 = close-up dolly → `a1`
  - seg 2 = floating orbit → `a2` (`a2r` = reversed)
  - seg 3 = wide floating shoe, crash-zooms in (`zoom` = first 0.375 s at 24 fps), then a side close-up (`a3`)
- The hero raw was already cropped to 768×1250 (not 1184).
- The reference has no grain (noise level equals the ungrained clips).
- The part-2 clips were re-encoded at CRF 18 (originals CRF 14): expect small differences; compare by eye plus SSIM.
- VPS: Ubuntu 24.04.5, 4 vCPU, 7.8 GiB RAM, no swap, 92 GB free, Docker 29.8.1, Compose v5.5.1.
  Network `n8n_default` (compose project `n8n`); containers `n8n-n8n-1` and `n8n-caddy-1`.
  UFW allows only 22/80/443. The n8n image (Docker Hardened Alpine) has no curl, only wget and node.

## 1. Template `product-reel-v1`

- Copy of `reference-reel`. Timings, motion, flash, SFX and 24 fps stay fixed.
- Text variables: `word1`, `word2`, `word3`, `endTitle` (1–3 words, RTL), `cta`, `accent` (default `#c9a35b`; the light/dark gold shades are derived from it).
  Long text auto-shrinks to fit.
- Clip slots: each job has its own copy of the template. Prepared clips sit at fixed paths:
  `shotA.mp4`, `shotB.mp4`, `shotB_rev.mp4`, `shotB_fast.mp4` (24 fps) and `shotC.mp4`.
- Cut map (seconds inside each slot):

  | Slot | Cuts | Range |
  |---|---|---|
  | shotA (dolly) | from `a1`: c1, c2, c3, c6, c9 (mirrored), c14 | 0–2.8 |
  |  | from `a3`: c4 (mirrored), c8, c15 | 3.33–4.73 (= `a3` time + 2.875) |
  | shotB (orbit) | c5, c7, c10 (mirrored), c13 (mirrored) | 0.05–2.95 |
  |  | c16: reversed window 0–3.02, mirrored | as today |
  |  | c11 (zoom): fastest 0.31 s of shotB at native 24 fps + a stronger faked crash-zoom ramp | auto-picked |
  | shotC (hero) | c12, c17 (mirrored) | 0–2.4 |

  Minimum shot lengths: A ≥ 4.73 s, B ≥ 3.02 s, C ≥ 2.4 s.
  Decision C: the zoom uses shotB, never shotC (that would spoil the hero reveal at 8.0 s).
- Validation: input lengths are checked before prep (fail early). After prep, every cut is checked:
  media-start + duration × rate must fit inside the prepared file. `hyperframes check` runs as a test.

## 2. Clip prep (`render-service/bin/prep-clip.mjs`, Node calling ffmpeg)

1. Watermark: auto-detect a static logo in the bottom band. Crop only when the same logo is found through the whole clip; log the decision. Can be forced on or off.
2. Hidden cuts: scene detection `gt(scene,0.15)`. Each segment is processed separately and padded back to its source length, so time offsets stay valid. The cuts go into the job result as warnings (they'll trigger reshoots in Stage 2).
3. `minterpolate` to 48 fps at native size, slow shots only (never the zoom clip).
4. One final pass: lanczos upscale + unsharp + grain overlay (0.14) + `libx264 -crf 14 -preset medium -g 24`.
5. Only the seconds the template uses are processed. Shots run in parallel at `nice 19`.
6. Cache keyed by input hash + settings, so text-only revisions skip prep.
7. Recipe check first: rebuild `a1`…`h`/`zoom` from `raw-inputs` and compare with the shipped clips.

### Audio (change 5)

- Music: trim from `offset` to `offset` + 18 s, loudness-normalize to the placeholder's level (~−15.5 LUFS integrated), and always fade out the last ~1.5 s.
- After the render, normalize the final video's audio to ~−14 LUFS, −1 dBTP ceiling.

## 3. Render service (Node 22, plain `node:http`)

- `POST /jobs` `{template, variables, clips:{shotA,shotB,shotC}, music:{src,offset}, options:{grain, watermark}, callbackUrl?}` → `202 {jobId}`.
  Clips: http(s) URLs (size cap ~200 MB, timeout) or files in `/data/inbox`.
- `GET /jobs/:id` → status (queued/preparing/rendering/done/failed), step, timings per step and per shot, warnings (watermark, hidden cuts), error.
- `GET /jobs/:id/video`, `GET /jobs/:id/preview` (6-frame contact sheet), `GET /health`.
- `RENDER_TOKEN` is **required** (bearer). Hassan sets it in `/opt/render/.env` and in n8n. `/health` stays open for the reachability check.
- One FIFO queue, one job at a time; job state on disk (a restart re-queues unfinished jobs).
  `nice -n 19 ionice -c3` for ffmpeg and HyperFrames. Callback POST with retries.
  Size guard: if the output is over 45 MB, re-encode with a bitrate cap. Daily cleanup after `JOB_TTL_DAYS` (7).
- Container: check what `hyperframes render --docker` uses first; otherwise `node:22-bookworm-slim` + ffmpeg + pinned chrome-headless-shell + libs + tini, non-root.
  `hyperframes@0.8.152` pinned (0.8.153 exists; staying on .152).
  `mem_limit: 5g`, `cpus: 3`, `cpu_shares: 256`, `shm_size: 1gb`, json-file logs (`max-size 10m`, `max-file 3`).

## 4. Network — `/opt/render`, its own compose project

`networks: n8n: {external: true, name: n8n_default}`, `expose: 8080`, no `ports:`.
n8n reaches it at `http://render:8080`. Nothing in `/opt/n8n` changes.
Caveat: a `docker compose down` in `/opt/n8n` will warn that the network is still in use; after a network recreate, restart `render`.

## 5. Build, deploy, done-tests

- Local first (Windows, native): template, prep, service, done-tests 1–2.
- VPS — ask before each step: 4 GB swapfile + `vm.swappiness=10` (back up `/etc/fstab` and sysctl first);
  create `/opt/render` and copy files; `docker compose build`; `up -d`; copy test clips into the volume.
- Done-tests:
  1. **Same video.** Inputs from `raw-inputs`: shotA = seg 1 + seg 3, shotB = seg 2, shotC = hero.
     Grain-off run: SSIM/PSNR at 0.1, 2.6, 4.0, 8.0, 8.2, 15.3 s vs the reference. Grain-on run: side-by-side by eye.
  2. **New text.** Different Arabic words + accent. Footage outside the text areas must match test 1.
  3. **Reachable from n8n.** `docker exec n8n-n8n-1 wget -qO- http://render:8080/health`, then one full job from inside n8n.
     A host sampler (`free -m` + `docker stats`, every 2 s) gives total time, per-step times and peak RAM.
  4. **Nothing else broke.** Poll n8n `/healthz` latency during the render. Compare n8n/caddy uptime and restart counts, check logs. Hassan confirms a live bot answers.
