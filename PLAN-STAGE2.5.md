# Plan — current state, open items, next steps (updated 2026-10-26)

Finished history (Stage 2.5 A1 design, feature E/F/G, template slots, typed numbers, full photo set) is in
`PLAN-ARCHIVE.md`. Read it only when Hassan asks about something old.

**Rules that stay:** no paid calls; the spend cap stays 0; keys never in chat; ask before every VPS step; back up before
changing; commit locally, no push. n8n only through `tools/n8n-relay.mjs` (start when needed, stop when done; the key
lives only in `~\.n8n-api-key` and is never read by Claude; only "Reel bot" workflows can change; a delete
needs Hassan's OK for that exact workflow and `?confirm=<id>`; never touch other workflows (WhatsApp and secretary bots
are live) or any credential; ask before activating). Mock only until Hassan's paid test. Laptop: onnxruntime needs the
MSVC runtime, so signed DLL copies from OneDrive sit in `render-service/node_modules/onnxruntime-node/bin/napi-v6/win32/x64`
(git-ignored); the ISNet model is in `~\.rembg\models\isnet-general-use`.

## Live on the VPS (verified 2026-10-26)

Render image `ai-reel-render:1.0.0` = `084525821bea` (also tagged `posts`), built from commit `0be4b2c`. Every file of
`src/`, `bin/`, `templates/`, `director/`, `agent-skills/` and `package*.json` in `main` has the same sha256 as in the
running container. Rollback tags: `pre-posts` = `b310346ff8e3` (the image before the post builder, also `pre-batch`),
`pre-fullset` d2d93231d25c, `pre-typed` 3731a6fdb811, `pre-slots` 7cdd6c2dc952, `pre-profiles` f70a5172344a,
`pre-placement` da366d178e58, `pre-edges` c6eade05b4f2, `pre-cutout` b82862c6ed1c, `pre-design` f74ff27aa683,
`pre-v1` 62869b30a3bd.

- Render service: `/auto-reel`, `/design` (sandboxed HTML -> PNG, cut-outs colour-matched to one background photo),
  `/cutout` (ISNet on the CPU; `seeThrough` > 0.2 -> warning), `/skills` (design-post, instagram-caption, post-builder),
  client profiles (logo, templates with free area and slots, brand, saved backgrounds, aliases, phone), captions, photo
  sets (max 10, the oldest product photo is dropped on the 11th), the post builder (`/pieces`, `/posts`).
- n8n, all published, built by `render-service/director/n8n/build.mjs`, checked by `test/n8n-workflows-check.mjs`:
  Reel bot 1 `dh43wrKdHt6F9BNJ` (53 nodes, version `c18862e5-5ac2-46be-ae07-33834180f66d`; the agent: Groq
  `qwen/qwen3.8-27b`; tools photo_count, clear_photos, read_skill, cut_out, design_post, design_template, post_new,
  post_edit, save_background, shop tools, test_plan, start_reel behind the Confirm approval; `/classic` and `/builder`
  are routed before the agent), Reel bot 2 `wjMgSlOFLgkB1O88` (callback), Reel bot 3 `bLB88UNxof4WwdJv` (design helper).
- Profile s1 «الهلالي»: type «ملابس رجالية», brand with the size defaults «المقاس» S/M/L/XL, two templates, **no logo saved
  yet**. The post builder switch is **off** for s1 (and for every shop).
- **Spend cap: `MAX_DAILY_SPEND_USD=0`** in /opt/render/.env. It stays 0 until Hassan says otherwise.
- Bot messages to Hassan are Arabic only; numbers in designs and captions must be exactly as Hassan typed them.
- Backups made for the 2026-10-26 deploy: Reel bot 1 export `director/n8n/local/backups/reel-bot-1-2026-10-26T00-41-35-112Z.json`
  (46 nodes, versionId `1f8a36e2-761a-4290-ab6f-44d6878b864b`); on the VPS `/opt/render/backups/code-202610260212.tgz`,
  `env-202610260212`, `profile-s1-202610260223.json`. Leftovers waiting for Hassan's OK to delete: `/opt/render-new`,
  `/tmp/posts.tgz`, `/opt/render/.env.bak-202610140057`, the empty `templates/product-reel-v1/assets/src/`.

## Branches (all local, nothing pushed)

- `main` = what is live. Fast-forwarded to `post-builder` on 2026-10-26 (no conflicts): tip `ebb8c43`, whose code is
  `0be4b2c` (the deployed commit) plus one docs-only commit. `3fe1a6b`, the previous live commit, is an ancestor.
