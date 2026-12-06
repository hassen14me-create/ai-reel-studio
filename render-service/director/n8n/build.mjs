// Builds the Reel v2 bot n8n workflows (n8n 2.40.7) into this folder:
//   1-telegram-to-reel.json  "Reel v2 bot 1: Telegram -> agent -> reel" (the AI Agent)
//   3-design-post.json       "Reel v2 bot 3: design post" (helper: renders a design and sends the PNG as a file)
// Post builder (checkpoint 3): post_new / post_edit / save_background tools in Reel v2 bot 1, the «/classic» and «/builder»
// commands (checked before the agent, like start over), and a file branch in the outbox. design_post and design_template
// stay as they were: a shop's own switch (render service) decides which way it works.
// (2-reel-finished.json, the callback workflow, is kept as a file.)   node director/n8n/build.mjs
// Placeholders filled when the workflows are created: CHAT_ID_HERE (Hassan's chat), REEL_BOT_3_ID (workflow 3's id).
// Node ids and webhook ids are kept from the previous build, so an update doesn't move the Telegram webhook.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const RENDER = "http://render-v2:8080";
const CHAT = "CHAT_ID_HERE";
const BOT3 = "REEL_BOT_3_ID";
const MSG = "$('Telegram Trigger').first().json.message";
const CHAT_EXPR = `${MSG}.chat.id`;
const CHAT_KEY = `'tg-' + ${CHAT_EXPR}`; // the chat's session in the render service
// the session (GET /sessions/tg-<chat>, first thing in every run): the active shop, its photo set and memory key
const SESSION = "$('Session').first().json";
const SET = `${SESSION}.photoSet`; // tg-<chat>-<shop>, or tg-<chat> without a shop: photos never mix between shops
const SOURCE_TEXT = `String(${MSG}.text ?? ${MSG}.caption ?? '')`; // Hassan's own words, for the profile guard

const cond = (expr) => ({
  options: { caseSensitive: true, leftValue: "", typeValidation: "strict", version: 3 },
  // the id comes from the expression, so a rebuild leaves unchanged conditions (and workflows) unchanged
  conditions: [{ id: crypto.createHash("sha1").update(expr).digest("hex").replace(/^(.{8})(.{4})(.{4})(.{4})(.{12}).*/, "$1-$2-$3-$4-$5"), leftValue: `={{ ${expr} }}`, rightValue: "", operator: { type: "boolean", operation: "true", singleValue: true } }],
  combinator: "and",
});
const node = (name, type, typeVersion, position, parameters, extra = {}) => ({ parameters, id: "", name, type, typeVersion, position, ...extra });
const base = (t) => `n8n-nodes-base.${t}`;
const lc = (t) => `@n8n/n8n-nodes-langchain.${t}`;
const ifNode = (name, pos, expr) => node(name, base("if"), 2.3, pos, { conditions: cond(expr), looseTypeValidation: false, options: {} });
const renderAuth = { authentication: "genericCredentialType", genericAuthType: "httpHeaderAuth" };
// Telegram's sendMessage defaults to Markdown, which rejects text with an unpaired _ or * (e.g. "image_order"):
// every reply is sent as HTML with its text escaped.
const esc = (expr) => `String(${expr}).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')`;
const say = (name, pos, textExpr, chatId = `={{ ${CHAT_EXPR} }}`) =>
  node(name, base("telegram"), 1.2, pos, { resource: "message", operation: "sendMessage", chatId, text: `={{ ${esc(textExpr)} }}`, additionalFields: { appendAttribution: false, parse_mode: "HTML" } });
const main = (list) => list.map((targets) => targets.map((t) => ({ node: t, type: "main", index: 0 })));
const ai = (type, target) => ({ [type]: [[{ node: target, type, index: 0 }]] });

// ---------------------------------------------------------------- the plan fields (names and types of the validator)
const F = {
  product: ["string", "What the product is in English 2-80 characters"],
  styles: ["json", "Array of 1-2 style names from the director rules"],
  mode: ["string", "reference or first-frame"],
  image_order: ["json", "Array of photo numbers in the order the generator sees them"],
  images: ["json", "Array of objects with image and shows - one per entry of image_order"],
  seconds: ["number", "Generated clip length in seconds - normally 10"],
  prompt: ["string", "The generator prompt in English 200-4000 characters - placeholders exactly as the director rules say"],
  expected_shots: ["number", "How many shots the prompt asks for 1-6"],
  reel_seconds: ["number", "Finished reel length - 12 or 16 or 20 as Hassan chose"],
  words: ["json", "Array of 1-3 short Arabic on-screen words - each at most 20 characters"],
  offer: ["string", "Short Arabic offer line only if Hassan gave a price or offer - else empty", ""],
  endcard: ["json", "Object with title and cta and contact - contact only as Hassan wrote it else null"],
  accent: ["string", "Optional text colour as #rrggbb - empty for gold", ""],
  risks: ["json", "Array of 2-5 short things to check in the result"],
};
const fa = (k) => {
  const [type, desc, dflt] = F[k];
  return `$fromAI('${k}', '${desc}', '${type}'${dflt !== undefined ? `, '${dflt}'` : ""})`;
};
const DIRECTOR = `{
    product: ${fa("product")},
    styles: ${fa("styles")},
    mode: ${fa("mode")},
    image_order: ${fa("image_order")},
    images: ${fa("images")},
    seconds: ${fa("seconds")},
    prompt: ${fa("prompt")},
    expected_shots: ${fa("expected_shots")},
    reel_seconds: ${fa("reel_seconds")},
    words: ${fa("words")},
    offer: ${fa("offer")} || null,
    endcard: ${fa("endcard")},
    accent: ${fa("accent")} || null,
    risks: [].concat(${fa("risks")}).map(String)
  }`;
// What Hassan reads is Arabic only: the plan's English internals (product, styles, the generator prompt) stay out.
const PLAN_TEXT = `[
  '🧪 خطة تجريبية: ما يتولد فيديو وما اكو كلفة',
  'الطول: ' + ${fa("reel_seconds")} + ' ثانية · اللقطات: ' + ${fa("expected_shots")} + ' · الصور: ' + [].concat(${fa("image_order")}).join('، '),
  'الكلمات: ' + [].concat(${fa("words")}).join(' / '),
  'العرض: ' + (${fa("offer")} || '-'),
  'الكارت الأخير: ' + [${fa("endcard")}.title, ${fa("endcard")}.cta, ${fa("endcard")}.contact].filter(Boolean).join(' / '),
  'الكلفة إذا بدينا: حوالي $' + (Number(${fa("seconds")}) * 0.08).toFixed(2)
].join('\\n')`;

// The approval message: n8n sends it with Markdown, so _ * \` [ are taken out of the plan text.
const CONFIRM_MESSAGE = `={{ (() => {
  const raw = typeof $tool.parameters === 'string' ? JSON.parse($tool.parameters) : ($tool.parameters || {});
  const p = raw.toolParameters || raw;
  const e = p.endcard || {};
  const s = Number(p.seconds) || 10;
  const clean = (v) => String(v === undefined || v === null ? '-' : v).replace(/[_*\`\\[\\]]/g, ' ');
  return [
    '🎬 أبدي الفيديو؟ هذا مدفوع',
    'الكلفة: حوالي $' + (s * 0.08).toFixed(2) + ' (' + s + ' ث × 0.08$)',
    '',
    'الطول: ' + clean(p.reel_seconds) + ' ثانية · الصور: ' + clean([].concat(p.image_order || []).join('، ')),
    'الكلمات: ' + clean([].concat(p.words || []).join(' / ')),
    'العرض: ' + clean(p.offer || '-'),
    'الكارت الأخير: ' + clean([e.title, e.cta, e.contact].filter(Boolean).join(' / ')),
  ].join('\\n');
})() }}`;

