# Multi-shot reels: design

Written before the code (base commit `870a58a`). v2 only; nothing here touches v1, a remote, Docker or n8n.

## What the engine does today

- **One photo per video.** `video.build` loads one `Photo`; `timeline.resolve(sb, analysis, style, photo, shop)` gets that photo and its
  analysis. Every camera key is in the pixels of that one fitted 9:16 photo.
- **Shots already exist.** A run of scenes joined by camera moves is one *shot* with one `Camera`; any other transition (`cut`, `flash`,
  `push`, `zoom`, `dip`, `leak`, `arch`) starts a new shot with its own camera, and the renderer draws both while the transition runs.
  So several framings of one photo, with hard cuts, is something the renderer can already show.
- **What stops a multi-shot edit is the validator**, not the renderer:
  - blocks that frame something need an *item* from the analysis, and the blocks that are not text-free print the item's name;
  - 3-8 scenes per video, and a scene lasts at least `min_beats` of the pack (home 4 = 2.4 s, grill 3 = 1.5 s, sweets 4 = 3.3 s), so a
    40 s video has at most 8 scenes and the fastest cut is 1.5 s;
  - `max_same_block` 2, `max_camera_kinds` 3, `max_transition_kinds` 2, and `cut` is only in grill's menu;
  - the price + offer floor: a price scene (digits drop, 1.2 s to read, out) and a ribbon on scene 2+ put the shortest valid video at
    11.5-15 s depending on the pack.
- **Sound follows the picture.** `sound_events` and the pack's band (`sound/arrange.plan`) are derived from the timeline: cuts, camera moves,
  punch-ins and the drop scene. Cuts land on the beat because scenes are given in beats.

## What changes: storyboard version 3, the cut-based menu

Everything is gated on `"version": 3`. Versions 1 and 2 take the same code path as before; the only edits that a v1/v2 run goes through are
one-line seams that return the same value (see "Untouched").

1. **Source abstraction** (`storyboard/source.py`). A scene's source is `{src, crop window}`.
   `src` is an id declared in the storyboard's `"sources": ["main", "b", ...]`; the job supplies `{id: {photo, analysis}}` (`main` is the
   job's own photo). A source has a `kind` (`photo` today) and `image_at(t)`; the renderer draws `cam.photo.image_at(t)`, which a photo
   answers with its one image. A `video` kind is refused with a clear message now; adding it later means a class with the same few members
   (`size`, `base`, `to_fitted`, `image_at`) and an entry in `SOURCE_KINDS`.
2. **Crop windows.** A shot says `"crop": [x0, y0, x1, y1]` in the source's photo pixels (the analysis' pixels, like every other field),
   or `"focus"` + `"zoom"`. The camera frames the tightest 9:16 view that contains the rectangle: `zoom = photo_width / max(crop_w, crop_h * 9/16)`.
   A crop whose zoom is above the photo's `max_upscale / base` is **refused with its numbers** (the director drops such a crop and says so).
