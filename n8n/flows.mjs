// All RS workflows, as lists of steps. Telegram appears only in RS Inbound, RS Send and RS Error; everything else works on the channel-neutral event
// {shop_id, order_id, text, photos[], button, event, note} and the channel-neutral message of RS Send.   See docs/n8n.md.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { CRED, Flow, MEDIA, WF } from "./lib.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ADMIN_CHAT = "<TELEGRAM_CHAT_ID>";                       // where RS Error tells Hassan (<TELEGRAM_CHAT_ID>, given first, is "chat not found" for this bot)
const FAL_MODEL = "alibaba/qwen-image-3/edit";
const FAL_COST = 0.075;                                // the page says $0.04 at 1K and $0.075 at 2K; fal returns no cost, and 1088x1920's tier is not stated, so the higher one is logged as an estimate
const VIDEO_SECONDS_MAX = 1200;
// the day of the fal cap turns at midnight Baghdad time (the same day the render service's spend cap uses)
const DAY_START = "(date_trunc('day', now() AT TIME ZONE 'Asia/Baghdad') AT TIME ZONE 'Asia/Baghdad')";

const tgText = (chat, text, buttons = false) => ({
  resource: "message", operation: "sendMessage", chatId: chat, text,
  ...keyboard(buttons), additionalFields: { appendAttribution: false, parse_mode: "HTML" },
});
// Two buttons or none: the plan says which, in has_buttons
function keyboard(buttons) {
  if (!buttons) return { replyMarkup: "none" };
  const P = "$('Plan').first().json";
  return {
    replyMarkup: `={{ ${P}.has_buttons ? 'inlineKeyboard' : 'none' }}`,
    inlineKeyboard: { rows: [{ row: { buttons: [
      { text: `={{ ${P}.b0_label }}`, additionalFields: { callback_data: `={{ ${P}.b0_data }}` } },
      { text: `={{ ${P}.b1_label }}`, additionalFields: { callback_data: `={{ ${P}.b1_data }}` } },
    ] } }] },
  };
}

// ---------- RS Send: the only way out to a shop ----------
function send() {
  const f = new Flow("RS Send");
  const P = "$('Plan').first().json";
  f.subIn();
  f.ctx("$json.shop_id", "$json.order_id ?? null");
  f.pg("Shop", "SELECT channel, external_id FROM shops WHERE id = $1::uuid", "[$('In').first().json.shop_id]");
  f.code("Plan", "send_plan.js");
  // An album's pictures are fixed items of the node (an expression cannot stand for the whole list: that was the live failure "mediaItems.media is not iterable"),
  // so there is one Send Album node per size, 2 to 6 pictures; more than that, or a picture without a url, goes one by one
  const SIZES = [2, 3, 4, 5, 6];
  f.sw("Route", "$json.route", ["video", "one", ...SIZES.map((n) => `album${n}`), "many", "text"]);
  f.readFile("Read Video", `={{ ${P}.video }}`);
  f.tg("Send Video", { resource: "message", operation: "sendVideo", chatId: `={{ ${P}.chat_id }}`, binaryData: true, binaryPropertyName: "data", ...keyboard(true),
    additionalFields: { caption: `={{ ${P}.text }}` } });
  f.readFile("Read One", `={{ ${P}.one }}`);
  f.tg("Send One", { resource: "message", operation: "sendPhoto", chatId: `={{ ${P}.chat_id }}`, binaryData: true, binaryPropertyName: "data", ...keyboard(true),
    additionalFields: { caption: `={{ ${P}.text }}` } });
  for (const n of SIZES) {
    f.tg(`Send Album ${n}`, { resource: "message", operation: "sendMediaGroup", chatId: `={{ ${P}.chat_id }}`,
      media: { media: Array.from({ length: n }, (_, i) => ({ type: "photo", media: `={{ ${P}.album[${i}].media }}`, additionalFields: {} })) }, additionalFields: {} });
  }
  f.code("Many Paths", "send_many.js");
  f.readFile("Read Many", "={{ $json.path }}");
  f.tg("Send Many", { resource: "message", operation: "sendPhoto", chatId: `={{ ${P}.chat_id }}`, binaryData: true, binaryPropertyName: "data", replyMarkup: "none", additionalFields: {} });
  f.code("One Item", "one_item.js");
  f.tg("Send Text", tgText(`={{ ${P}.chat_id }}`, `={{ ${P}.text_html }}`, true));
  f.pg("Log", "INSERT INTO messages (shop_id, order_id, role, text) VALUES ($1::uuid, $2::uuid, 'agent', $3)",
    "[$('In').first().json.shop_id, $('In').first().json.order_id ?? null, $('In').first().json.text ?? '']", { executeOnce: true });
  f.code("Sent", "sent.js");

  f.chain("In", "Ctx", "Shop", "Plan", "Route");
  f.link("Route", "Read Video", 0);
  f.link("Route", "Read One", 1);
  SIZES.forEach((n, i) => {
    f.link("Route", `Send Album ${n}`, 2 + i);
    f.chain(`Send Album ${n}`, "Send Text");
  });
  f.link("Route", "Many Paths", 2 + SIZES.length);
  f.link("Route", "Send Text", 3 + SIZES.length);
  f.chain("Read Video", "Send Video", "Log");
  f.chain("Read One", "Send One", "Log");
  f.chain("Many Paths", "Read Many", "Send Many", "One Item", "Send Text");
  f.chain("Send Text", "Log", "Sent");
  return f;
}

