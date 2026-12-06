# Plan archive (finished history, moved out of PLAN-STAGE2.5.md on 2026-10-26)

Not needed for normal work. The live plan is PLAN-STAGE2.5.md.

---

# Stage 2.5 plan — reel mode (A1, A2) + building blocks (B, plan only) (approved 2026-10-14)

Approved by Hassan with changes 1–5 and decisions a–d (folded in below).

Rules: mock only until Hassan's paid test; no paid calls by Claude; no VPS changes without asking; keys never in chat.

## Findings that shape the plan

1. **product-reel-v1 can't use reel-mode shots.** It reads 4.79 s of shotA, 3.08 s of shotB and 2.5 s of shotC; a 10 s multi-shot clip gives shots of about 1.4–3.4 s. Reel-mode shots reach a reel only through part B. Stage 2 `/reels` stays as it is.
2. **This turns lesson 8 around.** Instead of avoiding the hidden cuts, reel mode uses them; the detector is what makes that safe.
3. **Real MiniMax output has soft transitions.** The raw reel in `raw-inputs/` has a hard cut at 2.875 s, a lighting flash just before it and a cross-fade at 5.958 s. One threshold misses dissolves and fires on flashes and crash zooms, so the detector has three checks.
4. **ffmpeg `scdet`, not PySceneDetect.** scdet is in the laptop and container ffmpeg; PySceneDetect would add Python + OpenCV (~200 MB) for the same core method.
5. **HyperFrames writes video frames to disk and captures with 1 worker on this VPS**, so render RAM should grow little with reel length; render time grows roughly with the frame count.
6. **A restart mid-generation pays twice today** (Stage 2 creates a new task on re-run). Reel mode saves the task id first and resumes polling it (A2).

## Change 2: a generic engine

- No categories, client names, business types or shot-prompt wording in the repo.
- The shot prompt is an **input**: request field `prompt` (`--prompt-file` for `bin/reel-shots.mjs`). The engine fills only `{product}` and `{seconds}` with the caller's values and adds no words of its own; any other `{placeholder}` is an error.
- Only technical defaults live in config: provider, model, resolution, aspect ratio, seconds, mode.
- The library is keyed only by an opaque `productKey`: `/data/library/<productKey>/`.
- Every reuse key includes a hash of the filled prompt, so a different prompt never reuses old shots.
- Hassan's prompt files for the paid test live in `test-inputs/` (repo root, outside the Docker build context), marked as test inputs only. Claude writes no prompt wording.
- Open item: `templates/product-reel-v1/shots.json` (Stage 2) still holds slot prompt wording. Moving it out (prompts as request input) is Hassan's call; not part of A1.

## Part A1 — build now, then STOP and report

