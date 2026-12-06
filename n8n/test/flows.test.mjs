// The RS workflows without n8n: their shape, and the logic of their Code nodes run against fake inputs. Nothing here reaches a network.
//   node --test n8n/test/
import assert from "node:assert/strict";
import { test } from "node:test";
import { FLOWS } from "../flows.mjs";
import { codeBody, CRED } from "../lib.mjs";

const flows = FLOWS().map((f) => f.json());
const byName = Object.fromEntries(flows.map((w) => [w.name, w]));
const nodesOf = (w) => Object.fromEntries(w.nodes.map((n) => [n.name, n]));

// Runs a Code node's body. named: {node name: json or [json, ...]}; input: the items coming in
async function run(file, { input = [{}], named = {}, runIndex = 0 } = {}) {
  const items = (j) => (Array.isArray(j) ? j : [j]).map((json) => ({ json }));
  const $ = (name) => {
    const has = name in named;
    if (has && named[name]?.__runs) {                              // a node that ran more than once: all(branch, run) gives that run's items, the others the last run's
      const runs = named[name].__runs;
      const of = (r) => items(runs[r ?? runs.length - 1]);
      return { isExecuted: true, all: (b, r) => of(r), first: () => of()[0], last: () => of().slice(-1)[0] };
    }
    const list = has ? items(named[name]) : [];
    return { isExecuted: has, all: () => list, first: () => list[0], last: () => list[list.length - 1] };
  };
  const $input = { first: () => items(input)[0], all: () => items(input) };
  const fn = new (Object.getPrototypeOf(async function () {}).constructor)("$", "$input", "$runIndex", codeBody(file));
  return (await fn($, $input, runIndex)).map((i) => i.json);
}

// ---------- shape ----------
test("there are the nine workflows, and every connection lands on a node that exists", () => {
  assert.deepEqual(Object.keys(byName).sort(), ["RS Agent", "RS Approve", "RS Error", "RS Images", "RS Inbound", "RS Production", "RS Send", "RS Tools", "RS fal Image"].sort());
  for (const w of flows) {
    const names = new Set(w.nodes.map((n) => n.name));
    for (const [from, c] of Object.entries(w.connections)) {
      assert.ok(names.has(from), `${w.name}: ${from}`);
      for (const t of Object.values(c).flat(2)) assert.ok(names.has(t.node), `${w.name}: ${from} -> ${t.node}`);
    }
  }
});

test("every node except a trigger or a tool's part has something leading to it", () => {
  for (const w of flows) {
    const reached = new Set(Object.values(w.connections).flatMap((c) => Object.values(c).flat(2).map((t) => t.node)));
    const sub = new Set(Object.entries(w.connections).filter(([, c]) => !c.main).map(([n]) => n));
    for (const n of w.nodes) {
      if (/trigger/i.test(n.type) || sub.has(n.name)) continue;
      assert.ok(reached.has(n.name), `${w.name}: nothing leads to ${n.name}`);
    }
  }
});

test("only RS Inbound, RS Send and RS Error know Telegram", () => {
  for (const w of flows) {
    const telegram = w.nodes.filter((n) => /telegram/i.test(n.type));
    if (!["RS Inbound", "RS Send", "RS Error"].includes(w.name)) assert.deepEqual(telegram.map((n) => n.name), [], w.name);
  }
});

test("credentials are named, only the five, with no secret or id in the build", () => {
  const allowed = new Set(Object.values(CRED));
  for (const w of flows) {
    for (const n of w.nodes) {
      for (const c of Object.values(n.credentials ?? {})) {
        assert.ok(allowed.has(c.name), `${w.name}/${n.name}: ${c.name}`);
        assert.equal(c.id, undefined);
      }
    }
    assert.doesNotMatch(JSON.stringify(w), /Bearer [A-Za-z0-9]|gsk_[A-Za-z0-9]|\bKey [a-f0-9-]{20,}/);
  }
});

test("the timeouts and the model are as asked", () => {
  assert.equal(byName["RS Agent"].settings.executionTimeout, 120);
  assert.equal(byName["RS Production"].settings.executionTimeout, 1200);
  const g = nodesOf(byName["RS Agent"])["Groq Model"];
  assert.equal(g.parameters.model, "openai/gpt-oss-120b");
  assert.equal(g.parameters.options.temperature, 0.6);
});

test("the agent has its seven tools, and RS Tools routes each of them", () => {
  const names = ["check_photos", "check_text", "get_catalogue", "shop_profile_get", "shop_profile_set", "make_images", "show_card"];
  const a = nodesOf(byName["RS Agent"]);
  for (const t of names) assert.equal(a[t].type, "@n8n/n8n-nodes-langchain.toolWorkflow", t);
  const keys = nodesOf(byName["RS Tools"]).Route.parameters.rules.values.map((v) => v.outputKey);
  assert.deepEqual(keys, names);
});

test("each Send Album node holds exactly its pictures as fixed items (the live failure: an expression cannot stand for the whole list)", () => {
  const w = byName["RS Send"];
  const n = nodesOf(w);
  const keys = n.Route.parameters.rules.values.map((v) => v.outputKey);
  for (const size of [2, 3, 4, 5, 6]) {
    const node = n[`Send Album ${size}`];
    assert.ok(Array.isArray(node.parameters.media.media), `Send Album ${size}: media.media is a list`);
    assert.equal(node.parameters.media.media.length, size);
    node.parameters.media.media.forEach((item, i) => {
      assert.equal(item.type, "photo");
      assert.equal(item.media, `={{ $('Plan').first().json.album[${i}].media }}`);
    });
    const out = keys.indexOf(`album${size}`);
    assert.ok(out >= 0);
    assert.deepEqual(w.connections.Route.main[out].map((t) => t.node), [`Send Album ${size}`]);
    assert.deepEqual(w.connections[`Send Album ${size}`].main[0].map((t) => t.node), ["Send Text"]);
  }
  assert.equal(n["Send Album"], undefined);
  // no node of any workflow gives a collection parameter as one expression string
  for (const wf of flows) for (const node of wf.nodes) if (node.type === "n8n-nodes-base.telegram") assert.notEqual(typeof node.parameters.media, "string", `${wf.name}/${node.name}`);
});