// ---------- RS Inbound: Telegram in, neutral event out ----------
function inbound() {
  const f = new Flow("RS Inbound");
  const N = "$('Normalise').first().json";
  const SHOP = "$('Find Shop').first().json.id";
  const ORDER = "$('Ensure Order').first().json.id";
  f.add("Telegram In", "n8n-nodes-base.telegramTrigger", 1.2, { updates: ["message", "callback_query"], additionalFields: {} },
    { credentials: { telegramApi: { name: CRED.telegram } }, webhookId: "6f1f9c0e-5f7a-4b43-9a55-7b6f6a3d0c11" });
  f.code("Normalise", "normalise.js");
  f.iff("Use It", "!$json.ignore");

  // the allow-list: only a chat in allowed_chats gets a shop, the agent or a cent spent; anyone else gets one polite line an hour, and a row in blocked_chats so Hassan can see who tried
  f.pg("Allowed", "SELECT EXISTS (SELECT 1 FROM allowed_chats WHERE channel = $1 AND external_id = $2) AS allowed", `[${N}.channel, ${N}.external_id]`);
  f.iff("Is Allowed", "$json.allowed");
  f.pg("Track Blocked", `WITH old AS (SELECT last_notified FROM blocked_chats WHERE channel = $1 AND external_id = $2)
INSERT INTO blocked_chats (channel, external_id, label, attempts, first_seen, last_seen, last_notified)
VALUES ($1, $2, $3, 1, now(), now(), now())
ON CONFLICT (channel, external_id) DO UPDATE SET attempts = blocked_chats.attempts + 1, last_seen = now(), label = COALESCE(NULLIF($3, ''), blocked_chats.label),
  last_notified = CASE WHEN blocked_chats.last_notified IS NULL OR blocked_chats.last_notified < now() - interval '1 hour' THEN now() ELSE blocked_chats.last_notified END
RETURNING (SELECT last_notified FROM old) IS NULL OR (SELECT last_notified FROM old) < now() - interval '1 hour' AS notify`, `[${N}.channel, ${N}.external_id, ${N}.label]`);
  f.iff("Notify Blocked", "$json.notify");
  f.code("Blocked Text", "blocked_message.js");
  f.tg("Say Blocked", tgText("={{ $json.chat_id }}", "={{ $json.text }}"), { onError: "continueRegularOutput" });

  f.pg("Find Shop", `INSERT INTO shops (name, channel, external_id, language)
VALUES ('', $1, $2, CASE $3::text WHEN 'ar' THEN 'ar-iq' ELSE $3::text END)
ON CONFLICT (channel, external_id) WHERE external_id IS NOT NULL DO UPDATE SET language = CASE
  WHEN $3::text IS NULL THEN shops.language
  WHEN $3::text = 'ar' AND shops.language LIKE 'ar%' THEN shops.language
  WHEN $3::text = 'ar' THEN 'ar-iq'
  ELSE $3::text END
RETURNING id, name, language`, `[${N}.channel, ${N}.external_id, ${N}.language]`);
  f.ctx(SHOP, "null");
  f.iff("Is Button", `${N}.button`);

  // buttons: code only, except a change, which goes to the agent with the context
  f.tg("Answer Button", { resource: "callback", operation: "answerQuery", queryId: `={{ ${N}.callback_id }}`, additionalFields: {} }, { onError: "continueRegularOutput" });
  f.code("Button Event", "button_event.js");
  f.sw("Route Button", "$json.button.action", ["make_it", "card_change", "video_approve", "video_change"]);
  f.run("Run Approve", "RS Approve", { wait: false });
  f.pg("Card To Draft", "UPDATE orders SET status = 'draft', changed_at = now(), updated_at = now() WHERE id = $1::uuid AND shop_id = $2::uuid AND status = 'card_shown' RETURNING id",
    "[$json.order_id, $json.shop_id]");
  f.pg("Mark Delivered", `WITH o AS (UPDATE orders SET status = 'delivered', updated_at = now() WHERE id = $1::uuid AND shop_id = $2::uuid AND status = 'sent' RETURNING id),
v AS (UPDATE videos SET status = 'delivered' WHERE order_id IN (SELECT id FROM o) AND status = 'sent')
SELECT id FROM o`, "[$json.order_id, $json.shop_id]");
  f.iff("Was Delivered", "$json.id");
  f.code("Delivered Message", "delivered_message.js");
  f.run("Say Delivered", "RS Send", { wait: false });
  f.pg("Video To Draft", "UPDATE orders SET status = 'draft', changed_at = now(), updated_at = now() WHERE id = $1::uuid AND shop_id = $2::uuid AND status = 'sent' RETURNING id",
    "[$json.order_id, $json.shop_id]");
  f.code("Change Event", "change_event.js");
  f.run("Agent For Change", "RS Agent", { wait: false });

  // everything else: save it, then the agent
  f.pg("Ensure Order", `WITH open AS (SELECT id FROM orders WHERE shop_id = $1::uuid AND status IN ('draft', 'card_shown') ORDER BY updated_at DESC LIMIT 1),
ins AS (INSERT INTO orders (shop_id, status) SELECT $1::uuid, 'draft' WHERE NOT EXISTS (SELECT 1 FROM open) RETURNING id)
SELECT id FROM open UNION ALL SELECT id FROM ins`, `[${SHOP}]`);
  f.ctx(SHOP, ORDER, "Ctx Order");
  f.pg("Save Message", `INSERT INTO messages (shop_id, order_id, role, text, external_id, media_group_id) VALUES ($1::uuid, $2::uuid, 'shop', $3, $4, $5)
ON CONFLICT (external_id) WHERE external_id IS NOT NULL DO NOTHING RETURNING id`, `[${SHOP}, ${ORDER}, ${N}.text, ${N}.external_msg, ${N}.media_group_id]`);
  f.iff("Is New", "$json.id");
  f.iff("Has Photo", `${N}.photo`);
  f.code("Prepare Photo", "prepare_photo.js");
  f.svc("Make Folder", "POST", "/media/folder", "={{ JSON.stringify({ folder: $json.shop_id }) }}");
  f.tg("Download", { resource: "file", operation: "get", fileId: `={{ $('Prepare Photo').first().json.file_id }}`, download: true, additionalFields: {} });
  f.writeFile("Write Photo", `={{ $('Prepare Photo').first().json.abs }}`);
  f.svc("Fit Photo", "POST", "/photos/fit", `={{ JSON.stringify({ photo: $('Prepare Photo').first().json.rel }) }}`, { onError: "continueRegularOutput" }, 60000);
  f.code("Photo Path", "photo_path.js");
  f.pg("Save Photo", `WITH p AS (INSERT INTO photos (shop_id, order_id, file_path, kind, media_group_id, channel_file_id) VALUES ($1::uuid, $2::uuid, $3, 'original', $4, $5)
  ON CONFLICT (shop_id, channel_file_id) WHERE channel_file_id IS NOT NULL DO UPDATE SET order_id = EXCLUDED.order_id, file_path = EXCLUDED.file_path, media_group_id = EXCLUDED.media_group_id RETURNING id),
o AS (UPDATE orders SET changed_at = now(), updated_at = now() WHERE id = $2::uuid RETURNING id)
SELECT p.id FROM p, o`, `[${SHOP}, ${ORDER}, $json.rel, ${N}.media_group_id, ${N}.photo.unique_id]`);
  f.iff("Is Album", `${N}.media_group_id`);
  f.wait("Wait For Album", 4);
  f.pg("Leader", `SELECT (SELECT id FROM messages WHERE media_group_id = $1 ORDER BY created_at DESC, id DESC LIMIT 1) = $2::uuid AS leader,
  (SELECT string_agg(text, ' ') FROM messages WHERE media_group_id = $1 AND text <> '') AS caption,
  (SELECT coalesce(jsonb_agg(file_path ORDER BY created_at), '[]'::jsonb) FROM photos WHERE media_group_id = $1) AS photos`,
  `[${N}.media_group_id, $('Save Message').first().json.id]`);
  f.iff("Am Leader", "$json.leader");
  f.code("Build Event", "inbound_event.js");
  f.run("Run Agent", "RS Agent", { wait: false });

  f.chain("Telegram In", "Normalise", "Use It");
  f.link("Use It", "Allowed", 0);
  f.chain("Allowed", "Is Allowed");
  f.link("Is Allowed", "Find Shop", 0);
  f.link("Is Allowed", "Track Blocked", 1);
  f.chain("Track Blocked", "Notify Blocked");
  f.link("Notify Blocked", "Blocked Text", 0);
  f.chain("Blocked Text", "Say Blocked");
  f.chain("Find Shop", "Ctx", "Is Button");
  f.link("Is Button", "Answer Button", 0);
  f.chain("Answer Button", "Button Event", "Route Button");
  f.link("Route Button", "Run Approve", 0);
  f.link("Route Button", "Card To Draft", 1);
  f.link("Route Button", "Mark Delivered", 2);
  f.link("Route Button", "Video To Draft", 3);
  f.chain("Card To Draft", "Change Event");
  f.chain("Video To Draft", "Change Event");
  f.chain("Change Event", "Agent For Change");
  f.chain("Mark Delivered", "Was Delivered");
  f.link("Was Delivered", "Delivered Message", 0);
  f.chain("Delivered Message", "Say Delivered");

  f.link("Is Button", "Ensure Order", 1);
  f.chain("Ensure Order", "Ctx Order", "Save Message", "Is New");
  f.link("Is New", "Has Photo", 0);
  f.link("Has Photo", "Prepare Photo", 0);
  f.chain("Prepare Photo", "Make Folder", "Download", "Write Photo", "Fit Photo", "Photo Path", "Save Photo", "Is Album");
  f.link("Is Album", "Wait For Album", 0);
  f.chain("Wait For Album", "Leader", "Am Leader");
  f.link("Am Leader", "Build Event", 0);
  f.link("Is Album", "Build Event", 1);
  f.link("Has Photo", "Build Event", 1);
  f.chain("Build Event", "Run Agent");
  return f;
}