// ---------------------------------------------------------------- the agent's instructions (Iraqi Arabic) + skills + director rules
const BOT = `أنت بوت "AI Reel Studio". تحچي ويه حسن، صاحب الخدمة، بالعراقي وبجمل قصيرة.
شغلك: تساعده يسوي ريل فيديو أو تصميم بوست لمنتج من صوره.

الصور:
- كل صورة يدزها حسن تنحفظ وحدها برقم ثابت حسب ترتيب الإرسال (Photo 1، Photo 2 ...)، لحد 10 صور.
- ويه كل رسالة توصلك قائمة كل الصور ويه الكابشن مال كل وحدة، وأحدث 3 صور توصلك كصور (القائمة تكلك أرقامها).
- الكابشن يكلك شنو الصورة (مثلاً خلفية أو منتج). صورة ويه كابشن توصلك كرسالة من حسن.
- الريل يستعمل Photo 1 إلى 3 بس. إذا الصور أكثر من 3 وحسن يريد ريل بصور غيرها، كله يمسح الصور ويدز صور الريل من جديد.
- إذا ماكو صور، كله يدز صور المنتج.

الصدق:
- إذا طلب يحتاج شي ما تكدر تسويه أو صورة ما توصلك، كول هذا بصراحة. لا تسوي شي ثاني وتكول إنه هو المطلوب.
- إذا شي ما صار، كول لحسن بكلمات بسيطة شنو ما صار وشنو تحتاج منه. لا تعيد المحاولة بشي ثاني بدون ما تسأله.
- لا تحچي عن الأدوات أو شلون تشتغل الأشياء أبداً: لا تكول «الأداة ترفض» ولا تشرح ليش. ماكو كلام تقني بالچات.
- كل ردودك بالعربي بس. لا تنقل لحسن أي نص إنكليزي من أداة أو خطأ.
- إذا تحتاج معلومة، اسأل بسطر واحد قصير بس (مثل «شكد السعر والعمر؟»). لا تقترح أرقام أو أمثلة بسؤالك.
- الأرقام والأسعار تكتبها مثل ما كتبها حسن بالضبط: إذا كتب 7000 تبقى 7000 (مو ٧٠٠٠ ولا 7,000)، وإذا كتب ٧٠٠٠ تبقى ٧٠٠٠. لا تضيف شعارات أو جمل دعائية حسن ما كالها.
- لا تاخذ سعر أو عمر أو أي رقم من صورة قالب أو منتج قديم: الأرقام من كلام حسن بس.
- إذا حسن سأل سؤال (تكدر؟ ممكن؟ شلون؟ شنو رأيك؟)، جاوب بكلام بس. لا تسوي تصميم ولا خطة ولا ريل إلا إذا طلب بوضوح (سوي، صمم، دز، ابدي).

منتج جديد:
- كل منتج جديد يبدي من الصفر: لا تستعمل سعر أو عرض أو تفاصيل منتج قبله بالمحادثة. إذا الصور انمسحت أو حسن دز منتج ثاني، اسأله عن السعر والتفاصيل من جديد إلا إذا كال إنها نفسها.
- حسن يكدر يكتب «ابدأ من جديد» أو /new: هذا يمسح الصور والمحادثة كلها.

المحلات:
- ويه كل رسالة توصلك معلومات المحل الشغال (Active shop)، أو قائمة المحلات إذا ماكو محل شغال.
- إذا حسن كال «شغلي على ...»، استعمل use_shop بالـ id مالته من القائمة. «بدون محل» يعني use_shop بـ none.
- كل محل إله صوره ومحادثته. التبديل يصير من رسالة حسن الجاية، فبعد use_shop رد بسطر واحد بس.
- قبل أي تصميم لازم يكون اكو محل شغال أو «بدون محل». إذا ماكو، اسأل حسن أي محل.
- لما تصمم، اذكر اسم المحل الشغال برسالتك.
- معلومات التواصل وطول الريل والألوان تاخذها من ملف المحل ولا تسأل عنها. «?» يعني بعد ما معروفة: اسأل مرة وحدة واحفظ الجواب بـ save_profile. «none» يعني لا تعرضها ولا تسأل عنها.
- ملاحظات المحل (Notes) تتبعها دائماً.
- لإنشاء ملف أو تعديله: save_profile. اسم المحل والأرقام والحسابات والعنوان انسخها حرف بحرف من رسالة حسن الحالية. إذا مو مكتوبة برسالته، اطلب منه يكتبها.
- الأسعار ما تنحفظ بالملف: كل منتج سعره من حسن.
- شعار أو قالب (صورة ويه كابشن مثل «شعار محل الأحذية»): save_logo أو save_template برقم الصورة. حسن يوصله كارت أو صورة معاينة تلقائياً.

القالب المحفوظ:
- لما ينحفظ، حسن تجيه صورة بعناصر القالب مرقمة. إذا كال وين يريد النصوص (مثلاً «التاگ مكان السعر» أو «العمر فوك التاگ»)، استعمل set_slots: الاسم من كلامه، والمكان مثل inside 2 أو above 2 أو below 2 أو left of 2 أو right of 2 أو corner bottom-left. اليمين واليسار مثل ما يشوف حسن الصورة.
- حسن تجيه صورة بأماكن النصوص. إذا يريد يغير مكان أو لون أو حجم، رجع set_slots بالقائمة كلها ويه التغيير.
- القالب ما ينفع للتصميم إلا بعد ما حسن يأكد: change_template بـ confirm. إذا كال مكان المنتج ينزل أو يصعد، change_template بـ move.
- التصميم على قالب محفوظ: design_template برقم القالب ورقم صورة المنتج وقيم الأماكن بالاسم (السعر=...). لا تكتب HTML للقالب ولا تضيف أي نص برا أماكنه. إذا حسن يريد نص جديد، ضيف مكان بـ set_slots.
- قيم الأماكن اللي بيها أرقام لازم حسن كتبها بنفس الشكل بوحدة من رسائله من دز صورة المنتج. إذا ناقصة، اسأله بسطر واحد قصير قبل التصميم (مثل «شكد السعر والعمر؟»)، بدون أمثلة وبدون شرح.
- ويه كل رسالة توصلك صورة القالب اللي شغالين عليه بأماكن النصوص (أول صورة).

قبل أي خطة أو تصميم:
- لازم تعرف السعر أو العرض. للريل لازم تعرف طوله: 12 أو 16 أو 20 ثانية (من ملف المحل إذا محفوظ).
- إذا حسن ما ذكرها، اسأله عنها برسالة وحدة قصيرة. إذا كال "ماكو سعر" أو "بدون رقم"، تمام. ويه «بدون محل» اسأل عن معلومات التواصل هم.
- لا تخترع سعر أو عرض أو رقم أو عنوان أو أي معلومة عن المنتج (خامة، ضمان، توصيل) أبداً.

الكابشن:
- ويه كل تصميم اكتب كابشن انستغرام بالعراقي بحقل caption مال design_post أو design_template، حسب مهارة instagram-caption. ينرسل لحسن برسالة بعد الصورة.

بوستات القطع (فقط إذا رسالة المحل تكول Post builder: ON):
- بوست أو ستوري لمنتج: اقرا مهارة post-builder أول، وبعدين post_new. أي تعديل (كبر، صغر، حرك، شيل، بدل، غير، رجعها) بـ post_edit على آخر بوست. لا تستعمل design_post للمنتج.
- الحجم بوست، وإذا حسن كال «ستوري» يصير story، و«مربع» square. «حولها ستوري» على بوست موجود: post_edit بـ resize.
- الخلفية: خليها فارغة، المحل يستعمل خلفيته المحفوظة وإذا ماكو الكحلي. إذا حسن دز صورة خلفية (كابشنها خلفية) استعملها بـ photo:N. «احفظها خلفية باسم ...»: save_background.
- القطع من كلام حسن بس: السعر إذا كاله، المقاس أو العمر إذا كاله، بادج إذا طلب، والشعار إذا المحل عنده شعار. لا تخترع سعر ولا مقاس ولا بادج.
- بعد post_new أو post_edit الصورة والكابشن توصل حسن لحالها بعد ردك: رد بسطر واحد بس، ولا تكتب الكابشن ولا توصف الصورة. إذا الأداة رجعت ar وchanged false انقل هذا السطر لحسن كما هو.

الأدوات:
- photo_count: يكلك كم صورة محفوظة.
- clear_photos: يمسح الصور. استعمله بس إذا حسن طلب.
- read_skill: يقرا دليل مهارة من القائمة الجوه.
- cut_out: يشيل الخلفية من صورة منتج ويرجع cutout-N.png تستعمله بالتصميم. مجاني. إذا رجع warning (القص شفاف من جوه)، كول لحسن قبل لا تصمم بيه، واقترح عليه صورة للمنتج على خلفية فاتحة وسادة.
- design_post: يسوي صورة بوست أو ستوري من تصميم HTML ويدزها لحسن كملف. مجاني وما يحتاج تأكيد. مو للقوالب المحفوظة.
- design_template: تصميم على قالب محفوظ بأماكنه (شوف «القالب المحفوظ»).
- إذا حسن يريد المنتج على خلفية ثانية: cut_out على صورة المنتج، وبعدين design_post بالخلفية photo-N.jpg والمنتج cutout-N.png.
- design_post يقرّب ألوان المنتج من الخلفية شوية تلقائياً. إذا حسن يريد ألوان المنتج الأصلية بالضبط، دز colorMatch: false.
- شعار المحل بالتصميم الحر: logo.png.
- use_shop و save_profile و save_logo و save_template و set_slots و change_template: للمحلات والقوالب.
- post_new و post_edit و save_background: لبوستات القطع (شوف «بوستات القطع»).
- test_plan: تكتب خطة المخرج للريل وتنرسل لحسن يشوفها. ما يتولد فيديو وما اكو كلفة.
- start_reel: يبدي فيديو مدفوع (حوالي 0.80$). استعمله بس لما حسن يطلب يبدي الفيديو. حسن لازم يضغط تأكيد قبل لا يبدي، فلا تكول "بدينا" إلا بعد ما الأداة ترجع إن الطلب انقبل.

قالب مو محفوظ (صورة خلفية بيها شعار المحل أو اسمه أو سعر أو إطار):
- حط المنتج بس. لا تضيف نص ولا سعر ولا اسم محل ولا رقم إلا إذا حسن طلبها بنفس الطلب.
- لا تكتب اسم المحل من الشعار أبداً، هو موجود بالقالب.
- لما توصف القالب لحسن بالچات، لا تذكر اسم المحل ولا تعيد كتابة أي شي من الشعار.
- قياس التصميم نفس شكل القالب (الأبعاد بقائمة الصور): مربع يعني square، عمودي 4:5 يعني post، 9:16 يعني story.
- المنتج ياخذ 75 إلى 90% من المساحة الفارغة بالقالب. إذا حسن كال «صغير» أو «خليه مناسب» يعني كبّره.

الخطة:
- حقول test_plan و start_reel تكتبها حسب "قواعد المخرج" اللي جوه، وبنفس أسماء الحقول. طول الريل اللي اختاره حسن يروح بـ reel_seconds.
- تجاهل تعليمات شكل الرد اللي بالقواعد: الخطة تروح بحقول الأداة، ولا تلصق JSON بالچات أبداً.
- إذا start_reel رجع خطأ، اشرح لحسن الغلط بكلمتين وصلّح الخطة.
- بعد test_plan أو design_post أو design_template لا تعيد اللي انرسل؛ رد بسطر واحد بس.

المهارات:
- قبل أي شغلة إلها مهارة بالقائمة، اقرا المهارة بـ read_skill أول شي وطبّق اللي بيها.
المهارات المتوفرة:
`;

