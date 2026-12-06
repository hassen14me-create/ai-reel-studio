// Hassan gets the error, once per failure (see Dedupe in RS Error). The shop only ever gets the polite line, and never the error's text.
//#include lib/strings.js
const f = $('Facts').first().json;
const w = $('Who').first().json;
const d = $('Dedupe').first().json;
// first: this run took the key. A Dedupe that itself failed counts as first: an alert twice is better than none.
const first = Boolean(d.key) || Boolean(d.error);
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const admin = [`⚠️ خلل في: ${f.workflow}`, ...(f.node ? [`الخطوة: ${f.node}`] : []), `الخطأ: ${f.message}`, ...(f.execution_id ? [`التنفيذ: ${f.execution_id}`] : [])].join('\n');
return [{ json: { first, admin_html: esc(admin), tell_shop: Boolean(first && w.external_id && w.channel === 'telegram'), shop_chat: w.external_id ?? null, shop_html: esc(say(w.language, 'error')) } }];