// ---------- RS Agent ----------
const SLOT_ARGS = [
  ["shop_name", "The shop name exactly as it will appear on screen"], ["headline", "Only if the shop dictated the headline itself, exactly as written; otherwise empty (the system writes it)"],
  ["cta", "Only if the shop dictated the button text itself, exactly as written; otherwise empty (the system writes it)"],
  ["tagline", "Only if the shop dictated a tagline itself, exactly as written; otherwise empty"], ["price", "Optional price on screen, exactly as the shop typed it; empty if none"],
  ["offer", "Optional offer on screen, exactly as the shop typed it; empty if none"], ["address", "Optional address on screen; empty if none"],
  ["hours", "Optional opening hours on screen; empty if none"], ["delivery", "Optional delivery line on screen; empty if none"], ["phone", "Optional phone on screen; empty if none"],
];
const fromAI = ([k, d]) => `${k}: $fromAI('${k}', '${d}', 'string', '')`;

function agent() {
  const f = new Flow("RS Agent", { executionTimeout: 120 });
  f.subIn();
  f.ctx("$json.shop_id", "$json.order_id ?? null");
  f.pg("Load State", `SELECT s.id AS shop_id, s.name, s.phone, s.address, s.delivery, s.hours, s.colours, s.pack, s.language,
  o.id AS order_id, o.status, o.card_version, o.redo_count, o.images_status,
  (SELECT count(*) FROM photos p WHERE p.order_id = o.id AND p.kind = 'original') AS photo_count,
  (SELECT count(*) FROM photos p WHERE p.order_id = o.id AND p.kind <> 'original' AND p.generation = o.redo_count) AS image_count
FROM shops s LEFT JOIN orders o ON o.id = $2::uuid AND o.shop_id = s.id WHERE s.id = $1::uuid`, "[$('In').first().json.shop_id, $('In').first().json.order_id ?? null]");
  f.pg("Recent Words", "SELECT text FROM messages WHERE shop_id = $1::uuid AND role = 'shop' AND text <> '' ORDER BY created_at DESC LIMIT 6", "[$('In').first().json.shop_id]");
  f.code("Build Input", "agent_input.js");
  f.add("Agent", "@n8n/n8n-nodes-langchain.agent", 3, {
    promptType: "define", text: "={{ $json.agent_input }}", hasOutputParser: false,
    options: { systemMessage: fs.readFileSync(path.join(HERE, "prompt", "agent-system.md"), "utf8").replace(/\r\n/g, "\n").trim(), maxIterations: 8, returnIntermediateSteps: true, enableStreaming: false, passthroughBinaryImages: false },
  }, { retryOnFail: true, maxTries: 2, waitBetweenTries: 3000 });
  f.add("Groq Model", "@n8n/n8n-nodes-langchain.lmChatGroq", 1, { model: "openai/gpt-oss-120b", options: { temperature: 0.6 } }, { credentials: { groqApi: { name: CRED.groq } } });
  f.add("Memory", "@n8n/n8n-nodes-langchain.memoryPostgresChat", 1.3, { sessionIdType: "customKey", sessionKey: "={{ $('Build Input').first().json.shop_id }}", tableName: "chat_memory", contextWindowLength: 14 },
    { credentials: { postgres: { name: CRED.postgres } } });
  f.sub("Groq Model", "Agent", "ai_languageModel");
  f.sub("Memory", "Agent", "ai_memory");

  const SCHEMA = ["tool", "shop_id", "order_id", "args"].map((id) => ({ id, displayName: id, required: false, defaultMatch: false, display: true, canBeUsedToMatch: true, type: "string", removed: false }));
  const tool = (name, description, args) => {
    f.add(name, "@n8n/n8n-nodes-langchain.toolWorkflow", 2.2, {
      description, source: "database", workflowId: WF("RS Tools"),
      workflowInputs: { mappingMode: "defineBelow", matchingColumns: [], schema: SCHEMA, attemptToConvertTypes: false, convertFieldsToString: false,
        value: { tool: name, shop_id: "={{ $('Build Input').first().json.shop_id }}", order_id: "={{ $('Build Input').first().json.order_id }}", args } },
    });
    f.sub(name, "Agent", "ai_tool");
  };
  tool("check_photos", "Checks the photos the shop sent for this order: size, sharpness, whether it is food, whether the dish is cut off. Takes nothing. Call it when new photos arrive.", "{}");
  tool("check_text", "Checks on-screen words against what fits on the video. Pass every string you plan to show. Answers ok, or the problem and the limit for each.",
    `={{ JSON.stringify({ ${SLOT_ARGS.map(fromAI).join(", ")} }) }}`);
  tool("get_catalogue", "What can appear on screen: the text slots and their limits, the video kinds and the packs. Takes nothing.", "{}");
  tool("shop_profile_get", "Reads the shop profile: name, phone, address, delivery, hours, colours, pack, language. Takes nothing.", "{}");
  tool("shop_profile_set", "Saves what the shop told you about itself, so it never retypes it. Pass only what changed. A number the shop never wrote is refused.",
    `={{ JSON.stringify({ ${[["name", "The shop name"], ["phone", "The phone, exactly as the shop wrote it"], ["address", "The address"], ["delivery", "The delivery details"], ["hours", "The opening hours"],
      ["colours", "The shop colours, in words"], ["pack", "The look of the video: home, grill or sweets"], ["language", "How the shop writes: ar-iq (Iraqi), ar (other Arabic) or en (English)"]].map(fromAI).join(", ")} }) }}`);
  tool("make_images", "Starts making the dish images in a clean scene. It costs money, and only starts the work: the images are not ready when it returns. Call it when the photos are usable and the words are agreed, or when the shop wants a different picture (at most 2 times per order). Takes nothing.", "{}");
  tool("show_card", "Sends the shop the card: just the images and the Make it button. The on-screen words are written by the system, never shown on the card and never approved by the shop. Call it when images are ready, with the shop name and only the facts the shop itself gave (price, offer, phone, address, delivery, hours). Refuses a number the shop never wrote, a missing shop name, or no images.",
    `={{ JSON.stringify({ ${SLOT_ARGS.map(fromAI).join(", ")} }) }}`);

  f.pg("Last Reply", "SELECT text FROM messages WHERE shop_id = $1::uuid AND role = 'agent' ORDER BY created_at DESC LIMIT 1", "[$('Build Input').first().json.shop_id]");
  f.code("Decide", "agent_decide.js");
  f.iff("Retry?", "$json.retry");
  f.code("Retry Input", "retry_input.js");
  f.iff("Should Send", "$json.send");
  f.run("Send Reply", "RS Send");
  f.chain("In", "Ctx", "Load State", "Recent Words", "Build Input", "Agent", "Last Reply", "Decide", "Retry?");
  f.link("Retry?", "Retry Input", 0);
  f.link("Retry?", "Should Send", 1);
  f.chain("Retry Input", "Agent");
  f.link("Should Send", "Send Reply", 0);
  return f;
}

