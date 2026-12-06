# 3D camera spike: depth parallax and a turntable on food photos

Spike only. No engine file was touched (the engine's `studio.cutout` is imported read-only by `step1_masks.py`, its Arabic text drawing by `step4a_labels.py`);
the reference reproduction is unaffected. Nothing here is built into the engine, nothing is deployed, no fal call was made, no paid step.
Date: 2026-11-06. Inputs: the last order (job `20261105-221939-b684fc`): the Qwen scene, the side and the top-down angle (all 1080x1920), plus Hassan's own shop photo (712x1280, a Telegram
upload, used as a stress case). The video Hassan got (Telegram message 52) is `out/compare.mp4` (git-ignored, 24 s, 8 clips x 3 s, Arabic labels, 6.6 MB).

**Hardware: everything ran on the CPU** (this laptop, 8 logical cores, no GPU; onnxruntime `CPUExecutionProvider`, OpenCV on the CPU). Not measured on the VPS.

## What was built

| Step | File | Venv | What |
|---|---|---|---|
| 1 | `step1_masks.py` | engine | the engine's own cut-out (ISNet general-use) per photo, full-frame mask |
| 2 / 2b | `step2_depth.py`, `step2b_depth_raw.py` | `~/.venvs/depth-spike` | Depth Anything V2 Small (ONNX), timed; guided-filter and plain-bicubic upsampling |
| 3 | `render.py`, `step3_try.py` | spike | the four renderers (today, A1, A2, B), stills |
| 4 | `step4a_labels.py`, `step4_compare.py` | engine / spike | Arabic labels, the one comparison video, clip timings |
| 5 / 6 | `step5_measure.py`, `step6_stretch.py` | spike | mask-rim gap, depth step, per-frame times, A2 stretch numbers |

The spike venv (`~\.venvs\depth-spike`: numpy, pillow, opencv-python-headless, scipy, onnxruntime; the two VC++ DLLs copied beside onnxruntime as in `cutout-look-setup`) and the model
(`~/.cache/depth-spike/model.onnx`, 99 MB, sha256 `afb6a5c2...`) live outside the repo. Run order: `step1` (engine python) then `step2`, `step2b`, `step4a` (engine python), `step4`, `step5`, `step6`.

## Models and licences