- `post-builder` — merged into `main`; the branch only points at the same commit now.
  - Checkpoint 1 (ef14777, e6cf6e4): brand, logo extraction, piece library, placement engine, sample sheets.
  - Checkpoint 2: layered posts (`src/posts.js`, `src/post-routes.js`), one-layer edits, undo, saved backgrounds, digit
    guard, shop size defaults; the product is never cropped (whole cut-out inside the content box, stories too) and a piece
    never covers what is printed on a saved background. See `render-service/README.md` "Layered posts".
  - Checkpoint 3: the builder runs **next to** the classic design tools. Reel bot 1 (46 -> 53 nodes) gets `post_new`,
    `post_edit`, `save_background`, the commands `/classic` and `/builder` and a file branch in the outbox; the service
    queues the finished PNG (as a file) and its caption. Per-shop switch (`profile.postBuilder`, off by default), server
    flag `POST_BUILDER=off`. Defaults: his background photo, else the shop's saved one, else navy; «ستوري» makes a story;
    «حولها ستوري» is a new post. Skill `post-builder`. Deploy tooling: `director/n8n/fill.mjs`, `bin/api.mjs`.
  - **Deployed 2026-10-26**, steps 1-6 of `DEPLOY-POST-BUILDER.md`, each with Hassan's OK. Tests before the deploy: unit
    123, posts-mock 47, n8n check 13, profiles-mock 24, design-mock 43, auto-reel-mock, stage2-mock, reel-shots-mock,
    scenes-check, recipe-check all pass; crop check on a real wide jacket and a long shoe: whole inside in 12 of 12 (a wide
    item in a story fills the width but only 31% of the area). The agent's prompt grew by about 4,000 characters.
  - Checked live after the deploy: classic mode in 4 n8n executions (902, 904, 906, 908): Session said
    `postBuilder: false`, none of the new nodes ran, no Groq error or limit; in 904 the agent reused an old price and the
    service guard refused it. **The builder itself (`/builder`, `post_new`, `post_edit`) has not been tested live.**
- `batch-posts` — batch posts (10 photos -> 10 posts + captions, `POST /batches`, Reel bot 4). Built and tested
  (unit 98, batch-mock 24, profiles-mock 27, design-mock 43, n8n check 13 groups), **not deployed** (Hassan's decision),
  not merged. Checked 2026-10-26: the VPS source holds no batch-posts files (the earlier note that it did was wrong).
  Before a later deploy: `GROQ_API_KEY` in `/opt/render/.env`, Groq's limit shared with the agent, header auth on the
  webhooks of Reel bots 2 and 4, Reel bot 4 created inactive and activated only on Hassan's OK.

## Open items

1. **Reel mode A2** — waits for Hassan's paid test of A1 (`bin/reel-shots.mjs`, about $3, `--budget 3`): he picks the
   provider (MiniMax direct or fal), supplies prompt files in `test-inputs/` and photos. Then `src/library.js`,
   `src/reelshots.js`, `POST /shots`, reuse, retention, scenarios R1–R13. Part B (assembler that builds reels from
   library shots + free blocks) is plan only. Details: `PLAN-ARCHIVE.md`.
2. **Free test 4 of the n8n agent**: start a reel, press ❌ Cancel, confirm from the execution that `start_reel` never
   ran. Before the first paid reel.
3. **45 MB limit**: at 12 Mbps reels longer than ~28 s pass 45 MB (the size guard re-encodes smaller). Stage 3 looks at
   a self-hosted Telegram Bot API server.
4. **Reels safe zone**: product-reel-v1's word hits sit at y 1210–1510 px, mostly in the bottom ~35% that Reels/TikTok
   cover (safe box x 65–1015, y 270–1250 on 1080x1920). Fix in part B's text blocks.
5. **Dark products on dark backgrounds**: ISNet leaves them partly see-through (67–73% for dark shoes). The service
   warns above 20%; shops should photograph products on a light, plain background.
6. **True peak**: the VPS render of food-test1 measured -0.5 dBTP against the -1 target (not clipping).
   `normalizeFinal` (src/audio.js) stops after 4 attempts. Fix during the edit-style rebuild.
7. **Hassan's live checks still open**: slots on his template after the 2026-10-23 fixes, "a question gets no design".
8. Music in client videos must be licensed; MiniMax commercial-use terms still wait for MiniMax's written answer.

## Next steps

1. Hassan sends the s1 logo (caption «شعار الهلالي»), then `/builder`, and tests a new post, an edit, undo, a story,
   `/classic` and `/builder` again; Claude reads each n8n execution and reports what the agent actually did.
2. After that is verified: delete the VPS leftovers listed above (needs Hassan's OK per item).
3. Free test 4 before the first paid reel; then decide on `batch-posts` and reel mode A2 after the paid test.
