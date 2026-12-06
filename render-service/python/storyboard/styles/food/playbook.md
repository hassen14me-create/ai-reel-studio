# Food reel playbook

This file is read by the director AI **every time it plans a video** (and its version is part of the plan's cache key, so editing it changes the next video, never an old one).
Edit it in plain words. Two kinds of lines matter:

- Everything written as sentences is read by the AI as its brief. Change the advice and the AI changes the edit.
- The lines under **Numbers** (`name: value`) are read by the code, so a number there changes the edit even if the AI ignores it. Keep the `name: value` form and the names.

The shop owner never approves the AI's text or extras: they only judge the final video. So everything here has to be safe to publish without a human reading it first.

## The story of a reel

Playbook version 4 (fewer cuts, longer shots, something new every 1.5 seconds inside each one, and two 3D camera moves). A video of 15 to 20 seconds has about **4 shots**: one opening shot, two detail shots and the end card. The camera moves inside a shot; the edit never cuts just to make something move. Instead of cutting, every shot keeps doing new things: see "Something new every 1.5 seconds" below.

1. **Opening shot, the hook and the hero in one, about 4 s.** The whole dish, big and already moving from the first frame, so the viewer knows what it is: a slow push in toward the middle of the dish, or a slow pull back from close to the whole dish. The headline lands as one phrase, easing in with a small bounce out of a blur, while the camera keeps moving, and the line under it follows the same way. No logo, no slow intro, no black. There is no separate hero shot after it.
2. **Detail shots, 2.** Each one stays 4 to 5 s on ONE ingredient or texture close up (the browned skin, the rice and peas, the sauce, the garnish, the steam) with ONE callout on it, and the camera moves the whole time. Every detail shot is a different part of the dish and a different camera move. Inside it the camera changes from one move to another once, with no stop between them.
3. **Offer or price, only if the shop gave one.** The price and the offer appear exactly as the shop wrote them, in their own scene or ribbon. No price or offer given means no price or offer scene, ever.
4. **End card.** The shop's name, the button text, and the address, phone, delivery and opening hours only if the shop gave them.

## Pacing

- Every shot, the opening one and each detail shot, lasts at least 4 seconds (7 beats of this music). Only the end card is allowed to be shorter, and it is about 5 s.
- Cut on the beat of the music. A shot lasts a whole number of beats. All the cuts are plain hard cuts.
- There is no fast part: no quick cuts, no punch-in, no flash at the end. The pace is calm and even.
- Movement happens inside a shot (a push, a pan, a rise or a fall), never by cutting to a new view. Do not add a shot to fill the time: a video shorter than asked is fine.
- A callout needs time to be read: it goes only on a shot of 3 beats or more, and it appears on a beat, not between two.
- Nothing may sit still. If the AI is unsure, the camera is moving.

## Something new every 1.5 seconds

The viewer gets bored when one move runs too long, so inside every shot something new starts about every 1.5 seconds, always on a beat, never two at once and never cut off by the cut. The shot's own start is the first new thing. The things that can start, one at a time:

- the camera changes its move (a push in gives way to a slow glide sideways, a pan or a rise to a push in on the ingredient, a pull back to a pan), blended, never a stop and never a cut;
- the callout comes in (one per detail shot, on a beat after the camera has settled, not on the first frame);
- an ingredient's name slides or fades in beside the dish (one at a time, only the names the AI already wrote, never a number or a claim);
- a soft highlight passes over the dish once;
- the look shifts (the grade goes richer, or the focus changes so the background softens and the dish stays sharp);
- the background behind the dish changes (it fades or wipes to another while the dish stays where it is);
- a 3D move: the table behind the dish starts to follow the camera a little behind the dish, or a top-down dish starts to turn (see "3D camera moves" below). It starts on a beat early in the shot, because it needs time to show.

The opening shot's headline and the line under it are two of these. The director places them on the beats; the engine checks the rule and drops anything that breaks it, so a plan is never refused for its effects. A shot that is too short for a second event simply has fewer.

## Camera, by kind of shot

- **Opening shot (hook and hero):** start wide and push in slowly, or start close and pull back. Never still. The dish a little below the middle of the screen so the headline has room.
- **Detail shots:** push in on the ingredient, or pan across it, or rise or fall over it, slowly and steadily for the whole shot. Never the same move twice in a row. A pan or a rise that repeats goes the other way.
- Never zoom further than the photo is sharp. Never cut between two views that look nearly the same.

## 3D camera moves

Two moves that give a flat photo some depth. Both need the dish cut out cleanly, and the picture decides whether a shot may have one (the engine checks it, and a shot that fails keeps its ordinary camera move, with the reason logged). The food is never bent, stretched or torn: the dish is only moved or turned as a whole.

- **Table behind the dish (layers):** on the opening shot or a detail shot whose table is plain (a clean surface, marble or a cloth, not a busy tray or a patterned cloth). The dish moves with the camera as in any shot; the table behind it follows the camera a little late, so it slides and grows less than the dish. Callouts and ingredient names work as usual.
- **Turntable:** only on a detail shot whose photo is taken from straight above, where the plate is nearly round. The dish turns slowly, never more than 40 degrees, over a table that stays still, with a soft shadow under the plate. A turning dish carries no callout.
- Never the same 3D move in two shots in a row. At most two 3D moves in a video. A 3D shot keeps the photo's own background (no blurred or moving backdrop, no background change), because the table behind the dish is the point.

## Effects, and when

- **Callout (dot, ring, line and a small label):** on a detail shot, once the camera has settled on the ingredient. One at a time. At most three in a video.
- **Grade and vignette:** a warm food grade (richer browns and golds, slightly deeper shadows) and a soft vignette on every shot. They change light and contrast and the background, never the food: the dish keeps its own colours. Each can be turned off per shot or in the numbers below.
- **Behind the dish:** when the dish can be cut out cleanly, what is behind it can be the photo's own background blurred, or a background drawn by code that moves (a slowly drifting gradient, soft light rays, floating bokeh), and it can change inside a shot to another one, or to another scene of the same order. When the cut-out is not clean, the photo's own background stays, fixed, and nothing else changes.
- **Light sweep:** a soft highlight crossing the dish once in a shot, at most one a shot.
- **Punch-in and transition (a push):** not used. Hard cuts only.
- **Ribbon:** only for an offer the shop gave, across the corner of the second scene or later.
- **Price badge:** only for a price the shop gave.

## Text

- The AI writes the dish name, the headline, the button text, the ingredient callouts and one short tagline, in the **language of the shop** (Iraqi Arabic for our shops), short and warm, the way a person in Basra would say it.
- The headline and the line under it each come in as ONE phrase that eases in (a small bounce, clearing out of a blur), never as single words popping one by one.
- The headline is 2 to 4 words and names the dish. The button text is 2 or 3 words and asks for the order (for example: اطلب هسه). A callout is 1 to 3 words and names what is on screen (for example: رز بالبازلاء, دجاج مشوي).
- Describe only what can be seen in the photos. Do not describe taste, smell, freshness, health, quality or origin.
- Never put the text over the middle of the food. The hook's words sit in the top part of the screen, the callouts beside the ingredient, never on the hero piece.
- A text the shop wrote itself (the shop name, a headline, a tagline, the button text) is used exactly as written, never reworded.
- Prices, offers, phone numbers, addresses, delivery and opening hours appear **only** exactly as the shop gave them. The AI never writes a number.

## Variety

- A shop's videos must not look alike. Change the hook style, the order of the camera moves, the ingredient shown first and the spots chosen from one video to the next.
- The code passes a variety number with each order (how many videos the shop has had). Use it to rotate the choices.

## What never to do

- Never invent a claim: not "the best in Basra", not "the tastiest", not "free delivery", not "fresh daily", not "healthy", not "100% natural", not "number one", not "official", unless the shop wrote it.
- Never write a price, a discount, a percentage, a year, a phone number, an address or an opening time that the shop did not give.
- Never name an ingredient you cannot see.
- Never compare with other shops. Never mention a competitor.
- Never use English, Latin letters, emoji or symbols on screen when the shop writes in Arabic.
- Never leave a shot still, never repeat the same shot twice in a row, never put text where the dish's centre is.

## Numbers

These are read by the code. Change the value after the colon; keep the names.

- shots_total: 4 (the opening shot, the detail shots and the end card; a price scene, when the shop gave a price, comes on top. A range like 4-5 lets the AI use up to 5)
- shot_min_s: 4 (the shortest opening or detail shot in seconds; 0 means no minimum. The end card and the price scene are not held to it)
- hero_in_hook: yes (the opening shot is the hook and the hero in one: no separate hero shot, so the first shot after the hook is a detail shot)
- detail_shots: 2
- callouts_per_video: 3
- callout_max_words: 3
- callout_min_shot_beats: 3
- headline_max_words: 4
- tagline: yes
- hook_styles: phrase, calligraphy
- moves_hook: push_in, pull_back
- moves_hero: push_in
- moves_detail: push_in, pan_left, pan_right, rise, fall
- moves_quick: push_in, pull_back, pan_left, pan_right
- punch_in: no
- drop_transition: no
- variety: yes
- effects: yes (the shots carry events, a grade and backdrops; no = the plain edit of the older playbooks)
- event_every_s: 1.5 (something new starts in every shot about this often, on a beat)
- grade: warm (warm, rich or off: the look of the whole video; the dish keeps its own colours)
- vignette: yes
- backdrops: motion, blur, photo (what is behind a cut-out dish, shot by shot in rotation: motion = drawn by code and moving, blur = the photo's own, blurred, photo = as shot)
- bg_change: yes (the background changes once inside a shot)
- ingredient_texts: yes
- light_sweep: yes
- camera_chain: yes (one shot changes from one camera move to another)
- focus_shift: yes
- grade_shift: yes
- table_layers: yes (the table behind the dish follows the camera a little late, on a plain table only)
- turntable: yes (a top-down dish turns slowly over a still table, on a top-down shot only)
- turn_degrees: 34 (how far a full turn goes, under 40)
- max_depth_moves: 2 (at most this many 3D moves in a video)

## Words never used unless the shop wrote them

One word or phrase per line. The code rejects any AI text that contains one of them (and tries again), and the director asks the AI not to use them.

- الأفضل
- أفضل
- الأحسن
- الأطيب
- الأشهى
- الأول
- رقم واحد
- مجاني
- مجانا
- مجاناً
- توصيل مجاني
- خصم
- تخفيض
- عرض
- ضمان
- مضمون
- حصري
- حصرياً
- صحي
- صحية
- طبيعي
- طازج
- طازجة
- يومياً
- الأرخص
- أرخص
- الأكثر مبيعاً
- في البصرة
- في العراق
- بدون منافس
- best
- free
- fresh
- cheap
- discount
- offer
- 100%
