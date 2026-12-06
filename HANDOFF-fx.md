# Handoff: storyboard v8 (effects) and playbook version 3

State on 2026-11-11, written when the work was verified and committed. Version 8 is opt-in: a storyboard without `fx` is read exactly like version 7
(the reference reproduction is bit-identical, the snapshots pass). The pacing work (playbook version 2, 4 shots, 4 s minimum) was already committed in `468359c`.

## Done and tested

Suites at the commit: Python 539 passed (full, parallel, plus the reference reproduction: 15 stills identical, PSNR inf, audio identical), Node 131 passed / 1 skipped
(needs `STORYBOARD_PYTHON`), `n8n-workflows-check` 13 of 13, n8n tests 67 passed.

- `storyboard/fx.py` + `styles/food/fx.json`: the flow camera (a move that changes into another with no stop), the event rule (on a beat, never two at once, never cut off),
  the warm food grade and vignette (tone only, the dish keeps its hue), the cut-out matte, backdrops (motion, blur, photo), background change (crossfade, wipe),
  light sweep, focus shift, grade shift, ingredient names beside the dish, the `phrase` hook. `tests/test_fx.py` (51 tests).
- Storyboard version 8 in `timeline.py` / `scene.py` / `photo.py` / `source.py`: `{"version": 8, "of": 3|5|6}`; `fx` is refused in version 7, unknown fields are refused in 8,
  an event that breaks the rule is dropped and the video stays valid; a photo with no matte keeps its own background.
- `studio/director/fx.py`: dresses an accepted plan with events about every `event_every_s` (1.5 s) on the beats, camera chain, backdrops; the engine's own check decides,
  and the director backs off from level 3 to 0 (warnings `director_warn_fx_*`) so a plan is never refused for its effects. Wired into `core.py` / `engine.py`.
- Playbook version 3 (`playbook.md` text and `## Numbers`: effects, event_every_s, grade, vignette, backdrops, bg_change, ingredient_texts, light_sweep, camera_chain,
  focus_shift, grade_shift, `hook_styles: phrase, calligraphy`); `phrase` is in the catalogue for the three packs. `config.json` keeps `effects: false` as the legacy default.
- `tests/test_catalogue.py`: the expected hook set of the grill pack now includes `phrase` (the only failure of the first full run: a stale expectation, not a regression).

## Proof render (2026-11-11, live, no fal)