// ---------- RS Tools: the agent's tools ----------
function tools() {
  const f = new Flow("RS Tools");
  const T = "$('In').first().json";
  f.add("In", "n8n-nodes-base.executeWorkflowTrigger", 1.1, { inputSource: "workflowInputs", workflowInputs: { values: [{ name: "tool" }, { name: "shop_id" }, { name: "order_id" }, { name: "args" }] } });
  f.ctx(`${T}.shop_id`, `${T}.order_id ?? null`);
  f.sw("Route", `${T}.tool`, ["check_photos", "check_text", "get_catalogue", "shop_profile_get", "shop_profile_set", "make_images", "show_card"]);
  f.chain("In", "Ctx", "Route");

  // check_photos
  f.pg("Order Photos", "SELECT id, file_path FROM photos WHERE order_id = $1::uuid AND kind = 'original' ORDER BY created_at DESC LIMIT 6", `[${T}.order_id]`);
  f.iff("Any Photos", "$json.id");
  f.code("No Photos", "tools/no_photos.js");
  f.svc("Check Photos", "POST", "/photos/check", "={{ JSON.stringify({ photos: $input.all().map(i => i.json.file_path), cutout: false }) }}", { executeOnce: true, onError: "continueRegularOutput" }, 110000);
  f.code("Photos Result", "tools/photos_result.js");
  f.pg("Save Checks", `UPDATE photos p SET check_results = u.check_results, vision_description = u.vision
FROM jsonb_to_recordset($1::jsonb) AS u(id uuid, check_results jsonb, vision text) WHERE p.id = u.id`, "[$json.updates_json]");
  f.code("Photos Return", "tools/photos_return.js");
  f.link("Route", "Order Photos", 0);
  f.chain("Order Photos", "Any Photos");
  f.link("Any Photos", "Check Photos", 0);
  f.link("Any Photos", "No Photos", 1);
  f.chain("Check Photos", "Photos Result", "Save Checks", "Photos Return");

  // check_text
  f.code("Text Items", "tools/text_items.js");
  f.iff("Any Text", "$json.items.length");
  f.code("Text Empty", "tools/text_empty.js");
  f.svc("Check Text", "POST", "/text/check", "={{ JSON.stringify({ items: $json.items }) }}", { onError: "continueRegularOutput" });
  f.code("Text Return", "tools/text_return.js");
  f.link("Route", "Text Items", 1);
  f.chain("Text Items", "Any Text");
  f.link("Any Text", "Check Text", 0);
  f.link("Any Text", "Text Empty", 1);
  f.chain("Check Text", "Text Return");

  // get_catalogue
  f.pg("Cached", "SELECT value FROM cache WHERE key = 'catalogue' AND fetched_at > now() - interval '1 hour'");
  f.iff("Is Fresh", "$json.value");
  f.svc("Fetch Catalogue", "GET", "/catalogue");
  f.code("Compact", "tools/catalogue_compact.js");
  f.pg("Save Cache", "INSERT INTO cache (key, value, fetched_at) VALUES ('catalogue', $1::jsonb, now()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, fetched_at = now()", "[JSON.stringify($json)]");
  f.code("Catalogue Return", "tools/catalogue_return.js");
  f.link("Route", "Cached", 2);
  f.chain("Cached", "Is Fresh");
  f.link("Is Fresh", "Catalogue Return", 0);
  f.link("Is Fresh", "Fetch Catalogue", 1);
  f.chain("Fetch Catalogue", "Compact", "Save Cache", "Catalogue Return");

  // shop_profile_get
  f.pg("Profile", "SELECT name, phone, address, delivery, hours, colours, pack, language FROM shops WHERE id = $1::uuid", `[${T}.shop_id]`);
  f.code("Profile Return", "tools/profile_return.js");
  f.link("Route", "Profile", 3);
  f.chain("Profile", "Profile Return");

  // shop_profile_set
  f.pg("Shop Words", "SELECT coalesce(jsonb_agg(text), '[]'::jsonb) AS words FROM messages WHERE shop_id = $1::uuid AND role = 'shop' AND text <> ''", `[${T}.shop_id]`);
  f.code("Profile Check", "tools/profile_check.js");
  f.iff("Profile Ok", "$json.ok");
  f.code("Profile Refused", "tools/return_input.js");
  const v = (k) => `$json.f.${k} ?? null`;
  f.pg("Update Profile", `WITH s AS (UPDATE shops SET name = COALESCE($2, name), phone = COALESCE($3, phone), address = COALESCE($4, address), delivery = COALESCE($5, delivery), hours = COALESCE($6, hours),
    colours = COALESCE($7::jsonb, colours), pack = COALESCE($8, pack), language = COALESCE($9, language) WHERE id = $1::uuid RETURNING id),
o AS (UPDATE orders SET changed_at = now(), updated_at = now() WHERE shop_id = $1::uuid AND status IN ('draft', 'card_shown') RETURNING id)
SELECT s.id FROM s`, `[${T}.shop_id, ${v("name")}, ${v("phone")}, ${v("address")}, ${v("delivery")}, ${v("hours")}, $json.f.colours ? JSON.stringify($json.f.colours) : null, ${v("pack")}, ${v("language")}]`);
  f.code("Profile Saved", "tools/profile_saved.js");
  f.link("Route", "Shop Words", 4);
  f.chain("Shop Words", "Profile Check", "Profile Ok");
  f.link("Profile Ok", "Update Profile", 0);
  f.link("Profile Ok", "Profile Refused", 1);
  f.chain("Update Profile", "Profile Saved");

  // make_images. Images are made again only when the shop said or sent something after the last ones (asked_again): a failing step must never make the agent pay for them again
  f.pg("Start Images", `WITH st AS (
  SELECT o.id, o.shop_id, o.status, o.redo_count, o.images_status, o.images_started_at,
    EXISTS (SELECT 1 FROM photos p WHERE p.order_id = o.id AND p.kind <> 'original') AS has_images,
    (SELECT count(*) FROM photos p WHERE p.order_id = o.id AND p.kind = 'original') AS originals,
    (EXISTS (SELECT 1 FROM messages m WHERE m.order_id = o.id AND m.role = 'shop' AND m.text <> '' AND m.created_at > (SELECT max(p.created_at) FROM photos p WHERE p.order_id = o.id AND p.kind <> 'original'))
      OR EXISTS (SELECT 1 FROM photos p WHERE p.order_id = o.id AND p.kind = 'original' AND p.created_at > (SELECT max(p2.created_at) FROM photos p2 WHERE p2.order_id = o.id AND p2.kind <> 'original'))) AS asked_again,
    (SELECT count(*) FROM cost_log c WHERE c.shop_id = o.shop_id AND c.provider = 'fal' AND c.created_at >= ${DAY_START}) AS fal_today,
    (SELECT s.fal_daily_cap FROM shops s WHERE s.id = o.shop_id) AS fal_cap
  FROM orders o WHERE o.id = $1::uuid AND o.shop_id = $2::uuid),
upd AS (UPDATE orders o SET images_status = 'running', images_started_at = now(), changed_at = now(), updated_at = now(),
    redo_count = o.redo_count + CASE WHEN st.has_images THEN 1 ELSE 0 END
  FROM st WHERE o.id = st.id AND st.status IN ('draft', 'card_shown') AND st.originals > 0
    AND (st.images_status IS DISTINCT FROM 'running' OR st.images_started_at < now() - interval '10 minutes')
    AND (NOT st.has_images OR (st.redo_count < 2 AND st.asked_again))
    AND st.fal_today + st.originals <= st.fal_cap
  RETURNING o.id)
SELECT st.*, (SELECT count(*) FROM upd) AS started FROM st`, `[${T}.order_id, ${T}.shop_id]`);
  f.code("Images Decide", "tools/images_decide.js");
  f.iff("Should Start", "$json.start");
  f.run("Run Images", "RS Images", { wait: false });
  f.code("Images Started", "tools/images_started.js");
  f.code("Images Refused", "tools/return_input.js");
  f.link("Route", "Start Images", 5);
  f.chain("Start Images", "Images Decide", "Should Start");
  f.link("Should Start", "Run Images", 0);
  f.link("Should Start", "Images Refused", 1);
  f.chain("Run Images", "Images Started");

  // show_card
  f.pg("Card Facts", `SELECT o.status, o.card_version, s.name, s.phone, s.address, s.delivery, s.hours, s.language,
  (SELECT coalesce(jsonb_agg(m.text), '[]'::jsonb) FROM messages m WHERE m.order_id = o.id AND m.role = 'shop' AND m.text <> '') AS words,
  (SELECT coalesce(jsonb_agg(jsonb_build_object('path', p.file_path, 'url', p.public_url) ORDER BY p.created_at), '[]'::jsonb) FROM photos p WHERE p.order_id = o.id AND p.kind <> 'original' AND p.generation = o.redo_count) AS images
FROM orders o JOIN shops s ON s.id = o.shop_id WHERE o.id = $1::uuid AND o.shop_id = $2::uuid`, `[${T}.order_id, ${T}.shop_id]`);
  f.code("Card Check", "tools/card_check.js");
  f.iff("Card Ok", "$json.ok");
  f.code("Card Refused", "tools/return_input.js");
  f.svc("Card Text", "POST", "/text/check", "={{ JSON.stringify({ items: $json.items }) }}", { onError: "continueRegularOutput" });
  f.code("Card Text Result", "tools/card_text_result.js");
  f.iff("Card Text Ok", "$json.ok");
  f.code("Card Text Refused", "tools/return_input.js");
  f.pg("Save Card", `UPDATE orders SET card_strings = $3::jsonb, card_images = $4::jsonb, card_line = NULL, card_version = card_version + 1, status = 'card_shown', card_shown_at = now(), updated_at = now()
WHERE id = $1::uuid AND shop_id = $2::uuid AND status IN ('draft', 'card_shown') RETURNING card_version`,
  `[${T}.order_id, ${T}.shop_id, JSON.stringify($json.strings), JSON.stringify($json.images)]`);
  f.code("Card Message", "tools/card_message.js");
  f.run("Send Card", "RS Send");
  f.code("Card Return", "tools/card_return.js");
  f.link("Route", "Card Facts", 6);
  f.chain("Card Facts", "Card Check", "Card Ok");
  f.link("Card Ok", "Card Text", 0);
  f.link("Card Ok", "Card Refused", 1);
  f.chain("Card Text", "Card Text Result", "Card Text Ok");
  f.link("Card Text Ok", "Save Card", 0);
  f.link("Card Text Ok", "Card Text Refused", 1);
  f.chain("Save Card", "Card Message", "Send Card", "Card Return");
  return f;
}

