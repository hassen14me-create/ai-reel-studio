# Deploy plan — post builder on Telegram (branch `post-builder`, checkpoint 3)

> **v2 copy.** Every name and path in this runbook was renamed for v2 (`/opt/render-v2`, `render-v2`, "Reel v2 bot", relay port
> 18679). The numbers in it (versionIds, node counts, hashes, backup file names, the two Al-Hilali calls) are from **v1's** deploy
> of 2026-10-26. v2 has no n8n workflows yet, so a first v2 deploy *creates* them (`POST /workflows`, new bot and Render v2
> credentials) instead of the `PUT` updates shown here. Never run a step of this file against v1's `/opt/render`.

Nothing here has been run. Every VPS or n8n step waits for Hassan's OK in chat, one step at a time, and stops on the
first surprise. Names: VPS `<user>@<vps-host>`, render project `/opt/render-v2` (container
`render-v2`, image `ai-reel-render-v2:1.0.0` = `b310346ff8e3` today), n8n container `n8n-n8n-1`, Reel v2 bot 1
`<reel-v2-bot-1-id>`. The relay (`node tools/n8n-relay.mjs`, started when needed, stopped after) is the only way Claude
touches n8n; commands below marked "laptop" run in `~\ai-reel-studio` (Git Bash).

What changes for Hassan: **nothing, until he sends `/builder`.** The new code runs next to the classic design tools; every
shop starts with the builder switched off.

## 1. Backup export of Reel v2 bot 1 (first, read-only) and how to restore it

```bash
# laptop
node tools/n8n-relay.mjs &                      # keep it running until the end of the deploy
TS=$(date -u +%Y-%m-%dT%H-%M-%S-%3NZ)
BACKUP=render-service/director/n8n/local/backups/reel-bot-1-$TS.json
curl -s http://127.0.0.1:18679/workflows/<reel-v2-bot-1-id> -o "$BACKUP"
node -e "const w=JSON.parse(require('fs').readFileSync('$BACKUP','utf8'));console.log(w.name,'| nodes',w.nodes.length,'| active',w.active,'| versionId',w.versionId)"
node render-service/director/n8n/fill.mjs --restore "$BACKUP" --out render-service/director/n8n/local/restore-bot1.json
```

Expected: `Reel v2 bot 1: Telegram -> agent -> reel | nodes 46 | active true`. Stop if the node count isn't 46 (someone changed
it in n8n) and look at the difference first. Keep `$BACKUP` and `restore-bot1.json` until the deploy has run for a few
days. (Reel v2 bots 2 and 3 are not changed by this deploy.)

**Restore Reel v2 bot 1 (exact steps; any time, whatever went wrong in n8n):**

```bash
# laptop, relay running
curl -s -X PUT http://127.0.0.1:18679/workflows/<reel-v2-bot-1-id> -H "content-type: application/json" \
     --data @render-service/director/n8n/local/restore-bot1.json -o render-service/director/n8n/local/restore-response.json
# check: 46 nodes, active, the published version is the restored one
curl -s http://127.0.0.1:18679/workflows/<reel-v2-bot-1-id> | node -e "const w=JSON.parse(require('fs').readFileSync(0,'utf8'));console.log('nodes',w.nodes.length,'active',w.active,'published == new version',w.activeVersionId===w.versionId)"
```

On the 2026-10-26 update, n8n published the new version by itself when the PUT arrived (the workflow was active: the answer
had `activeVersionId == versionId`), so no `activate` call is needed. Only if the check prints `published == new version
false`, publish it with `POST /workflows/<reel-v2-bot-1-id>/activate` and the body `{"versionId": "<versionId of the PUT answer>"}`,
then check again.

The node ids and the Telegram webhook id are inside the backup, so the bot keeps answering on the same webhook. Read the
check line every time (`published == new version true`), then test with one message to the bot.

## 2. Backups on the VPS (read-only checks first)

```bash
cd /opt/render-v2
docker compose ps && docker exec n8n-n8n-1 wget -qO- http://render-v2:8080/health        # healthy; note the image id
docker compose images                                                                 # expect b310346ff8e3
docker exec render-v2 node -e "fetch('http://127.0.0.1:8080/auto-reel',{headers:{authorization:'Bearer '+process.env.RENDER_TOKEN}}).then(r=>r.text()).then(t=>console.log(t.slice(0,400)))"   # no job running
TS=$(date -u +%Y%m%d%H%M)
mkdir -p backups && tar czf backups/code-$TS.tgz --exclude=./backups --exclude=./data/jobs --exclude=./data/cache --exclude=./data/inbox . && chmod 600 backups/code-$TS.tgz   # code, .env, profiles, sessions
docker tag ai-reel-render-v2:1.0.0 ai-reel-render-v2:pre-posts                              # rollback tag
cp .env backups/env-$TS
```