3. **New block `shot`** (text-free). `beats`, `src`, `crop` | `focus`+`zoom`, `move` (`hold` | `push` | `pull`, slow, steady), `in` (the
   transition into it; **default `cut`**, `move` = the camera glides there and needs the same source), `punch` (1-2 hard zoom steps on the
   beat, the pack's punch-in flash and sound; packs without a punch block refuse it). `hook` and `price` take the same framing keys, so the
   first shot and the price shot have their own crop. v3 has no callouts, spotlight, split or list (they print an item's name).
4. **Multi-photo + grade** (`storyboard/grade.py`). Several photos in one video are matched to one look *set by the pack*
   (`multishot.grade.<pack>`: target luma, warmth, saturation, vignette): exposure by a gamma curve, warmth and saturation by a clamped
   fraction of the distance to the target, and the same vignette drawn on screen over every shot. Measured on the middle of each photo, so
   the mirrored bands do not count. `"grade": "pack"` (default when there are 2+ sources) or `"off"`.
5. **Loosened rules, only for v3, in `styles/food.json` -> `multishot`** (the pack files are not edited; per-pack numbers live under
   `multishot.packs.<pack>`):
   - scenes 3-24 instead of 3-8; a `shot` lasts 0.4-8 s;
   - minimum shot: grill 1 beat (0.5 s), home 2 beats (1.2 s), sweets 2 beats (1.67 s); maximum 6 / 8 / 8 beats;
   - `cut` is allowed in every pack (the one hard-cut primitive; the pack's other transitions stay as they are); still at most 2 transition
     kinds and 3 camera kinds per video;
   - `shot` is not counted by `max_same_block`; instead no two shots in a row may share a framing, and one framing is used at most twice
     (a "jump cut" rule: two near-identical framings back to back look like a glitch);
   - the price + offer floor goes away as far as the scenes allow: the price scene and the ribbon still need their own seconds (the digits'
     drop and 1.2 s to read), but they no longer force 2-3 s closeups around them.
6. **Pacing** is the director's: `director.multi.shots.<pack>` gives, in beats, the shot length of the *intro* (the shot right after the hook),
   the *main* part and the *drop* (from the build bar on). The drop is set explicitly (`"drop": <scene>`), the planner makes the shots from
   there on the shortest, and the first shot is the hook (>= 2.4 s, the engine's own hook minimum; the director gives it the strongest crop).
7. **Director** (`studio/director/multi.py`, `--style single|multi|auto`): frames per photo (`full`, `mid`, `tight`, `detail_1..4`) from the vision
   report's focal point and box, each as a crop window; text zones (hook, price, ribbon) push the subject out of the text area, and a frame
   that cannot clear it is not used for that shot (or warned about); the planner picks shot count, order, source and beats from the length,
   the pack and the photos; the LLM may pick order and numbers from that menu only; the baseline needs no API call. Cache, refusals, text
   rule and fallback are the existing ones.

## Untouched (and how that is checked)

- Packs (`styles/food/*.json`), music, effects, text styles, the blocks of versions 1 and 2, the end card.
- `resolve`'s v1/v2 behaviour. Guards: `tests/snapshots/v2-timelines.json` (a hash of the resolved timeline, or of the refusal, of every
  example storyboard in every pack, recorded from `870a58a` before the change), pixel hashes of 48 frames of six example storyboards on the
  reference dish (recorded before, compared after), the reference reproduction (`compare_reference.py`), and the existing suite.
- The seams a v1/v2 run goes through: `Photo(..., grade=None)`, `Renderer(..., sources=None)`, `draw_photo` calling `image_at`, the end-card
  blur read from the last shot's photo (the same photo), `resolve(..., sources=None)`. Each returns what it returned before.

## As built: the shortest valid video

Measured by `tests/test_multishot.py` (the director's own baseline, the same texts, engine-validated), in seconds:

| | single-photo (v2) | multi-shot (v3) |
|---|---|---|
| grill, no price/offer | 8.5 | 8.0 |
| grill, price + offer | 11.5 | 11.0 |
| home, no price/offer | 9.85 | 8.65 |
| home, price + offer | 13.45 | 12.25 |
| sweets, no price/offer | 11.67 | 10.0 |
| sweets, price + offer | 15.0 | 13.33 |

The floor with a price and an offer falls by 0.5-1.7 s, not more: what is left is the hook (2.4 s at least, longer to read a headline),
the price scene (the badge, the digits dropping, 1.2 s to read) and the end card (4.5 s at least), none of which the new scene types
touch. 8 s (the engine's total minimum) is reachable only without a price and an offer in grill.

## The LLM's plan: the rules in its prompt and a repair in code

The first live Groq multi-shot plan failed validation twice ("the camera moves the same way twice in a row"). Two additions, both in the
director, neither touching the text rule or the engine:

- the prompt's facts now carry the combined mix rules (the camera path, jump cuts, the calm around a punch-in, the room a transition needs)
  and each view's coarse position (`where`), so the model can vary the camera's direction; `MULTI_PROMPT_VERSION` 2.
- `director/repair.py` repairs the raw plan (view names, beats, moves, transitions, the ribbon / punch / drop places; never text or
  coordinates) before it is validated: its own numbers are brought inside the pack's and the owner's texts' ranges and added up to the
  length (surplus shots dropped, a plan too short for the length left alone), and what the engine's validator still refuses is repaired
  by the smallest change, scored by the validator itself by stage (the plan's rules, the engine's first checks, the mix rules, because the
  engine reports the mix rules only when its first checks pass). The same raw plan always gives the same repair, so a cached plan replays
  the same way; `repairs` in the result says what changed. A plan that cannot be repaired is sent back once, then the baseline is used.

## Camera paths: every shot moves (as built 2026-11-05)

A live order (one dish, three pictures) came out as hard cuts between spots, while the same pictures cut by hand moved: push-ins, pans, pull-backs.
Measured on that order's job (`20261105-170853-139082`), the movement was lost in five places, each fixed:

1. The text plan (Groq) failed the engine's check twice (`hook leaves the safe zone at 0.5 s ...`), so the **deterministic baseline** was used, which made
   every fast shot a `hold` and every other a 7 % push or pull: no pan, no glide, no own path. Now the baseline never holds (only the punch-in's shot does).
2. A version-3 shot could only be a fixed crop plus `move`. A shot (and a hook) may now carry its own `camera`: a keyframe list `{at, focus, zoom, ease}`
   (`ease` is `io`, the default, or `lin`; a shot with a `camera` takes no `crop`, `focus`, `zoom`, `move` or `punch`). Versions 1, 2, 4 and the reference are untouched.
3. The vision step's boxes were wrong on tall pictures: asked for fractions of a 9:16 photo, the model divided x by the picture's **height** (a plate that fills 9 to
   97 % of the width came back as 5 to 55 %), so every crop was anchored left. The photo now goes to the model centred on a square grey canvas and the answer is
   mapped back (`vision_step.prepare_canvas`, `unsquare`; `PROMPT_VERSION` 2).
4. The photo's zoom ceiling (1.45 on a 1080-wide picture) removed the tight and detail views, leaving too few distinct framings to cut between. A camera
   path does not need distinct crops: it travels between a wide and a close zoom on a spot.
5. Nothing asked the model to look at the picture as a camera operator would. `studio/camera_step.py` is one Groq vision call that returns the **spots** worth a
   look (fractions of the photo: the hero piece, the rice, the rim) and an ordered list of **moves** (`push_in`, `pull_back`, `pan_left`, `pan_right`, `rise`,
   `fall`, each on a spot); asked again once if invalid, cached by the picture's SHA-256 (`data/vision-cache/camera-*.json`).

`director/camera.py` turns the hints into paths: both ends of a path go through `frames.cleared` (inside the photo, the dish out of the hook's, the ribbon's text
zones), the zoom stays under the photo's ceiling, a path must really travel (`min_travel` of the width for a pan, `min_zoom_change` for a push or pull) or the
shot keeps its classic crop and a push or pull. A shot never repeats the kind before it, a pan or a rise turns the other way when it repeats, and three shots in a
row on one photo never go the same way (the engine's rule, replicated so the LLM's plan is not refused for it). Without the model (`use_llm: false`, a caller
with its own transport, no key, or a failure for that photo, said in a warning) the hints are the geometry's own: the focal point and the dish's box points with the
moves in `director.multi.camera.cycle`, so the **fallback moves too**. If the engine refused every camera plan, the classic plan (push and pull, never hold)
is used and the warning `director_warn_camera_classic` says why. Price scenes and the punch-in keep their own camera; the cut-out look keeps its own (`cutout_look.py`).
`director.multi.camera.enabled: false` switches all of it off.

## The playbook, the AI's own text and the ingredient callouts (as built 2026-11-06)

The video moved but nothing happened beyond the dish and the camera, and the shop owner was asked for words and approved them. Now the director decides what the video needs, from a
playbook, and the owner only judges the finished video.

- **The playbook** is `storyboard/styles/food/playbook.md`, plain language, edited without code (`studio/director/playbook.py`). It is read on every plan: the camera step, the text
  writer and the plan prompt each carry its whole text, and its version (a hash of the file) is in their cache keys, so an edit changes the next video and never replays an old one. Its
  sentences are the AI's brief (structure, pacing, camera by kind of shot, effects and when, text rules, variety, what never to do). Its `## Numbers` lines (`- name: value`) are read by
  the code: `detail_shots`, `callouts_per_video`, `callout_max_words`, `callout_min_shot_beats`, `headline_max_words`, `tagline`, `hook_styles`, `moves_hook`/`moves_hero`/`moves_detail`/
  `moves_quick`, `punch_in`, `drop_transition`, `variety`; and the list under "Words never used" is the claim words refused in AI text. A missing file or number falls back to
  `director.multi.playbook` in the config.
  **Pacing (playbook version 2, 2026-11-06: fewer cuts, longer shots).** Three numbers set it: `shots_total` (4: the opening shot, two detail shots and the end card; a price scene comes on top;
  a range such as `4-5` lets the AI use more), `shot_min_s` (4: no opening or detail shot under 4 s; the end card and the price scene are not held to it) and `hero_in_hook` (yes: the hook is
  the hero shot, so the first shot after it is a detail shot and may carry a callout). `playbook.shape_of` turns them into `director.multi.shape`; with it there is no fast part (no punch-in, no
  transition into it: the playbook's `punch_in` and `drop_transition` are no, and the repair removes any the AI asks for), every part of the video may use any length from the shortest shot to the
  pack's longest (`multi.engine_shot_range`, `section_range` and `plan.hook_range` read `info["min_shot_s"]`, which `core._make_multi` sets), the baseline plans the playbook's number of shots
  and prefers the fewest, a plan with more shots is cut down by the repair (and refused by `check_plan`), a plan with fewer or a total shorter than asked is **not** refused once nothing can
  lengthen within the pack's longest shot, the preferred end card and a price scene two beats over its shortest (no card is stretched to fill the time), and no length warning is sent for a
  video shorter than asked. Home: 0.6 s a beat, shots of 7-8 beats (4.2-4.8 s), the hook 7 (4.45 s), about 18.85 s in all; sweets 5-8 beats of 0.83 s. The grill pack's longest shot is 6 beats of
  0.5 s (3 s, `multishot.packs.grill.max_beats` in `styles/food.json`): its shots stay at that limit. A playbook without these three numbers plans the older, quicker way (the config's defaults
  are 0, 0, no); the tests plan with such a copy (`tests/pacing.py`, `conftest.py`) except the classes that test the shipped file.
- **The AI writes the on-screen text** (`director/writer.py`, Groq `openai/gpt-oss-120b`, the same client as the plan): the dish name, the headline, one tagline and the button text the
  shop did not write, in the shop's language (`choices.language`, default ar), then a label for the first spots of every photo (from the camera step's `what`). Each text is checked in code
  before it can reach a screen: one line, the language's letters only (Arabic: no Latin letters, no digit, nothing a font cannot draw), inside the pack's word and character limits, none of the
  claim words unless the shop wrote that very word; a failure is asked again once with the reasons, then the shop's name and the config's button text are used, and a failed label is dropped.
  The model is never shown a price, offer, phone, address, delivery or hours (only that a price or offer exists): those stay the shop's exact strings (`text.py`). Texts the shop wrote itself are
  never replaced. A caller that passes its own `transport` (the tests) gets no AI text, as with the camera step; `use_llm: false` keeps the old rule (headline and button text required).
- **Callouts, storyboard version 7** (`storyboard/timeline.py`): `{"version": 7, "of": 3 | 5 | 6, ...}` is that version whose `shot` scenes may carry `callouts: [{pt: [x, y] in the shot
  photo's pixels, label, at, until, offset?}]`. The engine's existing label drawing is used (dot, pulsing ring, leader line, pill popping in; bars in the packs that have them), projected through
  the shot's own camera every frame. The director puts one on the shots the playbook calls detail shots (`camera.Planner.details`): shots of `callout_min_shot_beats` or more, never the hero
  shot (none when `hero_in_hook` is yes: the hook is the hero shot), the punch-in or the ribbon's, the spot the camera path is about, popping in on the shot's first beat, and only where the dot stays inside `callouts.keep_inside` all through it so the pill
  finds a place clear of the other texts; the watermark goes on another shot. The structure gives the main part that many long shots (`detail_floor`). If the engine still refuses every plan
  with labels, the plan is made without them, then (as before) with the classic moves, and a warning says so.
- **Why the AI's plan used to be refused.** The model chose hook style `pop` for three words; the engine's probe says that hook leaves the safe zone at 0.5, 0.6, 1.3 and 1.4 s, and the
  baseline only passed because it began with `kinetic`. The director now tries each hook style once with the engine's own check before the model sees the list, and offers only those that pass;
  the AI's plan (`source: llm`) is used.
- **Variety.** `choices.variety` (how many videos the shop has had: RS Production counts them) rotates the hook styles, the first move of each photo and the spots, so a shop's videos differ.

## Limits that stay

- Total 8-40 s.
- A photo must be >= 745 px wide (the zoom rule). One brand style per shop. Text only from the owner's copy.
- Video clips as a source: designed for (see 1), **not built**.