// ---------- RS Images: the scene images for one order ----------
function images() {
  const f = new Flow("RS Images");
  f.subIn();
  f.ctx("$json.shop_id", "$json.order_id");
  f.pg("Load", `SELECT o.id AS order_id, o.shop_id, o.redo_count AS generation, o.scene AS current_scene, s.pack,
  (SELECT coalesce(jsonb_agg(jsonb_build_object('id', p.id, 'path', p.file_path, 'check', p.check_results) ORDER BY p.created_at), '[]'::jsonb)
     FROM (SELECT * FROM photos WHERE order_id = o.id AND kind = 'original' ORDER BY created_at DESC LIMIT 6) p) AS photos,
  (SELECT o2.scene FROM orders o2 WHERE o2.shop_id = o.shop_id AND o2.id <> o.id AND o2.scene IS NOT NULL AND o2.status IN ('rendering', 'sent', 'delivered') ORDER BY o2.updated_at DESC LIMIT 1) AS last_scene
FROM orders o JOIN shops s ON s.id = o.shop_id WHERE o.id = $1::uuid`, "[$('In').first().json.order_id]");
  f.code("Plan", "images/plan.js");
  f.pg("Save Scene", "UPDATE orders SET scene = $2 WHERE id = $1::uuid", "[$json.order_id, $json.scene]", { executeOnce: true });
  f.code("Jobs", "images/jobs.js");
  f.run("Run Scenes", "RS fal Image", { each: true, onError: "continueRegularOutput" });
  f.code("Sort", "images/sort.js");
  f.iff("Any Failed", "$json.failed.length");
  f.code("Split Failed", "images/split_failed.js");
  f.svc("Cutout", "POST", "/cutout", "={{ JSON.stringify({ photo: $json.source_path, pack: $json.pack }) }}", { onError: "continueRegularOutput" }, 120000);
  f.code("Backup Rows", "images/backup_rows.js");
  f.pg("Save Backups", `INSERT INTO photos (shop_id, order_id, file_path, kind, generation, source_photo_id)
SELECT r.shop_id, r.order_id, r.path, 'backup', r.generation, r.source_photo_id FROM jsonb_to_recordset($1::jsonb) AS r(shop_id uuid, order_id uuid, path text, generation int, source_photo_id uuid)`, "[$json.rows_json]");
  f.code("Angles", "images/angles.js");
  f.iff("Has Angles", "!$json.skip");
  f.run("Run Angles", "RS fal Image", { each: true, onError: "continueRegularOutput" });
  f.pg("Finish", `WITH c AS (SELECT count(*) AS n FROM photos p JOIN orders o ON p.order_id = o.id WHERE o.id = $1::uuid AND p.kind <> 'original' AND p.generation = o.redo_count)
UPDATE orders SET images_status = CASE WHEN c.n > 0 THEN 'ready' ELSE 'failed' END, updated_at = now() FROM c WHERE id = $1::uuid RETURNING id, shop_id, images_status`,
  "[$('In').first().json.order_id]", { executeOnce: true });
  f.code("Tell Agent", "images/tell_agent.js");
  f.run("Run Agent", "RS Agent", { wait: false });

  f.chain("In", "Ctx", "Load", "Plan", "Save Scene", "Jobs", "Run Scenes", "Sort", "Any Failed");
  f.link("Any Failed", "Split Failed", 0);
  f.chain("Split Failed", "Cutout", "Backup Rows", "Save Backups", "Angles");
  f.link("Any Failed", "Angles", 1);
  f.chain("Angles", "Has Angles");
  f.link("Has Angles", "Run Angles", 0);
  f.link("Has Angles", "Finish", 1);
  f.chain("Run Angles", "Finish", "Tell Agent", "Run Agent");
  return f;
}

