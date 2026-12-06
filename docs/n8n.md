# The product in n8n: the RS workflows

A food shop sends dish photos on Telegram, chats with an AI agent, approves a card, and gets a 9:16 promo video. n8n runs the conversation on this laptop (`N8N_URL`, behind the Tailscale Funnel), the render service (`docs/api.md`) does what n8n cannot, Supabase keeps the data, fal makes the images.

Telegram is temporary. Only **RS Inbound** (in), **RS Send** (out) and **RS Error** (out) know it; a test fails if another workflow gets a Telegram node. Everything else works on the channel-neutral event `{shop_id, order_id, text, photos[], button, event, note}` and the channel-neutral message `{shop_id, order_id, text, images[{path, url}], buttons[{label, action, order_id, version}], video_path}`.

## The workflows

| Workflow | What it does | Credentials |
|---|---|---|
| **RS Inbound** | Telegram trigger -> neutral event. **First the allow-list:** a chat not in `allowed_chats` gets one polite line an hour, a row in `blocked_chats`, and nothing else (no shop, no agent, no fal). Then finds or makes the shop, keeps one open order, saves the message (a repeated update is dropped), downloads photos (largest size; images sent as files too) into `data/media/<shop_id>/`. An album waits 4 s and only its last update goes on, so the shop gets one reply. Buttons: Make it -> RS Approve; Approve under a video -> delivered; either Change -> back to draft, then RS Agent with the context; anything else -> RS Agent. | RS Telegram, RS Supabase, RS Render |
| **RS Agent** | The AI Agent: Groq `openai/gpt-oss-120b`, temperature 0.6, Postgres chat memory by shop, 2 minute timeout. After its turn: nothing more if a card went out, not the same reply twice, and no reply is an error. | RS Groq, RS Supabase |
| **RS Tools** | The agent's seven tools in one sub-workflow: `check_photos`, `check_text`, `get_catalogue` (cached an hour), `shop_profile_get`, `shop_profile_set`, `make_images`, `show_card`. | RS Supabase, RS Render |
| **RS Images** | Started by `make_images`, without waiting (images outlast an agent turn). One scene per photo, on a scene different from the shop's last video; side and top-down angles only when the shop sent one photo; a photo fal failed on gets the cut-out frame from `POST /cutout`. Then calls RS Agent with `images_ready` or `images_failed`. | RS Supabase, RS Render |
| **RS fal Image** | One image through fal's queue: reserve a place under the shop's daily cap, submit, poll every 6 s (4 minutes at most), save the file, put the cost on the reserved `cost_log` row. Never throws: it answers `{ok: false}` (a capped call too, and nothing is sent to fal). | RS fal, RS Supabase |
| **RS Approve** | Code only. The button's order and card version must match the latest card and nothing may have changed since (one atomic update, so a double tap cannot start two renders); then status approved, RS Production without waiting, and a message. Otherwise: a video on its way is said so, a finished one is left alone, any other gets the newest card again as a new version. | RS Supabase |
| **RS Production** | `POST /render` with the card's exact strings and images, look `photo`, kind from the image count; polls every 20 s; a Groq vision model reviews the 4 key frames (`qwen/qwen3.8-27b`); on a fail one re-render with another hook, then it goes out anyway and is logged; sends the video with its buttons; status sent. 20 minute timeout. A render that fails puts the order back to `card_shown`, so the same button works again. | RS Render, RS Groq, RS Supabase |
| **RS Send** | The only way out to a shop. Text, one image, an album, or a video, with two buttons or none. | RS Telegram, RS Supabase |
| **RS Error** | The error workflow of all the others. Every run is logged in `error_log`; one failure is told once (see "One alert per failure"): Hassan gets the workflow, the step and the error (chat <TELEGRAM_CHAT_ID>), the shop one polite line in its language, never the error's text. | RS Telegram, RS Supabase |

## Order status

`draft -> card_shown -> approved -> rendering -> sent -> delivered`. A Change button goes back to `draft`. Each card shown is a new `card_version`; the buttons carry it, so an old card cannot approve anything. What renders is what the card showed: `orders.card_strings` and `orders.card_images`, never the latest photos.