1. `src/scenes.js` — the detector (only the video's pixels; never the prompt or provider metadata):
   - Signals: a scdet score per frame and small grey thumbnails per frame.
   - **Hard cut**: scdet score above the threshold *and* a clear peak against the frames around it, confirmed by the thumbnail step being much bigger than the steps just before and after. Sustained fast motion (crash zoom, whip) has no peak → not a cut.
   - **Dissolve**: frames i−s and i+s differ like different shots, no single step does, the change is monotonic and the frames between look like a blend of the two ends. The blended frames are dropped.
   - **Flash**: a short jump where the frames before and after match → not a scene change; the flash frames are dropped and the two sides become separate shots.
   - Shots = spans between boundaries, minus 1 safety frame on each side of a cut. Under 0.5 s → "too short", not usable. No boundaries → the whole clip is one shot. First-frame mode skips the first second.
   - Thresholds start from today's 0.15 scene score, tuned on the fixtures and the real raw reel. Each result carries a detector version; raw clips are kept so a better detector can re-split for free.
2. Test fixtures (`test/make-scene-fixtures.mjs`) and detector checks D1–D8 (`test/scenes-check.mjs`), see §3.
3. `bin/split-shots.mjs` — free: runs the detector on any local video; writes shots, `sheet.jpg`, `cuts.jpg`, `check.mp4`, `detect.json`.
4. `bin/reel-shots.mjs` — for Hassan's paid test (change 3): `--photo --product --prompt-file --mode --model --seconds --provider --budget` (budget caps the whole run), `--tasks <file>` for several tasks in one run, `--dry-run` (no calls, shows requests and estimates). Downloads each clip, splits it, writes sheets. Output in `/data/shots-test/<run>/`.
5. Swappable provider: `src/providers/` with `minimax` (direct, the existing client) and `fal` (queue API). Hassan picks one before the test.
6. Shared generate helper: the create → poll → download → bill steps move from `generate.js` into one helper used by Stage 2 slots and reel-shots, so the billing rules exist once. The full Stage 2 mock suite re-runs to prove nothing broke.

## Part A2 — only after the paid test, shaped by what real clips look like

`src/library.js`, `src/reelshots.js`, `POST /shots`, `GET /shots/:id` (+ sheets, check video, log), `GET /library/:productKey` (+ shot video), reuse (`generate`: `auto` / `new` / `never`), resume by task id, retention, scenarios R1–R12.

Flow: photo in → library check (`auto` + shots exist → 0 calls, $0) → one task (default 10 s, 4–15 s) → validate (readable, vertical 9:16 ±10 %, length) → split → save → sheets. Regenerate once only for a failed task, a broken / wrong-shape clip, 1027, or 0 usable shots — never because of the shot count. Bad key / empty balance stop at once.

## 1. Files

A1 new: `src/scenes.js`, `src/providers/{index,minimax,fal}.js`, `bin/split-shots.mjs`, `bin/reel-shots.mjs`, `test/make-scene-fixtures.mjs`, `test/scenes-check.mjs`, `test/reel-shots-mock.mjs`, `test/unit/scenes.test.mjs`, `test/unit/providers.test.mjs`, `test-inputs/README.md`.

A1 changed: `src/generate.js` (shared helper), `src/pricing.js` (provider-aware prices + per-second override), `src/config.js` (provider + technical defaults), `test/mock-minimax.mjs` (fixture outcomes, fal-style endpoints), `README.md`, `.env.example`.

A2 new: `src/library.js`, `src/reelshots.js`, `test/stage25-mock.mjs`, `test/unit/library.test.mjs`. A2 changed: `src/pipeline.js`, `src/server.js`, `src/cleanup.js`, `src/config.js`.

Not touched: templates, `prep.js`, `render.js`, `audio.js`, `spend.js`, `docker-compose.yml`, the Stage 2 `/reels` contract.

## 2. Shot storage, naming, reuse (A2)

```
/data/library/<productKey>/
  product.json          photo hashes, generations, per-shot use count + last use
  photo-<sha12>.jpg     the client's photo, normalized (part B animates it)
  g20261014-a1b2c3/     one generation: g<date>-<6 hex of its reuse key>
    gen.json            filled prompt + its hash, provider, model, seconds, mode, task id, USD, detector version, boundaries
    raw.mp4             untouched clip, saved right after download
    sheet.jpg  cuts.jpg  check.mp4
    shots/s01.mp4 + s01.json … s0N
```

- **productKey**: opaque, `a-z0-9-`, 3–64 characters, sent by the caller (n8n from Supabase in Stage 3). Without it: `photo-<first 12 hex of the photo's sha256>`. (Decision b)
- **Reuse key**: photo hash + filled-prompt hash + provider + model + resolution + ratio + seconds + mode.
- **Shot id**: `<productKey>/<genId>/s01`, never renumbered; a re-split writes a new generation folder.
- **s01.json**: source range in `raw.mp4`, length, fps, boundary type before/after with score, motion level (slow / fast: part B smooths slow shots only, lesson 7), brightness, usable + reason.
- **Reuse**: `auto` returns every usable shot of the product; each use updates last-used.
- **Crash safety**: raw clip + task id saved before splitting.
- **Retention**: a generation is deleted after `LIBRARY_TTL_DAYS` (30) **without use**. (Decision c) About 25–40 MB per generation.

## 3. Test cases

A1 fixtures: 720×1280, 24 fps, built from the real footage in `raw-inputs/`.
- **F1 four cuts**: 10 s, hard cuts at 2.04 / 3.58 / 5.04 / 6.54 s (frames 49 / 86 / 121 / 157 at 24 fps). Plus a 30 fps copy.
- **F2 no cut**: 10 s continuous shot with a change of direction and a light change.
- **F3 soft/fast**: 0.5 s dissolve; a crash zoom inside a shot; a 0.25 s shot between hard cuts; a jump cut within one scene; a 2-frame white flash; a 0.25 s dissolve.

| # | Input | Pass when |
|---|---|---|
| D1 | F1 at 24 fps | exactly 4 cuts, each ±1 frame; 5 shots of 48 / 35 / 33 / 34 / 82 frames; every shot re-checks clean; first and last frame of each shot come from the right segment |
| D2 | F1 at 30 fps | same, ±1 frame |
| D3 | F2 | 0 boundaries; 1 shot of 240 frames |
| D4 | F3 | both dissolves found, frames dropped; crash zoom not a cut; both cuts around the 0.25 s shot found, that shot not usable; flash not a scene change |
| D5 | F3 jump cut | limit probe: reported (found or not, score vs threshold), not gated |
| D6 | real raw reel | boundaries at 2.875 s and 5.958 s (±1 frame); exactly 3 usable shots |
| D7 | limits sweep | report: dissolves 4/8/12/24 frames, jump cuts 0.5/1/2 s apart, flashes 1/2/4 frames |
| D8 | `reference-output` | report: how many of its 16 cut points are found |

A1 also: `test/reel-shots-mock.mjs` (both providers against the mock: dry run 0 calls; budget refuses before create; re-run uses the cache; bad key; unknown model without a price is refused; first-frame skip), unit tests, and the existing 24 unit tests + 19 Stage 2 mock scenarios (regression for the refactor).

A2 scenarios (after the paid test): R1 new product → 1 call, $0.80, shots saved · R2 same product → 0 calls, $0 · R3/R4 no-cut and soft/fast clips · R5 `new` adds a generation · R6 `never` on an unknown product fails, 0 calls · R7 failed once → regenerated · R8 bad key / empty balance stop · R9 job cap refuses before create · R10 restart while polling resumes the same task · R11 a bot token in a photo URL is stored nowhere · R12 bad input → 400 · R13 a different prompt never reuses old shots.

## Part B — plan only

Blocks (all generic; no business-specific content in the engine):

| Block | What | Cost |
|---|---|---|
| AI shot | a range of a library shot: slow motion (≥ 0.6×), mirror, reverse, punch-in, shake | prep once per shot, then $0 |
| Animated photo | the client's real photo, slow push / pan over a blurred copy of itself | $0 |
| Text / offer card | caller-supplied lines, animated like the word hits; a price only if the client gave one | $0 |
| Transitions | beat cut, whip pan, flash, crash zoom, dip to black; SFX at the measured offsets | $0 |
| End card | the end card + an optional contact line from the client | $0 |

- A deterministic JS assembler fills a recipe (hook → build → flash drop onto the hero → card / animated photo → montage → end card), lengths snapped to the beat grid. Claude in Stage 3 picks only the length, texts and recipe.
- AI footage first; each source range used at most twice (second time mirrored or reversed); free blocks fill the rest. One 10 s generation (~8–9 s usable) suits 18–30 s reels; 45 s likely wants a second generation or looks repetitive.
- Output is `plan.json`; text/music revisions reuse it ($0); "reshuffle" makes a new plan from the same library ($0).
- Regression gate: a "classic 18 s" recipe fed today's clips must rebuild product-reel-v1 (SSIM check).
- **Open item (change 4): the 45 MB limit.** At today's 12 Mbps, reels longer than ~28 s pass 45 MB (the existing size guard would re-encode them smaller). No lower-bitrate plan; Stage 3 looks at a self-hosted Telegram Bot API server.
- Music: tracks at least as long as the reel, licensed.
- **Open item: Reels safe zone.** product-reel-v1's word hits sit at y 1210-1510 px, mostly inside the bottom ~35% that Reels/TikTok cover with the caption and username (safe box: x 65-1015, y 270-1250 on 1080x1920). Fix in part B's text blocks; the template is not changed now.
- **Open item: free test 4 of the n8n agent (skipped 2026-10-21).** Ask the bot to start a reel, press ❌ Cancel on the
  approval message, and confirm from the n8n execution that `start_reel` never ran. Run it before the first paid reel.
- **Open item: cut-outs of dark products on dark backgrounds.** ISNet leaves them partly see-through (measured on
  2026-10-22: dark shoes on dark backgrounds 67-73% of the product only partly opaque, an orange jacket on white 4%).
  The service warns above 20% (`POST /cutout` and `/design`), the agent must tell Hassan, and shops should photograph
  products on a light, plain background.
- **Open item: true peak over the ceiling.** The VPS render of food-test1 (2026-10-17) measured -0.5 dBTP against the -1 dBTP target (-14.06 LUFS; the laptop render of the same spec: -1.14 dBTP). `normalizeFinal` (src/audio.js) stops after 4 attempts and returns whatever the last one measured; the VPS's ffmpeg 5.1.9 AAC encoder seems to overshoot more. Not clipping (< 0 dBTP). Fix during the edit-style rebuild.

## 4. Estimates (VPS; measure later)

Basis, Stage 1 measured at 18 s: render 190 s (0.44 s/frame), encode 56 s, re-render 266 s total, render container peak 2.5 GiB.

| | 18 s | 30 s | 45 s |
|---|---|---|---|
| Frames | 432 | 720 | 1080 |
| HyperFrames render | 190 s (measured) | 290–360 s | 430–540 s |
| Encode (12 Mbps two-pass) | 56 s (measured) | ~95 s | ~140 s |
| Re-render, library + prep cached | ~4.5 min (measured) | ~7–8 min | ~10–12 min |
| First reel of a product (+ split + prep of the whole library), excl. provider wait | ~8–10 min | ~11–14 min | ~14–18 min |
| Peak RAM, render container (cap 5 GB) | 2.5 GiB (measured) | ~2.7–3.1 GiB | ~2.9–3.5 GiB |
| Size at 12 Mbps | 27 MB (measured) | ~45 MB | ~68 MB (open item) |

RAM risk at 45 s: HyperFrames extracting many cut ranges at once; fallback is rendering in two halves and joining. Prep is bounded by the library (~9 s of source per generation), not reel length. Split step: ~20–40 s, < 0.5 GiB.

## 5. Approvals

Decisions approved: a (A stops at library + sheets + check video; no reel from reel-mode shots until part B), b (productKey, photo-hash fallback), c (30 days after last use), d (regenerate only for failed / broken clips or 0 usable shots).

1. A1 build — approved; STOP after A1 and report.
2. Hassan picks the provider (MiniMax direct or fal) before the paid test; Claude checks that provider's docs for the chosen models (free).
3. Hassan supplies the prompt files (`test-inputs/`) and photos.
4. VPS deploy of A1, asking at each step: back up code, copy files, `docker compose build`, `up -d` while the queue is idle; copy fixtures + test inputs into `/opt/render/data/inbox/`; run `bin/split-shots.mjs` on the fixtures inside the container (free) to confirm ffmpeg 5.1 matches.
5. **Paid test — Hassan runs it**, after Claude shows the exact command (and its `--dry-run` output): 3–4 tasks, about $3 total — one clip in reference mode; the same photo in first-frame mode; a clip of a different kind of product; Max vs Turbo if the provider supports it. `--budget 3` caps the whole run.
6. A2 build, after the paid-test review.
7. Part B plan review; licensed music; offer cards only with client-given prices; every VPS deploy.

## 6. Current state (2026-10-24) and what is pending

**Live on the VPS** (render image `b310346ff8e3`, deployed commit e3b0830, 2026-10-24; `1.0.0` and `pre-batch` both
b310346ff8e3; rollback tags `pre-fullset`
d2d93231d25c, `pre-typed` 3731a6fdb811, `pre-slots` 7cdd6c2dc952, `pre-profiles` f70a5172344a, `pre-placement` da366d178e58, `pre-edges` c6eade05b4f2, `pre-cutout`
b82862c6ed1c, `pre-design` f74ff27aa683, `pre-v1` 62869b30a3bd; F, G and template slots below):
- Render service: `/auto-reel`; `/design` (sandboxed HTML -> PNG: JS off, only bundled fonts, `photo-N.jpg` and
  `cutout-N.png` load; cut-outs on one background photo gently colour-matched unless `colorMatch: false`); `/cutout`
  (ISNet on the CPU, cropped to the product, edges cleaned, `seeThrough` > 0.2 -> warning); `/skills` (design-post);
  photo sets with captions, fixed numbers, at most 10, EXIF-rotated photos stored upright.
- n8n (all published, built by `render-service/director/n8n/build.mjs`, checked by `test/n8n-workflows-check.mjs`):
  Reel bot 1 `dh43wrKdHt6F9BNJ` (the agent: Groq `qwen/qwen3.8-27b`, 8192 output tokens; tools photo_count,
  clear_photos, read_skill, cut_out, design_post, test_plan, start_reel only behind the Confirm reel approval; «ابدأ من
  جديد» or /new clears the photos and the memory), Reel bot 2 `wjMgSlOFLgkB1O88` (callback), Reel bot 3
  `bLB88UNxof4WwdJv` (design helper, passes colorMatch, sends the PNG as a file).
- **Spend cap: `MAX_DAILY_SPEND_USD=0`** in /opt/render/.env (enforced since 2026-10-21; backup `env-20261021140729`).
  **It stays 0** until Hassan says otherwise: no paid generation can run.

**Pending, in order** (each deploy step by step, asking before each VPS step). Items 1 and 2 were DEPLOYED on
2026-10-22 (see "Deployed" below); item 3 is still open:
1. **Feature E, approved 2026-10-22** (prototype: `adjust-proto.mjs` in the session scratchpad, samples in
   `test-renders/adjust/`; rebuild it in the service from this description):
   - Edge cleanup, always on in `cut_out`: edge pixels with 0.03 < alpha < 0.97 get their true colour back,
     F = (C - (1 - a) B) / a, with B = the median colour under alpha < 8 (the photo's old background, kept in the PNG's
     RGB); alpha choked by 18/255 (a' = (a - 18) * 255/237); then a light unsharp mask (5:5:0.8, luma only).
   - Gentle auto colour match, on by default when a design puts cut-outs on one background photo (`design_post` can
     switch it off): in Lab, L' = Lp + (L - Lp) * (sdLbg / sdLp)^0.25 + (Lbg - Lp) * 0.18; a', b' = (a, b) * sat +
     (abg, bbg) * 0.15; sat = clamp((chroma_bg / chroma_p)^0.1, 0.92, 1.15). The full match (light 0.3, sat floor 0.75)
     muted the product's colour too much; the client's product colour must stay recognisable.
   - Manual filters via CSS, already working in the renderer (verified): `brightness()`, `contrast()`, `saturate()`,
     warmer / cooler as inline SVG `feColorMatrix` filters. Teach them in the design-post skill: on the product only
     unless asked, within about +-20%.
   - No upscaler (estimates: realesr-general-x4v3 ~8-20 s and 1-1.5 GB per photo, x4plus 1-3 min and 2-3 GB; it
     invents detail on the product). Ask shops to send photos as files instead.
2. **Template fixes** from design test 2 (agent instructions and the design-post skill only):
   a. A ready template background (its own logo, shop name or price) gets no added text unless Hassan asks; never
      retype the shop name from the logo (it wrote "أزياء الهلال" for الهلالي).
   b. Match the template's shape (a square background -> the square size), so nothing is cropped.
   c. On a template the product fills about 75-90% of the free width; "صغير" / "مناسب" mean bigger.
   d. Memory: don't reuse an old product's price or details when a new photo set starts, or add a "start over" command
      that clears both the agent's memory (n8n RAM, kept since the n8n restart of 2026-10-18) and the photos.
3. **Free test 4** (start a reel, press Cancel, confirm from the execution that `start_reel` never ran): before the
   first paid reel (also listed in the open items above).

**Deployed 2026-10-22** (items 1 and 2; Hassan approved both with d as the start-over command; commit 4b8d088): render
image `da366d178e58` (rollback tag `pre-edges` = c6eade05b4f2, code backup `/opt/render/backups/code-202610220916.tgz`);
Reel bot 3 and Reel bot 1 updated and published through the relay (same ids, all old node ids and the Telegram webhook
kept; nothing else in n8n changed; backups in `director/n8n/local/backups/*-2026-10-22T13-08-25-995Z.json`). Design
test 3 (Hassan, after the deploy): /new cleared the photos and the memory; on the Al-Hilali template the agent added
nothing, chose square, cut the jacket out with clean edges and colour-matched it. Two follow-ups, built after it: the
product was centred on the whole canvas (its hem reached the price row), so skill 5c now centres it in the free area
with a 24 px gap from every template element (recipe: the free area's box with `object-fit: contain`, checked by
design-mock D18); and the agent misread the shop name in its chat reply, so one more instruction line: no shop name
from the logo in chat either.
- `src/adjust.js`: `cleanEdges` (in `cutout-worker.mjs`, cut-out cache version 2: older cached cut-outs are made again)
  and `matchColours` (in `POST /design`, field `colorMatch`, default true; only with exactly one photo plus cut-outs).
  Matches the prototype: colours identical / alpha within 1 level for the edges, mean 1.1 levels for the match; the
  match takes ~60 ms per cut-out, so it runs in the service. Safety clamps added: contrast 0.8-1.25.
- design-post skill: 5b (clean edges, colour match), 5c ready templates (a, b, c), 5d CSS filter recipes.
- Agent instructions: new-product rule, start-over command, ready-template rules, colorMatch. design_post passes
  `colorMatch` to Reel bot 3.
- Start over (d): «ابدأ من جديد» or `/new` (the whole message) -> Clear photos -> Forget chat (Chat Memory Manager,
  delete all, on the agent's own Simple Memory node) -> confirmation or what failed. Note: n8n's Simple Memory also
  drops a chat after an hour without messages.
- Tests: unit 69, design-mock 43 (new D15 edges + cache upgrade, D16 colour match on/off/two photos, D17 CSS filters,
  D18 template placement), n8n-workflows-check 9 groups (start-over routing and branch).

**Features F (client profiles) and G (caption writer), approved 2026-10-22 with all recommendations; DEPLOYED
2026-10-23** (render image 7cdd6c2dc952, code backup `/opt/render/backups/code-202610230047.tgz`; Reel bot 3 then Reel
bot 1 published through the relay, same ids, all old node ids and the Telegram webhook kept, nothing else in n8n
changed; backups `director/n8n/local/backups/*-2026-10-23T00-52-04-603Z.json`). Free-area detection on the VPS gave
the same result as the laptop (template px 36,264,952,556). Live test (Hassan, 2026-10-23 16:09-16:26 UTC): profile
«الهلالي» created with the exact name and a card; template saved, previewed, confirmed, removed and saved again;
designs captioned «🏪 الهلالي»; the caption followed as a message and passed the contact check. **Open:** placing
text on a template failed: the agent put the price bottom-left and the age on the empty tag bottom-right (CSS
`left`/`right` mirrored in its head on an RTL page; it said "right" while writing `left: 48px`), sent the same HTML
again after Hassan's correction, took 7,000 / 1-3 from the old template and wrote them in Arabic digits, and designed
once when Hassan had only asked a question. Next: template slots (below).

**Template slots, approved 2026-10-23 with all three recommendations (digits in slot values must appear in Hassan's
current message; on a saved template all text goes in slots; photos from the last 2 minutes move with a shop
switch), plus "answer questions without designing" and "digits exactly as typed". DEPLOYED 2026-10-23** (render image
3731a6fdb811, rollback tag `pre-slots` 7cdd6c2dc952, backup `/opt/render/backups/code-202610231757.tgz` with the
profiles and sessions; Reel bot 3 then Reel bot 1 (44 nodes) published through the relay, same ids, all old node ids
and the Telegram webhook kept, nothing else in n8n changed; backups `director/n8n/local/backups/*-2026-10-23T17-59-33-534Z.json`).
Checks after the deploy: the four refusals (a free page on the saved template, other digits in a slot, a caption
number Hassan didn't type, a place in pixels); inside the container, on Hassan's saved template, the same elements
and slot boxes as on the laptop; his files unchanged. His template «قالب الهلالي» has no slots yet: they are named
in chat (elements are added on first use). **Open:** Hassan's live test of slots, and of "a question gets no design".

**Live test of slots (Hassan, 2026-10-23 18:15-18:21 UTC):** on his new 800x800 template (two empty boxes) he named
"3 = السعر, 2 = العمر", the font changed to Amiri, the jacket area was enlarged, and the last design (run 740) came out
right: ٧٠٠٠ د.ع in the tag, ١-٢ سنة in the box, digits as typed, nothing touching. Annoyances: the guard refused his
price whenever it was in an earlier message (runs 729, 730, 737), and the agent said "الأداة ترفض" and suggested
"مثلاً ٧٠٠٠ د.ع". Small notes: the agent added "د.ع" to his ٧٠٠٠ and described the hood's ears in the caption.
**Fixes (approved 2026-10-23), DEPLOYED 2026-10-23** (commit fbf7064, render image d2d93231d25c, rollback tag
`pre-typed` 3731a6fdb811, backup `/opt/render/backups/code-202610231905.tgz` with profiles and sessions; only Reel bot
1 changed, published through the relay with the same id, all 44 node ids and the webhook kept, nothing else in n8n
changed; backup `director/n8n/local/backups/reel-bot-1-2026-10-23T19-06-48-303Z.json`; the deploy checks passed and
wrote nothing of Hassan's): numbers count from any of Hassan's messages in the same
shop since the product photo (Telegram message numbers; a per-shop log of his messages, `POST /sessions/:chat/messages`
from the Session node; numbers from before the photo, from templates or old products are still refused); when a value
is missing the agent asks in one short line ("شكد السعر والعمر؟"), never talks about tools, never suggests example
values. Tests: unit 87, profiles-mock 23 (P8: numbers from earlier messages), design-mock 43, n8n check 11 groups.
- `src/freearea.js`: elements grouped (a logo with its text = one; an empty outline = a frame with its inside),
  colours from the full-size image, the product's area in the band between the top elements and the bottom row
  (also after slots are added). Laptop run on Hassan's new template: logo = 1, empty tag = 2 (frame), price inside
  2, age above 2, product area x 62-1018, y 307-720 on the canvas.
- `src/slots.js`: place words -> exact boxes, 24 px clear of elements and other slots or refused with the reason;
  text fitted with fontkit; digit runs isolated left-to-right (fixes "ا-٣"); the page of a template design built by
  the service; `checkDigitsTyped` (every number exactly as in Hassan's current message).
- Profiles: elements and slots per template (each template its own slots), two previews (elements numbered, then
  slots labelled with sample text), `PUT .../slots`, `clearSlots`; templates saved before get their elements on first
  use. The session carries the current template's slots preview as a JPEG for the agent.
- `POST /design`: template mode (template, slot values, one product cut-out; no html); free pages can't use a saved
  template; captions: every number exactly as in Hassan's message, a slot value or the profile's phone.
- Photos move with a shop switch only from the no-shop set (another shop's photos never move: that would mix shops).
- n8n: Reel bot 1 44 nodes (+ set_slots, design_template; the template image is the first of the 3 images), Reel bot
  3 handles both kinds and passes Hassan's message. Instructions and skills: questions get answers, not designs;
  7000 stays 7000; no numbers from old templates; saved templates only through slots.
- Tests: unit 86, design-mock 43, profiles-mock 22, n8n-workflows-check 11 groups.
- Storage in the render service (`data/profiles/<id>/`, `data/sessions/<chat>.json`), Supabase later (Stage 3/4) with
  the same fields. No price field. Every save keeps history (last 30).
- Spelling guard: name, aliases, phone, WhatsApp, Instagram and address are saved only when they appear word for word in
  Hassan's message (`sourceText` from Telegram, not from the model); a deterministic card shows what was stored.
- Per shop: photo set `tg-<chat>-<id>` and the agent's memory key; switching (`use_shop`) counts from the next message;
  designs need an active shop or «بدون محل» (refused otherwise); `/new` keeps the shop.
- Logo: plain background keyed out around the logo (white text inside a badge stays; `inside: "remove"` on request),
  preview on dark and light. Templates: free area found automatically (`src/freearea.js`; laptop test on the Al-Hilali
  template: the band between the logo and the bottom row, x 38-1042, y 278-864 on the 1080 canvas, 0.4 s), preview for
  Hassan; usable only after he confirms; the agent gets the exact product box.
- Outbox: cards and previews queued by the service, sent by Reel bot 1 after the agent's reply.
- G: skill `instagram-caption` (Basra hashtag list approved 2026-10-23, with #البصره as a variant of #البصرة); design_post requires a
  caption; Reel bot 3 sends the PNG captioned «🏪 <shop>», then the caption as a message. Caption check: phone numbers
  and @handles must be the profile's exactly (none without a profile), at most 2200 characters and 10 hashtags.
- Photo sets now accept logos and banners (min side 64 px, aspect 0.2-5); reels still check their photos with
  MiniMax's limits when they start.
- n8n: Reel bot 1 42 nodes (Session, 5 shop tools, outbox chain), Reel bot 3 8 nodes. Condition ids now come from the
  expression, so a rebuild no longer changes unchanged workflows.
- Tests: unit 76, design-mock 43, profiles-mock 17, n8n-workflows-check 11 groups.

**Full photo set and Arabic-only messages (Hassan, 2026-10-23), DEPLOYED 2026-10-24** (commit e3b0830, render image
b310346ff8e3, rollback tag `pre-fullset` d2d93231d25c, backup `/opt/render/backups/code-202610232156.tgz` with profiles
and sessions; Reel bots 2 and 1 published through the relay, same ids and webhooks, Reel bot 3 and everything else in
n8n unchanged; backups `director/n8n/local/backups/*-2026-10-23T21-57-32-210Z.json`; the VPS check filled a temporary
set: the 11th photo dropped photo 1 with the Arabic notice, a bad file got the Arabic refusal, the set was deleted):
- A full set (10) no longer refuses a new photo: the oldest photo that is not one of the shop's saved logos or
  templates (byte-identical to the saved copy, so older saves count) is dropped, the new one kept, and Hassan gets one
  Arabic line («📸 الصور وصلت 10، فشلت أقدم صورة منتج (صورة N) وحفظت الجديدة.»); the numbers after it move down. Photos
  of one set are added one at a time (albums). Only when all 10 are saved logos/templates is the photo refused (Arabic).
- Bot messages to Hassan are Arabic only: refusals carry an Arabic line (`UserError` `ar`, sent as `ar` next to the
  English `error`); the photo error, the agent-failure reply and the start-over reply never pass English error text;
  the plan and paid-confirmation messages show an Arabic summary (the English internals and the generator prompt are no
  longer shown); confirm buttons «✅ أكد» / «❌ إلغاء»; Reel bot 2's video caption and failure message in Arabic.
- n8n: Reel bot 1 46 nodes (+ Dropped one?, Reply photo dropped), Reel bot 2 two texts; Reel bot 3 unchanged.
- Tests: unit 88, design-mock 43, profiles-mock 24 (P9 full set keeps template and logo), n8n check 11 groups
  (Arabic-only messages), regression suites pass.

**Batch posts (Hassan, 2026-10-24): built and tested, parked on branch `batch-posts`, NOT deployed** (Hassan's
decision; `main` was reset to 3fe1a6b so it matches what is live). Up to 10 product photos (often one album), each with
its own caption, then «سويلي بوستات لكلهم»: the agent calls `batch_posts` once and code makes one finished post plus an
Instagram caption per photo; missing values are asked once at the end; failures don't stop the batch; Arabic only.
- Checkpoint 1 (f6da6c3): each photo keeps its album id; an album wakes the agent once (its last photo, after the
  album is quiet for 2 s; `POST /auto-reel/photos/:set/settle`); the shop's saved logo and template photos don't count
  toward the 10; a per-photo digit guard (numbers and words only from that photo's own caption).
- Checkpoint 2 (10f5a45): `POST /batches` (cut-out -> one Groq call per photo, `qwen/qwen3.8-27b`, JSON, thinking off,
  text only -> guard -> the saved template's design -> events), `src/llm.js` (its own `GROQ_API_KEY`), the
  `batch_posts` tool in Reel bot 1 (50 nodes), a new Reel bot 4 (webhook `batch-event`, each event fetched once with a
  one-time key, Hassan's fixed chat only); for single designs, the other album photos' captions no longer count.
- Tests on the branch: unit 98, batch-mock 24 (B1-B10, scripted Groq, fake n8n), profiles-mock 27 (P11),
  design-mock 43, n8n check 13 groups, auto-reel-mock A0-A5. 12 MP timing on the laptop: 10 posts in 58.7-65.6 s
  (cut-out 3.1-4.9 s, render 1.9-3.5 s, cut-out peak 1.03-1.08 GB); VPS estimate about 3 min, more if Groq's
  rate limit bites.
- Deploy stopped after step 3 (2026-10-24): backup `/opt/render/backups/code-202610240113.tgz` (with profiles and
  sessions), tag `pre-batch` = b310346ff8e3 (= live), files uploaded, image built (69806219b86d, since removed; `1.0.0`
  points at b310346ff8e3 again). Steps 4-5 were not run: the live service, n8n and Reel bots 1-3 are unchanged; no
  Reel bot 4 exists in n8n. **The source files in `/opt/render` are still the batch-posts version** (24 files differ
  from the live code, 7 of them only in batch): restore them from `main` before any `docker compose build` there.
- Before a later deploy: `GROQ_API_KEY` in `/opt/render/.env` (it was not there on 2026-10-24); Groq's limit for the
  model (8K tokens per minute on the Developer plan's base, per organization, shared with the agent); header auth on
  the webhooks of Reel bots 2 and 4 (planned together); then the usual 5 steps, with Reel bot 4 created inactive and
  activated only on Hassan's OK.

**Rules that stay:** no paid calls; the spend cap stays 0; keys never in chat; ask before every VPS step; back up before
changing; commit locally, no push. n8n only through `tools/n8n-relay.mjs` (start when needed, stop when done; the key
lives only in `~\.n8n-api-key` and is never read by Claude; only "Reel bot" workflows can change; a delete
needs Hassan's OK for that exact workflow and `?confirm=<id>`; never touch other workflows (WhatsApp and secretary bots
are live) or any credential; ask before activating). Laptop: onnxruntime needs the MSVC runtime, so signed DLL copies
from OneDrive sit in `render-service/node_modules/onnxruntime-node/bin/napi-v6/win32/x64` (git-ignored); the ISNet
model is in `~\.rembg\models\isnet-general-use`.