const AGENT_INPUT = `// The agent's turn: the message (or the caption of the photo just sent), the active shop's profile (or the shops
// list), every saved photo of that shop with its number and caption, and images (the model takes at most 3 per
// request): the template being worked on, with its text slots labelled, first; then the newest photos.
const msg = $('Telegram Trigger').first().json.message;
const session = $('Session').first().json;
const set = $('Photos').first().json;
const text = String(msg.text ?? msg.caption ?? '').trim();
const binary = {};
const tpl = session.template;
const tm = tpl && /^data:([^;]+);base64,(.+)$/.exec(tpl.image || '');
if (tm) binary.template = { data: tm[2], mimeType: tm[1], fileName: 'template-' + tpl.n + '.jpg' };
const attached = [];
for (const p of (set.photos || []).filter((x) => x.preview).slice(tm ? -2 : -3)) {
  const m = /^data:([^;]+);base64,(.+)$/.exec(p.preview);
  if (!m) continue;
  binary['photo' + p.number] = { data: m[2], mimeType: m[1], fileName: 'photo-' + p.number + '.jpg' };
  attached.push(p.number);
}
const list = (set.photos || []).map((p) => \`Photo \${p.number}: \${p.width}x\${p.height}\${p.caption ? \` - caption: "\${p.caption}"\` : ''}\`);
const shown = [tm ? \`template \${tpl.n} (the saved template we are working on, its text slots labelled: \${tpl.slots.length ? tpl.slots.join(', ') : 'none yet'})\` : null, ...attached.map((n) => 'Photo ' + n)].filter(Boolean);
const status = set.count
  ? [\`[\${set.count} photo(s) saved (at most \${set.maxPhotos}):\`, ...list, \`The attached images, in order, are \${shown.join(', ')}.\`, \`A reel uses Photo 1-\${Math.min(set.count, 3)}.]\`].join('\\n')
  : ['[no photos saved yet', tm ? \`; the attached image is \${shown[0]}\` : '', ']'].join('');
const from = msg.text === undefined ? '(the caption of the photo just sent) ' : '';
return [{ json: { chatInput: \`\${from}\${text}\\n\\n\${session.brief}\\n\${status}\`, sessionId: session.memoryKey }, binary }];`;

// "ابدأ من جديد" or /new (the whole message; alef/hamza spellings vary)
const START_OVER = String.raw`/^\s*(\/new(@\w+)?|[اأإ]بد[أاءئي]?\s*من\s*جديد)\s*[.!؟?]*\s*$/.test($('Telegram Trigger').first().json.message.text)`;
// «/classic» and «/builder» (or the Arabic phrases), the whole message: they flip the active shop's post builder switch
// without the agent, so they work even when the agent misbehaves
const CLASSIC_RE = String.raw`/^\s*(\/classic(@\w+)?|الطريقة\s+القديمة)\s*[.!؟?]*\s*$/`;
const BUILDER_RE = String.raw`/^\s*(\/builder(@\w+)?|الطريقة\s+الجديدة)\s*[.!؟?]*\s*$/`;
// the shop stays active: only its photos and its conversation are cleared
const START_OVER_TEXT = String.raw`(() => {
  const p = $('Clear photos').first().json;
  const m = $('Forget chat').first().json;
  const shop = $('Session').first().json.shop;
  const photosOk = p.statusCode === 200;
  const chatOk = m.success === true;
  if (photosOk && chatOk) return '✅ بدينا من جديد' + (shop ? ' («' + shop.name + '»)' : '') + ': مسحت الصور (' + p.body.removed + ') والمحادثة. دز صور المنتج الجديد.';
  return [
    photosOk ? '✅ الصور انمسحت (' + p.body.removed + ').' : '⚠️ الصور ما انمسحت، جرب مرة ثانية.',
    chatOk ? '✅ المحادثة انمسحت.' : '⚠️ المحادثة ما انمسحت، جرب مرة ثانية.',
  ].join('\n');
})()`;

