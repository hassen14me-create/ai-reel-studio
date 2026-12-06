# What the system does, feature by feature

Read the part you are about to touch, not the whole page.
More detail per part: `render-service/README.md`, `docs/catalogue.md`, `docs/cutout-design.md`, `docs/multishot-design.md`.

What the system does (v1 today; v2 runs the same code until a feature is changed):
- **Reels** (`/auto-reel`): photos + a director plan → fal generation → shot detector splits the clip → Part B editor
  (`templates/blocks-v1`, beat grid, whips, flash, Arabic text in a safe zone, end card) → delivery encode ≤ 45 MB → callback.
  Paid (~$0.80 a reel). Behind the Telegram approval node; the spend cap is **`MAX_DAILY_SPEND_USD=0`** (nothing paid can run).
  Mock-tested and paid-tested once; the full Telegram → paid reel → callback chain has not run live.
- **Designs** (`/design`, `/cutout`): the agent writes HTML for a post / story / square, or fills a saved template's text slots.
- **Client profiles** (`src/profiles.js`): shops with contact, logo, templates (free-area detection, slots), brand, saved
  backgrounds; sessions, outbox, caption and digit guards.
- **Post builder** (`src/posts.js`, `src/pieces/`): layered posts from coded pieces (price, size box, badge, logo, frame,
  background), one-layer edits, undo, story resize. Runs next to the classic designs; **off for every shop** until a shop's
  switch is on (`/builder` in Telegram, `/classic` turns it off); `POST_BUILDER=off` kills it for the whole server.
- **Coded video (first version, local tool only):** `render-service/bin/coded-video.mjs` makes a 15-20 s promo from one product
  cut-out, a shop name and three Arabic lines, drawn and animated by code (HyperFrames + GSAP, no fal). Not wired to `/auto-reel`,
  n8n or the agent; free, so it is not counted against any limit. See `render-service/README.md`.
