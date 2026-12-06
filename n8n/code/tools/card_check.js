// show_card's checks, in code: what is required, that the images exist, and that every number on the card is the shop's own.
//#include lib/strings.js
//#include lib/digits.js
//#include lib/card.js
const args = JSON.parse($('In').first().json.args || '{}');
const f = $('Card Facts').first().json;
const refuse = (reason) => [{ json: { ok: false, reason } }];
if (!f.status) return refuse('there is no open order');
if (!['draft', 'card_shown'].includes(f.status)) return refuse('this order is already being made or finished');
const strings = cleanStrings(args);
if (!strings.shop_name && f.name) strings.shop_name = f.name;                       // (the shop's name is the profile's)
const missing = REQUIRED.filter((s) => !strings[s]);
if (missing.length) return refuse(`required on-screen words are missing: ${missing.join(', ')}`);
const images = Array.isArray(f.images) ? f.images.slice(0, 6) : [];
if (!images.length) return refuse('there are no images yet: call make_images and wait for the images_ready event');
const sources = [...(f.words || []), f.name, f.phone, f.address, f.delivery, f.hours].filter(Boolean);
const bad = foreignNumbers(strings, sources);
if (bad.length) return refuse(`card not sent: the shop never wrote these numbers: ${[...new Set(bad.map((b) => b.number))].join(', ')}. Ask the shop for the exact number, or remove it.`);
return [{ json: { ok: true, strings, images, language: f.language, items: Object.entries(strings).map(([slot, value]) => ({ slot, value })) } }];