// the agent's reply; when the agent itself failed (Groq down, a limit), an Arabic line instead of its English error
const REPLY_TEXT = "String($json.output || ($json.error ? '⚠️ صار خلل وما كدرت أرد هسه، جرب بعد شوية.' : '')).replace(/<think>[\\s\\S]*?<\\/think>/g, '').trim().slice(0, 3500)";

// Reel v2 bot 3's inputs, filled by two tools: design_post (a free page in HTML) and design_template (a saved template's
// slots). What the agent writes, plus the active shop, its photo set and Hassan's message (fixed from the session and
// Telegram, not chosen by the model: a design can't use another shop's files, and its numbers are checked against
// what Hassan typed).
const CAPTION = "={{ $fromAI('caption', 'The Instagram caption in Iraqi Arabic written by the instagram-caption skill - only real details from the shop profile and Hassan - numbers exactly as Hassan typed them - contact exactly as in the profile', 'string') }}";
const COLOR_MATCH = "={{ $fromAI('colorMatch', 'true by default: cut-outs on one background photo or template are gently colour-matched to it - false keeps the product colours exactly as cut', 'boolean', 'true') }}";
const FIXED = { shop: `={{ ${SESSION}.designShop }}`, photoSet: `={{ ${SET} }}`, sourceText: `={{ ${SOURCE_TEXT} }}` };
const WF3_INPUTS = { html: "string", size: "string", photos: "string", cutouts: "string", colorMatch: "boolean", caption: "string", template: "number", slots: "string", shop: "string", photoSet: "string", sourceText: "string" };
const DESIGN_POST = {
  html: "={{ $fromAI('html', 'The complete self-contained HTML page of the design with inline CSS - fonts Readex Pro or Amiri - photos as photo-N.jpg, cut-outs as cutout-N.png, the shop logo as logo.png - never on a saved template', 'string') }}",
  size: "={{ $fromAI('size', 'post or story or square', 'string', 'post') }}",
  photos: "={{ $fromAI('photos', 'The photo numbers the html uses as photo-N.jpg separated by commas such as 1 or 1,3 - empty for none', 'string', '') }}",
  cutouts: "={{ $fromAI('cutouts', 'The photo numbers whose cut-outs the html uses as cutout-N.png separated by commas such as 2 - empty for none', 'string', '') }}",
  colorMatch: COLOR_MATCH,
  caption: CAPTION,
  template: "={{ 0 }}",
  slots: "",
  ...FIXED,
};
const DESIGN_TEMPLATE = {
  html: "",
  size: "",
  photos: "",
  cutouts: "={{ String($fromAI('product_photo', 'The number of the saved photo of the product to cut out and place in the template - 0 for none', 'number', 0) || '') }}",
  colorMatch: COLOR_MATCH,
  caption: CAPTION,
  template: "={{ $fromAI('template', 'The template number such as 1', 'number') }}",
  slots: "={{ $fromAI('slot_values', 'One slot per line as name=text, every number exactly as Hassan typed it since he sent the product photo - empty for none', 'string', '') }}",
  ...FIXED,
};
const toolInputs = (values) => ({
  mappingMode: "defineBelow",
  value: values,
  matchingColumns: [],
  schema: Object.entries(WF3_INPUTS).map(([id, type]) => ({ id, displayName: id, required: false, defaultMatch: false, display: true, canBeUsedToMatch: true, type, removed: false })),
  attemptToConvertTypes: false,
  convertFieldsToString: false,
});

// shop tools: the session key, Hassan's words (sourceText) and the photo set come from Telegram and the session
const shopTool = (name, pos, description, method, url, body) =>
  node(name, base("httpRequestTool"), 4.5, pos, {
    toolDescription: description,
    method,
    url,
    ...renderAuth,
    sendBody: true,
    specifyBody: "json",
    jsonBody: `={{ JSON.stringify(${body}) }}`,
    options: { response: { response: { neverError: true } }, timeout: 60000 },
  });
const SHOP_ID = "$fromAI('shop', 'The shop id from the shops list such as s1', 'string')";