## 3. The code (replaces everything tracked, so the leftovers of the batch-posts upload go too)

`/opt/render-v2` still holds the batch-posts version of the source (see `PLAN-STAGE2.5.md`). This deploy puts the exact
tracked files of the `post-builder` commit there, nothing else:

```bash
# laptop: the tracked files of this commit only (no data, no node_modules, no test outputs)
git archive --format=tar.gz -o render-service/director/n8n/local/posts.tgz HEAD render-service     # that folder is git-ignored
scp render-service/director/n8n/local/posts.tgz <user>@<vps-host>:/tmp/posts.tgz
# VPS
rm -rf /opt/render-v2-new && mkdir /opt/render-v2-new && tar xzf /tmp/posts.tgz -C /opt/render-v2-new
rsync -a --delete --dry-run -i --exclude data --exclude .env --exclude backups --exclude node_modules /opt/render-v2-new/render-service/ /opt/render-v2/
```

Show Hassan the dry-run list (files added, changed, and the ones deleted: the batch-posts leftovers). If `rsync` is not
installed, don't install it: Claude lists the files to delete and uses `cp -a` after his OK. Only after his OK:

```bash
rsync -a --delete --exclude data --exclude .env --exclude backups --exclude node_modules /opt/render-v2-new/render-service/ /opt/render-v2/
rm -rf /opt/render-v2-new /tmp/posts.tgz       # the copies of the upload only
```

## 4. Build, start, check (the render queue idle)

```bash
cd /opt/render-v2 && docker compose build && docker compose up -d
docker compose ps && docker exec n8n-n8n-1 wget -qO- http://render-v2:8080/health
docker exec render-v2 node bin/api.mjs GET /pieces | head -5               # HTTP 200, the catalogue
docker exec render-v2 node bin/api.mjs GET /profiles                       # the same shops as before
docker exec render-v2 node bin/api.mjs GET /sessions/tg-<Hassan's chat id> # "postBuilder": false, brief says "Post builder: off"
```

Expected: nothing visible has changed (Reel v2 bot 1 is still the old one, and every shop's switch is off). Stop here if
anything differs; rollback is step 8d.

## 5. The two Al-Hilali profile calls (live profile data; check the shop id first)

```bash
docker exec render-v2 node bin/api.mjs GET /profiles/s1 | head -30         # confirm s1 is «الهلالي»; note its "type" and whether it has a "brand"
# laptop: the brand Hassan approved (test-inputs/hilali/brand.json, git-ignored) + the size defaults
node -e "const b=require('./test-inputs/hilali/brand.json');b.sizeLabel='المقاس';b.sizes=['S','M','L','XL'];require('fs').writeFileSync('render-service/director/n8n/local/brand-deploy.json',JSON.stringify({brand:b}))"
scp render-service/director/n8n/local/brand-deploy.json <user>@<vps-host>:/opt/render-v2/data/inbox/brand-deploy.json
# VPS
docker exec render-v2 node bin/api.mjs POST /profiles/save '{"shop":"s1","fields":{"type":"ملابس رجالية"},"sourceText":"نوع المحل ملابس رجالية"}'
docker exec render-v2 node bin/api.mjs PUT /profiles/s1/brand @brand-deploy.json
docker exec render-v2 node bin/api.mjs GET /profiles/s1 | grep -E '"type"|sizeLabel|"sizes"|currency'
rm /opt/render-v2/data/inbox/brand-deploy.json
```

Result: product type «ملابس رجالية», default size label «المقاس» with S/M/L/XL, brand navy/gold, Tajawal + Cinzel, د.ع,
thousands separators, western digits. Every profile save keeps the last 30 versions in `data/profiles/s1/history/`, so
the earlier profile can also be copied back from there. Undo by call: `PUT /profiles/s1/brand {"brand": null}` and
`POST /profiles/save` with the old `type` noted above. The shop's logo must exist for the `logo` piece (the profile
already has one if `GET /profiles/s1` shows `"logo"`; if not, Hassan sends it with the caption «شعار الهلالي» first).