## Rules enforced in code, not left to the agent

- **Numbers.** Every number on a card (and in the agent's line, and in a saved profile) must be in the shop's own messages for that order or in its profile, written the same way: `15,000` is not `15000`, `١٥` is not `15`, and `51000` does not pass because `15000` was typed. This is stricter than comparing digit by digit. A refused card tells the agent to ask the shop.
- **Card.** Required words, images that exist, and `POST /text/check` on every string, again inside `show_card`.
- **Regenerations.** At most 2 per order, in one atomic update, and a second start while images are running is refused.
- **Language of code's own messages.** `shops.language` (`ar-iq`, `ar`, `en`): from the words (Arabic letters; at least two Latin words), and the agent can set the dialect.

## Who may use the bot

Only a chat in `allowed_chats` reaches a shop, the agent, a photo download or fal; every road in RS Inbound passes that check (a test proves it). Add a shop, in the Supabase SQL editor:

```sql
insert into allowed_chats (channel, external_id, note) values ('telegram', '<the chat id>', '<the shop name>');
```

To take one away, delete the row (`delete from allowed_chats where channel = 'telegram' and external_id = '<the chat id>';`). It takes effect on the shop's next message; work already started finishes. Chat ids start as <TELEGRAM_CHAT_ID> (Hassan). A chat that is turned away gets one line an hour (English if it wrote English, else Iraqi Arabic: it does not say why), and a row in `blocked_chats` with its name and how often it tried, so `select * from blocked_chats order by last_seen desc;` shows whom to add. The shop's own chat id is what Telegram shows as `chat.id` (for a private chat it is the user's id); a shop can get it from a bot such as @userinfobot.

## The daily cap on images

`shops.fal_daily_cap` (default 10) is how many fal image calls a shop may make a day; the day turns at midnight Baghdad time, like the render service's spend cap. Two guards: `make_images` is refused before anything starts when the shop's calls today plus this order's photos would pass the cap (the agent is told, with no number, to say politely that more can be made tomorrow), and every single call in RS fal Image first takes a place in `cost_log` in one statement, so two images started together cannot both take the last one. A failed call keeps its place (fal may have billed it). Change one shop: `update shops set fal_daily_cap = 20 where id = '<shop id>';`.

## One alert per failure

One failure shows up more than once: a step fails, and so does every workflow waiting for it, and n8n runs RS Error for each. RS Error logs every run, but alerts only the first one in two minutes for the same shop (or for the same text, when no shop is known), decided by one atomic insert into `error_dedupe`. The first run is the deepest, so the alert names the real step. Every workflow writes its shop and order into `exec_context` first, so RS Error knows the shop. Two different problems for one shop inside two minutes become one alert; `error_log` still has both. If the dedupe itself breaks, the alert goes out anyway.

## Where things differ from the brief, and why

- **The card is two messages when it has an album.** Telegram cannot put buttons on an album, so the album goes first and the text with the buttons right under it. One image is a true single message.
- **Albums need public urls.** n8n's Telegram node sends albums by url or file id only, so the album uses fal's image urls. Backup frames have no url, so they go one by one.
- **Two small render-service additions beyond the key frames.** `POST /media/folder`, because n8n's file node cannot make a folder, and `POST /photos/fit`, because fal refuses a side over 2048 px and photos sent as files are often bigger or sideways.
- **`enable_prompt_expansion: false`** on fal, so the prompts stay word for word.
- **Cost.** fal returns no cost and the page does not say which tier 1080x1920 is ($0.04 at 1K, $0.075 at 2K), so `cost_log` holds $0.075 per image with `estimated = true`. A failed call is logged at 0.
- **A shop is made on its first allowed message.** The shop's name starts empty, so the agent asks for it.

## Data

Tables `shops`, `photos`, `orders`, `videos`, `cost_log` were built by hand; `supabase/migrations/20261103200000_rs_n8n.sql` adds columns to them and the tables `messages`, `exec_context`, `error_log`, `cache`, `chat_memory`; `20261103210000_rs_allowlist_cap_dedupe.sql` adds `allowed_chats`, `blocked_chats`, `error_dedupe` and `shops.fal_daily_cap`. They only add. `error_log` also holds `level = 'fal'` (a fal failure, which the shop never sees as an error) and `level = 'review'` (a video sent after failing its second review).

## Building and deploying

The JSON in `n8n/workflows/` is an export; the source is `n8n/flows.mjs`, `n8n/code/` (Code node bodies) and `n8n/prompt/agent-system.md`.

**Before deploying:** replace `<PROJECT_ROOT>` in `n8n/lib.mjs` and in `n8n/workflows/*.json` with the absolute path of your clone (for example `C:/path/to/ai-reel-studio`).

```bash
node --test n8n/test/flows.test.mjs
```

```bash
node n8n/deploy.mjs --check
```

```bash
node n8n/deploy.mjs
```

`--check` builds and says which credentials are missing. A plain deploy creates or updates, activates and exports; it stops if a credential is missing. `--save` updates without activating. It only ever touches workflows named `RS ...`.

n8n needs `N8N_RESTRICT_FILE_ACCESS_TO` to hold the media folder (a User variable, already set). The render service must be running (`ReelV2Service`), and restarted after a change to its code.

## Running n8n: the scheduled task `ReelV2N8n`

n8n runs under its own scheduled task, the same pattern as `ReelV2Service`: starts at your logon, no time limit. The task scheduler does not start it again when n8n dies on its own (it ended once with code 0xC000013A, "Ctrl+C", while nobody was at the keyboard, and stayed down for a while: a Make it press in that time never arrived), so the launcher does: if n8n stops with an error code it is started again after 5 seconds, up to 5 starts in 10 minutes; a clean exit, or Stop-ScheduledTask, ends it for good. `n8n/service/launcher.ps1` starts `node ...\n8n\bin\n8n start` and keeps one copy: a second launcher exits with code 3 (named mutex, and the n8n port in use). n8n lives in a Windows job object, so when the launcher ends, even killed hard, n8n and its task runner end with it. Its settings are the Windows User variables `N8N_*` (not `N8N_API_KEY` and `N8N_URL`), `WEBHOOK_URL`, `GENERIC_TIMEZONE`, `DB_*`, `EXECUTIONS_*`, `NODES_*`, `NODE_FUNCTION_*`, read at every start (a change needs only a restart of the task). Logs: `~\.n8n\launcher-logs\n8n-<date>.out.log` and `.err.log`.

```powershell
powershell -ExecutionPolicy Bypass -File n8n\service\install-task.ps1
Start-ScheduledTask -TaskName ReelV2N8n
Stop-ScheduledTask -TaskName ReelV2N8n
powershell -ExecutionPolicy Bypass -File n8n\service\uninstall-task.ps1
```

The Tailscale Funnel (`https://<your-public-n8n-host>` to `127.0.0.1:5678`) is set with `tailscale funnel --bg 5678`, which Tailscale keeps across restarts and reboots. If Telegram stops reaching n8n, check `tailscale funnel status` first. The laptop must be awake and logged in: the task starts at logon, not at boot.

**The Telegram webhook guard** (`n8n/service/webhook-guard.mjs`, started by the launcher with every start of n8n). A press that never reached n8n happened once because Telegram's registered webhook was stale while n8n believed it was fine (the trigger's `checkExists` only compares the URL). The guard waits for n8n, then asks Telegram `getWebhookInfo` at the start and every hour: if there is no webhook, it points anywhere but RS Inbound's `/webhook/<webhookId>/webhook` (on n8n's `WEBHOOK_URL`), or Telegram reports a delivery error from the last 30 minutes, it deactivates and activates RS Inbound through the n8n API (n8n deletes the webhook on deactivation and sets it on activation), checks again, and tells Hassan in Arabic whether it healed or not (the same kind of problem at most once in 6 hours, `~\.n8n\webhook-guard-state.json`). It needs the bot's token, which n8n keeps encrypted and Claude never reads: **put the token on one line in `~\.rs-telegram-token`** (Notepad saves it as `.rs-telegram-token.txt`; that name is read too) (or the User variable `RS_TELEGRAM_TOKEN` for a run by hand). Without it the guard writes "cannot check Telegram" in its log (`~\.n8n\launcher-logs\webhook-guard-<date>.out.log`) and looks again every round, so creating the file is enough. Test: `node --test n8n/test/webhook-guard.test.mjs` (a fake Telegram and a fake n8n). Live, by hand (with `N8N_URL`, `N8N_API_KEY`, `WEBHOOK_URL` in the environment): `node n8n/service/webhook-guard.mjs --once` logs the host Telegram points at, the pending count and the last error; `--test-heal` is the one-off proof that healing works: it deletes the webhook on Telegram first (pending updates are kept), then runs the normal check-and-heal, sending no alert and writing no alert memory (checked live on 2026-11-06: deleted, healed in about 10 s, back on the Funnel URL).

