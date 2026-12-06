// A number can only enter the profile if the shop wrote it: the profile is what later cards trust.
//#include lib/digits.js
const args = JSON.parse($('In').first().json.args || '{}');
const words = $('Shop Words').first().json.words || [];
const PACKS = ['home', 'grill', 'sweets'];
const LANGUAGES = ['ar-iq', 'ar', 'en'];
const get = (k) => (typeof args[k] === 'string' ? args[k].trim() : '');
const f = {};
for (const k of ['name', 'phone', 'address', 'delivery', 'hours', 'colours']) if (get(k)) f[k] = get(k);
if (PACKS.includes(get('pack'))) f.pack = get('pack');
if (LANGUAGES.includes(get('language'))) f.language = get('language');
if (!Object.keys(f).length) return [{ json: { ok: false, reason: 'nothing to save' } }];
const { pack, language, ...checked } = f;
const bad = foreignNumbers(checked, words);
if (bad.length) return [{ json: { ok: false, reason: `not saved: the shop never wrote ${bad.map((b) => b.number).join(', ')}. Ask the shop instead of guessing.` } }];
return [{ json: { ok: true, saved: Object.keys(f), f } }];
