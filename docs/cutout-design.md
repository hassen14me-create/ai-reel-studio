# The cut-out look: design

v2 only; nothing here touches v1, a remote, Docker or n8n. Written after the spike (below) and kept in step with the code.

## Why

The owner's first real video (his own photos, the multi-shot look) read as "a photo with zooms": the dish stayed in its photo's background
(a table, a glass door, a phone's camera bar), the camera only pushed and pulled, the cuts did not feel edited and the first two seconds did
not grab. The cut-out look takes the dish out of its photo and stands it on a background drawn by code (different from video to video),
moves the layers at different speeds, cuts between different backgrounds and sizes, and opens with the dish punching in on the first beat.

What was weak in his video: photos wider than 9:16 were stretched by mirroring the plain bands above and
below the dish (a visible seam, streaked wood); a phone photo with a camera-app bar and a cluttered floor was used as it came; the same
photo at two near zooms looked like one shot; the hook's words sat on the table.

## The spike (background removal, real photos, CPU only)

16 real photos (11 unique of the owner's, the reference dish, the mezze platter, three boot photos), 4 models, onnxruntime on the CPU
(4 threads, memory arena off), weights from rembg's release page. Images: `render-service/test/out/cutout-spike/`.

| model (file) | size | licence | load | per photo | peak RAM | what it does |
|---|---|---|---|---|---|---|
| **ISNet general use** (`isnet-general-use.onnx`) | 179 MB | Apache-2.0 | 0.8 s | 1.9 s | 0.77 GB | whole-dish photos (9 of 9): clean edge, plate rim kept, no halo on dark, light or mid-tone. Fails where the dish fills the frame or the photo is cluttered (4 of 16: two extreme close-ups, an Instagram screenshot, a phone photo with a camera bar) |
| u2net (`u2net.onnx`) | 176 MB | Apache-2.0 | 0.7 s | 0.75 s | 0.48 GB | eats the plate's rim and shadow, ragged edge; keeps the food mass on close-ups (which is not a cut-out) |
| BiRefNet lite (`BiRefNet-general-bb_swin_v1_tiny`) | 224 MB | MIT | 7.6 s | 15 s | 6.0 GB | clips the rim, odd slices at an edge; needs the arena off to run at all |
| BiRefNet general (`BiRefNet-general-epoch_244`) | 973 MB | MIT | 11 s | 29 s | 6.8 GB | as clean as ISNet on a top view, loses the rim on a 3/4 view and leaves a stray bit at the edge; cuts the cluttered phone photo's chicken cleanly (ISNet cannot; u2net and lite manage it with ragged edges); too heavy for an 8 GB machine |

Chosen: **ISNet general use**. It is the file the Node service already keeps (`~/.rembg/models/isnet-general-use/`, sha256
`60920e99...`), so nothing new is downloaded; it is the fastest of the clean ones; and its failures are exactly the photos that should not
get a cut-out look, which a gate in code can see (below). 9 of the 9 whole-dish photos pass; the 4 it fails are refused by the gate, not
rendered. (Photos whose plate is cut by the frame — owner photos 6, 9 and one boot — are refused by the frame-touch rule: a plate with a flat
edge looks wrong on a new background.)

New dependency: **onnxruntime 1.31.1** (+ flatbuffers, protobuf, packaging), pinned with hashes in `requirements.txt`. On this laptop
(no Visual C++ runtime installed) onnxruntime needs `msvcp140.dll` and `msvcp140_1.dll` in `onnxruntime/capi/` next to its DLL, like skia
needs MSVCP140.dll; the Node `onnxruntime-node` fails here for the same reason.

## The cut-out step (`studio/cutout.py`)

photo (upright by EXIF) -> ISNet mask at 1024 px (divide by the brightest value, minus 0.5; min-max the output) -> cached by the sha256 of the
photo's bytes, the step's version and the model (`data/cutout-cache/`; the refinement and the gate run again from the cached mask, so a
threshold change needs no new model run) -> refine (levels 0.1-0.9; pieces under 2 % of the dish dropped; holes under 1.5 % filled; one pixel
erosion and a ~1 px feather; the edge's colour taken from inside the dish so the table's brown does not rim a plate) -> gate -> the RGBA cropped
to the dish plus 2 % margin.

The gate (all numbers measured on a 256 px grid; thresholds in `studio/config.json` `cutout.gate`):

| measure | passing photos (measured) | failing photos (measured) | threshold |
|---|---|---|---|
| coverage of the photo | 0.26 - 0.51 | 0.00 - 0.08 | 0.15 - 0.85 |
| half-see-through haze | 0.03 - 0.057 | 0.22 - 0.86 | <= 0.14 |
| border of the frame the dish touches | 0 - 0.049 | (frame-cut plates) 0.074 - 0.098 | <= 0.06 |
| outline roughness (perimeter^2 / 4 pi area; a circle is 1) | 0.80 - 1.62 | 3.0 - 99 | <= 3.2 |
| solidity (area / convex hull) | 0.89 - 1.00 | 0.46 - 0.56 | >= 0.80 |
| pieces / largest piece's share | 1 / 1.0 | 3 / 0.82 | <= 3 / >= 0.8 |
| dish box (vision step) covered by the cut-out / cut-out inside the box | 0.54 - 0.81 / 0.61 - 1.0 | 0.05 - 0.08 | >= 0.35 / >= 0.5 |

A "no" carries every reason (as a message code). Never silent: `--look auto` falls back to the photo and the
fallback is in the video's warnings; `--look cutout` refuses with the
reasons; a missing model or onnxruntime is a "no" too (`cutout_unavailable`), never a crash.

## The stage (`storyboard/stage.py`, `styles/food/backgrounds.json`)

A stage is the 9:16 picture whose 1080 px of width are `pw` pixels *of the cut-out* (so `base` = the dish's display scale, and the engine's
own upscale limit `max_upscale / base` is right for it). The dish is fitted into a box of the frame (x 90-990, y 640-1480) and stands on
its bottom edge, scale held between 0.3 and 1.2.

Backgrounds are code: gradients, radial glows, the pack's own pattern, stripes, rays, rings, discs, an arch, a floor with perspective lines,
bricks, confetti, grain, a vignette; particles (bokeh, embers, sparkles, dust, petals) that move by time. At least 4 variants per pack, drawn
from the pack's palette (home: lantern_glow, arch_niche, star_lattice, sunburst, saffron_floor; grill: ember_floor, flame_spot, brick_wall,
neon_ring; sweets: rose_blush, pistachio_pop, cocoa_velvet, candy_stripes). The dish sits in the scene: a contact shadow and an
ambient-occlusion ellipse, a soft reflection on floor variants, a light wrap (the background's colour on the dish's rim), and the
background's colour temperature moves toward the dish's (a warm dish on a cool background looks pasted on).

Layers move with the camera at different speeds (parallax): the background zooms 45 % and pans 50 % as much as the dish; bokeh less still,
sparks and dust more (far 0.25, mid 0.65, near 1.35). The background reaches 10 % / 6 % past the frame so the camera can drift and roll.

## Storyboard version 4

Version 3's scenes (`hook`, `shot`, `price`, `end_card`) on sources of kind `cutout`, plus:
- top level `stages`: `{source id: {"bg": variant, "seed": n}}` (every source needs one; `grade` is not allowed);
- `move`: `hold push pull` and the new `drift rise fall slide_l slide_r orbit` (a new camera of its own, after a cut or transition);
- `enter` (`punch_in drop slide_up spin_in`), `pop` (1 or 2: the dish scales up 3.5 % on every / every second beat), `sweep` (a tilted band of
  light crosses the frame);
- the resolved timeline gets `stage` (`enters`, `pops`, `sweeps`, all on the pack's beat; the hook's dish comes in from frame 0 and lands on
  the first beat at or after 0.3 s, with a hit sound and a sweep right after).

Versions 1-3 are untouched and checked: `tests/snapshots/v2-timelines.json`, the 42 pixel hashes, the reference reproduction. The seams a
v1-3 run passes are one-liners that return what they returned (`Camera.bleed` absent, `Camera.events` None, `draw_photo` checking
`photo.kind`).

## The director (`studio/director/cutout_look.py`, `core.py`)

`--look photo|cutout|auto` (library and CLI default `photo`). For every photo: cut out and gate. All pass -> stages
(`geometry.build_stage`), the multi-shot planner (same views, zones, pacing, LLM and repair as for photos; the hook and first shot prefer
the whole dish, the text zones allow 3 % of the dish instead of 12 %) and then the look: one seed from the photos' bytes, the owner's copy
and the pack picks a rotation of the pack's backgrounds, which change at each section (hook+intro, main, fast part); moves by section
(never the same twice in a row, slides only on shots of 0.9 s or more, at most 5 kinds); the dish enters at a change of background and pops
on the beat in the main and fast parts. Any photo fails -> the whole video is made from photos and the reasons are in its warnings.
`style single` makes one video per photo (each a multi-crop of its photo), `multi` one video from all the photos. Groq's role is
unchanged (views, order, beats); it does not choose backgrounds or camera moves (code does, from named lists); never text, never coordinates.

## Limits

- A photo whose dish fills the frame, is cut by its edge or sits in clutter has no cut-out look; the photo look is used and the operator is told why.
- ISNet takes about 2 s a photo on 4 CPU threads (3 s with the refinement); rendering a stage frame takes about 0.4 s on one core, so a 24 s
  video takes about 4-5 minutes with 4 workers.
- Reflections and shadows are drawn, not computed from the scene: they suit a plate on a surface; they do not suit a dish held in the air.
- The dish keeps its photographed lighting; the background is matched to it, not the other way round.

## Live check (2026-11-02, real photos only; `render-service/test/out/cutout/`)

Owner's photos 2 (a top view, home pack), 5 (a 3/4 view, grill pack) and 7 (a dark 3/4 view with steam); copy `python/examples/cutout-copy-TEST.json`
(made-up shop «مطعم الياسمين», headline «تمن ودجاج», tagline «طبخ بيتي», price «10000 دينار», offer «خصم ١٠٪», button «اطلب هسه»); 24 s; Groq plan
(`openai/gpt-oss-120b`) with the code's repair; 4 render workers, 5-7 minutes a video while other jobs ran. The photo look of the same photos beside them.

| file | what |
|---|---|
| `TEST-A-home-cutout-single-...-llm.mp4` | photo 2, cut-out look, `--style single`, 24.25 s, Groq plan (2 repairs) |
| `TEST-B-grill-cutout-multicrop-...-llm.mp4` | photo 5, cut-out look, `--style multi`, 24 s, Groq plan |
| `TEST-E-home-cutout-multiphoto-...-llm.mp4` | photos 2 + 7 in one video, 24.25 s, Groq plan, the same three backgrounds on both photos |
| `TEST-C-home-photolook-...-llm.mp4` | photo 2, photo look, multi-crop (what the owner got before) |
| `TEST-D-grill-photolook-single-...-llm.mp4` | photo 5, photo look, `--style single` (the multi-crop video is refused for it: 1 view) |

What still looks wrong, by eye: the offer's ribbon (the engine's, a band across the frame) crosses the dish on the closer shots (the director
warns "the offer text covers part of the dish"); a Groq plan paces slower than the baseline (3 s shots where the baseline cuts at 1 s); a wide
3/4 plate in a whole-frame view is small, with the top of the frame empty (that is the hook's room for words); the dish keeps the lighting it was
photographed in, only the background is matched to it; the contact shadow and reflection are drawn, not computed.
