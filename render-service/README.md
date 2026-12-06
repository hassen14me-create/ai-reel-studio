# Render service

Photos in, reel or post out. HyperFrames 0.8.152 + chrome-headless-shell 152.0.7977.30 + ffmpeg in one container,
reached by n8n at `http://render-v2:8080`. No public port. (The Stage 1 `/jobs` pipeline with the `product-reel-v1`
template and the Stage 2 `/reels` pipeline on direct MiniMax were removed here; v1 still has them. The look of
`product-reel-v1` lives on in `templates/blocks-v1`.)

## API

Every route except `/health` needs `Authorization: Bearer $RENDER_TOKEN` (in n8n: a Header Auth credential).

| Route | |
|---|---|
| `/auto-reel/...` | the reel path: photos, director JSON, generation, split, edit, callback (section below) |
| `POST /cutout` | a set photo with its background removed |
| `POST /design`, `GET /design/:id/image` | the agent's HTML design to a PNG |
| `/profiles/...` | client profiles, logos, templates, saved backgrounds, the post-builder switch |
| `GET /pieces`, `/posts/...` | the post builder |
| `GET /skills`, `/skills/:name` | the agent's skill guides |
| `GET /spend` | today's reel spend and the caps |
| `GET /health` | versions, Chrome, queue, free disk (no auth) |

Prepared clips are cached by input hash + settings, so a text or music change skips prep (render only).
Jobs, cache and inbox files are deleted after `JOB_TTL_DAYS` (7).

Spend accounting (every paid video task goes through `src/generate.js` `runVideoTask`):
1. Generation cache check: photos + prompt + model/resolution/duration, kept 30 days.
2. Spend reservation against `MAX_JOB_SPEND_USD` / `MAX_DAILY_SPEND_USD` (day = Baghdad time).
3. fal task polled until it finishes (provider timeout), downloaded as soon as it succeeds.
4. Succeeded tasks are billed at seconds x price (`src/pricing.js`); failed and timed-out tasks count at their
   estimate (failure billing unconfirmed); requests fal refused cost $0.
5. The ledger is `/data/spend/ledger.jsonl`.

## Stage 2.5 A1: reel mode tools (shot detector, paid-test CLI)

One multi-shot generation per product, split into separate shots by looking at the video itself.
The engine is generic: the shot prompt is always an input (`--prompt-file`); only `{product}` and
`{seconds}` are filled in. Test prompts and photos live in `../test-inputs/` (test inputs only).

**Detector** (`src/scenes.js`, version 1): ffmpeg `scdet` score + small grey thumbnails per frame.
- cut: scdet ≥ 4 *and* a thumbnail step ≥ 12, ≥ 3.5× the motion around it and a single peak
  (a cut smeared over 2 frames counts too). A crash zoom or whip has no single peak: not a cut.
- flash / insert (≤ 4 frames, the picture returns to what it was): frames dropped, both sides kept as shots.
- dissolve: the ends differ like different shots, the change is monotonic and the middle frame is a
  blend of the ends; every blend frame is dropped.
- shots = spans between boundaries minus 1 safety frame each side; < 0.5 s = not usable; no boundaries = one shot.
- first-frame mode never uses the first second.

```bash
node bin/split-shots.mjs <video> [--out dir] [--skip-seconds 1]     # free: shots/, sheet.jpg, cuts.jpg, check.mp4, detect.json
```

**Paid test** (`bin/reel-shots.mjs`): each task = one generation (no automatic regeneration), downloaded,
split, sheets written. Provider: `fal` (queue API); `--budget` caps the whole run
(all tasks, and every invocation with the same `--run`); `--dry-run` prints the exact requests and sends nothing.
Paths (photo, prompt file, tasks file) may be relative to the inbox (`/data/inbox`). A clip with the same photo + prompt + settings is reused at $0 (gen cache, 30 days) unless `--fresh`.
```bash
docker exec render-v2 node bin/reel-shots.mjs --dry-run --tasks test-inputs/tasks.json --budget 3 --run paidtest1
docker exec render-v2 node bin/reel-shots.mjs            --tasks test-inputs/tasks.json --budget 3 --run paidtest1
#   -> /data/shots-test/paidtest1/<task>/ (raw.mp4, shots/, sheet.jpg, cuts.jpg, check.mp4, task.json, log.txt), summary.json
```
Models without a known price need `--usd-per-second` (or `usdPerSecond` in the tasks file), so the budget can't under-count.
fal input fields differ per model: defaults are `prompt`, `image_url`, `duration` (string), `resolution`, `aspect_ratio`;
`--extra '{"imageField":"…","…":…}'` renames the image field or adds fields.

Tests (no money):
```bash
node test/make-scene-fixtures.mjs   # test videos from raw-inputs/ (+ expected.json ground truth)
node test/scenes-check.mjs          # D1-D7: four cuts @24/@30 fps, no cut, soft/fast, real raw reel, limits sweep
node test/reel-shots-mock.mjs       # reel-shots against the mock fal queue API: dry run, budget, cache, failures, keys
```

## Part B: the editor (reels of any length from shots + free blocks)

`bin/make-reel.mjs` turns a reel spec into a finished reel. Generic: shots (with roles), photos, texts,
accent colour, music and end-card lines are all inputs; no product logic.

```bash
node bin/make-reel.mjs <spec.json> [--footage <dir>] [--out <dir>] [--keep]
docker exec render-v2 node bin/make-reel.mjs test-inputs/reels/shoe-reel.json   # footage: /data/shots-test
#   -> /data/reels-test/<name>/ video.mp4, preview.jpg, safezone.jpg, timeline.json, summary.json, log.txt
```

Spec (see `../test-inputs/reels/*.json`): `name`, `length` (12-45 s, whole beats), `music` {`src`: "default" or a
file, `bpm`, `beatOffset`, `offset`, `loop`?}, `accent`, `shots` [{`id`, `file`, `range`?, `roles`: hook / build /
hero / end, `speed`: slow / fast}], `photos` [{`id`, `file`, `move`: push / pan}], `words` (up to 3), `offer`,
`endcard` {`title` (1-3 words), `cta`, `contact`?}.

- `src/edit/assemble.js`: timeline on the beat grid — hook (bar 1) → build (varied cuts, whip in, crash zoom) →
  hero (on a bar, flash, held) → montage → offer (the real photo + offer card, whip in) → end card (2 bars).
  A shot is shown in at most 2 passes (the second mirrored), never twice in a row.
- `src/edit/text.js`: text sized to fit and kept inside the safe zone **x 65-1015, y 270-1250**; a layout that
  leaves it is refused. `safezone.jpg` shows the safe box (green) and every text box (red).
- `src/edit/shots.js`: each shot prepared once (48 fps smoothing for slow shots, upscale, grain; cached by hash);
  the photo becomes a clip (sharp over a blurred copy, same grain).
- `src/edit/music.js`: up to the track length it is trimmed; longer reels repeat a bar-aligned middle section
  (loop points from the input, or whole bars from the middle half) with 20 ms crossfades.
- `src/edit/blocks.js` + `templates/blocks-v1/`: the HyperFrames project (the look of the removed product-reel-v1: whips, flash, punch-ins,
  shakes, word hits and end card; SFX placed at their measured peaks).

