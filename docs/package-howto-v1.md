# How to use this package (Hassan)

1. Unzip **both** parts into the same place on your laptop, e.g. `Documents/`. They merge into one `ai-reel-studio` folder: part 2 fills `reference-reel/assets/src/` with the video clips. Then put `shoe-reel-v2.mp4` (the finished video from the chat) into `reference-output/`.
2. Open your AI coding assistant in that folder and give it the project brief.
3. Paste the contents of `STAGE1_PROMPT.md` as your first message.
4. It will explore and then send you a plan. Copy the plan to the planner chat (the Claude chat that made this package) for a quick review before you say OK.
5. Approve its commands as it works, especially anything on the VPS. Your live bots run there.
6. When it finishes, paste its final report into the planner chat. You'll get the Stage 2 prompt from there.

At the same time, set up these three things yourself:
- **MiniMax pay-as-you-go API key**, plus written confirmation from MiniMax that you can use the videos for client work.
- **Telegram bot** from @BotFather.
- **Music licence** that covers posting on your clients' accounts. Pick 10–20 tracks, ideally around 120 BPM.

Enter API keys straight into n8n credentials or env files yourself. Don't paste them into any chat.