## What the shop sees and says (2026-11-06)

The shop owner no longer writes, sees or approves on-screen words. The agent asks only for what it cannot know: the shop's name (from the profile when it is there) and, only if the shop wants them, the facts it gives (price, offer, address, phone, delivery, hours). `show_card` takes the shop name and those facts, never a line of the agent's own; the card is just the images and the Make it button with one fixed line («هذي الصور. أسوي الفيديو؟»). `check_text` remains for the shop's own facts and for any headline, tagline or button text the shop dictates itself (passed exactly). RS Production sends the render `copy` without headline or button text, with `choices.variety` (the shop's earlier videos, counted in the Start query) and `choices.language`; the render service's director writes the dish name, headline, tagline, button text and ingredient labels from the playbook (`docs/multishot-design.md`).

## How to test

**Free: a text message.** Open the bot and press Start first: until then Telegram answers `chat not found`, for replies and for error alerts alike. Then send it any text. In the n8n executions: RS Inbound, then RS Agent, then RS Send, and a reply in Telegram.

**Free: the allow-list.** Write to the bot from an account that is not in `allowed_chats`: one polite line, nothing else, and a row in `blocked_chats`; a second message within the hour gets no line.

**Free: an error.** Stop `ReelV2Service`, ask the bot something that needs a check, start it again. A tool failure reaches the agent as a failure, and it must say so rather than claim success. A failure that cannot be delivered (the Telegram send itself) shows the alert once: two `RS Error` executions, and only the first has `Tell Hassan`.