test("RS Approve never reaches the AI", () => {
  const types = byName["RS Approve"].nodes.map((n) => n.type).join(" ");
  assert.doesNotMatch(types, /langchain/);
  const called = byName["RS Approve"].nodes.filter((n) => n.type.endsWith("executeWorkflow")).map((n) => n.parameters.workflowId.cachedResultName);
  assert.ok(!called.includes("RS Agent"));
  assert.ok(!called.includes("RS Tools"));
});

test("the fal prompts are the ones asked for, word for word", async () => {
  const [job] = await run("images/plan.js", { input: [{ order_id: "abcdef012345", shop_id: "s", generation: 0, photos: [{ id: "p", path: "s/a.jpg" }] }] });
  assert.match(job.prompt, /^Keep the plate and all the food exactly the same\. Keep the original camera angle\. Replace the whole background with a /);
  assert.match(job.prompt, /no cutlery, no napkin, no glass, no herbs, no props\. The whole plate fully inside the frame with margin on all sides\. Vertical 9:16, plate in the lower half, empty space above it\. Photorealistic\.$/);
});

// ---------- channel adapters ----------
test("a Telegram photo takes the largest size; an image sent as a file counts; an album keeps its group", async () => {
  const update = { update_id: 7, message: { chat: { id: 5, type: "private" }, media_group_id: "g1", caption: "دجاج", photo: [{ file_id: "s", file_unique_id: "us", width: 90, height: 90 }, { file_id: "l", file_unique_id: "ul", width: 1280, height: 960 }, { file_id: "m", file_unique_id: "um", width: 320, height: 240 }] } };
  const [a] = await run("normalise.js", { input: [update] });
  assert.equal(a.photo.file_id, "l");
  assert.equal(a.media_group_id, "g1");
  assert.equal(a.text, "دجاج");
  assert.equal(a.language, "ar");
  assert.equal(a.ignore, false);
  const [b] = await run("normalise.js", { input: [{ update_id: 8, message: { chat: { id: 5, type: "private" }, document: { file_id: "d", file_unique_id: "ud", mime_type: "image/png", file_name: "IMG.PNG" } } }] });
  assert.deepEqual(b.photo, { file_id: "d", unique_id: "ud", ext: "png" });
  const [c] = await run("normalise.js", { input: [{ update_id: 9, message: { chat: { id: 5, type: "private" }, document: { file_id: "d", file_unique_id: "ud", mime_type: "application/pdf" } } }] });
  assert.equal(c.photo, null);
  assert.equal(c.unsupported, "document");
});

test("buttons come back as neutral actions; a group chat or an unknown button is ignored", async () => {
  const press = (data) => ({ update_id: 1, callback_query: { id: "q", data, message: { chat: { id: 5, type: "private" } } } });
  const [m] = await run("normalise.js", { input: [press("m|order-1|3")] });
  assert.deepEqual(m.button, { action: "make_it", order_id: "order-1", version: 3 });
  assert.equal(m.callback_id, "q");
  const [v] = await run("normalise.js", { input: [press("v|order-1")] });
  assert.deepEqual(v.button, { action: "video_change", order_id: "order-1", version: null });
  assert.equal((await run("normalise.js", { input: [press("zz|x")] }))[0].ignore, true);
  assert.equal((await run("normalise.js", { input: [{ update_id: 2, message: { chat: { id: -4, type: "group" }, text: "hi" } }] }))[0].ignore, true);
});

test("/start is the shop opening the chat, not words of the shop's, and the agent is told so", async () => {
  const [n] = await run("normalise.js", { input: [{ update_id: 1, message: { chat: { id: 5, type: "private" }, text: "/start" } }] });
  assert.deepEqual([n.text, n.opened, n.language], ["", true, null]);
  const [e] = await run("inbound_event.js", { named: { Normalise: n, "Find Shop": { id: "s" }, "Ensure Order": { id: "o" } } });
  assert.equal(e.text, "");
  assert.match(e.note, /just opened this chat/);
  const [w] = await run("normalise.js", { input: [{ update_id: 2, message: { chat: { id: 5, type: "private" }, text: "/started cooking" } }] });
  assert.deepEqual([w.text, w.opened], ["/started cooking", false]);
});

test("language: Arabic letters say Arabic, two Latin words say English, a lone ok says nothing", async () => {
  const lang = async (text) => (await run("normalise.js", { input: [{ update_id: 1, message: { chat: { id: 5, type: "private" }, text } }] }))[0].language;
  assert.equal(await lang("شلونك"), "ar");
  assert.equal(await lang("make me a video"), "en");
  assert.equal(await lang("ok"), null);
  assert.equal(await lang("15000"), null);
});

test("what goes out: a button's data fits Telegram's 64 bytes and its text is escaped", async () => {
  const id = "84267f17-0b36-4806-b285-1a72232a5a32";
  const [p] = await run("send_plan.js", {
    named: { In: { shop_id: "s", text: "a <b> & c", buttons: [{ label: "x", action: "make_it", order_id: id, version: 12 }, { label: "y", action: "card_change", order_id: id, version: 12 }] }, Shop: { channel: "telegram", external_id: "5" } },
  });
  assert.equal(p.route, "text");
  assert.equal(p.text_html, "a &lt;b&gt; &amp; c");
  assert.equal(p.b0_data, `m|${id}|12`);
  assert.ok(Buffer.byteLength(p.b0_data) <= 64);
  assert.equal(p.has_buttons, true);
});

test("how a message goes out: an album needs urls, one image and a video carry their own buttons, local paths become media paths", async () => {
  const send = async (m) => (await run("send_plan.js", { named: { In: { shop_id: "s", text: "t", ...m }, Shop: { channel: "telegram", external_id: "5" } } }))[0];
  assert.equal((await send({ images: [{ path: "s/a.jpg", url: "https://x/a" }, { path: "s/b.jpg", url: "https://x/b" }] })).route, "album2");
  const six = Array.from({ length: 6 }, (_, i) => ({ path: `s/${i}.jpg`, url: `https://x/${i}` }));
  assert.equal((await send({ images: six })).route, "album6");
  assert.equal((await send({ images: [...six, six[0]] })).route, "many");           // more than an album takes
  assert.equal((await send({ images: [{ path: "s/a.jpg", url: "https://x/a" }, { path: "s/b.png" }] })).route, "many");
  const one = await send({ images: [{ path: "s/a.jpg" }] });
  assert.equal(one.route, "one");
  assert.match(one.one, /data\/media\/s\/a\.jpg$/);
  const v = await send({ video_path: "C:\\x\\media\\renders\\1\\video.mp4" });
  assert.equal(v.route, "video");
  assert.equal(v.video, "C:/x/media/renders/1/video.mp4");
  await assert.rejects(send({ text: " " }), /nothing to send/);
});