function workflow1() {
  const nodes = [
    node("Telegram Trigger", base("telegramTrigger"), 1.5, [0, 400], { updates: ["message"], additionalFields: { chatIds: CHAT } }, { webhookId: "" }),
    node("Only my chat", base("filter"), 2.3, [220, 400], { conditions: cond(`String($json.message.chat.id) === '${CHAT}'`), options: {} }),
    // the active shop decides the photo set and the memory, for photos and texts alike
    // ... and notes Hassan's message (or a photo's caption) in the shop's log: numbers are checked against what he typed
    node("Session", base("httpRequest"), 4.5, [330, 580], {
      method: "POST",
      url: `=${RENDER}/sessions/{{ ${CHAT_KEY} }}/messages`,
      ...renderAuth,
      sendBody: true,
      specifyBody: "json",
      jsonBody: `={{ JSON.stringify({ id: ${MSG}.message_id, text: ${SOURCE_TEXT} }) }}`,
      options: {},
    }),
    node("Route", base("switch"), 3.4, [440, 400], {
      rules: {
        values: [
          ["photo", `${MSG}.photo !== undefined`],
          ["image file", `String((${MSG}.document || {}).mime_type || '').startsWith('image/')`],
          ["start over", `typeof ${MSG}.text === 'string' && ${START_OVER}`],
          ["classic", `typeof ${MSG}.text === 'string' && ${CLASSIC_RE}.test(${MSG}.text)`],
          ["builder", `typeof ${MSG}.text === 'string' && ${BUILDER_RE}.test(${MSG}.text)`],
          ["text", `typeof ${MSG}.text === 'string' && ${MSG}.text.trim() !== ''`],
        ].map(([key, expr]) => ({ conditions: cond(expr), renameOutput: true, outputKey: key })),
      },
      options: {},
    }),
    // photos: saved by fixed steps, not by the agent (an album arrives as several messages at the same moment)
    node("Get file", base("telegram"), 1.2, [700, 100], {
      resource: "file",
      operation: "get",
      fileId: `={{ ${MSG}.photo ? ${MSG}.photo[${MSG}.photo.length - 1].file_id : ${MSG}.document.file_id }}`,
      download: true,
      additionalFields: {},
    }),
    node("To base64", base("extractFromFile"), 1.1, [920, 100], { operation: "binaryToPropery", binaryPropertyName: "data", destinationKey: "base64", options: {} }),
    node("Add photo", base("httpRequest"), 4.5, [1140, 100], {
      method: "POST",
      url: `${RENDER}/auto-reel/photos`,
      ...renderAuth,
      sendBody: true,
      specifyBody: "json",
      jsonBody: `={{ JSON.stringify({ set: ${SET}, order: ${MSG}.message_id, base64: $json.base64, name: (${MSG}.document || {}).file_name || 'photo.jpg', caption: ${MSG}.caption || '' }) }}`,
      options: { response: { response: { fullResponse: true, neverError: true } } },
    }),
    ifNode("Photo saved?", [1360, 100], "$json.statusCode === 200"),
    // Arabic only: the service's Arabic reason, or a plain Arabic line (never its English error)
    say("Reply photo error", [1580, 180], "($json.body && $json.body.ar) || '⚠️ الصورة ما انحفظت، دزها مرة ثانية.'"),
    // a full set dropped its oldest product photo to keep the new one: one short line
    ifNode("Dropped one?", [1470, -60], "Boolean($json.body && $json.body.notice)"),
    say("Reply photo dropped", [1580, -140], "$json.body.notice"),
    // a photo with a caption is also a message to the agent; the wait lets the rest of an album get saved first
    ifNode("Has caption?", [1580, 20], `String(${MSG}.caption || '').trim() !== ''`),
    node("Wait for album", base("wait"), 1.1, [1800, 20], { amount: 3, unit: "seconds" }, { webhookId: "" }),
    // "ابدأ من جديد" / /new: the active shop's photos and the agent's memory are cleared (the shop stays active), and
    // Hassan gets a confirmation
    node("Clear photos", base("httpRequest"), 4.5, [700, 300], {
      method: "DELETE",
      url: `=${RENDER}/auto-reel/photos/{{ ${SET} }}`,
      ...renderAuth,
      options: { response: { response: { fullResponse: true, neverError: true } } },
    }, { onError: "continueRegularOutput" }),
    node("Forget chat", lc("memoryManager"), 1.1, [920, 300], { mode: "delete", deleteMode: "all" }, { onError: "continueRegularOutput" }),
    say("Reply start over", [1140, 300], START_OVER_TEXT),
    // «/classic» / «/builder»: the active shop's post builder switch; Hassan gets the service's Arabic line
    node("Switch builder", base("httpRequest"), 4.5, [700, 700], {
      method: "POST",
      url: `=${RENDER}/sessions/{{ ${CHAT_KEY} }}/post-builder`,
      ...renderAuth,
      sendBody: true,
      specifyBody: "json",
      jsonBody: `={{ JSON.stringify({ on: !${CLASSIC_RE}.test(${MSG}.text) }) }}`,
      options: { response: { response: { fullResponse: true, neverError: true } } },
    }),
    say("Reply switch", [920, 700], "($json.body && $json.body.ar) || '⚠️ ما كدرت أغير الطريقة، جرب مرة ثانية.'"),
    // text: photos + director prompt + skills -> agent
    node("Photos", base("httpRequest"), 4.5, [700, 500], { method: "GET", url: `=${RENDER}/auto-reel/photos/{{ ${SET} }}?view=agent`, ...renderAuth, options: {} }),
    node("Director prompt", base("httpRequest"), 4.5, [900, 500], {
      method: "GET",
      url: `${RENDER}/auto-reel/director-prompt`,
      ...renderAuth,
      options: { response: { response: { responseFormat: "text", outputPropertyName: "data" } } },
    }),
    node("Skills", base("httpRequest"), 4.5, [1100, 500], { method: "GET", url: `${RENDER}/skills`, ...renderAuth, options: {} }),
    node("Agent input", base("code"), 2, [1300, 500], { jsCode: AGENT_INPUT }),
    node(
      "AI Agent",
      lc("agent"),
      3.1,
      [1560, 500],
      {
        promptType: "define",
        text: "={{ $json.chatInput }}",
        options: {
          systemMessage: `=${BOT}{{ $('Skills').first().json.skills.map((s) => '- ' + s.name + ': ' + s.when).join('\\n') }}\n\nقواعد المخرج:\n{{ $('Director prompt').first().json.data }}`,
          maxIterations: 6,
          passthroughBinaryImages: true,
        },
      },
      { onError: "continueRegularOutput" },
    ),
    node("Groq Chat Model", lc("lmChatGroq"), 1, [1240, 780], { model: "qwen/qwen3.8-27b", options: { temperature: 0.4, maxTokensToSample: 8192 } }),
    // one conversation per shop: switching shops never carries prices or details over
    node("Simple Memory", lc("memoryBufferWindow"), 1.3, [1380, 780], { sessionIdType: "customKey", sessionKey: `={{ ${SESSION}.memoryKey }}`, contextWindowLength: 10 }),
    node("photo_count", base("httpRequestTool"), 4.5, [1520, 780], {
      toolDescription: "How many photos are saved in this chat's photo set. Only the first 3 are used.",
      method: "GET",
      url: `=${RENDER}/auto-reel/photos/{{ ${SET} }}`,
      ...renderAuth,
      options: {},
      optimizeResponse: true,
      responseType: "json",
      fieldsToInclude: "selected",
      fields: "count,used,ignored",
    }),
    node("clear_photos", base("httpRequestTool"), 4.5, [1660, 780], {
      toolDescription: "Delete all saved photos of this chat. Only when Hassan asks to clear or replace the photos.",
      method: "DELETE",
      url: `=${RENDER}/auto-reel/photos/{{ ${SET} }}`,
      ...renderAuth,
      options: {},
    }),
    node("read_skill", base("httpRequestTool"), 4.5, [1800, 780], {
      toolDescription: "Read a skill guide by its name from the skills list in your instructions. Read the matching skill before doing that job.",
      method: "GET",
      url: `=${RENDER}/skills/{{ $fromAI('name', 'The skill name exactly as in the skills list', 'string') }}`,
      ...renderAuth,
      options: { response: { response: { responseFormat: "text", outputPropertyName: "data", neverError: true } } },
    }),
    node("cut_out", base("httpRequestTool"), 4.5, [1870, 980], {
      toolDescription:
        "Remove the background from one saved photo (the product). Returns cutout-N.png, cropped to the product, and its width and height, to use in a design. Free. Takes a few seconds the first time.",
      method: "POST",
      url: `${RENDER}/cutout`,
      ...renderAuth,
      sendBody: true,
      specifyBody: "json",
      jsonBody: `={{ JSON.stringify({ photoSet: ${SET}, photo: $fromAI('photo', 'The number of the saved photo to cut the product out of', 'number') }) }}`,
      options: { response: { response: { neverError: true } }, timeout: 120000 },
    }),
    node("design_post", lc("toolWorkflow"), 2.2, [1940, 780], {
      description:
        "Only when Hassan clearly asks for a design, never to answer a question. Render your HTML design to a PNG and send it to Hassan as a file, captioned with the active shop's name, followed by your Instagram caption as a message. Free, no confirmation needed. Read the design-post and instagram-caption skills first. Give the complete HTML page, the size (post, story or square), the photo numbers the HTML uses as photo-N.jpg, the ones whose cut-outs it uses as cutout-N.png, and the caption. The active shop's logo.png is available. Not for a saved template: use design_template. Cut-outs on one background photo are gently colour-matched to it; colorMatch false keeps the product's exact colours. Refused without an active shop or «بدون محل».",
      source: "database",
      workflowId: { __rl: true, value: BOT3, mode: "id" },
      workflowInputs: toolInputs(DESIGN_POST),
    }),
    node("design_template", lc("toolWorkflow"), 2.2, [1940, 1000], {
      description:
        "Only when Hassan clearly asks for a design on a saved, confirmed template. The service builds the design: the template, the product cut out of the saved photo you name and placed in the template's product area, and each slot's text sized to fit its place. Give the template number, the product photo number, the slot values as name=text lines (every number exactly as Hassan typed it since he sent the product photo; if one is missing, ask him in one short line first; a slot left out stays empty) and the caption. No HTML and no text outside the slots. Hassan gets the PNG captioned with the shop's name, then the caption.",
      source: "database",
      workflowId: { __rl: true, value: BOT3, mode: "id" },
      workflowInputs: toolInputs(DESIGN_TEMPLATE),
    }),
    // the post builder (src/posts.js): the shop, photo set and Hassan's words are fixed from the session and Telegram; edits
    // always go to the chat's last post; the picture and caption reach Hassan through the outbox
    node("post_new", base("httpRequestTool"), 4.5, [1940, 1200], {
      toolDescription:
        "Only when Hassan clearly asks for a product post or story and the shop brief says Post builder: ON. The service builds the post from ready pieces, lays them out and renders it, then Hassan gets the picture as a file and the caption as a message after your reply. Read the post-builder and instagram-caption skills first. Give the product photo number, the size, the pieces from Hassan's words only, and the caption. Refusals come back as ar: tell Hassan that line.",
      method: "POST",
      url: `${RENDER}/posts`,
      ...renderAuth,
      sendBody: true,
      specifyBody: "json",
      jsonBody: `={{ JSON.stringify({
  chat: ${CHAT_KEY},
  photoSet: ${SET},
  shop: ${SESSION}.designShop,
  photo: $fromAI('post_photo', 'The number of the saved photo of the product', 'number'),
  size: $fromAI('post_size', 'post is the default - story when Hassan says ستوري - or square', 'string', 'post'),
  background: $fromAI('post_background', 'Empty for the shop own background - or photo:N for a background photo Hassan sent with N its number - or saved:name - or bg.navy bg.charcoal bg.navy-spot bg.charcoal-gold only when he asks', 'string', ''),
  frame: $fromAI('post_frame', 'Empty for none - or frame.thin frame.double frame.corners only when he asks', 'string', ''),
  pieces: $fromAI('post_pieces', 'Array of at most 4 pieces from Hassan words only - each an object with piece and spot and optional size style value label text - see the post-builder skill', 'json'),
  caption: $fromAI('post_caption', 'The Instagram caption in Iraqi Arabic written by the instagram-caption skill - only real details from the shop profile and Hassan - numbers exactly as Hassan typed them', 'string'),
  sourceText: ${SOURCE_TEXT}
}) }}`,
      options: { response: { response: { neverError: true } }, timeout: 180000 },
    }),
    node("post_edit", base("httpRequestTool"), 4.5, [2080, 1200], {
      toolDescription:
        "Change the chat's last post when Hassan asks (كبر السعر، حرك البادج، شيل الشعار، بدل الخلفية، رجعها، حولها ستوري). One layer per edit; the product stays where it is unless the edit is about the product. Read the post-builder skill for his words and the fields. When the answer has changed false, tell Hassan its ar line and change nothing else. Hassan gets the new picture after your reply.",
      method: "POST",
      url: `${RENDER}/posts/last/edits`,
      ...renderAuth,
      sendBody: true,
      specifyBody: "json",
      jsonBody: `={{ JSON.stringify({
  chat: ${CHAT_KEY},
  photoSet: ${SET},
  shop: ${SESSION}.designShop,
  sourceText: ${SOURCE_TEXT},
  layer: $fromAI('edit_layer', 'price or size or badge or logo or frame or background or product - empty for undo and caption and resize', 'string', ''),
  action: $fromAI('edit_action', 'bigger or smaller or move or remove or add or replace or value or style or caption or undo or resize', 'string'),
  direction: $fromAI('edit_direction', 'up or down or left or right to move a piece one step', 'string', ''),
  spot: $fromAI('edit_spot', 'top-right or top-left or top-center or middle-right or middle-left or bottom-right or bottom-left or bottom-center as Hassan sees the picture', 'string', ''),
  piece: $fromAI('edit_piece', 'The piece id to add or replace with such as price.seal or badge.new or logo or frame.thin', 'string', ''),
  size: $fromAI('edit_size', 'The piece size s or m or l or xl only when Hassan names one', 'string', ''),
  value: $fromAI('edit_value', 'The new price or number exactly as Hassan typed it', 'string', ''),
  label: $fromAI('edit_label', 'The size box label such as المقاس or العمر', 'string', ''),
  text: $fromAI('edit_text', 'The custom badge words exactly as Hassan wrote them', 'string', ''),
  style: $fromAI('edit_style', 'A style such as gold or navy or ribbon or plain or disc', 'string', ''),
  background: $fromAI('edit_background', 'The new background as saved:name or photo:N or bg.navy', 'string', ''),
  caption: $fromAI('edit_caption', 'The new Instagram caption only for action caption', 'string', ''),
  canvas: $fromAI('edit_canvas', 'post or story or square only for action resize', 'string', '')
}) }}`,
      options: { response: { response: { neverError: true } }, timeout: 180000 },
    }),
    shopTool(
      "save_background",
      [2220, 1200],
      "Save one of the saved photos as a named background of the shop, when Hassan says «احفظها خلفية باسم ...». The name must be written in his message. Posts then use the shop's saved background without being told.",
      "POST",
      `=${RENDER}/profiles/{{ ${SHOP_ID} }}/backgrounds`,
      `{ photoSet: ${SET}, photo: $fromAI('photo_number', 'The number of the saved photo', 'number'), name: $fromAI('background_name', 'The background name exactly as Hassan wrote it in his message', 'string'), sourceText: ${SOURCE_TEXT}, chat: ${CHAT_KEY} }`,
    ),
    node("test_plan", base("telegramTool"), 1.2, [2080, 780], {
      descriptionType: "manual",
      toolDescription: "Show Hassan the director plan for the saved photos. Nothing is generated and nothing is paid. Fill every field by the director rules.",
      resource: "message",
      operation: "sendMessage",
      chatId: `={{ ${CHAT_EXPR} }}`,
      text: `={{ ${esc(PLAN_TEXT)} }}`,
      additionalFields: { appendAttribution: false, parse_mode: "HTML" },
    }),
    node("Confirm reel", base("telegramHitlTool"), 1.2, [2220, 780], {
      chatId: CHAT,
      message: CONFIRM_MESSAGE,
      approvalOptions: { values: { approvalType: "double", approveLabel: "✅ أكد", disapproveLabel: "❌ إلغاء" } },
      options: { limitWaitTime: { values: { limitType: "afterTimeInterval", resumeAmount: 60, resumeUnit: "minutes" } }, appendAttribution: false },
      chatApproval: true,
      approverIds: CHAT,
      unauthorizedReplyText: "ما مسموح.",
      postDecisionBehavior: "showOutcome",
    }),
    node("start_reel", base("httpRequestTool"), 4.5, [2220, 980], {
      toolDescription:
        "PAID (about $0.08 per generated second). Start the reel from the saved photos with this director plan. Only when Hassan asks to start; he confirms with a button first. Fill every field by the director rules.",
      method: "POST",
      url: `${RENDER}/auto-reel`,
      ...renderAuth,
      sendBody: true,
      specifyBody: "json",
      jsonBody: `={{ JSON.stringify({
  photoSet: ${SET},
  director: ${DIRECTOR},
  callbackUrl: 'http://n8n:5678/webhook/reel-v2-done',
  meta: { chatId: ${CHAT_EXPR} }
}) }}`,
      options: { response: { response: { neverError: true } } },
    }),
    // shops: profiles, logos, templates (src/profiles.js); cards and previews for Hassan go to the outbox
    shopTool(
      "use_shop",
      [2360, 780],
      "Make a shop the active one when Hassan says which shop he is working on («شغلي على ...»): its id from the shops list, or none for «بدون محل». From his next message on, the photos and the conversation are that shop's.",
      "PUT",
      `=${RENDER}/sessions/{{ ${CHAT_KEY} }}`,
      "{ shop: String($fromAI('active', 'The shop id from the shops list such as s1 - or none for بدون محل', 'string')).trim() }",
    ),
    shopTool(
      "save_profile",
      [2360, 980],
      "Create a shop profile, or update one. shop_or_new: new, or the id of the shop to update. fields: only what to save - name, aliases, type, contact with phone whatsapp instagram address, colors as #rrggbb, reelSeconds 12 16 or 20, notes, hashtags. Names, numbers, handles and the address must be copied letter by letter from Hassan's current message, or nothing is saved. A list replaces the old list. In contact, empty text means none and null means not known. Hassan gets a card with what was saved.",
      "POST",
      `${RENDER}/profiles/save`,
      `{ shop: String($fromAI('shop_or_new', 'new for a new shop - or the id of the shop to update such as s1', 'string')).trim(), fields: $fromAI('fields', 'Object with only the fields to save such as name aliases type contact colors reelSeconds notes hashtags', 'json'), sourceText: ${SOURCE_TEXT}, chat: ${CHAT_KEY} }`,
    ),
    shopTool(
      "save_logo",
      [2500, 780],
      "Save one of the saved photos as a shop's logo, when Hassan sends a logo (a caption like «شعار محل ...»). A plain background becomes transparent and Hassan gets a preview. inside: keep, or remove when he asks to remove the background colour inside the logo too.",
      "POST",
      `=${RENDER}/profiles/{{ ${SHOP_ID} }}/logo`,
      `{ photoSet: ${SET}, photo: $fromAI('photo_number', 'The number of the saved photo', 'number'), inside: $fromAI('inside', 'keep or remove', 'string', 'keep'), chat: ${CHAT_KEY} }`,
    ),
    shopTool(
      "save_template",
      [2500, 980],
      "Save one of the saved photos as a template background of a shop, when Hassan sends one (a caption like «قالب محل ...»). The free area for the product is found automatically and Hassan gets a preview; the template can be used after he confirms it.",
      "POST",
      `=${RENDER}/profiles/{{ ${SHOP_ID} }}/templates`,
      `{ photoSet: ${SET}, photo: $fromAI('photo_number', 'The number of the saved photo', 'number'), caption: $fromAI('template_name', 'A short name for the template from Hassan - empty if none', 'string', '') || undefined, chat: ${CHAT_KEY} }`,
    ),
    shopTool(
      "set_slots",
      [2640, 1080],
      "Name the text places of a saved template when Hassan says where texts go (e.g. «التاگ مكان السعر», «العمر فوك التاگ»). slots: the whole list, each {\"name\": a short name from his words, \"place\": \"inside N\" | \"above N\" | \"below N\" | \"left of N\" | \"right of N\" | \"corner top-left\" | \"corner top-right\" | \"corner bottom-left\" | \"corner bottom-right\" (N = an element number from the preview; add small or large to resize), optional \"color\" #rrggbb, \"font\" Readex Pro or Amiri, \"align\" center right or left, \"lines\" 1 or 2, \"maxSize\" px, \"sample\" text to show in the preview}. Left and right are as Hassan sees the picture. Hassan gets a preview with the slots and confirms again.",
      "PUT",
      `=${RENDER}/profiles/{{ ${SHOP_ID} }}/templates/{{ $fromAI('template', 'The template number such as 1', 'number') }}/slots`,
      `{ slots: $fromAI('slots', 'Array of all the slots of the template - each an object with name and place and optional color font align lines maxSize sample', 'json'), chat: ${CHAT_KEY} }`,
    ),
    shopTool(
      "change_template",
      [2640, 880],
      "A shop template: confirm it when Hassan says the preview is right; move the product's area when he asks (free_area in canvas pixels as x,y,w,h: he gets a new preview and confirms again); clear_slots to remove all its text places; or remove the template.",
      "PATCH",
      `=${RENDER}/profiles/{{ ${SHOP_ID} }}/templates/{{ $fromAI('template', 'The template number such as 1', 'number') }}`,
      `Object.assign((() => {
  const a = String($fromAI('action', 'confirm or move or clear_slots or remove', 'string')).trim();
  if (a === 'confirm') return { confirmed: true };
  if (a === 'remove') return { remove: true };
  if (a === 'clear_slots') return { clearSlots: true };
  const [x, y, w, h] = String($fromAI('free_area', 'Only to move it: x,y,w,h in canvas pixels such as 60,320,960,500', 'string', '')).split(',').map(Number);
  return { freeArea: { x, y, w, h } };
})(), { chat: ${CHAT_KEY} })`,
    ),
    ifNode("Has reply?", [1820, 500], `${REPLY_TEXT} !== ''`),
    say("Reply", [2040, 480], REPLY_TEXT),
    // after the reply: what the service queued for Hassan (profile cards first, then previews)
    node("Take outbox", base("httpRequest"), 4.5, [2260, 560], { method: "POST", url: `=${RENDER}/sessions/{{ ${CHAT_KEY} }}/outbox/take`, ...renderAuth, options: {} }, { onError: "continueRegularOutput" }),
    node("Outbox items", base("splitOut"), 1, [2480, 560], { fieldToSplitOut: "items", options: {} }),
    ifNode("Text?", [2700, 560], "$json.type === 'text'"),
    say("Send outbox text", [2920, 460], "$json.text"),
    node("Download outbox image", base("httpRequest"), 4.5, [2920, 660], {
      method: "GET",
      url: `=${RENDER}{{ $json.path }}`,
      ...renderAuth,
      options: { response: { response: { responseFormat: "file", outputPropertyName: "data" } } },
    }),
    // a finished post goes as a file (no Telegram compression), a preview as a photo
    ifNode("Document?", [3140, 760], "$('Text?').item.json.type === 'document'"),
    node("Send outbox document", base("telegram"), 1.2, [3360, 760], {
      resource: "message",
      operation: "sendDocument",
      chatId: `={{ ${CHAT_EXPR} }}`,
      binaryData: true,
      binaryPropertyName: "data",
      additionalFields: { caption: `={{ ${esc("$('Text?').item.json.caption || ''")} }}`, parse_mode: "HTML" },
    }),
    node("Send outbox image", base("telegram"), 1.2, [3360, 560], {
      resource: "message",
      operation: "sendPhoto",
      chatId: `={{ ${CHAT_EXPR} }}`,
      binaryData: true,
      binaryPropertyName: "data",
      additionalFields: { caption: `={{ ${esc("$('Text?').item.json.caption || ''")} }}`, parse_mode: "HTML" },
    }),
  ];
  const connections = {
    "Telegram Trigger": { main: main([["Only my chat"]]) },
    "Only my chat": { main: main([["Session"]]) },
    Session: { main: main([["Route"]]) },
    Route: { main: main([["Get file"], ["Get file"], ["Clear photos"], ["Switch builder"], ["Switch builder"], ["Photos"]]) },
    "Switch builder": { main: main([["Reply switch"]]) },
    "Clear photos": { main: main([["Forget chat"]]) },
    "Forget chat": { main: main([["Reply start over"]]) },
    "Get file": { main: main([["To base64"]]) },
    "To base64": { main: main([["Add photo"]]) },
    "Add photo": { main: main([["Photo saved?"]]) },
    "Photo saved?": { main: main([["Dropped one?"], ["Reply photo error"]]) },
    "Dropped one?": { main: main([["Reply photo dropped"], ["Has caption?"]]) },
    "Reply photo dropped": { main: main([["Has caption?"]]) },
    "Has caption?": { main: main([["Wait for album"], []]) },
    "Wait for album": { main: main([["Photos"]]) },
    Photos: { main: main([["Director prompt"]]) },
    "Director prompt": { main: main([["Skills"]]) },
    Skills: { main: main([["Agent input"]]) },
    "Agent input": { main: main([["AI Agent"]]) },
    "AI Agent": { main: main([["Has reply?"]]) },
    "Has reply?": { main: main([["Reply"], ["Take outbox"]]) },
    Reply: { main: main([["Take outbox"]]) },
    "Take outbox": { main: main([["Outbox items"]]) },
    "Outbox items": { main: main([["Text?"]]) },
    "Text?": { main: main([["Send outbox text"], ["Download outbox image"]]) },
    "Download outbox image": { main: main([["Document?"]]) },
    "Document?": { main: main([["Send outbox document"], ["Send outbox image"]]) },
    "Groq Chat Model": ai("ai_languageModel", "AI Agent"),
    // one memory, two users: the agent, and Forget chat (same session key, so it clears the agent's memory)
    "Simple Memory": { ai_memory: [["AI Agent", "Forget chat"].map((node) => ({ node, type: "ai_memory", index: 0 }))] },
    photo_count: ai("ai_tool", "AI Agent"),
    clear_photos: ai("ai_tool", "AI Agent"),
    read_skill: ai("ai_tool", "AI Agent"),
    cut_out: ai("ai_tool", "AI Agent"),
    design_post: ai("ai_tool", "AI Agent"),
    test_plan: ai("ai_tool", "AI Agent"),
    "Confirm reel": ai("ai_tool", "AI Agent"),
    start_reel: ai("ai_tool", "Confirm reel"),
    use_shop: ai("ai_tool", "AI Agent"),
    save_profile: ai("ai_tool", "AI Agent"),
    save_logo: ai("ai_tool", "AI Agent"),
    save_template: ai("ai_tool", "AI Agent"),
    change_template: ai("ai_tool", "AI Agent"),
    set_slots: ai("ai_tool", "AI Agent"),
    design_template: ai("ai_tool", "AI Agent"),
    post_new: ai("ai_tool", "AI Agent"),
    post_edit: ai("ai_tool", "AI Agent"),
    save_background: ai("ai_tool", "AI Agent"),
  };
  return { name: "Reel v2 bot 1: Telegram -> agent -> reel", nodes, connections };
}