## 6. Reel v2 bot 1 in n8n (53 nodes: +7; Hassan's OK, this publishes a live workflow)

```bash
# laptop, relay running; $BACKUP from step 1 is the live state
node render-service/director/n8n/fill.mjs --live "$BACKUP" --out render-service/director/n8n/local/update-bot1.json
```

It prints what it will do. Expected: `kept 46 ... changed: Route, AI Agent`, `added 7: Switch builder, Reply switch,
post_new, post_edit, save_background, Document?, Send outbox document`, `removed 0`. Stop if the numbers differ.
Then, with Hassan's OK, the same two calls as the restore, with the update body:

```bash
curl -s -X PUT http://127.0.0.1:18679/workflows/<reel-v2-bot-1-id> -H "content-type: application/json" \
     --data @render-service/director/n8n/local/update-bot1.json -o render-service/director/n8n/local/update-response.json
curl -s http://127.0.0.1:18679/workflows/<reel-v2-bot-1-id> | node -e "const w=JSON.parse(require('fs').readFileSync(0,'utf8'));console.log('nodes',w.nodes.length,'active',w.active,'published == new version',w.activeVersionId===w.versionId)"
```

Expected `nodes 53 active true published == new version true` (run on 2026-10-26: 53 nodes, version `c18862e5-5ac2-46be-ae07-33834180f66d`, all 46 old node ids, the webhook id, the credentials and Reel v2 bots 2 and 3 unchanged). Then one plain message to the bot («هلا») to see the agent answer as
before. Nothing else in n8n is touched (Reel v2 bots 2 and 3, the WhatsApp and secretary bots, every credential).

## 7. Switch on for Al-Hilali, and Hassan's live test

In Telegram, with «الهلالي» active: `/builder`. The bot answers «✅ «الهلالي» هسه يشتغل بالطريقة الجديدة …». Then:
1. A product photo with a caption, e.g. «سوي بوست، السعر 7500» → a file and the Instagram caption arrive after a short reply.
2. «كبر السعر», «حرك البادج فوك يمين», «رجعها», «حولها ستوري» (a new story from the same post), «غير الخلفية» with a
   background photo he sends, «احفظها خلفية باسم …».
3. «سوي ستوري» in a new request → a story at once.
4. `/classic` → the next request is designed the old way (design_post); `/builder` → back.

## 8. Rollback, fastest first (each one is enough on its own for the problem it names)

- **a. The builder misbehaves in chat → `/classic`** (seconds, no deploy; the shop works exactly as before; its data stays).
- **b. The builder breaks the server → off for everyone:** `cp /opt/render-v2/.env /opt/render-v2/backups/env-$(date -u +%Y%m%d%H%M)`,
  add the line `POST_BUILDER=off` to `/opt/render-v2/.env`, `cd /opt/render-v2 && docker compose up -d` (only the render
  container restarts). `/pieces` and `/posts` answer 503 with an Arabic line, the briefs say off, classic designs keep working.
- **c. The new Reel v2 bot 1 misbehaves →** restore it from the step-1 backup (the restore steps above).
- **d. The new render image misbehaves →** `docker tag ai-reel-render-v2:pre-posts ai-reel-render-v2:1.0.0 && cd /opt/render-v2 && docker compose up -d`
  (no build), then, only if the source files matter, unpack `backups/code-<ts>.tgz` over `/opt/render-v2`. If Reel v2 bot 1 was
  already updated, restore it too (c): the old workflow with the old service is the combination that ran before.
- **e. The profile data →** the two calls in step 5 have their undo there; the profile history keeps the earlier files.

## What was tested on the laptop (no VPS contact)

Unit, `test/posts-mock.mjs` (the switch, `POST_BUILDER=off`, backgrounds, «ستوري», resize, outbox, n8n-shaped requests),
`test/n8n-workflows-check.mjs`, `test/unit/n8n-fill.test.mjs`, and the fill/restore bodies rehearsed against the local copy
of the live workflow (kept 46, changed Route and AI Agent, added 7). Not tested: the real Groq agent and a real Telegram
round trip; the first live messages in step 7 are that test. Not changed: `MAX_DAILY_SPEND_USD` (stays 0), anything paid,
Reel v2 bots 2 and 3.
