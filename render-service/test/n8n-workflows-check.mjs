// Offline check of the Reel v2 bot n8n workflows (director/n8n/*.json): evaluates their expressions and Code nodes on
// sample data the way n8n does, and runs the requests they build through the render service's own validators.
//   node test/n8n-workflows-check.mjs
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { validateDirector } from "../src/auto/director.js";
import { listSkills } from "../src/skills.js";
import { validateDesign } from "../src/design.js";
import { brief, checkCaption, validateFields } from "../src/profiles.js";
import { CREATE_FIELDS, EDIT_FIELDS } from "../src/posts.js";
import { clean } from "../src/post-routes.js";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (f) => fs.readFileSync(path.join(ROOT, "director", "n8n", f), "utf8");
const raw1 = read("1-telegram-to-reel.json");
const raw3 = read("3-design-post.json");
const wf = JSON.parse(raw1);
const wf3 = JSON.parse(raw3);
const wf2 = JSON.parse(read("2-reel-finished.json"));
const LATIN = /[A-Za-z]/; // bot messages to Hassan are Arabic only
const prompt = fs.readFileSync(path.join(ROOT, "director", "director-prompt.md"), "utf8");
const example = JSON.parse(prompt.match(/```json\n([\s\S]*?)\n```/)[1]);
const N = (n, w = wf) => w.nodes.find((x) => x.name === n) ?? assert.fail(`no node ${n}`);
let checks = 0;
const ok = (label) => console.log(`ok  ${label}`) || checks++;

/** n8n-style "=...{{ expr }}..." with $json, $('Node') (.first() and the paired .item), $fromAI and $tool */
function evalParam(v, { $json = {}, outputs = {}, ai = {}, tool } = {}) {
  if (typeof v !== "string" || !v.startsWith("=")) return v;
  const $ = (n) => ({ first: () => ({ json: outputs[n] }), item: { json: outputs[n] } });
  const $fromAI = (k, d, t, dflt) => (k in ai ? ai[k] : dflt !== undefined ? dflt : assert.fail(`$fromAI ${k} missing`));
  const parts = v.slice(1).split(/(\{\{[\s\S]*?\}\}(?!\}))/);
  const vals = parts.map((p) => (p.startsWith("{{") ? new Function("$json", "$", "$fromAI", "$tool", `return (${p.slice(2, -2)});`)($json, $, $fromAI, tool) : p));
  return vals.length === 3 && vals[0] === "" && vals[2] === "" ? vals[1] : vals.join("");
}
const condOf = (node, i) => (node.parameters.rules ? node.parameters.rules.values[i] : node.parameters).conditions.conditions[0].leftValue;
const runCode = (node, input, outputs) => new Function("$", "$input", node.parameters.jsCode)((n) => ({ first: () => ({ json: outputs[n] }) }), { first: () => ({ json: input }) });
const targets = (from) => wf.connections[from].main.map((o) => o.map((t) => t.node));

const chat = { id: 123456789, type: "private" };
const trig = (message) => ({ "Telegram Trigger": { message } });
const skills = { skills: listSkills() };
// the render service's session answer (GET /sessions/tg-<chat>), with its real brief
const profile = {
  id: "s1",
  name: "أحذية التجربة",
  aliases: ["محل الأحذية"],
  type: "shoes",
  contact: { phone: "0780 123 4567", whatsapp: null, instagram: "@test.shoes", address: "" },
  colors: ["#c9a35b"],
  reelSeconds: 16,
  notes: ["never show price"],
  hashtags: ["#أحذية_التجربة"],
  logo: { file: "logo.png", transparent: true },
  templates: [
    {
      n: 1,
      file: "1.jpg",
      caption: "قالب العروض",
      width: 1024,
      height: 1024,
      freeArea: { x: 36, y: 264, w: 952, h: 420 },
      elements: [
        { n: 1, kind: "element", where: "top-left", box: { x: 52, y: 28, w: 224, h: 236 }, color: "#d6bd98" },
        { n: 2, kind: "frame", where: "bottom-right", box: { x: 664, y: 824, w: 360, h: 168 }, inside: { x: 700, y: 852, w: 200, h: 100 }, color: "#b3a793" },
      ],
      slots: [
        { name: "السعر", place: "inside 2", box: { x: 755, y: 907, w: 177, h: 88 } },
        { name: "العمر", place: "above 2", box: { x: 700, y: 772, w: 340, h: 73 } },
      ],
      confirmed: true,
    },
  ],
};
const shops = [{ id: "s1", name: profile.name, type: "shoes" }, { id: "s2", name: "مخبز التجربة", type: "food" }];
const TEMPLATE_IMAGE = "data:image/jpeg;base64,VFBM";
const session = (p) => ({ chat: "tg-123456789", shop: p ? { id: p.id, name: p.name, type: p.type } : null, noShop: false, designShop: p ? p.id : "", photoSet: p ? `tg-123456789-${p.id}` : "tg-123456789", memoryKey: p ? `tg-123456789-${p.id}` : "tg-123456789", shops, profile: p, template: p ? { n: 1, confirmed: true, slots: ["السعر", "العمر"], image: TEMPLATE_IMAGE } : null, brief: brief(p, false, shops) });
const S1 = session(profile);