## Coded video (first version: a local tool, not wired to anything)

`bin/coded-video.mjs`: one product, a shop name and three Arabic lines -> a 15-20 s vertical promo made only from code
(HyperFrames + GSAP; no generated footage, no provider call, no spend). No `/auto-reel` mode, n8n node or agent tool yet.

```bash
node bin/coded-video.mjs --photo <product photo>   # or --cutout <png with alpha>; the photo is cut out with ISNet
  --profile <profile.json>  | --shop "<name>" --whatsapp "<number>" [--logo <png>] [--accent #rrggbb]
  --line "<hook>" --line "<middle>" --line "<call to action>" [--seconds 15..20] [--music <file>] [--name n] [--out dir] [--keep]
#   -> <out>/<name>/ video.mp4, keyframes.jpg (3x2 at 540x960, to judge the Arabic), safezone.jpg, timeline.json, summary.json
```

- Look: dark gradient with a drifting glow; line 1 wipes in right-to-left; the product drops in (stretch, squash, ray burst,
  flash, shake), floats and pushes in under line 2; at 8.0 s (the placeholder music's drop) the shop name slams in and a
  sheen crosses the product; the end card has the logo (wipe + sheen, optional), the shop name in gold and a pulsing button
  with line 3 and the WhatsApp number exactly as given. Every event is on the 120 BPM beat grid; sound is the placeholder
  music and two of the existing sound effects.
- The product image is trimmed to its real pixels first (a cut-out file keeps a margin: 220 px of nothing under the sole).
- Every text is fitted into the Reels/TikTok safe zone (x 65-1015, y 270-1250) and a line that cannot fit is refused.
- Code: `src/coded/timeline.js` (checks, layout, timeline), `project.js` (the page), `render.js` (render, encode, previews).
  Tests: `test/unit/coded-video.test.mjs`.

## Storyboard video (first version: a local tool, not wired to anything)

One full food photo + a storyboard (JSON list of scenes with durations) -> a vertical promo up to 40 s made only from code,
in the look of the reference reel in `reference-coded-video/` (kept out of git): a virtual camera over the photo, Arabic text
and callouts drawn with skia, a soundtrack synthesized to the same timeline in the shop's pack. No `/auto-reel` mode, n8n node,
agent tool, vision step or photo check yet. The HyperFrames coded video above stays until this one replaces it.

```bash
node bin/storyboard-video.mjs --storyboard <sb.json> --analysis <photo.analysis.json> --photo <photo> --profile <profile.json>
  [--track <track.json>] [--name n] [--out dir] [--workers 1-8] [--keep]
#   -> <out>/<name>/ video.mp4, keyframes.jpg, timeline.json, events.json (every sound and why), summary.json
```

- Engine: `python/` (Python 3.12 locally, 3.11 in the image; `requirements.txt` pinned with hashes). `render_storyboard.py`
  `check | render | sheet | music | track-detect | track-preview | track-check`; package `storyboard/`: `timeline.py` (storyboard -> timeline: limits, block defaults,
  shots and transitions, sound events, music plan, the digit guard, the mix rules), `scene.py` (the frame, the shots and
  transitions, label placement, safe-zone check), `photo.py` (9:16 fit, camera with roll and panel views), `gfx.py`,
  `audio.py` (version 1's synthesized music and the picture's effects), `sound/` (version 2's band: instruments, effects, packs, the arranger; see `python/storyboard/sound/README.md`), `video.py` (parallel frames, x264), `sheet.py`; style `styles/food.json` (what every food pack shares:
  limits, block defaults, positions, end-card layouts, mix rules) + a pack from `styles/food/` (fonts, colours and accents,
  pattern, particles, emblem, its middle: blocks, camera moves, transitions and their lengths, pacing; music, sounds).
  Node: `src/storyboard/render.js` (the service's digit guard on the storyboard's texts, runs the engine, mux, loudness,
  delivery encode, size guard, key frames).
- Packs (food): `home` (the reference: maroon and gold, Lalezar + Tajawal, stars, house; maqsum, oud, qanun and ney in Hijaz, 100 bpm;
  in between: push, pull, drift, tilt, focus pull; moves, dips, arches, pushes; scenes of 4-12 beats), `grill` (charcoal
  and ember, Cairo Black + Cairo, grill grate, embers, flame; choubi groove with tabl, darbuka and claps, a keyboard lead + a zurna in
  Bayati, 120 bpm; fast: punch-ins, push, focus pull; cuts, flash cuts, pushes, zoom-throughs; scenes of 3-10 beats, 6
  flashes; bars only, stamp hooks, no list), `sweets` (cream, rose and chocolate, Lemonada + Tajawal, flowers, sparkles,
  cup, a light end card; 6/8 at 72 bpm with santur and qanun arpeggios, a ney, a frame drum with riq in a big hall (Nahawand); slow: drift and tilt by default, focus
  pull; light leaks, dips, arches; scenes of 4-10 beats; no punch-ins, no flashes). Each has two accent colours and three
  end cards. A shop picks them in its profile: `"videoLook": {"pack", "accent", "endCard"}` (all optional; none = home,
  gold, stack, the reference). The storyboard never chooses the look.
- Blocks: `hook` (1-3 words pop in, a line wipes in; version 2 also `"style"`: `kinetic` one big word per beat, `stamp`
  the words slam down on a tilted badge with a thud and a shake, `calligraphy` the words in Ruqaa flowing in right to
  left; the title follows the hook's style), `closeup` (camera on an item, optional callout), `overview` (the whole dish,
  up to 4 callouts), and in version 2 `spotlight` (the dish darkened around one item, a ring, a big label), `punch` (2-3
  hard zoom steps on the beat, a flash and a hit on each), `split` (2-3 items in panels side by side, each drifting, a label
  each), `list` (a heading and 2-5 lines that build one per beat over the blurred photo), `price` (a typed price on a badge:
  `drop`, its digits fall in one by one, each only in its own place, so no wrong number ever shows, or `slam`), and the
  overlay `ribbon` (typed words like «اليوم فقط» on a band across a corner). `end_card` (its layout comes from the profile:
  `stack`, the reference's; `panel`, the dish kept in view with the details in a panel; `arch`, the dish in a doorway arch;
  `phone`, the number as the hero, its digits dropping in; the elements and their entrances are data in `end_cards`).
  Version 2 labels: `"labels": "pill" | "bar"`. Camera per scene, `"move"`: `push`, `pull`, `drift` (an even glide with
  a gentle roll), `tilt` (from the top of the photo down onto it), `focus` (opens blurred, snaps sharp on the first beat).
  Transition into a scene, `"in"`: `move` (one camera glides on: the default), `cut`, `flash`, `dip`, `leak` (a warm
  light washing over a crossfade), `arch` (the next shot grows inside an arch), `push`, `zoom` (a blurred zoom through).
  Overlays: `title`, `watermark`, `steam`, `ribbon`. Every time and label position has a default; a storyboard may set
  them. Limits in code: 3-8 scenes, total 8-40 s, per-block lengths, zoom 1.0-1.8 and never more than 1.45x upscaling of
  the photo, 4 callouts per scene and on screen, text lengths.
- Version 2 storyboards (`"version": 2`) give scenes in `beats` (of the pack's music) or `dur`, carry `"typed"` (Hassan's
  words: every number on screen must be in it as written, and a price, its words and a ribbon too; checked by the
  service's digit guard before the engine runs and again by the engine), and must pass the mix rules (`rules` in the
  style, with the pack's pacing), each refused with its reason: every cut on the pack's beat; scenes within the pack's
  beats; calm between fast moments (punch-ins, zoom-throughs, stamps); a punch-in only after the hook or an overview; a
  price or a ribbon only after the dish has been shown, once each; a split only of items far apart; never two close views
  of one item in a row; never two camera moves the same way in a row; a transition at most half a scene next to it; per
  video at most 3 camera kinds, 2 transition kinds (flash cuts are an accent), the pack's flashes, 2 of any block, 1
  showpiece (split, list or ribbon), 2 groups of text on screen at once, and every text readable for 1.2 s; and the pack's
  own menu. Version 1 (the first blocks, the reproduction) is checked as before. A run of scenes joined by moves is one
  shot with one camera; any other transition starts a new shot, and both shots are drawn while it runs.
- `music --pack <p> --out clip.wav [--seconds 12] [--classic]`: the pack's band alone (12 s: hook, build, drop, ending), for
  listening; `--classic` is version 1's synthesized music. `python/tests/bench_music.py [--make]` measures both (spectrum,
  stereo, melody share, loudness over time, repetition) as tables.
- Track mode (`--track <track.json>`, version-2 storyboards; `storyboard/track.py`, `storyboard/beats.py`): the video is cut
  to a real audio file instead of the pack's synthesized music. A track lives in `music/<pack>/<id>/`: its `track.json`
  (tempo, time signature, first beat, bar starts, drop, sections, loopable span, ending with its final hit, key note,
  source, licence, proof, sha256 of the file) is committed; the audio is git-ignored unless it is CC0 (`<name>.cc0.<ext>`).
  A new file: `track-detect --audio <file> --out track.json --preview preview.m4a` runs the numpy beat tracker (steady
  tempo; it reports how far onsets stray from one grid) and writes a draft with `"checked": false`, plus a 15 s clip with a
  click on every beat (higher on bar starts) and a hit on the drop; after listening, `track-check --track ... --ok`. An
  unchecked track is refused. On a track: scenes count in its beats, or its half or double beats when its tempo is far from
  the pack's (scenes in seconds snap to whole beats); it starts where its drop lands on the cut after the hook (or the
  storyboard's `"drop"` scene); before the end it jumps on a bar line to its ending, and the end card's reveals move (by
  at most 0.6 s earlier or 1.2 s later) so the ending's hit lands on the button; with no ending (or no bar line close
  enough) it fades out over the last bar onto the button; a track shorter than the video repeats its loopable span on bar
  lines, and one too short with no loop is refused. Effects stay on the picture and snap to the track's half-beats when
  that moves them only a little (30 ms early to 60 ms late); bells, sparkles, pops and hits are tuned to the key note and
  its fifth, or become unpitched with no key; the music dips 4 dB under the big hits. The mix is mastered to -14 LUFS with
  a -2 dBTP true-peak limit (headroom for the AAC encode); `normalizeFinal` then checks -14 LUFS / -1 dBTP as for every
  video. `music/grill/synth-grill-12s/` is the grill pack's own synthesized clip as a track (its audio made again with
  `music --pack grill --seconds 12 --classic`). The tracker's proof: `python/tests/bench_tracks.py` (test tracks with a known
  answer from `tests/track_synth.py`, and the pack clips).
