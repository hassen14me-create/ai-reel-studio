---
workflow: general-video
flow: automation
storyboard: no
message: "A premium product reel for a black leather slip-on shoe, built entirely from AI-generated shots"
destination: instagram-reels
aspect: 1080x1920
length: 18s
audience: local Basra shoe-business customers browsing Instagram/TikTok
angle: full-generation-cinematic
narration: no
---

## Intent

The approved reference reel for the AI Reel Studio pilot, and the source for template `product-reel-v1`.

Arc:
- 0–4 s: cool detail tease, with the word hit "تفاصيل"
- 4–8 s: the shots warm up as the edit builds, with "أناقة" and "ثقة"
- 8 s: beat drop, white flash, then the gold-lit hero shot
- 10–14 s: quick montage and a whip pan into a slow reversed orbit
- 14–18 s: gold end card, "امشِ بثقة" / "اطلب الآن"

## Assets

- `assets/src/a1.mp4`, `a2.mp4`, `a2r.mp4`, `a3.mp4`, `h.mp4` — prepared clips (48 fps motion-smoothed, upscaled, sharpened; no grain baked in yet)
- `assets/src/zoom.mp4` — the crash zoom at the original 24 fps (interpolation smeared it)
- `assets/audio/music.wav` — placeholder original music (synthesized, license-free), 120 BPM
- `assets/sfx/` — Pixabay-licensed whoosh and impacts
- `assets/fonts/` — Amiri Bold, Readex Pro (OFL)

## Notes

- No voiceover by design.
- The text sits in the lower third, over the dark sole and floor band, clear of Instagram's interface.
- Realtime grain/grading is intentionally absent: it stalls renders on a machine with no GPU.