test("a shop with no way to reach it is an error, not silence", async () => {
  await assert.rejects(run("send_plan.js", { named: { In: { shop_id: "s", text: "t" }, Shop: {} } }), /no way to reach/);
});

// ---------- the agent's turn ----------
const turn = (text, recent, onFile = "ar-iq") => run("agent_input.js", { named: { In: { event: "shop_message", text, photos: [] }, "Load State": { shop_id: "s", order_id: "o", status: "draft", language: onFile }, "Recent Words": recent.map((t) => ({ text: t })) } }).then((r) => r[0].agent_input.match(/reply_language: (.*)/)[1]);

test("the reply language is the language of the shop's latest words; a photo alone keeps the language the shop mostly writes, Arabic on a tie", async () => {
  assert.equal(await turn("What are u gonna do with it", ["What are u gonna do with it", "مرحبا"]), "English");
  assert.equal(await turn("الاسم مطعم الواحة، والباقي كيفك", ["الاسم مطعم الواحة", "What are u gonna do with it", "مرحبا"]), "Iraqi Arabic (the Iraqi dialect)");
  // the real turn: a photo with no words, after an English question and an Arabic hello
  assert.equal(await turn("", ["What are u gonna do with it", "مرحبا"], "en"), "Iraqi Arabic (the Iraqi dialect)");
  assert.equal(await turn("", ["make it nice please", "What are u gonna do with it"], "ar-iq"), "English");
  assert.equal(await turn("", [], "en"), "Iraqi Arabic (the Iraqi dialect)");            // nothing to go by yet: Iraqi
  assert.equal(await turn("15000", ["مرحبا"], "ar-iq"), "Iraqi Arabic (the Iraqi dialect)");   // a number says nothing
  assert.equal(await turn("هلا", [], "ar"), "Arabic (not the Iraqi dialect)");               // a dialect the shop is on file with
});

test("the agent's prompt forbids lists and fixes the language to the context line", () => {
  const prompt = nodesOf(byName["RS Agent"]).Agent.parameters.options.systemMessage;
  assert.match(prompt, /reply_language line of the context/);
  assert.match(prompt, /Never write a list\. No numbers/);
  assert.match(prompt, /Never call it because another tool failed/);
  assert.doesNotMatch(prompt, /language_on_file/);
});

test("the agent's context holds the event and the profile; the shop's words stay after it", async () => {
  const [b] = await run("agent_input.js", { named: { In: { event: "card_change", text: "غير السعر", photos: ["a"] }, "Recent Words": [], "Load State": { shop_id: "s", order_id: "o", status: "draft", card_version: 2, name: "مطعم", phone: null, photo_count: 3, image_count: 1, redo_count: 1 } } });
  assert.match(b.agent_input, /event: card_change/);
  assert.match(b.agent_input, /card_version: 2/);
  assert.match(b.agent_input, /"name":"مطعم"/);
  assert.doesNotMatch(b.agent_input, /phone/);
  assert.ok(b.agent_input.endsWith("The shop says: غير السعر"));
});

// runs: what the Agent node gave, one item per time it ran; retried: the second pass (Retry Input has run); reply: the reply_language the context named
const decide = ({ runs, retried = false, last = null, reply = "ar-iq" }) => run("agent_decide.js", {
  named: { Agent: { __runs: runs }, "Build Input": { shop_id: "s", order_id: "o", reply_language: reply, agent_input: "INPUT" }, "Last Reply": { text: last }, ...(retried ? { "Retry Input": {} } : {}) },
}).then((r) => r[0]);
const said = (output, tools = []) => ({ output, intermediateSteps: tools.map(([tool, observation]) => ({ action: { tool }, observation })) });

test("after a card nothing more is sent; the same reply is not sent twice; no reply is an error", async () => {
  const card = said("done", [["show_card", '{"ok": true}']]);
  assert.equal((await decide({ runs: [card] })).send, false);
  assert.equal((await decide({ runs: [said("x", [["show_card", '{"ok": true}']]), said("هلا")], retried: true })).send, false);   // a card in the first pass counts
  assert.equal((await decide({ runs: [said("شنو السعر؟", [["show_card", '{"ok": false}']])] })).send, true);
  assert.equal((await decide({ runs: [said("هلا")], last: "هلا" })).send, false);
  assert.equal((await decide({ runs: [said("هلا")], last: "مرحبا" })).text, "هلا");
  await assert.rejects(decide({ runs: [said(" ")] }), /no reply/);
});

test("a reply with a list, several questions, the wrong language or a plural is asked for again once, and then tidied", async () => {
  const english = "Great, the photo looks good. I need three things:\n1. Your shop name\n2. A short headline\n3. The button text";
  const list = await decide({ runs: [said(english, [["check_photos", "{}"]])] });
  assert.deepEqual([list.send, list.retry], [false, true]);
  assert.match(list.why, /a list/);
  assert.match(list.why, /the wrong language/);                                         // an English list to an Arabic shop breaks both
  assert.ok(list.agent_input.startsWith("INPUT\n\n[note from the system"));
  assert.match(list.agent_input, /in Iraqi Arabic \(the Iraqi dialect\)/);
  for (const text of ["- اسم المطعم\n- العنوان", "١. اسم المطعم\n٢. العنوان", "حلوة الصورة! شنو اسم مطعمك؟..أكو اسم المطعم؟", "خلّيكم صابرين"]) {
    assert.equal((await decide({ runs: [said(text)] })).retry, true, text);
  }
  assert.equal((await decide({ runs: [said("هلا! دزلي صورة للطبق")], reply: "en" })).retry, true);       // Arabic to a shop that wrote English
  assert.equal((await decide({ runs: [said("What is your shop called?")], reply: "en" })).retry, false);
  // the second time nothing more is asked: what can be said plainly is sent
  const second = await decide({ runs: [said(english), said("حلوة الصورة! شنو اسم مطعمك؟..أكو اسم المطعم؟.شنو اسم المطعم حتى أكمّل؟")], retried: true });
  assert.deepEqual([second.send, second.retry, second.text], [true, false, "حلوة الصورة! شنو اسم مطعمك؟"]);
  assert.match(second.tidied, /more than one question/);
  // a turn that already did something (made images) is never run again
  const done = await decide({ runs: [said("ثواني وأرجعلك، خلّيكم صابرين", [["make_images", '{"ok": true}']])] });
  assert.deepEqual([done.send, done.retry, done.text], [true, false, "ثواني وأرجعلك، خلّيكم صابرين"]);
});

