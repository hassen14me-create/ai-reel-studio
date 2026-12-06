# The engine service: the API for n8n

The video engine (checks, cut-out, text checks, renders) as a local HTTP service. Code: `render-service/python/studio/service/`. This is **not** the Node
service in the container (`render-service/src`, `POST /cutout` there is another thing): this one runs on Hassan's laptop, from the scheduled task
`ReelV2Service`, and does only what n8n cannot: check photos, cut out dishes, check text, render.

All examples below are real answers from a running service (the reference dish photo, Groq's vision step live), shortened where marked `…`.

## How to call it

- **Address:** `http://127.0.0.1:8765` (host and port in `studio/service/config.json`; `REEL_SERVICE_PORT` overrides the port). Only this computer can reach it;
  n8n on the VPS reaches it through whatever tunnel Hassan sets up to `127.0.0.1:8765`.
- **Secret:** every request carries `X-Service-Key: <the shared secret>`. Without it, or with a wrong one: `401 {"error": {"code": "unauthorized", ...}}`.
  The secret is the Windows User variable `REEL_SERVICE_KEY` (`service\install-task.ps1` makes it); it is never logged or returned.
- **Files:** a photo or clip is either **an upload** (`multipart/form-data`, the file in the field named below) or **a path inside the one media folder**
  (`render-service/data/media`, or `REEL_MEDIA_DIR`; n8n writes there too). A path is relative to that folder (`"dish.jpg"`, `"in/2026/dish.jpg"`) or absolute
  inside it; anything that leaves it (`..`, another drive, a link out) is `400 path_outside_media`.
  For multipart, any other field is a JSON value; the field `spec` may hold a whole JSON object of fields.
- **Errors:** `{"error": {"code": "<short machine code>", "message": "<English reason>", ...}}` with the HTTP status: `400` a bad request, `401`, `404`, `405`,
  `413` a body over 80 MB, `500` a bug (`internal`). A *check* that finds a problem is not an error: it is a `200` that says what it found.
- **Codes and reasons:** every problem is a short code (`too_long`, `glyph`, `cutout_too_small`, ...) with an English reason. The text on the video is never
  produced by this service: only the strings you send appear on screen, exactly.

| | |
|---|---|
| `GET /health` | `{"ok": true}` (needs the key too) |
| `POST /photos/check` | per photo: size, sharpness, cut off, the vision description, the cut-out gate |
| `GET /catalogue` | video kinds, text slots and limits, looks, camera moves, hooks |
| `POST /text/check` | one slot and value (or a list): ok, or the reason with the limit |
| `POST /cutout` | a cut-out PNG and one frame on a code-drawn background |
| `POST /render` | queue a render; returns a job id |
| `GET /render/{id}` | the job's status, the video path and 4 key frames when done, warnings |
| `POST /photos/fit` | a photo as the image model can take it: upright, JPEG, at most 2048 px a side |
| `POST /media/folder` | makes a folder inside the media folder |

---

## `POST /photos/check`

Request (paths in the media folder; or uploads in the field `photos`, one part per photo):

```bash
curl -s -H "X-Service-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"photos": ["dish.jpg"], "cutout": true}' http://127.0.0.1:8765/photos/check
curl -s -H "X-Service-Key: $KEY" -F photos=@dish.jpg -F photos=@dish2.jpg http://127.0.0.1:8765/photos/check
```

`cutout: false` skips the cut-out model (a few seconds a photo). At most 6 photos. A photo that fails the file checks gets no vision call and no cut-out.
The vision step is one Groq call, cached by the photo's bytes.

Response:

```json
{"photos": [{
  "file": "dish.jpg",
  "status": "warn",
  "summary": "A tall 9:16 reel frame would trim part of the subject. Keep the dish near the middle with some space around it. …",
  "size": {"width": 1375, "height": 1376, "orientation": "portrait"},
  "sharpness": {"status": "ok", "score": 4640.01},
  "cut_off": {"cut_off": false, "edges": [], "by": null, "crop_9x16_keeps": 0.8042},
  "vision": {"status": "ok", "model": "qwen/qwen3.8-27b", "cached": true, "is_food": true,
             "dish_name": "chicken and meat over rice with fried onions and potatoes", "category": "home",
             "main_colors": ["brown", "white", "gold", "silver"], "focal_point": {"x": 0.5, "y": 0.35},
             "bbox": {"x0": 0.15, "y0": 0.1, "x1": 0.85, "y1": 0.8}, "plating": "…", "background": "…", "quality_issues": [], "confidence": 0.95},
  "reasons": [{"code": "crop_trims_subject", "level": "warn", "message": "A tall 9:16 reel frame would trim part of the subject. …"},
              {"code": "vision_crop_cuts", "level": "warn", "message": "A tall 9:16 reel frame would cut off part of the main subject (80% stays in view)."}],
  "codes": ["crop_trims_subject", "vision_crop_cuts"],
  "cutout": {"ok": true, "codes": [], "reasons": [], "coverage": 0.401, "frame_touch": 0.0, "seconds": 3.23}
}]}
```

- `status`: `pass`, `warn` or `fail` (the worst `level` among `reasons`). `codes` is `reasons[].code`: `too_small`, `small`, `blurry`, `soft`, `too_dark`, `unreadable`,
  `not_food`, `low_confidence`, `vision_crop_cuts`, `vision_unavailable`, ... (the full set is in `studio/config.json` → `messages`).
- `sharpness.status`: `ok`, `soft` or `blurry` (`score`: the sharpest tiles' Laplacian variance; `null` when the file could not be read).
- `cut_off`: the dish is cut by the photo's own edge: `edges` lists `left`/`top`/`right`/`bottom` where the vision box touches the border (`by: "vision_box"`), or
  `by: "cutout"` when the cut-out gate says the dish touches the frame. `crop_9x16_keeps` is the share of the dish a 9:16 crop keeps.
- `vision`: `status` `ok` with the description, or `error` (`code`, `message`: the service goes on), or `skipped` (the file check failed).
- `cutout`: `null` when skipped; else the quality gate: `ok`, and when not, `codes` such as `cutout_too_small`, `cutout_too_big`, `cutout_haze`,
  `cutout_touches_frame`, `cutout_pieces`, `cutout_ragged`, `cutout_hollow`, `cutout_off_focus`, with English `reasons`.

---

## `GET /catalogue`

```bash
curl -s -H "X-Service-Key: $KEY" http://127.0.0.1:8765/catalogue
```

```json
{"version": 1,
 "packs": {"home": {"hooks": ["pop", "kinetic", "calligraphy"], "transitions": ["move", "dip", "arch", "push"], "moves": ["push", "pull", "drift", "tilt", "focus"],
                    "price_styles": ["drop", "slam"], "backgrounds": ["lantern_glow", "arch_niche", "star_lattice", "sunburst", "saffron_floor"]}, "grill": {…}, "sweets": {…}},
 "looks": ["photo", "cutout", "auto"],
 "kinds": {"multi_shot": {"about": "One photo cut into several views (wide, close, details) like an edit. …", "style": "multi", "videos": "one",
                          "slots": {"required": ["shop_name", "headline", "cta"], "optional": ["tagline", "price", "offer", "address", "hours", "delivery", "phone"], "needs_one_of": []},
                          "looks": {"hooks": [...], "transitions": [...], "moves": [...], "backgrounds": [...]}, "pacing": {"photos": [1, 1], "shot_beats": {"home": [2, 8], …}}},
           "dish_hero": {…}, "menu_reel": {…}, "offer_push": {…}},
 "slots": {"cta": {"required": true, "max_chars": 12, "shows_in": ["end_card"], "about": "The end card's button."},
           "headline": {"required": true, "max_chars": 10, "shows_in": ["hook"], "max_words": 4, "words_note": "per word max_chars; 3 words, 4 only in a kinetic hook", "about": "…"}, …},
 "looks_catalogue": {"hooks": {"pop": {"packs": [...], "dish_types": [...], "moods": [...]}, …}, "transitions": {…}, "moves": {…}, "backgrounds": {…}},
 "camera_moves": ["drift", "fall", "focus", "hold", "orbit", "pull", "push", "rise", "slide_l", "slide_r", "tilt"],
 "hooks": ["calligraphy", "kinetic", "pop", "stamp"],
 "length": {"min": 8, "max": 40}, "photos": {"max": 6},
 "opening_clip": {"hook_seconds": [2.4, 4.5], "fills": "the hook (the first scene), 9:16, sound ignored"}}
```

`kinds` are the choices a render may name (`choices.kind`); a kind's `looks` are the ids it allows. `slots[*].max_chars` are the engine's own limits (every pack
holds the longest line inside the safe zone: that is the fit check). `moves` and `backgrounds` apply to the cut-out look only.

---

## `POST /text/check`

One slot and value:

```bash
curl -s -H "X-Service-Key: $KEY" -H "Content-Type: application/json" -d '{"slot": "cta", "value": "اطلب هسه"}' http://127.0.0.1:8765/text/check
```

```json
{"slot": "cta", "ok": true, "limit": 12, "count": 8, "unit": "characters"}
```

Too long, a letter no font can draw, a headline with too many words:

```json
{"slot": "cta", "ok": false, "code": "too_long", "reason": "22 characters, at most 12", "limit": 12, "count": 22, "unit": "characters"}
{"slot": "tagline", "ok": false, "code": "glyph", "reason": "no font here can draw: 😀 (it would show as a box)", "chars": ["😀"]}
{"slot": "headline", "ok": false, "code": "too_many_words", "reason": "5 words, at most 4", "limit": 4, "count": 5, "unit": "words"}
```

Several at once: `{"items": [{"slot": "cta", "value": "..."}, ...]}` (up to 20) → `{"results": [ ...one per item... ]}`.

Slots: `shop_name`, `headline`, `tagline`, `price`, `offer`, `cta`, `address`, `hours`, `delivery`, `phone`. Codes when `ok` is false: `unknown_slot`, `not_text`,
`not_one_line`, `empty`, `glyph` (no font draws it, or an end-card line with a character it may not hold), `too_long`, `too_many_words`, `word_too_long`,
`no_number` (a price without a number), `refused` (the director's own check said no: `reason` has its words). The same checks run again on `POST /render`.

---

## `POST /cutout`

```bash
curl -s -H "X-Service-Key: $KEY" -H "Content-Type: application/json" \
     -d '{"photo": "dish.jpg", "pack": "home", "bg": "lantern_glow"}' http://127.0.0.1:8765/cutout
curl -s -H "X-Service-Key: $KEY" -F photo=@dish.jpg -F pack='"grill"' http://127.0.0.1:8765/cutout
```

`pack` (default `home`) and `bg` (default the pack's first background) choose the code-drawn background of the backup look; `vision: false` skips the vision call
that makes the quality gate's focus check stricter. Response (files are written under the media folder, `renders/cutout-<id>/`):

```json
{"file": "dish.jpg", "ok": true, "codes": [], "reasons": [], "seconds": 3.21, "cached": true,
 "cutout": {"path": "C:\\…\\data\\media\\renders\\cutout-5b689be4fcc6\\77b425b00a2d2cda288e364f-v1-32ebc1.png", "rel": "renders/cutout-5b689be4fcc6/77b425b00a2d2cda288e364f-v1-32ebc1.png",
            "width": 1061, "height": 1029, "crop": [197, 141, 1258, 1170]},
 "backup": {"path": "C:\\…\\renders\\cutout-5b689be4fcc6\\backup-home-lantern_glow.png", "rel": "renders/cutout-5b689be4fcc6/backup-home-lantern_glow.png",
            "pack": "home", "bg": "lantern_glow", "width": 1080, "height": 1920}}
```

`cutout.path` is the dish alone (RGBA PNG, cropped to the dish); `backup.path` is a 1080x1920 frame: the dish standing on the pack's background, drawn by code (the backup
look: no AI needed). A cut-out that is not clean is `ok: false` with `codes` (see `/photos/check`) and **no files**.

---

## `POST /render`

Queues one video. Returns at once (`202`); one render runs at a time, the rest wait.

```bash
curl -s -H "X-Service-Key: $KEY" -H "Content-Type: application/json" -d @render.json http://127.0.0.1:8765/render
```

`render.json`:

```json
{"copy": {"shop_name": "مطعم الياسمين", "headline": "تمن ودجاج", "tagline": "طبخ بيتي", "price": "10000 دينار", "offer": "خصم ١٠٪", "cta": "اطلب هسه",
          "address": "شارع الاستقلال، قرب الجسر", "hours": "من 10 الصبح الى 12 الليل"},
 "photos": ["dish.jpg"],
 "clip": "open.mp4",
 "choices": {"look": "cutout", "length": 20, "pack": "home", "moves": ["push", "pull", "drift"], "backgrounds": ["lantern_glow"]},
 "use_llm": true}
```

- **`copy`** (required): the exact on-screen strings. Required: `shop_name`; with `use_llm` true (the default) the director's AI writes the `headline`, `tagline` and `cta` the shop
  did not send, and the ingredient labels (checked in code, never a number or a claim; see `docs/multishot-design.md`); with `use_llm` false `headline` and `cta` are required as before.
  Optional: `headline`, `tagline`, `cta` (used exactly as sent), `price`, `offer`, `address`, `hours`, `delivery`, `phone` (the shop's facts, only ever exactly as sent).
  `choices.variety` (a whole number: how many videos the shop has had) and `choices.language` (`ar` or `en`: what the AI writes in) are optional too; the answer's `plan.ai` lists what the
  AI wrote (`copy`, `callouts`, `headline_words`, `tagline`, `cta`) and `plan.playbook` is the version of the playbook it followed.
  A price or offer is shown only if sent. Checked at once (`400 missing_text`, `text_too_long`, ... with the `fields`).
- **`photos`** (required): 1 to 6 paths in the media folder, or uploads in the field `photos` (then send the rest as a JSON field `spec`).
  The AI scene images for the AI look, or the original photos for the backup look.
  **A picture close to 9:16 is made 1080 x 1920 before anything else** (its width / height within 8 percent of 9:16, at least 960 px wide): scaled to cover the frame,
  the excess cropped from the middle, into a copy in the job's folder; the original is never touched, and the answer lists each one in `prepared`. The director's plan
  fits some widths and refuses their neighbours (a dish at 1072 and 1152 wide was refused, at 1080 and 1088 planned), so every such picture reaches it at the one size it
  is built around. Any other picture (a 3:4 photo, a small one, a landscape one, one that is already 1080 x 1920) goes through as it is.
- **`clip`** (optional): an opening video (mp4; a path, or an upload in the field `clip`). The first scene, the hook, plays over it, with the owner's text on top; then
  the coded edit and the music continue. 9:16 (a wider clip is cropped to the middle), any length from 2.4 s; the hook uses its first 2.4-4.5 s; its sound is ignored.
  A clip makes the video a multi-shot one (one video from all the photos). A clip the plan cannot take (shorter than the shortest hook, not a video) is **left out and
  said** (see `plan.opening` and `warnings`); the render still happens, on a photo.
- **`choices`** (optional, each optional): `look` `photo` (default: the photo as it is; use it for AI scene images) / `cutout` (the dish cut out, on a code background: the
  backup look) / `auto`; `pack` (default: from the vision step); `length` seconds, 8-40 (default 20); `kind`, `hook`, `transition` (ids from `/catalogue`); `moves` and
  `backgrounds` (lists of ids, cut-out look only). Choices go through the catalogue's checks. Any that do not fit **are not used**: the director plans with its own, and the
  first warning says which (`plan.choices.source` is `fallback`).
- **`use_llm`** (default true): the director asks Groq's text model for the plan (checked, repaired in code, asked again once); `false`, or any failure, builds the deterministic
  baseline plan. `plan.source` says which: `llm`, `baseline` or `fallback` (the model failed or gave nothing valid, with `plan.fallback_reason`).
  With `use_llm` true the director also makes one vision call per picture for the **camera** (the spots worth a look and the moves between them, cached per picture); every
  hook and plain shot of a multi-shot video on photos then moves on its own path (push in, pan, pull back, rise, fall), whichever of the three sources made the plan.
  The baseline and the fallback move too (their spots come from the dish's box); `plan.scenes` marks each shot `[camera: push in on ...]`. See `docs/multishot-design.md`.

Response:

```json
{"id": "20261103-134351-6adbde", "status": "queued", "position": 1}
```

## `GET /render/{id}`

```bash
curl -s -H "X-Service-Key: $KEY" http://127.0.0.1:8765/render/20261103-134351-6adbde
```

While waiting or working: `{"id": …, "status": "queued", "position": 2, "step": null, "created": …}` or `"status": "running", "step": "photo check" | "plan" | "render"`.
A render of 20 s takes about 3 to 7 minutes on this laptop (the opening clip is cut into frames once, first).

Done (real answer, shortened):

```json
{"id": "20261103-134351-6adbde", "status": "done", "step": null, "created": "2026-11-03T13:43:51Z", "finished": "2026-11-03T13:51:08Z",
 "video": "C:\\…\\data\\media\\renders\\20261103-134351-6adbde\\video.mp4",
 "video_rel": "renders/20261103-134351-6adbde/video.mp4",
 "keyframes": "C:\\…\\renders\\20261103-134351-6adbde\\keyframes.jpg",
 "key_frames": ["C:\\…\\renders\\20261103-134351-6adbde\\frame-1.jpg", "…frame-2.jpg", "…frame-3.jpg", "…frame-4.jpg"],
 "prepared": [{"file": "scene-1.jpg", "from": [1072, 1920], "to": [1080, 1920], "how": "scaled to cover and cropped from the middle"}],
 "storyboard": "C:\\…\\renders\\20261103-134351-6adbde\\storyboard.json",
 "warnings": ["Shot scene 2: the offer text covers part of the dish (8 %); the photo leaves no room to move the dish away from it.",
              "dish.jpg: A tall 9:16 reel frame would trim part of the subject. Keep the dish near the middle with some space around it."],
 "plan": {"source": "llm", "fallback_reason": null, "pack": "home", "look": "cutout", "style": "multi", "kind": "multi_shot",
          "choices": {"source": "caller", "used": {"hook": "pop", "transitions": ["cut"], "moves": ["drift", "hold", "pull", "push"], "backgrounds": ["lantern_glow"]}, "problems": []},
          "length": {"requested": 20, "actual": 20.05},
          "scenes": ["hook 0:full 3.25s [opening clip]", "shot 0:mid 2.40s [lantern_glow, drift]", "…", "price 0:tight 3.00s [lantern_glow, push]", "end_card 4.80s"],
          "opening": {"used": true, "clip": "C:\\…\\data\\media\\open.mp4"}}}
```

`video` is the finished mp4 (1080x1920, delivery encode, in the media folder under `renders/<id>/`; `video_rel` is the same path relative to it). `key_frames` is 4 stills (JPEG, 540 px wide) evenly across the video, for a reviewer; `[]` if they could not be cut, which never fails the render. `plan.opening.used` is
`false` with a `reason` when the clip was left out. `plan.choices.source`: `caller` (yours were used), `fallback` (not usable; warnings say why) or `code` (none sent).

Not done:

```json
{"id": "…", "status": "refused", "refusal": {"status": "refused", "code": "not_food", "message": "dish.jpg: this photo does not look like food. …"}}
{"id": "…", "status": "failed",  "error": {"code": "render_failed", "message": "the render failed (exit 1): …"}}
```

`refused`: the director will not make a video from these inputs; `refusal.code` is one of `not_food`, `photo_failed`, `photo_incomplete`, `unknown_category`, `mixed_categories`,
`cutout_failed` (look `cutout` and the cut-out is not clean: use `auto`), `too_few_views`, `no_valid_storyboard`, `bad_clip`, ... with an English `message`. `failed`: a render
broke, or the service restarted while the job ran (`service_restarted`: send it again). Unknown id: `404 job_not_found`. Jobs are kept in `render-service/data/service/jobs/`.

---

## `POST /photos/fit`

```bash
curl -s -H "X-Service-Key: $KEY" -H "Content-Type: application/json" -d '{"photo": "shop-1/big.jpg"}' http://127.0.0.1:8765/photos/fit
```

```json
{"path": "C:\\…\\data\\media\\shop-1\\big-fit.jpg", "rel": "shop-1/big-fit.jpg", "width": 2048, "height": 1536, "changed": true}
```

The image model takes 384-2048 px a side, 10 MB at most, and no alpha; a photo sent as a file is often bigger, and may be sideways. A photo that is already an upright JPEG within those limits comes back as it is (`changed: false`); any other is written next to it as `<name>-fit.jpg`, and the original stays. It never enlarges, so a photo that is too small is still `/photos/check`'s to say. Not a picture: `400 unreadable`.

## `POST /media/folder`

```bash
curl -s -H "X-Service-Key: $KEY" -H "Content-Type: application/json" -d '{"folder": "shop-1"}' http://127.0.0.1:8765/media/folder
```

```json
{"path": "C:\\…\\data\\media\\shop-1", "rel": "shop-1"}
```

n8n's file node writes files but cannot make a folder. Asking again for a folder that exists is fine. Outside the media folder: `400 path_outside_media`.

---

The service never pays for anything: no fal call is made here (the opening clip comes to it ready).