**Free, without Telegram: a fake update.** An update can be posted to the live trigger, `POST $N8N_URL/webhook/<the trigger's webhookId>/webhook` with the header `x-telegram-bot-api-secret-token: <workflow id>_<trigger node id>` (both are in `n8n/workflows/rs-inbound.json`), and the body of a Telegram update. Replies to a made-up chat end in `chat not found`, which is fine for checking what ran. Git Bash turns a text that starts with `/` into a path: set `MSYS_NO_PATHCONV=1`.

**Paid, a few cents an image: photos to card.** Send one dish photo with the shop name, headline and button text. Expect `check_photos`, a short "wait a moment", then RS Images, then a card with three images. Check `cost_log`. Then try a price the shop never typed: the card must be refused.

**Free once the images exist: card to video.** Press Make it. Expect the "being made" message, a render of 3 to 7 minutes, then the video with its buttons. Press Make it twice quickly: only one render. Change something on the card, then press the old card's Make it: the newest card comes back.

**An album.** Send several photos at once: one reply.

**Paid, to see the backup look.** Break the `RS fal` key on purpose: the card must arrive with the cut-out frames, and `error_log` must hold `level = 'fal'` rows.

## What went wrong in the first live test, and what stops it now (2026-11-04, 01:22 to 01:33 Baghdad)