// 1. routing + chat restriction; the session is read first for every message
const route = (message) => {
  const sw = N("Route");
  const hit = sw.parameters.rules.values.findIndex((_, i) => evalParam(condOf(sw, i), { outputs: { ...trig(message), Session: S1 } }) === true);
  return hit < 0 ? null : sw.parameters.rules.values[hit].outputKey;
};
assert.equal(route({ chat, photo: [{ file_id: "a" }] }), "photo");
assert.equal(route({ chat, document: { mime_type: "image/jpeg", file_id: "d" } }), "image file");
assert.equal(route({ chat, text: "سوّيلي ريل للقندرة" }), "text");
assert.equal(route({ chat, text: "  " }), null);
for (const t of ["ابدأ من جديد", " ابدا من جديد ", "إبدأ من جديد!", "ابدأ  من  جديد.", "/new", "/new@ReelStudioBot"]) assert.equal(route({ chat, text: t }), "start over", t);
for (const t of ["لا تبدأ من جديد", "ابدأ من جديد بالتصميم", "/newest", "سوي تصميم جديد"]) assert.equal(route({ chat, text: t }), "text", t);
for (const t of ["/classic", "/classic@ReelStudioBot", " /classic ", "الطريقة القديمة", "الطريقة  القديمة!", "/classic."]) assert.equal(route({ chat, text: t }), "classic", t);
for (const t of ["/builder", "/builder@ReelStudioBot", "الطريقة الجديدة", " الطريقة الجديدة. "]) assert.equal(route({ chat, text: t }), "builder", t);
for (const t of ["/classicx", "classic", "/builders", "ارجع للطريقة القديمة بالتصميم", "سوي بالطريقة الجديدة", "الطريقة القديمة شلونها"]) assert.equal(route({ chat, text: t }), "text", t);
assert.equal(route({ chat, sticker: {} }), null);
const filled = JSON.parse(JSON.stringify(N("Only my chat")).replaceAll("CHAT_ID_HERE", "123456789"));
assert.equal(evalParam(condOf(filled, 0), { $json: { message: { chat } } }), true);
assert.equal(evalParam(condOf(filled, 0), { $json: { message: { chat: { id: 5 } } } }), false);
assert.equal(evalParam(condOf(N("Only my chat"), 0), { $json: { message: { chat } } }), false, "unfilled placeholder blocks everyone");
assert.equal(N("Telegram Trigger").parameters.additionalFields.chatIds, "CHAT_ID_HERE");
assert.equal(N("Telegram Trigger").parameters.additionalFields.download, undefined);
assert.deepEqual([targets("Only my chat"), targets("Session")], [[["Session"]], [["Route"]]]);
assert.equal(N("Session").parameters.method, "POST");
assert.equal(evalParam(N("Session").parameters.url, { outputs: trig({ chat }) }), "http://render-v2:8080/sessions/tg-123456789/messages");
assert.deepEqual(JSON.parse(evalParam(N("Session").parameters.jsonBody, { outputs: trig({ chat, message_id: 77, text: "السعر ٧٠٠٠" }) })), { id: 77, text: "السعر ٧٠٠٠" }, "every message is noted in the shop's log");
assert.deepEqual(JSON.parse(evalParam(N("Session").parameters.jsonBody, { outputs: trig({ chat, message_id: 78, photo: [{}], caption: "بـ 7000" }) })), { id: 78, text: "بـ 7000" }, "a photo's caption too");
assert.deepEqual(JSON.parse(evalParam(N("Session").parameters.jsonBody, { outputs: trig({ chat, message_id: 79, photo: [{}] }) })), { id: 79, text: "" });
assert.equal(evalParam(N("Get file").parameters.fileId, { outputs: trig({ chat, photo: [{ file_id: "s" }, { file_id: "L" }] }) }), "L");
ok("routing (start over only for the whole message «ابدأ من جديد» or /new) + chat restriction; the session is read before routing");

// 2. paid safety: start_reel is reachable only through the approval node; design_post needs none
const c = wf.connections;
assert.deepEqual(c.start_reel, { ai_tool: [[{ node: "Confirm reel", type: "ai_tool", index: 0 }]] });
assert.equal(c["Confirm reel"].ai_tool[0][0].node, "AI Agent");
assert.equal(N("Confirm reel").type, "n8n-nodes-base.telegramHitlTool");
assert.equal(N("Confirm reel").parameters.chatApproval, true);
assert.equal(N("Confirm reel").parameters.approverIds, "CHAT_ID_HERE");
for (const [from, outs] of Object.entries(c)) if (from !== "start_reel") for (const t of Object.values(outs).flat(2)) assert.notEqual(t.node, "start_reel", `${from} connects to start_reel`);
const TOOLS = ["photo_count", "clear_photos", "read_skill", "cut_out", "design_post", "design_template", "test_plan", "use_shop", "save_profile", "save_logo", "save_template", "set_slots", "change_template", "post_new", "post_edit", "save_background"];
for (const t of TOOLS) assert.equal(c[t].ai_tool[0][0].node, "AI Agent", t);
ok("paid safety wiring (start_reel only behind Confirm reel)");

// 3a. photos go to the active shop's photo set, with their caption; a captioned photo also reaches the agent
const photoMsg = { chat, message_id: 18, photo: [{ file_id: "s" }, { file_id: "L" }], caption: "Put the jacket on this bg" };
const added = JSON.parse(evalParam(N("Add photo").parameters.jsonBody, { $json: { base64: "QUJD" }, outputs: { ...trig(photoMsg), Session: S1 } }));
assert.deepEqual(added, { set: "tg-123456789-s1", order: 18, base64: "QUJD", name: "photo.jpg", caption: "Put the jacket on this bg" });
assert.equal(JSON.parse(evalParam(N("Add photo").parameters.jsonBody, { $json: { base64: "QUJD" }, outputs: { ...trig({ ...photoMsg, caption: undefined }), Session: session(null) } })).set, "tg-123456789", "no shop: the chat's own set");
assert.deepEqual(targets("Photo saved?"), [["Dropped one?"], ["Reply photo error"]]);
assert.deepEqual([targets("Dropped one?"), targets("Reply photo dropped")], [[["Reply photo dropped"], ["Has caption?"]], [["Has caption?"]]]);
const dropped = { statusCode: 200, body: { count: 10, number: 10, dropped: { number: 2 }, notice: "📸 الصور وصلت 10، فشلت أقدم صورة منتج (صورة 2) وحفظت الجديدة." } };
assert.equal(evalParam(condOf(N("Dropped one?"), 0), { $json: dropped }), true);
assert.equal(evalParam(condOf(N("Dropped one?"), 0), { $json: { statusCode: 200, body: { count: 3 } } }), false);
assert.equal(evalParam(N("Reply photo dropped").parameters.text, { $json: dropped, outputs: trig(photoMsg) }), dropped.body.notice);
const perr = (body) => evalParam(N("Reply photo error").parameters.text, { $json: { statusCode: 400, body }, outputs: trig(photoMsg) });
assert.equal(perr({ error: "photo is too small (60x60)", ar: "⚠️ الصورة صغيرة كلش. دز صورة أكبر وأوضح." }), "⚠️ الصورة صغيرة كلش. دز صورة أكبر وأوضح.");
assert.equal(perr({ error: "something English" }), "⚠️ الصورة ما انحفظت، دزها مرة ثانية.", "never the English error");
assert.deepEqual(targets("Has caption?"), [["Wait for album"], []]);
assert.deepEqual(targets("Wait for album"), [["Photos"]]);
assert.equal(evalParam(condOf(N("Has caption?"), 0), { outputs: trig(photoMsg) }), true);
assert.equal(evalParam(condOf(N("Has caption?"), 0), { outputs: trig({ ...photoMsg, caption: "  " }) }), false);
assert.deepEqual([N("Wait for album").type, N("Wait for album").parameters], ["n8n-nodes-base.wait", { amount: 3, unit: "seconds" }]);
assert.equal(evalParam(N("Photos").parameters.url, { outputs: { Session: S1 } }), "http://render-v2:8080/auto-reel/photos/tg-123456789-s1?view=agent");
ok("photos: saved in the active shop's set with their caption; a captioned photo reaches the agent after a 3 s wait (albums)");