// ---------- RS fal Image: one image through fal's queue ----------
function falImage() {
  const f = new Flow("RS fal Image");
  const J = "$('In').first().json";
  f.subIn();
  f.ctx("$json.shop_id", "$json.order_id");
  // The daily cap, as a reservation: the call is counted in cost_log before it is made, in one statement, so two images started together cannot both take the last place.
  // A reserved call that fails stays counted at cost 0 (fal may have billed it), and Save Image puts the cost on the same row.
  f.pg("Reserve", `WITH s AS (SELECT fal_daily_cap AS cap FROM shops WHERE id = $1::uuid),
used AS (SELECT count(*) AS n FROM cost_log WHERE shop_id = $1::uuid AND provider = 'fal' AND created_at >= ${DAY_START}),
ins AS (INSERT INTO cost_log (order_id, shop_id, step, provider, model, cost, endpoint, estimated)
  SELECT $2::uuid, $1::uuid, $3::text, 'fal', '${FAL_MODEL}', 0, '${FAL_MODEL}', true FROM s, used WHERE used.n < s.cap RETURNING id)
SELECT (SELECT id FROM ins) AS reservation_id, (SELECT n FROM used) AS used, (SELECT cap FROM s) AS cap`, `[${J}.shop_id, ${J}.order_id, ${J}.step]`);
  f.iff("Reserved", "$json.reservation_id");
  f.code("Capped", "fal/capped.js");
  f.code("Refs", "fal/refs.js");
  f.readFile("Read Refs", "={{ $json.abs }}");
  f.toBase64("To Base64");
  f.code("Body", "fal/body.js");
  f.fal("Submit", "POST", `https://queue.fal.run/${FAL_MODEL}`, "={{ JSON.stringify($json.body) }}", { onError: "continueErrorOutput" });
  f.wait("Wait", 6);
  f.fal("Status", "GET", "={{ $('Submit').first().json.status_url }}", null, { onError: "continueRegularOutput" });
  f.code("Poll Decide", "fal/poll_decide.js");
  f.sw("Poll Route", "$json.go", ["done", "fail", "wait"]);
  f.fal("Result", "GET", "={{ $('Submit').first().json.response_url }}", null, { onError: "continueErrorOutput" });
  f.add("Download", "n8n-nodes-base.httpRequest", 4.2, { method: "GET", url: "={{ $json.images[0].url }}", options: { timeout: 60000, response: { response: { responseFormat: "file", outputPropertyName: "data" } } } }, { onError: "continueErrorOutput" });
  f.writeFile("Write Image", `=${MEDIA}/{{ ${J}.out }}`);
  f.pg("Save Image", `WITH p AS (INSERT INTO photos (shop_id, order_id, file_path, kind, scene, angle, source_photo_id, generation, public_url)
    VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6, $7::uuid, $8::int, $9) RETURNING id),
c AS (UPDATE cost_log SET cost = ${FAL_COST}, request_id = $10 WHERE id = $11::uuid RETURNING id)
SELECT p.id FROM p, c`,
  `[${J}.shop_id, ${J}.order_id, ${J}.out, ${J}.kind, ${J}.scene, ${J}.angle ?? null, ${J}.source_photo_id, ${J}.generation, $('Result').first().json.images[0].url, $('Submit').first().json.request_id, $('Reserve').first().json.reservation_id]`);
  f.code("Done", "fal/done.js");
  f.code("Fail Facts", "fal/fail_facts.js");
  f.pg("Log Fail", `INSERT INTO error_log (workflow, execution_id, shop_id, order_id, level, message) VALUES ('RS fal Image', $3, $1::uuid, $2::uuid, 'fal', $4)`,
    `[${J}.shop_id, ${J}.order_id, $execution.id, $json.message]`);
  f.code("Failed", "fal/failed.js");

  f.chain("In", "Ctx", "Reserve", "Reserved");
  f.link("Reserved", "Refs", 0);
  f.link("Reserved", "Capped", 1);
  f.chain("Refs", "Read Refs", "To Base64", "Body", "Submit");
  f.link("Submit", "Wait", 0);
  f.link("Submit", "Fail Facts", 1);
  f.chain("Wait", "Status", "Poll Decide", "Poll Route");
  f.link("Poll Route", "Result", 0);
  f.link("Poll Route", "Fail Facts", 1);
  f.link("Poll Route", "Wait", 2);
  f.link("Result", "Download", 0);
  f.link("Result", "Fail Facts", 1);
  f.link("Download", "Write Image", 0);
  f.link("Download", "Fail Facts", 1);
  f.chain("Write Image", "Save Image", "Done");
  f.chain("Fail Facts", "Log Fail", "Failed");
  return f;
}

