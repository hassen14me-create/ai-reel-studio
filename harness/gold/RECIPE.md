# RECIPE: the 15 s, 9:16 dish reel (reel.py + music.py)

Three photos of one dish (top view, side view, "scene" view on a marble table) become a 1080x1920, 30 fps, 15 s promo with synthesized music. Everything is drawn in code, frame by frame.

## Structure (100 bpm, beat = 0.6 s; every cut, pop, word and sound sits on the beat grid)
| Time | Shot | What happens |
|---|---|---|
| 0-4.8 s | Hook + hero (top view) | One big word («جوعان؟») on the empty marble. At 0.6 s the tray falls in from the camera with a shadow and lands with a shake. At 1.8 s the headline («دجاج مشوي») slides up. At 2.4 s a rotated label pill («بالأرز») is stamped on. The camera pushes in slowly, then dives into the dish. |
| 4.8-6.0 | Close-up 1 (side view) | Punch-in, then a slow push; ends with a whip pan. |
| 6.0-7.2 | Close-up 2 (other area of another photo) | Whip pan in, slow drift. |
| 7.2-9.6 | Collage | Three rounded cards pop in half a beat apart on a dark ground; the big one grows to full screen into the next shot. |
| 9.6-12.0 | Three views | Side, scene, top, 0.6 s each, hard cuts on the beat, one word («تفضّل») on top. The tray ends centred, slightly turning. |
| 12.0-15.0 | End card | Dark espresso background, warm glow, tray centred and slowly turning. Shop name (calligraphy font) at 12.3 s with one light sweep and a gold rule; call-to-action pill («اطلب هسه») pops at 13.2 s and pulses twice. |

## What made it work
- **Motion:** ease-out-expo or back-overshoot for every pop; the camera is never still (slow push or drift in every shot); hard cuts on beats (dissolves looked muddy); whip pans and falls get real motion blur by averaging 8-40 sub-frames over a short shutter, only in the fast moves, and never across a cut.
- **Text:** skia's paragraph layout (ParagraphBuilder + `skia.Unicode()`) shapes Arabic correctly right to left; Pillow's basic text does not. Each line is drawn once as a picture, then moved and scaled. Three fonts: Lalezar (headlines), Aref Ruqaa (shop name), Tajawal ExtraBold (button). Headline at least ~200 px, one idea per beat, text kept clear of the dish, top ~12 % and bottom ~20 % kept free (app UI covers them). Palette: ink, paprika, saffron, cream on marble; espresso on the end card.
- **Photos:** warm grade (more saturation only on warm pixels, soft S-curve), unsharp mask, a vignette and a 5-pattern film grain laid over every frame. The tray was cut out of the top photo with a measured ellipse so it can fall, spin and settle; the empty table for the hook was rebuilt from clean marble in the other photos.
- **Music (numpy only, no files):** 100 bpm maqsum groove (dum, tek, shaker, clap), a plucked-string tune (Karplus-Strong, D Hijaz), bass, sound effects tied to the picture (tray clang, whooshes at the cuts, a riser before the end card, a bell on the button), a small convolution room, a soft tanh limiter, peak about -1.8 dBFS, a 0.12 s fade at the end.
- **Libraries and speed:** skia-python (drawing, text), numpy, Pillow, ffmpeg (raw BGRA frames piped to x264 CRF 19 + AAC 192k, yuv420p, bt709, faststart). On this machine skia's CPU drawing is fast (about 10 ms per frame) only for a premultiplied BGRA picture, linear sampling, under a scale-and-translate matrix; anything else costs about 450 ms. So: pre-enlarge photos 2x, mirror-pad their borders, draw only pictures. 450 frames took about 143 s, plus 8 s setup.

## How the fix loop went (3 rounds, each one: render stills at the moments of change, look at a contact sheet, fix)
1. A ghost ring on the empty table where the tray was removed, heavy grain, stepped motion blur, a weak three-strip section (became cards), muddy dissolves (became cuts).
2. A sharp frame in the middle of a whip, a banded dark reveal, smeared text in the dive, music too loud and bottom-heavy.
3. Cards centred, the «تفضّل» word added, melody raised.
Lessons: look at frames right at every cut and every fast move, check text is not clipped or smeared, check audio levels, and never judge motion from one still.

<!-- Written afterwards from reel.py, music.py and the session log: the session that made the video hit its usage limit before it wrote this file. -->