Job `20261111-050346-da9b91` on the restarted service (new code), the last order's three 1088-wide images (shop «مطعم الواحة», pack `home`, variety 1, language `ar`):
`plan.source: llm`, `fallback_reason: None`, `fx` used at level 3 with nothing dropped and no reasons. 18.85 s, 1080x1920, 28.4 MB, rendered in 9.5 min (1 min plan).
Events per shot (engine, seconds from the shot's start): hook 4.45 s = headline 0.25, tagline 1.55, background fades to a moving one 2.65; shot 1 (4.8 s) = callout 1.8, camera
changes move 3.0; shot 2 (4.8 s) = callout 1.8, light sweep 3.0; end card 4.8 s = none. Backdrops: hook blurred, shot 1 the photo's own, shot 2 drawn and moving (`ember_haze`).
Sent to Hassan's Telegram as the only video (message 57).

## Built but untested

- The service API (`studio/service/api.py`): `choices.fx` (true, false, "auto") and the `backdrops` list (at most 3 paths inside the media folder), and `fx` in the render
  summary. No test in `test_service.py` covers them (only `director.direct(fx=, backdrops=)` is tested, through `test_fx.py`).
- More than one live plan: the real LLM under playbook version 3 was checked once (the proof render below), and only on one dish (three views, pack `home`, no price or offer).
  Not seen live: a photo with no clean cut-out, an engine refusal that makes the director back off, `grill` or `sweets`, a price or offer, `ingredient_texts`, `focus_shift`, `grade_shift`.
- `render_storyboard.py` reading `matte` from a sources file (used by the director's own jobs; no test reads it from a file).

## Not started

- Docs: nothing in `docs/system-overview.md`, `docs/api.md` (`choices.fx`, `backdrops`), `docs/multishot-design.md` or `render-service/README.md` describes version 8.
- n8n: no RS workflow sends `choices.fx` or `backdrops` (it relies on the playbook's `effects: yes`); no scenes of the order are passed as backdrops.
- Sound for the events (a sweep or a background change has no sfx; `fx.py` has no sound code).
- Version 8 with an opening clip (`of: 6`) is accepted by the loader but has no test of its own.

## 3D build (2026-11-11)

Two opt-in 3D camera moves, from `spikes/3d-camera`: **layers (A1)** and **turn (B)**. A2 not built. Code: `storyboard/depth.py` (new), `fx.py` (drawing), `timeline.py` (the events and their gate), `styles/food/fx.json` (`depth`), `studio/director/fx.py` (placing), `playbook.md` (version 4, "3D camera moves" and four numbers: `table_layers`, `turntable`, `turn_degrees`, `max_depth_moves`).

### Done and tested
- Suites after the build: reference reproduction passed (bit-identical, run before the last rename, which touched no render code); Node 131 passed / 1 skipped; workflow check 13 of 13; n8n tests 67. `tests/test_depth.py` (new, all passing): geometry and gate, the engine's checks and drops with reasons, rendered frames, the director's placing. The full Python suite after the rename of two digit-bearing names (the playbook parser had silently ignored `layers_3d`, and a message key with a digit failed its check): **582 passed, 0 failed** (2026-11-11, 19 min).
- Proof render (live, no fal, job `20261111-174908-61eb89`, the last order's three images, pack `home`, variety 1, language `ar`, service restarted on the new code after a check for leftover processes): `plan.source: llm`, `fallback_reason: None`, effects used at level 3, nothing dropped, no 3D warning, playbook `7f8376d6ac`. 18.85 s, 1080x1920, 26.7 MB, sent to Hassan's Telegram as the only video (message 58). Events per shot (seconds from the shot's start): **hook (4.45 s) = headline 0.25, tagline 1.55, A1 layers 2.65; shot 1 (4.8 s) = callout 1.8, camera changes move 3.0 (no 3D: its photo is not top-down, and the hook just had layers); shot 2 (4.8 s) = B turn at 0.6 (34 degrees, direction -1, ends 3.6), grade shift 3.6; end card = none.** Backdrop of every shot: the photo's own.
- The dish edge in three sample frames (hook 4.2 s with the layers going, shot 2 at 11.0 s mid-turn and 13.6 s after it, looked at 1:1 on the plate's rim at two places each): the rim is whole and continuous, no fringe, no halo or pale ring where the dish meets the table, no fill showing, nothing in the food bent, stretched or torn. Not watched as video.
- Render time against the v8 proof (same images and spec): the whole job took **8 min 27 s against 9 min 29 s** (plan about 1 min 16 s against 1 min, render step about 7 min 03 s against 8 min 22 s), so no added time was measured, about 1 min less. One run each on a laptop with other work on it, so the difference is inside the noise; the per-frame measure (a 3D frame about 12 % cheaper than the v8 cut-out frame) says the same. The depth cache (`data/service/depth-cache`) took 3.7 MB for the five pictures this plan loaded and was written in the director's step, before the render.
- Layers: the dish is drawn exactly as a plain shot draws it (pixel-identical, so callouts need nothing new); the table is the photo with the dish's hole filled, following the camera 0.35 of the way behind. Mask-only, no depth model (the spike's A1 never read the depth). Gate: plain table (texture) and no pale ring in the fill (checked wedge by wedge); on the spike's four photos the three marble tables measure texture 1.6-2.3 and a worst-wedge gap under 5, the steel tray 4.8 and 12, limits 3.3 / 7 / 8. A failing shot keeps its plain move; the engine logs why (`tl["fx"]["dropped"]`, and a warning in the plan).
- Turn: only a nearly round plate (aspect at least 0.95; measured 0.99 top-down, 0.96 and 0.93 on two slightly angled views), at most 40 degrees (34 default), ellipse-corrected so the rim stays on its ellipse, a soft shadow under the plate. It uses the photo itself as the table (the dish stays inside its silhouette, so no fill is needed and any table works). A turning dish carries no callout or ingredient name.
- Director: a 3D move goes early in the shot on a beat, never the same move twice in a row, at most `max_depth_moves` (2) a video, backdrop forced to the photo's own; it counts as an event in the 1.5 s rule.
- Render time: no pre-rendered clips. The layers are drawn live by the engine and a 3D frame measured 1.23 s against 1.39 s for the v8 cut-out frame it replaces (about 12 % cheaper: the dish and shadow are cut to the plate's box; a full-frame draw is most of a frame). The one-time cost is 0.3-0.6 s a photo (ellipse, fill, gate), kept in memory by content and in `data/service/depth-cache` (set by `studio/service/run.py`, so the render's separate process reads what the director made).
- Grill 4 s minimum: it did NOT hold (grill beat 0.5 s, longest shot 6 beats = 3 s). `food.json` multishot.packs.grill.max_beats is now 8 (4 s); catalogue `shot_beats` grill for multi_shot and menu_reel is [1, 8] to match; the test that pinned grill at 3 s now expects (8, 8).

### Built but untested
- Seen live once only: one dish, three views, pack `home`, no price or offer. Not seen live: `grill` or `sweets`, a photo that fails the gate (the steel-tray photo is covered by the unit tests and the spike's masks, not by a real order), a layers move on a shot with a callout, an order of two photos.
- Stills and sample frames were checked by eye; how the motion feels in video (the table's lag, the speed of the turn) was not watched by anyone: that is Hassan's eye on message 58.
- The plate's silhouette is the spike's ellipse plus 12 px, which trims the outer rim by up to about 5 px (the diff against a plain frame shows a thin ring there). `plate.pad` in fx.json is the knob. The fill is the engine's push-pull with smoothing, not OpenCV's Telea (OpenCV is not in the engine's venv).

### Not started
- Docs for the 3D moves (`docs/`, `render-service/README.md`); callouts that follow a turning dish; layers on a busy table or a steel tray (refused by design); sound for the 3D events; checking the depth cache's size over time (it is never cleaned).
- Next: Hassan's verdict on message 58 (does the table's lag read as depth, is the turn slow enough); if the lag is too faint, `depth.layers.lag` (0.35) and where the event starts are the knobs.