// ---------- RS Approve: code only, never the AI ----------
function approve() {
  const f = new Flow("RS Approve");
  const E = "$('In').first().json";
  f.subIn();
  f.ctx("$json.shop_id", "$json.button.order_id ?? null");
  f.pg("Approve", `UPDATE orders SET status = 'approved', render_attempts = 0, updated_at = now()
WHERE id = $1::uuid AND shop_id = $2::uuid AND status = 'card_shown' AND card_version = $3::int AND (changed_at IS NULL OR changed_at <= card_shown_at)
RETURNING id, (SELECT language FROM shops WHERE id = $2::uuid) AS language`, `[${E}.button.order_id, ${E}.shop_id, ${E}.button.version]`);
  f.iff("Approved", "$json.id");
  f.code("Production Input", "approve/production_input.js");
  f.run("Start Production", "RS Production", { wait: false });
  f.code("Making", "approve/making.js");
  f.run("Say Making", "RS Send", { wait: false });
  f.pg("Order State", `SELECT s.language, (SELECT status FROM orders WHERE id = $2::uuid AND shop_id = $1::uuid) AS pressed_status,
  (SELECT jsonb_build_object('id', o.id, 'status', o.status) FROM orders o WHERE o.shop_id = $1::uuid AND o.card_version > 0 ORDER BY o.card_shown_at DESC NULLS LAST LIMIT 1) AS newest
FROM shops s WHERE s.id = $1::uuid`, `[${E}.shop_id, ${E}.button.order_id]`);
  f.code("Stale", "approve/stale.js");
  f.sw("Stale Route", "$json.go", ["say", "card"]);
  f.run("Say Busy", "RS Send", { wait: false });
  f.pg("Reissue Card", `UPDATE orders SET card_version = card_version + 1, status = 'card_shown', card_shown_at = now(), updated_at = now()
WHERE id = $1::uuid AND shop_id = $2::uuid RETURNING id, card_version, card_line, card_strings, card_images`, "[$json.order_id, $json.shop_id]");
  f.code("Newest Card", "approve/newest_card.js");
  f.run("Send Newest", "RS Send", { wait: false });

  f.chain("In", "Ctx", "Approve", "Approved");
  f.link("Approved", "Production Input", 0);
  f.link("Approved", "Order State", 1);
  f.chain("Production Input", "Start Production", "Making", "Say Making");
  f.chain("Order State", "Stale", "Stale Route");
  f.link("Stale Route", "Say Busy", 0);
  f.link("Stale Route", "Reissue Card", 1);
  f.chain("Reissue Card", "Newest Card", "Send Newest");
  return f;
}