// 3b. start over: the active shop's photos and memory are cleared (the shop stays), then Hassan gets a confirmation
assert.deepEqual(targets("Route"), [["Get file"], ["Get file"], ["Clear photos"], ["Switch builder"], ["Switch builder"], ["Photos"]]);
assert.deepEqual(targets("Clear photos"), [["Forget chat"]]);
assert.deepEqual(targets("Forget chat"), [["Reply start over"]]);
const cp = N("Clear photos");
assert.equal(cp.parameters.method, "DELETE");
assert.equal(evalParam(cp.parameters.url, { outputs: { Session: S1 } }), "http://render-v2:8080/auto-reel/photos/tg-123456789-s1");
assert.equal(cp.onError, "continueRegularOutput");
const fc = N("Forget chat");
assert.deepEqual([fc.type, fc.typeVersion, fc.parameters, fc.onError], ["@n8n/n8n-nodes-langchain.memoryManager", 1.1, { mode: "delete", deleteMode: "all" }, "continueRegularOutput"]);
assert.deepEqual(c["Simple Memory"].ai_memory[0].map((t) => t.node), ["AI Agent", "Forget chat"], "Forget chat clears the agent's own memory (same node, same session key)");
const so = (p, m, s = S1) => evalParam(N("Reply start over").parameters.text, { outputs: { ...trig({ chat, text: "/new" }), Session: s, "Clear photos": p, "Forget chat": m } });
assert.equal(so({ statusCode: 200, body: { removed: 4 } }, { success: true }), "✅ بدينا من جديد («أحذية التجربة»): مسحت الصور (4) والمحادثة. دز صور المنتج الجديد.");
assert.equal(so({ statusCode: 200, body: { removed: 0 } }, { success: true }, session(null)), "✅ بدينا من جديد: مسحت الصور (0) والمحادثة. دز صور المنتج الجديد.");
assert.equal(so({ statusCode: 500, body: { error: "disk <full>" } }, { success: true }), "⚠️ الصور ما انمسحت، جرب مرة ثانية.\n✅ المحادثة انمسحت.");
assert.equal(so({ error: "connect ECONNREFUSED" }, { error: "boom" }), "⚠️ الصور ما انمسحت، جرب مرة ثانية.\n⚠️ المحادثة ما انمسحت، جرب مرة ثانية.", "Arabic only, no English error");
ok("start over: clears the active shop's photos (DELETE) and its memory (Chat Memory Manager on the same memory), confirms with the shop's name or says what failed");

// 3c. «/classic» and «/builder»: the active shop's post builder switch, answered before the agent (it is never involved)
const sb = N("Switch builder");
assert.deepEqual([sb.parameters.method, evalParam(sb.parameters.url, { outputs: trig({ chat }) })], ["POST", "http://render-v2:8080/sessions/tg-123456789/post-builder"]);
const swBody = (text) => JSON.parse(evalParam(sb.parameters.jsonBody, { outputs: trig({ chat, text }) }));
for (const t of ["/classic", "/classic@ReelStudioBot", "الطريقة القديمة"]) assert.deepEqual(swBody(t), { on: false }, t);
for (const t of ["/builder", "/builder@ReelStudioBot", "الطريقة الجديدة"]) assert.deepEqual(swBody(t), { on: true }, t);
assert.equal(sb.parameters.options.response.response.neverError, true);
assert.deepEqual([targets("Switch builder"), c["Reply switch"]], [[["Reply switch"]], undefined], "the command ends with its reply: the agent never sees it");
const rs = (j) => evalParam(N("Reply switch").parameters.text, { $json: j, outputs: trig({ chat }) });
assert.equal(rs({ statusCode: 200, body: { ar: "✅ رجعت «أ&ب» للطريقة القديمة بالتصميم." } }), "✅ رجعت «أ&amp;ب» للطريقة القديمة بالتصميم.");
assert.equal(rs({ statusCode: 400, body: { error: "no shop is active", ar: "⚠️ اختار المحل أول (شغلي على ...)، وبعدها غير الطريقة." } }), "⚠️ اختار المحل أول (شغلي على ...)، وبعدها غير الطريقة.");
assert.equal(rs({ statusCode: 500, body: { error: "boom" } }), "⚠️ ما كدرت أغير الطريقة، جرب مرة ثانية.");
assert.doesNotMatch(rs({ error: "ECONNREFUSED" }), LATIN, "Arabic only, no English error");
ok("«/classic» and «/builder» (also الطريقة القديمة / الطريقة الجديدة, whole message only): routed before the agent to the active shop's switch, the service's Arabic line is the reply");