- **Storyboard video (first version, local tool only):** `render-service/bin/storyboard-video.mjs` + the Python engine in
  `render-service/python/` (skia, synthesized darbuka/oud): one full food photo + a storyboard JSON (hook, closeups, overview,
  end card; up to 40 s) in the look of `reference-coded-video/` (git-ignored; its `dish2-reference.json` storyboard reproduces it
  bit for bit). Version-2 storyboards add kinetic, stamp and calligraphy hooks, label bars, spotlight, punch-in, split
  screen, list, a typed price (digit guard), the «اليوم فقط» ribbon, camera moves (drift, tilt, focus pull), transitions
  between shots (cut, flash, dip, light leak, arch, push, zoom-through) and four end cards; they are checked against mix
  rules, and take their look and their middle (moves, transitions, pacing) from a food pack (home, grill, sweets) chosen in
  the shop's profile (`videoLook`). Version-2 storyboards play the pack's own **band** (`render-service/python/storyboard/sound/`: one module per instrument and per
  pack, shared effects, an arranger with intro, build, a drop on the showpiece and an ending; stereo, -14 LUFS at -2 dBTP; its README
  says how to add an instrument or a pack; `python/tests/bench_music.py` measures it against version 1's synthesized music).
  Track mode (`--track`) cuts the video to a real audio file described by a checked
  `track.json` (`render-service/music/<pack>/<id>/`; a numpy beat tracker writes the draft and a preview with clicks).
  Not wired to anything. Will replace the HyperFrames coded video once it works.
- **Photo check and vision step (first version, local tool only):** `render-service/python/studio/`. `photo_check` is pure code
  (file type, corrupt files, resolution, blur, brightness and clipping, whether a 9:16 crop keeps the subject; pass/warn/fail with
  plain-English messages for the owner). `vision_step` is one Groq vision call (`qwen/qwen3.8-27b`, key from the environment
  variable `GROQ_API_KEY`): is_food, dish name, style-pack category (home/grill/sweets/unknown), colours, focal point and box,
  quality issues, confidence; checked against a schema, asked again once if invalid, cached by image hash in
  `render-service/data/vision-cache/`. `cd render-service/python && python -m studio.check <image>`. Thresholds, the model and the
  messages are in `studio/config.json`. A failure on its 9:16 crop reasons alone (`photo_check.crop_reason_codes`) refuses nothing: the
  engine never makes that crop, the director's geometry decides (`dish_cut`, `too_few_views`). See
  `render-service/README.md`.
- **Director (first version, local tool only):** `render-service/python/studio/director/` turns the photo reports plus the owner's copy
  (`shop_name`, `headline`, `tagline`, `price`, `offer`, `cta`) into a storyboard the existing engine renders, one video per photo.
  **The director never writes, translates or edits screen text**: it places exactly the owner's strings, a price or an offer only when
  typed, and refuses (with a reason for the owner) a photo that is not food, failed the photo check, is under 745 px wide (the engine's
  `max_upscale` rule), has no pack (category unknown), or text that is missing or does not fit. The engine needs a shop name, a headline
  word and a button text (`cta`), so those three are required. A deterministic baseline plan (no API call) is always built first; a
  Groq text model (`openai/gpt-oss-120b`, key from `GROQ_API_KEY`) may choose among the engine's existing blocks and parameters, its
  plan is checked against the plan's rules and the engine's validator, asked again once, and replaced by the baseline (said plainly)
  when still invalid; cached in `render-service/data/director-cache/` by hash of what the model is asked (its plan holds no text and it is told only the text's shape: headline word count, a line under it, a price, an offer), so new words of the same shape reuse the plan, checked in full against them. Only blocks that print no item name are
  used (hook, closeup, overview, punch, price, end card). `cd render-service/python && python -m studio.direct <photo...> --copy
  copy.json --length 20 [--pack grill] [--style single|multi|auto] [--no-llm] [--render]`. Not wired to anything yet. The
  multi-shot Groq plan is repaired in code before validation (`director/repair.py`: view names and numbers only, never text). See
  `render-service/README.md`.
- **Multi-shot reels (local tool only; `docs/multishot-design.md`):** storyboard version 3, the cut-based menu: scenes hook / shot / price /
  end card, each shot cut from `{src, crop window}` of one photo or of several (several photos get the pack's grade: one look), with
  hard cuts, pushes and punch-ins on the beat, shot lengths set per pack and music section (the drop cuts fastest). The single-photo
  versions 1 and 2 are untouched (hash snapshot `tests/snapshots/v2-timelines.json`, the reference reproduction). `studio.direct
  --style multi|auto`. A video clip as a source is designed for, not built. Not rendered live with several photos yet.
- **Cut-out look (local tool; `docs/cutout-design.md`):** `--look photo|cutout|auto`. The dish is cut out of its photo (`studio/cutout.py`: ISNet
  general use, the model v1's Node service already keeps, on the CPU through onnxruntime, cached by image hash, then a gate in code: coverage,
  haze, frame contact, pieces, outline, overlap with the vision box) and stands on a background drawn by code (`storyboard/stage.py`,
  `styles/food/backgrounds.json`, 4-5 variants per pack) in **storyboard version 4** (version 3's scenes on `cutout` sources + `stages`,
  `enter`, `pop`, `sweep`, more camera moves; layers move at different speeds, the hook's dish punches in on the first beat). A cut-out that
  fails the gate is never rendered silently: `auto` falls back to the photo and says why, `cutout` refuses with the reasons. Versions 1-3 stay bit-identical (snapshots, 42 pixel hashes, reference reproduction). New
  dependency: onnxruntime 1.31.1 (+ msvcp140.dll / msvcp140_1.dll beside it on this laptop).
- **Look catalogue and picks (local tool; `docs/catalogue.md`):** `storyboard/styles/food/catalogue.json` lists what the engine can render, by video kind (`dish_hero`, `multi_shot`, `menu_reel`, `offer_push`): text slots, looks with the conditions they fit, pacing. `studio.direct --picks code|ai` (default code, no call, no video changes): a Groq text model picks a kind and looks from the catalogue, told ids, conditions, photo descriptions and the text's shape, never the strings; code checks every id, and anything outside it falls back to the code's picks. The reason and the fallback never reach the screen. Optional slots `address`, `hours`, `delivery`, `phone` (no defaults, verbatim, Arabic only; the phone digits only) go on the end card in **storyboard version 5** (a version 2, 3 or 4 storyboard plus `info`; versions 1-4 never reach that code). A new kind is added to `catalogue.json` with its tests and docs; anything that needs a new engine block is refused.
- **Removed on 2026-11-03: the old Telegram bot** (`studio/agent`, `studio/telegram`, its launcher, scheduled task and data; last in git at `cf2d4c0`, including its Arabic overlay of the engine's messages and its per-pack default texts). The video engine, the photo check, the vision step, the director and the catalogue stay, all local tools run from the command line. **Next: rebuild the conversation in n8n** (the Reel v2 bot workflows), calling the engine. Any new flow keeps the rules: only owner-approved strings go on screen, a default counts only after the owner confirms the exact text, prices only exactly as typed, the AI never writes screen text, renders or approves.
- **Engine service and opening clip (local; `docs/api.md`):** `studio/service/` serves the checks, the cut-out, the text checks and renders to n8n on 127.0.0.1 behind a shared secret, from the scheduled task `ReelV2Service`. Storyboard version 6 plays a video clip under the hook (the opening) and continues with the coded edit. See `render-service/README.md`.
- **Removed in v2 (v1 still has them):** Stage 1 `/jobs` (template `product-reel-v1`), Stage 2 `/reels` with direct
  MiniMax (`src/minimax.js`, `MINIMAX_API_KEY`, `bin/bakeoff.mjs`, `bin/check-minimax.mjs`). What the live path took from
  them stays: `prep.js`, `render.js`, `audio.js`, `template.js` (now only `UserError` and `deriveAccent`),
  `generate.runVideoTask`, the fal provider. Fal is the only video provider.
- **Not built:** Supabase tables, a client-facing bot, Ready/Change buttons, vision QA, trial limits, licensed music,
  reel mode A2 (library and reuse). Parked on branch `batch-posts` (not deployed): batch posts and Reel v2 bot 4.