- `--analysis` stands in for the vision step: items (id, Arabic name, point for the callout dot, focus for the camera), the
  plate, the steam point and the plain bands that extend the photo to 9:16 (`python/examples/dish2.analysis.json`).
- `safe_zone: true` (default) keeps every text, label, pill and button inside the safe zone; the check refuses a storyboard
  that doesn't. `safe_zone: false` is the reference layout, for the reproduction test only.
- Sound: each block emits its events (word pop, wipe whoosh, callout pop, camera pan or pull whoosh, end-card bells, button
  pop). Version 1: the drums run the whole length, the melody from the first bar after the hook to the end card. Version 2:
  the pack's band (`python/storyboard/sound/`: separate instruments, effects and one data module a pack; the README there says
  how to add an instrument or a pack) plays intro (the hook), main, a build (drum roll, riser, a filter opening) and a drop on
  the showpiece scene (the storyboard's `"drop"`, else its first split, list, price, punch-in or spotlight, else the cut after the
  hook), then the ending on the end card, with its last hit on the button. 2-4 chords change a bar from the drop under a real
  bass line, drums add a fill every 4th bar, ghost notes and about ±10 ms of human timing; the mix is stereo with a reverb
  per pack and a look-ahead true-peak limiter, -14 LUFS at -2 dBTP. The beat of a video's scenes is the pack's tempo (the
  sweets pack's 72 bpm is slower than before, so its scenes are fewer beats).
- Examples: `dish2-reference.json` reproduces the reference reel bit for bit (`compare_reference.py` checks stills, the whole
  video and the samples against the reference scripts' own output); `dish2-overview.json` is a 24 s second storyboard;
  `dish2-packs.json` (one storyboard for every pack, the contact sheet), `dish2-punch.json` (short: kinetic hook, punch-in,
  spotlight, bars) and `dish2-long.json` (seven scenes, two spotlights) are version 2; `dish2-<pack>-<mix>.json` are three
  different mixes per pack from its own menu (the price ones carry test words in "typed", for a made-up shop).
- Local setup (Windows): a venv with `requirements.txt`, MSVCP140.dll next to skia in site-packages (and, for the cut-out look,
  `msvcp140.dll` and `msvcp140_1.dll` in `onnxruntime/capi/`, since this laptop has no Visual C++ runtime), libfribidi-0.dll in
  `<venv>/fribidi`, `STORYBOARD_PYTHON=<venv>\Scripts\python.exe`. Tests: `cd python && <venv python> -m unittest discover -s tests`,
  `test/unit/storyboard-video.test.mjs` (the engine check runs only with STORYBOARD_PYTHON set).

## Photo check and vision step (first version: a local tool, not wired to anything)

`python/studio/`, run from `render-service/python`:

```bash
python -m studio.check <image> [--no-vision] [--vision-anyway] [--no-cache] [--config file.json]    # one JSON report on stdout
```

- `photo_check.check(path)` (pure code, no network): the file (a type we take: JPEG, PNG, WebP; corrupt or truncated; animated; HEIC
  is named), resolution (min side, and the width a 9:16 crop would have), sharpness (Laplacian variance per tile, the sharpest
  tiles decide), brightness (dark or washed out) and clipping (measured on the subject, so a white or black background is fine),
  and whether a 9:16 crop keeps the subject (the subject is estimated by colour distance from the photo's border). Returns
  `status` pass/warn/fail, a `summary` and `reasons` (`code`, `level` info/warn/fail, `message` for the owner, `value`,
  `threshold`), `metrics` and the `crop` window.
- `vision_step.analyze(path)`: one chat-completions call to Groq with the photo (upright, at most 1280 px, JPEG) and
  `response_format` json_object; the answer is validated against a schema (`is_food`, `dish_name`, `category` one of the three
  style packs or `unknown`, `main_colors`, `focal_point`, `bbox`, `plating`, `background`, `quality_issues`, `confidence`) and asked
  again once, with what was wrong, if it is not valid. 429 / 5xx / timeouts back off (a long `Retry-After` fails at once).
  Cached in `data/vision-cache/` by the photo's SHA-256 plus the model, the prompt version and the categories; a failed answer is
  never cached; a cached photo needs no key. The key is read from `GROQ_API_KEY` when a call is made and only goes into the
  Authorization header. The prompt forbids prices, offers, claims and text: the step only describes the photo.
- `check` runs both. The vision step is skipped when the photo check fails (the owner is asked for a new photo anyway;
  `--vision-anyway` runs it), unless it fails only on its 9:16 crop reasons (`photo_check.crop_only_fail`, the reasons listed in
  `photo_check.crop_reason_codes`): the engine never makes that crop (a photo wider than 9:16 is extended with mirrored bands, a taller one
  is cut to its middle), so such a photo is not turned away by the check; the vision step runs and the director's geometry decides. The
  check's own report (`status`, `reasons`, `crop`) is unchanged. The report adds `overall` (the worst of both, plus: not food, low
  confidence, the model's box against a 9:16 frame). Exit code: 0 pass or warn, 1 the photo failed, 2 the vision step failed, 3 bad usage.
- Everything adjustable is in `studio/config.json`: every threshold, the model, the limits, the categories and the messages
  (English; the Iraqi Arabic text will replace them, keyed by the same codes). The blur thresholds are a first calibration from
  five photos. The model's boxes are rough (they tend to be too small): use the focal point and the photo check's crop first.
- Tests: `python/tests/test_studio.py` (Groq is always a fake transport; no network).

## Director (first version: a local tool, not wired to anything)

`python/studio/director/`: photo reports + the owner's copy + a length -> storyboards for the engine above. No agent tool, no Telegram.

```bash
python -m studio.direct <photo...> --copy copy.json --length 20 [--pack grill] [--no-llm] [--name n] [--out dir] [--render] [--upscale]
#   -> <out>/<name>/ storyboard.json, analysis.json, profile.json, director.json; with --render also <out>/<name>.mp4 + key frames
```

- **The text rule.** The director never writes, translates, edits or invents screen text; it places exactly the owner's strings
  (`text.py`): `headline` -> the hook's words (split at the spaces), `tagline` -> the hook's line and/or the end card's line (wherever it
  fits), `price` -> a price badge (the number token, the other word as its unit), `offer` -> the ribbon, `cta` -> the end card's
  button, `shop_name` -> the end card's name and the watermark. A price or an offer appears only when typed; a string that does not fit
  its slot is refused with the reason (never cut). Every field is optional for the director **except the three the engine cannot draw
  without**: the shop name, at least one headline word and the button text (`cta`). `typed` in the storyboard is the owner's strings.
- **Refuses, with a message for the owner:** any photo that is not food or failed the photo check (a failure on the photo check's 9:16
  crop reasons alone does not count: the geometry judges it, below), a photo under 745 px wide (the engine's `max_upscale` rule leaves
  no zoom there; `--upscale` enlarges it and the video looks soft), a photo taller than 9:16 whose middle (all the engine keeps) misses
  the dish (`dish_cut`: the focal point is outside it and less than `photo_check.crop_keeps_fail` of the vision box is inside; a partly
  cut dish is a warning), a multi-shot video from a photo that gives only one view (`too_few_views`, with the widths below), no pack
  (the category is `unknown` and none was given, or the photos disagree), an unknown pack, a length outside 8-40 s, missing or
  too-long text. A wider photo is never cut like that (it is extended with mirrored bands): a busy background above and below the dish
  keeps its warning.
- **Views and width** (`frames.view_widths`, `multi.view_report`): a photo's views need zoom, and the engine's zoom limit is `max_upscale
  / (1080 / width)`. The director finds, with `frame_set` itself, the narrowest width that gives 2 views and the narrowest that gives all
  of them (a 900 px photo gives 1 view, 1050 px 2, 1150 px all 8 in the test photos); the `too_few_views` refusal carries them.
- **One video per photo** (the engine shows one photo per video), the same pack and look for all. The pack is the vision category or
  `--pack`. The length is a target: the engine's scene limits set a fewest (about 9-12 s) and the director lands within a beat of the
  target above that, and says so when it cannot.
- **The photo** (`geometry.py`): turned upright (the engine ignores EXIF), the focal point and box from the vision step and the photo
  check's crop window give the camera's focus and zoom (within the engine's `zoom <= max_upscale / base`), the plain bands above and
  below the dish are measured for a photo wider than 9:16, and the dish sits below the hook's text. No item has a name, so no block that
  prints one is used: hook, closeup, overview, punch, price, end card (+ the watermark and the ribbon).
- **The baseline** (`plan.py`, pure code): candidate plans for the target length (the scene count that suits it first), each with beats
  that land near the target and respect the pack's ranges (the hook's and the price scene's minimum beats come from the readability
  rules); the first the engine's own check accepts is used. **The LLM layer** (`llm.py`): `openai/gpt-oss-120b` (Groq, in
  `config.json`) is given the pack's menu and ranges, the photo's description and whether the owner gave a price or an offer (never
  the strings), and returns a plan as JSON (blocks, beats, focus, transition, hook style, end card). The plan goes through the plan's
  rules and the engine's validator; invalid, it is sent back once with the problems; still invalid (or the key missing, a limit, a
  timeout), the baseline is used and `source: "fallback"` says why. Cached in `data/director-cache/` by hash of what the model is asked: the
  button text, the shop's name and the headline's words are not in it, only the text's shape (word count, a line under the headline, a price, an
  offer), so new words of the same shape reuse the plan with no call, and the plan is checked in full against them (not fitting: the model is asked). A failed ask
  leaves no plan, so the next build asks again. The key is handled as in the vision step.