test("a good reply goes out untouched, and a stray 'done' is never sent to the shop", async () => {
  const ok = await decide({ runs: [said("حلوة الصورة. شنو اسم مطعمك؟ والعنوان وكلمة الزر أقترحهم إلك.", [["check_photos", "{}"]])] });
  assert.deepEqual([ok.send, ok.retry, ok.tidied], [true, false, undefined]);
  assert.equal((await decide({ runs: [said("ثواني وأرجعلك.done", [["make_images", '{"ok": true}']])] })).text, "ثواني وأرجعلك.");
});

test("the agent loop: a refused reply goes back into the Agent node once, a good one goes to Send", () => {
  const w = byName["RS Agent"];
  const to = (from) => (w.connections[from]?.main ?? []).map((o) => o.map((t) => t.node));
  assert.deepEqual(to("Retry?"), [["Retry Input"], ["Should Send"]]);
  assert.deepEqual(to("Retry Input"), [["Agent"]]);
  assert.deepEqual(to("Should Send"), [["Send Reply"]]);
});

// ---------- show_card ----------
const facts = (over = {}) => ({ status: "draft", name: "مطعم الواحة", language: "ar-iq", words: ["السعر 15,000 دينار"], images: [{ path: "s/a.jpg", url: "u" }], ...over });
const card = (args, f = facts()) => run("tools/card_check.js", { named: { In: { args: JSON.stringify(args) }, "Card Facts": f } }).then((r) => r[0]);
const WORDS = { shop_name: "مطعم الواحة" };          // (the headline, the button text and the labels are written by the render service, never asked for here)

test("show_card takes a card whose numbers are all the shop's own", async () => {
  const c = await card({ ...WORDS, price: "15,000 دينار" });
  assert.equal(c.ok, true);
  assert.equal(c.strings.price, "15,000 دينار");
  assert.equal(c.items.length, 2);
});

test("show_card refuses a number the shop never wrote, or wrote differently", async () => {
  for (const price of ["15000 دينار", "51,000 دينار", "١٥,٠٠٠ دينار"]) {
    const c = await card({ ...WORDS, price });
    assert.equal(c.ok, false, price);
    assert.match(c.reason, /never wrote/);
  }
});

test("a number in a headline the shop dictated is refused too; the profile's phone is the shop's own", async () => {
  assert.equal((await card({ ...WORDS, headline: "3 زوايا للدجاج" })).ok, false);
  const c = await card({ ...WORDS, phone: "0770 123 4567" }, facts({ phone: "0770 123 4567" }));
  assert.equal(c.ok, true);
});

test("show_card needs only the shop's name (the profile's when not passed), images, and an open order", async () => {
  assert.match((await card({ shop_name: "" }, facts({ name: "" }))).reason, /missing: shop_name/);
  assert.equal((await card({})).ok, true);                                              // no words at all: the shop name is the profile's, the system writes the rest
  assert.equal((await card({})).strings.shop_name, "مطعم الواحة");
  assert.match((await card(WORDS, facts({ images: [] }))).reason, /no images/);
  assert.match((await card(WORDS, facts({ status: "rendering" }))).reason, /already/);
});

test("the card is just the images and the Make it button: no on-screen words are listed or asked about", async () => {
  const [m] = await run("tools/card_message.js", {
    input: [{ card_version: 2 }],
    named: { In: { shop_id: "s", order_id: "o" }, "Card Text Result": { strings: { shop_name: "مطعم الواحة", headline: "دجاج على التمن", cta: "اطلب هسة" }, images: [{ path: "a" }], language: "ar-iq" } },
  });
  assert.equal(m.text, "هذي الصور. أسوي الفيديو؟");
  assert.ok(!m.text.includes("مطعم الواحة") && !m.text.includes("دجاج على التمن"));
  assert.deepEqual(m.images, [{ path: "a" }]);
  assert.deepEqual(m.buttons.map((b) => [b.action, b.version]), [["make_it", 2], ["card_change", 2]]);
  const [en] = await run("tools/card_message.js", { input: [{ card_version: 1 }], named: { In: { shop_id: "s", order_id: "o" }, "Card Text Result": { strings: { shop_name: "A" }, images: [], language: "en" } } });
  assert.equal(en.text, "Here are the images. Shall I make the video?");
});

test("the text check's refusal stops a card, and its silence does not pass it", async () => {
  const c = { ok: true, strings: {} };
  const bad = await run("tools/card_text_result.js", { input: [{ results: [{ slot: "cta", ok: false, reason: "too long" }] }], named: { "Card Check": c } });
  assert.match(bad[0].reason, /cta: too long/);
  assert.equal((await run("tools/card_text_result.js", { input: [{ error: "down" }], named: { "Card Check": c } }))[0].ok, false);
  assert.equal((await run("tools/card_text_result.js", { input: [{ results: [{ slot: "cta", ok: true }] }], named: { "Card Check": c } }))[0].ok, true);
});

test("the profile refuses an invented number, and ignores a pack or language that does not exist", async () => {
  const p = (args, words = ["رقمنا 0770"]) => run("tools/profile_check.js", { named: { In: { args: JSON.stringify(args) }, "Shop Words": { words } } }).then((r) => r[0]);
  assert.equal((await p({ phone: "0770" })).ok, true);
  assert.match((await p({ phone: "0771" })).reason, /never wrote 0771/);
  assert.equal((await p({ pack: "pizza" })).ok, false);
  assert.deepEqual((await p({ name: "مطعم", pack: "grill", language: "ar-iq" })).saved, ["name", "pack", "language"]);
});