| Model | Used for | Licence | Used? |
|---|---|---|---|
| Depth Anything V2 **Small** (ONNX build `onnx-community/depth-anything-v2-small`, `onnx/model.onnx`) | depth | **Apache-2.0** (model card of this repo and of `depth-anything/Depth-Anything-V2-Small`, checked on Hugging Face on 2026-11-06) | yes |
| Depth Anything V2 Base / Large / Giant | | non-commercial (as Hassan said) | **no, never downloaded** |
| ISNet general-use (the engine's existing cut-out model) | dish mask | already in the engine; not re-checked in this spike | yes, through the engine |

The ONNX file is a community conversion of the Apache-2.0 weights; the card says Apache-2.0. This is a licence reading, not legal advice (the training-data terms of the weights were not looked into).

## What the four approaches do

* **today**: the engine's kind of move, a 2D crop (zoom + focus) of the flat photo. Push-in = the engine's own scene-0 path numbers (zoom 1 -> 1.234, focus y 960 -> 813.5, linear, cut at 3 s);
  glide = a 2D pan of +-75 px at zoom 1.18 (the most that zoom allows without leaving the photo). It is drawn here by a plain crop, not by the engine's renderer.
* **A1 layers**: the dish (plate + food) is one RGBA layer, the table a second layer with the dish cut out and the hole filled by a cheap inpaint (`cv2.inpaint` Telea at 1/4 size, 0.25 s).
  Both layers get the same 2D camera as "today", plus a small extra motion that depends on depth: push = the table grows 8 % slower than the dish (35 % of the zoom); glide = the table slides +-36 px
  against the dish. The dish carries a small contact shadow with it. The depth only fixes the order and how much each layer moves.
* **A2 per-pixel displacement**: the same two layers, but each layer is displaced pixel by pixel from the depth: the dish layer gets 30 % of the chicken/rice relief, the table a compressed
  (15 %) copy of its depth ramp. The cut-out mask cleans the depth at the dish edge: only the solid core of the dish counts, the edge takes its depth from it (so the rim cannot wobble).
* **B turntable**: the dish layer turns 36 degrees in the table plane (smoothstep, 3 s), ellipse-corrected so the tilted view of the round plate turns like a plate would, over a table plate that does not
  turn, with a soft static shadow under the plate. Same slow push-in as "today" for the top photo.

## Results

CPU, 1080x1920, 30 fps. "Seconds per image" = depth (once per photo) + mask (once per photo, the engine's cut-out model) + the spike's own prep (ellipse, inpaint, depth fields, layers).
"Added render time" = the frame generation of the clip, measured as the mean of 30 frames per photo (`out/measure.json`), times 600 frames for a 20 s video if *every* frame used the move; the
spike's "today" crop costs 2-3 s for the same 600 frames, so almost all of it is added. Encoding not counted (the engine encodes anyway).

| Approach | Model | Licence | Seconds per image (one-time) | Added render time, 20 s video (600 frames) | Edge quality | Verdict |
|---|---|---|---|---|---|---|
| today (2D crop) | none | n/a | 0 | about 2-3 s (3.5-4 ms/frame) | the photo as is | the baseline |
| **A1** layers | DA-V2-Small + engine cut-out | Apache-2.0 | depth 2.4-2.6 + mask 1.7-2.9 + prep 0.9-1.4 = **about 5-7** | **48-57 s** (79-95 ms/frame); a 9 s share of three hero shots: 22-26 s | dish edge clean (rigid layer); the table strip it uncovers is smooth (cheap inpaint): fine on plain marble, a pale ghost ring on a busy steel tray | **go**, plain-background scenes only |
| **A2** per-pixel | same | Apache-2.0 | same as A1 | **84-104 s** (139-173 ms/frame), about 1.9x A1 | dish edge clean (two layers, mask-cleaned depth); inside the dish the chicken/rice boundary shears: see below | **drop** |
| **B** turntable | engine cut-out only, no depth (the depth is not used) | n/a | mask 1.8 + prep 1 = about 3 | **47-53 s** (79-88 ms/frame) | rim and shadow clean, no tearing; highlights turn with the dish | **go**, top-down hero shot, rotation kept small |
| depth at 770 px instead of 518 px | DA-V2-Small | Apache-2.0 | 8.9-9.0 instead of 2.4-2.6 | n/a | not compared for quality | drop (3.6x slower, no reason to expect it matters for a depth that only orders two layers) |

Depth per image on its own: 2.42 s (scene), 2.57 s (side, top, shop), median of 3 runs after a warm-up, model load 0.37 s once. The cut-out model is 1.7-2.9 s per photo, its refine step another 2 s
that the spike does not need (it uses the mask's smallest enclosing ellipse instead).

For scale: the engine's own render of a 24 s video takes about 4-5 minutes on this laptop, so A1 on a 9 s share adds roughly 10 % and on all 20 s about 20 %. VPS (4 vCPU shared with n8n,
no GPU) not measured; expect at least 2x slower.

## Where it breaks (what I saw, and how it was seen)

The `findings/*.jpg` images named below are not included in this repository (they were made from real dish photos).

I cannot play video here. Everything below comes from stills at t=0, 0.5, 1 of every combination, 1:1 and 2x crops at the dish edge and at the worst-stretch spot, and from numbers
(`out/stretch.json`, `out/measure.json`). How the motion *feels* is the one thing not checked: that is what Hassan's eye on the video is for.

1. **The cut-out mask stops inside the plate's metal rim** (the big finding). A silver rim on a white table: the mask's edge is a median 16-18 px (up to 26-40 px on the sides) inside the plate's
   outer edge on all four photos. Used as is, half the rim stays in the background plate and does not move with the dish, and the cheap inpaint then fills the hole with a grey metal disc
   (`findings/scene-plate-before.jpg` is the first try). Fix used: the mask's smallest enclosing ellipse (Khachiyan, 0.05 s) grown by 12 px is the dish's silhouette
   (`findings/edge-check.jpg`: red = mask edge, blue = its soft border, drawn over the rim). The engine's cut-out look would need the same step before any layered move.
2. **Depth gives the order but not the step at the edge.** DA-V2-Small puts chicken nearer than rice nearer than the rim and the table as a smooth ramp, but the step "plate above table" at the dish's
   edge is small and not trustworthy (+0.005 to +0.094 on a 0..1 scale, per photo, +0.005 on the shop photo). The mask decides which layer is on top; the depth only sets how far each moves, with one
   fixed nominal step. The numbers are artistic constants, not physical distances (the model's depth is relative, rescaled per photo).
3. **Cheap inpaint is visible on busy backgrounds.** On the Qwen marble the uncovered strip next to the rim is a smooth blur of the table (width up to 85 px on screen at the end of the glide, 43-46 px at
   the end of the push; the marble veins are missing in it): acceptable. On the shop photo (a steel tray full of reflections) it is a pale ring around the plate (`findings/sheet-shop.jpg`).
   The shop photo is also 712 px wide, upscaled 1.5x, so it is soft anyway.
4. **A2: the food is not distorted at the edge, but it shears inside.** At the settings in the video the displacement field's local stretch (worst case over the glide and push, inside the dish)
   has a median of 5.5-7.7 %; 22-38 % of the dish's pixels pass 10 % and 4-11 % pass 25 % at the ends of the move; the chicken slides up to 13-21 px (p99) against the rice. Smoother depth
   (sigma 15) lowers the worst values (p99 from 41-75 % to 24-43 %) but not the share over 10 % (16-30 %), because that is the relief itself, not noise. At the spot of worst stretch
   (`findings/worst-scene.jpg`, 2x, A1 left and A2 right at the end of the glide) nothing tears and the pea stays round, but the rice strands beside the wing are visibly pushed sideways.
   That is a "wobbling dish" risk in motion, for a gain that A1 mostly shows already.
5. **B: baked lighting turns with the dish.** The chicken's sheen and the rim's glare rotate with the cut-out; on a real turntable the light would stay. At 36 degrees it did not look wrong in the
   stills; beyond about 40-45 degrees the chicken's height (it is drawn flat) and the lighting would give it away. Not tested beyond 36 degrees. The ellipse correction keeps the tilted plate's shape
   (no wobbling rim, `findings/B-rim-crops.jpg`).
6. **Steam, sauce:** none of these photos has steam or a visible sauce, so not tested. Steam baked into a photo would move with whatever layer it lands in (the dish layer if inside the ellipse) and
   its depth is meaningless; I would not promise anything for it. Garnish (peas, fried onions, potato): crisp and not stretched in A1 and B; in A2 see point 4. Shiny surfaces: the silver rim
   keeps its look in A1/B; in A2 its depth is unreliable but the mask-cleaned depth stops it from wobbling.
7. **A "paper cut-out" look** (the dish as one flat card) is the likely complaint about A1: nothing in the stills tells; the video will.

## Recommendation (provisional until Hassan has watched the video)

**Put into the engine, as pre-rendered clips (no change to the reference renderer):**
1. A shared "plate silhouette" step (smallest ellipse around the cut-out mask + 12 px) and the clean table plate (inpaint). 0.3 s, no model.
2. **B turntable** for the top-down hero shot: rigid, cheapest to get right, the most visibly "3D" thing in the set, no depth model needed at all. Keep the turn under about 40 degrees.
3. **A1 layers** for the Qwen scene and the side angle, behind a gate: use it only when the table around the dish is plain (the gate can measure the texture of the ring around the plate; the shop
   photo and any steel tray fail it) and fall back to today's 2D move otherwise. Depth Anything V2 Small is needed only for this one, only to rank the two layers' amounts; a fixed amount per layer
   would give nearly the same picture, so **the depth model could be dropped too** and A1 run on the mask alone (this is the cheaper first version: no download, no 2.5 s per photo).

**Drop:** A2 per-pixel displacement (about 2x A1's cost, shears the food, little to show over A1), depth at 770 px, the guided-filter depth upsampling (it only made the depth follow the food's texture).

The engine already takes a video clip as the opening shot (storyboard version 6, `clip.py`), so the clean way in is to render these moves like a clip and feed it as a clip: nothing in the
storyboard renderer changes and the reference stays bit-identical. Two things to settle at that point: callouts (storyboard version 7) are anchored to photo positions, so they must be left off these
shots or follow the dish layer; and the cost, about 22-26 s per 9 s of A1/B on this laptop, has to be measured on the VPS.

Not done, deliberately: nothing built into the engine, nothing deployed, no second video.
