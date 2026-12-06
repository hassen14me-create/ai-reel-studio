# n8n setup for /auto-reel (pipeline v1)

**This is the v2 copy** (repo `ai-reel-studio-v2`): its workflows are named "Reel v2 bot ...", its service is `render-v2` at
`/opt/render-v2`, its callback path is `reel-v2-done`, and it needs its **own** Telegram bot and its own Render credential
(below). The live bot is v1, in `ai-reel-studio`: never reuse its bot, credential, workflow ids or webhook ids.

Three workflows for **n8n 2.40.7** (the VPS version, checked 2026-10-17):

- `director/n8n/1-telegram-to-reel.json`: "Reel v2 bot 1: Telegram -> agent -> reel" (an AI Agent)
- `director/n8n/2-reel-finished.json`: "Reel v2 bot 2: reel finished"
- `director/n8n/3-design-post.json`: "Reel v2 bot 3: design post" (a helper workflow 1 calls)

Workflows 1 and 3 are built by `node director/n8n/build.mjs` (node and webhook ids are kept between builds, so an
update doesn't move the Telegram webhook); `node test/n8n-workflows-check.mjs` checks them offline. They are created
and updated in n8n through the API via `tools/n8n-relay.mjs` (see its header). The committed files hold no credentials
and no keys, and placeholders filled at creation: `CHAT_ID_HERE` (4 times in workflow 1, 2 in workflow 2, 1 in
workflow 3) for the Telegram chat ID, and `REEL_BOT_3_ID` (workflow 1's design_post tool) for workflow 3's id. Any
other chat is ignored, and an unfilled chat placeholder blocks everyone. Filled copies go in `director/n8n/local/`
(git-ignored).

## Credentials

| Credential | Type | Used by |
|---|---|---|
| Reel v2 Bot (a NEW bot from @BotFather; v1's «Reel Studio Bot» must not be used) | Telegram API | Telegram Trigger, Get file, the Reply nodes, test_plan, Confirm reel, Send video, Reply failed, Send file (workflow 3) |
| Groq | Groq (n8n's built-in type; may be shared with v1, but then the Groq rate limits are shared too) | Groq Chat Model |
| Render v2 | Header Auth: Name `Authorization`, Value `Bearer <RENDER_TOKEN from /opt/render-v2/.env>` (v2's own token) | every HTTP node and tool that calls `http://render-v2:8080` |

**One bot, one trigger.** Telegram gives a bot a single webhook: activating workflow 1 points the bot at it. The bot
must not be used by another active Telegram Trigger: v1's bot belongs to v1, so v2 uses its own bot.

Every Telegram message is sent as HTML with its text escaped: n8n's sendMessage defaults to Markdown, which makes
Telegram refuse any text with an unpaired `_` or `*` (server errors like `image_order: ...` have them).

## Workflow 1: Telegram → agent → reel

**Shops.** Every message first goes to the chat's **Session** (`POST /sessions/tg-<chat id>/messages`, which also
notes your text or caption in the shop's log, so numbers you typed earlier for the same product count): the active shop, its photo
set and memory key, and the shop brief the agent reads. With a shop active, photos go to `tg-<chat id>-<shop id>` and
the agent's memory uses the same key, so switching shops never mixes photos, prices or details (the other shop's photos
wait in their own set). Without a shop, or with «بدون محل», it is `tg-<chat id>` as before. The agent switches with
`use_shop`; the switch counts from the next message. Designs need an active shop or «بدون محل» (the service refuses
otherwise), and the design file arrives captioned «🏪 <shop name>» (the name from the service, not the model).

Photos are collected per chat **by the render service** (a "photo set", see above), by fixed steps, not by
the agent: an album arrives as separate messages at the same moment, and as agent turns it would mean parallel Groq
calls and replies. A refused photo (e.g. HEIC) gets a reply; saved ones don't. Each photo keeps its **caption** and a
fixed **number** (1, 2, 3 ... in message order, at most 10 per set; the 11th drops the oldest photo that is not a saved logo or template, and you get one Arabic line saying which); a photo
sent as a file with EXIF rotation is stored upright. A
photo *with* a caption is also a message to the agent: after a 3 s wait (so the rest of an album is saved too) it goes
to the agent with the caption as the text.

A text message goes to the **AI Agent** (Groq `qwen/qwen3.8-27b`, temperature 0.4, at most 8192 output tokens since an
HTML design is long, Simple Memory per chat
`tg-<chat id>`, last 10 messages; the memory lives in n8n's RAM: an n8n restart clears it, and so does an hour without messages, n8n's own cleanup). Each turn the workflow
lists every saved photo (number, size, caption) and attaches the **newest 3** as images (previews of at most 1024 px;
the model takes at most 3 images per request), saying which numbers they are. A reel still uses photos 1-3. The system prompt
is short bot instructions in Iraqi Arabic, the skills list from `GET /skills`, and the director prompt from
`GET /auto-reel/director-prompt` (unchanged, last). The instructions say: before a plan or a design, ask Hassan for the
price or offer and (for a reel) the length, 12, 16 or 20 s, unless he already gave them or the shop's profile has
them; the contact details come from the profile (asked once only for a field marked "?", then saved), and never
invent a price, an offer, a number, an address or a product claim; before any job that has a skill, read it first.
And: if a request needs something it can't do or a photo it doesn't have, say so instead of making something else; if
a tool fails or refuses, tell Hassan what failed instead of quietly trying something else; write prices and digits
exactly as Hassan did (٧٠٠٠ stays ٧٠٠٠); no taglines he didn't give. A new product starts from zero: no price or detail
of an earlier product. On a ready template (a background with the shop's logo, name, price or frame): add only the
product (no text, price or shop name unless asked, never retype the name from the logo), use the template's shape
(square → square), the product at 75-90% of the free area ("صغير" / "مناسب" mean bigger).

**Start over.** The whole message «ابدأ من جديد» (any alef/hamza spelling) or `/new` goes to its own branch: **Clear
photos** (`DELETE /auto-reel/photos/tg-<chat>`), then **Forget chat** (n8n's Chat Memory Manager, "delete all", on the
same Simple Memory node the agent uses, so the same session key), then a confirmation with the number of photos
removed, or what failed. The agent is not called. With a shop active it clears that shop's photos and conversation;
the shop stays active and its profile is kept.

**Outbox.** Profile cards (what was saved, built from the stored profile) and previews (a template's free area, a
logo on dark and light) are queued by the render service during the agent's turn. After the reply (or when there is
none), **Take outbox** fetches them: texts are sent as messages first, then each preview is downloaded and sent as a
photo.
Reasoning stays out of the replies: with tools attached Groq returns it in a separate field the node ignores, and a
last step strips any `<think>` block anyway.

| Tool | What it does | Cost |
|---|---|---|
| `photo_count` | how many photos are saved (only count/used/ignored reach the model, not the previews) | $0 |
| `clear_photos` | empties the set (only when you ask) | $0 |
| `read_skill` | `GET /skills/<name>`: a skill guide (e.g. design-post) | $0 |
| `cut_out` | `POST /cutout`: one photo with its background removed (ISNet on the VPS's CPU, ~2-5 s the first time, then cached); returns `cutout-N.png`, cropped to the product, and its size; a partly see-through cut-out (dark product on a dark background) comes with a warning the agent must pass on | $0 |
| `design_post` | only when you ask for a design: calls workflow 3 with the agent's HTML, the size, the photo numbers (`photo-N.jpg`), the cut-outs (`cutout-N.png`), `colorMatch` (default true: cut-outs on one background photo are gently colour-matched to it; false keeps their exact colours) and the Instagram **caption** (required, by the instagram-caption skill); the shop, photo set and your message come from the session and Telegram. Not for a saved template. The PNG arrives as a file captioned «🏪 <shop>», the caption right after as a message | Groq only |
| `design_template` | only when you ask for a design on a saved, confirmed template: calls workflow 3 with the template number, the product photo number, the slot values (`السعر=7000 د.ع`, one per line) and the caption; no HTML. The service builds the design; a number you didn't type exactly so since sending the product photo is refused, and the agent asks for it in one short line | Groq only |
| `use_shop` | `PUT /sessions/tg-<chat>`: the active shop (an id from the list, or none for «بدون محل») | $0 |
| `save_profile` | `POST /profiles/save`: create or update a shop; your message goes along as `sourceText`, and a name, number, handle or address not written exactly so in it is refused; you get a card with what was saved | $0 |
| `save_logo` | `POST /profiles/<id>/logo`: a saved photo becomes the shop's logo (plain background made transparent); you get a preview | $0 |
| `save_template` | `POST /profiles/<id>/templates`: a saved photo becomes a template; you get a preview with its elements numbered (a blank tag marked as a frame) and the product's area | $0 |
| `set_slots` | `PUT /profiles/<id>/templates/<n>/slots`: the text places you name ("التاگ مكان السعر" -> `inside 2`, "العمر فوك التاگ" -> `above 2`, or a corner), optional colour, font, alignment, lines, size; you get a preview with the slots labelled and sample text in their style | $0 |
| `change_template` | `PATCH /profiles/<id>/templates/<n>`: confirm the template, move the product's area (you get a new preview), clear its slots, or remove the template | $0 |
| `test_plan` | the agent fills the director plan; the bot shows it to you. Nothing is generated | Groq only |
| `start_reel` | `POST /auto-reel` with the plan, the photo set, the callback URL and your chat ID (the last three fixed in the node) | **~$0.80** |

The plan fields carry the director validator's names and types (`styles`, `image_order`, `images`, `words` as lists,
`endcard` as an object, `risks` as a list). A plan the server refuses (HTTP 400) costs nothing: the error
goes back to the agent, which fixes the plan.

**Paid safety.** `start_reel` is connected to the agent only through **Confirm reel**, n8n's Telegram approval node
(`telegramHitlTool`). When the agent calls `start_reel`, n8n first sends you the plan and the cost (seconds × $0.08)
with ✅ Confirm / ❌ Cancel buttons and pauses the run. Only your user ID can press them. Confirm runs `start_reel` with
exactly the plan shown; Cancel, or no press within 60 minutes, means it never runs and the agent is told to stop. The
server's spend caps ($2 per reel, $10 per day) stay as the backstop. The trigger's own "Download" option must stay off:
when on, n8n skips the chat restriction for files.

Free tests: ask how many photos you have, ask it to clear them, ask for a test plan, ask for a post design, send a
background with a caption and ask for the product on it, write «ابدأ من جديد», then ask it to start and press **Cancel**.
Shops: create a profile by chatting, send a logo and a template as files with captions, name the template's text
places, confirm the slots preview, switch shops and check the photos don't follow, design with the template giving
the price in the same message (the file says the shop, the caption follows), ask a question ("تكدر تغير السعر؟")
and check no design is made.

**Images for the agent.** With every message the agent gets at most 3 images: the template the chat is working on
(its slots preview, so it sees the slot names), then the newest photos.

## Workflow 3: design post (helper)

Called only by workflow 1's `design_post` and `design_template` tools (an "Execute Workflow" trigger: no webhook,
nothing reachable from the internet). It sends `POST http://render-v2:8080/design` with the HTML, the size and the photo
and cut-out numbers (design_post) or the template number, the product's photo number and the slot values
(design_template), plus the active shop, its photo set and your message (from workflow 1's session and Telegram, not
from the model), `colorMatch` and the caption, downloads the
PNG and sends it to `CHAT_ID_HERE` as a file captioned «🏪 <shop name>» (the exact pixels for posting; Telegram shows a
preview), then sends the caption the service checked as its own message, ready to copy. A refused design (HTTP 400,
e.g. a photo it didn't list, no shop chosen, or a caption phone number that isn't the profile's) goes back to the
agent as `{ok: false, error}` so it can fix it; nothing is sent then. The render service
renders the HTML with JavaScript off and no network (only the bundled fonts Readex Pro and Amiri, the chosen photos and
their cut-outs load), at most 200 KB of HTML, 20 s and an 8 MB PNG. A cut-out the design uses but nobody made yet is made
on the spot.

## Workflow 2: reel finished (callback)

The render service POSTs to `http://n8n:5678/webhook/reel-v2-done` when a reel ends. That URL is also reachable from the
internet through Caddy, so the callback body is not trusted: the workflow reads only a well-formed `autoReelId` from it,
then asks `GET http://render-v2:8080/auto-reel/<id>` for the real status, builds the video URL from the ID, and sends the
video (or the error) to `CHAT_ID_HERE` only. A fake or unknown ID stops at the lookup (404) and sends nothing.

The video is about 20-30 MB (under Telegram's 50 MB bot limit). A reel takes about 9-12 minutes on the VPS.

## What the render service sends to the callback

```json
{
  "autoReelId": "20261017-091500-a1b2c3",
  "status": "done",
  "step": null,
  "meta": { "chatId": 123456789 },
  "director": { "product": "men's suede loafer", "styles": ["shoes", "real-shop"], "mode": "reference", "imageOrder": [1, 2], "seconds": 10, "reelSeconds": 16 },
  "photos": { "used": 3, "ignored": 1 },
  "generation": { "cached": false, "taskId": "01a1…", "usd": 0.8 },
  "shots": { "usable": [{ "shot": "s01", "seconds": 2.0, "speed": "slow" }], "boundaries": [{ "type": "cut", "time": 2.042 }] },
  "cost": { "usd": 0.8 },
  "result": {
    "videoUrl": "http://render-v2:8080/auto-reel/20261017-091500-a1b2c3/video",
    "previewUrl": "http://render-v2:8080/auto-reel/20261017-091500-a1b2c3/preview",
    "durationSeconds": 16, "sizeBytes": 24405184, "width": 1080, "height": 1920, "fps": 24, "audio": true
  },
  "error": null,
  "warnings": [],
  "timings": { "generate": 15.2, "split": 21.4, "edit": 240.1, "render": 175.3, "post": 52.0, "total": 520.4 }
}
```

On failure: `"status": "failed"`, `"result": null`, `"error": "<plain reason>"`, `cost.usd` = what was spent
(a failed generation counts at its estimate). `GET http://render-v2:8080/auto-reel/<id>` returns the same JSON at any time.