// ---------- images ----------
const SCENES3 = ["a dark wooden table under warm restaurant light, softly blurred behind", "a white marble counter in bright clean daylight", "a dark stone surface with dramatic moody light"];
test("a scene is never the one of the shop's last video", async () => {
  for (let i = 0; i < 30; i++) {
    const [j] = await run("images/plan.js", { input: [{ order_id: "o1234567", shop_id: "s", generation: 0, last_scene: SCENES3[0], photos: [{ id: "p", path: "s/a.jpg" }] }] });
    assert.notEqual(j.scene, SCENES3[0]);
    assert.ok(SCENES3.includes(j.scene));
  }
  const [redo] = await run("images/plan.js", { input: [{ order_id: "o", shop_id: "s", generation: 1, last_scene: SCENES3[0], current_scene: SCENES3[1], photos: [{ id: "p", path: "s/a.jpg" }] }] });
  assert.equal(redo.scene, SCENES3[2]);
});

test("one job per photo, with the vision step's pack unless the shop chose one", async () => {
  const jobs = await run("images/plan.js", { input: [{ order_id: "o", shop_id: "s", generation: 0, photos: [{ id: "a", path: "s/a.jpg", check: { vision: { category: "grill" } } }, { id: "b", path: "s/b.jpg" }] }] });
  assert.deepEqual(jobs.map((j) => [j.source_photo_id, j.pack, j.kind]), [["a", "grill", "scene"], ["b", "home", "scene"]]);
  const [own] = await run("images/plan.js", { input: [{ order_id: "o", shop_id: "s", generation: 0, pack: "sweets", photos: [{ id: "a", path: "s/a.jpg", check: { vision: { category: "grill" } } }] }] });
  assert.equal(own.pack, "sweets");
});

test("angles only for one photo with a made scene, from the original and the scene", async () => {
  const plan = { order_id: "o1234567", shop_id: "s", generation: 0, source_path: "s/a.jpg", kind: "scene" };
  const a = await run("images/angles.js", { named: { Plan: plan, Sort: { ok: [{ url: "https://fal/scene.jpg" }], failed: [] } } });
  assert.deepEqual(a.map((j) => j.angle), ["side", "top"]);
  assert.deepEqual(a[0].refs, [{ path: "s/a.jpg" }, { url: "https://fal/scene.jpg" }]);
  assert.equal((await run("images/angles.js", { named: { Plan: [plan, plan], Sort: { ok: [{ url: "u" }, { url: "u" }], failed: [] } } }))[0].skip, true);
  assert.equal((await run("images/angles.js", { named: { Plan: plan, Sort: { ok: [], failed: [{}] } } }))[0].skip, true);
});

test("fal gets the local file as a data URI and the url as it is, in order, at 1088x1920 (the model works in steps of 16: 1080 came back as 1072, which the video engine refuses)", async () => {
  const [b] = await run("fal/body.js", { input: [{ b64: "QUJD" }], named: { In: { prompt: "p", refs: [{ path: "s/a.jpg" }, { url: "https://fal/scene.jpg" }] } } });
  assert.deepEqual(b.body.image_urls, ["data:image/jpeg;base64,QUJD", "https://fal/scene.jpg"]);
  assert.deepEqual(b.body.image_size, { width: 1088, height: 1920 });
  assert.equal(b.body.image_size.width % 16, 0);
  assert.ok(b.body.image_size.width >= 1080);
  assert.equal(b.body.output_format, "jpeg");
  assert.equal(b.body.enable_prompt_expansion, false);
});

test("the poll waits, finishes, fails on a failure and gives up in the end", async () => {
  const go = async (status, runIndex = 0) => (await run("fal/poll_decide.js", { input: [{ status }], runIndex }))[0].go;
  assert.equal(await go("IN_QUEUE"), "wait");
  assert.equal(await go("IN_PROGRESS", 5), "wait");
  assert.equal(await go(undefined, 5), "wait");
  assert.equal(await go("COMPLETED"), "done");
  assert.equal(await go("FAILED"), "fail");
  assert.equal(await go("IN_QUEUE", 39), "fail");
});

test("a failed fal image falls back to the cut-out frame, and a bad cut-out gives nothing", async () => {
  const [r] = await run("images/backup_rows.js", {
    input: [{ ok: true, backup: { rel: "renders/c/backup.png" } }, { ok: false }],
    named: { "Split Failed": [{ shop_id: "s", order_id: "o", generation: 0, source_photo_id: "a" }, { shop_id: "s", order_id: "o", generation: 0, source_photo_id: "b" }] },
  });
  assert.deepEqual(JSON.parse(r.rows_json), [{ shop_id: "s", order_id: "o", path: "renders/c/backup.png", generation: 0, source_photo_id: "a" }]);
});

// Every path from `from` to `to` in a workflow that does not cross the edge (gate output `output` of the node `gate`)
function reachable(w, from, to, { gate, output } = {}) {
  const seen = new Set();
  const stack = [from];
  while (stack.length) {
    const n = stack.pop();
    if (n === to) return true;
    if (seen.has(n)) continue;
    seen.add(n);
    (w.connections[n]?.main ?? []).forEach((out, i) => {
      if (n === gate && i === output) return;
      out.forEach((t) => stack.push(t.node));
    });
  }
  return false;
}

test("only an allowed chat can reach a shop, the agent or a photo: every road passes the allow-list's yes", () => {
  const w = byName["RS Inbound"];
  for (const target of ["Find Shop", "Run Agent", "Run Approve", "Download", "Ensure Order", "Agent For Change"]) {
    assert.equal(reachable(w, "Telegram In", target), true, `${target} is reachable at all`);
    assert.equal(reachable(w, "Telegram In", target, { gate: "Is Allowed", output: 0 }), false, `${target} is behind the gate`);
  }
  assert.deepEqual(w.connections["Is Allowed"].main.map((o) => o.map((t) => t.node)), [["Find Shop"], ["Track Blocked"]]);
  const n = nodesOf(w);
  assert.match(n.Allowed.parameters.query, /FROM allowed_chats WHERE channel = \$1 AND external_id = \$2/);
  assert.equal(n["Say Blocked"].onError, "continueRegularOutput");           // a stranger who blocked the bot must not page Hassan
  assert.deepEqual(w.connections["Notify Blocked"].main.map((o) => o.map((t) => t.node)), [["Blocked Text"]]);   // no else: a repeat inside the hour says nothing
  assert.match(n["Track Blocked"].parameters.query, /interval '1 hour'/);
});

