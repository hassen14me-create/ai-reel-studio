# AI Reel Studio

A "content done for you" service for local food shops in Basra, Iraq. A shop owner sends dish photos on Telegram and chats with an AI agent;
the system plans and renders a 9:16 promo reel (Arabic text, synthesized music) and sends it back in the chat. Today it is the founder's own
operator console, not a client-facing product.

I designed and built this system myself and used AI while building it to move faster.

**Status (2026-11-14): paused.** The fixed engine works, but its videos look flat. The code-writing harness (`harness/`), where a model writes the
whole render script and is shown one gold example, produced videos that looked better. Nothing is deployed: it all runs on one Windows laptop.

## Architecture

1. **Telegram**: the shop owner's chat. Only chats listed in the Supabase table `allowed_chats` reach the agent (`docs/n8n.md`).
2. **n8n workflows `RS ...`** (Inbound, Agent, Tools, Images, fal Image, Approve, Production, Send, Error) are **generated from code**:
   `n8n/flows.mjs` + `n8n/lib.mjs` build them, `n8n/deploy.mjs` pushes them, `n8n/workflows/` holds the exported JSON. n8n runs as the scheduled task `ReelV2N8n`.
3. **The agent** is a Groq model with 7 tools (photo and text checks, catalogue, shop profile, make images, show card); a Groq vision model reviews key frames.
4. **Supabase** holds shops, photos, orders, videos, cost log, chat memory and the allow-list; schema changes are add-only in `supabase/migrations/`.
5. **fal** makes the scene images (paid, capped per shop per day).
6. **Render service** (`render-service/`): the Python storyboard engine (`python/storyboard`, `python/studio`) runs as a local HTTP service
   (`ReelV2Service`, `127.0.0.1:8765`) that n8n calls; it draws every frame with skia + ffmpeg. The Node parts (`src/`, `bin/`) are the older v1 pipeline.
7. **The director** plans each video: the AI plan is checked and repaired in code, never invents a fact or a claim, and follows `playbook.md`, which the founder edits in plain words.
8. **Storyboard versions 6 to 8** add the opening clip, callouts, effects (grade, backdrops, light sweep, camera chain) and opt-in 3D camera moves (layers, turntable).
9. **The harness** (`harness/`): an OpenRouter model writes the render script for a dish, a free gate (`checks.py`, `video_measure.py`) checks it, and failures go back to the model.
10. **Spikes** (`spikes/3d-camera/`): depth parallax and a turntable on food photos, local only; the two useful moves were then built into the engine.

## Secrets

**Secrets live outside the repo**: key files in the home folder (`~/.rs-telegram-token`, `~/.openrouter-key`, `~/.n8n-api-key`), Windows user variables,
n8n credentials and the Supabase dashboard. `.env.example` lists the variable names with no values. `.gitignore` excludes env files, key and token files, credential exports,
venvs, model weights, caches and `*.mp4 *.mov *.wav`. Never paste a key into code, a log, a commit or a chat.

## How to run

Windows, Python 3.12, Node, ffmpeg. Full details: `render-service/README.md` (engine and service), `docs/n8n.md` (workflows), `docs/system-overview.md` (what each feature does).

```bash
# engine: venv from render-service/python/requirements.txt (pytest: requirements-dev.txt)
cd render-service/python
python -m pytest -m fast -n auto                 # quick tests, no renders
python -m studio.direct <photo...> --copy copy.json --length 20 --pack grill --render   # plan and render one video, no n8n

# engine as the local service n8n calls (Windows scheduled task; makes the REEL_SERVICE_KEY user variable)
powershell -ExecutionPolicy Bypass -File service\install-task.ps1
Start-ScheduledTask -TaskName ReelV2Service

# n8n workflows (needs N8N_URL and N8N_API_KEY in your environment; --check writes nothing)
node n8n/deploy.mjs --check

# harness: a model writes the render code (key in ~/.openrouter-key; costs a few cents per run, capped). Use your own dish photo;
# no photos ship with the repo (the defaults are harness/assets/top.jpg, scene.jpg and side.jpg, which you add yourself)
python harness/model_loop.py --model moonshotai/kimi-k2.6 --out harness/model-runs/x --photo path/to/your-dish.jpg --dish-ar "..." --dish-en "..." --mood fun
```

## Decisions log (short)

- v2 is a separate copy of v1's `main`. v1 is the live bot on the VPS and is never deployed over. The old Telegram bot was removed; the conversation was rebuilt as n8n workflows that call the engine.
- The engine runs as a local HTTP service on the laptop, with n8n beside it, not on the VPS. Supabase replaced the file-based profiles.
- Groq for the agent and vision instead of the Claude API; fal only for images; a daily cap on paid calls and one alert per failure.
- Everything the owner reads in Telegram is Arabic only; numbers and prices appear as typed; the AI never invents product claims (checked in code).
- Fewer cuts, longer shots (about 4 shots, none under 4 s, hard cuts only); effects and 3D moves are opt-in and fall back to the plain move with a logged reason.
- 2026-11-14: a code-writing harness with a gold example (`harness/gold/`) and free hard checks was tried against the fixed engine, with Kimi K2.6, DeepSeek V4 Pro and MiniMax M2.7 (`harness/model-runs/*/log.md`). Its videos looked better than the engine's.
- Work in checkpoints; no paid call without the founder's OK.

## Where to pick up

1. **`harness/`**: start with `harness/TASTE.md` (taste rules), `harness/gold/RECIPE.md` and `SOURCE.md` (the gold example), then `harness/model_loop.py` (its docstring is the spec),
   `harness/checks.py` and `harness/video_measure.py` (the gate), and `harness/model-runs/*/log.md` + `log.json` (cost and checks per round).
   Open question: make the harness the production path (n8n `RS Production` calls the engine today) or feed its lessons back into the engine.
   Not in the repo (too big or regenerable): videos (demo reels, the gold example among them, are available on request: `showcase/README.md`), photos, wav, run output frames.
2. **`HANDOFF-fx.md`**: storyboard v8 effects and the 3D build, what is tested, untested and not started (docs for v8 and the 3D moves, n8n sending `choices.fx`, sound for events, the founder's verdict on the last proof render).
3. **`spikes/3d-camera/README.md`**: the depth and turntable spike, its findings and recommendation.
4. **`docs/`** has the API, n8n, catalogue and design notes, and `docs/system-overview.md` describes every feature. `docs/package-howto-v1.md` is the original first-stage setup note and `PLAN*.md`, `STAGE*` are history.
