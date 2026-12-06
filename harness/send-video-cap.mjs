// One-off: send one video to Hassan's Telegram chat, with no n8n involved. Same as send-video.mjs plus an optional caption
// (so three videos from three models can be told apart). The bot token is read inside this process from Hassan's own file
// and is never printed: every line this script prints has the token replaced.   node send-video-cap.mjs <video.mp4> [caption]
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const CHAT = "<TELEGRAM_CHAT_ID>";
const video = process.argv[2];
const caption = (process.argv[3] || "").slice(0, 900);
if (!video || !fs.existsSync(video)) {
  console.error("no video at that path");
  process.exit(3);
}
let token = "";
for (const name of [".rs-telegram-token", ".rs-telegram-token.txt"]) {
  const p = path.join(os.homedir(), name);
  if (fs.existsSync(p)) {
    token = fs.readFileSync(p, "utf8").replace(/^﻿/, "").trim();
    if (token) break;
  }
}
if (!token) {
  console.error("no token file");
  process.exit(3);
}
const clean = (s) => String(s).split(token).join("<token>");
try {
  const form = new FormData();
  form.append("chat_id", CHAT);
  form.append("supports_streaming", "true");
  form.append("width", "1080");
  form.append("height", "1920");
  if (caption) form.append("caption", caption);
  form.append("video", new Blob([fs.readFileSync(video)], { type: "video/mp4" }), "video.mp4");
  const res = await fetch(`https://api.telegram.org/bot${token}/sendVideo`, { method: "POST", body: form });
  const body = await res.json().catch(() => ({}));
  if (body.ok) {
    console.log(clean(`sent: message ${body.result.message_id}, ${body.result.video?.duration} s, ${body.result.video?.file_size} bytes`));
  } else {
    console.error(clean(`not sent: HTTP ${res.status} ${body.description || ""}`));
    process.exit(1);
  }
} catch (e) {
  console.error(clean(`not sent: ${e.message}`));
  process.exit(1);
}