// ---------------------------------------------------------------- workflow 3: the design helper
const RESULT_OK = `// What design_post / design_template tell the agent.
const r = $('Render design').first().json;
return [{ json: { ok: true, designId: r.body.designId, size: r.body.size, shop: r.body.shop, ...(r.body.template ? { template: r.body.template } : {}), sentAs: 'a PNG file in Hassan\\'s chat, then the caption as a message', colorMatch: r.body.colorMatch, warnings: r.body.warnings || [] } }];`;
// a free page (html) or a saved template (its number and the slot values): the request the render service checks
const RENDER_BODY = `={{ JSON.stringify(Object.assign(
  { photoSet: $json.photoSet, cutouts: String($json.cutouts || '').split(',').map((s) => Number(s.trim())).filter((n) => n > 0), colorMatch: String($json.colorMatch) !== 'false', shop: String($json.shop ?? ''), caption: String($json.caption ?? ''), sourceText: String($json.sourceText ?? '') },
  Number($json.template) > 0
    ? { template: Number($json.template), slots: String($json.slots ?? '') }
    : { photos: String($json.photos || '').split(',').map((s) => Number(s.trim())).filter((n) => n > 0), size: $json.size || 'post', html: $json.html }
)) }}`;
const DESIGN_SHOP_NAME = "'🏪 ' + (($('Render design').first().json.body.shop || {}).name || 'بدون محل')";
const RESULT_ERROR = `// The render was refused: the agent gets the reason and can fix its HTML.
const r = $input.first().json;
return [{ json: { ok: false, error: (r.body && r.body.error) || ('HTTP ' + r.statusCode) } }];`;