test("the turned-away chat gets one polite line, in English only when it wrote English, and it says nothing of why", async () => {
  const say = (language) => run("blocked_message.js", { named: { Normalise: { external_id: "77", language } } }).then((r) => r[0]);
  const en = await say("en");
  assert.equal(en.chat_id, "77");
  assert.match(en.text, /not available for your account/);
  assert.match((await say("ar")).text, /مو متاح/);                    // any Arabic, or nothing to go by, gets Iraqi
  assert.match((await say(null)).text, /مو متاح/);
  for (const l of ["en", "ar", null]) assert.doesNotMatch((await say(l)).text, /allow|list|block|ban|حظر/i);
});

test("who wrote is kept as a label for the blocked list, from a message or from a button", async () => {
  const label = async (u) => (await run("normalise.js", { input: [u] }))[0].label;
  const chat = { id: 5, type: "private" };
  assert.equal(await label({ update_id: 1, message: { chat, from: { first_name: "Ali", last_name: "K", username: "ali_k" }, text: "hi" } }), "Ali K @ali_k");
  assert.equal(await label({ update_id: 2, callback_query: { id: "q", data: "m|o|1", from: { first_name: "Sara" }, message: { chat } } }), "Sara");
  assert.equal(await label({ update_id: 3, message: { chat, text: "hi" } }), "");
});

test("no call can reach fal without a reservation, and the reservation is the count against the day and the cap", () => {
  const w = byName["RS fal Image"];
  assert.equal(reachable(w, "In", "Submit"), true);
  assert.equal(reachable(w, "In", "Submit", { gate: "Reserved", output: 0 }), false);
  assert.deepEqual(w.connections.Reserved.main.map((o) => o.map((t) => t.node)), [["Refs"], ["Capped"]]);
  const q = nodesOf(w).Reserve.parameters.query;
  assert.match(q, /fal_daily_cap/);
  assert.match(q, /AT TIME ZONE 'Asia\/Baghdad'/);
  assert.match(q, /WHERE used\.n < s\.cap RETURNING id/);
  assert.match(nodesOf(w)["Save Image"].parameters.query, /UPDATE cost_log SET cost = 0\.075, request_id = \$10 WHERE id = \$11::uuid/);   // the cost lands on the reserved row, not a second one
  assert.doesNotMatch(nodesOf(w)["Log Fail"].parameters.query, /INSERT INTO cost_log/);
});

test("a capped image is a failed image, which has the free backup look, and says why", async () => {
  const [c] = await run("fal/capped.js", { named: { In: { shop_id: "s", order_id: "o" }, Reserve: { used: "10", cap: "10" } } });
  assert.deepEqual([c.ok, c.capped, c.shop_id], [false, true, "s"]);
  assert.match(c.reason, /10 of 10/);
});