// ---------- RS Production: render, review, send ----------
function production() {
  const f = new Flow("RS Production", { executionTimeout: VIDEO_SECONDS_MAX });
  const O = "$('Start').first().json";
  f.subIn();
  f.ctx("$json.shop_id", "$json.order_id");
  f.pg("Start", `UPDATE orders SET status = 'rendering', updated_at = now() WHERE id = $1::uuid AND status = 'approved'
RETURNING id, shop_id, card_strings, card_images, card_version, (SELECT pack FROM shops WHERE id = orders.shop_id) AS pack, (SELECT language FROM shops WHERE id = orders.shop_id) AS language,
  (SELECT count(*) FROM orders o2 WHERE o2.shop_id = orders.shop_id AND o2.id <> orders.id AND o2.status IN ('rendering', 'sent', 'delivered'))::int AS variety,
  (SELECT p.check_results->'vision'->>'category' FROM photos p WHERE p.order_id = orders.id AND p.kind = 'original' AND p.check_results->'vision'->>'category' IS NOT NULL ORDER BY p.created_at LIMIT 1) AS vision_pack`, "[$('In').first().json.order_id]");
  f.iff("Started", "$json.id");
  f.code("First Try", "production/first_try.js");
  f.code("Render Body", "production/render_body.js");
  f.svc("Render", "POST", "/render", "={{ JSON.stringify($json.body) }}", { onError: "continueErrorOutput" });
  f.pg("Save Job", `WITH o AS (UPDATE orders SET render_job_id = $1, render_attempts = $3::int, updated_at = now() WHERE id = $2::uuid RETURNING card_version)
INSERT INTO videos (order_id, status, render_id, card_version, attempt) SELECT $2::uuid, 'rendering', $1, card_version, $3::int FROM o RETURNING id`,
  `[$json.id, ${O}.id, $('Render Body').last().json.attempt]`);
  f.wait("Wait", 20);
  f.svc("Poll", "GET", "=/render/{{ $('Render').last().json.id }}", null, { onError: "continueRegularOutput" });
  f.sw("Poll Route", "$json.status", ["done", "refused", "failed"], { other: true });
  f.code("Frame List", "production/frame_list.js");
  f.iff("Has Frames", "!$json.none");
  f.readFile("Read Frames", "={{ $json.path }}");
  f.toBase64("Frames To Base64");
  f.code("Review Body", "production/review_body.js");
  f.add("Reviewer", "n8n-nodes-base.httpRequest", 4.2, {
    method: "POST", url: "https://api.groq.com/openai/v1/chat/completions", authentication: "predefinedCredentialType", nodeCredentialType: "groqApi",
    sendBody: true, contentType: "json", specifyBody: "json", jsonBody: "={{ JSON.stringify($json.body) }}", options: { timeout: 60000 },
  }, { credentials: { groqApi: { name: CRED.groq } }, onError: "continueRegularOutput" });
  f.code("Verdict", "production/verdict.js");
  f.pg("Save Review", "UPDATE videos SET review = $2::jsonb, warnings = $3::jsonb, file_path = $4, status = 'rendered' WHERE render_id = $1",
    "[$json.render_id, JSON.stringify($json), JSON.stringify($json.warnings), $json.video ?? null]");
  f.iff("Try Again", "$('Verdict').last().json.retry");
  f.code("Second Try", "production/second_try.js");
  f.iff("Review Failed", "$('Verdict').last().json.pass === false");
  f.pg("Log Review", "INSERT INTO error_log (workflow, execution_id, shop_id, order_id, level, message) VALUES ($1, $2, $3::uuid, $4::uuid, 'review', $5)",
    `[$workflow.name, $execution.id, ${O}.shop_id, ${O}.id, 'sent after a failed second review: ' + $('Verdict').last().json.problems.join('; ')]`);
  f.code("Video Message", "production/video_message.js");
  f.run("Send Video", "RS Send");
  f.pg("Mark Sent", `WITH v AS (UPDATE videos SET status = 'sent', sent_at = now() WHERE render_id = $2)
UPDATE orders SET status = 'sent', updated_at = now() WHERE id = $1::uuid`, `[${O}.id, $('Verdict').last().json.render_id]`);
  f.code("Failure Facts", "production/failure_facts.js");
  f.pg("Render Failed", `WITH v AS (UPDATE videos SET status = 'failed' WHERE render_id = $2)
UPDATE orders SET status = 'card_shown', updated_at = now() WHERE id = $1::uuid`, `[${O}.id, $json.render_id]`);
  f.stop("Stop", "={{ 'the render did not finish: ' + $('Failure Facts').first().json.reason }}");

  f.chain("In", "Ctx", "Start", "Started");
  f.link("Started", "First Try", 0);
  f.chain("First Try", "Render Body", "Render");
  f.link("Render", "Save Job", 0);
  f.link("Render", "Failure Facts", 1);
  f.chain("Save Job", "Wait", "Poll", "Poll Route");
  f.link("Poll Route", "Frame List", 0);
  f.link("Poll Route", "Failure Facts", 1);
  f.link("Poll Route", "Failure Facts", 2);
  f.link("Poll Route", "Wait", 3);
  f.chain("Frame List", "Has Frames");
  f.link("Has Frames", "Read Frames", 0);
  f.link("Has Frames", "Verdict", 1);
  f.chain("Read Frames", "Frames To Base64", "Review Body", "Reviewer", "Verdict", "Save Review", "Try Again");
  f.link("Try Again", "Second Try", 0);
  f.link("Try Again", "Review Failed", 1);
  f.chain("Second Try", "Render Body");
  f.link("Review Failed", "Log Review", 0);
  f.link("Review Failed", "Video Message", 1);
  f.chain("Log Review", "Video Message", "Send Video", "Mark Sent");
  f.chain("Failure Facts", "Render Failed", "Stop");
  return f;
}

// ---------- RS Error: the error workflow of all the others ----------
function error() {
  const f = new Flow("RS Error");
  f.add("Error In", "n8n-nodes-base.errorTrigger", 1, {});
  f.code("Facts", "error/facts.js");
  f.pg("Who", `SELECT c.shop_id, c.order_id, s.channel, s.external_id, s.language
FROM exec_context c LEFT JOIN shops s ON s.id = c.shop_id WHERE c.execution_id = $1`, "[$json.execution_id]", { onError: "continueRegularOutput" });
  f.pg("Log Error", "INSERT INTO error_log (workflow, execution_id, shop_id, order_id, level, message) VALUES ($1, $2, $3::uuid, $4::uuid, 'error', $5)",
    `[$('Facts').first().json.workflow, $('Facts').first().json.execution_id, $json.shop_id ?? null, $json.order_id ?? null, $('Facts').first().json.message]`, { onError: "continueRegularOutput" });
  // One failure usually shows up more than once: a step fails, and so does every workflow waiting for it. Each run is logged, but only the first one in two
  // minutes for the same shop (or the same text, when no shop is known) is told: that one is the deepest, so it names the real step. One statement decides
  // (insert, or take over a key older than two minutes), so two runs at the same moment cannot both pass.
  f.pg("Dedupe", `INSERT INTO error_dedupe (key, at) VALUES ($1, now())
ON CONFLICT (key) DO UPDATE SET at = now() WHERE error_dedupe.at < now() - interval '2 minutes' RETURNING key`,
  "[$('Who').first().json.shop_id ? 'shop:' + $('Who').first().json.shop_id : 'text:' + $('Facts').first().json.message.slice(0, 200)]", { onError: "continueRegularOutput" });
  f.code("Plan", "error/plan.js");
  f.iff("First?", "$json.first");
  f.tg("Tell Hassan", tgText(ADMIN_CHAT, "={{ $json.admin_html }}"), { onError: "continueRegularOutput" });
  f.iff("Tell Shop?", "$('Plan').first().json.tell_shop");
  f.tg("Tell Shop", tgText("={{ $('Plan').first().json.shop_chat }}", "={{ $('Plan').first().json.shop_html }}"), { onError: "continueRegularOutput" });
  f.chain("Error In", "Facts", "Who", "Log Error", "Dedupe", "Plan", "First?");
  f.link("First?", "Tell Hassan", 0);
  f.chain("Tell Hassan", "Tell Shop?");
  f.link("Tell Shop?", "Tell Shop", 0);
  return f;
}

// In the order they are created; RS Error first, since the others name it
export const FLOWS = () => [error(), send(), falImage(), images(), production(), approve(), tools(), agent(), inbound()];