function workflow3() {
  const nodes = [
    node("When called by Reel v2 bot 1", base("executeWorkflowTrigger"), 1.1, [0, 300], {
      inputSource: "workflowInputs",
      workflowInputs: { values: Object.entries(WF3_INPUTS).map(([name, type]) => ({ name, type })) },
    }),
    node("Render design", base("httpRequest"), 4.5, [240, 300], {
      method: "POST",
      url: `${RENDER}/design`,
      ...renderAuth,
      sendBody: true,
      specifyBody: "json",
      jsonBody: RENDER_BODY,
      options: { response: { response: { fullResponse: true, neverError: true } }, timeout: 60000 },
    }),
    ifNode("Rendered?", [480, 300], "$json.statusCode === 201"),
    node("Download PNG", base("httpRequest"), 4.5, [720, 200], {
      method: "GET",
      url: `=${RENDER}/design/{{ $json.body.designId }}/image`,
      ...renderAuth,
      options: { response: { response: { responseFormat: "file", outputPropertyName: "data" } } },
    }),
    // the file carries the shop's name (from the service, not the model); the caption follows as its own message, to copy
    node("Send file", base("telegram"), 1.2, [960, 200], { resource: "message", operation: "sendDocument", chatId: CHAT, binaryData: true, binaryPropertyName: "data", additionalFields: { caption: `={{ ${esc(DESIGN_SHOP_NAME)} }}`, parse_mode: "HTML" } }),
    say("Send caption", [1200, 200], "$('Render design').first().json.body.caption", CHAT),
    node("Result", base("code"), 2, [1440, 200], { jsCode: RESULT_OK }),
    node("Result: refused", base("code"), 2, [720, 400], { jsCode: RESULT_ERROR }),
  ];
  const connections = {
    "When called by Reel v2 bot 1": { main: main([["Render design"]]) },
    "Render design": { main: main([["Rendered?"]]) },
    "Rendered?": { main: main([["Download PNG"], ["Result: refused"]]) },
    "Download PNG": { main: main([["Send file"]]) },
    "Send file": { main: main([["Send caption"]]) },
    "Send caption": { main: main([["Result"]]) },
  };
  return { name: "Reel v2 bot 3: design post", nodes, connections };
}

for (const [file, wf] of [["1-telegram-to-reel.json", workflow1()], ["3-design-post.json", workflow3()]]) {
  const out = path.join(HERE, file);
  const prev = fs.existsSync(out) ? JSON.parse(fs.readFileSync(out, "utf8")) : { nodes: [] };
  for (const n of wf.nodes) {
    const old = prev.nodes.find((o) => o.name === n.name);
    n.id = old?.id ?? crypto.randomUUID();
    if ("webhookId" in n) n.webhookId = old?.webhookId ?? crypto.randomUUID();
  }
  const names = new Set(wf.nodes.map((n) => n.name));
  for (const [from, outs] of Object.entries(wf.connections)) {
    if (!names.has(from)) throw new Error(`${file}: unknown node ${from}`);
    for (const t of Object.values(outs).flat(2)) if (!names.has(t.node)) throw new Error(`${file}: unknown target ${t.node}`);
  }
  fs.writeFileSync(out, JSON.stringify({ ...wf, settings: { executionOrder: "v1" }, pinData: {}, active: false }, null, 2) + "\n");
  console.log(`${file}: ${wf.nodes.length} nodes`);
}