- **The card never arrived: `mediaItems.media is not iterable`, in RS Send, node Send Album.** The Telegram node's album list was given as one expression; the node wants its pictures as fixed items. RS Send now has one `Send Album` node per size (2 to 6 pictures), each holding exactly its pictures. The first real card went out through it: three pictures as one album, then the text with its two buttons.
- **A failing step cost money.** `show_card` failed, so the agent called `make_images` again, twice: nine fal calls instead of three. `make_images` now makes images again only if the shop wrote or sent something after the last ones (`asked_again` in the Start Images query), and the agent's prompt says never to regenerate because another tool failed. The two retries counted against the cap of two regenerations per order.
- **The alert never reached Hassan.** It went to chat <TELEGRAM_CHAT_ID>, which Telegram answers with `chat not found`; the chat that writes to the bot is <TELEGRAM_CHAT_ID>, now the alert chat (`ADMIN_CHAT` in `n8n/flows.mjs`). <TELEGRAM_CHAT_ID> is still in `allowed_chats`.
- **The agent answered in English with a numbered list.** The language was whatever the last message with words had been (a photo has none, and the shop had asked one English question), and the prompt did not forbid lists firmly enough. Now the code works out `reply_language` for every turn (the language of the latest words; for a photo or a button, the language the shop mostly wrote in over its last messages; Arabic on a tie) and puts it in the context; the prompt forbids lists and plurals; and the code checks the reply: a list, several questions, the wrong language or a plural is asked for again once (when the first pass only read things), and then tidied to its first question.
- **The first Make it press was refused twice over by the render service.** (1) `mixed_categories`: no pack was named, so the service read each of the three made pictures on its own, and two came out `grill` and one `home`. RS Production now always names the pack: the shop's own, else the style the vision step saw in the shop's original photo, else `home`. (2) `no_valid_storyboard`: fal answered the request for 1080 x 1920 with 1072 x 1920 (the model works in steps of 16), and the video engine's camera needs a picture 1080 px wide or more (`zoom: 1.0-1.44 for this photo`). RS fal Image now asks for 1088 x 1920. Planning the same three pictures offline, as the service does: 1072 refused, 1088 planned, 1152 refused again (more zoom allowed does not mean a plan fits, the director's candidates are not clamped to it), so 1088 is a measured choice, not a safe rule: another dish may still be refused, and the refusal reaches the shop as the polite error line and Hassan as an alert. This order's three pictures were enlarged by 1.5 percent to 1088 by hand (`*-w1088.jpg` beside the originals, and the paths in `photos` and `orders.card_images`).
- **The width is now the render service's job, not fal's.** Because the director's plan fits some widths and refuses their neighbours (offline, one dish: 1000, 1080, 1088, 1120, 1200 and 1280 planned; 1040, 1072, 1100 and 1152 refused), `POST /render` makes every picture close to 9:16 (within 8 percent, at least 960 px wide) exactly 1080 x 1920 before planning: scaled to cover, the excess cropped from the middle, into a copy in the job's folder (see `docs/api.md`). The same dish at 1040, 1072, 1088, 1100 and 1152 wide all plan after it. A 3:4 photo, a small one or a landscape one goes through unchanged. The fal request stays 1088 x 1920 so the copy is a 0.7 percent scale, not an enlargement.
- **A press that never arrived (Nov 4, 04:02), and what the re-run showed (Nov 5).** n8n recorded no execution at all for the press: no RS Inbound, RS Approve, RS Production, no render job, no reviewer, no RS Send, no error and no cost. The token was valid, n8n answered, and the public address answered from outside, so the update never reached n8n; what Telegram holds for the bot's webhook cannot be read without the bot token, so the reason is not known (n8n had been down for stretches that night, once ending with `0xC000013A`, and had answered 503 for ten minutes while the test suite ran). The trigger only re-registers its address with Telegram when that address is missing, so the webhook was deleted and set again (deactivate, then activate RS Inbound). The same press, posted to the public address, then ran the whole path: Approve, a render (545 s), the review, and the video in Telegram with its two buttons.
- **The review had never worked.** The vision model takes at most 3 pictures a call; the reviewer sent 4 and got HTTP 400, which `Reviewer` (continue on error) turned into "no verdict", so every video would have gone out unreviewed. The frames now go two at a time, one request per pair, and the answers are put together (any pair saying false fails the video; a call that failed counts neither way).
- **To check the Telegram side after any silence:** press a button under a video or send the bot a word, then look at the executions in n8n (RS Inbound) or at `select max(created_at) from messages where role = 'shop'`.