test("make_images is refused, before anything is spent or counted, when the day's cap would be passed", async () => {
  const d = async (r) => (await run("tools/images_decide.js", { input: [r] }))[0];
  const capped = await d({ started: "0", id: "o", status: "draft", originals: "3", images_status: null, has_images: false, redo_count: 0, fal_today: "8", fal_cap: "10" });
  assert.equal(capped.ok, false);
  assert.match(capped.reason, /used today's limit/);
  assert.doesNotMatch(capped.reason, /\d/);                          // the agent has no number to repeat
  assert.equal((await d({ started: "0", id: "o", status: "draft", originals: "3", fal_today: "7", fal_cap: "10" })).reason, "there is no open order");   // 7 + 3 fits: another reason is not the cap
  const q = nodesOf(byName["RS Tools"])["Start Images"].parameters.query;
  assert.match(q, /AND st\.fal_today \+ st\.originals <= st\.fal_cap/);
  assert.match(q, /c\.provider = 'fal'/);
});

test("images are not made again unless the shop said or sent something after the last ones (a failing show_card must not cost money)", async () => {
  const d = async (r) => (await run("tools/images_decide.js", { input: [r] }))[0];
  const loop = await d({ started: "0", id: "o", status: "draft", originals: "1", has_images: true, asked_again: false, redo_count: 0, fal_today: "3", fal_cap: "10" });
  assert.match(loop.reason, /already made and the shop has not asked for different ones/);
  assert.match(loop.reason, /use show_card/);
  assert.equal((await d({ started: "1", id: "o", shop_id: "s", has_images: true, asked_again: true })).start, true);
  assert.match((await d({ started: "0", id: "o", status: "draft", originals: "1", has_images: true, asked_again: true, redo_count: 2, fal_today: "3", fal_cap: "10" })).reason, /limit of 2/);
  const q = nodesOf(byName["RS Tools"])["Start Images"].parameters.query;
  assert.match(q, /AND \(NOT st\.has_images OR \(st\.redo_count < 2 AND st\.asked_again\)\)/);
  assert.match(q, /m\.role = 'shop' AND m\.text <> '' AND m\.created_at > \(SELECT max\(p\.created_at\)/);
  assert.match(q, /p\.kind = 'original' AND p\.created_at > /);            // a new photo counts as asking again
});

test("make_images says why it did not start", async () => {
  const d = async (r) => (await run("tools/images_decide.js", { input: [r] }))[0];
  assert.equal((await d({ started: "1", id: "o", shop_id: "s" })).start, true);
  assert.match((await d({ started: "0", id: "o", status: "rendering" })).reason, /already being made/);
  assert.match((await d({ started: "0", id: "o", status: "draft", originals: "0" })).reason, /no photos/);
  assert.match((await d({ started: "0", id: "o", status: "draft", originals: "1", images_status: "running" })).reason, /already being made/);
  assert.match((await d({ started: "0", id: "o", status: "card_shown", originals: "1", has_images: true, asked_again: true, redo_count: 2 })).reason, /limit of 2/);
});

// ---------- approve ----------
test("a stale press: a video on its way is said so, a finished one is left alone, any other gets the newest card", async () => {
  const s = (state) => run("approve/stale.js", { input: [{ language: "en", ...state }], named: { In: { shop_id: "s", button: { order_id: "o" } } } }).then((r) => r[0]);
  const busy = await s({ pressed_status: "rendering" });
  assert.equal(busy.go, "say");
  assert.match(busy.text, /being made/);
  assert.equal((await s({ pressed_status: "sent" })).go, "nothing");
  assert.deepEqual([(await s({ pressed_status: "draft", newest: { id: "n", status: "card_shown" } })).go, (await s({ pressed_status: "draft", newest: { id: "n", status: "card_shown" } })).order_id], ["card", "n"]);
  assert.equal((await s({ pressed_status: "draft", newest: { id: "n", status: "rendering" } })).go, "nothing");
});

// ---------- production ----------
test("the render gets exactly the approved words and images, the look, and the kind from the count", async () => {
  const start = { card_strings: { shop_name: "A", headline: "B", cta: "C", price: "15,000" }, card_images: [{ path: "s/a.jpg", url: "u" }] };
  const [one] = await run("production/render_body.js", { input: [{ attempt: 1 }], named: { Start: start } });
  assert.deepEqual(one.body.copy, start.card_strings);
  assert.deepEqual(one.body.photos, ["s/a.jpg"]);
  assert.deepEqual(one.body.choices, { look: "photo", pack: "home", variety: 0, language: "ar" });          // a pack is always named: nothing known means home
  const [many] = await run("production/render_body.js", { input: [{ attempt: 2, avoid_hook: "pop" }], named: { Start: { ...start, pack: "grill", card_images: [{ path: "a" }, { path: "b" }] } } });
    assert.equal(many.body.choices.pack, "grill");
  assert.equal(many.body.choices.hook, "kinetic");
});

test("the pack is named for the render, so three views of one dish cannot be refused as mixed styles (the live failure)", async () => {
  const start = { card_strings: {}, card_images: [{ path: "a" }, { path: "b" }, { path: "c" }] };
  const pack = async (extra) => (await run("production/render_body.js", { input: [{ attempt: 1 }], named: { Start: { ...start, ...extra } } }))[0].body.choices.pack;
  assert.equal(await pack({ vision_pack: "grill" }), "grill");                         // the style the vision step saw in the shop's own photo
  assert.equal(await pack({ pack: "sweets", vision_pack: "grill" }), "sweets");        // the shop's choice wins
  assert.equal(await pack({ vision_pack: "pizza" }), "home");                          // not a pack the engine has
  assert.equal(await pack({}), "home");
  const q = nodesOf(byName["RS Production"]).Start.parameters.query;
  assert.match(q, /p\.kind = 'original' AND p\.check_results->'vision'->>'category' IS NOT NULL/);
});

test("the review: a fail retries once, then goes out; no verdict never holds a video back", async () => {
  const poll = { id: "r", video: "v.mp4", plan: { choices: { used: { hook: "pop" } } } };
  const v = (content, attempt, ago = 60e3) => run("production/verdict.js", { named: { "Frame List": { path: "f" }, Reviewer: { choices: [{ message: { content } }] }, "Render Body": { attempt, started_at: Date.now() - ago }, Poll: poll } }).then((r) => r[0]);
  const first = await v('{"pass": false, "problems": ["text cut off"]}', 1);
  assert.deepEqual([first.pass, first.retry, first.hook, first.problems], [false, true, "pop", ["text cut off"]]);
  assert.equal((await v('{"pass": false, "problems": []}', 2)).retry, false);
  assert.deepEqual(((r) => [r.pass, r.retry])(await v('{"pass": true}', 1)), [true, false]);
  assert.deepEqual(((r) => [r.pass, r.retry])(await v("not json", 1)), [null, false]);
  const none = await run("production/verdict.js", { named: { "Frame List": { none: true }, "Render Body": { attempt: 1, started_at: Date.now() }, Poll: poll } });
  assert.deepEqual([none[0].pass, none[0].retry], [null, false]);
});

test("the reviewer sends the frames two at a time (the vision model takes 3 pictures a call at most: 4 got HTTP 400), and the answers are put together", async () => {
  const frames = (n) => Array.from({ length: n }, (_, i) => ({ b64: `F${i + 1}` }));
  const requests = async (n) => (await run("production/review_body.js", { input: frames(n) })).map((r) => r.body);
  const four = await requests(4);
  assert.equal(four.length, 2);
  for (const r of four) assert.ok(r.messages[0].content.filter((c) => c.type === "image_url").length <= 3);
  assert.deepEqual(four.map((r) => r.messages[0].content.filter((c) => c.type === "image_url").map((c) => c.image_url.url)), [["data:image/jpeg;base64,F1", "data:image/jpeg;base64,F2"], ["data:image/jpeg;base64,F3", "data:image/jpeg;base64,F4"]]);
  assert.match(four[0].messages[0].content[0].text, /frames 1 to 2 of 4/);
  assert.match(four[1].messages[0].content[0].text, /frames 3 to 4 of 4/);
  assert.deepEqual((await requests(3)).map((r) => r.messages[0].content.length - 1), [2, 1]);
  assert.deepEqual((await requests(1)).map((r) => r.messages[0].content.length - 1), [1]);
  assert.ok(four.every((r) => r.model === "qwen/qwen3.8-27b" && r.temperature === 0));
  const poll = { id: "r", video: "v.mp4", plan: { choices: { used: { hook: "pop" } } } };
  const v = (answers) => run("production/verdict.js", { named: { "Frame List": { path: "f" }, Reviewer: answers, "Render Body": { attempt: 1, started_at: Date.now() - 60e3 }, Poll: poll } }).then((r) => r[0]);
  const say = (pass, problems = []) => ({ choices: [{ message: { content: JSON.stringify({ pass, problems }) } }] });
  const both = await v([say(true), say(false, ["text cut off"])]);
  assert.deepEqual([both.pass, both.problems], [false, ["text cut off"]]);                       // one group failing fails the video
  assert.deepEqual([(await v([say(true), say(true)])).pass, (await v([say(false, ["a"]), say(false, ["b"])])).problems], [true, ["a", "b"]]);
  assert.equal((await v([say(true), { error: "HTTP 400" }])).pass, true);                         // a call that failed counts neither way
  assert.equal((await v([{ error: "HTTP 400" }, { error: "timeout" }])).pass, null);              // every call failed: no verdict, the video goes out
});

test("a second render only starts if two renders fit in the workflow's 20 minutes (a real one took 10)", async () => {
  const poll = { id: "r", video: "v.mp4", plan: { choices: { used: { hook: "pop" } } } };
  const v = (ago) => run("production/verdict.js", { named: { "Frame List": { path: "f" }, Reviewer: { choices: [{ message: { content: '{"pass": false, "problems": ["x"]}' } }] }, "Render Body": { attempt: 1, started_at: Date.now() - ago }, Poll: poll } }).then((r) => r[0]);
  assert.equal((await v(5 * 60e3)).retry, true);                                      // 5 minutes: another 5 fits
  const slow = await v(10 * 60e3);
  assert.deepEqual([slow.pass, slow.retry], [false, false]);                          // 10 minutes: the video goes out as it is
  assert.ok(slow.elapsed_s >= 600);
  const [t1] = await run("production/first_try.js");
  assert.ok(Math.abs(t1.started_at - Date.now()) < 5000);
  const [t2] = await run("production/second_try.js", { named: { Verdict: { hook: "pop" }, "First Try": { started_at: 123 } } });
  assert.deepEqual([t2.attempt, t2.avoid_hook, t2.started_at], [2, "pop", 123]);        // the clock is the first try's, not restarted
  const [body] = await run("production/render_body.js", { input: [{ attempt: 2, started_at: 123 }], named: { Start: { card_strings: {}, card_images: [{ path: "a" }] } } });
  assert.equal(body.started_at, 123);
});

test("the finished video goes out with its two buttons in the shop's language", async () => {
  const [m] = await run("production/video_message.js", { named: { Start: { id: "o", shop_id: "s", language: "en" }, Verdict: { video: "C:\\v.mp4" } } });
  assert.equal(m.video_path, "C:\\v.mp4");
  assert.deepEqual(m.buttons.map((b) => [b.label, b.action]), [["Approve", "video_approve"], ["Change something", "video_change"]]);
});

// ---------- errors ----------
test("Hassan gets the workflow and the error; the shop gets the polite line, never the error", async () => {
  const facts2 = { workflow: "RS Agent", execution_id: "12", node: "Agent", message: "Groq 429 <limit> & more" };
  const plan = (who, dedupe) => run("error/plan.js", { named: { Facts: facts2, Who: who, Dedupe: dedupe } }).then((r) => r[0]);
  const first = { key: "shop:s" };
  const p = await plan({ external_id: "5", channel: "telegram", language: "en" }, first);
  assert.equal(p.first, true);
  assert.match(p.admin_html, /RS Agent/);
  assert.match(p.admin_html, /Groq 429 &lt;limit&gt; &amp; more/);
  assert.equal(p.tell_shop, true);
  assert.equal(p.shop_chat, "5");
  assert.doesNotMatch(p.shop_html, /Groq|429|RS Agent/);
  assert.equal((await plan({}, first)).tell_shop, false);            // no shop known: only Hassan hears
});

test("one failure is told once: a repeat inside the window is only logged, and a broken dedupe still alerts", async () => {
  const facts2 = { workflow: "RS Send", execution_id: "1", message: "boom" };
  const plan = (dedupe) => run("error/plan.js", { named: { Facts: facts2, Who: { external_id: "5", channel: "telegram" }, Dedupe: dedupe } }).then((r) => r[0]);
  const repeat = await plan({});                                      // the insert took nothing: an empty row
  assert.deepEqual([repeat.first, repeat.tell_shop], [false, false]);
  const broken = await plan({ error: "connection refused" });
  assert.deepEqual([broken.first, broken.tell_shop], [true, true]);
});

test("the dedupe is one atomic statement, keyed by shop (else by text), and only a first run reaches Hassan", () => {
  const e = nodesOf(byName["RS Error"]);
  assert.match(e.Dedupe.parameters.query, /ON CONFLICT \(key\) DO UPDATE SET at = now\(\) WHERE error_dedupe\.at < now\(\) - interval '2 minutes' RETURNING key/);
  assert.match(e.Dedupe.parameters.options.queryReplacement, /'shop:' \+ .*'text:' \+/);
  assert.equal(e.Dedupe.onError, "continueRegularOutput");
  const to = (from) => (byName["RS Error"].connections[from]?.main ?? []).map((o) => o.map((t) => t.node));
  assert.deepEqual(to("First?"), [["Tell Hassan"]]);                  // no else: a repeat ends there
  assert.deepEqual(to("Log Error"), [["Dedupe"]]);                    // every run is logged, whatever the dedupe says
});

test("every workflow that can fail on its own writes its shop and order first, so RS Error knows the shop", () => {
  for (const name of ["RS Send", "RS Tools", "RS fal Image", "RS Images", "RS Production", "RS Approve", "RS Agent"]) {
    assert.deepEqual(byName[name].connections.In.main[0].map((t) => t.node), ["Ctx"], name);
  }
});

test("an error's own shape, from a run or from a trigger", async () => {
  const [a] = await run("error/facts.js", { input: [{ workflow: { name: "RS Send" }, execution: { id: 9, lastNodeExecuted: "Plan", error: { message: "boom" } } }] });
  assert.deepEqual(a, { workflow: "RS Send", execution_id: "9", node: "Plan", message: "boom" });
  const [b] = await run("error/facts.js", { input: [{ workflow: { name: "RS Inbound" }, trigger: { error: { message: "no webhook" } } }] });
  assert.equal(b.message, "no webhook");
  const [c] = await run("error/facts.js", { input: [{ workflow: { name: "RS Send" }, execution: { id: 1, error: { message: "Bad request", description: "Bad Request: chat not found" } } }] });
  assert.equal(c.message, "Bad request: Bad Request: chat not found");
});

test("the render is told how many videos the shop has had (the director's variety) and the language to write in", async () => {
  const start = { card_strings: { shop_name: "A" }, card_images: [{ path: "a" }, { path: "b" }], variety: 3, language: "en" };
  const [r] = await run("production/render_body.js", { input: [{ attempt: 1 }], named: { Start: start } });
  assert.equal(r.body.choices.variety, 3);
  assert.equal(r.body.choices.language, "en");
});