// 3. agent input (shop brief, every photo listed with its caption; images: the template being worked on, with its
// slots labelled, first, then the newest photos, 3 in all), memory, model, system prompt
const listed = (n, caption, preview) => ({ number: n, width: 1280, height: 714, caption, ...(preview ? { preview: `data:image/jpeg;base64,QUJD${n}` } : {}) });
const set = { set: "tg-123456789-s1", count: 4, used: 3, ignored: 1, maxPhotos: 10, photos: [listed(1, null, false), listed(2, null, true), listed(3, "جاكيت", true), listed(4, "Put the jacket on this bg", true)] };
const outs = { ...trig({ chat, message_id: 30, text: " قندرة رجالي " }), Session: S1, Photos: set, "Director prompt": { data: prompt }, Skills: skills };
const [{ json: inJson, binary }] = runCode(N("Agent input"), {}, outs);
assert.equal(inJson.chatInput, [
  "قندرة رجالي",
  "",
  S1.brief,
  "[4 photo(s) saved (at most 10):",
  "Photo 1: 1280x714",
  "Photo 2: 1280x714",
  'Photo 3: 1280x714 - caption: "جاكيت"',
  'Photo 4: 1280x714 - caption: "Put the jacket on this bg"',
  "The attached images, in order, are template 1 (the saved template we are working on, its text slots labelled: السعر, العمر), Photo 3, Photo 4.",
  "A reel uses Photo 1-3.]",
].join("\n"));
assert.equal(inJson.sessionId, "tg-123456789-s1");
assert.match(inJson.chatInput, /template 1 «قالب العروض» 1024x1024 \(square\): slots «السعر» \(inside 2\), «العمر» \(above 2\); confirmed: design on it with design_template \(template 1\)/);
assert.match(inJson.chatInput, /Notes \(always follow them\): never show price/);
assert.deepEqual(Object.keys(binary), ["template", "photo3", "photo4"], "the template first, then the 2 newest photos");
assert.deepEqual(binary.template, { data: "VFBM", mimeType: "image/jpeg", fileName: "template-1.jpg" });
const [{ binary: noTemplate }] = runCode(N("Agent input"), {}, { ...outs, Session: { ...S1, template: null } });
assert.deepEqual(Object.keys(noTemplate), ["photo2", "photo3", "photo4"], "no template: the newest 3 photos");
const [{ json: fromCaption }] = runCode(N("Agent input"), {}, { ...outs, ...trig(photoMsg) });
assert.ok(fromCaption.chatInput.startsWith("(the caption of the photo just sent) Put the jacket on this bg\n\n[Active shop:"));
const [{ json: empty, binary: noImages }] = runCode(N("Agent input"), {}, { ...outs, Session: session(null), Photos: { count: 0, photos: [] } });
assert.match(empty.chatInput, /\[No shop is active\. Shops: s1 «أحذية التجربة» \(shoes\), s2 «مخبز التجربة» \(food\)\. Before any design ask Hassan which shop/);
assert.match(empty.chatInput, /\[no photos saved yet\]$/);
assert.deepEqual(noImages, {});
const [{ json: onlyTpl, binary: tplOnly }] = runCode(N("Agent input"), {}, { ...outs, Photos: { count: 0, photos: [] } });
assert.match(onlyTpl.chatInput, /\[no photos saved yet; the attached image is template 1 \(the saved template/);
assert.deepEqual(Object.keys(tplOnly), ["template"]);
assert.equal(evalParam(N("Simple Memory").parameters.sessionKey, { outputs: outs }), "tg-123456789-s1", "one conversation per shop");
assert.equal(evalParam(N("Simple Memory").parameters.sessionKey, { outputs: { Session: session(null) } }), "tg-123456789");
assert.equal(N("Groq Chat Model").parameters.model, "qwen/qwen3.8-27b");
assert.equal(N("Groq Chat Model").parameters.options.maxTokensToSample, 8192);
const sys = evalParam(N("AI Agent").parameters.options.systemMessage, { outputs: outs });
assert.ok(sys.startsWith('أنت بوت "AI Reel Studio"') && sys.endsWith(`قواعد المخرج:\n${prompt}`), "bot instructions, then the director prompt unchanged at the end");
for (const s of ["design-post", "instagram-caption", "post-builder"]) assert.ok(sys.includes(`- ${s}: ${skills.skills.find((x) => x.name === s).when}`), `skill ${s} in the list`);
assert.ok(sys.includes("اقرا المهارة بـ read_skill أول شي"), "read the skill first");
assert.ok(sys.includes("12 أو 16 أو 20 ثانية") && sys.includes("لا تخترع سعر أو عرض أو رقم أو عنوان"), "ask for price/length, never invent");
for (const t of [...TOOLS, "start_reel"]) assert.ok(sys.includes(t), t);
for (const line of [
  // honesty (D)
  "إذا طلب يحتاج شي ما تكدر تسويه أو صورة ما توصلك، كول هذا بصراحة. لا تسوي شي ثاني وتكول إنه هو المطلوب.",
  "إذا شي ما صار، كول لحسن بكلمات بسيطة شنو ما صار وشنو تحتاج منه. لا تعيد المحاولة بشي ثاني بدون ما تسأله.",
  "لا تحچي عن الأدوات أو شلون تشتغل الأشياء أبداً: لا تكول «الأداة ترفض» ولا تشرح ليش. ماكو كلام تقني بالچات.",
  "إذا تحتاج معلومة، اسأل بسطر واحد قصير بس (مثل «شكد السعر والعمر؟»). لا تقترح أرقام أو أمثلة بسؤالك.",
  "الأرقام والأسعار تكتبها مثل ما كتبها حسن بالضبط: إذا كتب 7000 تبقى 7000 (مو ٧٠٠٠ ولا 7,000)، وإذا كتب ٧٠٠٠ تبقى ٧٠٠٠.",
  "لا تاخذ سعر أو عمر أو أي رقم من صورة قالب أو منتج قديم: الأرقام من كلام حسن بس.",
  "إذا حسن سأل سؤال (تكدر؟ ممكن؟ شلون؟ شنو رأيك؟)، جاوب بكلام بس. لا تسوي تصميم ولا خطة ولا ريل إلا إذا طلب بوضوح (سوي، صمم، دز، ابدي).",
  // saved templates and slots
  "استعمل set_slots: الاسم من كلامه، والمكان مثل inside 2 أو above 2 أو below 2 أو left of 2 أو right of 2 أو corner bottom-left. اليمين واليسار مثل ما يشوف حسن الصورة.",
  "التصميم على قالب محفوظ: design_template برقم القالب ورقم صورة المنتج وقيم الأماكن بالاسم (السعر=...). لا تكتب HTML للقالب ولا تضيف أي نص برا أماكنه.",
  "قيم الأماكن اللي بيها أرقام لازم حسن كتبها بنفس الشكل بوحدة من رسائله من دز صورة المنتج. إذا ناقصة، اسأله بسطر واحد قصير قبل التصميم (مثل «شكد السعر والعمر؟»)، بدون أمثلة وبدون شرح.",
  "ويه كل رسالة توصلك صورة القالب اللي شغالين عليه بأماكن النصوص (أول صورة).",
  "الريل يستعمل Photo 1 إلى 3 بس.",
  "cut_out على صورة المنتج، وبعدين design_post بالخلفية photo-N.jpg والمنتج cutout-N.png",
  // templates and the new-product rule
  "حط المنتج بس. لا تضيف نص ولا سعر ولا اسم محل ولا رقم إلا إذا حسن طلبها بنفس الطلب.",
  "لا تكتب اسم المحل من الشعار أبداً، هو موجود بالقالب.",
  "لما توصف القالب لحسن بالچات، لا تذكر اسم المحل ولا تعيد كتابة أي شي من الشعار.",
  "قياس التصميم نفس شكل القالب (الأبعاد بقائمة الصور): مربع يعني square، عمودي 4:5 يعني post، 9:16 يعني story.",
  "المنتج ياخذ 75 إلى 90% من المساحة الفارغة بالقالب. إذا حسن كال «صغير» أو «خليه مناسب» يعني كبّره.",
  "كل منتج جديد يبدي من الصفر: لا تستعمل سعر أو عرض أو تفاصيل منتج قبله بالمحادثة.",
  "كل ردودك بالعربي بس. لا تنقل لحسن أي نص إنكليزي من أداة أو خطأ.",
  "حسن يكدر يكتب «ابدأ من جديد» أو /new: هذا يمسح الصور والمحادثة كلها.",
  "إذا حسن يريد ألوان المنتج الأصلية بالضبط، دز colorMatch: false.",
  // shops (F) and captions (G)
  "إذا حسن كال «شغلي على ...»، استعمل use_shop بالـ id مالته من القائمة. «بدون محل» يعني use_shop بـ none.",
  "قبل أي تصميم لازم يكون اكو محل شغال أو «بدون محل». إذا ماكو، اسأل حسن أي محل.",
  "لما تصمم، اذكر اسم المحل الشغال برسالتك.",
  "معلومات التواصل وطول الريل والألوان تاخذها من ملف المحل ولا تسأل عنها.",
  "اسم المحل والأرقام والحسابات والعنوان انسخها حرف بحرف من رسالة حسن الحالية.",
  "الأسعار ما تنحفظ بالملف: كل منتج سعره من حسن.",
  "القالب ما ينفع للتصميم إلا بعد ما حسن يأكد: change_template بـ confirm.",
  "ويه كل تصميم اكتب كابشن انستغرام بالعراقي بحقل caption مال design_post أو design_template، حسب مهارة instagram-caption.",
  // the post builder
  "بوستات القطع (فقط إذا رسالة المحل تكول Post builder: ON):",
  "اقرا مهارة post-builder أول، وبعدين post_new. أي تعديل (كبر، صغر، حرك، شيل، بدل، غير، رجعها) بـ post_edit على آخر بوست. لا تستعمل design_post للمنتج.",
  "الحجم بوست، وإذا حسن كال «ستوري» يصير story، و«مربع» square.",
  "خليها فارغة، المحل يستعمل خلفيته المحفوظة وإذا ماكو الكحلي. إذا حسن دز صورة خلفية (كابشنها خلفية) استعملها بـ photo:N.",
  "لا تخترع سعر ولا مقاس ولا بادج.",
  "رد بسطر واحد بس، ولا تكتب الكابشن ولا توصف الصورة.",
]) assert.ok(sys.includes(line), line);
ok("agent input (shop brief, all photos + captions, newest 3 attached), memory per shop, Groq qwen3.8-27b with 8192 tokens, instructions (honesty, templates, shops, captions, skills, director prompt last)");

// 4. the plan: start_reel body passes validateDirector (risks a list), test_plan text, approval message
const ai = { ...example, offer: example.offer, accent: "" };
const body = JSON.parse(evalParam(N("start_reel").parameters.jsonBody, { outputs: outs, ai }));
assert.deepEqual(Object.keys(body), ["photoSet", "director", "callbackUrl", "meta"]);
assert.equal(body.photoSet, "tg-123456789-s1");
assert.deepEqual(body.director.risks, example.risks);
assert.equal(body.director.accent, null);
assert.equal(validateDirector(body.director, 3).reelSeconds, 16);
const asString = JSON.parse(evalParam(N("start_reel").parameters.jsonBody, { outputs: outs, ai: { ...ai, risks: "only one" } }));
assert.deepEqual(asString.director.risks, ["only one"]);
const calls = [...raw1.matchAll(/\$fromAI\('([a-z_]+)'[^)]*\)/g)].map((m) => [m[1], m[0]]);
const byKey = new Map();
for (const [k, s] of calls) assert.equal(byKey.get(k) ?? s, s, `$fromAI ${k} differs`), byKey.set(k, s);
const plan = evalParam(N("test_plan").parameters.text, { outputs: outs, ai: { ...ai, product: "shoe <b>&" } });
assert.ok(plan.startsWith("🧪 خطة تجريبية") && plan.includes(`الكلمات: ${example.words.join(" / ")}`) && plan.includes("الكلفة إذا بدينا: حوالي $0.80") && !plan.includes('["'), plan);
assert.doesNotMatch(plan, LATIN, "the plan message is Arabic only (the English internals stay out)");
for (const params of [ai, { toolParameters: ai }, JSON.stringify(ai)]) {
  const msg = evalParam(N("Confirm reel").parameters.message, { tool: { name: "start_reel", parameters: params } });
  assert.ok(msg.includes("الكلفة: حوالي $0.80 (10 ث × 0.08$)") && msg.includes(`الطول: ${example.reel_seconds} ثانية`), msg);
  assert.doesNotMatch(msg, LATIN, "the paid confirmation is Arabic only");
}
assert.deepEqual(N("Confirm reel").parameters.approvalOptions.values, { approvalType: "double", approveLabel: "✅ أكد", disapproveLabel: "❌ إلغاء" });
assert.equal(N("Confirm reel").parameters.unauthorizedReplyText, "ما مسموح.");
ok("start_reel body (the shop's photo set) passes validateDirector; test_plan text and the paid confirmation in Arabic only");

// 5. read_skill, cut_out and design_post
assert.equal(evalParam(N("read_skill").parameters.url, { ai: { name: "design-post" } }), "http://render-v2:8080/skills/design-post");
const co = N("cut_out");
assert.equal(evalParam(co.parameters.url, {}), "http://render-v2:8080/cutout");
assert.deepEqual(JSON.parse(evalParam(co.parameters.jsonBody, { outputs: outs, ai: { photo: 3 } })), { photoSet: "tg-123456789-s1", photo: 3 });
assert.equal(co.parameters.options.response.response.neverError, true, "a refusal reaches the agent as text");
const KEYS = ["html", "size", "photos", "cutouts", "colorMatch", "caption", "template", "slots", "shop", "photoSet", "sourceText"];
const sendOf = (toolName, ai, extra = {}) => Object.fromEntries(Object.entries(N(toolName).parameters.workflowInputs.value).map(([k, v]) => [k, evalParam(v, { outputs: { ...outs, ...extra }, ai })]));
for (const t of ["design_post", "design_template"]) {
  const n = N(t);
  assert.equal(n.type, "@n8n/n8n-nodes-langchain.toolWorkflow");
  assert.deepEqual(n.parameters.workflowId, { __rl: true, value: "REEL_BOT_3_ID", mode: "id" });
  assert.deepEqual(Object.keys(n.parameters.workflowInputs.value), KEYS, t);
  assert.deepEqual(n.parameters.workflowInputs.schema.map((s) => [s.id, s.type]), KEYS.map((k) => [k, { colorMatch: "boolean", template: "number" }[k] ?? "string"]), t);
  assert.match(n.parameters.description, /^Only when Hassan clearly asks for a design/, `${t}: never to answer a question`);
}
const mapping = N("design_post").parameters.workflowInputs;
const html = '<html><body><img src="photo-4.jpg"><img src="cutout-3.png"><h1>جديد</h1></body></html>';
const hassanSays = "سويلي بوست بـ 25000 للعمر 1-3";
const caption = "وصلنا جديد 👟 بـ 25000\nللطلب: 0780 123 4567\n#أحذية_التجربة #البصرة #أحذية";
const sent = sendOf("design_post", { html, size: "square", photos: "4", cutouts: "3", caption }, trig({ chat, message_id: 31, text: hassanSays }));
assert.deepEqual(sent, { html, size: "square", photos: "4", cutouts: "3", colorMatch: "true", caption, template: 0, slots: "", shop: "s1", photoSet: "tg-123456789-s1", sourceText: hassanSays });
assert.equal(evalParam(mapping.value.size, { ai: { caption } }), "post", "size defaults to post");
assert.equal(evalParam(mapping.value.cutouts, { ai: {} }), "", "no cut-outs unless the agent lists them");
assert.equal(evalParam(mapping.value.colorMatch, { ai: { colorMatch: false } }), false);
assert.throws(() => evalParam(mapping.value.caption, { ai: {} }), /\$fromAI caption missing/, "a caption is required");
assert.equal(evalParam(mapping.value.shop, { outputs: { Session: session(null) } }), "", "no shop chosen: the service refuses the design");
const tsent = sendOf("design_template", { template: 1, product_photo: 3, slot_values: "السعر=25000 د.ع\nالعمر=1-3 سنة", caption }, trig({ chat, message_id: 32, text: hassanSays }));
assert.deepEqual(tsent, { html: "", size: "", photos: "", cutouts: "3", colorMatch: "true", caption, template: 1, slots: "السعر=25000 د.ع\nالعمر=1-3 سنة", shop: "s1", photoSet: "tg-123456789-s1", sourceText: hassanSays });
assert.equal(sendOf("design_template", { template: 1, caption }).cutouts, "", "no product: an empty cut-out list");
assert.throws(() => sendOf("design_template", { product_photo: 3, caption }), /\$fromAI template missing/, "the template number is required");
ok("read_skill URL; cut_out body; design_post (a free page) and design_template (a saved template's slots) fill Reel v2 bot 3's inputs; the shop, photo set and Hassan's message come from the session and Telegram");

// 5b. shop tools: bodies from the agent plus the session key and Hassan's own words from Telegram
const tool = (name, aiVals, extra = {}) => {
  const n = N(name);
  const ctx = { outputs: { ...outs, ...extra }, ai: aiVals };
  return { method: n.parameters.method, url: evalParam(n.parameters.url, ctx), body: JSON.parse(evalParam(n.parameters.jsonBody, ctx)), neverError: n.parameters.options.response.response.neverError };
};
assert.deepEqual(tool("use_shop", { active: " s2 " }), { method: "PUT", url: "http://render-v2:8080/sessions/tg-123456789", body: { shop: "s2" }, neverError: true });
assert.deepEqual(tool("use_shop", { active: "none" }).body, { shop: "none" });
const words = "محل جديد اسمه مخبز التجربة رقمه 0770 111 2233";
const sp = tool("save_profile", { shop_or_new: "new", fields: { name: "مخبز التجربة", contact: { phone: "0770 111 2233" } } }, trig({ chat, message_id: 40, text: words }));
assert.deepEqual(sp, { method: "POST", url: "http://render-v2:8080/profiles/save", body: { shop: "new", fields: { name: "مخبز التجربة", contact: { phone: "0770 111 2233" } }, sourceText: words, chat: "tg-123456789" }, neverError: true });
validateFields(sp.body.fields, { create: true });
assert.equal(tool("save_profile", { shop_or_new: "s1", fields: { notes: [] } }, trig({ chat, caption: "شعار محل الأحذية", photo: [{}] })).body.sourceText, "شعار محل الأحذية", "a photo's caption is Hassan's words too");
assert.deepEqual(tool("save_logo", { shop: "s1", photo_number: 2 }), { method: "POST", url: "http://render-v2:8080/profiles/s1/logo", body: { photoSet: "tg-123456789-s1", photo: 2, inside: "keep", chat: "tg-123456789" }, neverError: true });
assert.equal(tool("save_logo", { shop: "s1", photo_number: 2, inside: "remove" }).body.inside, "remove");
assert.deepEqual(tool("save_template", { shop: "s1", photo_number: 1 }).body, { photoSet: "tg-123456789-s1", photo: 1, chat: "tg-123456789" }, "no empty caption sent");
assert.equal(tool("save_template", { shop: "s1", photo_number: 1, template_name: "قالب العروض" }).body.caption, "قالب العروض");
const ct = (vals) => tool("change_template", { shop: "s1", template: 1, ...vals });
assert.deepEqual([ct({ action: "confirm" }).method, ct({ action: "confirm" }).url, ct({ action: "confirm" }).body], ["PATCH", "http://render-v2:8080/profiles/s1/templates/1", { confirmed: true, chat: "tg-123456789" }]);
assert.deepEqual(ct({ action: "remove" }).body, { remove: true, chat: "tg-123456789" });
assert.deepEqual(ct({ action: "move", free_area: "60, 320, 960, 500" }).body, { freeArea: { x: 60, y: 320, w: 960, h: 500 }, chat: "tg-123456789" });
assert.deepEqual(ct({ action: "clear_slots" }).body, { clearSlots: true, chat: "tg-123456789" });
const slotList = [{ name: "السعر", place: "inside 2", sample: "25000 د.ع" }, { name: "العمر", place: "above 2" }];
assert.deepEqual(tool("set_slots", { shop: "s1", template: 1, slots: slotList }), { method: "PUT", url: "http://render-v2:8080/profiles/s1/templates/1/slots", body: { slots: slotList, chat: "tg-123456789" }, neverError: true });
assert.match(N("set_slots").parameters.toolDescription, /Left and right are as Hassan sees the picture/);
ok("shop tools: use_shop, save_profile (Hassan's words as sourceText), save_logo, save_template, set_slots, change_template build the service's requests");

// 5d. the post builder: the brief says ON or off; post_new and post_edit build the service's requests from the session
// (shop, photo set, the chat's last post) and Hassan's words, whatever the agent leaves empty is sent empty
const lastPost = { id: "p20261025-120000-abc123", version: 2, summary: "post; price price.tag bottom-right m (7500); background bg.navy; frame none" };
const ON = { ...S1, postBuilder: true, lastPost, brief: brief({ ...profile, postBuilder: true }, false, shops, lastPost) };
assert.match(ON.brief, /Post builder: ON\. Build a product post with post_new and change it with post_edit \(read the post-builder skill first/);
assert.match(ON.brief, /Last post p20261025-120000-abc123 \(version 2\)/);
assert.match(S1.brief, /Post builder: off\. Design with design_post and design_template as before\./);
assert.doesNotMatch(S1.brief, /post_new|Last post/, "a shop with the switch off hears nothing of the builder");
const hs = "سوي ستوري لهذا الجاكيت بـ 7500";
const piecesIn = [{ piece: "price.tag", spot: "bottom-right", value: "7500" }, { piece: "size.box", spot: "bottom-left" }, { piece: "logo", spot: "top-right" }];
const cap = "جاكيت رجالي بـ 7500 د.ع\n#البصرة";
const pn = tool("post_new", { post_photo: 2, post_size: "story", post_pieces: piecesIn, post_caption: cap }, { ...trig({ chat, message_id: 50, text: hs }), Session: ON });
assert.deepEqual(pn, { method: "POST", url: "http://render-v2:8080/posts", body: { chat: "tg-123456789", photoSet: "tg-123456789-s1", shop: "s1", photo: 2, size: "story", background: "", frame: "", pieces: piecesIn, caption: cap, sourceText: hs }, neverError: true });
for (const k of Object.keys(pn.body)) assert.ok(CREATE_FIELDS.includes(k), `post_new sends ${k}, which the service doesn't know`);
assert.equal(tool("post_new", { post_photo: 2, post_pieces: [], post_caption: cap }, { ...trig({ chat, text: hs }), Session: ON }).body.size, "post", "the size defaults to post");
assert.equal(tool("post_new", { post_photo: 2, post_pieces: [], post_caption: cap, post_background: "photo:4" }, { ...trig({ chat, text: hs }), Session: ON }).body.background, "photo:4");
assert.throws(() => tool("post_new", { post_photo: 2, post_pieces: [] }, { ...trig({ chat, text: hs }), Session: ON }), /\$fromAI post_caption missing/, "a caption is required");
assert.equal(tool("post_new", { post_photo: 2, post_pieces: [], post_caption: cap }, { ...trig({ chat, text: hs }), Session: session(null) }).body.shop, "", "no shop chosen: the service refuses");
const { background: noBg, frame: noFrame, ...withoutEmpty } = pn.body;
assert.deepEqual(clean(pn.body), withoutEmpty, "the empty background and frame are dropped: the shop's own background, no frame");
const pe = tool("post_edit", { edit_layer: "price", edit_action: "bigger" }, { ...trig({ chat, message_id: 51, text: "كبر السعر" }), Session: ON });
const empties = { direction: "", spot: "", piece: "", size: "", value: "", label: "", text: "", style: "", background: "", caption: "", canvas: "" };
assert.deepEqual(pe, { method: "POST", url: "http://render-v2:8080/posts/last/edits", body: { chat: "tg-123456789", photoSet: "tg-123456789-s1", shop: "s1", sourceText: "كبر السعر", layer: "price", action: "bigger", ...empties }, neverError: true });
for (const k of Object.keys(pe.body)) assert.ok(EDIT_FIELDS.includes(k), `post_edit sends ${k}, which the service doesn't know`);
assert.deepEqual(clean(pe.body), { chat: "tg-123456789", photoSet: "tg-123456789-s1", shop: "s1", sourceText: "كبر السعر", layer: "price", action: "bigger" }, "the service drops the empty fields");
const peUndo = tool("post_edit", { edit_action: "undo" }, { ...trig({ chat, text: "رجعها" }), Session: ON });
assert.deepEqual([peUndo.body.layer, peUndo.body.action], ["", "undo"]);
assert.equal(tool("post_edit", { edit_layer: "badge", edit_action: "move", edit_direction: "down" }, { ...trig({ chat, text: "نزله" }), Session: ON }).body.direction, "down");
assert.deepEqual([tool("post_edit", { edit_action: "resize", edit_canvas: "story" }, { ...trig({ chat, text: "حولها ستوري" }), Session: ON }).body.action, tool("post_edit", { edit_action: "resize", edit_canvas: "story" }, { ...trig({ chat, text: "حولها ستوري" }), Session: ON }).body.canvas], ["resize", "story"]);
assert.equal(tool("post_edit", { edit_action: "undo" }, { ...trig({ chat, text: "رجعها" }), Session: S1 }).url, "http://render-v2:8080/posts/last/edits", "always «the chat's last post»: the service looks it up (right after a post_new in the same turn too); with none it answers in Arabic");
assert.throws(() => tool("post_edit", { edit_layer: "price" }, { ...trig({ chat, text: "x" }), Session: ON }), /\$fromAI edit_action missing/, "an action is required");
assert.deepEqual(tool("save_background", { shop: "s1", photo_number: 4, background_name: "خلفية الشتاء" }, trig({ chat, message_id: 52, text: "احفظها خلفية باسم خلفية الشتاء" })), { method: "POST", url: "http://render-v2:8080/profiles/s1/backgrounds", body: { photoSet: "tg-123456789-s1", photo: 4, name: "خلفية الشتاء", sourceText: "احفظها خلفية باسم خلفية الشتاء", chat: "tg-123456789" }, neverError: true });
assert.match(N("post_new").parameters.toolDescription, /^Only when Hassan clearly asks for a product post or story and the shop brief says Post builder: ON/);
assert.match(N("post_edit").parameters.toolDescription, /changed false, tell Hassan its ar line/);
assert.equal(N("post_new").parameters.timeout ?? N("post_new").parameters.options.timeout, 180000);
for (const t of ["post_new", "post_edit"]) assert.equal(N(t).type, "n8n-nodes-base.httpRequestTool", `${t} is a plain service call: no paid action, no approval`);
ok("post builder: the brief says ON or off; post_new / post_edit / save_background build the service's requests from the session and Hassan's words; every field they send is one the service knows; empty fields are dropped; the last post is looked up by the service");

// 5c. the outbox: after the reply (or no reply), Hassan gets the queued cards, then the previews
assert.deepEqual(targets("Has reply?"), [["Reply"], ["Take outbox"]]);
assert.deepEqual([targets("Reply"), targets("Take outbox"), targets("Outbox items"), targets("Text?"), targets("Download outbox image")], [[["Take outbox"]], [["Outbox items"]], [["Text?"]], [["Send outbox text"], ["Download outbox image"]], [["Document?"]]]);
assert.deepEqual(targets("Document?"), [["Send outbox document"], ["Send outbox image"]]);
assert.equal(evalParam(condOf(N("Document?"), 0), { outputs: { "Text?": { type: "document", path: "/posts/p/image?v=1" } } }), true);
assert.equal(evalParam(condOf(N("Document?"), 0), { outputs: { "Text?": { type: "image", path: "/profiles/s1/logo/preview" } } }), false);
const doc = N("Send outbox document").parameters;
assert.deepEqual([doc.operation, doc.binaryData, doc.binaryPropertyName, doc.additionalFields.parse_mode], ["sendDocument", true, "data", "HTML"]);
assert.equal(evalParam(doc.additionalFields.caption, { outputs: { "Text?": { caption: "🏪 أزياء <ok> · نسخة 2" } } }), "🏪 أزياء &lt;ok&gt; · نسخة 2");
assert.equal(evalParam(N("Download outbox image").parameters.url, { $json: { path: "/posts/p20261025-120000-abc123/image?v=2" } }), "http://render-v2:8080/posts/p20261025-120000-abc123/image?v=2", "a post's file is fetched with its version");
assert.equal(evalParam(N("Take outbox").parameters.url, { outputs: outs }), "http://render-v2:8080/sessions/tg-123456789/outbox/take");
assert.deepEqual([N("Outbox items").type, N("Outbox items").parameters.fieldToSplitOut], ["n8n-nodes-base.splitOut", "items"]);
assert.equal(evalParam(condOf(N("Text?"), 0), { $json: { type: "text", text: "x" } }), true);
assert.equal(evalParam(condOf(N("Text?"), 0), { $json: { type: "image", path: "/p" } }), false);
assert.equal(evalParam(N("Send outbox text").parameters.text, { $json: { type: "text", text: "✅ حدثت الملف: «أ&ب»" }, outputs: outs }), "✅ حدثت الملف: «أ&amp;ب»");
assert.equal(evalParam(N("Download outbox image").parameters.url, { $json: { path: "/profiles/s1/templates/1/preview" } }), "http://render-v2:8080/profiles/s1/templates/1/preview");
const img = N("Send outbox image").parameters;
assert.deepEqual([img.operation, img.binaryData, img.binaryPropertyName, img.additionalFields.parse_mode], ["sendPhoto", true, "data", "HTML"]);
assert.equal(evalParam(img.additionalFields.caption, { outputs: { "Text?": { caption: "قالب 1 <ok>" } } }), "قالب 1 &lt;ok&gt;");
assert.equal(evalParam(img.chatId, { outputs: outs }), 123456789);
ok("outbox: taken after the reply, texts sent as messages and previews downloaded and sent as photos, all HTML-escaped");

// 6. workflow 3 (the design helper): its request passes the service's checks; the file carries the shop's name and
// the caption follows as a message
assert.equal(wf3.name, "Reel v2 bot 3: design post");
const trigger = N("When called by Reel v2 bot 1", wf3);
assert.equal(trigger.type, "n8n-nodes-base.executeWorkflowTrigger");
assert.deepEqual(trigger.parameters.workflowInputs.values.map((v) => [v.name, v.type]), mapping.schema.map((s) => [s.id, s.type]));
const rd = (j) => JSON.parse(evalParam(N("Render design", wf3).parameters.jsonBody, { $json: j }));
for (const [photos, want] of [["1", [1]], ["1, 3", [1, 3]], ["", []], ["7", [7]]]) {
  const req = rd({ ...sent, photos, cutouts: "", html: want.length ? `<img src="photo-${want.at(-1)}.jpg">` : "<p>x</p>" });
  assert.deepEqual(req.photos, want, photos);
  validateDesign(req);
}
const withCut = rd(sent);
assert.deepEqual([withCut.photos, withCut.cutouts, withCut.colorMatch, withCut.shop, withCut.caption, withCut.sourceText, withCut.template], [[4], [3], true, "s1", caption, hassanSays, undefined]);
validateDesign(withCut);
checkCaption(withCut.caption, profile, { sourceText: withCut.sourceText });
// a saved template: its number and the slot values, no html and no photos
const onTpl = rd(tsent);
assert.deepEqual(onTpl, { photoSet: "tg-123456789-s1", cutouts: [3], colorMatch: true, shop: "s1", caption, sourceText: hassanSays, template: 1, slots: "السعر=25000 د.ع\nالعمر=1-3 سنة" });
const tv = validateDesign(onTpl);
assert.deepEqual([tv.template, tv.html, tv.cutouts], [1, null, [3]]);
checkCaption(onTpl.caption, profile, { sourceText: onTpl.sourceText, allowed: ["25000 د.ع", "1-3 سنة"] });
assert.equal(rd({ ...sent, shop: "" }).shop, "", "no shop chosen reaches the service as \"\" (refused there)");
for (const off of [false, "false"]) {
  const req = rd({ ...sent, colorMatch: off });
  assert.equal(req.colorMatch, false, `colorMatch ${JSON.stringify(off)}`);
  assert.equal(validateDesign(req).colorMatch, false);
}
assert.equal(evalParam(condOf(N("Rendered?", wf3), 0), { $json: { statusCode: 201 } }), true);
assert.equal(evalParam(N("Download PNG", wf3).parameters.url, { $json: { body: { designId: "20261021-000000-abcdef" } } }), "http://render-v2:8080/design/20261021-000000-abcdef/image");
const send = N("Send file", wf3).parameters;
assert.ok(send.operation === "sendDocument" && send.binaryData === true && send.chatId === "CHAT_ID_HERE" && send.additionalFields.parse_mode === "HTML");
const rendered = { statusCode: 201, body: { designId: "d1", size: "post", shop: { id: "s1", name: "أحذية <التجربة>" }, caption, colorMatch: "no colour match: no cut-outs", warnings: [] } };
assert.equal(evalParam(send.additionalFields.caption, { outputs: { "Render design": rendered } }), "🏪 أحذية &lt;التجربة&gt;");
assert.equal(evalParam(send.additionalFields.caption, { outputs: { "Render design": { body: { shop: { id: "none", name: null } } } } }), "🏪 بدون محل");
assert.deepEqual(wf3.connections["Send file"].main[0].map((t) => t.node), ["Send caption"]);
assert.equal(evalParam(N("Send caption", wf3).parameters.text, { outputs: { "Render design": rendered } }), caption);
assert.equal(N("Send caption", wf3).parameters.chatId, "CHAT_ID_HERE");
const [{ json: done }] = runCode(N("Result", wf3), {}, { "Render design": rendered });
assert.deepEqual(done, { ok: true, designId: "d1", size: "post", shop: rendered.body.shop, sentAs: "a PNG file in Hassan's chat, then the caption as a message", colorMatch: "no colour match: no cut-outs", warnings: [] });
const [{ json: doneTpl }] = runCode(N("Result", wf3), {}, { "Render design": { ...rendered, body: { ...rendered.body, template: { n: 1, slots: { السعر: "25000" }, empty: ["العمر"] } } } });
assert.deepEqual(doneTpl.template, { n: 1, slots: { السعر: "25000" }, empty: ["العمر"] }, "the agent hears which slots stayed empty");
const [{ json: refused }] = runCode(N("Result: refused", wf3), { statusCode: 400, body: { error: "no shop is active: ask Hassan which shop" } }, {});
assert.deepEqual(refused, { ok: false, error: "no shop is active: ask Hassan which shop" });
ok("workflow 3: a free page or a saved template's slots (shop, caption, Hassan's message) pass validateDesign and checkCaption; the file is captioned 🏪 <shop>; the caption follows as a message; refusals go back to the agent");

// 7. replies, placeholders, no secrets
const reply = (j) => evalParam(N("Reply").parameters.text, { $json: j, outputs: outs });
assert.equal(reply({ output: "<think>x</think> تمام <ok>" }), "تمام &lt;ok&gt;");
assert.equal(reply({ error: "429 Rate limit reached for model" }), "⚠️ صار خلل وما كدرت أرد هسه، جرب بعد شوية.", "the agent's own failure: Arabic, not the English error");
// workflow 2 (the finished reel): Arabic only
const lookup = { "Look up reel": { body: { director: { product: "men's suede loafer", reelSeconds: 16 }, cost: { usd: 0.8 } } } };
const vcap = evalParam(wf2.nodes.find((n) => n.name === "Send video").parameters.additionalFields.caption, { outputs: lookup });
assert.equal(vcap, "🎬 الفيديو جاهز · 16 ثانية · الكلفة $0.8");
const failed = evalParam(wf2.nodes.find((n) => n.name === "Reply failed").parameters.text, { $json: { body: { error: "provider timeout", cost: { usd: 0.8 } } } });
assert.equal(failed, "⚠️ الفيديو ما اكتمل (الكلفة $0.8). جرب مرة ثانية.");
for (const t of [vcap, failed]) assert.doesNotMatch(t, LATIN);
assert.equal(evalParam(condOf(N("Has reply?"), 0), { $json: { output: "" }, outputs: outs }), false);
for (const n of [...wf.nodes, ...wf3.nodes].filter((n) => n.type === "n8n-nodes-base.telegram" && ["sendMessage", "sendPhoto", "sendDocument"].includes(n.parameters.operation))) assert.equal(n.parameters.additionalFields.parse_mode, n.parameters.operation === "sendMessage" || n.parameters.additionalFields.caption ? "HTML" : undefined, n.name);
assert.equal((raw1.match(/CHAT_ID_HERE/g) || []).length, 4);
assert.equal((raw1.match(/REEL_BOT_3_ID/g) || []).length, 2);
assert.equal((raw3.match(/CHAT_ID_HERE/g) || []).length, 2);
for (const r of [raw1, raw3]) assert.equal(/Bearer [A-Za-z0-9]|gsk_|eyJ[A-Za-z0-9_-]{10,}/.test(r), false, "no secrets");
ok(`replies, placeholders (CHAT_ID_HERE 4 + 2, REEL_BOT_3_ID 2), no secrets (${wf.nodes.length} + ${wf3.nodes.length} nodes)`);
console.log(`\nall ${checks} checks passed`);