- **Picks (`--picks code|ai`, default code; `docs/catalogue.md`)**: with `ai`, before planning, a Groq call chooses a video kind and its looks from the catalogue (`storyboard/styles/food/catalogue.json`). It is told ids, conditions, photo descriptions and the text's shape, never the strings. Code checks every id (`catalogue.check_pick`); anything outside it, a failed call or a pick the build refuses falls back to the code's picks, and `summary()` and `director.json` say so. Cached by what was asked. The catalogue's version is in the plan's cache key.
- **Multi-shot (`--style single|multi|auto`).** `single` is everything above (one classic video per photo). `multi` makes ONE video that
  feels edited from several shots, with real cuts on the beat: from several framings of one photo (multi-crop) or, given several
  photos, from all of them (multi-photo, matched to one look). `auto` (default): 2+ photos -> multi, 1 photo -> single. Design and
  rules: `docs/multishot-design.md`. In short:
  - the engine has a version-3 storyboard (`storyboard/timeline.py`, `styles/food.json` `multishot`): scenes `hook`, `shot`, `price`,
    `end_card`; a scene's source is `{src, crop window}` (`storyboard/source.py`; a video clip is designed for, not built); a `shot` has
    `crop` (a 9:16 window in the photo's pixels) or `focus`+`zoom`, `move` hold/push/pull, `in` (default `cut`, or the pack's `push`,
    `zoom`, `leak` ...), `punch` (1-2 hard zoom steps on the beat, packs with a punch-in only). A crop that needs more zoom than the
    photo allows is refused with its numbers; the director leaves such a view out and says so. Several photos get the pack's grade
    (`storyboard/grade.py`: exposure, warmth, saturation nudged toward the pack's look, and its vignette drawn over every shot).
    Loosened for v3 only: up to 24 scenes, shots as short as 1 beat (grill) / 2 (home, sweets), `cut` in every pack, no limit on shots
    per block; added: no two shots in a row of the same framing, none more than twice, at most two punch-in shots. Versions 1 and 2 are
    untouched (checked by `tests/snapshots/v2-timelines.json`, a hash of every example storyboard's timeline in every pack).
  - the director (`multi.py`, `frames.py`): each photo gives views (`full`, `mid`, `tight`, `detail_1..6`) as crop windows from the
    vision report; text zones (hook, price, ribbon, watermark: screen rectangles from the engine's layout) push the dish out of the text
    (moved or zoomed out; a warning when the photo leaves no room); a soft or small photo is used in wide views only. The video is the
    hook (the strongest view that clears the text), the shots, the price scene (only when typed) and the end card. Shot lengths come
    from `config.json` `director.multi.shots` per pack, in beats, for the intro, the main part and the drop (the drop, from the build bar
    on, is the shortest, and is set on the first fast shot); the baseline picks the shot count, order and beats for the length; Groq may
    pick order, beats, moves and the views by name (never text, never coordinates), validated and falling back as before. Its prompt
    carries the combined mix rules (the camera path: no two long moves the same way within 35 degrees, with each view's `where`; jump
    cuts; calm around a punch-in; the room a transition needs). Before validation a deterministic repair in code (`director/repair.py`)
    fixes what is left: beats brought inside their ranges and added up to the length, a ribbon put on a shot long enough, surplus shots
    dropped, one transition kind at most, and, scored by the engine's own validator, a repeated camera direction / jump cut / overused view
    (views swapped or replaced), a punch-in the photo cannot take (taken away). It touches only view names and numbers, never text; a plan
    it cannot fix goes back once with what is still wrong, then the baseline is used. `result["videos"][i]["repairs"]` lists the changes.
    Live check (reference dish, multi-crop, Groq `openai/gpt-oss-120b`): grill and home at 12 and 20 s all used the Groq plan on the first
    call; three of the four raw plans would have been refused as they came (a too-short end card, a repeated camera direction, a punch-in
    the photo cannot take).
  - shortest valid video (s), single-photo -> multi-shot: grill 8.5 -> 8.0 plain, 11.5 -> 11.0 with price + offer; home 9.85 -> 8.65,
    13.45 -> 12.25; sweets 11.67 -> 10.0, 15.0 -> 13.33. Up to 40 s works in all three modes.
  - `render_storyboard.py --sources sources.json` (and `bin/storyboard-video.mjs --sources`) gives the other photos of a multi-photo video.
- **Cut-out look (`--look photo|cutout|auto`; design, spike results and gate numbers: `docs/cutout-design.md`).** The dish is cut out of its
  photo (`python/studio/cutout.py`: ISNet "general use" on the CPU through onnxruntime, cached by image hash, refined, then judged by a gate in
  code) and stands on a background drawn by code (`python/storyboard/stage.py`, `styles/food/backgrounds.json`: at least 4 variants per pack,
  contact shadow, reflection, light wrap, colour temperature matched to the dish), with layers that move at different speeds (parallax), a
  camera that drifts, rises, falls, slides in and rolls slightly, a dish that punches in on the first beat with a light sweep and pops on the
  beat, and a background that changes at each section of the video. It is storyboard version 4 (version 3's scenes on `cutout` sources plus
  `stages`, `enter`, `pop`, `sweep` and more `move`s); versions 1-3 are untouched. `photo` (the default of the library and the CLI): as before. `cutout`: refused with
  the reasons (in the messages) when any photo's cut-out is not clean. `auto`: cutout when every photo passes the gate,
  else the photo, with the reasons in the video's warnings. `--style single` makes one
  video per photo (cut from several framings of it), `multi` one video from all the photos; both use the multi-shot planner. Needs
  `onnxruntime` (pinned in `requirements.txt`) and the model file (`~/.rembg/models/isnet-general-use/isnet-general-use.onnx`, or
  `STUDIO_CUTOUT_MODEL`; fetched once and checked by sha256 if missing). `python -m studio.cutout <photo...>` cuts out and judges photos.
  Tests: `python/tests/test_cutout.py` (generated images with known masks; no model, no network).
- Config: `studio/config.json` `"director"` (model, limits, the baseline's taste, geometry, the upscale opt-in, `multi`) and the messages.
  Tests: `python/tests/test_director.py` and `test_multishot.py` (Groq is always a fake transport). Sample copy:
  `python/examples/director-copy-TEST.json` (marked test text) and `director-copy-ARABIC-TEST.json` (dialect, diacritics, mixed digits).

## The engine as a local service (for n8n; `docs/api.md` has every endpoint)

`python/studio/service/` (standard library only) serves the engine on `http://127.0.0.1:8765`: `POST /photos/check`, `GET /catalogue`, `POST /text/check`, `POST /cutout`,
`POST /render` and `GET /render/{id}`, each behind the shared secret in the header `X-Service-Key`. Files come as uploads or as paths inside one media folder
(`render-service/data/media`; `REEL_MEDIA_DIR` changes it) that n8n also writes to; the finished videos land in it under `renders/<id>/`. One render worker, jobs queued; job
state in `data/service/jobs/`; logs in `data/service/logs/`. Settings: `python/studio/service/config.json`. No paid call is made here.

**Opening clip (storyboard version 6).** `POST /render` takes an optional `clip` (mp4): the hook, the first scene, plays over it with the owner's text on top, then the coded edit and the
music go on as before. In the engine it is a version-3 or 4 storyboard (`base`) with `"version": 6`, the source `clip` (kind `video`, `storyboard/clip.py`: cut into frames by ffmpeg at
the storyboard's fps, 9:16 cover-fit, its sound ignored) used by the first scene only, which keeps its words and style and loses its framing. Versions 1-5 never reach this code
(snapshots and the reference reproduction are unchanged). `studio.direct --clip opening.mp4` does the same on the command line. A clip the plan cannot take (shorter than the
shortest hook, not a video) is left out and the warnings say why.

**Run it as a scheduled task** (`ReelV2Service`: starts at your logon, restarts itself if it stops). From `render-service/python`, in a normal PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File service\install-task.ps1     # once: registers the task, makes the shared secret (User variable REEL_SERVICE_KEY) if there is none
Start-ScheduledTask -TaskName ReelV2Service                          # start
Stop-ScheduledTask  -TaskName ReelV2Service                          # stop (the launcher stops the service and the renders it started)
Get-ScheduledTask   -TaskName ReelV2Service | Select-Object State    # Running / Ready
[Environment]::GetEnvironmentVariable('REEL_SERVICE_KEY','User') | Set-Clipboard    # copy the secret into n8n's credential (never paste it in a chat)
powershell -ExecutionPolicy Bypass -File service\uninstall-task.ps1   # remove the task (the secret stays)
```

`service\launcher.ps1` is what the task runs: it holds a named lock, so a second copy says so and exits (code 3), and it stops the service (and its renders) when it ends, even if it was
killed (the service also watches its launcher). `GROQ_API_KEY` (vision and plans) and `REEL_SERVICE_KEY` are read from the User variables. Without the secret the service does not start.
After a code change, stop and start the task (the service loads its code once). By hand, for a test: `$env:REEL_SERVICE_KEY='x'; cd render-service/python; python -m studio.service.run`.
Tests: `tests/test_service.py`, `tests/test_opening.py`.

## The old Telegram bot (removed)

`python/studio/agent/` and `python/studio/telegram/` (the conversation, the card and queue, the long-polling adapter) were removed on 2026-11-03; they are in git up to `cf2d4c0`.
The engine stays: storyboards, music, multi-shot, the cut-out look, the photo check, the vision step, the director and the catalogue, all run from the command line
(`python -m studio.check`, `python -m studio.direct`). Next: the conversation is rebuilt in n8n (the Reel v2 bot workflows, `director/n8n-setup.md`), calling the engine.

## Pipeline v1: `/auto-reel` (photos + director JSON → finished reel)

Telegram → n8n → Groq director (`director/director-prompt.md`, served at `GET /auto-reel/director-prompt`) →
`POST /auto-reel` → fal H3 Max generation → detector split → roles by order → the Part B editor → callback to n8n.
Exact n8n setup and the callback body: `director/n8n-setup.md`.

- `POST /auto-reel/photos` `{set, order, base64 | url, name?, caption?}`: collect photos per conversation (album photos
  arrive as separate messages; each is stored as its own file, so parallel arrivals are safe). Photos keep a fixed number
  (message order) and their caption; at most 10 per set (the 11th drops the oldest photo that is not a shop's saved logo or template; `notice` in Arabic). A photo with EXIF rotation (sent as a file) is turned upright
  when it is added (`uprightPhoto` in `src/photo.js`, `-noautorotate` + explicit transposes, the tag dropped). `GET /auto-reel/photos/:set`: every photo (number, size,
  caption) with ≤1024 px previews of photos 1-3 (a reel's), `count`, `used`, `ignored`; `?view=agent` previews the
  newest 3 instead. Sets expire after 24 h.
- `POST /auto-reel` `{photoSet | photos[], director, callbackUrl?, meta?}` → `202 {autoReelId}`. The director JSON is
  validated against `src/auto/director.js` (the prompt's example is unit-tested against it). The set is emptied.
- `GET /auto-reel/:id` (+ `/video`, `/preview`, `/log`): status, steps, shots, cost, timings; the callback is the same JSON.
- Generation: `AUTO_MODEL` (default `minimax/h3-max/reference-to-video`), 768P, prompt expansion off, cached by photos +
  prompt (a retry costs $0); spend caps apply. Shots longer than 5 s are cut into ≥ 2.5 s pieces; the first piece is the
  hook, the longest later piece the hero and end card. Too little footage → the reel is shortened (down to 12 s); no shot
  long enough for the end card → it sits on the client's photo.

Mock test (no money): `node test/auto-reel-mock.mjs`.

## Designs, cut-outs and agent skills

- `POST /design` `{photoSet?, photos?: [N], cutouts?: [N], size: post | story | square, html, colorMatch?}` → `201
  {designId, imageUrl, colorMatch}`: the agent's HTML rendered to a PNG by chrome-headless-shell in a sandbox (JavaScript
  off; only the bundled Readex Pro / Amiri fonts, `photo-N.jpg` and `cutout-N.png` load; 200 KB HTML, `DESIGN_RENDER_S`
  20 s, 8 MB PNG). Cut-outs on exactly one photo (the background) are gently colour-matched to it in Lab
  (`src/adjust.js`: lightness pulled 18% toward the scene, contrast and saturation within 0.8-1.25 / 0.92-1.15, a 15% tint),
  unless `colorMatch: false`; `colorMatch` in the reply says what was done. `GET /design/:id(/image)`.
  The service log has a line for every successful render with its stage timings (`launch 150 ms, render 390 ms, write 1 ms`)
  and a `design failed: POST /design -> HTTP 400: <message> [...]` line for every failed `/design` call (a render also says
  which stage it stopped in). Chrome runs at the lowest CPU priority; if that can't be set it is logged once. The first
  render after the service starts is run once more if it hits `DESIGN_RENDER_S` (a cold Chrome start once stalled for
  20 s), so a request can take up to twice that; n8n's Design call allows 60 s.
- `POST /cutout` `{photoSet, photo: N}`: the photo with its background removed (`src/cutout-worker.mjs`: ISNet "general
  use", Apache-2.0, on the CPU via onnxruntime-node; ~2-3 s, ~1 GB in a child process, cached per photo), cropped to the
  product, its edges cleaned (the old background taken out of the semi-transparent edge pixels, the alpha choked by
  18/255, a light luma unsharp); `seeThrough` above 0.2 (a dark product on a dark background) comes back with a
  `warning`. A cut-out cached before clean edges (no `version: 2`) is made again. The image
  bakes the model in at `/opt/models` (`CUTOUT_MODEL`); on a laptop it is read from rembg's download folder.
- `GET /skills`, `GET /skills/:name`: the agent's skill guides (`agent-skills/*.md`: design-post, instagram-caption).

## Client profiles and sessions

One folder per shop in `data/profiles/<id>/` (`s1`, `s2` ...; `src/profiles.js`): `profile.json` (name exactly as
Hassan wrote it, aliases, type, contact with phone / WhatsApp / Instagram / address, where `null` = not known yet and
`""` = none, colours, default reel length, notes, hashtags, logo, templates), `logo.png`, `templates/N.*` with their
free-area previews, and `history/` (the last 30 versions). Never cleaned up; no prices are stored.

- `GET /profiles`, `GET /profiles/:id`; `POST /profiles/save {shop: "new" | id, fields, sourceText, chat?}`: a name,
  phone, WhatsApp, Instagram handle or address is saved only when it appears word for word in `sourceText` (Hassan's
  message, filled by n8n from Telegram), so nothing is invented and the spelling is his.
- `POST /profiles/:id/logo {photoSet, photo, inside?}`: a saved photo becomes the logo; a plain background is keyed
  out (around the logo only; `inside: "remove"` also inside it), cropped, previewed on dark and light.
- `POST /profiles/:id/templates {photoSet, photo, caption?}`: a saved photo becomes a template. `src/freearea.js`
  finds its elements (what stands out from the blurred background, grouped: a logo with its text is one element; an
  outline that is empty inside, like a blank price tag, is a frame with its inside), their colours, and the product's
  area: the biggest empty rectangle in the band between the top elements and the bottom row, centred left-right
  unless one side is much freer. The first preview numbers the elements.
- `PUT /profiles/:id/templates/:n/slots {slots: [{name, place, color?, font?, weight?, align?, lines?, maxSize?,
  sample?}]}` (`src/slots.js`): named text places. `place` is words only: `inside N` (a frame's inside), `above N`,
  `below N`, `left of N`, `right of N`, `corner top-left` ... (+ `small` / `large`); left and right as seen. Each
  becomes an exact box 24 px clear of every element and slot (or a refusal saying what it would touch); the colour
  defaults to its element's. The product's area is found again around the slots; the second preview shows the slots
  labelled, with sample text in their real style. `PATCH .../templates/:n {freeArea | confirmed | clearSlots |
  remove}`. A template is usable only once confirmed.
- `GET /sessions/:chat` (e.g. `tg-123`): the active shop, its photo set and memory key (`tg-123-s1`, or `tg-123`
  without a shop), the shops list, the agent's `brief`, and the template the chat works on with its slots preview as
  a small JPEG (`template.image`) for the agent; `PUT /sessions/:chat {shop: id | "none" | null}` (photos sent
  without a shop in the last 2 minutes move to the new shop; another shop's photos never move);
  `POST /sessions/:chat/outbox/take`: profile cards and previews queued for Hassan; `POST /sessions/:chat/messages
  {id, text}`: n8n notes each of Hassan's messages (and photo captions) in the active shop's log (last 60, 24 h) and
  gets the session back.
- `POST /design` takes `shop` (id, `"none"` for «بدون محل», `""` = none chosen: refused), `caption` and `sourceText`
  (Hassan's message). Two kinds: a free page (`html`, `size`; the shop's `logo.png` loads; a saved template can't be
  used in HTML) or a design on a saved template (`template: N`, `slots` as `{name: text}` or `name=text` lines,
  `cutouts: [N]` for the product): the service builds the page, puts the product in the template's area
  (colour-matched to the template) and sizes each slot's text to fit (fontkit), digit runs isolated left-to-right.
  An unknown slot is refused (all text on a template goes in its slots); every number in a slot value must appear
  exactly so in what Hassan typed for this product: his messages in this shop's log from the earliest photo the design
  uses on (by Telegram message number, so the photo's own caption counts), plus `sourceText`; with no photo, only
  `sourceText`. The caption's phone numbers and @handles must be the profile's exactly (none without a profile), every
  other number typed the same way or in a slot value, at most 2200 characters and 10 hashtags.

Tests: `node test/profiles-mock.mjs` (real service and Chrome, synthetic template and logo), `test/unit/profiles.test.mjs`.

Tests: `node test/design-mock.mjs` (real Chrome and the real model, offline), `node test/n8n-workflows-check.mjs`.

## Post pieces (post builder, checkpoints 1 and 2: the look, then layered posts)

Posts built from ready-made coded pieces in a shop's brand; the agent only picks pieces, spots and sizes, and code
draws and places everything (no HTML, no coordinates from the agent). Checkpoint 1 is the look and the placement
engine; checkpoint 2 (below, "Layered posts") is post files, one-layer edits, undo and saved backgrounds; the agent's
tools and n8n come in checkpoint 3.

- `src/pieces/brand.js`: the brand (navy / charcoal shades, five metal gradient stops, cream, fonts, an optional
  currency label, thousands separators, digits "western" or "as-typed"), from `profile.brand` over neutral defaults.
  With western digits every number shows in 0-9 and prices with commas (٧٥٠٠ and 7500 both show 7,500): display only.
- `src/pieces/catalog.js`: the pieces (`price.tag` / `price.plaque` / `price.seal`, `size.box`, `badge.new` /
  `badge.discount` / `badge.last` / `badge.custom` as gold or navy pills or a corner ribbon, `logo` plain or on a disc,
  `frame.thin` / `frame.double` / `frame.corners`, `bg.navy` / `bg.charcoal` / `bg.navy-spot` / `bg.charcoal-gold`),
  the spots (top/middle/bottom x right/left/center, as Hassan sees the picture) and sizes s / m / l / xl (a price is
  never smaller than m).
- `src/pieces/render.js`: each piece as HTML/CSS/SVG of an exact size, measured with fontkit. Gold text uses
  background-clip with room past the line (the dots under ي); texts stay one inline run (a flex box would drop the
  space between a number and a word); the hanging tag's cord stays inside its box (so inside the frame and the canvas)
  and hangs the other way on the left.
- `src/pieces/layout.js`: pieces in their spots (stacked when two share one), then the product as big as fits, tested
  by its real shape (a 64-column grid of its cut-out) so a badge can sit beside a sleeve; crowded posts shrink pieces
  (badge, size, logo, price); impossible ones get an Arabic line with the nearest spot that works; a locked product
  (edits) stays put. The product sits in the free band between the top and bottom pieces and is **never cropped**: the
  whole cut-out stays inside the content box (the canvas minus the margin, more inside a frame) on width and height, in
  every size including stories, scaled up as far as that allows (Hassan, 2026-10-26; the story bleed of 2026-10-24 is
  gone). The first layout keeps room for each piece to grow one size (it costs the product 0-13%), so «كبر» rarely has
  to move it. A piece never covers what is printed on an uploaded background (it shrinks, or the layout refuses with an
  Arabic line); an edit that would put the kept product on the print is refused too.
- `src/pieces/page.js`: the page (background with a linen texture and vignette, frame, product with a soft contact
  shadow, pieces; frame.corners brackets only in diagonal pairs, a pair any piece touches is left out whole).
  `src/pieces/fonts.js`: Tajawal (700, 800) and Cinzel are bundled in `templates/pieces-v1/assets/fonts` (OFL); more
  can come from `PIECE_FONT_DIRS` on a dev machine. `bin/make-textures.mjs`: the synthetic linen texture.
- `src/logo.js`: logo extraction for any plain-ish background (gradients, vignettes, texture): a background colour
  field, Otsu's threshold (never below the border's noise), the background colour out of the edges, small specks far
  from the logo dropped (a ✦ in a corner), cropped. `metalStops` reads gradient stops from the logo's own metal.
- `renderDesign` also takes `fonts`, `assets` (`a-*.png|jpg`) and `canvas` for pages the service builds itself.
- Sample sheets: `node bin/pieces-sheet.mjs --brand <brand.json> --logo <logo> --products <cut-outs> --out <dir>`
  (fonts, logo, pieces on navy and charcoal, four sample posts).

Tests: `test/unit/pieces.test.mjs`, `test/unit/layout.test.mjs`, `test/unit/logo.test.mjs`.

### Layered posts (checkpoint 2)

A post is data: the product photo (copied into the post, with its cut-out), a background (a code background or one the
shop saved), an optional frame and up to four piece layers (price, size, badge, logo; one of each). Code lays it out and
renders it; every version is kept (`data/posts/<id>/vN.json` + `vN.png`, removed `POSTS_TTL_DAYS` = 30 after the last
edit), so «رجعها» goes back.

- `GET /pieces`: the catalogue (pieces with Arabic names, fields, styles, spots in Hassan's words, sizes).
- `POST /posts` `{chat, photoSet, shop, photo, size, background, frame?, pieces: [{piece, spot, size, style, value, label,
  text}], caption?, sourceText}` -> 201, the first version. `GET /posts/:id`, `GET /posts/:id/image?v=N`.
- `POST /posts/:id/edits` `{chat, photoSet, shop, sourceText, layer, action, ...}`; layers price, size, badge, logo,
  frame, background, product; actions bigger, smaller, move (`direction` or `spot`), remove, add, replace, value, style,
  caption, undo. **One layer per edit**: the product stays where the first layout put it (locked) unless the edit is the
  product's own («كبر/صغر المنتج», 10% at a time, never past the content box), and an edit that would change any other
  layer (a piece shrunk to make room, the product moved) is not done: `{changed: false, ar, why}` with an Arabic line, the
  post stays as it was. A frame added later shrinks the product only as far as the frame's box needs.
- Undo walks back along the edits (the same picture and layers as that version), a caption edit is a new version with the
  same picture, and the chat's last post (`lastPost` in the session, in the agent's brief) points at the newest version.
- Saved backgrounds: `POST /profiles/:id/backgrounds` `{photoSet, photo, name, sourceText}` (the name must be in Hassan's
  message; at most 12; what is printed on the photo is found like a template's elements), `GET`/`DELETE
  /profiles/:id/backgrounds/:name`, used as `background: "saved:<name>"`. A post whose background was removed answers an
  edit with an Arabic line, nothing changes.
- Digit guard: every number in a piece or caption must be one Hassan typed for this product (his messages since its photo,
  plus the current one), where ٧٥٠٠, 7500 and 7,500 are one number, as a whole number (500 is not in 7500) or one end of a
  range (1-3); a custom badge shows his own words from his current message; captions keep the phone/handle rule.
- Shop defaults (`PUT /profiles/:id/brand`): `sizeLabel` (العمر / المقاس / المقاسات) and `sizes` (e.g. `["S","M","L","XL"]`,
  shown `S/M/L/XL`) fill a size box that names none; the profile's `type` is a free text («ملابس رجالية»).
  To set them on a live shop: `POST /profiles/save` `{shop, fields: {type}, sourceText}` and the brand route (both
  without a deploy of code, but on the VPS only with Hassan's OK).

### Telegram hookup (checkpoint 3)

The post builder runs **next to** the classic design tools (`design_post`, `design_template`, untouched); a switch decides
which way a shop works.

- **The shop's switch** (`profile.postBuilder`, off unless set): `PUT /profiles/:id/post-builder` `{on}` or, from the chat,
  `POST /sessions/:chat/post-builder` `{on}` for the active shop. In Telegram: `/classic` (or «الطريقة القديمة») turns it
  off, `/builder` (or «الطريقة الجديدة») on. The two commands are routed by Reel v2 bot 1's Route node **before the agent**
  (whole message only), so they work even if the agent misbehaves; the reply is the service's Arabic line. The shop's
  brief tells the agent `Post builder: ON ...` (post_new / post_edit, the post-builder skill) or `Post builder: off ...`
  (design as before); with it off, `POST /posts` and edits answer 400 with an Arabic line.
- **`POST_BUILDER=off`** in `/opt/render-v2/.env` (then `docker compose up -d`) switches the whole builder off for every shop:
  `/pieces` and `/posts/...` answer 503 with an Arabic line, the switch can't be turned on, the briefs say off. The
  classic designs are not affected.
- **Tools in Reel v2 bot 1** (plain calls to the service, nothing paid, no approval): `post_new` (`POST /posts`), `post_edit`
  (`POST /posts/last/edits`: the service looks up the chat's newest post, also one made earlier in the same turn; an Arabic
  answer when there is none) and `save_background`. The
  shop, photo set, last post and Hassan's own words (`sourceText`) come from the session and Telegram, never from the
  model; every tool field is sent, empty when left out, and the service drops the empty ones. Skill: `post-builder`
  (Hassan's phrases -> layer and action; defaults); `instagram-caption` also covers `post_new`.
- **Delivery**: a finished post is queued in the chat's outbox as `{type: "document", path: "/posts/<id>/image?v=N",
  caption: "🏪 <shop> · <what changed> · نسخة N"}` and then its caption as a text item; a refused edit queues nothing; a
  caption edit only the text. Reel v2 bot 1 sends the queue after the agent's reply (file via sendDocument, no Telegram
  compression). `DELETE /auto-reel/photos/:set` («ابدأ من جديد») also forgets the chat's last post.
- **Defaults**: size `post`; **«ستوري» in Hassan's message makes a story** (the service forces it for a new post,
  `story` as a whole word too); «حولها ستوري» is `resize` (a new post, the old one stays). Background: his photo
  (`photo:N`, for that post only; what is printed on it is found and kept clear), else the shop's newest saved background,
  navy only when the shop has none; `saved:<name>` or a code background when asked.
- **Deploy tooling**: `node director/n8n/fill.mjs --live <export> --out <body>` makes the Reel v2 bot 1 update body from the
  build and a live export (ids, credentials, chat id and Reel v2 bot 3's id come from the export; new nodes get the right
  credential), `--restore <backup> --out <body>` the body that puts a backup back. See `../DEPLOY-POST-BUILDER.md`.

Tests: `node test/posts-mock.mjs` (real service, Chrome and the cut-out model; needs `test/fixtures/mock/jacket.jpg` and
`background.jpg`, git-ignored; covers the switch, `POST_BUILDER=off`, backgrounds, story, resize, outbox),
`test/unit/posts.test.mjs`, `test/unit/n8n-fill.test.mjs`, `node test/n8n-workflows-check.mjs` (the new routes, tools and
outbox branch).
`node test/crop-items.mjs` builds real product photos (default: a wide jacket and a long shoe from `test-inputs/`) in all
three sizes, bare and with pieces, and checks from each cut-out's own shape that nothing is cropped and how big it comes out.

## Operate (VPS, `/opt/render-v2`)

```bash
cd /opt/render-v2
docker compose ps                    # status + health
docker compose logs -f --tail 50     # service log (rotated: 10 MB x 3)
docker compose restart               # an unfinished job is re-queued on start
docker exec n8n-n8n-1 wget -qO- http://render-v2:8080/health   # reachability from n8n (no curl in that image)
```

Update: copy the new files into `/opt/render-v2`, then `docker compose build && docker compose up -d`.

Settings in `docker-compose.yml`:
- `DELIVERY_KBPS`: delivery bitrate; 0 keeps HyperFrames' CRF 16 output (~43 MB).
- `RENDER_WORKERS` / `RENDER_LOW_MEMORY`: HyperFrames capture. `auto` = low-memory mode on this 8 GB VPS.
  2 workers + `off` was 20 % faster but used 4.3 GiB, so it is not used.
- `JOB_TTL_DAYS`.
The token lives in `/opt/render-v2/.env` (`chmod 600`); `cat` it to copy it into n8n.

## Develop and test (laptop)

```bash
npm ci
npm test                                          # unit tests
RENDER_TOKEN=… node src/server.js                 # needs ffmpeg on PATH
node test/make-mock-clips.mjs                     # clean 9:16 clips + a test photo from raw-inputs (for the mocks)
```
